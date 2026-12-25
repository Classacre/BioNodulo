"""Which way a value goes: If Condition, Switch, and the steps a branch leaves out.

The nodes themselves decide a branch; the run then has to leave the steps of
the branch that was not taken alone, including the ones a node names itself
and the ones behind a Switch output that did not match, and has to keep that
decision when the result comes from the cache.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class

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
