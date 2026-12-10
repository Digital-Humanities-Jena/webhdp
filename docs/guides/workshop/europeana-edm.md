# Review 3D metadata for Europeana

Use the Europeana Data Model (EDM) to describe a cultural heritage object, the digital media that represent it and the provider's aggregation. This exercise runs a sample mapping in WebHDP with a verified account. It uses no Zenodo credential or reservation and creates no deposit. [Europeana EDM documentation](https://pro.europeana.eu/index.php/page/edm-documentation)

## Test one catalogue row

1. Download the Holwick Settlement assets ZIP and the separate `europeana-msf.csv`. The two rows describe the fieldwork model and its preview image. The original assets are by Altogether Archaeology under CC BY 4.0. Choose **Batch upload with spreadsheet** in **Uploads**, use the ZIP and the separate CSV, then complete the spreadsheet and file checks until you reach **Linked Metadata**. [Download the assets ZIP](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/v0.1.0-alpha.6/examples/advisory/holwick-assets.zip) · [Download the exercise CSV](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/main/examples/advisory/europeana-msf.csv) · [Asset attribution](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/examples/advisory/README.md) · [Upload](https://hdp.3drepo.eu/workflow/upload)
2. Keep the standard EDM template. In **LOD-Mapper**, select **EDM-XML**, then choose the first row in **Preview record**. WebHDP selects **3D** from the source file. Map **Title**, **Description** and **Creator** to the corresponding worksheet columns, check the rights against the source, then click **Test Mapping**.
3. Expect the title *Holwick Settlement* and `edm:type` of `3D`. Review the field origins, adjustments and warnings. Open **Local EDM validator checks** for the step results when the configured validator returns them. Open **Generated document**, then use **Download sample XML** and **Download validation report** to keep both outputs.
4. Choose the second row in **Preview record**. WebHDP switches to **Image**. Map the same three fields for that modality and retest. Expect *Holwick Settlement (preview image)*, source `thumb3.jpeg` and `edm:type` of `IMAGE`. **EDM sample checks passed** applies to the selected row. The generated sample uses an example deposit URL. Check actual media URLs, rights and record links before delivery.

With the managed validator enabled, both rows should pass the XML, schema, basic business and stand-alone Metis checks. The short model description can trigger a warning while those checks still pass. Use the result to distinguish an opportunity to improve the catalogue from an error that blocks validation.

| What to inspect | How to tell it is right |
| --- | --- |
| `edm:ProvidedCHO` | It describes the intended object. Check its title, description, identifiers and `edm:type` against the catalogue and intended modality. |
| `edm:WebResource` | Each resource describes the media it identifies, for example a model, a supported viewer or a still preview. Check that the selected object's references agree with the source mapping. |
| `ore:Aggregation` | The aggregation connects the object with the correct provider, rights and media references. For a live submission, use distinct URLs for the contextual page, appropriate primary media and preview. |

If the validator is unavailable, the preview can still help you inspect mappings. Save the result for diagnosis and rerun validation after the site restores the service. Resolve and retest blocking errors before handing off the export. An operator can check the pinned EDM schema and validator build separately. [Local validator guide](../local_edm_validator.md)

## Check deliverable media and hand off to your aggregator

Open the public Holwick Settlement edition to see what real model and preview links look like in a signed-out browser. For a rehearsal with staged attachments, use the Sandbox draft exercise, open each member's EDM XML and compare it with its prepared GLB and preview. For a real handoff, test the intended published edition and use an aggregator-approved profile. [Public Holwick edition](https://hdp.3drepo.eu/p/records/zenodo/10344936) · [Sandbox draft exercise](3d-sandbox-drafts.md)

1. Check that `edm:isShownAt` opens the object in context and `edm:object` identifies an accessible, suitable 2D preview. For higher content tiers, check the partner's requirement for a supported embeddable 3D viewer and any separate direct media link. Verify playback from the partner's actual domain with the viewer operator's approval. [Providing 3D content in EDM](https://europeana.atlassian.net/wiki/spaces/EF/pages/3255468048/Providing%2B3D%2Bcontent%2Bin%2BEDM%2Bguidelines) · [3D tiers and publishing requirements](https://europeana.atlassian.net/wiki/spaces/EF/pages/2365227031/Publishing%2Bguide%2Bfor%2B3D%2Bcontent)
2. Verify each rights statement against the media and your institution's terms. Check the provider's exact name and the identifiers the aggregator expects. For a grouped edition, retain each object's identity and verify that each EDM document describes its own member. [Europeana Publishing Framework](https://pro.europeana.eu/post/publishing-framework)
3. Include the approved EDM XML, validation evidence, catalogue identifiers and landing, media and preview URLs in the handoff. WebHDP validates the export locally. Your aggregator reviews the delivered URLs, rights and content tier and handles ingestion.

**Done when** the sample agrees with its source row, you can explain its validation outcome, and you can identify the additional checks needed before live delivery.
