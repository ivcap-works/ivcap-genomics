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
for the role table, `DATASET_DIR`, and `SCRATCH_DIR`.

## Import or upload a genome dataset

Start with a source-only draft, such as
[`examples/GCF-000001735.4.json`](examples/GCF-000001735.4.json). Its entries
identify an NCBI accession and the roles `genome-reference`,
`genome-annotation`, and `genome-report`. From the repository root:

```sh
poetry run python scripts/import-genome.py examples/GCF-000001735.4.json
```

This **downloads and prepares** the genome; it is not a validation-only
command. The script uses local IVCAP storage (by default
`examples/ivcap-artifacts/`), **not** a remote platform. With the example's
`entity` field, it also attaches the resolved dataset aspect locally. The
resulting entries have artifact/aspect URNs ready for the reading workflow.
For platform uploads, custom sources, and details of the import process, see
[Importing genomes](docs/docs/importing-genomes.md). For uploading your own
files as artifacts, see `ivcap-client`'s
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

## Going deeper

- [Documentation index](docs/README.md) — choose a task-oriented guide.
- [Import NCBI genomes](docs/docs/importing-genomes.md) — draft schema, roles, side effects, and caching.
- [Use genome datasets](docs/docs/using-genomes.md) — select and materialize FASTA, inspect files, and summarize reports.
- [Agent guide](AGENTS.md) — repository map, API contracts, pitfalls, and verification commands.

For the generic dataset resolver and platform API, see the
[IVCAP Client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
and its [PyPI entry](https://pypi.org/project/ivcap_client/); this package adds
genome-specific behavior.