import json
from hashlib import sha256

import pytest
from lxml import etree
from rdflib import Graph, Literal, Namespace, RDF

from services.advisory_mapping import map_record, validate_sources
from services.advisory_mapping_providers import ProviderLookupError, decode_record, endpoint


STAMP = "2026-11-30T12:00:00+00:00"
CRM = Namespace("http://www.cidoc-crm.org/cidoc-crm/")
ZEN = {"id": 42, "submitted": True, "metadata": {
    "title": "Field archive", "creators": [{"name": "Fieldwork Group"}],
    "publication_date": "2017-04-05", "license": {"id": "cc-by-nc-sa-2.0"},
    "access_right": "open", "resource_type": {"type": "dataset"}, "description": "Catalogued fieldwork."}}
MET = {"objectID": 42, "accessionNumber": "07.18a", "objectName": "Plaque", "objectDate": "ca. 1220",
       "geographyType": "Made in", "city": "probably Cologne", "title": "Plaque"}
CMA = {"data": {"id": 42, "title": "Portrait", "url": "https://clevelandart.org/art/1940.228",
                "share_license_status": "CC0", "images": {"web": {"url": "https://openaccess-cdn.clevelandart.org/1940.228/1940.228_web.jpg"}}}}
FIG = {"id": 42, "title": "Research dataset", "tags": ["prints"], "is_public": True, "is_embargoed": False,
       "download_disabled": False, "is_metadata_record": False,
       "files": [{"id": n, "is_link_only": False, "download_url": f"https://ndownloader.figshare.com/files/{n}",
                  "mimetype": "image/tiff", "computed_md5": "d" * 32} for n in (10, 11)]}


def native(zen=ZEN, extra=None):
    source = {"provider": "zenodo", "id_column": "Deposit", "native_zenodo": True, **(extra or {})}
    return map_record(["Deposit", "Title"], ["42", "Local title"], ["zenodo"], [source],
                      lookup=lambda p, i: json.dumps(zen).encode())["profiles"]["zenodo"]


def test_native_zenodo_preserves_order_roles_and_omissions():
    metadata = {**ZEN["metadata"], "creators": [{"name":"Fieldwork Group", "affiliation": "Museum"}, {"name": "Li, G."}]}
    report = native({**ZEN, "metadata": metadata})
    value = json.loads(report["artifact"]["content"])["metadata"]
    assert report["status"] == "local_ready"
    assert value["creators"] == metadata["creators"] and value["license"] == "cc-by-nc-sa-2.0"
    assert report["fields"]["license"]["evidence"]["path"] == "metadata.license.id"
    for missing in ("creators", "license", "description", "publication_date"):
        changed = dict(metadata)
        del changed[missing]
        held = native({**ZEN, "metadata": changed})
        assert "artifact" not in held and held["fields"][missing]["status"] == "held"
    assert "artifact" not in native({**ZEN, "metadata": {**metadata, "access_right": "embargoed"}})
    assert "artifact" not in native(extra={"bindings": {"zenodo.title": "Title"}})
    assert native({**ZEN, "id": 99})["status"] == "held"


@pytest.mark.parametrize("place", ["probably Cologne", "Cologne"])
def test_physical_crm_graph_preserves_event_subject_and_uncertainty(place):
    bound = {"crm.preferred_identifier": "Accession", "crm.object_type": "Class",
             "crm.production_timespan": "Date", "crm.production_place": "Place"}
    source = {"provider": "met", "id_column": "ID", "bindings": bound, "subject": "physical-object"}
    headers = ["ID", "Accession", "Class", "Date", "Place"]
    values = ["42", "07.18a", "Plaque", "ca. 1220", place]
    def evaluate(record):
        return map_record(headers, values, ["crm"], [source], lookup=lambda p, i: json.dumps(record).encode())["profiles"]["crm"]
    record = {**MET, "city": place}
    report = evaluate(record)
    assert report["status"] == "local_ready"
    assert report["profile_version"] == "webhdp-physical-production-3"
    evidence = report["fields"]["production_place"]["evidence"]
    assert (evidence["path"], evidence["role_path"], evidence["role_value"], evidence["rdf_property"]) == (
        "city", "geographyType", "Made in", "crm:P3_has_note")
    graph = Graph().parse(data=report["artifact"]["content"], format="xml")
    event = graph.value(predicate=RDF.type, object=CRM.E12_Production)
    obj = graph.value(event, CRM.P108_has_produced)
    assert (obj, RDF.type, CRM["E22_Human-Made_Object"]) in graph
    assert list(graph.triples((None, CRM.P3_has_note, None))) == [(event, CRM.P3_has_note, Literal(place))]
    assert (None, CRM.P7_took_place_at, None) not in graph
    assert (None, RDF.type, CRM.E53_Place) not in graph
    assert (None, None, Literal("ca. 1220")) in graph
    for changed in (evaluate({**record, "geographyType": "Found in"}), evaluate({**record, "city": "Mainz"})):
        assert changed["fields"]["production_place"]["status"] == "held"
        changed_graph = Graph().parse(data=changed["artifact"]["content"], format="xml")
        assert (None, CRM.P3_has_note, None) not in changed_graph
        assert (None, CRM.P7_took_place_at, None) not in changed_graph


