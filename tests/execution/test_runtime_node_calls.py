"""How the engine calls one node: its inputs, its command and what it returns."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import resolve_inputs
from bionodulo.execution.engine.node_runner import execute_node, run_body_awaits
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode, _shell_join
from tests.support.asyncio_helpers import assert_loop_not_blocked


def test_executor_fans_in_multiple_edges_for_exact_typed_multiple_port(tmp_path: Path) -> None:
    class MultiFileNode:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
            return {"required": {"files": ("FILE", {"multiple": True})}}

    node = {"id": "target", "type": "multi_file", "_node_class": MultiFileNode}
    edges = [
        {
            "from": {"node": "sample_a", "output": "file"},
            "to": {"node": "target", "input": "files"},
        },
        {
            "from": {"node": "sample_b", "output": "file"},
            "to": {"node": "target", "input": "files"},
        },
    ]

    resolved = resolve_inputs(
        None,
        "target",
        node,
        {"target": edges},
        {"sample_a": {"file": "a.mzML"}, "sample_b": {"file": "b.mzML"}},
    )

    assert resolved == {"files": ["a.mzML", "b.mzML"]}


def test_shell_join_preserves_file_descriptor_redirects() -> None:
    command = _shell_join(["tool", "input file.txt", ">", "tool.log", "2>&1"])

    assert command == "tool 'input file.txt' > tool.log 2>&1"


@pytest.mark.asyncio
async def test_command_node_rejects_missing_planned_outputs(tmp_path: Path) -> None:
    class MissingOutputNode(CommandNode):
        NODE_ID = "missing_output"
        COMMAND = ["true"]
        RETURN_TYPES = ("FILE",)
        RETURN_NAMES = ("output",)

    with pytest.raises(RuntimeError, match="Command completed but did not create expected output"):
        await MissingOutputNode().run(output_dir=tmp_path)


@pytest.mark.asyncio
async def test_executor_applies_inline_output_validation_rules(tmp_path: Path) -> None:
    class FileProducerNode:
        RETURN_NAMES = ("file",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        async def run(self, context, **_: Any) -> dict[str, Any]:
            path = Path(context.node_dir) / "bad.fa"
            path.write_text("not-fasta\n", encoding="utf-8")
            return {"outputs": {"file": str(path)}}

    class Registry:
        def get(self, node_type: str) -> type[FileProducerNode] | None:
            return {"file_producer": FileProducerNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "producer",
                "type": "file_producer",
                "ui": {
                    "validation": {
                        "outputs": {
                            "file": {
                                "expected_format": "fasta",
                                "min_records": 1,
                                "fail_on_error": True,
                            }
                        }
                    }
                },
            }
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("inline-validation-run", workflow, force=True)

    assert result["status"] == "failed"
    assert "Data validation failed" in result["node_results"]["producer"]["error"]


@pytest.mark.asyncio
async def test_workflow_executor_fails_nodes_that_return_none(tmp_path: Path) -> None:
    class NoneReturnNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> None:
            return None

    class Registry:
        def get(self, _node_type: str) -> type[NoneReturnNode]:
            return NoneReturnNode

    workflow = {
        "nodes": [{"id": "bad", "type": "none_return", "outputs": {"out": {}}}],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("none-return-run", workflow)

    assert result["status"] == "failed"
    assert result["node_results"]["bad"]["status"] == "failed"
    assert "did not return outputs" in result["node_results"]["bad"]["error"]


@pytest.mark.asyncio
async def test_workflow_executor_fails_nodes_that_return_dict_without_outputs(tmp_path: Path) -> None:
    class InvalidDictNode:
        RETURN_NAMES = ("out",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            return {"out": "value"}

    class Registry:
        def get(self, _node_type: str) -> type[InvalidDictNode]:
            return InvalidDictNode

    workflow = {
        "nodes": [{"id": "bad", "type": "invalid_dict", "outputs": {"out": {}}}],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    result = await executor.execute("invalid-dict-run", workflow)

    assert result["status"] == "failed"
    assert result["node_results"]["bad"]["status"] == "failed"
    assert "must return an 'outputs' mapping" in result["node_results"]["bad"]["error"]


def test_misdeclared_async_node_does_not_stall_event_loop(tmp_path: Path) -> None:
    """A node declaring ``async def run`` with no ``await`` runs its blocking
    body off the server loop (worker thread + private loop), so concurrent
    tasks keep running while the node blocks (seen live: a 467 GB s3_download
    pinned the engine API for hours because the body called future.result()
    inline on the event loop)."""

    server_loops: list[asyncio.AbstractEventLoop] = []

    class BlockingAsyncNode:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        async def run(self, context: Any = None) -> dict[str, Any]:
            assert_loop_not_blocked(server_loops[0])  # stands in for the blocking body
            return {"outputs": {"result": "ok"}}

    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache")

    async def _scenario() -> None:
        server_loops.append(asyncio.get_running_loop())
        node = {"id": "n1", "type": "blocking_async", "_node_class": BlockingAsyncNode}
        ctx = SimpleNamespace(params={}, node_dir=tmp_path)
        return await execute_node(executor, ctx, node, {})

    outcome = asyncio.run(_scenario())
    assert outcome == {"outputs": {"result": "ok"}}


def test_run_body_awaits_detection() -> None:
    """Bytecode inspection separates genuinely cooperative coroutines from
    misdeclared synchronous bodies."""

    class GenuinelyAsyncNode:
        async def run(self, context: Any = None) -> dict[str, Any]:
            await asyncio.sleep(0)
            return {}

    class FakeAsyncNode:
        async def run(self, context: Any = None) -> dict[str, Any]:
            return {}

    class MentionsAwaitNode:
        async def run(self, context: Any = None) -> dict[str, Any]:
            # A comment saying await, and a string with it, do not make it cooperative.
            return {"outputs": {"note": "await nothing"}}

    class NestedAwaitNode:
        async def run(self, context: Any = None) -> dict[str, Any]:
            async def helper() -> None:
                await asyncio.sleep(0)

            return {"outputs": {"helper": helper.__name__}}

    class AsyncComprehensionNode:
        async def run(self, context: Any = None) -> dict[str, Any]:
            async def numbers() -> Any:
                yield 1

            return {"outputs": {"values": [value async for value in numbers()]}}

    class AsyncContextNode:
        async def run(self, context: Any = None) -> dict[str, Any]:
            lock = asyncio.Lock()
            async with lock:
                return {}

    class ColumnZeroStringNode:
        # A multi-line string whose lines start in column 0 defeats dedenting
        # the method source; the body still never awaits.
        async def run(self, context: Any = None) -> dict[str, Any]:
            html = """<html>
<body>await nothing</body>
</html>"""
            return {"outputs": {"html": html}}

    assert run_body_awaits(GenuinelyAsyncNode.run) is True
    assert run_body_awaits(FakeAsyncNode.run) is False
    assert run_body_awaits(MentionsAwaitNode.run) is False
    assert run_body_awaits(NestedAwaitNode.run) is False
    assert run_body_awaits(AsyncComprehensionNode.run) is True
    assert run_body_awaits(AsyncContextNode.run) is True
    assert run_body_awaits(ColumnZeroStringNode.run) is False
    # The decision is kept per function: the bytecode is not scanned again.
    assert run_body_awaits(GenuinelyAsyncNode.run) is True
