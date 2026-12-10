#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
from __future__ import annotations

import gzip
import json
import os
import shutil
import time
from logging import Logger
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from ivcap_client import DatasetEntry, DefaultDatasetEntryDownloader

from .downloads import FASTA_FILE_TYPE, GFF_FILE_TYPE, _extract_ncbi_files, _human_bytes
from .fasta import build_fai
from .roles import (
    GENOME_ANNOTATION,
    GENOME_REFERENCE,
    GENOME_REFERENCE_INDEX,
    GENOME_REPORT,
)

GZIP_CHUNK_BYTES = 1 << 20
GZIP_PROGRESS_INTERVAL_S = 10.0
FAI_PROGRESS_INTERVAL_S = 10.0
GZIP_LEVEL_ENV = "NCBI_GZIP_LEVEL"
NCBI_DOWNLOAD_URL = "https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/{accession}/download?include_annotation_type={kind}"
NCBI_REPORT_URL = "https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/{accession}/dataset_report"
NCBI_REPORT_SCHEMA = "urn:ivcap:schema:ncbi.assembly-data-report.1"


class NCBIRoleHandler(Protocol):
    role: str

    def source_url(self, accession: str) -> str:
        """Build the NCBI download URL for this role."""

    def extract(self, entry: DatasetEntry, bundle_path: Path, extract_root: Path, logging: Logger) -> Path:
        """Extract and return the concrete file from an NCBI bundle to upload."""

    def rewrite(self, entry: DatasetEntry, upload_path: Path, replacement: DatasetEntry, logging: Logger) -> DatasetEntry:
        """Rewrite the replacement entry after upload-specific metadata has been filled."""


class GenomeFastaRoleHandler:
    role = GENOME_REFERENCE

    def source_url(self, accession: str) -> str:
        return NCBI_DOWNLOAD_URL.format(accession=quote(accession, safe=""), kind="GENOME_FASTA")

    def extract(self, entry: DatasetEntry, bundle_path: Path, extract_root: Path, logging: Logger) -> Path:
        logging.info(
            "extracting NCBI bundle member for label=%s role=%s file_type=%s from %s",
            entry.label,
            self.role,
            FASTA_FILE_TYPE,
            bundle_path,
        )
        members = _extract_ncbi_files(bundle_path, extract_root, [FASTA_FILE_TYPE])
        return members[0].path

    def rewrite(self, entry: DatasetEntry, upload_path: Path, replacement: DatasetEntry, logging: Logger) -> DatasetEntry:
        suffixes = upload_path.suffixes
        is_gzip = ".gz" in suffixes
        updated = replacement.model_copy(
            update={
                "title": entry.title or upload_path.name,
                "role": entry.role,
                "type": "reference-fasta-gzip" if is_gzip else "reference-fasta",
                "content_type": "chemical/seq-na-fasta",
                "content_encoding": "gzip" if is_gzip else None,
            }
        )
        logging.info(
            "rewrote NCBI dataset entry label=%s title=%s role=%s type=%s",
            updated.label,
            updated.title,
            updated.role,
            updated.type,
        )
        return updated


class GenomeGffRoleHandler:
    role = GENOME_ANNOTATION

    def source_url(self, accession: str) -> str:
        return NCBI_DOWNLOAD_URL.format(accession=quote(accession, safe=""), kind="GENOME_GFF")

    def extract(self, entry: DatasetEntry, bundle_path: Path, extract_root: Path, logging: Logger) -> Path:
        logging.info(
            "extracting NCBI bundle member for label=%s role=%s file_type=%s from %s",
            entry.label,
            self.role,
            GFF_FILE_TYPE,
            bundle_path,
        )
        members = _extract_ncbi_files(bundle_path, extract_root, [GFF_FILE_TYPE])
        return members[0].path

    def rewrite(self, entry: DatasetEntry, upload_path: Path, replacement: DatasetEntry, logging: Logger) -> DatasetEntry:
        updated = replacement.model_copy(
            update={
                "title": entry.title or upload_path.name,
                "role": entry.role,
                "type": "gff",
                "content_type": "text/gff3",
                "content_encoding": "gzip",
            }
        )
        logging.info(
            "rewrote NCBI dataset entry label=%s title=%s role=%s type=%s",
            updated.label,
            updated.title,
            updated.role,
            updated.type,
        )
        return updated


class GenomeReportRoleHandler:
    role = GENOME_REPORT

    def source_url(self, accession: str) -> str:
        return NCBI_REPORT_URL.format(accession=quote(accession, safe=""))

    def extract(self, entry: DatasetEntry, bundle_path: Path, extract_root: Path, logging: Logger) -> Path:
        report = json.loads(bundle_path.read_text())
        if not isinstance(report, dict) or not isinstance(report.get("reports"), list) or not report["reports"] or not isinstance(report["reports"][0], dict):
            raise ValueError(f"NCBI dataset report has no reports for entry {entry.label!r}")
        return bundle_path

    def rewrite(self, entry: DatasetEntry, upload_path: Path, replacement: DatasetEntry, logging: Logger) -> DatasetEntry:
        return replacement.model_copy(
            update={
                "title": entry.title or upload_path.name,
                "role": self.role,
                "type": "json",
                "content_type": "application/json",
                "content_encoding": None,
            }
        )


