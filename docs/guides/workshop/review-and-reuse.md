# Find files and review a deposit

Use the public route to find a representation or the signed-in route to review your own session. For an existing edition, begin with its exact record ID so a later revision does not silently change the files you are comparing.

## Find a public representation

1. Open the public HDM reference edition, record `24748435`, in a signed-out browser. In the representations panel, find a specification or distribution and identify its entry file and dependencies. The edition's root descriptor is `ro-crate-metadata.json` and defines eight representations. [WebHDP edition page](https://hdp.3drepo.eu/p/records/zenodo/24748435) · [Exact Zenodo edition](https://zenodo.org/records/24748435)
2. If the representation is an archive member, follow the member link when it is offered. If that link is unavailable, download the carrier ZIP and use the exact member path shown in WebHDP. The **Record files** section shows the public file inventory for older editions such as OMARO, which lacks a root HDM manifest. If the provider restricts files, follow the record link to check its access conditions. [Older edition in WebHDP](https://hdp.3drepo.eu/p/records/zenodo/21442777) · [Older edition in Zenodo](https://zenodo.org/records/21442777)
3. To verify checksums or perform an indexed catalogue lookup, retain the root descriptor and original filenames. Use the offline release exercise to resolve `TONE-001` to `audio/tone.wav` and verify the resulting WAV against its expected digest. [Offline archive exercise](../release-exercises/alpha6.md#resolve-an-audio-file-from-a-shared-archive-offline) · [Verify a downloaded deposit](../deposit_manifests.md#read-an-edition-outside-webhdp)

## Review a private session or hand it to a colleague

1. Use the [guided Sandbox result](3d-sandbox-drafts.md) to compare inventory and members. For an ordinary WebHDP session, open its **Records** list and go to the desired record. Review source files, generated assets, publication state and each member's separate exports inside a grouped edition.
2. For an ordinary processed session, open its provenance report and trace a file from its source and process step to its generated artifact. When a session is shared with its institution, authorized viewers can download a sanitized `.hdpc` for colleague review. A personal session owner can download the original project for private use. Use the import workflow to review the resulting session and compare its layout, entity identifiers and file assignments. [Sessions, records and provenance](../../workflows/sessions-records-provenance.md) · [Deposit layout rules](../deposit_manifests.md)

**Done when** you can name the exact edition and representation you used or identify the staged member and trace two of its outputs to the right source. Use the repository's public view for published files and your authorized WebHDP session for private drafts.
