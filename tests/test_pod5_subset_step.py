"""POD5 Subset reads and writes in the workflow's environment, not in the backend's process.

The backend's Python has no pod5, so the step hands a small program to the
environment's Python. A stand-in takes the place of the library and of the
environment (tests/support/pod5_stand_in.py); the one test with the real library
is in tests/nodes/long_read/test_modkit_extract_pod5_subset.py.
"""

from __future__ import annotations

import ast
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.paths import python_code_start
from bionodulo.environments import pixi
from bionodulo.environments.plan import (
    _manifest_text_for_plan,
    get_environment_plan_id,
    workflow_to_environment_plan,
)
from bionodulo.environments.store import get_env_dir
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.env_prefix import WorkflowEnv
from bionodulo.execution.errors import EnvironmentMissingError, NodeCancelledError, NodeExitCodeError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.subprocess_runner import CommandOOMError
from bionodulo.nodes.builtin.long_read_family import pod5_subset
from bionodulo.nodes.builtin.long_read_family.pod5_subset import Pod5SubsetNode
from bionodulo.nodes.registry import NodeRegistry
from tests.support.pod5_stand_in import (
    POD5_MODULE_WITHOUT_COUNT,
    SLOW_READS,
    install_pod5_stand_in,
    stand_in_environment,
    step_context,
)

PIXI = Path("/opt/pixi")


@pytest.fixture
def place(tmp_path: Path) -> Path:
    """A folder with a blank in its name, as a user's own folder may have."""
    folder = tmp_path / "my runs"
    folder.mkdir()
    return folder


def _reads_file(folder: Path, count: int) -> Path:
    path = folder / "reads.pod5"
    path.write_text(json.dumps([f"read-{index}" for index in range(count)]), encoding="utf-8")
    return path


async def _subset(source: Path, context: ExecutionContext, **inputs: Any) -> tuple[list[str], dict[str, Any]]:
    """The read ids and the summary the step writes."""
    subset, summary = await Pod5SubsetNode().run(pod5_path=str(source), context=context, **inputs)
    return (
        json.loads(Path(subset).read_text(encoding="utf-8")),
        json.loads(Path(summary).read_text(encoding="utf-8")),
    )


def _record_commands(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """The commands the engine is asked to start; none of them is started."""
    started: list[list[str]] = []

    async def record(*, cmd: list[str], **_: Any) -> dict[str, Any]:
        started.append(list(cmd))
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(context_module, "run_subprocess", record)
    return started


@pytest.mark.asyncio
async def test_inside_a_subgraph_the_step_starts_in_the_environment_of_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, builtin_registry: NodeRegistry
) -> None:
    source = _reads_file(tmp_path, 5)
    subset_node = {
        "id": "subset",
        "type": "pod5_subset",
        "params": {"pod5_path": str(source), "num_reads": 3, "seed": 7},
    }
    inner = {"nodes": [subset_node], "edges": []}
    workflow = {
        "nodes": [
            {
                "id": "phase",
                "type": "subgraph",
                "params": {"workflow": inner, "input_ports": [], "output_ports": []},
            }
        ],
        "edges": [],
    }
    plan = workflow_to_environment_plan(workflow, builtin_registry)
    assert plan.default_packages == ("pod5",)
    environment = get_env_dir(get_environment_plan_id(plan), tmp_path)
    (environment / ".pixi" / "envs" / "default" / "bin").mkdir(parents=True)
    manifest = environment / "pixi.toml"
    manifest.write_text(_manifest_text_for_plan(plan), encoding="utf-8")
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: PIXI)
    started = _record_commands(monkeypatch)
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=builtin_registry,
        settings=SimpleNamespace(
            execution=SimpleNamespace(max_workers=1, content_hashing="off", env_isolation="auto"), api_secrets={}
        ),
    )

    await executor.execute("nested", workflow, force=True)

    [command] = started
    prefix = [str(PIXI), "run", "--locked", "--manifest-path", str(manifest), "--"]
    program = python_code_start(pod5_subset.SUBSET_PROGRAM)
    assert command[: len(prefix)] == prefix
    assert command[len(prefix): -5] == program
    assert program[:3] == ["python", "-u", "-c"]
    given, subset, summary, num_reads, seed = command[-5:]
    assert Path(given) == source
    assert Path(subset).is_absolute() and Path(subset).name == "subset.pod5"
    assert Path(summary) == Path(subset).with_name("summary.json")
    assert (num_reads, seed) == ("3", "7")


