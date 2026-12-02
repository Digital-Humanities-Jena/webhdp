import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys

import pytest


@pytest.mark.parametrize("offline", [False, True])
def test_local_initialization_is_private_and_never_resets_existing_keys(tmp_path, offline):
    script = tmp_path / "scripts" / "init_local_compose.py"
    script.parent.mkdir()
    root = Path(__file__).resolve().parents[1]
    shutil.copyfile(root / "scripts" / script.name, script)
    shutil.copyfile(root / "version.json", tmp_path / "version.json")
    version = json.loads((root / "version.json").read_text())["version"]
    args = [sys.executable, str(script), "--port", "18080"]
    if offline:
        args += ["--offline", "--image-tag", "local-test"]
    result = subprocess.run(args, check=True, capture_output=True, text=True)
    env = tmp_path / ".env"
    settings = dict(line.split("=", 1) for line in env.read_text().splitlines())
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    keys = [settings[k] for k in ("SECRET_KEY", "CREDENTIAL_ENCRYPTION_KEY", "SETUP_BOOTSTRAP_TOKEN")]
    assert len(set(keys)) == 3 and all(len(k) >= 32 and k not in result.stdout + result.stderr for k in keys)
    files = settings["COMPOSE_FILE"].split(os.pathsep)
    assert files[:2] == ["docker-compose.prod.yml", "docker-compose.local.yml"]
    assert files[2:] == (["docker-compose.offline.yml"] if offline else [])
    assert settings["WEBHDP_IMAGE_TAG"] == ("local-test" if offline else f"local-{version}")
    assert settings["WEBHDP_HTTP_BIND"] == "127.0.0.1" and settings["WEBHDP_HTTP_PORT"] == "18080"
    assert settings["WEBHDP_ADVISORY_ENABLED"] == "false" and not settings["WEBHDP_ADVISORY_MODEL_PROFILES"]
    first = env.read_bytes()
    again = subprocess.run(args, capture_output=True, text=True)
    assert again.returncode == 1 and env.read_bytes() == first
    assert all(k not in again.stdout + again.stderr for k in keys)
