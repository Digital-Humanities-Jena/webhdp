#!/usr/bin/env python3
"""Build a Linux/amd64 offline kit from a committed WebHDP source tree."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile


def command(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


def checksum(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def inventory(archive, tags, revision, redis_digest):
    """Check each downloaded blob and the uncompressed filesystem layer digests."""
    images = {}
    layers = {}
    with tarfile.open(archive, "r:") as tar:
        def read_blob(desc):
            digest = desc["digest"]
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise ValueError("Invalid OCI descriptor.")
            body = tar.extractfile("blobs/sha256/" + digest[7:]).read()
            if "sha256:" + hashlib.sha256(body).hexdigest() != digest or len(body) != desc["size"]:
                raise ValueError("OCI blob does not match its descriptor.")
            return body

        index = json.load(tar.extractfile("index.json"))
        for desc in index["manifests"]:
            manifest = json.loads(read_blob(desc))
            config = json.loads(read_blob(manifest["config"]))
            name = desc.get("annotations", {}).get("io.containerd.image.name", "").removeprefix("docker.io/library/")
            if not name:
                # Official upstream images may include an untagged provenance attestation.
                if desc.get("annotations", {}).get("io.containerd.manifest.subject") != redis_digest:
                    raise ValueError("Unexpected untagged OCI manifest.")
                for layer in manifest["layers"]:
                    read_blob(layer)
                continue
            if name not in tags or name in images or (config["os"], config["architecture"]) != ("linux", "amd64"):
                raise ValueError("Unexpected image tag or platform.")
            if name.startswith("webhdp-redis:"):
                if desc["digest"] != redis_digest:
                    raise ValueError("Redis differs from the upstream Linux/amd64 manifest.")
            elif (config["config"].get("Labels") or {}).get("org.opencontainers.image.revision") != revision:
                raise ValueError("Application image has the wrong source revision.")
            expanded = 0
            for desc_layer, expected in zip(manifest["layers"], config["rootfs"]["diff_ids"], strict=True):
                key = desc_layer["digest"]
                if key not in layers:
                    body = read_blob(desc_layer)
                    clear = gzip.decompress(body) if body.startswith(b"\x1f\x8b") else body
                    layers[key] = ("sha256:" + hashlib.sha256(clear).hexdigest(), len(clear))
                if layers[key][0] != expected:
                    raise ValueError("Expanded filesystem layer digest differs from its configuration.")
                expanded += layers[key][1]
            images[name] = {"manifest_sha256": desc["digest"], "config_sha256": manifest["config"]["digest"],
                            "filesystem_layers": len(manifest["layers"]), "expanded_layer_bytes": expanded}
    if set(images) != set(tags):
        raise ValueError("Incomplete offline image set.")
    return images, sum(size for _, size in layers.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--output", type=Path, required=True, help="New directory for the completed kit")
    args = parser.parse_args()
    dest = args.output.resolve()
    if dest.exists():
        parser.error("Choose a new output directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    revision = output("git", "rev-parse", "--verify", args.revision + "^{commit}")
    tag = "0.1.0-alpha.5-" + revision[:12]
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        stage = work / "kit"
        tree = work / "source"
        stage.mkdir()
        tree.mkdir()
        source = stage / "WebHDP-0.1.0-alpha.5-source.tar.gz"
        with (work / "source.tar").open("wb") as stream:
            command("git", "archive", "--prefix=WebHDP-0.1.0-alpha.5/", revision, stdout=stream)
        with (work / "source.tar").open("rb") as stream, source.open("wb") as compressed:
            command("gzip", "-n", "-4", stdin=stream, stdout=compressed)
        command("tar", "-xf", str(work / "source.tar"), "--strip-components=1", "-C", str(tree))
        tags = []
        for component, context in (("backend", "."), ("frontend", "frontend"), ("hpc-link", "hpc-link")):
            name = "webhdp-" + component + ":" + tag
            command("docker", "buildx", "build", "--platform", "linux/amd64", "--provenance=false", "--load",
                    "--label", "org.opencontainers.image.revision=" + revision,
                    "--label", "org.opencontainers.image.version=0.1.0-alpha.5",
                    "-t", name, "-f", str(tree / component / "Dockerfile"), str(tree / context))
            tags.append(name)
        pinned = re.search(r"^\s*image:\s*(redis:[^\s]+@sha256:[0-9a-f]{64})\s*$",
                           (tree / "docker-compose.prod.yml").read_text(), re.M).group(1)
        redis_index = json.loads(output("docker", "buildx", "imagetools", "inspect", "--raw", pinned))
        redis_digest, = [v["digest"] for v in redis_index["manifests"]
                         if v.get("platform", {}).get("os") == "linux" and v["platform"]["architecture"] == "amd64"]
        redis_leaf = "redis@" + redis_digest
        command("docker", "pull", "--platform", "linux/amd64", redis_leaf)
        tags.append("webhdp-redis:" + tag)
        command("docker", "tag", redis_leaf, tags[-1])
        archive = work / "images.tar"
        command("docker", "image", "save", "--platform", "linux/amd64", "-o", str(archive), *tags)
        images, expanded = inventory(archive, tags, revision, redis_digest)
        packed = stage / "webhdp-alpha5-linux-amd64-images.tar.gz"
        with archive.open("rb") as raw, packed.open("wb") as compressed:
            command("gzip", "-n", "-3", stdin=raw, stdout=compressed)
        meta = {"revision": revision, "image_tag": tag, "platform": "linux/amd64", "images": images,
                "redis_upstream_index": pinned, "unique_expanded_layer_bytes": expanded,
                "compressed_images_bytes": packed.stat().st_size, "source_bytes": source.stat().st_size}
        (stage / "images.json").write_text(json.dumps(meta, indent=2) + "\n")
        entries = [f"{checksum(path)}  {path.name}\n" for path in sorted(stage.iterdir())]
        (stage / "SHA256SUMS").write_text("".join(entries))
        stage.rename(dest)
    print(f"Packaged {tag} in {dest}")


if __name__ == "__main__":
    main()
