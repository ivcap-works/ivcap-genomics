import gzip
import shutil
import subprocess
from pathlib import Path

import pytest

from ivcap_genomics import build_fai
from ivcap_genomics import fasta as fasta_module


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b">chr1 description\nACGT\nACGT\nAC\n>chr2\nTTTT\nGG\n", "chr1\t10\t18\t4\t5\nchr2\t6\t37\t4\t5\n"),
        (b">chr1 note\r\nACGT\r\nACGT\r\nAC\r\n>chr2\r\nTT\r\n", "chr1\t10\t12\t4\t6\nchr2\t2\t35\t2\t4\n"),
        (b">chr1\nACGT\nACGT\nAC", "chr1\t10\t6\t4\t5\n"),
    ],
)
def test_build_fai_matches_known_layouts(tmp_path: Path, content: bytes, expected: str) -> None:
    fasta = tmp_path / "reference.fna"
    fasta.write_bytes(content)

    index = build_fai(fasta)

    assert index == tmp_path / "reference.fna.fai"
    assert index.read_text() == expected
    if shutil.which("seqkit"):
        reference = tmp_path / "reference-indexed.fna"
        reference.write_bytes(content)
        subprocess.run(["seqkit", "faidx", str(reference)], capture_output=True, check=True)
        assert index.read_bytes() == Path(f"{reference}.fai").read_bytes()


@pytest.mark.parametrize(
    "content",
    [
        b">chr1\nACGT\nA\nACGT\n",
        b">chr1\nACGT\n\nACGT\n",
        b">chr1\nACGT\nACGT\r\nACGT\n",
        b">chr1\nAC\nACGT\n",
        b"ACGT\n>chr1\nTTTT\n",
    ],
)
def test_build_fai_rejects_invalid_layout_without_writing_index(tmp_path: Path, content: bytes) -> None:
    fasta = tmp_path / "reference.fna"
    fasta.write_bytes(content)

    with pytest.raises(ValueError):
        build_fai(fasta)

    assert not (tmp_path / "reference.fna.fai").exists()


def test_build_fai_preserves_existing_index_when_input_becomes_invalid(tmp_path: Path) -> None:
    fasta = tmp_path / "reference.fna"
    fasta.write_bytes(b">chr1\nACGT\n")
    index = build_fai(fasta)
    original = index.read_bytes()
    fasta.write_bytes(b">chr1\nACGT\nA\nACGT\n")

    with pytest.raises(ValueError, match="inconsistent sequence line wrapping"):
        build_fai(fasta)

    assert index.read_bytes() == original


def test_build_fai_reports_intermediate_and_final_progress(tmp_path: Path, monkeypatch) -> None:
    fasta = tmp_path / "reference.fna"
    fasta.write_bytes(b">chr1\nACGT\nACGT\nACGT\nAC\n")
    monkeypatch.setattr(fasta_module, "FAI_PROGRESS_BYTES", 6)
    updates: list[tuple[int, int]] = []

    build_fai(fasta, progress=lambda read, total: updates.append((read, total)))

    assert updates
    assert all(0 < read < fasta.stat().st_size for read, _ in updates[:-1])
    assert updates[-1] == (fasta.stat().st_size, fasta.stat().st_size)


def test_build_fai_rejects_gzip(tmp_path: Path) -> None:
    fasta = tmp_path / "reference.fna.gz"
    fasta.write_bytes(gzip.compress(b">chr1\nACGT\n"))

    with pytest.raises(ValueError, match="uncompressed FASTA"):
        build_fai(fasta)

    assert not (tmp_path / "reference.fna.gz.fai").exists()