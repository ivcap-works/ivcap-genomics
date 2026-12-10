#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
from __future__ import annotations

import gzip
import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from ivcap_client import resolve_cache_root

IUPAC_SAFE_BASES = b"ACGTUNacgtun"
STREAM_READER_CHUNK_SIZE = 1000000
MAX_SAFE_LINE_BYTES = STREAM_READER_CHUNK_SIZE - 1
INSPECT_SUFFIX = ".inspect.json"
GZIP_MAGIC = b"\x1f\x8b"
INSPECT_CACHE_VERSION = 2
FAI_PROGRESS_BYTES = 8 << 20


def build_fai(fna: Path, progress: Callable[[int, int], None] | None = None) -> Path:
    """Index a local, uncompressed FASTA as ``<fna>.fai``.

    Require uniform wrapping within each record; only its final sequence line may
    be shorter or lack a newline. Offsets and line widths are measured in bytes.
    """
    fna = Path(fna)
    fai = fna.with_name(f"{fna.name}.fai")
    total = fna.stat().st_size
    next_report = FAI_PROGRESS_BYTES
    rows: list[tuple[str, int, int, int, int]] = []
    name: str | None = None
    length = offset = bases_per_line = bytes_per_line = 0
    last_bases = last_width = 0

    with fna.open("rb") as fh:
        if fh.read(2) == GZIP_MAGIC:
            raise ValueError(f"index the uncompressed FASTA, not the gzip file: {fna}")
        fh.seek(0)
        for raw in fh:
            read = fh.tell()
            line_start = read - len(raw)
            if raw.startswith(b">"):
                if name is not None:
                    if length == 0:
                        raise ValueError(f"FASTA record {name!r} has no sequence")
                    if last_bases > bases_per_line:
                        raise ValueError(f"inconsistent sequence line wrapping in FASTA record {name!r}")
                    rows.append((name, length, offset, bases_per_line, bytes_per_line))
                fields = raw[1:].split()
                if not fields:
                    raise ValueError(f"FASTA header at byte {line_start} has no name")
                name = fields[0].decode("utf-8")
                length = bases_per_line = bytes_per_line = last_bases = last_width = 0
                offset = read
            else:
                if name is None:
                    raise ValueError(f"sequence before the first FASTA header at byte {line_start}")
                sequence = raw.rstrip(b"\r\n")
                if not sequence or any(c in sequence for c in (b" ", b"\t", b"\r")):
                    raise ValueError(f"invalid sequence line in FASTA record {name!r} at byte {line_start}")
                if last_bases and (last_bases != bases_per_line or last_width != bytes_per_line):
                    raise ValueError(f"inconsistent sequence line wrapping in FASTA record {name!r}")
                if not bases_per_line:
                    bases_per_line, bytes_per_line = len(sequence), len(raw)
                last_bases, last_width = len(sequence), len(raw)
                length += last_bases
            if progress is not None and read >= next_report and read < total:
                progress(read, total)
                next_report = read + FAI_PROGRESS_BYTES

    if name is None:
        raise ValueError(f"FASTA has no records: {fna}")
    if length == 0:
        raise ValueError(f"FASTA record {name!r} has no sequence")
    if last_bases > bases_per_line:
        raise ValueError(f"inconsistent sequence line wrapping in FASTA record {name!r}")
    rows.append((name, length, offset, bases_per_line, bytes_per_line))

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=fai.parent, prefix=f".{fai.name}.", delete=False) as out:
            temp_path = Path(out.name)
            for row in rows:
                out.write("\t".join(map(str, row)) + "\n")
        os.replace(temp_path, fai)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    if progress is not None:
        progress(total, total)
    return fai


@dataclass(frozen=True)
class FastaInfo:
    path: Path
    source: str
    size_bytes: int
    contigs: int
    has_iupac: bool
    iupac_detail: str
    max_line_bytes: int = 0

    def public_dict(self) -> dict:
        return {
            "source": self.source,
            "size_bytes": self.size_bytes,
            "contigs": self.contigs,
            "has_iupac": self.has_iupac,
            "iupac_detail": self.iupac_detail,
            "max_line_bytes": self.max_line_bytes,
        }


def inspect_fasta(path: Path, source: str, progress=None) -> FastaInfo:
    cached = _cached_inspection(path, source)
    if cached is not None:
        return cached

    contigs, has_iupac, iupac_detail, max_line_bytes = _scan_fasta(path, progress)
    stat = path.stat()
    info = FastaInfo(
        path=path,
        source=source,
        size_bytes=stat.st_size,
        contigs=contigs,
        has_iupac=has_iupac,
        iupac_detail=iupac_detail,
        max_line_bytes=max_line_bytes,
    )
    _inspect_cache(path).write_text(
        json.dumps(
            {
                "version": INSPECT_CACHE_VERSION,
                "file_size": stat.st_size,
                "file_mtime_ns": stat.st_mtime_ns,
                "contigs": contigs,
                "has_iupac": has_iupac,
                "iupac_detail": iupac_detail,
                "max_line_bytes": max_line_bytes,
            }
        )
    )
    return info


