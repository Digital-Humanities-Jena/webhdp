import hashlib
import json
import sqlite3
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest
from test_hdpc_zenodo_service import (
    _create_hdpc_with_source,
    _DummyResponse,
    _DummyZenodoHttp,
)

from services.hdm_deposit import build_deposit, stage_directory
from services.hdpc_local_service import (
    add_local_source_files,
    create_local_record_with_metadata,
)
from services.hdpc_zenodo_service import (
    create_api_draft,
    publish_record,
    upload_files_for_deposition,
)

DESCRIPTOR = "ro-crate-metadata.json"


class Repository(_DummyZenodoHttp):
    def __init__(self):
        super().__init__()
        self.bytes = {}
        self.reject = None

    def _draft_payload(self):
        data = super()._draft_payload()
        data["submitted"] = False
        data["files"] = [
            {
                "filename": key,
                "filesize": len(raw),
                "checksum": "md5:" + hashlib.md5(raw).hexdigest(),
                "links": {"self": f"https://sandbox.zenodo.org/api/records/9001/draft/files/{key}"},
            }
            for key, raw in self.bytes.items()
        ]
        self.draft_files = list(data["files"])
        return data

    def delete(self, url, **kwargs):
        self.bytes.pop(unquote(url.rsplit("/", 1)[-1]), None)
        return super().delete(url, **kwargs)

    def post(self, url, **kwargs):
        if url.endswith("/actions/discard"):
            self.bytes.clear()
        return super().post(url, **kwargs)

    def get(self, url, **kwargs):
        if url.endswith("/content"):
            filename = unquote(url.rsplit("/", 2)[-2])
            raw = self.bytes[filename]
            response = _DummyResponse(200, {})
            response.iter_content = lambda _size: iter([raw])
            response.close = lambda: None
            return response
        return super().get(url, **kwargs)

    def put(self, url, **kwargs):
        if "data" not in kwargs:
            return super().put(url, **kwargs)
        name = unquote(url.rsplit("/", 1)[-1])
        self.put_calls.append((name, {}))
        if self.reject == name:
            raise OSError("Transfer interrupted")
        self.bytes[name] = kwargs["data"].read()
        return _DummyResponse(201, {})


@pytest.fixture
def managed_record(tmp_path, monkeypatch):
    monkeypatch.delenv("WEBHDP_HDM_ENABLED", raising=False)
    path = str(tmp_path / "session.hdpc")
    source, _ = _create_hdpc_with_source(path, str(tmp_path))
    result = create_local_record_with_metadata(
        path, file_id=101, metadata={"title": "Object", "publication_date": "2026-12-02"}, access_token="test"
    )
    number = result["local_record_db_id"]
    remote = Repository()
    create_api_draft(path, number, access_token="test", http=remote)
    return path, number, source, remote


def test_recover_partial_and_gate_remote_changes(managed_record):
    path, number, source, remote = managed_record
    remote.reject = DESCRIPTOR

    def sync():
        return upload_files_for_deposition(path, number, access_token="test", http=remote)

    def publish():
        return publish_record(path, number, access_token="test", http=remote)

    interrupted = sync()
    assert not interrupted["success"]
    assert Path(source).name in remote.bytes, interrupted
    remote.reject = None
    outcome = sync()
    assert outcome["success"], outcome
    assert outcome["uploaded_file_count"] == 1
    assert outcome["hdm"]["file_count"] == 2
    stage = stage_directory(path, number)
    assert remote.bytes[DESCRIPTOR] == (stage / DESCRIPTOR).read_bytes()
    remote.bytes["unexpected.txt"] = b"x"
    assert not publish()["success"]
    del remote.bytes["unexpected.txt"]
    remote.bytes[Path(source).name] = b"changed outside WebHDP"
    assert not publish()["success"]
    assert sync()["success"]
    Path(source).write_bytes(b"locally revised")
    assert not publish()["success"]
    assert sync()["success"]
    assert not stage.exists()
    assert publish()["success"]


def test_reserved_descriptor_collision_holds(managed_record, tmp_path):
    path, number, _, remote = managed_record
    supplied = tmp_path / DESCRIPTOR
    supplied.write_text("{}")
    add_local_source_files(path, record_id_to_associate=number, absolute_file_paths=[str(supplied)])
    result = upload_files_for_deposition(path, number, access_token="test", http=remote)
    assert not result["success"]
    assert remote.bytes == {}


