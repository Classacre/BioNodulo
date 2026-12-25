"""A stored index is only used for exactly what it was made from, and only when it is whole.

Cloud runs share finished indexes. An index of a nearly equal genome (masking
replaces letters and keeps name and size) gives alignments that look right and
are wrong, so everything that shapes an index has to be in its id, and nothing
but the complete folder that was stored under an id may come back for it.

The store is a dictionary in this process. tar is played by Python's tarfile;
where tar and zstd are installed the same tests also run with them.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution import reference_cache
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.subprocess_runner import CommandExecutionError
from bionodulo.nodes import command_node
from bionodulo.nodes.builtin.alignment_family.bowtie2_build import Bowtie2BuildNode
from bionodulo.nodes.builtin.alignment_family.hisat2_build import HISAT2BuildNode
from bionodulo.nodes.builtin.alignment_family.index import BWAIndexNode
from bionodulo.nodes.builtin.alignment_family.star_index import STARIndexNode
from bionodulo.nodes.builtin.rna_seq_family.kallisto_adapter import KallistoIndexNode
from bionodulo.nodes.builtin.rna_seq_family.salmon_adapter import SalmonIndexNode
from bionodulo.nodes.builtin.single_cell_spatial_family.cellranger_mkref import CellRangerMkrefNode
from bionodulo.nodes.command_node import CommandNode

ROOT = Path(__file__).resolve().parents[2]
WINDOWS = os.name == "nt"
OLD_ID = re.compile(r"[a-z0-9]+-[0-9a-f]{16}")


@dataclass(frozen=True)
class Step:
    """One step whose result is shared: what its index depends on, and what its tool prints and writes."""

    node: type[CommandNode]
    files: tuple[str, ...]
    # Every setting that changes the index, with another value for it.
    settings: dict[str, Any]
    # What the tool answers to the question for its version (from its source), and that version.
    says: str
    version: str
    # The files of the finished index, below the step's output folder.
    built: tuple[str, ...]
    takes_several: bool = False
    exit_code: int = 0
    # Settings that say how the index is made, not what is in it.
    how: tuple[str, ...] = ("threads",)
    name_counts: bool = False
    head: bytes = b""
    fixed: dict[str, str] = field(default_factory=dict)


BWA_USAGE = """
Program: bwa (alignment via Burrows-Wheeler transformation)
Version: 0.7.19-r1273
Contact: Heng Li <hli@ds.dfci.harvard.edu>

