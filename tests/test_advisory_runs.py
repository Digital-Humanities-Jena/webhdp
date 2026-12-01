import hashlib
import json
from unittest.mock import Mock

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from database.database import db
from database.models import AdvisoryRow, AdvisoryRun, Session, User, UserMetadata
from middleware import setup_error_handlers
from routes.advisory_routes import advisory_bp
from services import advisory_mapping, advisory_runs
from services.hpc_allocation_service import HpcAllocationService


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("WEBHDP_ADVISORY_MODEL_PROFILES", "e4b,26b")
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'database'}",
                      JWT_SECRET_KEY="test-key-with-at-least-thirty-two-characters",
                      ADVISORY_INTELLIGENCE_ENABLED=True)
    db.init_app(app)
    JWTManager(app)
    setup_error_handlers(app)
    app.register_blueprint(advisory_bp, url_prefix="/api/v1/sessions")
    app.hpc_allocation_service = HpcAllocationService()
    directory = tmp_path / "session"
    uploads = directory / "uploads"
    uploads.mkdir(parents=True)
    sheet = uploads / "metadata.csv"
    sheet.write_text("Deposit,Filename\n42,scan.glb\n43,second.glb\n", encoding="utf-8")
    (uploads / "scan.glb").write_bytes(b"source")
    (uploads / "second.glb").write_bytes(b"second")
    config = tmp_path / "contracts.json"
    contract = {"zenodo-public": {"label": "Zenodo deposits", "sources": [
        {"provider": "zenodo", "id_column": "Deposit", "native_zenodo": True,
         "asset_records": {hashlib.sha256(b"source").hexdigest(): "42"}}]}}
    contract["proposal-only"] = {"label": "Approved deposit columns", "sources": [], "model_columns": ["Deposit"]}
    config.write_text(json.dumps(contract))
    app.config["ADVISORY_CONTRACTS_FILE"] = str(config)
    def lookup(provider, rid):
        if rid == "43":
            raise advisory_mapping.ProviderLookupError("Record is unavailable.")
        return json.dumps({"id": 42, "submitted": True, "metadata": {"title": "Fieldwork", "publication_date": "2012-03-05",
                            "license": {"id": "cc-by-4.0"}, "creators": [{"name": "Fieldwork Group"}],
                            "access_right": "open", "resource_type": {"type": "dataset"},
                            "description": "Catalogued fieldwork."}}).encode()
    monkeypatch.setattr(advisory_mapping, "fetch_public_record", lookup)
    with app.app_context():
        db.create_all()
        users = [User(email=f"researcher{n}@example.org", is_verified=True, password_hash="unused") for n in range(2)]
        db.session.add_all(users)
        db.session.flush()
        project = Session(user_id=users[0].id, session_dir=str(directory))
        db.session.add(project)
        db.session.flush()
        profile = {"file_path": str(sheet), "filename_column": "Filename", "parse_options": {"use_first_row_as_header": True}}
        db.session.add(UserMetadata(session_id=project.id, field_name="msf_profile", field_value=json.dumps(profile)))
        db.session.commit()
        tokens = [{"Authorization": "Bearer " + create_access_token(identity=str(user.id))} for user in users]
        yield app, app.test_client(), f"/api/v1/sessions/{project.id}/advisory", tokens, sheet


def options(key="first", **kw):
    body = {"request_key": key, "contract": "zenodo-public", "profiles": ["zenodo", "crm"], **kw}
    if body.get("model_profile"):
        contract = advisory_runs.contracts().get(body["contract"], {})
        if contract.get("model_columns"):
            body.setdefault("model_policy_sha256", advisory_runs.model_policy_digest(contract))
    return body


@pytest.mark.parametrize("configured", [None, "", "e4b,unknown"])
def test_rules_only_run_and_download_without_a_cpu_service(project, monkeypatch, configured):
    app, client, base, tokens, _ = project
    if configured is None:
        monkeypatch.delenv("WEBHDP_ADVISORY_MODEL_PROFILES")
    else:
        monkeypatch.setenv("WEBHDP_ADVISORY_MODEL_PROFILES", configured)
    monkeypatch.delattr(app, "hpc_allocation_service")
    state = client.get(base, headers=tokens[0])
    assert state.status_code == 200
    assert state.json["data"]["model_profiles"] == [] and not state.json["data"]["can_compute"]
    response = client.post(base + "/runs", headers=tokens[0], json=options(profiles=["zenodo"]))
    assert response.status_code == 202
    run = db.session.get(AdvisoryRun, response.json["data"]["id"])
    advisory_runs.work_once()
    assert run.status == "completed" and run.allocation_id is None
    artifact = client.get(f"{base}/runs/{run.id}/rows/0/zenodo/artifact", headers=tokens[0])
    assert artifact.status_code == 200 and artifact.json["metadata"]["title"] == "Fieldwork"


def test_unavailable_cpu_gateway_preserves_the_same_runs_verified_artifact(project, monkeypatch):
    from pathlib import Path
    from exceptions import APIConnectionError

    app, client, base, tokens, _ = project
    registry_path = Path(app.config["ADVISORY_CONTRACTS_FILE"])
    registry = json.loads(registry_path.read_bytes())
    registry["zenodo-public"]["model_columns"] = ["Deposit"]
    registry_path.write_text(json.dumps(registry))
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service = app.hpc_allocation_service
    service.get_or_create_config().enabled = True
    db.session.commit()
    allocate = Mock(side_effect=APIConnectionError("Gateway unavailable"))
    monkeypatch.setattr(service, "request_allocation", allocate)
    reply = client.post(base + "/runs", headers=tokens[0], json=options(model_profile="e4b"))
    assert reply.status_code == 202
    run = db.session.get(AdvisoryRun, reply.json["data"]["id"])
    advisory_runs.work_once()
    assert run.phase == "inference"
    advisory_runs.work_once()
    allocate.assert_called_once()
    summary = advisory_runs.describe(run)["proposal_summary"]
    assert run.status == "completed" and summary["state"] == "incomplete" and summary["remaining"] > 0
    artifact = client.get(f"{base}/runs/{run.id}/rows/0/zenodo/artifact", headers=tokens[0])
    assert artifact.status_code == 200 and artifact.json["metadata"]["title"] == "Fieldwork"


