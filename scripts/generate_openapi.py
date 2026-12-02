#!/usr/bin/env python3
"""Generate a lightweight OpenAPI contract from the Flask route map."""

from __future__ import annotations

import json
import os
import re
import sys
import tomllib
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = ROOT / "docs" / "api" / "openapi.json"
LINK_OUTPUT_PATH = ROOT / "docs" / "api" / "webhdp-link.openapi.json"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


PUBLIC_PATH_PREFIXES = (
    "/api/v1/docs/",
    "/api/v1/public/",
    "/api/v1/oembed",
    "/api/v1/profiles/",
    "/api/v1/p/records/",
    "/api/v1/model-publication/samples/",
)
PUBLIC_EXACT_PATHS = {
    "/api/v1/health",
    "/api/v1/auth/register",
    "/api/v1/auth/resend-verification",
    "/api/v1/auth/verify-email",
    "/api/v1/auth/verify-email/{token}",
    "/api/v1/auth/login",
    "/api/v1/auth/login/verify-code",
    "/api/v1/auth/login/verify-recovery-code",
    "/api/v1/auth/login/resend-code",
    "/api/v1/docs/index",
    "/api/v1/model-publication/samples",
    "/api/v1/link/discovery",
    "/api/v1/link/openapi.json",
    "/api/v1/link/oauth/request",
    "/api/v1/link/oauth/token",
    "/api/v1/link/oauth/revoke",
}


def _load_project_metadata() -> dict[str, str]:
    pyproject_path = ROOT / "pyproject.toml"
    version_path = ROOT / "version.json"
    name = "webhdp"
    version = "0.0.0"

    if pyproject_path.exists():
        with pyproject_path.open("rb") as handle:
            project = tomllib.load(handle).get("project", {})
            name = str(project.get("name") or name)
            version = str(project.get("version") or version)

    if version_path.exists():
        try:
            payload = json.loads(version_path.read_text(encoding="utf-8"))
            version = str(payload.get("version") or version)
        except json.JSONDecodeError:
            pass

    return {"name": name, "version": version}


def _flask_rule_to_openapi_path(rule: str) -> tuple[str, list[dict[str, Any]]]:
    parameters: list[dict[str, Any]] = []

    def replace(match: re.Match[str]) -> str:
        converter = match.group("converter")
        name = match.group("name")
        schema: dict[str, Any] = {"type": "string"}
        if converter == "int":
            schema = {"type": "integer"}
        elif converter == "float":
            schema = {"type": "number"}
        elif converter == "path":
            schema = {"type": "string", "description": "Path segment"}
        parameters.append(
            {
                "name": name,
                "in": "path",
                "required": True,
                "schema": schema,
            }
        )
        return "{" + name + "}"

    path = re.sub(r"<(?:(?P<converter>[a-zA-Z_][\w]*):)?(?P<name>[a-zA-Z_][\w]*)>", replace, rule)
    return path, parameters


def _tag_for_path(path: str) -> str:
    parts = [part for part in path.split("/") if part]
    if len(parts) >= 3 and parts[0] == "api":
        return parts[2]
    return parts[0] if parts else "root"


def _is_public(path: str) -> bool:
    if path in PUBLIC_EXACT_PATHS:
        return True
    return any(path.startswith(prefix) for prefix in PUBLIC_PATH_PREFIXES)


def _operation_id(endpoint: str, method: str) -> str:
    normalized = re.sub(r"[^0-9a-zA-Z_]+", "_", endpoint).strip("_")
    return f"{method.lower()}_{normalized}"