Usage:   bwa <command> [options]
"""
BUILT_BY = " version {}\n64-bit\nBuilt on fv-az1234\nCompiler: gcc version 13.3.0 (conda-forge gcc 13.3.0-1)\n"

STEPS = {
    "star": Step(
        STARIndexNode, ("reference", "gtf"), {"genome_sa_index_nbases": 11, "sjdb_overhang": 75},
        "2.7.11b\n", "2.7.11b",
        ("index/SA", "index/Genome", "index/SAindex", "index/chrName.txt", "index/genomeParameters.txt"),
    ),
    "hisat2": Step(
        HISAT2BuildNode, ("reference",), {}, "hisat2-build" + BUILT_BY.format("2.2.2"), "2.2.2",
        tuple(f"index/index.{number}.ht2" for number in range(1, 9)),
    ),
    "bowtie2": Step(
        Bowtie2BuildNode, ("reference",), {}, "/envs/default/bin/bowtie2-build-s" + BUILT_BY.format("2.5.5"), "2.5.5",
        tuple(f"index/index.{part}.bt2" for part in ("1", "2", "3", "4", "rev.1", "rev.2")),
    ),
    "bwa": Step(
        BWAIndexNode, ("reference",), {"algorithm": "bwtsw"}, BWA_USAGE, "0.7.19-r1273",
        tuple(f"index/reference.fa.{part}" for part in ("bwt", "amb", "ann", "pac", "sa")),
        exit_code=1, how=(),
    ),
    "salmon": Step(
        SalmonIndexNode, ("transcripts",), {"kmer": 23}, "salmon 2.3.4\n", "2.3.4",
        tuple(f"index/{name}" for name in (*SalmonIndexNode.REQUIRED_INDEX_FILES, "index.ectab")),
        takes_several=True, fixed={"index/info.json": json.dumps({"index_version": 1, "has_ec_table": True})},
    ),
    "kallisto": Step(
        KallistoIndexNode, ("transcripts",), {"kmer": 21}, "kallisto, version 0.52.0", "0.52.0",
        ("transcripts.idx",), takes_several=True, head=struct.pack("@NN", KallistoIndexNode.INDEX_VERSION, 1),
    ),
    "cellranger": Step(
        CellRangerMkrefNode, ("fasta", "gtf"), {"genome_name": "other", "memory": 64, "ref_version": "2026-A"},
        "cellranger cellranger-9.0.1\n", "cellranger-9.0.1", ("custom_ref/star/SA", "custom_ref/reference.json"),
        name_counts=True,
    ),
}
EVERY_STEP = pytest.mark.parametrize("step", STEPS.values(), ids=STEPS)

GENOME = b">chr1\n" + b"ACGTTGCAAC\n" * 40
GENES = b"chr1\tmade\texon\t1\t90\t.\t+\t.\tgene_id \"g1\";\n" * 4


def _inputs(step: Step, folder: Path, genome: bytes = GENOME) -> dict[str, Any]:
    """The files of a step in *folder*, always under the same names, and its other required values."""
    folder.mkdir(parents=True, exist_ok=True)
    values: dict[str, Any] = {}
    for name in step.files:
        path = folder / ("genes.gtf" if name == "gtf" else "genome.fa")
        path.write_bytes(GENES if name == "gtf" else genome)
        values[name] = [str(path)] if step.takes_several else str(path)
    if step.node is CellRangerMkrefNode:
        values["genome_name"] = "custom_ref"
    return values if step.how == () else {**values, "threads": 2}


def _id(step: Step, inputs: dict[str, Any], version: str | None = "1.0") -> str | None:
    return step.node.reference_cache_id(inputs, version)


def _file_of(inputs: dict[str, Any], name: str) -> Path:
    value = inputs[name]
    return Path(value[0] if isinstance(value, list) else value)


# --- what is in the id -------------------------------------------------------


@EVERY_STEP
def test_one_other_letter_anywhere_gives_another_id(step: Step, tmp_path: Path) -> None:
    inputs = _inputs(step, tmp_path)
    ids = {_id(step, inputs)}
    for name in step.files:
        path = _file_of(inputs, name)
        whole = path.read_bytes()
        places = (0, len(whole) // 3, len(whole) // 2, len(whole) - 2)
        for place in places:
            path.write_bytes(whole[:place] + b"N" + whole[place + 1 :])
            assert path.stat().st_size == len(whole)
            ids.add(_id(step, inputs))
        path.write_bytes(whole)

    assert None not in ids
    assert len(ids) == 1 + 4 * len(step.files)


def test_a_letter_in_the_middle_of_a_large_file_is_seen(tmp_path: Path) -> None:
    """The result cache of a run samples a file over 3 MiB; a genome may differ between the samples."""
    genome = tmp_path / "genome.fa"
    content = bytearray(b"ACGT" * (2 * 1024 * 1024))
    genome.write_bytes(content)
    before = reference_cache.file_identity(genome)
    content[1024 * 1024 + 512 * 1024] = ord("N")
    genome.write_bytes(content)

    assert before == hashlib.sha256(b"ACGT" * (2 * 1024 * 1024)).hexdigest()
    assert reference_cache.file_identity(genome) == hashlib.sha256(content).hexdigest() != before


@EVERY_STEP
def test_the_same_content_elsewhere_gives_the_same_id(step: Step, tmp_path: Path) -> None:
    here, there = _inputs(step, tmp_path / "a"), _inputs(step, tmp_path / "b" / "c")
    assert _id(step, here) == _id(step, there)

    renamed = dict(here)
    for name in step.files:
        path = _file_of(here, name)
        other = path.rename(path.with_name(f"my_{path.name}"))
        renamed[name] = [str(other)] if step.takes_several else str(other)
    # A Cell Ranger reference names the two files it was made from in its reference.json.
    assert (_id(step, renamed) == _id(step, there)) is not step.name_counts


@EVERY_STEP
def test_every_setting_that_changes_the_index_changes_the_id(step: Step, tmp_path: Path) -> None:
    inputs = _inputs(step, tmp_path)
    ids = {_id(step, inputs)} | {_id(step, {**inputs, name: value}) for name, value in step.settings.items()}

    assert None not in ids
    assert len(ids) == 1 + len(step.settings)
    for name in step.how:
        assert _id(step, {**inputs, name: 31}) == _id(step, inputs)


@EVERY_STEP
def test_no_input_of_a_step_is_left_unjudged(step: Step) -> None:
    """A setting added to a step belongs in its id, or in the list of those that do not change the index."""
    declared = step.node.INPUT_TYPES()

    assert {*declared["required"], *declared["optional"]} == {*step.files, *step.settings, *step.how}


@pytest.mark.parametrize("step", [step for step in STEPS.values() if step.takes_several], ids=["salmon", "kallisto"])
def test_the_order_and_the_number_of_files_count(step: Step, tmp_path: Path) -> None:
    first, second, both = tmp_path / "1.fa", tmp_path / "2.fa", tmp_path / "3.fa"
    first.write_bytes(b">t1\nACGT\n")
    second.write_bytes(b">t2\nGGCC\n")
    both.write_bytes(first.read_bytes() + second.read_bytes())

    ids = {_id(step, {"transcripts": files}) for files in ([first, second], [second, first], [first], [both])}

    assert len(ids) == 4


@EVERY_STEP
def test_the_version_that_runs_is_in_the_id(step: Step, tmp_path: Path) -> None:
    inputs = _inputs(step, tmp_path)

    assert _id(step, inputs, "1.0") != _id(step, inputs, "1.1")
    assert _id(step, inputs, None) is None
    assert _id(step, inputs, "") is None


@EVERY_STEP
def test_a_file_that_cannot_be_read_gives_no_id(step: Step, tmp_path: Path) -> None:
    for name in step.files:
        inputs = _inputs(step, tmp_path / name)
        path = _file_of(inputs, name)
        path.unlink()
        assert _id(step, inputs) is None
        path.mkdir()
        assert _id(step, inputs) is None


@pytest.mark.parametrize("path", [None, "", " ", 7, "a\0b", b"\xff\xfe"])
def test_what_is_no_file_has_no_identity(path: Any) -> None:
    assert reference_cache.file_identity(path) is None


def test_values_cannot_be_moved_from_one_part_of_the_id_to_the_next(tmp_path: Path) -> None:
    genome = tmp_path / "genome.fa"
    genome.write_bytes(GENOME)
    ids = {
        reference_cache.compute_ref_id("tool", [genome], "1", settings)
        for settings in ({"a": "x|b=y"}, {"a": "x", "b": "y"}, {"a": "x|b", "c": "y"}, {"a": 1}, {"a": "1"})
    }

    assert len(ids) == 5


@EVERY_STEP
def test_an_id_never_has_the_form_of_the_earlier_rule(step: Step, tmp_path: Path) -> None:
    """Entries made from name and size stay where they are and can be told apart, to delete them."""
    ref_id = _id(step, _inputs(step, tmp_path))

    assert ref_id is not None and re.fullmatch(r"[a-z0-9]+-v2-[0-9a-f]{64}", ref_id)
    assert not OLD_ID.fullmatch(ref_id)


def test_these_are_all_the_steps_that_share_an_index() -> None:
    builtin = ROOT / "bionodulo" / "nodes" / "builtin"
    sharing = {
        path for path in builtin.rglob("*.py") if "def reference_cache_id(" in path.read_text(encoding="utf-8")
    }

    assert sharing == {Path(sys.modules[step.node.__module__].__file__ or "") for step in STEPS.values()}


# --- a store and a tar in this process ----------------------------------------


class Store:
    """The bucket. An object appears in it whole or not at all, as in object storage."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.asked: list[str] = []
        self.while_downloading: Callable[[], None] | None = None
        self.while_uploading: Callable[[], None] | None = None

    def head_object(self, *, Bucket: str, Key: str) -> None:
        self.asked.append(Key)
        if Key not in self.objects:
            raise KeyError(Key)

    def download_file(self, _bucket: str, key: str, destination: str) -> None:
        self._once("while_downloading")
        Path(destination).write_bytes(self.objects[key])

    def upload_file(self, source: str, _bucket: str, key: str) -> None:
        self._once("while_uploading")
        self.objects[key] = Path(source).read_bytes()

    def _once(self, name: str) -> None:
        happens = getattr(self, name)
        setattr(self, name, None)
        if happens is not None:
            happens()

    def only(self) -> bytes:
        [archive] = self.objects.values()
        return archive


