# Holwick Settlement batch example

Upload `holwick-assets.zip` and `catalogue.csv` together in **Batch upload with spreadsheet**. An operator can register `contracts.json` to verify the source dataset. The guide covers setup, the two expected row outcomes and how to repeat the example offline. [Advisory Intelligence guide](../../docs/guides/advisory_intelligence.md)

The archive contains two unmodified files from *Holwick Settlement* by Altogether Archaeology, from the 2017 fieldwork in Holwick. The dataset credits `@jost_hobic` of Cotswold Archaeology and `@M_J_Gill` of Avon Valley Archaeology Society for 3D processing. The model was originally published on Sketchfab and the deposited files were distributed through Objaverse 1.0. The archive wrapper and the two-row exercise were prepared for WebHDP. The original model and its thumbnail are licensed under Creative Commons Attribution 4.0 International. [Original model](https://sketchfab.com/3d-models/holwick-settlement-1d65078a5ea44d3980ad3b7ce140cfbb) · [Zenodo dataset](https://doi.org/10.5281/zenodo.10344936) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

Both archive entries were checked against the file sizes and MD5 checksums published for Zenodo record `10344936`. The registry contains the SHA-256 digests computed from those downloaded bytes. The sample worksheet deliberately gives the thumbnail an unresolved source ID to demonstrate a held row. The GLB row can reconstruct the metadata of the original dataset, including its recorded licence. [Published file inventory](https://zenodo.org/api/records/10344936)

| Original attachment | Bytes | Provider MD5 | SHA-256 |
| --- | ---: | --- | --- |
| [1d65078a5ea44d3980ad3b7ce140cfbb.glb](https://zenodo.org/api/records/10344936/files/1d65078a5ea44d3980ad3b7ce140cfbb.glb/content) | 2,496,832 | `462d214e2463b482c0874998ee5fb00e` | `b5a0eee1982ef6e38091bd6f1a1e64789dde8638b2c23125ff4c6727af8f2484` |
| [thumb3.jpeg](https://zenodo.org/api/records/10344936/files/thumb3.jpeg/content) | 1,138 | `e525572d28147a93b2f3aa8f834c33fa` | `a0589d8515c586808985814fc1d0fe1c4b0d2ba3c2eadd69c3084ad3d2b3d946` |

To check the archive locally, run `shasum -a 256 examples/advisory/holwick-assets.zip`. The expected digest is `b554237beb7ccc761bf134f4e288f9ed2020f010e60baae4ac76e269f3b56a23`.

For the [Europeana workshop exercise](../../docs/guides/workshop/europeana-edm.md), pair the same archive with [europeana-msf.csv](europeana-msf.csv). Its separate model and image rows test the EDM mapping preview for two modalities using the original creator credit and licence.
