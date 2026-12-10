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

from ivcap_client import (
    DatasetAspect,
    DatasetCollection,
    DatasetEntry,
    resolve_cache_root,
)
from ivcap_service import GenericEvent, InputError, JobContext, getLogger

from .downloads import (
    FASTA_FILE_TYPE,
    _extract_ncbi_files,
    _human_bytes,
    download_artifact,
    ncbi_package_files,
)
from .genome import GenomeDataset
from .roles import SUPPORTED_GENOME_ROLES

logger = getLogger("ivcap-genomics-inputs")

GENOME_CACHE_DIR = "genomes"
MANIFEST_NAME = "manifest.json"


def _is_artifact_urn(urn: str) -> bool:
    return urn.startswith("urn:ivcap:artifact:") or urn.startswith("urn:file://")


def _dataset_aspect(jobCtxt: JobContext, dataset_urn: str, *, parameter: str = "dataset_urn"):
    if dataset_urn.startswith("urn:ivcap:aspect:"):
        return jobCtxt.ivcap.get_aspect(dataset_urn)
    aspects = list(
        jobCtxt.ivcap.list_aspects(
            entity=dataset_urn,
            schema="urn:ivcap:schema:dataset.1",
            limit=2,
        )
    )
    if len(aspects) > 1:
        raise InputError(
            f"multiple dataset aspects found for entity {dataset_urn!r}; use an explicit aspect URN",
            parameter=parameter,
        )
    return aspects[0] if aspects else None


def _genome_dataset(jobCtxt: JobContext, aspect) -> GenomeDataset:
    dataset = DatasetAspect.model_validate(aspect.content)
    scratch_dir = resolve_cache_root()
    collection = DatasetCollection(
        dataset,
        jobCtxt.ivcap,
        scratch_dir=scratch_dir if scratch_dir is not None and scratch_dir.is_dir() else None,
    )
    return GenomeDataset(collection)


def _materialize_from_dataset_aspect(jobCtxt: JobContext, aspect) -> tuple[Path, str]:
    genome_dataset = _genome_dataset(jobCtxt, aspect)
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


