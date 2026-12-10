import json
import logging
import zipfile
from itertools import count
from pathlib import Path

import pytest
from ivcap_client import IVCAP, DatasetEntry

from ivcap_genomics import NCBIDownloader, fasta, ncbi


def _example_entry(tmp_path: Path) -> DatasetEntry:
    bundle = tmp_path / "genome.zip"
    member = "GCF_1/genomic.fna"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr(
            "ncbi_dataset/data/dataset_catalog.json",
            json.dumps({"assemblies": [{"files": [{"filePath": member, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}]}),
        )
        zf.writestr(f"ncbi_dataset/data/{member}", b">chr1\n" + b"ACGT" * 16 + b"\n")
    return DatasetEntry.model_validate(
        {
            "label": "genome",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-reference",
            "original_source": {"source": "NCBI Datasets", "url": bundle.as_uri()},
        }
    )


def test_ncbi_gzip_logs_periodic_progress_and_completion(tmp_path: Path, monkeypatch, caplog) -> None:
    entry = _example_entry(tmp_path)
    monkeypatch.setattr(ncbi, "GZIP_CHUNK_BYTES", 8)
    times = count(0, 11)
    monkeypatch.setattr(ncbi.time, "monotonic", lambda: next(times))
    progress_logger = logging.getLogger("test.ncbi.gzip")

    with caplog.at_level(logging.INFO, logger=progress_logger.name):
        result = NCBIDownloader(IVCAP.local(base_dir=tmp_path / "ivcap")).download(
            entry, logging=progress_logger
        )[0]

    assert result.content_encoding == "gzip"
    assert any("gzip progress label=genome" in message and " of 71 B (" in message for message in caplog.messages)
    assert any("gzip complete label=genome processed=71 B of 71 B (100.0%)" in message for message in caplog.messages)


def test_ncbi_fasta_index_logs_progress_and_completion(tmp_path: Path, monkeypatch, caplog) -> None:
    entry = _example_entry(tmp_path)
    monkeypatch.setattr(fasta, "FAI_PROGRESS_BYTES", 8)
    monkeypatch.setattr(ncbi, "FAI_PROGRESS_INTERVAL_S", 0)
    progress_logger = logging.getLogger("test.ncbi.index")

    with caplog.at_level(logging.INFO, logger=progress_logger.name):
        NCBIDownloader(IVCAP.local(base_dir=tmp_path / "ivcap")).download(entry, logging=progress_logger)

    assert any("FASTA index progress label=genome" in message and " of 71 B (" in message for message in caplog.messages)
    assert any("FASTA index progress label=genome processed=71 B of 71 B (100.0%)" in message for message in caplog.messages)


def test_ncbi_gzip_level_defaults_to_six_and_override_invalidates_cache(tmp_path: Path, monkeypatch) -> None:
    entry = _example_entry(tmp_path)
    monkeypatch.delenv("NCBI_GZIP_LEVEL", raising=False)
    original_open = ncbi.gzip.open
    levels: list[int] = []

    def recording_open(*args, **kwargs):
        levels.append(kwargs["compresslevel"])
        return original_open(*args, **kwargs)

    monkeypatch.setattr(ncbi.gzip, "open", recording_open)
    downloader = NCBIDownloader(IVCAP.local(base_dir=tmp_path / "ivcap"), cache_dir=tmp_path / "cache")
    first = downloader.download(entry)[0]
    monkeypatch.setenv("NCBI_GZIP_LEVEL", "9")
    second = downloader.download(entry)[0]

    assert levels == [6, 6, 9, 9]
    assert first.content_encoding == second.content_encoding == "gzip"
    assert first.artifact_urn != second.artifact_urn
    assert Path(first.artifact_urn.removeprefix("urn:file://")).is_file()
    assert Path(second.artifact_urn.removeprefix("urn:file://")).is_file()
    assert len(list((tmp_path / "cache").glob("genome.*.entry.json"))) == 2


@pytest.mark.parametrize("level", ["fast", "-1", "10"])
def test_ncbi_gzip_level_rejects_invalid_value_before_download(tmp_path: Path, monkeypatch, level: str) -> None:
    entry = _example_entry(tmp_path)
    monkeypatch.setenv("NCBI_GZIP_LEVEL", level)
    downloader = NCBIDownloader(IVCAP.local(base_dir=tmp_path / "ivcap"), cache_dir=tmp_path / "cache")

    with pytest.raises(ValueError, match="NCBI_GZIP_LEVEL must be an integer from 0 to 9"):
        downloader.download(entry)

    assert not (tmp_path / "cache" / "genome.zip").exists()