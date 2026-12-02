"""Exercise both layouts of the actual guided sample with an in-memory Sandbox."""

import hashlib
import json
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from flask_jwt_extended import JWTManager, create_access_token
from lxml import etree
from rdflib import Graph, URIRef
from rdflib.compare import isomorphic
from test_edm_service_minimum_viable import _build_generation_app

from database.database import db
from database.models import User
from external_code.webhdp_link_zenodo.runner import API, SANDBOX
from routes import model_publication_routes as routes
from services import (
    model_publication_queue as queue,
)
from services import (
    model_publication_worker as worker,
)
from services.edm_service import EdmService
from services.iiif_service import IiifService
from services.mets_service import MetsService


class Interrupted(BaseException):
    """Simulate a process exit after a confirmed repository write."""


class Sandbox:
    def __init__(self):
        self._session = SimpleNamespace(close=lambda: None)
        self.records = {}
        self.writes = []
        self.interrupt = False

    def request(self, method, url, *, expected, **kwargs):
        if method == "POST":
            assert url == API
            identity = 100 + len(self.records)
            self.records[identity] = {
                "id": identity,
                "submitted": False,
                "state": "unsubmitted",
                "links": {"bucket": f"{SANDBOX}/api/files/{identity}"},
                "metadata": kwargs["json"]["metadata"],
                "files": [],
            }
            return SimpleNamespace(json=lambda: self.draft(identity))
        assert method == "PUT" and url.startswith(f"{SANDBOX}/api/files/")
        _, identity, name = url.rsplit("/", 2)
        name = unquote(name)
        content = kwargs["data"].read()
        checksum = "md5:" + hashlib.md5(content).hexdigest()
        record = self.records[int(identity)]
        assert not any(file["filename"] == name for file in record["files"])
        record["files"].append(
            {"filename": name, "filesize": len(content), "checksum": checksum}
        )
        self.writes.append((identity, name))
        if self.interrupt and len(self.writes) == 5:
            raise Interrupted
        return SimpleNamespace(
            json=lambda: {"size": len(content), "checksum": checksum}
        )

    def draft(self, identity):
        return json.loads(json.dumps(self.records[identity]))


@pytest.fixture
def guided(tmp_path, monkeypatch):
    app = _build_generation_app(tmp_path)
    app.config.update(
        TESTING=True,
        ENABLE_RENDERER=True,
        JWT_SECRET_KEY="unit-test-signing-key" * 3,
        MODEL_PUBLICATION_ENABLED=True,
        MODEL_PUBLICATION_ROOT=tmp_path,
    )
    app.edm_service, app.iiif_service, app.mets_service = (
        EdmService(),
        IiifService(),
        MetsService(),
    )
    JWTManager(app)
    url = "/api/v1/model-publication"
    app.register_blueprint(routes.model_publication_bp, url_prefix=url)
    with app.app_context():
        db.create_all()
        users = [
            User(
                email=f"guided-{n}@example.org",
                password_hash="unused",
                is_verified=True,
            )
            for n in range(2)
        ]
        db.session.add_all(users)
        db.session.commit()
        owners = [
            {"Authorization": "Bearer " + create_access_token(identity=str(user.id))}
            for user in users
        ]
    sandbox = Sandbox()
    monkeypatch.setattr(routes, "sandbox_token", lambda *_: "test")
    monkeypatch.setattr(worker, "sandbox_token", lambda *_: "test")
    monkeypatch.setattr(worker, "DraftClient", lambda _: sandbox)
    (tmp_path / ".heartbeat").touch()
    (tmp_path / queue.GROUP_HEARTBEAT).touch()
    return app, app.test_client(), url + "/jobs", owners, sandbox


