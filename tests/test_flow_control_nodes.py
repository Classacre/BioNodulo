from __future__ import annotations

import asyncio
import builtins
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry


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


@pytest.mark.asyncio
async def test_if_condition_routes_value_to_selected_branch() -> None:
    node = builtin_node_class("if_condition")()

    result = await node.run(
        value="PASS",
        condition_mode="string_equal",
        compare_to="PASS",
    )

    assert result["outputs"] == {
        "true": "PASS",
        "false": None,
        "condition_result": True,
    }
    assert result["inactive_outputs"] == ["false"]


@pytest.mark.asyncio
async def test_if_condition_supports_additional_comparison_modes() -> None:
    node = builtin_node_class("if_condition")()

    numeric = await node.run(value="12", condition_mode="numeric_not_equal", compare_to="10")
    string = await node.run(value="tumor_RNA.fastq.gz", condition_mode="string_startswith", compare_to="tumor")
    suffix = await node.run(value="tumor_RNA.fastq.gz", condition_mode="string_endswith", compare_to=".fastq.gz")
    not_equal = await node.run(value="mouse", condition_mode="string_not_equal", compare_to="human")
    empty = await node.run(value="", condition_mode="is_empty", compare_to="")

    assert numeric["outputs"]["condition_result"] is True
    assert string["outputs"]["condition_result"] is True
    assert suffix["outputs"]["condition_result"] is True
    assert not_equal["outputs"]["condition_result"] is True
    assert empty["outputs"]["condition_result"] is True


@pytest.mark.asyncio
async def test_if_condition_combines_second_condition_with_and() -> None:
    node = builtin_node_class("if_condition")()

    result = await node.run(
        value="tumor_RNA.fastq.gz",
        condition_mode="string_contains",
        compare_to="tumor",
        combinator="and",
        condition_mode_2="string_endswith",
        compare_to_2=".bam",
    )

    assert result["outputs"] == {
        "true": None,
        "false": "tumor_RNA.fastq.gz",
        "condition_result": False,
    }
    assert result["inactive_outputs"] == ["true"]


@pytest.mark.asyncio
async def test_if_condition_combines_second_condition_with_or() -> None:
    node = builtin_node_class("if_condition")()

    result = await node.run(
        value="tumor_RNA.fastq.gz",
        condition_mode="string_contains",
        compare_to="control",
        combinator="or",
        condition_mode_2="string_endswith",
        compare_to_2=".fastq.gz",
    )

    assert result["outputs"] == {
        "true": "tumor_RNA.fastq.gz",
        "false": None,
        "condition_result": True,
    }
    assert result["inactive_outputs"] == ["false"]


@pytest.mark.asyncio
async def test_if_condition_signal_output_mode_emits_booleans() -> None:
    node = builtin_node_class("if_condition")()

    result = await node.run(
        value="PASS",
        condition_mode="string_equal",
        compare_to="PASS",
        output_mode="signal",
    )

    assert result["outputs"] == {
        "true": True,
        "false": False,
        "condition_result": True,
    }
    assert result["inactive_outputs"] == ["false"]


@pytest.mark.asyncio
async def test_switch_routes_passthrough_to_matching_case() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="human",
        cases="mouse,human,yeast",
        passthrough_data="hg38",
    )

    assert result["outputs"] == {
        "output_1": None,
        "output_2": "hg38",
        "output_3": None,
        "output_4": None,
        "default": None,
    }
    assert result["inactive_outputs"] == ["output_1", "output_3", "output_4", "default"]


@pytest.mark.asyncio
async def test_switch_cases_match_numbers_written_differently() -> None:
    node = builtin_node_class("switch")()

    matched = await node.run(value=1.0, cases="1,2", passthrough_data="first")
    text_only = await node.run(value=1.0, cases="1,2", passthrough_data="first", auto_numeric=False)

    assert matched["outputs"]["output_1"] == "first"
    assert text_only["outputs"]["default"] == "first"


@pytest.mark.asyncio
async def test_switch_cases_honour_the_fallback_for_an_unmatched_value() -> None:
    node = builtin_node_class("switch")()

    dropped = await node.run(value="x", cases="a,b", passthrough_data="payload", fallback="drop")

    assert all(value is None for value in dropped["outputs"].values())
    with pytest.raises(ValueError, match="did not match"):
        await node.run(value="x", cases="a,b", passthrough_data="payload", fallback="error")


@pytest.mark.asyncio
async def test_switch_num_branches_routes_to_dynamic_case_output() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="zebrafish",
        cases="mouse,human,yeast,rat,fly,zebrafish",
        passthrough_data="danRer11",
        num_branches=6,
    )

    assert result["outputs"] == {
        "output_1": None,
        "output_2": None,
        "output_3": None,
        "output_4": None,
        "output_5": None,
        "output_6": "danRer11",
        "default": None,
    }
    assert result["inactive_outputs"] == ["output_1", "output_2", "output_3", "output_4", "output_5", "default"]


@pytest.mark.asyncio
async def test_switch_json_rules_route_regex_match() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="sample_RNA_001.fastq.gz",
        passthrough_data="reads.fastq.gz",
        rules=json.dumps([
            {"branch_index": 1, "match_type": "regex", "pattern": "RNA_\\d+"},
        ]),
        fallback="drop",
    )

    assert result["outputs"] == {
        "output_1": None,
        "output_2": "reads.fastq.gz",
        "output_3": None,
        "output_4": None,
        "default": None,
    }
    assert result["inactive_outputs"] == ["output_1", "output_3", "output_4", "default"]


@pytest.mark.asyncio
async def test_switch_json_rules_route_prefix_suffix_matches() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="sample_RNA_001.fastq.gz",
        passthrough_data="reads.fastq.gz",
        rules=json.dumps([
            {"branch_index": 0, "match_type": "starts_with", "pattern": "sample_RNA"},
            {"branch_index": 2, "match_type": "ends_with", "pattern": ".fastq.gz"},
        ]),
        match_mode="all",
        fallback="drop",
    )

    assert result["outputs"]["output_1"] == "reads.fastq.gz"
    assert result["outputs"]["output_3"] == "reads.fastq.gz"
    assert result["inactive_outputs"] == ["output_2", "output_4", "default"]


@pytest.mark.asyncio
async def test_switch_numeric_range_and_fallback_error() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="42",
        passthrough_data={"sample": "S1"},
        rules=json.dumps([
            {"branch_index": 0, "match_type": "numeric_range", "min": 0, "max": 20},
            {"branch_index": 2, "match_type": "numeric_range", "min": 21, "max": 50},
        ]),
        fallback="error",
    )

    assert result["outputs"]["output_3"] == {"sample": "S1"}
    assert set(result["inactive_outputs"]) == {"output_1", "output_2", "output_4", "default"}

    with pytest.raises(ValueError, match="Switch value did not match any rule"):
        await node.run(
            value="unmatched",
            rules=json.dumps([{"branch_index": 0, "match_type": "exact", "pattern": "matched"}]),
            fallback="error",
        )


@pytest.mark.asyncio
async def test_switch_json_rules_numeric_range_accepts_documented_pattern() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="42",
        passthrough_data={"sample": "S1"},
        rules=json.dumps([
            {"branch_index": 0, "match_type": "numeric_range", "pattern": "0,20"},
            {"branch_index": 2, "match_type": "numeric_range", "pattern": "21,50"},
        ]),
        fallback="error",
    )

    assert result["outputs"]["output_3"] == {"sample": "S1"}
    assert set(result["inactive_outputs"]) == {"output_1", "output_2", "output_4", "default"}


@pytest.mark.asyncio
async def test_switch_all_match_marks_multiple_outputs_active() -> None:
    node = builtin_node_class("switch")()

    result = await node.run(
        value="tumor_RNA",
        passthrough_data="sample.tsv",
        rules=json.dumps([
            {"branch_index": 0, "match_type": "contains", "pattern": "tumor"},
            {"branch_index": 2, "match_type": "regex", "pattern": "RNA$"},
        ]),
        match_mode="all",
        fallback="drop",
    )

    assert result["outputs"]["output_1"] == "sample.tsv"
    assert result["outputs"]["output_3"] == "sample.tsv"
    assert result["inactive_outputs"] == ["output_2", "output_4", "default"]


@pytest.mark.asyncio
async def test_foreach_rejects_items_beyond_max_iterations_without_body() -> None:
    node = builtin_node_class("foreach")()

    with pytest.raises(RuntimeError, match="Loop foreach would exceed max_iterations=2"):
        await node.run(items=["S1", "S2", "S3"], max_iterations=2)


@pytest.mark.asyncio
async def test_sleep_waits_for_requested_seconds_and_passes_value(monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    result = await builtin_node_class("sleep")().run(seconds=2.5, value="sample.bam")

    assert sleeps == [2.5]
    assert result["outputs"]["done"] is True
    assert result["outputs"]["value"] == "sample.bam"
    assert result["outputs"]["actual_wait_seconds"] >= 0.0


@pytest.mark.asyncio
async def test_wait_for_file_exists_triggers_without_sleep(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    marker = tmp_path / "finished.flag"
    marker.write_text("done\n", encoding="utf-8")

    result = await builtin_node_class("wait_for")().run(
        condition="file_exists",
        path=str(marker),
        timeout=1.0,
        value="next-step",
    )

    assert sleeps == []
    assert result["outputs"]["triggered"] is True
    assert result["outputs"]["value"] == "next-step"


@pytest.mark.asyncio
async def test_wait_for_timeout_can_pass_through(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    # The wait is measured with the clock, so the clock moves with the faked sleeps.
    module = sys.modules[builtin_node_class("wait_for").run.__module__]
    monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=lambda: 100.0 + sum(sleeps)))

    result = await builtin_node_class("wait_for")().run(
        condition="file_exists",
        path=str(tmp_path / "missing.flag"),
        poll_interval=0.25,
        timeout=0.25,
        on_timeout="pass_through",
        value="fallback",
    )

    assert sleeps == [0.25]
    assert result["outputs"]["triggered"] is False
    assert result["outputs"]["value"] == "fallback"


@pytest.mark.asyncio
async def test_break_continue_emits_triggered_loop_control_signal() -> None:
    node = builtin_node_class("break_continue")()

    result = await node.run(action="break", condition=True, value="sample-3", reason="QC failed")

    assert result["outputs"] == {
        "signal": "break",
        "value": "sample-3",
        "triggered": True,
        "reason": "QC failed",
    }
    assert result["flow_control"] == {
        "type": "break_continue",
        "action": "break",
        "triggered": True,
        "reason": "QC failed",
    }


@pytest.mark.asyncio
async def test_break_continue_condition_false_emits_noop_signal() -> None:
    node = builtin_node_class("break_continue")()

    result = await node.run(action="continue", condition=False, value="sample-3")

    assert result["outputs"] == {
        "signal": "none",
        "value": "sample-3",
        "triggered": False,
        "reason": "",
    }
    assert result["flow_control"] == {
        "type": "break_continue",
        "action": "none",
        "triggered": False,
        "reason": "",
    }


@pytest.mark.asyncio
async def test_try_catch_initial_phase_routes_input_to_try_branch() -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(try_input="sample.bam", max_retries=2)

    assert result["outputs"] == {
        "try": "sample.bam",
        "catch": None,
        "output": None,
        "succeeded": False,
        "error_info": "",
        "retry_count": 0,
    }
    assert result["inactive_outputs"] == ["catch", "output", "succeeded", "error_info", "retry_count"]
    assert result["flow_control"]["phase"] == "trying"
    assert result["flow_control"]["retry_count"] == 0


@pytest.mark.asyncio
async def test_try_catch_success_phase_returns_try_result() -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam",
        _phase="try_result",
        _try_result="calls.vcf",
        _try_error="",
        _retry_count=1,
    )

    assert result["outputs"] == {
        "try": None,
        "catch": None,
        "output": "calls.vcf",
        "succeeded": True,
        "error_info": "",
        "retry_count": 1,
    }
    assert result["inactive_outputs"] == ["try", "catch", "error_info"]
    assert result["flow_control"]["phase"] == "completed"


