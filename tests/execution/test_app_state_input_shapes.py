"""The app-file check of step inputs against the real node catalogue, archives and cancelled runs.

Every declared input of every registered node type is asked, so a node type
added later is covered without a list to keep: a store is refused under any
input, the workspace folder under every input that names a place, and no
default, choice or template value of today is refused. The archive tests show
what the input nodes' unpacking refuses, and the cancel tests that the folder
walk of the check stops with the run.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import sqlite3
import sys
import tarfile
import threading
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core import paths
from bionodulo.core.paths import app_file_check, app_file_holder_check
from bionodulo.execution.cache import directory_input_roles, writes_to_directory
from bionodulo.execution.engine import inputs as engine_inputs
from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.inputs import file_parameter_names, with_defaults
from bionodulo.execution.engine.node_policy import declared_hidden_inputs, declared_input_types, without_run_plumbing
from bionodulo.execution.errors import NodeCancelledError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.builtin.input_family import adapter as input_adapter
from tests.support.builtin_registry import shared_builtin_registry

WINDOWS = sys.platform == "win32"
REFUSAL = "BioNodulo keeps its own"
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"

# Written out here, apart from the engine's own list, so that a change of the rule shows.
PLAIN_TYPES = {
    "STRING", "INT", "FLOAT", "BOOLEAN", "STRING_LIST", "INT_LIST", "FLOAT_LIST", "BOOLEAN_LIST",
    "TEXT", "CONTEXT", "LOOP_STATE",
}


def _make_stores(root: Path) -> None:
    (root / "data").mkdir(parents=True)
    for name in ("audit.db", "collab.db", "crdt_ystore.db"):
        connection = sqlite3.connect(root / name)
        connection.execute("create table t(x)")
        connection.commit()
        connection.close()
    (root / "permissions.json").write_text('{"permissions": {}}', encoding="utf-8")
    (root / "bionodulo.settings.json").write_text("{}", encoding="utf-8")


@pytest.fixture(scope="module")
def ws(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    root = tmp_path_factory.mktemp("shapes").resolve() / "ws"
    _make_stores(root)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(root))
        patch.delenv("BIONODULO_CONFIG", raising=False)
        yield root


@pytest.fixture(scope="module")
def registry(ws: Path) -> dict[str, type]:
    return shared_builtin_registry().all()


def _step_folder(root: Path) -> Path:
    return root / "runs" / "run" / "step"


class Asker:
    """The check as the engine runs it, asking each distinct place once: the catalogue repeats many values."""

    def __init__(self, root: Path) -> None:
        settings = SimpleNamespace(project_root=root)
        self.root = root
        self.is_app_file = app_file_check(settings, root=root)
        self.held_in = app_file_holder_check(settings, root=root)
        self.files: dict[Path, bool] = {}
        self.folders: dict[Path, bool] = {}

    def refused(self, node_type: str, node_class: type, kwargs: dict[str, Any]) -> bool:
        places = engine_inputs.step_input_places(
            self.root, node_class, kwargs, _step_folder(self.root), node_type=node_type,
        )
        for _name, place, _folder in places:
            if place not in self.files:
                self.files[place] = self.is_app_file(place)
            if self.files[place]:
                return True
        for _name, place, folder in places:
            if folder:
                if place not in self.folders:
                    self.folders[place] = self.held_in(place) is not None
                if self.folders[place]:
                    return True
        return False


def _declared(node_class: type) -> Iterator[tuple[str, Any, dict[str, Any]]]:
    spec = declared_input_types(node_class) or {}
    for section in ("required", "optional", "hidden"):
        for name, decl in (spec.get(section) or {}).items():
            token = decl[0] if isinstance(decl, (list, tuple)) and decl else decl
            config = decl[1] if isinstance(decl, (list, tuple)) and len(decl) > 1 and isinstance(decl[1], dict) else {}
            yield str(name), token, config


def _names_a_place(token: Any) -> bool:
    if isinstance(token, list):
        return False
    if isinstance(token, tuple):
        return not token or any(_names_a_place(member) for member in token)
    return not isinstance(token, str) or token.upper() not in PLAIN_TYPES


def _is_folder_type(token: Any) -> bool:
    members = token if isinstance(token, tuple) else (token,)
    return any(isinstance(member, str) and "DIR" in member.upper() for member in members)


def _kind(node_type: str, node_class: type, name: str, token: Any) -> str:
    if name in file_parameter_names(node_class):
        return "union" if isinstance(token, tuple) else "file type"
    if getattr(node_class, "SOURCE_KEYS", None):
        return "input node"
    if not _names_a_place(token):
        return "plain"
    written, read = directory_input_roles(node_type, node_class)
    if _is_folder_type(token) and writes_to_directory(name, written, read):
        return "written folder"
    return "union" if isinstance(token, tuple) else "place type"


def _step_kwargs(node_class: type, node: dict[str, Any]) -> dict[str, Any]:
    params = with_defaults(node, {}, node_class)
    hidden = declared_hidden_inputs(node_class)
    return without_run_plumbing(
        node_class, {key: value for key, value in params.items() if not str(key).startswith("_") or key in hidden}
    )


def test_every_input_of_every_node_type_refuses_a_store(ws: Path, registry: dict[str, type]) -> None:
    asker = Asker(ws)
    store = ws / "collab.db"
    declared = sum(1 for node_class in registry.values() for _ in _declared(node_class))
    asked = 0
    let_through: list[str] = []

    for node_type, node_class in sorted(registry.items()):
        for name, _token, _config in _declared(node_class):
            asked += 1
            for value in (str(store), store):
                if not asker.refused(node_type, node_class, {name: value}):
                    let_through.append(f"{node_type}.{name} given {value!r}")

    assert asked == declared and declared > 0
    assert let_through == []


def test_every_place_input_refuses_the_workspace_folder(ws: Path, registry: dict[str, type]) -> None:
    asker = Asker(ws)
    kinds: Counter[str] = Counter()
    wrong: list[str] = []
    refused_unions: set[str] = set()

    for node_type, node_class in sorted(registry.items()):
        for name, token, _config in _declared(node_class):
            kind = _kind(node_type, node_class, name, token)
            kinds[kind] += 1
            expected = kind not in ("plain", "written folder")
            refused = asker.refused(node_type, node_class, {name: str(ws)})
            if refused is not expected:
                wrong.append(f"{node_type}.{name} ({token!r}, {kind}): refused={refused}")
            if refused and isinstance(token, tuple) and _is_folder_type(token):
                refused_unions.add(f"{node_type}.{name}")

    print("inputs given the workspace folder, by kind:", dict(sorted(kinds.items())))
    print("unions with a folder member, refused:", sorted(refused_unions))
    assert wrong == []
    assert {"bowtie2.ref_file", "bwa.ref_file", "bwa_mem2.ref_file"} <= refused_unions
    assert kinds["union"] and kinds["written folder"] and kinds["place type"] and kinds["plain"]


@pytest.mark.parametrize(
    "node_type, name, value, refused",
    [
        ("camera_annotation", "raw_files", "data/a.mzML,<store>", True),
        ("camera_annotation", "raw_files", "data/a.mzML\n<store>", True),
        ("camera_annotation", "raw_files", "data/a.mzML,data/b.mzML", False),
        ("gatk_base_recalibrator", "known_sites", "data/a.vcf,<store>", True),
        ("gatk_base_recalibrator", "known_sites", "data/a.vcf;data/b.vcf", False),
    ],
)
def test_a_list_written_as_one_text_is_read_piece_by_piece(
    ws: Path, registry: dict[str, type], node_type: str, name: str, value: str, refused: bool,
) -> None:
    node_class = registry[node_type]
    node = {"type": node_type, "params": {name: value.replace("<store>", str(ws / "collab.db"))}}

    assert Asker(ws).refused(node_type, node_class, _step_kwargs(node_class, node)) is refused


@pytest.fixture(params=["the workspace's parent", "an unrelated folder"])
def working_folder(request: pytest.FixtureRequest, ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = ws.parent if request.param == "the workspace's parent" else tmp_path
    monkeypatch.chdir(folder)
    return folder


def _choices(token: Any, config: dict[str, Any]) -> list[Any]:
    if isinstance(token, list):
        return token
    options = config.get("options")
    return options if isinstance(options, list) else []


@pytest.mark.slow
def test_no_default_and_no_choice_of_the_registry_is_refused(
    ws: Path, registry: dict[str, type], working_folder: Path,
) -> None:
    asker = Asker(ws)
    refused: list[str] = []
    choices = 0

    for node_type, node_class in sorted(registry.items()):
        if asker.refused(node_type, node_class, _step_kwargs(node_class, {"type": node_type})):
            refused.append(f"{node_type}: its defaults")
        for name, token, config in _declared(node_class):
            # An input's places do not depend on the other inputs, and the
            # defaults were asked above, so each choice is asked on its own.
            for choice in _choices(token, config):
                choices += 1
                if asker.refused(node_type, node_class, {name: choice}):
                    refused.append(f"{node_type}.{name} = {choice!r}")

    print(f"{len(registry)} node types and {choices} choice values asked")
    assert choices > 0
    assert refused == []


def _template_nodes(workflow: Any) -> Iterator[dict[str, Any]]:
    pending = [workflow]
    while pending:
        level = pending.pop()
        for node in level.get("nodes") or [] if isinstance(level, dict) else []:
            if not isinstance(node, dict):
                continue
            inner = (node.get("params") or {}).get("workflow")
            if isinstance(inner, dict):
                pending.append(inner)
            yield node


def test_no_template_value_is_refused(ws: Path, registry: dict[str, type], working_folder: Path) -> None:
    asker = Asker(ws)
    templates = sorted(TEMPLATES.rglob("*.json"))
    refused: list[str] = []
    asked = 0
    not_run: Counter[str] = Counter()

    for template in templates:
        for node in _template_nodes(json.loads(template.read_text(encoding="utf-8"))):
            node_type = str(node.get("type", ""))
            node_class = registry.get(node_type)
            # A subgraph node is not checked itself; the nodes inside it are.
            if node_type == "subgraph" or node_class is None:
                not_run[node_type] += 1
                continue
            asked += 1
            if asker.refused(node_type, node_class, _step_kwargs(node_class, node)):
                refused.append(f"{template.name}: {node.get('id')} ({node_type})")

    print(f"{len(templates)} templates, {asked} nodes asked, not run as steps: {dict(not_run)}")
    assert asked > 0
    assert refused == []


# Archives an input node downloads and unpacks for a folder input.


def _store_at(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    store = folder / "collab.db"
    store.write_bytes(b"the store")
    return store


def _tar(path: Path, *members: tarfile.TarInfo) -> Path:
    with tarfile.open(path, "w") as archive:
        for member in members:
            archive.addfile(member, io.BytesIO(b"") if member.isfile() else None)
    return path


def _link(name: str, target: str, kind: bytes) -> tarfile.TarInfo:
    member = tarfile.TarInfo(name)
    member.type = kind
    member.linkname = target
    return member


def _identities_below(folder: Path) -> set[tuple[int, int]]:
    found: set[tuple[int, int]] = set()
    for entry in folder.rglob("*") if folder.exists() else []:
        for read in (os.lstat, os.stat):
            try:
                info = read(entry)
            except OSError:
                continue
            found.add((info.st_dev, info.st_ino))
    return found


@pytest.mark.parametrize(
    "case",
    [
        "a symbolic link to the store's full path",
        "a symbolic link two folders up",
        "a hard link to the store's full path",
        "a hard link four folders deep, read from the archive's root",
        "a zip member one folder up",
    ],
)
def test_an_archive_member_never_becomes_a_name_of_a_store(tmp_path: Path, case: str) -> None:
    destination = tmp_path / "l1" / "l2" / "l3" / "l4" / "unpack"
    if case == "a symbolic link to the store's full path":
        store = _store_at(tmp_path)
        archive = _tar(tmp_path / "a.tar", _link("link", str(store), tarfile.SYMTYPE))
    elif case == "a symbolic link two folders up":
        store = _store_at(destination.parent.parent)
        archive = _tar(tmp_path / "a.tar", _link("link", "../../collab.db", tarfile.SYMTYPE))
    elif case == "a hard link to the store's full path":
        store = _store_at(tmp_path)
        archive = _tar(tmp_path / "a.tar", _link("link", str(store), tarfile.LNKTYPE))
    elif case == "a hard link four folders deep, read from the archive's root":
        # The member's own folder makes "../../../../collab.db" land inside the
        # unpack folder; tar reads a hard link's target from the archive's
        # root, four folders above it. Only tarfile's data filter refuses it.
        store = _store_at(destination.parents[3])
        archive = _tar(tmp_path / "a.tar", _link("a/b/c/d/h", "../../../../collab.db", tarfile.LNKTYPE))
    else:
        store = _store_at(destination.parent)
        archive = tmp_path / "a.zip"
        with zipfile.ZipFile(archive, "w") as packed:
            packed.writestr("../collab.db", b"x")
    identity = (os.stat(store).st_dev, os.stat(store).st_ino)

    with pytest.raises((ValueError, tarfile.FilterError)):
        input_adapter._extract_archive(archive, destination)

    assert identity not in _identities_below(destination)
    assert store.read_bytes() == b"the store"


def test_the_interpreter_has_the_tar_data_filter() -> None:
    assert hasattr(tarfile, "data_filter"), (
        "This Python has no tarfile data filter (3.11.0 to 3.11.3): an archive an input node unpacks can then give "
        "one of the app's own files a second name inside the unpack folder through a hard-link member. Use Python "
        "3.11.4 or later, or check hard-link targets from the archive's root in the input node."
    )


# The folder walk stops with the run.


def _nested(root: Path, depth: int) -> Path:
    deepest = root
    for level in range(depth):
        deepest = deepest / f"d{level}"
    deepest.mkdir(parents=True)
    return root


def _listings(monkeypatch: pytest.MonkeyPatch, inside: Path, before: Callable[[], None] | None = None) -> list[str]:
    """Record every folder listed below *inside*; *before* runs ahead of the first such listing."""
    real = os.scandir
    listed: list[str] = []

    def scandir(path: Any = ".") -> Any:
        text = os.fspath(path)
        if Path(text).is_relative_to(inside):
            if not listed and before is not None:
                before()
            listed.append(text)
        return real(path)

    monkeypatch.setattr(os, "scandir", scandir)
    return listed


def test_the_folder_walk_stops_when_asked(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tree = _nested(tmp_path / "tree", 50)
    listed = _listings(monkeypatch, tree)
    answers = iter([False])
    asked: list[bool] = []

    def stop() -> bool:
        asked.append(next(answers, True))
        return asked[-1]

    held_in = app_file_holder_check(SimpleNamespace(project_root=ws), root=ws, stop=stop)

    with pytest.raises(paths.WalkStopped):
        held_in(tree)

    assert asked == [False, True]
    assert len(listed) == 1


class ReadsAFolder:
    RETURN_NAMES = ("out",)
    # Without a stored result nothing but the check walks through the folder.
    EXECUTOR_CACHE_POLICY = "always_run"
    calls: list[dict[str, Any]] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"folder": ("DIRECTORY", {})}, "optional": {}, "hidden": {}}

    def run(self, context: Any, **kwargs: Any) -> dict[str, Any]:
        ReadsAFolder.calls.append(kwargs)
        return {"outputs": {"out": "ran"}}


class _Registry:
    def get(self, node_type: str) -> type | None:
        return ReadsAFolder if node_type == "reads_a_folder" else None


def _folder_step(folder: Path) -> dict[str, Any]:
    node = {"id": "step", "type": "reads_a_folder", "params": {"folder": str(folder)}, "outputs": {"out": {}}}
    return {"nodes": [node], "edges": []}


def _wait_until(condition: Callable[[], bool], seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.01)


@pytest.mark.asyncio
async def test_a_cancelled_run_stops_the_check(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tree = _nested(tmp_path / "tree", 50)
    ReadsAFolder.calls = []
    loop = asyncio.get_running_loop()
    cancel = asyncio.Event()

    def cancel_the_run() -> None:
        loop.call_soon_threadsafe(cancel.set)
        _wait_until(cancel.is_set)

    listed = _listings(monkeypatch, tree, before=cancel_the_run)
    executor = WorkflowExecutor(workspace_dir=ws, cache_dir=tmp_path / "cache", registry=_Registry())

    result = await executor.execute(
        "run", _folder_step(tree), force=True, options={"embed_provenance": False}, cancel_event=cancel,
        emit=lambda *_: None,
    )

    assert result["node_results"]["step"]["status"] == "cancelled"
    assert ReadsAFolder.calls == []
    assert 1 <= len(listed) <= 2


@pytest.mark.asyncio
async def test_an_abandoned_check_stops(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The task that awaits the check is cancelled without the run's event (the
    # event loop closing, say); asyncio.to_thread leaves the check's thread
    # running, and it would walk on.
    tree = _nested(tmp_path / "tree", 50)
    ReadsAFolder.calls = []
    entered, released, finished = threading.Event(), threading.Event(), threading.Event()
    ended: list[BaseException | None] = []
    real = node_runner.refuse_app_files

    def checking(*args: Any, **kwargs: Any) -> None:
        try:
            real(*args, **kwargs)
            ended.append(None)
        except BaseException as exc:
            ended.append(exc)
            raise
        finally:
            finished.set()

    def hold() -> None:
        entered.set()
        released.wait(30)

    monkeypatch.setattr(node_runner, "refuse_app_files", checking)
    listed = _listings(monkeypatch, tree, before=hold)
    executor = WorkflowExecutor(workspace_dir=ws, cache_dir=tmp_path / "cache", registry=_Registry())
    ctx = SimpleNamespace(params={}, node_dir=_step_folder(ws), cancel_event=asyncio.Event())
    node = {"id": "step", "type": "reads_a_folder"}
    step = asyncio.create_task(node_runner.execute_node(executor, ctx, node, {"folder": str(tree)}))  # type: ignore[arg-type]

    assert await asyncio.to_thread(entered.wait, 30)
    step.cancel()
    with pytest.raises(asyncio.CancelledError):
        await step
    released.set()
    assert await asyncio.to_thread(finished.wait, 30)

    assert not ctx.cancel_event.is_set()
    assert isinstance(ended[0], NodeCancelledError)
    assert ReadsAFolder.calls == []
    assert 1 <= len(listed) <= 2


def test_a_long_walk_is_not_cut_short(ws: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "many"
    for index in range(2000):
        (folder / f"f{index:04d}").mkdir(parents=True)
    # The first folder by name is listed last when the system lists names in order.
    link = folder / "f0000" / "to-the-workspace"
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(str(ws), str(link))
    else:
        os.symlink(ws, link, target_is_directory=True)
    listed = _listings(monkeypatch, folder)
    try:
        with pytest.raises(ValueError, match=REFUSAL):
            engine_inputs.refuse_app_files(
                ws, ReadsAFolder, {"folder": str(folder)}, None, _step_folder(ws), node_type="reads_a_folder",
            )
    finally:
        # Taken away before pytest clears the folder, so nothing is removed through it.
        if WINDOWS:
            os.rmdir(link)
        else:
            os.unlink(link)
    print(f"{len(listed)} folders listed before the link was found")
    assert listed
