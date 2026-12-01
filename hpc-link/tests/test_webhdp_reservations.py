"""Verify that GPU reservation ownership and private claim lifecycles are enforced."""

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
import pytest

from app.auth_store import AuthenticatedUser
from app.main import app
from app.schemas.apps import WebHdpReservationInspectRequest, WebHdpReservationRegisterRequest, WebHdpSessionAdoptRequest, WebHdpSessionCreateRequest
from app.security import get_api_key
from app.services import apps_gateway as gateway


def actor(username, *, admin=False):
    return AuthenticatedUser(user_id=1, username=username, is_admin=admin, invited=True, is_active=True,
                             allowed_partitions=[], allowed_gpu_types=[], max_duration_minutes=30, max_gpu_count=1)


@pytest.fixture
def cluster(monkeypatch, tmp_path):
    now = int(datetime.now(timezone.utc).timestamp())
    job = {"job_id": 9319538, "user_name": "cluster-owner", "user_id": 1042, "job_state": "RUNNING",
           "partition": "gpu", "nodes": "gpu017", "submit_time": now - 120, "start_time": now - 60,
           "end_time": now + 2400, "tres_alloc_str": "cpu=8,mem=64G,node=1,gres/gpu=1,gres/gpu:a100=1"}
    commands = []
    state = {"step": None, "block_execution": None, "remote_guard_busy": False}

    async def command(text, *, timeout):
        commands.append(text)
        if text == "scontrol --json show job 9319538":
            return json.dumps({"jobs": [job], "errors": []}), "", 0
        if text.startswith("umask 077; mkdir -p "):
            return "", "", 0
        if text.startswith("squeue --steps --jobs=9319538 "):
            return f"9319538.2|{state['step']}\n" if state["step"] else "", "", 0
        if text.startswith("flock -n -E 75 ") and "exec srun --jobid=9319538 " in text:
            if state["block_execution"]:
                await state["block_execution"].wait()
            return "success", "", 0
        if text.startswith("flock -n -E 75 ") and "touch " in text:
            return "", "", 75 if state["remote_guard_busy"] else 0
        raise AssertionError(f"Unexpected command: {text}")

    original_settings = gateway.get_settings()
    monkeypatch.setattr(gateway, "get_settings", lambda: original_settings.model_copy(update={
        "hpc_apps_root": "/work/private", "hpc_user": "cluster-owner",
        "webhdp_sessions_registry_path": str(tmp_path / "registry.json"),
    }))
    monkeypatch.setattr(gateway.ssh_manager, "run_command", AsyncMock(side_effect=command))
    monkeypatch.setattr(gateway.auth_store, "get_user_by_username",
                        lambda username: actor("webhdp-service") if username == "webhdp-service" else None)
    return SimpleNamespace(job=job, service=gateway.HpcApplicationGatewayService(), commands=commands,
                           state=state, admin=actor("operator", admin=True), owner=actor("webhdp-service"),
                           other=actor("other-user"), registry=tmp_path / "registry.json")


async def register(cluster):
    return await cluster.service.register_webhdp_reservation(
        WebHdpReservationRegisterRequest(job_id="9319538", owner_username=cluster.owner.username), cluster.admin,
    )


@pytest.mark.asyncio
async def test_ordinary_release_keeps_allocation_registered_until_scheduler_confirms(cluster, monkeypatch):
    now = datetime.now(timezone.utc)
    session = gateway._WebHdpSession(
        session_id="ordinary", partition="gpu", gpu_count=1, gpu_type=None, duration_minutes=30,
        time_limit="00:30:00", job_id="123", remote_session_dir="/tmp/ordinary",
        remote_input_dir="/tmp/ordinary/inputs", remote_output_dir="/tmp/ordinary/outputs",
        cuda_module=None, created_at=now, expires_at=now + timedelta(minutes=30),
        owner_username=cluster.owner.username,
    )
    cluster.service._webhdp_sessions[session.session_id] = session
    cluster.service._save_webhdp_sessions_to_registry(required=True)
    ssh = AsyncMock(side_effect=[("", "unreachable", 1), ("RUNNING|gpu001", "", 0), ("", "", 0)])
    monkeypatch.setattr(gateway.ssh_manager, "run_command", ssh)
    first = await cluster.service.stop_webhdp_session(session.session_id, cluster.owner)
    assert not first.cancelled and cluster.service._webhdp_sessions[session.session_id] is session
    assert len(gateway.HpcApplicationGatewayService()._webhdp_sessions) == 1
    second = await cluster.service.stop_webhdp_session(session.session_id, cluster.owner)
    assert second.cancelled and session.session_id not in cluster.service._webhdp_sessions
    assert len(gateway.HpcApplicationGatewayService()._webhdp_sessions) == 0


