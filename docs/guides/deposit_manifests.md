# Deposits, entities and the Heritage Deposit Manifest

A Zenodo edition can describe one catalogue entity or contain several. Choose the unit researchers should cite and the unit that shares access rights. An individual record gives its entity an independent edition, DOI and publication lifecycle. A grouped deposit gives the whole selection one edition and DOI. Individual entities keep their catalogue identifiers, descriptions, files and metadata exports inside it.

## Choose a layout in Submit

1. Load and map the MSF, then select the source entities for submission. Map a durable catalogue identifier for each entity when available. Otherwise WebHDP uses the exact project-relative source path as its identifier. That fallback can appear in the public manifest. Use public-safe names and keep them stable between editions.
2. Open **Deposit layout**. **One deposit per entity** is the default. To combine the entire selection, choose **Group entities in campaign deposits**, enter a campaign title and save. To produce several deposits, give each group a title and assign its exact source paths. Every selected member of a declared group must be present. Each source belongs to one group.
3. Review the counts and record-wide metadata. Creators are combined. WebHDP checks licence, access conditions, embargo and community assignments for consistency within a group. Use separate deposits for incompatible access or reuse conditions. An object identifier in the MSF identifies that member. The repository assigns the aggregate's edition identifier.
4. Run the pipeline. Generation takes place per entity. Draft creation, upload verification and the configured submission action operate on its deposit. Open the deposit in **Session Records** to inspect membership, file keys and the metadata report for each entity. Select the affected entity to retry generation or download its validated export.
5. For a new grouped edition, direct every member to the same previous deposit with the same membership and group key. A change to session layout applies to a subsequent selection. Existing drafts retain their saved membership.

### Example with two similar filenames

| MSF identifier | Selected source path | Entity title |
| --- | --- | --- |
| ROLL-012 | rolls/012/scan.tif | Perforated roll, no. 12 |
| ROLL-013 | rolls/013/scan.tif | Perforated roll, no. 13 |

In individual mode these rows produce two deposits. In grouped mode, give the deposit the title *Piano rolls 12 and 13*. It has one edition record, two entities and distinct uploaded keys for the two scans. Each entity can have its own IIIF manifest and METS/MODS description. A regenerated description of ROLL-013 leaves the metadata for ROLL-012 available. An individual record remains appropriate when editions, rights or citations must be managed independently.

The guided three-model Sandbox sample offers the same choice. Its grouped layout uses a single title and shows each model’s files under the shared draft. [Guided model workflow](model_publication.md)

## Read the published package

The root file is `ro-crate-metadata.json`. Its HDM 1.0.0 graph describes the payload actually staged for the edition, including file keys, media types, byte lengths and SHA-256 digests. A representation relates an entity to an entry file and its declared components. An OBJ and its material library and textures can therefore be delivered together. A GLB access copy, a preservation ZIP, a thumbnail and an RDF description can each have a different role. A dependency-preserving source ZIP retains its internal paths.

A complete ZIP inventory records canonical member paths and checksums. When the workflow has an authoritative source-member mapping, it also writes a Collection Index 1.0.0 JSON Lines file. Its namespace and entity identifier select an exact archive member. Loose files and entities without such a mapping remain discoverable through the HDM graph. The manifest provides technical access and context alongside the scientific descriptions in EDM, CIDOC CRM, JSON-LD, METS/MODS and IIIF. [Heritage Deposit Manifest and Collection Index](https://modavis-project.github.io/heritage-deposit-manifest/)

On a public record page, open the representations panel to load the manifest for that exact public edition. The panel lists the entry, declared dependencies, and available collection indexes. Where the repository offers member access, follow the member link. If the repository returns an error for a member, choose **Download archive from Zenodo** and use the exact member path shown beside it. The same fallback applies when only the container is accessible. Older records can still be browsed through their ordinary file listing. A private draft is inspected through its authenticated session and staged files. Access and integrity indications describe different checks. A repository-declared route does not certify the downloaded bytes.

For a published example, open the HDM reference release. The root manifest describes eight representations in this edition, including the specification and its downloadable distributions. The OMARO 0.1.0 source edition predates the root manifest and remains accessible through the ordinary file listing. [HDM reference edition](https://zenodo.org/records/24748435) · [OMARO source edition](https://zenodo.org/records/21442777)

## Read an edition outside WebHDP

Download the root descriptor and its complete top-level payload into an otherwise empty directory. Keep the uploaded filenames. After installing WebHDP's pinned dependencies, these commands verify the downloaded bytes, display representations and discover declared indexes.

```sh
uv run --frozen hdm verify ./deposit
uv run --frozen hdm show ./deposit/ro-crate-metadata.json
uv run --frozen hdm collection list ./deposit/ro-crate-metadata.json
```

For an indexed ZIP, use the index identifier from the listing, the namespace from the index and the exact catalogue ID. Choose a new output file outside the package. This example assumes the downloaded index contains ROLL-012.

```sh
uv run --frozen hdm collection lookup ./deposit hdm-collection-index.jsonl "$namespace" ROLL-012 --output ./roll-012.tif
```

## Recover and verify

- A changed file, mismatched digest, missing attachment or unexpected remote file prevents the verified deposit from passing the release gate. Inspect the edition and the operator-visible diagnostic. Repair the identified input or reconcile the remote operation before retrying.
- The private verification receipt and working files are stored beside the project and in its SQLite snapshots. The deposited graph contains publication metadata. Protect and back up the project directory as a unit.
- Metadata generation, local package verification and the guided practice sample can run on a CPU. Site-specific rendering components may have separate runtime requirements. Advisory Intelligence remains independently optional.

Verified draft downloads stream directly through the browser download manager, including large model and audio files. A signed-in session issues a 90-second grant for one record edition and asset. The transfer rechecks the user's authority and the file's SHA-256 before sending bytes. A same-origin installation uses a scoped HttpOnly cookie. When the frontend and API have different origins, the browser posts the grant to the configured API in a form body. Range requests are supported. Request the download again from the record page after a grant expires.