def test_edm_binds_rights_only_to_named_display_image():
    image = CMA["data"]["images"]["web"]["url"]
    cols = {"edm.providedCHO_title": "Work", "edm.display_image": "Picture", "edm.webResource_rights": "Picture licence",
            "edm.aggregation_isShownAt": "Page"}
    source = {"provider": "cma", "id_column": "ID", "bindings": cols}
    def evaluate(data):
        return map_record(["ID", "Work", "Picture", "Picture licence", "Page"], ["42", "Portrait", image, "CC0", CMA["data"]["url"]],
                          ["edm"], [source], lookup=lambda p, i: json.dumps({"data": data}).encode())["profiles"]["edm"]
    result = evaluate(CMA["data"])
    assert result["status"] == "local_ready"
    from rdflib import URIRef
    e = Namespace("http://www.europeana.eu/schemas/edm/")
    g = Graph().parse(data=result["artifact"]["content"], format="xml")
    assert set(g.subjects(e.rights, None)) == {URIRef(image)}
    aggregation = g.value(predicate=e.hasView, object=URIRef(image))
    assert aggregation and g.value(aggregation, e.isShownAt) == URIRef(CMA["data"]["url"])
    assert not list(g.triples((None, e.isShownBy, None)))
    assert "artifact" not in evaluate({**CMA["data"], "share_license_status": "Copyrighted"})


def test_mets_role_switch_and_file_checks():
    cols = {"mods.title": "Title", "mods.record_identifier": "Item", "mods.mets_file_href": "File"}
    def evaluate(role, id, fig=FIG):
        source = {"provider": "figshare", "id_column": "Item", "bindings": cols,
                  "file_policy": {"role": role, "by_record": {"42": {"10": "access", "11":"preservation"}}}}
        return map_record(["Item", "Title", "File"], ["42", "Research dataset", f"https://ndownloader.figshare.com/files/{id}"],
                          ["mods"], [source], lookup=lambda p,i: json.dumps(fig).encode(), generated_at=STAMP)["profiles"]["mods"]
    for role, id in (("access",10), ("preservation",11)):
        result = evaluate(role,id)
        assert result["status"] == "local_ready", result["issues"]
        root = etree.fromstring(result["artifact"]["content"].encode())
        file = root.find(".//{http://www.loc.gov/METS/}fileGrp[@USE='PRIMARY']/{http://www.loc.gov/METS/}file")
        assert file.attrib["CHECKSUM"] == "d" * 32 and file.attrib["ID"] == f"FILE_{id}"
        assert file.get("USE") == role.upper()
        assert root.find(".//{http://www.loc.gov/METS/}fptr").get("FILEID") == file.get("ID")
    assert "artifact" not in evaluate("preservation",10)
    assert "artifact" not in evaluate("preservation",11,{**FIG,"files":[FIG["files"][0]]})
    assert "artifact" not in evaluate("access",10,{**FIG, "is_embargoed": True})


def test_mixed_subjects_exact_headers_and_lookup_failure():
    sources = [{"provider":"met","id_column":"ID","bindings":{"mods.record_identifier":"ID","edm.providedCHO_title":"Title"}},
               {"provider":"zenodo","id_column":"Deposit","native_zenodo": True}]
    lookup = lambda p,i:json.dumps(MET if p=="met" else ZEN).encode()
    report = map_record(["ID","Deposit","Title","Title"],["42","42","Plaque","Field archive"],
                        ["edm","mods","zenodo"],sources,lookup=lookup)
    assert report["profiles"]["mods"]["fields"]["record_identifier"]["status"] == "held"
    assert report["profiles"]["edm"]["fields"]["providedCHO_title"]["status"] == "held"
    assert report["profiles"]["zenodo"]["status"] == "local_ready"
    def missing(provider, id):
        raise ProviderLookupError("Provider unavailable.")
    result = map_record(["ID"],["42"],["edm"],sources[:1],lookup=missing)
    assert result["status"] == "held" and "Provider unavailable" in str(result["profiles"]["edm"]["issues"])


