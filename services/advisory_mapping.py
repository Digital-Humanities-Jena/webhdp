"""Build verified local metadata from a project-selected, registered source contract."""
from datetime import date, datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import re
from urllib.parse import quote, urlsplit

from services.advisory_mapping_providers import (
    DEPOSITS, ENDPOINT, MUSEUMS, ProviderLookupError, decode_record, endpoint, fetch_public_record, fetch_zenodo_files,
)
from services.lod_reliability import public_url


# Keys are application profile targets. An omitted provider has no trusted path.
FIELDS = {
    "edm": {
        "providedCHO_title": dict.fromkeys(MUSEUMS, "title"),
        "providedCHO_creator": {"cma": "creators"},
        "aggregation_isShownAt": {"cma": "url", "met": "objectURL"},
        "display_image": {"cma": "images.web.url", "met": "primaryImageSmall"},
        "webResource_rights": {"cma": "share_license_status", "met": "isPublicDomain"},
    },
    "crm": {
        "preferred_identifier": {"cma": "accession_number", "aic": "main_reference_number",
                                 "met": "accessionNumber", "mia": "accession_number", "cooperhewitt": "accession_number"},
        "object_type": {"cma": "type", "met": "objectName", "aic": "artwork_type_title", "mia": "classification", "cooperhewitt": "type"},
        "production_timespan": {"cma": "creation_date", "met": "objectDate", "aic": "date_display", "mia": "dated", "cooperhewitt": "date"},
        "production_place": {"met": "city"},
    },
    "mods": {
        "record_identifier": {p: ("objectID" if p == "met" else "id") for p in ENDPOINT},
        "title": {p: ("metadata.title" if p == "zenodo" else "title") for p in ENDPOINT},
        "extent": {"cma": "measurements", "met": "dimensions", "aic": "dimensions", "mia": "dimension"},
        "subject_topic": {"figshare": "tags"},
        "mets_file_href": {"figshare": "files", "zenodo": "files"},
    },
    "zenodo": {
        "title": {"zenodo": "metadata.title", "figshare": "title"},
        "publication_date": {"zenodo": "metadata.publication_date", "figshare": "published_date"},
        "creators": {"zenodo": "metadata.creators", "figshare": "authors"},
        "license": {"zenodo": "metadata.license.id", "figshare": "license"},
        "description": {"zenodo": "metadata.description", "figshare": "description"},
        "upload_type": {"zenodo": "metadata.resource_type.type", "figshare": "defined_type_name"},
        "access_right": {"zenodo": "metadata.access_right", "figshare": "is_public"},
    },
}
REQUIRED = {
    "edm": {"providedCHO_title", "aggregation_isShownAt", "display_image", "webResource_rights"},
    "crm": {"preferred_identifier", "object_type", "production_timespan"},
    "mods": {"record_identifier", "title", "mets_file_href"},
    "zenodo": set(FIELDS["zenodo"]),
}
PROFILE_VERSION = {
    "edm": "webhdp-physical-display-2", "crm": "webhdp-physical-production-3",
    "mods": "webhdp-primary-fileset-2", "zenodo": "webhdp-open-dataset-2",
}


