r"""A path out of a workflow, a web page or the model is judged by its text before the disk is asked.

On Windows a look at ``\\host\share\x`` makes the system sign in to that host
with the person's account. So nothing before Run may look at a network path a
file's author, a web page or a note in a foreign workflow wrote: the tests
send such paths through every door and write down each lookup. A recorded
path is answered here and never passed on, so no request can leave the
machine whatever the code does.
"""

from __future__ import annotations

import builtins
import io
import os
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from types import SimpleNamespace
from typing import Any
from urllib.parse import quote

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from bionodulo.ai.skills import _import_skills
from bionodulo.ai.tools import _read_workspace_file
from bionodulo.api.routes import previews, runtime_artifacts
from bionodulo.api.schemas import PauseRequestResolveRequest
from bionodulo.converter.portable import portable_pipeline
from bionodulo.core.credentials import is_secret_key
from bionodulo.core.paths import on_another_share, resolve_inside
from bionodulo.workflow.cloud_files import _is_template_data

SHELL = "<!doctype html><title>shell</title>"

#: A place on a server the author of a file chose, in every spelling Windows may read as one, and the neighbours of those.
FORMS = [
    "//h.example/s/x.fastq",
    r"\\h.example\s\x.fastq",
    r"/\h.example/s/x.fastq",
    r"\/h.example\s/x.fastq",
    r"\\?\UNC\h.example\s\x.fastq",
    r"\\h.example@SSL\s\x.fastq",
    "templates/data///h.example/s/x.fastq",
    "./templates/data///h.example/s/x.fastq",
    r"templates/data/\\h.example\s\x.fastq",
    r"templates/data//\h.example/s/x.fastq",
    r"templates/data/\\?\UNC\h.example\s\x.fastq",
    "templates/data///?/UNC/h.example/s/x.fastq",
    r"templates/data/\\.\UNC\h.example\s\x.fastq",
    "data///h.example/s/x.fastq",
    "examples/data///h.example/s/x.fastq",
    "file://h.example/s/x.fastq",
    "file:////h.example/s/x.fastq",
    "templates/data/D:h.txt",
    "templates/data/NUL",
    "~//h.example/s/x",
]
BEHIND_TEMPLATE_DATA = [form for form in FORMS if "templates/data/" in form and "h.example" in form]

