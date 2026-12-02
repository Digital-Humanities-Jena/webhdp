"""Run inside the existing WebHDP allocation. All transport targets are edition scoped."""

from datetime import date
import fcntl
import hashlib
from importlib.metadata import version
import json
import mimetypes
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unicodedata import category
from urllib.parse import quote, urlsplit

import requests


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, sort_keys=True))
    os.replace(temporary, path)


def hashes(path):
    from hdm.package import regular_file
    md5, sha = hashlib.md5(usedforsecurity=False), hashlib.sha256()
    with regular_file(path) as (stream, size):
        while block := stream.read(1024 * 1024):
            md5.update(block)
            sha.update(block)
    return size, md5.hexdigest(), sha.hexdigest()


def file_listing(draft):
    files = draft.get("files")
    if not isinstance(files, list) or draft.get("submitted") is not False:
        raise ValueError("An unpublished draft with a complete file listing is required.")
    entries = {item["filename"]: (item["filesize"], item["checksum"].removeprefix("md5:")) for item in files}
    if len(files) != len(entries):
        raise ValueError("Duplicate draft file keys.")
    return entries


def membership(files):
    """Normalize set-valued assignments before signing the request or allocating a draft."""
    labels = {}
    normalized = []
    grouped = any("subjects" in item.get("metadata", {}) for item in files)
    for item in sorted(files, key=lambda row: row["name"]):
        options = dict(item.get("metadata", {}))
        if grouped:
            assignments = options.get("subjects")
            if not isinstance(assignments, list) or not assignments:
                raise ValueError("Explicit membership requires a nonempty subjects list on every file.")
            keys = set()
            for subject in assignments:
                if not isinstance(subject, dict) or set(subject) != {"id", "name"}:
                    raise ValueError("Every subject needs exactly id and name.")
                key, label = subject["id"], subject["name"]
                if not all(isinstance(s, str) and s and s == s.strip() and all(category(c) not in {"Cc", "Cs"} for c in s) for s in (key, label)):
                    raise ValueError("Subject identifiers and names must be nonempty printable text.")
                if key in keys or labels.setdefault(key, label) != label:
                    raise ValueError("A subject has a repeated assignment or inconsistent name.")
                keys.add(key)
            options["subjects"] = [{"id": key, "name": labels[key]} for key in sorted(keys)]
        normalized.append({**item, "metadata": options})
    return normalized, labels


def edition_fields(metadata, fallback_day, declared=None):
    if not isinstance(metadata, dict):
        raise ValueError("The repository draft metadata is missing.")
    def value(source, key):
        data = source.get(key)
        if key == "license" and isinstance(data, dict):
            data = data.get("id")
        if data is not None and not isinstance(data, str):
            raise ValueError("The draft has an unsupported rights or description field.")
        return (data or "").strip()

    for field in ("license", "access_conditions", "access_right"):
        if declared and field in declared and value(declared, field) != value(metadata, field):
            raise ValueError("Declared terms conflict with the confirmed repository metadata.")
    title, description = value(metadata, "title"), value(metadata, "description")
    license_id, conditions = value(metadata, "license"), value(metadata, "access_conditions")
    if not (title and description and (license_id or conditions)):
        raise ValueError("The draft requires a title, description and applicable terms.")
    return {"title": title, "description": description, "terms": license_id or conditions,
            "conditions": conditions if license_id else "", "access": value(metadata, "access_right"),
            "day": value(metadata, "publication_date") or fallback_day}


