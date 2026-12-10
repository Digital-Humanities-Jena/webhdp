# Alpha-4 exercises for accounts, 3D practice and operations

Alpha-4 added verified account setup with workspace requests and invitations, a replayable 3D practice flow, clearer storage and compute quotas, and resilient HPC queue and connected application flows. It also checked that saved component and pipeline versions survive upgrades. [Release notes](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/RELEASE_NOTES.md#010-alpha4---2026-11-19)

## Try a real 3D repair without an external deposit

1. Sign in with a verified test account and open the **3D tutorial**.
2. Choose **Glazed Bowl** from the bundled sample library. Review the Metadata Source File (MSF) and start the practice run. This uses the site's CPU worker.
3. Compare the source and result. The sample retains a usable glaze texture and has a deliberately truncated optional detail image. Expect the glaze reference to be relinked and the unreadable detail map to be omitted. Review the actions in the report.
4. Download the prepared GLB, preview image, original CSV and mapped metadata JSON. Open the GLB and compare the title and original file name against the worksheet. The practice artifacts stay on the WebHDP site.

Try **Painted Floor Tile** for a glTF with external geometry and a filename typo, **Bronze Seal** for a genuinely absent texture with an existing material fallback, or **Terracotta Vessel** for an intact nested dependency tree. [3D tutorial and result files](../model_publication.md#practise-with-the-3d-tutorial) · [Synthetic CC0 sample inventory](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/datasets/quick-publication/README.md)

## Check the user and operator changes

| Exercise | Input and expected result |
| --- | --- |
| Verify a new account | Use a mailbox you control and complete verification before choosing a password. Account setup distinguishes Sandbox and Production settings. A new personal session belongs to your account. |
| Request a workspace and accept an invitation | Use two consenting test accounts with separate verified emails. Once an operator approves a test workspace, it begins private with the requester as Owner. An invitation grants only its configured role after acceptance by the addressed account. |
| Inspect usage and recovery | Review **Account → Usage and limits** before and after a small upload or practice run. Reload an in-progress operation and verify that it retains its original identity. If the site denies a request at its quota, wait for the existing work or use the provided cancellation action. |
| Reuse an existing reservation | With a grant, claim the slot for the correct session, review its readiness and detach after retrieving results. Use the queue and Slurm state together when the site shows a pending request. |
| Check an upgrade | On a restored staging copy, open a saved pipeline and inspect its version and bindings. Compare the installed component identities and the recognized Europeana validator status before using the upgraded site for new work. |

For an optional remote draft or three-model walkthrough, select Sandbox explicitly. Later versions add deposit manifests and grouped layout to the same walkthrough. [Account and usage guide](../account_usage.md) · [Workspace permissions](../../workflows/institutions-credentials-governance.md) · [Alpha-4 upgrade checklist](../upgrade_alpha4.md)

The deterministic local checks use a test database and a configured test mail transport.

```sh
uv run --frozen pytest -q tests/test_auth_routes.py tests/test_institution_invitations.py \
  tests/test_account_upload_quota.py tests/test_model_publication_queue.py
```

[All release exercises](index.md)