def test_registered_sources_accept_only_fixed_origins_and_valid_identities():
    with pytest.raises(ValueError):
        validate_sources([{"provider":"met","id_column":"ID","url":"https://example.org"}])
    with pytest.raises(ValueError):
        endpoint("met","../42")
    with pytest.raises(ValueError):
        decode_record("zenodo","42",json.dumps({**ZEN,"submitted":False}).encode())
    with pytest.raises(ValueError):
        decode_record("aic","42",b'{"data":[{"id":42}]}')
    with pytest.raises(ValueError):
        decode_record("cma","42",b'{"data":{"id":43}}')


def test_mixed_provider_columns_route_only_explicitly_absent_ids():
    sources = [{"provider": p, "id_column": p, "bindings": {"edm.providedCHO_title": "Title"}}
               for p in ("met", "cma")]
    calls = []

    def lookup(provider, rid):
        calls.append((provider, rid))
        return json.dumps({"met": MET, "cma": CMA}[provider]).encode()

    def title(headers, values):
        result = map_record(headers, values, ["edm"], sources, lookup=lookup)
        return result["profiles"]["edm"]["fields"]["providedCHO_title"]

    headers = ["met", "cma", "Title"]
    assert title(headers, ["42", "", "Plaque"])["evidence"]["provider"] == "met"
    assert title(headers, ["", "42", "Portrait"])["evidence"]["provider"] == "cma"
    assert calls == [("met", "42"), ("cma", "42")]
    for row in (["42", "42", "Plaque"], ["42", "invalid", "Plaque"], ["", "", "Plaque"]):
        assert title(headers, row)["status"] == "held"
    assert title(["met", "Title"], ["42", "Plaque"])["status"] == "held"
    assert title(["met", "cma", "cma", "Title"], ["42", "", "", "Plaque"])["status"] == "held"


def test_native_zenodo_access_and_license_preserve_restrictions():
    for right in ("closed", "restricted", "embargoed", "", None):
        result = native({**ZEN, "metadata": {**ZEN["metadata"], "access_right": right}})
        assert "artifact" not in result
    for extra in ({"access_conditions": "By permission"}, {"embargo_date": "2027-01-01"},
                  {"rights": [{"title": "Files have different rights"}]}):
        result = native({**ZEN, "metadata": {**ZEN["metadata"], **extra}})
        assert result["fields"]["access_right"]["status"] == "held"
        assert "artifact" not in result
    assert "artifact" not in native({**ZEN, "access": {"files": "restricted"}})
    assert native({"id": 42, "submitted": True})["status"] == "held"
    for license_id in ("cc-by-nc-nd-4.0", "cc-by-sa-4.0", "cc-zero"):
        result = native({**ZEN, "metadata": {**ZEN["metadata"], "license": {"id": license_id}}})
        assert json.loads(result["artifact"]["content"])["metadata"]["license"] == license_id
    source = {"provider": "zenodo", "id_column": "Deposit", "native_zenodo": True,
              "bindings": {"zenodo.license": "Proposed licence"}}
    conflicting = map_record(["Deposit", "Proposed licence"], ["42", "cc-zero"], ["zenodo"],
                             [source], lookup=lambda p, rid: json.dumps(ZEN).encode())
    assert conflicting["profiles"]["zenodo"]["fields"]["license"]["status"] == "held"
    assert "artifact" not in conflicting["profiles"]["zenodo"]


def test_installed_json_file_policy_drives_validated_mets_package():
    from pathlib import Path
    from flask import Flask
    from services.advisory_inputs import contracts
    from services.mets_service import MetsService

    app = Flask(__name__)
    app.config["ADVISORY_CONTRACTS_FILE"] = Path(__file__).parent / "fixtures/advisory_mapping/figshare_contract.json"
    with app.app_context():
        source = contracts()["figshare-access"]["sources"]
    result = map_record(
        ["Figshare item", "Deposit title", "Primary file URL"],
        ["42", FIG["title"], FIG["files"][0]["download_url"]], ["mods"], source,
        lookup=lambda p, rid: json.dumps(FIG).encode(), generated_at=STAMP,
    )["profiles"]["mods"]
    evidence = result["fields"]["mets_file_href"]["evidence"]
    assert (evidence["file_id"], evidence["role"]) == ("10", "access")
    xml = result["artifact"]["content"]
    assert MetsService().validate_mets_xml(xml)["valid"]
    node = etree.fromstring(xml.encode())
    ns = {"mets": "http://www.loc.gov/METS/", "mods": "http://www.loc.gov/mods/v3",
          "xlink": "http://www.w3.org/1999/xlink"}
    assert node.xpath("string(//mets:file[@ID='FILE_10']/mets:FLocat/@xlink:href)", namespaces=ns) == FIG["files"][0]["download_url"]
    assert node.xpath("string(//mods:recordIdentifier)", namespaces=ns) == "42"
    assert node.xpath("string(//mods:title)", namespaces=ns) == FIG["title"]


