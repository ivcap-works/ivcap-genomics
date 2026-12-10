# ivcap-genomics

`ivcap-genomics` provides genome-oriented helpers on top of the generic
dataset models and loaders in [`ivcap-client`](https://pypi.org/project/ivcap_client/)
(version 0.47.30 or newer). For the client API, see the
[IVCAP Client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/).

It is intended to provide a clean place for typed schemas that can be shared across:

- services
- local tooling
- tests
- agents
- notebooks and pipelines

The generic dataset metadata models come from `ivcap-client`:

- `DatasetEntry`
- `DatasetAspect`

These models are generic and are not limited to genome datasets; they can describe any
dataset made up of files, artifact URNs, aspect URNs, metadata, and provenance.

`GenomeAccession` is a genomics-specific, concise assembly summary that can be
stored in a dataset's `metadata` (for example, under `genome_accession`).
Its `references` field holds optional HTTP(S) links for further information.
`GenomeAccession.from_ncbi_report(...)` accepts an NCBI Datasets response
containing `reports`. Use
`GenomeAccession.for_ncbi_accession("GCF_018294505.1")` to fetch a summary
directly from NCBI; import-time population of this metadata is not yet wired up.

## Layout

This standalone package uses a `src/` layout and lives alongside the other
IVCAP Python SDKs:

```text
ivcap_genomics/
  pyproject.toml
  README.md
  AGENTS.md
  docs/
  Makefile
  scripts/
  src/ivcap_genomics/
  tests/
```

The off-target service consumes this package through a staged local Poetry
dependency: run `make sync-genomics` from the off-target service checkout
before installing its dependencies, or use `make docker-build` to stage it
automatically. Generated NCBI downloads are not packaged.

## Installation

From the package directory:

```sh
poetry install
```

Or from another project:

```sh
pip install /path/to/ivcap_genomics
```

## Quick start

Read a reference FASTA from a **resolved** genome dataset in an IVCAP service.
`jobCtxt` is the service's `JobContext`; `dataset_urn` is a dataset aspect URN
(`urn:ivcap:aspect:...`) or an entity URN with exactly one dataset aspect.
The dataset entry must have the `genome-reference` role and an artifact:

```python
import gzip
from contextlib import ExitStack

from ivcap_genomics import as_local_genomics_file


def first_fasta_header(jobCtxt, dataset_urn: str) -> str:
    with ExitStack() as files:
        path, meta = files.enter_context(
            as_local_genomics_file(jobCtxt, dataset_urn, "genome-reference")
        )
        # meta is the DatasetEntry; compression is recorded on the entry.
        opener = gzip.open if meta.content_encoding == "gzip" else open
        with opener(path, "rt") as fasta:
            return fasta.readline().strip()
```

Keep file access inside the `ExitStack`: a materialized path may be temporary.
To read an annotation or generated index instead, use `genome-annotation` or
`genome-reference-index`. See [Using genome datasets](docs/docs/using-genomes.md)
for the role table, `DATASET_DIR`, and `SCRATCH_DIR`. To create a dataset from
NCBI, see [Importing genomes](docs/docs/importing-genomes.md). For uploading
your own files as artifacts, see the `ivcap-client`
[Uploading Files guide](https://ivcap-works.github.io/ivcap-client-sdk-python/guides/artifacts/#uploading-files).

## Development

Build metadata checks and tests can be run with:

```sh
make test
```

Format/lint:

```sh
make lint
```

The code is licensed under the [BSD 3-Clause License](LICENSE). To add or
refresh copyright headers on package source files, run `make add-license`.
The template is `.license.tmpl`; contributors are listed in [AUTHORS.md](AUTHORS.md).

To release a new version to PyPI, update `version` in `pyproject.toml`,
configure Poetry with a PyPI token (for example, set
`POETRY_PYPI_TOKEN_PYPI`), then run:

```sh
make publish
```

This builds fresh wheel and source distributions and uploads them to PyPI.
Publishing is irreversible for a given version; run `make test` and `make lint`
first. Use `make build` to create the distributions without uploading.

Validate a dataset file:

```sh
poetry run python scripts/import-genome.py path/to/dataset.json
```

The script reports schema validation errors on stderr when the input does not conform to `DatasetAspect`.
For NCBI imports, `original_source` needs only `download_mathod` and `ncbi:accession`; the importer derives `source` and the URL from the entry's `role` (`genome-annotation`, `genome-reference`, or `genome-report`). Generic sources still require explicit `source` and `url`. The completed dataset output includes the derived values. Import roles are unchanged in the output; compression is indicated by `content_encoding`.
The `genome-report` entry is stored as an IVCAP aspect under `urn:ivcap:schema:ncbi.assembly-data-report.1` and returns an `aspect_urn`; FASTA and GFF entries remain artifacts. Cached report entries reuse the aspect on rerun.
Set a top-level `entity` URN in the input file to also store the resolved dataset as a `urn:ivcap:schema:dataset.1` aspect under that entity. The genome-report aspect is stored under the same genome entity; the input `entity` identifies where the aspect is attached and is not a dataset `label`.
NCBI bundle entries are uploaded as gzip files (`.gz`) when their extracted member is uncompressed; already gzipped members are left unchanged. With `CACHE_DIR` set, earlier NCBI processed-entry manifests are bypassed once to apply this policy without re-downloading a valid cached bundle.
NCBI imports preserve entry titles from the input dataset; artifact filenames retain the file extension used for materialization and sidecar lookup.
An imported NCBI `genome-reference` entry also produces a `genome-reference-index` entry (`.fna.fai.gz`, `content_encoding: gzip`) built from the uncompressed FASTA layout. Its `metadata["reference-genome"]` contains the FASTA entry's label. The downloader returns both entries, and its cache manifest retains both on reruns. `NCBI_IMPORT_ROLES` and `SUPPORTED_GENOME_ROLES` in `ivcap_genomics` list the canonical role names.
For large extracted NCBI files, gzip progress is logged about every 10 seconds as a percentage of the uncompressed file, followed by a completion message.
FASTA index creation also logs bytes scanned and percentage about every 10 seconds, with a final 100% message.
Set `NCBI_GZIP_LEVEL` to an integer from `0` to `9` to control compression (default: `6`; `9` compresses more slowly). With `CACHE_DIR`, each level has its own processed-entry manifest so changing the level reprocesses the cached source bundle. Uploaded artifact names also include the gzip level so local runs retain both versions for comparison.

To generate a `.fai` sidecar for a local **uncompressed** `.fna`:

```python
from pathlib import Path
from ivcap_genomics import build_fai

index = build_fai(Path("reference.fna"))  # writes reference.fna.fai
```

## Going deeper

- [Documentation index](docs/README.md) — choose a task-oriented guide.
- [Import NCBI genomes](docs/docs/importing-genomes.md) — draft schema, roles, side effects, and caching.
- [Use genome datasets](docs/docs/using-genomes.md) — select and materialize FASTA, inspect files, and summarize reports.
- [Agent guide](AGENTS.md) — repository map, API contracts, pitfalls, and verification commands.

For the generic dataset resolver and platform API, see the
[IVCAP Client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
and its [PyPI entry](https://pypi.org/project/ivcap_client/); this package adds
genome-specific behavior.