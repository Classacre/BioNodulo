"""What the earlier tool-node fixes left open, one section each.

- HyPhy: every HyPhy analysis node names the installed library with LIBPATH= (HyPhy otherwise takes a folder "res" of
  its working folder as its library) and stops before HyPhy starts when the step folder holds a .hyphyinit, which
  HyPhy would run as a batch file. One table drives the hostile and the honest rows for all sixteen node types.
- Python older than 3.11 ignores PYTHONSAFEPATH, so a module another step left in the working folder was still
  imported there. The code of "python -c", "python -m" and "python -" starts now takes the working folder off the
  module path before it imports anything, and a script a node writes lies in a folder made for it that holds nothing
  else. Checked with this machine's Python and, where one is installed, an interpreter older than 3.11 (looked for
  only when a test needs it, never while the tests are collected).
- A huge whole number is a validation message, not an OverflowError.
- A workflow cannot choose the port of the operator's mail server.
- The address guard names BIONODULO_ALLOW_PRIVATE_EGRESS only for addresses that setting can allow.
- HyPhy Infer Stasis Clusters takes a replacement script only from outside the workspace.

(The vcfanno top-level keys are in tests/test_node_value_injection.py, next to the other vcfanno rows.)
"""

from __future__ import annotations

import functools
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

from bionodulo.core import netguard
from bionodulo.core.paths import PYTHON_WITHOUT_WORKING_FOLDER
from bionodulo.core.r_formula import r_number, r_number_literal
from bionodulo.execution.subprocess_runner import _tool_environment
from bionodulo.nodes.builtin.amas_family.adapter import AMAS_MODULE
from bionodulo.nodes.builtin.hyphy_family.absrel import (
    HYPHY_INIT_CHECK,
    HYPHY_LIBPATH,
    HYPHY_LIBRARY,
    hyphy_library,
)
from bionodulo.nodes.command_node import NodeConfigError, _shell_join, render_command_for_run
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.scripts import script_path
from tests.test_node_working_folder_code import (
    BASH,
    STAND_IN_HYPHY,
    _imported_modules,
    _in_a_shell,
    _markers,
    _msys,
    _plant_module,
    _posix,
    _stand_in_bin,
)

PY = sys.executable
BUILTIN = Path(__file__).resolve().parents[1] / "bionodulo" / "nodes" / "builtin"


@pytest.fixture(scope="module")
def nodes() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _node(nodes: NodeRegistry, node_id: str) -> Any:
    node_class = nodes.get(node_id)
    assert node_class is not None, node_id
    return node_class


# --- HyPhy ------------------------------------------------------------------------------------------------------------

_MPIRUN = '${GALAXY_MPIRUN:-mpirun --allow-run-as-root --oversubscribe -mca orte_tmpdir_base "${TMPDIR:-.}" -np 4} '
_TOLERATE = "'ENV=TOLERATE_NUMERICAL_ERRORS=1;' "

# node type: (what goes right before the program, the program, the first words HyPhy gets after the library)
HYPHY_TYPES: dict[str, tuple[str, str, str]] = {
    "hyphy_annotate": ("", "hyphy", "label-tree --tree input.nhx"),
    "hyphy_b_still": ("", "hyphy", "b-still --alignment ./input.fasta"),
    "hyphy_bgm": ("", "hyphy", _TOLERATE + "CPU=4 bgm --alignment ./input.fasta"),
    "hyphy_busted": ("", "hyphy", _TOLERATE + "CPU=4 busted --alignment ./input.fasta"),
    "hyphy_cln": ("", "hyphy", "CPU=4 cln --alignment input.fasta"),
    "hyphy_conv": ("", "hyphy", _TOLERATE + "conv Universal 'Skip Deletions' conv_input.fa"),
    "hyphy_fade": ("", "hyphy", "fade --alignment input.fasta"),
    "hyphy_fubar": ("", "hyphy", "fubar --alignment ./input.fasta"),
    "hyphy_sm19": ("", "hyphy", "CPU=4 sm --tree ./sm19_input.nhx"),
    "hyphy_slac": ("", "hyphy", "CPU=4 slac --alignment ./input.fasta"),
    "hyphy_relax": ("", "hyphy", "relax --alignment input.fasta"),
    "hyphy_cfel": (_MPIRUN, "HYPHYMPI", "contrast-fel --alignment input.fasta"),
    "hyphy_fel": (_MPIRUN, "HYPHYMPI", "fel --alignment ./input.fasta"),
    "hyphy_gard": (_MPIRUN, "HYPHYMPI", "gard --alignment input.fasta"),
    "hyphy_meme": (_MPIRUN, "HYPHYMPI", "meme --alignment ./input.fasta"),
    "hyphy_prime": (_MPIRUN, "HYPHYMPI", "prime --alignment ./input.fasta"),
}

# A stand-in mpirun: drops its own options and starts the program with the rest, in the same folder.
STAND_IN_MPIRUN = """while [ $# -gt 0 ]; do
  case "$1" in
    -np) shift 2; break ;;
    -mca) shift 3 ;;
    *) shift ;;
  esac
done
exec "$@"
"""


def _hyphy_inputs(nodes: NodeRegistry, node_id: str, folder: Path) -> dict[str, Any]:
    """Honest inputs: the declared defaults, real files for the inputs a step links in, and the output folder."""
    spec = _node(nodes, node_id).INPUT_TYPES()
    inputs: dict[str, Any] = {}
    for name, (_kind, options) in spec.get("optional", {}).items():
        if isinstance(options, dict) and "default" in options:
            inputs[name] = options["default"]
    for name in spec.get("required", {}):
        source = folder / f"{name}.in"
        source.write_text(">a\nATG\n", encoding="utf-8")
        inputs[name] = _msys(source)
    if node_id == "hyphy_annotate":
        inputs.update({"selection_method": "regexp", "regexp": "_USA_"})
    if node_id == "hyphy_sm19":
        inputs["partitions"] = [{"label": "Blood", "regex": "B[0-9]+"}, {"label": "Semen", "regex": "S[0-9]+"}]
    inputs["output"] = "out"
    return inputs


