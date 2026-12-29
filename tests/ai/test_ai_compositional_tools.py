"""Unit tests for the AI assistant's compositional tools.

Covers add_group, add_note, save_as_template, extract_subgraph,
add_subgraph_instance, get_run_events, and list_flow_control_nodes using the
same ToolContext + execute_tool pattern as tests/ai/test_ai_tools.py.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import bionodulo.ai.tools as tools_module
from bionodulo.ai.assistant import _truncate_tool_payload
from bionodulo.ai.tools import ToolContext, execute_tool, get_tool
from bionodulo.workflow.validation import validate_workflow


class _SrcNode:
    NODE_ID = "src"
    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}


class _StepNode:
    NODE_ID = "step"
    RETURN_NAMES = ("out",)
    RETURN_TYPES = ("ANY",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        # The default keeps inner subgraph workflows valid even when a required
        # input arrives through a parent-mapped port rather than an inner edge.
        return {"required": {"data": ("ANY", {"default": None})}, "optional": {}, "hidden": {}}


class _Registry:
    """Registry usable by both the tools (object_info) and the validator (get)."""

    def get(self, node_type: str) -> Any:
        return {"src": _SrcNode, "step": _StepNode}.get(node_type)

    def object_info(self, node_type: str | None = None) -> Any:
        data = {
            "src": {
                "display_name": "Source",
                "category": "Test",
                "description": "Emits a value",
                "input_types": {"required": {}, "optional": {}},
                "return_types": ["ANY"],
                "return_names": ["out"],
            },
            "step": {
                "display_name": "Step",
                "category": "Test",
                "description": "Processes a value",
                "input_types": {"required": {"data": {"type": "ANY"}}, "optional": {}},
                "return_types": ["ANY"],
                "return_names": ["out"],
            },
        }
        return data if node_type is None else data.get(node_type)


def _fresh_ctx() -> ToolContext:
    return ToolContext(
        workflow={"id": "wf-compose", "nodes": [], "edges": []},
        workflow_id="wf-compose",
        registry=_Registry(),
    )


def _pipeline_ctx() -> ToolContext:
    """src -> a -> b -> sink built through the add_node/add_edge tools."""
    ctx = _fresh_ctx()
    execute_tool("add_node", {"node_type": "src", "position": [0, 0]}, ctx)
    execute_tool("add_node", {"node_type": "step", "position": [200, 0]}, ctx)
    execute_tool("add_node", {"node_type": "step", "position": [400, 0]}, ctx)
    execute_tool("add_node", {"node_type": "step", "position": [600, 0]}, ctx)
    ids = [node["id"] for node in ctx.workflow["nodes"]]
    src, a, b, sink = ids
    for from_node, to_node in ((src, a), (a, b), (b, sink)):
        result = execute_tool(
            "add_edge",
            {"from_node": from_node, "from_output": "out", "to_node": to_node, "to_input": "data"},
            ctx,
        )
        assert result["status"] == "ok", result
    return ctx


# --- add_group ---------------------------------------------------------------


def test_add_group_draws_a_frame_node_that_holds_the_nodes() -> None:
    ctx = _fresh_ctx()
    execute_tool("add_node", {"node_type": "src", "position": [100, 100]}, ctx)
    execute_tool("add_node", {"node_type": "step", "position": [300, 260]}, ctx)
    execute_tool("add_node", {"node_type": "step", "position": [900, 900]}, ctx)
    ids = [node["id"] for node in ctx.workflow["nodes"]]

    result = execute_tool("add_group", {"name": "QC", "node_ids": ids[:2]}, ctx)

    assert result["status"] == "ok", result
    frame = result["result"]["added_group"]
    assert frame["type"] == "group"
    assert frame["params"] == {}
    # The nodes' boxes (220 x 120 without a size of their own) with the canvas's
    # 30 px around them and 26 px more above for the title.
    assert frame["position"] == [70, 44]
    assert frame["ui"] == {"title": "QC", "color": "#6366f1", "width": 480, "height": 366}
    # The frame comes before the nodes it holds; the list of older editors is not written.
    nodes = ctx.workflow["nodes"]
    assert nodes[0] == frame
    assert [node.get("parentId") for node in nodes[1:]] == [frame["id"], frame["id"], None]
    assert "groups" not in ctx.workflow


def test_workflow_summary_counts_frames_as_groups() -> None:
    ctx = _fresh_ctx()
    execute_tool("add_node", {"node_type": "src", "position": [0, 0]}, ctx)
    execute_tool("add_group", {"name": "QC", "node_ids": [ctx.workflow["nodes"][0]["id"]]}, ctx)

    summary = execute_tool("get_workflow_summary", {}, ctx)["result"]

    assert summary["group_count"] == 1


def test_add_group_honors_position_and_color_overrides() -> None:
    ctx = _fresh_ctx()
    execute_tool("add_node", {"node_type": "src", "position": [0, 0]}, ctx)
    ids = [ctx.workflow["nodes"][0]["id"]]

    result = execute_tool(
        "add_group",
        {"name": "Custom", "node_ids": ids, "position": [-100, -120], "color": "#ff0000"},
        ctx,
    )

    assert result["status"] == "ok"
    frame = result["result"]["added_group"]
    assert frame["position"] == [-100, -120]
    # Still reaching the right and bottom edges of the node it holds (220 x 120), with the padding.
    assert frame["ui"] == {"title": "Custom", "color": "#ff0000", "width": 350, "height": 270}


def _two_nodes_ctx() -> tuple[ToolContext, list[str]]:
    ctx = _fresh_ctx()
    execute_tool("add_node", {"node_type": "src", "position": [0, 0]}, ctx)
    execute_tool("add_node", {"node_type": "step", "position": [400, 0]}, ctx)
    return ctx, [node["id"] for node in ctx.workflow["nodes"]]


def _holds(frame: dict[str, Any], node: dict[str, Any]) -> bool:
    left, top = frame["position"]
    right, bottom = left + frame["ui"]["width"], top + frame["ui"]["height"]
    x, y = tools_module._node_position(node)
    width, height = tools_module._node_size(node)
    return left <= x and top <= y and x + width <= right and y + height <= bottom


@pytest.mark.parametrize("position", [[1000, 1000], [200, -60], [100, 50]])
def test_add_group_at_a_position_inside_or_past_its_nodes_still_holds_them(position: list[int]) -> None:
    ctx, ids = _two_nodes_ctx()

    result = execute_tool("add_group", {"name": "QC", "node_ids": ids, "position": position}, ctx)

    assert result["status"] == "ok", result
    frame = result["result"]["added_group"]
    members = [node for node in ctx.workflow["nodes"] if node["id"] in ids]
    assert [node["parentId"] for node in members] == [frame["id"], frame["id"]]
    assert all(_holds(frame, node) for node in members)


def test_add_group_at_a_position_above_and_left_of_its_nodes_starts_there() -> None:
    ctx, ids = _two_nodes_ctx()

    result = execute_tool("add_group", {"name": "QC", "node_ids": ids, "position": [-200, -300]}, ctx)

    frame = result["result"]["added_group"]
    assert frame["position"] == [-200, -300]
    members = [node for node in ctx.workflow["nodes"] if node["id"] in ids]
    assert all(_holds(frame, node) for node in members)
    # Out to the nodes' right and bottom edges with the padding, and no further.
    assert frame["position"][0] + frame["ui"]["width"] == 400 + 220 + 30
    assert frame["position"][1] + frame["ui"]["height"] == 120 + 30


def test_add_group_rejects_unknown_node_ids_and_frames() -> None:
    ctx = _fresh_ctx()

    result = execute_tool("add_group", {"name": "Bad", "node_ids": ["ghost"]}, ctx)

    assert result["status"] == "error"
    assert "ghost" in result["error"]
    assert ctx.workflow["nodes"] == []

    execute_tool("add_node", {"node_type": "src", "position": [0, 0]}, ctx)
    first = execute_tool("add_group", {"name": "Outer", "node_ids": [ctx.workflow["nodes"][0]["id"]]}, ctx)
    frame_id = first["result"]["added_group"]["id"]
    nested = execute_tool("add_group", {"name": "Nested", "node_ids": [frame_id]}, ctx)
    assert nested["status"] == "error"
    assert frame_id in nested["error"]


# --- add_note ----------------------------------------------------------------


def test_add_note_creates_visual_note_node() -> None:
    ctx = _fresh_ctx()

    result = execute_tool("add_note", {"text": "Line one\nLine two"}, ctx)

    assert result["status"] == "ok", result
    node = result["result"]["added_node"]
    assert node["type"] == "note"
    assert node["id"].startswith("note_")
    assert node["params"]["text"] == "Line one\nLine two"
    assert len(node["position"]) == 2
    assert ctx.workflow["nodes"] == [node]


def test_add_note_rejects_empty_text_and_honors_position() -> None:
    ctx = _fresh_ctx()

    empty = execute_tool("add_note", {"text": "   "}, ctx)
    assert empty["status"] == "error"

    placed = execute_tool("add_note", {"text": "hi", "position": [5, 6]}, ctx)
    assert placed["status"] == "ok"
    assert placed["result"]["added_node"]["position"] == [5, 6]


# --- save_as_template ----------------------------------------------------------


def test_save_as_template_writes_loadable_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)
    drafted = _pipeline_ctx()
    execute_tool("add_note", {"text": "pipeline notes"}, drafted)
    execute_tool("add_group", {"name": "Steps", "node_ids": [drafted.workflow["nodes"][1]["id"]]}, drafted)
    # A template is saved from the applied workflow: the user applied the
    # drafted pipeline, and the next request brings it.
    ctx = ToolContext(workflow=drafted.workflow, workflow_id="wf-compose", registry=_Registry())

    result = execute_tool(
        "save_as_template",
        {"name": "My Pipeline", "description": "demo", "tags": ["qc", "demo"]},
        ctx,
    )

    assert result["status"] == "ok", result
    path = tmp_path / "my_pipeline.json"
    assert path.is_file()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["version"] == "2.0"
    assert saved["app"] == "bionodulo"
    assert saved["name"] == "My Pipeline"
    assert saved["description"] == "demo"
    assert saved["category"] == "Custom"
    assert saved["tags"] == ["qc", "demo"]
    assert "id" not in saved  # every load gets a fresh workflow id
    assert len(saved["nodes"]) == 6  # 4 pipeline nodes, the note and the frame
    assert result["result"]["group_count"] == 1
    # The frame is a node; the list stays, empty, for desktop builds that cannot open a file without it.
    assert saved["groups"] == []
    assert isinstance(saved["outputs"], dict)

    # The saved template round-trips through load_template.
    loaded = execute_tool("load_template", {"template_name": "my_pipeline"}, ctx)
    assert loaded["status"] == "ok"
    assert loaded["result"]["template"] == "my_pipeline"


def test_save_as_template_rejects_empty_name(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)
    ctx = _fresh_ctx()

    result = execute_tool("save_as_template", {"name": "  ", "description": "x"}, ctx)

    assert result["status"] == "error"
    assert list(tmp_path.glob("*.json")) == []


# --- extract_subgraph ----------------------------------------------------------


def test_extract_subgraph_from_pipeline_produces_valid_subgraph_node() -> None:
    ctx = _pipeline_ctx()
    src, a, b, sink = [node["id"] for node in ctx.workflow["nodes"]]

    result = execute_tool("extract_subgraph", {"node_ids": [a, b], "name": "Middle"}, ctx)

    assert result["status"] == "ok", result
    subgraph = result["result"]["subgraph_node"]
    assert subgraph["type"] == "subgraph"
    assert subgraph["ui"]["title"] == "Middle"

    # Crossing edges became ports named in__<node>__<slot> / out__<node>__<slot>.
    in_ports = result["result"]["input_ports"]
    out_ports = result["result"]["output_ports"]
    assert [p["name"] for p in in_ports] == [f"in__{a}__data"]
    assert in_ports[0]["innerNodeId"] == a
    assert in_ports[0]["innerSlot"] == "data"
    assert [p["name"] for p in out_ports] == [f"out__{b}__out"]
    assert subgraph["params"]["input_ports"] == in_ports
    assert subgraph["params"]["output_ports"] == out_ports

    # The embedded workflow carries the selected nodes and the inner edge only.
    inner = subgraph["params"]["workflow"]
    assert [n["id"] for n in inner["nodes"]] == [a, b]
    assert len(inner["edges"]) == 1
    assert inner["name"] == "Middle"
    assert inner["version"] == "2.0"

    # Parent: selection replaced by the subgraph node, external edges rewired.
    parent_ids = {n["id"] for n in ctx.workflow["nodes"]}
    assert parent_ids == {src, sink, subgraph["id"]}
    assert len(ctx.workflow["edges"]) == 2
    into_sub = next(e for e in ctx.workflow["edges"] if e["to"]["node"] == subgraph["id"])
    out_of_sub = next(e for e in ctx.workflow["edges"] if e["from"]["node"] == subgraph["id"])
    assert into_sub["from"]["node"] == src
    assert into_sub["to"]["input"] == f"in__{a}__data"
    assert out_of_sub["to"]["node"] == sink
    assert out_of_sub["from"]["output"] == f"out__{b}__out"

    # The rewritten parent graph still validates (ports declared, inner too).
    validation = validate_workflow(ctx.workflow, _Registry())
    assert validation.valid, validation.errors


def test_extract_subgraph_gives_every_link_into_a_gathering_input_a_port_of_its_own() -> None:
    class _Gather:
        RETURN_TYPES = ("ANY",)
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {},
                "optional": {"files": ("ANY", {"multiple": True}), "one": ("ANY", {})},
                "hidden": {},
            }

    class _WithGather(_Registry):
        def get(self, node_type: str) -> Any:
            return _Gather if node_type == "gather" else super().get(node_type)

    def link(source: str, target: str, slot: str, **more: Any) -> dict[str, Any]:
        return {"id": f"{source}-{target}-{slot}", "from": {"node": source, "output": "out"},
                "to": {"node": target, "input": slot}, **more}

    nodes = [{"id": node_id, "type": "src", "params": {}, "position": [0, 0]} for node_id in ("a", "b", "c")]
    nodes += [{"id": node_id, "type": "gather", "params": {}, "position": [300, 0]} for node_id in ("report", "later")]
    edges = [link("b", "report", "files", order=0), link("a", "report", "files", order=1), link("c", "report", "files", order=2),
             # Two branches into an input for one value share a port: the last that carries a value counts.
             link("a", "report", "one"), link("b", "report", "one"),
             # A link that leaves the selection keeps its place among the links of its input.
             link("a", "later", "files", order=4), link("c", "later", "files", order=5)]
    ctx = ToolContext(workflow={"id": "wf", "nodes": nodes, "edges": edges}, workflow_id="wf", registry=_WithGather())

    result = execute_tool("extract_subgraph", {"node_ids": ["report", "c"], "name": "Report"}, ctx)

    assert result["status"] == "ok", result
    ports = result["result"]["input_ports"]
    assert [(port["name"], port["innerSlot"]) for port in ports] == [
        ("in__report__files", "files"), ("in__report__files_2", "files"), ("in__report__one", "one"),
    ]
    subgraph = result["result"]["subgraph_node"]["id"]
    into = [(edge["from"]["node"], edge["to"]["input"]) for edge in ctx.workflow["edges"] if edge["to"]["node"] == subgraph]
    assert into == [
        ("b", "in__report__files"), ("a", "in__report__files_2"), ("a", "in__report__one"), ("b", "in__report__one"),
    ]
    assert [edge.get("order") for edge in ctx.workflow["edges"] if edge["to"]["node"] == "later"] == [4, 5]


def test_extract_subgraph_takes_a_frame_along_with_its_nodes() -> None:
    ctx = _pipeline_ctx()
    src, a, b, sink = [node["id"] for node in ctx.workflow["nodes"]]
    middle = execute_tool("add_group", {"name": "Middle", "node_ids": [a, b]}, ctx)["result"]["added_group"]["id"]
    side = execute_tool("add_group", {"name": "Side", "node_ids": [src]}, ctx)["result"]["added_group"]["id"]

    result = execute_tool("extract_subgraph", {"node_ids": [middle, a, b], "name": "Middle"}, ctx)

    assert result["status"] == "ok"
    inner = result["result"]["subgraph_node"]["params"]["workflow"]
    assert "groups" not in inner
    parents = {node["id"]: node.get("parentId") for node in inner["nodes"]}
    assert parents == {middle: None, a: middle, b: middle}
    outer = {node["id"]: node.get("parentId") for node in ctx.workflow["nodes"]}
    assert outer[src] == side and outer[sink] is None and middle not in outer
    assert "groups" not in ctx.workflow


def test_extract_subgraph_takes_nodes_out_of_a_frame_that_stays() -> None:
    ctx = _pipeline_ctx()
    _src, a, b, _sink = [node["id"] for node in ctx.workflow["nodes"]]
    middle = execute_tool("add_group", {"name": "Middle", "node_ids": [a, b]}, ctx)["result"]["added_group"]["id"]

    result = execute_tool("extract_subgraph", {"node_ids": [a], "name": "Just a"}, ctx)

    assert result["status"] == "ok"
    inner = result["result"]["subgraph_node"]["params"]["workflow"]
    assert "parentId" not in inner["nodes"][0]
    assert next(node for node in ctx.workflow["nodes"] if node["id"] == b)["parentId"] == middle


def test_extract_subgraph_rejects_unknown_nodes() -> None:
    ctx = _fresh_ctx()

    result = execute_tool("extract_subgraph", {"node_ids": ["ghost"], "name": "X"}, ctx)

    assert result["status"] == "error"
    assert "ghost" in result["error"]


# --- add_subgraph_instance ------------------------------------------------------


def test_add_subgraph_instance_loads_and_wraps_saved_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)

    step_meta = _Registry().object_info("step")
    template_wf = {
        "version": "2.0",
        "app": "bionodulo",
        "name": "Mini Template",
        "description": "one step",
        "nodes": [
            {
                "id": "n2",
                "type": "step",
                "position": [0, 0],
                "params": {},
                "node_info": step_meta,
            }
        ],
        "edges": [],
        "groups": [],
        "outputs": {"o": "n2"},
    }
    (tmp_path / "mini_template.json").write_text(json.dumps(template_wf), encoding="utf-8")

    ctx = _fresh_ctx()
    result = execute_tool("add_subgraph_instance", {"template_name": "mini_template", "position": [7, 8]}, ctx)

    assert result["status"] == "ok", result
    node = result["result"]["added_node"]
    assert node["type"] == "subgraph"
    assert node["position"] == [7, 8]
    assert node["params"]["workflow"]["name"] == "Mini Template"
    assert node["params"]["workflow"]["nodes"][0]["id"] == "n2"

    params = node["params"]
    # Output ports from the template's exposed outputs map.
    assert [p["name"] for p in params["output_ports"]] == ["out__n2__o"]
    assert params["output_ports"][0]["innerNodeId"] == "n2"
    assert params["output_ports"][0]["innerSlot"] == "default"
    # Input ports from the template's unconnected required inputs.
    assert [p["name"] for p in params["input_ports"]] == ["in__n2__data"]
    assert node["node_info"]["return_names"] == ["out__n2__o"]
    assert ctx.workflow["nodes"] == [node]


def test_add_subgraph_instance_falls_back_to_sink_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)
    meta = _Registry().object_info
    template_wf = {
        "version": "2.0",
        "app": "bionodulo",
        "name": "Chain",
        "nodes": [
            {"id": "c1", "type": "src", "position": [0, 0], "params": {}, "node_info": meta("src")},
            {"id": "c2", "type": "step", "position": [1, 0], "params": {}, "node_info": meta("step")},
        ],
        "edges": [{"id": "e1", "from": {"node": "c1", "output": "out"}, "to": {"node": "c2", "input": "data"}}],
        "groups": [],
        "outputs": {},
    }
    (tmp_path / "chain_template.json").write_text(json.dumps(template_wf), encoding="utf-8")

    ctx = _fresh_ctx()
    result = execute_tool("add_subgraph_instance", {"template_name": "chain_template"}, ctx)

    assert result["status"] == "ok", result
    node = result["result"]["added_node"]
    # No declared outputs: the sink node's outputs are exposed instead.
    assert [p["name"] for p in node["params"]["output_ports"]] == ["out__c2__out"]
    # c2's required input is connected inside the template, so no input ports.
    assert node["params"]["input_ports"] == []


def test_add_subgraph_instance_reports_missing_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)
    ctx = _fresh_ctx()

    result = execute_tool("add_subgraph_instance", {"template_name": "nope"}, ctx)

    assert result["status"] == "error"
    assert "nope" in result["error"]


# --- get_run_events ------------------------------------------------------------


def test_get_run_events_formats_timeline_and_honors_limit() -> None:
    calls: dict[str, Any] = {}
    events = [
        {"run_id": "r1", "seq": 1, "ts": 1.0, "type": "queue_submit", "payload": {"status": "pending"}},
        {"run_id": "r1", "seq": 2, "ts": 2.0, "type": "node_complete", "payload": {"node": "n1"}},
    ]

    def fake_get_events(run_id: str, limit: int = 50) -> list[dict[str, Any]]:
        calls["run_id"] = run_id
        calls["limit"] = limit
        return events

    ctx = ToolContext(workflow={}, run_queue=SimpleNamespace(get_run_events=fake_get_events))

    result = execute_tool("get_run_events", {"run_id": "r1", "limit": 10}, ctx)

    assert result["status"] == "ok", result
    assert calls == {"run_id": "r1", "limit": 1000}
    payload = result["result"]
    assert payload["count"] == 2
    assert payload["events"] == events
    assert payload["timeline"][0] == "#1 [queue_submit] {\"status\": \"pending\"}"
    assert payload["timeline"][1].startswith("#2 [node_complete]")


def _own_events(first_seq: int, count: int) -> list[dict[str, Any]]:
    types = ["queue_submit", "queue_start"] + ["node_start", "node_finished"] * count
    return [
        {"run_id": "r1", "seq": first_seq + index, "ts": 1.0, "type": types[index],
         "payload": {"node_id": f"n{index}", "node_type": "fastqc", "scope": "outer"}}
        for index in range(count)
    ]


def _loop_events(first_seq: int, count: int) -> list[dict[str, Any]]:
    """What a For Each with one body step stores, two events per pass."""
    return [
        {"run_id": "r1", "seq": first_seq + index, "ts": 1798000000.1234567,
         "type": "node_finished" if index % 2 else "node_start",
         "payload": {"node_id": "align", "node_type": "bwa_mem", **({"attempts": 1} if index % 2 else {}),
                     "scope": "loop_body", "loop_parent": "loop", "iteration": index // 2 + 1,
                     "scoped_id": f"loop@{index // 2 + 1:04d}/align"}}
        for index in range(count)
    ]


def _read_events(events: list[dict[str, Any]], **arguments: Any) -> dict[str, Any]:
    queue = SimpleNamespace(get_run_events=lambda _run_id, limit: events[-limit:])
    result = execute_tool("get_run_events", {"run_id": "r1", **arguments}, ToolContext(workflow={}, run_queue=queue))
    assert result["status"] == "ok", result
    return result["result"]


@pytest.mark.parametrize(
    ("own", "inside", "limit", "expected"),
    [
        (8, 500, 50, [*range(1, 9), *range(467, 509)]),
        (100, 500, 50, [*range(1, 13), *range(88, 101), *range(576, 601)]),
        (100, 5, 50, [*range(1, 23), *range(78, 101), *range(101, 106)]),
        (80, 0, 10, [*range(71, 81)]),
        (0, 80, 10, [*range(71, 81)]),
        (8, 500, 1, [8]),
        (8, 500, 2, [8, 508]),
        (8, 20, 50, [*range(1, 29)]),
    ],
)
def test_get_run_events_keeps_the_beginning_of_a_run_with_a_loop(
    own: int, inside: int, limit: int, expected: list[int]
) -> None:
    answer = _read_events([*_own_events(1, own), *_loop_events(own + 1, inside)], limit=limit)

    assert [event["seq"] for event in answer["events"]] == expected
    assert answer["count"] == len(answer["timeline"]) == len(expected)
    assert answer["left_out"] == own + inside - len(expected)


def test_get_run_events_is_in_order_when_the_run_went_on_after_the_loop() -> None:
    events = [*_own_events(1, 6), *_loop_events(7, 500), *_own_events(507, 4)]

    seqs = [event["seq"] for event in _read_events(events)["events"]]

    assert seqs == [*range(1, 7), *range(467, 507), *range(507, 511)]


def test_the_model_still_reads_how_a_run_with_a_long_loop_began() -> None:
    """The answer is cut before the model reads it, so what comes first in it counts."""
    answer = _read_events([*_own_events(1, 8), *_loop_events(9, 500)])
    whole = json.dumps({"status": "ok", "result": answer}, default=str)

    cut = _truncate_tool_payload(whole)

    assert len(cut) < len(whole)
    assert '"left_out": 458' in cut
    for line in answer["timeline"][:8]:
        assert json.dumps(line) in cut


def test_get_run_events_handles_missing_store_and_queue() -> None:
    no_attr = ToolContext(workflow={}, run_queue=SimpleNamespace())
    assert execute_tool("get_run_events", {"run_id": "r1"}, no_attr)["status"] == "error"

    def returns_none(run_id: str, limit: int = 50) -> None:
        return None

    no_store = ToolContext(workflow={}, run_queue=SimpleNamespace(get_run_events=returns_none))
    result = execute_tool("get_run_events", {"run_id": "r1"}, no_store)
    assert result["status"] == "error"
    assert "store" in result["error"]


# --- list_flow_control_nodes -----------------------------------------------------


def test_list_flow_control_nodes_returns_wiring_patterns() -> None:
    ctx = _fresh_ctx()

    result = execute_tool("list_flow_control_nodes", {}, ctx)

    assert result["status"] == "ok", result
    payload = result["result"]
    names = {entry["node"] for entry in payload["nodes"]}
    assert {"while_loop", "foreach", "parallel_for", "try_catch", "counter_accumulator"} <= names
    assert payload["count"] == len(payload["nodes"])
    while_loop = next(entry for entry in payload["nodes"] if entry["node"] == "while_loop")
    assert "_body_result" in while_loop["wiring"]
    assert "iteration" in while_loop["outputs"]
    assert "_body_result" in payload["summary"] or "body_result" in payload["summary"]


# --- registration -----------------------------------------------------------------


def test_compositional_tools_are_registered_with_expected_flags() -> None:
    mutating = {"add_group", "add_note", "extract_subgraph", "add_subgraph_instance"}
    for name in mutating | {"save_as_template", "get_run_events", "list_flow_control_nodes"}:
        tool = get_tool(name)
        assert tool is not None, name
        assert tool.name == name
        if name in mutating:
            assert tool.mutates is True, name
    save_tool = get_tool("save_as_template")
    assert save_tool is not None
    assert save_tool.requires_opt_in is False
    assert save_tool.mutates is False
