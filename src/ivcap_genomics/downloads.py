#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
from __future__ import annotations

import json
import posixpath
import shutil
import tarfile
import tempfile
import zipfile
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from ivcap_client import LocalFileArtifact, resolve_cache_root
from ivcap_client.artifact import Artifact
from ivcap_service import EventReporter, GenericEvent, JobContext

CATALOG_MEMBER = "ncbi_dataset/data/dataset_catalog.json"
DATA_DIR = "ncbi_dataset/data"
FASTA_FILE_TYPE = "GENOMIC_NUCLEOTIDE_FASTA"
GFF_FILE_TYPE = "GFF3"
ZIP_MAGIC = b"PK\x03\x04"

PROGRESS_EVERY_BYTES = 100 << 20
COPY_CHUNK = 1 << 20
TAR_STREAM_MODE = "r|*"


@dataclass(frozen=True)
class NcbiMember:
    path: Path
    member: str


def _human_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    size = n / 1024
    for unit in ("KB", "MB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _percent(downloaded: int, total: int | None) -> str:
    if not total:
        return "unknown"
    return f"{min(downloaded * 100 / total, 100):.1f}%"


def _progress_events(events: EventReporter, urn: str) -> Callable[[int, int | None], None]:
    next_report = PROGRESS_EVERY_BYTES

    def on_progress(downloaded: int, total: int | None) -> None:
        nonlocal next_report
        done = total is not None and downloaded >= total
        if not done and downloaded < next_report:
            return
        next_report = downloaded + PROGRESS_EVERY_BYTES
        events.emit(
            GenericEvent(
                name="download-progress",
                options={
                    "message": (
                        f"Downloading {urn}: {_human_bytes(downloaded)} of "
                        f"{_human_bytes(total) if total else 'unknown size'} ({_percent(downloaded, total)})"
                    ),
                    "downloaded_bytes": downloaded,
                    "total_bytes": total,
                },
            )
        )

    return on_progress


def _copy_member(src, out, total: int | None, progress: Callable[[int, int | None], None] | None) -> None:
    copied = 0
    while True:
        chunk = src.read(COPY_CHUNK)
        if not chunk:
            break
        out.write(chunk)
        copied += len(chunk)
        if progress is not None:
            progress(copied, total)


def _artifact_size(artifact: Artifact | LocalFileArtifact) -> int | None:
    return getattr(artifact, "size", None)


def _artifact_name(artifact: Artifact | LocalFileArtifact) -> str:
    return getattr(artifact, "name", None) or "artifact"


def _cache_key(urn: str) -> str:
    return urn.removeprefix("urn:").replace(":", "_").replace("/", "_")


def _scratch_artifact_path(urn: str, name: str) -> Path:
    scratch_dir = resolve_cache_root()
    if scratch_dir is None:
        raise ValueError("scratch/cache root is not available")
    return scratch_dir / "artifacts" / _cache_key(urn) / Path(name).name


@contextmanager
def download_artifact(
    jobCtxt: JobContext,
    urn: str,
    step_name: str,
) -> Generator[Path, None, None]:
    artifact = jobCtxt.ivcap.get_artifact(urn)
    if isinstance(artifact, LocalFileArtifact):
        yield Path(artifact.as_local_file())
        return

    with jobCtxt.report.step(step_name, f"Downloading artifact {urn}") as ev:
        progress = _progress_events(jobCtxt.report, urn)
        scratch_dir = resolve_cache_root()
        if scratch_dir is not None and scratch_dir.is_dir():
            path = _scratch_artifact_path(urn, _artifact_name(artifact))
            path.parent.mkdir(parents=True, exist_ok=True)
            local = artifact.as_local_file(
                path,
                progress_callback=progress,
                reuse_if_exists=True,
            )
            ev.finished(f"Downloaded to scratch: {local}", size_bytes=Path(local).stat().st_size)
            yield Path(local)
            return

        tmp = tempfile.NamedTemporaryFile(prefix="ivcap-genomics.", delete=False)
        tmp.close()
        tmp_path = Path(tmp.name)
        try:
            local = artifact.as_local_file(tmp_path, progress_callback=progress)
            ev.finished(f"Downloaded to temp file: {local}", size_bytes=Path(local).stat().st_size)
            yield Path(local)
        finally:
            tmp_path.unlink(missing_ok=True)


@contextmanager
def ncbi_package_files(
    jobCtxt: JobContext,
    accession_urn: str,
    file_types: Sequence[str],
) -> Generator[tuple[NcbiMember, ...], None, None]:
    with download_artifact(jobCtxt, accession_urn, "download-accession") as pkg_path:
        dest = Path(tempfile.mkdtemp(prefix="ivcap-genomics.ncbi."))
        try:
            members = _extract_ncbi_files(pkg_path, dest, file_types)
            yield tuple(members)
        finally:
            shutil.rmtree(dest, ignore_errors=True)


def _extract_ncbi_files(
    pkg_path: Path,
    dest: Path,
    file_types: Sequence[str],
    progress: Callable[[int, int | None], None] | None = None,
) -> list[NcbiMember]:
    with pkg_path.open("rb") as fh:
        magic = fh.read(4)
    if magic.startswith(ZIP_MAGIC):
        return _extract_from_zip(pkg_path, dest, file_types, progress)
    return _extract_from_tar(pkg_path, dest, file_types, progress)


def _extract_from_zip(
    zip_path: Path,
    dest: Path,
    file_types: Sequence[str],
    progress: Callable[[int, int | None], None] | None = None,
) -> list[NcbiMember]:
    with zipfile.ZipFile(zip_path) as zf:
        catalog = json.loads(zf.read(CATALOG_MEMBER))
        wanted = _wanted_members(catalog, file_types)
        names = {posixpath.normpath(info.filename): info for info in zf.infolist()}
        for name in wanted:
            if name not in names:
                raise ValueError(f"accession archive is missing {[name]}")
        result = []
        for name in wanted:
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(names[name]) as src, open(target, "wb") as out:
                _copy_member(src, out, names[name].file_size, progress)
            result.append(NcbiMember(target, name))
    return result


def _extract_from_tar(
    tar_path: Path,
    dest: Path,
    file_types: Sequence[str],
    progress: Callable[[int, int | None], None] | None = None,
) -> list[NcbiMember]:
    wanted = _wanted_members(_read_catalog(tar_path), file_types)
    found: dict[str, Path] = {}

    with tarfile.open(tar_path, TAR_STREAM_MODE) as tar:
        for member in tar:
            name = posixpath.normpath(member.name)
            if not member.isfile() or name not in wanted or name in found:
                continue
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            fileobj = tar.extractfile(member)
            if fileobj is None:
                raise ValueError(f"could not read {name!r} from accession archive")
            with open(target, "wb") as out:
                _copy_member(fileobj, out, member.size, progress)
            found[name] = target
            if len(found) == len(wanted):
                break

    missing = [n for n in wanted if n not in found]
    if missing:
        raise ValueError(f"accession archive is missing {missing}")
    return [NcbiMember(found[n], n) for n in wanted]


def _read_catalog(tar_path: Path) -> dict:
    with tarfile.open(tar_path, TAR_STREAM_MODE) as tar:
        for member in tar:
            if member.isfile() and posixpath.normpath(member.name) == CATALOG_MEMBER:
                fileobj = tar.extractfile(member)
                if fileobj is None:
                    break
                return json.loads(fileobj.read())
    raise ValueError(f"accession archive has no {CATALOG_MEMBER!r}")


def _member_name(file_path: str) -> str:
    if posixpath.isabs(file_path) or ".." in file_path.split("/"):
        raise ValueError(f"unsafe path in accession archive: {file_path!r}")
    return posixpath.normpath(posixpath.join(DATA_DIR, file_path))


def _wanted_members(catalog: dict, file_types: Sequence[str]) -> list[str]:
    by_type: dict[str, list[str]] = {t: [] for t in file_types}
    for assembly in catalog.get("assemblies", []):
        for entry in assembly.get("files", []):
            file_type = entry.get("fileType")
            if file_type in by_type:
                by_type[file_type].append(_member_name(entry["filePath"]))
    bad = {t: len(v) for t, v in by_type.items() if len(v) != 1}
    if bad:
        detail = ", ".join(f"{n} of {t}" for t, n in bad.items())
        raise ValueError(
            f"dataset_catalog.json must list exactly one file of each type; found {detail}"
        )
    return [by_type[t][0] for t in file_types]


__all__ = [
    "FASTA_FILE_TYPE",
    "GFF_FILE_TYPE",
    "NcbiMember",
    "_extract_ncbi_files",
    "_human_bytes",
    "download_artifact",
    "ncbi_package_files",
]