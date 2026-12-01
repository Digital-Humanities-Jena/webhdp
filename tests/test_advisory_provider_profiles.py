"""Cross-check the source roles, access rules and file identities of local metadata artifacts."""
import json

from lxml import etree

from services import advisory_mapping as mapper
from services.advisory_mapping_providers import endpoint


def evaluate(profile, source, cells, record):
    return mapper.map_record(
        list(cells), list(cells.values()), [profile], [dict(source, id_column="id")],
        lookup=lambda *_: json.dumps(record).encode(),
    )["profiles"][profile]


def test_cooper_hewitt_physical_record_does_not_transfer_metadata_rights_to_images():
    record = dict(id="18704235", accession_number="2008-30-1-a/k", type="Robotic vacuum cleaner", date="2005")
    source = {"provider": "cooperhewitt", "bindings": {
        "crm.preferred_identifier": "accession_number", "crm.object_type": "type", "crm.production_timespan": "date",
    }}
    assert endpoint("cooperhewitt", record["id"]).endswith("/objects/187/042/35/18704235.json")
    assert evaluate("crm", source, record, record)["status"] == "local_ready"
    assert evaluate("edm", source, record, record)["status"] == "held"


def test_met_image_rights_require_the_oa_flag_a_matching_rendition_and_clear_credit():
    image = "https://images.metmuseum.org/CRDImages/as/web-large/example.jpg"
    record = dict(objectID=40, title="Example", primaryImageSmall=image, isPublicDomain=True,
                  rightsAndReproduction="", objectURL="https://www.metmuseum.org/art/collection/search/40")
    source = {"provider": "met", "bindings": {"edm.providedCHO_title": "Title", "edm.aggregation_isShownAt": "Page",
              "edm.display_image": "Picture", "edm.webResource_rights": "Photo reuse"}}
    cells = {"id": "40", "Title": "Example", "Page": record["objectURL"], "Picture": image, "Photo reuse": "CC0"}
    profile = evaluate("edm", source, cells, record)
    assert profile["fields"]["webResource_rights"]["evidence"]["display_image"] == image
    assert profile["status"] == "local_ready"
    for change in (dict(isPublicDomain=False), dict(rightsAndReproduction="Estate credit"),
                   dict(primaryImageSmall="https://example.org/scan.jpg"), dict(isPublicDomain="true")):
        assert "artifact" not in evaluate("edm", source, cells, {**record, **change})


def figshare():
    return dict(id=83, is_public=True, title="Instrument measurements", defined_type_name="dataset",
                description="Measurements from an instrument collection.", published_date="2020-03-11T12:05:00Z",
                authors=[{"full_name": "Acoustics Group"}], license={"name": "CC BY-NC-SA 4.0",
                "url": "https://creativecommons.org/licenses/by-nc-sa/4.0/"}, files=[{"is_link_only": False}],
                is_embargoed=False, is_confidential=False, is_metadata_record=False, download_disabled=False,
                embargo_options=[], embargo_type=None)


def test_figshare_projection_preserves_the_deposit_licence_and_access_conditions():
    source = {"provider": "figshare", "project_figshare_dataset": True}
    record = figshare()
    profile = evaluate("zenodo", source, {"id": "83"}, record)
    data = json.loads(profile["artifact"]["content"])["metadata"]
    assert (data["license"], data["creators"], data["publication_date"]) == (
        "cc-by-nc-sa-4.0", [{"name": "Acoustics Group"}], "2020-03-11")
    for changes in (dict(is_confidential=True), dict(embargo_options=[{"type": "future"}]), dict(is_metadata_record=True),
                    dict(files=[{"is_link_only": True}]), dict(license={**record["license"], "name": "CC BY 4.0"}),
                    dict(defined_type_name="figure"), dict(download_disabled=True)):
        assert "artifact" not in evaluate("zenodo", source, {"id": "83"}, {**record, **changes})


def test_zenodo_mets_checks_both_file_lists_before_using_mime_and_checksum(monkeypatch):
    file_id = "0a43190e-7919-4719-8ff3-0f5cc6481228"
    locator = "https://zenodo.org/api/records/25/files/scan%20A.tif/content"
    checksum = "md5:" + "a" * 32
    entry = dict(file_id=file_id, key="scan A.tif", access={"hidden": False}, status="completed", checksum=checksum,
                 mimetype="image/tiff", links={"content": locator})
    record = dict(id=25, submitted=True, metadata={"title": "Scan", "access_right": "open"},
                  files=[dict(id=file_id, key=entry["key"], checksum=checksum, links={"self": locator})])
    source = {"provider": "zenodo", "file_policy": {"role": "sole-public-file"},
              "bindings": {"mods.title": "Title", "mods.record_identifier": "id", "mods.mets_file_href": "File"}}
    cells = {"id": "25", "Title": "Scan", "File": locator}
    def assess(entries, **overrides):
        monkeypatch.setattr(mapper, "fetch_zenodo_files", lambda rid: json.dumps(dict(enabled=True, entries=entries)).encode())
        return evaluate("mods", source, cells, {**record, **overrides})
    xml = etree.fromstring(assess([entry])["artifact"]["content"].encode())
    item = xml.find(".//{http://www.loc.gov/METS/}file")
    assert (item.get("MIMETYPE"), item.get("CHECKSUM")) == ("image/tiff", "a" * 32)
    for entries in ([{**entry, "access": {"hidden": True}}], [{**entry, "checksum": "md5:" + "b" * 32}],
                    [{**entry, "file_id": "changed"}], [entry, entry], [], [{**entry, "mimetype": None}]):
        assert "artifact" not in assess(entries)
    assert "artifact" not in assess([entry], metadata={"title": "Scan", "access_right": "closed"})
    assert "artifact" not in assess([entry], files=record["files"] * 2)
