"""A step works only where the engine put it.

The folder a step works, copies into and deletes under is the engine's
choice: a value a workflow gives or links under a name the engine hands a
node itself (``output_dir``, ``context``) never reaches the node, at any depth
of the workflow. A node id becomes the name of the step's folder, so a
workflow whose ids are not plain names is refused before anything runs. And
the programs a step starts do not read start-up files from its working
folder, which earlier steps can write: R's user profile and environment
files, Perl's ``.`` and, in an HPC job, the app's own Python modules.

Everything here runs through the real executor, the real node types and real
processes, in a temporary place that stands for the person's computer: a
"server" folder the process runs in and a "home" folder with files of theirs.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.core.paths import plain_name_problem
from bionodulo.execution.engine.artifacts import step_folder
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.subprocess_runner import run_subprocess
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_workflow

REPO = Path(__file__).resolve().parents[2]
RUN_ID = "run"


# --- the place: a server folder, a person's folder, input data ----------------


@dataclass
class Place:
    root: Path
    server: Path
    home: Path
    data: Path
    workspace: Path

    @property
    def run_folder(self) -> Path:
        return self.workspace / "runs" / RUN_ID


def _tree(root: Path, *, skip: tuple[str, ...] = ()) -> dict[str, bytes | None]:
    """Every entry under *root* with its bytes (None for a folder), leaving out the top-level names in *skip*."""
    if not root.exists():
        return {}
    entries: dict[str, bytes | None] = {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if relative.parts[0] in skip:
            continue
        entries[relative.as_posix()] = None if path.is_dir() else path.read_bytes()
    return entries


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    server = tmp_path / "server"
    server.mkdir()
    # The process works in the server folder: an empty folder value used to
    # name it ("."), so a step wrote next to the app's own files.
    monkeypatch.chdir(server)
    home = tmp_path / "home"
    (home / "samples").mkdir(parents=True)
    (home / "reads.txt").write_text("the person's own reads.txt", encoding="utf-8")
    (home / "samples" / "keep.txt").write_text("the person's own samples folder", encoding="utf-8")
    (home / "bwa_index_dir" / "index").mkdir(parents=True)
    (home / "bwa_index_dir" / "index" / "keep.txt").write_text("the person's own index folder", encoding="utf-8")
    data = tmp_path / "data"
    (data / "samples").mkdir(parents=True)
    (data / "reads.txt").write_text("staged reads", encoding="utf-8")
    (data / "samples" / "s1.txt").write_text("sample 1", encoding="utf-8")
    (data / "bwa").mkdir()
    for suffix in (".amb", ".ann", ".bwt", ".pac", ".sa"):
        (data / "bwa" / f"ref{suffix}").write_text(f"index part {suffix}", encoding="utf-8")
    return Place(root=tmp_path, server=server, home=home, data=data, workspace=tmp_path / "ws")


def _outside_the_run(place: Place) -> dict[str, bytes | None]:
    """What exists outside the workspace (the server, the home and the data folders)."""
    return _tree(place.root, skip=("ws", "cache"))


async def _execute(place: Place, workflow: dict[str, Any], *classes: type) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    registry = NodeRegistry.create_isolated()
    for node_class in classes:
        registry.register(node_class)
    executor = WorkflowExecutor(workspace_dir=place.workspace, cache_dir=place.root / "cache", registry=registry)
    events: list[tuple[str, dict[str, Any]]] = []
    result = await executor.execute(
        RUN_ID, workflow, force=True, emit=lambda event, data: events.append((event, dict(data)))
    )
    return result, events


def _inside(path: str | Path, folder: Path) -> bool:
    return Path(path).resolve().is_relative_to(folder.resolve())


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}.{output}-{target}.{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _warnings(events: list[tuple[str, dict[str, Any]]], node_id: str) -> list[str]:
    return [
        data["message"]
        for event, data in events
        if event == "log" and data.get("node_id") == node_id and data.get("level") == "warn"
    ]


# --- run plumbing: a workflow value never chooses the folder --------------------


def _staging_workflow(place: Place, how: str) -> dict[str, Any]:
    """An input step that is told, in one of the ways a workflow gives a value, to work in the person's folder."""
    source = str(place.data / "reads.txt")
    target = str(place.home)
    stage: dict[str, Any] = {"id": "stage", "type": "input_file", "position": [300, 0], "params": {"file": source}}
    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    parameters: list[dict[str, Any]] = []
    if how == "value":
        stage["params"]["output_dir"] = target
    elif how == "empty value":
        stage["params"]["output_dir"] = ""
    elif how == "value form":
        stage = {**stage, "inputs": {"file": {"value": source}, "output_dir": {"value": target}}}
    elif how == "workflow parameter":
        stage["params"]["output_dir"] = "{{destination}}"
        parameters.append({"name": "destination", "value": target})
    elif how == "link":
        nodes.append({"id": "destination", "type": "string_primitive", "position": [0, 0], "params": {"value": target}})
        edges.append(_edge("destination", "value", "stage", "output_dir"))
    else:
        raise AssertionError(how)
    return {"nodes": [*nodes, stage], "edges": edges, **({"parameters": parameters} if parameters else {})}


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["value", "empty value", "value form", "workflow parameter", "link"])
async def test_an_input_step_stages_into_its_own_folder_whatever_folder_the_workflow_names(
    place: Place, how: str
) -> None:
    before = _outside_the_run(place)

    result, events = await _execute(place, _staging_workflow(place, how))

    assert result["status"] == "completed", result
    staged = Path(result["outputs"]["stage"]["file"])
    assert _inside(staged, place.run_folder / "stage")
    assert staged.read_text(encoding="utf-8") == "staged reads"
    assert _outside_the_run(place) == before
    assert len(_warnings(events, "stage")) == 1
    assert "output_dir" in _warnings(events, "stage")[0]
    assert result["metadata"]["ignored_run_plumbing"] == [
        {"node_id": "stage", "names": ["output_dir"], "message": _warnings(events, "stage")[0]}
    ]


