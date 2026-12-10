# Using genome datasets

An IVCAP **dataset aspect** (`urn:ivcap:schema:dataset.1`) groups entries under
one entity. Each entry has a stable `label` and a `role` describing its purpose.
A resolved entry references either an `artifact_urn` (a file you can
materialize) or an `aspect_urn` (metadata you can read, but not materialize as a
file). Entries may also specify `type`, `content_encoding`, `dataset_path`, and
`metadata`. For example, a genome dataset can hold a reference FASTA artifact,
an annotation artifact, a generated index artifact, and a report aspect.

`ivcap-client` provides `DatasetAspect`, `DatasetEntry`, and
`DatasetCollection` for this generic structure; `ivcap-genomics` adds genome
roles, selectors, and service helpers. **Import drafts** with only
`original_source` are not resolved datasets: [import them](importing-genomes.md)
before trying to access their files. Dataset aspects are stored under entity
URNs, but the aspect has its own `urn:ivcap:aspect:...` identifier. If an entity
has multiple dataset aspects, choose the specific aspect URN.

To load an aspect already stored on IVCAP, use the client SDK; loading metadata
does not download any of its files:

```python
from ivcap_client import DatasetAspect, DatasetCollection, IVCAP
from ivcap_genomics import GenomeDataset

ivcap = IVCAP()  # or IVCAP.local(base_dir="/path/to/ivcap-artifacts")
aspect = ivcap.get_aspect("urn:ivcap:aspect:<uuid>")
if aspect.schema != "urn:ivcap:schema:dataset.1":
    raise ValueError(f"expected a dataset aspect, got {aspect.schema}")
dataset = DatasetAspect.model_validate(aspect.content)
genome = GenomeDataset(DatasetCollection(dataset, ivcap))
print([entry.label for entry in genome.reference_fastas()])
# Accessing a file is a separate, explicit step:
materialized = genome.materialize_reference_fasta()
print(materialized.path)
```