def test_disabled_and_permissions_enforced_before_work(project):
    app, client, base, tokens, _ = project
    app.config["ADVISORY_INTELLIGENCE_ENABLED"] = False
    assert client.get(base, headers=tokens[0]).status_code == 404
    assert client.post(base + "/runs", headers=tokens[0], json=options()).status_code == 404
    app.config["ADVISORY_INTELLIGENCE_ENABLED"] = True
    assert client.get(base).status_code == 401
    assert client.post(base + "/runs", headers=tokens[1], json=options()).status_code == 404
    assert client.post(base + "/runs", headers=tokens[0], json=options(model_profile="e4b")).status_code == 403
    assert client.post(base + "/runs", headers=tokens[0], json=options(contract="invented")).status_code == 400
    assert client.post(base + "/runs", headers=tokens[0], json=options(url="http://example.org")).status_code == 400
    assert not AdvisoryRun.query.count()


def test_completed_run_is_idempotent_and_export_rechecks_source_and_asset(project, monkeypatch):
    app, client, base, tokens, sheet = project
    headers = tokens[0]
    # The default mode must function with HPC unavailable.
    allocate = Mock(side_effect=AssertionError)
    monkeypatch.setattr(app.hpc_allocation_service, "request_allocation", allocate)
    new = client.post(base + "/runs", headers=headers, json=options())
    assert new.status_code == 202
    run_url = base + "/runs/" + new.json["data"]["id"]
    assert client.post(base + "/runs", headers=headers, json=options()).json["data"]["id"] == new.json["data"]["id"]
    assert client.post(base + "/runs", headers=headers, json=options("another")).status_code == 409
    advisory_runs.work_once()
    advisory_runs.work_once()
    data = client.get(run_url, headers=headers).json["data"]
    assert data["run"]["status"] == "completed" and data["total"] == 2
    assert data["rows"][0]["result"]["asset"]["content_status"] == "sha256_computed"
    coverage = data["run"]["coverage"]["zenodo"]
    assert coverage["local_ready"] == 1 and coverage["held"] == 1 and coverage["verified_fields"] == 7
    assert data["rows"][0]["result"]["profiles"]["zenodo"]["fields"]["title"]["value"] == "Fieldwork"
    assert "content" not in data["rows"][0]["result"]["profiles"]["zenodo"]["artifact"]
    assert data["rows"][1]["result"]["profiles"]["zenodo"]["status"] == "held"
    assert client.get(run_url + "/rows/1/zenodo/artifact", headers=headers).status_code == 404
    assert client.get(run_url + "/rows/0/crm/artifact", headers=headers).status_code == 404
    doc_url = run_url + "/rows/0/zenodo/artifact"
    doc = client.get(doc_url, headers=headers)
    assert doc.json["metadata"]["creators"] == [{"name": "Fieldwork Group"}]
    assert doc.headers["Content-Disposition"].startswith("attachment;")
    assert client.get(doc_url, headers=tokens[1]).status_code == 404
    assert len(client.get(run_url + "/manifest", headers=headers).data.splitlines()) == 3
    assert len(client.get(run_url + "?offset=1&limit=1", headers=headers).json["data"]["rows"]) == 1
    assert client.get(run_url + "?limit=0", headers=headers).status_code == 400
    (sheet.parent / "scan.glb").write_bytes(b"replacement")
    assert client.get(doc_url, headers=headers).status_code == 409
    sheet.write_text(sheet.read_text().replace("42", "44"))
    assert client.get(doc_url, headers=headers).status_code == 409
    assert client.post(base + "/runs", headers=headers, json=options()).status_code == 409
    allocate.assert_not_called()


def test_source_revision_and_cancel_are_terminal(project):
    _, client, base, tokens, sheet = project
    headers = tokens[0]
    run_url = base + "/runs/" + client.post(base + "/runs", headers=headers, json=options()).json["data"]["id"]
    sheet.write_text(sheet.read_text() + "45,third.glb\n")
    advisory_runs.work_once()
    assert client.get(run_url, headers=headers).json["data"]["run"]["status"] == "superseded"
    new = client.post(base + "/runs", headers=headers, json=options("next"))
    url = base + "/runs/" + new.json["data"]["id"]
    assert client.post(url + "/cancel", headers=headers).json["data"]["status"] == "cancelled"
    advisory_runs.work_once()
    assert not AdvisoryRow.query.count()