class PlayedTar:
    """tar as far as it is asked here, without compression. Like GNU tar it takes an early end between two files."""

    def run(self, command: list[str], **_kwargs: Any) -> SimpleNamespace:
        arguments = command[2:]
        archive = Path(arguments[1])
        try:
            if arguments[0] == "-xf":
                with tarfile.open(archive) as packed:
                    packed.extractall(arguments[3], filter="tar")
            else:
                folder = Path()
                rest = iter(arguments[2:])
                with tarfile.open(archive, "w") as packing:
                    for argument in rest:
                        if argument == "-C":
                            folder = folder / next(rest)
                        else:
                            packing.add(folder / argument, arcname=argument)
        except (tarfile.TarError, OSError) as exc:
            return SimpleNamespace(returncode=2, stdout="", stderr=str(exc))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def opened(self, archive: bytes) -> bytes:
        return archive

    def closed(self, stream: bytes) -> bytes:
        return stream


class RealTar:
    run = staticmethod(subprocess.run)

    def opened(self, archive: bytes) -> bytes:
        return subprocess.run(["zstd", "-dc"], input=archive, capture_output=True, check=True, timeout=60).stdout

    def closed(self, stream: bytes) -> bytes:
        return subprocess.run(["zstd", "-qc"], input=stream, capture_output=True, check=True, timeout=60).stdout