@pytest.mark.asyncio
async def test_submit_identity_survives_gateway_restart_and_release(cluster, monkeypatch):
    request_id = uuid4()
    request = WebHdpSessionCreateRequest(request_id=request_id, partition="gpu")
    owner = replace(cluster.owner, allowed_partitions=["gpu"])
    sftp = AsyncMock()
    sftp.__aenter__.return_value = sftp
    sftp.open = Mock(return_value=AsyncMock())
    monkeypatch.setattr(gateway.ssh_manager, "open_sftp", AsyncMock(return_value=sftp))
    scheduler = AsyncMock(side_effect=[("", "", 0), ("12345;cluster", "", 0), ("", "", 0)])
    monkeypatch.setattr(gateway.ssh_manager, "run_command", scheduler)

    session = await cluster.service.create_webhdp_session(request, owner)
    assert session.session_id == str(request_id)
    restarted = gateway.HpcApplicationGatewayService()
    assert await restarted.get_webhdp_session_request(str(request_id), owner) == session
    assert await restarted.get_webhdp_session_request(str(uuid4()), owner) is None
    assert await restarted.create_webhdp_session(request, owner) == session
    with pytest.raises(HTTPException) as forbidden:
        await restarted.get_webhdp_session_request(str(request_id), cluster.other)
    assert forbidden.value.status_code == 403

    assert (await restarted.stop_webhdp_session(str(request_id), owner)).cancelled
    restarted = gateway.HpcApplicationGatewayService()
    assert (await restarted.stop_webhdp_session(str(request_id), owner)).cancelled
    with pytest.raises(HTTPException) as released:
        await restarted.create_webhdp_session(request, owner)
    assert released.value.status_code == 409
    assert sum(call.args[0].startswith("sbatch ") for call in scheduler.call_args_list) == 1


@pytest.mark.asyncio
async def test_unconfirmed_scheduler_intent_cannot_submit_twice(cluster, monkeypatch):
    request_id = uuid4()
    request = WebHdpSessionCreateRequest(request_id=request_id, partition="gpu")
    owner = replace(cluster.owner, allowed_partitions=["gpu"])
    sftp = AsyncMock()
    sftp.__aenter__.return_value = sftp
    sftp.open = Mock(return_value=AsyncMock())
    monkeypatch.setattr(gateway.ssh_manager, "open_sftp", AsyncMock(return_value=sftp))
    scheduler = AsyncMock(side_effect=[("", "", 0), ("", "connection interrupted", 1)])
    monkeypatch.setattr(gateway.ssh_manager, "run_command", scheduler)

    with pytest.raises(HTTPException) as interrupted:
        await cluster.service.create_webhdp_session(request, owner)
    assert interrupted.value.status_code == 500
    restarted = gateway.HpcApplicationGatewayService()
    with pytest.raises(HTTPException) as unconfirmed:
        await restarted.get_webhdp_session_request(str(request_id), owner)
    assert unconfirmed.value.status_code == 409
    with pytest.raises(HTTPException) as duplicate:
        await restarted.create_webhdp_session(request, owner)
    assert duplicate.value.status_code == 409
    assert sum(call.args[0].startswith("sbatch ") for call in scheduler.call_args_list) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change,status", [
    ({"user_name": "someone-else"}, 403),
    ({"job_state": "PENDING"}, 409),
    ({"tres_alloc_str": "cpu=8,mem=64G,node=1"}, 409),
    ({"nodes": "gpu[017-018]"}, 409),
    ({"end_time": 1}, 409),
])
async def test_inspection_only_accepts_owned_running_single_node_gpu_jobs(cluster, change, status):
    cluster.job.update(change)
    request = WebHdpReservationInspectRequest(job_id="9319538")
    with pytest.raises(HTTPException) as denied:
        await cluster.service.inspect_webhdp_reservation(request, cluster.owner)
    assert denied.value.status_code == 403
    assert cluster.commands == []
    with pytest.raises(HTTPException) as invalid:
        await cluster.service.inspect_webhdp_reservation(request, cluster.admin)
    assert invalid.value.status_code == status


