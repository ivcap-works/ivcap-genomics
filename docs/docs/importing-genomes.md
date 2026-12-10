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

For programmatic imports, use `ivcap_client.resolve_dataset(draft, ivcap,
loaders=[NCBI_DATASET_LOADER])` from `ivcap_genomics.dataset_loader`. Publishing
the resolved dataset aspect remains an explicit `ivcap.add_aspect(...)` step.