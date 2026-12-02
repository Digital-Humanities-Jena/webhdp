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


def run(payload, http):
    from hdm.package import DESCRIPTOR, build_package, verify_package, write_manifest

    if version("heritage-deposit-manifest") != "1.0.2":
        raise RuntimeError("The allocation requires Heritage Deposit Manifest 1.0.2.")
    base = payload["api_base"]
    origins = {"production": "https://zenodo.org", "sandbox": "https://sandbox.zenodo.org"}
    if origins.get(payload["environment"]) != base:
        raise ValueError("Invalid repository origin.")
    metadata = payload["metadata"]
    files = payload["files"]
    keys = [item["name"] for item in files]
    if not keys or DESCRIPTOR in keys or len(keys) != len(set(keys)) or any(not key or Path(key).name != key or key in {".", ".."} for key in keys):
        raise ValueError("Conflicting deposit filenames.")
    terms = metadata.get("license") or metadata.get("access_conditions")
    if isinstance(terms, dict):
        terms = terms.get("id")
    if not all(isinstance(value, str) and value.strip() for value in (terms, metadata.get("title"), metadata.get("description"))):
        raise ValueError("Provide the title, description and applicable terms before requesting a draft.")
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
            from hdm.package import regular_file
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
        day = metadata.get("publication_date") or state.get("date") or date.today().isoformat()
        entities = [{"@id": "#terms", "@type": "CreativeWork", "name": terms},
                    {"@id": "#subject", "@type": "Thing", "name": metadata["title"]}]
        renditions = []
        for number, item in enumerate(files, 1):
            rendition = {"@id": f"#rendition-{number}"}
            entry = {"@id": quote(item["name"], safe="")}
            entities.append({**rendition, "@type": ["CreativeWork", "hdm:Representation"],
                             "name": item["name"], "about": {"@id": "#subject"}, "mainEntity": entry,
                             "hasPart": [entry], "hdm:representationType": item["metadata"].get("representationType") or "other"})
            renditions.append(rendition)
        root = {"mainEntity": renditions}
        graph = build_package(stage, plan, name=metadata["title"], description=metadata["description"],
                              date_published=day, license_id="#terms", metadata={"root": root, "entities": entities})
        if not identity:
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
        dataset = next(node for node in graph["@graph"] if node["@id"] == "./")
        dataset["identifier"] = f"{base}/records/{identity}"
        write_manifest(stage, graph)
        receipt = verify_package(stage)
        inventory[DESCRIPTOR] = hashes(stage / DESCRIPTOR)
        if any(value != inventory[key][:2] for key, value in existing.items()):
            raise ValueError("Draft contains different bytes under an expected name.")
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
        os.replace(stage / DESCRIPTOR, directory / DESCRIPTOR)
        save(state_path, {"date": day, "id": identity, "descriptor": receipt["descriptor"]})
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