`DatasetCollection` is a client-side view of **one dataset aspect**, not an
IVCAP DataFabric collection. It can list entries, filter them by role or type,
and `materialize(label)` to obtain a local `Path` for an artifact-backed entry.
Use the matching `ivcap` instance so its artifact URNs are accessible. For the
full dataset schema, generic loaders, archive handling, and caching details,
see the [IVCAP Client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
([`ivcap_client` on PyPI](https://pypi.org/project/ivcap_client/)). In a sibling
checkout, its dataset guide is
`../ivcap-client-sdk-python/docs/docs/guides/datasets.md`.

## Read and materialize an existing dataset

```python
from pathlib import Path

from ivcap_client import DatasetAspect, DatasetCollection, IVCAP
from ivcap_genomics import GenomeDataset

payload = Path("resolved-dataset.json").read_text()
dataset = DatasetAspect.model_validate_json(payload)
ivcap = IVCAP.local(base_dir=Path("ivcap-artifacts"))
genome = GenomeDataset(DatasetCollection(dataset, ivcap))

print([entry.label for entry in genome.reference_fastas()])
materialized = genome.materialize_reference_fasta()
print(materialized.path)
info, warnings = genome.validate_reference_fasta(
    max_bytes=10_000_000_000, allow_iupac=False
)
print(info.contigs, warnings)
```

Alternatively, validate a **resolved** dataset JSON file with accessible
artifacts and point `IVCAP.local`
at the storage directory used to import it. To use a remote platform, provide
an appropriately configured IVCAP client instead. The source-only NCBI draft
cannot be materialized directly. `GenomeDataset` selects by resolved FASTA
`type` or `role`; `primary_reference_fasta()` prefers uncompressed entries by
default (and raises `LookupError` if none exist). `annotation_files()`,
`sequence_reports()`, `dataset_catalogs()`, `materialize_entry(label)`, and
`inspect_reference_fasta()` are available as well. Materialization of a FASTA
copies any matching `.fai` sidecar alongside it; the original index remains a
separate dataset entry. A report aspect is metadata, not a materializable file.

`inspect_fasta(path, source)` scans plain or gzip FASTA and returns `FastaInfo`
(including contig count and IUPAC ambiguity information); it writes an
`.inspect.json` cache. `check_fasta(info, max_bytes=..., allow_iupac=...)`
raises `ValueError` on size, line-width, or disallowed ambiguity, otherwise
returns any non-fatal warnings. `build_fai(path)` requires an **uncompressed**
FASTA and writes `<path>.fai`; it rejects malformed records and inconsistent
line wrapping. The `GenomeDataset` methods wrap these helpers.

For a local **uncompressed** FASTA, create a `.fai` index directly:

```python
from pathlib import Path
from ivcap_genomics import build_fai

index = build_fai(Path("reference.fna"))  # writes reference.fna.fai
```

## Summarize an assembly report

```python
from ivcap_genomics import GenomeAccession

report = {
    "accession": "GCF_000001735.4",
    "source_database": "SOURCE_DATABASE_REFSEQ",
    "organism": {"organism_name": "Arabidopsis thaliana", "tax_id": 3702},
    "assembly_info": {"assembly_name": "TAIR10.1", "assembly_level": "Chromosome"},
}
summary = GenomeAccession.from_ncbi_report(report)
print(summary.accession, summary.assembly_name)
```

`from_ncbi_report` accepts either a normalized report or an NCBI Datasets
response with `reports`; it supports snake_case and camelCase fields. It does
not fetch anything. `GenomeAccession.for_ncbi_accession(accession)` **does**
fetch a report from NCBI. Store a summary in `DatasetAspect.metadata` if needed;
the importer does not automatically populate that field. The full report is a
separate aspect, not a `GenomeAccession` model.

## Access a genome file in a service

In service code, use an `ExitStack` to keep materialized files available for
the whole processing step. `jobCtxt` is the current service `JobContext` and
`dataset_urn` is either a dataset aspect URN (`urn:ivcap:aspect:...`) or an
entity URN with **exactly one** `urn:ivcap:schema:dataset.1` aspect:

```python
from contextlib import ExitStack

from ivcap_genomics import as_local_genomics_file

with ExitStack() as files:
    path, meta = files.enter_context(
        as_local_genomics_file(jobCtxt, dataset_urn, "genome-reference")
    )
    # meta is the selected DatasetEntry, not the dataset's metadata dictionary.
    print(path, meta.label, meta.artifact_urn, meta.content_encoding)

    annotation_path, annotation_entry = files.enter_context(
        as_local_genomics_file(jobCtxt, dataset_urn, "genome-annotation")
    )
    # Consume both files before leaving the ExitStack.
    print(annotation_path, annotation_entry.role)
```

`as_local_genomics_file` selects **one** entry by its exact role, returns
`(path: Path, meta: DatasetEntry)`, and emits a `load-genome` event. The entry
contains the artifact URN, label, content encoding, and its own `metadata`.
Files may be temporary, so use their paths inside the `ExitStack`. Missing or
duplicate roles raise `InputError`; unknown role names list the supported
roles (custom roles still work if present in the dataset). An aspect-only
entry such as `genome-report` cannot be materialized as a file. Use an
explicit dataset aspect URN if the entity has multiple dataset aspects.
An index is a separate entry: use `genome-reference-index` to retrieve it
explicitly. Unlike `GenomeDataset.materialize_reference_fasta()`, this helper
does not copy the index beside the FASTA.

### Defined roles

These names are exported in `SUPPORTED_GENOME_ROLES` from `ivcap_genomics`.
The first three are also the NCBI import roles (`NCBI_IMPORT_ROLES`); their
names stay the same in input drafts and resolved datasets.

| Role | Meaning | NCBI importer |
| --- | --- | --- |
| `genome-reference` | Reference FASTA | Input and output |
| `genome-annotation` | GFF3 annotation | Input and output |
| `genome-report` | Assembly report **aspect**, not a file | Input and output |
| `genome-reference-index` | Generated FASTA `.fai` sidecar; `metadata["reference-genome"]` is the FASTA entry's label | Generated output |
| `sequence-report` | Per-sequence report in a dataset | Selector convention only |
| `dataset-catalog` | Dataset catalog in a dataset | Selector convention only |

Roles describe *purpose*, not compression. Check `meta.content_encoding`
(`"gzip"` for compressed entries) and `meta.type` for file-format details.
`sequence-report` and `dataset-catalog` are recognized by `GenomeDataset`
selectors but this package does not provide NCBI import handlers for them.

### Mounted datasets and scratch space

The underlying `ivcap-client` `DatasetCollection` handles file retrieval:

- `DATASET_DIR` may point to an existing mounted directory. If the entry has
  `dataset_path` and the file exists **inside** that directory, materialization
  uses it instead of fetching the artifact. Missing or unsafe paths fall back
  to the entry's `artifact_urn`. Merely setting `DATASET_DIR` does not make a
  file available unless its entry has a corresponding `dataset_path`.
- `SCRATCH_DIR` supplies a writable root for reusing materialized artifacts
  and extracting supported archive members. If unset, an existing `/scratch`
  may be used. `as_local_genomics_file` only passes a scratch directory when
  it exists; otherwise `DatasetCollection` falls back to direct artifact
  materialization (some archive-member extraction needs scratch space).
- `CACHE_DIR` is **different**: it caches NCBI downloads and processed entries
  during dataset *import*, not service-side materialization.

For deeper information about `DatasetCollection.materialize`, mounted paths,
and scratch caching, refer to the `ivcap-client` documentation linked above
(`../ivcap-client-sdk-python/docs/docs/guides/datasets.md` in a sibling checkout).

`ivcap_genomics.local_genome(jobCtxt, fasta_urn, accession_urn)` is a context
manager for the **reference FASTA** use case. It retains direct-FASTA artifact
and NCBI package fallback support, and selects a preferred reference FASTA
and its index sidecars when given a dataset. It yields `(path, source)`; keep the file usage
**inside** the `with` block. `fasta_urn` takes precedence. `accession_urn`
may be a dataset aspect URN, an entity with one dataset aspect, or a genome
package artifact URN. It is **not** an NCBI accession string; import the
assembly first. A dataset aspect is resolved to its primary reference FASTA;
an artifact package is downloaded and extracted. The helper may use scratch
storage and emits job events. For multiple dataset aspects on the same entity,
pass a specific aspect URN.