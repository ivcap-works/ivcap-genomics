import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path


def test_import_genome_script_validates_conformant_file(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "import-genome.py"
    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "GCF-018294505-1",
                "title": "Bread wheat (Chinese Spring) genome, IWGSC RefSeq v2.1",
                "entries": [
                    {
                        "label": "GCF-018294505-1-genomic-fai",
                        "artifact_urn": "urn:file:///tmp/GCF_018294505.1#GCF_018294505.1_IWGSC_CS_RefSeq_v2.1_genomic.fna.fai.gz",
                        "role": "genome-reference-index",
                        "original_source": {
                            "source": "NCBI Datasets",
                            "url": "https://www.ncbi.nlm.nih.gov/datasets/genome/GCF_018294505.1/download?include_annotation_type=GENOME_GFF",
                            "download_mathod": "ncbi-datasets",
                        },
                    }
                ],
            }
        )
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")

    proc = subprocess.run(
        [sys.executable, str(script), str(dataset)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["$schema"] == "urn:ivcap:schema:dataset.1"
    assert payload["label"] == "GCF-018294505-1"
    assert len(payload["entries"]) == 1
    assert payload["entries"][0]["artifact_urn"].startswith("urn:file:///tmp/GCF_018294505.1")


def test_import_genome_script_validates_example(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "import-genome.py"
    dataset = root / "examples" / "GCF-018294505-1.json"
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    gff_rel = "GCF_018294505.1/genomic.gff"
    fasta_rel = "GCF_018294505.1/GCF_018294505.1_IWGSC_CS_RefSeq_v2.1_genomic.fna"
    gff_bundle = cache_dir / "GCF-018294505-1-genomic-gff3"
    gff_catalog = {
        "assemblies": [
            {"files": [{"filePath": gff_rel, "fileType": "GFF3"}]}
        ]
    }
    with zipfile.ZipFile(gff_bundle, "w") as zf:
        zf.writestr("ncbi_dataset/data/dataset_catalog.json", json.dumps(gff_catalog))
        zf.writestr(f"ncbi_dataset/data/{gff_rel}", "chr1\tsrc\tgene\t1\t2\t.\t+\t.\tID=g1\n")
    fasta_bundle = cache_dir / "GCF-018294505-1-genomic-fna"
    fasta_catalog = {
        "assemblies": [
            {"files": [{"filePath": fasta_rel, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}
        ]
    }
    with zipfile.ZipFile(fasta_bundle, "w") as zf:
        zf.writestr("ncbi_dataset/data/dataset_catalog.json", json.dumps(fasta_catalog))
        zf.writestr(f"ncbi_dataset/data/{fasta_rel}", ">chr1\nACGT\n")
    report_file = cache_dir / "GCF-018294505-1-genomic-report"
    report_file.write_text(json.dumps({"reports": [{"accession": "GCF_018294505.1"}], "total_count": 1}))
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["CACHE_DIR"] = str(cache_dir)
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap")

    try:
        proc = subprocess.run(
            [sys.executable, str(script), str(dataset)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )

        assert proc.returncode == 0, proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["$schema"] == "urn:ivcap:schema:dataset.1"
        assert payload["label"] == "urn:sciansa:genome:GCF_018294505.1"
        assert len(payload["entries"]) == 4
        entries = {entry["label"]: entry for entry in payload["entries"]}
        gff_entry = entries["GCF-018294505-1-genomic-gff3"]
        assert gff_entry["role"] == json.loads(dataset.read_text())["entries"][0]["role"]
        assert gff_entry["original_source"]["source"] == "NCBI Datasets"
        assert gff_entry["original_source"]["url"].endswith("/download?include_annotation_type=GENOME_GFF")
        assert gff_entry["original_source"]["ncbi:accession"] == "GCF_018294505.1"
        assert gff_entry["role"] == "genome-annotation"
        assert gff_entry["type"] == "gff"
        assert gff_entry["content_type"] == "text/gff3"
        assert gff_entry["content_encoding"] == "gzip"
        assert gff_entry["title"] == "Bread wheat (Chinese Spring) genome, IWGSC RefSeq v2.1, GFF3"
        fasta_entry = entries["GCF-018294505-1-genomic-fna"]
        assert fasta_entry["role"] == json.loads(dataset.read_text())["entries"][1]["role"]
        assert fasta_entry["original_source"]["source"] == "NCBI Datasets"
        assert fasta_entry["original_source"]["url"].endswith("/download?include_annotation_type=GENOME_FASTA")
        assert fasta_entry["role"] == "genome-reference"
        assert fasta_entry["type"] == "reference-fasta-gzip"
        assert fasta_entry["content_type"] == "chemical/seq-na-fasta"
        assert fasta_entry["content_encoding"] == "gzip"
        assert fasta_entry["title"] == "Bread wheat (Chinese Spring) genome, IWGSC RefSeq v2.1, FASTA"
        index_entry = entries["GCF-018294505-1-genomic-fna-fai"]
        assert index_entry["role"] == "genome-reference-index"
        assert index_entry["type"] == "fasta-index-gzip"
        assert index_entry["content_encoding"] == "gzip"
        assert index_entry["metadata"]["reference-genome"] == fasta_entry["label"]
        report_entry = entries["GCF-018294505-1-genomic-report"]
        assert report_entry["title"] == "Bread wheat (Chinese Spring) genome, IWGSC RefSeq v2.1, report"
        assert report_entry["role"] == json.loads(dataset.read_text())["entries"][2]["role"]
        assert report_entry["content_type"] == "application/json"
        assert report_entry.get("content_encoding") is None
        assert "artifact_urn" not in report_entry
        assert report_entry["aspect_urn"].startswith("urn:ivcap:aspect:")
        assert report_entry["original_source"]["url"].endswith("/GCF_018294505.1/dataset_report")
        assert report_entry["original_source"]["ncbi:accession"] == "GCF_018294505.1"
        aspect_files = list((tmp_path / "ivcap" / "aspects").glob("*.json"))
        assert len(aspect_files) == 1
        aspect_record = json.loads(aspect_files[0].read_text())
        assert aspect_record["id"] == report_entry["aspect_urn"]
        assert aspect_record["entity"] == "urn:sciansa:genome:GCF_018294505.1"
        assert aspect_record["schema"] == "urn:ivcap:schema:ncbi.assembly-data-report.1"
        assert aspect_record["content"]["accession"] == "GCF_018294505.1"
        repeated = subprocess.run(
            [sys.executable, str(script), str(dataset)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        assert repeated.returncode == 0, repeated.stderr
        assert json.loads(repeated.stdout) == payload
        assert "reusing 2 cached processed entries for label=GCF-018294505-1-genomic-fna" in repeated.stderr
        assert "reusing 1 cached processed entries for label=GCF-018294505-1-genomic-report" in repeated.stderr
        assert len(list((tmp_path / "ivcap" / "aspects").glob("*.json"))) == 1
    finally:
        if gff_bundle.exists():
            gff_bundle.unlink()
        if fasta_bundle.exists():
            fasta_bundle.unlink()


def test_import_genome_stores_dataset_and_report_aspects_under_same_entity(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    dataset = root / "examples" / "GCF-000001735.4.json"
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    accession = "GCF_000001735.4"
    prefix = "GCF-GCF-000001735-4-genomic"
    for label, file_type, member, content in (
        (f"{prefix}-gff3", "GFF3", f"{accession}/genomic.gff", b"##gff-version 3\n"),
        (f"{prefix}-fna", "GENOMIC_NUCLEOTIDE_FASTA", f"{accession}/genomic.fna", b">chr1\nACGT\n"),
    ):
        with zipfile.ZipFile(cache_dir / label, "w") as zf:
            zf.writestr(
                "ncbi_dataset/data/dataset_catalog.json",
                json.dumps({"assemblies": [{"files": [{"filePath": member, "fileType": file_type}]}]}),
            )
            zf.writestr(f"ncbi_dataset/data/{member}", content)
    (cache_dir / f"{prefix}-report").write_text(
        json.dumps({"reports": [{"accession": accession, "assemblyInfo": {"assemblyName": "TAIR10.1"}}]})
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["CACHE_DIR"] = str(cache_dir)
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap")

    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "import-genome.py"), str(dataset)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert proc.returncode == 0, proc.stderr
    output = json.loads(proc.stdout)
    assert "entity" not in output
    assert "label" not in output
    assert len(output["entries"]) == 4
    input_roles = {item["label"]: item["role"] for item in json.loads(dataset.read_text())["entries"]}
    assert all(item["role"] == input_roles[item["label"]] for item in output["entries"] if item["label"] in input_roles)
    assert next(item for item in output["entries"] if item["label"].endswith("-fai"))["role"] == "genome-reference-index"
    report_entry = next(entry for entry in output["entries"] if entry["role"] == "genome-report")
    assert "artifact_urn" not in report_entry
    records = [json.loads(path.read_text()) for path in (tmp_path / "ivcap" / "aspects").glob("*.json")]
    assert len(records) == 2
    entity = "urn:sciansa:genome:GCF_000001735.4"
    assert {record["entity"] for record in records} == {entity}
    by_schema = {record["schema"]: record for record in records}
    assert by_schema["urn:ivcap:schema:dataset.1"]["content"] == output
    assert by_schema["urn:ivcap:schema:ncbi.assembly-data-report.1"]["id"] == report_entry["aspect_urn"]


def test_import_genome_rejects_entity_different_from_report_accession(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps({
        "$schema": "urn:ivcap:schema:dataset.1",
        "entity": "urn:sciansa:genome:GCF_999999999.1",
        "entries": [{
            "label": "assembly-report",
            "role": "genome-report",
            "original_source": {"download_mathod": "ncbi-report", "ncbi:accession": "GCF_000001735.4"},
        }],
    }))
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap")

    result = subprocess.run(
        [sys.executable, str(root / "scripts" / "import-genome.py"), str(dataset)],
        capture_output=True, text=True, check=False, env=env,
    )

    assert result.returncode == 1
    assert "does not match genome-report accession" in result.stderr
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "ivcap").exists()


def test_import_genome_ncbi_source_requires_accession(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    dataset = tmp_path / "dataset.json"
    dataset.write_text(json.dumps({"entries": [{"label": "missing-accession", "role": "genome-annotation", "original_source": {"download_mathod": "ncbi-datasets"}}]}))
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap")

    proc = subprocess.run([sys.executable, str(root / "scripts" / "import-genome.py"), str(dataset)], capture_output=True, text=True, env=env)
    assert proc.returncode == 1
    assert "ncbi:accession" in proc.stderr
    assert "Traceback" not in proc.stderr


def test_import_genome_script_downloads_entry_without_artifact_urn(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "import-genome.py"
    source = tmp_path / "image.jpg"
    source.write_bytes(b"jpeg-data")
    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "image-dataset",
                "entries": [
                    {
                        "label": "image-1",
                        "title": "Example image",
                        "original_source": {
                            "source": "test",
                            "url": source.resolve().as_uri(),
                        },
                    }
                ],
            }
        )
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["IVCAP_LOCAL_DIR"] = str(tmp_path / "ivcap-local")

    proc = subprocess.run(
        [sys.executable, str(script), str(dataset)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["$schema"] == "urn:ivcap:schema:dataset.1"
    assert payload["label"] == "image-dataset"
    assert len(payload["entries"]) == 1
    assert payload["entries"][0]["artifact_urn"].startswith("urn:file://")
    assert payload["entries"][0]["size_bytes"] == 9
    assert payload["entries"][0]["content_type"] == "image/jpeg"


def test_import_genome_script_reports_user_error_without_traceback(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    script = root / "scripts" / "import-genome.py"
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    bad_bundle = cache_dir / "broken-entry.zip"
    with zipfile.ZipFile(bad_bundle, "w") as zf:
        zf.writestr(
            "ncbi_dataset/data/dataset_catalog.json",
            json.dumps(
                {
                    "assemblies": [
                        {"files": [{"filePath": "GCF_1/genomic.gff", "fileType": "GFF3"}]}
                    ]
                }
            ),
        )
        zf.writestr("ncbi_dataset/data/GCF_1/genomic.gff", "chr1\tsrc\tgene\t1\t2\t.\t+\t.\tID=g1\n")

    dataset = tmp_path / "dataset.json"
    dataset.write_text(
        json.dumps(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "broken-dataset",
                "entries": [
                    {
                        "label": "broken-entry",
                        "role": "genome-reference",
                        "original_source": {
                            "source": "NCBI Datasets",
                                "url": "https://example.invalid/bundle.zip",
                            "download_mathod": "ncbi-datasets",
                        },
                    }
                ],
            }
        )
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = f"{root / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    env["CACHE_DIR"] = str(cache_dir)

    proc = subprocess.run(
        [sys.executable, str(script), str(dataset)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert proc.returncode == 1
    assert "\nFAILED: dataset import failed for " in proc.stderr
    assert "failed to resolve dataset entry 'broken-entry' from original_source" in proc.stderr
    assert "0 of GENOMIC_NUCLEOTIDE_FASTA" in proc.stderr
    assert "Traceback" not in proc.stderr