def test_provider_reads_are_limited_to_unique_requested_source_roles():
    sources = [
        {"provider": "met", "id_column": "Met ID", "bindings": {"edm.providedCHO_title": "Work"}},
        {"provider": "cma", "id_column": "CMA ID", "bindings": {"edm.providedCHO_title": "Work"}},
        {"provider": "zenodo", "id_column": "Deposit", "native_zenodo": True},
    ]
    calls = []

    def lookup(provider, rid):
        calls.append((provider, rid))
        return json.dumps(ZEN).encode()

    headers, values = ["Met ID", "CMA ID", "Deposit", "Work"], ["42", "42", "42", "Uncertain"]
    map_record(headers, values, ["edm", "crm"], sources, lookup=lookup)
    assert calls == []
    result = map_record(headers, values, ["zenodo"], sources, lookup=lookup)
    assert result["status"] == "local_ready"
    assert calls == [("zenodo", "42")]


def test_sole_public_file_preserves_primary_group_without_inventing_a_use():
    item = FIG["files"][0]
    record = {**FIG, "files": [item]}
    source = {"provider": "figshare", "id_column": "ID",
              "bindings": {"mods.record_identifier": "ID", "mods.title": "Title", "mods.mets_file_href": "File"},
              "file_policy": {"role": "sole-public-file"}}
    result = map_record(["ID", "Title", "File"], ["42", FIG["title"], item["download_url"]], ["mods"], [source],
                        lookup=lambda provider, rid: json.dumps(record).encode(), generated_at=STAMP)
    xml = result["profiles"]["mods"]["artifact"]["content"]
    root = etree.fromstring(xml.encode())
    file = root.find(".//{http://www.loc.gov/METS/}fileGrp[@USE='PRIMARY']/{http://www.loc.gov/METS/}file")
    assert file is not None and file.get("USE") is None

def test_asset_binding_requires_independent_evidence_and_respects_manifest_conflicts():
    payload = json.dumps(ZEN).encode()
    snapshot = sha256(payload).hexdigest()
    binary = sha256(b"catalogued scan").hexdigest()
    source = {"provider": "zenodo", "id_column": "Deposit", "native_zenodo": True}

    def profile(checksum, registered):
        return map_record(["Deposit", "Claimed checksum"], ["42", checksum], ["zenodo"],
                          [{**source, "asset_records": registered}], asset_sha256=checksum,
                          lookup=lambda *_: payload)["profiles"]["zenodo"]

    for checksum, registered, method in ((snapshot, {}, "provider_response"), (binary, {binary: "42"}, "operator_manifest")):
        report = profile(checksum, registered)
        assert report["status"] == "local_ready"
        assert report["fields"]["title"]["evidence"]["asset_link"] == {"method": method, "sha256": checksum}
    for checksum, registered in ((binary, {}), (binary, {binary: "43"}), (snapshot, {snapshot: "43"})):
        report = profile(checksum, registered)
        assert report["status"] == "held" and "artifact" not in report


@pytest.mark.parametrize("bindings", [None, [], {"X" * 64: "42"}, {"a" * 64: True}, {"a" * 64: "id:42"}])
def test_operator_manifest_requires_exact_digests_and_numeric_record_ids(bindings):
    with pytest.raises(ValueError):
        validate_sources([{"provider": "zenodo", "id_column": "Deposit", "asset_records": bindings}])


@pytest.mark.parametrize("restriction", [
    {"is_confidential": True}, {"embargo_options": [{"type":"file"}]},
    {"embargo_type":"file"}, {"embargo_date":"2027-01-01"},
])
@pytest.mark.parametrize("policy", [
    {"role":"sole-public-file"}, {"role":"access", "by_record":{"42":{"10":"access"}}},
])
def test_figshare_mets_holds_conflicting_public_file_restrictions(restriction, policy):
    record = {**FIG, **restriction, "files":[FIG["files"][0]]}
    source = {"provider":"figshare", "id_column":"ID", "file_policy":policy,
              "bindings":{"mods.record_identifier":"ID", "mods.title":"Title", "mods.mets_file_href":"File"}}
    profile = map_record(["ID","Title","File"],["42",FIG["title"],FIG["files"][0]["download_url"]],
                         ["mods"],[source],lookup=lambda *_:json.dumps(record).encode())["profiles"]["mods"]
    assert profile["fields"]["mets_file_href"]["status"] == "held" and "artifact" not in profile
