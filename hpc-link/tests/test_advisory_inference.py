import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from fastapi import Request
from fastapi.testclient import TestClient

from app.auth_store import AuthenticatedUser
from app.main import app
from app.routers import advisory
from app.security import get_api_key
from app.services.advisory_protocol import SuggestionRequest
from app.services.advisory_worker import MODELS, file_digest, request_digest, runtime_fingerprint
from scripts import install_advisory_model


class AdvisoryGatewayTests(unittest.TestCase):
    def setUp(self):
        async def auth(request: Request):
            request.state.current_user = AuthenticatedUser(
                user_id=8,
                username="member",
                is_admin=False,
                is_active=True,
                invited=True,
                allowed_partitions=[],
                allowed_gpu_types=[],
                max_duration_minutes=30,
                max_gpu_count=0,
            )
            return "test"

        app.dependency_overrides[get_api_key] = auth
        self.addCleanup(app.dependency_overrides.pop, get_api_key)
        self.client = TestClient(app)
        self.service = Mock()
        self.service._settings.webhdp_advisory_runtime_root = "/provisioned/cpu"
        self.service._lock = asyncio.Lock()
        self.session = SimpleNamespace(
            remote_session_dir="/work/session",
            owner_username="member",
            gpu_count=0,
            advisory_resources={"model_profile": "e4b", "physical_cores": 16},
        )
        self.service._webhdp_sessions = {"abc": self.session}
        self.service.get_webhdp_session_status = AsyncMock(
            return_value=SimpleNamespace(status="running", scheduler_state="RUNNING", remaining_seconds=600)
        )
        self.service._run_in_webhdp_allocation = AsyncMock()
        replace = patch.object(advisory, "hpc_application_service", self.service)
        replace.start()
        self.addCleanup(replace.stop)
        self.packet = {
            "model_profile": "e4b",
            "profile": "zenodo",
            "rows": [
                {
                    "fields": [{"id": "F1", "label": "Release title", "value": "Museum records"}],
                    "targets": ["title"],
                }
            ],
        }
        self.url = "/api/apps/webhdp/sessions/abc/advisory/suggest"

    def test_scoped_step_uses_stdin_and_checks_response_hash(self):
        digest = request_digest(SuggestionRequest.model_validate(self.packet).requests()[0])
        observation = {
            "profile": "zenodo",
            "model_profile": "e4b",
            "model_sha256": MODELS["e4b"][1],
            "runtime_sha256": "a" * 64,
            "prompt_sha256": digest,
            "selections": {"title": "F1"},
        }
        self.service._run_in_webhdp_allocation.return_value = (json.dumps([observation]), "", 0)
        res = self.client.post(self.url, json=self.packet)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(res.json(), {"results": [observation]})
        self.service._ensure_owner_access.assert_called_once()
        inner = self.service._run_in_webhdp_allocation.call_args
        self.assertIs(inner.args[0], self.session)
        self.assertNotIn("Museum records", inner.args[1])
        self.assertIn("Museum records", inner.kwargs["stdin"])
        observation["prompt_sha256"] = "0" * 64
        self.service._run_in_webhdp_allocation.return_value = (json.dumps([observation]), "", 0)
        self.assertEqual(self.client.post(self.url, json=self.packet).status_code, 502)

    def test_missing_opt_in_short_lease_wrong_tier_or_invalid_request_do_not_launch(self):
        self.packet["rows"][0]["targets"] = ["Evil"]
        self.assertEqual(self.client.post(self.url, json=self.packet).status_code, 422)
        self.packet["rows"][0]["targets"] = ["title"]
        self.service._settings.webhdp_advisory_runtime_root = None
        self.assertEqual(self.client.post(self.url, json=self.packet).status_code, 503)
        self.service._settings.webhdp_advisory_runtime_root = "/provisioned/cpu"
        self.session.advisory_resources = {"model_profile": "26b", "physical_cores": 16}
        self.assertEqual(self.client.post(self.url, json=self.packet).status_code, 409)
        self.session.advisory_resources = {"model_profile": "e4b", "physical_cores": 16}
        self.service.get_webhdp_session_status.return_value.remaining_seconds = 20
        self.assertEqual(self.client.post(self.url, json=self.packet).status_code, 409)
        self.service._run_in_webhdp_allocation.assert_not_awaited()

    def test_busy_expired_and_failed_steps_produce_no_suggestions(self):
        for code, expected in [(75, 409), (124, 504), (137, 504), (1, 503)]:
            with self.subTest(exit_code=code):
                self.service._run_in_webhdp_allocation.return_value = ("", "private worker output", code)
                response = self.client.post(self.url, json=self.packet)
                self.assertEqual(response.status_code, expected)
                self.assertNotIn("private worker output", response.text)
                self.assertNotIn("results", response.json())

    def test_only_a_confirmed_worker_deadline_carries_the_recovery_code(self):
        tagged = {"detail": {"code": "advisory_worker_deadline"}}
        for output, code, confirmed in (("ADVISORY_WORKER_DEADLINE\n", 124, True), ("", 124, False),
                                        ("ADVISORY_WORKER_DEADLINE", 137, False), ("", 137, False)):
            self.service._run_in_webhdp_allocation.return_value = (output, "", code)
            reply = self.client.post(self.url, json=self.packet)
            self.assertEqual(reply.status_code, 504)
            self.assertEqual(reply.json() == tagged, confirmed)
        self.service._run_in_webhdp_allocation.side_effect = TimeoutError()
        reply = self.client.post(self.url, json=self.packet)
        self.assertEqual(reply.status_code, 504)
        self.assertNotEqual(reply.json(), tagged)


