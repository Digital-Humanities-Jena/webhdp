"""Create edition-bound Heritage Deposit Manifests from an approved, flat upload set."""

import hashlib
import json
import mimetypes
import os
import re
import shutil
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import quote, urlsplit

from hdm.collection import discover_indexes, verify_collection
from hdm.graph import physical_id
from hdm.package import (
    DESCRIPTOR,
    MEDIA,
    build_package,
    read_manifest,
    regular_file,
    safe_path,
    verify_package,
    write_manifest,
)


def _ref(value):
    return {"@id": value}


def _representation_type(media, key):
    if media == "application/zip":
        return "source-package"
    if media.startswith("model/"):
        return "3d-model"
    if media.startswith("image/"):
        return "image"
    if media.startswith("audio/"):
        return "audio"
    if media.startswith("video/"):
        return "video"
    if media in {
        "application/ld+json",
        "text/turtle",
        "application/rdf+xml",
        "application/n-quads",
        "application/trig",
    }:
        return "linked-data"
    if media == "application/xml" or key.endswith((".json", ".csv", ".xml")):
        return "metadata"
    return "document" if media.startswith("text/") or media == "application/pdf" else "digital-file"


def _representations(doc, entities, title, invalid):
    nodes = doc["@graph"]
    assets = {
        n["@id"]: n for n in nodes if n.get("@type") == "File" or "hdm:ArchiveMember" in n.get("@type", [])
    }
    files = {k: v for k, v in assets.items() if v.get("@type") == "File"}
    required = {dep["@id"] for n in assets.values() for dep in n.get("dct:requires", [])}
    subject_list = entities or [{"title": title, "entity_key": "", "files": []}]
    carrier_usage = Counter(
        key for entity in subject_list
        for key in {physical_id(f["deposit_key"]) for f in entity.get("files", []) if f.get("deposit_key")}
    )
    members_by_path = {
        (n["isPartOf"]["@id"], n["hdm:memberPath"]): n["@id"] for n in assets.values() if n.get("hdm:memberPath")
    }
    main = []
    for entity in subject_list:
        identity = str(entity["entity_key"])
        subject = "#subject-" + hashlib.sha256(identity.encode()).hexdigest()[:24] if identity else "#subject"
        subject_node = {"@id": subject, "@type": "Thing", "name": entity.get("title") or title}
        if identity:
            subject_node["identifier"] = identity
        nodes.append(subject_node)
        selected = (
            {physical_id(f["deposit_key"]) for f in entity.get("files", []) if f.get("deposit_key")}
            if entities
            else set(files)
        )
        member_entries = {
            (physical_id(f["deposit_key"]), f["member_path"])
            for f in entity.get("files", [])
            if f.get("deposit_key") and f.get("member_path")
        }
        preferred = {members_by_path[pair] for pair in member_entries if pair in members_by_path}
        assigned_carriers = {key for key, _ in member_entries}
        entries = set(preferred)
        for key in selected & files.keys():
            if carrier_usage[key] <= 1 or key not in assigned_carriers:
                entries.add(key)
            if carrier_usage[key] <= 1:
                entries.update(
                    r["@id"] for r in files[key].get("hasPart", [])
                    if assets[r["@id"]]["encodingFormat"].startswith(("model/", "audio/", "video/", "image/"))
                    and assets[r["@id"]]["encodingFormat"] != "model/mtl"
                )
        primary = {
            physical_id(f["deposit_key"])
            for f in entity.get("files", [])
            if f.get("deposit_key") and f.get("file_purpose") in {"main", "source", "source_bundle"}
        }
        subject_renditions = []
        for key in sorted(entries):
            node = assets[key]
            closure, todo = set(), [key]
            while todo:
                dep = todo.pop()
                if dep not in closure:
                    closure.add(dep)
                    todo.extend(r["@id"] for r in assets[dep].get("dct:requires", []))
            if closure & invalid or key in required and key not in preferred:
                continue
            rep = "#representation-" + hashlib.sha256((subject + "\0" + key).encode()).hexdigest()[:24]
            related = sorted(closure | {r["@id"] for r in node.get("hasPart", [])})
            rendition = {
                "@id": rep,
                "@type": ["CreativeWork", "hdm:Representation"],
                "name": node["name"],
                "about": _ref(subject),
                "mainEntity": _ref(key),
                "hasPart": [_ref(x) for x in related],
                "hdm:representationType": _representation_type(node["encodingFormat"], key),
            }
            for prop in ("conformsTo", "inLanguage", "additionalProperty"):
                if prop in node:
                    rendition[prop] = node[prop]
            nodes.append(rendition)
            priority = (
                0
                if key in preferred
                else 1
                if key in primary
                or set(node["hdm:roles"]) & {"source", "source-package", "preservation-master"}
                else 2
            )
            subject_renditions.append((priority, rep))
        if subject_renditions:
            rank = min(priority for priority, _ in subject_renditions)
            main.extend(_ref(rep) for priority, rep in subject_renditions if priority == rank)
    if main:
        next(n for n in nodes if n["@id"] == "./")["mainEntity"] = main


