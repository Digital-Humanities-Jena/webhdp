"""Resumable, session-scoped mapping into an isolated local evidence manifest."""
from collections import Counter, OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta
import json
from hashlib import sha256
from math import ceil
from threading import Lock
from time import monotonic

from flask import current_app
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from zipfile import BadZipFile

from database.database import db
from database.models import AdvisoryRow, AdvisoryRun, HpcAllocation, Session, User
from exceptions import AppException, SecurityError, ValidationError
from services.advisory_inputs import AssetIndex, KEY, MAX_CELLS, PROFILES, asset_index, contracts, digest, session_source, worksheet
from services.model_publication_accounts import is_demo
from services.registry_lock import OperationConflict, RegistryBusy, registry_lock
from services.session_access_service import can_manage_session, is_session_mutable, is_session_owner

ACTIVE = ("queued", "running")
_WORKSHEET_LOCK = Lock()


def model_policy_digest(contract):
    return digest({"model_columns": contract.get("model_columns", []),
                   "model_target_columns": contract.get("model_target_columns", {})})


def start(session, user, payload):
    if not isinstance(payload, dict) or set(payload) - {"contract", "profiles", "model_profile", "model_policy_sha256", "request_key"}:
        raise ValidationError("Unsupported advisory run options.")
    key, name, profiles = (payload.get(k) for k in ("request_key", "contract", "profiles"))
    model = payload.get("model_profile")
    if not isinstance(key, str) or not KEY.fullmatch(key):
        raise ValidationError("A request key of 1–80 letters, digits, dots, underscores or hyphens is required.")
    registry = contracts()
    if not isinstance(name, str) or name not in registry:
        raise ValidationError("Select an installed import contract.")
    if not isinstance(profiles, list) or not profiles or any(p not in PROFILES for p in profiles):
        raise ValidationError("Select at least one supported metadata profile.")
    profiles = sorted(set(profiles))
    if model not in (None, "e4b", "26b"):
        raise ValidationError("Select a supported CPU model.")
    if model:
        service = current_app.hpc_allocation_service
        from services.hpc_allocation_service import advisory_model_profiles
        if not is_session_owner(session, user):
            raise SecurityError("Only the session owner can request CPU proposals.")
        service.require_allocation_access(user, purpose="advisory")
        if model not in advisory_model_profiles():
            raise ValidationError("This model profile is disabled on this site.")
        if not service.get_or_create_config().enabled:
            raise ValidationError("HPC-Link must be enabled to request CPU proposals.")
    source = session_source(session, user)
    fingerprint = source.fingerprint(registry[name], profiles, model)
    with registry_lock(f"advisory-start:{session.id}"):
        prior = AdvisoryRun.query.filter_by(session_id=session.id, user_id=user.id, request_key=key).first()
        if prior:
            if prior.fingerprint != fingerprint or prior.contract_id != name:
                raise OperationConflict("This request key belongs to a different source or policy revision.")
            return prior
        if model and not registry[name].get("model_columns"):
            raise ValidationError("This source contract permits verified rules only. CPU proposals require approved worksheet columns.")
        if model:
            if "model_policy_sha256" not in payload:
                raise ValidationError("Confirm the contract's current CPU column policy before requesting model proposals.")
            if payload["model_policy_sha256"] != model_policy_digest(registry[name]):
                raise OperationConflict("The CPU column policy changed. Review the current policy before starting a new run.")
        if AdvisoryRun.query.filter_by(session_id=session.id).filter(AdvisoryRun.status.in_(ACTIVE)).first():
            raise OperationConflict("An advisory run is already active for this session.")
        run = AdvisoryRun(session_id=session.id, user_id=user.id, request_key=key, fingerprint=fingerprint,
                          source_sha256=source.sha256, contract_id=name, profiles=profiles, model_profile=model,
                          coverage={"_proposals": {}} if model else {}, cleanup_pending=bool(model))
        db.session.add(run)
        db.session.commit()
        return run


