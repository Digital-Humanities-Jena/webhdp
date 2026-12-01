"""Read-only, identity-checked public record connectors for session-local mapping."""
from dataclasses import dataclass
from hashlib import sha256
import json
import re
from typing import Any

import requests

# Construct the whole endpoint from a known provider and its numeric identifier.
ENDPOINT = {
    "aic": "https://api.artic.edu/api/v1/artworks/{}",
    "cma": "https://openaccess-api.clevelandart.org/api/artworks/{}",
    "met": "https://collectionapi.metmuseum.org/public/collection/v1/objects/{}",
    "mia": "https://search.artsmia.org/id/{}",
    "cooperhewitt": "https://raw.githubusercontent.com/cooperhewitt/collection/master/objects/{}/{}.json",
    "figshare": "https://api.figshare.com/v2/articles/{}",
    "zenodo": "https://zenodo.org/api/records/{}",
}
MUSEUMS = {"aic", "cma", "met", "mia", "cooperhewitt"}
DEPOSITS = {"figshare", "zenodo"}
RECORD_LIMIT = 2 * 1024 * 1024


class ProviderLookupError(ValueError):
    """The configured source could not establish the identity of this record."""


def endpoint(provider, record_id):
    if provider not in ENDPOINT or not re.fullmatch(r"[1-9][0-9]{0,19}", str(record_id)):
        raise ProviderLookupError("Expected a positive numeric identifier for a supported provider.")
    if provider == "cooperhewitt":
        segments = re.findall(r".{1,3}", str(record_id))
        return ENDPOINT[provider].format("/".join(segments), record_id)
    return ENDPOINT[provider].format(record_id)


def fetch_public_record(provider, record_id):
    return _public_json(endpoint(provider, record_id))


def fetch_zenodo_files(record_id):
    return _public_json(endpoint("zenodo", record_id) + "/files")


def _public_json(url):
    try:
        # A public catalogue lookup must never pick up the host's .netrc credentials.
        with requests.Session() as session:
            session.trust_env = False
            with session.get(url, headers={"Accept": "application/json", "User-Agent": "WebHDP/Advisory (+https://github.com/Digital-Humanities-Jena/webhdp)"}, timeout=(4, 8),
                             allow_redirects=False, stream=True) as response:
                if response.status_code != 200:
                    raise ProviderLookupError(f"Provider returned HTTP {response.status_code}.")
                body = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    if len(body) + len(chunk) > RECORD_LIMIT:
                        raise ProviderLookupError("Public record exceeds the configured response limit.")
                    body.extend(chunk)
                return bytes(body)
    except requests.RequestException as exc:
        raise ProviderLookupError("Public record could not be retrieved.") from exc


@dataclass(frozen=True)
class ProviderRecord:
    provider: str
    record_id: str
    url: str
    sha256: str
    data: dict[str, Any]


def decode_record(provider, record_id, body):
    """Require the returned record identity even for reads served by a batch cache."""
    url = endpoint(provider, record_id)
    if not isinstance(body, bytes) or len(body) > RECORD_LIMIT:
        raise ProviderLookupError("Expected a bounded public JSON record.")
    try:
        document = json.loads(body)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise ProviderLookupError("Provider returned invalid JSON.") from exc
    if not isinstance(document, dict):
        raise ProviderLookupError("Provider returned an unexpected record envelope.")
    wrapped = provider in {"aic", "cma"}
    record = document.get("data") if wrapped else document
    id_key = "objectID" if provider == "met" else "id"
    if not isinstance(record, dict) or str(record.get(id_key)) != str(record_id):
        raise ProviderLookupError("Returned provider identity differs from the requested record.")
    if provider == "zenodo" and record.get("submitted") is not True:
        raise ProviderLookupError("Expected a published Zenodo record.")
    if provider == "figshare" and record.get("is_public") is not True:
        raise ProviderLookupError("Expected a public Figshare item.")
    return ProviderRecord(provider, str(record_id), url, sha256(body).hexdigest(), record)
