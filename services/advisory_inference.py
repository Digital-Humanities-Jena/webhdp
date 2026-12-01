"""Request field proposals through the authenticated HPC-Link allocation."""

import json
import re

from flask import current_app

from exceptions import APIConnectionError, ValidationError

MAX_ROWS = 8
MAX_FIELDS = 48
MAX_ROW_BYTES = 4096
SUPPORTED_TARGETS = {
    "edm": ("providedCHO_title", "providedCHO_creator", "aggregation_isShownAt", "webResource_rights"),
    "crm": ("preferred_identifier", "production_timespan", "object_type", "production_place"),
    "mods": ("record_identifier", "extent", "subject_topic", "mets_file_href"),
    "zenodo": ("title", "creators", "publication_date", "license"),
}
MODELS = {
    "e4b": "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee",
    "26b": "3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d",
}


def validate_batch(*, model_profile, profile, rows):
    """Validate a group of rows before requesting CPU time."""
    if model_profile not in MODELS or profile not in SUPPORTED_TARGETS or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Unsupported advisory model, profile or batch size")
    for row in rows:
        fields, targets = row["fields"], row["targets"]
        if not 1 <= len(fields) <= MAX_FIELDS or not targets or len(set(targets)) != len(targets):
            raise ValueError("An advisory row requires unique targets and a bounded set of source fields")
        if not all(t in SUPPORTED_TARGETS[profile] for t in targets):
            raise ValueError("Unsupported advisory target")
        ids = set()
        size = 0
        for field in fields:
            fid, label, value = field["id"], field["label"], field["value"]
            if (
                not isinstance(fid, str)
                or not re.fullmatch(r"F[1-9][0-9]{0,3}", fid)
                or fid in ids
                or not isinstance(label, str)
                or not label.strip()
                or len(label) > 160
                or not isinstance(value, str)
                or not value.strip()
                or len(value) > 1000
            ):
                raise ValueError("Invalid advisory source field")
            ids.add(fid)
            size += len((label + value).encode("utf-8"))
        if size > MAX_ROW_BYTES:
            raise ValueError("Source evidence exceeds the row budget")


def apply_target_policy(profile, reply, fields, target_columns):
    """Keep the original reply inspectable when a contract rules out its candidate."""
    labels = {field["id"]: field["label"] for field in fields}
    raw = reply["selections"]
    effective = dict(raw)
    holds = {}
    for target, selected in raw.items():
        approved = target_columns.get(f"{profile}.{target}")
        if approved is None:
            continue
        if not approved:
            reason = "The contract permits no source column for this target."
        elif selected != "REVIEW" and labels[selected] not in approved:
            reason = "The selected source column is outside the approved candidates for this target."
        else:
            continue
        holds[target] = {"reason": reason, "model_selection": selected}
        effective[target] = "REVIEW"
    if holds:
        return {**reply, "selections": effective, "model_selections": raw, "policy_holds": holds}
    return reply


def suggest_batch(allocation, *, model_profile, profile, rows):
    """Return one advisory result per row in input order."""
    validate_batch(model_profile=model_profile, profile=profile, rows=rows)
    client = current_app.hpc_allocation_service._reservation_client(allocation)
    resources = json.loads(allocation.advisory_resources_json or "{}")
    if (
        allocation.purpose != "advisory"
        or resources.get("model_profile") != model_profile
        or not allocation.remote_session_id
        or allocation.requested_gpu_count != 0
    ):
        raise ValidationError("A compatible advisory CPU allocation is required")
    path = f"/api/apps/webhdp/sessions/{allocation.remote_session_id}/advisory/suggest"
    # Only the named fields and target keys may leave WebHDP. Drop caller-side provenance, paths and labels of other columns.
    source = [
        {
            "fields": [{k: f[k] for k in ("id", "label", "value")} for f in row["fields"]],
            "targets": list(row["targets"]),
        }
        for row in rows
    ]
    response = client.post(
        path, {"model_profile": model_profile, "profile": profile, "rows": source}, timeout=300
    )
    results = response.get("results") if isinstance(response, dict) else None
    if not isinstance(results, list) or len(results) != len(rows):
        raise APIConnectionError("HPC-Link returned an incomplete proposal batch")
    for row, item in zip(rows, results):
        if not isinstance(item, dict):
            raise APIConnectionError("HPC-Link returned an invalid proposal")
        selection = item.get("selections")
        allowed = {f["id"] for f in row["fields"]} | {"REVIEW"}
        if (
            item.get("profile") != profile
            or item.get("model_profile") != model_profile
            or item.get("model_sha256") != MODELS[model_profile]
            or not all(
                isinstance(item.get(k), str) and re.fullmatch(r"[a-f0-9]{64}", item[k])
                for k in ("runtime_sha256", "prompt_sha256")
            )
            or not isinstance(selection, dict)
            or set(selection) != set(row["targets"])
            or not all(isinstance(v, str) and v in allowed for v in selection.values())
        ):
            raise APIConnectionError("HPC-Link returned an unverified proposal")
    return [
        {
            k: item[k]
            for k in (
                "profile",
                "model_profile",
                "model_sha256",
                "runtime_sha256",
                "prompt_sha256",
                "selections",
            )
        }
        for item in results
    ]
