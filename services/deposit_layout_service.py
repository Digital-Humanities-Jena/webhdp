"""Session deposit layout and edition-specific membership of physical files."""

import hashlib
import json
from pathlib import Path, PurePosixPath
import sqlite3
import uuid

from services.hdpc_schema_service import connect_hdpc, ensure_column, ensure_hdpc_schema, table_exists
from services.pipeline_execution_lock import serialize_project_mutation

DEFAULT_LAYOUT = {"layout": "per_entity", "title": "", "groups": []}


def ensure_tables(cursor):
    cursor.execute("""CREATE TABLE IF NOT EXISTS deposit_layout_settings (
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), namespace TEXT NOT NULL, layout_json TEXT NOT NULL)""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS deposit_record_layout (
        record_id INTEGER PRIMARY KEY REFERENCES zenodo_records(record_id) ON DELETE CASCADE,
        layout TEXT NOT NULL, group_key TEXT, title TEXT NOT NULL, namespace TEXT)""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS record_entities (
        record_id INTEGER NOT NULL REFERENCES zenodo_records(record_id) ON DELETE CASCADE,
        entity_key TEXT NOT NULL, source_path TEXT NOT NULL, source_file_id INTEGER NOT NULL,
        title TEXT NOT NULL, metadata_json TEXT NOT NULL, PRIMARY KEY(record_id,entity_key),
        UNIQUE(record_id,source_path))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS record_entity_files (
        record_id INTEGER NOT NULL, entity_key TEXT NOT NULL, file_id INTEGER NOT NULL, file_purpose TEXT NOT NULL, member_path TEXT,
        PRIMARY KEY(record_id,entity_key,file_id),
        FOREIGN KEY(record_id,entity_key) REFERENCES record_entities(record_id,entity_key) ON DELETE CASCADE,
        FOREIGN KEY(record_id,file_id) REFERENCES record_files_map(record_id,file_id) ON DELETE CASCADE)""")
    ensure_column(cursor, "record_entity_files", "member_path", "TEXT")
    ensure_column(cursor, "deposit_record_layout", "namespace", "TEXT")
    cursor.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_record_files_deposit_key
        ON record_files_map(record_id,deposit_key COLLATE NOCASE) WHERE deposit_key IS NOT NULL""")


def normalize_layout(payload):
    if not isinstance(payload, dict) or set(payload) - set(DEFAULT_LAYOUT):
        raise ValueError("Supply the deposit layout, campaign title and optional groups.")
    mode = payload.get("layout")
    title = payload.get("title", "")
    groups = payload.get("groups", [])
    if (
        mode not in ("per_entity", "grouped")
        or not isinstance(title, str)
        or len(title) > 500
        or not isinstance(groups, list)
    ):
        raise ValueError("Invalid deposit layout or campaign title.")
    if mode == "per_entity":
        return dict(DEFAULT_LAYOUT)
    if not groups and not title.strip():
        raise ValueError("Give the combined deposit a title.")
    keys, paths, result = set(), set(), []
    for group in groups:
        if not isinstance(group, dict) or set(group) != {"key", "title", "entity_paths"}:
            raise ValueError("Each group needs a distinct key, a title and its source paths.")
        key, label, members = group["key"], group["title"], group["entity_paths"]
        if not isinstance(key, str) or not key.strip() or len(key) > 250 or key in keys:
            raise ValueError("Each group needs a distinct nonempty key.")
        if (
            not isinstance(label, str)
            or not label.strip()
            or len(label) > 500
            or not isinstance(members, list)
            or not members
        ):
            raise ValueError("Each group needs a title and at least one source path.")
        for path in members:
            if (
                not isinstance(path, str)
                or not path
                or path in paths
                or "\\" in path
                or any(p in {"", ".", ".."} for p in path.split("/"))
                or ":" in path.split("/")[0]
                or any(ord(c) < 32 for c in path)
            ):
                raise ValueError("Use distinct, exact project-relative paths for the group members.")
            paths.add(path)
        keys.add(key)
        result.append({"key": key, "title": label.strip(), "entity_paths": sorted(members)})
    return {"layout": mode, "title": title.strip(), "groups": result}


def get_layout(hdpc_path):
    if not hdpc_path or not Path(hdpc_path).is_file():
        return dict(DEFAULT_LAYOUT)
    with connect_hdpc(hdpc_path, readonly=True) as conn:
        if table_exists(conn.cursor(), "deposit_layout_settings"):
            row = conn.execute("SELECT layout_json FROM deposit_layout_settings WHERE singleton=1").fetchone()
            if row:
                return normalize_layout(json.loads(row[0]))
    return dict(DEFAULT_LAYOUT)


@serialize_project_mutation
def save_layout(hdpc_path, payload):
    layout = normalize_layout(payload)
    with connect_hdpc(hdpc_path) as conn:
        ensure_hdpc_schema(conn, hdpc_path)
        conn.execute(
            """INSERT INTO deposit_layout_settings VALUES (1,?,?)
            ON CONFLICT(singleton) DO UPDATE SET layout_json=excluded.layout_json""",
            ("urn:uuid:" + str(uuid.uuid4()), json.dumps(layout)),
        )
    return layout


def partition(layout, sources):
    """Match the selected sources to declared groups without re-inferring membership."""
    groups = layout["groups"] or [
        {
            "key": "campaign",
            "title": layout["title"],
            "entity_paths": [s["resolved_relative_path"] for s in sources],
        }
    ]
    by_path = {s["resolved_relative_path"]: s for s in sources}
    if len(by_path) != len(sources) or not all(by_path):
        raise ValueError("Each selected entity must resolve to one distinct project-relative path.")
    identities = [entity_identity(m) for m in sources]
    if len(set(identities)) != len(identities):
        raise ValueError("Selected entities must have distinct identifiers within this campaign.")
    assigned = set()
    result = []
    for group in groups:
        overlap = by_path.keys() & set(group["entity_paths"])
        if not overlap:
            continue
        if overlap != set(group["entity_paths"]):
            raise ValueError(f"Select every member of deposit group {group['title']}.")
        members = [by_path[p] for p in group["entity_paths"]]
        result.append((group, members))
        assigned.update(overlap)
    if assigned != set(by_path):
        raise ValueError("Some selected sources have no assigned deposit group.")
    return result


def entity_identity(source):
    meta = source["lod_base_metadata"]
    for field in ("_external_identifier", "identifier", "dc_identifier"):
        value = meta.get(field)
        if isinstance(value, str) and value.strip():
            return value
        if type(value) is int:
            return str(value)
    return source["resolved_relative_path"]


def register_members(cursor, record_id, layout, group_key, title, members, namespace=None):
    cursor.execute(
        "INSERT OR IGNORE INTO deposit_layout_settings VALUES (1,?,?)",
        ("urn:uuid:" + str(uuid.uuid4()), json.dumps(DEFAULT_LAYOUT)),
    )
    cursor.execute(
        """INSERT INTO deposit_record_layout (record_id,layout,group_key,title,namespace)
        VALUES (?,?,?,?,COALESCE(?,(SELECT namespace FROM deposit_layout_settings WHERE singleton=1)))""",
        (record_id, layout, group_key, title, namespace),
    )
    for member in members:
        meta = member["zenodo_submission_metadata"]
        cursor.execute(
            "INSERT INTO record_entities VALUES (?,?,?,?,?,?)",
            (
                record_id,
                entity_identity(member),
                member["resolved_relative_path"],
                member["file_id"],
                meta.get("title") or member["resolved_relative_path"],
                json.dumps(member["lod_base_metadata"]),
            ),
        )


def scoped_attachment_key(entity_key, filename):
    return hashlib.sha256(entity_key.encode()).hexdigest()[:20] + "-" + filename


def link_file(cursor, record_id, entity_key, file_id, filename, role, member_path=None):
    row = cursor.execute(
        """SELECT l.layout,e.source_file_id FROM deposit_record_layout l JOIN record_entities e
        USING(record_id) WHERE l.record_id=? AND e.entity_key=?""",
        (record_id, entity_key),
    ).fetchone()
    if not row:
        raise ValueError("The source entity is absent from the saved deposit membership.")
    role = "main" if file_id == row[1] else role
    if row[0] == "grouped":
        prefix = hashlib.sha256(entity_key.encode()).hexdigest()[:12]
        # File IDs distinguish equally named sidecars within a single entity.
        source = cursor.execute(
            "SELECT pipeline_source FROM source_files WHERE file_id=?", (file_id,)
        ).fetchone()
        if source and source[0] == "lod_generation":
            key = scoped_attachment_key(entity_key, filename)
        else:
            key = f"{prefix}-{file_id}-{filename}"
        if len(key.encode()) > 255:
            suffix = PurePosixPath(filename).suffix
            key = f"{prefix}-{file_id}{suffix}" if len(suffix.encode()) < 128 else f"{prefix}-{file_id}"
        cursor.execute(
            """UPDATE record_files_map SET deposit_key=COALESCE(deposit_key,?)
            WHERE record_id=? AND file_id=?""",
            (key, record_id, file_id),
        )
    cursor.execute(
        """INSERT INTO record_entity_files VALUES (?,?,?,?,?)
        ON CONFLICT(record_id,entity_key,file_id) DO UPDATE SET file_purpose=excluded.file_purpose, member_path=COALESCE(excluded.member_path,member_path)""",
        (record_id, entity_key, file_id, role, member_path),
    )


def record_entities(hdpc_path, record_id, *, page=None, search=""):
    if page is not None and (type(page) is not int or page < 1):
        raise ValueError("Page must be a positive integer.")
    if not isinstance(search, str) or len(search) > 512:
        raise ValueError("Entity search must be at most 512 characters.")
    search = search.strip().lower()
    with connect_hdpc(hdpc_path, readonly=True, row_factory=sqlite3.Row) as conn:
        if not conn.execute("SELECT 1 FROM zenodo_records WHERE record_id=?", (record_id,)).fetchone():
            raise LookupError("Record not found in this session.")
        result = {
            "layout": "per_entity",
            "group_key": None,
            "title": "",
            "namespace": None,
            "entities": [],
            "total": 0,
            "page": page or 1,
            "has_more": False,
        }
        if not table_exists(conn.cursor(), "deposit_record_layout"):
            return result
        row = conn.execute(
            """SELECT l.layout,l.group_key,l.title,COALESCE(l.namespace,s.namespace) AS namespace FROM deposit_record_layout l
            CROSS JOIN deposit_layout_settings s WHERE l.record_id=? AND s.singleton=1""",
            (record_id,),
        ).fetchone()
        if not row:
            return result
        result.update(dict(row))
        result["total"] = conn.execute(
            "SELECT count(*) FROM record_entities WHERE record_id=?", (record_id,)
        ).fetchone()[0]
        where = "WHERE record_id=?"
        params = [record_id]
        if search:
            where += (
                " AND (instr(lower(entity_key), ?) OR instr(lower(source_path), ?) OR instr(lower(title), ?))"
            )
            params.extend([search] * 3)
        result["matched"] = (
            conn.execute(f"SELECT count(*) FROM record_entities {where}", params).fetchone()[0]
            if search
            else result["total"]
        )
        sql = f"SELECT * FROM record_entities {where} ORDER BY source_path"
        if page is not None:
            if (page - 1) * 20 >= result["matched"]:
                return result
            sql += " LIMIT 20 OFFSET ?"
            params.append((page - 1) * 20)
            result["has_more"] = page * 20 < result["matched"]
        entities = {}
        for item in conn.execute(sql, params):
            key = item["entity_key"]
            entities[key] = {
                "entity_key": key,
                "source_path": item["source_path"],
                "source_file_id": item["source_file_id"],
                "title": item["title"],
                "metadata": json.loads(item["metadata_json"]),
                "files": [],
            }
        if entities:
            rows = conn.execute(
                f"""WITH selected AS ({sql})
                SELECT ef.entity_key, ef.file_id, ef.file_purpose, ef.member_path,
                    COALESCE(rfm.deposit_key,s.filename) AS deposit_key FROM selected
                JOIN record_entity_files ef USING(record_id,entity_key) JOIN record_files_map rfm USING(record_id,file_id)
                JOIN source_files s ON s.file_id=rfm.file_id
                WHERE rfm.upload_status NOT IN ('disabled','removal_pending') ORDER BY ef.file_id""",
                params,
            )
            for row in rows:
                file = dict(row)
                entities[file.pop("entity_key")]["files"].append(file)
        result["entities"] = list(entities.values())
        return result


def group_metadata(group, members):
    """Only carry record-wide values that agree across the deposit."""
    records = [source["zenodo_submission_metadata"] for source in members]
    for source, record in zip(members, records):
        declared = source.get("declared_access")
        if declared and str(declared).strip().lower() != record.get("access_right"):
            raise ValueError("Check the selected member's access setting and embargo date before grouping it.")
    metadata = {k: v for k, v in records[0].items() if v and all(m.get(k) == v for m in records)}
    for field in ("license", "access_right", "access_conditions", "embargo_date", "communities"):
        values = [m.get(field) for m in records]
        if field == "communities":
            # The order of a record's communities has no effect on access.
            values = [sorted(json.dumps(item, sort_keys=True) for item in (value or [])) for value in values]
        if any(value != values[0] for value in values):
            raise ValueError(
                f"Members of {group['title']} have incompatible {field}. Assign separate deposit groups."
            )
        if records[0].get(field):
            metadata[field] = records[0][field]
    creators = []
    for record in records:
        for creator in record.get("creators", []):
            if creator not in creators:
                creators.append(creator)
    # A member's DOI, version or local identifiers must never identify the aggregate record.
    for field in ("doi", "prereserve_doi", "version", "related_identifiers", "identifiers"):
        metadata.pop(field, None)
    metadata.update(title=group["title"], creators=creators, upload_type="dataset")
    metadata.setdefault("description", f"Collection of {len(members)} individually described entities.")
    return metadata


def version_target(members, selections):
    decisions = [selections.get(m["resolved_relative_path"], {}) for m in members]
    targets = {
        (d.get("target_session_id"), d.get("target_local_record_id"), d.get("target_concept_rec_id"))
        for d in decisions
        if d.get("action") == "create_version"
    }
    if not targets:
        return None
    if len(targets) != 1 or not all(d.get("action") == "create_version" for d in decisions):
        raise ValueError("A grouped version requires all members to select the same published deposit.")
    return next(iter(targets))


def check_version_members(previous, group, members):
    if (
        previous.get("layout") != "grouped"
        or previous["group_key"] != group["key"]
        or {m["entity_key"] for m in previous["entities"]} != {entity_identity(m) for m in members}
    ):
        raise ValueError(
            "The chosen version target has different group membership. Review the deposit layout."
        )


def inherit_members(cursor, previous_record_id, new_record_id):
    if not previous_record_id:
        return
    if cursor.execute("SELECT 1 FROM deposit_record_layout WHERE record_id=?", (new_record_id,)).fetchone():
        return
    cursor.execute(
        """INSERT INTO deposit_record_layout SELECT ?,layout,group_key,title,namespace
        FROM deposit_record_layout WHERE record_id=?""",
        (new_record_id, previous_record_id),
    )
    cursor.execute(
        """INSERT INTO record_entities SELECT ?,entity_key,source_path,source_file_id,title,metadata_json
        FROM record_entities WHERE record_id=?""",
        (new_record_id, previous_record_id),
    )
    cursor.execute(
        """INSERT INTO record_entity_files
        SELECT ?,ef.entity_key,ef.file_id,ef.file_purpose,ef.member_path FROM record_entity_files ef
        JOIN record_files_map fresh ON fresh.file_id=ef.file_id AND fresh.record_id=?
        WHERE ef.record_id=?""",
        (new_record_id, new_record_id, previous_record_id),
    )
    cursor.execute(
        """UPDATE record_files_map AS fresh SET deposit_key=(SELECT old.deposit_key FROM record_files_map old
        WHERE old.record_id=? AND old.file_id=fresh.file_id) WHERE fresh.record_id=?""",
        (previous_record_id, new_record_id),
    )


def existing_members(hdpc_path, record_id):
    """Legacy readers and pre-registration previews may have no project file."""
    if not hdpc_path or not Path(hdpc_path).is_file():
        return None
    return record_entities(hdpc_path, record_id)


@serialize_project_mutation
def refresh_version_members(hdpc_path, record_id, group, members, namespace=None):
    from services.hdpc_local_service import _associate_files

    with connect_hdpc(hdpc_path, row_factory=sqlite3.Row) as conn:
        project_id = ensure_hdpc_schema(conn, hdpc_path)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM deposit_record_layout WHERE record_id=?", (record_id,))
        cursor.execute("DELETE FROM record_entities WHERE record_id=?", (record_id,))
        register_members(
            cursor,
            record_id,
            "grouped" if group else "per_entity",
            group["key"] if group else None,
            group["title"] if group else members[0]["zenodo_submission_metadata"]["title"],
            members,
            namespace,
        )
        if group:
            from services.hdm_deposit import enable_new

            enable_new(cursor, record_id)
        for member in members:
            result = _associate_files(
                conn,
                project_id,
                member["paths_to_associate"],
                record_id,
                "ingestion",
                "source_file_registration",
                entity_key=entity_identity(member),
                bundle_members=member.get("bundle_members"),
            )
            if not result["success"]:
                raise ValueError("A version member could not be registered.")


def reusable_group(hdpc_path, group, members, is_sandbox):
    expected = {(entity_identity(m), int(m["file_id"])) for m in members}
    with connect_hdpc(hdpc_path, readonly=True) as conn:
        if not table_exists(conn.cursor(), "deposit_record_layout"):
            return None
        rows = conn.execute(
            """SELECT z.record_id, e.entity_key, e.source_file_id FROM zenodo_records z
            JOIN deposit_record_layout d USING(record_id) JOIN record_entities e USING(record_id)
            WHERE d.layout='grouped' AND d.group_key=? AND d.title=? AND z.is_sandbox=? AND z.record_status='prepared'
              AND z.zenodo_record_id IS NULL AND z.concept_rec_id IS NULL""",
            (group["key"], group["title"], int(is_sandbox)),
        )
        memberships = {}
        for record_id, key, file_id in rows:
            memberships.setdefault(record_id, set()).add((key, file_id))
    identical = [rid for rid, entities in memberships.items() if entities == expected]
    if len(identical) > 1:
        raise ValueError(
            "Multiple prepared groups match this selection. Select one existing record to process."
        )
    return identical[0] if identical else None
