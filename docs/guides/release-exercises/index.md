# WebHDP Alpha release exercises

These exercises show what changed from Alpha-2 through Alpha-6. Each guide gives you an input, an action and something concrete to inspect. Start with the guide that matches your task. The [release notes](https://github.com/Digital-Humanities-Jena/webhdp/blob/v0.1.0-alpha.6/RELEASE_NOTES.md) cover the full change history.

| Release | Try this first | What a successful exercise shows |
| --- | --- | --- |
| [Alpha-2](alpha2.md) | Scan a small source tree and compare its record bundles | Dependencies stay with their source model. An incomplete bundle has a visible diagnostic. |
| [Alpha-3](alpha3.md) | Prepare three synthetic photographs and select their pairs | Three source-to-derivative image mappings and three unordered pairs. |
| [Alpha-4](alpha4.md) | Run the CPU 3D tutorial with the Glazed Bowl | A prepared GLB, working glaze, source and mapped metadata, and a report about the unreadable optional map. |
| [Alpha-5](alpha5.md) | Run rules-only mapping on the Holwick Settlement worksheet | One ready local export and one hold when public catalogue evidence is reachable and the example contract is installed. |
| [Alpha-6](alpha6.md) | Compare separate and grouped deposits and verify an archive member offline | The same three source entities remain distinguishable. A collection identifier resolves to the exact member bytes. |

## Before running a check

- **On an existing site:** sign in with a normal test account and create a clean session. Ask which optional components and services are installed. Access and quotas can differ from a fresh local setup.
- **For local or CI checks:** use the dependency lock from the source checkout under test. Run `uv sync --frozen --group dev` from its root. The optional scientific runtimes and GPU components have separate prerequisites.
- **For deposit checks:** prefer the offline exercise or its fake-repository tests. A live check that needs the remote inventory should use a separate Zenodo Sandbox account and an unpublished draft. Read-only public discovery works with published examples already in Zenodo.

Expected outcomes in these guides apply to the supplied fixtures. Record any skipped profile, provider outage or unavailable service separately from a product failure. Keep the fixture version, processing options and report with each result. [Docker setup](../docker_quickstart.md) · [Site upgrade](../upgrade_alpha6.md)
