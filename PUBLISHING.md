# Publishing WebHDP

[WebHDP on GitHub](https://github.com/Digital-Humanities-Jena/webhdp) is the
canonical public repository. Publishing a commit and tag does not deploy
WebHDP. Use the [deployment guide](docs/docker_deployment_guide.md) and the
[Alpha-6 upgrade checklist](docs/guides/upgrade_alpha6.md) for that separate
operation.

## Review the release tree

1. Review the changes since the remote branch, including already committed but
   unpublished changes. Stage the intended files explicitly and inspect the
   staged diff, binary assets and commit messages. Scan all objects introduced
   by the push for secrets, including files removed in later commits.
2. Keep real credentials, host configuration, model weights, private
   datasets, test databases and scheduler/Zenodo receipts out of the public
   history. Check screenshots and recordings for embedded account identifiers,
   secrets and research data. Publish only cleared fixtures and media.
3. Check the European Union Public Licence v. 1.2 or later and the applicable
   [third-party notices](THIRD_PARTY_NOTICES.md). Review the redistribution
   terms for each bundled runtime, model, schema, asset and excerpt.
4. Match the release notes, citation, Python and frontend versions, lockfiles,
   runtime version and Compose defaults with the intended tag. Regenerate
   the API references after route or schema changes. Update the
   [documentation index](docs/README.md) for changed operator/user workflows.

### Review the Alpha-6 candidate

- Verify that existing Alpha-5 session databases open with their saved records,
  and that the default layout still creates one deposit per entity. Rehearse
  the grouped layout against a restored copy and inspect the record-level
  files, entity identifiers, version handling and saved settings after reload.
- Exercise local preparation, manifest package validation and exact draft
  inventory reconciliation with the test fixtures. Check archive paths,
  dependency access and the ordinary record view for legacy records. If
  running the optional Sandbox rehearsal, use approved synthetic files and
  leave the deposit unpublished.
- Check authenticated access to local draft files and anonymous access to
  the exact published edition independently. Rehearse the disabled Advisory
  Intelligence configuration and the optional gateway worker against the
  supported deployment profiles.
- Record the verified commit and image digests privately for the operator.
  Add the release date to `CITATION.cff` when the version is published.

## Verify

For the combined gate, install the locked dependencies from the candidate source directory. Use Python 3.11, uv, Node 22 LTS, npm, Git, Make and Docker Compose. The optional validator setup fetches its pinned public revision and schema into the current checkout.

```sh
uv sync --frozen --group dev
(cd frontend && npm ci && npx playwright install chromium firefox)
(cd hpc-link/frontend && npm ci)
bash scripts/setup_local_edm_validator.sh
CI=1 UV_FROZEN=1 RUN_E2E=1 VERIFY_LOCAL_EDM_VALIDATOR=1 CHECK_RELEASE_IMAGES=1 bash scripts/release_check.sh
```

On Linux the Playwright browsers also need their platform libraries. Add `--with-deps` to the browser install command on a machine where OS package installation is permitted. `RUN_DEVCONTAINER=1` adds the separate contributor container build. [Contributor onboarding](docs/development/onboarding.md)

Record whether optional runtimes passed real execution or only unit, manifest
or preflight checks. A GPU application needs a separate test of the pinned SIF,
HPC-Link runner, input staging and artifact downloads on its target cluster.
WebHDP-Link needs its worker and proxy checked end to end. Neither check should
use production credentials or publish test data. Review dependency audit
findings before making compatibility changes or publishing an affected build.

## Prepare the offline kit

From the reviewed Git checkout, use Python 3.11 or newer, Git, gzip and a Docker
engine with Buildx, Linux/amd64 build support and platform-specific image saves
(Docker API 1.48 or newer). Choose a new output directory. The packager reads the
version and source from the specified commit, labels the images with its
revision and checks the compressed and uncompressed layer digests.

```sh
python3 scripts/package_offline_release.py --revision HEAD --output ../webhdp-offline-kit
(cd ../webhdp-offline-kit && shasum -a 256 -c SHA256SUMS)
```

Add `--source-only` to prepare a source archive and checksum without Docker.
Use `sha256sum -c SHA256SUMS` to verify the manifest on Linux. Compare its digest
with the value received through a trusted channel.

The full kit includes the web backend, frontend, optional HPC-Link gateway and
Redis. The Heritage Deposit Manifest reference implementation is already in the
backend image. Metadata preparation and local file review can run offline.
Zenodo publishing and anonymous Zenodo discovery require network access.
Optional model weights, renderer images and cluster runtimes have their own
installation requirements. Rebuilding source may yield different images as
operating-system package repositories change. [Local installation](docs/guides/docker_quickstart.md)

## Publish the verified commit

Check access and the target branch's protection rules. When publication is
authorized, create an annotated tag on the verified commit after the checks
pass. For the canonical GitHub remote named `origin`, when direct pushes to
`main` are allowed, set `release_tag` to the approved release version:

```sh
git tag -a "$release_tag" -m "WebHDP $release_tag"
git push --atomic origin HEAD:refs/heads/main "refs/tags/$release_tag"
```

Use the repository's protected branch workflow if direct push is disallowed.
Tag the verified merged commit there. Confirm the remote branch and tag point
to the intended commit and read the CI results. Publish to any mirrors only
under that mirror's release policy.
