"""Catching a failure, holding a value back and bringing branches together.

Try/Catch runs its catch branch after the try branch has failed its retries,
a Gate lets a value through or marks its output inactive, and Merge waits for
the inputs it was told to wait for. Each of the three is tested on its own and
then in a run, where the steps behind them follow.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class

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
