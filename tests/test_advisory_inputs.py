from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path

import pytest
from flask import Flask
from openpyxl import Workbook

from database.database import db
from database.models import File, Session, User
from exceptions import ValidationError
from services import advisory_inputs as inputs


def source(content, suffix=".csv", options=None, filename=None):
    return inputs.Source(Path("source" + suffix), options or {}, filename, content, sha256(content).hexdigest())


def workbook(**sheets):
    book = Workbook()
    book.remove(book.active)
    for name, rows in sheets.items():
        tab = book.create_sheet(name)
        for row in rows:
            tab.append(row)
    buf = BytesIO()
    book.save(buf)
    return buf.getvalue()


def test_bounded_csv_preserves_identifiers_and_never_guesses_asset_from_a_value():
    headers, values, names, _, file_role = inputs.worksheet(source(
        b'Object ID,Photo,Note\n000198,photo.tif,"NA,yes"\nNA,other.tif,"a\nb"\n'))
    assert headers == ["Object ID", "Photo", "Note"]
    assert values == [["000198", "photo.tif", "NA,yes"], ["NA", "other.tif", "a\nb"]]
    assert not file_role and names == ["", ""]
    named = inputs.worksheet(source(b'Object ID;Filename\nNA;model.glb\n'))
    assert named[2] == ["model.glb"] and named[4]
    explicit = inputs.worksheet(source(b'ID;Photo\nNA;scan.tif\n', filename="Photo"))
    assert explicit[2] == ["scan.tif"] and explicit[4]
    with pytest.raises(ValidationError, match="header"):
        inputs.worksheet(source(b'ID;Filename\n42;model.glb\n', options={"use_first_row_as_header": False}))


def test_csv_bounds_checked_during_import(monkeypatch):
    monkeypatch.setattr(inputs, "MAX_COLUMNS", 2)
    with pytest.raises(ValidationError, match="512 columns"):
        inputs.worksheet(source(b"ID,A,B\n10,one,two\n"))
    monkeypatch.setattr(inputs, "MAX_CELLS", 4)
    with pytest.raises(ValidationError, match="million cells"):
        inputs.worksheet(source(b"ID,A\n1,one\n2,two\n"))
    with pytest.raises(ValidationError, match="header width"):
        inputs.worksheet(source(b"ID,A\n1\n", options={"delimiter": ","}))
    with pytest.raises(ValidationError, match="unique"):
        inputs.worksheet(source(b"ID,id\n1,2\n"))
    monkeypatch.setattr(inputs, "MAX_CSV_LINE", 10)
    with pytest.raises(ValidationError, match="physical CSV"):
        inputs.worksheet(source(b"ID,A\n1,Looooooooong\n"))


def test_excel_reads_saved_sheet_with_original_literals_and_bounded_dimensions(monkeypatch):
    data = workbook(Metadata=[["ID", "Title", "Comment"], ["0018", "NA"], ["0019", "Object", "ends"]],
                    Notes=[["Text"], ["Unrelated"]])
    selected = source(data, ".xlsx", {"sheet_name": "Metadata"})
    header, rows, *_ = inputs.worksheet(selected)
    assert header == ["ID", "Title", "Comment"] and rows[0] == ["0018", "NA", ""]
    with pytest.raises(ValidationError, match="sheet"):
        inputs.worksheet(source(data, ".xlsx"))
    with pytest.raises(ValidationError, match="sheet"):
        inputs.worksheet(source(data, ".xlsx", {"sheet_name": "Deleted"}))
    monkeypatch.setattr(inputs, "MAX_CELLS", 5)
    with pytest.raises(ValidationError, match="million cells"):
        inputs.worksheet(selected)


@pytest.fixture
def workspace(tmp_path):
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    db.init_app(app)
    with app.app_context():
        db.create_all()
        actor = User(email="owner@example.com", password_hash="unused", is_verified=True)
        db.session.add(actor)
        db.session.flush()
        project = Session(session_dir=str(tmp_path / "session"), user_id=actor.id)
        db.session.add(project)
        db.session.commit()
        uploads = Path(project.session_dir) / "uploads"
        uploads.mkdir(parents=True)
        yield project, actor, uploads


def test_asset_aliases_are_held_for_the_entire_worksheet(workspace):
    project, actor, uploads = workspace
    original = uploads / "scan.glb"
    original.write_bytes(b"scan")
    os.link(original, uploads / "same.glb")
    (uploads / "link.glb").symlink_to(original)
    clean = uploads / "different.glb"
    clean.write_bytes(b"independent")
    names = ["scan.glb", "./scan.glb", "same.glb", "link.glb", clean.name]
    index = inputs.asset_index(project, actor, names)
    assert index.conflicts == set(names[:-1])
    for name in names[:-1]:
        with pytest.raises(ValidationError, match="same source asset"):
            index.reference(name)
    assert index.reference(clean.name)["sha256"] == sha256(b"independent").hexdigest()
    assert str(uploads) not in str(index.reference(clean.name))


def test_registered_path_conflict_and_replacement_are_detected(workspace):
    project, actor, uploads = workspace
    one = uploads / "one.glb"
    two = uploads / "two.glb"
    one.write_bytes(b"one")
    two.write_bytes(b"two")
    db.session.add_all([File(session_id=project.id, filename="alias.glb", path=str(p)) for p in (one, two)])
    db.session.commit()
    index = inputs.asset_index(project, actor, ["alias.glb", "one.glb", "two.glb"])
    assert index.conflicts == {"alias.glb", "one.glb", "two.glb"}
    index = inputs.asset_index(project, actor, ["one.glb"])
    extra = uploads / "replacement"
    extra.write_bytes(b"new")
    extra.replace(one)
    with pytest.raises(ValidationError, match="changed"):
        index.reference("one.glb")
    outside = uploads.parent.parent / "other-project.glb"
    outside.write_bytes(b"outside")
    two.unlink()
    two.symlink_to(outside)
    with pytest.raises(ValidationError):
        inputs.asset_index(project, actor, ["two.glb"]).reference("two.glb")


