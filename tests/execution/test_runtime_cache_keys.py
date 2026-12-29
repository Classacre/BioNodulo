"""When a run takes a step from the cache and when it runs it again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.node_policy import overrides_is_changed
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.executor_doubles import StubRegistry, execution_settings


@pytest.mark.asyncio
async def test_workflow_executor_always_run_cache_policy_bypasses_generic_cache(tmp_path: Path) -> None:
    class AlwaysRunNode:
        RETURN_NAMES = ("out",)
        EXECUTOR_CACHE_POLICY = "always_run"
        calls = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> dict[str, Any]:
            type(self).calls += 1
            return {"outputs": {"out": f"run-{type(self).calls}"}}

    class Registry:
        def get(self, _node_type: str) -> type[AlwaysRunNode]:
            return AlwaysRunNode

    workflow = {
        "nodes": [{"id": "control", "type": "always_run", "outputs": {"out": {}}}],
        "edges": [],
    }
    AlwaysRunNode.calls = 0
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    first = await executor.execute("first", workflow)
    second = await executor.execute("second", workflow)

    assert first["outputs"]["control"]["out"] == "run-1"
    assert second["outputs"]["control"]["out"] == "run-2"
    assert second["node_results"]["control"]["status"] == "completed"
    assert second["node_results"]["control"]["cache_key"] is None


@pytest.mark.asyncio
async def test_executor_cache_is_content_addressed(tmp_path: Path) -> None:
    """Editing an input file in place must invalidate the cache.

    Previously the key used only the input *path*, so a changed-but-same-path
    file produced a false cache hit and a stale (scientifically wrong) result.
    """
    data_file = tmp_path / "input.txt"
    data_file.write_text("v1")

    class ReaderNode:
        RETURN_NAMES = ("content",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"path": ("FILE", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, path: Any = None, **_: Any) -> dict[str, Any]:
            return {"outputs": {"content": "ok"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"reader": ReaderNode}.get(node_type)

    workflow = {
        "nodes": [
            {
                "id": "r",
                "type": "reader",
                "inputs": {"path": {"value": str(data_file)}},
                "outputs": {"content": {}},
            }
        ],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())

    first = await executor.execute("run1", workflow)
    assert first["node_results"]["r"]["status"] == "completed"

    # Unchanged file -> cache hit.
    second = await executor.execute("run2", workflow)
    assert second["node_results"]["r"]["status"] == "cached"

    # Changed contents at the same path -> cache miss, node re-runs.
    data_file.write_text("v2-different-contents")
    third = await executor.execute("run3", workflow)
    assert third["node_results"]["r"]["status"] == "completed"


@pytest.mark.asyncio
async def test_executor_cache_is_path_independent_across_runs(tmp_path: Path) -> None:
    """A rerun in a fresh run directory must reuse cache when contents match.

    Input-style nodes re-run every time and emit paths under the *new* run
    directory. Previously those fresh paths were baked into downstream cache
    keys, so an unchanged pipeline recomputed end to end. Keys now use content
    fingerprints instead of absolute paths.
    """
    import shutil

    source = tmp_path / "source.txt"
    source.write_text("stable-contents")

    class ProducerNode:
        RETURN_NAMES = ("out",)
        EXECUTOR_CACHE_POLICY = "always_run"

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"src": ("STRING", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, src: str = "", **_: Any) -> dict[str, Any]:
            out = Path(context.node_dir) / "out.txt"
            shutil.copyfile(src, out)
            return {"outputs": {"out": str(out)}}

    class ConsumerNode:
        RETURN_NAMES = ("done",)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {"inp": ("FILE", {})}, "optional": {}, "hidden": {}}

        async def run(self, context: Any, inp: Any = None, **_: Any) -> dict[str, Any]:
            return {"outputs": {"done": "ran"}}

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"producer": ProducerNode, "consumer": ConsumerNode}.get(node_type)

    workflow = {
        "nodes": [
            {"id": "p", "type": "producer", "inputs": {"src": {"value": str(source)}}, "outputs": {"out": {}}},
            {"id": "c", "type": "consumer", "inputs": {}, "outputs": {"done": {}}},
        ],
        "edges": [
            {"id": "e1", "from": {"node": "p", "output": "out"}, "to": {"node": "c", "input": "inp"}}
        ],
    }

    class ExecSettings:
        class execution:  # noqa: N801 - mirrors settings schema
            content_hashing = "strong"

    executor = WorkflowExecutor(
        workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry(), settings=ExecSettings()
    )

    first = await executor.execute("run1", workflow)
    assert first["node_results"]["p"]["status"] == "completed"
    assert first["node_results"]["c"]["status"] == "completed"

    # Second run: producer re-runs (always_run) and emits a *new* run-dir path,
    # but the content is identical so the consumer must hit the cache.
    second = await executor.execute("run2", workflow)
    assert second["node_results"]["p"]["status"] == "completed"
    assert second["node_results"]["c"]["status"] == "cached"

    # Change the contents: the consumer must recompute.
    source.write_text("changed-contents")
    third = await executor.execute("run3", workflow)
    assert third["node_results"]["c"]["status"] == "completed"


@pytest.mark.asyncio
async def test_is_changed_override_takes_part_in_the_cache_key(tmp_path: Path) -> None:
    class Stamped:
        RETURN_NAMES = ("out",)
        token: Any = "a"
        runs = 0

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {"required": {}, "optional": {"level": ("INT", {"default": 1})}, "hidden": {}}

        @classmethod
        def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
            assert inputs == {"level": 1}
            if isinstance(cls.token, Exception):
                raise cls.token
            return cls.token

        def run(self, context: Any, **_: Any) -> dict[str, Any]:
            Stamped.runs += 1
            return {"outputs": {"out": Stamped.runs}}

    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=StubRegistry({"stamped": Stamped}),
        settings=execution_settings(env_isolation="off"),
    )
    workflow = {"nodes": [{"id": "n", "type": "stamped"}], "edges": []}

    async def status(run_id: str) -> str:
        result = await executor.execute(run_id, workflow)
        return str(result["node_results"]["n"]["status"])

    assert await status("first") == "completed"
    assert await status("same-token") == "cached"
    Stamped.token = "b"
    assert await status("new-token") == "completed"
    Stamped.token = float("nan")
    assert await status("nan-1") == "completed"
    assert await status("nan-2") == "completed"
    Stamped.token = RuntimeError("cannot tell")
    assert await status("raises") == "completed"
    assert Stamped.runs == 5


def test_only_an_own_is_changed_counts_as_an_override() -> None:
    from bionodulo.nodes.base import BaseNode
    from bionodulo.nodes.builtin.utility_primitives_family.adapter import SeedNode

    class Plain(BaseNode):
        NODE_ID = "be_plain_is_changed_probe"

    assert overrides_is_changed(SeedNode) is True
    assert overrides_is_changed(Plain) is False
    assert overrides_is_changed(object) is False
    assert overrides_is_changed(None) is False
