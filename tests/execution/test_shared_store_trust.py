"""What the shared store is given, and what is believed of what comes out of it.

Every cloud worker can write to the store, and a run aligns against an index
from it, or starts a program from it, without anybody looking. So an index is
checked on its way in and on its way out, a program is compared with the
checksum on record, and nothing that names a folder of one person goes in.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import shutil
import struct
import subprocess
import sys
import tarfile
import zipfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution import external_binary, reference_cache
from bionodulo.nodes.builtin.alignment_family.star_adapter import star_genome_without_paths, unfinished_star_genome
from bionodulo.nodes.builtin.rna_seq_family.kallisto_adapter import _validate_kallisto_index_end
from bionodulo.nodes.command_node import CommandNode, _folders_of_the_run
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.shared_store import (
    EVERY_STEP,
    STEPS,
    Machine,
    PlayedTar,
    Step,
    Store,
    content_of,
    kallisto_index,
    on_another_machine,
    run_step,
    step_inputs,
    use_store,
)


@pytest.fixture
def store(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Store:
    monkeypatch.setattr(reference_cache, "subprocess", SimpleNamespace(run=PlayedTar().run))
    return use_store(monkeypatch, tmp_path / "refs")


def _files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def _stored(archive: bytes) -> dict[str, bytes]:
    """The files in an archive of the store, without the list of its contents."""
    found = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as packed:
        for member in packed.getmembers():
            stream = packed.extractfile(member)
            if stream is not None and member.name != reference_cache._CONTENTS_NAME:
                found[member.name] = stream.read()
    return found


# --- an unfinished index ------------------------------------------------------


def _finished(step: Step, folder: Path) -> list[str]:
    """The names of the files of a finished index that it cannot do without."""
    notes = step.notes(["--genomeDir", "g", "--genomeFastaFiles", "f", "--sjdbGTFfile", "g", "--fasta", "f", "--genes", "g"], folder, 1)
    return [name for name in (*step.built, *notes) if name not in step.spare]


def _without(name: str) -> Callable[[Path], None]:
    return lambda node_out: (node_out / name).unlink()


def _cut(name: str, size: int) -> Callable[[Path], None]:
    def _cut_off(node_out: Path) -> None:
        content = (node_out / name).read_bytes()
        assert len(content) > size
        (node_out / name).write_bytes(content[:size])

    return _cut_off


ONE_FILE_LOST = [
    pytest.param(step, damage, id=f"{kind}-{how}-{name}")
    for kind, step in STEPS.items()
    for name in _finished(step, Path("run"))
    for how, damage in (("without", _without(name)), ("empty", _cut(name, 0)))
    if not (how == "empty" and name in step.may_be_empty)
]
CUT_OFF = [
    pytest.param(STEPS["star"], _cut("index/SA", 100), id="star-half-index/SA"),
    pytest.param(STEPS["star"], _cut("index/Genome", 100), id="star-half-index/Genome"),
    pytest.param(STEPS["cellranger"], _cut("custom_ref/star/SA", 100), id="cellranger-half-custom_ref/star/SA"),
    pytest.param(STEPS["cellranger"], _cut("custom_ref/reference.json", 20), id="cellranger-half-custom_ref/reference.json"),
    pytest.param(STEPS["salmon"], _cut("index/info.json", 10), id="salmon-half-index/info.json"),
    pytest.param(STEPS["kallisto"], _cut("transcripts.idx", len(STEPS["kallisto"].head) + 5), id="kallisto-half-list"),
]


@pytest.mark.parametrize(("step", "damage"), ONE_FILE_LOST + CUT_OFF)
@pytest.mark.asyncio
async def test_an_unfinished_index_is_not_stored(
    step: Step, damage: Callable[[Path], None], store: Store, tmp_path: Path
) -> None:
    """The tool reports success, but its result is not whole: the step fails and nobody else ever sees it."""
    machine = Machine(step, damage=damage)

    with pytest.raises((RuntimeError, FileNotFoundError), match="(?i)incomplete|invalid|no complete|did not create"):
        await run_step(machine, step_inputs(step, tmp_path / "files"), tmp_path / "run")

    assert machine.built and store.asked
    assert store.objects == {}


# The check is the same one; here it is enough that each step asks it.
@pytest.mark.parametrize(
    ("step", "damage"),
    [pytest.param(step, _without(_finished(step, Path("run"))[-1]), id=kind) for kind, step in STEPS.items()] + CUT_OFF,
)
@pytest.mark.asyncio
async def test_a_stored_unfinished_index_is_built_again_and_replaced(
    step: Step, damage: Callable[[Path], None], store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = step_inputs(step, tmp_path / "files")
    await run_step(Machine(step), inputs, tmp_path / "run1")
    [key] = store.objects
    whole = _stored(store.only())
    # As an earlier worker stored it: a whole archive of an index that is not whole.
    unfinished = tmp_path / "unfinished"
    for name, content in whole.items():
        (unfinished / name).parent.mkdir(parents=True, exist_ok=True)
        (unfinished / name).write_bytes(content)
    damage(unfinished)
    reference_cache.publish(key.removeprefix("refcache/").removesuffix(".tar.zst"), unfinished)
    assert _stored(store.objects[key]) == _files(unfinished) != whole

    on_another_machine(monkeypatch, tmp_path / "2")
    second = Machine(step)
    assert await run_step(second, inputs, tmp_path / "run2") == content_of(step)
    assert second.built
    assert list(store.objects) == [key] and _stored(store.objects[key]).keys() == whole.keys()

    again = Machine(step)
    assert await run_step(again, inputs, tmp_path / "run3") == content_of(step)
    assert not again.built, "this machine asks the store again and does not keep the unfinished copy"

    on_another_machine(monkeypatch, tmp_path / "3")
    third = Machine(step)
    assert await run_step(third, inputs, tmp_path / "run4") == content_of(step)
    assert not third.built


@EVERY_STEP
@pytest.mark.asyncio
async def test_a_finished_index_needs_nothing_but_its_own_files(step: Step, store: Store, tmp_path: Path) -> None:
    """What a tool leaves beside them may go missing, and is not asked for."""

    def _tidied(node_out: Path) -> None:
        for name in step.spare:
            (node_out / name).unlink()

    await run_step(Machine(step, damage=_tidied), step_inputs(step, tmp_path / "files"), tmp_path / "run")

    assert _finished(step, Path("run")) and set(_finished(step, Path("run"))) <= _stored(store.only()).keys()


class _AlwaysLeavesOneOut(CommandNode):
    """A step of somebody else that has no check of its own."""

    NODE_ID = "leaves_one_out"
    RETURN_TYPES = ("FILE", "FILE")
    RETURN_NAMES = ("first", "second")
    TOOL_VERSION_COMMAND = ("tool", "--version")
    TOOL_VERSION_PATTERN = r"(\S+)"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir, cls.NODE_ID, name) for name in ("first", "second")]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["tool"]

    @classmethod
    def reference_cache_id(cls, inputs: dict[str, Any], tool_version: str | None) -> str:
        return "tool-1"


@pytest.mark.asyncio
async def test_a_stored_result_without_one_of_the_outputs_is_built_again(store: Store, tmp_path: Path) -> None:
    (tmp_path / "half").mkdir()
    (tmp_path / "half" / "first").write_text("stored", encoding="utf-8")
    reference_cache.publish("tool-1", tmp_path / "half")

    class _Context:
        async def run_command(self, command: list[str], **kwargs: Any) -> dict[str, Any]:
            for name in ("first", "second") if len(command) == 1 else ():
                Path(kwargs["cwd"], "leaves_one_out", name).write_text("built", encoding="utf-8")
            return {"returncode": 0, "stdout": "1", "stderr": ""}

    outputs = await _AlwaysLeavesOneOut().run(context=_Context(), output_dir=str(tmp_path / "run"))

    assert [Path(path).read_text(encoding="utf-8") for path in outputs] == ["built", "built"]
    assert _stored(store.only()) == {"first": b"built", "second": b"built"}


def test_a_kallisto_index_that_ends_anywhere_is_unfinished(tmp_path: Path) -> None:
    whole = kallisto_index(b"the list of targets", kmer=21)
    path = tmp_path / "transcripts.idx"
    # The parts up to the graph are looked at first, also when the index comes from elsewhere.
    for size in range(2 * struct.calcsize("@N"), len(whole)):
        path.write_bytes(whole[:size])
        assert "ends before its last part" in str(_validate_kallisto_index_end(path, 21)), size

    path.write_bytes(whole)
    assert _validate_kallisto_index_end(path, 21) is True
    path.write_bytes(kallisto_index(b"", names=()))
    assert _validate_kallisto_index_end(path, 31) is True


def test_a_star_genome_of_another_release_without_sizes_is_accepted(tmp_path: Path) -> None:
    """STAR itself goes by the sizes only when genomeParameters.txt has them."""
    for name, text in STEPS["star"].notes(["--genomeDir", "g", "--genomeFastaFiles", "f", "--sjdbGTFfile", "g"], tmp_path, 3).items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    genome = tmp_path / "index"
    for name in ("Genome", "SA", "SAindex"):
        (genome / name).write_bytes(b"abcd")
    assert unfinished_star_genome(genome) == "Genome has 4 of 3 bytes"

    parameters = genome / "genomeParameters.txt"
    parameters.write_text(parameters.read_text(encoding="utf-8").replace("genomeFileSizes\t3 3\n", ""), encoding="utf-8")
    assert unfinished_star_genome(genome) is None


# --- the paths of the person who built it --------------------------------------


@EVERY_STEP
@pytest.mark.asyncio
async def test_no_folder_of_a_person_stands_in_a_stored_index(
    step: Step, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    person = tmp_path / "Jan Jansen" / "patient 12"
    inputs = step_inputs(step, person / "genomes")

    await run_step(Machine(step), inputs, person / "run")

    stored = _stored(store.only())
    assert len(stored) >= len(_finished(step, person))
    for name, content in stored.items():
        for word in (b"Jansen", b"patient", tmp_path.name.encode()):
            assert word not in content, name
    # What the person has is what the tool made; only what is shared differs.
    own = _files(person / "run" / step.node.NODE_ID)
    assert {name for name in own if own[name] != stored.get(name)} == {
        name for name in own if name.endswith(("genomeParameters.txt", "Log.out"))
    }

    on_another_machine(monkeypatch, tmp_path)
    other = Machine(step)
    assert await run_step(other, step_inputs(step, tmp_path / "other"), tmp_path / "run2") == content_of(step)
    assert not other.built


def test_star_reads_the_same_settings_from_the_shared_parameters(tmp_path: Path) -> None:
    """All that differs is the command and the values that are paths, and no name is left without a value."""
    written = STEPS["star"].notes(
        ["STAR", "--genomeDir", "/w/index", "--genomeFastaFiles", "/w/my genome.fa", "--sjdbGTFfile", "/w/genes of Jan.gtf"],
        tmp_path, 7,
    )["index/genomeParameters.txt"]
    (tmp_path / "genomeParameters.txt").write_bytes(written.encode())

    changes = star_genome_without_paths(tmp_path)

    shared = (changes["genomeParameters.txt"] or b"").decode()
    differ = [new for old, new in zip(written.split("\n"), shared.split("\n"), strict=True) if old != new]
    assert differ == ["### STAR --runMode genomeGenerate", "genomeFastaFiles\tgenome.fa", "sjdbGTFfile\tgenes.gtf"]
    assert "### GstrandBit 32\n" in shared and "sjdbFileChrStartEnd\t- \n" in shared
    assert all(len(line.split()) >= 2 for line in shared.splitlines())
    assert changes["Log.out"] is None


@pytest.mark.parametrize("place", ["the genome", "the run"])
@pytest.mark.asyncio
async def test_an_index_that_still_names_a_folder_is_not_shared(
    place: str, store: Store, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A release of a tool may write a path where none was before. The person keeps the index; nobody else gets it."""
    step = STEPS["bwa"]
    folder = tmp_path / ("genomes" if place == "the genome" else "run")

    def _notes(node_out: Path) -> None:
        (node_out / "index" / "notes.txt").write_text(f"made in {folder / 'x'}\n", encoding="utf-8")

    machine = Machine(step, damage=_notes)

    assert await run_step(machine, step_inputs(step, tmp_path / "genomes"), tmp_path / "run") == content_of(step)
    assert store.objects == {}
    assert "is not shared: index/notes.txt names a folder of this run" in capsys.readouterr().err


