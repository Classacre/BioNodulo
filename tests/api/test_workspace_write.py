"""PUT /api/workspace/file: what may be saved from the file window, and that nothing else is ever changed."""

from __future__ import annotations

import json
import os
import stat
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from bionodulo.api.services import workspace_write
from bionodulo.api.services.workspace_write import write_edited_file
from bionodulo.core.config import Settings
from bionodulo.core.editable_files import EDITABLE_ENDINGS, MAX_EDITED_BYTES
from bionodulo.execution import cache
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.executor_doubles import StubRegistry

TABLE = b"sample,reads\na,1\nb,2\n"
Save = Callable[..., httpx.Response]


@pytest.fixture()
def workspace(tmp_path: Path) -> Path:
    root = tmp_path / "ws"
    for folder in ("data", "runs/r1/plot", "cache/x", "custom_nodes/mine", "pause_requests", "workflow_triggers", ".git"):
        (root / folder).mkdir(parents=True)
    (tmp_path / "outside").mkdir()
    for name in (
        "data/a.csv", "runs/r1/plot/a.csv", "cache/x/a.csv", "custom_nodes/mine/a.csv", "custom_nodes/step.py",
        "pause_requests/a.json", "workflow_triggers/a.json", ".git/a.txt", "data/.hidden.txt", "data/my_credentials.json",
        "data/reads.bam", "data/no_ending", "permissions.json", "bionodulo.yaml", "../outside/a.csv",
    ):
        (root / name).write_bytes(TABLE if name.endswith("csv") else b"{}\n")
    return root


@pytest.fixture()
def client(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    # The config file of the fixture stays unread: it is there to be refused.
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    monkeypatch.setenv("BIONODULO_JWT_SECRET", "test-secret-for-workspace-write-32-bytes")
    with TestClient(create_app()) as http:
        yield http


@pytest.fixture()
def save(client: TestClient) -> Save:
    def put(path: str, data: bytes, opened: bytes | None = None) -> httpx.Response:
        files: dict[str, Any] = {"file": ("file", data)}
        if opened is not None:
            files["opened"] = ("opened", opened)
        return client.put("/api/workspace/file", data={"path": path}, files=files)

    return put


def everything_in(folder: Path) -> dict[str, bytes]:
    """Every file below *folder*, without what the app itself writes while it runs."""
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file() and path.suffix not in {".db", ".db-wal", ".db-shm"} and not path.name.endswith(("-wal", "-shm", "-journal"))
    }


