"""A run writes its workflow into its pictures and beside its other files after the steps read them.

That must not change the cache key of those steps, or every step that read a
picture runs again on the next run. The cache reads a picture past the
workflow in it and a folder without the files beside its results. Every other
file and folder keeps the fingerprint it always had: the digests below were
captured before the cache knew of any of this.
"""

from __future__ import annotations

import os
import random
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import cache as cache_module
from bionodulo.execution.cache import CacheStore
from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs, extract_workflow

MIB = 1024 * 1024
MODES = ("fast", "strong")
WORKFLOW = {"nodes": [{"id": "n", "type": "plot", "params": {"note": "y" * 3000}}], "edges": []}


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def _png(size: int, *texts: bytes, seed: int = 0) -> bytes:
    """A picture of *size* bytes in all, of which no two blocks are alike."""
    head = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", bytes(13)) + b"".join(_chunk(b"tEXt", text) for text in texts)
    end = _chunk(b"IEND", b"")
    return head + _chunk(b"IDAT", random.Random(seed).randbytes(size - len(head) - len(end) - 12)) + end


def _fingerprint(path: Path, mode: str = "fast") -> str | None:
    return CacheStore.fingerprint_inputs({"input": str(path)}, mode).get("input")


def _run_ends(folder: Path, *results: Path) -> None:
    """What the end of a run does to its results."""
    before = {path: path.read_bytes() for path in results}
    assert embed_workflow_in_outputs(WORKFLOW, [str(path) for path in results], run_dir=folder) == [
        str(path) for path in results
    ]
    for path, data in before.items():
        assert extract_workflow(path) is not None
        assert (path.read_bytes() != data) == (path.suffix.lower() == ".png")


# --- What had a fingerprint before keeps it ---------------------------------

FILES: dict[str, bytes] = {
    "small.png": _png(5_000),
    "block.png": _png(MIB),
    "large.png": _png(3 * MIB + 12_345),
    "other_text.png": _png(5_000, b"Software\0a drawing program", b"BioNodulo notes\0by hand"),
    "head_only.png": b"\x89PNG\r\n\x1a\n",
    "table.tsv": b"gene\tcount\nTP53\t12\n",
    "empty.txt": b"",
    "reads.fastq": random.Random(7).randbytes(3 * MIB + 77),
}

EXPECTED_FILES: dict[tuple[str, str], str] = {
    ("small.png", "fast"): "sc:c34c97022e72aa3c55ab9265",
    ("small.png", "strong"): "sha256:135cd5acb7c91f4b65b68cb14df4c7e9dbac179cb4a14164bcb228f9fa47b8dc",
    ("block.png", "fast"): "sc:4ba94b6571568e5fdb393439",
    ("block.png", "strong"): "sha256:89cc7aa95b052b7b5e249b5a1e6cb4c5d53511ae2da265506d98cf4d0032e6c8",
    ("large.png", "fast"): "sha256:1c1086dca0ebff10975b17e2630d2eb506136691df62f6f410584336e137319c",
    ("large.png", "strong"): "sha256:1c1086dca0ebff10975b17e2630d2eb506136691df62f6f410584336e137319c",
    ("other_text.png", "fast"): "sc:901adc7b9e5fe6e02f88acb9",
    ("other_text.png", "strong"): "sha256:0a945c19d54541f5a8dd23a828eb4c40aee5baf45fa8c0bb705571995757b547",
    ("head_only.png", "fast"): "sc:f6b07408b9ea4d8d392cdd53",
    ("head_only.png", "strong"): "sha256:4c4b6a3be1314ab86138bef4314dde022e600960d8689a2c8f8631802d20dab6",
    ("table.tsv", "fast"): "sc:9b5a6eb464097cd2110bc65d",
    ("table.tsv", "strong"): "sha256:ded2b498098afea523653717c4c736051a3bad6a31ba685dcd8348c0431aa9f3",
    ("empty.txt", "fast"): "sc:5feceb66ffc86f38d952786c",
    ("empty.txt", "strong"): "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
    ("reads.fastq", "fast"): "sha256:71e03eb3c25dfd27bf24187bbae9bb838140ee51c269067c752e62afdbc74532",
    ("reads.fastq", "strong"): "sha256:71e03eb3c25dfd27bf24187bbae9bb838140ee51c269067c752e62afdbc74532",
}

# The two files that are read whole in the fast mode, when they are larger than its limit.
EXPECTED_SAMPLES = {"large.png": "sc:98ec051b0d7bf7d14e26bb38", "reads.fastq": "sc:54fe1d8565ef024b2742ca41"}

EXPECTED_FOLDERS: dict[tuple[str, str], str] = {
    ("all", "fast"): "dir:30f5dd62bddf25daed3d7c51",
    ("few bytes", "fast"): "dir:49e70255e9b0fb2256ec3221",
    ("few files", "fast"): "dir:a7a2cf0e3c4e1da50230c432",
    ("all", "strong"): "dir:88ab108edc44c416ee0cbe5f",
}


@pytest.fixture
def results(tmp_path: Path) -> Path:
    """A folder with every one of FILES, one of them in a folder below, and a file whose name only looks like one beside a result."""
    folder = tmp_path / "results"
    (folder / "deep").mkdir(parents=True)
    for name, data in FILES.items():
        (folder / name).write_bytes(data)
    (folder / "deep" / "Plot.PNG").write_bytes(FILES["small.png"])
    (folder / "deep" / "gone.csv.bionodulo.json").write_bytes(b"{}")
    return folder


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("name", FILES)
def test_a_file_without_a_workflow_keeps_its_fingerprint(name: str, mode: str, tmp_path: Path) -> None:
    (tmp_path / name).write_bytes(FILES[name])

    assert _fingerprint(tmp_path / name, mode) == EXPECTED_FILES[name, mode]


