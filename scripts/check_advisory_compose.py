#!/usr/bin/env python3
"""Check a hosted advisory Compose stack without starting services or printing configuration."""

import argparse
import json
import posixpath
from pathlib import PurePosixPath
import subprocess
import sys


def mount_at(service, path, volumes):
    """Identify the backing store at a container path, including nested mount overrides."""
    path = PurePosixPath(posixpath.normpath(path))
    mounts = [m for m in service.get("volumes", []) if path.is_relative_to(m["target"])]
    if not mounts:
        return None
    mount = max(mounts, key=lambda m: len(PurePosixPath(m["target"]).parts))
    if mount["type"] not in {"bind", "volume"} or not mount.get("source"):
        return None
    suffix = path.relative_to(mount["target"])
    subpath = mount.get("volume", {}).get("subpath", "")
    source = mount["source"]
    if mount["type"] == "volume":
        source = volumes.get(source, {}).get("name", source)
    return mount["type"], source, str(PurePosixPath(subpath) / suffix), bool(mount.get("read_only"))


def check(config, expected_image=None):
    services = config["services"]
    required = ("backend", "worker", "advisory-worker", "hpc-queue")
    missing = [f"{name}: service missing" for name in required if name not in services]
    if missing:
        return missing
    errors = []
    api = services["backend"]
    api_env = api.get("environment", {})
    image = expected_image or api.get("image")
    if not image:
        errors.append("backend: set a released backend image")
    for name in required:
        svc = services[name]
        env = svc.get("environment", {})
        if svc.get("image") != image:
            errors.append(f"{name}: backend image mismatch")
        if name != "backend" and env.get("RUN_DB_BOOTSTRAP") == "1":
            errors.append(f"{name}: disable worker database bootstrap")
        if name == "backend":
            continue
        keys = ["DATABASE_URL", "CREDENTIAL_ENCRYPTION_KEY", "MAINTENANCE_FLAG_PATH"]
        if name in {"advisory-worker", "hpc-queue"}:
            keys += ["WEBHDP_ADVISORY_ENABLED", "WEBHDP_ADVISORY_MODEL_PROFILES",
                     "WEBHDP_ADVISORY_CPU_PARTITIONS", "WEBHDP_ADVISORY_CPU_CONSTRAINT",
                     "HPC_LINK_BASE_URL", "HPC_LINK_USERNAME", "HPC_LINK_PASSWORD", "HPC_LINK_API_KEY"]
            if "hpc-link-net" in api.get("networks", {}) and "hpc-link-net" not in svc.get("networks", {}):
                errors.append(f"{name}: missing gateway network")
        if name == "advisory-worker":
            keys += ["WEBHDP_ADVISORY_CONTRACTS_FILE", "WEBHDP_SESSIONS_PATH", "LOCAL_INPUT_PATH", "STORAGE_MODE"]
        for key in keys:
            if env.get(key) != api_env.get(key):
                errors.append(f"{name}: {key} differs from backend")

        paths = {"instance": ("/app/instance", True)}
        flag = api_env.get("MAINTENANCE_FLAG_PATH")
        if flag:
            paths["maintenance flag"] = (flag, False)
        database = api_env.get("DATABASE_URL") or "sqlite:////app/instance/hdp_web.db"
        if database.split(":", 1)[0].split("+", 1)[0] == "sqlite":
            filename = database.partition(":///")[2].split("?", 1)[0]
            if not filename or filename == ":memory:" or filename.startswith("file:"):
                errors.append(f"{name}: use a verifiable persistent SQLite file")
            else:
                paths["SQLite database"] = (str(PurePosixPath("/app/instance") / filename), True)
        if name == "advisory-worker":
            paths.update({
                "sessions": (api_env.get("WEBHDP_SESSIONS_PATH") or "/shared/sessions", False),
                "mounted inputs": (api_env.get("LOCAL_INPUT_PATH") or "/data/local_input", False),
            })
            if api_env.get("WEBHDP_ADVISORY_CONTRACTS_FILE"):
                paths["import contracts"] = (api_env["WEBHDP_ADVISORY_CONTRACTS_FILE"], False)
        for label, (path, writable) in paths.items():
            shared = mount_at(api, path, config.get("volumes", {}))
            own = mount_at(svc, path, config.get("volumes", {}))
            if not shared or not own or shared[:3] != own[:3] or (writable and (shared[3] or own[3])):
                errors.append(f"{name}: {label} mount mismatch or unavailable")
    advisory = services["advisory-worker"]
    if "advisory" not in advisory.get("profiles", []):
        errors.append("advisory-worker: missing optional advisory profile")
    for name, command in (("advisory-worker", ["advisory", "work"]), ("hpc-queue", ["hpc-queue"])):
        tokens = services[name].get("command") or []
        if isinstance(tokens, list) and tokens and str(tokens[0]).rsplit("/", 1)[-1] in {"python", "python3"}:
            tokens = tokens[2:] if tokens[1:2] == ["-m"] else []
        if tokens[:3] == ["flask", "--app", "app"]:
            tokens = tokens[3:]
        elif tokens[:1] == ["flask"]:
            tokens = tokens[1:]
        else:
            tokens = []
        if tokens[:len(command)] != command or "--once" in tokens:
            errors.append(f"{name}: expected the continuous worker command")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-f", "--file", action="append", default=[], help="Compose file, in deployment order")
    parser.add_argument("-p", "--project-name")
    parser.add_argument("--project-directory")
    parser.add_argument("--env-file", action="append", default=[])
    parser.add_argument("--backend-image", help="Reviewed backend image reference expected for these services")
    args = parser.parse_args()
    command = ["docker", "compose", "--profile", "advisory"]
    for file in args.file:
        command.extend(["-f", file])
    for file in args.env_file:
        command.extend(["--env-file", file])
    if args.project_directory:
        command.extend(["--project-directory", args.project_directory])
    if args.project_name:
        command.extend(["-p", args.project_name])
    try:
        # A rendered Compose document can contain passwords, tokens and local paths.
        rendered = subprocess.run([*command, "config", "--format", "json"], check=True,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60)
        errors = check(json.loads(rendered.stdout), args.backend_image)
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        print("Could not validate the Compose configuration. Check the file order and interpolation settings.", file=sys.stderr)
        return 1
    for error in errors:
        print(error, file=sys.stderr)
    if errors:
        return 1
    print("Advisory Compose configuration passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