def _collection_rows(doc, entities, namespace):
    if not namespace:
        return []
    members = {(n["isPartOf"]["@id"], n["hdm:memberPath"]): n for n in doc["@graph"] if "hdm:memberPath" in n}
    rows = []
    for entity in entities:
        refs = [
            (f["deposit_key"], f["member_path"])
            for f in entity["files"]
            if f.get("file_purpose") == "source_bundle" and f.get("member_path")
        ]
        if len(refs) > 1:
            raise ValueError("Multiple authoritative source members for a single collection identifier.")
        if not refs:
            continue
        key, path = refs[0]
        member = members.get((physical_id(key), path))
        if not member:
            raise ValueError("The assigned collection member is absent from its selected source bundle.")
        rows.append(
            {
                "namespace": namespace,
                "id": entity["entity_key"],
                "carrier": key,
                "member": path,
                "memberBytes": member["contentSize"],
                "memberSha256": member["sha256"],
            }
        )
    return sorted(rows, key=lambda row: (row["namespace"].encode(), row["id"].encode()))


def build_deposit(
    directory,
    files,
    *,
    title,
    description,
    publication_date,
    license_id,
    record_id=None,
    is_sandbox=False,
    identifier=None,
    metadata=None,
    entities=None,
    collection_namespace=None,
    geometry_reports=(),
):
    """Write and verify HDM 1.0.0 using reader/producer 1.0.2. No network access."""
    material = dict(metadata or {})
    root = dict(material.get("root") or {})
    if record_id is not None:
        if not re.fullmatch(r"[1-9][0-9]*", str(record_id)):
            raise ValueError("Expected the numeric Zenodo edition ID.")
        host = "sandbox.zenodo.org" if is_sandbox else "zenodo.org"
        edition = f"https://{host}/records/{record_id}"
        if identifier is not None and identifier != edition:
            raise ValueError("The supplied edition binding conflicts with the Zenodo record.")
        identifier = edition
    if identifier:
        binding = urlsplit(identifier)
        if binding.scheme not in {"https", "urn"} or binding.username or binding.password or binding.query:
            raise ValueError("An edition must use a stable HTTPS or URN identifier without credentials.")
        if root.get("identifier", identifier) != identifier:
            raise ValueError("Conflicting edition identifier.")
        root["identifier"] = identifier
    material["root"] = root
    doc = build_package(
        directory,
        files,
        name=title,
        description=description,
        date_published=publication_date,
        license_id=license_id,
        metadata=material,
    )
    if entities and collection_namespace:
        rows = _collection_rows(doc, entities, collection_namespace)
        if rows:
            key = "hdm-collection-index.jsonl"
            index_path = Path(directory) / key
            if key in files or index_path.exists():
                raise ValueError("A supplied file already occupies the generated collection-index key.")
            with index_path.open("x", encoding="utf-8", newline="\n") as out:
                for row in rows:
                    out.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            plan = dict(files)
            plan[key] = {
                "roles": ["collection-index"],
                "mediaType": "application/x-ndjson",
                "annotations": {
                    "conformsTo": _ref(
                        "https://modavis-project.github.io/heritage-deposit-manifest/collection-index/1.0/"
                    ),
                    "about": [_ref(physical_id(k)) for k in sorted({r["carrier"] for r in rows})],
                },
            }
            doc = build_package(
                directory,
                plan,
                name=title,
                description=description,
                date_published=publication_date,
                license_id=license_id,
                metadata=material,
            )
    if "mainEntity" not in root and not any(
        "hdm:Representation" in n.get("@type", []) for n in material.get("entities", [])
    ):
        from services.hdm_renditions import add_detail_evidence, dependency_graph

        add_detail_evidence(directory, doc, geometry_reports)
        invalid = dependency_graph(directory, doc["@graph"])
        _representations(doc, entities, title, invalid)
    # The release's profile entity has a historical display label. Its versioned IRI is authoritative.
    next(n for n in doc["@graph"] if "Profile" in n.get("@type", []))["name"] = (
        "Heritage Deposit Manifest 1.0.0"
    )
    existing = Path(directory) / DESCRIPTOR
    if existing.exists():
        if read_manifest(existing) != doc:
            raise ValueError("An existing root descriptor conflicts with this deposit plan.")
    else:
        write_manifest(directory, doc)
    receipt = verify_package(directory, doc)
    receipt["collection_indexes"] = [verify_collection(directory, i["id"]) for i in discover_indexes(doc)]
    return receipt


