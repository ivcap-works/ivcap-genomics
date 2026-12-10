import gzip
import json
import os
import shutil
import tarfile
from pathlib import Path

from ivcap_client import (
    IVCAP,
    DatasetAspect,
    DatasetEntry,
    DatasetEntryDownloader,
    DefaultDatasetEntryDownloader,
)

from ivcap_genomics import (
    DatasetCollection,
    GenomeDataset,
    NCBIDownloader,
    inspect_fasta,
)
from ivcap_genomics.inputs import local_genome


def test_dataset_aspect_validates_sample_local_aspect() -> None:
    root = Path(__file__).resolve().parents[1]
    sample = root / "tests" / "fixtures" / "aspects" / "00000000-0000-0000-0000-000000000001.json"
    record = json.loads(sample.read_text())
    model = DatasetAspect.model_validate(record["content"])

    assert model.schema_ == "urn:ivcap:schema:dataset.1"
    assert model.label == "sample-local-genome-artifacts-aspect-for-GCF-018294505-1"
    assert len(model.entries) == 9
    assert model.entries[0].artifact_urn is not None
    assert model.entries[0].aspect_urn is None
    assert model.entries[0].dataset_path is None


def test_dataset_entry_preserves_mount_path() -> None:
    entry = DatasetEntry(
        label="data-file",
        artifact_urn="urn:ivcap:artifact:00000000-0000-0000-0000-000000000001",
        dataset_path="data/example.csv",
    )

    restored = DatasetEntry.model_validate_json(entry.model_dump_json())
    assert restored.dataset_path == "data/example.csv"
    schema = DatasetEntry.model_json_schema()
    assert "dataset_path" in schema["properties"]
    assert "dataset_path" not in schema["required"]


def test_dataset_labels_allow_urn_style_identifiers() -> None:
    dataset = DatasetAspect.model_validate(
        {
            "$schema": "urn:ivcap:schema:dataset.1",
            "label": "urn:sciansa:genome:GCF_018294505.1",
            "entries": [
                {
                    "label": "GCF_018294505.1:genomic-fai",
                    "artifact_urn": "urn:ivcap:artifact:00000000-0000-0000-0000-000000000001",
                }
            ],
        }
    )

    assert dataset.label == "urn:sciansa:genome:GCF_018294505.1"
    assert dataset.entries[0].label == "GCF_018294505.1:genomic-fai"


def test_dataset_entry_original_source_requires_source_and_url() -> None:
    entry = DatasetEntry.model_validate(
        {
            "label": "genome-entry",
            "artifact_urn": "urn:ivcap:artifact:00000000-0000-0000-0000-000000000001",
            "original_source": {
                "source": "NCBI Datasets",
                "url": "https://example.org/genome",
                "download_mathod": "ncbi-datasets",
            },
        }
    )

    assert entry.original_source is not None
    assert entry.original_source.source == "NCBI Datasets"
    assert entry.original_source.url == "https://example.org/genome"
    assert entry.original_source.download_mathod == "ncbi-datasets"


def test_dataset_entry_original_source_accepts_legacy_extract_method_key() -> None:
    entry = DatasetEntry.model_validate(
        {
            "label": "genome-entry",
            "artifact_urn": "urn:ivcap:artifact:00000000-0000-0000-0000-000000000001",
            "original_source": {
                "source": "NCBI Datasets",
                "url": "https://example.org/genome",
                "extract_method": "ncbi-datasets",
            },
        }
    )

    assert entry.original_source is not None
    assert entry.original_source.download_mathod == "ncbi-datasets"


def test_dataset_entry_original_source_legacy_string_is_coerced() -> None:
    entry = DatasetEntry.model_validate(
        {
            "label": "genome-entry",
            "artifact_urn": "urn:ivcap:artifact:00000000-0000-0000-0000-000000000001",
            "original_source": "urn:ivcap:artifact:legacy",
        }
    )

    assert entry.original_source is not None
    assert entry.original_source.source == "legacy-copied-from"
    assert entry.original_source.url == "urn:ivcap:artifact:legacy"


def test_dataset_entry_downloader_protocol_accepts_replacement_entry() -> None:
    class StaticDownloader:
        def download(self, entry: DatasetEntry, logging=None, progress=None) -> list[DatasetEntry]:
            return [entry.model_copy(update={"artifact_urn": "urn:ivcap:artifact:replacement"})]

    entry = DatasetEntry(
        label="genome-entry",
        artifact_urn="urn:ivcap:artifact:00000000-0000-0000-0000-000000000001",
    )
    downloader: DatasetEntryDownloader = StaticDownloader()

    assert isinstance(downloader, DatasetEntryDownloader)
    replacement = downloader.download(entry)[0]
    assert replacement is not entry
    assert replacement.artifact_urn == "urn:ivcap:artifact:replacement"