def link_folder(link: Path, target: Path) -> None:
    """A link to a folder that an ordinary account can make: on Windows a junction."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_a_file_is_replaced_and_nothing_is_left_beside_it(save: Save, workspace: Path) -> None:
    before = everything_in(workspace)

    response = save("data/a.csv", TABLE.replace(b"b,2", b"b,3"), TABLE)

    assert response.status_code == 200, response.text
    assert response.json() == {"path": "data/a.csv", "size": len(TABLE)}
    assert everything_in(workspace) == {**before, "data/a.csv": b"sample,reads\na,1\nb,3\n"}


@pytest.mark.parametrize("text", [
    b"\xef\xbb\xbfa,b\r\n1,2",
    "a,b\r\n\u00e9,2\r\n".encode("utf-16"),
    b"a;b\r\n\xe9;2\r\n",
    b"",
])
def test_the_bytes_are_written_as_they_came(save: Save, workspace: Path, text: bytes) -> None:
    assert save("data/a.csv", text, TABLE).status_code == 200
    assert (workspace / "data" / "a.csv").read_bytes() == text


@pytest.mark.parametrize(("path", "status"), [
    ("../outside/a.csv", 400),
    ("data/../../outside/a.csv", 400),
    ("data/a\x00.csv", 400),
    ("data/a\n.csv", 400),
    ("data", 400),
    (".", 400),
    ("runs/r1/plot/a.csv", 403),
    ("data/../runs/r1/plot/a.csv", 403),
    ("cache/x/a.csv", 403),
    ("custom_nodes/mine/a.csv", 403),
    ("custom_nodes/step.py", 403),
    ("pause_requests/a.json", 403),
    ("workflow_triggers/a.json", 403),
    (".git/a.txt", 403),
    ("data/.hidden.txt", 403),
    ("data/my_credentials.json", 403),
    ("permissions.json", 403),
    ("bionodulo.yaml", 403),
    ("bionodulo.settings.json", 403),
    ("data/reads.bam", 415),
    ("data/no_ending", 415),
])
@pytest.mark.parametrize("opened", [None, TABLE, b"{}\n"], ids=["as a new file", "a table", "a text"])
def test_a_refused_place_is_never_written(
    save: Save, workspace: Path, path: str, status: int, opened: bytes | None,
) -> None:
    before = everything_in(workspace.parent)

    response = save(path, b"changed\n", opened)

    assert response.status_code == status, response.text
    assert everything_in(workspace.parent) == before


@pytest.mark.parametrize("name", ["new.csv", "a.csv"])
def test_a_new_file_in_a_kept_folder_is_refused(save: Save, workspace: Path, name: str) -> None:
    before = everything_in(workspace)
    for folder in ("runs", "runs/r1", "cache", "custom_nodes", "custom_nodes/mine", "pause_requests", "workflow_triggers"):
        assert save(f"{folder}/{name}", TABLE).status_code == 403, folder
    assert everything_in(workspace) == before


@pytest.mark.parametrize(("leads_to", "status"), [
    ("../outside", 400), ("runs/r1/plot", 403), ("custom_nodes/mine", 403), ("cache/x", 403),
])
def test_a_linked_folder_is_judged_by_where_it_leads(save: Save, workspace: Path, leads_to: str, status: int) -> None:
    link_folder(workspace / "data" / "link", (workspace / leads_to).resolve())
    before = everything_in(workspace.parent)

    assert save("data/link/a.csv", b"changed\n", TABLE).status_code == status
    assert save("data/link/new.csv", b"changed\n").status_code == status
    assert everything_in(workspace.parent) == before


@pytest.mark.parametrize(("leads_to", "status"), [("../outside/a.csv", 400), ("runs/r1/plot/a.csv", 403)])
def test_a_linked_file_is_judged_by_where_it_leads(save: Save, workspace: Path, leads_to: str, status: int) -> None:
    link = workspace / "data" / "link.csv"
    try:
        link.symlink_to((workspace / leads_to).resolve())
    except OSError:
        pytest.skip("symlinks are not available to this user")

    assert save("data/link.csv", b"changed\n", TABLE).status_code == status
    assert (workspace / leads_to).read_bytes() == TABLE
    assert link.is_symlink()


def test_a_second_name_of_a_result_changes_without_the_result(save: Save, workspace: Path) -> None:
    os.link(workspace / "runs/r1/plot/a.csv", workspace / "data" / "same.csv")

    assert save("data/same.csv", b"changed\n", TABLE).status_code == 200

    assert (workspace / "data" / "same.csv").read_bytes() == b"changed\n"
    assert (workspace / "runs/r1/plot/a.csv").read_bytes() == TABLE


def test_a_second_name_of_a_file_of_the_app_is_refused(save: Save, workspace: Path) -> None:
    os.link(workspace / "permissions.json", workspace / "data" / "same.json")

    assert save("data/same.json", b"[]\n", b"{}\n").status_code == 403


def test_the_folders_of_the_app_are_known_under_every_spelling(save: Save, workspace: Path) -> None:
    if not (workspace / "Custom_Nodes").exists():
        pytest.skip("this file system tells capital letters apart")
    assert save("Custom_Nodes/new.py", b"x = 1\n").status_code == 403
    assert save("RUNS/r1/plot/a.csv", b"changed\n", TABLE).status_code == 403


@pytest.mark.skipif(os.name != "nt", reason="only Windows keeps hidden parts of a file")
@pytest.mark.parametrize("path", ["data/a.csv:b.txt", "custom_nodes/step.py:b.txt", "custom_nodes/step.py::$DATA", "permissions.json::$DATA"])
def test_a_hidden_part_of_a_file_is_no_file(save: Save, workspace: Path, path: str) -> None:
    before = everything_in(workspace)
    for opened in (None, TABLE):
        assert save(path, b"changed\n", opened).status_code in {400, 403, 415}
    assert everything_in(workspace) == before


def test_a_file_that_changed_since_it_was_opened_is_left_alone(save: Save, workspace: Path) -> None:
    path = workspace / "data" / "a.csv"
    for now in (TABLE + b"c,3\n", TABLE.replace(b"b,2", b"b,9"), b""):
        path.write_bytes(now)
        assert save("data/a.csv", b"mine\n", TABLE).status_code == 409
        assert path.read_bytes() == now
    assert sorted(entry.name for entry in path.parent.iterdir() if entry.name.endswith(".part")) == []


def test_a_file_that_is_gone_is_not_made_again_by_itself(save: Save, workspace: Path) -> None:
    (workspace / "data" / "a.csv").unlink()

    assert save("data/a.csv", b"mine\n", TABLE).status_code == 404
    assert not (workspace / "data" / "a.csv").exists()


def test_of_two_saves_at_once_only_one_counts(client: TestClient, workspace: Path) -> None:
    settings: Any = client.app.state.settings  # type: ignore[attr-defined]
    results: list[object] = []
    start = threading.Barrier(8)

    def write(number: int) -> None:
        start.wait()
        try:
            write_edited_file("data/a.csv", b"%d\n" % number, TABLE, settings)
            results.append(number)
        except workspace_write.HTTPException as exc:
            results.append(exc.status_code * 100)

    threads = [threading.Thread(target=write, args=(number,)) for number in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    won = [result for result in results if result != 40900]
    assert len(results) == 8 and len(won) == 1
    assert (workspace / "data" / "a.csv").read_bytes() == b"%d\n" % won[0]


def test_a_copy_never_takes_the_place_of_a_file(save: Save, workspace: Path) -> None:
    assert not (workspace / "uploads").exists()

    names = [save("uploads/a-edited.csv", b"%d\n" % number).json()["path"] for number in range(3)]

    assert names == ["uploads/a-edited.csv", "uploads/a-edited-2.csv", "uploads/a-edited-3.csv"]
    assert everything_in(workspace / "uploads") == {"a-edited.csv": b"0\n", "a-edited-2.csv": b"1\n", "a-edited-3.csv": b"2\n"}
    assert save("data/a.csv", b"new\n").json()["path"] == "data/a-2.csv"
    assert (workspace / "data" / "a.csv").read_bytes() == TABLE


def test_a_copy_is_made_without_links_too(save: Save, workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_links(*_args: Any, **_kwargs: Any) -> None:
        raise OSError("this file system has no links")

    monkeypatch.setattr(workspace_write.os, "link", no_links)

    assert save("data/a.csv", b"new\n").json()["path"] == "data/a-2.csv"
    assert (workspace / "data" / "a.csv").read_bytes() == TABLE
    assert (workspace / "data" / "a-2.csv").read_bytes() == b"new\n"


def test_no_other_folder_is_made(save: Save, workspace: Path) -> None:
    assert save("somewhere/else/a.csv", TABLE).status_code == 404
    assert not (workspace / "somewhere").exists()


def test_only_texts_up_to_five_megabytes(save: Save, workspace: Path) -> None:
    path = workspace / "data" / "a.csv"
    largest = b"x" * MAX_EDITED_BYTES
    assert save("data/a.csv", largest + b"x", TABLE).status_code == 413
    for binary in (b"a\x00b", b"\xff\xfea\x00\x00\xd8", b"\xe9\x01", b"\x1f\x8b\x08\x00"):
        assert save("data/a.csv", binary, TABLE).status_code == 415, binary
    assert path.read_bytes() == TABLE

    assert save("data/a.csv", largest, TABLE).status_code == 200
    path.write_bytes(largest + b"x")
    assert save("data/a.csv", b"small\n", largest + b"x").status_code == 413
    assert path.stat().st_size == MAX_EDITED_BYTES + 1


def test_a_write_protected_file_is_left_alone(save: Save, workspace: Path) -> None:
    path = workspace / "data" / "a.csv"
    path.chmod(stat.S_IREAD)
    try:
        if os.access(path, os.W_OK):
            pytest.skip("this account may write everything")
        response = save("data/a.csv", b"changed\n", TABLE)
        assert response.status_code == 403 and "write-protected" in response.json()["detail"]
        assert path.read_bytes() == TABLE
    finally:
        path.chmod(stat.S_IREAD | stat.S_IWRITE)


@pytest.mark.parametrize("mode", [0o600, 0o640, 0o755])
def test_the_rights_of_a_file_stay(save: Save, workspace: Path, mode: int) -> None:
    path = workspace / "data" / "a.csv"
    path.chmod(mode)

    assert save("data/a.csv", b"changed\n", TABLE).status_code == 200
    assert stat.S_IMODE(path.stat().st_mode) == mode


def test_a_write_that_fails_leaves_the_file_and_nothing_beside_it(
    save: Save, workspace: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    before = everything_in(workspace)

    def in_use(*_args: Any) -> None:
        raise PermissionError(13, "The process cannot access the file")

    monkeypatch.setattr(workspace_write.os, "replace", in_use)

    response = save("data/a.csv", b"changed\n", TABLE)

    assert response.status_code == 403 and "open in another program" in response.json()["detail"]
    assert everything_in(workspace) == before


def test_a_page_of_another_site_cannot_save(client: TestClient, workspace: Path) -> None:
    response = client.put(
        "/api/workspace/file", data={"path": "data/a.csv"},
        files={"file": ("file", b"changed\n"), "opened": ("opened", TABLE)}, headers={"Origin": "https://evil.example"},
    )
    assert response.status_code == 403
    assert (workspace / "data" / "a.csv").read_bytes() == TABLE


def test_a_listing_says_how_its_files_are_saved(client: TestClient) -> None:
    def saving(path: str) -> str:
        return client.get("/api/workspace/files", params={"path": path}).json()["saving"]

    assert {path: saving(path) for path in ("", "data", "runs", "runs/r1/plot", "cache", "custom_nodes", "pause_requests")} == {
        "": "here", "data": "here", "runs": "copy", "runs/r1/plot": "copy", "cache": "copy",
        "custom_nodes": "no", "pause_requests": "no",
    }


class CountsLetters:
    """Reads its table in the app's own Python, as the table steps do."""

    RETURN_TYPES = ("INT",)
    RETURN_NAMES = ("count",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"table": ("FILE", {})}, "optional": {}, "hidden": {}}

    async def run(self, table: str, **_: Any) -> dict[str, Any]:
        return {"outputs": {"count": Path(table).read_bytes().count(b"x")}}


