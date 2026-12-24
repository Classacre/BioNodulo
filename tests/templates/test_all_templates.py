"""What every shipped template must hold, whatever its pipeline does.

A template that needs more than this has its own module beside this one.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.api.routes.templates import get_workflow_template, list_workflow_templates
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.control_flow import control_result_inputs
from tests.support.templates import (
    assert_graph,
    levels,
    load_template,
    nodes_by_id,
    template_paths,
    validate_with_registry,
)

NODE_PACKAGE = Path(__file__).resolve().parents[2] / "bionodulo" / "nodes"
NODE_INDEX = json.loads((NODE_PACKAGE / "node_index.json").read_text(encoding="utf-8"))
NODE_METADATA = json.loads((NODE_PACKAGE / "node_metadata.json").read_text(encoding="utf-8"))
# Types a workflow may hold that no node class stands behind.
WORKFLOW_ONLY_TYPES = {"subgraph", "group"}
BIOTOOLS_ID = re.compile(r"biotools_[a-f0-9]{32}")
NAMES = [path.stem for path in template_paths()]


@pytest.fixture(params=NAMES)
def name(request: pytest.FixtureRequest) -> str:
    return request.param


@pytest.fixture
def template(name: str) -> dict[str, Any]:
    return load_template(name)


def _output_ports(node: dict[str, Any]) -> set[str]:
    if node["type"] == "subgraph":
        # subgraph_dir is the one output the engine adds to every subgraph.
        return {port["name"] for port in node["params"]["output_ports"]} | {"subgraph_dir"}
    return set(NODE_METADATA[node["type"]]["output_name"])


def _input_ports(node: dict[str, Any], registry: NodeRegistry) -> set[str]:
    if node["type"] == "subgraph":
        return {port["name"] for port in node["params"]["input_ports"]}
    declared = NODE_METADATA[node["type"]]["input"]
    ports = {port for section in ("required", "optional") for port in declared.get(section, {})}
    return ports | control_result_inputs(registry.get(node["type"]), node["type"])


def test_every_shipped_template_is_checked() -> None:
    assert len(NAMES) >= 23
    assert "fastq_qc_pipeline" in NAMES


def test_every_node_type_is_one_the_app_ships(template: dict[str, Any]) -> None:
    unknown = {
        node["type"]
        for level in levels(template)
        for node in level["nodes"]
        if node["type"] not in NODE_INDEX
        and node["type"] not in WORKFLOW_ONLY_TYPES
        and not BIOTOOLS_ID.fullmatch(node["type"])
    }
    assert unknown == set()


def test_every_link_connects_existing_ports(template: dict[str, Any], builtin_registry: NodeRegistry) -> None:
    wrong = []
    for level in levels(template):
        nodes = nodes_by_id(level)
        for edge in level["edges"]:
            source = nodes.get(edge["from"]["node"])
            target = nodes.get(edge["to"]["node"])
            if source is None or edge["from"]["output"] not in _output_ports(source):
                wrong.append((edge["id"], "from", edge["from"]))
            if target is None or edge["to"]["input"] not in _input_ports(target, builtin_registry):
                wrong.append((edge["id"], "to", edge["to"]))
    assert wrong == []


def test_the_template_passes_validation(template: dict[str, Any], builtin_registry: NodeRegistry) -> None:
    validate_with_registry(builtin_registry, template)


def test_every_declared_output_names_a_node(template: dict[str, Any]) -> None:
    assert set(template["outputs"].values()) <= set(nodes_by_id(template))


def test_no_two_nodes_share_a_place_on_the_canvas(template: dict[str, Any]) -> None:
    places = [json.dumps(node["position"]) for node in template["nodes"]]
    assert len(places) == len(set(places))


def test_a_failed_check_stops_the_run(template: dict[str, Any]) -> None:
    for level in levels(template):
        nodes = nodes_by_id(level)
        for node in nodes.values():
            params = node.get("params", {})
            if node["type"] == "gate":
                assert params["on_fail"] == "halt", node["id"]
                # Each of these can be false, so the gate can stop something.
                assert params["condition_mode"] in {"file_exists", "is_not_empty", "boolean_is_true"}, node["id"]
            if node["type"] == "data_validator":
                assert params["fail_on_error"] is True, node["id"]
            for output, rule in node.get("ui", {}).get("validation", {}).get("outputs", {}).items():
                assert rule.get("fail_on_error") is True, f"{node['id']}.{output}"
        for edge in level["edges"]:
            source, target = nodes[edge["from"]["node"]], nodes[edge["to"]["node"]]
            if source["type"] == "data_validator" and edge["from"]["output"] == "passed" and target["type"] == "gate":
                assert target["params"]["condition_mode"] == "boolean_is_true", target["id"]


def test_a_retry_names_the_step_it_feeds(template: dict[str, Any]) -> None:
    for level in levels(template):
        for node in level["nodes"]:
            if node["type"] != "retry":
                continue
            fed = [
                edge["to"]["node"]
                for edge in level["edges"]
                if edge["from"] == {"node": node["id"], "output": "passthrough"}
            ]
            assert fed, node["id"]
            assert node["params"]["only_retry_specific_nodes"].split(",") == fed, node["id"]
            assert node["params"]["max_retries"] >= 1, node["id"]


def test_the_template_is_listed_and_served(name: str, template: dict[str, Any]) -> None:
    listing = asyncio.run(list_workflow_templates())
    listed = next(entry for entry in listing["templates"] if entry["filename"] == f"{name}.json")

    assert listed["name"] == template["name"]
    assert listed["node_count"] > 0
    assert listed["preview_steps"]
    for key in ("category", "tags", "tools"):
        if key in template:
            assert listed[key] == template[key], key
    assert listed["thumbnail_url"] == f"/api/workflow_templates/{name}.json/thumbnail.png"
    assert asyncio.run(get_workflow_template(f"{name}.json")) == template


def test_the_app_serves_the_templates_over_http() -> None:
    from server import create_app

    with TestClient(create_app()) as client:
        listing = client.get("/api/workflow_templates")
        served = client.get("/api/workflow_templates/fastq_qc_pipeline.json")

    assert listing.status_code == 200
    assert [entry["id"] for entry in listing.json()["templates"]] == NAMES
    assert served.status_code == 200
    assert served.json() == load_template("fastq_qc_pipeline")


def test_the_graph_check_notices_a_link_that_stands_twice() -> None:
    link = {"from": {"node": "a", "output": "out"}, "to": {"node": "b", "input": "in"}}
    workflow = {"nodes": [{"id": "a", "type": "x"}, {"id": "b", "type": "y"}], "edges": [link], "outputs": {}}
    stated = {"nodes": {"a": "x", "b": "y"}, "wiring": ["a.out -> b.in"], "outputs": {}}

    assert_graph(workflow, **stated)
    with pytest.raises(AssertionError):
        assert_graph({**workflow, "edges": [link, link]}, **stated)