def _advisory_operation(endpoint: str, operation: dict[str, Any]) -> None:
    responses = operation["responses"]
    if endpoint == "advisory.create":
        responses.pop("200")
        responses["202"] = {"description": "Run queued, or the original run for this request key."}
        operation["requestBody"] = {"required": True, "content": {"application/json": {"schema": {
            "type": "object", "additionalProperties": False, "required": ["request_key", "contract", "profiles"],
            "properties": {
                "request_key": {"type": "string", "pattern": "^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$"},
                "contract": {"type": "string", "description": "Installed contract ID from the session overview."},
                "profiles": {"type": "array", "minItems": 1,
                             "items": {"type": "string", "enum": ["edm", "crm", "mods", "zenodo"]}},
                "model_profile": {"type": "string", "nullable": True, "enum": ["e4b", "26b", None]},
            },
        }}}}
    if endpoint == "advisory.detail":
        operation["parameters"] = [*operation.get("parameters", []),
            {"in": "query", "name": "offset", "schema": {"type": "integer", "minimum": 0, "default": 0}},
            {"in": "query", "name": "limit", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 25}},
        ]
    if endpoint in {"advisory.artifact", "advisory.manifest"}:
        media = (["application/x-ndjson"] if endpoint == "advisory.manifest"
                 else ["application/json", "application/rdf+xml", "application/xml"])
        responses["200"] = {"description": "Session-scoped downloadable file.",
                            "content": {mime: {"schema": {"type": "string", "format": "binary"}} for mime in media}}
    if endpoint in {"advisory.create", "advisory.artifact", "advisory.manifest"}:
        responses["409"] = {"description": "Conflicting run or input revision, or output unavailable in this state."}


