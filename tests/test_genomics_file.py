"""Role-based materialization of resolved genome dataset entries."""

from pathlib import Path

import pytest
from ivcap_client import IVCAP
from ivcap_service import InputError

from ivcap_genomics import as_local_genomics_file, local_genome


class Report:
    def __init__(self):
        self.events = []

    def emit(self, event):
        self.events.append(event)


class Job:
    def __init__(self, ivcap):
        self.ivcap = ivcap
        self.report = Report()


def test_role_uses_mounted_file_and_returns_entry(tmp_path, monkeypatch):
    mounted = tmp_path / "mounted"
    mounted.mkdir()
    annotation = mounted / "annotation.gff"
    annotation.write_text("chr1\t.\tgene\t1\t4\t.\t+\t.\tID=g1\n")
    monkeypatch.setenv("DATASET_DIR", str(mounted))
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    entity = "urn:example:genome:one"
    aspect = ivcap.add_aspect(
        entity=entity,
        aspect={
            "$schema": "urn:ivcap:schema:dataset.1",
            "entries": [
                {
                    "label": "annotation",
                    "role": "genome-annotation",
                    "artifact_urn": f"urn:{annotation.as_uri()}",
                    "dataset_path": annotation.name,
                },
                {
                    "label": "reference",
                    "role": "genome-reference",
                    "artifact_urn": "urn:file:///missing/reference.fa",
                },
            ],
        },
    )
    job = Job(ivcap)
    for urn in (entity, aspect.id):
        with as_local_genomics_file(job, urn, "genome-annotation") as (path, entry):
            assert path == annotation.resolve()
            assert entry.artifact_urn == f"urn:{annotation.as_uri()}"
            assert entry.label == "annotation"
            assert entry.role == "genome-annotation"
            assert entry.dataset_path == annotation.name
    assert len(job.report.events) == 2
    assert all(event.options["role"] == "genome-annotation" for event in job.report.events)


def test_role_errors_are_explicit_and_do_not_download(tmp_path):
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    job = Job(ivcap)
    with pytest.raises(InputError, match="role must not be empty"):
        with as_local_genomics_file(job, "urn:example:missing", ""):
            pass
    with pytest.raises(InputError, match="no dataset aspect found"):
        with as_local_genomics_file(job, "urn:example:missing", "genome-annotation"):
            pass

    entity = "urn:example:genome:two"
    ivcap.add_aspect(
        entity=entity,
        aspect={
            "$schema": "urn:ivcap:schema:dataset.1",
            "entries": [{"label": "report", "role": "genome-report", "aspect_urn": "urn:ivcap:aspect:report"}],
        },
    )
    with pytest.raises(InputError, match="found 0"):
        with as_local_genomics_file(job, entity, "genome-annotation"):
            pass
    with pytest.raises(InputError, match="unknown genome role.*supported roles:.*genome-reference"):
        with as_local_genomics_file(job, entity, "reference-genome"):
            pass
    with pytest.raises(ValueError, match="does not reference an artifact"):
        with as_local_genomics_file(job, entity, "genome-report"):
            pass

    ivcap.add_aspect(
        entity=entity,
        aspect={"$schema": "urn:ivcap:schema:dataset.1", "entries": []},
    )
    with pytest.raises(InputError, match="multiple dataset aspects"):
        with as_local_genomics_file(job, entity, "genome-report"):
            pass


def test_duplicate_role_is_ambiguous(tmp_path):
    ivcap = IVCAP.local(base_dir=tmp_path / "ivcap")
    aspect = ivcap.add_aspect(
        entity="urn:example:genome:three",
        aspect={
            "$schema": "urn:ivcap:schema:dataset.1",
            "entries": [
                {"label": "a", "role": "genome-reference", "artifact_urn": "urn:file:///missing/a.fa"},
                {"label": "b", "role": "genome-reference", "artifact_urn": "urn:file:///missing/b.fa"},
            ],
        },
    )
    with pytest.raises(InputError, match="found 2"):
        with as_local_genomics_file(Job(ivcap), aspect.id, "genome-reference"):
            pass


def test_local_genome_still_accepts_direct_fasta(tmp_path):
    fasta = tmp_path / "reference.fa"
    fasta.write_text(">chr1\nACGT\n")
    job = Job(IVCAP.local(base_dir=tmp_path / "ivcap"))
    with local_genome(job, f"urn:{fasta.as_uri()}", None) as (path, source):
        assert Path(path).read_text() == ">chr1\nACGT\n"
        assert source == f"urn:{fasta.as_uri()}"