def check_fasta(info: FastaInfo, max_bytes: int | None, allow_iupac: bool) -> list[str]:
    if max_bytes is not None and info.size_bytes > max_bytes:
        raise ValueError(
            f"genome from {info.source!r} is {info.size_bytes} bytes, above the "
            f"MAX_GENOME_BYTES limit of {max_bytes}. The scanner loads the entire genome "
            f"into RAM, so raise the limit only if the host has the memory to match."
        )

    if info.max_line_bytes > MAX_SAFE_LINE_BYTES:
        raise ValueError(
            f"genome from {info.source!r} has a sequence line of {info.max_line_bytes} "
            f"bytes, above the {MAX_SAFE_LINE_BYTES} the scanner's reader can hold. It "
            f"abandons the file at the first such line and returns partial counts with "
            f"exit code 0, so this cannot be detected from the results. Rewrap the FASTA "
            f"to <=60 columns, e.g. `seqkit seq -w 60 in.fa > out.fa`."
        )

    if info.has_iupac and not allow_iupac:
        raise ValueError(
            f"genome from {info.source!r} contains IUPAC ambiguity codes ({info.iupac_detail}), "
            f"which silently truncate the minus-strand scan of the affected contig and "
            f"undercount off-targets. Set allow_iupac=True to scan anyway (results "
            f"will carry a warning), or supply a genome using only ACGTUN."
        )

    warnings: list[str] = []
    if info.has_iupac:
        warnings.append(
            f"Genome from {info.source!r} contains IUPAC ambiguity codes ({info.iupac_detail}). "
            f"The minus strand of affected contigs is only scanned up to the first such code, "
            f"so off-target counts may be undercounts."
        )
    return warnings


GenomeInfo = FastaInfo
check_genome = check_fasta


def _inspect_cache(path: Path) -> Path:
    scratch_dir = resolve_cache_root()
    if scratch_dir is not None and scratch_dir.is_dir():
        key = re.sub(r"[^A-Za-z0-9._-]", "_", str(path.resolve()))
        cache_dir = scratch_dir / "inspect-cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / f"{key}{INSPECT_SUFFIX}"
    return path.with_name(path.name + INSPECT_SUFFIX)


def _cached_inspection(path: Path, source: str) -> FastaInfo | None:
    cache = _inspect_cache(path)
    if not cache.is_file():
        return None
    stat = path.stat()
    data = json.loads(cache.read_text())
    if data.get("version") != INSPECT_CACHE_VERSION:
        return None
    if data["file_size"] != stat.st_size or data["file_mtime_ns"] != stat.st_mtime_ns:
        return None
    if "max_line_bytes" not in data:
        return None
    return FastaInfo(
        path=path,
        source=source,
        size_bytes=stat.st_size,
        contigs=data["contigs"],
        has_iupac=data["has_iupac"],
        iupac_detail=data["iupac_detail"],
        max_line_bytes=data["max_line_bytes"],
    )


def _scan_fasta(path: Path, progress=None) -> tuple[int, bool, str, int]:
    contigs = 0
    offenders: set[str] = set()
    offending_contig = ""
    current_contig = ""
    max_line = 0

    total = path.stat().st_size
    next_report = 0.05
    read = 0

    with path.open("rb") as raw_fh:
        magic = raw_fh.read(2)
        raw_fh.seek(0)
        seq_fh = gzip.open(raw_fh, "rb") if magic == GZIP_MAGIC else raw_fh
        with seq_fh:
            for raw in seq_fh:
                if magic == GZIP_MAGIC:
                    read = raw_fh.tell()
                else:
                    read += len(raw)
                if progress and total and read / total >= next_report:
                    progress(min(read, total), total)
                    next_report += 0.05
                line = raw.strip()
                if not line:
                    continue
                if line.startswith(b">"):
                    contigs += 1
                    current_contig = (
                        line[1:].split()[0].decode("utf-8", "replace") if len(line) > 1 else ""
                    )
                    continue
                if len(line) > max_line:
                    max_line = len(line)
                leftover = line.translate(None, IUPAC_SAFE_BASES)
                if leftover:
                    if not offenders:
                        offending_contig = current_contig
                    offenders.update(chr(b) for b in set(leftover))

    if offenders:
        codes = ",".join(sorted(offenders))
        detail = (
            f"e.g. {codes} in contig {offending_contig!r}"
            if offending_contig
            else f"e.g. {codes}"
        )
        return contigs, True, detail, max_line
    return contigs, False, "", max_line


__all__ = [
    "FastaInfo",
    "GenomeInfo",
    "IUPAC_SAFE_BASES",
    "INSPECT_SUFFIX",
    "MAX_SAFE_LINE_BYTES",
    "STREAM_READER_CHUNK_SIZE",
    "build_fai",
    "check_genome",
    "check_fasta",
    "inspect_fasta",
]