def _stage_root(hdpc_path, local_record_id):
    p = Path(hdpc_path).resolve()
    project = hashlib.sha256(os.fsencode(p.name)).hexdigest()[:24]
    return p.parent / ".webhdp-hdm" / project / str(int(local_record_id))


def stage_directory(hdpc_path, local_record_id):
    root = _stage_root(hdpc_path, local_record_id)
    fingerprint = (root / "current").read_text().strip()
    if not re.fullmatch(r"[0-9a-f]{64}", fingerprint):
        raise ValueError("Invalid local HDM stage.")
    return root / fingerprint


def _terms(metadata):
    rights = metadata.get("rights")
    if isinstance(rights, list) and rights:
        labels = []
        for term in rights:
            if isinstance(term, dict):
                title = term.get("title") or {}
                label = title.get("en") if isinstance(title, dict) else title
                labels.append(str(label or term.get("id") or "Custom rights statement"))
        if len(rights) > 1:
            return "#rights", [
                {
                    "@id": "#rights",
                    "@type": "CreativeWork",
                    "name": "Rights statements declared for this edition",
                    "description": "; ".join(labels) + ". Consult the individual materials for their scope.",
                }
            ]
        value = rights[0].get("id") if isinstance(rights[0], dict) else None
        if not value and labels:
            return "#rights", [{"@id": "#rights", "@type": "CreativeWork", "name": labels[0]}]
    else:
        value = metadata.get("license")
    if isinstance(value, dict):
        value = value.get("id")
    known = {
        "cc0-1.0": "https://creativecommons.org/publicdomain/zero/1.0/",
        "cc-zero": "https://creativecommons.org/publicdomain/zero/1.0/",
        "cc-by-4.0": "https://creativecommons.org/licenses/by/4.0/",
        "cc-by-sa-4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
    }
    if value and str(value).lower() in known:
        return known[str(value).lower()], []
    if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+-]{0,80}", value):
        return "#rights", [
            {"@id": "#rights", "@type": "CreativeWork", "name": "License declared in the record: " + value}
        ]
    return "#rights", [{"@id": "#rights", "@type": "CreativeWork", "name": "Rights are unspecified"}]


def _hashes(path):
    md5 = hashlib.md5(usedforsecurity=False)
    sha = hashlib.sha256()
    with regular_file(path) as (stream, size):
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
            md5.update(chunk)
    return {"size": size, "md5": md5.hexdigest(), "sha256": sha.hexdigest()}


def managed(cursor, local_id):
    return (
        cursor.execute(
            "SELECT 1 FROM zenodo_record_snapshots WHERE record_id=? AND snapshot_stage='hdm_managed' LIMIT 1",
            (local_id,),
        ).fetchone()
        is not None
    )


