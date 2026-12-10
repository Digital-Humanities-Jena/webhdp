# Alpha-6 exercises for deposit layouts and archived files

Alpha-6 gives a session individual or grouped deposits, per-entity metadata and representation views, a Heritage Deposit Manifest (HDM) for each managed deposit, and a Collection Index when there is an authoritative mapping to archive members. Local project format `webhdp-local-3` retains layout, entity identities and file assignments. [Release notes](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/RELEASE_NOTES.md#010-alpha6---2026-12-02) · [Deposit workflow](../deposit_manifests.md)

## Compare individual and grouped drafts

Use the [guided three-model sample](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/v0.1.0-alpha.6/datasets/quick-publication/three-model-batch.zip) from the **Prepare a 3D model** Sandbox workflow. The automated test below exercises both layouts against a simulated repository and replays an interrupted grouped upload. For an authorized remote rehearsal use a Sandbox key and separate unpublished runs.

1. Select the three-model sample with the default **One deposit per entity** layout. Record the three entities and their independent draft identities.
2. Start a separate exercise with the same sample. Choose the grouped layout and set its title to “Teaching collection.” In the results, open the combined draft and inspect the three member entities, local staged files and verified inventory.
3. Compare JSON-LD or METS/MODS exports for two members. Check that the selected record, model and preview are the intended member's files. Verify inventory status for the group and find its root `ro-crate-metadata.json`.

| Layout | Expected outputs for this sample |
| --- | --- |
| Individual | Three deposits. Each contains eight files, including its own GLB, preview, five metadata formats and root manifest. |
| Grouped | One deposit with the chosen title, three distinct entity identities and 22 files: three members' GLBs, previews and five per-member metadata exports plus the root manifest. |
| Grouped retry | The simulated transfer stops after five uploads. Resuming the operation reuses its draft and finishes the 22-file inventory. |

A group requires compatible rights and access conditions for all its members. Use separate deposits for incompatible access. The ordinary **Submit** workflow can also partition a selection into multiple named groups. Its per-entity title and catalogue ID remain distinct from the containing edition's title and identity. [Guided workflow](../model_publication.md) · [Named groups and retry rules](../deposit_manifests.md)

## Resolve an audio file from a shared archive offline

Build a small package from two synthetic entities. The generated ZIP holds a quarter-second PCM WAV and a text observation. Both have explicit collection identifiers. This exercise runs the same package builder and HDM reader used by WebHDP, without a session or repository call.

```sh
workspace=$(mktemp -d)
uv run --frozen python -m examples.release_exercises.build_fixtures deposit "$workspace/deposit"
uv run --frozen hdm verify "$workspace/deposit"
uv run --frozen hdm show "$workspace/deposit/ro-crate-metadata.json"
uv run --frozen hdm collection lookup "$workspace/deposit" hdm-collection-index.jsonl \
  https://example.org/webhdp/exercise TONE-001 --output "$workspace/selected.wav"
```

Expected package files are `collection.zip`, `hdm-collection-index.jsonl` and `ro-crate-metadata.json`. Verification reports two physical payload files, two verified members and one complete archive. `TONE-001` resolves to `audio/tone.wav` and writes 4,044 bytes with SHA-256 `09e9f518674da82cd0a3c49ee5de8bf3f488289eb0a3d4f5f02d949266bcd8d3`. `NOTE-001` resolves to `notes/observation.txt`. A lookup for a missing ID fails. An altered copy of the carrier fails the package verification. [Fixture generator](https://github.com/Digital-Humanities-Jena/webhdp/blob/main/examples/release_exercises/build_fixtures.py)

To see public discovery, open the [published HDM reference edition](https://zenodo.org/records/24748435) by its exact edition ID. When a member link is unavailable, download its archive and use the member path shown in the representation panel. The [older OMARO edition](https://zenodo.org/records/21442777) remains accessible through the ordinary listing.

```sh
uv run --frozen pytest -q tests/test_guided_group_deposit.py tests/test_deposit_layout.py \
  tests/test_hdm_deposit.py tests/test_deposit_manifest_discovery.py
```

The local tests exercise fake repository transfers, private file access, and read-only public discovery with a saved inventory. [All release exercises](index.md) · [Alpha-6 upgrade guide](../upgrade_alpha6.md)