def test_default_dataset_entry_downloader_uploads_downloaded_file(tmp_path) -> None:
    source = tmp_path / "remote.txt"
    source.write_text("downloaded payload\n")
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "remote-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "original_source": {
                "source": "test",
                "url": source.resolve().as_uri(),
            },
        }
    )

    downloader = DefaultDatasetEntryDownloader(ivcap)
    replacements = downloader.download(entry)
    assert len(replacements) == 1
    replacement = replacements[0]

    assert replacement.artifact_urn is not None
    assert replacement.aspect_urn is None
    assert replacement.size_bytes == source.stat().st_size
    assert replacement.content_type == "text/plain"
    artifact = ivcap.get_artifact(replacement.artifact_urn)
    assert Path(artifact.as_local_file()).read_text() == "downloaded payload\n"


def test_default_dataset_entry_downloader_reports_progress(tmp_path) -> None:
    source = tmp_path / "remote.txt"
    source.write_bytes(b"x" * 32)
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "progress-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "original_source": {"source": "test", "url": source.resolve().as_uri()},
        }
    )
    seen: list[tuple[int, int | None]] = []

    downloader = DefaultDatasetEntryDownloader(ivcap)
    downloader.download(entry, progress=lambda downloaded, total: seen.append((downloaded, total)))

    assert seen
    assert seen[-1][0] == 32
    assert seen[-1][1] == 32


def test_default_dataset_entry_downloader_reuses_cache_dir(tmp_path) -> None:
    source = tmp_path / "remote.fa.gz"
    source.write_bytes(b"pretend-gzip")
    cache_dir = tmp_path / "cache"
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "urn:sciansa:genome:test",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "original_source": {
                "source": "test",
                "url": source.resolve().as_uri(),
                "download_mathod": "copy",
            },
        }
    )

    previous = os.environ.get("CACHE_DIR")
    os.environ["CACHE_DIR"] = str(cache_dir)
    try:
        downloader = DefaultDatasetEntryDownloader(ivcap)
        replacement = downloader.download(entry)[0]
        cached = cache_dir / "urn_sciansa_genome_test.fa.gz"
        assert cached.is_file()
        assert replacement.content_encoding == "gzip"

        source.unlink()
        replacement2 = downloader.download(entry)[0]
        assert replacement2.artifact_urn is not None
        assert cached.is_file()
        manifests = list(cache_dir.glob("urn_sciansa_genome_test.*.entry.json"))
        assert len(manifests) == 1
    finally:
        if previous is None:
            os.environ.pop("CACHE_DIR", None)
        else:
            os.environ["CACHE_DIR"] = previous


def test_default_dataset_entry_downloader_restarts_incomplete_cached_download(tmp_path) -> None:
    source = tmp_path / "remote.txt"
    source.write_text("complete payload\n")
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    cached = cache_dir / "resume-restart.txt"
    cached.write_text("partial")
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "resume-restart",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "original_source": {"source": "test", "url": source.resolve().as_uri()},
        }
    )

    downloader = DefaultDatasetEntryDownloader(ivcap, cache_dir=cache_dir)
    replacement = downloader.download(entry)[0]

    assert cached.read_text() == "complete payload\n"
    assert replacement.size_bytes == source.stat().st_size


def test_default_dataset_entry_downloader_reuses_cached_processed_entry(tmp_path) -> None:
    source = tmp_path / "remote.txt"
    source.write_text("downloaded payload\n")
    cache_dir = tmp_path / "cache"
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "resume-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "original_source": {"source": "test", "url": source.resolve().as_uri()},
        }
    )

    downloader = DefaultDatasetEntryDownloader(ivcap, cache_dir=cache_dir)
    replacement = downloader.download(entry)[0]
    manifests = list(cache_dir.glob("resume-entry.*.entry.json"))
    assert len(manifests) == 1

    source.unlink()
    reused = downloader.download(entry)[0]
    assert reused.artifact_urn == replacement.artifact_urn
    assert reused.size_bytes == replacement.size_bytes