@pytest.mark.asyncio
async def test_try_catch_failure_retries_before_catch_branch() -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam",
        _phase="try_result",
        _try_error="tool_error: temporary failure",
        _retry_count=0,
        max_retries=1,
        retry_delay=0,
    )

    assert result["outputs"]["try"] == "sample.bam"
    assert result["outputs"]["catch"] is None
    assert result["outputs"]["succeeded"] is False
    assert result["outputs"]["retry_count"] == 1
    assert result["inactive_outputs"] == ["catch", "output", "succeeded"]
    assert result["flow_control"]["phase"] == "retrying"
    assert result["flow_control"]["retry_count"] == 1


@pytest.mark.asyncio
async def test_try_catch_failure_routes_to_catch_after_retries() -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam",
        _phase="try_result",
        _try_error="tool_error: GATK failed",
        _retry_count=2,
        max_retries=2,
        pass_input_to_catch=True,
        pass_error_to_catch=True,
    )

    assert result["outputs"] == {
        "try": None,
        "catch": {"input": "sample.bam", "error": "tool_error: GATK failed"},
        "output": None,
        "succeeded": False,
        "error_info": "tool_error: GATK failed",
        "retry_count": 2,
    }
    assert result["inactive_outputs"] == ["try", "output", "succeeded", "retry_count"]
    assert result["flow_control"]["phase"] == "catching"


@pytest.mark.asyncio
async def test_try_catch_ignores_uncaught_error_types() -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam",
        _phase="try_result",
        _try_error="validation: missing reference",
        catch_errors="tool_error,timeout",
    )

    assert result["outputs"]["catch"] is None
    assert result["outputs"]["succeeded"] is False
    assert result["outputs"]["error_info"] == "validation: missing reference"
    assert result["inactive_outputs"] == ["try", "catch", "output", "succeeded", "retry_count"]
    assert result["flow_control"]["phase"] == "uncaught_error"


@pytest.mark.asyncio
async def test_try_catch_catch_phase_returns_catch_result() -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam",
        _phase="catch_result",
        _try_error="tool_error: GATK failed",
        _catch_result="freebayes.vcf",
        _retry_count=1,
    )

    assert result["outputs"] == {
        "try": None,
        "catch": None,
        "output": "freebayes.vcf",
        "succeeded": False,
        "error_info": "tool_error: GATK failed",
        "retry_count": 1,
    }
    assert result["inactive_outputs"] == ["try", "catch", "succeeded"]
    assert result["flow_control"]["phase"] == "completed_with_catch"


@pytest.mark.asyncio
async def test_executor_try_catch_continues_with_try_branch_result(tmp_path: Path) -> None:
    try_catch_node = builtin_node_class("try_catch")

    class RiskyNode:
        NODE_ID = "risky"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"try:{value}"}}

    class RecoveryNode:
        NODE_ID = "recovery"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"catch:{value}"}}

    class DownstreamNode:
        NODE_ID = "downstream"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "try_catch": try_catch_node,
                "risky": RiskyNode,
                "recovery": RecoveryNode,
                "downstream": DownstreamNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "guard",
                "type": "try_catch",
                "inputs": {
                    "try_input": {"value": "sample.bam"},
                    "max_retries": {"value": 0},
                    "retry_delay": {"value": 0},
                },
                "outputs": {"try": {}, "catch": {}, "output": {}, "succeeded": {}, "error_info": {}, "retry_count": {}},
            },
            {"id": "risky", "type": "risky", "outputs": {"out": {}}},
            {"id": "recovery", "type": "recovery", "outputs": {"out": {}}},
            {"id": "downstream", "type": "downstream", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "guard", "target_node": "risky", "source_output": "try", "target_input": "value"},
            {"source_node": "risky", "target_node": "guard", "source_output": "out", "target_input": "_try_result"},
            {"source_node": "guard", "target_node": "recovery", "source_output": "catch", "target_input": "value"},
            {"source_node": "recovery", "target_node": "guard", "source_output": "out", "target_input": "_catch_result"},
            {"source_node": "guard", "target_node": "downstream", "source_output": "output", "target_input": "value"},
        ],
    }
    RiskyNode.calls = []
    RecoveryNode.calls = []
    DownstreamNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("try-catch-success", workflow, force=True)

    assert result["status"] == "completed"
    assert RiskyNode.calls == ["sample.bam"]
    assert RecoveryNode.calls == []
    assert DownstreamNode.calls == ["try:sample.bam"]
    assert result["outputs"]["guard"]["output"] == "try:sample.bam"
    assert result["outputs"]["guard"]["succeeded"] is True


@pytest.mark.asyncio
async def test_executor_try_catch_runs_catch_branch_after_try_failure(tmp_path: Path) -> None:
    try_catch_node = builtin_node_class("try_catch")

    class RiskyNode:
        NODE_ID = "risky"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            raise RuntimeError("tool_error: GATK failed")

    class RecoveryNode:
        NODE_ID = "recovery"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"recovered:{value['input']}:{value['error']}"}}

    class DownstreamNode:
        NODE_ID = "downstream"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "try_catch": try_catch_node,
                "risky": RiskyNode,
                "recovery": RecoveryNode,
                "downstream": DownstreamNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "guard",
                "type": "try_catch",
                "inputs": {
                    "try_input": {"value": "sample.bam"},
                    "max_retries": {"value": 0},
                    "retry_delay": {"value": 0},
                    "catch_errors": {"value": "tool_error"},
                },
                "outputs": {"try": {}, "catch": {}, "output": {}, "succeeded": {}, "error_info": {}, "retry_count": {}},
            },
            {"id": "risky", "type": "risky", "outputs": {"out": {}}},
            {"id": "recovery", "type": "recovery", "outputs": {"out": {}}},
            {"id": "downstream", "type": "downstream", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "guard", "target_node": "risky", "source_output": "try", "target_input": "value"},
            {"source_node": "risky", "target_node": "guard", "source_output": "out", "target_input": "_try_result"},
            {"source_node": "guard", "target_node": "recovery", "source_output": "catch", "target_input": "value"},
            {"source_node": "recovery", "target_node": "guard", "source_output": "out", "target_input": "_catch_result"},
            {"source_node": "guard", "target_node": "downstream", "source_output": "output", "target_input": "value"},
        ],
    }
    RiskyNode.calls = []
    RecoveryNode.calls = []
    DownstreamNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("try-catch-failure", workflow, force=True)

    assert result["status"] == "completed"
    assert RiskyNode.calls == ["sample.bam"]
    assert RecoveryNode.calls == [{"input": "sample.bam", "error": "tool_error: GATK failed"}]
    assert DownstreamNode.calls == ["recovered:sample.bam:tool_error: GATK failed"]
    assert result["outputs"]["guard"]["output"] == "recovered:sample.bam:tool_error: GATK failed"
    assert result["outputs"]["guard"]["succeeded"] is False
    assert result["outputs"]["guard"]["error_info"] == "tool_error: GATK failed"


@pytest.mark.asyncio
async def test_executor_try_catch_retries_try_branch_before_catch(tmp_path: Path) -> None:
    try_catch_node = builtin_node_class("try_catch")

    class FlakyNode:
        NODE_ID = "flaky"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            if len(self.calls) == 1:
                raise RuntimeError("tool_error: transient failure")
            return {"outputs": {"out": f"try:{value}:attempt-{len(self.calls)}"}}

    class RecoveryNode:
        NODE_ID = "recovery"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"catch:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "try_catch": try_catch_node,
                "flaky": FlakyNode,
                "recovery": RecoveryNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "guard",
                "type": "try_catch",
                "inputs": {
                    "try_input": {"value": "sample.bam"},
                    "max_retries": {"value": 1},
                    "retry_delay": {"value": 0},
                    "catch_errors": {"value": "tool_error"},
                },
                "outputs": {"try": {}, "catch": {}, "output": {}, "succeeded": {}, "error_info": {}, "retry_count": {}},
            },
            {"id": "flaky", "type": "flaky", "outputs": {"out": {}}},
            {"id": "recovery", "type": "recovery", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "guard", "target_node": "flaky", "source_output": "try", "target_input": "value"},
            {"source_node": "flaky", "target_node": "guard", "source_output": "out", "target_input": "_try_result"},
            {"source_node": "guard", "target_node": "recovery", "source_output": "catch", "target_input": "value"},
            {"source_node": "recovery", "target_node": "guard", "source_output": "out", "target_input": "_catch_result"},
        ],
    }
    FlakyNode.calls = []
    RecoveryNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("try-catch-retry", workflow, force=True)

    assert result["status"] == "completed"
    assert FlakyNode.calls == ["sample.bam", "sample.bam"]
    assert RecoveryNode.calls == []
    assert result["outputs"]["guard"]["output"] == "try:sample.bam:attempt-2"
    assert result["outputs"]["guard"]["succeeded"] is True
    assert result["outputs"]["guard"]["retry_count"] == 1


