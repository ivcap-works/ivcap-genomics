# Agent guide

The repository root **[AGENTS.md](https://github.com/ivcap-works/ivcap-genomics/blob/main/AGENTS.md)**
is the authoritative coding-agent reference. Read it before making changes.
This page summarizes the most important API distinctions for readers of the
published documentation.

- Import NCBI drafts with `ivcap_client.resolve_dataset(draft, ivcap,
  loaders=[NCBI_DATASET_LOADER])`; import `NCBI_DATASET_LOADER` from
  `ivcap_genomics.dataset_loader`.
- NCBI draft and resolved roles are `genome-reference`, `genome-annotation`,
  and `genome-report` (see `NCBI_IMPORT_ROLES`). The generated index uses
  `genome-reference-index` and `metadata["reference-genome"]` holds the
  reference FASTA entry label. Compression is in `content_encoding`, not the role.
  Keep the upstream field spelling `download_mathod`; it is not
  `download_method`.
- The importer creates artifacts for FASTA and GFF, an aspect for the report,
  and a separate compressed FASTA index artifact. `resolve_dataset` does not
  attach the completed dataset aspect to an entity by itself.
- Consume resolved datasets with `ivcap_client.DatasetCollection` and
  `ivcap_genomics.GenomeDataset`. Do not materialize an aspect-only report entry.
- In service code, keep `as_local_genomics_file(jobCtxt, dataset_urn,
  "genome-reference")` inside an `ExitStack` using `files.enter_context(...)`.
  It returns `(Path, DatasetEntry)`; `DATASET_DIR` is for mounted `dataset_path`
  files, while `SCRATCH_DIR` caches materialized artifacts. See
  [Using genomes](using-genomes.md) for roles and a complete example.
- The report summary constructor is `GenomeAccession.from_ncbi_report`, not
  `from_report`. `for_ncbi_accession` fetches from NCBI.
- `build_fai` requires uncompressed FASTA. `local_genome` expects IVCAP URNs,
  not raw NCBI accession strings; keep file usage inside its context manager.
- Extending imports? See [Add a source or preparation handler](importing-genomes.md#add-a-source-or-preparation-handler)
  and the root [AGENTS.md](https://github.com/ivcap-works/ivcap-genomics/blob/main/AGENTS.md):
  register an `NCBIRoleHandler` for new NCBI bundle roles; use a custom
  `DatasetLoader`/downloader for other sources or authenticated downloads.
  The role handler runs *after* the download, so it cannot add auth headers.
  For custom extraction, gzip policies, or additional indexes, extend the
  downloader's processing/derived-entry hooks and invalidate stale cache
  manifests. Test with local fixtures, not live NCBI.

See [Importing genomes](importing-genomes.md) and
[Using genomes](using-genomes.md) for complete examples. Run `make test`,
`make lint`, and `make docs-build` (after `make docs-image`) when changing code
or documentation. Avoid live NCBI requests in unit tests.