def enabled_for_new(cursor=None, local_id=None):
    if os.getenv("WEBHDP_HDM_ENABLED", "true").lower() not in {"false", "0", "no", "off"}:
        return True
    if local_id is None or cursor is None:
        return False
    return (
        cursor.execute(
            """SELECT 1 FROM deposit_record_layout WHERE layout='grouped' AND
        (record_id=? OR record_id=(SELECT previous_record_id FROM zenodo_records WHERE record_id=?))""",
            (local_id, local_id),
        ).fetchone()
        is not None
    )


def enable_new(cursor, local_id):
    if not enabled_for_new(cursor, local_id) or managed(cursor, local_id):
        return
    cursor.execute(
        "INSERT INTO zenodo_record_snapshots(record_id,snapshot_stage,payload_json) VALUES(?, 'hdm_managed', '{}')",
        (local_id,),
    )


def _file_options(key, purpose):
    media = (
        MEDIA.get(key.rpartition(".")[2].lower())
        or mimetypes.guess_type(key)[0]
        or "application/octet-stream"
    )
    role = {"main": "source", "metadata": "metadata", "thumbnail": "thumbnail", "preview": "delivery"}.get(
        purpose, "derivative"
    )
    if role == "thumbnail" and not media.startswith("image/"):
        role = "delivery"
    return {"mediaType": media, "roles": [role]}