on_windows = pytest.mark.skipif(os.name != "nt", reason="only Windows reads these texts as places on a server")


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every look at a network path. The path is answered here as one that is not there."""
    seen: list[str] = []

    def on_the_network(path: Any) -> str | None:
        try:
            text = os.fspath(path)
        except TypeError:
            return None
        return text if isinstance(text, str) and text.replace("/", "\\").startswith("\\\\") else None

    def watch(owner: Any, name: str, answer: Callable[[Any], Any]) -> None:
        real = getattr(owner, name)

        def spy(path: Any = ".", *args: Any, **kwargs: Any) -> Any:
            text = on_the_network(path)
            if text is None:
                return real(path, *args, **kwargs)
            seen.append(f"{name} {text}")
            return answer(path)

        monkeypatch.setattr(owner, name, spy)

    def missing(path: Any) -> Any:
        raise FileNotFoundError(os.fspath(path))

    for name in ("stat", "lstat", "scandir", "listdir", "open", "readlink"):
        watch(os, name, missing)
    for name in ("exists", "lexists", "isfile", "isdir"):
        watch(os.path, name, lambda path: False)
    watch(os.path, "realpath", os.fspath)
    watch(builtins, "open", missing)
    watch(io, "open", missing)
    for name in ("exists", "is_file", "is_dir"):
        watch(Path, name, lambda path: False)
    watch(Path, "stat", missing)
    watch(Path, "open", missing)
    watch(Path, "resolve", lambda path: path)
    return seen


@dataclass(frozen=True)
class Backend:
    client: TestClient
    workspace: Path


@pytest.fixture(scope="module")
def backend(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Backend]:
    """The whole backend with a built editor and an empty workspace."""
    import server

    place = tmp_path_factory.mktemp("backend")
    assets = place / "web" / "dist" / "assets"
    assets.mkdir(parents=True)
    (assets.parent / "index.html").write_text(SHELL)
    (assets.parent / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (assets / "index-abc123.js").write_text("console.log('app');")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(place / "workspace"))
        patch.setattr(server, "__file__", str(place / "server.py"))
        with TestClient(server.create_app(), raise_server_exceptions=False) as client:
            yield Backend(client, place / "workspace")


def _workflow(form: str) -> dict[str, Any]:
    """The text in every place of a workflow that may name a file."""

    def reads(node_id: str, value: str) -> dict[str, Any]:
        return {"id": node_id, "type": "fastqc", "params": {"reads": value}}

    inner = {"nodes": [reads("inner", form)], "edges": []}
    return {
        "name": "foreign",
        "parameters": [{"name": "p", "type": "string", "default": form}],
        "nodes": [
            reads("plain", form),
            reads("bound", "{{p}}"),
            {"id": "input", "type": "input_fastq", "params": {"reads": [form]}},
            {"id": "campaign", "type": "campaign_config_builder", "params": {"targets": f"a\t{form}"}},
            {"id": "loop", "type": "foreach", "params": {"items": form}},
            {"id": "command", "type": "generic_command", "params": {"command": f"cat '{form}'"}},
            {"id": "sub", "type": "subgraph", "params": {"workflow": inner}},
        ],
        "edges": [],
    }


Door = Callable[[TestClient, str], Any]


def _posts(path: str, body: Callable[[str], dict[str, Any]]) -> Door:
    return lambda client, form: client.post(path, json=body(form))


def _gets(path: str) -> Door:
    return lambda client, form: client.get(path, params={"path": form})


def _saves(opened: bytes | None) -> Door:
    files = {"file": ("file", b"x"), **({"opened": ("opened", opened)} if opened is not None else {})}
    return lambda client, form: client.put("/api/workspace/file", data={"path": form + ".csv"}, files=files)


def _exports(kind: str) -> Door:
    return _posts("/api/workflow/export", lambda form: {"workflow": _workflow(form), "format": kind, "name": "x"})


def _pauses(**names: str) -> Door:
    """A decision about a pause request; FORM stands for the text of the test."""
    return _posts(
        "/api/pause_requests/resolve",
        lambda form: {"action": "approve", **{key: form if name == "FORM" else name for key, name in names.items()}},
    )


DOORS: dict[str, Door] = {
    "validate": _posts("/api/workflow/validate", lambda form: {"workflow": _workflow(form)}),
    "validate for the cloud": _posts(
        "/api/workflow/validate",
        lambda form: {"workflow": _workflow(form), "cloud_run": {"parameters": {"p": form}, "uploaded": []}},
    ),
    "diagnose": _posts("/api/manager/diagnose", lambda form: {"workflow": _workflow(form)}),
    "resolve": _posts("/api/manager/resolve", lambda form: {"workflow": _workflow(form)}),
    **{
        f"export {kind}": _exports(kind)
        for kind in ("json", "csv", "bibtex", "ris", "cwl", "snakemake", "nextflow", "galaxy")
    },
    **{
        f"import {source}": _posts(
            "/api/workflow/import", lambda form, source=source: {"source": source, "file_path": form}  # type: ignore[misc]
        )
        for source in ("cwl", "snakemake")
    },
    "workspace files": _gets("/api/workspace/files"),
    "workspace file": _gets("/api/workspace/file"),
    "workspace download": _gets("/api/workspace/download"),
    "save a new file": _saves(opened=None),
    "save a file": _saves(opened=b"x"),
    "cloud folder": _posts("/api/workspace/cloud-directory-info", lambda form: {"path": form}),
    "template": lambda client, form: client.get("/api/workflow_templates/" + quote(form, safe="/")),
    "preview": _gets("/api/previews/r/n"),
    "pause file": _pauses(pause_file="FORM"),
    "pause of a step": _pauses(node_id="FORM"),
    "pause of a step in a run": _pauses(run_id="r", node_id="FORM"),
    "pause in a run": _pauses(run_id="FORM", node_id="n"),
    "confirm a trigger": _posts("/api/workflow_triggers/confirm", lambda form: {"name": form, "fingerprint": "x"}),
    "remove a trigger": _posts("/api/workflow_triggers/remove", lambda form: {"name": form}),
    "resume from a checkpoint": _posts(
        "/api/runs",
        lambda form: {
            "workflow": {"nodes": [{"id": "g", "type": "generic_command", "params": {"command": "true"}}], "edges": []},
            "dry_run": True,
            "resume_checkpoint": {"node_id": "g", "checkpoint_path": form},
        },
    ),
    "the page": lambda client, form: client.get("/" + quote(form, safe="/")),
    "an asset": lambda client, form: client.get("/assets/" + quote(form, safe="/")),
}


@on_windows
@pytest.mark.parametrize("door", DOORS)
def test_no_route_looks_at_a_place_on_a_server(door: str, backend: Backend, lookups: list[str]) -> None:
    found: dict[str, list[str]] = {}
    for form in FORMS:
        lookups.clear()
        response = DOORS[door](backend.client, form)
        assert response.status_code != 429
        assert response.status_code == 200 or not door.startswith("export"), response.text
        if lookups:
            found[form] = list(lookups)

    assert found == {}


@on_windows
@pytest.mark.parametrize("tool", [_read_workspace_file, _import_skills])
def test_no_tool_of_the_assistant_looks_at_a_place_on_a_server(
    tool: Callable[..., dict[str, Any]], tmp_path: Path, lookups: list[str]
) -> None:
    ctx: Any = SimpleNamespace(settings=SimpleNamespace(project_root=tmp_path, runs_dir=tmp_path / "runs"))
    found: dict[str, list[str]] = {}
    for form in FORMS:
        lookups.clear()
        assert "error" in tool(ctx, form)
        if lookups:
            found[form] = list(lookups)

    assert found == {}


def _each_node_type(registry: Any, form: str) -> list[dict[str, Any]]:
    """A step of each type with *form* in every setting that is no number."""
    nodes = []
    for number, (node_type, info) in enumerate(registry.object_info().items()):
        declared = info.get("input") or {}
        params = {
            name: form
            for section in ("required", "optional")
            for name, spec in (declared.get(section) or {}).items()
            if str(spec[0] if isinstance(spec, (list, tuple)) and spec else spec).upper()
            not in ("INT", "FLOAT", "BOOLEAN", "BOOL")
        }
        nodes.append({"id": f"n{number}", "type": node_type, "params": params, "position": [0, 0]})
    assert len(nodes) > 1000
    return nodes


@on_windows
def test_no_input_of_any_node_type_is_looked_up(
    backend: Backend, lookups: list[str], builtin_registry: Any
) -> None:
    nodes = _each_node_type(builtin_registry, "templates/data///h.example/s/x.fastq")

    response = backend.client.post("/api/workflow/validate", json={"workflow": {"nodes": nodes, "edges": []}})

    assert response.status_code == 200
    assert lookups == []


@on_windows
def test_no_node_type_looks_at_a_place_on_a_server_for_an_export(lookups: list[str], builtin_registry: Any) -> None:
    """The text is no single file, so it stays in the workflow and reaches the code of each step."""
    nodes = _each_node_type(builtin_registry, r"\\h.example\s\{sample}.fastq")
    for node in nodes:
        # A text in the place of a password is left out everywhere, and one is no name of a package.
        node["params"] = {
            name: text for name, text in node["params"].items() if not is_secret_key(name) and not name.endswith("packages")
        }

    assert len(portable_pipeline({"nodes": nodes, "edges": []}, builtin_registry).steps) > 1000
    assert lookups == []


@pytest.mark.parametrize("form", BEHIND_TEMPLATE_DATA)
def test_a_place_on_a_server_behind_the_template_data_is_a_missing_file(form: str, backend: Backend) -> None:
    workflow = {"nodes": [{"id": "reads", "type": "input_file", "params": {"file": form}}], "edges": []}

    answer = backend.client.post("/api/workflow/validate", json={"workflow": workflow}).json()

    assert [entry["path"] for entry in answer["preflight"]["cloud_missing_files"]] == [form]


TEMPLATE_DATA = Path(__file__).resolve().parents[1] / "templates" / "data"


def test_what_the_template_data_holds_is_still_found() -> None:
    a_file = next(path for path in sorted(TEMPLATE_DATA.rglob("*")) if path.is_file())
    a_folder = next(path for path in sorted(TEMPLATE_DATA.iterdir()) if path.is_dir())
    for held in (
        f"templates/data/{a_file.relative_to(TEMPLATE_DATA).as_posix()}",
        f"./templates/data/{a_file.relative_to(TEMPLATE_DATA).as_posix()}",
        "templates/data/",
        f"templates/data/{a_folder.name}",
        f"templates/data/{a_folder.name}/",
    ):
        assert _is_template_data(held), held
    for missing in (
        "templates/data",
        "templates/data/no-such.fq",
        "templates/data/../x",
        "templates/data/../data/" + a_file.relative_to(TEMPLATE_DATA).as_posix(),
        r"templates/data/..\..\x",
        f"other/{a_file.name}",
    ):
        assert not _is_template_data(missing), missing


@on_windows
def test_a_file_elsewhere_on_the_disk_is_not_template_data() -> None:
    elsewhere = Path(os.environ["SystemRoot"]) / "win.ini"
    assert elsewhere.is_file()

    assert not _is_template_data(f"templates/data/{elsewhere.as_posix()}")


# --- The rule itself --------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        r"\\h.example\s\x",
        "//h.example/s/x",
        r"/\h.example/s/x",
        r"\\?\UNC\h.example\s\x",
        "//?/UNC/h.example/s/x",
        r"\\.\UNC\h.example\s\x",
        r"\\?\GLOBALROOT\Device\Mup\h.example\s\x",
        r"\\?\C:\ws\x",
        r"\\.\NUL",
        r"\\h.example@SSL\s\x",
        r"\\nas.example\other\x",
        r"\\nas.example.attacker.example\lab\x",
    ],
)
@pytest.mark.parametrize("roots", [("C:/ws",), ("Z:/ws", "//nas.example/lab/ws")])
def test_a_place_on_another_share_is_known_by_its_text(path: str, roots: tuple[str, ...]) -> None:
    places = [PureWindowsPath(root) for root in roots]

    assert on_another_share(places[0] / path, places)


@pytest.mark.parametrize(
    "path",
    [
        "runs/r1/plot.png",
        "",
        "..",
        "/x",
        "C:/ws/x",
        "D:x",
        # A letter stands for a disk or share the person connected: it is looked up, and compared after that.
        "Z:/ws/plot.png",
        r"\\nas.example\lab\ws\plot.png",
        "//NAS.example/LAB/ws/plot.png",
    ],
)
def test_a_place_the_person_connected_may_be_looked_up(path: str) -> None:
    root = PureWindowsPath("//nas.example/lab/ws")

    assert not on_another_share(root / path, [root])
    assert not on_another_share(PureWindowsPath("Z:/ws") / path, [PureWindowsPath("Z:/ws"), root])


def test_no_place_is_on_another_share_where_there_are_no_drives() -> None:
    root = PurePosixPath("/home/ada/ws")

    assert not any(on_another_share(root / form, [root]) for form in FORMS)


def test_resolve_inside_answers_only_places_inside(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    (root / "runs").mkdir(parents=True)
    (tmp_path / "secret.txt").write_text("no")

    assert resolve_inside("runs/x.png", root) == (root / "runs" / "x.png").resolve()
    assert resolve_inside(root / "runs" / ".." / "x.png", root) == (root / "x.png").resolve()
    assert resolve_inside("", root) == root.resolve()
    for outside in ("..", "../secret.txt", tmp_path / "secret.txt", "runs/../../secret.txt", *FORMS[:6]):
        if os.name != "nt" and "\\" in str(outside):
            continue
        with pytest.raises(ValueError):
            resolve_inside(outside, root)


@on_windows
def test_resolve_inside_looks_at_nothing_before_it_refuses_a_share(lookups: list[str], tmp_path: Path) -> None:
    for form in FORMS[:6]:
        with pytest.raises(ValueError):
            resolve_inside(form, tmp_path)

    assert lookups == []


def test_a_workspace_on_a_mapped_drive_is_found_under_both_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The settings hold the resolved root, a step may hand on the path as the person typed it."""
    real_workspace = tmp_path / "lab" / "ws"
    real_workspace.mkdir(parents=True)
    (real_workspace / "plot.png").write_bytes(b"x")
    typed = tmp_path / "mapped" / "ws"
    real_resolve = Path.resolve

    def resolve(self: Path, *args: Any, **kwargs: Any) -> Path:
        # Stands for the drive the person connected, without connecting one.
        if self.is_relative_to(typed):
            return real_workspace.resolve() / self.relative_to(typed)
        return real_resolve(self, *args, **kwargs)

    root = real_workspace.resolve()
    monkeypatch.setattr(Path, "resolve", resolve)

    for path in (typed / "plot.png", root / "plot.png", "plot.png"):
        assert resolve_inside(path, root) == root / "plot.png"
        assert resolve_inside(path, typed) == root / "plot.png"
        assert previews._contain(str(path), root) == root / "plot.png"


