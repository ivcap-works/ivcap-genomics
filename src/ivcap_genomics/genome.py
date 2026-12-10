#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from ivcap_client import DatasetCollection, DatasetEntry

from .fasta import FastaInfo, check_fasta, inspect_fasta
from .roles import (
    DATASET_CATALOG,
    GENOME_ANNOTATION,
    GENOME_REFERENCE,
    GENOME_REFERENCE_INDEX,
    SEQUENCE_REPORT,
)

GENOME_FASTA_TYPES = {"reference-fasta", "reference-fasta-gzip"}
GENOME_FASTA_ROLES = {GENOME_REFERENCE}
ANNOTATION_ROLES = {GENOME_ANNOTATION}
SEQUENCE_REPORT_ROLES = {SEQUENCE_REPORT}
DATASET_CATALOG_ROLES = {DATASET_CATALOG}


@dataclass(frozen=True)
class GenomeMaterialized:
    entry: DatasetEntry
    path: Path


class GenomeDataset:
    """Genome-specific convenience API layered on top of a generic DatasetCollection.

    This class adds semantic selectors for the conventions used by genome-related datasets,
    while leaving the lower-level retrieval and caching logic in the generic client layer.
    """

    def __init__(self, collection: DatasetCollection) -> None:
        self.collection = collection

    def entries(self) -> list[DatasetEntry]:
        return self.collection.list_entries()

    def reference_fastas(self) -> list[DatasetEntry]:
        return [
            entry
            for entry in self.collection.list_entries()
            if entry.type in GENOME_FASTA_TYPES or entry.role in GENOME_FASTA_ROLES
        ]

    def annotation_files(self) -> list[DatasetEntry]:
        return [
            entry
            for entry in self.collection.list_entries()
            if entry.role in ANNOTATION_ROLES
        ]

    def sequence_reports(self) -> list[DatasetEntry]:
        return [
            entry
            for entry in self.collection.list_entries()
            if entry.role in SEQUENCE_REPORT_ROLES
        ]

    def dataset_catalogs(self) -> list[DatasetEntry]:
        return [
            entry
            for entry in self.collection.list_entries()
            if entry.role in DATASET_CATALOG_ROLES
        ]

    def fasta_variants(self) -> list[DatasetEntry]:
        return self.reference_fastas()

    def primary_reference_fasta(self, *, prefer_uncompressed: bool = True) -> DatasetEntry:
        fastas = self.reference_fastas()
        if not fastas:
            raise LookupError("dataset has no reference FASTA entries")

        def key(entry: DatasetEntry) -> tuple[int, str]:
            compressed = 1 if entry.content_encoding else 0
            if prefer_uncompressed:
                return (compressed, entry.label)
            return (1 - compressed, entry.label)

        return sorted(fastas, key=key)[0]

    def materialize_reference_fasta(self, *, prefer_uncompressed: bool = True) -> GenomeMaterialized:
        entry = self.primary_reference_fasta(prefer_uncompressed=prefer_uncompressed)
        path = self.collection.materialize(entry.label)
        for index in self.collection.list_entries():
            if index.role != GENOME_REFERENCE_INDEX or index.metadata.get("reference-genome") != entry.label:
                continue
            source = self.collection.materialize(index.label)
            base = path.with_suffix("") if path.suffix == ".gz" else path
            target = base.with_name(base.name + ".fai" + (".gz" if index.content_encoding == "gzip" else ""))
            if source.resolve() != target.resolve():
                if not path.is_file():
                    raise FileNotFoundError(f"reference FASTA was removed while materializing its index: {path}")
                shutil.copyfile(source, target)
        return GenomeMaterialized(entry=entry, path=path)

    def materialize_entry(self, label: str) -> GenomeMaterialized:
        entry = self.collection.get_entry(label)
        path = self.collection.materialize(label)
        return GenomeMaterialized(entry=entry, path=path)

    def inspect_reference_fasta(self, *, prefer_uncompressed: bool = True) -> FastaInfo:
        materialized = self.materialize_reference_fasta(
            prefer_uncompressed=prefer_uncompressed
        )
        source = materialized.entry.artifact_urn or materialized.entry.aspect_urn or materialized.entry.label
        return inspect_fasta(materialized.path, source)

    def validate_reference_fasta(
        self,
        *,
        prefer_uncompressed: bool = True,
        max_bytes: int | None = None,
        allow_iupac: bool = False,
    ) -> tuple[FastaInfo, list[str]]:
        info = self.inspect_reference_fasta(prefer_uncompressed=prefer_uncompressed)
        warnings = check_fasta(info, max_bytes=max_bytes, allow_iupac=allow_iupac)
        return info, warnings


__all__ = ["GenomeDataset", "GenomeMaterialized", "FastaInfo", "check_fasta", "inspect_fasta"]