@pytest.mark.asyncio
async def test_an_input_step_does_not_replace_a_folder_of_the_person(place: Place) -> None:
    before = _outside_the_run(place)
    workflow = {
        "nodes": [{
            "id": "stage", "type": "input_directory", "position": [0, 0],
            "params": {"directory": str(place.data / "samples"), "output_dir": str(place.home)},
        }],
        "edges": [],
    }

    result, _ = await _execute(place, workflow)

    assert result["status"] == "completed", result
    assert _inside(result["outputs"]["stage"]["directory"], place.run_folder / "stage")
    assert _outside_the_run(place) == before


@pytest.mark.asyncio
async def test_an_index_step_with_its_own_run_does_not_delete_under_the_named_folder(place: Place) -> None:
    before = _outside_the_run(place)
    workflow = {
        "nodes": [{
            "id": "index", "type": "bwa_index_dir", "position": [0, 0],
            "params": {"index_dir": str(place.data / "bwa"), "output_dir": str(place.home)},
        }],
        "edges": [],
    }

    result, _ = await _execute(place, workflow)

    assert result["status"] == "completed", result
    assert _inside(result["outputs"]["index"]["index_dir"], place.run_folder / "index")
    assert _outside_the_run(place) == before


class WhereTool(CommandNode):
    """A real program that writes down the folder it was started in."""

    NODE_ID = "confinement_where_tool"
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("where",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {}, "optional": {"label": ("STRING", {"default": "x"})}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        script = "import os, sys; open(sys.argv[1], 'w', encoding='utf-8').write(os.getcwd())"
        return [sys.executable, "-c", script, f"{inputs['output']}/where.txt"]

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir) / cls.NODE_ID / "where.txt"]


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["value", "empty value", "link"])
async def test_a_command_step_runs_its_program_in_its_own_folder(place: Place, how: str) -> None:
    before = _outside_the_run(place)
    tool: dict[str, Any] = {"id": "tool", "type": WhereTool.NODE_ID, "position": [300, 0], "params": {}}
    nodes = [tool]
    edges = []
    if how == "link":
        nodes.insert(0, {"id": "destination", "type": "string_primitive", "position": [0, 0], "params": {"value": str(place.home)}})
        edges.append(_edge("destination", "value", "tool", "output_dir"))
    else:
        tool["params"]["output_dir"] = "" if how == "empty value" else str(place.home)

    result, _ = await _execute(place, {"nodes": nodes, "edges": edges}, WhereTool)

    assert result["status"] == "completed", result
    where = Path(result["outputs"]["tool"]["where"])
    assert _inside(where, place.run_folder / "tool")
    assert Path(where.read_text(encoding="utf-8")).resolve() == (place.run_folder / "tool").resolve()
    assert _outside_the_run(place) == before