@pytest.mark.parametrize(("csv", "expected"), [
    ("Deposit,Deposit,Filename\n42,43,scan.glb\n", "failed"),
    ("Deposit,Filename\n42,\n43,\n", "held"),
    ("Deposit,Filename\n42,scan.glb\n43,scan.glb\n", "held"),
    ("Deposit,Filename\n42,../other.glb\n", "held"),
])
def test_ambiguous_sheet_and_asset_ownership(project, csv, expected):
    _, client, base, tokens, sheet = project
    sheet.write_text(csv)
    url = base + "/runs/" + client.post(base + "/runs", headers=tokens[0], json=options()).json["data"]["id"]
    advisory_runs.work_once()
    data = client.get(url, headers=tokens[0]).json["data"]
    if expected == "failed":
        assert data["run"]["status"] == expected
    else:
        assert data["run"]["status"] == "completed"
        assert data["rows"] and all(row["result"]["status"] == expected for row in data["rows"])


def test_worker_resumes_and_preserves_owned_or_borrowed_lease(project, monkeypatch):
    from database.models import HpcAllocation
    from services import advisory_inference
    from services.registry_lock import OperationConflict

    app, client, base, tokens, _ = project
    service = app.hpc_allocation_service
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    config = service.get_or_create_config()
    config.enabled = True
    db.session.commit()
    allocated = []

    def allocate(*, advisory_run_id, user, session_id, purpose, payload):
        # The production allocation service atomically attaches the session's lease.
        run = db.session.get(AdvisoryRun, advisory_run_id)
        owned = run.request_key == "owned"
        lease = HpcAllocation(user_id=user.id, session_id=session_id, purpose=purpose, status="running",
                              requested_partition="interactive", requested_gpu_count=0,
                              advisory_resources_json=json.dumps({"created_for_run": run.id} if owned else {}))
        db.session.add(lease)
        db.session.flush()
        run.allocation_id = lease.id
        db.session.commit()
        allocated.append(lease.id)

    def simulate_model(lease, *, model_profile, profile, rows):
        assert lease.purpose == "advisory" and profile == "zenodo" and model_profile == "e4b"
        assert all([field["label"] for field in row["fields"]] == ["Deposit"] for row in rows)
        choice = "F1" if len(allocated) == 1 else "REVIEW"
        return [{"selections": {target: choice for target in row["targets"]}} for row in rows]

    releases = []
    def release(lease, *, protect_running):
        assert protect_running
        releases.append(lease.id)
        if len(releases) == 1:
            raise OperationConflict("Cancellation receipt is pending.")
        lease.status = "released"
        db.session.commit()

    monkeypatch.setattr(advisory_inference, "suggest_batch", simulate_model)
    monkeypatch.setattr(service, "request_allocation", allocate)
    monkeypatch.setattr(service, "get_active_for_session", lambda *a, **k: db.session.get(HpcAllocation, allocated[-1]))
    monkeypatch.setattr(service, "release", release)
    for key in ("owned", "borrowed"):
        new = client.post(base + "/runs", headers=tokens[0], json=options(key, contract="proposal-only", profiles=["zenodo"], model_profile="e4b"))
        assert new.status_code == 202
        run_id = new.json["data"]["id"]
        advisory_runs.work_once()
        assert db.session.get(AdvisoryRun, run_id).phase == "inference"
        db.session.remove()  # A replacement worker starts with no in-memory state.
        advisory_runs.work_once()
        advisory_runs.work_once()
        assert db.session.get(AdvisoryRun, run_id).status == "completed"
        assert db.session.get(AdvisoryRun, run_id).cleanup_pending == (key == "owned")
        advisory_runs.work_once()
        run = db.session.get(AdvisoryRun, run_id)
        assert not run.cleanup_pending
        expected = {"state": "completed", "eligible": 8, "suggested": 8, "abstained": 0, "skipped": 0, "policy_held": 0, "remaining": 0}
        if key == "borrowed":
            expected.update(state="abstained", suggested=0, abstained=8)
        assert advisory_runs.describe(run)["proposal_summary"] == expected
        # The same evidence remains reportable for runs predating aggregate counters.
        run.coverage = {p: v for p, v in run.coverage.items() if not p.startswith("_")}
        db.session.commit()
        assert advisory_runs.describe(run)["proposal_summary"] == expected
        for row in AdvisoryRow.query.filter_by(run_id=run_id):
            assert row.result["profiles"]["zenodo"]["status"] == "held"
            assert row.proposals["zenodo"]["selections"]["title"] == ("F1" if key == "owned" else "REVIEW")
        assert db.session.get(HpcAllocation, run.allocation_id).status == ("released" if key == "owned" else "running")
    assert releases == [allocated[0], allocated[0]]


def test_cancel_after_model_response_wins_the_checkpoint(project, monkeypatch):
    from services import advisory_inference
    from database.models import HpcAllocation
    app, client, base, tokens, _ = project
    service = app.hpc_allocation_service
    actor = User.query.first()
    actor.set_capabilities(["hpc_link_access"])
    service.get_or_create_config().enabled = True
    db.session.commit()
    response = client.post(base + "/runs", headers=tokens[0], json=options(contract="proposal-only", model_profile="e4b"))
    run = db.session.get(AdvisoryRun, response.json["data"]["id"])
    advisory_runs.work_once()
    lease = HpcAllocation(session_id=run.session_id, user_id=run.user_id, purpose="advisory", requested_gpu_count=0,
                          requested_partition="interactive", status="running")
    db.session.add(lease)
    db.session.flush()
    run.allocation_id = lease.id
    db.session.commit()
    def cancel_during_compute(*args, **kwargs):
        advisory_runs.cancel(run)
        return [{"selections": {}} for _ in kwargs["rows"]]
    monkeypatch.setattr(service, "get_active_for_session", lambda *a, **k: lease)
    monkeypatch.setattr(advisory_inference, "suggest_batch", cancel_during_compute)
    advisory_runs.work_once()
    assert run.status == "cancelled"
    assert all(not row.proposals for row in AdvisoryRow.query)
    assert lease.status == "running"


