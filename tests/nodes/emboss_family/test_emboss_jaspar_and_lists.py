"""What no rendered command shows: the JASPAR folder of jaspscan, and values mwcontam and mwfilter still take."""

from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.nodes.builtin.emboss_family.emboss_jaspscan import EmbossJaspscanNode
from bionodulo.nodes.builtin.emboss_family.emboss_mwcontam import EmbossMwcontamNode
from bionodulo.nodes.builtin.emboss_family.emboss_mwfilter import EmbossMwfilterNode


def _step(tmp_path: Path) -> list[Path]:
    return EmbossJaspscanNode.PLAN_OUTPUTS({}, tmp_path / "run")


def _matrices(tmp_path: Path, name: str) -> Path:
    folder = tmp_path / "my jaspar"
    (folder / name).mkdir(parents=True)
    (folder / name / "matrix_list.txt").write_text("", encoding="utf-8")
    return folder


def test_jaspscan_reads_the_matrices_of_the_folder_given(tmp_path: Path) -> None:
    folder = _matrices(tmp_path, "JASPAR_CORE")
    outputs = _step(tmp_path)
    EmbossJaspscanNode.PREPARE_EXECUTION({"jaspar_data": str(folder), "menu": "C"}, outputs)

    # EMBOSS reads .embossrc from the folder EMBOSSRC names; the tool starts in the step's folder.
    assert EmbossJaspscanNode.ENV_VARS == {"EMBOSSRC": "."}
    assert EmbossJaspscanNode.RUN_IN_NODE_OUTPUT_DIR is True
    settings = outputs[0].parent / ".embossrc"
    assert settings.read_text(encoding="utf-8") == f'set emboss_data "{folder.resolve().as_posix()}/"\n'


def test_jaspscan_without_a_folder_leaves_the_installation_in_charge(tmp_path: Path) -> None:
    folder = _matrices(tmp_path, "JASPAR_CORE")
    outputs = _step(tmp_path)
    EmbossJaspscanNode.PREPARE_EXECUTION({"jaspar_data": str(folder)}, outputs)
    EmbossJaspscanNode.PREPARE_EXECUTION({}, outputs)
    assert not (outputs[0].parent / ".embossrc").exists()


def test_jaspscan_names_the_matrix_set_the_folder_has_not(tmp_path: Path) -> None:
    folder = _matrices(tmp_path, "JASPAR_CORE")
    with pytest.raises(ValueError, match="JASPAR_FAM/matrix_list.txt"):
        EmbossJaspscanNode.PREPARE_EXECUTION({"jaspar_data": str(folder), "menu": "F"}, _step(tmp_path))


def test_jaspscan_does_not_pass_the_folder_on_the_command_line() -> None:
    command = EmbossJaspscanNode.render_command({"sequence": "dna.fa", "jaspar_data": "/data/jaspar", "output": "out"})
    assert "-jaspar_data" not in command and "/data/jaspar" not in command


@pytest.mark.parametrize("files", ["a.mw,b.mw", "@weights.list", "list::weights.list", "weights/*.mw"])
def test_mwcontam_takes_every_form_of_a_file_list(files: str) -> None:
    inputs = {"files": files, "output": "out"}
    assert EmbossMwcontamNode.VALIDATE_INPUTS(inputs) is True
    command = EmbossMwcontamNode.render_command(inputs)
    assert command[command.index("-files") + 1] == files


def test_mwfilter_takes_a_whole_number_of_ppm() -> None:
    inputs = {"infile": "a.mw", "tolerance": 5.0, "output": "out"}
    assert EmbossMwfilterNode.VALIDATE_INPUTS(inputs) is True
    command = EmbossMwfilterNode.render_command(inputs)
    assert command[command.index("-tolerance") + 1] == "5.0"
