# WebHDP Release Notes

[Work through the Alpha-2 to Alpha-6 examples](docs/guides/release-exercises/index.md) using the supplied inputs and expected results.

## 0.1.0-alpha.6 - 2026-12-02

- Choose individual or grouped deposits in Submit. One campaign can define several named deposits. Each grouped deposit has one edition and one publication outcome. Its members retain their own catalogue identifiers, attachments and per-entity metadata reports.
- New deposits carry a root Heritage Deposit Manifest. WebHDP records the approved payload, checksums, media types, representations and archive members. An authoritative item-to-member mapping can produce a companion Collection Index.
- Inspect verified draft assets from the session or discover representations on an exact public edition. Archive member links include a whole-container fallback. EDM, CIDOC CRM, JSON-LD, IIIF and METS/MODS exports distinguish the members of grouped deposits.
- Verify staged bytes and compare the current draft inventory before publication. Retries reuse confirmed uploads and stop on inconsistent files or an ambiguous remote operation. Guided practice, the model Sandbox workflow, WebHDP-Link and the allocation-side draft uploader also generate manifests. The guided three-model sample supports one combined draft or three individual drafts.
- The project format is `webhdp-local-3`. A project records its layout, member identities and file assignments independently of the remote record ID. The reference HDM implementation is pinned to 1.0.2.

