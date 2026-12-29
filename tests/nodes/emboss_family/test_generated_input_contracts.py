"""Generated EMBOSS file ports follow the source ACD declarations."""

from __future__ import annotations

import importlib
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[3]
MANIFEST = json.loads(
    (ROOT / "reports/node-expansion/emboss-generated.json").read_text(encoding="utf-8")
)
GENERATED = [record for record in MANIFEST["records"] if record["status"] == "generated"]


def node_class(node_id: str):
    module_name = f"bionodulo.nodes.builtin.emboss_family.{node_id}"
    module = importlib.import_module(module_name)
    return next(
        value for value in vars(module).values()
        if isinstance(value, type)
        and value.__module__ == module_name
        and getattr(value, "NODE_ID", None) == node_id
    )


@pytest.mark.parametrize("record", GENERATED, ids=lambda record: record["node_id"])
def test_all_acd_file_inputs_are_exposed_with_requiredness(record: dict) -> None:
    node = node_class(record["node_id"])
    spec = node.INPUT_TYPES()
    exposed = set(spec["required"]) | set(spec["optional"])
    # A parameter the ACD declares as text although the program opens a file at
    # it is a file port of the node too (emboss_corrections: reads_a_file).
    source_inputs = set(record["input_files"]) | set(record.get("text_params_read_as_files") or ())
    source_required = source_inputs & set(record["required_params"])

    assert set(node.PATH_INPUTS) == source_inputs
    assert source_inputs <= exposed
    assert source_required <= set(spec["required"])
    assert set(node.REQUIRED_PATH_INPUTS) <= set(spec["required"])
    assert (source_inputs - set(node.REQUIRED_PATH_INPUTS)) <= set(spec["optional"])


@pytest.mark.parametrize("node_id", ["emboss_water", "emboss_needle"])
def test_alignment_requires_two_sequences_but_not_default_matrix(node_id: str) -> None:
    node = node_class(node_id)
    inputs = {"asequence": "first.fa", "bsequence": "second.fa", "output": "out"}

    assert node.VALIDATE_INPUTS(inputs) is True
    command = node.render_command(inputs)
    assert command[command.index("-asequence") + 1] == "first.fa"
    assert command[command.index("-bsequence") + 1] == "second.fa"
    assert "-datafile" not in command
    assert node.VALIDATE_INPUTS({"asequence": "first.fa"}) == (
        "Required input 'bsequence' is missing"
    )

    command_with_matrix = node.render_command({**inputs, "datafile": "matrix.txt"})
    assert command_with_matrix[command_with_matrix.index("-datafile") + 1] == "matrix.txt"


def test_primersearch_exposes_and_renders_both_required_file_inputs() -> None:
    node = node_class("emboss_primersearch")
    inputs = {
        "seqall": "sequences.fa",
        "infile": "primers.txt",
        "mismatchpercent": 0,
        "output": "out",
    }

    assert node.VALIDATE_INPUTS(inputs) is True
    command = node.render_command(inputs)
    assert command[command.index("-seqall") + 1] == "sequences.fa"
    assert command[command.index("-infile") + 1] == "primers.txt"
    assert node.VALIDATE_INPUTS({"seqall": "sequences.fa", "mismatchpercent": 0}) == (
        "Required input 'infile' is missing"
    )


def test_water_preserves_computed_acd_defaults_and_explicit_false() -> None:
    node = node_class("emboss_water")
    optional = node.INPUT_TYPES()["optional"]
    assert "default" not in optional["gapopen"][1]
    assert "default" not in optional["gapextend"][1]
    assert optional["brief"][1]["default"] is True

    inputs = {"asequence": "a.fa", "bsequence": "b.fa", "output": "out"}
    command = node.render_command(inputs)
    assert "-gapopen" not in command and "-gapextend" not in command
    assert "-brief" not in command

    explicit = node.render_command({**inputs, "gapopen": 7.5, "brief": False})
    assert explicit[explicit.index("-gapopen") + 1] == "7.5"
    assert explicit[explicit.index("-brief") + 1] == "N"
    enabled = node.render_command({**inputs, "brief": True})
    assert enabled[enabled.index("-brief") + 1] == "Y"


def test_split_bracket_inforesidue_acd_exposes_real_contract() -> None:
    node = node_class("emboss_inforesidue")
    assert node.DESCRIPTION == "Return information on a given amino acid residue"
    assert "code" in node.INPUT_TYPES()["required"]
    assert node.RETURN_NAMES == ("outfile",)
    assert node.OUTPUT_FILENAMES == ("outfile.out",)
    command = node.render_command({
        "code": "A", "aadata": "amino.dat", "output": "out",
    })
    assert command[command.index("-code") + 1] == "A"
    assert command[command.index("-outfile") + 1].endswith("outfile.out")


