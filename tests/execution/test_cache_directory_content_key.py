"""A folder input is keyed by what it holds, not by when its files were written.

A cloud run retried after its machine was reclaimed downloads its inputs and
its checkpoint again, which gives every file a new modification time. The key
of a folder must survive that, or every finished step that takes a folder runs
again, and every step behind it. Which folder parameters are places the node
writes to (keyed by path only) is decided by the parameter name, by the node
class, or by a short table for builtin nodes whose name misleads.
"""

from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import cache as cache_module
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.executor import WorkflowExecutor

MIB = 1024 * 1024


def _key(
    tmp_path: Path, values: dict[str, Any], *, node_type: str = "tool", node_class: Any = None, mode: str = "fast"
) -> str:
    store = CacheStore(tmp_path / "cache")
    try:
        return store.compute_key(
            node_type=node_type,
            params=dict(values),
            inputs=dict(values),
            upstream_keys={},
            hash_mode=mode,
            node_class=node_class,
        )
    finally:
        store.close()


def _fingerprint(path: Path, mode: str = "fast") -> str | None:
    return CacheStore.fingerprint_inputs({"db": str(path)}, mode).get("db")


def _download_again(root: Path, *, later_by: float = 10.0) -> None:
    """Delete and rewrite every file with the same bytes and a later modification time."""
    stamp = time.time() + later_by
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        data = path.read_bytes()
        path.unlink()
        path.write_bytes(data)
        os.utime(path, (stamp, stamp))


@pytest.fixture
def model(tmp_path: Path) -> Path:
    """A basecaller model folder: a few small files and one larger than three sample blocks."""
    root = tmp_path / "model"
    (root / "config").mkdir(parents=True)
    (root / "config" / "model.toml").write_text("[model]\nstride = 6\n", encoding="utf-8")
    (root / "weights_0.tensor").write_bytes(bytes(range(256)) * 64)
    (root / "weights_1.tensor").write_bytes(b"\x01" * (4 * MIB))
    return root


@pytest.mark.parametrize("mode", ["fast", "strong"])
def test_a_folder_downloaded_again_with_the_same_bytes_keeps_its_cache_key(
    model: Path, tmp_path: Path, mode: str
) -> None:
    before = _key(tmp_path, {"model": str(model), "batch": 64}, mode=mode)

    _download_again(model)

    assert _key(tmp_path, {"model": str(model), "batch": 64}, mode=mode) == before


def _restore_files_only(root: Path, target: Path) -> None:
    """Copy *root* the way a checkpoint comes back from object storage: regular files only, written now."""
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        copy = target / path.relative_to(root)
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes(path.read_bytes())


@pytest.mark.parametrize("mode", ["fast", "strong"])
def test_a_folder_restored_without_its_empty_sub_folders_keeps_its_key(
    model: Path, tmp_path: Path, mode: str
) -> None:
    """A STAR index or a tool's output folder often holds an empty _tmp/ or logs/; storage keeps files only."""
    (model / "_tmp").mkdir()
    (model / "logs" / "rotated").mkdir(parents=True)
    before = _key(tmp_path, {"model": str(model)}, mode=mode)
    restored = tmp_path / "attempt2" / "model"

    _restore_files_only(model, restored)

    assert not (restored / "_tmp").exists() and not (restored / "logs").exists()
    assert _key(tmp_path, {"model": str(restored)}, mode=mode) == before


@pytest.mark.parametrize("mode", ["fast", "strong"])
def test_a_sub_folder_counts_only_through_the_files_in_it(model: Path, mode: str) -> None:
    before = _fingerprint(model, mode)

    (model / "empty" / "nested").mkdir(parents=True)
    assert _fingerprint(model, mode) == before
    # A file in a new sub-folder is new content.
    (model / "empty" / "nested" / "extra.tensor").write_bytes(b"\x00")
    with_file = _fingerprint(model, mode)
    assert with_file != before
    # The same file one folder up is another path.
    (model / "empty" / "nested" / "extra.tensor").rename(model / "empty" / "extra.tensor")
    assert _fingerprint(model, mode) not in (before, with_file)


def test_a_link_to_a_folder_is_still_listed(model: Path, tmp_path: Path) -> None:
    target = tmp_path / "elsewhere"
    target.mkdir()
    before = _fingerprint(model)
    try:
        (model / "linked").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not create symbolic links")

    assert _fingerprint(model) != before


def test_a_content_change_inside_a_sampled_block_changes_the_key(model: Path, tmp_path: Path) -> None:
    before = _key(tmp_path, {"model": str(model)})
    target = model / "weights_1.tensor"
    stat = target.stat()

    with open(target, "r+b") as handle:
        # Same size, same modification time: only the bytes of the middle block differ.
        handle.seek(2 * MIB + 10)
        handle.write(b"\x02")
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))

    assert _key(tmp_path, {"model": str(model)}) != before