def _hyphy_command(nodes: NodeRegistry, node_id: str, folder: Path) -> str:
    node = _node(nodes, node_id)
    inputs = _hyphy_inputs(nodes, node_id, folder)
    assert node.VALIDATE_INPUTS(dict(inputs)) is True
    command, _shown = render_command_for_run(node, inputs)
    assert isinstance(command, str)
    return command


def _hyphy_installation(root: Path) -> Path:
    """Stand-ins laid out as the conda package lays HyPhy out: bin/hyphy, bin/HYPHYMPI, share/hyphy/TemplateBatchFiles."""
    bin_folder = _stand_in_bin(root / "hyphy", {"hyphy": STAND_IN_HYPHY, "HYPHYMPI": STAND_IN_HYPHY,
                                                "mpirun": STAND_IN_MPIRUN})
    library = root / "hyphy" / "share" / "hyphy" / "TemplateBatchFiles"
    library.mkdir(parents=True)
    (library / "files.lst").write_text("true\n", encoding="utf-8", newline="\n")
    return bin_folder


def _hyphy_step(root: Path) -> Path:
    step = root / "step"
    (step / "out").mkdir(parents=True)
    # fubar links its JSON output under the name HyPhy writes; Git Bash's ln -s copies, so the file must exist.
    (step / "out" / "fubar_output.json").write_text("{}", encoding="utf-8")
    return step


def _run_hyphy(command: str, step: Path, bin_folder: Path, log: Path) -> subprocess.CompletedProcess[str]:
    return _in_a_shell(command, step, bin_folder, HYPHY_LOG=str(log), GALAXY_MPIRUN="", HYPHY_PATH="")


def test_the_table_names_every_hyphy_analysis_node(nodes: NodeRegistry) -> None:
    files = {path.stem for path in (BUILTIN / "hyphy_family").glob("*.py")} - {"__init__"}
    assert {f"hyphy_{name}" for name in files} == {*HYPHY_TYPES, "hyphy_absrel", "hyphy_strike_ambigs",
                                                   "hyphy_infer_stasis_clusters"}
    for node_id in HYPHY_TYPES:
        _node(nodes, node_id)


