"""Describe deposited model dependencies without repairing or transforming any bytes."""

import hashlib
import json
import posixpath
import shlex
import struct
import zipfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from hdm.graph import physical_key

LIMIT = 16 * 1024 * 1024
MATERIAL_MAPS = {"bump", "norm", "disp", "decal", "refl"}


def _resolve(owner, text, table, *, uri=False):
    if uri:
        parts = urlsplit(text)
        if parts.scheme or parts.netloc or parts.query or parts.fragment:
            return None
        text = unquote(parts.path, errors="strict")
    if not text or text.startswith("/") or "\\" in text:
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(owner), text))
    return table[target]["@id"] if target in table else None


def _local_refs(path, stream, table):
    ext = path.rpartition(".")[-1].lower()
    if ext not in {"obj", "mtl", "gltf", "glb"}:
        return []
    if ext == "glb":
        header = stream.read(20)
        if len(header) != 20:
            return None
        magic, version, _, length, kind = struct.unpack("<4sIII4s", header)
        if magic != b"glTF" or version != 2 or kind != b"JSON" or length > LIMIT:
            return None
        raw = stream.read(length)
    else:
        raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            return None
    if ext in {"gltf", "glb"}:
        doc = json.loads(raw)
        refs = []
        for field in ("buffers", "images"):
            for resource in doc.get(field, []):
                uri = resource.get("uri")
                if uri and not uri.startswith("data:"):
                    refs.append(_resolve(path, uri, table, uri=True))
        return refs
    refs = []
    for line in raw.decode("utf-8-sig").splitlines():
        terms = line.partition("#")[0].strip().split(maxsplit=1)
        if len(terms) != 2:
            continue
        command, value = terms[0].lower(), terms[1]
        if ext == "obj" and command == "mtllib":
            full = _resolve(path, value.strip('"'), table)
            refs.extend([full] if full else [_resolve(path, part, table) for part in shlex.split(value)])
        if ext == "mtl" and (command.startswith("map_") or command in MATERIAL_MAPS):
            # Wavefront map directives may include options followed by a filename with spaces.
            words = shlex.split(value)
            options = {
                "-blendu": 1,
                "-blendv": 1,
                "-boost": 1,
                "-mm": 2,
                "-texres": 1,
                "-clamp": 1,
                "-bm": 1,
                "-imfchan": 1,
                "-type": 1,
                "-colorspace": 1,
            }
            while words and words[0].startswith("-"):
                flag = words.pop(0).lower()
                if flag in ("-o", "-s", "-t"):
                    used = 0
                    while words and used < 3:
                        try:
                            float(words[0])
                        except ValueError:
                            break
                        words.pop(0)
                        used += 1
                    if not used:
                        return None
                elif flag in options and len(words) >= options[flag]:
                    del words[: options[flag]]
                else:
                    return None
            refs.append(_resolve(path, " ".join(words), table))
    return refs


def dependency_graph(directory, nodes):
    files = {n["@id"]: n for n in nodes if n.get("@type") == "File"}
    members = {n["@id"]: n for n in nodes if "hdm:ArchiveMember" in n.get("@type", [])}
    invalid = set()

    def inspect(table, opener):
        for path, node in table.items():
            if path.rpartition(".")[-1].lower() not in {"glb", "gltf", "obj", "mtl"}:
                continue
            try:
                with opener(path) as stream:
                    refs = _local_refs(path, stream, table)
            except (UnicodeError, ValueError, KeyError, TypeError, AttributeError):
                refs = None
            if refs is None or None in refs:
                invalid.add(node["@id"])
            elif refs:
                existing = {r["@id"] for r in node.get("dct:requires", [])}
                node["dct:requires"] = [{"@id": ref} for ref in sorted(existing | set(refs))]

    by_name = {physical_key(k): n for k, n in files.items()}
    inspect(by_name, lambda key: (Path(directory) / key).open("rb"))
    for name, carrier in by_name.items():
        if carrier.get("hdm:inventory") != "complete":
            continue
        contents = {
            members[r["@id"]]["hdm:memberPath"]: members[r["@id"]] for r in carrier.get("hasPart", [])
        }
        with zipfile.ZipFile(Path(directory) / name) as archive:
            inspect(contents, archive.open)
    return invalid


def add_detail_evidence(directory, doc, report_keys):
    """Attach the generator's measured properties only to individually matching staged GLBs."""
    if not report_keys:
        return
    nodes = doc["@graph"]
    files = [n for n in nodes if n.get("@type") == "File"]
    for report_key in report_keys:
        path = Path(directory) / report_key
        if path.stat().st_size > 4 * 1024 * 1024:
            raise ValueError("Geometric detail report exceeds the evidence limit.")
        report = json.loads(path.read_bytes())
        if report.get("component") != "geometric_lod_generator":
            continue
        levels = report.get("levels", {})
        if not isinstance(levels, dict) or set(levels) != {"high", "medium", "low"}:
            raise ValueError("Geometric detail report has an incomplete level set.")
        for level, metrics in levels.items():
            matching = [
                f
                for f in files
                if f["encodingFormat"] == "model/gltf-binary"
                and f["sha256"] == metrics.get("sha256")
                and f["contentSize"] == str(metrics.get("bytes"))
            ]
            if len(matching) != 1:
                continue
            asset = matching[0]
            count = metrics.get("triangles")
            if type(count) is not int or count < 0:
                raise ValueError("Invalid measured triangle count.")
            properties = []
            for label, value in (("Geometric level of detail", level), ("Triangle count", count)):
                identifier = (
                    "#metric-" + hashlib.sha256((asset["@id"] + "\0" + label).encode()).hexdigest()[:24]
                )
                if not any(n.get("@id") == identifier for n in nodes):
                    nodes.append({"@id": identifier, "@type": "PropertyValue", "name": label, "value": value})
                properties.append({"@id": identifier})
            asset["additionalProperty"] = properties