class RuntimeInstallationTests(unittest.TestCase):
    def test_check_installed_tier_offline_and_reject_missing_or_incompatible_runtime(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            weights = root / "models" / "test.gguf"
            weights.parent.mkdir()
            weights.write_bytes(b"fixture checkpoint")
            binary = root / "bin" / "llama-server"
            binary.parent.mkdir()
            digest = file_digest(weights)
            with patch.dict(install_advisory_model.WORKER["MODELS"], {"e4b": (weights.name, digest)}), \
                    patch.object(install_advisory_model, "urlopen", side_effect=AssertionError("Unexpected download")):
                with self.assertRaisesRegex(ValueError, "executable"):
                    install_advisory_model.check_runtime(root, "e4b")
                binary.write_text("#!/bin/sh\nexit 1\n")
                binary.chmod(0o700)
                with self.assertRaisesRegex(ValueError, "could not start"):
                    install_advisory_model.check_runtime(root, "e4b")
                binary.write_text("#!/bin/sh\necho --version\n")
                with self.assertRaisesRegex(ValueError, "Missing llama-server options"):
                    install_advisory_model.check_runtime(root, "e4b")
                binary.write_text("#!/bin/sh\ntest \"$1\" = --help || exit 1\n"
                                  "echo --api-key-file --no-webui --jinja --reasoning-budget "
                                  "--chat-template-kwargs --no-cache-prompt --cache-ram\n")
                receipt = install_advisory_model.check_runtime(root, "e4b")
                self.assertEqual(receipt, {"model_profile": "e4b", "model_sha256": digest,
                                           "model_bytes": weights.stat().st_size, "runtime_sha256": runtime_fingerprint(binary)})
                weights.write_bytes(b"other")
                with self.assertRaisesRegex(ValueError, "checkpoint"):
                    install_advisory_model.check_runtime(root, "e4b")
                weights.unlink()
                with self.assertRaisesRegex(ValueError, "checkpoint"):
                    install_advisory_model.check_runtime(root, "e4b")

    def test_local_install_validates_existing_files_and_removes_partials(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            source = root / "source.gguf"
            source.write_bytes(b"fixture")
            models = root / "models"
            expected = file_digest(source)
            with patch.dict(install_advisory_model.WORKER["MODELS"], {"e4b": ("test.gguf", expected)}):
                target = install_advisory_model.install(models, "e4b", source)
                self.assertEqual(install_advisory_model.install(models, "e4b", None), target)
                target.write_bytes(b"damaged")
                with self.assertRaises(ValueError):
                    install_advisory_model.install(models, "e4b", source)
                self.assertEqual(target.read_bytes(), b"damaged")
                target.unlink()
                source.write_bytes(b"wrong")
                with self.assertRaises(ValueError):
                    install_advisory_model.install(models, "e4b", source)
                self.assertEqual(list(models.iterdir()), [])

    def test_runtime_identity_tracks_shared_library_changes(self):
        with TemporaryDirectory() as work:
            binary = Path(work) / "llama-server"
            binary.write_bytes(b"server")
            library = binary.with_name("libggml.so.1")
            library.write_bytes(b"library")
            binary.with_name("libggml.so").symlink_to(library.name)
            before = runtime_fingerprint(binary)
            library.write_bytes(b"changed")
            self.assertNotEqual(before, runtime_fingerprint(binary))
