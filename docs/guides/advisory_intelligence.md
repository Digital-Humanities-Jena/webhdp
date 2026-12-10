# Advisory Intelligence for batch metadata

Advisory Intelligence processes a session's selected metadata source file (MSF) unattended. In the batch **Linked Metadata** step, select a registered import contract and one or more output profiles, then start a run. The default processing mode consults the configured public catalogues and requires no HPC account. Processing continues after closing the browser. Each entry shows verified values, optional omissions and held fields, with the reason and source evidence. A row can produce a file for one profile while another profile stays on hold.

A completed run provides individual local metadata files and a downloadable JSON Lines evidence manifest. Existing MSF mappings, project metadata and publication actions stay under their existing workflow controls. A proposal identifies a worksheet column or returns `REVIEW`. The site contract controls which columns may reach the CPU worker and which can supply a suggestion for a restricted target. Only the deterministic mapper can generate an artifact. Sites with unfamiliar data can start with **Unregistered worksheet** to see which fields require a source contract.

## Run a batch

1. Open a mutable batch session and select its MSF. For a workbook with multiple sheets, save the sheet selection. Check that the source ID and filename headers match the installed contract and the actual assets.
2. In **Linked Metadata**, select **Open advisory mapping**. Choose the **Source contract**, **Verified rules only**, and the required **Target standards**. Select **Start local mapping**. An existing active run for the session appears in **Run history**.
3. Watch **Coverage across the run**. **Ready** means all fields required by the local profile passed its checks. **Partial** means the mapper verified some fields and held the output. **Held** means the entry lacks the evidence needed for that profile. Optional fields can be omitted from a ready output.
4. Open an entry to inspect the profile version, mapped value, provider record and reason for each hold. Download the artifact for a ready profile after the run completes. **Download evidence manifest** records the terminal run, including incomplete rows and optional proposals. A completed batch can include held entries.

## Try the included worksheet