@pytest.mark.parametrize("name", EXPECTED_SAMPLES)
def test_a_large_file_without_a_workflow_keeps_its_samples(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("bionodulo.execution.cache.WHOLE_FILE_LIMIT", 3 * MIB)
    (tmp_path / name).write_bytes(FILES[name])

    assert _fingerprint(tmp_path / name, "fast") == EXPECTED_SAMPLES[name]


@pytest.mark.parametrize(
    ("budget", "mode"), [("all", "fast"), ("few bytes", "fast"), ("few files", "fast"), ("all", "strong")]
)
def test_a_folder_without_a_workflow_keeps_its_fingerprint(
    budget: str, mode: str, results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_budget(monkeypatch, budget)

    assert _fingerprint(results, mode) == EXPECTED_FOLDERS[budget, mode]


def _set_budget(monkeypatch: pytest.MonkeyPatch, budget: str) -> None:
    if budget == "few bytes":
        monkeypatch.setattr(cache_module, "DIRECTORY_SAMPLED_BYTES", MIB + 6_000)
    elif budget == "few files":
        monkeypatch.setattr(cache_module, "DIRECTORY_SAMPLED_FILES", 2)


# --- What the end of a run writes is not read -------------------------------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize(
    "size", [100, 5_000, MIB - 1, MIB, MIB + 1, 2 * MIB, 3 * MIB - 1_000, 3 * MIB, 3 * MIB + 5, 7 * MIB]
)
def test_a_picture_keeps_its_fingerprint_when_the_workflow_is_written_into_it(
    size: int, mode: str, tmp_path: Path
) -> None:
    picture = tmp_path / "plot.png"
    picture.write_bytes(_png(size))
    before = _fingerprint(picture, mode)

    for _ in range(2):
        _run_ends(tmp_path, picture)
        assert _fingerprint(picture, mode) == before


@pytest.mark.parametrize("mode", MODES)
def test_a_changed_picture_still_changes_its_fingerprint(mode: str, tmp_path: Path) -> None:
    picture = tmp_path / "plot.png"
    prints = set()
    for data in (
        _png(5_000), _png(5_000, seed=1), _png(5_001), _png(5_000, b"Software\0x"), _png(2 * MIB), _png(2 * MIB, seed=1),
    ):
        picture.write_bytes(data)
        plain = _fingerprint(picture, mode)
        _run_ends(tmp_path, picture)
        assert _fingerprint(picture, mode) == plain
        prints.add(plain)

    assert len(prints) == 6


@pytest.mark.parametrize(
    ("budget", "mode"), [("all", "fast"), ("few bytes", "fast"), ("few files", "fast"), ("all", "strong")]
)
def test_a_folder_keeps_its_fingerprint_when_a_run_writes_into_it(
    budget: str, mode: str, results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set_budget(monkeypatch, budget)
    before = _fingerprint(results, mode)

    _run_ends(
        results, results / "small.png", results / "block.png", results / "large.png", results / "table.tsv",
        results / "deep" / "Plot.PNG",
    )
    assert (results / "table.tsv.bionodulo.json").is_file()

    assert _fingerprint(results, mode) == before


def test_a_file_beside_a_result_does_not_count_against_the_listed_files(
    results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_module, "DIRECTORY_MANIFEST_MAX_ENTRIES", 4)
    monkeypatch.setattr(cache_module, "DIRECTORY_COUNT_CEILING", 9)
    before = _fingerprint(results)

    _run_ends(results, results / "empty.txt", results / "table.tsv")

    assert _fingerprint(results) == before


def test_a_picture_past_the_budget_is_known_by_its_size_without_the_workflow(
    results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_module, "DIRECTORY_SAMPLED_FILES", 0)
    before = _fingerprint(results)
    _run_ends(results, results / "small.png")
    assert _fingerprint(results) == before

    (results / "small.png").write_bytes(_png(5_001))
    assert _fingerprint(results) != before


@pytest.mark.parametrize("mode", MODES)
def test_a_cut_or_damaged_picture_is_read_as_it_is(mode: str, tmp_path: Path) -> None:
    picture = tmp_path / "plot.png"
    picture.write_bytes(_png(5_000))
    plain = _fingerprint(picture, mode)
    _run_ends(tmp_path, picture)
    whole = picture.read_bytes()
    start = whole.index(b"tEXtBioNodulo") - 4
    length = struct.unpack(">I", whole[start : start + 4])[0]
    too_long = whole[:start] + struct.pack(">I", 0xFFFFFFFF) + whole[start + 4 :]

    # Cut in the signature, the IHDR, the head of the chunk, its text and its checksum; a length past the end.
    damaged = [whole[:size] for size in (4, 8, 12, 20, start, start + 6, start + 17, start + 100, start + length + 10)]
    prints = []
    for data in (*damaged, too_long):
        picture.write_bytes(data)
        prints.append(_fingerprint(picture, mode))
    # Whole up to the end of the chunk: that is a picture without its image data.
    picture.write_bytes(whole[: start + length + 12])
    prints.append(_fingerprint(picture, mode))

    assert None not in prints
    assert len({plain, *prints}) >= len(prints)


def test_a_picture_is_opened_once(results: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _run_ends(results, results / "large.png")
    opened: list[str] = []

    def counting_open(path: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append(os.path.basename(path))
        return open(path, *args, **kwargs)

    monkeypatch.setattr(cache_module, "open", counting_open, raising=False)

    for mode in MODES:
        opened.clear()
        _fingerprint(results / "large.png", mode)
        assert opened == ["large.png"]
        opened.clear()
        _fingerprint(results, mode)
        assert sorted(opened) == sorted([*FILES, "Plot.PNG", "gone.csv.bionodulo.json"])
