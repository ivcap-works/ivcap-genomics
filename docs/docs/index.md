# IVCAP Genomics

`ivcap-genomics` adds genome-specific helpers on top of `ivcap-client`'s
generic dataset models and loaders. It supports NCBI draft imports, FASTA
selection and validation, and concise assembly summaries.

!!! tip "Coding agent? Start here"

    Read the repository's **[AGENTS.md](https://github.com/ivcap-works/ivcap-genomics/blob/main/AGENTS.md)**
    before changing code or using the library in an agent workflow. It is the
    authoritative agent reference; the [agent guide](agent.md) is a short summary.

Install this package in a checkout with `poetry install`. Then choose a guide:

- [Importing genomes](importing-genomes.md): draft format, NCBI roles, aspects,
  artifacts, and caching.
- [Using genomes](using-genomes.md): materialize and inspect FASTA, build an
  index, summarize reports, and resolve service inputs.
- [Agent guide](agent.md): API names and important constraints for coding agents.

For generic IVCAP client and dataset APIs, refer to the
[IVCAP Client SDK documentation](https://ivcap-works.github.io/ivcap-client-sdk-python/)
and the [`ivcap_client` PyPI entry](https://pypi.org/project/ivcap_client/).