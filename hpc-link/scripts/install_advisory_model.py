"""Install a pinned text checkpoint or check an existing advisory CPU runtime."""

import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
from urllib.request import urlopen


WORKER = runpy.run_path(str(Path(__file__).resolve().parents[1] / "app/services/advisory_worker.py"))
REVISIONS = {
    "e4b": ("google/gemma-4-E4B-it-qat-q4_0-gguf", "4b4a2c1d584be7264f87aac328a1bc739ce81b6c"),
    "26b": ("google/gemma-4-26B-A4B-it-qat-q4_0-gguf", "d1c082be9cf3c8a514acf63b8761f4b41935842e"),
}


def check_runtime(root, tier):
    """Check a provisioned tier on its target CPU without downloading weights or starting inference."""
    root = root.resolve()
    filename, expected = WORKER["MODELS"][tier]
    weights = root / "models" / filename
    binary = root / "bin" / "llama-server"
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("A readable executable bin/llama-server is required.")
    if not weights.is_file() or WORKER["file_digest"](weights) != expected:
        raise ValueError("The installed checkpoint is missing or has a different SHA-256.")
    # Use the same library search path as the bounded worker. A successful launch also
    # checks the local dynamic loader and the instruction set needed by the executable.
    with tempfile.TemporaryDirectory() as workdir:
        env = {"PATH": os.defpath, "HOME": workdir, "LD_LIBRARY_PATH": str(binary.parent),
               "LANG": "C.UTF-8", "OMP_NUM_THREADS": "16"}
        try:
            help_text = subprocess.run([str(binary), "--help"], cwd=workdir, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30, check=True).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("llama-server could not start with the worker's library path on this CPU.") from exc
    required = ("--api-key-file", "--no-webui", "--jinja", "--reasoning-budget",
                "--chat-template-kwargs", "--no-cache-prompt", "--cache-ram")
    missing = [flag for flag in required if flag.encode() not in help_text]
    if missing:
        raise ValueError("Missing llama-server options: " + ", ".join(missing))
    return {"model_profile": tier, "model_sha256": expected, "model_bytes": weights.stat().st_size,
            "runtime_sha256": WORKER["runtime_fingerprint"](binary)}


def install(directory, tier, source):
    filename, expected = WORKER["MODELS"][tier]
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    if target.exists():
        if WORKER["file_digest"](target) != expected:
            raise ValueError(f"Existing checkpoint has a different checksum: {target}")
        return target
    repository, revision = REVISIONS[tier]
    url = f"https://huggingface.co/{repository}/resolve/{revision}/{filename}?download=true"
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temporary:
        partial = Path(temporary.name)
    try:
        with partial.open("wb") as stream, source.open("rb") if source else urlopen(url, timeout=120) as data:
            shutil.copyfileobj(data, stream, length=4 * 1024 * 1024)
        if WORKER["file_digest"](partial) != expected:
            raise ValueError("Downloaded checkpoint has a different checksum")
        # A competing install may have finished while the download was running.
        try:
            os.link(partial, target)
        except FileExistsError:
            if WORKER["file_digest"](target) != expected:
                raise
        return target
    finally:
        partial.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="CPU runtime root visible on compute nodes")
    parser.add_argument("--tier", choices=REVISIONS, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--source", type=Path, help="Install an existing local GGUF")
    mode.add_argument("--check", action="store_true", help="Check an installed tier without downloading or allocating")
    args = parser.parse_args()
    try:
        if args.check:
            print(json.dumps(check_runtime(args.root, args.tier)))
        else:
            print(install(args.root.resolve() / "models", args.tier, args.source))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Advisory runtime: {exc}\n")
