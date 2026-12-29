"""The synthetic-biology template carries only branches that can actually run.

Two of the four original branches were removed because neither tool can be
obtained by an automated pipeline:

* Cello publishes no release asset at all -- CIDARLAB/Cello-v2 v0.1 has an empty
  assets list, no ``cello-dnacompiler`` JAR is published anywhere, and neither
  bioconda nor conda-forge carries it. Docker is its only distribution.
* iBioSim ships ``iBioSim-linux64.zip``, but its launcher is a cwd-dependent
  shell script ending in ``exec java -jar iBioSim.jar`` with no arguments, i.e.
  the GUI. There is no headless CLI to drive.

These tests exist so the branches are not silently re-added as non-running
decoration.
"""

from __future__ import annotations

from tests.support.templates import assert_graph, load_template, node_types, nodes_by_id, param_of

NAME = "synthetic_biology_design_simulation"

NODES = {
    "sbol_import_001": "sbol_design_import",
    "copasi_simulation_001": "copasi_simulation",
}
WIRING = [
    "sbol_design_001.file -> sbol_import_001.sbol_file",
    "copasi_model_001.file -> copasi_simulation_001.model_file",
]
OUTPUTS = {
    "sbol_design": "sbol_design_001",
    "sbol_document": "sbol_import_001",
    "copasi_model": "copasi_model_001",
    "copasi_report": "copasi_simulation_001",
    "copasi_updated_model": "copasi_simulation_001",
    "copasi_log": "copasi_simulation_001",
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_the_undistributable_tools_stay_out() -> None:
    """Re-adding either branch makes the template fail at run time, not here."""
    workflow = load_template(NAME)

    for tool in ("ibiosim_model", "cello_circuit_design"):
        assert tool not in node_types(workflow).values()
        assert tool not in workflow["tools"]


def test_the_note_records_why_the_two_branches_are_gone() -> None:
    """Without the reason on the canvas the removal reads as an oversight."""
    text = nodes_by_id(load_template(NAME))["note_synthetic_biology_pipeline"]["params"]["text"]

    assert "Cello" in text and "no release asset" in text.lower()
    assert "iBioSim" in text and "GUI" in text


def test_both_branches_are_fed_by_real_public_data() -> None:
    workflow = load_template(NAME)
    sbol_source = param_of(workflow, "sbol_design_001", "file")
    model_source = param_of(workflow, "copasi_model_001", "file")

    # Pinned to a commit, not a branch: SBOLTestSuite rewrites master.
    assert sbol_source.startswith("https://raw.githubusercontent.com/SynBioDex/SBOLTestSuite/")
    assert "/SBOL3/toggle_switch/toggle_switch.rdf" in sbol_source
    assert "/master/" not in sbol_source
    # BIOMD0000000012 is the Elowitz & Leibler repressilator.
    assert "biomodels" in model_source and "BIOMD0000000012" in model_source


def test_copasi_reads_sbml_and_is_given_a_task_to_schedule() -> None:
    """BioModels serves SBML, and a report only exists if a task is scheduled.

    An imported model defines no report output, so without --scheduled-task
    CopasiSE exits 0 having written nothing and the node fails on its planned
    outputs.
    """
    workflow = load_template(NAME)

    assert param_of(workflow, "copasi_simulation_001", "input_format") == "sbml"
    assert param_of(workflow, "copasi_simulation_001", "scheduled_task") == "Time-Course"