@pytest.mark.parametrize(
    "grouped", [False, True], ids=["separate-editions", "grouped-resumed-edition"]
)
def test_guided_batch_layout(guided, tmp_path, grouped):
    app, client, url, (own, other), sandbox = guided
    payload = {"sample_id": "three-model-batch"}
    if grouped:
        payload.update(deposit_layout="grouped", group_title="Teaching collection")
        sandbox.interrupt = True
    response = client.post(url, headers=own, data=payload)
    assert response.status_code == 202
    job = response.get_json()["data"]["job"]
    assert job["deposit_count"] == (1 if grouped else 3)
    run = queue.claim(tmp_path)
    if grouped:
        with pytest.raises(Interrupted):
            worker.process(app, tmp_path, run)
        assert len(sandbox.records) == 1 and len(sandbox.writes) == 5
        queue.recover(tmp_path)
        run = queue.claim(tmp_path)
    worker.process(app, tmp_path, run)
    job = client.get(f"{url}/{run['id']}", headers=own).get_json()["data"]["job"]
    assert job["status"] == "completed", job["error"]
    records = job["records"]
    assert len(records) == 3 and len(sandbox.records) == job["deposit_count"]
    if not grouped:
        assert len({r["draft"]["id"] for r in records}) == 3
        assert all(
            len(r["draft"]["files"]) == 8 and r["hdm"]["status"] == "verified"
            for r in records
        )
        return
    assert len(sandbox.writes) == 22
    assert job["hdm"]["status"] == "verified"
    assert job["draft"]["title"] == "Teaching collection"
    assert (
        sandbox.records[100]["metadata"]["description"]
        == "Collection of 3 individually described entities."
    )
    keys = {asset["name"] for asset in job["draft"]["files"]}
    assert keys == {file["filename"] for file in sandbox.records[100]["files"]}
    assert len(keys) == 22
    files_url = f"{url}/{run['id']}/files/"
    root = job["files"][0]
    response = client.get(files_url + root["path"], headers=own)
    assert (
        response.status_code == 200 and "no-store" in response.headers["Cache-Control"]
    )
    assert client.get(files_url + root["path"], headers=other).status_code == 404
    assert (
        client.get(files_url + "grouped/receipt.json", headers=own).status_code == 404
    )
    graph = {n["@id"]: n for n in json.loads(response.data)["@graph"]}
    primary = [graph[r["@id"]] for r in graph["./"]["mainEntity"]]
    assert len(primary) == 3
    subjects = set()
    for record in records:
        assets = {asset["format"]: asset for asset in record["files"]}
        assert set(assets) == {
            "Model",
            "Preview",
            "edm",
            "mets",
            "iiif",
            "jsonld",
            "cidoc_crm",
        }
        unique = {asset["name"] for asset in assets.values()}
        others = keys - unique - {root["name"]}
        rdf_graphs = []
        for fmt, asset in assets.items():
            download = client.get(files_url + asset["path"], headers=own)
            assert download.status_code == 200
            if fmt in ("Model", "Preview"):
                continue
            assert not any(name.encode() in download.data for name in others)
            assert assets["Model"]["name"].encode() in download.data
            if fmt == "iiif":
                iiif = json.loads(download.data)
                assert (
                    iiif["id"]
                    == f"{SANDBOX}/api/records/100/files/{asset['name']}/content"
                )
                assert iiif["thumbnail"][0]["id"].endswith(
                    "/" + assets["Preview"]["name"] + "/content"
                )
                assert iiif["items"][0]["id"].startswith(f"{SANDBOX}/records/100/iiif/")
            elif fmt == "edm":
                cho = etree.fromstring(download.data).find(
                    "{http://www.europeana.eu/schemas/edm/}ProvidedCHO"
                )
                subject = cho.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about")
            elif fmt == "mets":
                assert etree.fromstring(download.data).get("OBJID") == subject
            elif fmt in ("cidoc_crm", "jsonld"):
                rdf_graphs.append(
                    Graph().parse(
                        data=download.data,
                        format="xml" if fmt == "cidoc_crm" else "json-ld",
                    )
                )
        assert isomorphic(*rdf_graphs)
        assert URIRef(subject + "-dataset") in set(rdf_graphs[0].subjects())
        fragment = "#" + subject.split("#")[1]
        assert graph[fragment]["identifier"] == record["entity_key"]
        reps = [r for r in primary if r["about"]["@id"] == fragment]
        assert (
            len(reps) == 1 and reps[0]["mainEntity"]["@id"] == assets["Model"]["name"]
        )
        subjects.add(subject)
    assert len(subjects) == 3


