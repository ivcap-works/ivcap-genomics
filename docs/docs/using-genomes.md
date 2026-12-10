# Using genome datasets

`ivcap_client` owns the generic dataset schema and materialization. This package
adds selectors and validation for genome entries.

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

Supply a **resolved** dataset with accessible artifacts and point `IVCAP.local`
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

## Service inputs

`ivcap_genomics.local_genome(jobCtxt, fasta_urn, accession_urn)` is a context
manager for service code. It yields `(path, source)`; keep the file usage
**inside** the `with` block. `fasta_urn` takes precedence. `accession_urn`
may be a dataset aspect URN, an entity with one dataset aspect, or a genome
package artifact URN. It is **not** an NCBI accession string; import the
assembly first. A dataset aspect is resolved to its primary reference FASTA;
an artifact package is downloaded and extracted. The helper may use scratch
storage and emits job events. For multiple dataset aspects on the same entity,
pass a specific aspect URN.