def test_revoke_access_before_work(project):
    _, client, base, tokens, _ = project
    run = client.post(base + "/runs", headers=tokens[0], json=options()).json["data"]
    actor = User.query.order_by(User.id).first()
    actor.force_password_change = True
    db.session.commit()
    advisory_runs.work_once()
    assert db.session.get(AdvisoryRun, run["id"]).status == "failed"
    assert not AdvisoryRow.query.count()


def test_oversized_approved_values_finish_without_allocating(project, monkeypatch):
    app, client, base, tokens, sheet = project
    service = app.hpc_allocation_service
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service.get_or_create_config().enabled = True
    db.session.commit()
    sheet.write_text("Note,Filename,Deposit\nprivate field,scan.glb," + "x" * 1001 + "\n")
    allocate = Mock(side_effect=AssertionError)
    monkeypatch.setattr(service, "request_allocation", allocate)
    resp = client.post(base + "/runs", headers=tokens[0], json=options(contract="proposal-only", profiles=["crm"], model_profile="e4b"))
    assert resp.status_code == 202
    for _ in range(3):
        advisory_runs.work_once()
    run = db.session.get(AdvisoryRun, resp.json["data"]["id"])
    assert run.status == "completed" and not run.cleanup_pending
    record = AdvisoryRow.query.one()
    assert record.proposals["crm"]["status"] == "skipped"
    assert advisory_runs.describe(run)["proposal_summary"] == {
        "state": "skipped", "eligible": 4, "skipped": 4, "suggested": 0, "abstained": 0, "policy_held": 0, "remaining": 0}
    assert record.result["profiles"]["crm"]["status"] == "held"
    allocate.assert_not_called()


def test_site_can_enable_only_deterministic_mapping(project, monkeypatch):
    app, client, base, tokens, _ = project
    monkeypatch.setenv("WEBHDP_ADVISORY_MODEL_PROFILES", "")
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    app.hpc_allocation_service.get_or_create_config().enabled = True
    db.session.commit()
    overview = client.get(base, headers=tokens[0]).json["data"]
    assert overview["model_profiles"] == [] and not overview["can_compute"]
    assert client.post(base + "/runs", headers=tokens[0], json=options(model_profile="26b")).status_code in (400, 403)
    assert client.post(base + "/runs", headers=tokens[0], json=options()).status_code == 202


def test_manager_of_another_session_can_map_but_cannot_request_cpu(project):
    from database.models import UserRole
    app, client, base, tokens, _ = project
    manager = User.query.order_by(User.id.desc()).first()
    manager.role = UserRole.ADMIN
    app.hpc_allocation_service.get_or_create_config().enabled = True
    db.session.commit()
    overview = client.get(base, headers=tokens[1]).json["data"]
    assert overview["can_manage"] and not overview["can_compute"]
    assert client.post(base + "/runs", headers=tokens[1], json=options(model_profile="e4b")).status_code == 403
    assert client.post(base + "/runs", headers=tokens[1], json=options()).status_code == 202


@pytest.mark.parametrize("sweep_during_call", [False, True])
def test_borrowed_grant_revoked_during_batch_discards_reply_and_detaches(project, monkeypatch, sweep_during_call):
    from datetime import datetime, timedelta
    from uuid import uuid4
    from database.models import HpcAllocation, HpcReservation, HpcReservationGrant
    from services import advisory_inference
    from services.hpc_allocation_service import advisory_resources

    app, client, base, tokens, _ = project
    service = app.hpc_allocation_service
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    config = service.get_or_create_config()
    config.enabled = True
    config.base_url = "https://gateway.invalid"
    db.session.commit()
    response = client.post(base + "/runs", headers=tokens[0], json=options(contract="proposal-only", model_profile="e4b"))
    run = db.session.get(AdvisoryRun, response.json["data"]["id"])
    advisory_runs.work_once()
    expires = datetime.utcnow() + timedelta(minutes=20)
    grant = HpcReservation(gateway_reservation_id=str(uuid4()), gateway_url=config.base_url, label="CPU hold",
                           scheduler_json="{}", expires_at=expires, created_by_id=actor.id)
    grant.grants.append(HpcReservationGrant(user_id=actor.id))
    lease = HpcAllocation(session_id=run.session_id, user_id=actor.id, reservation=grant, purpose="advisory",
                          requested_partition="interactive", requested_gpu_count=0, status="running",
                          remote_session_id="remote", expires_at=expires,
                          advisory_resources_json=json.dumps(advisory_resources("e4b")))
    db.session.add(lease)
    db.session.flush()
    run.allocation_id = lease.id
    db.session.commit()
    def revoke(*args, **kwargs):
        grant.enabled = False
        db.session.commit()
        if sweep_during_call:
            service.process_queue(cleanup_only=True)
        return [{"selections": {}} for _ in kwargs["rows"]]

    model = Mock(side_effect=revoke)
    monkeypatch.setattr(advisory_inference, "suggest_batch", model)
    gateway = Mock()
    gateway.delete.return_value = {"detached": True, "cancelled": False}
    monkeypatch.setattr(service, "client", lambda *a: gateway)
    advisory_runs.work_once()
    advisory_runs.work_once()
    assert run.status == "completed" and "CPU proposals unavailable" in run.message
    summary = advisory_runs.describe(run)["proposal_summary"]
    assert summary["state"] == "incomplete" and summary["remaining"] == summary["eligible"] > 0
    assert all(not row.proposals for row in AdvisoryRow.query)
    model.assert_called_once()
    service.process_queue(cleanup_only=True)
    assert lease.status == "released"
    gateway.delete.assert_called_once_with(f"/api/apps/webhdp/reservations/{grant.gateway_reservation_id}/claims/{lease.public_id}", timeout=20)

