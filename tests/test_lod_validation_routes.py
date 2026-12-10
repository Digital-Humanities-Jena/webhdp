import json
from types import SimpleNamespace
import pandas as pd
import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from database.database import db
from routes import edm_routes, iiif_routes, mets_routes, msf_routes, tools_routes
from routes.edm_routes import edm_bp
from routes.iiif_routes import iiif_bp
from routes.mets_routes import mets_bp
from routes.tools_routes import tools_bp
from services.cloud_upload_service import STORAGE_MODE_LOCAL
from services.msf_service import MSFService


class _DummyProjectService:
    def _translate_path(self, path, to_container=True):
        return path


class _PreviewMsfService:
    def parse_msf_file_with_profile(self, msf_path, parse_options=None):
        frame = pd.DataFrame(
            [
                {
                    "filename": "artifact.glb",
                    "title": "Artifact",
                }
            ]
        )
        return frame, {"filename_column": "filename"}


class _PreviewEdmService:
    def generate_edm_xml_with_report(self, **kwargs):
        return {
            "content": """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:edm="http://www.europeana.eu/schemas/edm/"
         xmlns:dc="http://purl.org/dc/elements/1.1/"
         xmlns:ore="http://www.openarchives.org/ore/terms/">
  <edm:ProvidedCHO rdf:about="#cho1"><dc:title>Artifact</dc:title></edm:ProvidedCHO>
  <ore:Aggregation rdf:about="#agg1"><edm:aggregatedCHO rdf:resource="#cho1"/></ore:Aggregation>
</rdf:RDF>""",
            "minimum_viable_applied": True,
            "validation": None,
        }

    def validate_edm_document(self, xml_string, metadata=None, include_remote=False):
        return {
            "valid": True,
            "errors": [],
            "warnings": ["Business warning"],
            "details": {
                "basic": {"valid": True, "errors": [], "warnings": []},
                "xsd": {"valid": True, "errors": [], "warnings": [], "skipped": True, "message": "Skipped"},
                "schematron": {"valid": True, "errors": [], "warnings": [], "skipped": True, "message": "Skipped"},
                "business": {"valid": True, "errors": [], "warnings": ["Business warning"]},
                "remote": None,
            },
        }


class _PreviewIiifService:
    def generate_iiif_manifest_with_report(self, **kwargs):
        return {
            "content": """{
  "@context": "http://iiif.io/api/presentation/4/context.json",
  "id": "https://example.org/manifest.json",
  "type": "Manifest",
  "label": {"en": ["Artifact"]},
  "items": [
    {
      "id": "https://example.org/scene/1",
      "type": "Scene",
      "items": [
        {
          "id": "https://example.org/page/1",
          "type": "AnnotationPage",
          "items": [
            {
              "id": "https://example.org/annotation/1",
              "type": "Annotation",
              "motivation": ["painting"],
              "body": {
                "id": "https://example.org/files/artifact.glb",
                "type": "Model",
                "format": "model/gltf-binary"
              },
              "target": {
                "id": "https://example.org/scene/1",
                "type": "Scene"
              }
            }
          ]
        }
      ]
    }
  ]
}""",
            "minimum_viable_applied": False,
            "validation": None,
        }

    def validate_iiif_manifest(self, manifest_json):
        return {
            "valid": True,
            "errors": [],
            "warnings": ["Manifest has no thumbnail."],
            "details": {"profile": "presentation-4-rc-media-1", "scene_count": 1},
        }


class _PreviewMetsService:
    def generate_mets_xml_with_report(self, **kwargs):
        return {
            "content": """<?xml version="1.0" encoding="UTF-8"?>
<mets:mets xmlns:mets="http://www.loc.gov/METS/"
           xmlns:mods="http://www.loc.gov/mods/v3"
           xmlns:xlink="http://www.w3.org/1999/xlink"
           OBJID="obj"
           LABEL="Artifact">
  <mets:metsHdr CREATEDATE="2024-01-01T00:00:00Z" />
  <mets:dmdSec ID="dmdSec_1">
    <mets:mdWrap MDTYPE="MODS">
      <mets:xmlData>
        <mods:mods>
          <mods:titleInfo><mods:title>Artifact</mods:title></mods:titleInfo>
        </mods:mods>
      </mets:xmlData>
    </mets:mdWrap>
  </mets:dmdSec>
  <mets:fileSec>
    <mets:fileGrp USE="ORIGINAL">
      <mets:file ID="FILE_artifact_glb" MIMETYPE="model/gltf-binary">
        <mets:FLocat LOCTYPE="URL" xlink:href="https://example.org/files/artifact.glb" />
      </mets:file>
    </mets:fileGrp>
  </mets:fileSec>
  <mets:structMap TYPE="LOGICAL">
    <mets:div DMDID="dmdSec_1" LABEL="Artifact">
      <mets:fptr FILEID="FILE_artifact_glb" />
    </mets:div>
  </mets:structMap>
</mets:mets>""",
            "minimum_viable_applied": True,
            "validation": None,
        }

    def validate_mets_xml(self, xml_string):
        return {
            "valid": True,
            "errors": [],
            "warnings": [],
            "details": {"file_count": 1},
        }