@pytest.mark.asyncio
async def test_the_seed_and_the_number_choose_the_reads(place: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = _reads_file(place, 5)
    context = stand_in_environment(place, monkeypatch)

    reads, summary = await _subset(source, context, num_reads=3, seed=7)

    output = context.node_dir / "pod5_subset" / "subset.pod5"
    assert reads == ["read-1", "read-2", "read-3"]
    assert summary == {
        "input_pod5": str(source),
        "output_pod5": str(output),
        "n_input_reads": 5,
        "n_output_reads": 3,
        "num_reads_requested": 3,
        "seed": 7,
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
        "counted_from_footer": True,
        "selection": "random.Random(seed).sample over deterministic POD5 file order",
    }

    # The output of the run before is replaced.
    assert await _subset(source, context, num_reads=3, seed=7) == (reads, summary)
    others, _ = await _subset(source, context, num_reads=3, seed=8)
    assert len(others) == 3 and others != reads
    everything, summary = await _subset(source, context, num_reads=1_000_000, seed=7)
    assert everything == [f"read-{index}" for index in range(5)]
    assert (summary["n_output_reads"], summary["num_reads_requested"]) == (5, 1_000_000)


@pytest.mark.asyncio
async def test_a_reader_that_does_not_know_its_count_is_counted(
    place: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    context = stand_in_environment(place, monkeypatch, POD5_MODULE_WITHOUT_COUNT)

    reads, summary = await _subset(_reads_file(place, 5), context, num_reads=3, seed=7)

    assert reads == ["read-1", "read-2", "read-3"]
    assert summary["n_input_reads"] == 5
    assert summary["counted_from_footer"] is False


@pytest.mark.asyncio
async def test_a_missing_library_is_said_in_one_sentence(place: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    context = stand_in_environment(place, monkeypatch, "raise ImportError(\"No module named 'pod5'\")\n")

    with pytest.raises(NodeExitCodeError) as failure:
        await _subset(_reads_file(place, 5), context)

    assert str(failure.value) == (
        "POD5 Subset failed: the pod5 library is missing from the Python this step starts (No module named 'pod5'). "
        "Install the workflow's tools and run it again."
    )
    assert failure.value.exit_code == 1


@pytest.mark.parametrize(
    ("module", "said"),
    [
        ("raise RuntimeError('the file has no signal table')\n", "RuntimeError: the file has no signal table"),
        ("import os\nos._exit(3)\n", "exit code 3"),
    ],
)
@pytest.mark.asyncio
async def test_no_failure_repeats_the_program(
    place: Path, monkeypatch: pytest.MonkeyPatch, module: str, said: str
) -> None:
    context = stand_in_environment(place, monkeypatch, module)

    with pytest.raises(NodeExitCodeError) as failure:
        await _subset(_reads_file(place, 5), context)

    assert str(failure.value) == f"POD5 Subset failed: {said}"


@pytest.mark.asyncio
async def test_running_out_of_memory_keeps_its_own_error(place: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Retry rules look for the type.
    context = stand_in_environment(place, monkeypatch, "raise MemoryError\n")

    with pytest.raises(CommandOOMError):
        await _subset(_reads_file(place, 5), context)


@pytest.mark.asyncio
async def test_without_an_environment_the_step_starts_the_backends_own_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = _record_commands(monkeypatch)
    source = _reads_file(tmp_path, 5)

    await Pod5SubsetNode().run(pod5_path=str(source), context=step_context(tmp_path / "step"))

    [command] = started
    assert command[0] == sys.executable
    assert command[1:4] == python_code_start(pod5_subset.SUBSET_PROGRAM)[1:]


@pytest.mark.asyncio
async def test_without_an_environment_no_python_is_needed_on_the_path(
    place: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A backend whose virtual environment is not activated.
    nothing = place / "nothing"
    nothing.mkdir()
    monkeypatch.setenv("PATH", str(nothing))
    install_pod5_stand_in(place, monkeypatch)

    reads, _ = await _subset(_reads_file(place, 5), step_context(place / "step"), num_reads=3, seed=7)

    assert reads == ["read-1", "read-2", "read-3"]


@pytest.mark.asyncio
async def test_isolation_always_starts_nothing_without_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, builtin_registry: NodeRegistry
) -> None:
    started = _record_commands(monkeypatch)
    context = step_context(tmp_path / "step")
    context.registry = builtin_registry
    context.workflow_env = WorkflowEnv(isolation="always", env_id="0123456789abcdef")

    with pytest.raises(EnvironmentMissingError, match="is not installed"):
        await Pod5SubsetNode().run(pod5_path=str(_reads_file(tmp_path, 5)), context=context)

    assert started == []


@pytest.mark.asyncio
async def test_stop_ends_the_step_while_it_reads(place: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = place / "ticks"
    monkeypatch.setenv(SLOW_READS, str(ticks))
    context = stand_in_environment(place, monkeypatch)
    step = asyncio.create_task(_subset(_reads_file(place, 100_000), context, num_reads=3, seed=7))
    while not ticks.exists():
        assert not step.done(), step.exception()
        await asyncio.sleep(0.02)

    context.cancel_event.set()
    with pytest.raises(NodeCancelledError):
        await step

    read = ticks.stat().st_size
    await asyncio.sleep(0.5)
    assert ticks.stat().st_size == read, "the reader goes on after Stop"
    assert not (context.node_dir / "pod5_subset" / "summary.json").exists()


def test_the_program_needs_nothing_the_environment_lacks() -> None:
    [*_, code] = python_code_start(pod5_subset.SUBSET_PROGRAM)

    # The environment's solver chooses the Python, so the program keeps to old syntax.
    tree = ast.parse(code, feature_version=(3, 8))

    imported = {
        name.partition(".")[0]
        for node in ast.walk(tree)
        for name in (
            [alias.name for alias in node.names]
            if isinstance(node, ast.Import)
            else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
        )
    }
    assert "pod5" in imported
    assert imported - sys.stdlib_module_names == set(Pod5SubsetNode.REQUIRED_CONDA_PACKAGES)