def test_guided_group_input_and_idempotency(guided, tmp_path):
    _, client, url, (own, _), _ = guided
    own = {**own, "Idempotency-Key": "same-layout"}
    form = {
        "deposit_layout": "grouped",
        "sample_id": "three-model-batch",
        "group_title": "Study collection",
    }
    for update in (
        {"group_title": ""},
        {"sample_id": "bronze-seal"},
        {"group_title": "https://example.org/?token=test"},
        {"deposit_layout": "per_entity"},
        {"run_mode": "practice"},
    ):
        assert client.post(url, headers=own, data={**form, **update}).status_code == 400
    (tmp_path / queue.GROUP_HEARTBEAT).unlink()
    assert client.post(url, headers=own, data=form).status_code == 503
    (tmp_path / queue.GROUP_HEARTBEAT).touch()
    assert client.post(url, headers=own, data=form).status_code == 202
    assert client.post(url, headers=own, data=form).status_code == 200
    assert (
        client.post(
            url, headers=own, data={**form, "group_title": "New title"}
        ).status_code
        == 409
    )


def test_demo_counts_actual_deposits(tmp_path):
    opts = {"user_id": 1, "sign_in": "window", "demo_window": 1000}
    # A previous release stored only model_count. Retain its charge of three deposits.
    for i in range(9):
        job, _ = queue.reserve(
            tmp_path,
            **opts,
            request_key=str(i),
            parameters={"sample_id": "batch", "model_count": 3},
        )
        queue.enqueue(tmp_path, job)
        queue.claim(tmp_path)
        queue.update(tmp_path, job, "completed")
        queue.trim(tmp_path, job)
    for i in range(3):
        job, _ = queue.reserve(
            tmp_path,
            **opts,
            request_key=f"g{i}",
            parameters={
                "grouped_sample_id": "batch",
                "deposit_layout": "grouped",
                "model_count": 3,
            },
        )
        queue.enqueue(tmp_path, job)
        assert queue.claim(tmp_path)["reserved"] == 3 * queue.SAMPLE_RESERVATION
        queue.update(tmp_path, job, "completed")
        queue.trim(tmp_path, job)
    with pytest.raises(queue.QueueError, match="run limit"):
        queue.reserve(tmp_path, **opts, request_key="last", parameters={})


def test_group_rejects_mixed_access_before_allocating(tmp_path):
    sandbox = Sandbox()
    records = [
        ({"zenodo": {"license": rights, "access_right": "open"}}, {}, None, None)
        for rights in ("cc-by-4.0", "cc0-1.0")
    ]
    with pytest.raises(ValueError, match="incompatible license"):
        worker._deposit_group(
            sandbox,
            {},
            records,
            "Two models",
            tmp_path,
            tmp_path,
            lambda *_: None,
            False,
        )
    assert not sandbox.records
    assert not (tmp_path / "grouped-draft.json").exists()


@pytest.mark.parametrize(
    "parameters",
    [
        {
            "grouped_sample_id": "three-model-batch",
            "deposit_layout": "grouped",
            "model_count": 3,
        },
        {"sample_id": "three-model-batch", "model_count": 1},
    ],
)
def test_operator_cannot_publish_batch(guided, tmp_path, parameters):
    from scripts.model_publication import publish_sample

    app, *_ = guided
    job, _ = queue.reserve(
        tmp_path,
        user_id=1,
        sign_in="operator",
        demo_window=1000,
        request_key="sample",
        parameters={**parameters, "metadata_source": "archive"},
    )
    queue.enqueue(tmp_path, job)
    queue.claim(tmp_path)
    queue.update(tmp_path, job, "completed")
    with app.app_context(), pytest.raises(SystemExit, match="limited to a sample"):
        publish_sample(job)