def stage_record(hdpc_path, cursor, local_id, payload, is_sandbox):
    """Freeze real selected bytes; install an immutable, local generation atomically."""
    row = cursor.execute(
        "SELECT zenodo_record_id, record_title, created_timestamp FROM zenodo_records WHERE record_id=?",
        (local_id,),
    ).fetchone()
    columns = {r[1] for r in cursor.execute("PRAGMA table_info(record_files_map)")}
    key = "COALESCE(NULLIF(rfm.deposit_key,''),sf.filename)" if "deposit_key" in columns else "sf.filename"
    selected = cursor.execute(
        f"""SELECT sf.file_id, {key} AS deposit_key, sf.absolute_path,
            rfm.file_purpose, sf.pipeline_source, sf.step_source, sf.validation_report_json FROM record_files_map rfm
            JOIN source_files sf ON rfm.file_id=sf.file_id WHERE rfm.record_id=?
            AND rfm.upload_status NOT IN ('disabled','removal_pending') ORDER BY rfm.map_id""",
        (local_id,),
    ).fetchall()
    if not selected:
        raise ValueError("There are no selected files to deposit.")
    if len(selected) + 1 > 100:
        raise ValueError("Selected files and the HDM descriptor exceed the default Zenodo file count.")
    root = _stage_root(hdpc_path, local_id)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Project mutations are serialized. Clean scratch directories left by an interrupted staging pass.
    for incomplete in root.glob("working-*"):
        if incomplete.is_dir() and not incomplete.is_symlink():
            shutil.rmtree(incomplete)
    temp = Path(tempfile.mkdtemp(dir=root, prefix="working-"))
    try:
        plan, mapping, geometry_reports = {}, {}, []
        for file in selected:
            filename = safe_path(file["deposit_key"], root=True)
            if filename == DESCRIPTOR or filename in plan:
                raise ValueError("Duplicate or reserved deposit key: " + filename)
            plan[filename] = _file_options(filename, file["file_purpose"])
            mapping[filename] = file["file_id"]
            with (
                regular_file(Path(file["absolute_path"])) as (source, _),
                (temp / filename).open("xb") as target,
            ):
                shutil.copyfileobj(source, target, 1024 * 1024)
            if filename.endswith(".json") and "geometric_lod_generator" in (
                file["pipeline_source"],
                file["step_source"],
            ):
                geometry_reports.append(filename)
            if file["pipeline_source"] == "lod_generation":
                report = json.loads(file["validation_report_json"] or "{}")
                if (
                    report.get("valid") is not True
                    or report.get("sha256") != _hashes(temp / filename)["sha256"]
                ):
                    raise ValueError("Generated metadata changed after validation: " + filename)
                standard = report.get("standard")
                profiles = {
                    "edm": ("application/rdf+xml", ["http://www.europeana.eu/schemas/edm/"]),
                    "cidoc_crm": ("application/rdf+xml", ["http://www.cidoc-crm.org/cidoc-crm/"]),
                    "mets": (
                        "application/xml",
                        ["https://www.loc.gov/standards/mets/", "https://www.loc.gov/standards/mods/"],
                    ),
                    "jsonld": ("application/ld+json", ["https://www.w3.org/TR/json-ld11/"]),
                    "iiif": ("application/ld+json", []),
                }
                if standard in profiles:
                    media, refs = profiles[standard]
                    if standard == "iiif":
                        context = json.loads((temp / filename).read_bytes()).get("@context", [])
                        contexts = context if isinstance(context, list) else [context]
                        for version in (3, 4):
                            if any(
                                c in contexts
                                for c in (
                                    f"http://iiif.io/api/presentation/{version}/context.json",
                                    f"https://iiif.io/api/presentation/{version}/context.json",
                                )
                            ):
                                refs = [f"https://iiif.io/api/presentation/{version}.0/"]
                    plan[filename].update(mediaType=media, roles=["metadata"])
                    if refs:
                        plan[filename]["annotations"] = {"conformsTo": [_ref(ref) for ref in refs]}
                if standard == "edm":
                    from flask import current_app, has_app_context

                    if (
                        has_app_context()
                        and current_app.config.get("LOCAL_EDM_VALIDATOR_REQUIRED")
                        and (report.get("details", {}).get("remote") or {}).get("valid") is not True
                    ):
                        raise ValueError("Required EDM validator evidence is absent.")
        meta = payload.get("metadata") or {}
        title = meta.get("title") or row["record_title"] or "WebHDP deposit"
        license_id, extra = _terms(meta)
        from services.deposit_layout_service import record_entities

        layout = record_entities(hdpc_path, local_id)
        for entity in layout["entities"]:
            for f in entity["files"]:
                if f["file_purpose"] == "source_bundle" and f["deposit_key"] in plan:
                    plan[f["deposit_key"]]["roles"] = ["source-package"]
        receipt = build_deposit(
            temp,
            plan,
            title=title,
            description=meta.get("description") or title,
            publication_date=meta.get("publication_date") or str(row["created_timestamp"])[:10],
            license_id=license_id,
            record_id=row["zenodo_record_id"],
            is_sandbox=is_sandbox,
            metadata={"entities": extra},
            entities=layout["entities"],
            collection_namespace=layout["namespace"] if layout["layout"] == "grouped" else None,
            geometry_reports=geometry_reports,
        )
        fingerprint = receipt["descriptor"]["sha256"]
        destination = root / fingerprint
        if not destination.exists():
            temp.rename(destination)
        else:
            if verify_package(destination)["descriptor"]["sha256"] != fingerprint:
                raise ValueError("The stored HDM generation has changed.")
        with tempfile.NamedTemporaryFile(mode="w", dir=root, delete=False) as pointer:
            pointer.write(fingerprint + "\n")
        os.replace(pointer.name, root / "current")
        # Keep the last confirmed edition for authenticated readers and at most one pending replacement.
        previous = cursor.execute(
            "SELECT payload_json FROM zenodo_record_snapshots WHERE record_id=? AND snapshot_stage='hdm_draft_verified' ORDER BY snapshot_id DESC LIMIT 1",
            (local_id,),
        ).fetchone()
        keep = {fingerprint, json.loads(previous[0]).get("descriptor_sha256") if previous else None}
        for stale in root.iterdir():
            if (
                stale.name not in keep
                and re.fullmatch(r"[a-f0-9]{64}", stale.name)
                and not stale.is_symlink()
                and stale.is_dir()
            ):
                shutil.rmtree(stale, ignore_errors=True)
        files = {item.name: _hashes(item) for item in destination.iterdir()}
        if len(files) > 100:
            raise ValueError("The payload and generated manifests exceed Zenodo's default 100-file quota.")
        return destination, files, mapping
    finally:
        if temp.exists():
            shutil.rmtree(temp)


def _origin_url(path, base):
    parts = urlsplit(path)
    if (parts.scheme, parts.netloc) != ("https", urlsplit(base).netloc) or parts.query or parts.fragment:
        raise ValueError("Unexpected Zenodo file destination.")
    return path