def test_ncbi_downloader_extracts_reference_fasta_from_bundle(tmp_path) -> None:
    import zipfile

    bundle = tmp_path / "ncbi-bundle"
    fasta_rel = "GCF_999999999.1/GCF_999999999.1_example_genomic.fna"
    catalog = {
        "assemblies": [
            {"files": [{"filePath": fasta_rel, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}
        ]
    }
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("ncbi_dataset/data/dataset_catalog.json", json.dumps(catalog))
        zf.writestr(f"ncbi_dataset/data/{fasta_rel}", ">chr1\nACGT\n")

    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "bundle-entry",
            "title": "Arabidopsis reference FASTA",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-reference",
            "original_source": {
                "source": "NCBI Datasets",
                "url": bundle.resolve().as_uri(),
                "download_mathod": "ncbi-datasets",
            },
        }
    )

    downloader = NCBIDownloader(ivcap)
    entries = downloader.download(entry)
    assert len(entries) == 2
    replacement, index = entries

    assert replacement.artifact_urn is not None
    assert replacement.aspect_urn is None
    assert replacement.role == "genome-reference"
    assert replacement.type == "reference-fasta-gzip"
    assert replacement.content_type == "chemical/seq-na-fasta"
    assert replacement.content_encoding == "gzip"
    assert replacement.title == "Arabidopsis reference FASTA"
    artifact = ivcap.get_artifact(replacement.artifact_urn)
    assert artifact.name.endswith(".fna.gz")
    with gzip.open(Path(artifact.as_local_file()), "rt") as fh:
        assert fh.read() == ">chr1\nACGT\n"
    assert index.label == "bundle-entry-fai"
    assert index.role == "genome-reference-index"
    assert index.type == "fasta-index-gzip"
    assert index.content_type == "text/plain"
    assert index.content_encoding == "gzip"
    assert index.metadata["reference-genome"] == replacement.label
    assert ivcap.get_artifact(index.artifact_urn).name == artifact.name.removesuffix(".gz") + ".fai.gz"
    with gzip.open(Path(ivcap.get_artifact(index.artifact_urn).as_local_file()), "rt") as fh:
        assert fh.read() == "chr1\t4\t6\t4\t5\n"


def test_ncbi_downloader_preserves_already_gzipped_fasta(tmp_path) -> None:
    import zipfile

    bundle = tmp_path / "ncbi-bundle.zip"
    member = "GCF_999999999.1/genomic.fna.gz"
    compressed = gzip.compress(b">chr1\nACGT\n")
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr(
            "ncbi_dataset/data/dataset_catalog.json",
            json.dumps({"assemblies": [{"files": [{"filePath": member, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}]}),
        )
        zf.writestr(f"ncbi_dataset/data/{member}", compressed)

    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "compressed-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-reference",
            "original_source": {"source": "NCBI Datasets", "url": bundle.resolve().as_uri()},
        }
    )

    results = NCBIDownloader(ivcap).download(entry)
    assert len(results) == 2
    result, index = results
    assert result.content_encoding == "gzip"
    assert result.title == "genomic.fna.gz"
    artifact = ivcap.get_artifact(result.artifact_urn)
    assert Path(artifact.as_local_file()).read_bytes() == compressed
    assert index.content_encoding == "gzip"
    with gzip.open(Path(ivcap.get_artifact(index.artifact_urn).as_local_file()), "rt") as fh:
        assert fh.read() == "chr1\t4\t6\t4\t5\n"


def test_ncbi_downloader_reuses_cached_processed_entry(tmp_path) -> None:
    import zipfile

    bundle = tmp_path / "ncbi-bundle"
    fasta_rel = "GCF_999999999.1/GCF_999999999.1_example_genomic.fna"
    catalog = {
        "assemblies": [
            {"files": [{"filePath": fasta_rel, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}
        ]
    }
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("ncbi_dataset/data/dataset_catalog.json", json.dumps(catalog))
        zf.writestr(f"ncbi_dataset/data/{fasta_rel}", ">chr1\nACGT\n")

    cache_dir = tmp_path / "cache"
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "bundle-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-reference",
            "original_source": {
                "source": "NCBI Datasets",
                "url": bundle.resolve().as_uri(),
                "download_mathod": "ncbi-datasets",
            },
        }
    )

    downloader = NCBIDownloader(ivcap, cache_dir=cache_dir)
    original = downloader.download(entry)
    replacement = original[0]
    manifests = list(cache_dir.glob("bundle-entry.*.entry.json"))
    assert len(manifests) == 1

    bundle.unlink()
    reused_entries = downloader.download(entry)
    assert len(reused_entries) == 2
    reused = reused_entries[0]
    assert reused.artifact_urn == replacement.artifact_urn
    assert reused.type == "reference-fasta-gzip"
    assert reused.role == "genome-reference"
    assert reused.content_encoding == "gzip"
    assert reused_entries[1].artifact_urn == original[1].artifact_urn
    assert reused_entries[1].role == "genome-reference-index"

    # Even a manifest under the current key must not resurrect legacy roles.
    data = json.loads(manifests[0].read_text())
    data[0]["role"] = "compressed-reference-genome"
    data[1]["role"] = "compressed-fasta-index"
    manifests[0].write_text(json.dumps(data))
    refreshed = downloader.download(entry)
    assert [item.role for item in refreshed] == ["genome-reference", "genome-reference-index"]
    assert json.loads(manifests[0].read_text())[0]["role"] == "genome-reference"
    data = json.loads(manifests[0].read_text())
    data[1]["metadata"] = {"reference_label": entry.label}
    manifests[0].write_text(json.dumps(data))
    refreshed = downloader.download(entry)
    assert refreshed[1].metadata == {"reference-genome": entry.label}