def test_the_folders_of_a_run_are_those_of_its_files_and_its_own(tmp_path: Path) -> None:
    """Also under the name a link leads to, which a tool may note instead of the link."""
    here, real = tmp_path / "here", tmp_path / "real"
    real.mkdir()
    try:
        here.symlink_to(real, target_is_directory=True)
    except OSError:
        here = real
    inputs = {"reference": str(here / "genome.fa"), "transcripts": [str(tmp_path / "t" / "1.fa")], "kmer": 31, "algorithm": "auto"}

    folders = _folders_of_the_run(inputs, tmp_path / "run", None)

    assert folders == sorted({f"{folder}{os.sep}" for folder in (here, real, tmp_path / "t", tmp_path / "run")})
    assert _folders_of_the_run({"reference": os.path.abspath(os.sep) + "genome.fa"}) == [], "every path begins so"


def test_only_texts_are_searched_for_folders(store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "built"
    folder.mkdir()
    (folder / "SA").write_bytes(b"\0/home/jan/")
    reference_cache.publish("star-1", folder, private=["/home/jan/"])
    assert len(store.objects) == 1

    (folder / "genes.tab").write_bytes(b"/home/jan/" * 3)
    monkeypatch.setattr(reference_cache, "_LARGEST_NOTE_BYTES", 29)
    reference_cache.publish("star-2", folder, private=["/home/jan/"])
    assert len(store.objects) == 2, "the genome itself is not read a third time"
    monkeypatch.setattr(reference_cache, "_LARGEST_NOTE_BYTES", 30)
    reference_cache.publish("star-3", folder, private=["/home/jan/"])
    assert len(store.objects) == 2
    reference_cache.publish("star-3", folder, instead={"genes.tab": b"/home/jan/"}, private=["/home/jan/"])
    assert len(store.objects) == 2, "what is put in its place is looked at too"
    reference_cache.publish("star-3", folder, instead={"genes.tab": None, "not there": b"x"}, private=["/home/jan/"])
    assert _stored(store.objects["refcache/star-3.tar.zst"]) == {"SA": b"\0/home/jan/"}


@pytest.mark.parametrize("tar", ["played", "installed"])
def test_a_changed_file_reaches_others_and_the_folder_stays(
    tar: str, store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if tar == "installed":
        if sys.platform == "win32" or not all(shutil.which(program) for program in ("tar", "zstd", "unzstd")):
            pytest.skip("tar and zstd are not installed")
        monkeypatch.setattr(reference_cache, "subprocess", subprocess)
    folder = tmp_path / "built"
    (folder / "index").mkdir(parents=True)
    (folder / "index" / "a b.txt").write_bytes(b"mine")
    (folder / "index" / "-C").write_bytes(b"a name that looks like an option")
    (folder / "log").write_bytes(b"mine")

    reference_cache.publish("star-1", folder, instead={"index/a b.txt": b"for everybody", "log": None})

    on_another_machine(monkeypatch, tmp_path)
    staged = reference_cache.stage("star-1")
    assert staged is not None
    assert _files(staged) == {
        "index/a b.txt": b"for everybody", "index/-C": b"a name that looks like an option", ".staged": b"",
    }
    assert (folder / "index" / "a b.txt").read_bytes() == b"mine" and (folder / "log").exists()


def test_a_discarded_copy_is_asked_for_again(store: Store, tmp_path: Path) -> None:
    (tmp_path / "built").mkdir()
    (tmp_path / "built" / "SA").write_bytes(b"old")
    reference_cache.discard("star-1")
    reference_cache.publish("star-1", tmp_path / "built")
    staged = reference_cache.stage("star-1")
    (tmp_path / "built" / "SA").write_bytes(b"new")
    reference_cache.publish("star-1", tmp_path / "built")
    assert staged is not None and reference_cache.stage("star-1") == staged
    assert (staged / "SA").read_bytes() == b"old"

    reference_cache.discard("star-1")

    assert list(staged.parent.iterdir()) == []
    assert reference_cache.stage("star-1") == staged
    assert (staged / "SA").read_bytes() == b"new"


# --- the programs of tool makers ----------------------------------------------


def _program(says: str = "toolx", name: str = "toolx") -> bytes:
    """A maker's archive: a folder with the version in its name, bin/<program> inside."""
    payload = f"#!/bin/sh\necho {says}\n".encode()
    member = tarfile.TarInfo(f"toolx-1.2.3/bin/{name}")
    member.size, member.mode = len(payload), 0o755
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as packing:
        packing.addfile(member, io.BytesIO(payload))
    return stream.getvalue()


SOURCE = "https://maker.example/toolx-1.2.3-linux-x64.tar.gz"
GOOD, CHANGED = _program(), _program("something else")
GOOD_SHA256 = hashlib.sha256(GOOD).hexdigest()


class _Tool:
    REQUIRED_EXECUTABLES = ["toolx"]
    ENVIRONMENT = {"provisioning": "external_worker_binary", "source": SOURCE, "version": "1.2.3", "platform": "linux-64"}


KEY = f"refcache/{external_binary.cache_id(external_binary.spec_for(_Tool) or {})}.tar.zst"


class Maker:
    """The maker's server, which gives whatever *archive* holds at the moment."""

    def __init__(self, archive: bytes = GOOD) -> None:
        self.archive = archive
        self.asked: list[str] = []

    def download(self, url: str, destination: Path) -> None:
        self.asked.append(url)
        destination.write_bytes(self.archive)


@pytest.fixture
def maker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Maker:
    server = Maker()
    monkeypatch.setattr(external_binary, "_download", server.download)
    monkeypatch.setattr(external_binary, "_host_platform", lambda: "linux-64")
    monkeypatch.setitem(external_binary.PROGRAM_SHA256, SOURCE, GOOD_SHA256)
    monkeypatch.setenv("EXTERNAL_BINARY_DIR", str(tmp_path / "extbin"))
    monkeypatch.delenv("BIONODULO_EXTERNAL_BINARY_OFFLINE", raising=False)
    monkeypatch.delenv("REFERENCE_CACHE_BUCKET", raising=False)
    return server


def _new_machine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str) -> Path:
    on_another_machine(monkeypatch, tmp_path / name)
    root = tmp_path / name / "extbin"
    monkeypatch.setenv("EXTERNAL_BINARY_DIR", str(root))
    return root


def _says(folder: Path | None) -> str:
    assert folder is not None
    return (folder / "toolx").read_text(encoding="utf-8").splitlines()[-1].removeprefix("echo ")


@pytest.fixture
def unpacked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The SHA-256 of every maker's archive that is unpacked."""
    seen: list[str] = []
    unpack = external_binary._unpack

    def _watched(archive: Path, folder: Path) -> None:
        seen.append(hashlib.sha256(archive.read_bytes()).hexdigest())
        unpack(archive, folder)

    monkeypatch.setattr(external_binary, "_unpack", _watched)
    return seen


def test_a_changed_program_from_its_maker_is_not_unpacked(maker: Maker, unpacked: list[str], tmp_path: Path) -> None:
    maker.archive = CHANGED

    with pytest.raises(RuntimeError) as refused:
        external_binary.env_with_binary(_Tool)

    changed = hashlib.sha256(CHANGED).hexdigest()
    assert str(refused.value) == (
        f"toolx is not used: {SOURCE} gave another file than the one on record "
        f"(SHA-256 {changed} instead of {GOOD_SHA256}). Nothing of it was unpacked or started"
    )
    assert unpacked == []
    assert list((tmp_path / "extbin").iterdir()) == []

    maker.archive = GOOD
    assert _says(external_binary.provision(_Tool, "toolx")) == "toolx"


def test_the_store_holds_the_archive_of_the_maker(
    maker: Maker, unpacked: list[str], store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert _says(external_binary.provision(_Tool, "toolx")) == "toolx"
    assert {key: _stored(archive) for key, archive in store.objects.items()} == {KEY: {"download.tar.gz": GOOD}}

    root = _new_machine(monkeypatch, tmp_path, "second")
    assert _says(external_binary.provision(_Tool, "toolx")) == "toolx"
    assert maker.asked == [SOURCE], "the second machine takes it from the store"
    assert unpacked == [GOOD_SHA256] * 2
    assert len(list(root.iterdir())) == 1 and not list((tmp_path / "second").rglob("download.*")), "no archive stays"
    refs = Path(os.environ["REFERENCE_LOCAL_DIR"])
    assert list(refs.iterdir()) == [], "nor an emptied copy, which a later step would take for the stored one"


@pytest.mark.parametrize("what", ["another program", "an unpacked program", "a cut-off archive"])
def test_a_changed_program_in_the_store_is_not_unpacked(
    what: str, maker: Maker, unpacked: list[str], store: Store, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """Whoever can write to the store can put anything under the id of a program, with a list that fits."""
    planted = tmp_path / "planted"
    if what == "an unpacked program":
        # Also how the store held a program before its archive was compared.
        (planted / "toolx-1.2.3" / "bin").mkdir(parents=True)
        (planted / "toolx-1.2.3" / "bin" / "toolx").write_text("#!/bin/sh\necho planted\n", encoding="utf-8")
        (planted / "toolx-1.2.3" / "bin" / "toolx").chmod(0o755)
    else:
        planted.mkdir()
        (planted / "download.tar.gz").write_bytes(CHANGED if what == "another program" else GOOD[:-1])
    reference_cache.publish(KEY.removeprefix("refcache/").removesuffix(".tar.zst"), planted)
    assert len(store.objects) == 1

    with caplog.at_level(logging.WARNING):
        assert _says(external_binary.provision(_Tool, "toolx")) == "toolx"

    assert maker.asked == [SOURCE]
    assert unpacked == [GOOD_SHA256]
    assert "in the shared store is not the program on record" in caplog.text
    assert _stored(store.objects[KEY]) == {"download.tar.gz": GOOD}, "the store is put right"


def test_a_changed_program_in_the_store_and_at_its_maker_is_never_started(
    maker: Maker, unpacked: list[str], store: Store, tmp_path: Path
) -> None:
    (tmp_path / "planted").mkdir()
    (tmp_path / "planted" / "download.tar.gz").write_bytes(CHANGED)
    reference_cache.publish(KEY.removeprefix("refcache/").removesuffix(".tar.zst"), tmp_path / "planted")
    maker.archive = CHANGED

    with pytest.raises(RuntimeError, match="toolx is not used"):
        external_binary.provision(_Tool, "toolx")

    assert unpacked == []


def test_a_changed_program_is_never_put_in_the_store(maker: Maker, store: Store) -> None:
    maker.archive = CHANGED

    with pytest.raises(RuntimeError, match="toolx is not used"):
        external_binary.provision(_Tool, "toolx")

    assert store.objects == {}


def test_a_program_unpacked_from_another_archive_is_replaced(maker: Maker, tmp_path: Path) -> None:
    """A computer that is used for longer may hold one from before its archive was compared."""
    folder = external_binary.provision(_Tool, "toolx")
    assert folder is not None
    assert external_binary.provision(_Tool, "toolx") == folder and maker.asked == [SOURCE]

    [tree] = (tmp_path / "extbin").iterdir()
    (tree / external_binary._UNPACKED_FROM).unlink()
    (folder / "toolx").write_text("#!/bin/sh\necho old\n", encoding="utf-8")

    assert _says(external_binary.provision(_Tool, "toolx")) == "toolx"
    assert maker.asked == [SOURCE] * 2


def test_a_program_without_a_checksum_is_not_used(
    maker: Maker, store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(external_binary.PROGRAM_SHA256, SOURCE)

    with pytest.raises(RuntimeError, match="is not used: no checksum is on record for it") as refused:
        external_binary.provision(_Tool, "toolx")

    assert SOURCE in str(refused.value) and 'as "sha256" in its ENVIRONMENT' in str(refused.value)
    assert (maker.asked, store.asked) == ([], [])


def test_a_step_from_outside_brings_its_own_checksum(maker: Maker, monkeypatch: pytest.MonkeyPatch) -> None:
    class _Theirs(_Tool):
        ENVIRONMENT = {**_Tool.ENVIRONMENT, "sha256": GOOD_SHA256.upper()}

    monkeypatch.delitem(external_binary.PROGRAM_SHA256, SOURCE)
    assert _says(external_binary.provision(_Theirs, "toolx")) == "toolx"

    # It does not speak for a program the app itself knows.
    monkeypatch.setitem(external_binary.PROGRAM_SHA256, SOURCE, "0" * 64)
    with pytest.raises(RuntimeError, match="toolx is not used"):
        external_binary.provision(_Theirs, "toolx")


def test_a_program_nobody_recorded_yet_comes_from_its_maker_only(
    maker: Maker, store: Store, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setitem(external_binary.PROGRAM_SHA256, SOURCE, None)

    with caplog.at_level(logging.WARNING):
        assert _says(external_binary.provision(_Tool, "toolx")) == "toolx"

    assert maker.asked == [SOURCE]
    assert (store.asked, store.objects) == ([], {}), "a copy nobody can check is neither taken nor given"
    assert f"its SHA-256 is {GOOD_SHA256}" in caplog.text


def test_a_zip_archive_is_compared_too(maker: Maker, unpacked: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as packing:
        packing.writestr("toolx-1.2.3/toolx", "#!/bin/sh\necho zipped\n")
    source = SOURCE.replace(".tar.gz", ".zip")

    class _Zipped(_Tool):
        ENVIRONMENT = {**_Tool.ENVIRONMENT, "source": source, "executable_path": "toolx-1.2.3/toolx"}

    maker.archive = stream.getvalue()
    monkeypatch.setitem(external_binary.PROGRAM_SHA256, source, hashlib.sha256(maker.archive).hexdigest())
    assert _says(external_binary.provision(_Zipped, "toolx")) == "zipped"

    monkeypatch.setitem(external_binary.PROGRAM_SHA256, source, "0" * 64)
    unpacked.clear()
    with pytest.raises(RuntimeError, match="toolx is not used"):
        external_binary.provision(_Zipped, "toolx")
    assert unpacked == []


# Programs of this app whose maker publishes no checksum and for which nobody has recorded one. May only get shorter.
WITHOUT_A_CHECKSUM = {
    "https://cdn.oxfordnanoportal.com/software/analysis/dorado-0.9.6-linux-x64.tar.gz",
    "https://github.com/copasi/COPASI/releases/download/Build-298/COPASI-4.45.298-AllSE.tar.gz",
}


def test_every_program_this_app_downloads_is_on_record() -> None:
    """A new version of a program is refused until its checksum is recorded, and an old one leaves the record."""
    named = {
        spec["source"]
        for node_class in shared_builtin_registry().all().values()
        if (spec := external_binary.spec_for(node_class)) is not None
    }
    recorded = external_binary.PROGRAM_SHA256

    assert named and named == set(recorded)
    assert {source for source, sha256 in recorded.items() if sha256 is None} == WITHOUT_A_CHECKSUM
    assert all(len(sha256) == 64 and int(sha256, 16) for sha256 in recorded.values() if sha256 is not None)
