# Upgrade to WebHDP 0.1.0-alpha.6

Alpha-6 introduces campaign deposit layouts and edition-bound Heritage Deposit Manifests. Schedule the change between active pipeline operations. Back up the application database, complete session directories and uploaded inputs, and save the old deployment configuration and immutable image references. For restored or shared projects, validate a representative writable copy before changing the production instance.

## Install the release

Deploy the matching backend, worker, frontend and any enabled HPC-Link gateway. The source lock pins the Heritage Deposit Manifest reference implementation at 1.0.2 by wheel checksum. The deployed data contracts are HDM 1.0.0 and Collection Index 1.0.0. The backend builds its own manifests and can verify them offline after installation. No external model, GPU or repository credential is needed for local package validation.

Alpha-6 uses the same application database revision as Alpha-5, `ca51b029df10`. When upgrading from Alpha-4 or earlier, apply the database migration and check the restored installation before opening projects with Alpha-6. [Alpha-5 migration instructions](upgrade_alpha5.md)

Writable project files are upgraded on first use to `webhdp-local-3`. Preserve the project-owned `.webhdp-hdm` staging area with the session for draft inspection and resumption. Allow free space for the staged copies of active deposits and overlapping generations during updates. Large ZIP inventories also require time to read and checksum uncompressed members. Keep storage quotas and worker concurrency appropriate for the largest concurrent deposits. [Project schema](../architecture/hdpc_schema.md)

By default new session drafts use HDM. `WEBHDP_HDM_ENABLED=false` on the application and workers selects legacy single-record handling for new drafts where supported. Grouped deposits always use HDM. Already managed drafts retain their verification requirements. The guided model and external draft-only component workflows include their own verification. Existing published editions retain the exact bytes originally deposited. [Deposit workflow](deposit_manifests.md)

Every managed session draft comparison checks its exact file keys, lengths and repository MD5 values against the staged package, and downloads the root descriptor to verify SHA-256. Set `WEBHDP_HDM_FULL_READBACK=true` to stream every remote payload through SHA-256 as well. This adds a full download on verification and again at the publication gate. Keep other writers off the remote draft during the final check and publication.

## Optional HPC upload runtime

Sites using the allocation-side draft uploader need Python 3.11 or newer on the compute nodes and a shared location for the pinned runtime. Run the following on the cluster with a site-selected path, then set the printed absolute `WEBHDP_HDM_REMOTE_PYTHON` value on the HPC-Link gateway and restart it.

```sh
bash hpc-link/scripts/install_hdm_runtime.sh "$HOME/.local/share/webhdp/hdm-1.0.2"
```

The installer verifies the distribution hashes in `hpc-link/scripts/hdm-runtime.lock`. The compute allocation reads the approved session files and runs the upload with its credential supplied over stdin. Its checkpoint belongs to that private workspace. A lost response after draft creation with no saved edition ID requires reconciliation. Preserve the checkpoint when diagnosing interruptions.

### Allocation draft compatibility

Existing single-object requests can continue omitting file membership. For a grouped edition, upgrade the gateway and supply an explicit subject assignment on every file. A file shared by several objects carries all their identifiers. When resuming an existing `deposition_id`, confirm that its repository metadata includes the intended rights and description. The uploader holds conflicting rights, changed descriptors and unexpected bytes for reconciliation. The local qualification covers shared files, interrupted uploads and existing drafts with a simulated repository. [Allocation API and example](../api/webhdp_api_reference.md#allocation-side-draft-file-membership)

## Rehearse locally

1. Use a disposable session and two source paths that share a basename. Choose the default layout and verify two entity assignments. In a separate practice campaign choose a grouped deposit and confirm both assignments, the chosen title, and separate member metadata.
2. Run the focused regression suites in the checkout. The tests exercise upload, publication gates and lost replies against simulated transports. They need no Zenodo credentials.
3. In the guided practice workflow inspect the descriptor and file digests. For authenticated staging, check that a changed file blocks the verified download. For public access use an existing exact public edition and check the archive fallback.
4. Rehearse restore with the pre-upgrade application and database plus the matching session snapshot. Preserve newer remote draft identifiers and operation receipts before reopening any queue.

```sh
uv sync --frozen
uv run --frozen python -m pytest -q tests/test_hdm_deposit.py tests/test_deposit_manifest_discovery.py tests/test_lod_recovery_routes.py
uv run --frozen python hpc-link/tests/test_zenodo_draft_job.py
```

Use the release procedure for the complete backend, frontend, browser, gateway and packaging checks. [Publishing](https://github.com/Digital-Humanities-Jena/webhdp/blob/main/PUBLISHING.md)