def test_ncbi_downloader_invalidates_old_uncompressed_manifest(tmp_path) -> None:
    import zipfile

    bundle = tmp_path / "ncbi-bundle.zip"
    member = "GCF_999999999.1/genomic.fna"
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr(
            "ncbi_dataset/data/dataset_catalog.json",
            json.dumps({"assemblies": [{"files": [{"filePath": member, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}]}),
        )
        zf.writestr(f"ncbi_dataset/data/{member}", ">chr1\nACGT\n")

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "bundle-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-reference",
            "original_source": {"source": "NCBI Datasets", "url": bundle.resolve().as_uri()},
        }
    )
    downloader = NCBIDownloader(ivcap, cache_dir=cache_dir)
    old_identity = f"{type(downloader).__module__}:{type(downloader).__qualname__}"
    old_key = downloader._entry_cache_key(entry, old_identity)
    old_manifest = cache_dir / f"bundle-entry.{old_key}.entry.json"
    old_manifest.write_text(entry.model_copy(update={"artifact_urn": "urn:ivcap:artifact:old", "aspect_urn": None}).model_dump_json())

    result = downloader.download(entry)[0]
    assert result.artifact_urn != "urn:ivcap:artifact:old"
    assert result.content_encoding == "gzip"
    assert old_manifest.exists()
    assert downloader._entry_manifest_path(cache_dir, entry).is_file()


def test_ncbi_downloader_retries_corrupt_cached_bundle(tmp_path) -> None:
    import zipfile

    bundle = tmp_path / "ncbi-bundle.zip"
    fasta_rel = "GCF_999999999.1/GCF_999999999.1_example_genomic.fna"
    catalog = {
        "assemblies": [
            {"files": [{"filePath": fasta_rel, "fileType": "GENOMIC_NUCLEOTIDE_FASTA"}]}
        ]
    }
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("ncbi_dataset/data/dataset_catalog.json", json.dumps(catalog))
        zf.writestr(f"ncbi_dataset/data/{fasta_rel}", ">chr1\nACGT\n")

    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    corrupt_cached = cache_dir / "bundle-entry.zip"
    corrupt_cached.write_text("partial")

    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "bundle-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-reference",
            "original_source": {
                "source": "NCBI Datasets",
                "url": bundle.resolve().as_uri(),
                "download_mathod": "ncbi-datasets",
            },
        }
    )

    downloader = NCBIDownloader(ivcap, cache_dir=cache_dir)
    results = downloader.download(entry)
    assert len(results) == 2
    replacement = results[0]

    assert replacement.artifact_urn is not None
    assert corrupt_cached.read_bytes()[:2] == b"PK"


def test_ncbi_downloader_extracts_genome_gff_from_bundle(tmp_path) -> None:
    import zipfile

    bundle = tmp_path / "ncbi-gff-bundle"
    gff_rel = "GCF_999999999.1/genomic.gff"
    catalog = {
        "assemblies": [
            {"files": [{"filePath": gff_rel, "fileType": "GFF3"}]}
        ]
    }
    with zipfile.ZipFile(bundle, "w") as zf:
        zf.writestr("ncbi_dataset/data/dataset_catalog.json", json.dumps(catalog))
        zf.writestr(f"ncbi_dataset/data/{gff_rel}", "chr1\tsrc\tgene\t1\t2\t.\t+\t.\tID=g1\n")

    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "bundle-gff",
            "title": "Arabidopsis genome annotation, GFF3",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "genome-annotation",
            "original_source": {
                "source": "NCBI Datasets",
                "url": bundle.resolve().as_uri(),
                "download_mathod": "ncbi-datasets",
            },
        }
    )

    downloader = NCBIDownloader(ivcap)
    results = downloader.download(entry)
    assert len(results) == 1
    replacement = results[0]

    assert replacement.artifact_urn is not None
    assert replacement.aspect_urn is None
    assert replacement.role == "genome-annotation"
    assert replacement.type == "gff"
    assert replacement.content_type == "text/gff3"
    assert replacement.content_encoding == "gzip"
    assert replacement.title == "Arabidopsis genome annotation, GFF3"
    artifact = ivcap.get_artifact(replacement.artifact_urn)
    with gzip.open(Path(artifact.as_local_file()), "rt") as fh:
        assert fh.read() == "chr1\tsrc\tgene\t1\t2\t.\t+\t.\tID=g1\n"


