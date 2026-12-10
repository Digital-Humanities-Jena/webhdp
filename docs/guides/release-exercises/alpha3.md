# Alpha-3 exercises for components and saved runs

Alpha-3 introduced the extended component catalogue, VRCity reconstruction adapters, the HMSM Studio components, WebHDP-Link, named GPU reservations and explicit recovery of existing run identities. Several stages use scientific dependencies that an ordinary WebHDP installation does not include. [Release notes](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/RELEASE_NOTES.md#010-alpha3---2026-11-17)

## Prepare one scene and check its file handoff

Generate a scene ZIP with three PNGs. Each path ends in `view.png`, so the exercise checks whether the stage preserves source identity across repeated basenames.

```sh
workspace=$(mktemp -d)
uv run --frozen python -m examples.release_exercises.build_fixtures photo-scene "$workspace/scene"
```

1. Upload `three-views.zip` using **Direct file upload**. This keeps the ZIP intact. Open **Historic Image Preparation** in Playground and use the uploaded ZIP as its input.
2. Open the prepared bundle and its `dataset.json`. Check for three unique prepared JPEG names and a map identifying `left/view.png`, `centre/view.png` and `right/view.png` and their checksums.
3. Use the prepared ZIP as the input for **Historic Image Pair Selection**. With exhaustive pairing, expect three unique unordered pairs and no isolated images. Match the names in `pairs.txt` to the prepared archive.
4. With an installed CPU image and access to Pipeline Constructor, preflight the two-step `historic_prepare_pairs` recipe on the original ZIP. Its artifact binding should pass the prepared output into the pair stage. The optional HPC recipe uses the installed SIF for the same preparation and pairing contract.

The synthetic images demonstrate data preparation and pair selection. For scientific geometry, use an overlapping scene with documented provenance. [Historic reconstruction and its data layouts](../historic_reconstruction.md) · [VRCity research runtimes](../historic_reconstruction_research.md) · [Fixture generator](https://github.com/Digital-Humanities-Jena/webhdp/blob/main/examples/release_exercises/build_fixtures.py)

## Other Alpha-3 starting points

| What to try | Input and expected result |
| --- | --- |
| Published metadata and geometry components | Choose a small textured OBJ or GLB from the [Community Component guide](../zenodo_community_components.md#input-layouts-and-interpretation). Compare the reported model/material information and any derived GLB with the source files. |
| HMSM Studio | Use the [instructional roll scan](../hmsm_components.md#try-the-scan-in-playground). Download `result.mid`, `result.json` and `worker-bundle.zip`. Look for pitches 60, 64, 67, 64, 60, 55 and 48 in scan order. |
| Shared GPU allocation | With a named grant, attach the held Slurm job to your session. Run one bounded component, check its downloaded outputs, then release the claim. An externally held job can remain active for another authorized claim. [Reservation procedure](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/docs/guides/prereserved_gpu_demo.md) |
| WebHDP-Link | Follow the local photo-lab preview with its supplied synthetic data and registered client. Check the consent/pipeline selection, persisted request identity and authorized artifact download. [Connected application setup](../webhdp_link.md) |
| Recovery after a lost response | Reconnect to the same session and submitted run. Check the existing operation identity before starting another run. Previously produced artifacts remain distinct from original sources. [Recovery recipes](../common-workflow-recipes.md) |

The source checkout includes offline registration, pin and readiness checks. The Docker-dependent test only runs when its optional image and test flag are supplied.

```sh
uv run --frozen pytest -q tests/test_historic_reconstruction_integration.py tests/test_workflow_recovery_regressions.py
```

[All release exercises](index.md) · [Alpha-3 upgrade guide](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/docs/guides/upgrade_alpha3.md)
