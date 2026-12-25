"""Single tool nodes whose input said 'type its full path' because it was no file port.

An input whose declared type names a file is resolved against the workspace
before the node sees it (``resolve_file_paths``) and the editor offers the file
of another step for it. A file the program opens that was declared as text had
neither, so a person had to type an absolute path into a text box.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.execution.engine.inputs import file_parameter_names, resolve_file_paths
from bionodulo.nodes.builtin.emboss_family.emboss_featreport import EmbossFeatreportNode
from bionodulo.nodes.builtin.emboss_family.emboss_infoassembly import EmbossInfoassemblyNode


CASES = {
    "emboss_featreport": (EmbossFeatreportNode, "features", "features.gff"),
    "emboss_infoassembly": (EmbossInfoassemblyNode, "assembly", "reads.bam"),
}


@pytest.mark.parametrize("node_id", sorted(CASES))
def test_the_file_the_program_opens_is_a_file_port(node_id: str) -> None:
    node_class, name, _file_name = CASES[node_id]

    assert name in node_class.PATH_INPUTS
    assert name in node_class.REQUIRED_PATH_INPUTS
    assert name in file_parameter_names(node_class)


@pytest.mark.parametrize("node_id", sorted(CASES))
def test_a_workspace_path_is_resolved_for_it(tmp_path: Path, node_id: str) -> None:
    node_class, name, file_name = CASES[node_id]
    (tmp_path / "data").mkdir()
    given = tmp_path / "data" / file_name
    given.write_text("x\n", encoding="utf-8")

    resolved = resolve_file_paths(tmp_path, node_class, {name: f"data/{file_name}"})

    assert Path(resolved[name]) == given.resolve()


@pytest.mark.parametrize("node_id", sorted(CASES))
def test_the_program_still_gets_the_value_under_its_own_qualifier(tmp_path: Path, node_id: str) -> None:
    node_class, name, file_name = CASES[node_id]
    other = "sequence" if node_id == "emboss_featreport" else "refsequence"
    inputs = {name: f"/data/{file_name}", other: "/data/input.fasta", "output": str(tmp_path)}

    command = node_class.render_command(inputs)

    assert command[command.index(f"-{name}") + 1] == f"/data/{file_name}"
    assert node_class.VALIDATE_INPUTS(dict(inputs)) is True
    assert f"Required input '{name}' is missing" in str(
        node_class.VALIDATE_INPUTS({other: "/data/input.fasta", "output": str(tmp_path)})
    )