def proposal_summary(run):
    if not run.model_profile:
        return {"state": "not_requested"}
    counts = dict.fromkeys(("eligible", "suggested", "abstained", "skipped", "policy_held"), 0)
    saved = (run.coverage or {}).get("_proposals")
    if saved is not None:
        counts.update(saved)
    else:
        # Earlier runs kept each decision but did not checkpoint its aggregate.
        # Read just the relevant fields and proposals, omitting artifact contents.
        from services.advisory_inference import SUPPORTED_TARGETS
        roles = [(p, k) for p in run.profiles for k in SUPPORTED_TARGETS[p]]
        columns = [AdvisoryRow.result["profiles"][p]["fields"][k]["status"].as_string() for p, k in roles]
        rows = db.session.query(AdvisoryRow.proposals, *columns).filter(AdvisoryRow.run_id == run.id)
        for proposals, *statuses in rows.yield_per(64):
            for (p, k), status in zip(roles, statuses):
                if status is None or status == "verified":
                    continue
                counts["eligible"] += 1
                reply = (proposals or {}).get(p, {})
                if k in reply.get("policy_holds", {}):
                    counts["policy_held"] += 1
                elif reply.get("status") == "skipped":
                    counts["skipped"] += 1
                elif k in reply.get("selections", {}):
                    counts["abstained" if reply["selections"][k] == "REVIEW" else "suggested"] += 1
    counts["remaining"] = counts["eligible"] - sum(counts[k] for k in ("suggested", "abstained", "skipped", "policy_held"))
    state = run.status
    if state == "completed":
        if counts["remaining"] or (run.message or "").startswith("CPU proposals unavailable"):
            state = "incomplete"
        elif not counts["eligible"]:
            state = "not_needed"
        elif counts["skipped"]:
            state = "skipped" if counts["skipped"] == counts["eligible"] else "incomplete"
        elif counts["eligible"] == counts["policy_held"]:
            state = "policy_held"
        elif counts["eligible"] == counts["abstained"]:
            state = "abstained"
    recovery = {}
    if (run.coverage or {}).get("_cpu_deadlines"):
        recovery = {"confirmed_deadlines": run.coverage["_cpu_deadlines"], "batch_limit": run.coverage["_cpu_batch_size"]}
    return {"state": state, **counts, **recovery}


def describe(run):
    coverage = {key: value for key, value in (run.coverage or {}).items() if key in PROFILES}
    mapping = {outcome: sum(profile.get(outcome, 0) for profile in coverage.values())
               for outcome in ("local_ready", "partial", "held")}
    first = next(iter(coverage.values()), None)
    processed = (sum(first.get(outcome, 0) for outcome in mapping) if first is not None
                 else AdvisoryRow.query.filter_by(run_id=run.id).count())
    return {"id": run.id, "status": run.status, "phase": run.phase, "contract": run.contract_id,
            "model_profile": run.model_profile, "profiles": run.profiles, "source_sha256": run.source_sha256,
            "fingerprint": run.fingerprint, "coverage": coverage, "mapping_outcomes": mapping,
            "proposal_summary": proposal_summary(run), "total_rows": run.total, "processed_rows": processed,
            "message": run.message, "created_at": run.created_at.isoformat() + "Z"}


def cancel(run):
    AdvisoryRun.query.filter(AdvisoryRun.id == run.id, AdvisoryRun.status.in_(ACTIVE)).update(
        {"status": "cancelled", "message": "Cancelled. Existing local decisions are retained."}, synchronize_session=False)
    db.session.commit()


class InputChanged(OperationConflict):
    pass


class SessionAccessRevoked(SecurityError):
    pass


class Stopped(Exception):
    pass


def live(run_id):
    # Provider and gateway calls can outlive a permission change. End the previous
    # read transaction so repeatable-read backends see the new authorization.
    db.session.rollback()
    run = db.session.get(AdvisoryRun, run_id)
    if not run or run.status not in ACTIVE:
        raise Stopped()
    session = db.session.get(Session, run.session_id)
    actor = db.session.get(User, run.user_id)
    if not (current_app.config.get("ADVISORY_INTELLIGENCE_ENABLED") and session and actor
            and actor.is_verified and not is_demo(actor) and can_manage_session(session, actor)
            and is_session_mutable(session) and not actor.force_password_change):
        raise SessionAccessRevoked("The session no longer authorizes advisory mapping.")
    return run, session, actor


def inputs(run, session, actor):
    contract = contracts().get(run.contract_id)
    if contract is None:
        raise InputChanged("The selected import contract was removed.")
    source = session_source(session, actor)
    if source.fingerprint(contract, run.profiles, run.model_profile) != run.fingerprint:
        raise InputChanged("The worksheet or import contract changed. Start a new revision.")
    return source, contract


