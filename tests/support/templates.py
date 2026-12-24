"""The shipped workflow templates as the tests under tests/templates read them.

A link is written "node.output -> node.input". The per-template tests state the
nodes, links, output rules and outputs a template must keep as tables and hand
them to the assert_* helpers here.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from bionodulo.workflow.validation import validate_workflow

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "templates"


def template_paths() -> list[Path]:
    return sorted(TEMPLATES_DIR.glob("*.json"))


def load_template(name: str) -> dict[str, Any]:
    """A fresh copy of templates/<name>.json."""
    return json.loads((TEMPLATES_DIR / f"{name}.json").read_text(encoding="utf-8"))


def levels(workflow: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """The workflow itself and the workflow inside every subgraph, at any depth."""
    yield workflow
    for node in workflow["nodes"]:
        if node["type"] == "subgraph":
            yield from levels(node["params"]["workflow"])


def nodes_by_id(workflow: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {node["id"]: node for node in workflow["nodes"]}


def node_types(workflow: dict[str, Any]) -> dict[str, str]:
    return {node["id"]: node["type"] for node in workflow["nodes"]}


def nodes_by_type(workflow: dict[str, Any], node_type: str) -> list[dict[str, Any]]:
    return [node for node in workflow["nodes"] if node["type"] == node_type]


def param_of(workflow: dict[str, Any], node_id: str, name: str) -> Any:
    return nodes_by_id(workflow)[node_id]["params"][name]


def output_rule(workflow: dict[str, Any], port: str) -> dict[str, Any]:
    """The check the template puts on one output, "node.output"; empty when it has none."""
    node_id, output = port.split(".")
    node = nodes_by_id(workflow)[node_id]
    return node.get("ui", {}).get("validation", {}).get("outputs", {}).get(output, {})


def edges(workflow: dict[str, Any]) -> list[str]:
    return [
        f"{edge['from']['node']}.{edge['from']['output']} -> {edge['to']['node']}.{edge['to']['input']}"
        for edge in workflow["edges"]
    ]


def sources_of(workflow: dict[str, Any], port: str) -> set[str]:
    """Every "node.output" linked into the input *port*, "node.input"."""
    return {source for source, target in (link.split(" -> ") for link in edges(workflow)) if target == port}


def assert_graph(
    workflow: dict[str, Any],
    *,
    nodes: Mapping[str, str],
    wiring: Iterable[str],
    outputs: Mapping[str, str],
) -> None:
    """The listed nodes have these types, the listed inputs are fed by exactly the listed
    outputs (so nothing goes around a gate), and the listed outputs name these nodes."""
    types = node_types(workflow)
    assert {node_id: types.get(node_id) for node_id in nodes} == dict(nodes)
    expected: defaultdict[str, set[str]] = defaultdict(set)
    for link in wiring:
        source, target = link.split(" -> ")
        expected[target].add(source)
    assert {target: sources_of(workflow, target) for target in expected} == dict(expected)
    assert {name: workflow["outputs"].get(name) for name in outputs} == dict(outputs)


def assert_output_rules(workflow: dict[str, Any], rules: Mapping[str, tuple[str, int | None]]) -> None:
    """Each "node.output" is checked for this format (and at least this many records), must
    not be empty, and a failed check fails the run."""
    for port, (expected_format, min_records) in rules.items():
        rule = output_rule(workflow, port)
        assert rule.get("expected_format") == expected_format, port
        assert rule.get("fail_on_error") is True, port
        assert rule.get("min_size_bytes", 0) > 0, port
        if min_records is not None:
            assert rule.get("min_records", 0) >= min_records, port


def validate_with_registry(registry: Any, workflow: dict[str, Any]) -> None:
    result = validate_workflow(workflow, registry)
    assert result.valid, result.errors