@pytest.mark.asyncio
@pytest.mark.parametrize("all_files_of_a_step", [cache.WHOLE_FILES_LIMIT, 0], ids=["few files", "beyond the limit"])
async def test_a_step_runs_again_after_its_file_was_edited(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, all_files_of_a_step: int,
) -> None:
    """Also when neither the size nor the time tells of the edit, and it lies between the parts that are sampled."""
    monkeypatch.setattr(cache, "WHOLE_FILES_LIMIT", all_files_of_a_step)
    settings = Settings(project_root=tmp_path / "ws")
    table = settings.project_root / "data" / "large.csv"
    table.parent.mkdir(parents=True)
    before = b"-" * (4 * 1024 * 1024)
    table.write_bytes(before)
    time = table.stat().st_mtime_ns
    place = 1_400_000
    after = before[:place] + b"x" + before[place + 1:]
    executor = WorkflowExecutor(
        workspace_dir=settings.project_root, cache_dir=tmp_path / "cache", registry=StubRegistry({"counts": CountsLetters}),
    )
    workflow = {"nodes": [{"id": "n", "type": "counts", "params": {"table": "data/large.csv"}}], "edges": []}

    async def run(name: str) -> tuple[str, int]:
        done = (await executor.execute(name, workflow, options={"embed_provenance": False}))["node_results"]["n"]
        return done["status"], done["outputs"]["count"]

    try:
        assert [await run("r1"), await run("r2")] == [("completed", 0), ("cached", 0)]
        write_edited_file("data/large.csv", after, before, settings)
        os.utime(table, ns=(time, time))
        assert [await run("r3"), await run("r4")] == [("completed", 1), ("cached", 1)]
    finally:
        executor.cache.close()


def test_the_editor_and_the_route_know_the_same_files() -> None:
    shared = json.loads((Path(__file__).parents[1] / "fixtures" / "editable_files.json").read_text(encoding="utf-8"))
    assert sorted(EDITABLE_ENDINGS) == shared["endings"]
    assert MAX_EDITED_BYTES == shared["maxBytes"]