def draft_inventory(http, base, remote_id, token):
    url = f"{base}/api/deposit/depositions/{remote_id}"
    response = http.get(url, headers={"Authorization": "Bearer " + token}, allow_redirects=False, timeout=60)
    if response.status_code != 200:
        raise ValueError(f"Zenodo draft inventory unavailable (HTTP {response.status_code}).")
    doc = response.json()
    if (
        str(doc.get("id")) != str(remote_id)
        or doc.get("submitted") is not False
        or not isinstance(doc.get("files"), list)
    ):
        raise ValueError("Zenodo did not return this edition's complete editable draft.")
    out = {}
    for f in doc["files"]:
        key = f.get("filename") or f.get("key")
        if not isinstance(key, str) or key in out:
            raise ValueError("The draft inventory contains a missing or duplicate key.")
        out[key] = f
    return doc, out


def _matches(expected, remote):
    checksum = str(remote.get("checksum") or "").lower().removeprefix("md5:")
    return checksum == expected["md5"] and remote.get("filesize", remote.get("size")) == expected["size"]


def _prune_draft(cursor, local_id, base, remote_id, token, http, remote, frozen, *, prune_inherited):
    disabled = {
        str(r[0]): (r[1], r[2], r[3])
        for r in cursor.execute(
            """SELECT COALESCE(NULLIF(rfm.deposit_key,''),sf.filename), rfm.file_id, rfm.zenodo_file_checksum, rfm.zenodo_file_size
        FROM record_files_map rfm JOIN source_files sf USING(file_id)
        WHERE record_id=? AND upload_status='removal_pending'""",
            (local_id,),
        )
    }
    inherited = {}
    if prune_inherited:
        old = cursor.execute(
            """SELECT old.record_metadata_json FROM zenodo_records current JOIN zenodo_records old
            ON current.previous_record_id=old.record_id WHERE current.record_id=? AND old.record_status='published'""",
            (local_id,),
        ).fetchone()
        if old:
            inherited = {f.get("filename") or f.get("key"): f for f in json.loads(old[0]).get("files", [])}
    removed = []
    excess = sorted(remote.keys() - frozen.keys())
    for key in excess:
        item = remote[key]
        previous = inherited.get(key, {})
        inherited_matches = bool(
            previous.get("checksum")
            and previous.get("checksum") == item.get("checksum")
            and previous.get("filesize", previous.get("size")) == item.get("filesize", item.get("size"))
        )
        disabled_matches = False
        if key in disabled:
            _, checksum, size = disabled[key]
            if checksum is not None and size is not None:
                disabled_matches = _matches(
                    {"md5": str(checksum).lower().removeprefix("md5:"), "size": size}, item
                )
        if not disabled_matches and not inherited_matches:
            raise ValueError("Draft contains an unselected or independently modified file: " + key)
    for key in excess:
        # Bind every removal to this editable edition and the exact encoded key.
        url = f"{base}/api/records/{remote_id}/draft/files/" + quote(key, safe="")
        response = http.delete(
            url, headers={"Authorization": "Bearer " + token}, allow_redirects=False, timeout=60
        )
        if response.status_code not in (200, 204, 404):
            raise ValueError(f"Zenodo removal failed for {key} (HTTP {response.status_code}).")
        removed.append(key)
    for file_id, _, _ in disabled.values():
        cursor.execute(
            """UPDATE record_files_map SET upload_status='disabled', upload_timestamp=NULL,
                         zenodo_file_id=NULL,zenodo_file_key=NULL,zenodo_file_links_json=NULL
                         WHERE record_id=? AND file_id=?""",
            (local_id, file_id),
        )
    return sorted(removed)


