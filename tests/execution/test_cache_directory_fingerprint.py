"""A directory given as an input is part of the cache key by what it holds.

Keyed by its path alone, a database or FASTQ folder that was updated in
place replayed the result computed from the old content. The key now carries
a manifest of the directory: a change, addition, removal or rename inside it
is a cache miss, and an untouched directory still hits.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import cache as cache_module
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.executor import WorkflowExecutor


def _fingerprint(path: Path, mode: str = "fast") -> str | None:
    return CacheStore.fingerprint_inputs({"db": str(path)}, mode).get("db")


def _key(tmp_path: Path, **values: Any) -> str:
    store = CacheStore(tmp_path / "cache")
    try:
        return store.compute_key(node_type="kraken2", params=dict(values), inputs=dict(values), upstream_keys={})
    finally:
        store.close()


@pytest.fixture
def database(tmp_path: Path) -> Path:
    root = tmp_path / "db"
    (root / "taxonomy").mkdir(parents=True)
    (root / "hash.k2d").write_bytes(b"A" * 64)
    (root / "opts.k2d").write_bytes(b"B" * 16)
    (root / "taxonomy" / "nodes.dmp").write_text("1\t|\t1\n", encoding="utf-8")
    (root / ".hidden_marker").write_text("built", encoding="utf-8")
    return root


def test_a_directory_input_gets_a_fingerprint_that_an_untouched_directory_keeps(database: Path) -> None:
    first = _fingerprint(database)

    assert first is not None and first.startswith("dir:")
    assert _fingerprint(database) == first
    # Reading a file leaves the directory as it was.
    (database / "hash.k2d").read_bytes()
    assert _fingerprint(database) == first


@pytest.mark.parametrize(
    "change",
    ["rewrite", "grow", "add", "add_nested", "remove", "rename", "add_folder_with_a_file", "hidden"],
)
def test_any_change_inside_the_directory_changes_the_fingerprint(database: Path, change: str) -> None:
    before = _fingerprint(database)
    target = database / "hash.k2d"
    stat = target.stat()

    if change == "rewrite":
        # Same size, new content, written later.
        target.write_bytes(b"C" * 64)
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
    elif change == "grow":
        target.write_bytes(b"A" * 65)
        os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    elif change == "add":
        (database / "new.k2d").write_bytes(b"")
    elif change == "add_nested":
        (database / "taxonomy" / "names.dmp").write_text("1\t|\troot\n", encoding="utf-8")
    elif change == "remove":
        (database / "opts.k2d").unlink()
    elif change == "rename":
        (database / "opts.k2d").rename(database / "options.k2d")
    elif change == "add_folder_with_a_file":
        # An empty folder alone is not seen (a restore from storage drops it).
        (database / "library").mkdir()
        (database / "library" / "added.fna").write_text(">s\nACGT\n", encoding="utf-8")
    elif change == "hidden":
        (database / ".hidden_marker").write_text("rebuilt twice", encoding="utf-8")

    assert _fingerprint(database) != before


def test_the_fingerprint_does_not_depend_on_where_the_directory_is(database: Path, tmp_path: Path) -> None:
    moved = tmp_path / "elsewhere" / "kraken_db"
    # copytree keeps the modification times, like a restored cache or a mount.
    shutil.copytree(database, moved)

    assert _fingerprint(moved) == _fingerprint(database)


def test_the_cache_key_follows_the_directory_content(database: Path, tmp_path: Path) -> None:
    unchanged = _key(tmp_path, db=str(database), threads=4)

    assert _key(tmp_path, db=str(database), threads=4) == unchanged
    (database / "extra.k2d").write_bytes(b"new")
    assert _key(tmp_path, db=str(database), threads=4) != unchanged


def test_a_directory_in_a_list_or_a_mapping_is_fingerprinted_too(database: Path) -> None:
    fingerprints = CacheStore.fingerprint_inputs(
        {"dbs": [str(database)], "options": {"reference": str(database)}}, "fast"
    )

    assert fingerprints == {"dbs[0]": _fingerprint(database), "options.reference": _fingerprint(database)}
    normalized = CacheStore.normalize_paths({"dbs": [str(database)]}, "fast")
    assert normalized == {"dbs": [_fingerprint(database)]}


def test_the_directory_is_walked_once_per_key(database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    walks: list[str] = []
    real = cache_module._fingerprint_directory

    def counting(path: str, mode: str) -> str:
        walks.append(path)
        return real(path, mode)

    monkeypatch.setattr(cache_module, "_fingerprint_directory", counting)

    # The executor passes the same value as an input and as a parameter.
    _key(tmp_path, db=str(database), reference=str(database))

    assert walks == [str(database)]


def test_only_a_value_written_as_a_path_counts_as_a_directory(
    database: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    # "db" exists in the working directory, but a bare word is a setting, not a path.
    assert CacheStore.fingerprint_inputs({"mode": "db", "here": ".", "up": "..", "dot": "./"}, "fast") == {}
    assert _fingerprint(Path(database.anchor)) is None
    assert CacheStore.fingerprint_inputs({"db": "./db"}, "fast")["db"].startswith("dir:")
    assert CacheStore.fingerprint_inputs({"db": str(database / "missing")}, "fast") == {}


@pytest.mark.parametrize("name", ["tmp_dir", "out_dir", "output_dir", "cache_dir", "work_dir", "charts_workdir", "log-dir"])
def test_a_directory_the_node_writes_to_is_not_an_input(database: Path, tmp_path: Path, name: str) -> None:
    before = _key(tmp_path, **{name: str(database)})
    assert CacheStore.fingerprint_inputs({name: str(database)}, "fast") == {}

    (database / "scratch.tmp").write_bytes(b"left over")

    # Its content changes with every run; keying on it would never hit again.
    assert _key(tmp_path, **{name: str(database)}) == before


def test_a_directory_given_both_as_scratch_and_as_input_is_fingerprinted_for_the_input(database: Path) -> None:
    for values in (
        {"tmp_dir": str(database), "db": str(database)},
        {"db": str(database), "tmp_dir": str(database)},
    ):
        assert CacheStore.fingerprint_inputs(values, "fast") == {"db": _fingerprint(database)}


def test_a_file_under_a_scratch_name_keeps_its_content_fingerprint(database: Path) -> None:
    target = str(database / "hash.k2d")
    as_input = CacheStore.fingerprint_inputs({"reads": target}, "fast")["reads"]

    assert as_input.startswith("sc:")
    assert CacheStore.fingerprint_inputs({"output": target}, "fast") == {"output": as_input}


def test_a_file_prefix_is_keyed_as_before(tmp_path: Path) -> None:
    """An index given by its base name is not a directory; nothing changes for it here."""
    index = tmp_path / "index"
    index.mkdir()
    (index / "genome.fa").write_text(">chr1\nACGT\n", encoding="utf-8")
    for suffix in ("amb", "ann", "bwt", "pac", "sa"):
        (index / f"genome.fa.{suffix}").write_bytes(suffix.encode())
    (index / "bt2_base.1.bt2").write_bytes(b"bowtie2")

    # bwa: the prefix is the FASTA itself, so that one file is fingerprinted
    # and the index files next to it are not looked at.
    bwa = CacheStore.fingerprint_inputs({"reference": str(index / "genome.fa")}, "fast")
    assert bwa["reference"].startswith("sc:")
    (index / "genome.fa.bwt").write_bytes(b"rebuilt")
    assert CacheStore.fingerprint_inputs({"reference": str(index / "genome.fa")}, "fast") == bwa
    # bowtie2: the base name is no file at all, so the key holds the path.
    assert CacheStore.fingerprint_inputs({"index": str(index / "bt2_base")}, "fast") == {}


def test_neither_mode_trusts_modification_times(database: Path) -> None:
    target = database / "hash.k2d"
    stat = target.stat()
    fast, strong = _fingerprint(database, "fast"), _fingerprint(database, "strong")

    # A new time alone is not a new content.
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns + 9_000_000_000))
    assert _fingerprint(database, "fast") == fast
    assert _fingerprint(database, "strong") == strong
    # Same size and the old modification time: only the content differs.
    target.write_bytes(b"Z" * 64)
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert _fingerprint(database, "fast") != fast
    assert _fingerprint(database, "strong") != strong
    assert CacheStore.fingerprint_inputs({"db": str(database)}, "off") == {}


def test_a_huge_directory_is_listed_up_to_the_cap_and_counted_beyond_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_module, "DIRECTORY_MANIFEST_MAX_ENTRIES", 5)
    monkeypatch.setattr(cache_module, "DIRECTORY_COUNT_CEILING", 12)
    big = tmp_path / "big"
    big.mkdir()
    for index in range(8):
        (big / f"part_{index:02d}.txt").write_text("x", encoding="utf-8")
    listed_and_counted = _fingerprint(big)

    # Beyond the listed entries a changed file goes unnoticed ...
    late = big / "part_07.txt"
    stat = late.stat()
    late.write_text("yy", encoding="utf-8")
    os.utime(late, ns=(stat.st_atime_ns, stat.st_mtime_ns + 3_000_000_000))
    assert _fingerprint(big) == listed_and_counted
    # ... a change among the listed ones does not ...
    early = big / "part_00.txt"
    early.write_text("yy", encoding="utf-8")
    assert _fingerprint(big) != listed_and_counted
    changed = _fingerprint(big)
    # ... and neither does a change in the number of entries, up to the ceiling.
    (big / "part_08.txt").write_text("x", encoding="utf-8")
    assert _fingerprint(big) != changed
    for index in range(9, 12):
        (big / f"part_{index:02d}.txt").write_text("x", encoding="utf-8")
    at_ceiling = _fingerprint(big)
    (big / "part_99.txt").write_text("x", encoding="utf-8")
    assert _fingerprint(big) == at_ceiling


def test_the_walk_order_does_not_depend_on_creation_order(tmp_path: Path) -> None:
    names = ["b.txt", "a.txt", "sub/z.txt", "sub/y.txt", "c.txt"]
    stamps: dict[str, int] = {}
    for root_name, order in (("one", names), ("two", list(reversed(names)))):
        root = tmp_path / root_name
        for position, name in enumerate(order):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(name, encoding="utf-8")
            stamps.setdefault(name, 1_700_000_000_000_000_000 + position)
        for name in names:
            os.utime(root / name, ns=(stamps[name], stamps[name]))

    assert _fingerprint(tmp_path / "one") == _fingerprint(tmp_path / "two")


class CountFiles:
    """Summarises a folder of reads; its result depends on what the folder holds."""

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("summary",)
    runs = 0

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"fastq_dir": ("DIRECTORY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, fastq_dir: str = "", **_: Any) -> dict[str, Any]:
        CountFiles.runs += 1
        files = sorted(path.name for path in Path(fastq_dir).iterdir())
        return {"outputs": {"summary": f"{len(files)} files, first holds {Path(fastq_dir, files[0]).read_text()}"}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        return {"count_files": CountFiles}.get(node_type)


@pytest.mark.asyncio
async def test_a_changed_directory_is_not_replayed_from_the_cache(tmp_path: Path) -> None:
    reads = tmp_path / "reads"
    reads.mkdir()
    (reads / "s1.fastq").write_text("AAAA", encoding="utf-8")
    CountFiles.runs = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=_Registry())
    workflow = {"nodes": [{"id": "n", "type": "count_files", "params": {"fastq_dir": str(reads)}}], "edges": []}

    first = await executor.execute("first", workflow)
    again = await executor.execute("again", workflow)
    (reads / "s1.fastq").write_text("CCCCCCCC", encoding="utf-8")
    (reads / "s2.fastq").write_text("GGGG", encoding="utf-8")
    changed = await executor.execute("changed", workflow)
    settled = await executor.execute("settled", workflow)

    def outcome(result: dict[str, Any]) -> tuple[str, str]:
        node = result["node_results"]["n"]
        return node["status"], node["outputs"]["summary"]

    assert outcome(first) == ("completed", "1 files, first holds AAAA")
    assert outcome(again) == ("cached", "1 files, first holds AAAA")
    # The old summary is not replayed for the new content.
    assert outcome(changed) == ("completed", "2 files, first holds CCCCCCCC")
    assert outcome(settled) == ("cached", "2 files, first holds CCCCCCCC")
    assert CountFiles.runs == 2
