"""Access a single staged HDM deposit through its project-scoped verification receipt."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import stat
from contextlib import closing
from pathlib import Path

from services.deposit_manifest_discovery import manifest_page
from services.hdpc_schema_service import connect_hdpc, table_exists

DESCRIPTOR = "ro-crate-metadata.json"


def _open_stage_file(directory, key):
    """Open one regular, top-level staged file without following its symlink."""
    if Path(key).name != key or key in {"", ".", ".."} or directory.resolve() != directory.absolute():
        raise ValueError("Invalid staged file key")
    path = directory / key
    if path.is_symlink():
        raise ValueError("A staged file cannot be a symbolic link")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    stream = os.fdopen(fd, "rb")
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        stream.close()
        raise ValueError("Staged path is not a regular file")
    return stream


def _receipt(hdpc_path, local_record_id):
    with closing(connect_hdpc(hdpc_path, readonly=True, row_factory=sqlite3.Row)) as conn:
        if not table_exists(conn.cursor(), "zenodo_record_snapshots"):
            return None
        row = conn.execute(
            """
            SELECT payload_json FROM zenodo_record_snapshots
            WHERE record_id = ? AND snapshot_stage = 'hdm_draft_verified'
            ORDER BY snapshot_id DESC LIMIT 1
            """,
            (local_record_id,),
        ).fetchone()
        return json.loads(row["payload_json"]) if row else None


def load_local_manifest(hdpc_path, local_record_id, record):
    try:
        from hdm.package import _parse_manifest, validate_graph
        from hdm.zenodo import MAX_JSON_BYTES
        from services.hdm_deposit import stage_directory
    except ImportError:
        return {"status": "unavailable"}, None

    try:
        receipt = _receipt(hdpc_path, local_record_id)
        if receipt is None:
            status = "not_present" if record.get("record_status") == "published" else "pending"
            return {"status": status}, None
        if not isinstance(receipt, dict) or receipt.get("profile") != "1.0.0" or receipt.get("stage") != "draft_verified":
            return {"status": "invalid"}, None
        edition = str(receipt.get("record_id") or "")
        if not re.fullmatch(r"[1-9][0-9]{0,20}", edition) or edition != str(record.get("zenodo_record_id") or ""):
            return {"status": "invalid"}, None
        directory = Path(stage_directory(hdpc_path, local_record_id))
        with _open_stage_file(directory, DESCRIPTOR) as stream:
            raw = stream.read(MAX_JSON_BYTES + 1)
        if len(raw) > MAX_JSON_BYTES or hashlib.sha256(raw).hexdigest() != receipt.get("descriptor_sha256"):
            return {"status": "invalid"}, None
        doc = _parse_manifest(raw)
        validate_graph(doc)
        host = "sandbox.zenodo.org" if record.get("is_sandbox") else "zenodo.org"
        root = next(node for node in doc["@graph"] if node["@id"] == "./")
        if root.get("identifier") != f"https://{host}/records/{edition}":
            return {"status": "invalid"}, None
    except (OSError, sqlite3.Error):
        return {"status": "unavailable"}, None
    except (ValueError, KeyError, TypeError, RecursionError):
        return {"status": "invalid"}, None
    return {
        "status": "available",
        "record_id": str(receipt["record_id"]),
        "profile": receipt["profile"],
        "stage": receipt.get("stage"),
        "descriptor_sha256": receipt["descriptor_sha256"],
        "descriptor_asset": DESCRIPTOR,
    }, (doc, directory, raw)


def discover_local_manifest(hdpc_path, local_record_id, record, **query):
    result, package = load_local_manifest(hdpc_path, local_record_id, record)
    if package is None:
        return result

    doc, directory, _ = package
    from hdm.package import physical_key
    top_ids = {physical_key(node["@id"]): node["@id"] for node in doc["@graph"] if node.get("@type") == "File"}

    def has_local_file(asset):
        if asset["key"] not in top_ids:
            return False
        path = directory / asset["key"]
        return path.is_file() and not path.is_symlink()

    def access(asset):
        if not has_local_file(asset):
            return None
        if asset["member"]:
            return {"fallback": {"asset": top_ids[asset["key"]], "memberPath": asset["member"]}}
        return {"download_asset": asset["id"]}

    return {**result, **manifest_page(doc, access, include=has_local_file, **query)}


def open_local_manifest_asset(package, asset_id):
    """Return a checked stream of the descriptor or an inventoried top-level payload."""
    from io import BytesIO

    from hdm.package import physical_key

    doc, directory, raw = package
    if asset_id == DESCRIPTOR:
        return BytesIO(raw), DESCRIPTOR, len(raw), "application/ld+json"

    node = next((node for node in doc["@graph"] if node["@id"] == asset_id and node.get("@type") == "File"), None)
    if node is None:
        return None

    name = physical_key(asset_id)
    stream = _open_stage_file(directory, name)
    try:
        initial = os.fstat(stream.fileno())
        if str(initial.st_size) != node["contentSize"] or hashlib.file_digest(stream, "sha256").hexdigest() != node["sha256"]:
            raise ValueError("Staged payload differs from the verified descriptor")
        final = os.fstat(stream.fileno())
        if (initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns) != (final.st_size, final.st_mtime_ns, final.st_ctime_ns):
            raise ValueError("Staged payload changed during verification")
        stream.seek(0)
    except Exception:
        stream.close()
        raise
    return stream, name, initial.st_size, "application/octet-stream"