def test_download_rechecks_catalogue_facts_and_preserves_history_on_outage(project, monkeypatch):
    _, client, base, tokens, _ = project
    headers = tokens[0]
    lookup = advisory_mapping.fetch_public_record
    response = client.post(base + "/runs", headers=headers, json=options(profiles=["zenodo"]))
    run_url = base + "/runs/" + response.json["data"]["id"]
    advisory_runs.work_once()
    url = run_url + "/rows/0/zenodo/artifact"
    stored = client.get(url, headers=headers)
    original = json.loads(lookup("zenodo", "42"))

    def replace_body(data):
        monkeypatch.setattr(advisory_mapping, "fetch_public_record", lambda *_: json.dumps(data, indent=2).encode())

    replace_body({**original, "stats": {"downloads": 12}})
    refreshed = client.get(url, headers=headers)
    assert refreshed.status_code == 200 and refreshed.data == stored.data
    for changes in ({"license": {"id": "cc-by-nc-4.0"}}, {"access_right": "restricted"}, {"title": "Amended title"}):
        replace_body({**original, "metadata": {**original["metadata"], **changes}})
        assert client.get(url, headers=headers).status_code == 409
    replace_body({**original, "submitted": False})
    assert client.get(url, headers=headers).status_code == 409
    monkeypatch.setattr(advisory_mapping, "fetch_public_record",
                        Mock(side_effect=advisory_mapping.ProviderLookupError("Catalogue temporarily unavailable.")))
    assert client.get(url, headers=headers).status_code == 409
    assert client.get(run_url + "/manifest", headers=headers).status_code == 200
    replace_body(original)
    assert client.get(url, headers=headers).data == stored.data


def test_legacy_file_evidence_is_inspectable_and_requires_a_new_run(project):
    _, client, base, tokens, _ = project
    headers = tokens[0]
    response = client.post(base + "/runs", headers=headers, json=options(profiles=["zenodo"]))
    run_id = response.json["data"]["id"]
    advisory_runs.work_once()
    row = db.session.get(AdvisoryRow, (run_id, 0))
    historic = json.loads(json.dumps(row.result))
    for field in historic["profiles"]["zenodo"]["fields"].values():
        del field["evidence"]["asset_link"]
    row.result = historic
    db.session.commit()
    run_url = base + "/runs/" + run_id
    assert client.get(run_url + "/manifest", headers=headers).status_code == 200
    assert client.get(run_url + "/rows/0/zenodo/artifact", headers=headers).status_code == 409


def test_catalogue_only_download_confirms_facts_without_asset_bindings(project):
    _, client, base, tokens, sheet = project
    profile = UserMetadata.query.filter_by(field_name="msf_profile").one()
    config = json.loads(profile.field_value)
    config.pop("filename_column")
    profile.field_value = json.dumps(config)
    db.session.commit()
    sheet.write_text("Deposit\n42\n")
    response = client.post(base + "/runs", headers=tokens[0], json=options(profiles=["zenodo"]))
    run_url = base + "/runs/" + response.json["data"]["id"]
    advisory_runs.work_once()
    assert client.get(run_url + "/rows/0/zenodo/artifact", headers=tokens[0]).status_code == 200
    row = client.get(run_url, headers=tokens[0]).json["data"]["rows"][0]
    assert not row["asset"] and "asset_link" not in row["result"]["profiles"]["zenodo"]["fields"]["title"]["evidence"]


def test_cpu_sharing_requires_installed_column_policy(project, monkeypatch):
    app, client, base, tokens, _ = project
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service = app.hpc_allocation_service
    service.get_or_create_config().enabled = True
    db.session.commit()
    allocate = Mock(side_effect=AssertionError)
    monkeypatch.setattr(service, "request_allocation", allocate)
    for name in ("unbound", "zenodo-public"):
        response = client.post(base + "/runs", headers=tokens[0], json=options(contract=name, model_profile="e4b"))
        assert response.status_code == 400
    assert not AdvisoryRun.query.count()
    assert advisory_runs.request_batch(["Private note", "Deposit", "Place"], ["internal", "42", ""],
                                      ["title"], {"Deposit", "Place"})["fields"] == [
        {"id": "F2", "label": "Deposit", "value": "42"}]
    overview = client.get(base, headers=tokens[0]).json["data"]
    assert {c["id"]: c["model_columns"] for c in overview["contracts"]} == {
        "unbound": [], "zenodo-public": [], "proposal-only": ["Deposit"]}
    allocate.assert_not_called()


def test_large_worksheet_reuses_decoding_but_rechecks_revision(project, monkeypatch):
    app, client, base, tokens, sheet = project
    sheet.write_text("Deposit,Title,Filename\n" + "42,Test,\n" * 75)
    parse = Mock(wraps=advisory_runs.worksheet)
    monkeypatch.setattr(advisory_runs, "worksheet", parse)
    url = base + "/runs/" + client.post(base + "/runs", headers=tokens[0], json=options(
        contract="unbound", profiles=["edm"])).json["data"]["id"]
    assert advisory_runs.work_once()
    for _ in range(10):
        advisory_runs.work_once(mapping_only=True)
        if client.get(url, headers=tokens[0]).json["data"]["run"]["status"] == "completed":
            break
    data = client.get(url, headers=tokens[0]).json["data"]["run"]
    assert data["status"] == "completed" and data["processed_rows"] == 75
    assert data["mapping_outcomes"] == {"local_ready": 0, "partial": 0, "held": 75}
    assert data["proposal_summary"] == {"state": "not_requested"}
    assert parse.call_count == 1 and not app.extensions.get("advisory_worksheets")

    new_url = base + "/runs/" + client.post(base + "/runs", headers=tokens[0], json=options(
        "changed", contract="unbound", profiles=["edm"])).json["data"]["id"]
    advisory_runs.work_once()
    sheet.write_text("Deposit,Title,Filename\n42,Revised,\n")
    advisory_runs.work_once()
    assert client.get(new_url, headers=tokens[0]).json["data"]["run"]["status"] == "superseded"

