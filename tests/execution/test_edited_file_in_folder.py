"""A file that was edited in the app counts whole in the key of every folder that holds it.

A folder is known by samples of its files, so that a reference of many GB costs
nothing. An edit between the samples would leave its key as it was, and the
step behind it would give the result of the file from before.
"""

from __future__ import annotations

import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from bionodulo.api.services.workspace_write import write_edited_file
from bionodulo.core.config import Settings
from bionodulo.execution import cache as cache_module
from bionodulo.execution.cache import CacheStore, fingerprint_now

# Lines of ten bytes: with 3 MB the place at 40 percent lies between the first and the middle sample.
TABLE = b"".join(b"%09d\n" % number for number in range(300_000))


def _edited(data: bytes, digit: bytes = b"7") -> bytes:
    """*data* with one byte changed at 40 percent."""
    at = len(data) * 4 // 10
    assert data[at : at + 1] != digit
    return data[:at] + digit + data[at + 1 :]


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    (tmp_path / "ws" / "tables").mkdir(parents=True)
    return Settings(project_root=tmp_path / "ws")


@pytest.fixture
def store(settings: Settings) -> Iterator[CacheStore]:
    """The store of the results that the app has open."""
    opened = CacheStore(settings.cache_dir)
    yield opened
    opened.close()


@pytest.fixture
def folder(settings: Settings) -> Path:
    tables = settings.project_root / "tables"
    (tables / "large.csv").write_bytes(TABLE)
    (tables / "small.csv").write_bytes(b"a,b\n1,2\n")
    return tables


def _key(store: CacheStore, folder: Path, mode: str = "fast") -> str:
    values = {"tables": str(folder)}
    return store.compute_key(node_type="multiqc", params=values, inputs={}, upstream_keys={}, hash_mode=mode)


def _named(settings: Settings, place: Path) -> str:
    """*place* as the editor names it, from the workspace on."""
    return place.relative_to(settings.project_root).as_posix()


def _edit(settings: Settings, place: Path, data: bytes) -> None:
    write_edited_file(_named(settings, place), data, place.read_bytes(), settings)


def test_one_byte_changed_in_the_app_changes_the_key_of_the_folder(
    settings: Settings, store: CacheStore, folder: Path
) -> None:
    before = _key(store, folder)
    outside = folder / "large.csv"
    outside.write_bytes(_edited(TABLE))
    assert _key(store, folder) == before, "the byte lies in a sample: this proves nothing"
    outside.write_bytes(TABLE)

    _edit(settings, folder / "large.csv", _edited(TABLE))
    first = _key(store, folder)
    _edit(settings, folder / "large.csv", _edited(TABLE, b"8"))

    assert len({before, first, _key(store, folder)}) == 3
    assert _key(store, folder) == _key(store, folder)


def test_a_file_past_the_first_thousand_counts_too(settings: Settings, store: CacheStore, tmp_path: Path) -> None:
    many = settings.project_root / "many"
    many.mkdir()
    for number in range(1_050):
        (many / f"{number:04}.csv").write_bytes(b"%04d\n" % number)
    before = _key(store, many)

    _edit(settings, many / "1040.csv", b"9999\n")

    assert _key(store, many) != before


def test_a_file_past_the_longest_list_counts_too(
    settings: Settings, store: CacheStore, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cache_module, "DIRECTORY_MANIFEST_MAX_ENTRIES", 1)
    before = _key(store, folder)

    _edit(settings, folder / "small.csv", b"a,b\n1,3\n")

    assert _key(store, folder) != before


def test_every_other_folder_keeps_its_key(settings: Settings, store: CacheStore, folder: Path) -> None:
    """The numbers are those of the version before edits were noted: a stored result must stay usable."""
    untouched = settings.project_root / "untouched"
    shutil.copytree(folder, untouched)
    # The same size as the edited file, and the same samples.
    (untouched / "other.csv").write_bytes(_edited(TABLE, b"5"))
    known = "dir:2548d4091f8f69fd5ac085cd"
    assert CacheStore.fingerprint_inputs({"tables": str(untouched)})["tables"] == known

    _edit(settings, folder / "large.csv", _edited(TABLE))
    _edit(settings, folder / "small.csv", b"a,b\n1,3\n")

    assert CacheStore.fingerprint_inputs({"tables": str(untouched)})["tables"] == known


