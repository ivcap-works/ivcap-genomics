# Agent guide

The repository root `AGENTS.md` is the authoritative coding-agent reference.
This page summarizes the most important API distinctions for readers of the
published documentation.

- Import NCBI drafts with `ivcap_client.resolve_dataset(draft, ivcap,
  loaders=[NCBI_DATASET_LOADER])`; import `NCBI_DATASET_LOADER` from
  `ivcap_genomics.dataset_loader`.
- NCBI draft roles are `genome-fasta`, `genome-gff`, and `genome-report`.
  Keep the upstream field spelling `download_mathod`; it is not
  `download_method`.
- The importer creates artifacts for FASTA and GFF, an aspect for the report,
  and a separate compressed FASTA index artifact. `resolve_dataset` does not
  attach the completed dataset aspect to an entity by itself.
- Consume resolved datasets with `ivcap_client.DatasetCollection` and
  `ivcap_genomics.GenomeDataset`. Do not materialize an aspect-only report entry.
- The report summary constructor is `GenomeAccession.from_ncbi_report`, not
  `from_report`. `for_ncbi_accession` fetches from NCBI.
- `build_fai` requires uncompressed FASTA. `local_genome` expects IVCAP URNs,
  not raw NCBI accession strings; keep file usage inside its context manager.

See [Importing genomes](importing-genomes.md) and
[Using genomes](using-genomes.md) for complete examples. Run `make test`,
`make lint`, and `make docs-build` (after `make docs-image`) when changing code
or documentation. Avoid live NCBI requests in unit tests.