def test_grouped_native_entries_and_dependencies(tmp_path):
    archive = tmp_path / "object.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("models/object.obj", "mtllib ../materials/clay.mtl\nv 1 1 1")
        bundle.writestr("materials/clay.mtl", 'newmtl clay\nmap_Kd -s 1 1 1 "../tex/clay color.png"')
        bundle.writestr("tex/clay color.png", b"sample")
        bundle.writestr("bad.gltf", '{"images":[{"uri":"https://example.org/external.png"}]}')
        bundle.writestr("scene.gltf", '{"buffers":[{"uri":"data.bin"}]}')
        bundle.writestr("data.bin", b"sample")
    receipt = build_deposit(
        tmp_path,
        {archive.name: {}},
        title="Collection",
        description="Two native formats.",
        publication_date="2026-12-02",
        license_id="#rights",
        identifier="urn:uuid:4121887b-00d8-47d1-926b-215394a8e42a",
        entities=[
            {
                "entity_key": "0001",
                "title": "Object",
                "files": [
                    {
                        "deposit_key": "object.zip",
                        "file_purpose": "source_bundle",
                        "member_path": "models/object.obj",
                    }
                ],
            }
        ],
        collection_namespace="https://example.org/items",
    )
    assert receipt["collection_indexes"][0]["rows"] == 1
    graph = json.loads((tmp_path / DESCRIPTOR).read_text())["@graph"]
    reps = {e["name"]: e for e in graph if "hdm:Representation" in e.get("@type", [])}
    assert len(reps["object.obj"]["hasPart"]) == 3
    assert len(reps["scene.gltf"]["hasPart"]) == 2
    assert "bad.gltf" not in reps
    key = json.loads((tmp_path / "hdm-collection-index.jsonl").read_text())
    assert key["id"] == "0001" and key["member"] == "models/object.obj"


def test_private_receipts_excluded_from_share(managed_record):
    from services.hdpc_shared_export_service import create_sanitized_shared_export

    path, number, _, remote = managed_record
    assert upload_files_for_deposition(path, number, http=remote, access_token="test")["success"]
    with sqlite3.connect(path) as database:
        database.execute(
            "INSERT INTO zenodo_record_snapshots(record_id,snapshot_stage,payload_json) VALUES(?, 'lod_generation:private-id', '{}')",
            (number,),
        )
    output = Path(
        create_sanitized_shared_export(
            path, source_session_id=1, source_institution_id=1, source_owner_user_id=1
        )
    )
    try:
        with sqlite3.connect(output) as database:
            assert not database.execute(
                "SELECT 1 FROM zenodo_record_snapshots WHERE snapshot_stage GLOB 'hdm_*' OR snapshot_stage GLOB 'lod_generation:*'"
            ).fetchone()
    finally:
        output.unlink()


def test_version_acknowledgement_is_recovered_without_second_creation(managed_record):
    from services.hdm_deposit import new_version_response

    path, _, _, _ = managed_record
    base = "https://sandbox.zenodo.org"

    class VersionTransport:
        posts = 0

        def post(self, url, **kwargs):
            self.posts += 1
            assert url.endswith("/9001/actions/newversion")
            raise OSError("Uncertain response")

        def get(self, url, **kwargs):
            if url.endswith("/9001"):
                return _DummyResponse(
                    200, {"links": {"latest_draft": base + "/api/deposit/depositions/9002"}}
                )
            return _DummyResponse(200, {"id": 9002, "submitted": False, "conceptrecid": "7001"})

    remote = VersionTransport()
    with sqlite3.connect(path) as conn:
        with pytest.raises(OSError):
            new_version_response(conn, conn.cursor(), 1, "7001", {"id": 9001}, base, "test", remote)
        response, _ = new_version_response(conn, conn.cursor(), 1, "7001", {"id": 9001}, base, "test", remote)
    assert response.json()["id"] == 9002 and remote.posts == 1


def test_geometric_detail_uses_matching_bytes_and_metrics(tmp_path):
    import struct

    scene = json.dumps({"asset": {"version": "2.0"}}, separators=(",", ":")).encode()
    scene += b" " * (-len(scene) % 4)
    content = struct.pack("<4sIII4s", b"glTF", 2, 20 + len(scene), len(scene), b"JSON") + scene
    (tmp_path / "model.glb").write_bytes(content)
    levels = {
        label: {"sha256": str(index) * 64, "bytes": 99, "triangles": 4}
        for index, label in enumerate(("high", "medium", "low"))
    }
    levels["medium"].update(sha256=hashlib.sha256(content).hexdigest(), bytes=len(content), triangles=14)
    (tmp_path / "report.json").write_text(
        json.dumps({"component": "geometric_lod_generator", "levels": levels})
    )
    build_deposit(
        tmp_path,
        {"model.glb": {"roles": ["source"]}, "report.json": {"roles": ["metadata"]}},
        title="Detail example",
        description="Native source.",
        publication_date="2026-12-02",
        license_id="#terms",
        geometry_reports=["report.json"],
    )
    graph = json.loads((tmp_path / DESCRIPTOR).read_bytes())["@graph"]
    assert {node["value"] for node in graph if node.get("@type") == "PropertyValue"} == {"medium", 14}
    root = next(n for n in graph if n["@id"] == "./")
    main_ids = {ref["@id"] for ref in root["mainEntity"]}
    assert [n["name"] for n in graph if n["@id"] in main_ids] == ["model.glb"]