def test_ncbi_downloader_requires_role(tmp_path) -> None:
    source = tmp_path / "bundle.zip"
    source.write_bytes(b"not-a-real-bundle")
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_construct(
        label="missing-role",
        original_source={"source": "NCBI Datasets", "url": source.resolve().as_uri()},
    )

    downloader = NCBIDownloader(ivcap)
    try:
        downloader.download(entry)
        raise AssertionError("expected missing role to fail")
    except ValueError as exc:
        assert "define a role" in str(exc)


def test_ncbi_downloader_rejects_unregistered_role(tmp_path) -> None:
    source = tmp_path / "bundle.zip"
    source.write_bytes(b"not-a-real-bundle")
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_construct(
        label="bad-role",
        role="sequence-report",
        original_source={"source": "NCBI Datasets", "url": source.resolve().as_uri()},
    )

    downloader = NCBIDownloader(ivcap)
    try:
        downloader.download(entry)
        raise AssertionError("expected unknown role to fail")
    except ValueError as exc:
        assert "no registered handler" in str(exc)
        assert "genome-reference" in str(exc)


def test_ncbi_downloader_accepts_custom_role_registration(tmp_path) -> None:
    class DummyRoleHandler:
        role = "custom-role"

        def source_url(self, accession: str) -> str:
            return f"https://example.org/genomes/{accession}"

        def extract(self, entry: DatasetEntry, bundle_path: Path, extract_root: Path, logging) -> Path:
            extract_root.mkdir(parents=True, exist_ok=True)
            target = extract_root / "custom.txt"
            shutil.copyfile(bundle_path, target)
            return target

        def rewrite(self, entry: DatasetEntry, upload_path: Path, replacement: DatasetEntry, logging) -> DatasetEntry:
            return replacement.model_copy(update={"role": self.role, "type": "custom-type", "title": upload_path.name})

    source = tmp_path / "custom.bin"
    source.write_bytes(b"custom")
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entry = DatasetEntry.model_validate(
        {
            "label": "custom-entry",
            "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
            "role": "custom-role",
            "original_source": {"source": "NCBI Datasets", "url": source.resolve().as_uri()},
        }
    )

    downloader = NCBIDownloader(ivcap)
    downloader.register_role_handler(DummyRoleHandler())
    try:
        assert downloader.source_url("GCF_1", "custom-role") == "https://example.org/genomes/GCF_1"
        replacement = downloader.download(entry)[0]
        assert replacement.artifact_urn is not None
        assert replacement.role == "custom-role"
        assert replacement.type == "custom-type"
        assert replacement.content_encoding == "gzip"
        assert replacement.title == "custom.txt.gz"
        artifact = ivcap.get_artifact(replacement.artifact_urn)
        with gzip.open(Path(artifact.as_local_file()), "rb") as fh:
            assert fh.read() == b"custom"
    finally:
        downloader.unregister_role_handler("custom-role")


def test_genome_collection_lists_and_filters_entries() -> None:
    root = Path(__file__).resolve().parents[1]
    sample = root / "tests" / "fixtures" / "aspects" / "00000000-0000-0000-0000-000000000001.json"
    record = json.loads(sample.read_text())
    dataset = DatasetAspect.model_validate(record["content"])
    collection = DatasetCollection(dataset, IVCAP.local(base_dir=root / "ivcap-artifacts"))

    assert len(collection.list_entries()) == 9
    assert "genomic-gff" in collection.list_labels()
    assert len(collection.list_by_role("genome-reference")) == 2
    assert len(collection.list_by_type("jsonl")) == 2


def test_genome_collection_variants_group_compressed_and_uncompressed_reference() -> None:
    root = Path(__file__).resolve().parents[1]
    sample = root / "tests" / "fixtures" / "aspects" / "00000000-0000-0000-0000-000000000001.json"
    record = json.loads(sample.read_text())
    dataset = DatasetAspect.model_validate(record["content"])
    collection = DatasetCollection(dataset, IVCAP.local(base_dir=root / "ivcap-artifacts"))

    variants = collection.list_variants("genome-reference")
    labels = {entry.label for entry in variants}
    assert labels == {
        "GCF-018294505-1-IWGSC-CS-RefSeq-v2-1-genomic-fna",
        "GCF-018294505-1-IWGSC-CS-RefSeq-v2-1-genomic-fna-gz",
    }


