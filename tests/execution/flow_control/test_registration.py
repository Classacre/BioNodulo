"""The flow control nodes as the editor discovers them.

What the node list hands to the editor for these nodes: their names, their
ports and the contract a Switch announces for the branches a person adds.
Registering them may not need the optional HTTP packages.
"""

from __future__ import annotations

import builtins
import importlib
import sys
from typing import Any

import pytest

from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import shared_builtin_registry

def test_flow_control_nodes_are_registered_for_frontend_discovery() -> None:
    info = shared_builtin_registry().object_info()

    assert info["if_condition"]["display_name"] == "If Condition"
    assert info["if_condition"]["category"] == "flow_control"
    assert info["if_condition"]["output_name"] == ["true", "false", "condition_result"]
    assert info["switch"]["display_name"] == "Switch"
    assert info["switch"]["category"] == "flow_control"
    assert info["switch"]["output_name"] == ["output_1", "output_2", "output_3", "output_4", "default"]
    assert info["foreach"]["display_name"] == "For Each"
    assert info["foreach"]["category"] == "flow_control"
    assert info["foreach"]["output_name"] == ["iteration", "results", "count", "all_succeeded"]
    assert info["try_catch"]["display_name"] == "Try / Catch"
    assert info["try_catch"]["category"] == "flow_control"
    assert info["try_catch"]["output_name"] == ["try", "catch", "output", "succeeded", "error_info", "retry_count"]
    assert info["try_catch"]["output"] == ["ANY", "ANY", "ANY", "BOOLEAN", "STRING", "INT"]
    assert info["gate"]["display_name"] == "Gate"
    assert info["gate"]["category"] == "flow_control"
    assert info["gate"]["output_name"] == ["output", "passed"]
    assert info["gate"]["output"] == ["ANY", "BOOLEAN"]
    assert info["merge"]["display_name"] == "Merge"
    assert info["merge"]["category"] == "flow_control"
    assert info["merge"]["output_name"] == ["merged", "received_count"]
    assert info["merge"]["output"] == ["ANY", "INT"]
    assert info["delay_wait"]["display_name"] == "Delay / Wait"
    assert info["delay_wait"]["category"] == "flow_control"
    assert info["delay_wait"]["output_name"] == ["value", "condition_met", "actual_wait_seconds"]
    assert info["delay_wait"]["output"] == ["ANY", "BOOLEAN", "FLOAT"]
    assert info["sleep"]["display_name"] == "Sleep"
    assert info["sleep"]["category"] == "flow_control"
    assert info["sleep"]["output_name"] == ["done", "actual_wait_seconds", "value"]
    assert info["sleep"]["output"] == ["BOOLEAN", "FLOAT", "ANY"]
    assert info["wait_for"]["display_name"] == "Wait For"
    assert info["wait_for"]["category"] == "flow_control"
    assert info["wait_for"]["output_name"] == ["triggered", "actual_wait_seconds", "value"]
    assert info["wait_for"]["output"] == ["BOOLEAN", "FLOAT", "ANY"]
    assert info["break_continue"]["display_name"] == "Break / Continue"
    assert info["break_continue"]["category"] == "flow_control"
    assert info["break_continue"]["output_name"] == ["signal", "value", "triggered", "reason"]
    assert info["break_continue"]["output"] == ["STRING", "ANY", "BOOLEAN", "STRING"]
    assert "break" in info["break_continue"]["search_aliases"]
    assert "continue" in info["break_continue"]["search_aliases"]
    assert info["counter_accumulator"]["display_name"] == "Counter / Accumulator"
    assert info["counter_accumulator"]["category"] == "flow_control"
    assert info["counter_accumulator"]["output_name"] == ["value", "count", "accumulator"]
    assert info["counter_accumulator"]["output"] == ["ANY", "INT", "ANY"]
    assert info["parallel_for"]["display_name"] == "Parallel For"
    assert info["parallel_for"]["category"] == "flow_control"
    assert info["parallel_for"]["output_name"] == ["results", "completed_count", "all_succeeded", "iteration"]
    assert info["parallel_for"]["output"] == ["ANY", "INT", "BOOLEAN", "ANY"]
    assert info["while_loop"]["display_name"] == "While Loop"
    assert info["while_loop"]["category"] == "flow_control"
    assert info["while_loop"]["output_name"] == ["iteration", "results", "iterations", "converged"]
    assert info["while_loop"]["output"] == ["ANY", "ANY", "INT", "BOOLEAN"]

    sleep_inputs = info["sleep"]["input"]
    assert set(sleep_inputs["required"]) == {"seconds"}
    assert set(sleep_inputs["optional"]) == {"value"}

    wait_for_inputs = info["wait_for"]["input"]
    assert set(wait_for_inputs["required"]) == {"condition"}
    assert set(wait_for_inputs["optional"]) == {
        "path",
        "seconds",
        "poll_interval",
        "timeout",
        "on_timeout",
        "value",
    }

    break_continue_inputs = info["break_continue"]["input"]
    assert set(break_continue_inputs["required"]) == {"action"}
    assert set(break_continue_inputs["optional"]) == {"condition", "value", "reason"}

    if_condition_inputs = info["if_condition"]["input"]
    assert {
        "combinator",
        "condition_mode_2",
        "compare_to_2",
        "output_mode",
    }.issubset(if_condition_inputs["optional"])
    assert if_condition_inputs["optional"]["combinator"][1]["options"] == ["and", "or"]
    assert if_condition_inputs["optional"]["output_mode"][1]["options"] == ["route", "signal"]

def test_flow_control_nodes_register_without_http_extras(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import = builtins.__import__
    module_names = [
        "bionodulo.nodes.builtin.flow_control_family",
        "bionodulo.nodes.builtin.api.http",
        "httpx",
    ]
    original_modules = {name: sys.modules.get(name) for name in module_names}
    builtin_pkg = sys.modules.get("bionodulo.nodes.builtin")
    original_flow_control_attr = getattr(builtin_pkg, "flow_control_family", None) if builtin_pkg is not None else None
    had_flow_control_attr = builtin_pkg is not None and hasattr(builtin_pkg, "flow_control_family")

    def import_without_httpx(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "httpx" or name.startswith("httpx."):
            raise ModuleNotFoundError("No module named 'httpx'")
        return original_import(name, *args, **kwargs)

    for name in module_names:
        sys.modules.pop(name, None)
    monkeypatch.setattr(builtins, "__import__", import_without_httpx)

    try:
        module = importlib.import_module("bionodulo.nodes.builtin.flow_control_family")
        registry = NodeRegistry.create_isolated()
        registry.register_from_module(module)

        assert registry.has("if_condition")
        assert registry.has("switch")
        assert registry.has("delay_wait")
    finally:
        for name in module_names:
            sys.modules.pop(name, None)
            if original_modules[name] is not None:
                sys.modules[name] = original_modules[name]
        if builtin_pkg is not None:
            if had_flow_control_attr:
                setattr(builtin_pkg, "flow_control_family", original_flow_control_attr)
            else:
                delattr(builtin_pkg, "flow_control_family")

def test_switch_frontend_metadata_exposes_dynamic_branch_contract() -> None:
    switch_info = shared_builtin_registry().object_info("switch")

    num_branches_type, num_branches_config = switch_info["input"]["optional"]["num_branches"]

    assert num_branches_type == "INT"
    assert num_branches_config["default"] == 4
    assert num_branches_config["min"] == 1
    assert num_branches_config["max"] >= 6
    assert num_branches_config["dynamic_outputs"] == {
        "prefix": "output_",
        "count_input": "num_branches",
        "default_output": "default",
        "type": "ANY",
    }