def test_wrong_populated_catalogue_id_cannot_describe_a_registered_asset(project, monkeypatch):
    _, client, base, tokens, sheet = project
    # The identical catalogue metadata resolves under a different, genuinely published ID.
    other = json.loads(advisory_mapping.fetch_public_record("zenodo", "42"))
    other["id"] = 43
    replacement = Mock(return_value=json.dumps(other).encode())
    monkeypatch.setattr(advisory_mapping, "fetch_public_record", replacement)
    sheet.write_text("Deposit,Filename\n43,scan.glb\n")
    response = client.post(base + "/runs", headers=tokens[0], json=options(profiles=["zenodo"]))
    run_url = base + "/runs/" + response.json["data"]["id"]
    advisory_runs.work_once()
    row = client.get(run_url, headers=tokens[0]).json["data"]["rows"][0]
    assert row["result"]["profiles"]["zenodo"]["status"] == "held"
    assert client.get(run_url + "/rows/0/zenodo/artifact", headers=tokens[0]).status_code == 404
    replacement.assert_called_once_with("zenodo", "43")


def test_changed_sharing_policy_during_allocation_prevents_cpu_transfer(project, monkeypatch):
    from pathlib import Path
    from database.models import HpcAllocation
    from services import advisory_inference

    app, client, base, tokens, _ = project
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service = app.hpc_allocation_service
    service.get_or_create_config().enabled = True
    db.session.commit()
    run_id = client.post(base + "/runs", headers=tokens[0], json=options(
        contract="proposal-only", profiles=["crm"], model_profile="e4b")).json["data"]["id"]
    advisory_runs.work_once()
    def allocate(*, advisory_run_id, user, session_id, purpose, payload):
        run = db.session.get(AdvisoryRun, advisory_run_id)
        lease = HpcAllocation(user_id=user.id, session_id=session_id, purpose=purpose, status="running",
                              requested_partition="interactive", requested_gpu_count=0)
        db.session.add(lease)
        db.session.flush()
        run.allocation_id = lease.id
        db.session.commit()
        path = Path(app.config["ADVISORY_CONTRACTS_FILE"])
        registry = json.loads(path.read_text())
        registry["proposal-only"]["model_columns"] = []
        path.write_text(json.dumps(registry))

    monkeypatch.setattr(service, "request_allocation", allocate)
    send = Mock(side_effect=AssertionError)
    monkeypatch.setattr(advisory_inference, "suggest_batch", send)
    advisory_runs.work_once()
    assert db.session.get(AdvisoryRun, run_id).status == "superseded"
    send.assert_not_called()


def test_contract_can_hold_roles_without_calling_the_gateway(project, monkeypatch):
    from pathlib import Path
    from services.advisory_inference import SUPPORTED_TARGETS
    app, client, base, tokens, _ = project
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service = app.hpc_allocation_service
    service.get_or_create_config().enabled = True
    db.session.commit()
    path = Path(app.config["ADVISORY_CONTRACTS_FILE"])
    registry = json.loads(path.read_text())
    registry["proposal-only"]["model_target_columns"] = {f"crm.{k}": [] for k in SUPPORTED_TARGETS["crm"]}
    path.write_text(json.dumps(registry))
    allocate = Mock(side_effect=AssertionError)
    monkeypatch.setattr(service, "request_allocation", allocate)
    run_id = client.post(base + "/runs", headers=tokens[0], json=options(
        contract="proposal-only", profiles=["crm"], model_profile="e4b")).json["data"]["id"]
    for _ in range(3):
        advisory_runs.work_once()
    run = advisory_runs.describe(db.session.get(AdvisoryRun, run_id))
    assert run["proposal_summary"] == {"state": "policy_held", "eligible": 8, "policy_held": 8,
                                       "suggested": 0, "abstained": 0, "skipped": 0, "remaining": 0}
    row = db.session.get(AdvisoryRow, (run_id, 0))
    assert row.proposals["crm"]["status"] == "policy_held"
    assert "model_selections" not in row.proposals["crm"]
    allocate.assert_not_called()