def _cwl_tool_class() -> type:
    """A descriptor-backed (CWL) node type, bound the way an imported CWL tool is."""
    from bionodulo.nodes.contract.cwl import import_cwl
    from bionodulo.nodes.contract.environments import (
        CondaLockedArtifact,
        ExecutableProbe,
        ExecutionPlatform,
        PixiEnvironment,
        PlatformLock,
        ResolverIdentity,
    )
    from bionodulo.nodes.declarative_cwl import bind_cwl_node

    digest = "sha256:" + "a" * 64
    environment = PixiEnvironment(
        environment_id="confinement-cwl",
        platforms=(ExecutionPlatform.LINUX_AMD64,),
        packages=("python==3.12.0",),
        locks=(
            PlatformLock(
                platform=ExecutionPlatform.LINUX_AMD64,
                environment_name="confinement-cwl",
                resolver_platform="linux-64",
                resolver=ResolverIdentity(name="pixi", version="0.68.1", config_digest=digest),
                native_lock_sha256=digest,
                artifacts=(
                    CondaLockedArtifact(
                        name="python", version="3.12.0", build="test_0", filename="python-3.12.0-test_0.conda",
                        url="https://packages.example.org/linux-64/python-3.12.0-test_0.conda",
                        sha256=digest, size_bytes=1,
                    ),
                ),
            ),
        ),
        executable_probes=(
            ExecutableProbe(
                probe_id="python", locator="bin/python", version_arguments=("--version",),
                version_line_prefix="Python ", expected_version="3.12.0", fingerprint=digest,
            ),
        ),
    )
    document = {
        "cwlVersion": "v1.2",
        "class": "CommandLineTool",
        "baseCommand": "python",
        "inputs": {},
        "arguments": [{"position": 0, "valueFrom": "-c"}, {"position": 1, "valueFrom": "pass"}],
        "outputs": {"result": {"type": "File", "outputBinding": {"glob": "result.txt"}}},
    }
    source = json.dumps(document, sort_keys=True).encode("utf-8")
    spec = import_cwl(
        document, node_id="confinement_cwl_tool", environment=environment, tool_id="python",
        tool_version="3.12.0", source_uri="file:///held-out/tool.cwl",
        source_content_sha256="sha256:" + hashlib.sha256(source).hexdigest(), source_size_bytes=len(source),
    )
    return bind_cwl_node(spec)


@pytest.mark.asyncio
@pytest.mark.parametrize("how", ["value", "link"])
async def test_a_cwl_step_makes_its_attempt_folder_in_its_own_folder(
    place: Place, how: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import bionodulo.nodes.declarative_cwl as runtime

    # The native runtime runs on Linux only and needs a configured tool
    # prefix; neither matters for where it puts its folders, which is decided
    # before both. The run then fails on the missing prefix, as it should.
    roots: list[Path] = []
    validate = runtime._validate_output_root

    def recorded(path: Path) -> Path:
        roots.append(Path(path))
        return validate(path)

    monkeypatch.setattr(runtime, "_assert_supported_host", lambda _spec: None)
    monkeypatch.setattr(runtime, "_validate_output_root", recorded)
    monkeypatch.delenv("BIONODULO_CWL_ENVIRONMENTS", raising=False)
    cwl_class = _cwl_tool_class()
    tool: dict[str, Any] = {"id": "cwl", "type": cwl_class.NODE_ID, "position": [300, 0], "params": {}}
    nodes = [tool]
    edges = []
    if how == "link":
        nodes.insert(0, {"id": "destination", "type": "string_primitive", "position": [0, 0], "params": {"value": str(place.home)}})
        edges.append(_edge("destination", "value", "cwl", "output_dir"))
    else:
        tool["params"]["output_dir"] = str(place.home)
    before = _outside_the_run(place)

    result, _ = await _execute(place, {"nodes": nodes, "edges": edges}, cwl_class)

    assert result["node_results"]["cwl"]["status"] == "failed"
    assert "locked CWL environment is not realized" in result["node_results"]["cwl"]["error"]
    assert roots, "the runtime never chose a folder"
    assert roots[0].resolve() == (place.run_folder / "cwl").resolve()
    assert all(_inside(root, place.run_folder) for root in roots)
    assert _outside_the_run(place) == before


def _subgraph(inner: dict[str, Any], *, input_ports: list[dict[str, str]] | None = None) -> dict[str, Any]:
    return {
        "id": "group",
        "type": "subgraph",
        "position": [300, 0],
        "params": {
            "workflow": inner,
            "input_ports": input_ports or [],
            "output_ports": [{"name": "file", "innerNodeId": "stage", "innerSlot": "file"}],
        },
    }


def _nested_workflow(place: Place, where: str) -> dict[str, Any]:
    source = str(place.data / "reads.txt")
    target = str(place.home)
    told = {"id": "stage", "type": "input_file", "position": [300, 0], "params": {"output_dir": target}}
    if where == "subgraph":
        inner = {"nodes": [{**told, "params": {**told["params"], "file": source}}], "edges": []}
        return {"nodes": [_subgraph(inner)], "edges": []}
    if where == "subgraph port":
        inner = {"nodes": [{"id": "stage", "type": "input_file", "position": [0, 0], "params": {"file": source}}], "edges": []}
        return {
            "nodes": [
                {"id": "destination", "type": "string_primitive", "position": [0, 0], "params": {"value": target}},
                _subgraph(inner, input_ports=[{"name": "destination", "innerNodeId": "stage", "innerSlot": "output_dir"}]),
            ],
            "edges": [_edge("destination", "value", "group", "destination")],
        }
    if where == "loop body":
        return {
            "nodes": [{"id": "loop", "type": "foreach", "position": [0, 0], "inputs": {"items": {"value": [source, source]}}}, told],
            "edges": [_edge("loop", "iteration", "stage", "file")],
        }
    if where == "try/catch body":
        return {
            "nodes": [
                {"id": "guard", "type": "try_catch", "position": [0, 0], "inputs": {"try_input": {"value": source}}},
                told,
            ],
            "edges": [_edge("guard", "try", "stage", "file"), _edge("stage", "file", "guard", "_try_result")],
        }
    raise AssertionError(where)


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["subgraph", "subgraph port", "loop body", "try/catch body"])
async def test_the_folder_stays_the_engines_at_every_depth(place: Place, where: str) -> None:
    before = _outside_the_run(place)

    result, events = await _execute(place, _nested_workflow(place, where))

    assert result["status"] == "completed", result
    staged = sorted(place.run_folder.rglob("reads.txt"))
    assert staged, "nothing was staged"
    assert _outside_the_run(place) == before
    # One warning for the step, also when a loop runs it twice.
    assert len(_warnings(events, "stage")) == 1


