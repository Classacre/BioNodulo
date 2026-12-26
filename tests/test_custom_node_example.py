"""The example file for custom steps works for a person who copies it into custom_nodes/.

Loading it is not enough: a step whose command writes to another folder than the
one its outputs are planned in loads well and can never finish. So both steps
are run to their end by the engine.
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.posix_shell import posix_shell_program
from bionodulo.nodes.registry import NodeRegistry
from tests.support.executor_doubles import execution_settings

EXAMPLE = Path(__file__).resolve().parents[1] / "custom_nodes" / "example_node.py.example"

# What seqtk 1.4 does with the arguments of the example: "subseq" keeps the sequences whose name stands in the list,
# and "seq -l N" writes N bases on a line, or all of them with 0. Anything else is refused.
SEQTK = """#!/bin/sh
if [ "$1" = subseq ] && [ $# = 3 ]; then
  exec awk 'FNR == NR { keep[$1]; next } /^>/ { taken = substr($1, 2) in keep } taken' "$3" "$2"
elif [ "$1 $2 $4" = "seq -l -" ] && [ $# = 4 ]; then
  exec awk -v width="$3" '
    function put() { if (bases == "") return
      if (width == 0) print bases
      else for (at = 1; at <= length(bases); at += width) print substr(bases, at, width)
      bases = "" }
    /^>/ { put(); print; next } { bases = bases $0 } END { put() }'
fi
echo "not a call of seqtk that this stand-in knows: $*" >&2
exit 2
"""


@pytest.fixture
def registry(tmp_path: Path) -> Iterator[NodeRegistry]:
    """A registry that loaded the example as the app does at its start, from a folder a person copied it into."""
    folder = tmp_path / "custom_nodes"
    folder.mkdir()
    shutil.copyfile(EXAMPLE, folder / "my_steps.py")
    before = set(sys.modules)
    registry = NodeRegistry.create_isolated()
    assert registry.load_custom_nodes(folder) == 2
    assert registry.import_errors == {}
    yield registry
    for name in set(sys.modules) - before:
        if (getattr(sys.modules.get(name), "__file__", None) or "").startswith(str(tmp_path)):
            sys.modules.pop(name, None)


@pytest.fixture
def seqtk(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stand-in for seqtk at the front of the PATH."""
    try:
        posix_shell_program()
    except Exception as exc:  # noqa: BLE001 - whatever says that there is none
        pytest.skip(f"needs a POSIX shell: {exc}")
    program = tmp_path / "bin" / "seqtk"
    program.parent.mkdir()
    program.write_text(SEQTK, encoding="utf-8", newline="\n")
    program.chmod(0o755)
    monkeypatch.setenv("PATH", os.pathsep.join([str(program.parent), os.environ["PATH"]]))


async def _run(workspace: Path, registry: NodeRegistry, *steps: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> Any:
    executor = WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace / "cache", registry=registry, settings=execution_settings(env_isolation="auto")
    )
    return await executor.execute("run", {"version": "2.0", "nodes": list(steps), "edges": edges or []})


@pytest.mark.asyncio
@pytest.mark.usefixtures("seqtk")
async def test_both_example_steps_run_to_their_end(tmp_path: Path, registry: NodeRegistry) -> None:
    # Names as people have them: a value that is pasted into a command unquoted breaks here.
    workspace = tmp_path / "my work"
    workspace.mkdir()
    fasta = workspace / "Ann's genes.fasta"
    fasta.write_text(">a first\nACGTAC\nGT\n>b\nGGGG\n>c\nTTTTT\n", encoding="utf-8", newline="\n")
    names = workspace / "keep these.txt"
    names.write_text("a\nc\n", encoding="utf-8", newline="\n")

    result = await _run(
        workspace,
        registry,
        {"id": "chosen", "type": "example_seqtk_subseq", "params": {"fasta": str(fasta), "names": str(names), "line_length": 5}},
        {"id": "lines", "type": "example_count_lines", "params": {}},
        edges=[{"id": "e", "from": {"node": "chosen", "output": "sequences"}, "to": {"node": "lines", "input": "text_file"}}],
    )

    assert result["status"] == "completed", result
    [sequences] = (workspace / "runs").rglob("sequences.fasta")
    assert sequences.read_text(encoding="utf-8") == ">a first\nACGTA\nCGT\n>c\nTTTTT\n"
    assert sequences.parent.name == "example_seqtk_subseq"
    assert result["outputs"]["lines"]["count"] == 5


@pytest.mark.asyncio
async def test_the_python_example_fails_with_the_reason(tmp_path: Path, registry: NodeRegistry) -> None:
    """An error that a step catches and returns as a value is a green step with a wrong result."""
    step = {"id": "lines", "type": "example_count_lines", "params": {"text_file": str(tmp_path / "gone.txt")}}

    result = await _run(tmp_path, registry, step)

    assert result["status"] == "failed", result
    assert "gone.txt" in result["node_results"]["lines"]["error"]
