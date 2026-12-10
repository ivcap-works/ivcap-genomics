#
# Copyright (c) 2026 Commonwealth Scientific and Industrial Research Organisation (CSIRO). All rights reserved.
# Use of this source code is governed by a BSD-style license that can be
# found in the LICENSE file. See the AUTHORS file for names of contributors.
#
"""Concise summary of an NCBI genome assembly accession.

Distilled from ``urn:ivcap:schema:ncbi.assembly-data-report.1`` or an NCBI
Datasets API report. The full report holds all other assembly details.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import date
from typing import Any, ClassVar
from urllib.parse import quote

from pydantic import BaseModel, Field, HttpUrl


class GenomeAccession(BaseModel):
    accession: str = Field(description="e.g. GCF_018294505.1")
    assembly_name: str = Field(description="e.g. 'IWGSC CS RefSeq v2.1'")
    assembly_level: str = Field(
        description="Chromosome / Scaffold / Contig / Complete Genome"
    )
    source_database: str = Field(description="e.g. SOURCE_DATABASE_REFSEQ")
    organism_name: str = Field(description="Scientific name")
    tax_id: int = Field(description="NCBI Taxonomy ID")
    source_schema: str | None = Field(
        None, description="Schema URN of the full report (IVCAP reports only)"
    )
    references: list[HttpUrl] = Field(
        default_factory=list,
        description="URLs for more information about this assembly",
    )

    common_name: str | None = None
    cultivar: str | None = Field(None, description="Cultivar / strain / isolate")
    refseq_category: str | None = Field(None, description="e.g. 'reference genome'")
    assembly_status: str | None = Field(None, description="e.g. 'current'")
    release_date: date | None = None
    submitter: str | None = None
    paired_accession: str | None = Field(
        None, description="Same assembly in GenBank<->RefSeq"
    )
    bioproject: str | None = None
    biosample: str | None = None

    total_sequence_length: int | None = Field(None, description="Bases")
    n_chromosomes: int | None = None
    gc_percent: float | None = None
    scaffold_n50: int | None = None
    contig_n50: int | None = None

    annotation_name: str | None = None
    annotation_release_date: date | None = None
    protein_coding_genes: int | None = None
    busco_complete: float | None = Field(None, description="Fraction 0-1")

    NCBI_URL: ClassVar[str] = (
        "https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/{accession}/dataset_report"
    )

    @classmethod
    def for_ncbi_accession(
        cls, accession_id: str, timeout: float = 30.0
    ) -> GenomeAccession:
        """Fetch and summarise an NCBI Datasets assembly report for an accession.

        Raise ValueError if no report exists, or RuntimeError for HTTP, network,
        or JSON failures. Report validation errors are left to Pydantic.
        """
        accession_id = accession_id.strip()
        if not accession_id:
            raise ValueError("NCBI accession must not be empty")
        url = cls.NCBI_URL.format(accession=quote(accession_id, safe=""))
        req = urllib.request.Request(url, headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = json.load(resp)
        except urllib.error.HTTPError as exc:
            raise RuntimeError(
                f"NCBI returned HTTP {exc.code} for {url}: {exc.read()[:500]!r}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Could not fetch or parse {url}: {exc}") from exc

        if not isinstance(payload, dict):
            raise RuntimeError(f"Could not parse {url}: expected a JSON object")
        if not payload.get("reports"):
            raise ValueError(
                f"NCBI has no assembly report for accession {accession_id!r}"
            )
        if not isinstance(payload["reports"], list) or not isinstance(
            payload["reports"][0], dict
        ):
            raise RuntimeError(
                f"Could not parse {url}: expected a list of assembly reports"
            )
        return cls.from_ncbi_report(payload)

    @classmethod
    def from_ncbi_report(cls, payload: dict[str, Any]) -> GenomeAccession:
        """Summarise a normalized IVCAP report or an NCBI Datasets response."""
        if "reports" in payload:
            if not payload["reports"]:
                raise ValueError("NCBI response contains no assembly reports")
            if not isinstance(payload["reports"], list) or not isinstance(
                payload["reports"][0], dict
            ):
                raise ValueError(
                    "NCBI response must contain a list of assembly reports"
                )
            payload = payload["reports"][0]

        def get(data: dict[str, Any], key: str) -> Any:
            camel = key.split("_")[0] + "".join(
                part.title() for part in key.split("_")[1:]
            )
            return data.get(key, data.get(camel))

        def required(data: dict[str, Any], key: str) -> Any:
            value = get(data, key)
            if value is None:
                raise KeyError(key)
            return value

        ai = get(payload, "assembly_info") or {}
        st = get(payload, "assembly_stats") or {}
        an = get(payload, "annotation_info") or {}
        org = required(payload, "organism")
        def num(v):
            # NCBI stores some ints as strings.
            return None if v is None else int(float(v))

        return cls(
            accession=required(payload, "accession"),
            assembly_name=required(ai, "assembly_name"),
            assembly_level=required(ai, "assembly_level"),
            source_database=required(payload, "source_database"),
            organism_name=required(org, "organism_name"),
            tax_id=required(org, "tax_id"),
            source_schema=payload.get("$schema"),
            references=payload.get("references") or [],
            common_name=get(org, "common_name"),
            cultivar=(get(org, "infraspecific_names") or {}).get("cultivar"),
            refseq_category=get(ai, "refseq_category"),
            assembly_status=get(ai, "assembly_status"),
            release_date=get(ai, "release_date"),
            submitter=get(ai, "submitter"),
            paired_accession=get(payload, "paired_accession")
            or (get(ai, "paired_assembly") or {}).get("accession"),
            bioproject=get(ai, "bioproject_accession"),
            biosample=(get(ai, "biosample") or {}).get("accession"),
            total_sequence_length=num(get(st, "total_sequence_length")),
            n_chromosomes=get(st, "total_number_of_chromosomes"),
            gc_percent=get(st, "gc_percent"),
            scaffold_n50=num(get(st, "scaffold_n50")),
            contig_n50=get(st, "contig_n50"),
            annotation_name=get(an, "name"),
            annotation_release_date=get(an, "release_date"),
            protein_coding_genes=get(
                get(get(an, "stats") or {}, "gene_counts") or {}, "protein_coding"
            ),
            busco_complete=get(get(an, "busco") or {}, "complete"),
        )


__all__ = ["GenomeAccession"]