@pytest.mark.asyncio
async def test_executor_try_catch_branch_can_use_outer_upstream_outputs(tmp_path: Path) -> None:
    try_catch_node = builtin_node_class("try_catch")

    class ConstantNode:
        NODE_ID = "constant"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            return {"outputs": {"out": value}}

    class CombineNode:
        NODE_ID = "combine"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[Any, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {"value": ("ANY", {}), "reference": ("ANY", {})},
                "optional": {},
                "hidden": {},
            }

        async def run(self, context: Any, value: Any, reference: Any) -> dict[str, Any]:
            self.calls.append((value, reference))
            return {"outputs": {"out": f"{value}:{reference}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "constant": ConstantNode,
                "try_catch": try_catch_node,
                "combine": CombineNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {"id": "reference", "type": "constant", "inputs": {"value": {"value": "hg38"}}, "outputs": {"out": {}}},
            {
                "id": "guard",
                "type": "try_catch",
                "inputs": {
                    "try_input": {"value": "sample.bam"},
                    "retry_delay": {"value": 0},
                },
                "outputs": {"try": {}, "catch": {}, "output": {}, "succeeded": {}, "error_info": {}, "retry_count": {}},
            },
            {"id": "combine", "type": "combine", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "guard", "target_node": "combine", "source_output": "try", "target_input": "value"},
            {"source_node": "reference", "target_node": "combine", "source_output": "out", "target_input": "reference"},
            {"source_node": "combine", "target_node": "guard", "source_output": "out", "target_input": "_try_result"},
        ],
    }
    CombineNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("try-catch-outer-upstream", workflow, force=True)

    assert result["status"] == "completed"
    assert CombineNode.calls == [("sample.bam", "hg38")]
    assert result["outputs"]["guard"]["output"] == "sample.bam:hg38"


@pytest.mark.asyncio
async def test_gate_passes_value_when_condition_succeeds(tmp_path: Path) -> None:
    node = builtin_node_class("gate")()
    marker = tmp_path / "reads.fastq.gz"
    marker.write_text("reads", encoding="utf-8")

    result = await node.run(value=str(marker), condition_mode="file_exists", on_fail="halt")

    assert result["outputs"] == {"output": str(marker), "passed": True}
    assert result["inactive_outputs"] == []
    assert result["flow_control"]["phase"] == "passed"


@pytest.mark.asyncio
async def test_gate_skip_failure_marks_output_inactive() -> None:
    node = builtin_node_class("gate")()

    result = await node.run(value=10, condition_mode="numeric_greater", compare_to="20", on_fail="skip")

    assert result["outputs"] == {"output": None, "passed": False}
    assert result["inactive_outputs"] == ["output"]
    assert result["flow_control"]["phase"] == "skipped"


@pytest.mark.asyncio
async def test_gate_default_failure_outputs_default_value() -> None:
    node = builtin_node_class("gate")()

    result = await node.run(
        value="sample-a",
        condition_mode="string_contains",
        compare_to="tumor",
        on_fail="default",
        default_value="control",
    )

    assert result["outputs"] == {"output": "control", "passed": False}
    assert result["inactive_outputs"] == []
    assert result["flow_control"]["phase"] == "defaulted"


@pytest.mark.asyncio
async def test_gate_halt_failure_raises_custom_error() -> None:
    node = builtin_node_class("gate")()

    with pytest.raises(RuntimeError, match="Reference genome not indexed"):
        await node.run(
            value="missing.fasta.bwt",
            condition_mode="file_exists",
            on_fail="halt",
            error_message="Reference genome not indexed",
        )


@pytest.mark.asyncio
async def test_executor_skips_downstream_of_gate_skip_output(tmp_path: Path) -> None:
    gate_node = builtin_node_class("gate")

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"gate": gate_node, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "validate",
                "type": "gate",
                "inputs": {
                    "value": {"value": ""},
                    "condition_mode": {"value": "is_not_empty"},
                    "on_fail": {"value": "skip"},
                },
                "outputs": {"output": {}, "passed": {}},
            },
            {"id": "downstream", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "validate", "target_node": "downstream", "source_output": "output", "target_input": "value"},
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("gate-skip", workflow, force=True)

    assert result["status"] == "completed"
    assert result["outputs"]["validate"] == {"output": None, "passed": False}
    assert result["node_results"]["downstream"]["status"] == "skipped"
    assert result["node_results"]["downstream"]["reason"] == "inactive_branch"
    assert RecordingNode.calls == []


@pytest.mark.asyncio
async def test_merge_append_strategy_flattens_inputs() -> None:
    node = builtin_node_class("merge")()

    result = await node.run(
        num_inputs=4,
        strategy="append",
        input_0=["fastqc", "flagstat"],
        input_1="qualimap",
        input_2=None,
        input_3=("multiqc",),
    )

    assert result["outputs"] == {
        "merged": ["fastqc", "flagstat", "qualimap", "multiqc"],
        "received_count": 3,
    }


@pytest.mark.asyncio
async def test_merge_dict_merge_and_last_valid_strategies() -> None:
    node = builtin_node_class("merge")()

    dict_result = await node.run(
        num_inputs=3,
        strategy="dict_merge",
        input_0={"sample": "S1", "reads": 100},
        input_1={"reads": 120},
        input_2=None,
    )
    last_result = await node.run(
        num_inputs=4,
        strategy="last_valid",
        input_0=None,
        input_1="first.vcf",
        input_2=None,
        input_3="fallback.vcf",
    )

    assert dict_result["outputs"] == {"merged": {"sample": "S1", "reads": 120}, "received_count": 2}
    assert last_result["outputs"] == {"merged": "fallback.vcf", "received_count": 2}


@pytest.mark.asyncio
async def test_merge_wait_modes_filter_received_inputs() -> None:
    node = builtin_node_class("merge")()

    any_result = await node.run(
        num_inputs=3,
        strategy="append",
        wait_mode="any",
        input_0=None,
        input_1=["ready"],
        input_2=["late"],
    )
    first_n_result = await node.run(
        num_inputs=4,
        strategy="append",
        wait_mode="first_n",
        wait_n=2,
        input_0=["a"],
        input_1=None,
        input_2=["b"],
        input_3=["c"],
    )

    assert any_result["outputs"] == {"merged": ["ready"], "received_count": 1}
    assert first_n_result["outputs"] == {"merged": ["a", "b"], "received_count": 2}


@pytest.mark.asyncio
async def test_merge_timeout_raises_when_all_expected_inputs_do_not_arrive() -> None:
    node = builtin_node_class("merge")()

    with pytest.raises(RuntimeError, match="Merge timed out"):
        await node.run(
            num_inputs=3,
            strategy="append",
            wait_mode="all",
            timeout=0.001,
            input_0=["ready"],
        )


@pytest.mark.asyncio
async def test_merge_timeout_input_says_it_does_not_wait() -> None:
    node_class = builtin_node_class("merge")
    description = node_class.INPUT_TYPES()["optional"]["timeout"][1]["description"]

    assert "does not wait" in description


@pytest.mark.asyncio
async def test_merge_keeps_missing_branches_when_ignore_none_is_off() -> None:
    node = builtin_node_class("merge")()

    appended = await node.run(num_inputs=2, strategy="append", ignore_none=False, input_0=None, input_1=[1, 2])
    zipped = await node.run(num_inputs=2, strategy="zip", ignore_none=False, input_0=None, input_1=[1, 2])

    assert appended["outputs"]["merged"] == [None, 1, 2]
    assert zipped["outputs"]["merged"] == [(None, 1), (None, 2)]


@pytest.mark.asyncio
async def test_merge_zip_and_interleave_strategies() -> None:
    node = builtin_node_class("merge")()

    zip_result = await node.run(num_inputs=2, strategy="zip", input_0=["S1", "S2"], input_1=[10, 20])
    interleave_result = await node.run(
        num_inputs=3,
        strategy="interleave",
        input_0=["chr1", "chr2"],
        input_1=["chrX"],
        input_2="single",
    )

    assert zip_result["outputs"] == {"merged": [("S1", 10), ("S2", 20)], "received_count": 2}
    assert interleave_result["outputs"] == {
        "merged": ["chr1", "chrX", "single", "chr2", "single"],
        "received_count": 3,
    }