def test_mixed_subject_proposal_keeps_raw_reply_and_shares_only_relevant_columns(project, monkeypatch):
    from pathlib import Path
    from database.models import HpcAllocation
    from services import advisory_inference

    app, client, base, tokens, sheet = project
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service = app.hpc_allocation_service
    service.get_or_create_config().enabled = True
    db.session.commit()
    sheet.write_text('Deposit,Accession,Unused public column,Internal note,Filename\n42,A-7,unused,private,scan.glb\n')
    path = Path(app.config["ADVISORY_CONTRACTS_FILE"])
    registry = json.loads(path.read_text())
    registry["proposal-only"].update(model_columns=["Deposit", "Accession", "Unused public column"],
                                     model_target_columns={"crm.preferred_identifier": ["Accession"],
                                                           "crm.production_timespan": ["Deposit"],
                                                           "crm.object_type": ["Deposit"], "crm.production_place": []})
    path.write_text(json.dumps(registry))
    run_id = client.post(base + "/runs", headers=tokens[0], json=options(
        contract="proposal-only", profiles=["crm"], model_profile="e4b")).json["data"]["id"]
    advisory_runs.work_once()
    run = db.session.get(AdvisoryRun, run_id)
    lease = HpcAllocation(user_id=actor.id, session_id=run.session_id, purpose="advisory", status="running",
                          requested_partition="interactive", requested_gpu_count=0)
    db.session.add(lease)
    db.session.flush()
    run.allocation_id = lease.id
    db.session.commit()
    monkeypatch.setattr(service, "get_active_for_session", lambda *a, **k: lease)
    raw = {"preferred_identifier": "F1", "production_timespan": "F1", "object_type": "REVIEW", "production_place": "F2"}
    def infer(lease, *, model_profile, profile, rows):
        assert len(rows) == 1
        assert rows[0]["fields"] == [{"id": "F1", "label": "Deposit", "value": "42"},
                                      {"id": "F2", "label": "Accession", "value": "A-7"}]
        return [{"selections": raw, "prompt_sha256": "a" * 64}]
    monkeypatch.setattr(advisory_inference, "suggest_batch", infer)
    advisory_runs.work_once()
    advisory_runs.work_once()
    assert advisory_runs.describe(run)["proposal_summary"] == {
        "state": "completed", "eligible": 4, "suggested": 1, "abstained": 1, "policy_held": 2, "skipped": 0, "remaining": 0}
    row = db.session.get(AdvisoryRow, (run.id, 0))
    assert row.result["profiles"]["crm"]["status"] == "held"
    outcome = row.proposals["crm"]
    assert outcome["model_selections"] == raw and outcome["prompt_sha256"] == "a" * 64
    assert outcome["sources"]["F1"]["column"] == "Deposit"
    assert outcome["selections"] == {**raw, "preferred_identifier": "REVIEW", "production_place": "REVIEW"}
    assert outcome["policy_holds"]["preferred_identifier"]["model_selection"] == "F1"


def test_unregistered_assets_are_located_without_reading_payload_bytes(project, monkeypatch):
    _, client, base, tokens, _ = project
    read = Mock(side_effect=AssertionError)
    monkeypatch.setattr(hashlib, "file_digest", read)
    run_id = client.post(base + "/runs", headers=tokens[0], json=options(
        contract="unbound", profiles=["crm"])).json["data"]["id"]
    advisory_runs.work_once()
    row = db.session.get(AdvisoryRow, (run_id, 0))
    assert row.result["asset"]["content_status"] == "located_unhashed"
    assert row.result["asset"]["relative_path"] == "scan.glb" and "sha256" not in row.result["asset"]
    assert row.result["profiles"]["crm"]["status"] == "held"
    assert client.get(base + f"/runs/{run_id}/rows/0/crm/artifact", headers=tokens[0]).status_code == 404
    read.assert_not_called()

def test_cpu_requests_require_current_reviewed_policy_but_retries_return_existing_run(project):
    from pathlib import Path
    app, client, base, tokens, _ = project
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    app.hpc_allocation_service.get_or_create_config().enabled = True
    db.session.commit()
    body = options("consent", contract="proposal-only", profiles=["crm"], model_profile="e4b")
    contract = next(c for c in client.get(base, headers=tokens[0]).json["data"]["contracts"] if c["id"] == body["contract"])
    assert contract["model_policy_sha256"] == body["model_policy_sha256"]
    missing = {k: v for k, v in body.items() if k != "model_policy_sha256"}
    assert client.post(base + "/runs", headers=tokens[0], json=missing).status_code == 400
    assert client.post(base + "/runs", headers=tokens[0], json={**body, "model_policy_sha256": "stale"}).status_code == 409
    create = client.post(base + "/runs", headers=tokens[0], json=body)
    assert create.status_code == 202
    replay = client.post(base + "/runs", headers=tokens[0], json=missing)
    assert replay.status_code == 202 and create.json["data"]["id"] == replay.json["data"]["id"]
    path = Path(app.config["ADVISORY_CONTRACTS_FILE"])
    registry = json.loads(path.read_text())
    registry["proposal-only"]["model_columns"].append("New column")
    path.write_text(json.dumps(registry))
    assert client.post(base + "/runs", headers=tokens[0], json=body).status_code == 409
    assert client.post(base + "/runs", headers=tokens[0], json={**body, "request_key": "new"}).status_code == 409


