#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
"""NCBI plugin for the generic ivcap-client dataset resolver."""

from __future__ import annotations

from typing import Any

from ivcap_client import DatasetLoader

from .ncbi import NCBIDownloader


def _is_ncbi(source: dict[str, Any]) -> bool:
    return source.get("source") == "NCBI Datasets" or source.get("download_mathod") in {
        "ncbi-datasets", "ncbi-report"
    }


def _prepare_ncbi_source(source: dict[str, Any], role: str | None) -> dict[str, Any]:
    method = source.get("download_mathod")
    if method in {"ncbi-datasets", "ncbi-report"}:
        if not role:
            raise ValueError("NCBI entry requires a role to construct its source URL")
        if role not in NCBIDownloader.role_handlers():
            allowed = ", ".join(sorted(NCBIDownloader.role_handlers()))
            raise ValueError(f"unsupported NCBI role {role!r}; supported import roles: {allowed}")
        accession = source.get("ncbi:accession")
        if not isinstance(accession, str) or not accession.strip():
            if not source.get("url"):
                raise ValueError("NCBI entry requires ncbi:accession to construct its source URL")
        elif not source.get("url"):
            source["url"] = NCBIDownloader.source_url(accession, role)
        source.setdefault("source", "NCBI Datasets")
    return source


NCBI_DATASET_LOADER = DatasetLoader(
    matches=_is_ncbi,
    downloader=NCBIDownloader,
    prepare_source=_prepare_ncbi_source,
)