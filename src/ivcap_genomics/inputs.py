#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
from __future__ import annotations

import json
import re
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from ivcap_client import DatasetAspect, DatasetCollection, resolve_cache_root
from ivcap_service import GenericEvent, InputError, JobContext, getLogger

from .downloads import (
    FASTA_FILE_TYPE,
    _extract_ncbi_files,
    _human_bytes,
    download_artifact,
    ncbi_package_files,
)
from .genome import GenomeDataset

logger = getLogger("ivcap-genomics-inputs")

GENOME_CACHE_DIR = "genomes"
MANIFEST_NAME = "manifest.json"


def _is_artifact_urn(urn: str) -> bool:
    return urn.startswith("urn:ivcap:artifact:") or urn.startswith("urn:file://")


def _materialize_from_dataset_aspect(jobCtxt: JobContext, aspect) -> tuple[Path, str]:
    dataset = DatasetAspect.model_validate(aspect.content)
    scratch_dir = resolve_cache_root()
    collection = DatasetCollection(
        dataset,
        jobCtxt.ivcap,
        scratch_dir=scratch_dir if scratch_dir is not None and scratch_dir.is_dir() else None,
    )
    genome_dataset = GenomeDataset(collection)

    materialized = genome_dataset.materialize_reference_fasta()
    source = (
        materialized.entry.artifact_urn
        or materialized.entry.aspect_urn
        or aspect.id
    )
    jobCtxt.report.emit(
        GenericEvent(
            name="load-genome",
            options={
                "message": f"Resolved genome from dataset aspect {aspect.id} to {materialized.path}",
                "source": source,
                "path": str(materialized.path),
            },
        )
    )
    return materialized.path, source


def _cache_dir(accession_urn: str) -> Path:
    scratch_dir = resolve_cache_root()
    if scratch_dir is None:
        raise ValueError("scratch/cache root is not available")
    key = re.sub(r"[^A-Za-z0-9._-]", "_", accession_urn)
    return scratch_dir / GENOME_CACHE_DIR / key


def _cached_member(cache: Path) -> str | None:
    manifest = cache / MANIFEST_NAME
    if not manifest.is_file():
        return None
    member = json.loads(manifest.read_text())["member"]
    return member if (cache / member).is_file() else None


def _extract_fasta_step(jobCtxt: JobContext, pkg_path: Path, dest: Path):
    with jobCtxt.report.step("extract-fasta", "Extracting genome FASTA from package") as ev:
        started = time.monotonic()

        def progress(copied: int, total: int | None) -> None:
            total_text = _human_bytes(total) if total else "unknown size"
            ev.info(
                {
                    "message": f"Extracted {_human_bytes(copied)} of {total_text}",
                    "copied_bytes": copied,
                    "total_bytes": total,
                }
            )

        (fasta,) = _extract_ncbi_files(pkg_path, dest, (FASTA_FILE_TYPE,), progress)
        ev.finished(
            f"Extracted {fasta.member} in {time.monotonic() - started:.1f}s",
            size_bytes=fasta.path.stat().st_size,
        )
    return [fasta]


@contextmanager
def _scratch_accession_fasta(
    jobCtxt: JobContext, accession_urn: str
) -> Generator[tuple[Path, str], None, None]:
    cache = _cache_dir(accession_urn)
    member = _cached_member(cache)
    if member is not None:
        logger.info("genome FASTA for %s already in scratch, skipping download", accession_urn)
        jobCtxt.report.emit(
            GenericEvent(
                name="load-genome",
                options={
                    "message": f"Reusing genome FASTA for {accession_urn} from scratch cache",
                    "source": accession_urn,
                    "path": str(cache / member),
                },
            )
        )
        yield cache / member, f"{accession_urn}#{member}"
        return

    with download_artifact(jobCtxt, accession_urn, "download-accession") as pkg_path:
        cache.mkdir(parents=True, exist_ok=True)
        (fasta,) = _extract_fasta_step(jobCtxt, pkg_path, cache)
        (cache / MANIFEST_NAME).write_text(json.dumps({"member": fasta.member}))
        scratch_dir = resolve_cache_root()
        if scratch_dir is not None and pkg_path.is_relative_to(scratch_dir):
            pkg_path.unlink(missing_ok=True)

    yield fasta.path, f"{accession_urn}#{fasta.member}"


@contextmanager
def local_genome(
    jobCtxt: JobContext,
    fasta_urn: str | None,
    accession_urn: str | None,
) -> Generator[tuple[Path, str], None, None]:
    if fasta_urn:
        if accession_urn:
            logger.info("accession_urn ignored: fasta_urn takes precedence")
        with download_artifact(jobCtxt, fasta_urn, "download-fasta") as fasta_path:
            yield fasta_path, fasta_urn
        return

    if accession_urn:
        if accession_urn.startswith("urn:ivcap:aspect:"):
            aspect = jobCtxt.ivcap.get_aspect(accession_urn)
            path, source = _materialize_from_dataset_aspect(jobCtxt, aspect)
            yield path, source
            return

        aspects = list(
            jobCtxt.ivcap.list_aspects(
                entity=accession_urn,
                schema="urn:ivcap:schema:dataset.1",
                limit=2,
            )
        )
        if aspects:
            if len(aspects) > 1:
                raise InputError(
                    f"multiple dataset aspects found for entity {accession_urn!r}; use an explicit aspect URN"
                    , parameter="accession_urn"
                )
            path, source = _materialize_from_dataset_aspect(jobCtxt, aspects[0])
            yield path, source
            return

        if not _is_artifact_urn(accession_urn):
            raise InputError(
                f"no dataset aspect found for accession_urn {accession_urn!r}, and it is not an artifact URN or aspect URN. "
                "Provide an explicit dataset aspect URN, a FASTA artifact URN via fasta_urn, or import/register the dataset first.",
                parameter="accession_urn",
            )

        scratch_dir = resolve_cache_root()
        if scratch_dir is not None and scratch_dir.is_dir():
            with _scratch_accession_fasta(jobCtxt, accession_urn) as (path, source):
                yield path, source
            return
        with ncbi_package_files(jobCtxt, accession_urn, (FASTA_FILE_TYPE,)) as (fasta,):
            yield fasta.path, f"{accession_urn}#{fasta.member}"
        return

    raise InputError("provide either fasta_urn or accession_urn")


__all__ = ["local_genome"]