@pytest.mark.parametrize(
    ("node_id", "port", "place"),
    [
        ("emboss_remap", "datafile", "REBASE/embossre.enz"),
        ("emboss_recoder", "datafile", "REBASE/embossre.enz"),
        ("emboss_restover", "datafile", "REBASE/embossre.enz"),
        ("emboss_pscan", "prints", "PRINTS/prints.mat"),
    ],
)
def test_enzyme_and_fingerprint_data_is_put_where_the_program_looks(
    node_id: str, port: str, place: str, tmp_path: Path
) -> None:
    """The package brings no REBASE or PRINTS data and these programs take no path for it.

    EMBOSS looks for such a file next to the working directory first
    (ajax/core/ajfiledata.c, ajDatafileNewInNameS), so the node copies the given
    file there and runs in the step's own folder.
    """
    node = node_class(node_id)
    given = tmp_path / "given.dat"
    given.write_text("enzyme data\n", encoding="utf-8")
    step = tmp_path / "run" / node_id
    step.mkdir(parents=True)

    assert node.RUN_IN_NODE_OUTPUT_DIR is True
    assert node.DATA_FILES == {port: place}
    node.PREPARE_EXECUTION({port: str(given), "output": str(step)}, [step / "out"])
    assert (step / place).read_text(encoding="utf-8") == "enzyme data\n"


def test_patmatmotifs_copies_the_whole_prosite_folder(tmp_path: Path) -> None:
    """With full documentation on, patmatmotifs reads PROSITE/<accession> beside prosite.lines."""
    node = node_class("emboss_patmatmotifs")
    source = tmp_path / "prosite"
    source.mkdir()
    (source / "prosite.lines").write_text("lines\n", encoding="utf-8")
    (source / "PS00001").write_text("doc\n", encoding="utf-8")
    step = tmp_path / "run" / "emboss_patmatmotifs"
    step.mkdir(parents=True)

    node.PREPARE_EXECUTION({"prosite": str(source), "output": str(step)}, [step / "out"])
    assert (step / "PROSITE" / "prosite.lines").exists()
    assert (step / "PROSITE" / "PS00001").exists()


@pytest.mark.parametrize("node_id", ["emboss_pepinfo", "emboss_pepnet", "emboss_prettyplot"])
def test_every_page_of_the_plot_is_collected_in_one_folder(node_id: str, tmp_path: Path) -> None:
    """These programs start a new page, and only the first was returned."""
    node = node_class(node_id)
    step = tmp_path / "run" / node_id
    step.mkdir(parents=True)

    assert node.RETURN_NAMES[-1] == "pages"
    assert node.RETURN_TYPES[-1] == "DIRECTORY"
    assert node.OUTPUT_FILENAMES[-2:] == ("pages/graph.1.png", "pages")
    node.PREPARE_EXECUTION({"output": str(step)}, [step / "out"])
    assert (step / "pages").is_dir()


def test_pepinfo_does_not_demand_a_plot_it_was_told_not_to_draw(tmp_path: Path) -> None:
    """pepinfo plots nothing with generalplot and hydropathyplot both off.

    ``do_plot = do_general || do_hydropathy`` in emboss/pepinfo.c, and only under
    it is a page displayed, so the table may be the whole result of a run.
    """
    node = node_class("emboss_pepinfo")
    step = tmp_path / "run" / "emboss_pepinfo"
    step.mkdir(parents=True)
    inputs = {
        "sequence": str(tmp_path / "protein.fasta"),
        "generalplot": False,
        "hydropathyplot": False,
        "output": str(step),
    }

    planned = node.PLAN_OUTPUTS(dict(inputs), step.parent)
    assert [path.name for path in planned] == ["outfile.out", "graph.1.png", "pages"]
    required = node.REQUIRED_OUTPUT_PATHS(dict(inputs), planned)
    assert [path.name for path in required] == ["outfile.out", "pages"]


@pytest.mark.parametrize(("node_id", "inputs", "setting", "low", "high"), [
    ("emboss_needle", {"asequence": "a.fa", "bsequence": "b.fa"}, "gapopen", 0.0, 100.0),
    ("emboss_water", {"asequence": "a.fa", "bsequence": "b.fa"}, "gapextend", 0.0, 10.0),
    ("emboss_epestfind", {"sequence": "a.fa"}, "threshold", -55.0, 55.0),
])
def test_a_decimal_outside_the_limits_of_the_program_is_refused(
    node_id: str, inputs: dict[str, str], setting: str, low: float, high: float
) -> None:
    """EMBOSS goes on with the limit and only a warning, so the step would show another setting than it used."""
    node = node_class(node_id)

    for allowed in (low, high, 5, 5.5, None):
        assert node.VALIDATE_INPUTS({**inputs, setting: allowed}) is True, allowed
    for below in (low - 0.5, float("-inf"), float("nan")):
        assert node.VALIDATE_INPUTS({**inputs, setting: below}) == f"{setting} must be at least {low}"
    assert node.VALIDATE_INPUTS({**inputs, setting: high + 0.5}) == f"{setting} must be at most {high}"