@pytest.mark.asyncio
async def test_claims_are_scoped_exclusive_and_private_across_restart(cluster):
    reservation = await register(cluster)
    assert (await register(cluster)).reservation_id == reservation.reservation_id
    assert reservation.status == "available" and reservation.memory_mb == 65536
    assert reservation.started_at.timestamp() == cluster.job["start_time"]
    assert "remote_session_dir" not in reservation.model_dump()
    first = WebHdpSessionAdoptRequest(reservation_id=reservation.reservation_id, claim_id=uuid4())
    second = WebHdpSessionAdoptRequest(reservation_id=reservation.reservation_id, claim_id=uuid4())
    with pytest.raises(HTTPException) as denied:
        await cluster.service.adopt_webhdp_session(first, cluster.other)
    assert denied.value.status_code == 403

    responses = await asyncio.gather(
        cluster.service.adopt_webhdp_session(first, cluster.owner),
        cluster.service.adopt_webhdp_session(second, cluster.owner), return_exceptions=True,
    )
    opened, conflict = responses
    assert opened.externally_managed and opened.reservation_id == reservation.reservation_id
    assert opened.input_dir == opened.remote_session_dir + "/inputs"
    assert opened.output_dir == opened.remote_session_dir + "/outputs"
    assert conflict.status_code == 409
    assert sum(command.startswith("umask 077") for command in cluster.commands) == 1

    restarted = gateway.HpcApplicationGatewayService()
    restored = await restarted.adopt_webhdp_session(first, cluster.owner)
    assert restored.session_id == opened.session_id
    assert (await restarted.get_webhdp_reservation(reservation.reservation_id, cluster.owner)).status == "in_use"
    assert (await restarted.get_webhdp_session_status(opened.session_id, cluster.owner)).scheduler_state == "RUNNING"
    detached = await restarted.detach_webhdp_claim(reservation.reservation_id, str(first.claim_id), cluster.owner)
    assert detached.detached and not detached.cancelled
    assert await restarted.stop_webhdp_session(opened.session_id, cluster.owner) == detached
    with pytest.raises(HTTPException) as old_claim:
        await restarted.adopt_webhdp_session(first, cluster.owner)
    assert old_claim.value.status_code == 409
    fresh = await restarted.adopt_webhdp_session(second, cluster.owner)
    assert fresh.session_id != opened.session_id and fresh.input_dir != opened.input_dir
    assert all("scancel" not in text and "sbatch" not in text for text in cluster.commands)


@pytest.mark.asyncio
async def test_active_gateway_or_scheduler_step_blocks_detach(cluster):
    reservation = await register(cluster)
    claim = WebHdpSessionAdoptRequest(reservation_id=reservation.reservation_id, claim_id=uuid4())
    adopted = await cluster.service.adopt_webhdp_session(claim, cluster.owner)
    session = cluster.service._webhdp_sessions[adopted.session_id]
    cluster.state["block_execution"] = asyncio.Event()
    execution = asyncio.create_task(cluster.service._run_in_webhdp_allocation(session, "true", timeout=30))
    try:
        await asyncio.sleep(0)
        with pytest.raises(HTTPException) as busy:
            await cluster.service.stop_webhdp_session(adopted.session_id, cluster.owner)
        assert busy.value.status_code == 409
    finally:
        cluster.state["block_execution"].set()
        await execution

    cluster.state["step"] = f"webhdp-{adopted.session_id}"
    restarted = gateway.HpcApplicationGatewayService()
    with pytest.raises(HTTPException) as busy_after_restart:
        await restarted.stop_webhdp_session(adopted.session_id, cluster.owner)
    assert busy_after_restart.value.status_code == 409
    cluster.state["step"] = None
    cluster.state["remote_guard_busy"] = True
    with pytest.raises(HTTPException, match="launching"):
        await restarted.stop_webhdp_session(adopted.session_id, cluster.owner)
    cluster.state["remote_guard_busy"] = False
    assert (await restarted.stop_webhdp_session(adopted.session_id, cluster.owner)).detached
    assert all("scancel" not in text for text in cluster.commands)


