# Prepare individual or grouped drafts for 3D models

Use **Prepare a 3D model** or choose **Open Sandbox workflow** in the sample library. The exercise requires authorized **Zenodo Sandbox** access and the site's guided CPU worker. Stop after verifying the draft and inventory. [Guided workflow](https://hdp.3drepo.eu/model-publication)

## Compare the two layouts

1. Select the **Three-model batch** sample containing Glazed Bowl, Painted Floor Tile and Bronze Seal. Read its shared `metadata.csv` in the preview and verify its three source-file mappings. [Sample library](https://hdp.3drepo.eu/model-publication/samples)
2. Run the default **One draft per model** layout. Open each result and record which draft identifies its model.
3. Start a separate run with the same sample. Choose **One draft for all three models** and enter *Teaching collection*. Open its confirmed inventory and switch between the three models. Compare each model's GLB, preview and at least two exports. Check that the selected member's title and file keys match those exports.

| Layout | Expected outputs for this sample |
| --- | --- |
| Separate editions | Three Sandbox drafts. Each has a GLB, preview, five metadata exports and its own root `ro-crate-metadata.json`, for eight files per draft. |
| Grouped edition | One Sandbox draft. Its 22 files include three member-specific sets of seven files and one shared root `ro-crate-metadata.json`. The three entity identities remain distinct. |

## Apply the choice to your project

Choose separate editions when objects need independently citable editions or have different rights or access conditions. Use a group when the members share conditions and the collection is the intended unit of citation. Carry each member's catalogue identifier and exact source path through the MSF. The normal session's **Submit → Deposit layout** also supports several named groups, each with its own membership. [Group assignment and access rules](../deposit_manifests.md#choose-a-layout-in-submit)

For your own sample, upload a standalone GLB or a ZIP up to 24 MiB with an OBJ, glTF or GLB and its local dependencies. Keep relative paths intact and use the complete archive path in the MSF `filename` column when basenames repeat. Use a separate CSV or XLSX up to 1 MiB, an MSF already in the ZIP or the metadata form. [Input formats and limits](../model_publication.md#use-your-own-model)

**Done when** the result shows the planned draft identities, the confirmed inventory, and each object's own files under the correct edition. On an interrupted upload, reopen the same run, check for an existing draft in Sandbox if its creation status is uncertain, and follow the shown recovery action. [Draft retry and recovery](../model_publication.md#deployment-and-recovery)
