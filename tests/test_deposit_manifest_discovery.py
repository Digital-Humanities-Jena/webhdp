import hashlib
import json
import sqlite3
from zipfile import ZipFile

import pytest
from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token

from routes.public_routes import public_bp
from routes.session_routes import session_bp
from services.deposit_manifest_discovery import discover_public_manifest
from services.local_deposit_manifest import DESCRIPTOR, discover_local_manifest

pytest.importorskip("hdm")

from hdm import zenodo
from hdm.package import build_package, member_id, write_manifest


@pytest.fixture
def deposit(tmp_path):
    directory = tmp_path / "stage"
    directory.mkdir()
    with ZipFile(directory / "archive.zip", "w") as archive:
        archive.writestr("source/scan.gltf", '{"asset":{"version":"2.0"}}')
        archive.writestr("source/model.bin", b"mesh")
    (directory / "restricted.txt").write_text("restricted example")
    entry = member_id("archive.zip", "source/scan.gltf")
    dependency = member_id("archive.zip", "source/model.bin")

    def ref(identifier):
        return {"@id": identifier}

    def representation(key, name, entry_id, supporting):
        return {
            "@id": key,
            "@type": ["CreativeWork", "hdm:Representation"],
            "name": name,
            "about": ref("#object"),
            "mainEntity": ref(entry_id),
            "hasPart": [ref(entry_id), *(ref(identifier) for identifier in supporting)],
            "hdm:representationType": "digital-file",
        }

    entities = [
        {"@id": "#object", "@type": "Thing", "name": "Test sculpture"},
        representation("#public", "Web model", entry, [dependency, "restricted.txt"]),
        representation("#restricted", "Private source notes", "restricted.txt", []),
    ]
    doc = build_package(
        directory,
        {"archive.zip": {"mediaType": "application/zip"}, "restricted.txt": {"mediaType": "text/plain"}},
        name="Discovery fixture",
        description="Use a synthetic archive.",
        date_published="2026-07-14",
        license_id="https://creativecommons.org/publicdomain/zero/1.0/",
        metadata={
            "root": {"identifier": "https://zenodo.org/records/1234", "mainEntity": ref("#public")},
            "entities": entities,
        },
    )
    next(node for node in doc["@graph"] if node["@id"] == entry)["dct:requires"] = [
        ref(dependency),
        ref("restricted.txt"),
    ]
    write_manifest(directory, doc)
    snapshot = {
        "host": "zenodo.org",
        "recordId": "1234",
        "access": "public",
        "complete": True,
        "observedAt": "2026-07-14T00:00:00Z",
        "files": {},
    }
    for path in directory.iterdir():
        data = path.read_bytes()
        snapshot["files"][path.name] = {
            "size": len(data),
            "status": "completed",
            "access": "public",
            "checksums": {"md5": hashlib.md5(data, usedforsecurity=False).hexdigest()},
        }
    snapshot["files"]["restricted.txt"]["access"] = "restricted"
    return directory, snapshot


def test_public_discovery_uses_validated_exact_edition_and_archive_fallback(monkeypatch, deposit):
    directory, snapshot = deposit
    reads = []

    def fetch(edition, *, host):
        assert (edition, host) == ("1234", "zenodo.org")
        return snapshot

    def descriptor(host, record, size):
        assert (host, record) == ("zenodo.org", "1234")
        raw = (directory / DESCRIPTOR).read_bytes()
        assert len(raw) == size
        reads.append(record)
        return raw

    monkeypatch.setattr(zenodo, "fetch_snapshot", fetch)
    monkeypatch.setattr(zenodo, "_download_descriptor", descriptor)
    app = Flask(__name__)
    app.register_blueprint(public_bp, url_prefix="/api/v1")
    client = app.test_client()
    endpoint = "/api/v1/public/records/zenodo/1234/manifest"
    response = client.get(endpoint)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    found = response.json["data"]
    assert found["status"] == "available"
    assert [row["id"] for row in found["representations"]] == ["#public"]
    entry = found["representations"][0]["entry"]
    assert entry["download"].endswith("archive.zip/container/source/scan.gltf")
    assert entry["fallback"]["memberPath"] == "source/scan.gltf"
    assert entry["verification"] == "unverified"
    selected = client.get(endpoint, query_string={"representation": "#public"}).json["data"]["representation"]
    assert selected["dependency_access"] == "incomplete"
    assert [row["name"] for row in selected["assets"]] == ["model.bin"]
    assert "restricted.txt" not in json.dumps(selected)
    assert (
        client.get(endpoint, query_string={"representation": "#restricted"}).json["data"]["representation"]
        is None
    )
    assert client.get(endpoint, query_string={"page": -1}).status_code == 400
    assert reads == ["1234"] * 3

    snapshot["access"] = "restricted"
    assert discover_public_manifest("zenodo", "1234") == {"status": "unavailable"}
    assert len(reads) == 3


