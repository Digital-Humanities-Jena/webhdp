"""Local mapping runs and their session-scoped evidence."""
import hashlib
import json
from threading import Event

import click
from flask import Blueprint, Response, current_app, request, stream_with_context
from flask_jwt_extended import jwt_required
from sqlalchemy.exc import SQLAlchemyError

from api_utils import APIResponse
from database.database import db
from database.models import AdvisoryRow, AdvisoryRun
from exceptions import ResourceNotFoundError, ValidationError
from routes.access_helpers import get_session_with_permission
from services import advisory_mapping, advisory_runs
from services.advisory_inputs import PROFILES, asset_index, contracts, worksheet
from services.maintenance_service import maintenance_status
from services.registry_lock import OperationConflict
from services.session_access_service import can_manage_session, is_session_mutable, is_session_owner

advisory_bp = Blueprint("advisory", __name__, cli_group="advisory")
BASE = "/<int:session_id>/advisory"


@advisory_bp.before_request
def require_enabled():
    if not current_app.config.get("ADVISORY_INTELLIGENCE_ENABLED"):
        return APIResponse.not_found()


def session_run(session_id, run_id):
    run = AdvisoryRun.query.filter_by(id=run_id, session_id=session_id).first()
    if not run:
        raise ResourceNotFoundError("Advisory run not found.")
    return run


def evidence(row):
    # Downloads are independently checked against the current source, contract and asset.
    result = {**row.result, "profiles": {}}
    asset = result.get("asset")
    if asset and asset.get("sha256"):
        result["asset"] = {**asset, "content_status": "sha256_computed"}
    for profile, entry in row.result["profiles"].items():
        result["profiles"][profile] = {k: v for k, v in entry.items() if k != "artifact"}
        if entry.get("artifact"):
            result["profiles"][profile]["artifact"] = {k: v for k, v in entry["artifact"].items() if k != "content"}
    return {"position": row.position, "asset": row.asset, "result": result, "proposals": row.proposals or {}}


@advisory_bp.get(BASE)
@jwt_required()
def overview(session_id):
    session, user, error = get_session_with_permission(session_id)
    if error:
        return error
    from services.hpc_allocation_service import advisory_model_profiles
    model_profiles = advisory_model_profiles()
    can_manage = can_manage_session(session, user) and is_session_mutable(session)
    can_compute = False
    if model_profiles and can_manage and is_session_owner(session, user):
        service = current_app.hpc_allocation_service
        can_compute = bool(service.get_or_create_config().enabled and service.user_can_allocate(user, purpose="advisory"))
    recent = AdvisoryRun.query.filter_by(session_id=session_id).order_by(AdvisoryRun.created_at.desc()).limit(20)
    return APIResponse.success({
        "contracts": [{"id": name, "label": item["label"],
                       "model_columns": item.get("model_columns", []) if can_compute else [],
                       "model_target_columns": item.get("model_target_columns", {}) if can_compute else {},
                       "model_policy_sha256": advisory_runs.model_policy_digest(item) if can_compute and item.get("model_columns") else None}
                      for name, item in contracts().items()],
        "profiles": list(PROFILES), "model_profiles": model_profiles, "can_manage": can_manage,
        "can_compute": can_compute,
        "runs": [advisory_runs.describe(run) for run in recent],
    })


@advisory_bp.post(BASE + "/runs")
@jwt_required()
def create(session_id):
    session, actor, error = get_session_with_permission(session_id, permission="manage", require_mutable=True)
    if error:
        return error
    run = advisory_runs.start(session, actor, request.get_json(silent=True))
    return APIResponse.accepted(advisory_runs.describe(run))


@advisory_bp.get(BASE + "/runs/<run_id>")
@jwt_required()
def detail(session_id, run_id):
    _, _, error = get_session_with_permission(session_id)
    if error:
        return error
    run = session_run(session_id, run_id)
    try:
        offset = int(request.args.get("offset", 0))
        limit = int(request.args.get("limit", 25))
    except ValueError as exc:
        raise ValidationError("Use an integer offset and page size.") from exc
    if offset < 0 or not 1 <= limit <= 100:
        raise ValidationError("Use a nonnegative offset and a page size between 1 and 100.")
    rows = AdvisoryRow.query.filter_by(run_id=run.id).order_by(AdvisoryRow.position)
    summary = advisory_runs.describe(run)
    return APIResponse.success({"run": summary, "rows": [evidence(row) for row in rows.offset(offset).limit(limit)],
                                "total": summary["processed_rows"]})


@advisory_bp.post(BASE + "/runs/<run_id>/cancel")
@jwt_required()
def cancel(session_id, run_id):
    _, _, error = get_session_with_permission(session_id, permission="manage", require_mutable=True)
    if error:
        return error
    run = session_run(session_id, run_id)
    advisory_runs.cancel(run)
    return APIResponse.success(advisory_runs.describe(run))


