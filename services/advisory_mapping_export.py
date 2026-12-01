"""Local serializers for the bounded advisory mapping profiles."""
from datetime import datetime
import json

from lxml import etree
from rdflib import Graph, Literal, RDF, URIRef

from services.lod_reliability import assert_public_document
from services.mets_service import MetsService
from services.zenodo_metadata_normalizer import normalize_zenodo_metadata


NS = {
    "rdf": str(RDF), "dc": "http://purl.org/dc/elements/1.1/",
    "edm": "http://www.europeana.eu/schemas/edm/", "ore": "http://www.openarchives.org/ore/terms/",
    "crm": "http://www.cidoc-crm.org/cidoc-crm/", "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "mets": "http://www.loc.gov/METS/", "mods": "http://www.loc.gov/mods/v3",
    "xlink": "http://www.w3.org/1999/xlink",
}


def _q(name):
    prefix, local = name.split(":")
    return f"{{{NS[prefix]}}}{local}"


def _rdf_uri(name):
    prefix, local = name.split(":")
    return URIRef(NS[prefix] + local)


def _rdf_document(nodes):
    prefixes = sorted({term.split(":")[0] for _, kind, terms in nodes for term in [kind, *terms]})
    root = etree.Element(_q("rdf:RDF"), nsmap={prefix: NS[prefix] for prefix in ["rdf", *prefixes]})
    expected = set()
    for subject, kind, terms in nodes:
        node = etree.SubElement(root, _q(kind), {_q("rdf:about"): subject})
        expected.add((URIRef(subject), RDF.type, _rdf_uri(kind)))
        for prop, term in terms.items():
            element = etree.SubElement(node, _q(prop))
            if isinstance(term, URIRef):
                element.set(_q("rdf:resource"), str(term))
            else:
                element.text = str(term)
            expected.add((URIRef(subject), _rdf_uri(prop), term))
    content = etree.tostring(root, encoding="unicode")
    # Retain exactly the evidenced statements and structural nodes after serialization.
    actual = Graph().parse(data=content, format="xml")
    if set(actual) != expected:
        raise ValueError("Serialized RDF differs from the verified profile statements.")
    return {"format": "application/rdf+xml", "content": content}


def _crm(base, values):
    obj = base + ":object"
    production = base + ":production"
    identifier = base + ":accession"
    kind = base + ":type"
    timespan = base + ":timespan"
    actual_event = {"crm:P108_has_produced": URIRef(obj), "crm:P4_has_time-span": URIRef(timespan)}
    nodes = [
        (obj, "crm:E22_Human-Made_Object", {"crm:P48_has_preferred_identifier": URIRef(identifier), "crm:P2_has_type": URIRef(kind)}),
        (identifier, "crm:E42_Identifier", {"crm:P190_has_symbolic_content": Literal(values["preferred_identifier"])}),
        (kind, "crm:E55_Type", {"rdfs:label": Literal(values["object_type"])}),
        (production, "crm:E12_Production", actual_event),
        (timespan, "crm:E52_Time-Span", {"rdfs:label": Literal(values["production_timespan"])}),
    ]
    if "production_place" in values:
        actual_event["crm:P3_has_note"] = Literal(values["production_place"])
    return _rdf_document(nodes)


def _edm(base, values, fields):
    obj = base + ":object"
    image = values["display_image"]
    if fields["webResource_rights"]["evidence"]["display_image"] != image:
        raise ValueError("Display-image rights refer to a different representation.")
    cho = {"dc:title": Literal(values["providedCHO_title"])}
    if "providedCHO_creator" in values:
        cho["dc:creator"] = Literal(values["providedCHO_creator"])
    artifact = _rdf_document([
        (obj, "edm:ProvidedCHO", cho),
        (image, "edm:WebResource", {"edm:rights": URIRef(values["webResource_rights"])}),
        (base + ":aggregation", "ore:Aggregation", {
            "edm:aggregatedCHO": URIRef(obj), "edm:hasView": URIRef(image),
            "edm:isShownAt": URIRef(values["aggregation_isShownAt"]),
        }),
    ])
    artifact["scope"] = "Local physical-object and display-image graph. Europeana delivery is outside this profile."
    return artifact


