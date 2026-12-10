# ivcap-genomics documentation

`ivcap-genomics` extends `ivcap-client` datasets with NCBI genome imports, FASTA
handling, and assembly summaries. Start with the root [README](../README.md) for
installation and a quick example. The published site starts at
[`docs/index.md`](docs/index.md).

| Task | Guide |
| --- | --- |
| Import an NCBI assembly into local IVCAP storage | [Importing genomes](docs/importing-genomes.md) |
| Select, materialize, and inspect an existing genome | [Using genomes](docs/using-genomes.md) |
| Work on this codebase with a coding agent | [AGENTS.md](../AGENTS.md) |

Generic `DatasetAspect`, `DatasetEntry`, `DatasetCollection`, `resolve_dataset`,
and `IVCAP` behavior belongs to the sibling `ivcap-client-sdk-python` project;
its dataset guide is the reference for non-genome datasets.

## Build locally

With Docker running, from the repository root:

```sh
make docs-image
make docs-build
make docs-serve  # http://localhost:8000
```

`docs-build` runs MkDocs in strict mode and writes `docs/site/`. Use
`make docs-clean` to delete the generated site. The GitHub Actions workflow
builds on pull requests and pushes to `main` and publishes pushes to `main`
to the `gh-pages` branch. Configure GitHub Pages to **Deploy from a branch**,
branch `gh-pages`, folder `/ (root)`; allow Actions to write repository contents.