def test_genome_collection_materialize_uses_scratch_cache_for_local_artifact(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    sample = root / "tests" / "fixtures" / "aspects" / "00000000-0000-0000-0000-000000000001.json"
    record = json.loads(sample.read_text())
    dataset = DatasetAspect.model_validate(record["content"])
    scratch = tmp_path / "scratch"
    if scratch.exists():
        import shutil

        shutil.rmtree(scratch)

    try:
        readme = root / "README.md"
        dataset.entries[4].artifact_urn = f"urn:{readme.as_uri()}"
        collection = DatasetCollection(
            dataset,
            IVCAP.local(base_dir=root / "ivcap-artifacts"),
            scratch_dir=scratch,
        )
        path = collection.materialize("README-md")
        assert path.is_file()
        assert scratch in path.parents
        assert path.read_text().startswith("#") or len(path.read_text()) > 0
    finally:
        if scratch.exists():
            import shutil

            shutil.rmtree(scratch)


def test_dataset_collection_materialize_uses_dataset_dir_mount(tmp_path) -> None:
    mounted = tmp_path / "mounted-dataset"
    target = mounted / "reference" / "genome.fa"
    target.parent.mkdir(parents=True)
    target.write_text(">chr1\nACGT\n")
    previous = os.environ.get("DATASET_DIR")
    os.environ["DATASET_DIR"] = str(mounted)
    try:
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "mounted-dataset",
                "entries": [
                    {
                        "label": "ref-fasta",
                        "aspect_urn": "urn:ivcap:aspect:00000000-0000-0000-0000-000000000001",
                        "dataset_path": "reference/genome.fa",
                        "content_type": "chemical/seq-na-fasta",
                    }
                ],
            }
        )
        collection = DatasetCollection(dataset, object())
        assert collection.dataset_dir == mounted.resolve()
        assert collection.materialize("ref-fasta") == target.resolve()
    finally:
        if previous is None:
            os.environ.pop("DATASET_DIR", None)
        else:
            os.environ["DATASET_DIR"] = previous


def test_dataset_collection_materialize_falls_back_when_dataset_dir_miss(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    mounted = tmp_path / "mounted-dataset"
    mounted.mkdir()
    payload = root / ".tmp-mounted-fallback.txt"
    previous = os.environ.get("DATASET_DIR")
    os.environ["DATASET_DIR"] = str(mounted)
    try:
        payload.write_text("fallback artifact\n")
        ivcap = IVCAP.local(base_dir=root / "ivcap-artifacts")
        artifact = ivcap.upload_artifact(name="tests/mounted-fallback.txt", file_path=str(payload))
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "mounted-fallback",
                "entries": [
                    {
                        "label": "fallback-entry",
                        "artifact_urn": artifact.id,
                        "dataset_path": "missing/mounted-fallback.txt",
                        "content_type": "text/plain",
                    }
                ],
            }
        )
        collection = DatasetCollection(dataset, ivcap)
        materialized = collection.materialize("fallback-entry")
        assert materialized.is_file()
        assert materialized.read_text() == "fallback artifact\n"
        assert mounted not in materialized.parents
    finally:
        if previous is None:
            os.environ.pop("DATASET_DIR", None)
        else:
            os.environ["DATASET_DIR"] = previous
        if payload.exists():
            payload.unlink()


def test_dataset_collection_materialize_ignores_dataset_path_escape(tmp_path) -> None:
    root = Path(__file__).resolve().parents[1]
    mounted = tmp_path / "mounted-dataset"
    mounted.mkdir()
    payload = root / ".tmp-mounted-escape.txt"
    outside = tmp_path / "outside.txt"
    previous = os.environ.get("DATASET_DIR")
    os.environ["DATASET_DIR"] = str(mounted)
    try:
        payload.write_text("artifact copy\n")
        outside.write_text("outside mount\n")
        ivcap = IVCAP.local(base_dir=root / "ivcap-artifacts")
        artifact = ivcap.upload_artifact(name="tests/mounted-escape.txt", file_path=str(payload))
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "mounted-escape",
                "entries": [
                    {
                        "label": "escape-entry",
                        "artifact_urn": artifact.id,
                        "dataset_path": "../outside.txt",
                        "content_type": "text/plain",
                    }
                ],
            }
        )
        collection = DatasetCollection(dataset, ivcap)
        materialized = collection.materialize("escape-entry")
        assert materialized.is_file()
        assert materialized.read_text() == "artifact copy\n"
        assert materialized.resolve() != outside.resolve()
    finally:
        if previous is None:
            os.environ.pop("DATASET_DIR", None)
        else:
            os.environ["DATASET_DIR"] = previous
        for path in (payload, outside):
            if path.exists():
                path.unlink()


