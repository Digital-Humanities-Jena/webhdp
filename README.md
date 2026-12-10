# WebHDP

WebHDP is a web application for preparing, validating, and publishing
heritage-science datasets, with strong support for 3D assets, tabular metadata,
Zenodo workflows, and generated EDM, CIDOC-CRM, JSON-LD, IIIF, and METS/MODS outputs.

Canonical source repository:
`https://github.com/Digital-Humanities-Jena/webhdp`

**[WebHDP v0.1.0-alpha.6](https://github.com/Digital-Humanities-Jena/webhdp/releases/tag/v0.1.0-alpha.6)** · [Zenodo software archive](https://doi.org/10.5281/zenodo.24698205) · [Release notes](RELEASE_NOTES.md) · [Upgrade guide](docs/guides/upgrade_alpha6.md)

New to WebHDP? Choose **Guides** on the hosted site for hands-on workflows covering 3D preparation, Europeana metadata, catalogue batches and deposit reuse. [Hosted workshop guides](https://hdp.3drepo.eu/docs/workshop-workflows) · [Guides in this repository](docs/guides/workshop/index.md)

## What WebHDP Does

WebHDP helps cultural-heritage and heritage-science teams turn heterogeneous
source files and metadata spreadsheets into traceable, publication-ready record
sets. It combines upload or local-scan workflows, metadata normalization,
pipeline execution, standards-oriented LOD generation, validation reports,
Zenodo publication support, and persistent local `.hdpc` project state.

Core capabilities:

- Individual or grouped campaign deposits with edition-bound Heritage Deposit Manifests and verified archive inventories
- Guided session workflow from source files and MSF spreadsheets to records
- Local `.hdpc` project state for record identity, provenance, and reruns
- Metadata extraction, mapping, normalization, and validation
- Optional unattended MSF mapping with field evidence and local metadata exports
- EDM, CIDOC-CRM, JSON-LD, IIIF, and METS/MODS generation
- Optional local EDM validation via a pinned external validator checkout
- Optional 3D rendering and USDZ conversion services
- Public record pages and oEmbed responses for published records
- Zenodo credential handling with encrypted, masked, user-managed keys
- Guided account setup, verified invitations, and institution workspace approval
- Public 3D samples, a replayable CPU practice workflow, and Sandbox draft preparation
- Zenodo account retrieval into explorer-only `.hdpc` collections
- Docker-based local, server, and operator deployment paths

## Alpha Release Boundary

This is an alpha repository release. The most stable path is the predefined
`render` pipeline and the low-resource `metadata_only` pipeline.

Choose **One deposit per entity** or **Group entities in campaign deposits** in Submit. Each grouped entity keeps its identifier, attachments and metadata report. [Deposit workflow and worked example](docs/guides/deposit_manifests.md)

**Advisory Intelligence is off by default.** Sites can enable rules-only mapping for EDM, physical-object CIDOC CRM, METS/MODS and Zenodo metadata. The batch workflow records the evidence for each verified or held field. CPU proposals require a separate site and session opt-in. The [two-row walkthrough](docs/guides/advisory_intelligence.md#try-the-included-worksheet) uses the included CSV and runs without an HPC account.

The HPC-Link renderer path supports authenticated service accounts, allocation
preflight, dependency staging, and downloads restricted to allocation outputs.
Each deployment must validate its scheduler, GPU driver, and Blender runtime.

Verified installations can additionally enable **Mesh Optimization & Preview**
and **3D Georeferencing & Preview**. The latter pairs each static GLB with a
reference GeoTIFF, produces coordinate and alignment reports, and renders the
placed model. See the [3DGeoRef component guide](external_code/georeferencer/README.md)
for input preparation, installation and accuracy limits. Automatic external
geolocation services are not enabled by this integration.

Operators can register an existing Slurm GPU allocation with HPC-Link for a
live demonstration. WebHDP exposes it to approved, signed-in users with the
corresponding HPC capability. One session can claim it at a time, and detaching
returns it to the demonstration pool for the remainder of the allocation.
See the [reserved GPU guide](docs/guides/prereserved_gpu_demo.md).

The guided CPU workflow checks model packages, maps their metadata, and
creates Zenodo Sandbox drafts. It includes a public sample library, a
replayable practice workflow, and a time-limited account for group
demonstrations. See the
[3D model publication guide](docs/guides/model_publication.md).

Models whose dependencies span directories include a `<model>.sources.zip` in
their Zenodo draft. Extract that archive to restore the original paths before
opening the model locally. It preserves parent-directory references and files
that share a basename; the source files are not rewritten.

Set `WEBHDP_CORE_ONLY=true` to expose the predefined workflows and HPC
diagnostics. Set `WEBHDP_ENABLE_NATIVE_TOOLS=true` to also offer Playground,
Pipeline Constructor and HDP Component Installer with their usual account and
runtime checks. On hosted storage, run Submission readiness from the Submit
step of an upload. Set `ZENODO_PUBLISH_ENABLED=false` for draft-only
demonstrations and testing.
New accounts verify their email before choosing a password. In **Getting
started**, select **Open account setup** for guidance on Zenodo keys and
institution access.
Users may enroll in email two-factor authentication from their account
settings.

HDP Component installation, Pipeline Constructor workflows, local Docker-backed
components, and SIF execution remain optional evaluation features outside the
validated core profile.

[Historic reconstruction components and pipelines](docs/guides/historic_reconstruction.md)
add portable photograph preparation, pair selection, COLMAP reconstruction and
measured georeferencing, with separate adapters for the original research
workflows. Native recipes become available after their runtime artifacts are
installed and pinned.

[Published Zenodo community components](docs/guides/zenodo_community_components.md)
provide OBJ conversion and analysis, material/GLB/image metadata, read-only HDPC
export and file integrity reports through a shared Docker runtime, alongside
the existing Fast Renderer service. Eight native recipes preserve installed
component versions and explicit artifact mappings.

This repository does not contain private HPC credentials, local runtime data,
deployment secrets, generated reports, or vendored local-edm-validator source.

[HMSM mechanical music components](docs/guides/hmsm_components.md) add piano-roll
scan digitization, MIDI interpretation, and MIDI reconstruction after the
licensed HMSM runtime is installed.

## WebHDP-Link application integration

WebHDP-Link exposes explicitly published native pipelines to registered web
applications through a scoped API. Applications can upload inputs, queue work,
poll progress and download verified outputs, or send users to WebHDP's hosted
processing pages. The central WebHDP operator manages component runtimes and HPC
access. See the [integration and operator guide](docs/guides/webhdp_link.md),
[SDK](sdk/webhdp-link/README.md), and
[three real processing examples](external_code/webhdp_link_examples/README.md).

Existing installations should follow the
[Alpha-6 upgrade guide](docs/guides/upgrade_alpha6.md) before enabling these
optional execution paths.

## Repository Layout

| Path | Purpose |
|---|---|
| `app.py`, `routes/`, `services/` | Flask API and orchestration layer |
| `frontend/` | Vue 3 user interface |
| `database/`, `migrations/` | Application models, seeds, and migrations |
| `services/hdpc_*` | Local `.hdpc` state and provenance services |
| `services/native_pipeline_*` | Native pipeline and component runtime |
| `external_code/` | Bundled alpha HDP component manifests and selected local services |
| `schema_xsds/`, `docs/metsmods/` | Runtime validation schemas |
| `test_data/workflow_fixtures/` | Curated workflow fixtures for tests and demos |
| `docs/` | User, operator, developer, architecture, and workflow documentation |

## Requirements

A new local installation needs Docker Engine or Docker Desktop with Compose, Python 3 for the configuration helper and at least 8 GB of free disk space. A source build also needs network access. The offline release kit supplies Linux/amd64 images. For native development, use Python with `uv`, Node.js 22 and npm.

## Get Started: Local Docker

Start in a checkout of `v0.1.0-alpha.6` or the matching source archive. Use the connected build instructions below, or the offline instructions with an image kit for this exact release.

For a **connected build from source**, run the following in a fresh installation directory.

```bash
python3 scripts/init_local_compose.py
docker compose build backend frontend
docker compose pull redis
docker compose up -d --no-build --pull never --wait
```

Open `http://127.0.0.1:8080/setup` and enter the value of `SETUP_BOOTSTRAP_TOKEN` from your private `.env` in the **Setup token** field. After setup, `curl --fail http://127.0.0.1:8080/api/v1/health` reports `data.features.advisory_intelligence` as `false`. For the **offline image kit**, follow the import, configuration and verification instructions in the [Docker quickstart](docs/guides/docker_quickstart.md).

## Optional Local Processing Services

On a workstation using the base `docker-compose.yml` deployment, local renderer/USDZ services and Docker-backed HDP Components can be enabled through the local processing profile. An existing installation should retain its Compose file list and volume mappings. [Deployment guide](docs/docker_deployment_guide.md)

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

Restart after changing `.env`:

```bash
docker compose up -d --build
```

Keep `ANY_TO_USDZ_PLATFORM=linux/amd64` on Apple Silicon unless the Admin USDZ
conversion test passes with another platform. The default uses the official
Blender runtime with USD export support.

## Optional Local EDM Validator

WebHDP integrates with
[Digital-Humanities-Jena/local-edm-validator](https://github.com/Digital-Humanities-Jena/local-edm-validator)
as a pinned external checkout. The validator source is not vendored in this
repository.

To use the managed validator overlay:

```bash
make local-edm-validator-setup
docker compose -f docker-compose.yml -f docker-compose.edm-validator.yml up -d --build
```

Then set or keep these values in `.env`:

```dotenv
ENABLE_LOCAL_EDM_VALIDATION=true
LOCAL_EDM_VALIDATOR_REQUIRED=true
LOCAL_EDM_VALIDATOR_URL=http://local-edm-validator:8080
```

The EDM Config page reports validator health, version, source ref, build time,
and image tag from `/actuator/info`.

Full runbook:
[docs/guides/local_edm_validator.md](docs/guides/local_edm_validator.md).

## Deployment Guides

- Local Docker quickstart:
  [docs/guides/docker_quickstart.md](docs/guides/docker_quickstart.md)
- Docker deployment and compose profiles:
  [docs/docker_deployment_guide.md](docs/docker_deployment_guide.md)
- HPC local-mode setup:
  [docs/guides/hpc_local_mode_setup.md](docs/guides/hpc_local_mode_setup.md)
- Single-GPU HPC setup:
  [docs/guides/hpc_single_gpu_setup_guide.md](docs/guides/hpc_single_gpu_setup_guide.md)
- Security and credential handling:
  [docs/guides/security_and_credentials.md](docs/guides/security_and_credentials.md)

## First Workflow To Try

For manual UI testing, start with:

- `test_data/workflow_fixtures/msf/workflow_minimal.csv`
- `test_data/workflow_fixtures/cases/root_stem_mixed/`

Use `metadata_only` first if renderer or USDZ conversion is not enabled.

For a command-line development check, use the fixture-backed workflow to verify
that the codebase can scan local files, analyze an MSF, persist `.hdpc` state,
and expose records:

```bash
make golden-workflow
```

## Documentation

Start here:

- Documentation hub: [docs/README.md](docs/README.md)
- End-user workflow guide:
  [docs/guides/end_to_end_user_guide.md](docs/guides/end_to_end_user_guide.md)
- Operations and setup:
  [docs/guides/operations_and_setup_guide.md](docs/guides/operations_and_setup_guide.md)
- Troubleshooting:
  [docs/guides/troubleshooting.md](docs/guides/troubleshooting.md)
- Architecture overview:
  [docs/architecture/system_architecture.md](docs/architecture/system_architecture.md)
- `.hdpc` schema:
  [docs/architecture/hdpc_schema.md](docs/architecture/hdpc_schema.md)
- API reference:
  [docs/api/webhdp_api_reference.md](docs/api/webhdp_api_reference.md)
- API examples:
  [docs/api/webhdp_api_examples.md](docs/api/webhdp_api_examples.md)
- Release walkthrough videos:
  [docs/guides/video_guides/release_walkthroughs.md](docs/guides/video_guides/release_walkthroughs.md)
- Planned future updates:
  [docs/guides/planned_future_updates.md](docs/guides/planned_future_updates.md)

Developer entry points:

- [CONTRIBUTING.md](CONTRIBUTING.md)
- [docs/development/onboarding.md](docs/development/onboarding.md)
- [docs/development/first_pr_walkthrough.md](docs/development/first_pr_walkthrough.md)
- [docs/development/architecture_map.md](docs/development/architecture_map.md)
- [docs/development/first_hdp_component.md](docs/development/first_hdp_component.md)

## Development

Install dependencies:

```bash
make setup
```

Common commands:

| Command | Purpose |
|---|---|
| `make help` | List available commands |
| `make doctor` | Run a contributor environment health report |
| `make test` | Run backend tests, component validation, and frontend unit tests |
| `make docs-check` | Validate developer docs and docs catalog entries |
| `make api-contract-check` | Fail if `docs/api/openapi.json` is stale |
| `make hdp-components-check` | Validate bundled HDP Component manifests |
| `make release-assets-check` | Validate curated release media/assets |
| `make golden-workflow` | Run the local fixture-backed onboarding workflow |
| `./scripts/release_check.sh` | Run the full release gate |

The full release gate includes backend tests, frontend tests/build/audit,
HPC-Link backend tests, HPC-Link frontend lint/build/audit, Compose validation,
release asset checks, and script syntax checks.

## Security

Never commit `.env`, credentials, local databases, logs, session directories,
generated reports, local validator checkouts, or deployment-specific HPC
configuration.

WebHDP stores user and institution Zenodo API keys encrypted at rest and returns
only masked previews. See [SECURITY.md](SECURITY.md) and
[docs/guides/security_and_credentials.md](docs/guides/security_and_credentials.md).

## Credits, Funding, And Citation

WebHDP was initiated and is lead-developed by Dominik Ukolov, Professorship for
Digital Humanities (Image/Object), Friedrich Schiller University Jena, and
Research Group DIGITAL ORGANOLOGY, Leipzig University.

The software was developed as part of 3DBigDataSpace, officially described as
"3D Big Data for the Data Space for Cultural Heritage", funded by the European
Union under Grant Agreement No. 101173385. Development will continue as part of
INFINITY, officially titled "Multidimensional knowledge-based annotation for
ethical context-aware heritage data life cycles", funded by the European
Commission under Grant Agreement No. 101233051.

Cite this release as Ukolov, Dominik (2026). *WebHDP* (version 0.1.0-alpha.6). Zenodo. [doi:10.5281/zenodo.24698205](https://doi.org/10.5281/zenodo.24698205)

The release creator is Dominik Ukolov, Digital Humanities, Friedrich-Schiller-University Jena. [Machine-readable citation](CITATION.cff) · [Project credits](AUTHORS.md)

## Release And Publishing

- Publishing checklist: [PUBLISHING.md](PUBLISHING.md)
- Release notes: [RELEASE_NOTES.md](RELEASE_NOTES.md)
- Third-party notices: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)
- Security policy: [SECURITY.md](SECURITY.md)

## License

WebHDP is licensed under the European Union Public Licence v. 1.2 or later
(`EUPL-1.2`). See [LICENSE](LICENSE).

Third-party dependencies, standards schemas, external tools, and referenced
standards documentation retain their own licenses and terms. See
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
