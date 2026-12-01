# Upgrade WebHDP to v0.1.0-alpha.5

Alpha-5 adds optional Advisory Intelligence to the batch **Linked Metadata** step. The application database upgrade applies to every installation. A site can run its existing workflows with the feature switched off, enable provider-verified mapping, or offer additional CPU proposals through HPC-Link. Choose the smallest configuration that meets the site's needs.

| Site mode | WebHDP configuration | Processes and access |
| --- | --- | --- |
| Feature off (default) | `WEBHDP_ADVISORY_ENABLED=false` | Normal WebHDP services |
| Verified rules only | `WEBHDP_ADVISORY_ENABLED=true`, `WEBHDP_ADVISORY_MODEL_PROFILES=`, `WEBHDP_ADVISORY_CONTRACTS_FILE` points to the installed registry | Advisory worker, readable session assets and outbound HTTPS to the catalogues used in the registry |
| Verified rules and CPU proposals | Same, with `WEBHDP_ADVISORY_MODEL_PROFILES=e4b` or an explicit list of qualified tiers | Advisory worker, HPC queue, matching HPC-Link gateway, installed runtime on shared cluster storage, and a session owner with HPC access |

Set the model profile list explicitly on every participating service. The example environment leaves it empty. On an enabled installation, omitting the variable entirely offers both supported tier names to accounts with HPC access.

## Prepare the upgrade

1. Record the current image identifiers, application and gateway Compose project names, overlay order, mounts, enabled profiles and Alembic revision in the private deployment inventory. Keep the existing instance and session paths, ownership and encryption material. A changed project name or anonymous replacement mount can make existing data appear missing.
2. On the host that will store the images and database, measure free space on the Docker root, instance, session and backup filesystems. When paths share a filesystem, budget them together. Allow for the incoming image layers during extraction, old rollback images, ordinary upload traffic and its configured reserve, SQLite journal/WAL growth, and temporary backup or restore space. Build the target architecture's images off-host when space is limited. Keep a verified off-host backup. Place optional model weights on cluster storage readable from the compute nodes.
3. Quiesce writes and drain ordinary tasks and HPC allocations. Make a consistent backup of the application database, session and mounted assets, protected site configuration and gateway reservation registry. Include any enabled services' persistent state under the site's backup procedures. For SQLite use a consistent backup operation or stop all writers before taking a filesystem snapshot. A copy of the main database file while a writer is using WAL can omit committed work. Rehearse restoration with the old images against an isolated copy. Restrict access to backups and to the keys required to restore them.
4. Rehearse the upgrade with the candidate images, a restored database, isolated storage and test credentials. Alpha-4's application head is `b5c4d6e7f890`. Alpha-5 advances it to `ca51b029df10`, adding `advisory_runs`, `advisory_rows` and nullable CPU allocation metadata. Existing GPU allocations keep their original identifiers. Installations upgrading across Alpha-4 should also verify account and institution continuity. [Alpha-4 upgrade guide](upgrade_alpha4.md)

For existing advisory trials, review the registry before enabling work. File-associated rows need independently sourced byte-to-catalogue evidence. Historic manifests remain readable. Submit a new run for a changed profile, source contract or unverified historic file association. Model-assisted contracts must list their permitted `model_columns`. Previously installed contracts without this list support rules-only operation. Ensure public catalogue access is available to the backend for download-time confirmation as well as to the worker for initial mapping.

## Check the Compose configuration

Render the same Compose files, project name, site environment and profiles used by the target installation. With Docker Compose, `config --quiet` validates the merged configuration, `config --images` lists image references, and `config --services` lists services. Keep a full render private because it can contain expanded credentials. For an image-based launch set immutable image references and use `up --no-build` after the images are available.

The advisory Compose check renders the optional profile without starting a service. Pass the same files in the same order as the installation, appending its private overlays locally. Run the applicable command in the configured project directory. Both supplied stacks read a service-level `.env` file. For an offline rehearsal, use a temporary copy of the Compose files with `.env.example` copied to `.env` there. Pass `--backend-image` with the reviewed image reference to check it against the release inventory.

```sh
python3 scripts/check_advisory_compose.py -f docker-compose.prod.yml
python3 scripts/check_advisory_compose.py -f docker-compose.yml -f docker-compose.plesk.yml
```

