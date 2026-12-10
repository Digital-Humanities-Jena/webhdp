# Repair and package a 3D model

Try a small textured object before preparing your own scan, mesh or research model. This exercise needs a verified WebHDP account and the site's CPU worker. The source and outputs stay in your WebHDP practice workspace.

1. Open the **3D tutorial** and select **Glazed Bowl**, or choose **Run CPU tutorial** on the Glazed Bowl card in the public sample library. The source is an OBJ with a material file, a usable glaze texture in a different folder and a truncated detail image. Open the Metadata Source File (MSF) and follow its filename to the source object. [3D tutorial](https://hdp.3drepo.eu/tutorial/3d) · [Public sample library](https://hdp.3drepo.eu/model-publication/samples)
2. Start the practice run. Reopen it from **Submissions → 3D tutorial runs** if you leave the page. Use **Check now** if reconnecting to the run is interrupted. In the texture report, look for the relinked glaze and the omission of the unreadable detail map.
3. Download the self-contained GLB, sample illustration, source CSV, mapped metadata JSON and root `ro-crate-metadata.json`. Open the GLB in a 3D viewer to check that it retains a visible glaze when loaded without the source folder. In the mapped JSON, check that the title and source identity agree with the worksheet.

| Try next | What the result should show |
| --- | --- |
| **Painted Floor Tile**, glTF with external geometry and a filename typo | The usable tile texture is relinked from the unambiguous filename match. |
| **Bronze Seal**, OBJ with an absent texture | The missing texture is reported and the existing bronze material colour remains available. |
| **Terracotta Vessel**, nested OBJ with intact dependencies | The usable original materials and textures are available in the packaged GLB. |

**Done when** you have inspected the GLB, repair report and source-to-metadata mapping and can find the staged files in the manifest. Download the files during the session. Finished tutorial files expire after 48 hours. If a job is queued, keep its existing run open and inspect the public source package in the meantime. [Tutorial and limits](../model_publication.md#practise-with-the-3d-tutorial)

For your own model or a comparison of how several models are deposited, move on to [Prepare individual or grouped drafts](3d-sandbox-drafts.md).