@contextmanager
def as_local_genomics_file(
    jobCtxt: JobContext, dataset_urn: str, role: str
) -> Generator[tuple[Path, DatasetEntry], None, None]:
    """Materialize the unique file with ``role`` from a resolved genome dataset.

    ``dataset_urn`` names either a dataset aspect or an entity with exactly one
    ``urn:ivcap:schema:dataset.1`` aspect. ``role`` is an exact *resolved*
    dataset-entry role (for example ``genome-annotation`` or
    ``genome-reference``). Compression is recorded in ``content_encoding``.
    For an NCBI package artifact or a direct FASTA artifact,
    use :func:`local_genome` instead. A dataset entry that only references an
    aspect is not materializable as a file.

    Args:
        jobCtxt: Job context providing the IVCAP client and event reporter.
        dataset_urn: Dataset aspect URN, or an entity URN with one dataset
            aspect attached.
        role: Exact role of the resolved file entry to materialize.

    Yields:
        ``(path, entry)`` where ``path`` is the local file and ``entry`` is
        the selected dataset's ``DatasetEntry`` (including its ``artifact_urn``).
        A mounted ``DATASET_DIR`` file is used when present; otherwise the artifact
        is materialized via the IVCAP client, with ``SCRATCH_DIR`` caching when
        available. Use the path inside the ``with`` block; remote materializations
        may be temporary.

    Raises:
        InputError: The role is empty, no dataset aspect exists, or multiple
            dataset aspects or entries match. Use an explicit aspect URN when
            the entity lookup is ambiguous.
        ValueError: The selected entry has no artifact, or its artifact cannot
            be materialized. Dataset validation errors and artifact-download
            failures also propagate.

    Example:
        with as_local_genomics_file(jobCtxt, dataset_urn, "genome-annotation") as (path, entry):
            process_annotation(path, entry.artifact_urn)
    """
    if not role:
        raise InputError("role must not be empty", parameter="role")
    aspect = _dataset_aspect(jobCtxt, dataset_urn)
    if aspect is None:
        raise InputError(
            f"no dataset aspect found for {dataset_urn!r}; provide a dataset aspect or entity URN",
            parameter="dataset_urn",
        )
    genome_dataset = _genome_dataset(jobCtxt, aspect)
    matches = genome_dataset.collection.list_by_role(role)
    if not matches and role not in SUPPORTED_GENOME_ROLES:
        allowed = ", ".join(sorted(SUPPORTED_GENOME_ROLES))
        raise InputError(
            f"unknown genome role {role!r}; supported roles: {allowed}",
            parameter="role",
        )
    if len(matches) != 1:
        raise InputError(
            f"expected exactly one file with role {role!r} in dataset {dataset_urn!r}; found {len(matches)}",
            parameter="role",
        )
    if not matches[0].artifact_urn:
        raise ValueError(f"dataset entry {matches[0].label!r} does not reference an artifact")
    materialized = genome_dataset.materialize_entry(matches[0].label)
    source = materialized.entry.artifact_urn
    jobCtxt.report.emit(
        GenericEvent(
            name="load-genome",
            options={
                "message": f"Resolved role {role!r} from dataset aspect {aspect.id} to {materialized.path}",
                "role": role,
                "source": source,
                "path": str(materialized.path),
            },
        )
    )
    yield materialized.path, materialized.entry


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
    """Resolve a service input to a local reference FASTA for the duration of a job.

    Use this context manager around the code that reads the FASTA. Resolution
    follows this order:

    1. If ``fasta_urn`` is set, materialize that artifact as a FASTA file.
       ``accession_urn`` is ignored when both arguments are provided. This
       branch does not inspect or extract an archive.
    2. If ``accession_urn`` is an aspect URN, load that dataset aspect. For any
       other ``accession_urn``, first look for a dataset aspect with schema
       ``urn:ivcap:schema:dataset.1`` attached to the named entity. Select the
       dataset's primary reference FASTA (preferring an uncompressed entry),
       materialize it, and materialize any associated FASTA index sidecars.
       A mounted ``DATASET_DIR`` file may be used before fetching an artifact.
    3. If no dataset aspect exists and ``accession_urn`` is an artifact URN
       (including ``urn:file://``), treat the artifact as an NCBI Datasets
       package and extract its ``GENOMIC_NUCLEOTIDE_FASTA`` member. With an
       existing scratch root, reuse a previously extracted member when its
       cache manifest and file are present; otherwise extract the package.

    ``accession_urn`` is an IVCAP entity, aspect, or *package artifact* URN,
    not a bare NCBI assembly accession such as ``GCF_000001735.4``. Import or
    register that assembly first, or supply a direct ``fasta_urn``.

    Args:
        jobCtxt: Service job context; provides the IVCAP client and event
            reporter used for artifact/aspect access and progress reporting.
        fasta_urn: Artifact URN for a FASTA file, or ``None``. Takes priority
            over ``accession_urn``.
        accession_urn: Dataset aspect URN, entity URN with exactly one dataset
            aspect, or an NCBI package artifact URN; or ``None``.

    Yields:
        A ``(path, source)`` tuple. ``path`` is the local FASTA ``Path``;
        ``source`` is the direct ``fasta_urn``, the selected dataset entry's
        artifact/aspect URN, or ``<package artifact URN>#<archive member>``.
        An extracted package member may remain in scratch for later jobs.

    Raises:
        InputError: Neither input is supplied, the entity has multiple
            dataset aspects, or ``accession_urn`` is neither a resolvable
            dataset nor a package artifact URN.
        LookupError: A resolved dataset has no reference FASTA entry.
        ValueError: Dataset content, a local artifact path, or package
            contents cannot be resolved as required.
        FileNotFoundError: A referenced local file or archive member is absent.
        Other artifact-download and archive-extraction errors propagate.

    Note:
        An existing ``SCRATCH_DIR`` (or ``/scratch``) enables reusable local
        artifact and package-member caching. Without scratch, remote downloads
        and extracted package members use temporary paths that are cleaned up
        when their context exits. Do not keep the yielded path beyond the
        ``with`` block unless you manage its lifetime separately. This helper
        selects and materializes a FASTA; it does not validate its sequence
        content. Download/extract steps and dataset/scratch-cache resolutions
        emit events through ``jobCtxt.report``.

    Example:
        ```python
        with local_genome(jobCtxt, req.fasta_urn, req.accession_urn) as (path, source):
            logger.info("Scanning %s from %s", path, source)
            scan_fasta(path)
        ```
    """
    if fasta_urn:
        if accession_urn:
            logger.info("accession_urn ignored: fasta_urn takes precedence")
        with download_artifact(jobCtxt, fasta_urn, "download-fasta") as fasta_path:
            yield fasta_path, fasta_urn
        return

    if accession_urn:
        aspect = _dataset_aspect(jobCtxt, accession_urn, parameter="accession_urn")
        if aspect is not None:
            path, source = _materialize_from_dataset_aspect(jobCtxt, aspect)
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


__all__ = ["as_local_genomics_file", "local_genome"]