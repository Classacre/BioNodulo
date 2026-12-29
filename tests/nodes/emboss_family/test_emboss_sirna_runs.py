"""EMBOSS sirna starts: the switch its ACD calls ``context`` is the engine's own argument.

The executor calls a node with ``run(context=ctx, **values)``, so a node that
declares an input of that name ends every run in ``TypeError:
CommandNode.run() got multiple values for keyword argument 'context'``. The node
carries the switch as ``show_context`` and still writes the program's own
``-context`` on the command line.

No EMBOSS program is installed in this environment, so the step fails on the
missing program. What is shown here is what happens before that: the step runs
through the real executor, reaches its command with the switch on, and a
workflow that saved a value under the old name is told the value was dropped.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

SEQUENCE = Path(__file__).parent / "fixtures" / "nucleotide.fasta"


async def _run(place: Path, params: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    """The real executor on a one-step workflow: its result, its warnings and the commands it started."""
    logs: list[tuple[str, str]] = []

    def remember(event: str, data: dict[str, Any]) -> None:
        if event == "log":
            logs.append((str(data.get("level")), str(data.get("message"))))

    workflow = {
        "nodes": [{"id": "sirna", "type": "emboss_sirna", "position": [0, 0],
                   "params": {"sequence": str(SEQUENCE), **params}}],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=place / "ws", cache_dir=place / "cache",
                                registry=NodeRegistry.create_isolated())
    result = await executor.execute("run", workflow, force=True, emit=remember)
    warnings = [message for level, message in logs if level == "warn"]
    started = [message for _level, message in logs if "Starting: sirna" in message]
    return result, warnings, started


def _failure(result: dict[str, Any]) -> str:
    return str(result["metadata"]["nodes"]["sirna"].get("error") or "")


@pytest.mark.asyncio
async def test_sirna_reaches_its_command_with_the_switch_on(tmp_path: Path) -> None:
    result, warnings, started = await _run(tmp_path, {"show_context": True})

    assert "multiple values" not in _failure(result)
    assert len(started) == 1, started
    assert " -context Y" in started[0]
    assert "-show_context" not in started[0]
    assert warnings == []


@pytest.mark.asyncio
async def test_a_workflow_that_saved_the_old_name_is_told_the_value_was_dropped(tmp_path: Path) -> None:
    """A saved sirna step carries ``context``; the engine drops it, says so, and the step still runs."""
    result, warnings, started = await _run(tmp_path, {"context": True})

    assert "multiple values" not in _failure(result)
    assert len(started) == 1, started
    assert " -context N" in started[0]
    assert result["metadata"]["ignored_run_plumbing"] == [{
        "node_id": "sirna",
        "names": ["context"],
        "message": "Ignored the workflow's value for context: the engine sets it itself, "
                   "and the step works in its own folder.",
    }]
    assert warnings == [result["metadata"]["ignored_run_plumbing"][0]["message"]]