def fence(run_id):
    # This conditional write serializes a checkpoint against cancellation.
    if not AdvisoryRun.query.filter(AdvisoryRun.id == run_id, AdvisoryRun.status.in_(ACTIVE)).update(
            {"updated_at": datetime.utcnow()}, synchronize_session=False):
        db.session.rollback()
        raise Stopped()


def finish(run_id, status, message=None):
    AdvisoryRun.query.filter(AdvisoryRun.id == run_id, AdvisoryRun.status.in_(ACTIVE)).update(
        {"status": status, "message": message}, synchronize_session=False)
    db.session.commit()


def held(profiles, reason):
    return {"status": "held", "profiles": {
        p: {"status": "held", "fields": {}, "issues": [reason]} for p in profiles}}


def update_coverage(run, result):
    counts = dict(run.coverage or {})
    for profile, report in result["profiles"].items():
        totals = dict(counts.get(profile) or dict.fromkeys(
            ("local_ready", "partial", "held", "verified_fields", "omitted_fields", "held_fields"), 0))
        totals[report["status"]] += 1
        for field in report["fields"].values():
            totals[field["status"] + "_fields"] += 1
        counts[profile] = totals
    if run.model_profile and "_proposals" in counts:
        pending = unresolved(result, {})
        for profile in pending:
            counts[profile]["proposal_rows"] = counts[profile].get("proposal_rows", 0) + 1
        stats = dict(counts["_proposals"])
        stats["eligible"] = stats.get("eligible", 0) + sum(map(len, pending.values()))
        counts["_proposals"] = stats
    run.coverage = counts


def unresolved(result, proposals):
    from services.advisory_inference import SUPPORTED_TARGETS
    pending = {}
    for profile, entry in result["profiles"].items():
        if profile in proposals:
            continue
        targets = [key for key in SUPPORTED_TARGETS[profile]
                   if key in entry["fields"] and entry["fields"][key]["status"] != "verified"]
        if targets:
            pending[profile] = targets
    return pending


def save_proposal(run, record, profile, proposal, target_count):
    coverage = dict(run.coverage or {})
    if "_proposals" in coverage:
        stats = Counter(coverage["_proposals"])
        policy_holds = proposal.get("policy_holds", {})
        stats["policy_held"] += len(policy_holds)
        if proposal.get("status") == "skipped":
            stats["skipped"] += target_count - len(policy_holds)
        else:
            for target, field in proposal["selections"].items():
                if target not in policy_holds:
                    stats["abstained" if field == "REVIEW" else "suggested"] += 1
        run.coverage = {**coverage, "_proposals": dict(stats)}
    record.proposals = {**(record.proposals or {}), profile: proposal}
    record.proposal_pending = bool(unresolved(record.result, record.proposals))


def mapping_phase(run, session, actor, contract, parsed):
    from functools import lru_cache
    from services.advisory_mapping import fetch_public_record, map_registered_record
    headers, values, names, duplicates, has_filename = parsed.table
    fence(run.id)
    run.total = len(values)
    run.status = "running"
    db.session.commit()
    count, last = db.session.query(func.count(AdvisoryRow.position), func.max(AdvisoryRow.position)).filter(
        AdvisoryRow.run_id == run.id).one()
    positions = range(count, len(values))
    if last is not None and last + 1 != count:
        completed = {pos for pos, in db.session.query(AdvisoryRow.position).filter_by(run_id=run.id)}
        positions = (pos for pos in range(len(values)) if pos not in completed)
    lookup = lru_cache(maxsize=32)(fetch_public_record)
    if has_filename:
        parsed.assets = asset_index(session, actor, names, previous=parsed.assets)
    assets = parsed.assets
    started = monotonic()
    processed = 0
    for position in positions:
        row = values[position]
        # Yield between records so a slow catalogue cannot monopolize every session.
        if processed >= 32 or (processed and monotonic() - started > 5):
            return True
        run, session, actor = live(run.id)
        name = names[position]
        reference = None
        try:
            if name in duplicates:
                raise ValidationError("Several rows claim the same asset path.")
            if has_filename:
                reference = assets.reference(name, verify_content=bool(contract["sources"]))
            result = map_registered_record(headers, row, run.profiles, contract["sources"], lookup=lookup,
                                           asset_sha256=reference.get("sha256") if reference else None)
        except ValidationError as exc:
            result = held(run.profiles, str(exc))
        except OSError:
            result = held(run.profiles, "The selected source asset could not be read.")
        run, session, actor = live(run.id)
        if reference:
            if any(report.get("artifact") for report in result["profiles"].values()):
                from services.advisory_inputs import confirm_asset_reference
                try:
                    parsed.assets = assets = confirm_asset_reference(session, actor, names, assets, name, reference)
                except (ValidationError, OSError):
                    # Future rows in this chunk can still have unambiguous file identities.
                    parsed.assets = assets = asset_index(session, actor, names, previous=assets)
                    result = held(run.profiles, "The file or its unique worksheet association changed during verification.")
            result["asset"] = reference
        result["row_sha256"] = digest([headers, row])
        fence(run.id)
        update_coverage(run, result)
        db.session.add(AdvisoryRow(run_id=run.id, position=position, asset=name or None, result=result,
                                   proposal_pending=bool(run.model_profile and unresolved(result, {}))))
        db.session.commit()
        processed += 1
    run, session, actor = live(run.id)
    inputs(run, session, actor)
    fence(run.id)
    if run.model_profile:
        run.phase = "inference"
        db.session.commit()
    else:
        finish(run.id, "completed")