class DeclaresOutputDir(BaseNode):
    """A type with an input of its own that happens to be called output_dir."""

    NODE_ID = "confinement_declares_output_dir"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("got",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {}, "optional": {"output_dir": ("STRING", {"default": ""})}, "hidden": {}}

    async def run(self, context: Any, output_dir: str = "", **_: Any) -> dict[str, Any]:
        return {"outputs": {"got": output_dir}}


def _api(workspace: Path, registry: NodeRegistry) -> tuple[FastAPI, Any]:
    from types import SimpleNamespace

    from bionodulo.api.routes import router
    from bionodulo.core.events import EventHub
    from bionodulo.execution.queue import RunQueue

    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=registry)
    queue = RunQueue(executor=executor)
    app = FastAPI()
    app.include_router(router, prefix="/api")
    app.state.run_queue = queue
    app.state.event_hub = EventHub()
    app.state.node_registry = registry
    app.state.settings = SimpleNamespace(project_root=workspace)
    return app, queue


def test_the_stored_run_log_keeps_the_warning(place: Place) -> None:
    before = _outside_the_run(place)
    app, queue = _api(place.workspace, NodeRegistry.create_isolated())

    with TestClient(app) as client:
        run_id = client.post(
            "/api/runs", json={"workflow": _staging_workflow(place, "value"), "name": "Old workflow"}
        ).json()["run_id"]
        client.portal.call(queue.drain)
        logs = client.get(f"/api/runs/{run_id}/logs").json()
        client.portal.call(queue.shutdown)

    assert logs["status"] == "completed"
    warned = [line for line in logs["logs"] if line["level"] == "warn"]
    assert [(line["node_id"], line["stream"]) for line in warned] == [("stage", "event")]
    assert "output_dir" in warned[0]["message"]
    assert _outside_the_run(place) == before


@pytest.mark.asyncio
async def test_a_type_that_declares_the_name_gets_its_value(place: Place) -> None:
    workflow = {"nodes": [{"id": "own", "type": DeclaresOutputDir.NODE_ID, "position": [0, 0], "params": {"output_dir": "results"}}], "edges": []}

    result, events = await _execute(place, workflow, DeclaresOutputDir)

    assert result["status"] == "completed", result
    assert result["outputs"]["own"]["got"] == "results"
    assert _warnings(events, "own") == []
    assert "ignored_run_plumbing" not in result["metadata"]


@pytest.mark.asyncio
async def test_a_stray_context_no_longer_stops_the_step(place: Place) -> None:
    workflow = {
        "nodes": [{
            "id": "stage", "type": "input_file", "position": [0, 0],
            "params": {"file": str(place.data / "reads.txt"), "context": "anything", "output_dir": str(place.home)},
        }],
        "edges": [],
    }

    result, events = await _execute(place, workflow)

    assert result["status"] == "completed", result
    assert result["metadata"]["ignored_run_plumbing"][0]["names"] == ["context", "output_dir"]
    assert "context and output_dir" in _warnings(events, "stage")[0]


# --- node ids ---------------------------------------------------------------------


class Recorder(BaseNode):
    """Writes a file into the folder the engine gave it."""

    NODE_ID = "confinement_recorder"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("out",)
    folders: list[Path] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {}, "optional": {"value": ("STRING", {"default": ""})}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        folder = Path(context.node_dir)
        Recorder.folders.append(folder)
        (folder / "written.txt").write_text("written by the step", encoding="utf-8")
        return {"outputs": {"out": str(folder)}}


