import io
import json
import urllib.error
from datetime import date
from pathlib import Path

import pytest
from ivcap_client import DatasetAspect
from pydantic import ValidationError

from ivcap_genomics import GenomeAccession, genome_accession


def report() -> dict:
    return {
        "$schema": "urn:ivcap:schema:ncbi.assembly-data-report.1",
        "accession": "GCF_018294505.1",
        "source_database": "SOURCE_DATABASE_REFSEQ",
        "organism": {"organism_name": "Triticum aestivum", "tax_id": 4565},
        "assembly_info": {"assembly_name": "IWGSC CS RefSeq v2.1", "assembly_level": "Chromosome"},
    }


def test_genome_accession_required_fields_and_dataset_metadata() -> None:
    summary = GenomeAccession.from_ncbi_report(report())

    assert summary.accession == "GCF_018294505.1"
    assert summary.assembly_name == "IWGSC CS RefSeq v2.1"
    assert summary.organism_name == "Triticum aestivum"
    assert summary.tax_id == 4565
    assert summary.source_schema == "urn:ivcap:schema:ncbi.assembly-data-report.1"
    assert summary.cultivar is None
    assert summary.references == []

    dataset = DatasetAspect.model_validate({"metadata": {"genome_accession": summary.model_dump(mode="json")}})
    restored = GenomeAccession.model_validate(dataset.metadata["genome_accession"])
    assert restored == summary


@pytest.mark.parametrize(
    "missing",
    ["accession", "source_database", "organism", "assembly_info"],
)
def test_genome_accession_requires_report_identifiers(missing: str) -> None:
    payload = report()
    del payload[missing]

    with pytest.raises((KeyError, ValidationError)):
        GenomeAccession.from_ncbi_report(payload)


def test_genome_accession_source_schema_is_optional() -> None:
    payload = report()
    del payload["$schema"]

    assert GenomeAccession.from_ncbi_report(payload).source_schema is None


def raw_ncbi_report() -> dict:
    return {
        "reports": [
            {
                "accession": "GCF_000001735.4",
                "sourceDatabase": "SOURCE_DATABASE_REFSEQ",
                "organism": {
                    "organismName": "Arabidopsis thaliana",
                    "taxId": 3702,
                    "commonName": "thale cress",
                    "infraspecificNames": {"cultivar": "Columbia"},
                },
                "assemblyInfo": {
                    "assemblyName": "TAIR10.1",
                    "assemblyLevel": "Chromosome",
                    "releaseDate": "2018-03-15",
                    "bioprojectAccession": "PRJNA10719",
                    "biosample": {"accession": "SAMN03081427"},
                    "pairedAssembly": {"accession": "GCA_000001735.2"},
                },
                "assemblyStats": {
                    "totalSequenceLength": "119146348",
                    "totalNumberOfChromosomes": 5,
                    "scaffoldN50": 23459830,
                },
                "annotationInfo": {
                    "name": "TAIR annotation",
                    "stats": {"geneCounts": {"proteinCoding": 27500}},
                },
            }
        ],
        "total_count": 1,
    }


def test_genome_accession_from_raw_ncbi_report() -> None:
    summary = GenomeAccession.from_ncbi_report(raw_ncbi_report())

    assert summary.accession == "GCF_000001735.4"
    assert summary.assembly_name == "TAIR10.1"
    assert summary.assembly_level == "Chromosome"
    assert summary.source_database == "SOURCE_DATABASE_REFSEQ"
    assert summary.organism_name == "Arabidopsis thaliana"
    assert summary.tax_id == 3702
    assert summary.source_schema is None
    assert summary.references == []
    assert summary.cultivar == "Columbia"
    assert summary.release_date == date(2018, 3, 15)
    assert summary.paired_accession == "GCA_000001735.2"
    assert summary.bioproject == "PRJNA10719"
    assert summary.biosample == "SAMN03081427"
    assert summary.total_sequence_length == 119146348
    assert summary.n_chromosomes == 5
    assert summary.scaffold_n50 == 23459830
    assert summary.protein_coding_genes == 27500


def test_genome_accession_from_checked_in_ncbi_jsonl_report() -> None:
    path = Path(__file__).resolve().parent / "fixtures" / "assembly_data_report.jsonl"
    raw = json.loads(path.read_text().splitlines()[0])

    summary = GenomeAccession.from_ncbi_report({"reports": [raw], "total_count": 1})

    assert summary.accession == "GCF_000001735.4"
    assert summary.assembly_name == "TAIR10.1"
    assert summary.organism_name == "Arabidopsis thaliana"
    assert summary.tax_id == 3702
    assert summary.source_schema is None
    assert summary.total_sequence_length == 119146348


def test_genome_accession_fetches_ncbi_report(monkeypatch) -> None:
    seen = {}

    def fake_urlopen(request, timeout):
        seen["request"] = request
        seen["timeout"] = timeout
        return io.BytesIO(json.dumps(raw_ncbi_report()).encode())

    monkeypatch.setattr(genome_accession.urllib.request, "urlopen", fake_urlopen)
    summary = GenomeAccession.for_ncbi_accession(" GCF_000001735.4 ", timeout=4)

    assert summary.accession == "GCF_000001735.4"
    assert seen["request"].full_url == GenomeAccession.NCBI_URL.format(accession="GCF_000001735.4")
    assert seen["request"].get_header("Accept") == "application/json"
    assert seen["timeout"] == 4


