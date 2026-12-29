"""EMBOSS nodes from aaindexextract to eprimer3 whose results lie beside what the command names."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.execution.posix_shell import posix_shell_program


def _inputs(node: Any, given: dict[str, Any], step: Path) -> dict[str, Any]:
    return {**with_defaults({"params": {}}, dict(given), node), **given, "output": str(step), "output_dir": str(step)}


def _program(folder: Path, name: str, lines: str) -> None:
    path = folder / name
    path.write_text(f"#!/bin/sh\n{lines}\n", encoding="utf-8", newline="\n")
    path.chmod(0o755)


@pytest.mark.parametrize("wrapped", [True, False], ids=["conda package", "plain install"])
@pytest.mark.parametrize(
    ("node_id", "given", "folder"),
    [
        ("emboss_aaindexextract", {"infile": "aaindex1"}, "AAINDEX"),
        ("emboss_cutgextract", {"directory": "cutg"}, "CODONS"),
    ],
)
def test_what_the_program_writes_into_its_data_folder_is_returned(
    builtin_registry: Any, tmp_path: Path, node_id: str, given: dict[str, Any], folder: str, wrapped: bool
) -> None:
    node = builtin_registry.get(node_id)
    program = node.REQUIRED_EXECUTABLES[0]
    bin_folder = tmp_path / "env" / "bin"
    bin_folder.mkdir(parents=True)
    # As EMBOSS does it: the result goes to the folder EMBOSS_DATA names.
    writes = f'echo "$EMBOSS_ACDROOT" > "$EMBOSS_DATA/{folder}/written"'
    if wrapped:
        # The conda package's script replaces EMBOSS_DATA with the environment's own folder.
        _program(bin_folder, program, f'export EMBOSS_DATA="{(tmp_path / "env").as_posix()}"\nexec _{program} "$@"')
        _program(bin_folder, f"_{program}", writes)
    else:
        _program(bin_folder, program, writes)
    step = tmp_path / "run" / node_id
    step.mkdir(parents=True)
    inputs = _inputs(node, given, step)
    command = node.render_command(dict(inputs))
    assert command[:2] == ["sh", "-c"]

    environment = {name: value for name, value in os.environ.items() if not name.startswith("EMBOSS_")}
    environment["PATH"] = os.pathsep.join([str(bin_folder), environment.get("PATH", "")])
    done = subprocess.run(
        [posix_shell_program(), *command[1:]], env=environment, capture_output=True, text=True, timeout=60
    )

    assert done.returncode == 0, done.stderr
    returned = node.PLAN_OUTPUTS(dict(inputs), step.parent)[-1]
    assert returned.name == folder
    definitions = (returned / "written").read_text(encoding="utf-8").strip()
    assert definitions.endswith("/../share/EMBOSS/acd/") if wrapped else definitions == ""


@pytest.mark.parametrize(
    "node_id",
    ["emboss_abiview", "emboss_banana", "emboss_charge", "emboss_cpgplot", "emboss_dan", "emboss_density"],
)
def test_every_page_of_a_plot_is_returned(builtin_registry: Any, tmp_path: Path, node_id: str) -> None:
    node = builtin_registry.get(node_id)
    outputs = node.PLAN_OUTPUTS({}, tmp_path)
    graph, pages = (next(path for path in outputs if path.name == name) for name in ("graph.1.png", "graph_pages"))
    assert node.RETURN_TYPES[outputs.index(pages)] == "DIRECTORY"
    assert pages not in node.REQUIRED_OUTPUT_PATHS({}, outputs)

    node.VERIFY_OUTPUTS({}, outputs)
    assert not pages.exists(), "a run without a plot has no pages"

    for number in (1, 2):
        graph.with_name(f"graph.{number}.png").write_bytes(bytes([number]))
    node.VERIFY_OUTPUTS({}, outputs)

    assert {path.name: path.read_bytes() for path in pages.iterdir()} == {
        "graph.1.png": b"\x01",
        "graph.2.png": b"\x02",
    }
    assert graph.read_bytes() == b"\x01"


def test_emma_takes_an_own_matrix_that_comes_with_its_file(builtin_registry: Any, tmp_path: Path) -> None:
    node = builtin_registry.get("emboss_emma")
    sequence, matrix = tmp_path / "a.fa", tmp_path / "matrix.txt"
    sequence.write_text(">a\nMK\n", encoding="utf-8")
    matrix.write_text("x", encoding="utf-8")
    inputs = _inputs(node, {"sequence": str(sequence), "matrix": "o", "mamatrixfile": str(matrix)}, tmp_path)

    assert node.VALIDATE_INPUTS(dict(inputs)) is True
    command = node.render_command(inputs)
    assert command[command.index("-matrix") + 1] == "o"
    assert command[command.index("-mamatrixfile") + 1] == str(matrix)


@pytest.mark.parametrize("node_id", ["emboss_dotmatcher", "emboss_dottup"])
def test_a_dot_plot_that_is_not_stretched_is_drawn_on_graph(
    builtin_registry: Any, tmp_path: Path, node_id: str
) -> None:
    node = builtin_registry.get(node_id)
    command = node.render_command(_inputs(node, {"asequence": "a.fa", "bsequence": "b.fa"}, tmp_path))

    assert command[command.index("-graph") + 1 : command.index("-graph") + 3] == ["png", "-goutfile"]
    assert "-xygraph" not in command