def _verify_draft_bytes(http, base, remote_id, token, key, expected):
    url = f"{base}/api/records/{remote_id}/draft/files/" + quote(key, safe="") + "/content"
    response = http.get(
        url,
        headers={"Authorization": "Bearer " + token, "Accept-Encoding": "identity"},
        allow_redirects=False,
        stream=True,
        timeout=300,
    )
    try:
        if response.status_code != 200:
            raise ValueError(f"Zenodo draft readback failed for {key} (HTTP {response.status_code}).")
        digest, size = hashlib.sha256(), 0
        for chunk in response.iter_content(1024 * 1024):
            size += len(chunk)
            if size > expected["size"]:
                raise ValueError("Remote response exceeds the staged size: " + key)
            digest.update(chunk)
        if size != expected["size"] or digest.hexdigest() != expected["sha256"]:
            raise ValueError("Remote SHA-256 readback differs: " + key)
    finally:
        response.close()


def sync_record(
    hdpc_path, conn, cursor, local_id, payload, is_sandbox, token, http, *, upload, prune_inherited=False
):
    """Reconcile complete keys, length and authenticated repository MD5 against staged bytes."""
    remote_id = str(payload["id"])
    row = cursor.execute(
        "SELECT zenodo_record_id FROM zenodo_records WHERE record_id=?", (local_id,)
    ).fetchone()
    if not remote_id.isdecimal() or not row or str(row[0]) != remote_id:
        raise ValueError("The saved draft identity differs from the selected edition.")
    base = "https://sandbox.zenodo.org" if is_sandbox else "https://zenodo.org"
    draft, remote = draft_inventory(http, base, remote_id, token)
    # Legacy deposition metadata exposes a single license. Read the modern record
    # representation for all scoped rights on this editable edition.
    details = http.get(
        f"{base}/api/records/{remote_id}/draft",
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.inveniordm.v1+json"},
        allow_redirects=False,
        timeout=60,
    )
    if details.status_code != 200:
        raise ValueError(f"Zenodo draft metadata unavailable (HTTP {details.status_code}).")
    current = details.json()
    if (
        str(current.get("id")) != remote_id
        or current.get("is_published")
        or not isinstance(current.get("metadata"), dict)
    ):
        raise ValueError("The edition metadata could not be verified.")
    directory, frozen, mapping = stage_record(
        hdpc_path,
        cursor,
        local_id,
        {**draft, "metadata": {**draft.get("metadata", {}), **current["metadata"]}},
        is_sandbox,
    )
    removed = []
    if upload:
        removed = _prune_draft(
            cursor, local_id, base, remote_id, token, http, remote, frozen, prune_inherited=prune_inherited
        )
        if removed:
            _, remote = draft_inventory(http, base, remote_id, token)
    extras = remote.keys() - frozen.keys()
    if extras:
        raise ValueError("Draft contains unselected files: " + ", ".join(sorted(extras)))
    changed = [key for key, spec in frozen.items() if not _matches(spec, remote.get(key, {}))]
    if changed and not upload:
        raise ValueError("Draft inventory changed. Run file synchronization before publishing.")
    if changed:
        changed.sort(key=lambda name: (name == DESCRIPTOR, name))
        bucket = _origin_url(draft["links"]["bucket"], base)
        if not urlsplit(bucket).path.startswith("/api/files/"):
            raise ValueError("Invalid Zenodo upload bucket.")
        for key in changed:
            with (directory / key).open("rb") as stream:
                response = http.put(
                    bucket.rstrip("/") + "/" + quote(key, safe=""),
                    data=stream,
                    headers={"Authorization": "Bearer " + token},
                    allow_redirects=False,
                    timeout=300,
                )
            if response.status_code not in (200, 201):
                raise ValueError(f"Zenodo upload failed for {key} (HTTP {response.status_code}).")
        _, remote = draft_inventory(http, base, remote_id, token)
    if set(remote) != set(frozen) or not all(_matches(spec, remote[key]) for key, spec in frozen.items()):
        raise ValueError("Remote file set, length or checksum differs from the frozen package.")
    readback = (
        sorted(frozen)
        if os.getenv("WEBHDP_HDM_FULL_READBACK", "").lower() in {"true", "1", "yes", "on"}
        else [DESCRIPTOR]
    )
    for key in readback:
        _verify_draft_bytes(http, base, remote_id, token, key, frozen[key])
    for key, file_id in mapping.items():
        spec = frozen[key]
        cursor.execute(
            """UPDATE record_files_map SET upload_status='uploaded', upload_error=NULL,
            upload_timestamp=CURRENT_TIMESTAMP, zenodo_file_key=?, zenodo_file_checksum=?, zenodo_file_size=?
            WHERE record_id=? AND file_id=?""",
            (key, "md5:" + spec["md5"], spec["size"], local_id, file_id),
        )
    receipt = {
        "profile": "1.0.0",
        "implementation": "1.0.2",
        "record_id": remote_id,
        "stage": "draft_verified",
        "sha256_readback_keys": readback,
        "inventory_checks": ["exact_keys", "size", "md5"],
        "descriptor_sha256": frozen[DESCRIPTOR]["sha256"],
        "file_count": len(frozen),
        "removed": removed,
    }
    cursor.execute(
        "INSERT INTO zenodo_record_snapshots(record_id,snapshot_stage,payload_json) VALUES(?, 'hdm_draft_verified', ?)",
        (local_id, json.dumps(receipt)),
    )
    conn.commit()
    # The snapshot is immutable while a retry is outstanding. Once a replacement
    # verifies, the previous directory can be reclaimed; SQLite retains its receipt.
    for path in directory.parent.iterdir():
        if (
            path != directory
            and re.fullmatch(r"[a-f0-9]{64}", path.name)
            and not path.is_symlink()
            and path.is_dir()
        ):
            shutil.rmtree(path, ignore_errors=True)
    return receipt, len(changed)