def request_batch(headers, row, targets, model_columns):
    fields = [{"id": f"F{i}", "label": k, "value": str(v)} for i, (k, v) in enumerate(zip(headers, row), 1)
              if k in model_columns and str(v).strip()]
    return {"fields": fields, "targets": targets}


def skipped_proposal(profile, targets, target_columns, reason):
    holds = {key: {"reason": "The contract permits no source column for this target."}
             for key in targets if target_columns.get(f"{profile}.{key}") == []}
    if holds and len(holds) == len(targets):
        return {"status": "policy_held", "policy_holds": holds, "selections": dict.fromkeys(targets, "REVIEW")}
    proposal = {"status": "skipped", "reason": reason}
    if holds:
        proposal["policy_holds"] = holds
    return proposal


def model_phase(run, session, actor, source, contract):
    from exceptions import AdvisoryWorkerDeadline
    from services.advisory_inference import MAX_ROWS, apply_target_policy, suggest_batch, validate_batch
    allocs = current_app.hpc_allocation_service
    if not is_session_owner(session, actor):
        raise SecurityError("The original requester no longer owns this session.")
    allocs.require_allocation_access(actor, purpose="advisory")
    todo = []
    skipped = []
    candidates = AdvisoryRow.query.filter_by(run_id=run.id, proposal_pending=True).order_by(AdvisoryRow.position)
    batch_size = (run.coverage or {}).get("_cpu_batch_size", MAX_ROWS)
    records = candidates.limit(batch_size).all()
    if not records:
        finish(run.id, "completed")
        return
    if run.created_at + timedelta(days=1) < datetime.utcnow():
        raise ValidationError("The proposal window has expired.")
    model_columns = set(contract.get("model_columns", ()))
    if not model_columns:
        raise ValidationError("The source contract has no approved CPU columns.")
    target_columns = contract.get("model_target_columns", {})
    allocation = db.session.get(HpcAllocation, run.allocation_id) if run.allocation_id else None
    if allocation and allocation.status in {"queued", "allocating", "confirming", "pending"}:
        with _WORKSHEET_LOCK:
            current_app.extensions.get("advisory_worksheets", {}).pop(run.id, None)
        allocs.poll_allocation(allocation)
        return
    headers, values, _, _, _ = parsed_worksheet(run, source).table
    for record in records:
        for profile, targets in unresolved(record.result, record.proposals or {}).items():
            if todo and todo[0][1] != profile:
                continue
            allowed = set().union(*(target_columns.get(f"{profile}.{key}", model_columns) for key in targets))
            body = request_batch(headers, values[record.position], targets, allowed)
            try:
                validate_batch(model_profile=run.model_profile, profile=profile, rows=[body])
            except ValueError:
                reason = ("The approved columns have no values in this row." if not body["fields"]
                          else "The approved values exceed the model input limits.")
                proposal = skipped_proposal(profile, targets, target_columns, reason)
                skipped.append((record, profile, len(targets), proposal))
            else:
                todo.append((record, profile, body))
            if len(todo) + len(skipped) >= batch_size:
                break
        if len(todo) + len(skipped) >= batch_size:
            break
    if skipped:
        fence(run.id)
        for record, profile, target_count, proposal in skipped:
            save_proposal(run, record, profile, proposal, target_count)
        db.session.commit()
        if not todo:
            return
    if not todo:
        finish(run.id, "completed")
        return
    if run.allocation_id is None:
        if "_cpu_batch_size" in (run.coverage or {}):
            raise ValidationError("The original CPU lease is no longer available for smaller batches.")
        config = allocs.get_or_create_config()
        # A site can cap unattended occupancy at its ordinary default lease length.
        # Leave time for one bounded model request and scale the rest to the expected batches.
        measured = "_proposals" in (run.coverage or {})
        batches = sum(ceil((run.coverage or {}).get(p, {}).get("proposal_rows", 0 if measured else len(values)) / MAX_ROWS)
                      for p in run.profiles)
        minutes = 6 + batches * (2 if run.model_profile == "26b" else 1)
        duration = min(max(8, minutes), config.default_duration_minutes, allocs.allocation_quota(actor, config)["max_duration_minutes"])
        if duration * 60 < 320:
            raise ValidationError("The configured lease duration is too short for CPU proposals.")
        allocs.request_allocation(user=actor, session_id=run.session_id, purpose="advisory",
                                  payload={"gpu_count": 0, "model_profile": run.model_profile, "duration_minutes": duration},
                                  advisory_run_id=run.id)
        db.session.expire_all()
    allocation = db.session.get(HpcAllocation, run.allocation_id) if run.allocation_id else None
    if allocation is None:
        raise ValidationError("A CPU allocation could not be attached to this run.")
    if allocation.status in {"queued", "allocating", "confirming", "pending"}:
        allocs.poll_allocation(allocation)
        return
    # Allocation setup may take time. Revalidate consent and file/contract revisions
    # immediately before handing even the approved values to the gateway.
    run, session, actor = live(run.id)
    if not is_session_owner(session, actor):
        raise SecurityError("The original requester no longer owns this session.")
    allocs.require_allocation_access(actor, purpose="advisory")
    inputs(run, session, actor)
    active = allocs.get_active_for_session(run.session_id, user_id=run.user_id, purpose="advisory",
                                           model_profile=run.model_profile, min_remaining_seconds=320)
    if not active or active.id != allocation.id:
        raise ValidationError("No compatible CPU lease with sufficient remaining time is available.")
    records, profile, requests = [r[0] for r in todo], todo[0][1], [r[2] for r in todo]
    try:
        replies = suggest_batch(active, model_profile=run.model_profile, profile=profile, rows=requests)
        if len(replies) != len(records):
            raise ValidationError("Model responses could not be matched to the requested rows.")
    except AdvisoryWorkerDeadline:
        replies = None
    run, session, actor = live(run.id)
    # Recheck account grants and reservation access after the remote call.
    allocs.require_allocation_access(actor, purpose="advisory")
    still_active = allocs.get_active_for_session(run.session_id, user_id=actor.id, purpose="advisory",
                                                 model_profile=run.model_profile)
    if not still_active or still_active.id != allocation.id or not is_session_owner(session, actor):
        raise SecurityError("The CPU lease is no longer authorized.")
    inputs(run, session, actor)
    fence(run.id)
    if replies is None:
        size = len(records)
        limit = next((candidate for candidate in (4, 2) if candidate < size), 1)
        coverage = run.coverage or {}
        run.coverage = {**coverage, "_cpu_batch_size": limit, "_cpu_deadlines": coverage.get("_cpu_deadlines", 0) + 1}
        if size == 1:
            targets = requests[0]["targets"]
            reason = "The CPU worker reached its deadline for this row and profile."
            save_proposal(run, records[0], profile, skipped_proposal(profile, targets, target_columns, reason), len(targets))
        db.session.commit()
        return
    for record, reply, body in zip(records, replies, requests):
        selected = set(reply["selections"].values())
        sources = {f["id"]: {"column": f["label"], "column_index": int(f["id"][1:]) - 1,
                             "value_sha256": sha256(f["value"].encode()).hexdigest()}
                   for f in body["fields"] if f["id"] in selected}
        reviewed = apply_target_policy(profile, reply, body["fields"], target_columns)
        save_proposal(run, record, profile, {**reviewed, "sources": sources}, len(body["targets"]))
    db.session.commit()