@pytest.mark.asyncio
async def test_executor_fans_in_two_branches_with_merge_node(tmp_path: Path) -> None:
    merge_node = builtin_node_class("merge")

    class ConstantNode:
        NODE_ID = "constant"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"constant": ConstantNode, "merge": merge_node}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "fastqc", "type": "constant", "inputs": {"value": {"value": "fastqc.zip"}}, "outputs": {"out": {}}},
            {"id": "flagstat", "type": "constant", "inputs": {"value": {"value": "flagstat.txt"}}, "outputs": {"out": {}}},
            {
                "id": "merge_reports",
                "type": "merge",
                "inputs": {
                    "num_inputs": {"value": 2},
                    "strategy": {"value": "append"},
                },
                "outputs": {"merged": {}, "received_count": {}},
            },
        ],
        "edges": [
            {"source_node": "fastqc", "target_node": "merge_reports", "source_output": "out", "target_input": "input_0"},
            {"source_node": "flagstat", "target_node": "merge_reports", "source_output": "out", "target_input": "input_1"},
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("merge-fanin", workflow, force=True)

    assert result["status"] == "completed"
    assert result["outputs"]["merge_reports"] == {
        "merged": ["fastqc.zip", "flagstat.txt"],
        "received_count": 2,
    }


@pytest.mark.asyncio
async def test_executor_runs_merge_fanin_after_inactive_conditional_branch(tmp_path: Path) -> None:
    if_node = builtin_node_class("if_condition")
    merge_node = builtin_node_class("merge")

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"if_condition": if_node, "merge": merge_node}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "route",
                "type": "if_condition",
                "inputs": {
                    "value": {"value": "selected-result"},
                    "condition_mode": {"value": "not_empty"},
                    "compare_to": {"value": ""},
                },
                "outputs": {"true": {}, "false": {}, "condition_result": {}},
            },
            {
                "id": "merge_selected",
                "type": "merge",
                "inputs": {
                    "num_inputs": {"value": 2},
                    "strategy": {"value": "append"},
                    "wait_mode": {"value": "any"},
                },
                "outputs": {"merged": {}, "received_count": {}},
            },
        ],
        "edges": [
            {"source_node": "route", "target_node": "merge_selected", "source_output": "true", "target_input": "input_0"},
            {"source_node": "route", "target_node": "merge_selected", "source_output": "false", "target_input": "input_1"},
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("merge-inactive-branch", workflow, force=True)

    assert result["status"] == "completed"
    assert result["node_results"]["merge_selected"]["status"] == "completed"
    assert result["outputs"]["merge_selected"] == {
        "merged": ["selected-result"],
        "received_count": 1,
    }


@pytest.mark.asyncio
async def test_delay_wait_zero_delay_passes_value_through() -> None:
    node = builtin_node_class("delay_wait")()

    result = await node.run(mode="delay", delay_seconds=0, value="sample-ready")

    assert result["outputs"]["value"] == "sample-ready"
    assert result["outputs"]["condition_met"] is True
    assert result["outputs"]["actual_wait_seconds"] >= 0


@pytest.mark.asyncio
async def test_delay_wait_file_exists_succeeds_when_file_present(tmp_path: Path) -> None:
    node = builtin_node_class("delay_wait")()
    marker = tmp_path / "done.txt"
    marker.write_text("ok", encoding="utf-8")

    result = await node.run(
        mode="file_exists",
        watch_path=str(marker),
        poll_interval=0.01,
        max_wait=0.1,
        value=str(marker),
    )

    assert result["outputs"]["value"] == str(marker)
    assert result["outputs"]["condition_met"] is True


@pytest.mark.asyncio
async def test_delay_wait_timeout_can_pass_through(tmp_path: Path) -> None:
    node = builtin_node_class("delay_wait")()

    result = await node.run(
        mode="file_exists",
        watch_path=str(tmp_path / "missing.done"),
        poll_interval=0.01,
        max_wait=0.02,
        on_timeout="pass_through",
        value="continue",
    )

    assert result["outputs"]["value"] == "continue"
    assert result["outputs"]["condition_met"] is False
    assert result["outputs"]["actual_wait_seconds"] >= 0


@pytest.mark.asyncio
async def test_delay_wait_timeout_raises_by_default(tmp_path: Path) -> None:
    node = builtin_node_class("delay_wait")()

    with pytest.raises(RuntimeError, match="Delay / Wait timed out"):
        await node.run(
            mode="file_exists",
            watch_path=str(tmp_path / "missing.done"),
            poll_interval=0.01,
            max_wait=0.02,
            on_timeout="error",
        )


@pytest.mark.asyncio
async def test_delay_wait_poll_url_uses_shared_http_client(monkeypatch: pytest.MonkeyPatch) -> None:
    node = builtin_node_class("delay_wait")()
    from bionodulo.nodes.builtin.flow_control_family import adapter as module

    calls: list[dict[str, Any]] = []

    class FakeClient:
        async def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
            calls.append({"method": method, "url": url, **kwargs})
            request = httpx.Request(method, url)
            return httpx.Response(204, request=request)

    monkeypatch.setattr(module, "APIHttpClient", FakeClient)

    result = await node.run(
        mode="poll_url",
        poll_url="https://example.org/ready",
        poll_interval=0,
        max_wait=0.1,
        value="ready",
    )

    assert result["outputs"]["value"] == "ready"
    assert result["outputs"]["condition_met"] is True
    assert calls == [
        {
            "method": "GET",
            "url": "https://example.org/ready",
            "timeout": 2.0,
            "retries": 1,
            "cache_ttl": None,
        }
    ]


@pytest.mark.asyncio
async def test_delay_wait_poll_url_sends_the_query_of_the_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.nodes.builtin.api.http import APIHttpClient
    from bionodulo.nodes.builtin.flow_control_family import adapter as module

    sent: list[str] = []

    async def fake_send(**kwargs: Any) -> httpx.Response:
        request = httpx.Request(kwargs["method"], kwargs["url"], params=kwargs["params"])
        sent.append(str(request.url))
        return httpx.Response(204, request=request)

    class RecordingClient(APIHttpClient):
        def __init__(self) -> None:
            super().__init__(send=fake_send)

    monkeypatch.setattr(module, "APIHttpClient", RecordingClient)
    node_class = builtin_node_class("delay_wait")

    result = await node_class().run(mode="poll_url", poll_url="https://example.org/ready?job=7", max_wait=0.1)

    assert result["outputs"]["condition_met"] is True
    assert sent == ["https://example.org/ready?job=7"]
    # A result made while the query was dropped must not come from the cache.
    assert node_class.CACHE_VERSION == "1.0.0-urlquery"


@pytest.mark.asyncio
async def test_counter_accumulator_increments_shared_loop_state() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    first = await node.run(operation="increment", accumulator_key="samples", _loop_state=loop_state, _iteration=0)
    second = await node.run(operation="increment", accumulator_key="samples", _loop_state=loop_state, _iteration=1)

    assert first["outputs"] == {"value": 1, "count": 0, "accumulator": {"samples": 1}}
    assert second["outputs"] == {"value": 2, "count": 1, "accumulator": {"samples": 2}}
    assert loop_state == {"samples": 2}


@pytest.mark.asyncio
async def test_counter_accumulator_add_and_reset_operations() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    added = await node.run(
        operation="add",
        operand=25,
        initial_value=100,
        accumulator_key="reads",
        _loop_state=loop_state,
        _iteration=3,
    )
    reset = await node.run(
        operation="reset",
        initial_value=10,
        accumulator_key="reads",
        _loop_state=loop_state,
        _iteration=4,
    )

    assert added["outputs"] == {"value": 125, "count": 3, "accumulator": {"reads": 125}}
    assert reset["outputs"] == {"value": 10, "count": 4, "accumulator": {"reads": 10}}


@pytest.mark.asyncio
async def test_counter_accumulator_appends_and_reports_length() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    await node.run(operation="append", operand="S1", accumulator_key="samples", _loop_state=loop_state)
    appended = await node.run(operation="append", operand="S2", accumulator_key="samples", _loop_state=loop_state)
    length = await node.run(operation="length", accumulator_key="samples", _loop_state=loop_state, _iteration=2)

    assert appended["outputs"]["value"] == ["S1", "S2"]
    assert length["outputs"] == {"value": 2, "count": 2, "accumulator": {"samples": ["S1", "S2"]}}
    assert loop_state == {"samples": ["S1", "S2"]}


@pytest.mark.asyncio
async def test_counter_accumulator_length_leaves_the_list_in_place() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {}

    await node.run(operation="append", operand="S1", accumulator_key="samples", _loop_state=loop_state)
    await node.run(operation="length", accumulator_key="samples", _loop_state=loop_state)
    appended = await node.run(operation="append", operand="S2", accumulator_key="samples", _loop_state=loop_state)

    assert appended["outputs"]["value"] == ["S1", "S2"]


@pytest.mark.asyncio
async def test_counter_accumulator_starts_min_max_multiply_and_divide_at_the_first_operand() -> None:
    node = builtin_node_class("counter_accumulator")()

    async def fold(operation: str, operands: list[Any]) -> Any:
        loop_state: dict[str, Any] = {}
        value: Any = None
        for operand in operands:
            result = await node.run(
                operation=operation,
                operand=operand,
                accumulator_key="metric",
                _loop_state=loop_state,
            )
            value = result["outputs"]["value"]
        return value

    assert await fold("min", [5, 3, 8]) == 3
    assert await fold("max", [-5, -3]) == -3
    assert await fold("multiply", [5, 3]) == 15
    assert await fold("divide", [5]) == 5


@pytest.mark.asyncio
async def test_counter_accumulator_read_only_does_not_mutate_state() -> None:
    node = builtin_node_class("counter_accumulator")()
    loop_state: dict[str, Any] = {"reads": 42}

    result = await node.run(
        operation="add",
        operand=10,
        accumulator_key="reads",
        access_mode="read_only",
        _loop_state=loop_state,
        _iteration=7,
    )

    assert result["outputs"] == {"value": 42, "count": 7, "accumulator": {"reads": 42}}
    assert loop_state == {"reads": 42}


@pytest.mark.asyncio
async def test_parallel_for_scatter_chunks_items() -> None:
    node = builtin_node_class("parallel_for")()

    result = await node.run(
        items=["chr1", "chr2", "chr3", "chr4", "chr5"],
        chunk_size=2,
        max_concurrency=3,
        gather="all",
    )

    assert result["outputs"] == {"iteration": None, "results": [], "completed_count": 0, "all_succeeded": False}
    assert result["inactive_outputs"] == ["iteration", "results", "completed_count", "all_succeeded"]
    assert result["flow_control"] == {
        "type": "parallel_for",
        "phase": "scatter",
        "chunks": [["chr1", "chr2"], ["chr3", "chr4"], ["chr5"]],
        "max_concurrency": 3,
        "gather": "all",
        "first_n": 1,
        "sort_key": "",
    }


@pytest.mark.asyncio
async def test_parallel_for_gathers_first_non_null_results() -> None:
    node = builtin_node_class("parallel_for")()

    any_result = await node.run(items=["a", "b"], gather="any", _parallel_results=[None, "ready", "late"])
    first_result = await node.run(
        items=["a", "b", "c"],
        gather="first",
        first_n=2,
        _parallel_results=["one", None, "two", "three"],
    )

    assert any_result["outputs"] == {
        "iteration": None,
        "results": "ready",
        "completed_count": 2,
        "all_succeeded": False,
    }
    assert any_result["inactive_outputs"] == ["iteration"]
    assert first_result["outputs"] == {
        "iteration": None,
        "results": ["one", "two"],
        "completed_count": 3,
        "all_succeeded": False,
    }


@pytest.mark.asyncio
async def test_parallel_for_sorts_dict_results_by_key() -> None:
    node = builtin_node_class("parallel_for")()

    result = await node.run(
        items=["S2", "S1", "S3"],
        gather="sorted",
        sort_key="sample",
        _parallel_results=[
            {"sample": "S2", "vcf": "s2.vcf"},
            None,
            {"sample": "S1", "vcf": "s1.vcf"},
        ],
    )

    assert result["outputs"] == {
        "iteration": None,
        "results": [
            {"sample": "S1", "vcf": "s1.vcf"},
            {"sample": "S2", "vcf": "s2.vcf"},
        ],
        "completed_count": 2,
        "all_succeeded": False,
    }
    assert result["flow_control"]["phase"] == "gather"


@pytest.mark.asyncio
async def test_while_loop_initial_condition_false_converges_without_iteration(tmp_path: Path) -> None:
    node = builtin_node_class("while_loop")()
    marker = tmp_path / "done.txt"
    marker.write_text("ok", encoding="utf-8")

    result = await node.run(condition_mode="file_not_exists", value=str(marker), max_iterations=5)

    assert result["outputs"] == {"iteration": None, "results": [], "iterations": 0, "converged": True}
    assert result["inactive_outputs"] == ["iteration"]
    assert result["flow_control"]["phase"] == "completed"
    assert result["flow_control"]["is_complete"] is True


@pytest.mark.asyncio
async def test_while_loop_initial_condition_true_requests_iteration() -> None:
    node = builtin_node_class("while_loop")()

    result = await node.run(condition_mode="numeric_less", value=1, compare_to="3", max_iterations=5)

    assert result["outputs"] == {"iteration": None, "results": [], "iterations": 0, "converged": False}
    assert result["inactive_outputs"] == ["results", "iterations", "converged", "iteration"]
    assert result["flow_control"]["phase"] == "iterating"
    assert result["flow_control"]["is_complete"] is False
    assert result["flow_control"]["loop_state"]["iteration"] == 0
    assert result["flow_control"]["loop_state"]["max_iterations"] == 5


@pytest.mark.asyncio
async def test_while_loop_iteration_accumulates_result_and_converges() -> None:
    node = builtin_node_class("while_loop")()
    initial = await node.run(condition_mode="numeric_less", value=1, compare_to="3", max_iterations=5)
    loop_state = initial["flow_control"]["loop_state"]

    result = await node.run(
        condition_mode="numeric_less",
        value=4,
        compare_to="3",
        _is_loop_iteration=True,
        _loop_state=loop_state,
        _body_result={"iteration": 1, "score": 4},
    )

    assert result["outputs"] == {
        "iteration": None,
        "results": [{"iteration": 1, "score": 4}],
        "iterations": 1,
        "converged": True,
    }
    assert result["inactive_outputs"] == ["iteration"]
    assert result["flow_control"]["phase"] == "completed"
    assert result["flow_control"]["is_complete"] is True


@pytest.mark.asyncio
async def test_while_loop_honors_check_frequency_between_condition_checks() -> None:
    node = builtin_node_class("while_loop")()
    initial = await node.run(
        condition_mode="numeric_less",
        value=1,
        compare_to="3",
        max_iterations=5,
        check_frequency=2,
    )
    loop_state = initial["flow_control"]["loop_state"]

    first_iteration = await node.run(
        condition_mode="numeric_less",
        value=4,
        compare_to="3",
        _is_loop_iteration=True,
        _loop_state=loop_state,
        _body_result={"iteration": 1, "score": 4},
    )

    assert first_iteration["outputs"] == {
        "iteration": None,
        "results": [{"iteration": 1, "score": 4}],
        "iterations": 1,
        "converged": False,
    }
    assert first_iteration["inactive_outputs"] == ["results", "iterations", "converged", "iteration"]
    assert first_iteration["flow_control"]["phase"] == "iterating"
    assert first_iteration["flow_control"]["is_complete"] is False

    second_iteration = await node.run(
        condition_mode="numeric_less",
        value=4,
        compare_to="3",
        _is_loop_iteration=True,
        _loop_state=first_iteration["flow_control"]["loop_state"],
        _body_result={"iteration": 2, "score": 4},
    )

    assert second_iteration["outputs"] == {
        "iteration": None,
        "results": [
            {"iteration": 1, "score": 4},
            {"iteration": 2, "score": 4},
        ],
        "iterations": 2,
        "converged": True,
    }
    assert second_iteration["flow_control"]["phase"] == "completed"
    assert second_iteration["flow_control"]["is_complete"] is True


@pytest.mark.asyncio
async def test_while_loop_stops_at_max_iterations_without_convergence() -> None:
    node = builtin_node_class("while_loop")()
    initial = await node.run(condition_mode="boolean_is_true", value=True, max_iterations=1)
    loop_state = initial["flow_control"]["loop_state"]

    result = await node.run(
        condition_mode="boolean_is_true",
        value=True,
        _is_loop_iteration=True,
        _loop_state=loop_state,
        _body_result="round-1",
    )

    assert result["outputs"] == {"iteration": None, "results": ["round-1"], "iterations": 1, "converged": False}
    assert result["inactive_outputs"] == ["iteration"]
    assert result["flow_control"]["phase"] == "max_iterations"
    assert result["flow_control"]["is_complete"] is True


@pytest.mark.asyncio
async def test_executor_runs_while_loop_body_until_condition_is_false(tmp_path: Path) -> None:
    while_node = builtin_node_class("while_loop")

    class IncrementNode:
        NODE_ID = "increment"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": type(self).calls}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"while_loop": while_node, "increment": IncrementNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "while_loop",
                "inputs": {
                    "condition_mode": {"value": "numeric_less"},
                    "value": {"value": 0},
                    "compare_to": {"value": "3"},
                    "max_iterations": {"value": 5},
                },
                "outputs": {"iteration": {}, "results": {}, "iterations": {}, "converged": {}},
            },
            {"id": "step", "type": "increment", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "step", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step", "target_node": "loop", "source_output": "out", "target_input": "value"},
            {"source_node": "step", "target_node": "loop", "source_output": "out", "target_input": "_body_result"},
        ],
    }
    IncrementNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("while-loop-body", workflow, force=True)

    assert result["status"] == "completed"
    assert IncrementNode.calls == 3
    assert result["outputs"]["loop"]["results"] == [1, 2, 3]
    assert result["outputs"]["loop"]["iterations"] == 3
    assert result["outputs"]["loop"]["converged"] is True