def test_mounted_source_snapshot_requires_current_grant_and_binds_selected_location(workspace):
    import json
    from flask import current_app
    from database.models import UserMetadata

    project, actor, uploads = workspace
    mounted = uploads.parent.parent / "mounted"
    scan_dir = mounted / "project"
    scan_dir.mkdir(parents=True)
    file = mounted / "selected.csv"
    file.write_bytes(b"ID,Filename\n42,scan.glb\n")
    (scan_dir / "scan.glb").write_bytes(b"scan")
    current_app.config["LOCAL_INPUT_PATH"] = str(mounted)
    project.origin_type = "mounted_input"
    metadata = {"file_path": str(file), "directory_root": str(scan_dir), "storage_mode": "local"}
    db.session.add(UserMetadata(session_id=project.id, field_name="msf_profile", field_value=json.dumps(metadata)))
    db.session.commit()
    with pytest.raises(ValidationError, match="authorized"):
        inputs.session_source(project, actor)
    actor.set_capabilities(["mounted_input_access"])
    db.session.commit()
    snapshot = inputs.session_source(project, actor)
    content = snapshot.content
    file.write_bytes(b"ID,Filename\n43,other.glb\n")
    assert snapshot.content == content
    _, rows, names, _, _ = inputs.worksheet(snapshot)
    assert rows[0][0] == "42"
    assert inputs.asset_index(project, actor, names).reference("scan.glb")["sha256"] == sha256(b"scan").hexdigest()
    copied = mounted / "different.csv"
    copied.write_bytes(content)
    metadata["file_path"] = str(copied)
    row = UserMetadata.query.filter_by(session_id=project.id, field_name="msf_profile").one()
    row.field_value = json.dumps(metadata)
    db.session.commit()
    other = inputs.session_source(project, actor)
    assert snapshot.sha256 == other.sha256
    assert snapshot.fingerprint({}, ["crm"], None) != other.fingerprint({}, ["crm"], None)

def test_model_column_and_registry_ambiguities_are_rejected(tmp_path):
    app = Flask(__name__)
    registry = tmp_path / "contracts.json"
    app.config["ADVISORY_CONTRACTS_FILE"] = str(registry)
    entry = {"label": "Worksheet", "sources": []}
    with app.app_context():
        for permitted in ([], ["Title", "Date"]):
            registry.write_text(json.dumps({"worksheet": {**entry, "model_columns": permitted}}))
            assert inputs.contracts()["worksheet"]["model_columns"] == permitted
        for invalid in ("Title", [3], [""], ["Title", "Title"], ["x" * 161], [str(i) for i in range(49)]):
            registry.write_text(json.dumps({"worksheet": {**entry, "model_columns": invalid}}))
            with pytest.raises(ValidationError):
                inputs.contracts()
        registry.write_text('{"worksheet": {"label":"A","label":"B","sources":[]}}')
        with pytest.raises(ValidationError):
            inputs.contracts()

def test_per_target_column_restrictions_require_allowed_exact_headers(tmp_path):
    app = Flask(__name__)
    registry = tmp_path / "target-contracts.json"
    app.config["ADVISORY_CONTRACTS_FILE"] = str(registry)
    entry = {"label": "Worksheet", "sources": [], "model_columns": ["Title", "Date"]}
    with app.app_context():
        policy = {"zenodo.title": ["Title"], "crm.production_timespan": []}
        registry.write_text(json.dumps({"worksheet": {**entry, "model_target_columns": policy}}))
        assert inputs.contracts()["worksheet"]["model_target_columns"] == policy
        for invalid in ({"zenodo.any": []}, {"zenodo.title": ["Note"]}, {"zenodo.title": ["Title", "Title"]},
                        {"zenodo.title": "Title"}, []):
            registry.write_text(json.dumps({"worksheet": {**entry, "model_target_columns": invalid}}))
            with pytest.raises(ValidationError):
                inputs.contracts()
        del entry["model_columns"]
        registry.write_text(json.dumps({"worksheet": {**entry, "model_target_columns": {}}}))
        with pytest.raises(ValidationError):
            inputs.contracts()


def test_reused_whole_sheet_asset_index_detects_cross_chunk_alias_and_registry_change(workspace):
    project, actor, uploads = workspace
    originals = uploads.parent / "originals"
    originals.mkdir()
    first, second = originals / "first", originals / "second"
    first.write_bytes(b"first")
    second.write_bytes(b"second")
    (uploads / "first.glb").symlink_to(first)
    (uploads / "second.glb").symlink_to(second)
    names = ["first.glb", *(f"absent-{i}.glb" for i in range(35)), "second.glb"]
    index = inputs.asset_index(project, actor, names)
    assert inputs.asset_index(project, actor, names, previous=index) is index
    assert index.reference("second.glb")["sha256"] == sha256(b"second").hexdigest()
    second.unlink()
    os.link(first, second)
    with pytest.raises(ValidationError, match="changed"):
        index.reference("first.glb")
    modified = inputs.asset_index(project, actor, names, previous=index)
    assert modified is not index and modified.conflicts == {"first.glb", "second.glb"}
    second.unlink()
    second.write_bytes(b"second")
    modified = inputs.asset_index(project, actor, names, previous=modified)
    db.session.add(File(session_id=project.id, filename="absent-0.glb", path=str(first)))
    db.session.commit()
    assert inputs.asset_index(project, actor, names, previous=modified).conflicts == {"first.glb", "absent-0.glb"}