@dataclass
class ParsedWorksheet:
    revision: str
    cells: int
    table: tuple
    assets: AssetIndex | None = None


def parsed_worksheet(run, source):
    # Reuse only a revision whose bytes, permissions and contract were just checked.
    # Bound total cached cells across interleaved runs and discard on completion.
    with _WORKSHEET_LOCK:
        cache = current_app.extensions.setdefault("advisory_worksheets", OrderedDict())
        item = cache.pop(run.id, None)
        if item is not None and item.revision == run.fingerprint:
            cache[run.id] = item
            return item
    table = worksheet(source)
    cells = len(table[0]) * (len(table[1]) + 1)
    with _WORKSHEET_LOCK:
        while cache and (len(cache) >= 4 or cells + sum(v.cells for v in cache.values()) > MAX_CELLS):
            cache.popitem(last=False)
        item = cache[run.id] = ParsedWorksheet(run.fingerprint, cells, table)
    return item


def advance(run_id):
    try:
        run, session, actor = live(run_id)
        source, contract = inputs(run, session, actor)
        if run.phase == "mapping":
            return mapping_phase(run, session, actor, contract, parsed_worksheet(run, source))
        else:
            model_phase(run, session, actor, source, contract)
    except Stopped:
        db.session.rollback()
    except InputChanged as exc:
        db.session.rollback()
        finish(run_id, "superseded", str(exc))
    except RegistryBusy:
        # Another scheduler or worker owns the registry lock. The next tick reconciles it.
        db.session.rollback()
    except OperationConflict as exc:
        db.session.rollback()
        run = db.session.get(AdvisoryRun, run_id)
        if run and run.phase == "inference":
            finish(run_id, "completed", f"CPU proposals unavailable. {exc}"[:500])
        else:
            finish(run_id, "failed", "The local mapping could not be completed.")
    except (AppException, OSError, ValueError, BadZipFile) as exc:
        db.session.rollback()
        run = db.session.get(AdvisoryRun, run_id)
        if run and run.phase == "inference" and not isinstance(exc, SessionAccessRevoked):
            reason = str(exc) if isinstance(exc, (SecurityError, ValidationError)) else "The gateway request did not complete."
            finish(run_id, "completed", f"CPU proposals unavailable. {reason}"[:500])
        else:
            # Provider failures are recorded at field level. Keep filesystem paths and credentials private.
            message = str(exc) if isinstance(exc, (SecurityError, ValidationError)) else "The worksheet could not be processed."
            finish(run_id, "failed", message)


