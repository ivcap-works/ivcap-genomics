import json
from pathlib import Path

import pytest
from ivcap_client import IVCAP, DatasetEntry

from ivcap_genomics import NCBIDownloader


def report_entry(path: Path, accession: str = "GCF_000001735.4") -> DatasetEntry:
    return DatasetEntry.model_validate(
        {
            "label": "genome-report",
            "title": "Arabidopsis assembly report",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-report",
            "original_source": {
                "source": "NCBI Datasets",
                "url": path.as_uri(),
                "download_mathod": "ncbi-report",
                "ncbi:accession": accession,
            },
        }
    )


def test_ncbi_report_creates_aspect_and_reuses_cached_result(tmp_path: Path) -> None:
    source = tmp_path / "response.json"
    source.write_text(json.dumps({"reports": [{"accession": "GCF_000001735.4", "assemblyInfo": {"assemblyName": "TAIR10.1"}}]}))
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    downloader = NCBIDownloader(ivcap, cache_dir=tmp_path / "cache")
    entry = report_entry(source)

    (result,) = downloader.download(entry)

    assert result.artifact_urn is None
    assert result.aspect_urn.startswith("urn:ivcap:aspect:")
    assert result.title == entry.title
    assert result.content_type == "application/json"
    assert result.content_encoding is None
    aspect = ivcap.get_aspect(result.aspect_urn)
    assert aspect.schema == "urn:ivcap:schema:ncbi.assembly-data-report.1"
    assert aspect.entity == "urn:sciansa:genome:GCF_000001735.4"
    assert aspect.content["accession"] == "GCF_000001735.4"
    assert aspect.content["assemblyInfo"]["assemblyName"] == "TAIR10.1"
    assert aspect.content["$schema"] == aspect.schema
    assert not list((tmp_path / "ivcap" / "artifacts").glob("*"))

    source.unlink()
    (cached,) = downloader.download(entry)
    assert cached.aspect_urn == result.aspect_urn
    assert len(list((tmp_path / "ivcap" / "aspects").glob("*.json"))) == 1


def test_ncbi_report_rejects_wrong_accession_before_creating_aspect(tmp_path: Path) -> None:
    source = tmp_path / "response.json"
    source.write_text(json.dumps({"reports": [{"accession": "GCF_000001735.4"}]}))
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")

    with pytest.raises(ValueError, match="does not match"):
        NCBIDownloader(ivcap).download(report_entry(source, accession="GCF_999999999.1"))

    assert not list((tmp_path / "ivcap" / "aspects").glob("*.json"))