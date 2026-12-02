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


def release_version(revision):
    version = json.loads(output("git", "show", f"{revision}:version.json"))["version"]
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?", version):
        raise ValueError("The committed version is not a supported release identifier.")
    if len(version) + 13 > 128:
        raise ValueError("The release identifier is too long for an image tag.")
    return version


def archive_source(revision, version, destination):
    with destination.open("wb") as stream:
        with subprocess.Popen(
            ["git", "archive", f"--prefix=WebHDP-{version}/", revision], stdout=subprocess.PIPE,
        ) as process:
            try:
                command("gzip", "-n", "-4", stdin=process.stdout, stdout=stream)
            finally:
                process.stdout.close()
            if process.wait():
                raise RuntimeError("Could not export the committed source tree.")


def stream_digest(stream):
    digest = hashlib.sha256()
    size = 0
    while block := stream.read(1024 * 1024):
        digest.update(block)
        size += len(block)
    return "sha256:" + digest.hexdigest(), size


def inventory(archive, tags, revision, redis_digest, *, version):
    """Check each downloaded blob and the uncompressed filesystem layer digests."""
    images = {}
    layers = {}
    with tarfile.open(archive, "r:") as tar:
        def blob_path(desc):
            digest = desc["digest"]
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
                raise ValueError("Invalid OCI descriptor.")
            return "blobs/sha256/" + digest[7:]

        def read_document(desc):
            path = blob_path(desc)
            member = tar.getmember(path)
            if not member.isfile() or not 0 < member.size <= 16 * 1024 * 1024:
                raise ValueError("Invalid OCI JSON document.")
            with tar.extractfile(member) as stream:
                body = stream.read()
            if "sha256:" + hashlib.sha256(body).hexdigest() != desc["digest"] or len(body) != desc["size"]:
                raise ValueError("OCI blob does not match its descriptor.")
            return json.loads(body)

        def verify_blob(desc):
            member = tar.getmember(blob_path(desc))
            if not member.isfile() or member.size != desc["size"]:
                raise ValueError("OCI blob does not match its descriptor size.")
            with tar.extractfile(member) as stream:
                if stream_digest(stream) != (desc["digest"], desc["size"]):
                    raise ValueError("OCI blob does not match its descriptor digest.")
            return member

        def layer_content(member):
            with tar.extractfile(member) as stream:
                kind = stream.read(2)
                stream.seek(0)
                if kind == b"\x1f\x8b":
                    with gzip.GzipFile(fileobj=stream) as expanded:
                        return stream_digest(expanded)
                return stream_digest(stream)

        index = json.load(tar.extractfile("index.json"))
        for desc in index["manifests"]:
            manifest = read_document(desc)
            config = read_document(manifest["config"])
            name = desc.get("annotations", {}).get("io.containerd.image.name", "").removeprefix("docker.io/library/")
            if not name:
                # Official upstream images may include an untagged provenance attestation.
                if desc.get("annotations", {}).get("io.containerd.manifest.subject") != redis_digest:
                    raise ValueError("Unexpected untagged OCI manifest.")
                for layer in manifest["layers"]:
                    verify_blob(layer)
                continue
            if name not in tags or name in images or (config["os"], config["architecture"]) != ("linux", "amd64"):
                raise ValueError("Unexpected image tag or platform.")
            if name.startswith("webhdp-redis:"):
                if desc["digest"] != redis_digest:
                    raise ValueError("Redis differs from the upstream Linux/amd64 manifest.")
            else:
                labels = config["config"].get("Labels") or {}
                if labels.get("org.opencontainers.image.revision") != revision or labels.get("org.opencontainers.image.version") != version:
                    raise ValueError("Application image version or source revision differs.")
            expanded = 0
            for desc_layer, expected in zip(manifest["layers"], config["rootfs"]["diff_ids"], strict=True):
                key = desc_layer["digest"]
                if key not in layers:
                    member = verify_blob(desc_layer)
                    layers[key] = (*layer_content(member), member.size)
                if layers[key][0] != expected or layers[key][2] != desc_layer["size"]:
                    raise ValueError("Filesystem layer does not match its configuration.")
                expanded += layers[key][1]
            images[name] = {"manifest_sha256": desc["digest"], "config_sha256": manifest["config"]["digest"],
                            "filesystem_layers": len(manifest["layers"]), "expanded_layer_bytes": expanded}
    if set(images) != set(tags):
        raise ValueError("Incomplete offline image set.")
    return images, sum(size for _, size, _ in layers.values())


def package_images(stage, source, work, revision, version, tag):
    engine_api = output("docker", "version", "--format", "{{.Server.APIVersion}}")
    if not re.fullmatch(r"[0-9]+\.[0-9]+", engine_api) or tuple(map(int, engine_api.split("."))) < (1, 48):
        raise ValueError("Docker API 1.48 or newer is required for the image kit.")
    tree = work / "source"
    tree.mkdir()
    command("tar", "-xzf", str(source), "--strip-components=1", "-C", str(tree))
    tags = []
    for component, context in (("backend", "."), ("frontend", "frontend"), ("hpc-link", "hpc-link")):
        name = f"webhdp-{component}:{tag}"
        command("docker", "buildx", "build", "--platform", "linux/amd64", "--provenance=false", "--load",
                "--label", f"org.opencontainers.image.revision={revision}",
                "--label", f"org.opencontainers.image.version={version}",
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
    images, expanded = inventory(archive, tags, revision, redis_digest, version=version)
    packed = stage / f"webhdp-{version}-linux-amd64-images.tar.gz"
    with archive.open("rb") as raw, packed.open("wb") as compressed:
        command("gzip", "-n", "-3", stdin=raw, stdout=compressed)
    meta = {"revision": revision, "version": version, "image_tag": tag, "platform": "linux/amd64",
            "images": images, "redis_upstream_index": pinned, "unique_expanded_layer_bytes": expanded,
            "compressed_images_bytes": packed.stat().st_size, "source_bytes": source.stat().st_size}
    (stage / "images.json").write_text(json.dumps(meta, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="HEAD")
    parser.add_argument("--output", type=Path, required=True, help="New directory for the completed kit")
    parser.add_argument("--source-only", action="store_true", help="Export the committed source and checksum without Docker")
    args = parser.parse_args()
    dest = args.output.resolve()
    if dest.exists():
        parser.error("Choose a new output directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    revision = output("git", "rev-parse", "--verify", args.revision + "^{commit}")
    version = release_version(revision)
    tag = f"{version}-{revision[:12]}"
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)
        stage = work / "kit"
        stage.mkdir()
        source = stage / f"WebHDP-{version}-source.tar.gz"
        archive_source(revision, version, source)
        if not args.source_only:
            package_images(stage, source, work, revision, version, tag)
        entries = [f"{checksum(path)}  {path.name}\n" for path in sorted(stage.iterdir())]
        (stage / "SHA256SUMS").write_text("".join(entries))
        stage.rename(dest)
    print(f"Packaged {tag} in {dest}")


if __name__ == "__main__":
    main()