@pytest.mark.parametrize("change", ["add", "remove", "rename", "grow"])
def test_adding_removing_renaming_or_resizing_a_file_changes_the_key(model: Path, tmp_path: Path, change: str) -> None:
    before = _key(tmp_path, {"model": str(model)})

    if change == "add":
        (model / "weights_2.tensor").write_bytes(b"")
    elif change == "remove":
        (model / "weights_0.tensor").unlink()
    elif change == "rename":
        (model / "config" / "model.toml").rename(model / "config" / "model_v2.toml")
    elif change == "grow":
        with open(model / "weights_1.tensor", "ab") as handle:
            handle.write(b"\x01")

    assert _key(tmp_path, {"model": str(model)}) != before


def test_fast_mode_does_not_see_a_same_size_change_outside_the_sampled_blocks(model: Path) -> None:
    """The documented limit of fast mode; strong mode reads every byte."""
    fast, strong = _fingerprint(model, "fast"), _fingerprint(model, "strong")
    target = model / "weights_1.tensor"

    with open(target, "r+b") as handle:
        # Between the first block (0-1 MiB) and the middle block (2-3 MiB).
        handle.seek(MIB + MIB // 2)
        handle.write(b"\x02")

    assert _fingerprint(model, "fast") == fast
    assert _fingerprint(model, "strong") != strong


def test_files_past_the_file_budget_are_listed_by_name_and_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_module, "DIRECTORY_SAMPLED_FILES", 2)
    root = tmp_path / "reads"
    root.mkdir()
    for name in ("a.fastq", "b.fastq", "c.fastq"):
        (root / name).write_bytes(b"ACGT")
    before = _fingerprint(root)

    # c.fastq is the third file of the walk: same size, other bytes, unseen ...
    (root / "c.fastq").write_bytes(b"TTTT")
    assert _fingerprint(root) == before
    # ... a new size is seen ...
    (root / "c.fastq").write_bytes(b"TTTTT")
    resized = _fingerprint(root)
    assert resized != before
    # ... and so is a same-size change in a sampled file.
    (root / "a.fastq").write_bytes(b"GGGG")
    assert _fingerprint(root) != resized


def test_a_file_past_the_byte_budget_is_listed_by_name_and_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_module, "DIRECTORY_SAMPLED_BYTES", 3 * MIB + 1024)
    root = tmp_path / "index"
    root.mkdir()
    (root / "a_SA").write_bytes(b"\x00" * (4 * MIB))
    (root / "b_SAindex").write_bytes(b"\x00" * (4 * MIB))
    (root / "c_chrName.txt").write_bytes(b"chr1\n")
    before = _fingerprint(root)

    # a_SA uses most of the budget, so b_SAindex is not read ...
    with open(root / "b_SAindex", "r+b") as handle:
        handle.write(b"\x01")
    assert _fingerprint(root) == before
    # ... while the first file is, and a small one is still sampled after it.
    with open(root / "a_SA", "r+b") as handle:
        handle.write(b"\x01")
    sampled = _fingerprint(root)
    assert sampled != before
    (root / "c_chrName.txt").write_bytes(b"chr2\n")
    assert _fingerprint(root) != sampled


def test_a_file_given_alone_keeps_its_key_after_a_fresh_download(model: Path) -> None:
    target = model / "weights_1.tensor"
    as_file = CacheStore.fingerprint_inputs({"weights": str(target)}, "fast")

    _download_again(model)

    assert CacheStore.fingerprint_inputs({"weights": str(target)}, "fast") == as_file


@pytest.mark.parametrize(
    "name", ["working_dir", "intermediate_results_dir", "download_dir", "download_path", "temp_dir", "tmpdir"]
)
def test_a_folder_the_node_writes_into_keeps_its_path_only_key(tmp_path: Path, name: str) -> None:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    before = _key(tmp_path, {name: str(scratch)})

    (scratch / "make_examples.tfrecord").write_bytes(b"written by the run")

    assert _key(tmp_path, {name: str(scratch)}) == before


@pytest.mark.parametrize(
    ("node_type", "name"), [("vep", "cache_dir"), ("vep_annotate", "cache_dir"), ("busco", "download_path")]
)
def test_a_database_the_builtin_node_reads_is_keyed_by_content_despite_its_name(
    tmp_path: Path, node_type: str, name: str
) -> None:
    database = tmp_path / "homo_sapiens" / "113_GRCh38"
    database.mkdir(parents=True)
    (database / "info.txt").write_text("assembly\tGRCh38\n", encoding="utf-8")
    before = _key(tmp_path, {name: str(database)}, node_type=node_type)
    other_node = _key(tmp_path, {name: str(database)}, node_type="generic_tool")

    (database / "info.txt").write_text("assembly\tGRCh38.p14\n", encoding="utf-8")

    assert _key(tmp_path, {name: str(database)}, node_type=node_type) != before
    # The name rule still holds for every other node.
    assert _key(tmp_path, {name: str(database)}, node_type="generic_tool") == other_node


class _GenomePreparation:
    """Writes its converted genome into the folder it is given."""

    WRITTEN_DIRECTORY_INPUTS = frozenset({"genome_folder"})


