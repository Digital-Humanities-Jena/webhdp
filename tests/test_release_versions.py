"""Public release artifacts should identify the same WebHDP version."""
import json
from pathlib import Path
import tomllib

from packaging.version import Version
import yaml


ROOT = Path(__file__).resolve().parents[1]


def test_release_metadata_matches_runtime_version():
    version = json.loads((ROOT / "version.json").read_text())["version"]
    assert yaml.safe_load((ROOT / "CITATION.cff").read_text())["version"] == version
    assert json.loads((ROOT / "docs/api/openapi.json").read_text())["info"]["version"] == version

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    locked = [pkg["version"] for pkg in lock["package"] if pkg["name"] == project["name"]]
    assert locked == [project["version"]]
    assert Version(project["version"]) == Version(version)

    for prefix in ("frontend", "hpc-link/frontend"):
        package = json.loads((ROOT / prefix / "package.json").read_text())
        npm_lock = json.loads((ROOT / prefix / "package-lock.json").read_text())
        assert package["version"] == npm_lock["version"] == npm_lock["packages"][""]["version"] == version

    defaults = dict(line.split("=", 1) for line in (ROOT / ".env.example").read_text().splitlines()
                    if line and not line.startswith("#") and "=" in line)
    assert defaults["WEBHDP_IMAGE_TAG"] == version
    for name in ("BACKEND", "FRONTEND", "FAST_RENDERER", "ANY_TO_USDZ"):
        assert defaults[f"WEBHDP_{name}_IMAGE"].endswith(":" + version)