@pytest.fixture(params=["played", "installed"])
def tar(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> PlayedTar | RealTar:
    if request.param == "installed":
        if WINDOWS or not (shutil.which("tar") and shutil.which("zstd") and shutil.which("unzstd")):
            pytest.skip("tar and zstd are not installed")
        return RealTar()
    played = PlayedTar()
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=played.run))
    return played


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Store:
    bucket = Store()
    monkeypatch.setenv("REFERENCE_CACHE_BUCKET", "bucket")
    monkeypatch.delenv("REFERENCE_CACHE_PREFIX", raising=False)
    monkeypatch.setenv("REFERENCE_LOCAL_DIR", str(tmp_path / "refs"))
    monkeypatch.setattr(reference_cache, "_s3", lambda: bucket)
    return bucket


def _on_another_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    refs = tmp_path / "another machine" / "refs"
    monkeypatch.setenv("REFERENCE_LOCAL_DIR", str(refs))
    return refs


def _make_index(folder: Path, letters: str = "one") -> Path:
    (folder / "index").mkdir(parents=True)
    for name in ("Genome", "SA", "SAindex"):
        (folder / "index" / name).write_text(f"{name} of {letters}\n" * 400, encoding="utf-8")
    return folder


def _files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


# --- stage and publish --------------------------------------------------------


def test_what_was_stored_comes_back_whole(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _make_index(tmp_path / "built")
    reference_cache.publish("star-1", built)
    assert list(store.objects) == ["refcache/star-1.tar.zst"]
    refs = _on_another_machine(monkeypatch, tmp_path)

    staged = reference_cache.stage("star-1")

    assert staged == refs / "star-1"
    assert _files(staged) == {**_files(built), ".staged": b""}
    assert [path.name for path in refs.iterdir()] == ["star-1"], "the archive and the scratch folder are gone"
    assert reference_cache.stage("star-1") == staged
    assert store.asked == ["refcache/star-1.tar.zst"], "the second time the folder on this machine is used"


@pytest.mark.parametrize("kept", [0.0, 0.3, 0.6, 0.99])
def test_an_archive_that_was_cut_off_is_a_miss(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kept: float
) -> None:
    reference_cache.publish("star-1", _make_index(tmp_path / "built"))
    archive = tar.opened(store.only()).rstrip(b"\0") if isinstance(tar, PlayedTar) else store.only()
    store.objects["refcache/star-1.tar.zst"] = archive[: int(len(archive) * kept)]
    refs = _on_another_machine(monkeypatch, tmp_path)

    assert reference_cache.stage("star-1") is None
    assert list(refs.iterdir()) == [], "nothing of it stays for a later step"


def test_an_archive_with_other_bytes_is_a_miss(store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """zstd finds that the check sum is wrong after every file has been written in its full size."""
    played = PlayedTar()
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=played.run))
    reference_cache.publish("star-1", _make_index(tmp_path / "built"))
    refs = _on_another_machine(monkeypatch, tmp_path)

    def _wrong_check_sum(command: list[str], **_kwargs: Any) -> SimpleNamespace:
        played.run(command)
        return SimpleNamespace(returncode=2, stdout="", stderr="Restored data doesn't match checksum")

    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=_wrong_check_sum))

    assert reference_cache.stage("star-1") is None
    assert list(refs.iterdir()) == []


