"""A ``file:`` address is checked the way every address parser of Python reads it.

``urlsplit`` drops blanks and control characters in front and tabs and line
breaks anywhere, and cuts a path at ``?`` and ``#``; ``url2pathname`` and
``Path.from_uri`` do neither. Whichever of them a reader uses, an address
that opens one of the app's own files is refused. The working folder is
beside the workspace, so that no row is refused by chance because its odd
text also names a place from there.
"""

from __future__ import annotations

import sqlite3
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine import inputs as engine_inputs
from bionodulo.execution.engine.inputs import (
    _address_paths,
    file_parameter_names,
    refuse_app_files,
    resolve_file_paths,
)

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="a drive and a device path are Windows places")

# urlsplit leaves "//" of a device path, which pathlib of Python 3.11 takes for
# the root of the drive: a folder that holds every store, so it is refused.
reads_two_slashes_as_a_share = pytest.mark.skipif(
    sys.version_info < (3, 12), reason="pathlib of Python 3.11 reads // as the root of the drive",
)


class Probe:
    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"text": ("STRING", {}), "folder": ("DIRECTORY", {}), "file": ("FILE", {})}}


class DeclaredAsLists:
    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"file": ["FILE", {}], "mode": [["fast", "slow"], {}], "text": ["STRING", {}], "none": []}}


class DeclaredAsTuples:
    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"file": ("FILE", {})}}


# Every row takes the workspace with forward slashes and without its first slash.
STRIPPED_BY_URLSPLIT = {
    "a blank in front": " file:///{ws}",
    "a control character in front": "\x01file:///{ws}",
    "a control character and a blank in front": "\x01 \x1ffile:///{ws}",
    "a line break in front": "\nfile:///{ws}",
    "a line break inside the scheme": "fi\nle:///{ws}",
    "a tab before the colon": "file\t:///{ws}",
    "a tab in an upper-case scheme": "FI\tLE:///{ws}",
}
LOCALHOST = {
    "localhost": "file://localhost/{ws}",
    "LOCALHOST": "file://LOCALHOST/{ws}",
    "localhost, a blank in front": " file://localhost/{ws}",
}
DEVICE = {
    "a device path": "file:////?/{ws}",
    "a device path, upper-case scheme": "FILE:////?/{ws}",
    "a device path, a blank in front": " file:////?/{ws}",
}


def _rows(table: dict[str, str], *marks: pytest.MarkDecorator) -> list[Any]:
    return [pytest.param(spelled, id=name, marks=marks) for name, spelled in table.items()]


EVERYWHERE = _rows(STRIPPED_BY_URLSPLIT) + _rows(LOCALHOST)
ROWS = EVERYWHERE + _rows(DEVICE, windows_only)


@pytest.fixture(params=["ws", "w#s"])
def ws(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace with a store; in one with ``#`` in its name urlsplit loses the rest of the path."""
    root = tmp_path / request.param
    (root / "data").mkdir(parents=True)
    (root / "data" / "ok.txt").write_text("mine\n", encoding="utf-8")
    connection = sqlite3.connect(root / "collab.db")
    connection.execute("create table t(x)")
    connection.commit()
    connection.close()
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.chdir(other)
    return root


def _address(spelled: str, ws: Path, tail: str = "") -> str:
    return spelled.format(ws=ws.as_posix().lstrip("/")) + tail


def _ask(ws: Path, name: str, value: str) -> None:
    refuse_app_files(ws, Probe, {name: value}, None, ws / "runs" / "r" / "probe", node_type="probe")


@pytest.mark.parametrize("name", ["text", "folder", "file"])
@pytest.mark.parametrize("spelled", ROWS)
def test_an_address_of_a_store_is_refused(ws: Path, spelled: str, name: str) -> None:
    with pytest.raises(ValueError, match="points at collab.db"):
        _ask(ws, name, _address(spelled, ws, "/collab.db"))


@windows_only
@pytest.mark.parametrize("name", ["text", "folder", "file"])
def test_an_address_with_a_bar_for_the_drives_colon_is_refused(ws: Path, name: str) -> None:
    with pytest.raises(ValueError, match="points at collab.db"):
        _ask(ws, name, _address("file:////?/{ws}", ws, "/collab.db").replace(ws.drive, f"{ws.drive[0]}|"))


@pytest.mark.parametrize("name", ["folder", "file"])
@pytest.mark.parametrize("spelled", ROWS)
def test_an_address_of_the_folder_that_holds_a_store_is_refused(ws: Path, spelled: str, name: str) -> None:
    with pytest.raises(ValueError, match="points at collab.db"):
        _ask(ws, name, _address(spelled, ws))


@pytest.mark.parametrize("name", ["text", "folder", "file"])
@pytest.mark.parametrize("tail", ["/data", "/data/ok.txt"])
@pytest.mark.parametrize("spelled", EVERYWHERE + _rows(DEVICE, windows_only, reads_two_slashes_as_a_share))
def test_an_address_of_a_persons_own_file_or_folder_runs(ws: Path, spelled: str, tail: str, name: str) -> None:
    _ask(ws, name, _address(spelled, ws, tail))


@pytest.mark.parametrize("name", ["text", "folder", "file"])
@pytest.mark.parametrize("value", ["file: notes about x", "profile: collab.db", "file:", " file: "])
def test_a_text_that_only_looks_like_an_address_runs(ws: Path, value: str, name: str) -> None:
    _ask(ws, name, value)


@windows_only
def test_a_device_path_is_read_without_the_uri_parser_of_pathlib(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Path, "from_uri", None, raising=False)

    assert "C:\\ws\\collab.db" in _address_paths("file:////?/C:/ws/collab.db")


def test_localhost_is_dropped_where_no_parser_drops_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Linux with Python 3.11 or 3.12: url2pathname only unquotes and pathlib reads no address."""
    monkeypatch.setattr(urllib.request, "url2pathname", urllib.parse.unquote)
    monkeypatch.setattr(Path, "from_uri", None, raising=False)

    assert "/x#y/z" in _address_paths("file://localhost/x#y/z")
    assert "/x#y/z" in _address_paths("file://LocalHost/x%23y/z")


@pytest.mark.parametrize("error", [OSError, ValueError])
def test_a_parser_that_gives_up_leaves_the_other_readings(
    monkeypatch: pytest.MonkeyPatch, error: type[Exception],
) -> None:
    def gives_up(*_args: Any) -> str:
        raise error("not a path")

    monkeypatch.setattr(engine_inputs.urllib.request, "url2pathname", gives_up)
    monkeypatch.setattr(Path, "from_uri", gives_up, raising=False)

    assert _address_paths("file:///x%20y/z") == ["///x%20y/z", "///x y/z", "/x y/z"]


def test_the_readings_beside_urlsplit_survive_an_address_it_rejects() -> None:
    assert urllib.request.url2pathname("//[x/y%20z") in _address_paths("file://[x/y%20z")


def test_a_file_input_declared_as_a_list_is_a_file_input(ws: Path) -> None:
    assert file_parameter_names(DeclaredAsLists) == {"file"}

    given = {"file": "data/ok.txt"}
    resolved = resolve_file_paths(ws, DeclaredAsLists, given)
    assert resolved == {"file": str((ws / "data" / "ok.txt").resolve())}
    assert resolved == resolve_file_paths(ws, DeclaredAsTuples, given)
