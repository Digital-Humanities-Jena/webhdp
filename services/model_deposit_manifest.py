"""Describe the selected files of a guided model deposit and check its draft receipt."""

import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote

from hdm.package import DESCRIPTOR, verify_package


def _stage(source, target):
    try:
        os.link(source, target)
    except OSError:
        shutil.copyfile(source, target)


def prepare_manifest(directory, assets, metadata, *, record_id=None, members=None):
    """Keep local generation reports and checkpoints outside the published file set."""
    from services.hdm_deposit import build_deposit

    options = {
        "Model": ("model/gltf-binary", "3d-access", "delivery"),
        "Preview": ("image/png", "thumbnail", "thumbnail"),
        "edm": ("application/rdf+xml", "edm", "metadata"),
        "cidoc_crm": ("application/rdf+xml", "cidoc-crm", "metadata"),
        "iiif": ("application/ld+json", "iiif-presentation", "metadata"),
        "mets": ("application/xml", "mets-mods", "metadata"),
        "jsonld": ("application/ld+json", "linked-data", "metadata"),
        "Source spreadsheet": ("text/csv", "source-metadata", "metadata"),
        "Mapped metadata": ("application/json", "descriptive-metadata", "metadata"),
    }
    directory = Path(directory)
    license_value = metadata.get("license")
    if isinstance(license_value, dict):
        license_value = license_value.get("id")
    if not license_value:
        raise ValueError("Provide the model deposit's reuse terms.")
    def ref(key):
        return {"@id": key}

    nodes = [{"@id": "#terms", "@type": "CreativeWork", "name": str(license_value)}]
    primary = []
    plan = {}
    members = members or [{"title": metadata["title"], "files": assets}]
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)
        for member in members:
            entity_key = member.get("entity_key")
            prefix = "subject-" + hashlib.sha256(entity_key.encode()).hexdigest()[:24] if entity_key else "object"
            subject = {"@id": "#" + prefix, "@type": "Thing", "name": member["title"]}
            if entity_key:
                subject["identifier"] = entity_key
            nodes.append(subject)
            preview = next((asset["name"] for asset in member["files"] if asset["format"] == "Preview"), None)
            for asset in member["files"]:
                key = asset["name"]
                if Path(key).name != key or key in plan or key == DESCRIPTOR:
                    raise ValueError("Model assets must have distinct top-level filenames.")
                media, purpose, role = options[asset["format"]]
                _stage(directory / key, stage / key)
                plan[key] = {"mediaType": media, "roles": [role]}
                target = ref(quote(key, safe=""))
                rid = "#" + (prefix + "-" if entity_key else "") + purpose
                rendition = {"@id": rid, "@type": ["CreativeWork", "hdm:Representation"],
                             "name": asset["format"], "about": ref(subject["@id"]), "mainEntity": target,
                             "hdm:representationType": purpose, "hasPart": [target]}
                if purpose == "3d-access":
                    primary.append(ref(rid))
                    if preview:
                        rendition["thumbnail"] = ref(quote(preview, safe=""))
                nodes.append(rendition)
        if set(plan) != {item["name"] for item in assets}:
            raise ValueError("Every model attachment must belong to one member of the deposit.")
        receipt = build_deposit(stage, plan, title=metadata["title"], description=metadata["description"],
                                publication_date=metadata["publication_date"], license_id="#terms",
                                record_id=record_id, is_sandbox=True,
                                metadata={"root": {"mainEntity": primary[0] if len(primary) == 1 else primary}, "entities": nodes})
        os.replace(stage / DESCRIPTOR, directory / DESCRIPTOR)
    return receipt


def verify_model_draft(directory, assets, draft, expected_hash):
    """Check current bytes and exact remote inventory immediately before release."""
    directory = Path(directory)
    with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
        stage = Path(temp)
        expected = {}
        for asset in assets:
            name = asset["name"]
            if Path(name).name != name or name in expected:
                raise ValueError("Invalid asset in the model deposit.")
            target = stage / name
            _stage(directory / name, target)
            with target.open("rb") as stream:
                expected[name] = (target.stat().st_size, hashlib.file_digest(stream, "md5").hexdigest())
        receipt = verify_package(stage)
        if receipt["descriptor"]["sha256"] != expected_hash:
            raise ValueError("The reviewed deposit manifest changed.")
        files = draft.get("files")
        if not isinstance(files, list):
            raise ValueError("The Sandbox draft file inventory is missing.")
        actual = {f.get("filename"): (f.get("filesize"), str(f.get("checksum")).removeprefix("md5:"))
                  for f in files}
        if len(actual) != len(files) or actual != expected:
            raise ValueError("The current Sandbox inventory differs from the verified package.")