def test_dataset_collection_missing_local_artifact_error_is_clear(tmp_path) -> None:
    previous = os.environ.get("DATASET_DIR")
    os.environ["DATASET_DIR"] = str(tmp_path / "missing-mounted-root")
    try:
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "missing-local-artifact",
                "entries": [
                    {
                        "label": "ref-fasta",
                        "artifact_urn": "urn:file:///definitely/missing/genome.fa",
                        "dataset_path": "missing/genome.fa",
                        "content_type": "chemical/seq-na-fasta",
                    }
                ],
            }
        )
        collection = DatasetCollection(dataset, IVCAP.local(base_dir=Path(__file__).resolve().parents[1] / "ivcap-artifacts"))
        try:
            collection.materialize("ref-fasta")
            raise AssertionError("expected materialize() to fail")
        except ValueError as exc:
            message = str(exc)
            assert "dataset entry 'ref-fasta' exists" in message
            assert "mounted dataset_path" in message
            assert "scratch cache" in message
            assert "/definitely/missing/genome.fa" in message
    finally:
        if previous is None:
            os.environ.pop("DATASET_DIR", None)
        else:
            os.environ["DATASET_DIR"] = previous


def test_genome_collection_materialize_tar_member_into_scratch() -> None:
    root = Path(__file__).resolve().parents[1]
    scratch = root / ".tmp-test-scratch-member"
    if scratch.exists():
        import shutil

        shutil.rmtree(scratch)

    tar_path = root / ".tmp-test-archive.tar.gz"
    try:
        member_name = "nested/example.txt"
        with tarfile.open(tar_path, mode="w:gz") as tar:
            payload = root / ".tmp-example.txt"
            payload.write_text("hello from archive\n")
            tar.add(payload, arcname=member_name)
            payload.unlink()

        ivcap = IVCAP.local(base_dir=root / "ivcap-artifacts")
        artifact = ivcap.upload_artifact(name="archives/example.tar.gz", file_path=str(tar_path))
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "archive-test-dataset",
                "entries": [
                    {
                        "label": "archive-member",
                        "title": "example.txt",
                        "artifact_urn": f"{artifact.id}#{member_name}",
                        "content_type": "text/plain",
                        "role": "documentation",
                    }
                ],
            }
        )
        collection = DatasetCollection(dataset, ivcap, scratch_dir=scratch)
        out = collection.materialize("archive-member")
        assert out.is_file()
        assert scratch in out.parents
        assert out.read_text() == "hello from archive\n"
    finally:
        if tar_path.exists():
            tar_path.unlink()
        if scratch.exists():
            import shutil

            shutil.rmtree(scratch)


def test_genome_dataset_selects_reference_fastas_and_annotations() -> None:
    root = Path(__file__).resolve().parents[1]
    sample = root / "tests" / "fixtures" / "aspects" / "00000000-0000-0000-0000-000000000001.json"
    record = json.loads(sample.read_text())
    dataset = DatasetAspect.model_validate(record["content"])
    generic = DatasetCollection(dataset, IVCAP.local(base_dir=root / "ivcap-artifacts"))
    genome = GenomeDataset(generic)

    fasta_labels = {entry.label for entry in genome.reference_fastas()}
    assert fasta_labels == {
        "GCF-018294505-1-IWGSC-CS-RefSeq-v2-1-genomic-fna",
        "GCF-018294505-1-IWGSC-CS-RefSeq-v2-1-genomic-fna-gz",
    }
    assert [entry.label for entry in genome.annotation_files()] == ["genomic-gff"]
    assert [entry.label for entry in genome.sequence_reports()] == ["sequence-report-jsonl"]
    assert [entry.label for entry in genome.dataset_catalogs()] == ["dataset-catalog-json"]


def test_genome_dataset_materialize_primary_reference_prefers_uncompressed() -> None:
    root = Path(__file__).resolve().parents[1]
    scratch = root / ".tmp-test-scratch-genome"
    plain = root / ".tmp-ref.fa"
    gz = root / ".tmp-ref.fa.gz"
    if scratch.exists():
        import shutil

        shutil.rmtree(scratch)

    try:
        plain.write_text(">chr1\nACGTACGTACGTACGT\n")
        import gzip

        with gzip.open(gz, "wt") as fh:
            fh.write(">chr1\nACGTACGTACGTACGT\n")

        ivcap = IVCAP.local(base_dir=root / "ivcap-artifacts")
        plain_artifact = ivcap.upload_artifact(name="tests/ref.fa", file_path=str(plain))
        gz_artifact = ivcap.upload_artifact(name="tests/ref.fa.gz", file_path=str(gz))
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "small-genome-dataset",
                "entries": [
                    {
                        "label": "ref-fasta",
                        "artifact_urn": plain_artifact.id,
                        "content_type": "chemical/seq-na-fasta",
                        "role": "genome-reference",
                        "type": "reference-fasta",
                    },
                    {
                        "label": "ref-fasta-gz",
                        "artifact_urn": gz_artifact.id,
                        "content_type": "chemical/seq-na-fasta",
                        "content_encoding": "gzip",
                        "role": "genome-reference",
                        "type": "reference-fasta-gzip",
                    },
                ],
            }
        )
        generic = DatasetCollection(
            dataset,
            ivcap,
            scratch_dir=scratch,
        )
        genome = GenomeDataset(generic)
        materialized = genome.materialize_reference_fasta()
        assert materialized.entry.label == "ref-fasta"
        assert materialized.path.is_file()
        assert scratch in materialized.path.parents
    finally:
        for p in (plain, gz):
            if p.exists():
                p.unlink()
        if scratch.exists():
            import shutil

            shutil.rmtree(scratch)


