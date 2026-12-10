import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from ivcap_client import OriginalSource

from ivcap_genomics import NCBIDownloader


@pytest.mark.parametrize(
    ("role", "expected_suffix"),
    [
        ("genome-fasta", "/download?include_annotation_type=GENOME_FASTA"),
        ("genome-gff", "/download?include_annotation_type=GENOME_GFF"),
        ("genome-report", "/dataset_report"),
    ],
)
def test_ncbi_source_url_uses_role_and_accession(role: str, expected_suffix: str) -> None:
    url = NCBIDownloader.source_url("GCF_018294505.1", role)

    assert url == (
        "https://api.ncbi.nlm.nih.gov/datasets/v2/genome/accession/"
        f"GCF_018294505.1{expected_suffix}"
    )


def test_ncbi_source_url_escapes_accession_and_rejects_unregistered_role() -> None:
    assert "/GCF_018294505.1%2Fextra/dataset_report" in NCBIDownloader.source_url(
        "GCF_018294505.1/extra", "genome-report"
    )
    with pytest.raises(ValueError, match="no registered handler"):
        NCBIDownloader.source_url("GCF_018294505.1", "unknown-role")


def test_original_source_roundtrips_ncbi_accession_alias() -> None:
    source = OriginalSource.model_validate(
        {
            "source": "NCBI Datasets",
            "url": NCBIDownloader.source_url("GCF_018294505.1", "genome-gff"),
            "download_mathod": "ncbi-datasets",
            "ncbi:accession": "GCF_018294505.1",
        }
    )
    assert source.model_extra["ncbi:accession"] == "GCF_018294505.1"
    assert source.model_dump(by_alias=True)["ncbi:accession"] == "GCF_018294505.1"


def test_import_ncbi_source_keeps_explicit_url(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[1]
    cache = tmp_path / "cache"
    cache.mkdir()
    report = cache / "custom-report"
    report.write_text(json.dumps({"reports": [{"accession": "GCF_018294505.1"}]}))
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps({"entries": [{
        "label": "custom-report", "role": "genome-report",
        "original_source": {"download_mathod": "ncbi-report", "source": "NCBI Datasets",
                            "url": "https://example.org/my-report", "ncbi:accession": "GCF_018294505.1"},
    }]}))
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["CACHE_DIR"] = str(cache)
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap")

    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "import-genome.py"), str(dataset)],
        capture_output=True, text=True, check=False, env=env,
    )

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["entries"][0]["original_source"]["url"] == "https://example.org/my-report"


@pytest.mark.parametrize("role", [None, "unknown-role"])
def test_import_ncbi_source_requires_supported_role(tmp_path: Path, role: str | None) -> None:
    root = Path(__file__).resolve().parents[1]
    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "entries": [
                    {
                        "label": "example",
                        "role": role,
                        "original_source": {
                            "download_mathod": "ncbi-datasets",
                            "ncbi:accession": "GCF_018294505.1",
                        },
                    }
                ]
            }
        )
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap")

    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "import-genome.py"), str(dataset)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert result.returncode == 1
    assert "FAILED:" in result.stderr
    assert "role" in result.stderr
    assert "Traceback" not in result.stderr