def _deposit_operation(path, method, operation):
    def query(name, schema, description, required=False):
        operation.setdefault("parameters", []).append({"in": "query", "name": name, "required": required,
                                                       "schema": schema, "description": description})

    if path.endswith("/deposit-layout"):
        operation["summary"] = "Read the campaign deposit layout" if method == "GET" else "Save the layout for future submissions"
        if method == "PUT":
            group = {"type": "object", "required": ["key", "title", "entity_paths"], "additionalProperties": False,
                     "properties": {"key": {"type": "string"}, "title": {"type": "string"},
                                    "entity_paths": {"type": "array", "uniqueItems": True, "items": {"type": "string"}}}}
            operation["requestBody"] = {"required": True, "content": {"application/json": {"schema": {
                "type": "object", "additionalProperties": False, "required": ["layout"], "properties": {
                    "layout": {"type": "string", "enum": ["per_entity", "grouped"]},
                    "title": {"type": "string", "maxLength": 500},
                    "groups": {"type": "array", "items": group}}}}}}
    elif path.endswith("/entities"):
        query("q", {"type": "string"}, "Search within the deposit by entity ID, title or project-relative path.")
        query("page", {"type": "integer", "minimum": 1}, "Page of entities and their assigned deposit keys.")
    elif path.endswith("/manifest/download-grant"):
        operation["requestBody"] = {"required": True, "content": {"application/json": {"schema": {
            "type": "object", "required": ["asset", "transport"], "properties": {
                "asset": {"type": "string", "maxLength": 2048},
                "transport": {"type": "string", "enum": ["cookie", "form"]}}}}}}
        operation["summary"] = "Authorize a short-lived native download of one staged asset"
    elif path.endswith("/manifest/stream"):
        operation.pop("security", None)
        operation["summary"] = "Stream a checksum-verified staged attachment using a download grant"
        if method == "GET":
            query("asset", {"type": "string"}, "Asset covered by the HttpOnly download cookie.", True)
        else:
            operation["requestBody"] = {"required": True, "content": {"application/x-www-form-urlencoded": {
                "schema": {"type": "object", "required": ["asset", "grant"], "properties": {
                    "asset": {"type": "string"}, "grant": {"type": "string", "writeOnly": True}}}}}}
        operation["description"] = "Requires the edition- and asset-bound download grant from the authenticated session endpoint."
        operation["responses"]["200"] = {"description": "Complete attachment."}
        operation["responses"]["206"] = {"description": "Requested byte range of the verified attachment."}
    elif path.endswith("/manifest/download"):
        operation["operationId"] += "_download"
        query("asset", {"type": "string", "maxLength": 2048}, "Exact asset identifier returned by the verified session manifest.", True)
        operation["responses"]["200"] = {"description": "Verified private staged file or archive container.",
                                         "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}}}
    elif path.endswith("/manifest"):
        query("page", {"type": "integer", "minimum": 1, "maximum": 10000}, "Page of representations or dependencies.")
        query("representation", {"type": "string", "maxLength": 2048}, "Exact representation identifier in this edition.")
    elif path.endswith("/lod"):
        query("entity_key", {"type": "string"}, "Select the metadata report for one grouped entity.")
        if method == "GET":
            query("format", {"type": "string", "enum": ["edm", "iiif", "mets", "cidoc_crm", "jsonld"]},
                  "Download a validated export for the selected entity.")


def _build_spec() -> dict[str, Any]:
    os.environ.setdefault("SKIP_DB_CREATE_ALL", "1")
    os.environ.setdefault("WEBHDP_INLINE_TASKS", "true")
    os.environ.setdefault("FLASK_ENV", "development")

    from app import app

    metadata = _load_project_metadata()
    paths: dict[str, dict[str, Any]] = {}

    for rule in sorted(app.url_map.iter_rules(), key=lambda item: item.rule):
        if not rule.rule.startswith("/api/"):
            continue
        methods = sorted(method for method in rule.methods if method not in {"HEAD", "OPTIONS"})
        if not methods:
            continue

        path, parameters = _flask_rule_to_openapi_path(rule.rule)
        path_item = paths.setdefault(path, {})

        for method in methods:
            operation: dict[str, Any] = {
                "operationId": _operation_id(rule.endpoint, method),
                "tags": [_tag_for_path(path)],
                "summary": rule.endpoint.replace(".", " "),
                "responses": {
                    "200": {
                        "description": "Successful response. WebHDP API responses generally use {success, data, message, metadata}.",
                    },
                    "400": {"description": "Validation error"},
                    "401": {"description": "Authentication required or token invalid"},
                    "403": {"description": "Authenticated user is not authorized for this resource"},
                    "404": {"description": "Resource not found"},
                    "500": {"description": "Unexpected server error"},
                },
            }
            if parameters:
                operation["parameters"] = list(parameters)
            if not _is_public(path):
                operation["security"] = [{"bearerAuth": []}]
            if rule.endpoint.startswith("advisory."):
                _advisory_operation(rule.endpoint, operation)
            if (path.startswith("/api/v1/sessions/") or path.startswith("/api/v1/public/records/")) and (
                    "/records/" in path or path.endswith("/deposit-layout")):
                _deposit_operation(path, method, operation)
            if path.startswith("/api/v1/link/"):
                operation["description"] = "WebHDP-Link uses raw JSON successes and RFC 9457 Problem Details. See the complete OpenAPI 3.1 contract at /api/v1/link/openapi.json."
                operation["responses"]["200"]["description"] = "See the dedicated WebHDP-Link contract for precise success status, response schema, and headers."
                internal = path.startswith(("/api/v1/link/admin/", "/api/v1/link/grants", "/api/v1/link/jobs")) or path == "/api/v1/link/oauth/authorize"
                if not internal and not _is_public(path):
                    operation["security"] = [{"linkBearer": []}]
            path_item[method.lower()] = operation

    return {
        "openapi": "3.0.3",
        "info": {
            "title": "WebHDP API",
            "version": metadata["version"],
            "description": (
                "Generated from the Flask route map. This contract is an onboarding aid and route inventory; "
                "endpoint-specific request and response examples remain documented in docs/api/webhdp_api_reference.md "
                "and docs/api/webhdp_api_examples.md."
            ),
        },
        "servers": [
            {"url": "http://localhost:5000", "description": "Local Flask development server"},
            {"url": "http://localhost:8080", "description": "Docker/Vite proxied development server"},
        ],
        "components": {
            "securitySchemes": {
                "linkBearer": {"type": "http", "scheme": "bearer", "bearerFormat": "opaque WebHDP-Link token"},
                "bearerAuth": {
                    "type": "http",
                    "scheme": "bearer",
                    "bearerFormat": "JWT",
                }
            }
        },
        "paths": paths,
        "x-generated-by": "scripts/generate_openapi.py",
    }


def contracts() -> dict[Path, dict[str, Any]]:
    from services.webhdp_link_openapi import document

    return {
        OUTPUT_PATH: _build_spec(),
        LINK_OUTPUT_PATH: document("https://webhdp.example"),
    }


def main() -> int:
    for path, spec in contracts().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(spec, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Wrote {path.relative_to(ROOT)} with {len(spec['paths'])} paths.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
