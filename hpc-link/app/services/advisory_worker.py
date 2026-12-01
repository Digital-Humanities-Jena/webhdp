"""Private, bounded llama.cpp inference in a CPU Slurm step. Uses the standard library."""

import argparse
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

# Google QAT Q4_0 text checkpoints. Provision these immutable files on shared storage.
MODELS = {
    "e4b": ("gemma-4-E4B_q4_0-it.gguf", "676c35070db6dbe52f93e9c864ee0fba4eddea94b9c875d9cb10daff453fbaee"),
    "26b": ("gemma-4-26B_q4_0-it.gguf", "3eca3b8f6d7baf218a7dd6bba5fb59a56ee25fe2d567b6f5f589b4f697eca51d"),
}


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def runtime_fingerprint(binary):
    digest = hashlib.sha256()
    files = {path.resolve() for path in binary.parent.glob("lib*.so*") if path.is_file()}
    files.add(binary)
    for path in sorted(files, key=lambda item: item.name):
        digest.update(path.name.encode() + b"\0" + bytes.fromhex(file_digest(path)))
    return digest.hexdigest()


def request_digest(body):
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class LocalConnection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self.path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self.path)


def call(path, token, endpoint, timeout, body=None):
    connection = LocalConnection(path, timeout)
    try:
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        data = None if body is None else json.dumps(body, ensure_ascii=False).encode()
        connection.request("GET" if data is None else "POST", endpoint, data, headers)
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError("The model could not process the bounded request.")
        return json.loads(response.read(1024 * 1024))
    finally:
        connection.close()


def physical_cores():
    topology = Path("/sys/devices/system/cpu")
    cores = set()
    for cpu in os.sched_getaffinity(0):
        entry = topology / f"cpu{cpu}" / "topology"
        cores.add(
            ((entry / "physical_package_id").read_text().strip(), (entry / "core_id").read_text().strip())
        )
    return len(cores)


def run(root, model_profile, profile, requests, deadline):
    if not os.environ.get("SLURM_JOB_ID") or physical_cores() != 16:
        raise RuntimeError("The worker requires a Slurm step bound to 16 physical cores.")
    binary = root / "bin" / "llama-server"
    model, expected = MODELS[model_profile]
    weights = root / "models" / model
    if file_digest(weights) != expected:
        raise RuntimeError("The installed checkpoint does not match the model profile.")
    runtime_digest = runtime_fingerprint(binary)
    with tempfile.TemporaryDirectory(prefix="webhdp-advisory-", dir="/tmp") as workdir:
        path = Path(workdir) / "worker.sock"
        key_file = Path(workdir) / "key"
        key = secrets.token_urlsafe(32)
        key_file.write_text(key + "\n")
        command = [
            str(binary),
            "-m",
            str(weights),
            "-ngl",
            "0",
            "-t",
            "16",
            "-tb",
            "16",
            "-c",
            "4096",
            "-np",
            "1",
            "--host",
            str(path),
            "--no-webui",
            "--jinja",
            "--reasoning-budget",
            "0",
            "--chat-template-kwargs",
            '{"enable_thinking":false}',
            "--no-cache-prompt",
            "--cache-ram",
            "0",
            "--api-key-file",
            str(key_file),
        ]
        env = {
            "PATH": os.defpath,
            "HOME": workdir,
            "LD_LIBRARY_PATH": str(root / "bin"),
            "LANG": "C.UTF-8",
            "OMP_NUM_THREADS": "16",
        }
        process = subprocess.Popen(
            command,
            cwd=workdir,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("The provisioned CPU server failed to start.")
                try:
                    if call(path, key, "/health", 2).get("status") == "ok":
                        break
                except (OSError, RuntimeError, http.client.HTTPException):
                    time.sleep(0.25)
            else:
                raise TimeoutError("The worker did not become ready in time.")
            results = []
            for body in requests:
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError("The allocation request time limit was reached.")
                response = call(path, key, "/v1/chat/completions", left, body)
                choice = response["choices"][0]
                if choice["finish_reason"] != "stop":
                    raise RuntimeError("The model returned an incomplete proposal.")
                selected = json.loads(choice["message"]["content"])
                properties = body["response_format"]["json_schema"]["schema"]["properties"]
                if (
                    not isinstance(selected, dict)
                    or set(selected) != set(properties)
                    or any(value not in properties[target]["enum"] for target, value in selected.items())
                ):
                    raise RuntimeError("The model returned an invalid source selection.")
                results.append(
                    {
                        "model_profile": model_profile,
                        "profile": profile,
                        "model_sha256": expected,
                        "runtime_sha256": runtime_digest,
                        "prompt_sha256": request_digest(body),
                        "selections": selected,
                    }
                )
            return results
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--tier", choices=MODELS, required=True)
    parser.add_argument("--profile", choices=["edm", "crm", "mods", "zenodo"], required=True)
    parser.add_argument("--seconds", type=int, required=True)
    args = parser.parse_args()
    os.umask(0o077)
    payload = json.load(sys.stdin)
    if not isinstance(payload, list) or not 1 <= len(payload) <= 8 or not 1 <= args.seconds <= 285:
        sys.exit("Invalid advisory work packet.")
    try:
        results = run(args.root.resolve(), args.tier, args.profile, payload, time.monotonic() + args.seconds)
    except TimeoutError:
        # A watchdog kill or lost SSH reply cannot attest that this worker finished.
        print("ADVISORY_WORKER_DEADLINE", flush=True)
        sys.exit(124)
    print(json.dumps(results))
