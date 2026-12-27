"""A workflow whose passwords an export left out does not run until they are typed again.

The editor writes ``***`` in the place of each password that would leave the
app (``web/src/features/workflow/withoutPasswords.ts``). The check before a run
refuses it wherever the editor can have put it: in a field, in a member of a
JSON value, on the port of a subgraph, and in a workflow parameter.
"""

from __future__ import annotations

from typing import Any

import pytest

from bionodulo.execution.engine.inputs import resolve_workflow_parameters
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_for_run, validate_selection, validate_workflow

REGISTRY = NodeRegistry.create_isolated()


def _node(node_id: str, node_type: str, **params: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "position": [0, 0], "params": params}


def _workflow(*nodes: dict[str, Any], parameters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"nodes": list(nodes), "edges": [], "parameters": parameters or []}


def _refused(workflow: dict[str, Any], **options: Any) -> Any:
    refusal = validate_for_run(workflow, REGISTRY, check_semantics=None, options=options)
    return None if refusal is None else refusal.detail


def _in_a_subgraph(inner: dict[str, Any], ports: list[dict[str, str]], **params: Any) -> dict[str, Any]:
    return _node("group", "subgraph", workflow=inner, input_ports=ports, output_ports=[], **params)


ASK = {"url": "https://h.example/v1"}
TRIGGER = {"trigger_type": "webhook", "webhook_url": "https://h.example/hook"}


@pytest.mark.parametrize(
    ("node", "name"),
    [
        (_node("a", "http_request", **ASK, auth_mode="basic", username="ada", password="***"), "password"),
        (_node("a", "http_request", **ASK, headers='{"Authorization":"***","Accept":"x"}'), "headers"),
        (_node("a", "http_request", **ASK, query_params="***"), "query_params"),
        (_node("a", "http_request", url="https://***@h.example/v1"), "url"),
        (_node("a", "http_request", url="https://h.example/v1?***"), "url"),
        (_node("a", "workflow_trigger", **TRIGGER, payload='{"api_key":"***","sample":"S1"}'), "payload"),
        (_node("a", "workflow_trigger", **TRIGGER, payload={"deep": [{"name": "DB_PASSWORD", "value": "***"}]}), "payload"),
    ],
)
def test_a_value_that_was_left_out_is_named_by_step_and_field(node: dict[str, Any], name: str) -> None:
    detail = _refused(_workflow(node))

    assert [(error["code"], error["input"]) for error in detail.node_errors["a"]] == [("missing_required_value", name)]
    assert "holds *** where a credential belongs" in detail.errors[0]


def test_a_port_of_a_subgraph_is_asked_about_whatever_it_is_called() -> None:
    inner = _workflow(_node("in", "llm_prompt", prompt="x"))
    ports = [{"name": "access", "inner_node_id": "in", "inner_slot": "api_key"}]

    assert _refused(_workflow(_in_a_subgraph(inner, ports, access="typed"))) is None
    assert "access" in _refused(_workflow(_in_a_subgraph(inner, ports, access="***"))).errors[0]


@pytest.mark.parametrize("inside", [False, True], ids=["on the step", "on the subgraph around it"])
@pytest.mark.parametrize(
    ("flags", "runs"),
    [
        ({}, True),
        ({"muted": True}, True),
        ({"bypassed": True}, True),
        ({"ui": {"muted": True}}, False),
        ({"meta": {"bypassed": True}}, False),
    ],
    ids=str,
)
def test_only_a_step_the_engine_leaves_out_is_not_asked_about(flags: dict[str, Any], runs: bool, inside: bool) -> None:
    # The engine reads the two flags under ui and meta only: with one on the
    # node itself the step runs, so its mistake has to be said before the run.
    step = _node("a", "http_request", **ASK, auth_mode="basic", username="ada", password="***")
    if inside:
        step = _in_a_subgraph(_workflow(step), [])
    workflow = _workflow({**step, **flags})

    assert validate_workflow(workflow, REGISTRY).valid is not runs
    assert (_refused(workflow) is not None) is runs


@pytest.mark.parametrize(
    "node",
    [
        _node("a", "llm_prompt", prompt="Write *** between the parts"),
        _node("a", "llm_prompt", prompt='Answer as {"password": "***"}'),
        _node("a", "workflow_trigger", **TRIGGER, payload='{"stars":"***","sample":"S1"}'),
        _node("a", "http_request", **ASK, headers='{"X-Stars":"***"}'),
    ],
)
def test_asterisks_that_are_text_stop_nothing(node: dict[str, Any]) -> None:
    assert _refused(_workflow(node)) is None


@pytest.mark.parametrize("name", ["api_key", "mine"])
def test_a_workflow_parameter_is_asked_for_until_the_run_brings_it(name: str) -> None:
    step = _node("a", "llm_prompt", prompt="x", api_key=f"{{{{{name}}}}}")
    workflow = _workflow(step, parameters=[{"name": name, "type": "STRING", "default": "***"}])
    text = f"Workflow parameter '{name}' holds *** where a credential belongs."

    # Before the values are known the editor still asks for them.
    unknown = validate_workflow(workflow, REGISTRY)
    assert unknown.valid
    assert any(f"'{name}' holds ***" in warning for warning in unknown.warnings)

    for given in ({}, {name: "***"}):
        assert not validate_workflow(workflow, REGISTRY, parameters=given).valid
        assert not validate_selection(workflow, REGISTRY, ["a"], parameters=given)[0].valid
        assert text in _refused(workflow, parameters=given).errors[0]
        with pytest.raises(ValueError, match="holds \\*\\*\\* where a credential belongs"):
            resolve_workflow_parameters(workflow["parameters"], given)
    assert validate_workflow(workflow, REGISTRY, parameters={name: "typed"}).valid
    assert _refused(workflow, parameters={name: "typed"}) is None
    assert resolve_workflow_parameters(workflow["parameters"], {name: "typed"}) == {name: "typed"}


def test_a_parameter_of_a_subgraph_which_nobody_is_asked_for_is_an_error() -> None:
    inner = _workflow(_node("in", "llm_prompt", prompt="x"), parameters=[{"name": "token", "type": "STRING", "value": "***"}])

    checked = validate_workflow(_workflow(_in_a_subgraph(inner, [])), REGISTRY)

    assert not checked.valid
    assert "Workflow parameter 'token' holds ***" in checked.errors[0]