class NCBIDownloader(DefaultDatasetEntryDownloader):
    _role_handlers: dict[str, NCBIRoleHandler] = {}

    @staticmethod
    def _gzip_level() -> int:
        raw = os.environ.get(GZIP_LEVEL_ENV, "6")
        try:
            level = int(raw)
        except ValueError as exc:
            raise ValueError(f"{GZIP_LEVEL_ENV} must be an integer from 0 to 9, got {raw!r}") from exc
        if not 0 <= level <= 9:
            raise ValueError(f"{GZIP_LEVEL_ENV} must be an integer from 0 to 9, got {raw!r}")
        return level

    def _cache_identity(self) -> str:
        # Older manifests replaced descriptive titles with extracted filenames.
        return f"{super()._cache_identity()}:roles-v4:fai-v3:level-{self._gzip_level()}"

    def _entry_manifest_path(self, cache_dir: Path, entry: DatasetEntry) -> Path:
        if entry.role != GenomeReportRoleHandler.role:
            return super()._entry_manifest_path(cache_dir, entry)
        key = self._entry_cache_key(entry, f"{super()._cache_identity()}:roles-v4:report-aspect-v1")
        return cache_dir / f"{self._sanitize_filename(entry.label)}.{key}.entry.json"

    def _artifact_name(self, entry: DatasetEntry, upload_path: Path, logging: Logger) -> str:
        suffix = "".join(upload_path.suffixes[-2:])
        return f"{entry.label}-gzip{self._gzip_level()}{suffix}"

    def _prepare_download(self, entry: DatasetEntry, logging: Logger):
        self._handler_for(entry)
        if entry.role != GenomeReportRoleHandler.role:
            self._gzip_level()
        return super()._prepare_download(entry, logging)

    def _load_cached_entries(self, cache_dir, entry, logging):
        # A cached replacement must retain the input role as well as the new sidecar role.
        cached = super()._load_cached_entries(cache_dir, entry, logging)
        if cached and (cached[0].role != entry.role or (
            entry.role == GENOME_REFERENCE
            and (len(cached) != 2 or cached[1].role != GENOME_REFERENCE_INDEX
                 or cached[1].metadata.get("reference-genome") != cached[0].label)
        )):
            logging.warning("ignoring cached entries with outdated roles for label=%s", entry.label)
            return None
        return cached

    @classmethod
    def register_role_handler(cls, handler: NCBIRoleHandler) -> None:
        cls._role_handlers[handler.role] = handler

    @classmethod
    def unregister_role_handler(cls, role: str) -> None:
        cls._role_handlers.pop(role, None)

    @classmethod
    def role_handlers(cls) -> dict[str, NCBIRoleHandler]:
        return dict(cls._role_handlers)

    @classmethod
    def source_url(cls, accession: str, role: str) -> str:
        if not accession.strip():
            raise ValueError("ncbi:accession must not be empty")
        try:
            handler = cls._role_handlers[role]
        except KeyError as exc:
            allowed = ", ".join(sorted(cls._role_handlers)) or "<none>"
            raise ValueError(
                f"NCBI downloader has no registered handler for role {role!r}; allowed roles: {allowed}"
            ) from exc
        return handler.source_url(accession.strip())

    def _handler_for(self, entry: DatasetEntry) -> NCBIRoleHandler:
        if not entry.role:
            raise ValueError("NCBI downloader requires dataset entries to define a role")
        try:
            return self._role_handlers[entry.role]
        except KeyError as exc:
            allowed = ", ".join(sorted(self._role_handlers)) or "<none>"
            raise ValueError(
                f"NCBI downloader has no registered handler for role {entry.role!r}; allowed roles: {allowed}"
            ) from exc

    def _select_upload_path(
        self,
        entry: DatasetEntry,
        downloaded_path: Path,
        workspace: Path,
        logging: Logger,
    ) -> Path:
        handler = self._handler_for(entry)
        extract_root = workspace / f"{downloaded_path.name}.extracted"
        extracted = handler.extract(entry, downloaded_path, extract_root, logging)
        if entry.role == GenomeReportRoleHandler.role:
            return extracted
        if entry.role == GenomeFastaRoleHandler.role:
            if extracted.suffix.lower() == ".gz":
                plain = extracted.with_suffix("")
                logging.info("decompressing NCBI FASTA for indexing label=%s path=%s", entry.label, plain)
                with gzip.open(extracted, "rb") as src, plain.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            else:
                plain = extracted
            logging.info(
                "building FASTA index for label=%s path=%s total=%s",
                entry.label,
                plain,
                _human_bytes(plain.stat().st_size),
            )
            last_report = time.monotonic()

            def index_progress(read: int, total: int) -> None:
                nonlocal last_report
                now = time.monotonic()
                if read < total and now - last_report < FAI_PROGRESS_INTERVAL_S:
                    return
                logging.info(
                    "FASTA index progress label=%s processed=%s of %s (%.1f%%)",
                    entry.label,
                    _human_bytes(read),
                    _human_bytes(total),
                    read * 100 / total,
                )
                last_report = now

            build_fai(plain, progress=index_progress)
        if extracted.suffix.lower() == ".gz":
            return extracted
        gz_path = extracted.with_name(f"{extracted.name}.gz")
        total = extracted.stat().st_size
        level = self._gzip_level()
        logging.info(
            "gzipping extracted NCBI file for label=%s source=%s target=%s total=%s level=%d",
            entry.label,
            extracted,
            gz_path,
            _human_bytes(total),
            level,
        )
        copied = 0
        last_report = time.monotonic()
        try:
            with extracted.open("rb") as src, gzip.open(gz_path, "wb", compresslevel=level) as dst:
                while chunk := src.read(GZIP_CHUNK_BYTES):
                    dst.write(chunk)
                    copied += len(chunk)
                    now = time.monotonic()
                    if copied < total and now - last_report >= GZIP_PROGRESS_INTERVAL_S:
                        logging.info(
                            "gzip progress label=%s processed=%s of %s (%.1f%%)",
                            entry.label,
                            _human_bytes(copied),
                            _human_bytes(total),
                            copied * 100 / total,
                        )
                        last_report = now
        except Exception:
            gz_path.unlink(missing_ok=True)
            raise
        logging.info("gzip complete label=%s processed=%s of %s (100.0%%)", entry.label, _human_bytes(copied), _human_bytes(total))
        return gz_path

    def _publish_entry(self, entry: DatasetEntry, upload_path: Path, headers, logging: Logger) -> DatasetEntry:
        if entry.role != GenomeReportRoleHandler.role:
            return super()._publish_entry(entry, upload_path, headers, logging)
        report = json.loads(upload_path.read_text())["reports"][0]
        accession = report.get("accession")
        if not isinstance(accession, str) or not accession:
            raise ValueError(f"NCBI dataset report for {entry.label!r} is missing an accession")
        requested = (entry.original_source.model_extra or {}).get("ncbi:accession") if entry.original_source else None
        if requested and requested != accession:
            raise ValueError(f"NCBI dataset report accession {accession!r} does not match {requested!r}")
        content = {**report, "$schema": NCBI_REPORT_SCHEMA}
        entity = f"urn:sciansa:genome:{accession}"
        logging.info("creating NCBI report aspect for label=%s entity=%s schema=%s", entry.label, entity, NCBI_REPORT_SCHEMA)
        aspect = self.ivcap.add_aspect(entity, content, schema=NCBI_REPORT_SCHEMA)
        replacement = entry.model_copy(
            update={"aspect_urn": aspect.id, "artifact_urn": None, "size_bytes": None}
        )
        return self._handler_for(entry).rewrite(entry, upload_path, replacement, logging)

    def _derived_entries(
        self, entry: DatasetEntry, downloaded_path: Path, upload_path: Path,
        workspace: Path, replacement: DatasetEntry, logging: Logger,
    ) -> list[DatasetEntry]:
        if entry.role != GenomeFastaRoleHandler.role:
            return []
        plain = upload_path.with_suffix("")
        fai = plain.with_name(f"{plain.name}.fai")
        gz_fai = fai.with_name(f"{fai.name}.gz")
        with fai.open("rb") as src, gzip.open(gz_fai, "wb", compresslevel=self._gzip_level()) as dst:
            shutil.copyfileobj(src, dst)

        label = f"{entry.label}-fai"
        artifact_name = f"{self._artifact_name(entry, upload_path, logging).removesuffix('.gz')}.fai.gz"
        logging.info("uploading FASTA index for label=%s name=%s size=%s", entry.label, artifact_name, _human_bytes(gz_fai.stat().st_size))
        artifact = self.ivcap.upload_artifact(name=artifact_name, file_path=str(gz_fai))
        index = DatasetEntry(
            label=label,
            title=gz_fai.name,
            artifact_urn=artifact.id,
            role=GENOME_REFERENCE_INDEX,
            type="fasta-index-gzip",
            content_type="text/plain",
            content_encoding="gzip",
            size_bytes=gz_fai.stat().st_size,
            metadata={"reference-genome": replacement.label},
        )
        return [index]

    def _rewrite_entry(
        self,
        entry: DatasetEntry,
        artifact,
        upload_path: Path,
        headers,
        logging: Logger,
    ) -> DatasetEntry:
        replacement = super()._rewrite_entry(entry, artifact, upload_path, headers, logging)
        handler = self._handler_for(entry)
        return handler.rewrite(entry, upload_path, replacement, logging)


NCBIDownloader.register_role_handler(GenomeFastaRoleHandler())
NCBIDownloader.register_role_handler(GenomeGffRoleHandler())
NCBIDownloader.register_role_handler(GenomeReportRoleHandler())


__all__ = ["NCBIDownloader", "NCBIRoleHandler", "GenomeFastaRoleHandler", "GenomeGffRoleHandler", "GenomeReportRoleHandler"]