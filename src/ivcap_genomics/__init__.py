#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
"""Genome- and dataset-oriented helpers for working with IVCAP data in Python."""

from ivcap_client import (
    CacheHandle,
    DatasetAspect,
    DatasetCollection,
    DatasetEntry,
    DatasetEntryDownloader,
    DefaultDatasetEntryDownloader,
    OriginalSource,
    ScratchCache,
)

from .downloads import (
    FASTA_FILE_TYPE,
    GFF_FILE_TYPE,
    NcbiMember,
    download_artifact,
    ncbi_package_files,
)
from .fasta import (
    FastaInfo,
    GenomeInfo,
    build_fai,
    check_fasta,
    check_genome,
    inspect_fasta,
)
from .genome import GenomeDataset, GenomeMaterialized
from .genome_accession import GenomeAccession
from .inputs import as_local_genomics_file, local_genome
from .ncbi import NCBIDownloader
from .roles import (
    DATASET_CATALOG,
    GENOME_ANNOTATION,
    GENOME_REFERENCE,
    GENOME_REFERENCE_INDEX,
    GENOME_REPORT,
    NCBI_IMPORT_ROLES,
    SEQUENCE_REPORT,
    SUPPORTED_GENOME_ROLES,
)

__all__ = [
    "DATASET_CATALOG",
    "GENOME_REFERENCE_INDEX",
    "GENOME_ANNOTATION",
    "GENOME_REPORT",
    "NCBI_IMPORT_ROLES",
    "GENOME_REFERENCE",
    "SEQUENCE_REPORT",
    "SUPPORTED_GENOME_ROLES",
    "CacheHandle",
    "DatasetAspect",
    "DatasetEntry",
    "DatasetEntryDownloader",
    "DefaultDatasetEntryDownloader",
    "NCBIDownloader",
    "DatasetCollection",
    "FASTA_FILE_TYPE",
    "FastaInfo",
    "GFF_FILE_TYPE",
    "GenomeInfo",
    "GenomeAccession",
    "GenomeDataset",
    "GenomeMaterialized",
    "NcbiMember",
    "OriginalSource",
    "ScratchCache",
    "as_local_genomics_file",
    "build_fai",
    "check_genome",
    "check_fasta",
    "download_artifact",
    "inspect_fasta",
    "local_genome",
    "ncbi_package_files",
]

try:
    from importlib.metadata import version

    __version__ = version("ivcap-genomics")
except Exception:
    __version__ = "0.0.0"