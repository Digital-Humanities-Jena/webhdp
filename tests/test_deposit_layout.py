"""One physical grouped deposit retains the identity and files of every MSF row."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest

from database.database import db
from database.models import BatchFileMetadata, PipelineRun
from routes.session_routes import session_bp
from services import deposit_layout_service as deposits
from services.edm_service import EdmService
from services.hdpc_scan_service import create_and_scan_hdpc_project
from services.hdpc_schema_service import connect_hdpc
from services.hdpc_zenodo_service import create_api_draft, upload_files_for_deposition
from services.iiif_service import IiifService
from services.mets_service import MetsService
from services.pipeline_checkpoints import journal
from services.submission_pipeline_service import execute_submission_pipeline
from test_hdm_deposit import Repository
from test_mesh_optimizer_component import glb
from test_submission_readiness import workspace
from test_pipeline_checkpoints import continuation


@pytest.fixture
def campaign(workspace, monkeypatch):
    app, native, session, user, source, metadata, payload, headers = workspace
    monkeypatch.setenv("ZENODO_SANDBOX_API_KEY", "local-test-credential")
    app.config["ENABLE_LOCAL_EDM_VALIDATION"] = False
    app.edm_service, app.iiif_service, app.mets_service = EdmService(), IiifService(), MetsService()
    app.register_blueprint(session_bp, url_prefix="/api/v1/sessions")
    paths = []
    for name in ("east", "west"):
        parent = source.parent / name
        parent.mkdir()
        path = glb(parent / "object.glb", scenes=[{"nodes": [0]}], nodes=[{"mesh": 0}])
        paths.append(str(path))
        entity_metadata = {
            **json.loads(metadata.field_value),
            "title": f"{name.title()} arch",
            "_external_identifier": f"ARC+{name}",
            "description": f"Survey of the {name} gate.",
        }
        db.session.add(
            BatchFileMetadata(
                session_id=session.id,
                filename=f"{name}/object.glb",
                metadata_json=json.dumps(entity_metadata),
            )
        )
    db.session.commit()
    assert create_and_scan_hdpc_project(
        hdpc_path=session.hdpc_path,
        data_in_path=str(source.parent),
        data_out_path=str(source.parents[1] / "outputs"),
        project_name="Architectural survey",
        short_code="ARCH",
        modalities=["3d_model"],
        batch_entity="subdirectory",
        scan_options={"extensions": [".glb"], "primarysourceext": ".glb"},
    )["success"]
    return app, native, session, user, {**payload, "local_file_paths": paths}, headers


def test_grouped_submission_writes_each_subject_and_only_one_draft(campaign, monkeypatch):
    from rdflib import Graph, RDF, URIRef
    from urllib.parse import unquote

    monkeypatch.setenv("WEBHDP_HDM_ENABLED", "false")
    app, native, session, user, payload, headers = campaign
    url = f"/api/v1/sessions/{session.id}"
    client = app.test_client()
    assert client.get(url + "/deposit-layout", headers=headers).json["data"]["layout"] == "per_entity"
    group = {"layout": "grouped", "title": "Gate survey", "groups": []}
    assert client.put(url + "/deposit-layout", json=group, headers=headers).json["data"] == group

    class CampaignRepository(Repository):
        def post(self, url, **kwargs):
            if url.endswith("/deposit/depositions"):
                self.draft_metadata = dict(kwargs["json"]["metadata"])
            return super().post(url, **kwargs)

    fake = CampaignRepository()

    def draft(path, rid, **opts):
        return create_api_draft(path, rid, http=fake, **opts)

    calls = []

    def upload(path, rid, **opts):
        membership = deposits.record_entities(path, rid)
        for entity in membership["entities"]:
            assert len(entity["files"]) > 1, entity
        calls.append(rid)
        return upload_files_for_deposition(path, rid, http=fake, **opts)

    pending = native.create_pending_run(
        "metadata_only",
        session_id=session.id,
        initiated_by_user_id=user.id,
        request_payload={**payload, "request_id": str(uuid4())},
    )
    with (
        patch("services.native_pipeline_system.create_local_zenodo_draft", side_effect=draft) as create,
        patch("services.native_pipeline_system.upload_local_zenodo_files", side_effect=upload),
    ):
        result = execute_submission_pipeline(
            "metadata_only",
            payload["local_file_paths"],
            session.id,
            precreated_run_public_id=pending["run_id"],
        )
    outcome = result["result"]
    assert outcome["success"], [(r.get("error"), r.get("warnings")) for r in outcome["details"]]
    assert create.call_count == len(calls) == 1
    (rid,) = calls
    assert "ro-crate-metadata.json" in fake.bytes
    descriptor = json.loads(fake.bytes["ro-crate-metadata.json"])
    assert descriptor["@graph"] and "Gate survey" in json.dumps(descriptor)
    assert {r["record_id"] for r in outcome["details"]} == {rid}
    assert {r["entity_key"] for r in outcome["details"]} == {"ARC+east", "ARC+west"}
    saved = journal(PipelineRun.query.filter_by(public_id=pending["run_id"]).one())
    assert len(saved) == 2 and len({r["state"]["file_path"] for r in saved.values()}) == 2
    data = client.get(url + f"/records/{rid}/entities?page=1", headers=headers).json["data"]
    assert data["title"] == "Gate survey" and data["total"] == 2 and not data["has_more"]
    found = client.get(
        url + f"/records/{rid}/entities", query_string={"q": "ARC+west"}, headers=headers
    ).json["data"]
    assert found["matched"] == 1 and found["total"] == 2
    assert [member["entity_key"] for member in found["entities"]] == ["ARC+west"]
    subjects, datasets, manifests, canvases, bodies = set(), set(), set(), set(), set()
    with connect_hdpc(session.hdpc_path) as connection:
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
        for entity in data["entities"]:
            label = entity["entity_key"].split("+")[1]
            assert entity["title"] == f"{label.title()} arch"
            files = {f["deposit_key"]: f["file_id"] for f in entity["files"]}
            expected_prefix = hashlib.sha256(entity["entity_key"].encode()).hexdigest()[:20] + "-"
            keys = [k for k in files if k.startswith(expected_prefix)]
            assert len(keys) == 5, files
            for key in keys:
                (path,) = connection.execute(
                    "SELECT absolute_path FROM source_files WHERE file_id=?", (files[key],)
                ).fetchone()
                assert Path(path).read_bytes() == fake.bytes[key]
                assert label in Path(path).read_text()
            (main,) = [f["deposit_key"] for f in entity["files"] if f["file_purpose"] == "main"]
            edm = Graph().parse(data=fake.bytes[expected_prefix + "edm.xml"], format="xml")
            (cho,) = edm.subjects(RDF.type, URIRef("http://www.europeana.eu/schemas/edm/ProvidedCHO"))
            assert any(main in str(uri) for uri in edm.all_nodes())
            subjects.add(cho)
            crm = Graph().parse(data=fake.bytes[expected_prefix + "cidoc-crm.xml"], format="xml")
            (dataset,) = [
                uri
                for uri in crm.subjects(
                    RDF.type, URIRef("http://www.cidoc-crm.org/cidoc-crm/E73_Information_Object")
                )
                if str(uri).endswith("-dataset")
            ]
            datasets.add(dataset)
            manifest = json.loads(fake.bytes[expected_prefix + "iiif.json"])
            canvas = manifest["items"][0]
            body = canvas["items"][0]["items"][0]["body"]["id"]
            assert main in unquote(body)
            assert expected_prefix + "iiif.json" in unquote(manifest["id"])
            manifests.add(manifest["id"])
            canvases.add(canvas["id"])
            bodies.add(body)
    assert all(len(values) == 2 for values in (subjects, datasets, manifests, canvases, bodies))
    assert not any("/actions/publish" in u for u, _ in fake.post_calls)


def test_partial_declared_group_is_rejected_without_record_creation(campaign):
    _, native, session, user, payload, _ = campaign
    before = native.check_submission_readiness("guarded_lod", session.id, payload, user.id)
    deposits.save_layout(
        session.hdpc_path,
        {
            "layout": "grouped",
            "title": "",
            "groups": [
                {
                    "key": "gates",
                    "title": "Gate survey",
                    "entity_paths": ["east/object.glb", "west/object.glb"],
                }
            ],
        },
    )
    after = native.check_submission_readiness("guarded_lod", session.id, payload, user.id)
    assert before["ready"] and after["ready"], (before, after)
    assert before["readiness_token"] != after["readiness_token"]
    partial = native.check_submission_readiness(
        "guarded_lod", session.id, {**payload, "local_file_paths": payload["local_file_paths"][:1]}, user.id
    )
    assert not partial["ready"] and any("every member" in b["message"] for b in partial["blockers"])
    with connect_hdpc(session.hdpc_path) as conn:
        assert conn.execute("SELECT count(*) FROM zenodo_records").fetchone()[0] == 0


def test_grouped_retry_reuses_distinct_member_checkpoints(continuation):
    from test_pipeline_checkpoints import execute, retry_payload

    _, _, session, _, payload, _, adapter = continuation
    deposits.save_layout(session.hdpc_path, {"layout": "grouped", "title": "Two models", "groups": []})
    run, result = execute(continuation, payload)
    assert not result["result"]["success"]
    retry = retry_payload(continuation, run)
    assert len(retry["record_ids"]) == 1
    adapter.fail = False
    retried, result = execute(continuation, retry)
    assert result["result"]["success"], result
    assert len(journal(retried)) == 2
    assert all(r["step_results"]["prepare"]["reused"] for r in result["result"]["details"])
    assert adapter.calls[retry["record_ids"][0], "prepare"] == 2


def test_bundle_member_key_and_version_inheritance(campaign, tmp_path):
    import zipfile
    from services.hdpc_local_service import add_local_source_files, create_local_record_with_metadata
    from services.source_bundle_service import create_source_bundle

    _, _, session, _, _, _ = campaign
    members = []
    for key in ("east", "west"):
        model = tmp_path / "uploads" / key / "arch.obj"
        material = model.with_suffix(".mtl")
        material.write_text("newmtl stone\nKd 0.6 0.5 0.5\n")
        model.write_text("mtllib arch.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        path, entry = create_source_bundle(
            model,
            [{"absolute_path": str(model), "children": [{"absolute_path": str(material)}]}],
            tmp_path / "bundles",
            flat_deposit_keys=True,
            with_entry=True,
        )
        with zipfile.ZipFile(path) as package:
            assert (
                package.read(entry) == model.read_bytes()
                and package.read("arch.mtl") == material.read_bytes()
            )
        add_local_source_files(session.hdpc_path, absolute_file_paths=[str(model), str(material)])
        with connect_hdpc(session.hdpc_path) as c:
            fid = c.execute(
                "SELECT file_id FROM source_files WHERE absolute_path=?", (str(model),)
            ).fetchone()[0]
        members.append(
            {
                "file_id": fid,
                "resolved_relative_path": key + "/arch.obj",
                "effective_file_path": str(model),
                "lod_base_metadata": {"identifier": key},
                "zenodo_submission_metadata": {"title": key},
                "paths_to_associate": [str(model), str(material), path],
                "bundle_members": {path: entry},
            }
        )
    group = {"key": "arches", "title": "Two arches"}
    primary = create_local_record_with_metadata(
        session.hdpc_path,
        file_id=members[0]["file_id"],
        metadata={"title": "Two arches"},
        deposit_members=members,
        deposit_group=group,
    )["local_record_db_id"]
    membership = deposits.record_entities(session.hdpc_path, primary)
    assert {e["source_file_id"] for e in membership["entities"]} == {m["file_id"] for m in members}
    entries = [f for e in membership["entities"] for f in e["files"] if f["file_purpose"] == "source_bundle"]
    assert len(entries) == 2 and len({f["deposit_key"] for f in entries}) == 2
    assert {f["member_path"] for f in entries} == {"arch.obj"}
    fresh = create_local_record_with_metadata(
        session.hdpc_path, file_id=members[0]["file_id"], metadata={"title": "New edition"}
    )["local_record_db_id"]
    with connect_hdpc(session.hdpc_path) as c:
        c.execute(
            "INSERT OR IGNORE INTO record_files_map(record_id,file_id,file_path,file_purpose) SELECT ?,file_id,file_path,file_purpose FROM record_files_map WHERE record_id=?",
            (fresh, primary),
        )
        deposits.inherit_members(c.cursor(), primary, fresh)
        deposits.inherit_members(c.cursor(), primary, fresh)
    assert deposits.record_entities(session.hdpc_path, fresh) == membership


def test_group_enrollment_rolls_back_if_a_member_file_disappears(campaign, tmp_path):
    from services.hdpc_local_service import create_local_record_with_metadata, get_hdpc_file_id_map

    _, _, session, _, payload, _ = campaign
    ids = get_hdpc_file_id_map(session.hdpc_path)
    members = [
        {
            "file_id": int(ids[f"{name}/object.glb"]),
            "resolved_relative_path": f"{name}/object.glb",
            "lod_base_metadata": {"identifier": name},
            "zenodo_submission_metadata": {"title": name},
            "paths_to_associate": [p],
        }
        for p, name in zip(payload["local_file_paths"], ("east", "west"))
    ]
    members[1]["paths_to_associate"].append(str(tmp_path / "missing"))
    with pytest.raises(ValueError, match="member file"):
        create_local_record_with_metadata(
            session.hdpc_path,
            file_id=members[0]["file_id"],
            metadata={"title": "Combined"},
            deposit_members=members,
            deposit_group={"key": "g", "title": "Combined"},
        )
    with connect_hdpc(session.hdpc_path) as c:
        assert c.execute("SELECT count(*) FROM zenodo_records").fetchone()[0] == 0


def test_named_partitions_and_rights(campaign):
    _, native, session, user, payload, _ = campaign
    layout = deposits.normalize_layout(
        {
            "layout": "grouped",
            "groups": [
                {"key": name, "title": f"{name.title()} collection", "entity_paths": [f"{name}/object.glb"]}
                for name in ("east", "west")
            ],
        }
    )
    members = [
        {
            "resolved_relative_path": f"{name}/object.glb",
            "lod_base_metadata": {"identifier": num},
            "zenodo_submission_metadata": {
                "title": name,
                "license": license,
                "creators": [{"name": "Museum"}],
            },
        }
        for name, num, license in (("east", 42, "cc0"), ("west", 43, "cc-by-4.0"))
    ]
    partitions = deposits.partition(layout, members)
    assert [deposits.entity_identity(group_members[0]) for _, group_members in partitions] == ["42", "43"]
    assert [
        deposits.group_metadata(group, group_members)["license"] for group, group_members in partitions
    ] == ["cc0", "cc-by-4.0"]
    with pytest.raises(ValueError, match="incompatible license"):
        deposits.group_metadata({"title": "Combined survey"}, members)
    members[1]["lod_base_metadata"]["identifier"] = 42
    with pytest.raises(ValueError, match="distinct identifiers"):
        deposits.partition(layout, members)


def test_group_access_must_preserve_explicit_source_policy():
    communities = [{"identifier": "music"}, {"identifier": "heritage"}]
    one = {"access_right": "open", "communities": communities}
    members = [{"zenodo_submission_metadata": one, "declared_access": "embargoed"},
               {"zenodo_submission_metadata": {**one, "communities": communities[::-1]}}]
    with pytest.raises(ValueError, match="embargo"):
        deposits.group_metadata({"title": "Rolls"}, members)
    members[0]["declared_access"] = "open"
    assert deposits.group_metadata({"title": "Rolls"}, members)["communities"] == communities