def attachment(body, mime, filename):
    response = Response(body, mimetype=mime)
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@advisory_bp.get(BASE + "/runs/<run_id>/manifest")
@jwt_required()
def manifest(session_id, run_id):
    _, _, error = get_session_with_permission(session_id)
    if error:
        return error
    run = session_run(session_id, run_id)
    if run.status in advisory_runs.ACTIVE:
        raise OperationConflict("The evidence manifest is available after the run finishes.")
    def lines():
        yield json.dumps({"run": advisory_runs.describe(run)}, ensure_ascii=False) + "\n"
        rows = AdvisoryRow.query.filter_by(run_id=run.id).order_by(AdvisoryRow.position)
        for row in rows.yield_per(50):
            yield json.dumps(evidence(row), ensure_ascii=False) + "\n"
    return attachment(stream_with_context(lines()), "application/x-ndjson", f"advisory-{run.id}.jsonl")


@advisory_bp.get(BASE + "/runs/<run_id>/rows/<int:position>/<profile>/artifact")
@jwt_required()
def artifact(session_id, run_id, position, profile):
    session, actor, error = get_session_with_permission(session_id)
    if error:
        return error
    run = session_run(session_id, run_id)
    row = db.session.get(AdvisoryRow, (run.id, position))
    selected = (row.result.get("profiles", {}).get(profile) or {}) if row else {}
    if selected.get("status") != "local_ready" or not selected.get("artifact"):
        raise ResourceNotFoundError("This row has no verified artifact for the selected profile.")
    if run.status != "completed":
        raise OperationConflict("Only completed runs can supply local metadata artifacts.")
    source, contract = advisory_runs.inputs(run, session, actor)
    headers, values, names, _, has_filename = worksheet(source)
    if position >= len(values) or (names[position] or None) != row.asset:
        raise OperationConflict("The worksheet row no longer identifies this artifact.")
    asset = row.result.get("asset")
    asset_sha256 = None
    if has_filename:
        if not asset or not row.asset:
            raise OperationConflict("The original run has no file identity for this asset. Start a new run.")
        asset_sha256 = asset["sha256"]
        field_evidence = [field["evidence"] for field in selected["fields"].values() if field["status"] == "verified"]
        if not field_evidence or any(field.get("asset_link", {}).get("sha256") != asset_sha256 for field in field_evidence):
            raise OperationConflict("The stored file association has no independent catalogue evidence. Start a new run.")
    fresh = advisory_mapping.map_registered_record(
        headers, values[position], [profile], contract["sources"], lookup=advisory_mapping.fetch_public_record,
        asset_sha256=asset_sha256,
    )["profiles"][profile]
    if fresh["status"] != "local_ready" or advisory_mapping.verified_claims(fresh) != advisory_mapping.verified_claims(selected):
        raise OperationConflict("Current catalogue evidence could not confirm the stored artifact. "
                                "Retry when the catalogue is available or start a new run after a change.")

    # A catalogue request can outlast a permission, contract or local file change.
    db.session.rollback()
    session, actor, error = get_session_with_permission(session_id)
    if error:
        return error
    advisory_runs.inputs(run, session, actor)
    if asset_sha256:
        from services.advisory_inputs import confirm_asset_reference
        try:
            index = asset_index(session, actor, names)
            current = index.reference(row.asset)
            db.session.rollback()
            session, actor, error = get_session_with_permission(session_id)
            if error:
                return error
            confirm_asset_reference(session, actor, names, index, row.asset, current)
        except (ValidationError, OSError) as exc:
            raise OperationConflict("The source asset can no longer be identified.") from exc
        if current != asset:
            raise OperationConflict("The source asset has changed since this run.")
    document = selected["artifact"]
    content = document["content"].encode("utf-8")
    if hashlib.sha256(content).hexdigest() != document["sha256"]:
        raise OperationConflict("The artifact no longer matches its recorded digest.")
    suffix = {"crm": "rdf", "edm": "rdf", "mods": "xml", "zenodo": "json"}[profile]
    return attachment(content, document["format"], f"{run.id}-{position + 1}-{profile}.{suffix}")


@advisory_bp.cli.command("work")
@click.option("--once", is_flag=True, help="Process one pass over queued runs and outstanding releases.")
@click.option("--interval", type=click.IntRange(1, 60), default=3, show_default=True)
def work(once, interval):
    """Advance durable advisory runs and reconcile their CPU leases."""
    import signal
    from time import monotonic
    stop = Event()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())
    next_poll = 0
    while not stop.is_set():
        more_mapping = False
        mapping_only = monotonic() < next_poll
        if not mapping_only:
            next_poll = monotonic() + interval
        try:
            more_mapping = advisory_runs.work_once(maintenance=maintenance_status()["enabled"], mapping_only=mapping_only)
        except SQLAlchemyError:
            db.session.rollback()
            if once:
                raise
            current_app.logger.exception("Advisory queue database is unavailable")
        finally:
            db.session.remove()
        if once:
            break
        if not more_mapping:
            stop.wait(max(0, next_poll - monotonic()))
