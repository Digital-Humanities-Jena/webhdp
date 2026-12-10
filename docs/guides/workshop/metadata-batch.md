# Check and map a catalogue batch

Use this workflow when a catalogue spreadsheet describes several local files. The ordinary spreadsheet and source-file checks work with a verified WebHDP account and no Zenodo credential. Optional Advisory Intelligence adds evidence-backed mapping for site-approved worksheet contracts.

## Review the spreadsheet-to-file match

1. Download **Three-model batch** and extract its `metadata.csv` to a separate file. Open **Uploads → Batch upload with spreadsheet**. Select the original ZIP and attach the extracted CSV as the Metadata Source File (MSF). Check the filename header and that all three rows use exact relative paths, including `painted-floor-tile/tile/tile.gltf`. [Sample library](https://hdp.3drepo.eu/model-publication/samples) · [Upload](https://hdp.3drepo.eu/workflow/upload)
2. Select **Validate MSF** and review the match counts. Correct ambiguous filenames or missing values and save any duplicate or version decision. Choose **Scan & Continue**, then **Continue to File Review** in **MSF Analysis**. If the analysis offers **Start Scan & Continue**, use that action.
3. In **Review Files**, inspect the intended sources, select the bundles you want and choose **Continue to Metadata**. After checking **Submission Metadata**, use **Save & Continue** to reach **Linked Metadata**.
4. Pick a format and select a row in **Preview record**. WebHDP infers the modality from the row's source file and asks you to resolve any mismatch before generating a sample. Use **Test Mapping** on more than one row and compare the title, source path and field origins. For EDM, continue with the [Europeana exercise](europeana-edm.md). [Full MSF QA workflow](../end_to_end_user_guide.md#step-2-msf-qa-batch-only)

Expect the three rows to point to different model files and their corresponding object bundles. The sample intentionally includes texture problems. Verify a repeated-basename case using full relative paths, or try a deliberately missing dependency from the release fixtures to see its diagnostic. [Source-integrity exercises](../release-exercises/alpha2.md)

Each test covers one row. EDM, IIIF, CIDOC-CRM, JSON-LD and METS/MODS previews use example record URLs. The Zenodo metadata preview checks the payload locally.

Review the provenance for `License` or `Licence`, `Access Right`, `Embargo Date`, `Access Conditions`, `Publication Date` and `Creation Date` when you supply those spreadsheet headings. WebHDP keeps the creation and publication dates separate. When the licence or access right is absent and WebHDP supplies a value, the preview identifies it as a default. Correct any invalid or past embargo date before submission.

## Try optional verified mapping

If Advisory Intelligence and its sample contract are available, use a fresh session with the Holwick Settlement sample. Upload `holwick-assets.zip` and the separate `catalogue.csv`. This worksheet uses a file path and public catalogue reference as evidence inputs. [Holwick sample files](https://github.com/Digital-Humanities-Jena/webhdp/tree/v0.1.0-alpha.6/examples/advisory)

1. In **Linked Metadata**, choose **Open advisory mapping → Published Zenodo datasets → Verified rules only → Zenodo Metadata**. Start mapping and open the completed run.
2. Compare the row linked to public record `10344936` with the unresolved row. The former should be ready while the public evidence is reachable and matches. Its JSON should contain *Holwick Settlement*. The unresolved row should be held with a recorded reason. Save the run's JSON Lines evidence. An **Unregistered worksheet** or the offline example holds both rows.
3. Keep the normal mapping exercise as the fallback when the optional panel is unavailable. CPU suggestions require an enabled profile, owner consent and a lease. An unverified suggestion stays in the evidence and cannot produce an export on its own. If public source evidence changes, run the verified mapping again before downloading a current export. [Advisory walkthrough and recovery](../advisory_intelligence.md#try-the-included-worksheet) · [Optional CPU exercise](../release-exercises/alpha5.md#try-one-cpu-proposal-with-synthetic-data)

**Done when** you can trace the selected files to their spreadsheet rows and explain which checks succeeded or need attention. Both routes can finish at review without submitting to a repository.