- The backend, Celery worker, HPC queue and enabled advisory worker must use the intended backend build. Update other enabled Python workers built from that image as well. Check the frontend and, for CPU operation, the HPC-Link gateway image independently. The standalone `hpc-link/docker-compose.deploy.yml` accepts `HPC_LINK_IMAGE` in the gateway project environment. Set it to the reviewed gateway registry digest or imported release tag for the host architecture. Confirm that `docker compose -f docker-compose.deploy.yml config --images` in the gateway directory lists that reference. An empty value preserves the existing source build.
- The backend and advisory worker need the same application database, contracts path, session storage and authorized mounted inputs. Preserve the host paths on an existing installation. Give the worker access to the private gateway network or route when offering CPU proposals.
- The backend entrypoint can apply the migration with `RUN_DB_BOOTSTRAP=1`. Set `RUN_DB_BOOTSTRAP=0` for the worker and queue services. A native installation can run `SKIP_DB_CREATE_ALL=1 flask --app app db upgrade` once against the intended database. Confirm the revision before admitting work.
- A Plesk installation uses the base Compose file, its Plesk override and any site overlays in their existing order. The gateway may have its own project and site overrides. Include the `advisory` profile when checking the final worker image, mounts, command and network. Private overrides for one service may need corresponding settings on the advisory worker. [Docker deployment guide](../docker_deployment_guide.md)

## Qualify the application

| Stage | Check on the target installation | Acceptance |
| --- | --- | --- |
| Feature off | Inspect `/api/v1/readiness` and `/api/v1/health`. Sign in, open a pre-upgrade session and exercise ordinary upload and metadata review. | Readiness reports the expected database revision. The health feature flag is false. The batch workflow proceeds without an advisory worker. |
| Verified mapping | Enable rules only. Start the optional worker and use a session manager account to run a small MSF with a registered source. Include a known good record, a mismatched value and an asset association. | The queued run advances, the evidence identifies the source, only verified profiles download, and the HPC allocation count stays unchanged. Check an input from the site's own collection and a METS/MODS positive and ambiguous primary-file case for sites using that profile. |
| Resumption and access | Restart the worker during a staging run. Replay its request key. Check that a user outside the session cannot fetch the manifest. Change an input or its bound asset and request the old artifact again. | Row checkpoints are unique, the original run ID is reused for identical input, and session access and revision checks protect downloads. A new run can process the revised input. |
| CPU proposals (optional) | Start with one qualified tier. From the hosted UI, use an authorized session owner and a named contract with approved model headers and a worksheet containing those headers. Also exercise cancellation and a compatible preclaimed reservation. | Held fields stay held. Proposals identify source columns. The gateway verifies the model and physical CPU binding. A run-owned lease reaches confirmed release. A borrowed operator reservation still runs after detaching the claim. |

The health flag describes configuration. Prove worker progress with an authenticated run that reaches a terminal state within the site's agreed observation window. Inspect the oldest queued run, incomplete allocation releases, catalogue holds, database/WAL growth and free space under ordinary traffic. A queued Slurm job can wait for capacity independently of the local mapping phase. Agree how long the site retains session evidence and backups. The recent-run list limits the displayed history, while evidence occupies storage for the lifetime of the session. [Source contracts and user workflow](advisory_intelligence.md) · [CPU provisioning and recovery](advisory_cpu_runtime.md)

## Disable or recover

To withdraw the model tier, remove it from `WEBHDP_ADVISORY_MODEL_PROFILES` on the cooperating processes. To disable the feature, set `WEBHDP_ADVISORY_ENABLED=false`. Apply environment changes by recreating the affected services with their original project and mounts. Keep the advisory worker and HPC queue available long enough to finish outstanding cleanup. Preserve the original gateway endpoint, credential and registry until every outstanding lease has been reconciled. A release without a confirmation continues to count against quota.

For a full binary rollback, put the site in maintenance, quiesce writers and confirm or reconcile outstanding scheduler operations at the original gateway. Preserve any post-upgrade changes that must survive the restore. A pre-upgrade snapshot restores the site to its capture time. Restore the verified database and session state together with the prior configuration and pinned images. Respect newer scheduler receipts during recovery so that restored queue state cannot replay an already submitted request. Dropping the new tables through a database downgrade discards advisory history. Verify sign-in, session assets, ordinary uploads, database revision and scheduler ownership before reopening the site. [Operations and setup](operations_and_setup_guide.md)