@pytest.mark.asyncio
async def test_scheduler_identity_drift_blocks_execution_and_pending_claim_can_be_closed(cluster):
    reservation = await register(cluster)
    claim = WebHdpSessionAdoptRequest(reservation_id=reservation.reservation_id, claim_id=uuid4())
    closed = await cluster.service.detach_webhdp_claim(reservation.reservation_id, str(claim.claim_id), cluster.owner)
    assert closed.detached and not closed.session_id
    with pytest.raises(HTTPException, match="already detached"):
        await cluster.service.adopt_webhdp_session(claim, cluster.owner)

    valid = WebHdpSessionAdoptRequest(reservation_id=reservation.reservation_id, claim_id=uuid4())
    adopted = await cluster.service.adopt_webhdp_session(valid, cluster.owner)
    cluster.job["submit_time"] += 1
    facts = await cluster.service.get_webhdp_reservation(reservation.reservation_id, cluster.owner)
    assert facts.status == "unavailable"
    status = await cluster.service.get_webhdp_session_status(adopted.session_id, cluster.owner)
    assert status.scheduler_state != "RUNNING"
    with pytest.raises(HTTPException, match="has changed"):
        await cluster.service._run_in_webhdp_allocation(
            cluster.service._webhdp_sessions[adopted.session_id], "true", timeout=30,
        )
    assert (await cluster.service.stop_webhdp_session(adopted.session_id, cluster.owner)).detached
    await cluster.service.revoke_webhdp_reservation(reservation.reservation_id, cluster.admin)
    assert (await cluster.service.detach_webhdp_claim(reservation.reservation_id, str(valid.claim_id), cluster.owner)).detached
    assert not any("srun --jobid" in text or "scancel" in text for text in cluster.commands)


def test_routes_require_admin_registration_but_service_user_can_claim(cluster, monkeypatch):
    selected = {"actor": cluster.owner}

    async def authenticate(request: Request):
        request.state.current_user = selected["actor"]
        return "test-auth"

    monkeypatch.setitem(app.dependency_overrides, get_api_key, authenticate)
    monkeypatch.setattr("app.routers.apps.hpc_application_service", cluster.service)
    client = TestClient(app)
    base = "/api/apps/webhdp"
    body = {"job_id": "9319538", "owner_username": cluster.owner.username}
    assert client.post(f"{base}/reservations", json=body).status_code == 403
    selected["actor"] = cluster.admin
    assert client.post(f"{base}/reservations/inspect", json={"job_id": "9319538", "node": "gpu017"}).status_code == 422
    response = client.post(f"{base}/reservations", json=body)
    assert response.status_code == 200
    reservation_id = response.json()["reservation_id"]
    selected["actor"] = cluster.owner
    claim_id = str(uuid4())
    held = client.post(f"{base}/sessions/adopt", json={"reservation_id": reservation_id, "claim_id": claim_id})
    assert held.status_code == 200 and held.json()["externally_managed"]
    selected["actor"] = cluster.other
    assert client.get(f"{base}/reservations/{reservation_id}").status_code == 403
    assert client.delete(f"{base}/reservations/{reservation_id}/claims/{claim_id}").status_code == 403
    selected["actor"] = cluster.owner
    result = client.delete(f"{base}/reservations/{reservation_id}/claims/{claim_id}")
    assert result.status_code == 200 and result.json()["detached"] and not result.json()["cancelled"]
    selected["actor"] = cluster.admin
    assert client.delete(f"{base}/reservations/{reservation_id}").status_code == 204


def cpu_profile(model="e4b"):
    return {"model_profile": model, "physical_cores": 16, "memory_mb": 16384 if model == "e4b" else 40960,
            "cpu_constraint": "cpu6248r"}


@pytest.mark.asyncio
async def test_advisory_keyed_submit_hold_script_and_receipt_recovery(cluster, monkeypatch):
    payload = WebHdpSessionCreateRequest(request_id=uuid4(), partition="interactive", gpu_count=0,
                                         purpose="advisory", advisory_resources=cpu_profile())
    owner = replace(cluster.owner, allowed_partitions=["interactive"])
    with pytest.raises(HTTPException, match="disabled"):
        await cluster.service.create_webhdp_session(payload, owner)
    cluster.service._settings = cluster.service._settings.model_copy(update={"webhdp_advisory_runtime_root": "/runtime"})
    sftp = AsyncMock()
    sftp.__aenter__.return_value = sftp
    handle = AsyncMock()
    sftp.open = Mock(return_value=handle)
    monkeypatch.setattr(gateway.ssh_manager, "open_sftp", AsyncMock(return_value=sftp))
    scheduler = AsyncMock(side_effect=[("", "", 0), ("", "disconnected", 1), ("923;draco", "", 0), ("", "", 0)])
    monkeypatch.setattr(gateway.ssh_manager, "run_command", scheduler)
    with pytest.raises(HTTPException, match="confirm"):
        await cluster.service.create_webhdp_session(payload, owner)
    script = handle.__aenter__.return_value.write.call_args.args[0]
    assert "#SBATCH --nodes=1" in script and "#SBATCH --ntasks=1" in script and "#SBATCH --hint=nomultithread" in script
    assert "#SBATCH --cpus-per-task=16" in script and "#SBATCH --mem=16384M" in script
    assert "#SBATCH --constraint=cpu6248r" in script and "--gres" not in script and "module load" not in script
    restarted = gateway.HpcApplicationGatewayService()
    recovered = await restarted.get_webhdp_session_request(str(payload.request_id), owner)
    assert recovered.job_id == "923"
    hold = restarted._webhdp_sessions[recovered.session_id]
    assert hold.advisory_resources == cpu_profile()
    closed = await restarted.cancel_advisory_request(recovered.session_id, owner)
    assert closed.cancelled and closed.job_id == "923"
    commands = [c.args[0] for c in scheduler.call_args_list]
    assert len([c for c in commands if "sbatch --parsable" in c]) == 1
    assert commands[-1] == f"scancel --user=cluster-owner --name=hpc-link-webhdp-{payload.request_id} 923"