def _make_app():
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["JWT_SECRET_KEY"] = "test-jwt-secret"
    app.config["ENABLE_METIS_VALIDATION"] = False
    JWTManager(app)
    return app


def _make_token(app):
    with app.app_context():
        return create_access_token(identity="1")


def _auth_headers(app):
    return {"Authorization": f"Bearer {_make_token(app)}"}


def test_iiif_test_mapping_returns_validation_and_repair_flag(tmp_path, monkeypatch):
    app = _make_app()
    app.register_blueprint(iiif_bp, url_prefix="/api/v1/iiif")

    msf_path = tmp_path / "input.csv"
    msf_path.write_text("filename,title\nartifact.glb,Artifact\n", encoding="utf-8")

    monkeypatch.setattr(iiif_routes, "_resolve_authorized_session", lambda sid: (SimpleNamespace(id=1, session_dir=str(tmp_path), hdpc_path=""), None))
    monkeypatch.setattr(iiif_routes, "_get_session_msf_profile", lambda session: {})
    monkeypatch.setattr(iiif_routes.msf_service, "parse_msf_file_with_profile", lambda *args, **kwargs: (
        pd.DataFrame([{"filename": "artifact.glb", "title": "Artifact"}]),
        {"filename_column": "filename"},
    ))
    monkeypatch.setattr(
        iiif_routes,
        "build_pipeline_aligned_lod_metadata",
        lambda **kwargs: ({"title": "Artifact"}, {}) if kwargs.get("with_provenance") else {"title": "Artifact"},
    )
    monkeypatch.setattr(iiif_routes, "iiif_service", _PreviewIiifService())

    client = app.test_client()
    response = client.post(
        "/api/v1/iiif/test-mapping",
        headers=_auth_headers(app),
        json={"msf_path": str(msf_path), "row_index": 0},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["data"]["validation"]["valid"] is True
    assert payload["data"]["minimum_viable_applied"] is False


def test_mets_test_mapping_returns_validation_and_repair_flag(tmp_path, monkeypatch):
    app = _make_app()
    app.register_blueprint(mets_bp, url_prefix="/api/v1/mets")

    msf_path = tmp_path / "input.csv"
    msf_path.write_text("filename,title\nartifact.glb,Artifact\n", encoding="utf-8")

    monkeypatch.setattr(mets_routes, "_resolve_authorized_session", lambda sid: (SimpleNamespace(id=1, session_dir=str(tmp_path), hdpc_path=""), None))
    monkeypatch.setattr(mets_routes, "_get_session_msf_profile", lambda session: {})
    monkeypatch.setattr(mets_routes.msf_service, "parse_msf_file_with_profile", lambda *args, **kwargs: (
        pd.DataFrame([{"filename": "artifact.glb", "title": "Artifact"}]),
        {"filename_column": "filename"},
    ))
    monkeypatch.setattr(
        mets_routes,
        "build_pipeline_aligned_lod_metadata",
        lambda **kwargs: ({"title": "Artifact"}, {}) if kwargs.get("with_provenance") else {"title": "Artifact"},
    )
    monkeypatch.setattr(mets_routes, "mets_service", _PreviewMetsService())

    client = app.test_client()
    response = client.post(
        "/api/v1/mets/test-mapping",
        headers=_auth_headers(app),
        json={"msf_path": str(msf_path), "row_index": 0},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["data"]["validation"]["valid"] is True
    assert payload["data"]["minimum_viable_applied"] is True


def test_iiif_mapping_preview_uses_audio_modality_and_timeline(tmp_path, monkeypatch):
    app = _make_app()
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    with app.app_context():
        db.create_all()
    app.register_blueprint(iiif_bp, url_prefix="/api/v1/iiif")
    session = SimpleNamespace(id=1, session_dir=str(tmp_path), hdpc_path="")
    monkeypatch.setattr(iiif_routes, "_resolve_authorized_session", lambda sid: (session, None))
    msf_path = tmp_path / "input.csv"
    msf_path.write_text("filename,title,seconds\nrecording.wav,Oral history,15.25\n", encoding="utf-8")
    response = app.test_client().post("/api/v1/iiif/test-mapping", headers=_auth_headers(app), json={
        "msf_path": str(msf_path), "session_id": 1, "row_index": 0,
        "zenodo_record": {"id": 123, "files": [{"key": "recording.wav"}]},
        "mapping_config": {"iiif": {
            "3d": {"iiif:sceneId": {"source": "static", "value": "https://example.org/models/1"}},
            "sound": {
                "iiif:duration": {"source": "msf", "field": "seconds"},
                "iiif:timelineId": {"source": "static", "value": "https://example.org/timelines/1"},
            },
        }},
    })
    assert response.status_code == 200
    preview = response.json["data"]
    assert preview["validation"]["valid"], preview["validation"]
    assert preview["validation"]["details"]["timeline_count"] == 1
    timeline = json.loads(preview["json"])["items"][0]
    assert timeline["id"] == "https://example.org/timelines/1"
    assert timeline["duration"] == 15.25


@pytest.mark.parametrize("standard", ["edm", "iiif", "mets", "cidoc_crm", "jsonld", "zenodo"])
def test_real_previews_use_the_matching_modality_and_preserve_catalogue_rights(tmp_path, monkeypatch, standard):
    from database.lod_template_bootstrap import ensure_default_lod_templates
    from database.models import BatchFileMetadata, LodStandard, LodTemplate, Session, User
    from routes import metadata_routes

    app = _make_app()
    app.config.update(SQLALCHEMY_DATABASE_URI="sqlite:///:memory:", JWT_SECRET_KEY="metadata-preview-integration-fixture-secret")
    db.init_app(app)
    app.register_blueprint(edm_bp, url_prefix="/api/v1/edm")
    app.register_blueprint(iiif_bp, url_prefix="/api/v1/iiif")
    app.register_blueprint(mets_bp, url_prefix="/api/v1/mets")
    app.register_blueprint(metadata_routes.metadata_bp, url_prefix="/api/v1/metadata")
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    sheet = uploads / "upload.msf.csv"
    sheet.write_text(
        "Filename,Title,Description,Creator,License,Access Right,Access Conditions,Creation Date\n"
        "media/model.glb,Model,Three-dimensional model of the collection item.,Archive,cc-by-4.0,open,,1981-01-03\n"
        "media/portrait.jpg,Portrait,Photograph of the catalogued collection item.,Archive,cc-by-nc-4.0,restricted,Ask the museum,1979-02-04\n",
        encoding="utf-8",
    )
    with app.app_context():
        db.create_all()
        ensure_default_lod_templates()
        user = User(email="catalogue@example.org")
        user.set_password("catalogue-preview-test")
        db.session.add(user)
        db.session.flush()
        session = Session(user_id=user.id, session_dir=str(tmp_path))
        db.session.add(session)
        db.session.flush()
        service = MSFService()
        rows, profile = service.parse_msf_file_with_profile(str(sheet))
        extracted = service.get_metadata_for_file(rows, "media/portrait.jpg", profile["filename_column"])
        assert extracted["access_right"] == "restricted"
        assert extracted["license"] == "cc-by-nc-4.0"
        db.session.add(BatchFileMetadata(session_id=session.id, filename="media/portrait.jpg", metadata_json=json.dumps(extracted)))
        db.session.commit()
        template = LodTemplate.query.filter_by(standard=LodStandard.EDM, is_default=True).one()
        session_id, template_id = session.id, template.id
        route_modules = (edm_routes, iiif_routes, mets_routes, metadata_routes)
        for module in route_modules:
            monkeypatch.setattr(module, "get_session_with_permission", lambda *args, **kwargs: (db.session.get(Session, session_id), None, None))

    endpoints = {"cidoc_crm": "edm/test-linked-mapping", "jsonld": "edm/test-linked-mapping", "zenodo": "metadata/test-mapping"}
    endpoint = "/api/v1/" + endpoints.get(standard, f"{standard}/test-mapping")
    key = "label" if standard == "iiif" else "zenodo:title" if standard == "zenodo" else "dc:title"
    payload = {
        "session_id": session_id,
        "msf_path": str(sheet),
        "row_index": 1,
        "standard": standard,
        "template_id": template_id if standard == "edm" else None,
        "modality": "3d",
        "mapping_config": {standard: {
            "3d": {key: {"source": "static", "value": "Wrong 3D rule"}},
            "image": {key: {"source": "msf", "field": "title"}},
        }},
        "zenodo_record": {"id": 12345, "links": {"html": "https://sandbox.zenodo.org/records/12345"}},
    }
    client = app.test_client()
    headers = _auth_headers(app)
    response = client.post(endpoint, headers=headers, json=payload)
    assert response.status_code == 400
    assert "IMAGE mapping" in response.get_data(as_text=True)
    response = client.post(endpoint, headers=headers, json={**payload, "modality": "image"})
    assert response.status_code == 200, response.json
    sample = response.json["data"]
    assert sample["validation"]["valid"], sample["validation"]
    assert sample["metadata"]["title"] == "Portrait"
    assert sample["metadata"]["access_right"] == "restricted"
    assert sample["metadata"]["license"] == "cc-by-nc-4.0"
    field = "json" if standard in ("iiif", "jsonld") else "xml"
    content = json.dumps(sample["payload"]) if standard == "zenodo" else sample[field]
    assert "Portrait" in content and "Wrong 3D rule" not in content
    assert ("licenses/by-nc/4.0/" in content if standard in ("edm", "iiif", "cidoc_crm", "jsonld") else "cc-by-nc-4.0" in content)


def test_edm_test_mapping_returns_validation_and_repair_flag(tmp_path, monkeypatch):
    app = _make_app()
    app.register_blueprint(edm_bp, url_prefix="/api/v1/edm")

    msf_path = tmp_path / "input.csv"
    msf_path.write_text("filename,title\nartifact.glb,Artifact\n", encoding="utf-8")

    monkeypatch.setattr(edm_routes, "_resolve_authorized_session", lambda sid: (SimpleNamespace(id=1, session_dir=str(tmp_path), hdpc_path=""), None))
    monkeypatch.setattr(edm_routes, "_get_session_msf_profile", lambda session: {})
    monkeypatch.setattr(edm_routes.msf_service, "parse_msf_file_with_profile", lambda *args, **kwargs: (
        pd.DataFrame([{"filename": "artifact.glb", "title": "Artifact"}]),
        {"filename_column": "filename"},
    ))
    monkeypatch.setattr(
        edm_routes,
        "build_pipeline_aligned_lod_metadata",
        lambda **kwargs: ({"title": "Artifact"}, {}) if kwargs.get("with_provenance") else {"title": "Artifact"},
    )
    monkeypatch.setattr(edm_routes, "edm_service", _PreviewEdmService())

    client = app.test_client()
    response = client.post(
        "/api/v1/edm/test-mapping",
        headers=_auth_headers(app),
        json={"msf_path": str(msf_path), "row_index": 0, "template_id": 1},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True
    assert payload["data"]["validation"]["valid"] is True
    assert payload["data"]["minimum_viable_applied"] is True


def test_output_preview_local_returns_structured_validation_sections(tmp_path, monkeypatch):
    app = _make_app()
    app.config["LOCAL_INPUT_PATH"] = str(tmp_path / "local_input")
    app.project_service = _DummyProjectService()
    app.msf_service = _PreviewMsfService()
    app.edm_service = _PreviewEdmService()
    app.iiif_service = _PreviewIiifService()
    app.mets_service = _PreviewMetsService()
    app.register_blueprint(tools_bp, url_prefix="/api/v1/tools")

    input_root = tmp_path / "local_input"
    input_root.mkdir(parents=True)
    (input_root / "artifact.glb").write_bytes(b"glb")
    msf_path = input_root / "input.csv"
    msf_path.write_text("filename,title\nartifact.glb,Artifact\n", encoding="utf-8")

    monkeypatch.setattr(msf_routes, "_is_admin_request_user", lambda: True)
    monkeypatch.setattr(msf_routes, "_require_mounted_inputs", lambda: None)
    monkeypatch.setattr(
        msf_routes.CloudUploadService,
        "get_storage_mode",
        staticmethod(lambda: STORAGE_MODE_LOCAL),
    )
    metadata_inputs = []

    def capture_metadata_inputs(**kwargs):
        metadata_inputs.append(kwargs)
        return {"title": "Artifact"}

    monkeypatch.setattr(tools_routes, "build_pipeline_aligned_lod_metadata", capture_metadata_inputs)
    iiif_mapping = {"iiif:pointX": {"source": "static", "value": 2}}
    zenodo_mapping = {"zenodo:title": {"source": "static", "value": "Artifact"}}

    client = app.test_client()
    response = client.post(
        "/api/v1/tools/output-preview/local",
        headers=_auth_headers(app),
        json={"msf_path": str(msf_path), "row_index": 0, "targets": ["edm", "iiif", "mets"],
              "mapping_config": {"iiif": {"3d": iiif_mapping}, "zenodo": {"3d": zenodo_mapping}}},
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["success"] is True

    edm_output = payload["data"]["outputs"]["edm"]
    assert edm_output["minimum_viable_applied"] is True
    assert edm_output["validation"]["summary"]["validation_scope"] == "local"
    assert edm_output["validation"]["sections"][0]["label"] == "Basic XML"

    iiif_output = payload["data"]["outputs"]["iiif"]
    assert iiif_output["minimum_viable_applied"] is False
    assert iiif_output["validation"]["sections"][0]["label"] == "IIIF"
    assert metadata_inputs[-1]["mapping_config"] == iiif_mapping
    assert metadata_inputs[-1]["zenodo_mapping"] == zenodo_mapping

    mets_output = payload["data"]["outputs"]["mets"]
    assert mets_output["minimum_viable_applied"] is True
    assert mets_output["validation"]["summary"]["error_count"] == 0
