"""Stage entity-specific model exports together for a single Sandbox edition."""

import json
import shutil
import tempfile
from pathlib import Path

from hdm.package import DESCRIPTOR, verify_package

from external_code.webhdp_link_zenodo.runner import draft_id, save_json
from services.deposit_layout_service import scoped_attachment_key
from services.lod_artifact_service import FILENAMES
from services.model_deposit_manifest import prepare_manifest
from services.model_deposit_metadata import generate_deposit_metadata


def _member_files(record):
    key = record["sample_id"]
    originals = [(file["format"], file["name"]) for file in record["files"]]
    return [
        {"format": fmt, "name": scoped_attachment_key(key, name)}
        for fmt, name in [*originals, *FILENAMES.items()]
    ]


def group_package(destination, mapped_records, metadata, draft, report):
    """Seal the entire reviewed package before the first upload and reuse it across retries."""
    sealed = destination / "grouped"
    members = [
        {
            "entity_key": record["sample_id"],
            "title": mapped["zenodo"]["title"],
            "files": _member_files(record),
        }
        for mapped, record, _, _ in mapped_records
    ]
    assets = [file for member in members for file in member["files"]]
    keys = [file["name"] for file in assets]
    if len(set(keys)) != len(keys):
        raise ValueError("Each model in this deposit needs a distinct identity.")
    edition = draft_id(draft)
    if not sealed.exists():
        with tempfile.TemporaryDirectory(dir=destination) as temp:
            stage = Path(temp) / "grouped"
            files = stage / "files"
            files.mkdir(parents=True)
            for (mapped, record, record_dir, _), member in zip(
                mapped_records, members, strict=True
            ):
                key = member["entity_key"]
                label = member["title"]
                for original in record["files"]:
                    shutil.copyfile(
                        record_dir / original["name"],
                        files / scoped_attachment_key(key, original["name"]),
                    )
                outputs = generate_deposit_metadata(
                    record_dir,
                    draft=draft,
                    metadata=mapped,
                    entity_key=key,
                    main_file_key=scoped_attachment_key(key, "model.glb"),
                    additional_files=[
                        {
                            "key": scoped_attachment_key(key, f["name"]),
                            "size": f["size"],
                        }
                        for f in record["files"]
                    ],
                    progress=lambda standard, i, total, label=label: report(
                        "generating_metadata",
                        f"{label} · {min(i + 1, total)} of {total} formats",
                    ),
                )
                for name in outputs.values():
                    shutil.copyfile(
                        record_dir / name, files / scoped_attachment_key(key, name)
                    )
            receipt = prepare_manifest(
                files, assets, metadata, record_id=edition, members=members
            )
            save_json(
                stage / "receipt.json",
                {
                    "edition": edition,
                    "title": metadata["title"],
                    "sha256": receipt["descriptor"]["sha256"],
                },
            )
            stage.rename(sealed)
    files = sealed / "files"
    receipt = verify_package(files)
    before = json.loads((sealed / "receipt.json").read_text())
    if before != {
        "edition": edition,
        "title": metadata["title"],
        "sha256": receipt["descriptor"]["sha256"],
    } or {f.name for f in files.iterdir()} != set(keys) | {DESCRIPTOR}:
        raise ValueError(
            "The reviewed grouped deposit changed. Inspect the saved package before retrying."
        )
    descriptor = {"name": DESCRIPTOR, "format": "Heritage Deposit Manifest"}
    for asset in [*assets, descriptor]:
        asset.update(
            size=(files / asset["name"]).stat().st_size,
            path=f"grouped/files/{asset['name']}",
        )
    for (_, record, _, _), member in zip(mapped_records, members, strict=True):
        record.update(files=member["files"], entity_key=member["entity_key"])
    return files, assets + [descriptor], descriptor, receipt
