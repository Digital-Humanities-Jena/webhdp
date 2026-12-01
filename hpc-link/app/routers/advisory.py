"""Constrained metadata proposals inside a caller-owned CPU allocation."""

import json
from pathlib import Path
import shlex

from fastapi import APIRouter, HTTPException, Request

from app.limiter import limiter
from app.security import get_request_user
from app.services.advisory_protocol import SuggestionRequest
from app.services.apps_gateway import hpc_application_service

router = APIRouter(prefix="/apps/webhdp/sessions", tags=["Applications"])
WORKER = (Path(__file__).resolve().parents[1] / "services" / "advisory_worker.py").read_text(encoding="utf-8")


@router.post("/{session_id}/advisory/suggest")
@limiter.limit("30/minute")
async def suggest(request: Request, session_id: str, payload: SuggestionRequest):
    service = hpc_application_service
    actor = get_request_user(request)
    async with service._lock:
        session = service._webhdp_sessions.get(session_id)
    if session is None:
        raise HTTPException(404, "WebHDP allocation not found")
    service._ensure_owner_access(session.owner_username, actor)
    root = service._settings.webhdp_advisory_runtime_root
    if not root:
        raise HTTPException(503, "Advisory inference is not configured on this gateway")
    resources = session.advisory_resources or {}
    if (
        session.gpu_count != 0
        or resources.get("model_profile") != payload.model_profile
        or resources.get("physical_cores") != 16
    ):
        raise HTTPException(409, "A compatible advisory CPU allocation is required")
    status = await service.get_webhdp_session_status(session_id, actor)
    if status.scheduler_state != "RUNNING" or status.status != "running" or status.remaining_seconds < 60:
        raise HTTPException(409, "The advisory allocation is unavailable or expiring")
    budget = min(285, int(status.remaining_seconds) - 15)
    command = shlex.join(
        [
            "flock",
            "-n",
            "-E",
            "75",
            session.remote_session_dir + "/.advisory-worker.lock",
            "timeout",
            "-k",
            "5",
            str(budget),
            "python3",
            "-I",
            "-c",
            WORKER,
            "--root",
            root,
            "--tier",
            payload.model_profile,
            "--profile",
            payload.profile,
            "--seconds",
            str(budget - 5),
        ]
    )
    bodies = payload.requests()
    try:
        stdout, _, code = await service._run_in_webhdp_allocation(
            session, command, timeout=budget + 10, stdin=json.dumps(bodies, ensure_ascii=False)
        )
    except TimeoutError:
        raise HTTPException(504, "The advisory step did not return a confirmed result") from None
    if code == 75:
        raise HTTPException(409, "This allocation is processing another advisory batch")
    if code == 124 and stdout.strip() == "ADVISORY_WORKER_DEADLINE":
        raise HTTPException(504, detail={"code": "advisory_worker_deadline"})
    if code in {124, 137}:
        raise HTTPException(504, "The advisory step did not return a confirmed result")
    if code:
        raise HTTPException(503, "The advisory CPU step failed. Check the provisioned runtime and lease.")
    try:
        result = json.loads(stdout)
    except ValueError:
        result = None
    if not payload.results_match(result, bodies):
        raise HTTPException(502, "The worker returned an invalid source selection")
    return {"results": result}