def test_mixed_rights_remain_scoped_in_deposit_metadata(managed_record):
    path, number, _, remote = managed_record
    remote.draft_metadata["rights"] = [
        {"id": "cc-by-4.0", "title": {"en": "CC BY 4.0"}},
        {"id": "cc0-1.0", "title": {"en": "CC0"}},
    ]
    result = upload_files_for_deposition(path, number, http=remote, access_token="test")
    assert result["success"], result
    graph = json.loads(remote.bytes[DESCRIPTOR])["@graph"]
    root = next(n for n in graph if n["@id"] == "./")
    rights = next(n for n in graph if n["@id"] == root["license"]["@id"])
    assert "CC BY 4.0" in rights["description"] and "CC0" in rights["description"]
    assert all("license" not in file for file in graph if file.get("@type") == "File")


def test_corrected_version_removes_only_matching_inherited_data(managed_record):
    from services.hdpc_zenodo_service import create_new_version_with_files

    path, number, source, remote = managed_record
    old_bytes = b"superseded version"
    older = {
        "filename": "old.txt",
        "checksum": "md5:" + hashlib.md5(old_bytes).hexdigest(),
        "filesize": len(old_bytes),
    }
    previous = {
        "id": 9000,
        "conceptrecid": "7001",
        "submitted": True,
        "state": "done",
        "files": [older],
        "metadata": {"title": "Original", "version": "0.0.1"},
    }
    with sqlite3.connect(path) as database:
        database.execute(
            """UPDATE zenodo_records SET record_status='published',concept_rec_id='7001',
                         zenodo_record_id='9000',record_metadata_json=?,version='0.0.1' WHERE record_id=?""",
            (json.dumps(previous), number),
        )
    remote.bytes["old.txt"] = old_bytes
    result = create_new_version_with_files(
        path,
        concept_rec_id="7001",
        is_sandbox=True,
        source_file_path=source,
        absolute_file_paths=[source],
        publish=False,
        access_token="test",
        http=remote,
    )
    assert result["success"], result
    assert "old.txt" not in remote.bytes
    doc = json.loads(remote.bytes[DESCRIPTOR])
    assert (
        next(n for n in doc["@graph"] if n["@id"] == "./")["identifier"]
        == "https://sandbox.zenodo.org/records/9001"
    )
    with sqlite3.connect(path) as database:
        assert (
            json.loads(
                database.execute(
                    "SELECT record_metadata_json FROM zenodo_records WHERE record_id=?", (number,)
                ).fetchone()[0]
            )
            == previous
        )


def test_full_remote_witness_detects_different_same_length_bytes(managed_record, monkeypatch):
    path, number, source, remote = managed_record
    monkeypatch.setenv("WEBHDP_HDM_FULL_READBACK", "1")
    outcome = upload_files_for_deposition(path, number, http=remote, access_token="test")
    assert set(outcome["hdm"]["sha256_readback_keys"]) == {DESCRIPTOR, Path(source).name}
    get = remote.get

    def corrupt(url, **kwargs):
        response = get(url, **kwargs)
        if url.endswith("/model.glb/content"):
            response.iter_content = lambda size: iter([b"abc"])
        return response

    remote.get = corrupt
    result = publish_record(path, number, http=remote, access_token="test")
    assert not result["success"] and "SHA-256" in result["error"]
    assert not any(url.endswith("/actions/publish") for url, _ in remote.post_calls)


def test_grouped_draft_requires_descriptor_when_single_item_default_is_disabled(managed_record, monkeypatch):
    from services.hdm_deposit import enable_new, managed

    path, number, _, _ = managed_record
    monkeypatch.setenv("WEBHDP_HDM_ENABLED", "false")
    with sqlite3.connect(path) as database:
        database.execute(
            "DELETE FROM zenodo_record_snapshots WHERE record_id=? AND snapshot_stage='hdm_managed'",
            (number,),
        )
        enable_new(database.cursor(), number)
        assert not managed(database.cursor(), number)
        database.execute(
            "INSERT INTO deposit_record_layout (record_id,layout,group_key,title) VALUES(?, 'grouped', 'a', 'Part of collection')",
            (number,),
        )
        enable_new(database.cursor(), number)
        assert managed(database.cursor(), number)


def test_shared_carrier_renditions_only_describe_the_assigned_members(tmp_path):
    import zipfile
    from hdm.reader import representations
    from services.hdm_deposit import build_deposit

    entities = []
    with zipfile.ZipFile(tmp_path / "scans.zip", "w") as archive:
        for index in range(3):
            key = f"R-{index}"
            member = f"{key}/roll.tif"
            archive.writestr(member, key.encode())
            entities.append({"title": key, "entity_key": key, "files": [
                {"deposit_key": "scans.zip", "member_path": member, "file_purpose": "source_bundle"}]})
    receipt = build_deposit(tmp_path, {"scans.zip": {"roles": ["source-package"], "inventory": "complete"}},
                            title="Roll collection", description="Three scans in one carrier",
                            publication_date="2026-01-01", license_id="https://creativecommons.org/publicdomain/zero/1.0/",
                            collection_namespace="urn:example:rolls", entities=entities)
    assert receipt["status"] == "verified"
    views = representations(json.loads((tmp_path / "ro-crate-metadata.json").read_bytes()))
    assert len(views) == 3
    assert all(v["entry"]["member"] == v["subject"] + "/roll.tif" for v in views)
