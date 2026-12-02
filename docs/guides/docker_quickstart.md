# Docker Quickstart

This guide is the shortest supported path from a fresh clone to a local WebHDP
instance. It is intended for new users who want to evaluate the alpha release on
their own machine before reading the full operations guide.

## What to install

Use Docker Engine or Docker Desktop with Compose v2 and Python 3 for the local configuration helper. Allow at least 8 GB of free disk space for the images, working data and a small upload. The offline release kit contains Linux/amd64 images. Apple Silicon needs x86-64 container emulation. Existing installations should follow the [Alpha-6 upgrade guide](upgrade_alpha6.md).

## 1. Start from the offline release kit

Verify the handoff's `SHA256SUMS` before extracting anything. The release handoff includes the exact tag for its four images and the import command. Extract the source archive, enter its top-level directory, and replace `<release-image-tag>` below with the tag in the handoff. The helper creates a private `.env` once. It generates independent signing, encryption and setup secrets without printing them.

```bash
python3 scripts/init_local_compose.py --offline --image-tag '<release-image-tag>'
docker compose up -d --no-build --pull never --wait
```

This starts Redis, the backend, frontend, Celery worker and HPC queue service. State lives in project-scoped Docker volumes. The frontend listens on the loopback interface. The application and workers use an internal Docker network. Renderer, USDZ, external catalogues, HPC-Link and Advisory Intelligence require separate configuration. The offline stack supports local uploads, rules-only mapping and inspection of held evidence. Public catalogue verification and remote inference require a networked site installation.

## 2. Build from a fresh source checkout

A source build needs network access to acquire base images and locked dependencies. The connected installation builds natively on Linux/amd64 or Linux/arm64. The backend and rules worker can query the registered public catalogues. Provider accounts and a second repository are unnecessary.

```bash
git clone https://github.com/Digital-Humanities-Jena/webhdp.git
cd webhdp
python3 scripts/init_local_compose.py
docker compose build backend frontend
docker compose pull redis
docker compose up -d --no-build --pull never --wait
```

For a release rehearsal, check out the commit shown in the release inventory before building. The installer writes its Compose file list into `.env`. Offline mode adds an internal network for the backend and workers and selects the kit's amd64 platform. Connected mode uses a standard Docker bridge and selects the native platform. Both modes use persistent Docker volumes and bind the browser port to loopback. Use `--port 18080` on the configuration helper if 8080 is occupied.

## 3. Complete first-time setup

Open `http://127.0.0.1:8080/setup` (or your selected port). Read `SETUP_BOOTSTRAP_TOKEN` from the generated `.env` in a private local editor and enter it in the **Setup token** field. Create the first administrator, complete setup and sign in. Keep `.env` with the installation's protected backups. The signing and encryption secrets protect existing application data.

```bash
docker compose ps
curl --fail http://127.0.0.1:8080/api/v1/health
```

The health response reports `data.features.advisory_intelligence` as `false`. To enable local mapping, set `WEBHDP_ADVISORY_ENABLED=true` and `COMPOSE_PROFILES=advisory` in the same `.env`. Leave `WEBHDP_ADVISORY_MODEL_PROFILES` empty. Repeat the same Compose `up` command. The API and advisory worker share the same session and database volumes.

## 4. Try local mapping

Create a ZIP from the **contents** of `test_data/workflow_fixtures/cases/root_stem_mixed`. For example, on a machine with Python 3, run this from the source directory.

```bash
python3 -m zipfile -c upload-fixture.zip test_data/workflow_fixtures/cases/root_stem_mixed/*
```

In the upload workflow, choose the ZIP and `test_data/workflow_fixtures/msf/workflow_minimal.csv`. Open the batch metadata mapping step, choose **Open advisory mapping**, the unbound source contract, and the target standards. Start local mapping, then download the evidence manifest. The worksheet has ten entries. Without a registered source binding all four target profiles remain on hold for all ten rows. The manifest contains a header followed by ten row records. For a connected trial with a verifiable record, set `WEBHDP_ADVISORY_CONTRACTS_FILE=/app/examples/advisory/contracts.json` in the same `.env`, recreate the services, then follow the two-row catalogue worksheet walkthrough. It uses a public record read and downloads the validated draft locally. With offline networking or an unavailable catalogue, that record remains on hold. [Catalogue example and optional CPU proposals](advisory_intelligence.md)

Use the same directory and generated `.env` for `ps`, `logs`, `stop`, `start`, and `down`. A regular `down` retains data. The `--volumes` option deletes this installation’s named volumes. For a connected site with external services or host-mounted data, use the [Docker deployment guide](../docker_deployment_guide.md). The following optional service examples use the networked source Compose stack and its bind mounts. Provision those directories for the container user before starting that separate installation.

## 5. Optional Local Processing Services

The default quickstart keeps compute-heavy services disabled unless the user
opts into them. On a capable workstation, local renderer/USDZ services can be
enabled by setting:

```dotenv
WEBHDP_DEPLOYMENT_MODE=local
WEBHDP_ALLOW_LOCAL_HDP_COMPONENTS=true
COMPOSE_PROFILES=local-hdp-components
WEBHDP_LOCAL_COMPONENT_IMAGE_ALLOWLIST=ghcr.io/hdp-components/*,webhdp-*
WEBHDP_REQUIRE_PINNED_LOCAL_COMPONENT_IMAGES=false
ANY_TO_USDZ_PLATFORM=linux/amd64
ENABLE_RENDERER=true
ENABLE_USDZ_CONVERSION=true
```

Then restart:

```bash
docker compose up -d --build
```

Use the full [Docker Deployment Guide](../docker_deployment_guide.md) before
using these settings on shared or public infrastructure.

Best practice for local processing:

- Enable local processing only on a workstation or lab machine where Blender
  and conversion workloads are acceptable.
- Keep `ANY_TO_USDZ_PLATFORM=linux/amd64` unless the Admin USDZ conversion test
  passes on another platform.
- Use `WEBHDP_LOCAL_COMPONENT_IMAGE_ALLOWLIST` to limit which local component
  images can run.
- Use `STORAGE_MODE=local` only when the user deliberately wants mounted-folder
  scans from `LOCAL_INPUT_HOST_PATH` and `LOCAL_OUTPUT_HOST_PATH`.
- Use `metadata_only` as the first test pipeline if renderer or USDZ health is
  not yet proven.

## 6. Optional Local EDM Validator

For EDM validation, WebHDP can either use an already running validator via
`LOCAL_EDM_VALIDATOR_URL` or start a managed validator stack:

```bash
git clone https://github.com/Digital-Humanities-Jena/local-edm-validator external_code/local-edm-validator
export LOCAL_EDM_VALIDATOR_SOURCE_REF="$(git -C external_code/local-edm-validator rev-parse --short HEAD)"
docker compose -f docker-compose.yml -f docker-compose.edm-validator.yml up -d --build
```

Set these values when the managed validator is used:

```dotenv
ENABLE_LOCAL_EDM_VALIDATION=true
LOCAL_EDM_VALIDATOR_REQUIRED=true
LOCAL_EDM_VALIDATOR_CONTINUE_ON_ERROR=true
```

The detailed runbook is [Local EDM Validator](local_edm_validator.md).

## Before updating

Keep a backup of the database, complete session storage and the corresponding `.env`. The offline installation uses named Docker volumes. The networked source installation uses the mount locations configured in its Compose project. Follow the [Alpha-6 upgrade guide](upgrade_alpha6.md) before replacing an existing release.