@pytest.mark.asyncio
async def test_cancelling_unreceived_advisory_request_prevents_delayed_creation(cluster):
    key = uuid4()
    closed = await cluster.service.cancel_advisory_request(str(key), cluster.owner)
    assert closed.cancelled
    restarted = gateway.HpcApplicationGatewayService()
    restarted._settings = restarted._settings.model_copy(update={"webhdp_advisory_runtime_root": "/runtime"})
    with pytest.raises(HTTPException, match="already released"):
        await restarted.create_webhdp_session(WebHdpSessionCreateRequest(request_id=key, partition="interactive",
            purpose="advisory", gpu_count=0, advisory_resources=cpu_profile()),
            replace(cluster.owner, allowed_partitions=["interactive"]))
    with pytest.raises(HTTPException) as forbidden:
        await restarted.cancel_advisory_request(str(key), cluster.other)
    assert forbidden.value.status_code == 403
    assert not cluster.commands


@pytest.mark.asyncio
async def test_advisory_adoption_checks_actual_physical_affinity_and_memory(cluster, monkeypatch):
    cluster.service._settings = cluster.service._settings.model_copy(update={"webhdp_advisory_runtime_root": "/runtime"})
    cluster.job.update(partition="interactive", nodes="node008", tres_alloc_str="cpu=32,mem=16G,node=1")
    reservation = await register(cluster)
    assert reservation.gpu_count == 0 and reservation.cpus == 32
    with pytest.raises(HTTPException) as wrong_purpose:
        await cluster.service.adopt_webhdp_session(WebHdpSessionAdoptRequest(
            reservation_id=reservation.reservation_id, claim_id=uuid4()), cluster.owner)
    assert wrong_purpose.value.status_code == 422
    claim = {"reservation_id": reservation.reservation_id, "claim_id": uuid4(), "advisory_resources": cpu_profile()}
    with pytest.raises(HTTPException, match="does not fit"):
        await cluster.service.adopt_webhdp_session(WebHdpSessionAdoptRequest(
            **{**claim, "advisory_resources": cpu_profile("26b")}), cluster.owner)
    previous = gateway.ssh_manager.run_command
    affinity = 8
    features = "cpu6248r"
    async def command(text, **options):
        if text.startswith("sinfo "):
            return features, "", 0
        if text.startswith("srun ") and "sched_getaffinity" in text:
            assert "--threads-per-core=1 --cpu-bind=threads" in text
            return str(affinity), "", 0
        return await previous(text, **options)
    monkeypatch.setattr(gateway.ssh_manager, "run_command", command)
    with pytest.raises(HTTPException, match="physical cores"):
        await cluster.service.adopt_webhdp_session(WebHdpSessionAdoptRequest(**claim), cluster.owner)
    features = "other"
    with pytest.raises(HTTPException, match="CPU feature"):
        await cluster.service.adopt_webhdp_session(WebHdpSessionAdoptRequest(**claim), cluster.owner)
    features, affinity = "cpu6248r", 16
    lease = await cluster.service.adopt_webhdp_session(WebHdpSessionAdoptRequest(**claim), cluster.owner)
    assert lease.externally_managed and lease.gpu_count == 0
    assert (await cluster.service.stop_webhdp_session(lease.session_id, cluster.owner)).detached
    assert not any("scancel" in c or "sbatch" in c for c in cluster.commands)
