# Alpha-2 exercises for source integrity and model derivatives

Alpha-2 added source-isolated processing for nested models, Mesh Optimization and 3D Georeferencing pipelines, stronger archive preflight and draft recovery, equivalent CIDOC CRM RDF/XML and JSON-LD, and optional email two-factor authentication. [Release notes](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/RELEASE_NOTES.md#010-alpha2---2026-09-26)

## Check source bundles locally

Run the public scanner fixture checks from a development checkout:

```sh
uv run --frozen pytest -q tests/test_workflow_fixtures_manifest.py tests/test_golden_workflow.py
```

Inspect the [fixture manifest](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/test_data/workflow_fixtures/manifest.json) and compare these cases:

| Input | Expected result |
| --- | --- |
| `dependency_gltf_external`, a glTF with a separate binary buffer and image | The primary model and its supporting files are assigned to their bundle. |
| `dependency_obj_textures_archive`, an OBJ/MTL and a texture ZIP | The bundle identifies the model, material and texture dependency. |
| `subdirectory_records`, multiple record directories | The scanner preserves separate records and their members. |
| `negative_missing_obj_mtl`, a model with a missing material library | The record has a diagnostic for an unresolved dependency. |

Use the scanner settings in the fixture manifest. In a release rehearsal, compare the primary source names and hashes before and after processing. In the session record, keep generated preview files and validation reports associated with the right source. WebHDP's native input binding `record_source_files` keeps each record's source paths separate. [Fixture inventory](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/test_data/workflow_fixtures/README.md) · [Golden sample workflow](../../development/golden_workflow.md)

## Try a model pipeline when the runtime is present

| Pipeline | Input | Evidence to inspect |
| --- | --- | --- |
| **Mesh Optimization & Preview** | One static GLB from the [Mesh Optimizer validation corpus](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/external_code/mesh_optimizer/validation/README.md) | The original's digest is unchanged. The derivative, optimization report and five previews belong to the right record. A supported static model has valid geometry, while the animated `BoxAnimated` negative case is rejected. |
| **3D Georeferencing & Preview** | A known model and its matching synthetic reference GeoTIFF from the [3DGeoRef fixture generator](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/external_code/georeferencer/validation/fixtures.py) | The coordinate report identifies the reference and transform, the overlay shows the alignment, and the placed GLB and previews are available. An unrelated reference fails without a derived model. |

For either case, check installation and preflight first. Choose the installed pinned HPC profile on a site that has qualified it, then use a clean session. The georeferencing test measures performance against a supplied orthophoto. The sample does not establish an absolute elevation. [Mesh Optimizer](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/external_code/mesh_optimizer/README.md) · [3DGeoRef setup and validation](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/external_code/georeferencer/README.md)

## Check metadata and recovery

- Keep a draft-only setting whose repository credentials point at Sandbox if testing remote write recovery. Reopening or resuming the same operation should reuse its draft and retain the correct record-to-file mapping. Use the existing operation state after a lost response. [Recovery recipes](../common-workflow-recipes.md)
- Inspect EDM XSD results and metadata provenance separately from readiness for publication. For CIDOC CRM, compare the RDF graph with the JSON-LD graph. The core profile describes the digital dataset. [Metadata validation and representation](../../lod-generation-reliability.md)
- With email two-factor authentication enabled on a test account, sign in through the code step and check the account's recovery controls. Use the verified account flow and avoid sharing codes in test results. [Account security](../security_and_credentials.md)

[All release exercises](index.md)