# --- What the doors still do -------------------------------------------------


def test_a_pause_file_outside_the_pause_requests_is_still_refused(tmp_path: Path) -> None:
    settings: Any = SimpleNamespace(project_root=tmp_path)
    (tmp_path / "pause_requests").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "mine.json").write_text('{"status": "pending"}')
    inside = tmp_path / "pause_requests" / "r1__review.json"
    inside.write_text("{}")

    def ask(**names: str) -> Path:
        return runtime_artifacts._resolve_pause_request_path(
            settings, PauseRequestResolveRequest(action="approve", **names)  # type: ignore[arg-type]
        )

    for named in ({"pause_file": "pause_requests/r1__review.json"}, {"pause_file": str(inside)},
                  {"run_id": "r1", "node_id": "review"}, {"node_id": "r1__review"}):
        assert ask(**named) == inside.resolve()
    refused = {
        "pause request must be inside the workspace pause_requests directory": [
            {"pause_file": "data/mine.json"},
            {"pause_file": str(tmp_path / "data" / "mine.json")},
            {"pause_file": "../x.json"},
            {"node_id": "../data/mine"},
            {"run_id": "r1", "node_id": "/../../data/mine"},
        ],
        "run_id and node_id, node_id, or pause_file is required": [{}, {"node_id": "  "}, {"run_id": "r1"}],
    }
    for detail, requests in refused.items():
        for names in requests:
            with pytest.raises(HTTPException) as answer:
                ask(**names)
            assert (answer.value.status_code, answer.value.detail) == (400, detail), names


def test_the_built_editor_is_still_served(backend: Backend) -> None:
    client = backend.client

    assert client.get("/favicon.svg").text.startswith("<svg")
    script = client.get("/assets/index-abc123.js")
    assert script.text == "console.log('app');"
    assert "immutable" in script.headers["cache-control"]
    assert client.get("/assets/no-such.js").status_code == 404
    assert client.get("/assets/..%5Cindex.html").status_code == 404
    for path in ("/workflows", "/" + quote("a\0b"), "/" + quote(FORMS[1], safe="")):
        assert client.get(path).text == SHELL
