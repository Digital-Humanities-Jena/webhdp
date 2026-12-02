#!/usr/bin/env python3
"""Create private local settings for a fresh Compose installation."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8080, help="Local frontend port (default 8080)")
    parser.add_argument("--offline", action="store_true", help="Use the packaged amd64 images and internal application network")
    parser.add_argument("--image-tag", help="Use the exact tag printed in the offline release inventory")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Choose a port between 1 and 65535.")
    if args.image_tag and not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}", args.image_tag):
        parser.error("Use a Docker image tag from the release inventory.")
    if args.offline and not args.image_tag:
        parser.error("--offline requires the release kit's --image-tag.")
    files = ["docker-compose.prod.yml", "docker-compose.local.yml"]
    if args.offline:
        files.append("docker-compose.offline.yml")
    root = Path(__file__).resolve().parents[1]
    version = json.loads((root / "version.json").read_text())["version"]
    url = f"http://127.0.0.1:{args.port}"
    settings = {
        "SECRET_KEY": secrets.token_hex(32),
        "CREDENTIAL_ENCRYPTION_KEY": secrets.token_urlsafe(32),
        "SETUP_BOOTSTRAP_TOKEN": secrets.token_urlsafe(32),
        "FLASK_ENV": "production",
        "COMPOSE_FILE": os.pathsep.join(files), "WEBHDP_IMAGE_TAG": args.image_tag or f"local-{version}",
        "FRONTEND_URL": url, "PUBLIC_BASE_URL": url, "CORS_ORIGINS": url,
        "WEBHDP_HTTP_BIND": "127.0.0.1", "WEBHDP_HTTP_PORT": str(args.port),
        "STORAGE_MODE": "server_only", "ENABLE_LOCAL_EDM_VALIDATION": "false",
        "LOCAL_EDM_VALIDATOR_REQUIRED": "false", "ZENODO_PUBLISH_ENABLED": "false",
        "WEBHDP_ADVISORY_ENABLED": "false", "WEBHDP_ADVISORY_MODEL_PROFILES": "",
    }
    try:
        # Exclusive creation preserves keys, settings and permissions on a repeated run.
        with os.fdopen(os.open(root / ".env", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.writelines(f"{key}={value}\n" for key, value in settings.items())
    except FileExistsError:
        parser.exit(1, "An existing .env was preserved. Use its setup settings.\n")
    print(f"Created the private .env. Open {url}/setup after starting Compose.")
    print("Read SETUP_BOOTSTRAP_TOKEN in that file and enter it in the setup form.")


if __name__ == "__main__":
    main()