def description_graph(stage, plan, files, labels, fields):
    from hdm.graph import physical_id
    from hdm.package import build_package

    entities = [{"@id": "#terms", "@type": "CreativeWork", "name": fields["terms"]}]
    if fields["conditions"]:
        entities[0]["description"] = fields["conditions"]
    subjects = {}
    for key in sorted(labels):
        fragment = "#subject-" + hashlib.sha256(key.encode()).hexdigest()[:24]
        subjects[key] = fragment
        entities.append({"@id": fragment, "@type": "Thing", "name": labels[key], "identifier": key})
    if not subjects:
        entities.append({"@id": "#subject", "@type": "Thing", "name": fields["title"]})
    renditions = []
    for number, item in enumerate(files, 1):
        entry = physical_id(item["name"])
        targets = [subjects[s["id"]] for s in item["metadata"]["subjects"]] if subjects else ["#subject"]
        for subject in targets:
            rid = ("#representation-" + hashlib.sha256((subject + "\0" + entry).encode()).hexdigest()[:24]
                   if subjects else f"#rendition-{number}")
            entities.append({"@id": rid, "@type": ["CreativeWork", "hdm:Representation"],
                             "name": item["name"], "about": {"@id": subject}, "mainEntity": {"@id": entry},
                             "hasPart": [{"@id": entry}], "hdm:representationType": item["metadata"].get("representationType") or "other"})
            renditions.append({"@id": rid})
    return build_package(stage, plan, name=fields["title"], description=fields["description"],
                         date_published=fields["day"], license_id="#terms",
                         metadata={"root": {"mainEntity": renditions}, "entities": entities})