The example pairs a 3D model and its thumbnail with a two-row worksheet. Both files belong to Altogether Archaeology’s *Holwick Settlement* dataset. The example registry independently links each file’s SHA-256 to the published deposit. The example requires a WebHDP account and session storage. An available public Zenodo connection is sufficient for the ready outcome. [Asset ZIP](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/main/examples/advisory/holwick-assets.zip) · [Worksheet CSV](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/main/examples/advisory/catalogue.csv) · [Source contract](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/main/examples/advisory/contracts.json) · [Attribution and checksums](https://github.com/Digital-Humanities-Jena/webhdp/blob/main/examples/advisory/README.md)

1. Complete WebHDP setup and enable the advisory worker as described below. In a fresh local Docker installation set `WEBHDP_ADVISORY_CONTRACTS_FILE=/app/examples/advisory/contracts.json` in the generated `.env` and recreate the backend and worker with the same Compose command. The sample comes with the image and source archive. For native installations use the absolute path to the same JSON file. If the site already has a registry, merge the example entry. The example contract permits public record reads and authorizes zero columns for model use.
2. In the upload workflow, choose **Batch upload with spreadsheet** and use server storage for this walkthrough. Select `examples/advisory/holwick-assets.zip` as the ZIP and `examples/advisory/catalogue.csv` as the Metadata Source File. Submit them together with the normal preflight defaults. Wait until the initial session status is `scanned` before starting an advisory run. The MSF has a header row and its `Filename` column matches both archive members. Confirm those selections if the MSF Analysis step asks.
3. In **Linked Metadata**, select **Open advisory mapping**, **Published Zenodo datasets**, **Verified rules only**, and **Zenodo Metadata**. Clear any other targets for this walkthrough and choose **Start local mapping**. When the run completes, download the ready JSON and the evidence manifest. The model row (`10344936`) yields seven verified fields for the original public dataset, including title `Holwick Settlement`. The thumbnail row (`unresolved`) stays held because the worksheet supplies no valid catalogue ID. No deposit is created or published.
4. Without public provider access both rows stay held. The same ZIP and CSV also work with the **Unregistered worksheet** contract and produce two holds without a public lookup. With Advisory Intelligence disabled the ordinary batch still scans both files and the advisory panel is hidden.

To exercise the authenticated batch upload, normal scan, rules worker, evidence and download checks locally with a fixed provider response, run the following from the source directory. The first dependency installation needs Python 3.11, uv and access to the locked packages. The tests themselves run offline.

```sh
uv sync --frozen --group dev
uv run --frozen pytest -q tests/test_advisory_example.py
```

## Enable the worker

1. Deploy matching backend and frontend builds and run the normal database upgrade. The migration following `b5c4d6e7f890` adds advisory tables and a nullable CPU profile to existing allocations. The designated backend entrypoint runs the migration when `RUN_DB_BOOTSTRAP=1`. Set this to `0` on workers. Existing deployments should first rehearse the [upgrade and rollback](upgrade_alpha5.md). With a native installation use `SKIP_DB_CREATE_ALL=1 flask --app app db upgrade`.
2. Set `WEBHDP_ADVISORY_ENABLED=true` in the WebHDP environment. Place an operator-maintained contracts JSON file in the shared instance directory and set `WEBHDP_ADVISORY_CONTRACTS_FILE=/app/instance/advisory-contracts.json`. Both backend and worker must read the same database, contract file and session storage. An unset path or a registry containing `{}` provides the unregistered worksheet option.
3. For rules-only operation set `WEBHDP_ADVISORY_MODEL_PROFILES=`. The worker contacts only the catalogue endpoints used by the selected contract. With public provider access unavailable it records holds for the affected claims.
4. Start the deployment with the additional Compose profile, for example `docker compose --profile advisory up -d` or `docker compose -f docker-compose.prod.yml --profile advisory up -d`. An installation running Flask directly can start `flask --app app advisory work` alongside the backend. The worker's `--once` option advances a single pass for operational checks. A queued run with no worker remains in the database until a worker starts.

The feature defaults to off. When it is disabled, its panel is hidden and its session endpoints return 404. The regular publication path needs neither the advisory worker nor the model service. Before stopping or removing the worker, cancel active runs and let it reconcile owned allocations. If the site disables the feature first, restart the worker with that configuration to finish outstanding cleanup. External reservations remain with their operators.

## A reproducible contract

The [example registry](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/main/examples/advisory/contracts.json) uses the case-sensitive header `Published record`. A user selects an installed contract by name. A worksheet cannot supply a provider URL, query, shell command or replacement rule.

For example, an MSF with a header `Published record` and value `10344936` requests the public record with that exact ID. The mapper checks the returned identity and published status. For a supported open dataset it projects the provider's title, creator list, publication date, licence, description, dataset type and access status. It preserves creator order and the actual licence. Missing or restrictive access evidence holds the draft. A filename column must identify exactly one asset in the session or authorized mounted input. For that row to produce metadata, the asset bytes must also match the retrieved provider JSON exactly, or an operator-maintained `asset_records` entry for that provider must link the asset SHA-256 to the same catalogue ID. Each source's `asset_records` object maps lowercase 64-character SHA-256 strings to numeric ID strings. Populate it from a trusted digitization manifest or an independently checked inventory. Deriving it from unverified MSF pairings would preserve the original pairing errors. With an unregistered sheet, a located file can be marked `located_unhashed` because no trusted mapping could use its bytes. Registered file-bound claims require a computed SHA-256. A matching trusted association binds the asset to the catalogued subject. Display-image or deposited-file rights remain scoped to the representation identified in the provider record.

A selected sheet with no filename column describes provider records only. The standard ZIP batch upload requires an MSF filename column that matches the archive. Transferring those statements to a new scan or dataset requires independent evidence for that association.

The physical-object profiles support explicit bindings such as the following Met contract entry.

~~~json
{
  "label": "Met physical objects",
  "sources": [{
    "provider": "met",
    "id_column": "Object ID",
    "subject": "physical-object",
    "bindings": {
      "crm.preferred_identifier": "Accession",
      "crm.object_type": "Object type",
      "crm.production_timespan": "Object date",
      "crm.production_place": "Production city"
    }
  }]
}
~~~

Each binding names a physical worksheet header. The mapper compares its cell to a known path in the identified provider's response. Source IDs must be positive numeric catalogue records. A blank dedicated provider ID cell can be skipped in a mixed worksheet. Duplicate or ambiguous column identities and conflicting source subjects cannot authorize an artifact. The test registry shows how to designate explicit access and preservation file IDs in a synthetic Figshare item. [METS role-policy fixture](https://raw.githubusercontent.com/Digital-Humanities-Jena/webhdp/main/tests/fixtures/advisory_mapping/figshare_contract.json)

| Output | Conditions for a local file |
| --- | --- |
| EDM RDF/XML | Title, catalogue landing page, specific display image and rights attributable to that image. Cleveland requires its supported CC0 rendition. The Met requires the explicit public-domain flag, an empty reproduction-rights notice and its own primary display image. The implemented profile describes a physical object, its aggregation and its web representation. Europeana delivery requires additional validation. |
| CIDOC CRM RDF/XML | Verified physical-object accession, type and production timespan. The optional Met production-city field becomes a verbatim note (`crm:P3_has_note`) on the production event when the catalogue assigns the geographic role `Made in`. |
| METS/MODS XML | Record identifier, title and one policy-selected primary file. Figshare supports sole-file and designated file policies. For Zenodo, bind `mods.mets_file_href` to the content-URL column and select `"file_policy": {"role": "sole-public-file"}`. The published record and public files endpoint must agree on one completed visible file, its identifier, locator and checksum. The files endpoint supplies the MIME type. The package checks its structural pointer and the embedded descriptive metadata. |
| Zenodo metadata JSON | A published, explicitly open dataset with the complete supported metadata fields. A Figshare source with `"project_figshare_dataset": true` can also produce this JSON. The adapter verifies dataset type, attached files, access conditions, ordered author credits and a recognized matching licence name and URL. The exporter checks the final payload against its verified values and refuses default injection or widened rights. |

Figshare titles can contain formatted text. The mapper preserves supported paragraph and emphasis text and converts supported numeric subscripts and superscripts to Unicode. A title with unsupported scientific notation or markup holds the affected profile. A confidentiality or embargo conflict also prevents export of a Figshare file.

For `crm.production_place`, bind the worksheet column to the Met's exact `city` value. The evidence manifest records the city path, the qualifying `geographyType` value and the output property. Both “Sandwich” and “possibly Siena” remain intact as notes on the production event. A structured `crm:P7_took_place_at` assertion would require independent authority for the place identity and its relationship to the event. The current text binding supplies a note only. After upgrading to `webhdp-physical-production-3`, start a fresh run for any earlier run that included CRM to download current artifacts. Its historical evidence manifest remains available.

Provider adapters cover the Met, Art Institute of Chicago, Cooper Hewitt, Cleveland Museum of Art, Minneapolis Institute of Art, Figshare and Zenodo. Each supports the specific catalogue paths declared in the mapper. Adding a provider or a semantic transformation requires a registered adapter and tests. [Supported source paths](https://github.com/Digital-Humanities-Jena/webhdp/blob/main/services/advisory_mapping.py)

Cooper Hewitt supplies its physical-object accession, type and date. Its public collection release covers metadata. The adapter makes no image-rights assertion from that licence. The Met’s Open Access image policy applies only to the matched representation. [Cooper Hewitt collection documentation](https://github.com/cooperhewitt/collection#usage-guidelines) · [The Met’s Open Access policy](https://www.metmuseum.org/hubs/open-access)

## Optional CPU proposals

Configure a compatible HPC-Link gateway, install the desired CPU runtime tiers, and enable the ordinary HPC-Link service and account grants. Set `WEBHDP_ADVISORY_MODEL_PROFILES` to the installed comma-separated tier names (`e4b`, `26b`, or both). An omitted or empty setting enables rules only. List a tier explicitly after verifying the runtime for that tier. The session owner chooses a tier for each model-assisted run. E4B and 26B-A4B use 16 physical cores with 16 and 40 GiB respectively. Set `WEBHDP_ADVISORY_CPU_PARTITIONS` to the site's eligible CPU partitions and `WEBHDP_ADVISORY_CPU_CONSTRAINT` to a feature matching its binary. The Draco trials used `interactive` and `cpu6248r`. [Provisioning and model digests](advisory_cpu_runtime.md)

The local phase finishes first. Only unresolved supported fields can trigger a model call. An installed contract must explicitly list the exact headers in `model_columns`. The owner can inspect that list before selecting a tier. The request binds the displayed policy digest, so a change requires renewed selection. Omitting it, setting an empty list or choosing **Unregistered worksheet** permits rules-only processing. Public catalogue lookups disclose requested public record IDs to the provider. Model-assisted runs send populated values for approved headers to the institutional compute node. A private notes column outside the list is excluded from the gateway request.

For example, a proposal-only contract for an unfamiliar layout can use the following registry entry. The target policy permits the museum accession column to supply the preferred identifier. A repository number cannot supply that role. The evidence distinguishes the original model selection from a target-policy rejection.

~~~json
{
  "collection-draft": {
    "label": "Collection column suggestions",
    "sources": [],
    "model_columns": ["Accession", "Repository ID", "Object type"],
    "model_target_columns": {"crm.preferred_identifier": ["Accession"]}
  }
}
~~~

The worker checks the approved row payload before leasing a CPU. A model call handles up to eight rows of one profile, 48 populated fields and 4,096 UTF-8 bytes per row. An oversized row can complete local mapping and skip proposals. The lease duration estimate uses worksheet size, target count and tier, bounded by the site's default duration and allocation limit. The worker uses one lease per run. A short, expired or unavailable lease leaves verified local results available and reports the incomplete proposal stage. A new explicit run can use a longer preclaimed reservation. Actual waiting time depends on Slurm demand.

Operators can expose an existing Slurm job through the ordinary named-reservation registry and grant a user access. List CPU reservations using `GET /api/v1/hpc-link/reservations?purpose=advisory` and claim one with `POST /api/v1/hpc-link/reservations/<reservation-id>/claim`, supplying `session_id`, `purpose: "advisory"` and `model_profile`. The user and session must match the eventual run. A matching claim is borrowed. The worker releases only an allocation it created. Detaching a named reservation preserves the operator's Slurm job.

The model can suggest a column containing a plausible value for the wrong subject. For mixed records, reserve deposit identifiers and physical-object accessions for their corresponding roles with `model_target_columns`. A returned `REVIEW` or policy rejection keeps the field unresolved. Where the source layout is unknown, the evidence is available for inspection and cannot authorize publication.

## Revisions, cancellation and exports

A run is bound to the worksheet bytes, parse options, filename binding, installed contract, target profile versions and chosen model. Changing any of these requires a new request key. Replaying a request key returns the original run for the same revision. The worker checkpoints decisions by row; a second worker or a repeated browser action cannot duplicate a committed row. A cancellation or loss of access prevents subsequent checkpoints. A lost scheduler receipt remains charged against quota until the keyed request has been reconciled. The worker retries unconfirmed release receipts.

The history retains the evidence for its original input. Artifact download requires a completed run, a ready profile, the current worksheet and contract, and independent file linkage for asset-associated rows. The server fetches applicable public evidence again, compares verified values, roles and rights, and rechecks session access and the local asset. A provider outage or changed claim blocks the file with HTTP 409. Retry a temporary outage or start a fresh run for changed evidence. The original manifest remains available as a historical account. Older files without an independently evidenced association, or runs for an earlier profile revision, require a fresh run. The manifest contains the run summary followed by row evidence and any model proposals. Provider record IDs, response digests and field paths identify what was checked. Model entries preserve their source-column identifiers and model, runtime and prompt digests. Source and output hashes are SHA-256. A provider-supplied MD5 in a METS file records the checksum reported by that provider.

Session APIs live under `/api/v1/sessions/<id>/advisory`. Session viewers can inspect history. Session managers can create or cancel runs on a mutable project. CPU proposals require the session owner and an account with HPC access. Check `mapping_outcomes` for local-ready, partial and held profile counts, and `proposal_summary` for eligible, suggested, policy-filtered, abstained, skipped and outstanding fields. A completed run can retain local mappings after an unavailable or expired allocation. The API accepts CSV, XLS and XLSX, up to 32 MiB, 10,000 data rows, 512 columns and one million cells per worksheet. For workbooks with multiple sheets, select and save the intended sheet in the MSF workflow. Model requests have separate, smaller bounds. Entries exceeding those limits retain their local evidence.

## Troubleshooting

When a CPU worker confirms a deadline, the run tries smaller batches within its existing lease. A row and profile that time out on their own receive a skipped proposal with that reason. Other rows can continue while sufficient lease time remains. The evidence manifest records completed work and any remaining fields.

| Observation | Check |
| --- | --- |
| The panel is missing | Open a batch session in **Linked Metadata**. Verify that the backend health response reports `data.features.advisory_intelligence` as true. |
| A run remains queued | Confirm the advisory worker is running on the same database and session mounts. Check maintenance mode. For a run in the inference phase, also check the HPC queue and Slurm job state. |
| A profile is partial or held | Open its issues. Check the exact source ID header, subject, asset identity, role and original cell value against the provider. A changed or unavailable public record can cause a hold. |
| An older artifact no longer downloads | Check the terminal status, source revision, installed contract and asset bytes. After a revision, start a new run. The old manifest remains a record of what was observed. |
| CPU proposals are unavailable | Check that the session owner has HPC access, the tier is installed and enabled, and a compatible lease has enough time remaining. Local coverage and its verified artifacts can still be inspected on a completed run. |

For a support request use the run ID, phase, profile version and issue text. Keep worksheet contents, manifests and private record associations within the authorized project. [Session API reference](../api/webhdp_api_reference.md#optional-advisory-runs) · [Upgrade and operations](upgrade_alpha5.md)