[Deposit workflow](docs/guides/deposit_manifests.md) · [Upgrade and rollback](docs/guides/upgrade_alpha6.md) · [GitHub downloads](https://github.com/Digital-Humanities-Jena/webhdp/releases/tag/v0.1.0-alpha.6) · [Zenodo software archive](https://doi.org/10.5281/zenodo.24698205)

## 0.1.0-alpha.5 - 2026-12-01

### Advisory Intelligence

- Batch **Linked Metadata** can map a selected metadata source file to EDM RDF/XML, physical-object CIDOC CRM RDF/XML, METS/MODS XML and Zenodo metadata JSON. The feature starts disabled. Sites can enable rules-based mapping without HPC-Link, a model download or a Zenodo account. [Advisory Intelligence guide](docs/guides/advisory_intelligence.md)
- Each row shows verified values, optional omissions and held fields. Download ready metadata files and a run-wide evidence manifest. File-based exports require independent evidence linking the uploaded asset to the catalogue record. Downloads recheck the catalogue and asset. Zenodo publication remains a separate action.
- Supported mappings include Cooper Hewitt physical objects, Met Open Access images, single-file Zenodo records for METS/MODS and Figshare datasets for Zenodo metadata. The CIDOC CRM profile preserves qualified production-place wording, such as “possibly Siena,” as a note on the production event. Run the current profile to download updated artifacts from earlier CRM work.
- Sites can explicitly enable Gemma E4B or 26B-A4B through HPC-Link and Slurm for suggestions on unresolved fields. An authorized session owner can request suggestions using operator-approved worksheet columns. The worker supports compatible named reservations, checkpoints completed proposals and retries smaller batches on the same lease after a confirmed timeout. Unavailable inference leaves verified local results available. [CPU runtime and recovery](docs/guides/advisory_cpu_runtime.md)
- The included *Holwick Settlement* exercise uses a licensed 3D model, thumbnail and two-row worksheet. A connected rules-only run yields one local metadata file and holds the unresolved row. The offline exercise demonstrates held results and the evidence manifest. [Try the example](docs/guides/advisory_intelligence.md#try-the-included-worksheet)

### Standards and validation

- New IIIF exports use the Presentation 4.0 release candidate. WebHDP places 3D models in Scenes, timed audio in Timelines, and images or timed video in Canvases. Previously validated manifests remain available for finalized records. [LOD profiles and limits](docs/lod-generation-reliability.md)
- The managed Europeana EDM validator uses the July 2026 EDM schema and records its schema version and build in validation results. Sites can enable optional Europeana 3D fields. [Local EDM validator](docs/guides/local_edm_validator.md)

### Installation and upgrades

- The local setup helper generates a private environment file, preserves it on repeat runs and binds WebHDP to loopback. Enter the bootstrap token in the masked setup field.
- The offline Linux/amd64 kit includes the backend, frontend, optional HPC-Link gateway and Redis. It starts with image pulls disabled. Connected AMD64 and ARM64 installations can build from source. [Docker quickstart](docs/guides/docker_quickstart.md)
- All installations require the Alpha-5 database migration. It adds persistent mapping runs, row-level results and an optional CPU profile on allocations. [Upgrade and rollback guide](docs/guides/upgrade_alpha5.md)

## 0.1.0-alpha.4 - 2026-11-19

### Account setup and institution workspaces

- New accounts verify their email before choosing a password. Verification links expire and can be requested again. Authentication throttling is shared by API workers on the same host.
- **Set up your account** is available from **Getting started** and **Account Configuration**. It shows separate Sandbox and Production key checks and routes users to credential validation, workspace discovery, workspace requests, and invitations they can manage.
- Site administrators review institution workspace requests. An approved workspace starts private with its verified requester as Owner. Invitations bind a role to a verified recipient address and require acceptance. Member rosters and audits apply profile and role permissions.

### 3D publication, quotas, and component workflows

- The CPU-only 3D tutorial is replayable with built-in samples. Use it to inspect texture repairs and mapped metadata and download a self-contained GLB. The Sandbox workflow adds a metadata form, MSF review, a three-model example, and status and queue details. Drafts contain the GLB and EDM, IIIF, METS/MODS, CIDOC-CRM, and JSON-LD exports.
- **Account → Usage and limits** reports personal upload, transfer, and processing allowances. Quotas cover concurrent uploads and jobs, expanded archive sizes, HPC allocation requests, and connected application work. Uploads and runs can be reconciled after an interrupted request.
- Installed component versions and saved pipeline bindings survive a WebHDP update. Hosted deployments can enable Playground with the native tools setting. Component dialogs scroll in Firefox.

### HPC and connected applications

- Pipeline guidance shows GPU requirements and allocation availability. The HPC queue advances in the background and reconciles ambiguous scheduler replies before resubmitting. Named reservations remain scoped to granted users and can be detached from WebHDP while the Slurm job continues.
- WebHDP-Link applies per-account queue and storage allowances and recovers confirmed requests by their saved identity. Reconstruction Testlab and MMIC-Transformer examples include selectable datasets with metadata and checksummed inputs.

### Upgrade and verification

- The application database migration target is `b5c4d6e7f890`. Preserve the instance directory, existing accounts, component registries, and matching service images. Unverified accounts need a fresh verification link after upgrading.
- The managed EDM validator uses the April 2026 Europeana sorter and a pinned transformation compatible with its bundled schema. Apply the updated validator setup before rebuilding its image.
- Qualify SMTP, HTTPS, Sandbox, and any advertised GPU or external Link workflows in the target staging environment. See the [alpha.4 upgrade guide](docs/guides/upgrade_alpha4.md) and [release candidate checklist](PUBLISHING.md#review-the-release-tree).

## 0.1.0-alpha.3 - 2026-11-17

### Publication workflows

- Pipeline runs and Zenodo requests preserve operation identities across retries. Use reconciliation to check the remote result when a response is lost. Guided submission restores in-progress drafts and shows records that need corrections before execution.
- Readiness checks account for pipeline input alternatives, dataset scope, metadata requirements, and previously completed work. File selection retains linked metadata source names and keeps derived artifacts distinct from original inputs.
- CPU detail generation for static GLBs checks geometry and preserves the source files. Metadata and validation reports include the provenance of their inputs and outputs.

### Optional components and integrations

- The historic reconstruction catalogue adds 11 installable components for photograph preparation, pair selection, COLMAP reconstruction, georeferencing, and separately provisioned research stages. The research stages require pinned external code, dependencies, and weights. See the [installation and input guide](docs/guides/historic_reconstruction.md) and [research runtime guide](docs/guides/historic_reconstruction_research.md).
- Eight recipes integrate the published Zenodo HDP community components for OBJ conversion and analysis, material, GLB, and image metadata, HDPC export, file integrity validation, and rendering. See the [Zenodo component guide](docs/guides/zenodo_community_components.md).
- Three separately installed [HMSM components](docs/guides/hmsm_components.md) cover piano-roll scan digitization, MIDI interpretation, and MIDI reconstruction.
- Operators can register an existing Slurm GPU job as a private reservation. Approved users can claim it from WebHDP, run supported HPC components, then release the claim without cancelling the scheduler job. See the [live demo guide](docs/guides/prereserved_gpu_demo.md).
- [WebHDP-Link](docs/guides/webhdp_link.md) lets registered applications invoke explicitly published native pipelines, track runs, and download artifacts. It includes scoped credentials, OAuth authorization code with S256 PKCE, hosted processing pages, a JavaScript SDK, and a separate worker. Browser and service integrations require explicit client registration and pipeline publication.

### Security and upgrades

- This release updates vulnerable Python and JavaScript dependencies. Production startup requires a signing key of at least 32 bytes. Use a randomly generated key and keep it out of the repository.
- HPC-Link component inputs are confined to the job's staging area. Cloud staging and Link worker execution apply additional ownership and filesystem checks.
- Back up the installation and apply the database migrations before starting the new backend and workers. The core deployment profile remains available for the predefined publication workflows. See the [upgrade guide](docs/guides/upgrade_alpha3.md).

## 0.1.0-alpha.2 - 2026-09-26

- The installable 3DGeoRef component adds **3D Georeferencing & Preview** for static GLBs paired with reference GeoTIFFs. It produces a placed model, coordinate report, alignment overlay and five Fast Renderer previews. Weak or inconsistent matches fail explicitly; automatic location discovery and absolute elevation assignment are not enabled.
- Mesh Optimizer 1.0.1 preserves material graphs, UVs, colors and normals, avoids texture upscaling, and retains geometry when simplification exceeds the error limit. Invalid and unsupported inputs are rejected before processing.
- Workflow recovery keeps generated artifacts out of the original-file selection and preserves each model's reference bundle. Generated models, reports and previews can be downloaded from their records.
- The installable Mesh Optimizer component adds an HPC **Mesh Optimization & Preview** workflow for static GLB models. It preserves originals, saves optimized derivatives and reports, and renders the derivatives with Fast Renderer. GPU containers use isolated disk scratch space; missing UVs and multi-material inputs are handled before baking.
- Password login is the default. Each user can enable email two-factor authentication after confirming an enrollment code, or disable it with their current password.
- Core pipelines generate CIDOC-CRM RDF/XML and equivalent JSON-LD alongside EDM, IIIF, and METS/MODS. Exports describe the digital dataset without inventing physical-object history.
- Nested MSF-listed models remain separate records, including models that share a buffer. Dependency paths survive HPC staging, and source bundles preserve directory layouts and repeated texture filenames when downloaded from Zenodo.
- The bundled EDM XSD now runs on every validated export. Aggregation elements follow the schema sequence, and the preview distinguishes passed checks from skipped ones.
- HPC-Link service accounts renew bearer tokens automatically. Allocation owners can download their own output artifacts without general filesystem access.
- The renderer honors the configured Blender executable and supports the Blender 4.x STL importer and multiple OBJ material libraries. Missing libraries and unreadable textures produce explicit errors.
- Reruns reuse unpublished Zenodo drafts, restore missing originals, and replace changed artifacts. Concurrent mutations of one session are rejected, while independent sessions can proceed. Expired HPC allocations release queue capacity and can be replaced in one request.
- Guided submission retains its operation identity across lost responses and reconnects even if saving workflow state fails. Metadata selections preserve saved providers and avoid advancing after failed saves.
- Batch previews no longer override other records' file identities. Interrupted metadata retries remain recoverable, unchanged uploaded exports stay uploaded, and record actions exclude validation-blocked files. Current file readiness is shown separately from historical pipeline failures.
- METS identifiers remain valid for Unicode, spaces, and punctuation, including images used as their own previews. Uploaded filenames and content URLs preserve reserved characters.
- ZIP preflight rejects traversal, ambiguous paths, symlinks, encrypted files, unsupported compression, and oversized expansion before queueing work. Windows-style separators are normalized consistently.
- Production draft workflows support individual uploads as well as named dataset directories, while retaining duplicate-record checks.
- A core deployment profile disables unverified optional tools and pipeline authoring. A separate publishing switch permits draft-only operation.
- Backend images build from the frozen dependency lock; frontend dependency security updates are included.

Deployment credentials, scheduler policy, VPN configuration, and operator validation artifacts belong in private deployment profiles outside the public source tree. Pipeline bindings now support `record_source_files` for record-isolated input bundles; the `.hdpc` schema is unchanged.

The deployed component workflows were also tested through public HTTPS, Celery and HPC-Link: two mesh-optimization records and three georeferencing records completed, while an unrelated reference was rejected without derived output. All five resulting GLBs passed independent validation with zero errors or warnings; 25 previews and three alignment overlays decoded successfully. Original checksums were unchanged. Dropbox mirror downloads, private-file access controls, browser pipeline selection and report downloads passed. See the component validation reports for broader input coverage and limitations.

Verification: 768 backend tests, 301 frontend unit tests, 116 HPC-Link tests, 26 georeferencing component tests, and 109 browser tests passed. Live validation covered a fresh deployment, public HTTPS uploads and browser workflow, email 2FA, GPU rendering of glTF/GLB/OBJ/STL/FBX/PLY, shared and nested dependencies, Unicode paths, concurrent submissions, draft retries, and unpublished Sandbox/Production drafts. Downloaded artifacts passed checksum, EDM XSD, METS/MODS XSD, and RDF equivalence checks. Source bundles preserve reconstructable model dependencies. Corrupt textures and unsafe archives are rejected explicitly. Five environment-dependent or browser-specific checks remain intentionally skipped; unverified optional deployment features are disabled.

## 0.1.0-alpha.1 - 2026-05-28

This is the first public alpha repository release for WebHDP.

### Supported Alpha Boundary

- Stable first-release workflows: predefined `render` and `metadata_only` publication paths.
- Local EDM validation: pinned external checkout of `Digital-Humanities-Jena/local-edm-validator` via `make local-edm-validator-setup`.
- Optional local compute services: `fast-renderer` and `any-to-usdz` remain first-class Compose services for workstation-local evaluation.
- Broader installable HDP Components, Pipeline Constructor workflows, HPC/SIF execution, and production HPC-Link operation remain evaluation features unless a deployment validates them separately.

### Release Hygiene

- Public fixtures are synthetic or minimized generated assets.
- Local runtime data, reports, production/research exports, logs, databases, credentials, generated build outputs, and scratch test folders are excluded from the release index.
- Docker and CI validation use `.env.example` safely without overwriting an existing local `.env`.
- Public documentation includes a Docker quickstart, HPC local-mode setup guide, release walkthrough videos, and a consolidated future roadmap.

### Verification Scope

Before publishing this alpha, maintainers should run the checks in `PUBLISHING.md`, including backend tests, frontend tests/build, HPC-Link tests, Compose validation, devcontainer validation, and release image tag checks.