def test_a_small_file_that_was_changed_back_gives_the_older_result(
    settings: Settings, store: CacheStore, folder: Path
) -> None:
    """The samples of a small file are all of it, so its folder needs nothing else."""
    before = _key(store, folder)
    small = folder / "small.csv"
    was = small.read_bytes()
    _edit(settings, small, b"a,b\n1,3\n")
    assert _key(store, folder) != before

    _edit(settings, small, was)

    assert _key(store, folder) == before


def test_the_note_is_there_after_a_restart(settings: Settings, folder: Path) -> None:
    first = CacheStore(settings.cache_dir)
    before = _key(first, folder)
    first.close()
    _edit(settings, folder / "large.csv", _edited(TABLE))

    again = CacheStore(settings.cache_dir)
    try:
        assert _key(again, folder) != before
    finally:
        again.close()


@pytest.mark.parametrize("change", ["file renamed", "folder renamed", "folder copied"])
def test_the_edit_counts_wherever_the_file_is_later(
    settings: Settings, store: CacheStore, folder: Path, change: str
) -> None:
    """A folder is known by what it holds, not by its place, so the older result would be found for the new place too."""
    later = settings.project_root / "later"
    name = "renamed.csv" if change == "file renamed" else "large.csv"
    shutil.copytree(folder, later)
    (later / "large.csv").rename(later / name)
    before = _key(store, later)
    shutil.rmtree(later)

    _edit(settings, folder / "large.csv", _edited(TABLE))
    if change == "folder copied":
        shutil.copytree(folder, later)
    else:
        folder.rename(later)
        (later / "large.csv").rename(later / name)

    assert _key(store, later) != before


def test_a_change_from_outside_after_the_edit_does_not_hide_it(
    settings: Settings, store: CacheStore, folder: Path
) -> None:
    before = _key(store, folder)
    _edit(settings, folder / "large.csv", _edited(TABLE))
    (folder / "large.csv").write_bytes(_edited(TABLE, b"8"))

    assert _key(store, folder) != before


def test_a_file_that_is_gone_is_no_trouble(settings: Settings, store: CacheStore, folder: Path) -> None:
    _edit(settings, folder / "large.csv", _edited(TABLE))
    (folder / "large.csv").unlink()
    without = _key(store, folder)
    (folder / "large.csv").write_bytes(TABLE)

    assert _key(store, folder) != without


def test_a_copy_saved_in_the_app_counts_whole(settings: Settings, store: CacheStore, folder: Path) -> None:
    """Somebody saves a copy, deletes the file it was made from and gives the copy its name."""
    before = _key(store, folder)
    copy = write_edited_file(_named(settings, folder / "large.csv"), _edited(TABLE), None, settings)
    assert copy.name == "large-2.csv"
    os.replace(copy, folder / "large.csv")

    assert _key(store, folder) != before


def test_emptying_the_store_keeps_the_note_and_does_not_count_it(
    settings: Settings, store: CacheStore, folder: Path
) -> None:
    """Results kept elsewhere, such as the named caches of Memoize, are still there."""
    before = _key(store, folder)
    _edit(settings, folder / "large.csv", _edited(TABLE))
    edited = _key(store, folder)
    store.write_marker(edited, outputs={})

    assert store.clear() == 1
    assert _key(store, folder) == edited != before


def test_a_note_that_cannot_be_read_stops_no_run(
    settings: Settings, store: CacheStore, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _key(store, folder)
    _edit(settings, folder / "large.csv", _edited(TABLE))

    class Broken:
        def __contains__(self, _key: str) -> bool:
            raise cache_module.sqlite3.DatabaseError("file is not a database")

    whole = store._metadata
    monkeypatch.setattr(store, "_metadata", Broken())
    assert _key(store, folder) == before
    monkeypatch.setattr(store, "_metadata", whole)
    assert _key(store, folder) != before


def test_a_file_is_saved_although_the_edit_cannot_be_noted(
    settings: Settings, folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(*_args: object) -> None:
        raise cache_module.Timeout("the store is busy")

    monkeypatch.setattr(CacheStore, "note_edited", busy)
    _edit(settings, folder / "small.csv", b"a,b\n1,3\n")

    assert (folder / "small.csv").read_bytes() == b"a,b\n1,3\n"


def test_a_checkpoint_from_before_the_edit_no_longer_fits(settings: Settings, store: CacheStore, folder: Path) -> None:
    before = CacheStore.fingerprint_inputs({"tables": str(folder)})["tables"]
    assert fingerprint_now(str(folder), before, "fast") == before

    _edit(settings, folder / "large.csv", _edited(TABLE))

    assert fingerprint_now(str(folder), before, "fast") != before