@pytest.mark.asyncio
async def test_executor_while_loop_honors_break_continue_break_signal(tmp_path: Path) -> None:
    while_node = builtin_node_class("while_loop")
    break_continue_node = builtin_node_class("break_continue")

    class BreakNode:
        NODE_ID = "break_node"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return await break_continue_node().run(
                action="break",
                condition=True,
                value=value,
                reason="stop while loop",
            )

    class SentinelNode:
        NODE_ID = "sentinel"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "while_loop": while_node,
                "break_node": BreakNode,
                "sentinel": SentinelNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "while_loop",
                "inputs": {
                    "condition_mode": {"value": "boolean_is_true"},
                    "value": {"value": True},
                    "max_iterations": {"value": 5},
                },
                "outputs": {"iteration": {}, "results": {}, "iterations": {}, "converged": {}},
            },
            {
                "id": "control",
                "type": "break_node",
                "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}},
            },
            {"id": "sentinel", "type": "sentinel", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "sentinel", "source_output": "value", "target_input": "value"},
            {"source_node": "sentinel", "target_node": "loop", "source_output": "out", "target_input": "_body_result"},
        ],
    }
    BreakNode.calls = 0
    SentinelNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("while-loop-break", workflow, force=True)

    assert result["status"] == "completed"
    assert BreakNode.calls == 1
    assert SentinelNode.calls == 0
    assert result["outputs"]["loop"]["results"] == []
    assert result["outputs"]["loop"]["iterations"] == 1
    assert result["outputs"]["loop"]["converged"] is False


@pytest.mark.asyncio
async def test_executor_while_loop_honors_break_continue_continue_signal(tmp_path: Path) -> None:
    while_node = builtin_node_class("while_loop")
    break_continue_node = builtin_node_class("break_continue")

    class ContinueNode:
        NODE_ID = "continue_node"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return await break_continue_node().run(
                action="continue",
                condition=True,
                value=False,
                reason="finish after skipped body",
            )

    class SentinelNode:
        NODE_ID = "sentinel"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "while_loop": while_node,
                "continue_node": ContinueNode,
                "sentinel": SentinelNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "while_loop",
                "inputs": {
                    "condition_mode": {"value": "boolean_is_true"},
                    "value": {"value": True},
                    "max_iterations": {"value": 5},
                },
                "outputs": {"iteration": {}, "results": {}, "iterations": {}, "converged": {}},
            },
            {
                "id": "control",
                "type": "continue_node",
                "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}},
            },
            {"id": "sentinel", "type": "sentinel", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "sentinel", "source_output": "value", "target_input": "value"},
            {"source_node": "control", "target_node": "loop", "source_output": "value", "target_input": "value"},
            {
                "source_node": "control",
                "target_node": "loop",
                "source_output": "value",
                "target_input": "_body_result",
            },
        ],
    }
    ContinueNode.calls = 0
    SentinelNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("while-loop-continue", workflow, force=True)

    assert result["status"] == "completed"
    assert ContinueNode.calls == 1
    assert SentinelNode.calls == 0
    assert result["outputs"]["loop"]["results"] == []
    assert result["outputs"]["loop"]["iterations"] == 1
    assert result["outputs"]["loop"]["converged"] is True


@pytest.mark.asyncio
async def test_executor_skips_inactive_if_branch_and_descendants(tmp_path: Path) -> None:
    if_node = builtin_node_class("if_condition")

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"if_condition": if_node, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "gate",
                "type": "if_condition",
                "inputs": {
                    "value": {"value": 10},
                    "condition_mode": {"value": "numeric_greater"},
                    "compare_to": {"value": "5"},
                },
                "outputs": {"true": {}, "false": {}, "condition_result": {}},
            },
            {"id": "true_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "false_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "false_descendant", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "gate", "target_node": "true_branch", "source_output": "true", "target_input": "value"},
            {"source_node": "gate", "target_node": "false_branch", "source_output": "false", "target_input": "value"},
            {"source_node": "false_branch", "target_node": "false_descendant", "source_output": "out", "target_input": "value"},
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("if-branches", workflow, force=True)

    assert result["status"] == "completed"
    assert RecordingNode.calls == ["true_branch"]
    assert result["node_results"]["false_branch"]["status"] == "skipped"
    assert result["node_results"]["false_branch"]["reason"] == "inactive_branch"
    assert result["node_results"]["false_descendant"]["status"] == "skipped"
    assert set(result["outputs"]) == {"gate", "true_branch"}


