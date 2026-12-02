"""Small OCI fixtures for the offline image release gate."""

import gzip
import hashlib
import io
import json
import tarfile

import pytest

from scripts import package_offline_release as packager


def digest(payload):
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def write_image_archive(path, *, version, changed_layer=False):
    revision = "a" * 40
    tag = f"webhdp-backend:{version}-{revision[:12]}"
    rows = {}
    payload = b"test filesystem layer" * 8192

    def blob(body):
        name = digest(body)
        rows["blobs/sha256/" + name[7:]] = body
        return {"digest": name, "size": len(body)}

    layer = blob(gzip.compress(payload, mtime=0))
    configuration = blob(json.dumps({
        "os": "linux", "architecture": "amd64",
        "config": {"Labels": {"org.opencontainers.image.revision": revision, "org.opencontainers.image.version": version}},
        "rootfs": {"diff_ids": [digest(payload)]},
    }).encode())
    manifest = blob(json.dumps({"config": configuration, "layers": [layer]}).encode())
    manifest["annotations"] = {"io.containerd.image.name": f"docker.io/library/{tag}"}
    rows["index.json"] = json.dumps({"manifests": [manifest]}).encode()
    if changed_layer:
        key = "blobs/sha256/" + layer["digest"][7:]
        rows[key] = b"x" + rows[key][1:]
    with tarfile.open(path, "w") as archive:
        for name, body in rows.items():
            member = tarfile.TarInfo(name)
            member.size = len(body)
            archive.addfile(member, io.BytesIO(body))
    return tag, revision, len(payload)


def test_inventory_checks_version_and_filesystem_diff_digests(tmp_path):
    path = tmp_path / "images.tar"
    tag, revision, expanded = write_image_archive(path, version="0.1.0-alpha.6")
    files, size = packager.inventory(path, [tag], revision, "unused", version="0.1.0-alpha.6")
    assert size == expanded
    assert files[tag]["expanded_layer_bytes"] == expanded

    with pytest.raises(ValueError, match="version or source revision"):
        packager.inventory(path, [tag], revision, "unused", version="0.1.0-alpha.5")

    write_image_archive(path, version="0.1.0-alpha.6", changed_layer=True)
    with pytest.raises(ValueError, match="descriptor digest"):
        packager.inventory(path, [tag], revision, "unused", version="0.1.0-alpha.6")


def test_archive_version_refers_to_requested_commit_and_cannot_supply_a_path(monkeypatch):
    commands = []

    def committed(*command):
        commands.append(command)
        return '{"version":"0.1.0-alpha.6"}'

    monkeypatch.setattr(packager, "output", committed)
    assert packager.release_version("requested-revision") == "0.1.0-alpha.6"
    assert commands == [("git", "show", "requested-revision:version.json")]
    monkeypatch.setattr(packager, "output", lambda *command: '{"version":"0.1.0/../../release"}')
    with pytest.raises(ValueError, match="release identifier"):
        packager.release_version("requested-revision")
