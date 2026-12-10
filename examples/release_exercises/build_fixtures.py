#!/usr/bin/env python3
"""Build small release exercise inputs in a new local directory."""

import argparse
import io
import struct
import wave
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


def write_zip(path, files):
    with ZipFile(path, "x", compression=ZIP_STORED) as archive:
        for name, content in sorted(files.items()):
            member = ZipInfo(name, date_time=(2026, 12, 2, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, content)


def photo_scene(directory):
    from PIL import Image, ImageDraw

    files = {}
    for angle, offset in (("left", 14), ("centre", 31), ("right", 48)):
        image = Image.new("RGB", (192, 128), (235, 230, 215))
        draw = ImageDraw.Draw(image)
        draw.rectangle((offset, 28, offset + 44, 99), fill=(139, 86, 54))
        draw.ellipse((91, 14, 147, 70), outline=(22, 68, 62), width=7)
        draw.line((4, 115, 185, 115), fill=(22, 68, 62), width=3)
        with io.BytesIO() as data:
            image.save(data, format="PNG")
            files[f"{angle}/view.png"] = data.getvalue()
    write_zip(directory / "three-views.zip", files)


def audio_clip():
    with io.BytesIO() as data:
        with wave.open(data, "wb") as stream:
            stream.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            samples = [0, 1800, 0, -1800] * 500
            stream.writeframes(struct.pack(f"<{len(samples)}h", *samples))
        return data.getvalue()


def advisory_proposal(directory):
    source = b"o specimen\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
    write_zip(directory / "proposal-assets.zip", {"specimen.obj": source})
    (directory / "proposal-catalogue.csv").write_text(
        "Filename,Accession,Repository ID,Object type,Internal note\n"
        "specimen.obj,QA-CLAY-014,876543,Clay vessel,UNAPPROVED-QA-SENTINEL\n",
        encoding="utf-8",
    )


def deposit(directory):
    from services.hdm_deposit import build_deposit

    carrier = "collection.zip"
    members = {
        "audio/tone.wav": audio_clip(),
        "notes/observation.txt": b"Synthetic observation for the WebHDP release exercise.\n",
    }
    write_zip(directory / carrier, members)
    identities = [
        ("TONE-001", "Quarter-second test tone", "audio/tone.wav"),
        ("NOTE-001", "Test observation", "notes/observation.txt"),
    ]
    build_deposit(
        directory,
        {carrier: {"mediaType": "application/zip"}},
        title="Example recording and observation collection",
        description="Two independent catalogue entities in one shared carrier.",
        publication_date="2026-12-02",
        license_id="https://creativecommons.org/publicdomain/zero/1.0/",
        identifier="urn:uuid:4121887b-00d8-47d1-926b-215394a8e42a",
        entities=[
            {
                "entity_key": identity,
                "title": title,
                "files": [
                    {"deposit_key": carrier, "file_purpose": "source_bundle", "member_path": member}
                ],
            }
            for identity, title, member in identities
        ],
        collection_namespace="https://example.org/webhdp/exercise",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    builders = {"photo-scene": photo_scene, "deposit": deposit, "advisory-proposal": advisory_proposal}
    parser.add_argument("fixture", choices=builders)
    parser.add_argument("directory", type=Path, help="a new output directory")
    args = parser.parse_args()
    args.directory.mkdir()
    builders[args.fixture](args.directory)


if __name__ == "__main__":
    main()