def cleanup(run):
    allocation = db.session.get(HpcAllocation, run.allocation_id) if run.allocation_id else None
    if allocation and (json.loads(allocation.advisory_resources_json or "{}").get("created_for_run") == run.id
                       and allocation.status in {"queued", "allocating", "confirming", "pending", "running"}):
        service = current_app.hpc_allocation_service
        service.release(allocation, protect_running=True)
        db.session.refresh(allocation)
        if allocation.status in {"queued", "allocating", "confirming", "pending", "running"}:
            return
    run.cleanup_pending = False
    db.session.commit()


def work_once(*, maintenance=False, mapping_only=False):
    ids = db.session.query(AdvisoryRun.id, AdvisoryRun.phase, AdvisoryRun.status).filter(
        or_(AdvisoryRun.status.in_(ACTIVE), AdvisoryRun.cleanup_pending.is_(True))
    ).order_by(AdvisoryRun.updated_at).all()
    active_ids = set() if maintenance else {run_id for run_id, _, state in ids if state in ACTIVE}
    with _WORKSHEET_LOCK:
        cache = current_app.extensions.get("advisory_worksheets", {})
        for stale in set(cache) - active_ids:
            cache.pop(stale, None)
    more_mapping = False
    for run_id, phase, state in ids:
        if mapping_only and (phase != "mapping" or state not in ACTIVE):
            continue
        try:
            with registry_lock("advisory-worker:" + run_id):
                run = db.session.get(AdvisoryRun, run_id)
                if run and run.status in ACTIVE and not maintenance:
                    try:
                        if advance(run_id):
                            more_mapping = True
                    except (SQLAlchemyError, OperationConflict):
                        raise
                    except Exception:
                        db.session.rollback()
                        current_app.logger.exception("Advisory processing failed for run %s", run_id)
                        finish(run_id, "failed", "The worker could not complete this run.")
                db.session.expire_all()
                run = db.session.get(AdvisoryRun, run_id)
                if not run or run.status not in ACTIVE:
                    with _WORKSHEET_LOCK:
                        current_app.extensions.get("advisory_worksheets", {}).pop(run_id, None)
                    if run and run.cleanup_pending:
                        cleanup(run)
        except OperationConflict:
            db.session.rollback()
        except Exception:
            db.session.rollback()
            current_app.logger.exception("Advisory worker could not advance run %s", run_id)
    return more_mapping