def test_genome_dataset_inspect_and_validate_reference_fasta() -> None:
    root = Path(__file__).resolve().parents[1]
    plain = root / ".tmp-ref-validate.fa"
    scratch = root / ".tmp-test-scratch-validate"
    if scratch.exists():
        import shutil

        shutil.rmtree(scratch)

    try:
        plain.write_text(">chr1\nACGTACGTACGT\n>chr2\nNNNN\n")
        ivcap = IVCAP.local(base_dir=root / "ivcap-artifacts")
        plain_artifact = ivcap.upload_artifact(name="tests/ref-validate.fa", file_path=str(plain))
        dataset = DatasetAspect.model_validate(
            {
                "$schema": "urn:ivcap:schema:dataset.1",
                "label": "validate-dataset",
                "entries": [
                    {
                        "label": "ref-fasta",
                        "artifact_urn": plain_artifact.id,
                        "content_type": "chemical/seq-na-fasta",
                        "role": "genome-reference",
                        "type": "reference-fasta",
                    }
                ],
            }
        )
        genome = GenomeDataset(
            DatasetCollection(dataset, ivcap, scratch_dir=scratch)
        )

        info = genome.inspect_reference_fasta()
        assert info.contigs == 2
        assert info.size_bytes > 0

        info2, warnings = genome.validate_reference_fasta(allow_iupac=True)
        assert info2.contigs == 2
        assert warnings == []
    finally:
        if plain.exists():
            plain.unlink()
        if scratch.exists():
            import shutil

            shutil.rmtree(scratch)


def test_inspect_fasta_reads_gzip_content_not_compressed_bytes() -> None:
    root = Path(__file__).resolve().parents[1]
    gz = root / ".tmp-inspect.fa.gz"
    scratch = root / ".tmp-test-inspect-cache"
    try:
        import gzip

        scratch.mkdir(parents=True, exist_ok=True)
        import os

        os.environ["SCRATCH_DIR"] = str(scratch)
        with gzip.open(gz, "wt") as fh:
            fh.write(">chr1\nACGTACGT\n>chr2\nNNNN\n")

        info = inspect_fasta(gz, "urn:file:///tmp-inspect.fa.gz")
        assert info.contigs == 2
        assert info.has_iupac is False
        assert info.max_line_bytes == 8
        assert any(p.name.endswith('.inspect.json') for p in scratch.glob('inspect-cache/*.inspect.json'))
    finally:
        import os

        os.environ.pop("SCRATCH_DIR", None)
        if gz.exists():
            gz.unlink()
        if scratch.exists():
            import shutil

            shutil.rmtree(scratch)


def test_local_genome_emits_load_event_for_dataset_entity_resolution(tmp_path, monkeypatch) -> None:
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap-artifacts")

    class Report:
        def __init__(self):
            self.events = []

        class _Step:
            def __init__(self, owner, name):
                self.owner = owner
                self.name = name

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def info(self, *_args, **_kwargs):
                return None

            def finished(self, *_args, **_kwargs):
                return None

        def emit(self, event):
            self.events.append(event)

        def step(self, *_args, **_kwargs):
            return self._Step(self, _args[0] if _args else "step")

    class Job:
        def __init__(self, ivcap):
            self.ivcap = ivcap
            self.report = Report()

    job = Job(ivcap)
    accession_urn = "urn:sciansa:genome:test"
    mounted = tmp_path / "mounted"
    fasta = mounted / "reference.fa.gz"
    mounted.mkdir()
    with gzip.open(fasta, "wt") as out:
        out.write(">chr1\nACGT\n")
    monkeypatch.setenv("DATASET_DIR", str(mounted))
    ivcap.add_aspect(
        entity=accession_urn,
        aspect={
            "$schema": "urn:ivcap:schema:dataset.1",
            "entries": [{
                "label": "reference",
                "role": "genome-reference",
                "type": "reference-fasta-gzip",
                "artifact_urn": f"urn:{fasta.as_uri()}",
                "dataset_path": fasta.name,
            }],
        },
    )
    with local_genome(job, None, accession_urn) as (path, source):
        assert path == fasta
        assert source == f"urn:{fasta.as_uri()}"
    assert any("Resolved genome from dataset aspect" in event.options["message"] for event in job.report.events)