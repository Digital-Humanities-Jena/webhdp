#!/usr/bin/env python3
"""Reject mutable production image tags before deployment."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

from dotenv import dotenv_values


IMAGE_ENV_NAMES = (
    "WEBHDP_BACKEND_IMAGE",
    "WEBHDP_FRONTEND_IMAGE",
    "WEBHDP_FAST_RENDERER_IMAGE",
    "WEBHDP_ANY_TO_USDZ_IMAGE",
)
DEFAULT_IMAGE_NAMES = {
    "WEBHDP_BACKEND_IMAGE": "webhdp-backend",
    "WEBHDP_FRONTEND_IMAGE": "webhdp-frontend",
    "WEBHDP_FAST_RENDERER_IMAGE": "webhdp-fast-renderer",
    "WEBHDP_ANY_TO_USDZ_IMAGE": "webhdp-any-to-usdz",
}
MUTABLE_TAGS = {"", "latest", "local", "dev", "development", "main", "master"}
ROOT = Path(__file__).resolve().parents[1]


def _tag_for(image: str) -> str:
    if "@" in image:
        return "digest" if re.fullmatch(r"[^@\s]+@sha256:[a-f0-9]{64}", image) else ""
    if ":" not in image.rsplit("/", 1)[-1]:
        return ""
    return image.rsplit(":", 1)[1].strip().lower()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, help="Read image references from this dotenv file.")
    parser.add_argument("--allow-mutable", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    env_file = args.env_file or ROOT / ".env"
    if args.env_file and not env_file.is_file():
        print("The requested image configuration file does not exist.", file=sys.stderr)
        return 1
    defaults = dotenv_values(ROOT / ".env.example")
    configured = dotenv_values(env_file) if env_file.is_file() else defaults
    values = {**configured, **os.environ}
    allow_mutable = args.allow_mutable or (values.get("ALLOW_MUTABLE_IMAGE_TAGS") or "").lower() in {"1", "true", "yes", "on"}
    errors = []
    default_tag = (values.get("WEBHDP_IMAGE_TAG") or defaults.get("WEBHDP_IMAGE_TAG") or "").strip()
    for name in IMAGE_ENV_NAMES:
        image = (values.get(name) or "").strip()
        if not image and default_tag:
            image = f"{DEFAULT_IMAGE_NAMES[name]}:{default_tag}"
        tag = _tag_for(image)
        if not image:
            errors.append(f"{name} is not set")
            continue
        if not allow_mutable and tag in MUTABLE_TAGS:
            errors.append(f"{name} requires a version tag or SHA-256 digest")
    if errors:
        print("Production images must use immutable version/SHA tags:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print("Release image tags look immutable.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