def new_version_response(conn, cursor, project_id, concept, previous, base, token, http):
    """Reconnect to the one child draft of the known edition after a lost response."""
    old_id = str(previous.get("id") or "")
    if not old_id.isdecimal() or not str(concept).isdecimal():
        raise ValueError("Missing versioned predecessor identity.")
    intent = f"hdm.version.{urlsplit(base).hostname}.{concept}"
    stored = cursor.execute(
        "SELECT config_value FROM project_configuration WHERE project_id=? AND config_key=?",
        (project_id, intent),
    ).fetchone()
    headers = {"Authorization": "Bearer " + token}
    if stored:
        if str(stored[0]) != old_id:
            raise ValueError("An unfinished operation references another version of this concept.")
        response = http.get(
            f"{base}/api/deposit/depositions/{old_id}", headers=headers, allow_redirects=False, timeout=60
        )
        if response.status_code != 200:
            raise ValueError("The previous version could not be inspected for its new draft.")
        link = response.json().get("links", {}).get("latest_draft", "")
        path = urlsplit(_origin_url(link, base)).path
        if not re.fullmatch(r"/api/deposit/depositions/[0-9]+", path) or path.rsplit("/", 1)[-1] == old_id:
            raise ValueError(
                "New version acknowledgement is pending; verify the predecessor's latest draft before retrying."
            )
        response = http.get(base + path, headers=headers, allow_redirects=False, timeout=60)
        body = response.json()
        if (
            response.status_code != 200
            or str(body.get("conceptrecid")) != str(concept)
            or body.get("submitted") is not False
        ):
            raise ValueError("The new version draft could not be independently identified.")
        return response, intent
    cursor.execute(
        "INSERT INTO project_configuration(project_id,config_key,config_value) VALUES(?,?,?)",
        (project_id, intent, old_id),
    )
    conn.commit()
    response = http.post(
        f"{base}/api/deposit/depositions/{old_id}/actions/newversion",
        headers=headers,
        allow_redirects=False,
        json={},
        timeout=60,
    )
    if 400 <= response.status_code < 500 and response.status_code not in (408, 409, 429):
        cursor.execute(
            "DELETE FROM project_configuration WHERE project_id=? AND config_key=?", (project_id, intent)
        )
        conn.commit()
    return response, intent


def edition_endpoint(url, base, expected_id=None):
    """Check a repository-supplied, authenticated edition link before following it."""
    path = urlsplit(_origin_url(url, base)).path
    match = re.fullmatch(r"/api/deposit/depositions/([0-9]+)", path)
    if not match or expected_id is not None and match[1] != str(expected_id):
        raise ValueError("Unexpected edition URL.")
    return base + path
