"""Public, exact-edition discovery without provider credentials or payload transfer."""

from __future__ import annotations

import re

from services.public_oembed_service import PublicRecordError, normalize_public_environment

PAGE_SIZE = 20
MAX_PAGE = 10_000


def discovery_page(page):
    if not isinstance(page, str) or not re.fullmatch(r"[1-9][0-9]{0,4}", page):
        raise PublicRecordError("page must be a positive integer")
    result = int(page)
    if result > MAX_PAGE:
        raise PublicRecordError("page exceeds the maximum supported value")
    return result


def _pagination(rows, page):
    start = (page - 1) * PAGE_SIZE
    end = start + PAGE_SIZE
    return rows[start:end], end < len(rows)


def _asset(asset, access):
    route = access(asset)
    if route is None:
        return None
    return {
        "id": asset["id"],
        "name": asset["name"],
        "media_type": asset["mediaType"],
        "bytes": str(asset["bytes"]),
        "sha256": asset["sha256"],
        "key": asset["key"],
        "member": asset["member"],
        **route,
    }


def representation_query(args):
    page = discovery_page(args.get("page", "1"))
    representation = args.get("representation")
    if representation is not None and not 0 < len(representation) <= 2048:
        raise PublicRecordError("representation identifier is invalid")
    return {"page": page, "representation": representation}


def manifest_page(manifest, access, *, include=lambda asset: True, page=1, representation=None):
    """Describe one page of eligible renditions and, when selected, dependencies."""
    from hdm.collection import discover_indexes
    from hdm.reader import representations

    try:
        views = representations(manifest, representation)
    except ValueError:
        if representation is not None:
            return {"representation": None, "page": page}
        raise

    def summary(view):
        entry = _asset(view["entry"], access)
        if entry is None:
            return None
        return {
            "id": view["id"],
            "name": view["name"],
            "type": view["type"],
            "subject_id": view["subjectId"],
            "subject": view["subject"],
            "primary": view["primary"],
            "entry": entry,
            "declared": {
                key: view.get(key, []) + view["entry"].get(key, [])
                for key in ("conformsTo", "vocabularies", "inLanguage", "properties")
            },
        }

    if representation is not None:
        view = views[0]
        selected = summary(view)
        if selected is None:
            return {"representation": None, "page": page}
        component_ids = {asset["id"] for asset in view["dependencies"]} | {selected["entry"]["id"]}
        declared = [("dependency", asset) for asset in view["dependencies"]]
        declared.extend(("supporting", asset) for asset in view["members"] if asset["id"] not in component_ids)
        eligible = [(role, asset) for role, asset in declared if include(asset)]
        rows, more = _pagination(eligible, page)
        assets = [
            {"role": role, **route}
            for role, asset in rows if (route := _asset(asset, access)) is not None
        ]
        return {
            "representation": {
                **selected, "assets": assets, "has_more": more,
                "dependency_access": "incomplete" if len(eligible) != len(declared) or len(assets) != len(rows) else "available",
            },
            "page": page,
        }

    rows, more = _pagination([view for view in views if include(view["entry"])], page)
    indexes = []
    if page == 1:
        try:
            index_rows = discover_indexes(manifest)
        except ValueError:
            index_rows = []
        for index in index_rows[:PAGE_SIZE]:
            route = access({"id": index["id"], "key": index["key"], "member": None})
            if route:
                indexes.append({"id": index["id"], "key": index["key"], **route})
    return {
        "representations": [item for view in rows if (item := summary(view)) is not None],
        "collection_indexes": indexes, "has_more": more, "page": page,
    }


def discover_public_manifest(environment, record_id, *, page=1, representation=None):
    """Use only the HDM library's anonymous edition endpoint and access resolver."""
    _, sandbox = normalize_public_environment(environment)
    if not isinstance(record_id, str) or not re.fullmatch(r"[1-9][0-9]{0,20}", record_id):
        raise PublicRecordError("A numeric Zenodo version record ID is required")
    try:
        from hdm import zenodo
    except ImportError:
        return {"status": "unavailable"}

    host = "sandbox.zenodo.org" if sandbox else "zenodo.org"
    try:
        snapshot = zenodo.fetch_snapshot(record_id, host=host)
    except (ValueError, KeyError, TypeError, OSError):
        return {"status": "unavailable"}
    if snapshot.get("access") != "public" or not snapshot.get("complete"):
        return {"status": "unavailable"}
    root = snapshot.get("files", {}).get(zenodo.DESCRIPTOR)
    if root is None:
        return {"status": "not_present"}
    if root.get("access") != "public" or root.get("status") != "completed":
        return {"status": "unavailable"}

    try:
        found = zenodo.discover(snapshot)
        manifest = found["manifest"]
        resolved = {}

        def include(asset):
            inventory_row = snapshot["files"].get(asset["key"], {})
            return inventory_row.get("access") == "public" and inventory_row.get("status") in (None, "completed")

        def access(asset):
            if not include(asset):
                return None
            if asset["id"] not in resolved:
                try:
                    location = zenodo.resolve(manifest, asset["id"], snapshot)
                except (ValueError, KeyError, TypeError):
                    resolved[asset["id"]] = None
                else:
                    resolved[asset["id"]] = (
                        {
                            "download": location["download"],
                            "preview": location["preview"],
                            "fallback": location["fallback"],
                            "verification": "unverified",
                        }
                        if location["download"] or location["fallback"] else None
                    )
            return resolved[asset["id"]]

        listing = manifest_page(manifest, access, include=include, page=page, representation=representation)
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        return {"status": "invalid"}
    return {
        "status": "available",
        "profile": "1.0.0",
        "record_id": record_id,
        "descriptor_url": f"https://{host}/records/{record_id}/files/{zenodo.DESCRIPTOR}",
        "descriptor_sha256": found["receipt"]["descriptorSha256"],
        "observed_at": found["receipt"]["observedAt"],
        **listing,
    }
