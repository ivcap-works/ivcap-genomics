import gzip
from pathlib import Path

from ivcap_client import IVCAP, DatasetAspect

from ivcap_genomics import DatasetCollection, GenomeDataset


def test_materialize_reference_fasta_places_compressed_index_beside_it(tmp_path: Path) -> None:
    fasta = tmp_path / "source.fna.gz"
    index = tmp_path / "source.fna.fai.gz"
    with gzip.open(fasta, "wb") as out:
        out.write(b">chr1\nACGT\n")
    with gzip.open(index, "wb") as out:
        out.write(b"chr1\t4\t6\t4\t5\n")

    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    fasta_artifact = ivcap.upload_artifact(name="source.fna.gz", file_path=str(fasta))
    index_artifact = ivcap.upload_artifact(name="source.fna.fai.gz", file_path=str(index))
    dataset = DatasetAspect.model_validate(
        {
            "label": "test-genome",
            "entries": [
                {
                    "label": "reference",
                    "title": "Example genome FASTA",
                    "artifact_urn": fasta_artifact.id,
                    "role": "genome-reference",
                    "content_encoding": "gzip",
                },
                {
                    "label": "reference-fai",
                    "title": "Example FASTA index",
                    "artifact_urn": index_artifact.id,
                    "role": "genome-reference-index",
                    "type": "fasta-index-gzip",
                    "content_encoding": "gzip",
                    "metadata": {"reference-genome": "reference"},
                },
            ],
        }
    )

    genome = GenomeDataset(DatasetCollection(dataset, ivcap))
    materialized = genome.materialize_reference_fasta()
    sidecar = materialized.path.with_suffix("").with_name(materialized.path.with_suffix("").name + ".fai.gz")

    assert materialized.path.is_file()
    assert sidecar.is_file()
    with gzip.open(sidecar, "rb") as fh:
        assert fh.read() == b"chr1\t4\t6\t4\t5\n"