def test_an_archive_that_ends_between_two_files_is_a_miss(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """tar unpacks it without a word and with exit code 0."""
    reference_cache.publish("star-1", _make_index(tmp_path / "built"))
    stream = tar.opened(store.only())
    with tarfile.open(fileobj=io.BytesIO(stream)) as packed:
        last = packed.getmembers()[-1].offset
    store.objects["refcache/star-1.tar.zst"] = tar.closed(stream[:last])
    refs = _on_another_machine(monkeypatch, tmp_path)
    probe = tmp_path / "probe"
    probe.mkdir()
    (tmp_path / "cut.tar.zst").write_bytes(store.only())
    unpacking = ["tar", "--use-compress-program=unzstd", "-xf", str(tmp_path / "cut.tar.zst"), "-C", str(probe)]
    assert tar.run(unpacking, capture_output=True).returncode == 0
    assert len(_files(probe)) == 3, "the list of the contents and two of the three files"

    assert reference_cache.stage("star-1") is None
    assert list(refs.iterdir()) == []


def test_an_archive_under_the_id_of_another_index_is_a_miss(store: Store, tar: Any, tmp_path: Path) -> None:
    reference_cache.publish("star-1", _make_index(tmp_path / "built"))
    store.objects["refcache/star-2.tar.zst"] = store.only()

    assert reference_cache.stage("star-2") is None


def test_an_archive_that_does_not_say_what_it_holds_is_a_miss(store: Store, tar: Any, tmp_path: Path) -> None:
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as packing:
        packing.add(_make_index(tmp_path / "built"), arcname=".")
    store.objects["refcache/star-1.tar.zst"] = tar.closed(stream.getvalue())

    assert reference_cache.stage("star-1") is None


def _archive_with(contents: dict[str, Any], *members: tarfile.TarInfo) -> bytes:
    """A tar stream of *members* (a file of three bytes, or a link) that says of itself it holds *contents*."""
    stream = io.BytesIO()
    listing = json.dumps({"id": "star-1", "contents": contents}).encode()
    with tarfile.open(fileobj=stream, mode="w") as packing:
        head = tarfile.TarInfo(reference_cache._CONTENTS_NAME)
        head.size = len(listing)
        packing.addfile(head, io.BytesIO(listing))
        for member in members:
            if not member.islnk() and not member.issym():
                member.size = 3
            packing.addfile(member, io.BytesIO(b"abc") if member.size else None)
    return stream.getvalue()


def _link(name: str, target: str, kind: bytes = tarfile.SYMTYPE) -> tarfile.TarInfo:
    member = tarfile.TarInfo(name)
    member.type, member.linkname = kind, target
    return member


def test_a_file_that_would_land_outside_the_folder_is_a_miss(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refs = _on_another_machine(monkeypatch, tmp_path)
    for name in ("../Genome", "../../star-9/Genome", (tmp_path / "outside" / "Genome").as_posix()):
        store.objects["refcache/star-1.tar.zst"] = tar.closed(_archive_with({"Genome": 3}, tarfile.TarInfo(name)))

        assert reference_cache.stage("star-1") is None
        assert list(refs.iterdir()) == []
        assert not (tmp_path / "outside").exists()


@pytest.mark.skipif(WINDOWS, reason="an ordinary Windows account cannot make symbolic links")
@pytest.mark.parametrize("target", ["/etc/hostname", "../../../genome.fa", "index/../../../genome.fa"])
def test_a_link_that_leads_out_of_the_folder_is_a_miss(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target: str
) -> None:
    """The same path holds another genome on another machine, or nothing."""
    refs = _on_another_machine(monkeypatch, tmp_path)
    contents = {"Genome": f"-> {target}"}
    store.objects["refcache/star-1.tar.zst"] = tar.closed(_archive_with(contents, _link("Genome", target)))
    through = _archive_with(
        {"index": "-> /tmp", "index/evil-reference": 3}, _link("index", "/tmp"), tarfile.TarInfo("index/evil-reference")
    )

    assert reference_cache.stage("star-1") is None
    store.objects["refcache/star-1.tar.zst"] = tar.closed(through)
    assert reference_cache.stage("star-1") is None
    assert not Path("/tmp/evil-reference").exists()
    assert list(refs.iterdir()) == []


@pytest.mark.skipif(WINDOWS, reason="an ordinary Windows account cannot make symbolic links")
def test_a_folder_with_a_link_that_leads_out_is_not_stored(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    genome = tmp_path / "genome.fa"
    genome.write_bytes(GENOME)
    built = _make_index(tmp_path / "built")
    (built / "index" / "lib.so").symlink_to("SA")
    reference_cache.publish("tool-1", built)
    assert len(store.objects) == 1, "a link inside the folder is part of it"
    (built / "index" / "reference.fa").symlink_to(genome)
    (built / "index" / "itself").symlink_to(built / "index" / "SA")

    reference_cache.publish("star-1", built)
    (built / "index" / "reference.fa").unlink()
    reference_cache.publish("star-1", built)
    assert list(store.objects) == ["refcache/tool-1.tar.zst"]

    _on_another_machine(monkeypatch, tmp_path)
    staged = reference_cache.stage("tool-1")
    assert staged is not None and os.readlink(staged / "index" / "lib.so") == "SA"


def test_two_workers_on_one_machine_stage_the_same_index_at_once(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built = _make_index(tmp_path / "built")
    reference_cache.publish("star-1", built)
    refs = _on_another_machine(monkeypatch, tmp_path)
    others: list[Path | None] = []
    store.while_downloading = lambda: others.append(reference_cache.stage("star-1"))

    staged = reference_cache.stage("star-1")

    assert others == [staged] == [refs / "star-1"]
    assert _files(refs / "star-1") == {**_files(built), ".staged": b""}
    assert [path.name for path in refs.iterdir()] == ["star-1"]


def test_a_staged_folder_is_not_written_again_while_another_worker_reads_it(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other worker finishes while this one still unpacks: what it copies from must stay as it is."""
    reference_cache.publish("star-1", _make_index(tmp_path / "built"))
    refs = _on_another_machine(monkeypatch, tmp_path)
    read = refs / "star-1" / "index" / "SA"

    def _slow_tar(command: list[str], **kwargs: Any) -> Any:
        monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=tar.run))
        assert reference_cache.stage("star-1") == refs / "star-1"
        read.write_text("the other worker reads this", encoding="utf-8")
        return tar.run(command, **kwargs)

    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=_slow_tar))

    assert reference_cache.stage("star-1") == refs / "star-1"
    assert read.read_text(encoding="utf-8") == "the other worker reads this"


def test_two_workers_that_store_the_same_index_at_once_both_store_a_whole_one(
    store: Store, tar: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first, second = _make_index(tmp_path / "a", "first"), _make_index(tmp_path / "b", "second, longer")
    seen: list[bytes] = []

    def _other_worker() -> None:
        reference_cache.publish("star-1", second)
        seen.append(store.only())

    store.while_uploading = _other_worker
    reference_cache.publish("star-1", first)

    assert len(seen) == 1
    for built, archive in ((second, seen[0]), (first, store.only())):
        refs = _on_another_machine(monkeypatch, tmp_path / f"reads {built.name}")
        store.objects["refcache/star-1.tar.zst"] = archive
        assert reference_cache.stage("star-1") == refs / "star-1"
        assert _files(refs / "star-1") == {**_files(built), ".staged": b""}


def test_a_tar_that_fails_stores_nothing(store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def _full_disk(command: list[str], **_kwargs: Any) -> SimpleNamespace:
        Path(command[command.index("-cf") + 1]).write_bytes(b"half")
        return SimpleNamespace(returncode=2, stdout="", stderr="No space left on device")

    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=_full_disk))
    reference_cache.publish("star-1", _make_index(tmp_path / "built"))

    assert store.objects == {}
    assert list((tmp_path / "refs").iterdir()) == []


# --- a step that runs ---------------------------------------------------------


class Machine:
    """Runs the commands of a step: answers the question for the version and builds an index of the files it got."""

    def __init__(self, step: Step, says: str | None = None, while_building: Callable[[], None] | None = None) -> None:
        self.step = step
        self.says = step.says if says is None else says
        self.while_building = while_building
        self.commands: list[list[str]] = []
        self.events: list[Any] = []
        self.inputs: dict[str, Any] = {}

    def emit(self, *event: Any) -> None:
        self.events.append(event)

    async def run_command(self, command: list[str], **kwargs: Any) -> dict[str, Any]:
        self.commands.append(command)
        if tuple(command) == self.step.node.TOOL_VERSION_COMMAND:
            self.emit("log", self.says)
            if self.step.exit_code:
                raise CommandExecutionError(command[0], self.step.exit_code, "out", "err", stderr_tail=self.says)
            return {"returncode": 0, "stdout": self.says, "stderr": ""}
        content = b"".join(_file_of(self.inputs, name).read_bytes() for name in self.step.files)
        if self.while_building is not None:
            self.while_building()
        node_out = Path(kwargs["cwd"])
        if not self.step.node.RUN_IN_NODE_OUTPUT_DIR:
            node_out = node_out / self.step.node.NODE_ID
        for name in self.step.built:
            path = node_out / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.step.head + content)
        for name, text in self.step.fixed.items():
            (node_out / name).write_text(text, encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    @property
    def built(self) -> bool:
        return any(tuple(command) != self.step.node.TOOL_VERSION_COMMAND for command in self.commands)


async def _run(machine: Machine, inputs: dict[str, Any], folder: Path) -> bytes:
    """Run the step in *folder* and return the content its index was made from."""
    step = machine.step
    machine.inputs = inputs
    await step.node().run(context=machine, output_dir=str(folder), **inputs)
    return (folder / step.node.NODE_ID / step.built[0]).read_bytes().removeprefix(step.head)


def _content(step: Step, genome: bytes = GENOME) -> bytes:
    return b"".join(GENES if name == "gtf" else genome for name in step.files)


@EVERY_STEP
@pytest.mark.asyncio
async def test_a_masked_genome_never_gets_the_index_of_the_unmasked_one(
    step: Step, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=PlayedTar().run))
    masked = GENOME.replace(b"TTG", b"NNN")
    assert len(masked) == len(GENOME) and masked != GENOME

    first = Machine(step)
    assert await _run(first, _inputs(step, tmp_path / "user 1"), tmp_path / "run1") == _content(step)
    assert first.built and len(store.objects) == 1

    _on_another_machine(monkeypatch, tmp_path / "2")
    second = Machine(step)
    assert await _run(second, _inputs(step, tmp_path / "user 2", masked), tmp_path / "run2") == _content(step, masked)
    assert second.built and len(store.objects) == 2

    _on_another_machine(monkeypatch, tmp_path / "3")
    third = Machine(step)
    assert await _run(third, _inputs(step, tmp_path / "user 3"), tmp_path / "run3") == _content(step)
    assert not third.built, "the same genome of another user is not indexed again"
    assert len(store.objects) == 2


@EVERY_STEP
@pytest.mark.asyncio
async def test_the_program_that_runs_says_its_version(
    step: Step, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The number a step was written for says nothing of what the environment or the PATH holds."""
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=PlayedTar().run))
    inputs = _inputs(step, tmp_path / "files")
    machine = Machine(step)
    await _run(machine, inputs, tmp_path / "run1")

    assert store.asked == [f"refcache/{_id(step, inputs, step.version)}.tar.zst"]
    assert machine.events == [], "the question is not part of the step's log"

    other = Machine(step, says=step.says.replace(step.version, "99.1"))
    assert step.version not in other.says
    await _run(other, inputs, tmp_path / "run2")
    assert other.built
    assert store.asked[1:] == [f"refcache/{_id(step, inputs, '99.1')}.tar.zst"]


@pytest.mark.parametrize("says", ["", "command not found", "version unknown"])
@EVERY_STEP
@pytest.mark.asyncio
async def test_a_tool_that_does_not_say_its_version_leaves_the_store_alone(
    step: Step, says: str, store: Store, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    machine = Machine(step, says=says)

    assert await _run(machine, _inputs(step, tmp_path / "files"), tmp_path / "run") == _content(step)
    assert machine.built
    assert (store.asked, store.objects) == ([], {})
    assert f"{step.node.TOOL_VERSION_COMMAND[0]} did not say its version" in caplog.text


@pytest.mark.asyncio
async def test_a_missing_file_leaves_the_store_alone(store: Store, tmp_path: Path) -> None:
    step = STEPS["star"]
    inputs = _inputs(step, tmp_path / "files")
    _file_of(inputs, "gtf").unlink()

    with pytest.raises(FileNotFoundError):
        await _run(Machine(step), inputs, tmp_path / "run")

    assert (store.asked, store.objects) == ([], {})


@EVERY_STEP
@pytest.mark.asyncio
async def test_an_entry_of_the_earlier_rule_is_never_found(step: Step, store: Store, tmp_path: Path) -> None:
    """The bucket holds every entry the rule of name and size could have made for these files."""
    inputs = _inputs(step, tmp_path / "files")
    kind = next(name for name, candidate in STEPS.items() if candidate is step)
    names = [f"{_file_of(inputs, name).name}:{_file_of(inputs, name).stat().st_size}" for name in step.files]
    rest = {
        "star": ["STAR2.7.11b", "sa14", "oh100"],
        "hisat2": ["hisat2-2.2.2"],
        "bowtie2": ["bowtie2-2.5.5"],
        "bwa": ["bwa-0.7.19", "auto"],
        "salmon": ["salmon-2.3.4", "k31"],
        "kallisto": ["kallisto-0.52.0", "k31"],
        "cellranger": ["custom_ref", "", "cellranger-9.0.1"],
    }[kind]
    old = f"{kind}-{hashlib.sha256('|'.join([*names, *rest]).encode()).hexdigest()[:16]}"
    assert OLD_ID.fullmatch(old)
    store.objects[f"refcache/{old}.tar.zst"] = b"an index of who knows which genome"

    machine = Machine(step)
    await _run(machine, inputs, tmp_path / "run")

    assert machine.built
    assert len(store.asked) == 1 and old not in store.asked[0]


@pytest.mark.asyncio
async def test_without_a_store_nothing_is_read_or_asked(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The desktop app has no shared store and must not read a genome twice for nothing."""
    monkeypatch.delenv("REFERENCE_CACHE_BUCKET")
    monkeypatch.setattr(reference_cache, "file_identity", lambda path: pytest.fail(f"read {path}"))
    machine = Machine(STEPS["star"])

    await _run(machine, _inputs(STEPS["star"], tmp_path / "files"), tmp_path / "run")

    assert len(machine.commands) == 1


@pytest.mark.asyncio
async def test_the_genome_is_read_off_the_event_loop(
    tmp_path: Path, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads: list[int] = []

    def _identity(path: Any) -> str:
        threads.append(threading.get_ident())
        return Path(path).name

    monkeypatch.setattr(reference_cache, "file_identity", _identity)
    await _run(Machine(STEPS["star"]), _inputs(STEPS["star"], tmp_path / "files"), tmp_path / "run")

    assert len(threads) == 4, "both files, before the store is asked and again before the index is stored"
    assert threading.get_ident() not in threads


@EVERY_STEP
@pytest.mark.asyncio
async def test_an_index_whose_file_changed_during_the_build_is_not_stored(
    step: Step, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=PlayedTar().run))
    for name in step.files:
        inputs = _inputs(step, tmp_path / name)
        path = _file_of(inputs, name)
        machine = Machine(step, while_building=lambda: path.write_bytes(path.read_bytes().replace(b"1", b"2")))

        await _run(machine, inputs, tmp_path / f"run {name}")

        assert machine.built and store.asked
        assert store.objects == {}


@pytest.mark.asyncio
async def test_a_stored_index_replaces_what_an_interrupted_attempt_left(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=PlayedTar().run))
    step = STEPS["star"]
    inputs = _inputs(step, tmp_path / "files")
    await _run(Machine(step), inputs, tmp_path / "run1")
    left = tmp_path / "run2" / step.node.NODE_ID
    for name in step.built:
        (left / name).parent.mkdir(parents=True, exist_ok=True)
        (left / name).write_bytes(b"half of a file")

    machine = Machine(step)

    assert await _run(machine, inputs, tmp_path / "run2") == _content(step)
    assert not machine.built


@pytest.mark.asyncio
async def test_an_index_that_could_not_be_copied_whole_is_built(
    store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=PlayedTar().run))
    step = STEPS["cellranger"]
    inputs = _inputs(step, tmp_path / "files")
    await _run(Machine(step), inputs, tmp_path / "run1")

    def _full_disk(_source: Path, target: Path) -> None:
        (target / "star").mkdir(parents=True)
        (target / "star" / "SA").write_bytes(b"half")
        raise OSError("No space left on device")

    left: list[bool] = []
    copying = SimpleNamespace(copytree=_full_disk, copy2=shutil.copy2, rmtree=shutil.rmtree)
    monkeypatch.setattr(command_node, "shutil", copying)
    machine = Machine(step)
    # mkref refuses to start when the folder it is to make is there already.
    machine.while_building = lambda: left.append((tmp_path / "run2" / step.node.NODE_ID / "custom_ref").exists())

    assert await _run(machine, inputs, tmp_path / "run2") == _content(step)
    assert machine.built and left == [False]


class _AsksARealProgram(CommandNode):
    """Its tool answers like BWA: the version among other text, on the error stream, with a failing exit code."""

    NODE_ID = "asks_a_real_program"
    ENV_VARS = {"MADE_UP_VERSION": "3.1-r7"}
    TOOL_VERSION_COMMAND = (
        sys.executable, "-c",
        "import os, sys; sys.stderr.write('\\nUsage: tool\\nVersion: ' + os.environ['MADE_UP_VERSION'] + '\\n'); sys.exit(1)",
    )
    TOOL_VERSION_PATTERN = r"^Version: (\S+)"


@pytest.mark.parametrize("inside_a_run", [True, False])
@pytest.mark.asyncio
async def test_a_real_program_is_asked_the_way_the_step_starts_it(tmp_path: Path, inside_a_run: bool) -> None:
    events: list[Any] = []
    context = ExecutionContext(
        run_id="r", node_id="n", node_type="asks_a_real_program", node_dir=tmp_path, workspace_dir=tmp_path,
        params={}, api_secrets={}, emit=lambda *event: events.append(event), cancel_event=asyncio.Event(),
    )

    version = await command_node._running_tool_version(
        _AsksARealProgram, context if inside_a_run else None, tmp_path
    )

    assert version == "3.1-r7"
    assert events == []
    assert list(tmp_path.iterdir()) == [], "the answer leaves no file among the step's results"
    context.log("info", "the step's own log still works")
    assert len(events) == 1