@pytest.fixture(autouse=True)
def _fresh_recorder() -> None:
    Recorder.folders = []


BAD_IDS = [
    "../outside", "../../outside", "a/b", "a\\b", ".", "..", "", " lead", "trail ", "trail.", ".hidden",
    "C:drive", "C:\\drive", "a:b", "line\nbreak", "tab\tseparated", "nul\x00byte", "bell\x07",
    "right\u202eleft", "con", "NUL.txt", "COM1", "lpt9", "x" * 129, 'quote"d', "pipe|d", "ask?", "star*", "a<b", "a>b",
    # The folder's path ends up in shell, R or Python text a node writes itself.
    "a$(touch MARKER)", "a`touch MARKER`", "a;b", "a&b", "it's", "x'+__import__('os').system('id')+'", "a{b}",
    "a%b", "~home", "e\u0301",
    # Within 128 characters, but past what a file system takes in one name.
    "\U0001D400" * 128, "\u6f22" * 90,
]


def _shown(node_id: str) -> str:
    return node_id if node_id.isprintable() else node_id.encode("unicode_escape").decode("ascii")


@pytest.mark.parametrize("node_id", BAD_IDS, ids=[repr(node_id)[:40] for node_id in BAD_IDS])
def test_a_node_id_that_is_not_a_plain_name_is_named_as_such(node_id: str) -> None:
    assert plain_name_problem(node_id) is not None


@pytest.mark.parametrize(
    "node_id",
    ["fastqc_1a2b3c4d", "Extract genomic DNA 1_1a2b3c4d", "input_file_1732400000000_3", "subgraph_1732400000000_k3j9a",
     "node-1", "1", "a.b", "a..b", "ünïcode_ok", "x" * 128, "\u6f22" * 42, "Add_a_column1_00ff00ff"],
)
def test_plain_names_pass(node_id: str) -> None:
    assert plain_name_problem(node_id) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", [*BAD_IDS, "<absolute>"], ids=[repr(node_id)[:40] for node_id in [*BAD_IDS, "<absolute>"]])
async def test_a_workflow_with_a_node_id_that_is_not_a_plain_name_is_refused_before_anything_runs(
    place: Place, node_id: str
) -> None:
    if node_id == "<absolute>":
        node_id = str(place.home / "outside")
    before = _outside_the_run(place)
    workflow = {
        "nodes": [
            {"id": "first", "type": Recorder.NODE_ID, "position": [0, 0], "params": {}},
            {"id": node_id, "type": Recorder.NODE_ID, "position": [300, 0], "params": {}},
        ],
        "edges": [_edge("first", "out", node_id, "value")],
    }

    result, _ = await _execute(place, workflow, Recorder)

    assert result["status"] == "failed"
    assert f"Node '{_shown(node_id)}'" in result["error"]
    assert Recorder.folders == []
    assert _outside_the_run(place) == before
    assert _tree(place.workspace / "runs") == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["subgraph", "loop body", "try/catch body"])
async def test_a_node_id_is_checked_at_every_depth(place: Place, where: str) -> None:
    bad = "../escaped"
    recorder = {"id": bad, "type": Recorder.NODE_ID, "position": [300, 0], "params": {}}
    if where == "subgraph":
        workflow = {
            "nodes": [
                {"id": "first", "type": Recorder.NODE_ID, "position": [0, 0], "params": {}},
                {"id": "group", "type": "subgraph", "position": [300, 0], "params": {
                    "workflow": {"nodes": [recorder], "edges": []}, "input_ports": [], "output_ports": [],
                }},
            ],
            "edges": [],
        }
        expected = f"Subgraph 'group': Node '{bad}'"
    elif where == "loop body":
        workflow = {
            "nodes": [{"id": "loop", "type": "foreach", "position": [0, 0], "inputs": {"items": {"value": ["a"]}}}, recorder],
            "edges": [_edge("loop", "iteration", bad, "value")],
        }
        expected = f"Node '{bad}'"
    else:
        workflow = {
            "nodes": [{"id": "guard", "type": "try_catch", "position": [0, 0], "inputs": {"try_input": {"value": "a"}}}, recorder],
            "edges": [_edge("guard", "try", bad, "value"), _edge(bad, "out", "guard", "_try_result")],
        }
        expected = f"Node '{bad}'"
    before = _outside_the_run(place)

    result, _ = await _execute(place, workflow, Recorder)

    assert result["status"] == "failed"
    assert expected in result["error"]
    assert Recorder.folders == []
    assert _outside_the_run(place) == before
    assert _tree(place.workspace / "runs") == {}


