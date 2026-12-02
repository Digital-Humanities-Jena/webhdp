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
        self.posts = 0
        self.puts = 0
        self.bucket = "https://sandbox.zenodo.org/api/files/fixture-bucket"
        self.fail_final_upload = False

    def request(self, method, url, **kwargs):
        assert "publish" not in url and kwargs["allow_redirects"] is False
        if method == "POST":
            self.posts += 1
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
            result = {"id": 701, "submitted": False, "links": {"bucket": self.bucket},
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


if __name__ == "__main__":
    unittest.main()