@pytest.mark.asyncio
async def test_executor_skips_branch_marked_inactive_by_branch_meta(tmp_path: Path) -> None:
    class BranchMetaRouterNode:
        NODE_ID = "branch_meta_router"
        RETURN_NAMES = ("true", "false")
        RETURN_TYPES = ("ANY", "ANY")
        ROUTES_FLOW = True

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, context: Any) -> dict[str, Any]:
            return {
                "outputs": {"true": "ALLOW", "false": "BLOCKED"},
                "_branch_meta": {
                    "type": "test_router",
                    "active_ports": ["true"],
                    "inactive_ports": ["false"],
                },
            }

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"branch_meta_router": BranchMetaRouterNode, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "router", "type": "branch_meta_router", "outputs": {"true": {}, "false": {}}},
            {"id": "true_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "false_branch", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "router", "target_node": "true_branch", "source_output": "true", "target_input": "value"},
            {"source_node": "router", "target_node": "false_branch", "source_output": "false", "target_input": "value"},
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("branch-meta", workflow, force=True)

    assert result["status"] == "completed"
    assert RecordingNode.calls == ["true_branch"]
    assert result["node_results"]["false_branch"]["status"] == "skipped"
    assert result["node_results"]["false_branch"]["reason"] == "inactive_branch"
    assert set(result["outputs"]) == {"router", "true_branch"}


@pytest.mark.asyncio
async def test_executor_derives_inactive_branch_from_branch_meta_active_ports(tmp_path: Path) -> None:
    class ActivePortsRouterNode:
        NODE_ID = "active_ports_router"
        RETURN_NAMES = ("selected", "blocked")
        RETURN_TYPES = ("ANY", "ANY")
        ROUTES_FLOW = True

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, context: Any) -> dict[str, Any]:
            return {
                "outputs": {"selected": "ALLOW", "blocked": "BLOCKED"},
                "_branch_meta": {
                    "type": "test_router",
                    "active_ports": ["selected"],
                },
            }

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"active_ports_router": ActivePortsRouterNode, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "router", "type": "active_ports_router", "outputs": {"selected": {}, "blocked": {}}},
            {"id": "selected_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "blocked_branch", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {
                "source_node": "router",
                "target_node": "selected_branch",
                "source_output": "selected",
                "target_input": "value",
            },
            {
                "source_node": "router",
                "target_node": "blocked_branch",
                "source_output": "blocked",
                "target_input": "value",
            },
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("branch-meta-active-ports", workflow, force=True)

    assert result["status"] == "completed"
    assert RecordingNode.calls == ["selected_branch"]
    assert result["node_results"]["blocked_branch"]["status"] == "skipped"
    assert result["node_results"]["blocked_branch"]["reason"] == "inactive_branch"
    assert set(result["outputs"]) == {"router", "selected_branch"}


@pytest.mark.asyncio
async def test_executor_skips_nodes_listed_in_branch_meta_skip_downstream(tmp_path: Path) -> None:
    class SkipDownstreamRouterNode:
        NODE_ID = "skip_downstream_router"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        ROUTES_FLOW = True

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, context: Any) -> dict[str, Any]:
            return {
                "outputs": {"out": "ALLOW"},
                "_branch_meta": {
                    "type": "test_router",
                    "skip_downstream": ["blocked_branch"],
                },
            }

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"skip_downstream_router": SkipDownstreamRouterNode, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "router", "type": "skip_downstream_router", "outputs": {"out": {}}},
            {"id": "allowed_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "blocked_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "blocked_descendant", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "router", "target_node": "allowed_branch", "source_output": "out", "target_input": "value"},
            {"source_node": "router", "target_node": "blocked_branch", "source_output": "out", "target_input": "value"},
            {
                "source_node": "blocked_branch",
                "target_node": "blocked_descendant",
                "source_output": "out",
                "target_input": "value",
            },
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("branch-meta-skip-downstream", workflow, force=True)

    assert result["status"] == "completed"
    assert RecordingNode.calls == ["allowed_branch"]
    assert result["node_results"]["blocked_branch"]["status"] == "skipped"
    assert result["node_results"]["blocked_branch"]["reason"] == "skip_downstream"
    assert result["node_results"]["blocked_descendant"]["status"] == "skipped"
    assert result["node_results"]["blocked_descendant"]["reason"] == "inactive_branch"
    assert set(result["outputs"]) == {"router", "allowed_branch"}


@pytest.mark.asyncio
async def test_executor_skips_inactive_switch_outputs(tmp_path: Path) -> None:
    switch_node = builtin_node_class("switch")

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"switch": switch_node, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "route",
                "type": "switch",
                "inputs": {
                    "value": {"value": "rna"},
                    "cases": {"value": "dna,rna,protein"},
                    "passthrough_data": {"value": "sample-42"},
                },
                "outputs": {"output_1": {}, "output_2": {}, "output_3": {}, "output_4": {}, "default": {}},
            },
            {"id": "dna_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "rna_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "default_branch", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "route", "target_node": "dna_branch", "source_output": "output_1", "target_input": "value"},
            {"source_node": "route", "target_node": "rna_branch", "source_output": "output_2", "target_input": "value"},
            {"source_node": "route", "target_node": "default_branch", "source_output": "default", "target_input": "value"},
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("switch-branches", workflow, force=True)

    assert result["status"] == "completed"
    assert RecordingNode.calls == ["rna_branch"]
    assert result["node_results"]["dna_branch"]["status"] == "skipped"
    assert result["node_results"]["default_branch"]["status"] == "skipped"
    assert result["outputs"]["rna_branch"] == {"out": "sample-42"}


@pytest.mark.asyncio
async def test_executor_skips_inactive_switch_rule_outputs(tmp_path: Path) -> None:
    switch_node = builtin_node_class("switch")

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"switch": switch_node, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "route",
                "type": "switch",
                "inputs": {
                    "value": {"value": "tumor_RNA"},
                    "rules": {
                        "value": json.dumps([
                            {"branch_index": 0, "match_type": "contains", "pattern": "tumor"},
                            {"branch_index": 2, "match_type": "regex", "pattern": "RNA$"},
                        ])
                    },
                    "match_mode": {"value": "all"},
                    "fallback": {"value": "drop"},
                    "passthrough_data": {"value": "sample.tsv"},
                },
                "outputs": {"output_1": {}, "output_2": {}, "output_3": {}, "output_4": {}, "default": {}},
            },
            {"id": "tumor_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "normal_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "rna_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "default_branch", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "route", "target_node": "tumor_branch", "source_output": "output_1", "target_input": "value"},
            {"source_node": "route", "target_node": "normal_branch", "source_output": "output_2", "target_input": "value"},
            {"source_node": "route", "target_node": "rna_branch", "source_output": "output_3", "target_input": "value"},
            {"source_node": "route", "target_node": "default_branch", "source_output": "default", "target_input": "value"},
        ],
    }
    RecordingNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("switch-rule-branches", workflow, force=True)

    assert result["status"] == "completed"
    # Active branches may execute in either order (they are independent nodes
    # running concurrently once node bodies are thread-offloaded); the contract
    # under test is that the inactive normal/default branches never ran.
    assert sorted(RecordingNode.calls) == ["rna_branch", "tumor_branch"]
    assert result["node_results"]["normal_branch"]["status"] == "skipped"
    assert result["node_results"]["default_branch"]["status"] == "skipped"
    assert result["outputs"]["tumor_branch"] == {"out": "sample.tsv"}
    assert result["outputs"]["rna_branch"] == {"out": "sample.tsv"}


@pytest.mark.asyncio
async def test_cached_flow_control_preserves_inactive_outputs(tmp_path: Path) -> None:
    if_node = builtin_node_class("if_condition")

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"if_condition": if_node, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "gate",
                "type": "if_condition",
                "inputs": {
                    "value": {"value": "ready"},
                    "condition_mode": {"value": "not_empty"},
                    "compare_to": {"value": ""},
                },
                "outputs": {"true": {}, "false": {}, "condition_result": {}},
            },
            {"id": "true_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "false_branch", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "gate", "target_node": "true_branch", "source_output": "true", "target_input": "value"},
            {"source_node": "gate", "target_node": "false_branch", "source_output": "false", "target_input": "value"},
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    RecordingNode.calls = []
    first = await executor.execute("first", workflow)
    assert first["status"] == "completed"
    assert RecordingNode.calls == ["true_branch"]

    RecordingNode.calls = []
    second = await executor.execute("second", workflow)

    assert second["status"] == "completed"
    assert second["node_results"]["gate"]["status"] == "cached"
    assert second["node_results"]["true_branch"]["status"] == "cached"
    assert second["node_results"]["false_branch"]["status"] == "skipped"
    assert second["outputs"]["true_branch"] == {"out": "ready"}
    assert RecordingNode.calls == []


@pytest.mark.asyncio
async def test_cached_flow_control_preserves_skip_downstream(tmp_path: Path) -> None:
    class SkipDownstreamRouterNode:
        NODE_ID = "skip_downstream_router"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        ROUTES_FLOW = True
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {}, "hidden": {}}

        async def run(self, context: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {
                "outputs": {"out": "ALLOW"},
                "_branch_meta": {
                    "type": "test_router",
                    "skip_downstream": ["blocked_branch"],
                },
            }

    class RecordingNode:
        NODE_ID = "record"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[str] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(context.node_id)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"skip_downstream_router": SkipDownstreamRouterNode, "record": RecordingNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "router", "type": "skip_downstream_router", "outputs": {"out": {}}},
            {"id": "allowed_branch", "type": "record", "outputs": {"out": {}}},
            {"id": "blocked_branch", "type": "record", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "router", "target_node": "allowed_branch", "source_output": "out", "target_input": "value"},
            {"source_node": "router", "target_node": "blocked_branch", "source_output": "out", "target_input": "value"},
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    SkipDownstreamRouterNode.calls = 0
    RecordingNode.calls = []
    first = await executor.execute("first", workflow)
    assert first["status"] == "completed"
    assert SkipDownstreamRouterNode.calls == 1
    assert RecordingNode.calls == ["allowed_branch"]

    RecordingNode.calls = []
    second = await executor.execute("second", workflow)

    assert second["status"] == "completed"
    assert second["node_results"]["router"]["status"] == "cached"
    assert second["node_results"]["allowed_branch"]["status"] == "cached"
    assert second["node_results"]["blocked_branch"]["status"] == "skipped"
    assert second["node_results"]["blocked_branch"]["reason"] == "skip_downstream"
    assert SkipDownstreamRouterNode.calls == 1
    assert RecordingNode.calls == []