def test_guarded_download_validates_record_scope_descriptor_and_payload(monkeypatch, tmp_path, deposit):
    directory, _ = deposit
    project = tmp_path / "project.hdpc"
    descriptor = directory / DESCRIPTOR
    with sqlite3.connect(project) as conn:
        conn.execute(
            "CREATE TABLE zenodo_record_snapshots (snapshot_id INTEGER, record_id INTEGER, snapshot_stage TEXT, payload_json TEXT)"
        )
        conn.execute(
            "INSERT INTO zenodo_record_snapshots VALUES (1, 21, 'hdm_draft_verified', ?)",
            (
                json.dumps(
                    {
                        "profile": "1.0.0",
                        "record_id": "1234",
                        "stage": "draft_verified",
                        "descriptor_sha256": hashlib.sha256(descriptor.read_bytes()).hexdigest(),
                    }
                ),
            ),
        )
    monkeypatch.setattr("services.hdm_deposit.stage_directory", lambda path, record: directory)
    record = {"local_record_id": 21, "zenodo_record_id": "1234", "record_status": "draft"}
    monkeypatch.setattr(
        "routes.session_routes._get_session_with_hdpc_access", lambda sid, uid: (sid, str(project), None)
    )
    monkeypatch.setattr(
        "routes.session_routes.read_session_record_inventory", lambda sid: {"visible_records": [record]}
    )
    app = Flask(__name__)
    from database.database import db
    from database.models import TokenBlocklist, User
    from flask_jwt_extended import decode_token

    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    app.config["JWT_SECRET_KEY"] = "public-test-signing-key-only-32bytes"
    JWTManager(app)
    app.register_blueprint(session_bp, url_prefix="/api/v1/sessions")
    with app.app_context():
        db.create_all()
        user = User(email="owner@example.com", is_verified=True)
        user.set_password("example")
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id))
        jti = decode_token(token)["jti"]
        headers = {"Authorization": f"Bearer {token}"}
    endpoints = "/api/v1/sessions/1/records"
    client = app.test_client()
    assert client.get(f"{endpoints}/21/manifest").status_code == 401
    assert client.get(f"{endpoints}/22/manifest", headers=headers).status_code == 404
    assert client.get(f"{endpoints}/21/manifest", headers=headers).json["data"]["stage"] == "draft_verified"
    query = {"headers": headers}
    check = lambda key: client.get(f"{endpoints}/21/manifest/download", query_string={"asset": key}, **query)
    downloaded = check(DESCRIPTOR)
    assert downloaded.get_data() == descriptor.read_bytes()
    assert downloaded.headers["Cache-Control"] == "private, no-store"
    assert check("../secret").status_code == 404
    assert check("archive.zip").status_code == 200
    manifest_path = f"{endpoints}/21/manifest"
    issue = lambda asset, mode, **extra: client.post(
        manifest_path + "/download-grant",
        json={"asset": asset, "transport": mode},
        headers={**headers, **extra},
    )
    stream = manifest_path + "/stream"
    query_asset = {"asset": "archive.zip"}
    assert client.get(stream, query_string=query_asset).status_code == 401
    assert (
        client.post(
            manifest_path + "/download-grant", json={"asset": "archive.zip", "transport": "cookie"}
        ).status_code
        == 401
    )
    assert issue("../private", "cookie").status_code == 404
    cookie = issue("archive.zip", "cookie")
    assert cookie.json["data"] == {"ready": True}
    assert "HttpOnly" in cookie.headers["Set-Cookie"] and "SameSite=Strict" in cookie.headers["Set-Cookie"]
    assert client.get(stream, query_string={"asset": DESCRIPTOR}).status_code == 401
    received = client.get(stream, query_string=query_asset, headers={"Range": "bytes=1-7"})
    assert (
        received.status_code == 206 and received.get_data() == (directory / "archive.zip").read_bytes()[1:8]
    )
    assert "attachment" in received.headers["Content-Disposition"]
    origin = "https://portal.example"
    grant = issue(DESCRIPTOR, "form", Origin=origin).json["data"]["grant"]
    form = {"asset": DESCRIPTOR, "grant": grant}
    assert client.post(stream, data=form, headers={"Origin": origin}).get_data() == descriptor.read_bytes()
    assert client.post(stream, data=form, headers={"Origin": "https://other.example"}).status_code == 401
    assert client.post(stream, query_string=form, headers={"Origin": origin}).status_code >= 400
    assert (
        client.post(stream.replace("/21/", "/22/"), data=form, headers={"Origin": origin}).status_code == 401
    )
    with monkeypatch.context() as altered:
        from itsdangerous import TimestampSigner
        import time

        altered.setattr(TimestampSigner, "get_timestamp", lambda self: int(time.time()) + 91)
        assert client.get(stream, query_string=query_asset).status_code == 401
    with monkeypatch.context() as restricted:
        from api_utils import APIResponse

        restricted.setattr(
            "routes.session_routes._get_session_with_hdpc_access",
            lambda sid, uid: (None, None, APIResponse.not_found("Session not found")),
        )
        assert client.get(stream, query_string=query_asset).status_code == 404
    original = descriptor.read_bytes()
    amended = original + b"\n"
    descriptor.write_bytes(amended)
    with sqlite3.connect(project) as conn:
        (old,) = conn.execute("SELECT payload_json FROM zenodo_record_snapshots").fetchone()
        payload = {**json.loads(old), "descriptor_sha256": hashlib.sha256(amended).hexdigest()}
        conn.execute("UPDATE zenodo_record_snapshots SET payload_json=?", (json.dumps(payload),))
    assert client.get(stream, query_string=query_asset).status_code == 409
    with sqlite3.connect(project) as conn:
        conn.execute("UPDATE zenodo_record_snapshots SET payload_json=?", (old,))
    descriptor.write_bytes(original)
    with app.app_context():
        db.session.add(TokenBlocklist(jti=jti))
        db.session.commit()
    assert client.get(stream, query_string=query_asset).status_code == 401
    assert client.post(stream, data=form, headers={"Origin": origin}).status_code == 401
    (directory / "archive.zip").write_bytes(b"modified")
    assert check("archive.zip").status_code == 409
    descriptor.write_bytes(b"{}")
    assert discover_local_manifest(str(project), 21, record) == {"status": "invalid"}
    assert check(DESCRIPTOR).status_code == 404


def test_staged_attachment_names_remove_control_and_path_characters():
    from services.manifest_download import attachment_name

    assert attachment_name(".\r\n\u202e/öl\\a.wav") == "____öl_a.wav"
    assert attachment_name("..") == "download"
