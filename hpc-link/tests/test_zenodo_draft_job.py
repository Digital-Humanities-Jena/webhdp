"""Allocation-side draft qualification with an in-memory repository transport."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import unquote
from zipfile import ZipFile

job_path = Path(__file__).resolve().parents[1] / "app/services/zenodo_draft_job.py"
spec = importlib.util.spec_from_file_location("draft_job", job_path)
job = importlib.util.module_from_spec(spec)
spec.loader.exec_module(job)
ROOT_KEY = "ro-crate-metadata.json"


class DraftTransport:
    def __init__(self):
        self.data = {}
        self.metadata = {"title": "Repository title", "description": "Repository description",
                         "publication_date": "2021-07-14", "license": {"id": "cc-by-4.0"}}
        self.gets = 0
        self.posts = 0
        self.puts = 0
        self.bucket = "https://sandbox.zenodo.org/api/files/fixture-bucket"
        self.fail_final_upload = False

    def request(self, method, url, **kwargs):
        assert "publish" not in url and kwargs["allow_redirects"] is False
        if method == "POST":
            self.posts += 1
            self.metadata = dict(kwargs["json"]["metadata"])
            result, code = {"id": 701}, 201
        elif method == "PUT":
            self.puts += 1
            key = unquote(url.rsplit("/", 1)[1])
            data = self.data[key] = kwargs["data"].read()
            if key == ROOT_KEY and self.fail_final_upload:
                raise TimeoutError("Connection lost after upload")
            result, code = {"size": len(data), "checksum": hashlib.md5(data).hexdigest()}, 201
        else:
            assert method == "GET" and url.endswith("/701")
            self.gets += 1
            result = {"id": 701, "submitted": False, "metadata": self.metadata.copy(), "links": {"bucket": self.bucket},
                      "files": [{"filename": k, "filesize": len(v), "checksum": hashlib.md5(v).hexdigest()}
                                for k, v in self.data.items()]}
            code = 200

        class Response:
            status_code = code

            def json(self):
                return result

        return Response()


class DraftJobTest(unittest.TestCase):
    def test_partial_upload_retry_and_tamper(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "roll.zip"
            with ZipFile(path, "w") as archive:
                archive.writestr("scan/roll.txt", "Example roll")
            payload = {"workspace": temp, "environment": "sandbox", "api_base": "https://sandbox.zenodo.org",
                       "metadata": {"title": "Roll", "description": "Scanned roll", "license": "cc-by-4.0"},
                       "files": [{"name": path.name, "remote_path": str(path), "metadata": {}}]}
            transport = DraftTransport()
            transport.fail_final_upload = True
            with self.assertRaises(TimeoutError):
                job.run(payload, transport)
            transport.fail_final_upload = False
            result = job.run(payload, transport)
            self.assertEqual((transport.posts, transport.puts), (1, 2))
            self.assertEqual(result["hdm"]["sha256"], hashlib.sha256(transport.data[ROOT_KEY]).hexdigest())
            graph = json.loads(transport.data[ROOT_KEY])["@graph"]
            self.assertEqual(next(n for n in graph if n["@id"] == "./")["identifier"], "https://sandbox.zenodo.org/records/701")
            self.assertTrue(any(n.get("hdm:memberPath") == "scan/roll.txt" for n in graph))
            transport.data[path.name] = b"changed"
            with self.assertRaisesRegex(ValueError, "different bytes"):
                job.run(payload, transport)
            transport.data["unmanaged"] = b"keep"
            with self.assertRaisesRegex(ValueError, "unexpected files"):
                job.run(payload, transport)
            self.assertEqual((transport.posts, transport.puts), (1, 2))

    def _plan(self, directory):
        files = []
        first, second = {"id": "K-1", "name": "Keyboard"}, {"id": "R-2", "name": "Roll"}
        for name, assignments in [("keys.glb", [first]), ("roll.tif", [second]), ("notes.txt", [first, second])]:
            path = Path(directory) / name
            path.write_bytes(name.encode())
            files.append({"name": name, "remote_path": str(path),
                          "metadata": {"subjects": assignments, "representationType": "reference"}})
        return {"workspace": directory, "environment": "sandbox", "api_base": "https://sandbox.zenodo.org",
                "metadata": {"title": "Playbacks", "description": "Keyboard and roll", "license": "cc-by-4.0"},
                "files": files}

    def test_explicit_and_shared_files_recover_after_reordering(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = self._plan(directory)
            transport = DraftTransport()
            transport.fail_final_upload = True
            with self.assertRaises(TimeoutError):
                job.run(payload, transport)
            payload["files"].reverse()
            for item in payload["files"]:
                item["metadata"]["subjects"].reverse()
            transport.fail_final_upload = False
            result = job.run(payload, transport)
            self.assertEqual((transport.posts, transport.puts), (1, 4))
            self.assertEqual(result["hdm"]["sha256"], hashlib.sha256(transport.data[ROOT_KEY]).hexdigest())
            nodes = {n["@id"]: n for n in json.loads(transport.data[ROOT_KEY])["@graph"]}
            self.assertEqual(next(n for n in nodes.values() if "Profile" in n.get("@type", []))["name"], "Heritage Deposit Manifest 1.0.0")
            links = {k: set() for k in ("K-1", "R-2")}
            for rep in nodes["./"]["mainEntity"]:
                node = nodes[rep["@id"]]
                subject = nodes[node["about"]["@id"]]
                identifier = subject["identifier"]
                fragment = "#subject-" + hashlib.sha256(identifier.encode()).hexdigest()[:24]
                self.assertEqual(subject["@id"], fragment)
                entry = node["mainEntity"]["@id"]
                self.assertEqual(node["@id"], "#representation-" + hashlib.sha256((fragment + "\0" + entry).encode()).hexdigest()[:24])
                links[identifier].add(entry)
            self.assertEqual(links, {"K-1":{"keys.glb","notes.txt"}, "R-2":{"roll.tif","notes.txt"}})

    def test_ambiguous_assignments_stop_before_creation(self):
        cases = [None, [], [{"id":"K-2"}], [{"id":"", "name":"Absent"}],
                 [{"id":"R-2", "name":"Different name"}], [{"id":"K-1","name":"Keyboard"}]*2]
        with tempfile.TemporaryDirectory() as directory:
            for assignments in cases:
                with self.subTest(assignments=assignments):
                    payload = self._plan(directory)
                    row = payload["files"][0]["metadata"]
                    if assignments is None:
                        del row["subjects"]
                    else:
                        row["subjects"] = assignments
                    transport = DraftTransport()
                    with self.assertRaises(ValueError):
                        job.run(payload, transport)
                    self.assertEqual((transport.gets,transport.posts,transport.puts),(0,0,0))

    def test_existing_edition_owns_title_terms_and_date(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = self._plan(directory)
            payload["deposition_id"] = "701"
            for item in payload["files"]:
                del item["metadata"]["subjects"]
            payload["metadata"] = {"title":"Local working title", "description":"Unreviewed notes",
                                   "publication_date":"2022-01-02", "license":"cc-by-4.0"}
            transport = DraftTransport()
            transport.metadata["access_conditions"] = "Consult the reading room for access."
            job.run(payload, transport)
            self.assertEqual((transport.posts, transport.puts), (0, 4))
            nodes = {n["@id"]: n for n in json.loads(transport.data[ROOT_KEY])["@graph"]}
            root = nodes["./"]
            self.assertEqual((root["name"], root["description"], root["datePublished"]),
                             ("Repository title","Repository description","2021-07-14"))
            self.assertEqual(nodes["#subject"]["name"], "Repository title")
            self.assertEqual(nodes["#terms"]["name"], "cc-by-4.0")
            self.assertEqual(nodes["#terms"]["description"], transport.metadata["access_conditions"])
            payload["metadata"] = {}
            job.run(payload, transport)
            self.assertEqual(transport.puts, 4)
            for declared in [{"license":"cc0-1.0"},{"access_conditions":"Other terms"}]:
                payload["metadata"] = declared
                with self.assertRaisesRegex(ValueError, "terms conflict"):
                    job.run(payload, transport)
                self.assertEqual((transport.posts, transport.puts), (0, 4))

    def test_existing_edition_requires_confirmed_metadata_and_detects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            payload = self._plan(directory)
            payload.update(deposition_id="701", metadata={})
            transport = DraftTransport()
            del transport.metadata["license"]
            with self.assertRaisesRegex(ValueError, "applicable terms"):
                job.run(payload, transport)
            self.assertEqual((transport.posts, transport.puts), (0, 0))
            transport.metadata["access_conditions"] = "Controlled access"
            transport.fail_final_upload = True
            with self.assertRaises(TimeoutError):
                job.run(payload, transport)
            transport.metadata["description"] = "A revised description"
            with self.assertRaisesRegex(ValueError, "descriptor changed"):
                job.run(payload, transport)
            self.assertEqual((transport.posts, transport.puts), (0, 4))


if __name__ == "__main__":
    unittest.main()