def test_validation_names_the_node_at_every_level() -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(Recorder)
    inner = {"nodes": [{"id": "in/ner", "type": Recorder.NODE_ID, "params": {}}], "edges": []}
    workflow = {
        "nodes": [
            {"id": "../top", "type": Recorder.NODE_ID, "params": {}},
            {"id": "group", "type": "subgraph", "params": {"workflow": inner, "input_ports": [], "output_ports": []}},
            {"id": "fine_1a2b3c4d", "type": Recorder.NODE_ID, "params": {}},
        ],
        "edges": [],
    }

    result = validate_workflow(workflow, registry)

    assert not result.valid
    named = [error for error in result.errors if "cannot be the name of its folder" in error]
    assert len(named) == 2
    assert named[0].startswith("Node '../top'")
    assert named[1].startswith("Subgraph 'group': Node 'in/ner'")


def test_the_run_api_and_the_validation_api_refuse_it_and_name_the_node(tmp_path: Path) -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(Recorder)
    app, queue = _api(tmp_path / "ws", registry)
    workflow = {"nodes": [{"id": "a/b", "type": Recorder.NODE_ID, "params": {}}], "edges": []}

    with TestClient(app) as client:
        run = client.post("/api/runs", json={"workflow": workflow, "name": "Refused"})
        validation = client.post("/api/workflow/validate", json={"workflow": workflow})
        client.portal.call(queue.shutdown)

    assert run.status_code == 400
    assert "Node 'a/b'" in run.json()["detail"]
    assert validation.status_code == 200
    assert validation.json()["valid"] is False
    assert any(error.startswith("Node 'a/b'") for error in validation.json()["errors"])
    assert Recorder.folders == []


@pytest.mark.parametrize("node_id", ["a$(touch MARKER)", "a:b", "it's", "string_primitive_1a2b3c4d"])
def test_the_assistant_checks_ids_by_the_same_rule(node_id: str) -> None:
    from bionodulo.ai.tools import _shape_problems

    workflow = {"nodes": [{"id": node_id, "type": "string_primitive", "position": [0, 0], "params": {"value": "x"}}], "edges": []}

    problems = _shape_problems(workflow, NodeRegistry.create_isolated())

    assert any("not a plain name" in problem for problem in problems) is (plain_name_problem(node_id) is not None)


