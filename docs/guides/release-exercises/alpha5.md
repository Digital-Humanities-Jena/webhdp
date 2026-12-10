# Alpha-5 exercises for advisory metadata and validation

Alpha-5 added optional Advisory Intelligence for batch metadata, IIIF Presentation 4 release-candidate exports, a pinned July 2026 EDM validation profile and an offline installation kit. The rules path needs no model or HPC allocation. Optional CPU suggestions have a separate setup and consent step. [Release notes](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/RELEASE_NOTES.md#010-alpha5---2026-12-01)

## Map the Holwick Settlement worksheet with verified rules

Use [the two-row worksheet and matched assets](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/examples/advisory/README.md). The first row deliberately uses the known public record `10344936`. The second supplies an unresolved record identifier. Ask the operator whether the feature and the **Published Zenodo datasets** example contract are configured on the site.

1. Upload `holwick-assets.zip` and `catalogue.csv` using **Batch upload with spreadsheet**. Use the storage available to your account and confirm the filename header matches the ZIP. Wait for the session to finish scanning.
2. In **Linked Metadata**, open **Open advisory mapping**. Select **Published Zenodo datasets**, **Verified rules only**, and **Zenodo Metadata**. Start mapping and open the run when it completes.
3. Inspect the held row's reason. Download the ready row's JSON, if available, and the run-wide JSON Lines evidence. This workflow reads public source evidence and produces files in WebHDP. [Detailed worksheet walkthrough](../advisory_intelligence.md#try-the-included-worksheet)

| Scenario | Expected result |
| --- | --- |
| Example contract and public source reachable | The model row is ready. The downloaded metadata has the title `Holwick Settlement`. The other row stays held. The evidence manifest contains a run summary and two row entries. |
| Same ZIP and worksheet with **Unregistered worksheet** or a configured offline fixture | Both rows are held. Both have reasons in the evidence manifest. |
| Feature switched off | The normal batch upload continues to work. The advisory panel is hidden and the advisory run endpoint is unavailable. |
| Evidence or source changes after a run | A previously ready download can be blocked. Keep its saved evidence and run the verified mapping again with the current source and contract. |

## Try the standards and optional CPU path separately

- For IIIF, use an ordinary, supported model or image fixture. Inspect the generated manifest structure against the profile and verify the representation links. A 3D model is placed in a Scene, an image on a Canvas and timed audio on a Timeline. Timed video is attached to a Canvas. [IIIF and export diagnostics](../../lod-generation-reliability.md)
- For EDM, confirm that your site's local validator reports the installed schema and build. Generate an EDM export and review the report for the matching verification context. [Local validator setup and smoke test](../local_edm_validator.md)
- For CPU suggestions, use a site-approved worksheet contract, an opted-in owner session and an enabled E4B or 26B profile. Inspect which exact columns may reach the CPU worker. Expect a proposal or a review outcome in evidence. A proposal alone does not create an export. An unavailable inference lease leaves the verified local results available. [CPU provisioning and recovery](../advisory_cpu_runtime.md)
- For offline setup, use the matching Linux/amd64 bundle and follow its checksum and loopback instructions. Expect local workflow and artifact access. Choose the unregistered worksheet for a predictable offline mapping exercise. [Offline installation](../docker_quickstart.md#1-start-from-the-offline-release-kit)

### Try one CPU proposal with synthetic data

```sh
workspace=$(mktemp -d)
uv run --frozen python -m examples.release_exercises.build_fixtures advisory-proposal "$workspace/proposal"
```

Upload `proposal-assets.zip` and `proposal-catalogue.csv` in a new batch. Use the **Collection column suggestions** contract from the example registry and choose **CIDOC CRM** and an enabled E4B profile as the session owner. The identifier policy permits only the `Accession` column for the preferred identifier. The run can suggest a permitted source column or leave the field for review. The evidence should keep the row unverified and provide no CIDOC CRM export. **Internal note** is outside the configured model input columns. A run with an unavailable lease can still return the local evidence. [Example registry](https://github.com/Digital-Humanities-Jena/webhdp/blob/main/examples/advisory/contracts.json)

```sh
uv run --frozen pytest -q tests/test_advisory_example.py tests/test_iiif_v4_validation.py
```

The automated advisory example uses a fixed public provider response and verifies the upload, rules worker, evidence and artifact access without network or Zenodo writes.

[All release exercises](index.md) · [Alpha-5 upgrade guide](../upgrade_alpha5.md)
