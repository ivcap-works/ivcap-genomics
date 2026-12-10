# Importing NCBI genomes

Imports resolve **draft** dataset entries into IVCAP artifacts and aspects. The
importer downloads from NCBI, writes local artifacts/aspects, and prints a
resolved `DatasetAspect` as JSON. It is **not** an offline validation command.

## Run an import

From the repository root, after `poetry install`:

```sh
poetry run python scripts/import-genome.py examples/GCF-000001735.4.json
```

This example fetches the Arabidopsis assembly, so it needs network access and
can consume substantial disk space. The script uses `IVCAP.local()`; by default
it stores artifacts and aspects in `ivcap-artifacts/` beside the input JSON
(`examples/ivcap-artifacts/` for the command above). Set `IVCAP_LOCAL_DIR` to
choose another storage directory. Set `CACHE_DIR` to reuse downloaded bundles
and processed entries on later runs, and `LOG_LEVEL` to control logging.
The command resolves and validates the dataset, prints the result, and attaches
it as a local dataset aspect when the draft supplies `entity`; it does **not**
upload to a remote IVCAP deployment. To upload to a platform, use a configured
client instead (see [Publish to IVCAP](#publish-to-ivcap)).

## Draft format

The checked-in `examples/GCF-000001735.4.json` shows all three
supported NCBI import roles. A smaller draft can contain just one entry:

```json
{
  "entity": "urn:sciansa:genome:GCF_000001735.4",
  "title": "Arabidopsis thaliana genome",
  "entries": [
    {
      "label": "arabidopsis-fasta",
      "role": "genome-reference",
      "original_source": {
        "download_mathod": "ncbi-datasets",
        "ncbi:accession": "GCF_000001735.4"
      }
    }
  ]
}
```

`download_mathod` is the **actual field spelling** in the client model; do not
silently replace it with `download_method`. For NCBI entries,
`NCBI_DATASET_LOADER` fills in the source name and URL from the accession and
role. Use `ncbi-report` for report entries. Other source types use the generic
client resolver and must supply an explicit `source` and `url`. A source-only
draft is not yet a valid `DatasetAspect`; resolve it before using the typed
dataset model.

| Input and output role | Resolved result |
| --- | --- |
| `genome-reference` | Gzipped FASTA artifact (`reference-fasta-gzip`, `content_encoding: gzip`) **and** a gzipped `.fai` artifact (`fasta-index-gzip`, `genome-reference-index` role, `content_encoding: gzip`) |
| `genome-annotation` | Gzipped GFF3 artifact (`gff`, `content_encoding: gzip`) |
| `genome-report` | NCBI assembly report aspect (`json`, `genome-report`) under `urn:sciansa:genome:<accession>`; entry contains `aspect_urn`, not `artifact_urn` |

Role names never encode compression; consult `content_encoding` instead. The
public `NCBI_IMPORT_ROLES` and `SUPPORTED_GENOME_ROLES` constants list the
recognized roles. Unknown NCBI import roles fail with a list of available
handlers before downloading. Changes to the import roles invalidate processed
entry caches, so re-running the importer uses the existing downloaded bundle
to create new entries; previously published dataset aspects are not rewritten.

Already gzipped NCBI bundle members are not recompressed. Entry titles from the
draft are preserved. The index entry has `metadata["reference-genome"]` pointing to
the FASTA entry's label. The importer checks that the report accession matches
the requested accession.

An optional top-level `entity` attaches the completed dataset as an aspect
with schema `urn:ivcap:schema:dataset.1`; without it, the resolved dataset is
printed but **not** attached to an entity. If a `genome-report` entry is present,
the entity must be `urn:sciansa:genome:<report accession>`. The report aspect
has schema `urn:ivcap:schema:ncbi.assembly-data-report.1` and is created under
that genome entity independently of the dataset aspect.

`NCBI_GZIP_LEVEL` accepts `0`–`9` (default `6`). With `CACHE_DIR`, changing the
level reprocesses the cached bundle; the level is included in artifact names.
Large downloads, gzip, and FASTA indexing report progress through logging.

## Publish to IVCAP

For a deployment, use a configured `ivcap_client.IVCAP()` (with platform URL and
credentials), not the CLI's local client. For example:

```python
import json
from pathlib import Path

from ivcap_client import IVCAP, resolve_dataset
from ivcap_genomics.dataset_loader import NCBI_DATASET_LOADER

draft = json.loads(Path("examples/GCF-000001735.4.json").read_text())
entity = draft.pop("entity")  # CLI-only field, not part of DatasetAspect
ivcap = IVCAP()  # configure for your deployment
dataset = resolve_dataset(draft, ivcap, loaders=[NCBI_DATASET_LOADER])
aspect = ivcap.add_aspect(
    entity=entity,
    aspect=dataset.model_dump(by_alias=True, exclude_none=True, mode="json"),
    schema=dataset.schema_,
)
print(aspect.id)
```

Resolution downloads/prepares sources and uploads artifacts; the NCBI report
handler also creates its report aspect. `resolve_dataset` **does not** publish
the dataset aspect: the `add_aspect` call does that. Ensure `entity` matches
`urn:sciansa:genome:<accession>` when including a `genome-report` entry. For
uploading existing files directly, see the `ivcap-client`
[Uploading Files guide](https://ivcap-works.github.io/ivcap-client-sdk-python/guides/artifacts/#uploading-files).

## Add a source or preparation handler

These are extension points for **library developers**, not extra fields a
dataset user needs to supply:

1. For a new source, create an `ivcap_client.DatasetLoader` with `matches`
   to recognize its raw `original_source`, optional `prepare_source(source,
   role)` to fill/validate the URL before model validation, and a `downloader`
   factory. Supply it to `resolve_dataset(..., loaders=[your_loader,
   NCBI_DATASET_LOADER])`; the first matching loader wins, otherwise the
   generic URL downloader is used. For NCBI the existing loader lives in
   `ivcap_genomics.dataset_loader` and recognizes `ncbi-datasets` and
   `ncbi-report`.
2. For another **NCBI role**, implement the `NCBIRoleHandler` protocol in
   `ivcap_genomics.ncbi`: define `role`, `source_url(accession)`,
   `extract(entry, bundle_path, extract_root, logging) -> Path`, and
   `rewrite(entry, upload_path, replacement, logging) -> DatasetEntry`.
   Register with `NCBIDownloader.register_role_handler(handler)`. Match the
   draft and output role, and set `type`, `content_type`, and
   `content_encoding` on the replacement. `extract` can select a member of a
   downloaded ZIP (the built-in handlers use the NCBI dataset catalog).
3. **Authentication is not supplied by a role handler.** The inherited client
   downloader probes/downloads the source URL *before* calling `extract` or
   `rewrite`. If a source requires authorization headers, implement a custom
   downloader and loader that supply those headers during the actual request
   (including any size probe); do not put secrets in `original_source.url` or
   printed dataset metadata. The generic client downloader uses a plain URL
   request; setting `source_url` alone does not authenticate it.
4. `NCBIDownloader._select_upload_path` performs extraction and gzips files
   not already compressed. It builds an uncompressed FASTA index first;
   `_derived_entries` compresses/uploads the index as a separate
   `genome-reference-index` entry with `metadata["reference-genome"]` pointing
   to the primary FASTA label. The FASTA and report branches here are keyed
   to the built-in roles: for different transformations, compression policies,
   extra indexes, or multiple output files, subclass the downloader and
   override the relevant preparation/derived-entry hooks. Do not assume
   registering a handler alone will generate new sidecars.

Test custom downloads with a local fixture or mocked transport (no live NCBI
request); verify input/output roles, source metadata, artifact/aspect URNs,
content encoding, derived entries, and cache reuse. When changing processing,
bump the downloader's cache identity so old processed-entry manifests do not
silently reuse stale output. For the generic loader/downloader contracts and
more examples, see the `ivcap-client`
[documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
and its dataset guide at
`../ivcap-client-sdk-python/docs/docs/guides/datasets.md` in a sibling checkout.