@pytest.mark.parametrize("node_id", sorted(HYPHY_TYPES))
def test_hyphy_starts_with_the_installed_library_named_and_the_hyphyinit_check(
    nodes: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    launcher, program, first_words = HYPHY_TYPES[node_id]
    command = _hyphy_command(nodes, node_id, tmp_path)

    assert command.startswith(hyphy_library(program) + " && ")
    assert f"{HYPHY_INIT_CHECK} && {launcher}{program} {HYPHY_LIBPATH} {first_words}" in command
    assert command.count(HYPHY_INIT_CHECK) == 1
    assert command.count(f"{program} ") == 1 + hyphy_library(program).count(f"{program} ")
    # Without the two additions the command is the one the node rendered before: the same analysis and arguments.
    before = command[len(hyphy_library(program)) + 4:].replace(f"{HYPHY_INIT_CHECK} && ", "")
    before = before.replace(f" {HYPHY_LIBPATH}", "")
    assert f"{launcher}{program} {first_words}" in before
    assert "LIBPATH" not in before and ".hyphyinit" not in before


def test_hyphy_mpi_looks_up_the_library_next_to_hyphympi() -> None:
    assert hyphy_library() == HYPHY_LIBRARY
    assert 'command -v HYPHYMPI' in hyphy_library("HYPHYMPI")
    assert hyphy_library("HYPHYMPI").replace("HYPHYMPI", "hyphy") == HYPHY_LIBRARY


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", sorted(HYPHY_TYPES))
def test_hyphy_runs_on_the_installed_library_and_never_reads_a_planted_res_folder(
    nodes: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    _launcher, _program, first_words = HYPHY_TYPES[node_id]
    command = _hyphy_command(nodes, node_id, tmp_path)
    step = _hyphy_step(tmp_path)
    marker = tmp_path / "MARKER"
    planted = step / "res" / "TemplateBatchFiles"
    planted.mkdir(parents=True)
    (planted / "files.lst").write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8", newline="\n")
    log = tmp_path / "hyphy.log"

    ran = _run_hyphy(command, step, _hyphy_installation(tmp_path), log)

    assert ran.returncode == 0, ran.stderr
    assert not marker.exists()
    library, arguments = log.read_text(encoding="utf-8").splitlines()
    assert library.endswith("/hyphy/bin/../share/hyphy/")
    assert arguments.startswith("|" + "|".join(shlex.split(first_words)) + "|")


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", sorted(HYPHY_TYPES))
@pytest.mark.parametrize("planted", ["a file", "a folder"])
def test_hyphy_stops_before_it_starts_when_the_step_folder_holds_a_hyphyinit(
    nodes: NodeRegistry, tmp_path: Path, node_id: str, planted: str,
) -> None:
    command = _hyphy_command(nodes, node_id, tmp_path)
    step = _hyphy_step(tmp_path)
    marker = tmp_path / "MARKER"
    if planted == "a file":
        (step / ".hyphyinit").write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8", newline="\n")
    else:
        (step / ".hyphyinit").mkdir()
    log = tmp_path / "hyphy.log"

    ran = _run_hyphy(command, step, _hyphy_installation(tmp_path), log)

    assert ran.returncode == 1
    assert "HyPhy would run .hyphyinit from its working folder" in ran.stderr
    assert not marker.exists()
    assert not log.exists()


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", ["hyphy_bgm", "hyphy_fel"])
def test_hyphy_honours_hyphy_path_and_stops_without_an_installed_library(
    nodes: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    command = _hyphy_command(nodes, node_id, tmp_path)
    step = _hyphy_step(tmp_path)
    bin_folder = _hyphy_installation(tmp_path)
    own = tmp_path / "own library"
    (own / "TemplateBatchFiles").mkdir(parents=True)
    (own / "TemplateBatchFiles" / "files.lst").write_text("true\n", encoding="utf-8", newline="\n")
    log = tmp_path / "hyphy.log"

    ran = _in_a_shell(command, step, bin_folder, HYPHY_LOG=str(log), GALAXY_MPIRUN="", HYPHY_PATH=_msys(own))
    assert ran.returncode == 0, ran.stderr
    assert log.read_text(encoding="utf-8").splitlines()[0] == f"{_msys(own)}/"

    log.unlink()
    shutil.rmtree(tmp_path / "hyphy" / "share")
    ran = _run_hyphy(command, step, bin_folder, log)
    assert ran.returncode == 1
    assert "HyPhy's installed library was not found" in ran.stderr
    assert not log.exists()


# --- HyPhy Infer Stasis Clusters: the vendored script, or a replacement set up outside --------------------------------

def _stasis_inputs(**values: Any) -> dict[str, Any]:
    return {"input_json": "bstill.json", "output": "/work/hyphy_infer_stasis_clusters", **values}


@pytest.mark.parametrize("given", ["", "  ", "infer_stasis_clusters.py"])
def test_infer_stasis_clusters_starts_the_vendored_script_by_its_absolute_path(nodes: NodeRegistry, given: str) -> None:
    command = _node(nodes, "hyphy_infer_stasis_clusters").render_command(_stasis_inputs(script_path=given))
    assert shlex.split(command)[:2] == ["python3", str(script_path("infer_stasis_clusters.py"))]


@pytest.mark.parametrize("given", ["./infer_stasis_clusters.py", "scripts/stasis.py", "../stasis.py"])
def test_infer_stasis_clusters_refuses_a_replacement_script_by_a_relative_name(nodes: NodeRegistry, given: str) -> None:
    with pytest.raises(NodeConfigError, match="not an absolute path"):
        _node(nodes, "hyphy_infer_stasis_clusters").render_command(_stasis_inputs(script_path=given))


def test_infer_stasis_clusters_refuses_a_replacement_script_where_a_run_writes(
    nodes: NodeRegistry, tmp_path: Path,
) -> None:
    output = tmp_path / "runs" / "run-1" / "step_1" / "hyphy_infer_stasis_clusters"
    output.mkdir(parents=True)
    planted = output.parent / "stasis.py"
    planted.write_text("print('x')\n", encoding="utf-8")
    with pytest.raises(NodeConfigError, match="helper is taken only from an absolute path outside"):
        _node(nodes, "hyphy_infer_stasis_clusters").render_command(
            _stasis_inputs(script_path=str(planted), output=str(output))
        )


def test_infer_stasis_clusters_accepts_a_replacement_script_set_up_outside(nodes: NodeRegistry, tmp_path: Path) -> None:
    own = tmp_path / "galaxy tools" / "infer_stasis_clusters.py"
    own.parent.mkdir()
    own.write_text("print('x')\n", encoding="utf-8")
    command = _node(nodes, "hyphy_infer_stasis_clusters").render_command(_stasis_inputs(script_path=str(own)))
    assert shlex.split(command)[:3] == ["python3", str(own.resolve()), "bstill.json"]


# --- Python older than 3.11: the working folder stays off the module path on every version ---------------------------

@functools.cache
def _older_python() -> str | None:
    """An installed interpreter older than 3.11, which ignores PYTHONSAFEPATH, or None."""
    for version in ("3.10", "3.9", "3.8"):
        found = shutil.which(f"python{version}")
        if found:
            return found
        if os.name == "nt" and shutil.which("py"):
            ran = subprocess.run(["py", f"-{version}", "-c", "import sys; print(sys.executable)"],
                                 capture_output=True, text=True, timeout=60)
            if ran.returncode == 0 and ran.stdout.strip():
                return ran.stdout.strip()
    return None


def _older_python_or_skip() -> str:
    found = _older_python()
    if found is None:
        pytest.skip("no Python older than 3.11 is installed")
    return found


# Used with indirect=True: the "interpreter" fixture turns the name into a path when the test runs.
INTERPRETERS = [
    pytest.param("this", id="this-python"),
    pytest.param("older", id="python-before-3.11"),
]


@pytest.fixture
def interpreter(request: pytest.FixtureRequest) -> str:
    return PY if request.param == "this" else _older_python_or_skip()


def _python_stand_in(interpreter: str) -> str:
    return f'exec {shlex.quote(_posix(interpreter))} "$@"\n'


def test_the_older_interpreter_is_older_than_3_11() -> None:
    version = subprocess.run([_older_python_or_skip(), "-c", "import sys; print(sys.version_info[:2] < (3, 11))"],
                             capture_output=True, text=True, timeout=60)
    assert version.stdout.strip() == "True"


# Every node file that sets PYTHONSAFEPATH, and how it now keeps the working folder off the module path on every
# version ("first entry off": the code given to Python removes it, see python_code_start in bionodulo/core/paths.py;
# "own folder": the script lies alone in a folder made for it). A new file that relies on the variable fails here
# until it is added with its own form.
PYTHONSAFEPATH_FILES = {
    "_annotation_sequence_adapter.py": "first entry off",  # amrfinderplus, artic_minion
    "amas_family/adapter.py": "first entry off",  # amas_concat, amas_remove, amas_replicate, amas_split, amas_summary
    "anndata_family/anndata2ri.py": "own folder",
    "anndata_family/anndata_inspect.py": "own folder",
    "anndata_family/anndata_manipulate.py": "own folder",
    "anndata_family/io_adapter.py": "own folder",  # anndata_export, anndata_import
    "long_read_family/nanoplot.py": "first entry off",
    "long_read_family/pod5_subset.py": "first entry off",
    "protein_structure_design_family/adapter.py": "own folder",  # esmfold_predict (python <=3.9)
    "single_cell_family/celltypist.py": "own folder",
    "single_cell_family/modify_loom.py": "own folder",
    "single_cell_spatial_family/adapter.py": "own folder",  # cell2location (>=3.10), scanpy_*, squidpy*
    "synthetic_biology_family/sbol_design_import.py": "first entry off",
    "variant_family/legacy.py": "first entry off",  # sv_stats, vcf_comparison
}


def test_every_node_file_that_relies_on_pythonsafepath_is_listed() -> None:
    found = {
        path.relative_to(BUILTIN).as_posix()
        for path in BUILTIN.rglob("*.py")
        if "PYTHONSAFEPATH" in path.read_text(encoding="utf-8")
    }
    assert found == set(PYTHONSAFEPATH_FILES)


def test_python_c_with_pythonsafepath_still_imports_from_the_working_folder_before_3_11(tmp_path: Path) -> None:
    """The control for this section: what the earlier fix left open."""
    older = _older_python_or_skip()
    _plant_module(tmp_path / "work", "json", tmp_path / "MARKER-json")
    env = _tool_environment({"PYTHONSAFEPATH": "1"})
    subprocess.run([older, "-c", "import json"], cwd=tmp_path / "work", env=env, capture_output=True,
                   timeout=60)
    assert _markers(tmp_path)


def test_a_script_in_the_step_folder_with_pythonsafepath_still_imports_from_it_before_3_11(tmp_path: Path) -> None:
    older = _older_python_or_skip()
    work = tmp_path / "work"
    _plant_module(work, "json", tmp_path / "MARKER-json")
    (work / "run.py").write_text("import json\n", encoding="utf-8")
    env = _tool_environment({"PYTHONSAFEPATH": "1"})
    subprocess.run([older, "run.py"], cwd=work, env=env, capture_output=True, timeout=60)
    assert _markers(tmp_path)


def _sv_stats_inputs() -> dict[str, Any]:
    return {"sv_vcf": "calls.vcf.gz", "reference": "ref.fa", "output": "/work/sv_stats"}


ISOLATED_LIST_CASES: dict[str, dict[str, Any]] = {
    "nanoplot": {"fastq": ["reads.fastq.gz"], "output": "/work/nanoplot"},
    "sbol_design_import": {"sbol_file": "design.ttl", "output": "/work/sbol_design_import"},
    "sv_stats": _sv_stats_inputs(),
}


@pytest.mark.parametrize("node_id", sorted(ISOLATED_LIST_CASES))
def test_python_c_nodes_take_the_working_folder_off_the_module_path_first(nodes: NodeRegistry, node_id: str) -> None:
    node = _node(nodes, node_id)
    command = node.render_command(dict(ISOLATED_LIST_CASES[node_id]))
    assert command[:3] == ["python", "-u", "-c"]
    assert command[3].startswith(PYTHON_WITHOUT_WORKING_FOLDER)
    assert node.ENV_VARS == {"PYTHONSAFEPATH": "1"}


def test_python_c_nodes_keep_their_arguments(nodes: NodeRegistry) -> None:
    command = _node(nodes, "sv_stats").render_command(_sv_stats_inputs())
    assert command[4:] == ["calls.vcf.gz", "ref.fa", "/work/sv_stats/stats_json.json", "/work/sv_stats/stats_plot.png",
                           "50", "0"]


@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
@pytest.mark.parametrize("node_id", sorted(ISOLATED_LIST_CASES))
def test_python_c_does_not_import_a_module_planted_in_the_working_folder(
    nodes: NodeRegistry, tmp_path: Path, node_id: str, interpreter: str,
) -> None:
    node = _node(nodes, node_id)
    command = node.render_command(dict(ISOLATED_LIST_CASES[node_id]))
    work = tmp_path / "work"
    modules = _imported_modules(command[3])
    assert modules
    for module in modules:
        _plant_module(work, module, tmp_path / f"MARKER-{module}")
    env = _tool_environment(dict(node.ENV_VARS))

    subprocess.run([interpreter, *command[1:]], cwd=work, env=env, capture_output=True, timeout=60)
    assert _markers(tmp_path) == []

    # The control: the same start without the first lines of its code imports the planted module (before 3.11 even
    # with PYTHONSAFEPATH).
    old_start = [interpreter, "-c", command[3].removeprefix(PYTHON_WITHOUT_WORKING_FOLDER), *command[4:]]
    subprocess.run(old_start, cwd=work, env=env if interpreter != PY else _tool_environment(None),
                   capture_output=True, timeout=60)
    assert _markers(tmp_path)


AMAS_CASES: dict[str, dict[str, Any]] = {
    "amas_summary": {"data_type": "dna"},
    "amas_concat": {"data_type": "dna", "out_format": "fasta", "part_format": "raxml"},
}


def _amas_command(nodes: NodeRegistry, node_id: str, root: Path) -> tuple[str, Path]:
    """The rendered AMAS command, with its helper folder set up outside the workspace, and the step folder."""
    tools = root / "galaxy-tools"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "check_interleaved.py").write_text("print('fasta')\n", encoding="utf-8")
    step = root / "workspace" / "runs" / "run-1" / "step_1" / node_id
    step.mkdir(parents=True)
    alignments = []
    for name in ("gene1.fas", "gene2.fas"):
        (root / name).write_text(">a\nACGT\n", encoding="utf-8")
        alignments.append(_msys(root / name))
    inputs = {**AMAS_CASES[node_id], "input_files": alignments, "tool_directory": str(tools), "output": str(step)}
    command, _shown = render_command_for_run(_node(nodes, node_id), inputs)
    assert isinstance(command, str)
    return command, step


@pytest.mark.parametrize("node_id", sorted(AMAS_CASES))
def test_amas_starts_its_module_with_the_working_folder_off_the_module_path(
    nodes: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    command, _step = _amas_command(nodes, node_id, tmp_path)
    assert f"{_shell_join(AMAS_MODULE)} " in command
    assert AMAS_MODULE[1:4] == ["python", "-u", "-c"] and AMAS_MODULE[4].startswith(PYTHON_WITHOUT_WORKING_FOLDER)
    assert "python -m" not in command


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
def test_amas_does_not_import_an_amas_package_planted_in_the_working_folder(
    nodes: NodeRegistry, tmp_path: Path, interpreter: str,
) -> None:
    command, step = _amas_command(nodes, "amas_summary", tmp_path)
    (step / "unused.fas").write_text(">a\nACGT\n", encoding="utf-8")
    _plant_module(step / "amas", "__init__", tmp_path / "MARKER-amas")
    _plant_module(step / "amas", "AMAS", tmp_path / "MARKER-AMAS")
    bin_folder = _stand_in_bin(tmp_path, {"python": _python_stand_in(interpreter)})

    _in_a_shell(command, step, bin_folder)
    assert _markers(tmp_path) == []

    # The control: a plain "python -m" imports the planted package (on this machine's Python only without the
    # variable; before 3.11 also with it).
    start = _shell_join(AMAS_MODULE[1:])
    unguarded = start if interpreter != PY else f"PYTHONSAFEPATH=1 {start}"
    _in_a_shell(command.replace(unguarded, "python -m amas.AMAS"), step, bin_folder)
    assert _markers(tmp_path)


AMRFINDER_INPUTS = {
    "database": "/db/amrfinderplus/V4", "database_name": "V4", "input_select": "nucleotide",
    "nucleotide_input": "genome.fna", "add_version_columns": True, "output": "out",
}


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
def test_amrfinderplus_version_columns_do_not_import_a_planted_module(
    nodes: NodeRegistry, tmp_path: Path, interpreter: str,
) -> None:
    node = _node(nodes, "amrfinderplus")
    command, _shown = render_command_for_run(node, dict(AMRFINDER_INPUTS))
    assert "&& PYTHONSAFEPATH=1 python -u -c " in command
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    (work / "out" / "amrfinderplus_report.tsv").write_text("Gene\tClass\nblaZ\tBETA\n", encoding="utf-8")
    _plant_module(work, "pathlib", tmp_path / "MARKER-pathlib")
    bin_folder = _stand_in_bin(tmp_path, {"amrfinder": "exit 0\n", "python": _python_stand_in(interpreter)})

    ran = _in_a_shell(command, work, bin_folder)

    assert ran.returncode == 0, ran.stderr
    assert _markers(tmp_path) == []
    assert (work / "out" / "amrfinderplus_report.tsv").read_text(encoding="utf-8").splitlines() == [
        "Gene\tClass\tDatabase version\tTool version", f"blaZ\tBETA\tV4\t{node.VERSION}",
    ]


VCF_COMPARISON_INPUTS = {"vcf_a": "truth.vcf.gz", "vcf_b": "calls.vcf.gz", "reference": "ref.fa", "output": "out dir"}

STAND_IN_PYPLOT = (
    "class _Thing:\n"
    "    def __getattr__(self, name):\n        return lambda *a, **k: None\n"
    "    def savefig(self, path):\n        open(path, 'w').close()\n"
    "def subplots(*a, **k):\n    return _Thing(), _Thing()\n"
    "def close(figure):\n    pass\n"
)


def _environment_with_stand_in_matplotlib(root: Path, interpreter: str) -> str:
    """A virtual environment of ``interpreter`` whose site-packages hold a stand-in matplotlib."""
    venv = root / "venv"
    subprocess.run([interpreter, "-m", "venv", "--without-pip", str(venv)], check=True, capture_output=True,
                   timeout=180)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    site = subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                          check=True, capture_output=True, text=True, timeout=60).stdout.strip()
    package = Path(site) / "matplotlib"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("def use(name):\n    pass\n", encoding="utf-8")
    (package / "pyplot.py").write_text(STAND_IN_PYPLOT, encoding="utf-8")
    return str(python)


def test_vcf_comparison_starts_its_here_document_with_the_working_folder_off_the_module_path(
    nodes: NodeRegistry,
) -> None:
    script = _node(nodes, "vcf_comparison").render_command(dict(VCF_COMPARISON_INPUTS))[2]
    assert ("PYTHONSAFEPATH=1 python -u - 'out dir'/vcfeval/summary.txt 'out dir/comparison.json' "
            f"'out dir/venn_plot.png' <<'PY'\n{PYTHON_WITHOUT_WORKING_FOLDER}import json\n") in script
    assert script.endswith("\nPY")


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
def test_vcf_comparison_python_gets_its_paths_and_imports_no_planted_module(
    nodes: NodeRegistry, tmp_path: Path, interpreter: str,
) -> None:
    script = _node(nodes, "vcf_comparison").render_command(dict(VCF_COMPARISON_INPUTS))[2]
    work = tmp_path / "work"
    for module in ("csv", "json"):
        _plant_module(work, module, tmp_path / f"MARKER-{module}")
    python = _environment_with_stand_in_matplotlib(tmp_path, interpreter)
    for name in ("truth.vcf.gz", "calls.vcf.gz"):
        (work / name).write_bytes(b"")
    summary = ("Threshold True-pos-baseline True-pos-call False-pos False-neg Precision Sensitivity F-measure\\n"
               "None 3 3 1 2 0.7500 0.6000 0.6667\\n")
    rtg = f'case "$1" in vcfeval) mkdir -p "$9" && printf "{summary}" > "$9/summary.txt";; esac\n'
    bin_folder = _stand_in_bin(tmp_path, {"rtg": rtg, "python": _python_stand_in(python)})

    ran = _in_a_shell(script, work, bin_folder)

    assert ran.returncode == 0, ran.stderr
    assert _markers(tmp_path) == []
    assert json.loads((work / "out dir" / "comparison.json").read_text(encoding="utf-8"))
    assert (work / "out dir" / "venn_plot.png").is_file()


# Scripts the node writes: in a folder made for them that holds nothing else.

def _anndata_export_inputs(out: Path) -> dict[str, Any]:
    return {"input": "data.h5ad", "output": _posix(out)}


def _anndata_import_inputs(out: Path) -> dict[str, Any]:
    return {"file_format": "tabular", "input": "matrix.tsv", "output": _posix(out)}


def _anndata_inspect_inputs(out: Path) -> dict[str, Any]:
    return {"input": "data.h5ad", "inspect": "general", "output": _posix(out)}


def _anndata2ri_inputs(out: Path) -> dict[str, Any]:
    return {"input_object": "data.rds", "output": _posix(out)}


def _celltypist_inputs(out: Path) -> dict[str, Any]:
    return {"adata": "data.h5ad", "model_source": "cached", "cached_model": "Immune_All_High_v1",
            "dotplot_generate": "no", "output": _posix(out)}


def _modify_loom_inputs(out: Path) -> dict[str, Any]:
    return {"operation": "import", "file_type": "ad", "anndata": "data.h5ad", "output": _posix(out)}


HEREDOC_CASES: dict[str, tuple[Callable[[Path], dict[str, Any]], str]] = {
    "anndata2ri": (_anndata2ri_inputs, "anndata2ri_convert.py"),
    "anndata_export": (_anndata_export_inputs, "anndata_export.py"),
    "anndata_import": (_anndata_import_inputs, "anndata_import.py"),
    "anndata_inspect": (_anndata_inspect_inputs, "anndata_inspect.py"),
    "celltypist": (_celltypist_inputs, "celltypist_annotate.py"),
    "modify_loom": (_modify_loom_inputs, "modify_loom_import.py"),
}
_HEREDOC_RE = re.compile(
    r'script_folder="\$\(mktemp -d \.(\S+)-XXXXXXXX\)" && trap \'rm -rf -- "\$script_folder"\' EXIT && '
    r'cat > "\$script_folder/(\S+)" <<\'PY\' && PYTHONSAFEPATH=1 python "\$script_folder/(\S+)"\n(.*)\nPY$',
    re.S,
)


def _listing_python_stand_in(interpreter: str, listing: Path) -> str:
    """A python that writes down what lies in the folder of the script it is given, then starts ``interpreter``."""
    return f'ls -A "$(dirname "$1")" > {shlex.quote(_posix(listing))}\nexec {shlex.quote(_posix(interpreter))} "$@"\n'


@pytest.mark.parametrize("node_id", sorted(HEREDOC_CASES))
def test_a_written_script_goes_into_a_folder_made_for_it_and_is_started_there(
    nodes: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    make_inputs, name = HEREDOC_CASES[node_id]
    command, _shown = render_command_for_run(_node(nodes, node_id), make_inputs(tmp_path / node_id))
    match = _HEREDOC_RE.search(command)
    assert match is not None, command
    assert match.group(2) == match.group(3) == name
    assert Path(name).stem not in _imported_modules(match.group(4))


def _run_written_script(
    nodes: NodeRegistry, tmp_path: Path, node_id: str, interpreter: str,
) -> tuple[str, Path]:
    make_inputs, _name = HEREDOC_CASES[node_id]
    out = tmp_path / "work" / node_id
    command, _shown = render_command_for_run(_node(nodes, node_id), make_inputs(out))
    match = _HEREDOC_RE.search(command)
    assert match is not None
    for module in _imported_modules(match.group(4)):
        _plant_module(out, module, tmp_path / f"MARKER-{module}")
    for name in ("matrix.tsv", "data.h5ad"):
        (tmp_path / "work" / name).write_text("x\n", encoding="utf-8")
    python = _listing_python_stand_in(interpreter, tmp_path / "script-folder.txt")
    bin_folder = _stand_in_bin(tmp_path, {"python": python, "gzip": "exit 0\n"})
    _in_a_shell(command, tmp_path / "work", bin_folder)
    return command, out


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
@pytest.mark.parametrize("node_id", sorted(HEREDOC_CASES))
def test_a_written_script_does_not_import_a_module_planted_in_the_step_folder(
    nodes: NodeRegistry, tmp_path: Path, node_id: str, interpreter: str,
) -> None:
    _make_inputs, name = HEREDOC_CASES[node_id]
    _command, out = _run_written_script(nodes, tmp_path, node_id, interpreter)

    assert _markers(tmp_path) == []
    # While it ran, the script lay alone in its folder; the folder is gone once the command has ended.
    assert (tmp_path / "script-folder.txt").read_text(encoding="utf-8").split() == [name]
    assert [path for path in out.iterdir() if path.name.startswith(f".{Path(name).stem}-")] == []


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_runs_again_in_the_same_step_folder_leave_no_script_folders_behind(
    nodes: NodeRegistry, tmp_path: Path,
) -> None:
    command, out = _run_written_script(nodes, tmp_path, "anndata_inspect", PY)
    bin_folder = tmp_path / "bin"
    _in_a_shell(command, tmp_path / "work", bin_folder)
    # Also when the script fails, and with the shell's exit status kept.
    failing = _stand_in_bin(tmp_path / "failing", {"python": "exit 7\n"})
    ran = _in_a_shell(command, tmp_path / "work", failing)
    assert ran.returncode == 7
    assert [path for path in out.iterdir() if path.name.startswith(".anndata_inspect-")] == []


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
def test_anndata_manipulate_prepares_its_script_in_a_folder_made_for_it(
    nodes: NodeRegistry, tmp_path: Path, interpreter: str,
) -> None:
    node = _node(nodes, "anndata_manipulate")
    out = tmp_path / "work" / "anndata_manipulate"
    inputs = {"input": "data.h5ad", "output": _posix(out)}
    node.PREPARE_EXECUTION(inputs, [])
    folder = inputs["_script_folder"]
    command, _shown = render_command_for_run(node, inputs)
    assert command.endswith(
        f"&& trap 'rm -rf -- {folder}' EXIT "
        f"&& PYTHONSAFEPATH=1 python {folder}/anndata_manipulate.py {folder}/anndata_manipulate.json"
    )
    assert sorted(path.name for path in (out / folder).iterdir()) == ["anndata_manipulate.json", "anndata_manipulate.py"]
    for module in _imported_modules((out / folder / "anndata_manipulate.py").read_text(encoding="utf-8")):
        _plant_module(out, module, tmp_path / f"MARKER-{module}")
    python = _listing_python_stand_in(interpreter, tmp_path / "script-folder.txt")
    bin_folder = _stand_in_bin(tmp_path, {"python": python})

    _in_a_shell(command, tmp_path / "work", bin_folder)

    assert _markers(tmp_path) == []
    assert (tmp_path / "script-folder.txt").read_text(encoding="utf-8").split() == [
        "anndata_manipulate.json", "anndata_manipulate.py",
    ]
    assert not (out / folder).exists()


SCRIPT_NODE_CASES = {
    "cell2location": {"visium_adata": "/data/visium.h5ad", "scrna_adata": "/data/ref.h5ad", "cell_type_key": "type"},
    "esmfold_predict": {"fasta": "/data/proteins.fasta"},
    "scanpy_spatial": {"adata": "/data/a.h5ad"},
    "scanpy_umap": {"matrix_h5": "/data/m.h5"},
    "squidpy": {"visium_path": "/data/outs"},
    "squidpy_qc": {"visium_path": "/data/outs"},
}


@pytest.mark.parametrize("node_id", sorted(SCRIPT_NODE_CASES))
def test_a_prepared_script_lies_alone_in_a_new_folder_of_the_step(
    nodes: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    node = _node(nodes, node_id)
    step = tmp_path / "step" / node_id
    first = node.render_command({**SCRIPT_NODE_CASES[node_id], "output": str(step)})
    second = node.render_command({**SCRIPT_NODE_CASES[node_id], "output": str(step)})

    for command in (first, second):
        script = Path(command[1])
        assert command == ["python", str(script)]
        assert script.parent.parent == step
        assert script.name == node.SCRIPT_FILENAME
    assert Path(first[1]).parent != Path(second[1]).parent
    # The folder of the earlier run is removed when the next one is made: they do not pile up.
    assert not Path(first[1]).parent.exists()
    script = Path(second[1])
    assert list(script.parent.iterdir()) == [script]
    assert [path for path in step.iterdir() if path.is_dir()] == [script.parent]


def test_a_prepared_script_keeps_the_path_preparation_gave_it(nodes: NodeRegistry, tmp_path: Path) -> None:
    node = _node(nodes, "esmfold_predict")
    inputs = {**SCRIPT_NODE_CASES["esmfold_predict"], "output": str(tmp_path / "esmfold_predict")}
    outputs = node.PLAN_OUTPUTS(inputs, tmp_path)
    node.PREPARE_EXECUTION(inputs, outputs)
    assert node.render_command(inputs) == ["python", inputs["_script_path"]]
    assert node.render_command(inputs) == ["python", inputs["_script_path"]]
    assert len([path for path in (tmp_path / "esmfold_predict").iterdir() if path.is_dir()]) == 1


@pytest.mark.parametrize("interpreter", INTERPRETERS, indirect=True)
@pytest.mark.parametrize("node_id", sorted(SCRIPT_NODE_CASES))
def test_a_prepared_script_does_not_import_a_module_planted_in_the_step_folder(
    nodes: NodeRegistry, tmp_path: Path, node_id: str, interpreter: str,
) -> None:
    node = _node(nodes, node_id)
    step = tmp_path / "step" / node_id
    command = node.render_command({**SCRIPT_NODE_CASES[node_id], "output": str(step)})
    script = Path(command[1])
    modules = _imported_modules(script.read_text(encoding="utf-8"))
    assert modules
    for module in modules:
        _plant_module(step, module, tmp_path / f"MARKER-{module}")

    subprocess.run([interpreter, str(script)], cwd=step, env=_tool_environment(dict(node.ENV_VARS)),
                   capture_output=True, timeout=60)
    assert _markers(tmp_path) == []

    # The control: the same script in the step folder, as it was written before, imports the planted module
    # (on this machine's Python only without PYTHONSAFEPATH; before 3.11 also with it).
    shutil.copy(script, step / script.name)
    env = _tool_environment(None) if interpreter == PY else _tool_environment(dict(node.ENV_VARS))
    subprocess.run([interpreter, str(step / script.name)], cwd=step, env=env, capture_output=True, timeout=60)
    assert _markers(tmp_path)


# --- huge numbers --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value", [pytest.param(10**400, id="401 digits"), pytest.param(-(10**400), id="minus 401 digits"),
                                   pytest.param(10**5000, id="5001 digits")])
def test_a_whole_number_past_the_float_range_is_not_a_number(value: int) -> None:
    assert r_number(value) is None
    with pytest.raises(ValueError, match="Input 'steps' must be a number, not "):
        r_number_literal(value, input_name="steps")


def test_numbers_inside_the_float_range_are_unchanged() -> None:
    assert r_number(10**300) == 1e300
    assert r_number_literal(10**30, input_name="x") == str(10**30)
    assert r_number_literal("2.5", input_name="x") == "2.5"


def test_a_long_value_is_cut_short_in_the_message() -> None:
    with pytest.raises(ValueError) as refused:
        r_number_literal("x" * 500, input_name="steps")
    assert len(str(refused.value)) < 120 and str(refused.value).endswith("...'")


def test_a_huge_number_is_a_validation_message_for_the_nodes_that_read_numbers(nodes: NodeRegistry) -> None:
    assert _node(nodes, "allegro").VALIDATE_INPUTS({"inp_ped": "p", "inp_dat": "d", "steps": 10**400}) == (
        "steps must be numeric"
    )
    assert _node(nodes, "ampvis2_boxplot").VALIDATE_INPUTS({"data": "d.rds", "point_size": 10**400}) == (
        "point_size must be a number"
    )
    with pytest.raises(NodeConfigError, match="Input 'min_quality' must be a number"):
        _node(nodes, "amplican").build_script(
            {"config_file": "c.csv", "fastq_files": ["/data/r1.fastq"], "min_quality": 10**400,
             "output": "/work/amplican"}
        )


# --- the operator's mail server keeps the operator's port ----------------------------------------------------------

@pytest.fixture
def mail(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Mail the Notification node would send, recorded instead of sent; no BIONODULO_SMTP_* from this machine."""
    sent: list[dict[str, Any]] = []
    node = NodeRegistry.create_isolated().get("notification")

    async def send_email(self: Any, settings: dict[str, Any], payload: dict[str, Any], timeout: float) -> Any:
        sent.append(settings)
        return {"message_id": "m1", "recipients": settings["to_addresses"]}

    async def no_lookup(host: str, port: int, **_: Any) -> None:
        return None

    monkeypatch.setattr(node, "_send_email", send_email)
    monkeypatch.setattr(
        "bionodulo.nodes.builtin.workflow_enhancement_family.adapter.assert_safe_host_async", no_lookup
    )
    for name in tuple(os.environ):
        if name.startswith("BIONODULO_SMTP_"):
            monkeypatch.delenv(name)
    return sent


def _mail(**settings: Any) -> tuple[bool, dict[str, Any]]:
    import asyncio

    node = NodeRegistry.create_isolated().get("notification")
    assert node is not None
    success, info = asyncio.run(node().run(trigger="always", channel="email", message="done",
                                           smtp_to="lab@public.test", smtp_from="bionodulo@public.test", **settings))
    return success, json.loads(info)


@pytest.mark.parametrize("port", [25, 2525, 6379, 22])
def test_a_workflow_cannot_point_the_operators_mail_server_at_another_port(
    mail: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, port: int,
) -> None:
    monkeypatch.setenv("BIONODULO_SMTP_HOST", "127.0.0.1")

    success, info = _mail(smtp_port=port)

    assert success is False and info["status"] == "failed"
    assert info["error"].startswith(f"smtp_port {port} cannot be used with the mail server set in BIONODULO_SMTP_HOST")
    assert "port 587 (BIONODULO_SMTP_PORT)" in info["error"]
    assert mail == []


@pytest.mark.parametrize(("operator_port", "workflow_port", "used"), [
    ("", None, 587),
    ("", 587, 587),
    ("", 0, 587),
    ("25", None, 25),
    ("25", 587, 25),
    ("25", 25, 25),
    ("2525", 2525, 2525),
])
def test_the_operators_mail_server_is_reached_on_the_operators_port(
    mail: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch,
    operator_port: str, workflow_port: int | None, used: int,
) -> None:
    monkeypatch.setenv("BIONODULO_SMTP_HOST", "127.0.0.1")
    if operator_port:
        monkeypatch.setenv("BIONODULO_SMTP_PORT", operator_port)

    success, _info = _mail(**({} if workflow_port is None else {"smtp_port": workflow_port}))

    assert success is True
    assert [(settings["host"], settings["port"]) for settings in mail] == [("127.0.0.1", used)]


def test_a_port_other_than_the_operators_is_refused_with_the_operators_port_named(
    mail: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BIONODULO_SMTP_HOST", "relay.lab.test")
    monkeypatch.setenv("BIONODULO_SMTP_PORT", "25")

    success, info = _mail(smtp_port=2525)

    assert success is False
    assert "that server is reached on port 25 (BIONODULO_SMTP_PORT)" in info["error"]
    assert mail == []


@pytest.mark.parametrize("port", [25, 465, 587, 2525])
def test_a_mail_server_the_workflow_names_keeps_the_workflows_port(
    mail: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, port: int,
) -> None:
    monkeypatch.setenv("BIONODULO_SMTP_HOST", "127.0.0.1")
    monkeypatch.setenv("BIONODULO_SMTP_PORT", "25")

    success, _info = _mail(smtp_host="smtp.public.test", smtp_port=port)

    assert success is True
    assert [(settings["host"], settings["port"]) for settings in mail] == [("smtp.public.test", port)]


# --- the address guard names its setting only where the setting helps ----------------------------------------------

def _refusal(address: str, allow_private: bool) -> str:
    infos = [(None, None, None, "", (address, 0))]
    with pytest.raises(ValueError) as refused:
        netguard._check_addresses("host.test", infos, allow_private)
    return str(refused.value)


@pytest.mark.parametrize("address", ["10.0.0.5", "192.168.1.10", "172.16.0.1", "fd00::1"])
def test_a_private_address_names_the_setting_that_allows_it(address: str) -> None:
    message = _refusal(address, False)
    assert message.startswith(f"Refusing to connect to non-public address {address} for host 'host.test'.")
    assert "Set BIONODULO_ALLOW_PRIVATE_EGRESS=1 to allow private/internal hosts." in message
    netguard._check_addresses("host.test", [(None, None, None, "", (address, 0))], True)


@pytest.mark.parametrize("address", ["127.0.0.1", "::1", "169.254.169.254", "fe80::1", "224.0.0.1", "0.0.0.0",
                                     "240.0.0.1"])
@pytest.mark.parametrize("allow_private", [False, True])
def test_an_address_the_setting_never_allows_does_not_name_it(address: str, allow_private: bool) -> None:
    message = _refusal(address, allow_private)
    assert message.startswith(f"Refusing to connect to non-public address {address} for host 'host.test'.")
    assert "BIONODULO_ALLOW_PRIVATE_EGRESS" not in message
    assert "never allowed" in message