@pytest.mark.asyncio
async def test_executor_runs_foreach_body_subgraph_for_each_item(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append((context.node_id, value))
            return {"outputs": {"out": f"{context.node_id}:{value}"}}

    class CollectorNode:
        NODE_ID = "collector"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "body": BodyNode,
                "collector": CollectorNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                    "max_iterations": {"value": 10},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {"id": "step_a", "type": "body", "outputs": {"out": {}}},
            {"id": "step_b", "type": "body", "outputs": {"out": {}}},
            {"id": "after_loop", "type": "collector", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "step_a", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step_a", "target_node": "step_b", "source_output": "out", "target_input": "value"},
            {"source_node": "step_b", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
            {"source_node": "loop", "target_node": "after_loop", "source_output": "results", "target_input": "value"},
        ],
    }
    BodyNode.calls = []
    CollectorNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-body", workflow, force=True)

    expected_results = [
        "step_b:step_a:S1",
        "step_b:step_a:S2",
        "step_b:step_a:S3",
    ]
    assert result["status"] == "completed"
    assert BodyNode.calls == [
        ("step_a", "S1"),
        ("step_b", "step_a:S1"),
        ("step_a", "S2"),
        ("step_b", "step_a:S2"),
        ("step_a", "S3"),
        ("step_b", "step_a:S3"),
    ]
    assert result["outputs"]["loop"]["iteration"] is None
    assert result["outputs"]["loop"]["results"] == expected_results
    assert result["outputs"]["loop"]["count"] == 3
    assert result["outputs"]["loop"]["all_succeeded"] is True
    assert CollectorNode.calls == [expected_results]
    assert result["outputs"]["after_loop"] == {"out": expected_results}


@pytest.mark.asyncio
async def test_executor_runs_parallel_for_body_subgraph_and_gathers_results(tmp_path: Path) -> None:
    parallel_for_node = builtin_node_class("parallel_for")

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append((context.node_id, value))
            return {"outputs": {"out": f"{context.node_id}:{value}"}}

    class CollectorNode:
        NODE_ID = "collector"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": value}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "parallel_for": parallel_for_node,
                "body": BodyNode,
                "collector": CollectorNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "fanout",
                "type": "parallel_for",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "chunk_size": {"value": 1},
                    "max_concurrency": {"value": 2},
                    "gather": {"value": "all"},
                },
                "outputs": {"iteration": {}, "results": {}, "completed_count": {}, "all_succeeded": {}},
            },
            {"id": "step_a", "type": "body", "outputs": {"out": {}}},
            {"id": "step_b", "type": "body", "outputs": {"out": {}}},
            {"id": "after_fanout", "type": "collector", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "fanout", "target_node": "step_a", "source_output": "iteration", "target_input": "value"},
            {"source_node": "step_a", "target_node": "step_b", "source_output": "out", "target_input": "value"},
            {"source_node": "step_b", "target_node": "fanout", "source_output": "out", "target_input": "_parallel_results"},
            {"source_node": "fanout", "target_node": "after_fanout", "source_output": "results", "target_input": "value"},
        ],
    }
    BodyNode.calls = []
    CollectorNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("parallel-for-body", workflow, force=True)

    expected_results = [
        "step_b:step_a:S1",
        "step_b:step_a:S2",
        "step_b:step_a:S3",
    ]
    assert result["status"] == "completed"
    # Iterations run concurrently (max_concurrency=2), so cross-iteration call
    # order is completion timing, not contract. Within ONE iteration the body
    # order is sequential: step_a always completes before step_b of the same
    # item. The gathered `results` order below is the real contract.
    assert len(BodyNode.calls) == 6
    assert {node_id for node_id, _ in BodyNode.calls} == {"step_a", "step_b"}
    for item in ("S1", "S2", "S3"):
        a_index = BodyNode.calls.index(("step_a", item))
        b_index = BodyNode.calls.index(("step_b", f"step_a:{item}"))
        assert a_index < b_index, (item, a_index, b_index)
    assert result["outputs"]["fanout"]["iteration"] is None
    assert result["outputs"]["fanout"]["results"] == expected_results
    assert result["outputs"]["fanout"]["completed_count"] == 3
    assert result["outputs"]["fanout"]["all_succeeded"] is True
    assert CollectorNode.calls == [expected_results]
    assert result["outputs"]["after_fanout"] == {"out": expected_results}


@pytest.mark.asyncio
async def test_executor_parallel_for_honors_max_concurrency_and_preserves_result_order(tmp_path: Path) -> None:
    parallel_for_node = builtin_node_class("parallel_for")
    two_active = asyncio.Event()

    class SlowBodyNode:
        NODE_ID = "slow_body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        active = 0
        max_active = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            type(self).active += 1
            type(self).max_active = max(type(self).max_active, type(self).active)
            try:
                if type(self).active == 2:
                    two_active.set()
                try:
                    await asyncio.wait_for(two_active.wait(), timeout=30)
                finally:
                    # When no second step came, the later ones need not wait as long.
                    two_active.set()
                # Time for a wrong third step to show up. A slow machine can
                # only miss it here, never report one that is not there.
                await asyncio.sleep(0.02)
                return {"outputs": {"out": f"done:{value}"}}
            finally:
                type(self).active -= 1

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "parallel_for": parallel_for_node,
                "slow_body": SlowBodyNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "fanout",
                "type": "parallel_for",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3", "S4"]},
                    "chunk_size": {"value": 1},
                    "max_concurrency": {"value": 2},
                    "gather": {"value": "all"},
                },
                "outputs": {"iteration": {}, "results": {}, "completed_count": {}, "all_succeeded": {}},
            },
            {"id": "body", "type": "slow_body", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "fanout", "target_node": "body", "source_output": "iteration", "target_input": "value"},
            {"source_node": "body", "target_node": "fanout", "source_output": "out", "target_input": "_parallel_results"},
        ],
    }
    SlowBodyNode.active = 0
    SlowBodyNode.max_active = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("parallel-for-concurrency", workflow, force=True)

    assert result["status"] == "completed"
    assert SlowBodyNode.max_active == 2
    assert result["outputs"]["fanout"]["results"] == ["done:S1", "done:S2", "done:S3", "done:S4"]
    assert result["outputs"]["fanout"]["completed_count"] == 4
    assert result["outputs"]["fanout"]["all_succeeded"] is True


@pytest.mark.asyncio
async def test_executor_foreach_injects_shared_loop_state_and_iteration_for_counter_accumulator(
    tmp_path: Path,
) -> None:
    registry = shared_builtin_registry()
    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                    "max_iterations": {"value": 10},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {
                "id": "accumulate",
                "type": "counter_accumulator",
                "inputs": {
                    "operation": {"value": "append"},
                    "accumulator_key": {"value": "samples"},
                },
                "outputs": {"value": {}, "count": {}, "accumulator": {}},
            },
        ],
        "edges": [
            {
                "source_node": "loop",
                "target_node": "accumulate",
                "source_output": "iteration",
                "target_input": "operand",
            },
            {
                "source_node": "accumulate",
                "target_node": "loop",
                "source_output": "value",
                "target_input": "body_result",
            },
        ],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry)

    result = await executor.execute("foreach-counter", workflow, force=True)

    assert result["status"] == "completed"
    assert result["outputs"]["loop"]["results"] == [
        ["S1"],
        ["S1", "S2"],
        ["S1", "S2", "S3"],
    ]
    assert result["outputs"]["loop"]["count"] == 3


