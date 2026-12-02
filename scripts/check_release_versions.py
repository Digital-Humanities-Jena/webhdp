#!/usr/bin/env python3
"""Check that the candidate's runtime, package and deployment versions agree."""

import json
import re
import sys
import tomllib
from pathlib import Path

from dotenv import dotenv_values
from packaging.version import Version
from yaml import safe_load

ROOT = Path(__file__).resolve().parents[1]


def main():
    release = json.loads((ROOT / "version.json").read_text())["version"]
    pep_version = str(Version(release))
    problems = []
    for directory in ("frontend", "hpc-link/frontend"):
        package = json.loads((ROOT / directory / "package.json").read_text())
        locked = json.loads((ROOT / directory / "package-lock.json").read_text())
        if {package["version"], locked["version"], locked["packages"][""]["version"]} != {release}:
            problems.append(f"{directory} package and lock must use {release}.")

    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    lock = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    locked_webhdp = {package["version"] for package in lock if package["name"] == project["name"]}
    if {project["version"]} != {pep_version} or locked_webhdp != {pep_version}:
        problems.append(f"Python project and lock must use {pep_version}.")
    cff = safe_load((ROOT / "CITATION.cff").read_text())
    if cff.get("version") != release:
        problems.append(f"CITATION.cff must use {release}.")

    settings = dotenv_values(ROOT / ".env.example")
    images = {key: value for key, value in settings.items() if key.endswith("_IMAGE") and key.startswith("WEBHDP_")}
    if not images or any(not value or value.rsplit(":", 1)[-1] != release for value in images.values()):
        problems.append(f".env.example application images must use {release}.")
    if settings.get("WEBHDP_IMAGE_TAG") != release:
        problems.append(f".env.example WEBHDP_IMAGE_TAG must use {release}.")

    for filename in ("docker-compose.prod.yml", "docker-compose.plesk.yml",
                     "docker-compose.model-publication.yml", "docker-compose.offline.yml"):
        defaults = re.findall(r"\$\{WEBHDP_IMAGE_TAG:-([^}]+)}", (ROOT / filename).read_text())
        if set(defaults) != {release}:
            problems.append(f"{filename} image defaults must use {release}.")
    gateway = (ROOT / "hpc-link" / "app" / "config.py").read_text()
    if not re.search(rf'^\s*api_version: str = "{re.escape(release)}"$', gateway, re.M):
        problems.append(f"HPC-Link must report {release}.")

    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    print(f"WebHDP, HPC-Link and deployment metadata agree on {release}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
