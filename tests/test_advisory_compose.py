from copy import deepcopy
import subprocess
import sys

from scripts import check_advisory_compose as preflight


def rendered():
    api = {
        "image": "example.invalid/webhdp/backend:alpha-5",
        "environment": {"DATABASE_URL": "sqlite:////app/instance/project.sqlite"},
        "volumes": [
            {"type": "bind", "source": "/storage" + path, "target": path}
            for path in ("/app/instance", "/shared/sessions", "/data/local_input")
        ],
        "networks": {"hdp-network": {}, "hpc-link-net": {}},
    }
    services = {name: deepcopy(api) for name in ("backend", "advisory-worker", "hpc-queue", "worker")}
    services["advisory-worker"]["profiles"] = ["advisory"]
    for service, command in (("advisory-worker", ["advisory", "work"]), ("hpc-queue", ["hpc-queue"])):
        services[service]["command"] = ["python", "-m", "flask", "--app", "app", *command]
    return {"services": services}


def test_preflight_validates_the_release_image_and_background_commands():
    config = rendered()
    assert preflight.check(config) == []
    services = config["services"]
    services["worker"]["environment"]["RUN_DB_BOOTSTRAP"] = "1"
    services["advisory-worker"].pop("image")
    services["advisory-worker"]["command"].append("--once")
    services["advisory-worker"]["profiles"] = []
    services["hpc-queue"]["image"] = "old:release"
    del services["hpc-queue"]["networks"]["hpc-link-net"]
    assert set(preflight.check(config)) == {
        "advisory-worker: backend image mismatch", "hpc-queue: backend image mismatch",
        "advisory-worker: missing optional advisory profile", "advisory-worker: expected the continuous worker command",
        "worker: disable worker database bootstrap", "hpc-queue: missing gateway network",
    }


def test_specific_mount_and_settings_overrides_are_checked_without_displaying_values():
    config = rendered()
    services = config["services"]
    for s in services.values():
        s["environment"]["WEBHDP_ADVISORY_CONTRACTS_FILE"] = "/app/instance/contracts.json"
    worker = services["advisory-worker"]
    worker["volumes"].append({"type": "bind", "source": "/unshared/import.json", "target": "/app/instance/contracts.json"})
    worker["environment"]["CREDENTIAL_ENCRYPTION_KEY"] = "never-echo-this-value"
    worker["volumes"][1]["source"] = "/different-sessions"
    services["hpc-queue"]["volumes"][0]["read_only"] = True
    assert set(preflight.check(config)) == {
        "advisory-worker: CREDENTIAL_ENCRYPTION_KEY differs from backend", "advisory-worker: import contracts mount mismatch or unavailable",
        "advisory-worker: sessions mount mismatch or unavailable", "hpc-queue: instance mount mismatch or unavailable",
        "hpc-queue: SQLite database mount mismatch or unavailable",
    }


def test_failed_compose_render_is_redacted(monkeypatch, capsys):
    def fail(command, **kwargs):
        assert command[-3:] == ["config", "--format", "json"]
        assert kwargs["stderr"] == subprocess.DEVNULL
        raise subprocess.CalledProcessError(1, command, output=b"never-echo-this-value")

    monkeypatch.setattr(subprocess, "run", fail)
    monkeypatch.setattr(sys, "argv", ["preflight", "-f", "/private/compose.yml"])
    assert preflight.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Could not validate" in captured.err
    assert "never-echo" not in captured.err and "/private/" not in captured.err


def test_release_image_check_honors_selected_env_file_and_redacts_values(tmp_path, monkeypatch, capsys):
    from scripts import check_release_images

    for key in (*check_release_images.IMAGE_ENV_NAMES, "WEBHDP_IMAGE_TAG", "ALLOW_MUTABLE_IMAGE_TAGS"):
        monkeypatch.delenv(key, raising=False)
    env_file = tmp_path / "release.env"
    env_file.write_text("WEBHDP_IMAGE_TAG=alpha-5\n")
    monkeypatch.setattr(sys, "argv", ["preflight", "--env-file", str(env_file)])
    assert check_release_images.main() == 0
    monkeypatch.setenv("WEBHDP_BACKEND_IMAGE", "example.invalid/private-image:latest")
    assert check_release_images.main() == 1
    report = capsys.readouterr().err
    assert "WEBHDP_BACKEND_IMAGE" in report and "private-image" not in report


def test_release_example_keeps_advisory_and_model_tiers_opt_in():
    from pathlib import Path
    from dotenv import dotenv_values

    example = dotenv_values(Path(__file__).resolve().parents[1] / ".env.example")
    assert example["WEBHDP_ADVISORY_ENABLED"] == "false"
    assert example["WEBHDP_ADVISORY_MODEL_PROFILES"] == ""