@pytest.mark.asyncio
async def test_executor_foreach_continue_skips_remaining_body_for_iteration(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")
    break_continue_node = builtin_node_class("break_continue")

    class ContinueOnS2Node:
        NODE_ID = "continue_on_s2"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return await break_continue_node().run(
                action="continue",
                condition=value == "S2",
                value=value,
                reason="skip S2",
            )

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "continue_on_s2": ContinueOnS2Node,
                "body": BodyNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {"id": "control", "type": "continue_on_s2", "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}}},
            {"id": "body", "type": "body", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "body", "source_output": "value", "target_input": "value"},
            {"source_node": "body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    ContinueOnS2Node.calls = []
    BodyNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-continue", workflow, force=True)

    assert result["status"] == "completed"
    assert ContinueOnS2Node.calls == ["S1", "S2", "S3"]
    assert BodyNode.calls == ["S1", "S3"]
    assert result["outputs"]["loop"]["results"] == ["processed:S1", "processed:S3"]
    assert result["outputs"]["loop"]["count"] == 3
    assert result["outputs"]["loop"]["all_succeeded"] is True


@pytest.mark.asyncio
async def test_executor_foreach_break_stops_remaining_iterations(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")
    break_continue_node = builtin_node_class("break_continue")

    class BreakOnS2Node:
        NODE_ID = "break_on_s2"
        RETURN_NAMES = ("signal", "value", "triggered", "reason")
        RETURN_TYPES = ("STRING", "ANY", "BOOLEAN", "STRING")
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return await break_continue_node().run(
                action="break",
                condition=value == "S2",
                value=value,
                reason="stop at S2",
            )

    class BodyNode:
        NODE_ID = "body"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[Any] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append(value)
            return {"outputs": {"out": f"processed:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "break_on_s2": BreakOnS2Node,
                "body": BodyNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {"id": "control", "type": "break_on_s2", "outputs": {"signal": {}, "value": {}, "triggered": {}, "reason": {}}},
            {"id": "body", "type": "body", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "control", "source_output": "iteration", "target_input": "value"},
            {"source_node": "control", "target_node": "body", "source_output": "value", "target_input": "value"},
            {"source_node": "body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    BreakOnS2Node.calls = []
    BodyNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-break", workflow, force=True)

    assert result["status"] == "completed"
    assert BreakOnS2Node.calls == ["S1", "S2"]
    assert BodyNode.calls == ["S1"]
    assert result["outputs"]["loop"]["results"] == ["processed:S1"]
    assert result["outputs"]["loop"]["count"] == 2
    assert result["outputs"]["loop"]["all_succeeded"] is True


@pytest.mark.asyncio
async def test_executor_foreach_body_honors_inactive_branch_outputs(tmp_path: Path) -> None:
    foreach_node = builtin_node_class("foreach")
    if_node = builtin_node_class("if_condition")

    class BranchRecorderNode:
        NODE_ID = "branch_recorder"
        RETURN_NAMES = ("out",)
        RETURN_TYPES = ("ANY",)
        calls: list[tuple[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, value: Any) -> dict[str, Any]:
            self.calls.append((context.node_id, value))
            return {"outputs": {"out": f"{context.node_id}:{value}"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {
                "foreach": foreach_node,
                "if_condition": if_node,
                "branch_recorder": BranchRecorderNode,
            }.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "loop",
                "type": "foreach",
                "inputs": {
                    "items": {"value": ["S1", "S2", "S3"]},
                    "iteration_mode": {"value": "single"},
                    "collect_mode": {"value": "list"},
                },
                "outputs": {"iteration": {}, "results": {}, "count": {}, "all_succeeded": {}},
            },
            {
                "id": "route",
                "type": "if_condition",
                "inputs": {
                    "condition_mode": {"value": "string_equal"},
                    "compare_to": {"value": "S2"},
                },
                "outputs": {"true": {}, "false": {}, "condition_result": {}},
            },
            {"id": "true_body", "type": "branch_recorder", "outputs": {"out": {}}},
            {"id": "false_body", "type": "branch_recorder", "outputs": {"out": {}}},
        ],
        "edges": [
            {"source_node": "loop", "target_node": "route", "source_output": "iteration", "target_input": "value"},
            {"source_node": "route", "target_node": "true_body", "source_output": "true", "target_input": "value"},
            {"source_node": "route", "target_node": "false_body", "source_output": "false", "target_input": "value"},
            {"source_node": "true_body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
            {"source_node": "false_body", "target_node": "loop", "source_output": "out", "target_input": "body_result"},
        ],
    }
    BranchRecorderNode.calls = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("foreach-branch-routing", workflow, force=True)

    assert result["status"] == "completed"
    assert BranchRecorderNode.calls == [
        ("false_body", "S1"),
        ("true_body", "S2"),
        ("false_body", "S3"),
    ]
    assert result["outputs"]["loop"]["results"] == [
        "false_body:S1",
        "true_body:S2",
        "false_body:S3",
    ]


def test_file_conditions_treat_non_path_values_as_non_files(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.flow_control_family.adapter import _safe_file_exists

    real = tmp_path / "marker.json"
    real.write_text("{}", encoding="utf-8")
    assert _safe_file_exists(str(real)) is True
    assert _safe_file_exists("A" * 5000) is False
    blob = '{"cds": "' + "ATG" * 400 + '"}'
    assert _safe_file_exists(blob) is False
    assert _safe_file_exists(None) is False
    assert _safe_file_exists("") is False


@pytest.mark.asyncio
async def test_while_loop_survives_non_path_feedback_value(tmp_path: Path) -> None:
    from bionodulo.nodes.builtin.flow_control_family.adapter import _WhileLoopContract

    blob = '{"best": "' + "ATG" * 400 + '"}'
    node = _WhileLoopContract()
    result = await node.run(
        value=blob,
        condition_mode="file_not_exists",
        max_iterations=3,
        check_frequency=1,
    )
    outputs = result["outputs"]
    assert outputs["converged"] is False


@pytest.mark.asyncio
async def test_while_loop_patience_tolerates_plateau_before_completing() -> None:
    """Convergence stopping with patience: a condition failing for a few
    iterations must not stop the loop early, and a recovery must reset the
    failure count; only patience+1 consecutive failures complete it."""
    node = builtin_node_class("while_loop")()

    def state_from(result: dict) -> dict:
        return result["flow_control"]["loop_state"]

    # Iteration 0 (initial call) initialises state with patience=2.
    result = await node.run(
        condition_mode="numeric_greater",
        value=1.0,
        compare_to="0.5",
        max_iterations=50,
        patience=2,
    )
    state = state_from(result)

    async def iterate(value: float, state: dict) -> dict:
        return await node.run(
            condition_mode="numeric_greater",
            value=value,
            compare_to="0.5",
            _loop_state=dict(state),
            _is_loop_iteration=True,
        )

    # Plateau: two failed conditions (0.0 <= 0.5) tolerated with patience=2.
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"], "first failure must be tolerated"
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"], "second failure must be tolerated"
    # Recovery resets the counter.
    r = await iterate(1.0, state)

    state = state_from(r)
    assert not state["is_complete"]
    assert state.get("consecutive_failures", 0) == 0
    # Three consecutive failures (patience 2 + 1) complete the loop.
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = state_from(r)
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = state_from(r)
    assert state["is_complete"], "patience+1 consecutive failures must complete"
    assert r["outputs"]["converged"] is True


@pytest.mark.asyncio
async def test_while_loop_condition_operand_separate_from_value() -> None:
    """Convergence stopping: the condition operand is distinct from the data
    carried by 'value' (foreach items, loop-carried payloads).

    Design loops use 'value' to carry pair data through wl.iteration into the
    body; wiring best_so_far.improved into the SAME port breaks that flow. A
    dedicated 'condition' input stops the loop without touching data flow.
    """
    node = builtin_node_class("while_loop")()

    # Initial call: value is the data payload (a dict), condition is PI.
    result = await node.run(
        condition_mode="numeric_greater",
        value={"pair": "egfp__s13"},
        condition=3.14159,
        compare_to="0.5",
        max_iterations=50,
        patience=2,
    )
    state = result["flow_control"]["loop_state"]
    assert not state["is_complete"], "PI condition must start the loop"

    async def iterate(condition, state):
        return await node.run(
            condition_mode="numeric_greater",
            value={"pair": "egfp__s13"},
            condition=condition,
            compare_to="0.5",
            _loop_state=dict(state),
            _is_loop_iteration=True,
        )

    # Plateau on the condition; the value payload rides along untouched.
    r = await iterate(0.0, state)

    state = r["flow_control"]["loop_state"]
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = r["flow_control"]["loop_state"]
    assert not state["is_complete"]
    r = await iterate(0.0, state)

    state = r["flow_control"]["loop_state"]
    assert state["is_complete"], "patience+1 consecutive failures complete"
    assert r["outputs"]["converged"] is True


def test_best_so_far_joins_winning_sequence(tmp_path):
    """The e3 data-contract fix: with a candidates pool wired, the best record
    carries best_cds (the winning candidate's sequence), so downstream FASTA
    conversion of the winning design works. Seen live when the learned-
    evaluator leg died on "Column(s) not found: best_cds"."""
    import asyncio
    import json
    from types import SimpleNamespace

    from bionodulo.nodes.builtin.ml_design_family.best_so_far import BestSoFarNode

    pool = tmp_path / "candidates.tsv"
    pool.write_text(
        "id\tcds\tcomposite\ncand_1\tATGAAA\t1.2\ncand_2\tATGCCC\t1.9\n",
        encoding="utf-8",
    )
    ranked = tmp_path / "ranked.tsv"
    ranked.write_text(
        "id\tcomposite\ncand_2\t1.9\ncand_1\t1.2\n",
        encoding="utf-8",
    )
    node = BestSoFarNode()
    ctx = SimpleNamespace(node_dir=str(tmp_path))
    best_path, improved, score = asyncio.run(
        node.run(context=ctx, incoming=str(ranked), candidates=str(pool), mode="maximize", key="composite")
    )
    best = json.loads(Path(best_path).read_text(encoding="utf-8"))
    assert improved is True and score == 1.9
    assert best["id"] == "cand_2"
    assert best["best_cds"] == "ATGCCC"


def test_best_so_far_sequence_join_tolerates_missing_pool(tmp_path):
    """No candidates wired, or no sequence column, or no matching row: the best
    record is unchanged and nothing raises (backward-compatible behavior)."""
    import asyncio
    import json
    from types import SimpleNamespace

    from bionodulo.nodes.builtin.ml_design_family.best_so_far import BestSoFarNode

    ranked = tmp_path / "ranked.tsv"
    ranked.write_text("id\tcomposite\ncand_1\t1.5\n", encoding="utf-8")
    node = BestSoFarNode()
    ctx = SimpleNamespace(node_dir=str(tmp_path))

    # no candidates input at all
    best_path, _, _ = asyncio.run(
        node.run(context=ctx, incoming=str(ranked), mode="maximize", key="composite")
    )
    best = json.loads(Path(best_path).read_text(encoding="utf-8"))
    assert "best_cds" not in best

    # pool without the winning id
    pool = tmp_path / "pool.tsv"
    pool.write_text("id\tcds\nother\tATG\n", encoding="utf-8")
    best_path, _, _ = asyncio.run(
        node.run(context=ctx, incoming=str(ranked), candidates=str(pool), mode="maximize", key="composite")
    )
    best = json.loads(Path(best_path).read_text(encoding="utf-8"))
    assert "best_cds" not in best


@pytest.mark.parametrize(
    ("error", "name"),
    [
        ("Command failed (exit 1): samtools: could not open in.bam", "tool_error"),
        ("Command failed (exit 1): the server connection timed out", "tool_error"),
        ("Node timed out after 5s", "timeout"),
        ("HTTP request failed: timed out", "timeout"),
        ("Input validation failed: input_bam is required", "validation"),
    ],
)
@pytest.mark.asyncio
async def test_try_catch_catches_the_errors_real_steps_raise(error: str, name: str) -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam", catch_errors=name, _phase="try_result", _try_error=error
    )

    assert result["flow_control"]["phase"] == "catching"
    assert result["flow_control"]["error_type"] == name


@pytest.mark.parametrize(
    ("error", "name"),
    [
        ("Command failed (exit 2): no such file", "command failed (exit 2)"),
        ("Node timed out after 5s", "runtime"),
    ],
)
@pytest.mark.asyncio
async def test_try_catch_still_catches_what_a_saved_name_caught(error: str, name: str) -> None:
    node = builtin_node_class("try_catch")()

    result = await node.run(
        try_input="sample.bam", catch_errors=name, _phase="try_result", _try_error=error
    )

    assert result["flow_control"]["phase"] == "catching"


@pytest.mark.asyncio
async def test_wait_for_times_out_with_a_poll_interval_of_zero(tmp_path: Path) -> None:
    node = builtin_node_class("wait_for")()

    result = await asyncio.wait_for(
        node.run(
            condition="file_exists",
            path=str(tmp_path / "never-written"),
            poll_interval=0,
            timeout=0.05,
            on_timeout="pass_through",
        ),
        timeout=20,
    )

    assert result["outputs"]["triggered"] is False