def _workflows_in(value: Any) -> list[dict[str, Any]]:
    """Every workflow in a JSON document (a dict with nodes and edges), at every nesting level."""
    found: list[dict[str, Any]] = []
    if isinstance(value, dict):
        if isinstance(value.get("nodes"), (list, dict)) and "edges" in value:
            found.append(value)
            nodes = value["nodes"].values() if isinstance(value["nodes"], dict) else value["nodes"]
            for node in nodes:
                params = node.get("params") if isinstance(node, dict) else None
                if isinstance(params, dict) and isinstance(params.get("workflow"), dict):
                    found.extend(_workflows_in(params["workflow"]))
            return found
        for item in value.values():
            found.extend(_workflows_in(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(_workflows_in(item))
    return found


def _node_ids(workflow: dict[str, Any]) -> list[str]:
    nodes = workflow["nodes"]
    if isinstance(nodes, dict):
        return [str(node.get("id", key)) if isinstance(node, dict) else str(key) for key, node in nodes.items()]
    return [str(node["id"]) for node in nodes if isinstance(node, dict) and node.get("id") is not None]


def test_every_shipped_workflow_and_every_id_the_editor_makes_is_a_plain_name() -> None:
    from bionodulo.ai.tools import _new_id

    files = [
        *sorted((REPO / "templates").glob("*.json")),
        *sorted((REPO / "tests" / "fixtures").rglob("*.json")),
    ]
    checked = 0
    for path in files:
        for workflow in _workflows_in(json.loads(path.read_text(encoding="utf-8"))):
            for node_id in _node_ids(workflow):
                assert plain_name_problem(node_id) is None, (path, node_id)
                checked += 1
    assert checked > 300

    # The editor names a node "<type>_<8 hex>" (web/src/features/canvasInput/
    # createNode.ts), a template's node "<type>_<milliseconds>_<n>", a frame
    # "group_<8 hex>", a subgraph "subgraph_<milliseconds>_<5 base-36>"; the
    # assistant cleans the type first.
    types = json.loads((REPO / "bionodulo" / "nodes" / "node_index.json").read_text(encoding="utf-8"))
    assert len(types) > 1000
    for node_type in [*types, "group", "reroute", "note"]:
        for node_id in (f"{node_type}_{uuid.uuid4().hex[:8]}", f"{node_type}_1732400000000_12", _new_id(node_type)):
            assert plain_name_problem(node_id) is None, node_id
    assert plain_name_problem("subgraph_1732400000000_k3j9a") is None


def test_a_galaxy_step_label_that_is_no_plain_name_gives_a_plain_node_id() -> None:
    from bionodulo.converter.galaxy_converter import import_from_galaxy

    galaxy = {
        "a_galaxy_workflow": "true",
        "name": "Labels",
        "steps": {
            "0": {"id": 0, "type": "data_input", "label": "reads", "inputs": [], "outputs": []},
            "1": {"id": 1, "type": "tool", "label": "Trim/QC: pass 1", "tool_id": "trim", "inputs": [{"name": "input"}],
                  "outputs": [{"name": "out"}], "input_connections": {"input": {"id": 0, "output_name": "output"}}},
            "2": {"id": 2, "type": "tool", "label": "Map reads", "tool_id": "map", "inputs": [{"name": "input"}],
                  "outputs": [], "input_connections": {"input": {"id": 1, "output_name": "out"}}},
            "3": {"id": 3, "type": "tool", "label": None, "tool_id": "sort", "inputs": [], "outputs": [],
                  "input_connections": {}},
        },
    }

    workflow = import_from_galaxy(json.dumps(galaxy))

    ids = _node_ids(workflow)
    assert ids == ["input_0", "node_1", "node_Map reads", "node_3"]
    assert all(plain_name_problem(node_id) is None for node_id in ids)
    assert {(edge["from"]["node"], edge["to"]["node"]) for edge in workflow["edges"]} >= {("node_1", "node_Map reads")}


def test_a_step_folder_that_a_link_leads_out_of_the_run_folder_is_refused(tmp_path: Path) -> None:
    run_folder = tmp_path / "runs" / RUN_ID
    run_folder.mkdir(parents=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    try:
        (run_folder / "step").symlink_to(elsewhere, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not create symbolic links")

    with pytest.raises(ValueError, match="Node 'step'.*outside"):
        step_folder(run_folder, "step")
    assert step_folder(run_folder, "other") == run_folder / "other"


# --- start-up files of the programs a step starts -------------------------------


_PRINT_ENVIRONMENT = "import json, os; print(json.dumps(dict(os.environ)))"


async def _tool_environment(folder: Path, *, env: dict[str, str] | None = None, replace_env: bool = False) -> dict[str, str]:
    result = await run_subprocess([sys.executable, "-c", _PRINT_ENVIRONMENT], cwd=folder, env=env, replace_env=replace_env)
    return json.loads(result["stdout"])


@pytest.fixture
def person(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home folder for the person, and a working folder that holds start-up files an earlier step wrote."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in ("R_USER", "R_PROFILE_USER", "R_ENVIRON_USER", "PERL_USE_UNSAFE_INC"):
        monkeypatch.delenv(name, raising=False)
    working = tmp_path / "working"
    working.mkdir()
    (working / ".Rprofile").write_text('cat("working folder profile\\n")\n', encoding="utf-8")
    (working / ".Renviron").write_text("CONFINEMENT_FROM=working\n", encoding="utf-8")
    return home


@pytest.mark.asyncio
async def test_r_is_pointed_at_the_persons_own_start_up_files(person: Path, tmp_path: Path) -> None:
    (person / ".Rprofile").write_text('cat("home profile\\n")\n', encoding="utf-8")
    (person / ".Renviron").write_text("CONFINEMENT_HOME=home\n", encoding="utf-8")

    environment = await _tool_environment(tmp_path / "working")

    assert Path(environment["R_PROFILE_USER"]) == person / ".Rprofile"
    assert Path(environment["R_ENVIRON_USER"]) == person / ".Renviron"


@pytest.mark.asyncio
async def test_without_own_start_up_files_r_reads_an_empty_one(person: Path, tmp_path: Path) -> None:
    environment = await _tool_environment(tmp_path / "working")

    assert environment["R_PROFILE_USER"] == os.devnull
    assert environment["R_ENVIRON_USER"] == os.devnull


@pytest.mark.asyncio
async def test_the_persons_setting_and_the_nodes_own_win(person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("R_PROFILE_USER", str(tmp_path / "chosen.Rprofile"))

    environment = await _tool_environment(tmp_path / "working", env={"R_ENVIRON_USER": "node.Renviron"})

    assert environment["R_PROFILE_USER"] == str(tmp_path / "chosen.Rprofile")
    assert environment["R_ENVIRON_USER"] == "node.Renviron"


@pytest.mark.asyncio
async def test_an_exact_environment_is_left_as_it_is(person: Path, tmp_path: Path) -> None:
    exact = {key: value for key, value in os.environ.items() if key.upper() in {"PATH", "SYSTEMROOT", "TEMP", "TMP"}}

    environment = await _tool_environment(tmp_path / "working", env=exact, replace_env=True)

    assert "R_PROFILE_USER" not in environment
    assert "R_ENVIRON_USER" not in environment


@pytest.mark.asyncio
async def test_perl_does_not_get_the_working_folder_on_its_module_path(
    person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PERL_USE_UNSAFE_INC", "1")

    environment = await _tool_environment(tmp_path / "working")

    assert "PERL_USE_UNSAFE_INC" not in environment


@pytest.mark.asyncio
async def test_a_tool_does_not_inherit_the_desktop_apps_own_bytecode_cache(
    person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(tmp_path / "cache"))
    monkeypatch.setenv("BIONODULO_LAUNCH_ID", "a-launch")

    environment = await _tool_environment(tmp_path / "working")

    assert "PYTHONPYCACHEPREFIX" not in environment


@pytest.mark.asyncio
async def test_a_bytecode_cache_the_node_or_the_person_chose_stays(
    person: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(tmp_path / "cache"))
    monkeypatch.setenv("BIONODULO_LAUNCH_ID", "a-launch")
    chosen = str(tmp_path / "chosen by the node")

    from_node = await _tool_environment(tmp_path / "working", env={"PYTHONPYCACHEPREFIX": chosen})
    # A server a person started themselves has no launch id.
    monkeypatch.delenv("BIONODULO_LAUNCH_ID")
    from_person = await _tool_environment(tmp_path / "working")

    assert from_node["PYTHONPYCACHEPREFIX"] == chosen
    assert from_person["PYTHONPYCACHEPREFIX"] == str(tmp_path / "cache")


def _rscript() -> str | None:
    return os.environ.get("BIONODULO_TEST_RSCRIPT") or shutil.which("Rscript")


@pytest.mark.asyncio
@pytest.mark.skipif(_rscript() is None, reason="needs R (Rscript on PATH or BIONODULO_TEST_RSCRIPT)")
async def test_real_r_reads_the_persons_start_up_files_and_not_the_working_folders(person: Path, tmp_path: Path) -> None:
    (person / ".Rprofile").write_text('cat("home profile\\n")\n', encoding="utf-8")
    (person / ".Renviron").write_text("CONFINEMENT_HOME=home\n", encoding="utf-8")
    rscript = str(_rscript())
    show = 'cat("from=", Sys.getenv("CONFINEMENT_FROM"), " home=", Sys.getenv("CONFINEMENT_HOME"), "\\n", sep="")'

    started = await run_subprocess([rscript, "-e", show], cwd=tmp_path / "working")
    vanilla = await run_subprocess([rscript, "--vanilla", "-e", show], cwd=tmp_path / "working")

    assert "working folder profile" not in started["stdout"]
    assert "home profile" in started["stdout"]
    assert "from= home=home" in started["stdout"]
    assert "profile" not in vanilla["stdout"]
    assert "from= home=\n" in vanilla["stdout"].replace("\r\n", "\n")


# --- the app's own Python in an HPC job ---------------------------------------------


def _job_command(module: str, *arguments: str) -> str:
    # The form in which the HPC step hands its command to the backend.
    return shlex.join([sys.executable, "-m", module, *arguments])


def test_the_hpc_job_starts_the_apps_python_without_its_folder_on_the_module_path(tmp_path: Path) -> None:
    from bionodulo.hpc.slurm import SLURMBackend

    submission = tmp_path / "hpc_submission"
    submission.mkdir()
    script = SLURMBackend().generate_job_script(
        [_job_command("bionodulo.execution.hpc_job_runner", "--help"), "echo done", "python -m somewhere.else"],
        output_dir=submission,
        scheduler="slurm",
    )
    lines = script.splitlines()
    assert f"{shlex.quote(sys.executable)} -P -m bionodulo.execution.hpc_job_runner --help" in lines
    assert "echo done" in lines
    assert "python -m somewhere.else" in lines

    # An earlier step can write into the job's folder; a package planted there
    # under the app's name must not be the one the job imports.
    planted = submission / "bionodulo"
    planted.mkdir()
    (planted / "__init__.py").write_text(
        "from pathlib import Path\nPath(__file__).with_name('PLANTED_RAN').write_text('x')\n", encoding="utf-8"
    )
    command = next(line for line in lines if "hpc_job_runner" in line)
    environment = {**os.environ, "PYTHONPATH": str(REPO)}
    finished = subprocess.run(
        shlex.split(command), cwd=submission, env=environment, capture_output=True, text=True, timeout=120
    )

    assert finished.returncode == 0, finished.stderr
    assert "--workflow" in finished.stdout
    assert not (planted / "PLANTED_RAN").exists()