def _header(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 512


def _validate_file_policy(policy):
    if not isinstance(policy, dict) or set(policy) - {"role", "by_record"}:
        raise ValueError("Invalid METS file policy.")
    role = policy.get("role")
    designations = policy.get("by_record", {})
    if role not in ("access", "preservation", "sole-public-file") or not isinstance(designations, dict):
        raise ValueError("Expected an access, preservation or sole-public-file policy.")
    if role == "sole-public-file" and designations:
        raise ValueError("A sole-file policy cannot have explicit file designations.")
    for record_id, files in designations.items():
        endpoint("figshare", record_id)
        if not isinstance(files, dict) or not files:
            raise ValueError("A record designation needs its provider file identifiers.")
        for file_id, use in files.items():
            endpoint("figshare", file_id)
            if use not in ("access", "preservation"):
                raise ValueError("Unknown declared file role.")


def validate_sources(sources):
    """Validate operator-maintained contracts before resolving any URLs."""
    if not isinstance(sources, list) or len(sources) > 16:
        raise ValueError("Expected up to sixteen registered source bindings.")
    for source in sources:
        if not isinstance(source, dict) or set(source) - {"provider", "subject", "id_column", "bindings", "native_zenodo", "project_figshare_dataset", "file_policy", "asset_records"}:
            raise ValueError("Unsupported source contract option.")
        provider = source.get("provider")
        if not isinstance(provider, str) or provider not in ENDPOINT or not _header(source.get("id_column")):
            raise ValueError("Each source needs a supported provider and an exact ID column.")
        subject = "physical-object" if provider in MUSEUMS else "deposit"
        if source.get("subject", subject) != subject:
            raise ValueError(f"{provider} contract expects the {subject} subject.")
        bindings = source.get("bindings", {})
        allowed = {f"{profile}.{key}" for profile, fields in FIELDS.items()
                   for key, paths in fields.items() if provider in paths}
        if not isinstance(bindings, dict) or any(k not in allowed or not _header(v) for k, v in bindings.items()):
            raise ValueError("Unsupported provider field binding or invalid column name.")
        if "native_zenodo" in source and (type(source["native_zenodo"]) is not bool or provider != "zenodo"):
            raise ValueError("Native Zenodo projection requires the Zenodo provider.")
        if "project_figshare_dataset" in source and (type(source["project_figshare_dataset"]) is not bool or provider != "figshare"):
            raise ValueError("Figshare dataset projection requires the Figshare provider.")
        if "asset_records" in source:
            records = source["asset_records"]
            if not isinstance(records, dict):
                raise ValueError("Expected an operator asset digest to catalogue ID mapping.")
            for checksum, record_id in records.items():
                if not isinstance(checksum, str) or not re.fullmatch(r"[a-f0-9]{64}", checksum) or not isinstance(record_id, str):
                    raise ValueError("Each asset binding requires a lowercase SHA-256 digest and a catalogue ID string.")
                endpoint(provider, record_id)
        if "file_policy" in source:
            if provider not in DEPOSITS:
                raise ValueError("File policy requires a supported public file repository.")
            if provider == "zenodo" and source["file_policy"] != {"role": "sole-public-file"}:
                raise ValueError("Zenodo requires the sole-public-file policy.")
            _validate_file_policy(source["file_policy"])
    return sources


def _cell(headers, values, name):
    positions = [pos for pos, header in enumerate(headers) if header == name]
    if len(positions) != 1:
        raise ValueError("Bound MSF column is missing or ambiguous.")
    return positions[0], values[positions[0]]


def _text(value):
    if type(value) is int:
        return str(value)
    return value if isinstance(value, str) and value.strip() else None


def _path(data, path):
    for part in path.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def _safe_https(value, hosts=None):
    if not isinstance(value, str) or not public_url(value):
        return False
    parsed = urlsplit(value)
    return (parsed.scheme == "https" and not parsed.query and not parsed.fragment
            and not any(ch.isspace() for ch in value) and (hosts is None or parsed.hostname in hosts))


def _file_locator(record, policy):
    files = record.data.get("files")
    if (not policy or not isinstance(files, list) or not files or record.data.get("is_embargoed") is not False
            or record.data.get("download_disabled") is not False or record.data.get("is_metadata_record") is not False
            or record.data.get("is_confidential", False) is not False or record.data.get("embargo_options", []) != []
            or record.data.get("embargo_type") or record.data.get("embargo_date")):
        raise ValueError("No accessible file package with an active role policy.")
    if not all(isinstance(item, dict) for item in files):
        raise ValueError("Invalid provider file manifest.")
    ids = [str(item.get("id")) for item in files]
    if len(ids) != len(set(ids)) or not all(re.fullmatch(r"[1-9][0-9]{0,19}", i) for i in ids):
        raise ValueError("Missing or repeated provider file identity.")
    role = policy["role"]
    if role == "sole-public-file":
        candidates = files
    else:
        roles = policy.get("by_record", {}).get(record.record_id, {})
        if roles.keys() - set(ids):
            raise ValueError("Designated file is absent from the provider manifest.")
        candidates = [item for item in files if roles.get(str(item["id"])) == role]
    if len(candidates) != 1 or candidates[0].get("is_link_only") is not False:
        raise ValueError("Active file policy has no unique deposited file.")
    item = candidates[0]
    fid = str(item["id"])
    url = item.get("download_url")
    if not _safe_https(url, {"ndownloader.figshare.com"}) or urlsplit(url).path != f"/files/{fid}":
        raise ValueError("File URL does not identify the selected Figshare file.")
    mime = item.get("mimetype")
    checksum = item.get("computed_md5")
    if not isinstance(mime, str) or not re.fullmatch(r"[\w.+-]+/[\w.+-]+", mime):
        raise ValueError("Provider file MIME type is missing.")
    if not isinstance(checksum, str) or not re.fullmatch(r"[a-fA-F0-9]{32}", checksum):
        raise ValueError("Provider file checksum is missing.")
    return url, {"file_id": fid, "role": role, "mime_type": mime, "md5": checksum.lower()}


def _zenodo_file(record, policy):
    from uuid import UUID

    metadata = record.data.get("metadata") or {}
    files = record.data.get("files")
    if (policy != {"role": "sole-public-file"} or not isinstance(metadata, dict) or metadata.get("access_right") != "open"
            or any(metadata.get(k) for k in ("access_conditions", "embargo_date", "rights")) or record.data.get("access")
            or not isinstance(files, list) or len(files) != 1 or not isinstance(files[0], dict)):
        raise ValueError("Expected one explicitly open Zenodo file.")
    item = files[0]
    key, fid = item.get("key"), item.get("id")
    if not isinstance(fid, str) or str(UUID(fid)) != fid or not isinstance(key, str) or not key or "/" in key or key in (".", ".."):
        raise ValueError("Unsupported Zenodo file identifier or key.")
    locator = record.url + "/files/" + quote(key, safe="") + "/content"
    file_links = item.get("links")
    if not isinstance(file_links, dict) or file_links.get("self") != locator:
        raise ValueError("Zenodo file URL differs from its record and key.")
    body = fetch_zenodo_files(record.record_id)
    try:
        manifest = json.loads(body)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise ValueError("Invalid public Zenodo file list.") from exc
    entries = manifest.get("entries") if isinstance(manifest, dict) and manifest.get("enabled") is True else None
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        raise ValueError("Zenodo file list has no unique public file.")
    entry = entries[0]
    checksum = item.get("checksum")
    links = entry.get("links")
    if (entry.get("key") != key or entry.get("file_id") != fid or entry.get("status") != "completed"
            or entry.get("access") != {"hidden": False} or not isinstance(links, dict) or links.get("content") != locator
            or not isinstance(checksum, str) or not re.fullmatch(r"md5:[a-f0-9]{32}", checksum)
            or entry.get("checksum") != checksum or not isinstance(entry.get("mimetype"), str)
            or not re.fullmatch(r"[\w.+-]+/[\w.+-]+", entry["mimetype"])):
        raise ValueError("Zenodo record and public file metadata do not establish the same completed file.")
    return locator, {"file_id": fid, "role": "sole-public-file", "mime_type": entry["mimetype"],
                     "md5": checksum[4:], "file_manifest_url": record.url + "/files",
                     "file_manifest_sha256": sha256(body).hexdigest()}


def _figshare_deposit_value(data, key):
    if key == "access_right":
        if (data.get("is_public") is not True or any(data.get(k) is not False for k in
                ("is_embargoed", "download_disabled", "is_metadata_record", "is_confidential"))
                or data.get("embargo_options") != [] or data.get("embargo_type") or data.get("embargo_date")
                or not isinstance(data.get("files"), list) or not data["files"]
                or any(not isinstance(f, dict) or f.get("is_link_only") is not False for f in data["files"])):
            raise ValueError("Figshare does not establish an openly downloadable deposit.")
        return "open"
    if key == "license":
        licence = data.get("license")
        if isinstance(licence, dict):
            for code in ("by", "by-sa", "by-nd", "by-nc", "by-nc-nd", "by-nc-sa"):
                if (licence.get("url") == f"https://creativecommons.org/licenses/{code}/4.0/"
                        and licence.get("name") == f"CC {code.upper()} 4.0"):
                    return "cc-" + code + "-4.0"
            if (licence.get("url") == "https://creativecommons.org/publicdomain/zero/1.0/"
                    and licence.get("name") in ("CC0", "CC0 1.0")):
                return "cc0-1.0"
        raise ValueError("Unrecognised or inconsistent Figshare licence designation.")
    authors = data.get("authors")
    if not isinstance(authors, list) or not authors:
        raise ValueError("Figshare author credits are missing.")
    creators = []
    for author in authors:
        if not isinstance(author, dict) or not isinstance(author.get("full_name"), str) or not author["full_name"].strip():
            raise ValueError("Incomplete Figshare author credit.")
        creator = {"name": author["full_name"]}
        if author.get("orcid_id"):
            if not isinstance(author["orcid_id"], str):
                raise ValueError("Invalid Figshare author identifier.")
            creator["orcid"] = author["orcid_id"]
        creators.append(creator)
    return creators


def _claim_value(record, key, path, source):
    value = _path(record.data, path)
    details = {}
    if key == "mets_file_href":
        if record.provider == "zenodo":
            return _zenodo_file(record, source.get("file_policy"))
        return _file_locator(record, source.get("file_policy"))
    if key == "title" and record.provider == "figshare":
        from services.advisory_titles import figshare_title
        title = figshare_title(value)
        return title, ({"projection": "figshare_plain_title_v1"} if title != value else {})
    if key == "providedCHO_creator":
        if not isinstance(value, list) or len(value) != 1 or not isinstance(value[0], dict):
            raise ValueError("A unique credited maker is missing.")
        artist = value[0]
        if artist.get("role") != "artist" or artist.get("qualifier") or artist.get("extent"):
            raise ValueError("The provider has no single unqualified artist credit.")
        value = artist.get("description")
    elif key == "webResource_rights":
        if record.provider == "met":
            image = record.data.get("primaryImageSmall")
            if (value is not True or record.data.get("rightsAndReproduction") != ""
                    or not _safe_https(image, {"images.metmuseum.org"})):
                raise ValueError("The Met record does not establish open access for this display image.")
            details["policy"] = "https://www.metmuseum.org/hubs/open-access"
        else:
            image = _path(record.data, "images.web.url")
            if value != "CC0" or not _safe_https(image, {"openaccess-cdn.clevelandart.org"}):
                raise ValueError("The source does not establish CC0 for a Cleveland display image.")
        value = "https://creativecommons.org/publicdomain/zero/1.0/"
        details["display_image"] = image
    elif key in ("aggregation_isShownAt", "display_image"):
        hosts = {"cma": {"clevelandart.org", "www.clevelandart.org", "openaccess-cdn.clevelandart.org"},
                 "met": {"www.metmuseum.org", "images.metmuseum.org"}}
        if not _safe_https(value, hosts[record.provider]):
            raise ValueError("A stable public provider URL is missing.")
    elif key == "production_place":
        if record.data.get("geographyType") != "Made in":
            raise ValueError("Catalogue place has no explicit place-of-making role.")
        details["role_path"] = "geographyType"
        details["role_value"] = "Made in"
        details["rdf_property"] = "crm:P3_has_note"
    elif record.provider == "figshare" and key in ("access_right", "license", "creators"):
        return _figshare_deposit_value(record.data, key), {}
    elif key == "access_right":
        metadata = record.data.get("metadata")
        if not isinstance(metadata, dict):
            raise ValueError("The record has no native deposit metadata.")
        if any(metadata.get(k) for k in ("access_conditions", "embargo_date", "rights")) or record.data.get("access"):
            raise ValueError("The record has additional access or rights conditions outside the local open-dataset profile.")
    elif key == "publication_date":
        if record.provider == "figshare" and isinstance(value, str):
            # Reject an invalid timestamp rather than accepting its date prefix.
            value = datetime.fromisoformat(value.replace("Z", "+00:00")).date().isoformat()
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError("Expected an explicit ISO publication date.")
        date.fromisoformat(value)
    elif key == "creators":
        if not isinstance(value, list) or not value:
            raise ValueError("The credited creator list is absent.")
        creators = []
        for creator in value:
            if not isinstance(creator, dict) or not isinstance(creator.get("name"), str) or not creator["name"].strip():
                raise ValueError("Invalid credited creator.")
            projected = {k: v for k, v in creator.items() if k in {"name", "affiliation", "orcid"} and v}
            if not all(isinstance(v, str) for v in projected.values()):
                raise ValueError("Invalid creator attribute.")
            creators.append(projected)
        return creators, {}
    elif key == "subject_topic":
        if not isinstance(value, list) or len(value) != 1:
            raise ValueError("No unique scalar indexing term.")
        value = value[0]
    numeric_id = key in {"record_identifier", "preferred_identifier"} and type(value) is int
    parsed = _text(value) if isinstance(value, str) or numeric_id else None
    if parsed is None:
        raise ValueError("The provider field is missing or has an unsupported value.")
    return parsed, details


def _field(key, profile, source_states, headers, values, resolve, asset_sha256):
    paths = FIELDS[profile][key]
    subject_providers = DEPOSITS if profile == "zenodo" else MUSEUMS if profile in ("edm", "crm") else ENDPOINT
    eligible = [state for state in source_states if state[0]["provider"] in subject_providers]
    if len(eligible) != 1:
        return {"status": "held", "reason": "No unique provider record for the subject of this profile."}
    source, rid, error = eligible[0]
    path = paths.get(source["provider"])
    column = source.get("bindings", {}).get(f"{profile}.{key}")
    if not path or (column is None and not (profile == "zenodo" and (source.get("native_zenodo") or source.get("project_figshare_dataset")))):
        return {"status": "omitted", "reason": "No registered source binding for this target."}
    if error:
        return {"status": "held", "reason": error}
    record, lookup_error = resolve(source["provider"], rid)
    if lookup_error:
        return {"status": "held", "reason": lookup_error}
    try:
        asset_link = None
        if asset_sha256 is not None:
            registered = source.get("asset_records", {}).get(asset_sha256)
            if registered is not None:
                if registered != record.record_id:
                    raise ValueError("The registered asset digest identifies a different catalogue record.")
                method = "operator_manifest"
            elif asset_sha256 == record.sha256:
                method = "provider_response"
            else:
                raise ValueError("No independent evidence links this asset to the selected catalogue record.")
            asset_link = {"method": method, "sha256": asset_sha256}
        value, details = _claim_value(record, key, path, source)
        raw_value = json.dumps(_path(record.data, path), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        upstream_path = "data." + path if record.provider in {"cma", "aic"} else path
        evidence = {
            "provider": record.provider, "record_id": record.record_id, "endpoint": record.url,
            "subject": "physical-object" if record.provider in MUSEUMS else "deposit",
            "response_sha256": record.sha256, "path": upstream_path,
            "source_value_sha256": sha256(raw_value.encode()).hexdigest(),
            "id_column": source["id_column"], "id_column_index": headers.index(source["id_column"]), **details,
        }
        if asset_link is not None:
            evidence["asset_link"] = asset_link
        if column is not None:
            pos, cell = _cell(headers, values, column)
            expected = _text(cell)
            if key == "webResource_rights" and expected == "CC0":
                expected = "https://creativecommons.org/publicdomain/zero/1.0/"
            if key == "creators" and isinstance(cell, str):
                try:
                    expected = json.loads(cell)
                except ValueError:
                    expected = None
            if details.get("projection") == "figshare_plain_title_v1" and cell == _path(record.data, path):
                expected = value
            if expected != value:
                raise ValueError("The bound MSF value differs from its provider field.")
            evidence.update(column=column, column_index=pos)
        return {"status": "verified", "value": value, "evidence": evidence}
    except ValueError as exc:
        return {"status": "held", "reason": str(exc)}


def map_record(headers, values, profiles, sources, *, lookup=None, generated_at=None, asset_sha256=None):
    """Resolve one row against a caller-supplied source contract."""
    return map_registered_record(headers, values, profiles, validate_sources(sources),
                                 lookup=lookup or fetch_public_record, generated_at=generated_at, asset_sha256=asset_sha256)


def map_registered_record(headers, values, profiles, sources, *, lookup, generated_at=None, asset_sha256=None):
    """Map one row using the sources already checked when the registry was loaded."""
    from services.advisory_mapping_export import render_artifact
    if (not isinstance(profiles, (list, tuple)) or not profiles or not all(isinstance(p, str) for p in profiles)
            or len(set(profiles)) != len(profiles) or not set(profiles) <= FIELDS.keys()):
        raise ValueError("Expected distinct supported target profiles.")
    if len(headers) != len(values):
        raise ValueError("MSF headers and cells must have the same length.")
    stamp = generated_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    states = []
    for source in sources:
        rid = None
        error = None
        try:
            _, raw_id = _cell(headers, values, source["id_column"])
            # A present, empty ID cell explicitly leaves this provider out of the row.
            if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
                continue
            rid = _text(raw_id)
            endpoint(source["provider"], rid)
        except ValueError as exc:
            error = str(exc)
        states.append((source, rid, error))

    @lru_cache(maxsize=16)
    def resolve(provider, rid):
        # Only fetch a provider once a requested field has a unique, registered source role.
        try:
            return decode_record(provider, rid, lookup(provider, rid)), None
        except ValueError as exc:
            return None, str(exc)

    reports = {}
    for profile in profiles:
        fields = {key: _field(key, profile, states, headers, values, resolve, asset_sha256) for key in FIELDS[profile]}
        missing = [key for key in fields if key in REQUIRED[profile] and fields[key]["status"] != "verified"]
        issues = [f"Required field {key}: {fields[key]['reason']}" for key in missing]
        report = {"profile_version": PROFILE_VERSION[profile], "fields": fields, "issues": issues}
        if not issues:
            try:
                artifact = render_artifact(profile, fields, stamp)
                report["artifact"] = {**artifact, "sha256": sha256(artifact["content"].encode()).hexdigest(),
                                      "profile_version": PROFILE_VERSION[profile]}
            except ValueError as exc:
                issues.append(str(exc))
        if "artifact" in report:
            report["status"] = "local_ready"
        else:
            report["status"] = "partial" if any(f["status"] == "verified" for f in fields.values()) else "held"
        reports[profile] = report
    statuses = {report["status"] for report in reports.values()}
    overall = next(iter(statuses)) if len(statuses) == 1 else "partial"
    return {"status": overall, "profiles": reports}


def verified_claims(report):
    """Artifact-relevant values, identities and roles, independent of catalogue JSON formatting."""
    result = {}
    for key, field in report["fields"].items():
        if field["status"] == "verified":
            evidence = {k: v for k, v in field["evidence"].items() if k not in ("response_sha256", "source_value_sha256", "file_manifest_sha256")}
            result[key] = (field["value"], evidence)
    return result
