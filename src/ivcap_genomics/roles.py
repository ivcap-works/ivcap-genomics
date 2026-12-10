#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
"""Canonical dataset-entry roles; compression belongs in content_encoding."""

GENOME_REFERENCE = "genome-reference"
GENOME_ANNOTATION = "genome-annotation"
GENOME_REPORT = "genome-report"
GENOME_REFERENCE_INDEX = "genome-reference-index"
SEQUENCE_REPORT = "sequence-report"
DATASET_CATALOG = "dataset-catalog"

SUPPORTED_GENOME_ROLES = frozenset({
    GENOME_REFERENCE, GENOME_ANNOTATION, GENOME_REPORT, GENOME_REFERENCE_INDEX,
    SEQUENCE_REPORT, DATASET_CATALOG,
})
NCBI_IMPORT_ROLES = frozenset({GENOME_REFERENCE, GENOME_ANNOTATION, GENOME_REPORT})