class _AnnotateWithCache:
    """Reads an annotation database that it calls its output folder."""

    READ_DIRECTORY_INPUTS = ("out_dir",)


class _Both:
    WRITTEN_DIRECTORY_INPUTS = "cache_dir"
    READ_DIRECTORY_INPUTS = {"cache_dir"}


class _WrittenOverridesTheTable:
    WRITTEN_DIRECTORY_INPUTS = {"cache_dir"}


def _changes_key(tmp_path: Path, name: str, *, node_type: str = "tool", node_class: Any = None) -> bool:
    folder = Path(tempfile.mkdtemp(dir=tmp_path))
    (folder / "a.txt").write_text("a", encoding="utf-8")
    before = _key(tmp_path, {name: str(folder)}, node_type=node_type, node_class=node_class)
    (folder / "b.txt").write_text("b", encoding="utf-8")
    return _key(tmp_path, {name: str(folder)}, node_type=node_type, node_class=node_class) != before


def test_a_node_class_overrides_the_name_rule_in_both_directions(tmp_path: Path) -> None:
    assert _changes_key(tmp_path, "genome_folder")
    assert not _changes_key(tmp_path, "genome_folder", node_class=_GenomePreparation)

    assert not _changes_key(tmp_path, "out_dir")
    assert _changes_key(tmp_path, "out_dir", node_class=_AnnotateWithCache)

    # Declared both ways, a folder counts as written; a single name may be a string.
    assert not _changes_key(tmp_path, "cache_dir", node_class=_Both)
    # The class has the last word over the builtin table.
    assert _changes_key(tmp_path, "cache_dir", node_type="vep")
    assert not _changes_key(tmp_path, "cache_dir", node_type="vep", node_class=_WrittenOverridesTheTable)


class _Basecall:
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("reads",)
    runs = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"pod5_dir": ("DIRECTORY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, pod5_dir: str = "", **_: Any) -> dict[str, Any]:
        _Basecall.runs += 1
        names = sorted(path.name for path in Path(pod5_dir).iterdir())
        return {"outputs": {"reads": ",".join(names)}}


class _Sort:
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("sorted",)
    runs = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"reads": ("STRING", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, reads: str = "", **_: Any) -> dict[str, Any]:
        _Sort.runs += 1
        return {"outputs": {"sorted": f"sorted({reads})"}}


class _Scratch:
    """Reads its folder, although the name says it writes there."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("listing",)
    READ_DIRECTORY_INPUTS = frozenset({"work_dir"})
    runs = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"work_dir": ("DIRECTORY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, work_dir: str = "", **_: Any) -> dict[str, Any]:
        _Scratch.runs += 1
        return {"outputs": {"listing": ",".join(sorted(path.name for path in Path(work_dir).iterdir()))}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        return {"basecall": _Basecall, "sort": _Sort, "scratch": _Scratch}.get(node_type)


@pytest.mark.asyncio
async def test_a_retried_run_after_a_fresh_download_executes_nothing_again(tmp_path: Path) -> None:
    pod5 = tmp_path / "inputs" / "pod5"
    pod5.mkdir(parents=True)
    for index in range(3):
        (pod5 / f"reads_{index}.pod5").write_bytes(bytes([index]) * 2048)
    _Basecall.runs = _Sort.runs = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=_Registry())
    workflow = {
        "nodes": [
            {"id": "basecall", "type": "basecall", "params": {"pod5_dir": str(pod5)}},
            {"id": "sort", "type": "sort"},
        ],
        "edges": [
            {"id": "e1", "from": {"node": "basecall", "output": "reads"}, "to": {"node": "sort", "input": "reads"}}
        ],
    }

    first = await executor.execute("cloud-run", workflow)
    _download_again(pod5)
    retried = await executor.execute("cloud-run", workflow)

    assert {node: result["status"] for node, result in first["node_results"].items()} == {
        "basecall": "completed",
        "sort": "completed",
    }
    assert {node: result["status"] for node, result in retried["node_results"].items()} == {
        "basecall": "cached",
        "sort": "cached",
    }
    assert (_Basecall.runs, _Sort.runs) == (1, 1)


@pytest.mark.asyncio
async def test_the_executor_hands_the_node_class_to_the_key(tmp_path: Path) -> None:
    folder = tmp_path / "db"
    folder.mkdir()
    (folder / "a.txt").write_text("a", encoding="utf-8")
    _Scratch.runs = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=_Registry())
    workflow = {"nodes": [{"id": "n", "type": "scratch", "params": {"work_dir": str(folder)}}], "edges": []}

    first = await executor.execute("first", workflow)
    (folder / "b.txt").write_text("b", encoding="utf-8")
    changed = await executor.execute("changed", workflow)

    assert first["node_results"]["n"]["outputs"]["listing"] == "a.txt"
    # Keyed by its path, the old listing would have been replayed.
    assert changed["node_results"]["n"]["status"] == "completed"
    assert changed["node_results"]["n"]["outputs"]["listing"] == "a.txt,b.txt"
    assert _Scratch.runs == 2
