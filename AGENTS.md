# AGENTS.md — ivcap-genomics

> For coding agents using or changing this repository. Human-facing task guides
> start in [docs/README.md](docs/README.md); the root [README.md](README.md)
> covers installation. For generic dataset and IVCAP platform APIs, consult the
> [IVCAP Client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
> and [`ivcap_client` on PyPI](https://pypi.org/project/ivcap_client/)
> (or the sibling `../ivcap-client-sdk-python` checkout) instead of inventing wrappers here.

## Scope and repository map

- Python `>=3.11,<4`, Poetry, Pydantic v2. Install with `poetry install`.
- `src/ivcap_genomics/__init__.py`: public exports (including some re-exports
  from `ivcap_client`). Do not duplicate generic dataset models.
- `src/ivcap_genomics/dataset_loader.py`: NCBI loader and source URL preparation.
- `src/ivcap_genomics/ncbi.py`: role handlers and `NCBIDownloader` for draft
  imports. `scripts/import-genome.py` is the local CLI.
- `src/ivcap_genomics/genome.py`: `GenomeDataset` selectors and materialization.
- `src/ivcap_genomics/fasta.py`: indexing, inspection, and safety checks.
- `src/ivcap_genomics/genome_accession.py`: concise Pydantic report summary.
- `src/ivcap_genomics/inputs.py`: `local_genome` context manager for service jobs.
- `tests/`: unit tests; `examples/`: NCBI draft JSON files (network needed to import).

## Correct API choices

| Goal | Use |
| --- | --- |
| Resolve NCBI draft | `ivcap_client.resolve_dataset(draft, ivcap, loaders=[NCBI_DATASET_LOADER])` from `ivcap_genomics.dataset_loader` |
| Import from CLI | `poetry run python scripts/import-genome.py examples/GCF-000001735.4.json` (network + local writes) |
| Read resolved metadata | `ivcap_client.DatasetAspect.model_validate(payload)` and `DatasetCollection(dataset, ivcap)` |
| Select genome FASTA | `GenomeDataset(collection).primary_reference_fasta()` or `.materialize_reference_fasta()` |
| Inspect / validate FASTA | `inspect_fasta(path, source)` then `check_fasta(info, max_bytes=..., allow_iupac=...)` |
| Build index | `build_fai(Path("reference.fna"))` on uncompressed FASTA |
| Summarize NCBI report | `GenomeAccession.from_ncbi_report(report)` (not `from_report`) |
| Fetch report summary from NCBI | `GenomeAccession.for_ncbi_accession("GCF_000001735.4")` (network) |
| Resolve service genome input | `with local_genome(jobCtxt, fasta_urn, accession_urn) as (path, source): ...` |
| Access files from a resolved dataset by role | `with ExitStack() as files: path, meta = files.enter_context(as_local_genomics_file(jobCtxt, dataset_urn, "genome-reference"))` (`meta` is a `DatasetEntry`) |

`NCBI_DATASET_LOADER` is **not** a top-level export; import it from
`ivcap_genomics.dataset_loader`. `DatasetAspect`, `DatasetEntry`, `IVCAP`, and
`resolve_dataset` live in `ivcap_client` (some dataset types are re-exported by
`ivcap_genomics`). The draft source field is spelled `download_mathod` in the
client model. Preserve it. The NCBI import roles are `genome-reference`,
`genome-annotation`, and `genome-report`; these roles are preserved in the
output. Consult `NCBI_IMPORT_ROLES` / `SUPPORTED_GENOME_ROLES` and
`content_encoding`, not a compression prefix in a role. FASTA imports add a
separate `genome-reference-index` entry whose `metadata["reference-genome"]`
contains the FASTA entry label, and reports become **aspects**, not artifacts.
`sequence-report` and `dataset-catalog` are selector conventions; they are not
NCBI import handlers. Keep paths from `as_local_genomics_file` inside the
`ExitStack`; `DATASET_DIR` selects an existing mounted `dataset_path`, while
`SCRATCH_DIR` (or `/scratch`) caches materialized files. `CACHE_DIR` is for
import-time downloads. See the sibling client SDK's
`docs/docs/guides/datasets.md` for the generic dataset behavior.

`entity` is a CLI draft-only top-level field: the script removes it before
`resolve_dataset` and optionally attaches the finished dataset aspect to it.
Do not expect `resolve_dataset` alone to publish a dataset aspect. Report
aspects are attached to `urn:sciansa:genome:<accession>`; when a draft has a
report and an `entity`, they must match. Never treat a bare `GCF_...` string as
`local_genome`'s `accession_urn`: that argument expects an IVCAP aspect/entity
URN or an artifact URN. `fasta_urn` wins when both arguments are supplied.

## Extend source downloads and preparation

- A draft entry's `original_source` selects an `ivcap_client.DatasetLoader`.
  Define `matches(raw_source)` to recognize it; optional
  `prepare_source(raw_source, role)` fills/validates fields *before*
  `OriginalSource` validation; `downloader` constructs a downloader with the
  IVCAP client. Pass loaders in priority order to `resolve_dataset` (the first
  match wins; otherwise the generic downloader handles the URL). See
  `NCBI_DATASET_LOADER` in `src/ivcap_genomics/dataset_loader.py` and the
  [client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
  (dataset guide: `../ivcap-client-sdk-python/docs/docs/guides/datasets.md`
  in a sibling checkout).
- For a new NCBI import role, implement `NCBIRoleHandler` in
  `src/ivcap_genomics/ncbi.py` with `role`, `source_url(accession)`,
  `extract(entry, bundle_path, extract_root, logging) -> Path` and
  `rewrite(entry, upload_path, replacement, logging) -> DatasetEntry`.
  Register via `NCBIDownloader.register_role_handler(handler)`; unregister in
  tests to avoid leaking a global registration. `extract` selects/unwraps the
  downloaded bundle member (built-in handlers consult the NCBI dataset catalog).
  `rewrite` assigns file type, MIME type, content encoding, and preserves the
  input role in the output. Update role constants/consumer selectors if the
  new role is intended to be supported generally.
- A role handler is called *after* the inherited downloader fetches bytes;
  it cannot attach credentials to that request. For authenticated sources,
  supply a custom loader/downloader which authenticates its request (including
  optional size probes); do not embed credentials in source URLs or dataset
  aspects. The generic downloader uses an unauthenticated URL request.
- `NCBIDownloader._select_upload_path` calls the handler's `extract`, gzips
  non-gzip files, and builds an uncompressed `.fai` for the built-in FASTA
  role. `_publish_entry` turns the built-in report into an aspect;
  `_derived_entries` uploads the compressed FASTA index and attaches
  `metadata["reference-genome"]` pointing to the primary entry's label.
  These branches are keyed to built-in roles: registering a new role does not
  automatically add indexes or custom wrangling. Subclass/override the
  preparation, publication, or derived-entry hooks when the workflow needs
  extra extraction, alternate compression, or additional output files.
  Keep generated entry roles independent of encoding; set `content_encoding`.
- Processed-entry manifests can skip preparation on reruns. Change the
  downloader's `_cache_identity()` (and any special manifest key) when output
  semantics change. Test with local ZIP fixtures or mocked responses, including
  fresh and cached paths, bad role/auth cases, metadata, and derived entries;
  never require live NCBI in unit tests. See
  [Importing genomes](docs/docs/importing-genomes.md) for the user workflow.

## Side effects and validation

- `scripts/import-genome.py` and `resolve_dataset` may download large NCBI files
  and write artifacts/aspects. Use mocks or small local fixtures in tests.
- `CACHE_DIR` controls downloader caching; `NCBI_GZIP_LEVEL` (0–9, default 6)
  controls NCBI file/index compression; `IVCAP_LOCAL_DIR` controls local storage
  for the CLI. Scratch/cache behavior for consumers is in `ivcap_client`.
- `build_fai` writes `<FASTA>.fai`; `inspect_fasta` writes an inspection cache;
  `GenomeDataset.materialize_reference_fasta` can copy a matching index.
- Run `make test` (pytest) and `make lint` (ruff) after changes. Tests must not
  rely on live NCBI. If a new API is documented, verify its name/signature in
  `src/` and add or update a test. Read [importing](docs/docs/importing-genomes.md)
  and [using](docs/docs/using-genomes.md) for worked examples. Run
  `make docs-image && make docs-build` after changing published docs.
- `make build` creates fresh distributions locally. `make publish` builds and
  uploads to PyPI; it requires credentials and must not be run just to test a
  change. Set a new version in `pyproject.toml` before releasing.
- `LICENSE` contains the BSD 3-Clause license, `.license.tmpl` defines source
  headers, and `AUTHORS.md` names contributors. Run `make add-license` to
  update headers in `src/ivcap_genomics/*.py` after adding package modules.