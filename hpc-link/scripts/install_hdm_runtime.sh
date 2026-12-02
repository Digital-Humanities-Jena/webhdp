#!/usr/bin/env bash
# Install the upload worker on a filesystem mounted by each eligible compute node.
set -euo pipefail
target=${1:?Usage: install_hdm_runtime.sh /absolute/path/to/venv}
[[ "$target" == /* ]] || { echo "Use an absolute runtime path." >&2; exit 2; }
lock="$(cd "$(dirname "$0")" && pwd)/hdm-runtime.lock"
"${PYTHON:-python3}" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11 or newer is required"'
"${PYTHON:-python3}" -m venv "$target"
"$target/bin/python" -m pip install --require-hashes --only-binary=:all: -r "$lock"
"$target/bin/python" -c 'import requests; from hdm.package import verify_package; from importlib.metadata import version; assert version("heritage-deposit-manifest") == "1.0.2"'
echo "WEBHDP_HDM_REMOTE_PYTHON=$target/bin/python"