def run(payload, http):
    from hdm.package import DESCRIPTOR, regular_file, verify_package, write_manifest

    if version("heritage-deposit-manifest") != "1.0.2":
        raise RuntimeError("The allocation requires Heritage Deposit Manifest 1.0.2.")
    base = payload["api_base"]
    origins = {"production": "https://zenodo.org", "sandbox": "https://sandbox.zenodo.org"}
    if origins.get(payload["environment"]) != base:
        raise ValueError("Invalid repository origin.")
    metadata = payload.get("metadata") or {}
    files, labels = membership(payload["files"])
    keys = [item["name"] for item in files]
    if not keys or DESCRIPTOR in keys or len(keys) != len(set(keys)) or any(not key or Path(key).name != key or key in {".", ".."} for key in keys):
        raise ValueError("Conflicting deposit filenames.")
    if not isinstance(metadata, dict):
        raise ValueError("Supply the draft metadata as an object.")
    inventory = {item["name"]: hashes(Path(item["remote_path"])) for item in files}
    fingerprint = hashlib.sha256(json.dumps([base, payload.get("deposition_id"), metadata, files, inventory],
                                             sort_keys=True).encode()).hexdigest()
    directory = Path(payload["workspace"]) / ".deposit-operations" / fingerprint
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    state_path = directory / "operation.json"
    api = base + "/api/deposit/depositions"

    def request(method, url, codes, **kwargs):
        response = http.request(method, url, allow_redirects=False, timeout=(15, 7200), **kwargs)
        if response.status_code not in codes:
            raise RuntimeError("Zenodo could not confirm the requested draft operation.")
        return response.json()

    with (directory / "lock").open("a") as lock, tempfile.TemporaryDirectory(dir=directory) as temporary:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stage = Path(temporary)
        plan = {}
        for item in files:
            key = item["name"]
            with regular_file(Path(item["remote_path"])) as (source, _), (stage / key).open("xb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            if hashes(stage / key) != inventory[key]:
                raise ValueError("An input changed during staging.")
            media = item["metadata"].get("mediaType") or mimetypes.guess_type(key)[0] or "application/octet-stream"
            plan[key] = {"mediaType": media, "roles": item["metadata"].get("roles") or ["other"]}
            if media == "application/zip":
                plan[key]["inventory"] = item["metadata"].get("inventory", "complete")
        state = json.loads(state_path.read_bytes()) if state_path.exists() else {}
        identity = payload.get("deposition_id") or state.get("id")
        day = state.get("date") or date.today().isoformat()
        fields = graph = None
        if not identity:
            fields = edition_fields(metadata, day)
            graph = description_graph(stage, plan, files, labels, fields)
            if state:
                raise RuntimeError("Draft creation is unconfirmed. Reconcile the existing operation.")
            save(state_path, {"date": day, "phase": "creating"})
            created = request("POST", api, {201}, json={"metadata": metadata})
            identity = str(created["id"])
            save(state_path, {"date": day, "id": identity})
        if not str(identity).isascii() or not str(identity).isdigit():
            raise ValueError("Unexpected draft identifier.")
        url = f"{api}/{identity}"
        draft = request("GET", url, {200})
        if str(draft["id"]) != str(identity):
            raise ValueError("Unexpected draft identity.")
        existing = file_listing(draft)
        if set(existing) - set(keys) - {DESCRIPTOR}:
            raise ValueError("The draft contains unexpected files.")
        bucket = draft["links"]["bucket"].rstrip("/")
        target = urlsplit(bucket)
        if (target.scheme != "https" or target.netloc != urlsplit(base).netloc or target.query or target.fragment
                or not target.path.startswith("/api/files/") or ".." in target.path):
            raise ValueError("Unexpected bucket origin.")
        confirmed = edition_fields(draft.get("metadata"), day, metadata)
        if graph is None or fields != confirmed:
            graph = description_graph(stage, plan, files, labels, confirmed)
        # HDM 1.0.2 identifies the profile by its 1.0 IRI but ships a historical display label.
        next(node for node in graph["@graph"] if "Profile" in node.get("@type", []))["name"] = "Heritage Deposit Manifest 1.0.0"
        dataset = next(node for node in graph["@graph"] if node["@id"] == "./")
        dataset["identifier"] = f"{base}/records/{identity}"
        write_manifest(stage, graph)
        receipt = verify_package(stage)
        if state.get("descriptor") and state["descriptor"] != receipt["descriptor"]:
            raise ValueError("The reviewed edition metadata or descriptor changed.")
        inventory[DESCRIPTOR] = hashes(stage / DESCRIPTOR)
        if any(value != inventory[key][:2] for key, value in existing.items()):
            raise ValueError("Draft contains different bytes under an expected name.")
        save(state_path, {"date": day, "id": identity, "descriptor": receipt["descriptor"]})
        for key, (size, md5, sha) in inventory.items():
            if key in existing:
                continue
            with (stage / key).open("rb") as stream:
                row = request("PUT", bucket + "/" + quote(key, safe=""), {200, 201}, data=stream)
            if (row.get("size"), str(row.get("checksum")).removeprefix("md5:")) != (size, md5):
                raise ValueError("Upload verification failed.")
        final = request("GET", url, {200})
        if str(final["id"]) != str(identity) or file_listing(final) != {key: value[:2] for key, value in inventory.items()}:
            raise ValueError("Draft inventory changed.")
        if edition_fields(final.get("metadata"), day, metadata) != confirmed:
            raise ValueError("The repository metadata changed during upload.")
        os.replace(stage / DESCRIPTOR, directory / DESCRIPTOR)
        paths = {item["name"]: item["remote_path"] for item in files}
        paths[DESCRIPTOR] = str(directory / DESCRIPTOR)
        return {"success": True, "environment": payload["environment"], "deposition_id": str(identity),
                "bucket_url": bucket, "hdm": receipt["descriptor"], "publish_requested": False,
                "uploaded_files": [{"name": key, "remote_path": paths[key], "size_bytes": values[0],
                                    "response": {"sha256": values[2], "draft_inventory_matched": True}}
                                   for key, values in inventory.items()]}


if __name__ == "__main__":
    try:
        os.umask(0o077)
        payload = json.load(sys.stdin)
        with requests.Session() as session:
            session.trust_env = False
            session.headers["Authorization"] = "Bearer " + payload["access_token"]
            print(json.dumps(run(payload, session)))
    except Exception:
        print(json.dumps({"success": False, "error": "HDM draft verification failed. Check the allocation runtime, input plan and draft inventory."}))
        sys.exit(1)