def _mets(base, values, fields, stamp):
    timestamp = datetime.fromisoformat(stamp)
    if timestamp.tzinfo is None:
        raise ValueError("Package creation time requires a timezone.")
    root = etree.Element(_q("mets:mets"), nsmap={p: NS[p] for p in ("mets", "mods", "xlink")},
                         OBJID=base, LABEL=values["title"])
    sub = etree.SubElement
    sub(root, _q("mets:metsHdr"), CREATEDATE=timestamp.isoformat())
    dmd = sub(root, _q("mets:dmdSec"), ID="DMD1")
    wrap = sub(dmd, _q("mets:mdWrap"), MDTYPE="MODS")
    mods = sub(sub(wrap, _q("mets:xmlData")), _q("mods:mods"), version="3.8")
    sub(sub(mods, _q("mods:titleInfo")), _q("mods:title")).text = values["title"]
    if "extent" in values:
        sub(sub(mods, _q("mods:physicalDescription")), _q("mods:extent")).text = values["extent"]
    if "subject_topic" in values:
        sub(sub(mods, _q("mods:subject")), _q("mods:topic")).text = values["subject_topic"]
    sub(sub(mods, _q("mods:recordInfo")), _q("mods:recordIdentifier")).text = values["record_identifier"]
    file = fields["mets_file_href"]["evidence"]
    file_id = "FILE_" + file["file_id"]
    group = sub(sub(root, _q("mets:fileSec")), _q("mets:fileGrp"), USE="PRIMARY")
    item = sub(group, _q("mets:file"), ID=file_id, MIMETYPE=file["mime_type"], CHECKSUM=file["md5"], CHECKSUMTYPE="MD5")
    if file["role"] in ("access", "preservation"):
        item.set("USE", file["role"].upper())
    sub(item, _q("mets:FLocat"), {_q("xlink:href"): values["mets_file_href"]}, LOCTYPE="URL")
    struct = sub(root, _q("mets:structMap"), TYPE="LOGICAL")
    sub(sub(struct, _q("mets:div"), DMDID="DMD1"), _q("mets:fptr"), FILEID=file_id)
    content = etree.tostring(root, encoding="unicode")
    result = MetsService().validate_mets_xml(content)
    if not result["valid"]:
        raise ValueError("METS/MODS validation failed: " + "; ".join(result["errors"]))
    return {"format": "application/xml", "content": content,
            "scope": "Local METS/MODS package referencing the provider file. Checksum is the provider's recorded MD5."}


def _zenodo(values):
    from routes.metadata_routes import validate_zenodo_metadata
    if values["access_right"] != "open" or values["upload_type"] != "dataset":
        raise ValueError("This local Zenodo profile requires an explicitly open dataset.")
    # JSON serialization is the boundary at which defaults and omitted values must remain absent.
    content = json.dumps({"metadata": values}, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    payload = json.loads(content)
    if normalize_zenodo_metadata(payload["metadata"], apply_defaults=False) != values:
        raise ValueError("Normalization would change an evidenced deposit field.")
    errors = validate_zenodo_metadata(payload)
    if errors:
        raise ValueError("Zenodo metadata validation failed: " + "; ".join(errors))
    return {"format": "application/json", "content": content, "scope": "Local open-dataset metadata."}


def render_artifact(profile, fields, generated_at):
    verified = {k: v for k, v in fields.items() if v["status"] == "verified"}
    subjects = {(f["evidence"]["provider"], f["evidence"]["record_id"]) for f in verified.values()}
    if len(subjects) != 1:
        raise ValueError("Artifact contains multiple source subjects.")
    provider, record_id = subjects.pop()
    base = f"urn:webhdp:advisory:{provider}:{record_id}"
    values = {k: f["value"] for k, f in verified.items()}
    if profile == "crm":
        artifact = _crm(base, values)
    elif profile == "edm":
        artifact = _edm(base, values, verified)
    elif profile == "mods":
        artifact = _mets(base, values, verified, generated_at)
    else:
        artifact = _zenodo(values)
    assert_public_document(artifact["content"])
    return artifact