def test_genome_accession_fetch_escapes_accession(monkeypatch) -> None:
    def fake_urlopen(request, timeout):
        assert request.full_url.endswith("/GCF_000001735.4%2Ftest/dataset_report")
        return io.BytesIO(json.dumps(raw_ncbi_report()).encode())

    monkeypatch.setattr(genome_accession.urllib.request, "urlopen", fake_urlopen)
    assert GenomeAccession.for_ncbi_accession("GCF_000001735.4/test").assembly_name == "TAIR10.1"


@pytest.mark.parametrize("body", [b'{"reports": []}', b'{"total_count": 0}'])
def test_genome_accession_fetch_without_reports(monkeypatch, body: bytes) -> None:
    monkeypatch.setattr(genome_accession.urllib.request, "urlopen", lambda request, timeout: io.BytesIO(body))

    with pytest.raises(ValueError, match="no assembly report"):
        GenomeAccession.for_ncbi_accession("GCF_000001735.4")


def test_genome_accession_fetch_rejects_malformed_reports(monkeypatch) -> None:
    monkeypatch.setattr(
        genome_accession.urllib.request,
        "urlopen",
        lambda request, timeout: io.BytesIO(b'{"reports": "not-a-list"}'),
    )

    with pytest.raises(RuntimeError, match="expected a list of assembly reports"):
        GenomeAccession.for_ncbi_accession("GCF_000001735.4")


def test_genome_accession_rejects_blank_accession_without_request(monkeypatch) -> None:
    def unexpected_urlopen(request, timeout):
        raise AssertionError("unexpected network request")

    monkeypatch.setattr(genome_accession.urllib.request, "urlopen", unexpected_urlopen)
    with pytest.raises(ValueError, match="must not be empty"):
        GenomeAccession.for_ncbi_accession("   ")


def test_genome_accession_fetch_reports_http_error(monkeypatch) -> None:
    def fake_urlopen(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", {}, io.BytesIO(b"unknown accession"))

    monkeypatch.setattr(genome_accession.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError, match="HTTP 404.*unknown accession"):
        GenomeAccession.for_ncbi_accession("GCF_000001735.4")


@pytest.mark.parametrize("failure", [urllib.error.URLError("unreachable"), TimeoutError("timed out"), None])
def test_genome_accession_fetch_reports_network_or_json_error(monkeypatch, failure) -> None:
    def fake_urlopen(request, timeout):
        if failure is not None:
            raise failure
        return io.BytesIO(b"not JSON")

    monkeypatch.setattr(genome_accession.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(RuntimeError, match="Could not fetch or parse"):
        GenomeAccession.for_ncbi_accession("GCF_000001735.4")


def test_genome_accession_optional_report_fields() -> None:
    payload = report()
    payload["references"] = [
        "https://www.ncbi.nlm.nih.gov/datasets/genome/GCF_018294505.1/",
        "https://example.org/genomes/GCF_018294505.1",
    ]
    payload["organism"].update(
        {"common_name": "bread wheat", "infraspecific_names": {"cultivar": "Chinese Spring"}}
    )
    payload["assembly_info"].update(
        {
            "release_date": "2021-01-15",
            "biosample": {"accession": "SAMN123"},
            "bioproject_accession": "PRJNA123",
        }
    )
    payload["assembly_stats"] = {"total_sequence_length": "14.0", "scaffold_n50": "1200"}
    payload["annotation_info"] = {
        "name": "example annotation",
        "release_date": "2022-04-09",
        "stats": {"gene_counts": {"protein_coding": 5}},
        "busco": {"complete": 0.97},
    }

    summary = GenomeAccession.from_ncbi_report(payload)

    assert summary.common_name == "bread wheat"
    assert summary.cultivar == "Chinese Spring"
    assert summary.release_date == date(2021, 1, 15)
    assert summary.annotation_release_date == date(2022, 4, 9)
    assert summary.total_sequence_length == 14
    assert summary.scaffold_n50 == 1200
    assert summary.biosample == "SAMN123"
    assert summary.bioproject == "PRJNA123"
    assert summary.protein_coding_genes == 5
    assert summary.busco_complete == 0.97
    assert [str(url) for url in summary.references] == payload["references"]
    assert summary.model_dump(mode="json")["references"] == payload["references"]


def test_genome_accession_rejects_invalid_reference_url() -> None:
    payload = report()
    payload["references"] = ["not-a-url"]

    with pytest.raises(ValidationError, match="references"):
        GenomeAccession.from_ncbi_report(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [("accession", None), ("assembly_name", None), ("tax_id", "not-an-integer")],
)
def test_genome_accession_validates_required_fields(field: str, value: object) -> None:
    payload = GenomeAccession.from_ncbi_report(report()).model_dump()
    payload[field] = value

    with pytest.raises(ValidationError):
        GenomeAccession.model_validate(payload)