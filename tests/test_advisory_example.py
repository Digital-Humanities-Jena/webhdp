"""Exercise the shipped sample through the authenticated batch upload and mapping APIs."""
from functools import partial
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from zipfile import ZipFile

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
import pytest

from database.database import db
from database.models import File, Session, User, UserRole
from middleware import setup_error_handlers
from routes.advisory_routes import advisory_bp
from routes.session_routes import session_bp
from services import advisory_mapping, advisory_runs
from services.advisory_mapping_providers import ProviderLookupError
from services.project_service import ProjectService
from session_manager import SessionManager

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "advisory"
MODEL = "1d65078a5ea44d3980ad3b7ce140cfbb.glb"
THUMB = "thumb3.jpeg"


def test_original_attachment_digests_and_registered_subject():
    published = {
        MODEL: (2496832, "462d214e2463b482c0874998ee5fb00e"),
        THUMB: (1138, "e525572d28147a93b2f3aa8f834c33fa"),
    }
    checksums = {}
    with ZipFile(EXAMPLE / "holwick-assets.zip") as archive:
        assert set(archive.namelist()) == set(published)
        for name, (size, checksum) in published.items():
            data = archive.read(name)
            assert len(data) == size
            assert hashlib.md5(data, usedforsecurity=False).hexdigest() == checksum
            checksums[hashlib.sha256(data).hexdigest()] = "10344936"
    registry = json.loads((EXAMPLE / "contracts.json").read_bytes())
    assert registry["zenodo-source"]["sources"][0]["asset_records"] == checksums


@pytest.fixture
def batch_client(tmp_path, monkeypatch):
    monkeypatch.setenv("SHARED_SESSION_PATH", str(tmp_path))
    monkeypatch.delenv("WEBHDP_ADVISORY_MODEL_PROFILES", raising=False)
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / 'database'}",
                      SECRET_KEY="test-session-key", JWT_SECRET_KEY="local-sample-test-key-of-at-least-32-bytes",
                      STORAGE_MODE="server_only", ADVISORY_INTELLIGENCE_ENABLED=False,
                      ADVISORY_CONTRACTS_FILE=str(EXAMPLE / "contracts.json"))
    db.init_app(app)
    JWTManager(app)
    setup_error_handlers(app)
    app.register_blueprint(session_bp, url_prefix="/api/v1/sessions")
    app.register_blueprint(advisory_bp, url_prefix="/api/v1/sessions")
    monkeypatch.setattr(SessionManager, "_start_cleanup_thread", lambda self: None)
    app.session_manager = SessionManager()
    app.project_service = ProjectService()
    # Resolve the current dispatch target just as the upload route does. The suite also
    # exercises tasks with their Celery decorators disabled.
    import tasks
    coordinator = tasks.start_upload_coordinator
    if hasattr(coordinator, "apply_async"):
        monkeypatch.setattr(coordinator, "update_state", Mock())
        run = getattr(coordinator, "run", coordinator)
    else:
        run = partial(coordinator, Mock())

    def deliver(*, kwargs, task_id):
        return run(**kwargs)

    monkeypatch.setattr(tasks, "start_upload_coordinator", SimpleNamespace(apply_async=deliver))
    with app.app_context():
        db.create_all()
        user = User(email="batch-example@example.org", role=UserRole.ADMIN, password_hash="unused", is_verified=True)
        db.session.add(user)
        db.session.commit()
        headers = {"Authorization": "Bearer " + create_access_token(identity=str(user.id))}
        yield app, app.test_client(), headers


def upload(client, headers, csv=None):
    return client.post("/api/v1/sessions/directory", headers=headers, data={
        "zip_file": (io.BytesIO((EXAMPLE / "holwick-assets.zip").read_bytes()), "holwick-assets.zip"),
        "msf_file": (io.BytesIO(csv if csv is not None else (EXAMPLE / "catalogue.csv").read_bytes()), "catalogue.csv"),
    })


def test_normal_upload_still_requires_authentication_and_filename_matches(batch_client):
    _, client, headers = batch_client
    assert upload(client, {}).status_code == 401
    assert upload(client, headers, b"Published record\n10344936\nunresolved\n").status_code == 400
    assert Session.query.count() == 0


@pytest.mark.parametrize("mode, contract, expected", [
    ("connected", "zenodo-source", ["local_ready", "held"]),
    ("offline", "zenodo-source", ["held", "held"]),
    ("unregistered", "unbound", ["held", "held"]),
])
def test_authenticated_batch_and_advisory_outcomes(batch_client, monkeypatch, mode, contract, expected):
    app, client, headers = batch_client
    uploaded = upload(client, headers)
    assert uploaded.status_code == 202, uploaded.json
    sid = uploaded.json["data"]["session_id"]
    assert db.session.get(Session, sid).status == "scanned"
    assert {f.filename for f in File.query.filter_by(session_id=sid).all()} == {MODEL, THUMB}
    base = f"/api/v1/sessions/{sid}/advisory"
    options = {"request_key": "sample-rules", "profiles": ["zenodo"], "contract": contract}
    assert client.get(base, headers=headers).status_code == 404
    assert client.post(base + "/runs", headers=headers, json=options).status_code == 404
    app.config["ADVISORY_INTELLIGENCE_ENABLED"] = True
    assert client.get(base, headers=headers).json["data"]["model_profiles"] == []

    # Fixed public-metadata response for a deterministic offline regression of both public lookups.
    record = {"id": 10344936, "submitted": True, "metadata": {
        "title": "Holwick Settlement", "creators": [{"name": "altogetherarchaeology"}],
        "publication_date": "2017-04-05", "description": "Altogether Archaeology Fieldwork Summer 2017",
        "license": {"id": "cc-by-4.0"}, "access_right": "open", "resource_type": {"type": "dataset"},
    }}
    unavailable = ProviderLookupError("Public record could not be retrieved.")
    lookup = Mock(return_value=json.dumps(record).encode(), side_effect=unavailable if mode == "offline" else None)
    monkeypatch.setattr(advisory_mapping, "fetch_public_record", lookup)
    response = client.post(base + "/runs", headers=headers, json=options)
    assert response.status_code == 202, response.json
    url = base + "/runs/" + response.json["data"]["id"]
    advisory_runs.work_once()
    detail = client.get(url, headers=headers).json["data"]
    assert detail["run"]["status"] == "completed" and detail["total"] == 2
    profiles = [row["result"]["profiles"]["zenodo"] for row in detail["rows"]]
    assert [profile["status"] for profile in profiles] == expected
    assert len(client.get(url + "/manifest", headers=headers).data.splitlines()) == 3
    assert client.get(url + "/rows/1/zenodo/artifact", headers=headers).status_code == 404
    if mode == "unregistered":
        lookup.assert_not_called()
    else:
        lookup.assert_called_once_with("zenodo", "10344936")
    doc_url = url + "/rows/0/zenodo/artifact"
    doc = client.get(doc_url, headers=headers)
    if mode == "connected":
        assert len(profiles[0]["fields"]) == 7
        assert doc.status_code == 200 and doc.json["metadata"]["title"] == "Holwick Settlement"
        assert lookup.call_count == 2
        lookup.side_effect = unavailable
        assert client.get(doc_url, headers=headers).status_code == 409
    else:
        assert doc.status_code == 404