@pytest.mark.parametrize("change_kind", ["new_symlink_alias", "new_registered_alias", "changed_content"])
def test_wide_worksheet_rechecks_file_claim_after_catalogue_lookup(project, monkeypatch, change_kind):
    from pathlib import Path
    from database.models import File
    app, client, base, tokens, sheet = project
    names = [f"dir-{i}/asset.bin" for i in range(20)]
    for name in names:
        (sheet.parent / name).parent.mkdir()
    registry = Path(app.config["ADVISORY_CONTRACTS_FILE"])
    contracts = json.loads(registry.read_bytes())
    contracts["zenodo-public"]["sources"][0]["asset_records"][hashlib.sha256(b"second").hexdigest()] = "42"
    registry.write_text(json.dumps(contracts))
    sheet.write_text("Deposit,Filename\n42,scan.glb\n42,second.glb\n" + "".join("," + name + "\n" for name in names))
    primary = sheet.parent / "scan.glb"
    original = advisory_mapping.fetch_public_record
    project_id = Session.query.one().id

    def change_during_lookup(provider, rid):
        if change_kind == "new_symlink_alias":
            (sheet.parent / names[-1]).symlink_to(primary)
        elif change_kind == "new_registered_alias":
            db.session.add(File(session_id=project_id, filename=names[-1], path=str(primary)))
            db.session.commit()
        else:
            primary.write_bytes(b"changed")
        return original(provider, rid)

    monkeypatch.setattr(advisory_mapping, "fetch_public_record", change_during_lookup)
    response = client.post(base + "/runs", headers=tokens[0], json=options(profiles=["zenodo"]))
    url = base + "/runs/" + response.json["data"]["id"]
    advisory_runs.work_once()
    first = client.get(url + "?limit=1", headers=tokens[0]).json["data"]["rows"][0]
    assert first["result"]["profiles"]["zenodo"]["status"] == "held"
    assert client.get(url + "/rows/0/zenodo/artifact", headers=tokens[0]).status_code == 404
    second = client.get(url + "?offset=1&limit=1", headers=tokens[0]).json["data"]["rows"][0]
    assert second["result"]["profiles"]["zenodo"]["status"] == "local_ready"


@pytest.mark.parametrize("failure", ["confirmed", "ambiguous", "expired"])
def test_worker_deadline_keeps_checkpoints_and_only_recovers_on_the_same_lease(project, monkeypatch, failure):
    from database.models import HpcAllocation
    from services.advisory_inference import MODELS
    from services.hpc_link_client import HpcLinkClient
    from types import SimpleNamespace

    app, client, base, tokens, sheet = project
    service = app.hpc_allocation_service
    actor = User.query.order_by(User.id).first()
    actor.set_capabilities(["hpc_link_access"])
    service.get_or_create_config().enabled = True
    sheet.write_text("Deposit\n" + "".join(f"{n}\n" for n in range(18)))
    metadata = UserMetadata.query.filter_by(field_name="msf_profile").one()
    metadata.field_value = json.dumps({"file_path": str(sheet), "parse_options": {"use_first_row_as_header": True}})
    db.session.commit()
    new = client.post(base + "/runs", headers=tokens[0],
                      json=options(contract="proposal-only", profiles=["zenodo"], model_profile="e4b"))
    assert new.status_code == 202
    run = db.session.get(AdvisoryRun, new.json["data"]["id"])
    advisory_runs.work_once()
    lease = HpcAllocation(user_id=actor.id, session_id=run.session_id, purpose="advisory", status="running",
                          remote_session_id="remote", requested_partition="interactive", requested_gpu_count=0,
                          advisory_resources_json=json.dumps({"model_profile":"e4b"}))
    db.session.add(lease)
    db.session.flush()
    run.allocation_id = lease.id
    db.session.commit()
    batches = []
    def active(*args, min_remaining_seconds=0, **kwargs):
        if failure == "expired" and len(batches) >= 2 and min_remaining_seconds:
            return None
        return lease
    monkeypatch.setattr(service, "get_active_for_session", active)
    monkeypatch.setattr(service, "_reservation_client", lambda _: HpcLinkClient(base_url="https://gateway.invalid"))
    new_allocation = Mock(side_effect=AssertionError("A deadline must not create another lease"))
    monkeypatch.setattr(service, "request_allocation", new_allocation)

    def transport(**kwargs):
        rows = kwargs["json"]["rows"]
        ids = [int(row["fields"][0]["value"]) for row in rows]
        batches.append(ids)
        if 8 in ids:
            error = ({"detail": "Gateway timed out"} if failure == "ambiguous"
                     else {"detail": {"code": "advisory_worker_deadline"}})
            return SimpleNamespace(status_code=504, json=lambda:error)
        replies = [dict(profile="zenodo", model_profile="e4b", model_sha256=MODELS["e4b"], runtime_sha256="a"*64,
                        prompt_sha256="b"*64, selections={target:"F1" for target in body["targets"]}) for body in rows]
        return SimpleNamespace(status_code=200, content=b"json", json=lambda:{"results":replies})

    monkeypatch.setattr("services.hpc_link_client.requests.request", transport)
    advisory_runs.work_once()
    checkpoint = [dict(row.proposals) for row in AdvisoryRow.query.filter_by(run_id=run.id).order_by(AdvisoryRow.position).limit(8)]
    assert len(checkpoint) == 8 and all("zenodo" in row for row in checkpoint)
    for _ in range(24):
        advisory_runs.work_once()
        if run.status == "completed":
            break
    assert run.status == "completed" and run.allocation_id == lease.id
    new_allocation.assert_not_called()
    rows = AdvisoryRow.query.filter_by(run_id=run.id).order_by(AdvisoryRow.position).all()
    assert [r.proposals for r in rows[:8]] == checkpoint
    summary = advisory_runs.describe(run)["proposal_summary"]
    if failure == "confirmed":
        assert list(map(len,batches[:5])) == [8,8,4,2,1]
        assert [ids[0] for ids in batches[5:]] == list(range(9,18))
        assert summary["confirmed_deadlines"] == 4 and summary["batch_limit"] == 1
        assert summary["skipped"] == 4 and summary["remaining"] == 0
        assert "deadline" in rows[8].proposals["zenodo"]["reason"]
        assert all(not row.proposal_pending for row in rows)
    else:
        assert len(batches) == 2 and summary["remaining"] == 40
        assert all(row.proposal_pending and not row.proposals for row in rows[8:])
        assert summary.get("confirmed_deadlines", 0) == int(failure == "expired")
