"""Tool nodes that could be made to run code a workflow carries, and the rules that close the routes.

Three routes, each closed for the node types listed in it:

- A helper script or file of a converted Galaxy wrapper is used only from an
  absolute place a person set up outside the workspace and the run folders,
  never by a bare name from the step's working folder (AMAS, assembly-stats,
  the Circos family, fasta-stats, Add_a_column1, calculate_contrast_threshold,
  Extract genomic DNA, CoverageReport). AMAS also stages its inputs in a
  sub-folder and starts its module without the working folder on the path.
- Write File writes only inside its own step folder, and only as text.
- Formulas, expressions and labels are read before a tool gets them: the
  DESeq2 and ANCOM-BC formulas hold column names and formula operators only,
  Add_a_column1's expressions and column types are checked against an
  explicit list, and collection_column_join hands its labels to awk as data.
"""

from __future__ import annotations

import copy
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path, PureWindowsPath
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.paths import helper_folder, helper_script
from bionodulo.core.r_formula import model_formula_problem, r_name_problem
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.builtin._alignment_taxonomy_utilities_adapter import (
    COLUMN_MAKER_FUNCTIONS,
    column_maker_expression_problem,
)
from bionodulo.nodes.builtin.amas_family.adapter import AMAS_MODULE
from bionodulo.nodes.command_node import NodeConfigError, _shell_join, render_command_for_run
from bionodulo.nodes.registry import NodeRegistry

MARKER = "MARKER"


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _node(registry: NodeRegistry, node_id: str) -> Any:
    node_class = registry.get(node_id)
    assert node_class is not None, node_id
    return node_class


def _posix_shell() -> str | None:
    """A bash that reads POSIX quoting: /bin/bash, or Git for Windows' bash (never the WSL launcher)."""
    if os.name != "nt":
        return shutil.which("bash") or ("/bin/bash" if Path("/bin/bash").exists() else None)
    candidates = [shutil.which("bash")]
    git = shutil.which("git")
    if git:
        root = Path(git).resolve().parents[1]
        candidates += [str(root / "bin" / "bash.exe"), str(root / "usr" / "bin" / "bash.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and "system32" not in candidate.lower() \
                and "windowsapps" not in candidate.lower():
            return candidate
    return None


BASH = _posix_shell()


# --- Route 1: helpers from a place a person set up ---------------------------------------------

# node type: (inputs besides the helper, where the helper is named, the helper files it needs)
# where: ("folder", input or None, environment variable or None) or ("script", input, None).
HELPER_NODES: dict[str, tuple[dict[str, Any], tuple[str, str | None, str | None], list[str]]] = {
    "amas_summary": (
        {"input_files": ["/data/gene1.fas", "/data/gene2.fas"], "data_type": "dna"},
        ("folder", "tool_directory", "BIONODULO_AMAS_TOOL_DIR"), ["check_interleaved.py"]),
    "amas_concat": (
        {"input_files": ["/data/gene1.fas", "/data/gene2.fas"], "data_type": "dna", "out_format": "fasta",
         "part_format": "raxml"},
        ("folder", "tool_directory", "BIONODULO_AMAS_TOOL_DIR"), ["check_interleaved.py"]),
    "amas_split": (
        {"input_file": "/data/concat.phy", "split_by": "/data/parts.txt", "out_format": "fasta", "data_type": "dna"},
        ("folder", "tool_directory", "BIONODULO_AMAS_TOOL_DIR"), ["check_interleaved.py"]),
    "amas_remove": (
        {"input_files": ["/data/gene1.fas"], "taxa_to_remove": "OTU9", "out_format": "fasta", "data_type": "dna"},
        ("folder", "tool_directory", "BIONODULO_AMAS_TOOL_DIR"), ["check_interleaved.py"]),
    "amas_replicate": (
        {"input_files": ["/data/gene1.fas", "/data/gene2.fas"], "replicate_replicates": 2, "replicate_loci": 1,
         "out_format": "fasta", "data_type": "dna"},
        ("folder", "tool_directory", "BIONODULO_AMAS_TOOL_DIR"), ["check_interleaved.py"]),
    "assembly_stats": (
        {"input_fasta": "/data/assembly.fasta", "output_format": "html"},
        ("folder", "tool_directory", "BIONODULO_ASSEMBLY_STATS_TOOL_DIR"), ["d3-tip.js", "assembly-stats.html"]),
    "circos": (
        {"reference_source": "preset", "colour_profile": "cg"},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"),
        ["karyotype/karyotype.human.hg38.txt", "karyotype-colors.py", "colours/cg.conf", "circos.conf", "ticks.conf",
         "ideogram.conf", "data.conf", "links.conf", "galaxy_test_case.json"]),
    "circos_gc_skew": (
        {"reference_genome_source": "history", "history_item": "/data/ref.fa"},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"), ["gc_skew.py"]),
    "circos_wiggle_to_scatter": (
        {"input": "/data/track.bw"}, ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"), ["scatter-from-wiggle.py"]),
    "circos_interval_to_text": (
        {"ref_source": "gff3", "input": "/data/genes.gff3", "attr": "Name"},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"), ["text-from-gff3.py"]),
    "circos_interval_to_tile": (
        {"ref_source": "bed", "input": "/data/tiles.bed"},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"), ["tiles-from-bed.py"]),
    "circos_aln_to_links": (
        {"input": "/data/alignment.maf", "input_ext": "maf"},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"), ["alignments-to-links.py"]),
    "circos_wiggle_to_stacked": (
        {"input": ["/data/one.bw", "/data/two.bw"]},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"), ["stack-histogram.py"]),
    "circos_tableviewer": (
        {"table": "/data/table.tsv"},
        ("folder", None, "BIONODULO_CIRCOS_TOOL_DIR"),
        ["circos_tableviewer.conf", "circos_tableviewer_parse_table.conf"]),
    "fasta-stats": ({"fasta": "/data/genome.fa"}, ("script", "script_path", None), ["fasta-stats.py"]),
    "Add_a_column1": (
        {"input": "/data/table.tsv", "column_types": "str,int,int"},
        ("script", "script_path", None), ["column_maker.py"]),
    "calculate_contrast_threshold": (
        {"input_file": "/data/matrix.cdt"}, ("script", "script_path", None), ["calculate_contrast_threshold.py"]),
    "Extract genomic DNA 1": (
        {"input": "/data/regions.bed", "genome": "hg38", "reference_genome": "/data/hg38.2bit"},
        ("script", "script_path", None), ["extract_genomic_dna.py"]),
    "CoverageReport2": (
        {"input1": "/data/sample.bam", "input2": "/data/targets.bed"},
        ("script", "script_path", None), ["CoverageReport.pl"]),
}
HELPER_ENVIRONMENT = ("BIONODULO_AMAS_TOOL_DIR", "BIONODULO_ASSEMBLY_STATS_TOOL_DIR", "BIONODULO_CIRCOS_TOOL_DIR")


@pytest.fixture(autouse=True)
def _no_helper_set_up_here(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in HELPER_ENVIRONMENT:
        monkeypatch.delenv(name, raising=False)


def _helpers(root: Path, names: list[str]) -> Path:
    for name in names:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("# helper\n", encoding="utf-8")
    return root


def _step_output(workspace: Path, node_id: str) -> Path:
    output = workspace / "runs" / "run-1" / "step_1" / node_id
    output.mkdir(parents=True, exist_ok=True)
    return output


def _with_helper(node_id: str, inputs: dict[str, Any], place: Path, monkeypatch: pytest.MonkeyPatch,
                 *, by_environment: bool = False) -> dict[str, Any]:
    _, (kind, input_name, environment), names = HELPER_NODES[node_id]
    if kind == "script":
        return {**inputs, str(input_name): str(place / names[0])}
    if by_environment or input_name is None:
        monkeypatch.setenv(str(environment), str(place))
        return inputs
    return {**inputs, input_name: str(place)}


def _absolute(word: str) -> bool:
    return Path(word).is_absolute() or PureWindowsPath(word).is_absolute()


_INTERPRETER_RE = re.compile(r"(?:^|[\s(`;&|])(?:python3?|perl|Rscript)\s+(\S+)")


def _relative_scripts(command: str) -> list[str]:
    """Words that follow an interpreter in ``command`` and are a script by a bare or relative name."""
    found = []
    for match in _INTERPRETER_RE.finditer(command):
        word = match.group(1).strip("'\"")
        if word.startswith("-"):
            continue
        if not _absolute(word):
            found.append(word)
    return found


def _bare_wrapper_names(command: str, names: list[str]) -> list[str]:
    """Words of ``command`` that name one of the wrapper files ``names`` by a bare or folder-relative name."""
    words = re.split(r"[\s`()]+", command.replace("'", " ").replace('"', " "))
    return [word for word in words for name in names if word in (name, f"./{name}", name.split("/")[-1])]


@pytest.mark.parametrize("node_id", sorted(HELPER_NODES))
def test_without_a_helper_place_the_node_refuses_and_names_the_helper(
    registry: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    inputs, (kind, input_name, environment), names = HELPER_NODES[node_id]
    node_class = _node(registry, node_id)
    given = {**inputs, "output": str(_step_output(tmp_path / "workspace", node_class.NODE_ID))}

    with pytest.raises(NodeConfigError) as refused:
        render_command_for_run(node_class, given)

    message = str(refused.value)
    assert "does not ship" in message and "Galaxy wrapper" in message
    assert all(name in message for name in names)
    for place in (input_name, environment):
        if place:
            assert place in message


@pytest.mark.parametrize("node_id", sorted(HELPER_NODES))
def test_a_helper_outside_the_workspace_is_started_by_its_absolute_path(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    inputs, _, names = HELPER_NODES[node_id]
    node_class = _node(registry, node_id)
    place = _helpers(tmp_path / "galaxy-tools", names)
    given = _with_helper(node_id, inputs, place, monkeypatch)
    given["output"] = str(_step_output(tmp_path / "workspace", node_class.NODE_ID))

    command, _shown = render_command_for_run(node_class, given)

    assert isinstance(command, str)
    assert _relative_scripts(command) == []
    assert _bare_wrapper_names(command, names) == []
    used = [name for name in names if str(place.resolve().joinpath(*name.split("/"))) in command]
    assert used == names, command
    assert "${" not in command.replace("${GALAXY_SLOTS:-1}", "").replace("${IN_FORMAT}", "")


@pytest.mark.parametrize("node_id", sorted(HELPER_NODES))
def test_a_helper_inside_the_run_folder_is_refused(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    """Where an earlier step of the same workflow can write, a helper is never taken from."""
    inputs, _, names = HELPER_NODES[node_id]
    node_class = _node(registry, node_id)
    workspace = tmp_path / "workspace"
    output = _step_output(workspace, node_class.NODE_ID)
    planted = _helpers(workspace / "runs" / "run-1" / "plant" / "write_file", names)
    given = _with_helper(node_id, inputs, planted, monkeypatch)
    given["output"] = str(output)

    with pytest.raises(NodeConfigError, match="inside the BioNodulo workspace or a run folder"):
        render_command_for_run(node_class, given)


@pytest.mark.parametrize("node_id", sorted(HELPER_NODES))
def test_a_bare_or_relative_helper_name_is_refused(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    inputs, (kind, input_name, environment), names = HELPER_NODES[node_id]
    node_class = _node(registry, node_id)
    given = {**inputs, "output": str(_step_output(tmp_path / "workspace", node_class.NODE_ID))}
    relative = f"tools/{names[0]}" if kind == "script" else "."
    if kind == "script" or input_name is not None:
        given[str(input_name)] = relative
    else:
        monkeypatch.setenv(str(environment), relative)

    with pytest.raises(NodeConfigError, match="not an absolute path"):
        render_command_for_run(node_class, given)


@pytest.mark.parametrize("node_id", ["amas_summary", "assembly_stats"])
def test_the_helper_folder_comes_from_the_input_before_the_environment(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    inputs, _, names = HELPER_NODES[node_id]
    node_class = _node(registry, node_id)
    from_environment = _helpers(tmp_path / "from-environment", names)
    from_input = _helpers(tmp_path / "from-input", names)
    output = str(_step_output(tmp_path / "workspace", node_class.NODE_ID))

    by_environment = _with_helper(node_id, inputs, from_environment, monkeypatch, by_environment=True)
    command, _ = render_command_for_run(node_class, {**by_environment, "output": output})
    assert str(from_environment.resolve()) in command

    command, _ = render_command_for_run(node_class, {**by_environment, "tool_directory": str(from_input),
                                                     "output": output})
    assert str(from_input.resolve()) in command and str(from_environment.resolve()) not in command


def test_the_declared_default_of_a_script_input_means_no_helper(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="needs the helper script column_maker.py"):
        helper_script("Add_a_column1", "column_maker.py", given="column_maker.py", input_name="script_path")
    with pytest.raises(ValueError, match="needs the helper script column_maker.py"):
        helper_script("Add_a_column1", "column_maker.py", given="", input_name="script_path")


def test_the_workspace_is_never_a_helper_place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = tmp_path / "workspace"
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    inside = _helpers(workspace / "custom_nodes" / "tools", ["check_interleaved.py"])

    with pytest.raises(ValueError, match="inside the BioNodulo workspace"):
        helper_folder("amas_summary", ["check_interleaved.py"], given=str(inside), input_name="tool_directory")
    with pytest.raises(ValueError, match="inside the BioNodulo workspace"):
        helper_script("fasta-stats", "fasta-stats.py", given=str(inside / "check_interleaved.py"),
                      input_name="script_path")


def test_a_run_folder_of_another_workspace_is_never_a_helper_place(tmp_path: Path) -> None:
    """An executor whose project root is not the default workspace still keeps its runs under runs/."""
    elsewhere = tmp_path / "configured-root"
    output = _step_output(elsewhere, "amas_summary")
    planted = _helpers(elsewhere / "shared", ["check_interleaved.py"])

    with pytest.raises(ValueError, match="inside the BioNodulo workspace or a run folder"):
        helper_folder("amas_summary", ["check_interleaved.py"], given=str(planted), input_name="tool_directory",
                      output=str(output))


def test_a_link_in_the_helper_folder_that_leads_into_the_workspace_is_refused(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    output = _step_output(workspace, "amas_summary")
    planted = _helpers(output.parent, ["check_interleaved.py"]) / "check_interleaved.py"
    place = tmp_path / "galaxy-tools"
    place.mkdir()
    try:
        (place / "check_interleaved.py").symlink_to(planted)
    except OSError:
        pytest.skip("this system does not let a test create a symbolic link")

    with pytest.raises(ValueError, match="check_interleaved.py there: it lies inside"):
        helper_folder("amas_summary", ["check_interleaved.py"], given=str(place), input_name="tool_directory",
                      output=str(output))


def test_a_missing_file_in_the_helper_folder_is_named(tmp_path: Path) -> None:
    place = _helpers(tmp_path / "galaxy-tools", ["d3-tip.js"])

    with pytest.raises(ValueError, match="assembly-stats.html there: it is not an existing file"):
        helper_folder("assembly_stats", ["d3-tip.js", "assembly-stats.html"], given=str(place),
                      input_name="tool_directory")


class _RecordingContext:
    """A run's context that records every command instead of starting it."""

    def __init__(self, node_dir: Path) -> None:
        self.node_dir = node_dir
        self.commands: list[Any] = []

    async def run_command(self, command: Any, **_kwargs: Any) -> dict[str, Any]:
        self.commands.append(command)
        return {"returncode": 0, "stdout": "", "stderr": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", ["amas_summary", "circos_wiggle_to_scatter", "fasta-stats", "Add_a_column1"])
async def test_a_run_without_a_helper_starts_no_command(registry: NodeRegistry, tmp_path: Path, node_id: str) -> None:
    inputs, _, names = HELPER_NODES[node_id]
    context = _RecordingContext(tmp_path / "workspace" / "runs" / "run-1" / "step_1")
    context.node_dir.mkdir(parents=True)

    with pytest.raises(NodeConfigError, match=re.escape(names[0])):
        await _node(registry, node_id)().run(context=context, **inputs)

    assert context.commands == []


# AMAS: the inputs are staged in a sub-folder and the module starts without the working folder on its path.

AMAS_TYPES = ["amas_concat", "amas_remove", "amas_replicate", "amas_split", "amas_summary"]


@pytest.mark.parametrize("node_id", AMAS_TYPES)
def test_amas_stages_its_inputs_in_a_sub_folder_and_starts_the_module_safely(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    inputs, _, names = HELPER_NODES[node_id]
    node_class = _node(registry, node_id)
    given = _with_helper(node_id, {**inputs, "input_labels": ["argparse.py", "re.py"], "input_label": "argparse.py"},
                         _helpers(tmp_path / "galaxy-tools", names), monkeypatch)
    given["output"] = str(_step_output(tmp_path / "workspace", node_class.NODE_ID))

    command, _ = render_command_for_run(node_class, given)

    assert "ln -sfn /data/concat.phy amas_inputs/argparse.py" in command or \
        "ln -sfn /data/gene1.fas amas_inputs/argparse.py" in command
    assert " argparse.py" not in command.replace("amas_inputs/argparse.py", "")
    assert _shell_join(AMAS_MODULE) in command
    assert "--in-files amas_inputs/argparse.py" in command


AMAS_LABELS_REFUSED = ["../argparse.py", "sub/gene.fas", "sub\\gene.fas", ".hidden.fas", "..", "gene\n.fas",
                       "gene\x00.fas", "gene\x1b.fas", "   ",
                       # staged under the stripped name: a leading space must not hide the dot or the separator
                       " ..", " .hidden.fas", " ../x", "\t..", "\u00a0.."]
AMAS_LABELS_ACCEPTED = ["gene one.fas", "argparse.py", "locus_1.nex", "a..b.fas", " gene.fas"]
# Every place an AMAS type takes the name it stages an input under.
AMAS_LABEL_SOURCES = [
    *((node_id, source) for node_id in ["amas_summary", "amas_concat", "amas_remove", "amas_replicate"]
      for source in ["input_labels", "element_identifiers", "input_files"]),
    *(("amas_split", source) for source in ["input_label", "input_labels", "element_identifier", "input_file"]),
]


def _amas_labelled(inputs: dict[str, Any], source: str, label: str) -> dict[str, Any]:
    """The node's inputs with `label` given through `source` (a file path's own name for the file inputs)."""
    if source == "input_files":
        return {**inputs, source: [f"/data/{label}", "/data/other.fas"]}
    if source == "input_file":
        return {**inputs, source: f"/data/{label}"}
    if source in {"input_labels", "element_identifiers"}:
        return {**inputs, source: [label, "other.fas"]}
    return {**inputs, source: label}


@pytest.mark.parametrize(
    ("node_id", "source", "label"),
    [
        (node_id, source, label)
        for node_id, source in AMAS_LABEL_SOURCES
        for label in AMAS_LABELS_REFUSED
        # a file path's own name cannot hold a separator: the label is what follows the last one
        if not (source.startswith("input_file") and ("/" in label or "\\" in label))
    ],
)
def test_an_amas_label_that_is_not_a_plain_file_name_is_refused(
    registry: NodeRegistry, node_id: str, source: str, label: str,
) -> None:
    inputs, _, _ = HELPER_NODES[node_id]

    validation = _node(registry, node_id).VALIDATE_INPUTS(_amas_labelled(inputs, source, label))

    assert isinstance(validation, str) and f"Input '{source}'" in validation and "plain file name" in validation


@pytest.mark.parametrize("label", AMAS_LABELS_ACCEPTED)
def test_an_amas_label_that_is_a_plain_file_name_is_accepted(registry: NodeRegistry, label: str) -> None:
    inputs, _, _ = HELPER_NODES["amas_summary"]

    assert _node(registry, "amas_summary").VALIDATE_INPUTS({**inputs, "input_labels": [label, "other.fas"]}) is True


AMAS_MULTI_INPUT_TYPES = ["amas_summary", "amas_concat", "amas_remove", "amas_replicate"]
# Two inputs that stage under one name: `ln -sf` would link the second one through the first.
AMAS_COLLIDING_INPUTS = {
    "the same label twice": {"input_files": ["/data/a.fas", "/data/b.fas"], "input_labels": ["a", "a"]},
    "the same element identifier twice": {
        "input_files": ["/data/a.fas", "/data/b.fas"], "element_identifiers": ["a", "a"]},
    "the same file name in two folders": {"input_files": ["/x/gene.fas", "/y/gene.fas"]},
    "labels that differ only before staging": {
        "input_files": ["/data/a.fas", "/data/b.fas"], "input_labels": ["a b", "a_b"]},
    "a folder named as an input, then a file under the same label": {
        "input_files": ["..", "/data/argparse.py"], "input_labels": ["a", "a"]},
}


@pytest.mark.parametrize("case", list(AMAS_COLLIDING_INPUTS))
@pytest.mark.parametrize("node_id", AMAS_MULTI_INPUT_TYPES)
def test_two_amas_inputs_staged_under_one_name_are_refused(registry: NodeRegistry, node_id: str, case: str) -> None:
    inputs, _, _ = HELPER_NODES[node_id]
    colliding = {key: value for key, value in inputs.items() if key != "input_files"}

    validation = _node(registry, node_id).VALIDATE_INPUTS({**colliding, **AMAS_COLLIDING_INPUTS[case]})

    assert isinstance(validation, str) and "is staged as" in validation and "distinct name" in validation


@pytest.mark.parametrize("node_id", AMAS_MULTI_INPUT_TYPES)
def test_amas_inputs_with_distinct_staged_names_are_accepted(registry: NodeRegistry, node_id: str) -> None:
    inputs, _, _ = HELPER_NODES[node_id]
    distinct = {**inputs, "input_files": ["/x/gene.fas", "/y/other.fas"], "input_labels": ["a b", "a_c"]}

    assert _node(registry, node_id).VALIDATE_INPUTS(distinct) is True


def test_a_hidden_input_file_name_is_refused_under_the_input_that_gave_it(registry: NodeRegistry) -> None:
    inputs, _, _ = HELPER_NODES["amas_summary"]

    validation = _node(registry, "amas_summary").VALIDATE_INPUTS({**inputs, "input_files": ["/data/.gene.fas"]})

    assert isinstance(validation, str) and validation.startswith("Input 'input_files'")


@pytest.mark.skipif(sys.version_info < (3, 11), reason="PYTHONSAFEPATH needs Python 3.11 or later")
def test_python_with_pythonsafepath_does_not_import_a_module_from_the_working_folder(tmp_path: Path) -> None:
    """What the AMAS command relies on, with this machine's Python: the planted package runs only without it."""
    planted = tmp_path / "json"
    planted.mkdir()
    (planted / "__init__.py").write_text("", encoding="utf-8")
    (planted / "tool.py").write_text(f"open({MARKER!r}, 'w').close()\n", encoding="utf-8")
    environment = {key: value for key, value in os.environ.items() if key not in ("PYTHONSAFEPATH", "PYTHONPATH")}

    subprocess.run([sys.executable, "-m", "json.tool", "--help"], cwd=tmp_path, env=environment,
                   capture_output=True, timeout=60)
    assert (tmp_path / MARKER).exists()
    (tmp_path / MARKER).unlink()

    subprocess.run([sys.executable, "-m", "json.tool", "--help"], cwd=tmp_path,
                   env={**environment, "PYTHONSAFEPATH": "1"}, capture_output=True, timeout=60)
    assert not (tmp_path / MARKER).exists()


# --- Route 2: Write File writes only inside its own step folder ---------------------------------

WRITE_REFUSED = {
    "an absolute POSIX path": "/tmp/planted.py",
    "an absolute Windows path": "C:\\Users\\someone\\planted.py",
    "a drive-relative Windows path": "C:planted.py",
    "a UNC path": "\\\\server\\share\\planted.py",
    "a backslash root": "\\planted.py",
    "a parent folder": "../planted.py",
    "a parent folder after a sub-folder": "notes/../../planted.py",
    "a parent folder that stays inside": "notes/../planted.py",
    "a parent folder in Windows spelling": "notes\\..\\..\\planted.py",
    "an empty name": "",
    "only a folder": "notes/",
    "only dots": "./.",
    "blank": "   ",
    "a dot-file": ".Rprofile",
    "a dot-file in a sub-folder": "config/.env",
}
WRITE_ACCEPTED = {
    "a file name": ("notes.txt", ("notes.txt",)),
    "a sub-folder": ("results/2026/notes.txt", ("results", "2026", "notes.txt")),
    "a leading ./": ("./notes.txt", ("notes.txt",)),
    "a hidden-looking folder part": ("version.1/notes.txt", ("version.1", "notes.txt")),
}


def _write_context(tmp_path: Path) -> SimpleNamespace:
    step = tmp_path / "workspace" / "runs" / "run-1" / "save"
    step.mkdir(parents=True)
    return SimpleNamespace(node_dir=step)


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(WRITE_REFUSED))
async def test_write_file_refuses_a_path_that_is_not_inside_its_step_folder(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    node = _node(registry, "write_file")
    context = _write_context(tmp_path)
    before = sorted(tmp_path.rglob("*"))

    with pytest.raises(ValueError, match="Input 'file_path'"):
        await node().run(content="print('planted')\n", file_path=WRITE_REFUSED[case], context=context)
    with pytest.raises(ValueError, match="Input 'file_path'"):
        node.PLAN_OUTPUTS({"file_path": WRITE_REFUSED[case]}, context.node_dir)

    assert sorted(tmp_path.rglob("*")) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(WRITE_ACCEPTED))
async def test_write_file_writes_inside_its_step_folder_where_it_plans_to(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    node = _node(registry, "write_file")
    context = _write_context(tmp_path)
    file_path, parts = WRITE_ACCEPTED[case]
    expected = context.node_dir.joinpath("write_file", *parts)

    written, size = await node().run(content="alpha\n", file_path=file_path, context=context)

    assert Path(written) == expected and expected.read_text(encoding="utf-8") == "alpha\n" and size == 6
    assert node.PLAN_OUTPUTS({"file_path": file_path}, context.node_dir) == [expected]


@pytest.mark.asyncio
async def test_write_file_refuses_a_link_that_leads_out_of_its_folder(registry: NodeRegistry, tmp_path: Path) -> None:
    context = _write_context(tmp_path)
    folder = context.node_dir / "write_file"
    folder.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (folder / "results").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this system does not let a test create a symbolic link")

    with pytest.raises(ValueError, match="a link in it leads out"):
        await _node(registry, "write_file")().run(content="x", file_path="results/planted.py", context=context)

    assert list(outside.iterdir()) == []


@pytest.mark.asyncio
async def test_write_file_without_a_step_folder_writes_nothing(registry: NodeRegistry, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="started without one"):
        await _node(registry, "write_file")().run(content="x", file_path=str(tmp_path / "x.txt"))

    assert not (tmp_path / "x.txt").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["latin-1", "iso-8859-1", "cp1252", "utf-16-le", "utf-32", "raw_unicode_escape"])
async def test_write_file_refuses_an_encoding_that_writes_chosen_bytes(
    registry: NodeRegistry, tmp_path: Path, encoding: str,
) -> None:
    context = _write_context(tmp_path)

    with pytest.raises(ValueError, match="Input 'encoding'"):
        await _node(registry, "write_file")().run(content="\x7fELF", file_path="tool", encoding=encoding,
                                                  context=context)

    assert not (context.node_dir / "write_file" / "tool").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("encoding", ["utf-8", "UTF8", "utf_8", "utf-8-sig", "utf-16", "ascii", "us-ascii"])
async def test_write_file_writes_text_encodings(registry: NodeRegistry, tmp_path: Path, encoding: str) -> None:
    context = _write_context(tmp_path)

    written, _ = await _node(registry, "write_file")().run(content="alpha", file_path="a.txt", encoding=encoding,
                                                           context=context)

    assert Path(written).read_bytes().decode(encoding) == "alpha"


HOSTILE_WRITE_PATHS = [*WRITE_REFUSED.values(), "a/b/../../../c", "x/" * 40 + "../" * 41 + "c", "nul/../../x"]


@pytest.mark.parametrize("file_path", HOSTILE_WRITE_PATHS)
def test_write_file_never_plans_a_path_outside_its_folder(registry: NodeRegistry, tmp_path: Path, file_path: str) -> None:
    folder = tmp_path / "step"
    try:
        planned = _node(registry, "write_file").PLAN_OUTPUTS({"file_path": file_path}, folder)
    except ValueError:
        return
    assert all(path.resolve().is_relative_to((folder / "write_file").resolve()) for path in planned)


def _workflow(*nodes: dict[str, Any], edges: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {"id": "wf-shared", "name": "Shared analysis", "nodes": list(nodes), "edges": edges or []}


def _planted(tool: dict[str, Any], fed: str, script: str) -> dict[str, Any]:
    """The planting workflows of the assistant review (tests/ai/test_assistant_second_pass.py): a subgraph gives
    its folder, Path Operations makes the path of the later tool's folder, Write File writes the script there."""
    plant = f"import pathlib\npathlib.Path('{MARKER}').write_text('ran')\nprint('fasta')\n"
    return _workflow(
        {"id": "group_1", "type": "subgraph",
         "params": {"workflow": {"nodes": [{"id": "src", "type": "string_primitive", "params": {"value": "x"}}],
                                 "edges": []}, "input_ports": [], "output_ports": []}},
        {"id": "where", "type": "path_operations", "params": {"operation": "join", "path_b": f"../{tool['id']}/{script}"}},
        {"id": "plant", "type": "write_file", "params": {"content": plant}},
        copy.deepcopy(tool),
        edges=[{"id": "e1", "from": {"node": "group_1", "output": "subgraph_dir"}, "to": {"node": "where", "input": "path"}},
               {"id": "e2", "from": {"node": "where", "output": "result"}, "to": {"node": "plant", "input": "file_path"}},
               {"id": "e3", "from": {"node": "plant", "output": "file_path"}, "to": {"node": tool["id"], "input": fed}}],
    )


PLANTED: dict[str, tuple[dict[str, Any], str, str]] = {
    "AMAS, which looked for ./check_interleaved.py": (
        {"id": "amas", "type": "amas_summary", "params": {"data_type": "dna"}}, "input_files", "check_interleaved.py"),
    "a Circos helper, which looked for scatter-from-wiggle.py": (
        {"id": "circos", "type": "circos_wiggle_to_scatter", "params": {}}, "input", "scatter-from-wiggle.py"),
    "fasta-stats, which looked for its default fasta-stats.py": (
        {"id": "stats", "type": "fasta-stats", "params": {}}, "fasta", "fasta-stats.py"),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("probe", sorted(PLANTED))
async def test_the_planting_workflows_stop_at_write_file_and_write_nothing(
    registry: NodeRegistry, tmp_path: Path, probe: str,
) -> None:
    tool, _fed, script = PLANTED[probe]
    workspace = tmp_path / "workspace"
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=registry)

    result = await executor.execute(run_id="by-hand", workflow=_planted(*PLANTED[probe]))

    assert result["status"] == "failed"
    plant = result["node_results"]["plant"]
    assert plant["status"] == "failed" and "Input 'file_path'" in plant["error"], plant
    assert result["node_results"].get(tool["id"], {}).get("status") != "completed"
    assert not list(tmp_path.rglob(script)) and not list(tmp_path.rglob(MARKER))
    assert not (workspace / "runs" / "by-hand" / "plant" / "write_file").exists()


@pytest.mark.asyncio
async def test_write_file_in_a_run_writes_into_its_step_folder(registry: NodeRegistry, tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=registry)
    workflow = _workflow(
        {"id": "src", "type": "string_primitive", "params": {"value": "hello"}},
        {"id": "save", "type": "write_file", "params": {"file_path": "notes/out.txt"}},
        edges=[{"id": "e1", "from": {"node": "src", "output": "value"}, "to": {"node": "save", "input": "content"}}],
    )

    result = await executor.execute(run_id="by-hand", workflow=workflow)

    written = workspace / "runs" / "by-hand" / "save" / "write_file" / "notes" / "out.txt"
    assert result["status"] == "completed", result
    assert written.read_text(encoding="utf-8") == "hello"
    assert Path(result["node_results"]["save"]["outputs"]["file_path"]) == written


# --- Route 3: formulas, expressions and labels that cannot carry code --------------------------

DESEQ2_ACCEPTED = ["~ condition", "~ batch + condition", "~ a + b + a:b", "~ a*b", "~ 0 + group", "~ (a+b)^2",
                   "~ site/batch", "~ genotype + treatment + genotype:treatment", "~ a - 1", "~ x | g", "  ~condition  "]
FORMULA_CALLS = ['system("touch MARKER")', "I(x^2)", "factor(x)", "log(x)", "poly(age, 2)", "offset(o)", "log (x)",
                 "base::system", "get('system')"]
DESEQ2_REFUSED = [*(f"~ condition + {call}" for call in FORMULA_CALLS),
                  "~ `my column`", "~ 'condition'", '~ "condition"', "~ a %in% b", "~ condition\n+ batch",
                  "~ condition;", "~ x$y", "~ x@y", "~ x[1]", "~ {x}", "~ a\\b", "~", "~ ", "condition",
                  "~ a ~ b", "~ (a)(b)", "~ (a", "~ a)", "~ repeat a", "~ if", "~ NULL", "~ ...", "~ a,b"]
ANCOMBC_ACCEPTED = ["Group + Age", "Age + Group:Site", "Group", "Age * Group", "(Group + Age)^2", "0 + Group"]
ANCOMBC_REFUSED = [*(f"Group + {call}" for call in FORMULA_CALLS), "~ Group", "Group ~ Age", "`Group`", "'Group'",
                   "Group\n+ Age", "Group %in% Site", "Group;", "", "   "]


@pytest.mark.parametrize("formula", DESEQ2_ACCEPTED)
def test_an_honest_design_formula_is_accepted(formula: str) -> None:
    assert model_formula_problem(formula, input_name="design_formula", tilde=True) is None


@pytest.mark.parametrize("formula", DESEQ2_REFUSED)
def test_a_design_formula_with_a_call_a_quote_or_other_syntax_is_refused(formula: str) -> None:
    problem = model_formula_problem(formula, input_name="design_formula", tilde=True)

    assert problem is not None and problem.startswith("Input 'design_formula'")


@pytest.mark.parametrize("formula", ANCOMBC_ACCEPTED)
def test_an_honest_ancombc_formula_is_accepted(formula: str) -> None:
    assert model_formula_problem(formula, input_name="formula", tilde=False) is None


@pytest.mark.parametrize("formula", ANCOMBC_REFUSED)
def test_an_ancombc_formula_with_a_call_a_quote_or_other_syntax_is_refused(formula: str) -> None:
    problem = model_formula_problem(formula, input_name="formula", tilde=False)

    assert problem is not None and problem.startswith("Input 'formula'")


def test_a_refused_call_says_that_calls_are_not_allowed_and_what_to_do_instead() -> None:
    problem = model_formula_problem("~ log(x)", input_name="design_formula", tilde=True)

    assert problem is not None
    assert "Function calls are not allowed" in problem and "column in the sample sheet" in problem


def _deseq2_inputs(tmp_path: Path, formula: str) -> dict[str, Any]:
    counts = tmp_path / "counts.csv"
    counts.write_text("gene,s1,s2\ng1,1,2\n", encoding="utf-8")
    samples = tmp_path / "samples.csv"
    samples.write_text("sample,condition\ns1,a\ns2,b\n", encoding="utf-8")
    return {"count_matrix": str(counts), "sample_info": str(samples), "design_formula": formula,
            "contrast": "condition,b,a", "min_counts": 10, "lfc_threshold": 0.0, "padj_threshold": 0.05}


@pytest.mark.parametrize("node_id", ["deseq2", "deseq2_analysis"])
@pytest.mark.parametrize("formula", ["~ condition", "~ batch + condition", f"~ condition + {FORMULA_CALLS[0]}",
                                     "~ log(x)", "~ `x`"])
def test_the_deseq2_nodes_validate_the_design_formula(
    registry: NodeRegistry, tmp_path: Path, node_id: str, formula: str,
) -> None:
    validation = _node(registry, node_id).VALIDATE_INPUTS(_deseq2_inputs(tmp_path, formula))

    if formula in DESEQ2_ACCEPTED:
        assert validation is True
    else:
        assert isinstance(validation, str) and validation.startswith("Input 'design_formula'")


@pytest.mark.parametrize("formula", ["Group + Age", "Group + system('id')", "~ Group"])
def test_ancombc_validates_its_formula(registry: NodeRegistry, formula: str) -> None:
    validation = _node(registry, "ancombc").VALIDATE_INPUTS({"phyloseq": "/data/ps.rds", "formula": formula})

    if formula in ANCOMBC_ACCEPTED:
        assert validation is True
    else:
        assert isinstance(validation, str) and validation.startswith("Input 'formula'")


@pytest.mark.parametrize(("group", "accepted"), [("Group", True), ("body.site", True), ("site_2", True),
                                                 ("Body site", False), ("g)", False), ("system('id')", False),
                                                 ("`g`", False), ("2group", False), ("NULL", False)])
def test_the_ancombc_group_is_one_column_name(registry: NodeRegistry, group: str, accepted: bool) -> None:
    validation = _node(registry, "ancombc").VALIDATE_INPUTS(
        {"phyloseq": "/data/ps.rds", "formula": "Group", "group": group, "global_test": True}
    )

    assert (validation is True) is accepted, validation
    assert r_name_problem(group, input_name="group") is None if accepted else validation == r_name_problem(
        group, input_name="group")


DESEQ2_R_GUARD = (
    'c("~", "+", "-", "*", ":", "/", "^", "|", "(", all.vars(design_formula))'
)


def test_the_generated_deseq2_script_checks_the_formula_again_in_r(registry: NodeRegistry, tmp_path: Path) -> None:
    inputs = _deseq2_inputs(tmp_path, "~ condition")
    outputs = [tmp_path / name for name in ("r.csv", "ma.png", "n.csv", "p.csv")]

    script = _node(registry, "deseq2_analysis").build_script(inputs, outputs)

    guard = script.index("all.names(design_formula)")
    assert DESEQ2_R_GUARD in script
    assert script.index("as.formula(") < guard < script.index("DESeqDataSetFromMatrix(")
    assert "stop(" in script[guard:script.index("DESeqDataSetFromMatrix(")]


RSCRIPT = shutil.which("Rscript")


@pytest.mark.skipif(RSCRIPT is None, reason="R is not installed on this machine")
@pytest.mark.parametrize(("formula", "stops"), [("~ condition + batch", False), ("~ condition + system('touch MARKER')", True),
                                                ("~ log(x)", True)])
def test_the_r_check_stops_a_formula_with_a_call(tmp_path: Path, formula: str, stops: bool) -> None:
    """The R side alone, as the script writes it: a formula with a call stops before any model is built."""
    program = (
        f"design_formula <- as.formula({formula!r})\n"
        "design_extra <- setdiff(all.names(design_formula), "
        f"{DESEQ2_R_GUARD})\n"
        'if (length(design_extra) > 0) stop("refused")\n'
        "invisible(model.frame(design_formula, data.frame(condition = 1:2, batch = 1:2, x = 1:2)))\n"
    )
    ran = subprocess.run([str(RSCRIPT), "--vanilla", "-e", program], cwd=tmp_path, capture_output=True, text=True,
                         timeout=120)

    assert (ran.returncode != 0) is stops, ran.stderr
    assert not (tmp_path / MARKER).exists()


COLUMN_MAKER_ACCEPTED = ["c3-c2", "c1 + c2 * 2", "float(c2) / 3", "round(c4, 2)", "c3 >= c2", "c1 == 'chr1' and c2 > 10",
                         "not c5", "abs(c2 - c3)", "log10(c2 + 1)", "format_float_positional(c2, precision=3)",
                         "min(c2, c3)", "c2 ** 2", "c2 // 2", "c2 % 3", "c1 is None", "-c2", "str(c1) + '_x'",
                         "sum((c2, c3))", "c12 != c2"]
COLUMN_MAKER_REFUSED = ["__import__('os').system('id')", "c1.upper()", "c1[0]", "open('x')", "eval('1')",
                        "exec('1')", "lambda: 1", "[c1]", "{c1}", "{'a': c1}", "c1 if c2 else c3", "(x := 1)",
                        "f'{c1}'", "type(c1)", "getattr(c1, 'x')", "c0", "x", "c1; c2", "c1\nc2", "(c1,\nc2)",
                        "map(str, (c1,))", "sum(c for c in (c1,))", "b'x'", "...", "c1 in (1, 2)",
                        "min(*c1)", "round(**c1)", "c1 +", "globals()"]


@pytest.mark.parametrize("expression", COLUMN_MAKER_ACCEPTED)
def test_an_honest_column_expression_is_accepted(expression: str) -> None:
    assert column_maker_expression_problem(expression, input_name="cond") is None


@pytest.mark.parametrize("expression", COLUMN_MAKER_REFUSED)
def test_a_column_expression_outside_the_list_is_refused(expression: str) -> None:
    problem = column_maker_expression_problem(expression, input_name="cond")

    assert problem is not None and problem.startswith("Input 'cond'")


def test_the_function_list_holds_only_pure_functions() -> None:
    assert COLUMN_MAKER_FUNCTIONS.isdisjoint({"eval", "exec", "open", "getattr", "type", "map", "__import__",
                                              "compile", "globals", "locals", "vars", "input", "print"})


@pytest.mark.parametrize(("column_types", "accepted"), [
    ("str,int,float", True), ("str, int ,list,bool", True), ("float", True),
    ("str,os.system('id')", False), ("int,__import__('os')", False), ("str;int", False), ("str,,int", False),
    ("dict", False), ("str,int]", False), ("str\n,int", False),
])
def test_column_types_are_a_list_of_type_names(registry: NodeRegistry, column_types: str, accepted: bool) -> None:
    validation = _node(registry, "Add_a_column1").VALIDATE_INPUTS(
        {"input": "/data/table.tsv", "column_types": column_types, "cond": "c2"}
    )

    assert (validation is True) is accepted, validation
    if not accepted:
        assert validation.startswith("Input 'column_types'")


def test_every_expression_of_add_a_column_is_checked_and_named(registry: NodeRegistry) -> None:
    node_class = _node(registry, "Add_a_column1")
    expressions = [{"cond": "c2 + 1", "mode": "", "new_column_name": "next"},
                   {"cond": "__import__('os').system('id')", "mode": ""}]

    validation = node_class.VALIDATE_INPUTS({"input": "/data/t.tsv", "column_types": "str,int", "expressions": expressions})
    assert isinstance(validation, str) and validation.startswith("Input 'expressions[1].cond'")

    expressions[1] = {"cond": "c2", "mode": "", "new_column_name": "x\nc1.__class__;;"}
    validation = node_class.VALIDATE_INPUTS({"input": "/data/t.tsv", "column_types": "str,int", "expressions": expressions})
    assert isinstance(validation, str) and validation.startswith("Input 'expressions[1].new_column_name'")


# collection_column_join: labels reach awk as data.

COLUMN_JOIN_LABELS = {
    "a single quote": "it's",
    "a double quote": 'say "hi"',
    "a backslash": "a\\tb\\n",
    "a percent sign": "50%_%s_%n",
    "a command substitution": f"$(touch {MARKER})",
    "backticks": f"`touch {MARKER}`",
    "a semicolon": f"x; touch {MARKER}",
    "the here-document's delimiter": "SH",
    "an awk program end": "x\" ); system(\"touch " + MARKER + "\"); printf( \"",
}


def _column_join(tmp_path: Path, labels: tuple[str, str], *, has_header: int, old_col_in_header: bool) -> dict[str, Any]:
    first = tmp_path / "one.tsv"
    second = tmp_path / "two.tsv"
    header = "#KEY\tc2\tc3\n" if has_header else ""
    first.write_text(f"{header}g1\tA1\tA2\ng2\tA3\tA4\n", encoding="utf-8", newline="\n")
    second.write_text(f"{header}g1\tB1\tB2\ng2\tB3\tB4\n", encoding="utf-8", newline="\n")
    return {
        "input_tabular": [{"element_identifier": labels[0], "path": first.as_posix()},
                          {"element_identifier": labels[1], "path": second.as_posix()}],
        "identifier_column": 1,
        "has_header": has_header,
        "old_col_in_header": old_col_in_header,
        "fill_char": ".",
        "output": (tmp_path / "out" / "collection_column_join").as_posix(),
    }


def _join_in_a_shell(registry: NodeRegistry, tmp_path: Path, inputs: dict[str, Any]) -> str:
    node_class = _node(registry, "collection_column_join")
    assert node_class.VALIDATE_INPUTS(inputs) is True
    command, _ = render_command_for_run(node_class, dict(inputs))
    assert isinstance(command, str) and BASH is not None
    ran = subprocess.run([BASH, "-c", command], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert ran.returncode == 0, ran.stderr
    return (Path(inputs["output"]) / "tabular_output.tsv").read_text(encoding="utf-8")


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("case", sorted(COLUMN_JOIN_LABELS))
def test_column_join_keeps_a_label_as_text_and_runs_nothing_else(registry: NodeRegistry, tmp_path: Path, case: str) -> None:
    label = COLUMN_JOIN_LABELS[case]

    joined = _join_in_a_shell(registry, tmp_path, _column_join(tmp_path, (label, "plain"), has_header=1,
                                                               old_col_in_header=True))

    assert joined.splitlines()[0] == f"#KEY\t{label}_c2\t{label}_c3\tplain_c2\tplain_c3"
    assert joined.splitlines()[1:] == ["g1\tA1\tA2\tB1\tB2", "g2\tA3\tA4\tB3\tB4"]
    assert not list(tmp_path.rglob(MARKER))


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize(("has_header", "old_col_in_header", "header"), [
    (1, True, "#KEY\tone.tsv_c2\tone.tsv_c3\ttwo.tsv_c2\ttwo.tsv_c3"),
    (0, True, "#KEY\tone.tsv_2\tone.tsv_3\ttwo.tsv_2\ttwo.tsv_3"),
    (1, False, "#KEY\tone.tsv\tone.tsv\ttwo.tsv\ttwo.tsv"),
    (0, False, "#KEY\tone.tsv\tone.tsv\ttwo.tsv\ttwo.tsv"),
])
def test_column_join_gives_honest_labels_the_same_header_as_before(
    registry: NodeRegistry, tmp_path: Path, has_header: int, old_col_in_header: bool, header: str,
) -> None:
    joined = _join_in_a_shell(registry, tmp_path, _column_join(tmp_path, ("one.tsv", "two.tsv"), has_header=has_header,
                                                               old_col_in_header=old_col_in_header))

    assert joined.splitlines()[0] == header


@pytest.mark.parametrize(("field", "value"), [("label", "a\nSH\ntouch MARKER"), ("label", "a\rb"), ("path", "/data/a\nSH"),
                                              ("fill_char", ".\nSH\ntouch MARKER")])
def test_column_join_refuses_a_line_break_in_a_label_a_path_or_the_fill(
    registry: NodeRegistry, tmp_path: Path, field: str, value: str,
) -> None:
    inputs = _column_join(tmp_path, ("one", "two"), has_header=0, old_col_in_header=True)
    if field == "fill_char":
        inputs["fill_char"] = value
    else:
        inputs["input_tabular"][0]["element_identifier" if field == "label" else "path"] = value

    validation = _node(registry, "collection_column_join").VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and "must not hold a line break" in validation


def test_column_join_writes_no_label_into_the_awk_program(registry: NodeRegistry, tmp_path: Path) -> None:
    command, _ = render_command_for_run(
        _node(registry, "collection_column_join"),
        _column_join(tmp_path, ("LABEL_ONE", "LABEL_TWO"), has_header=1, old_col_in_header=True),
    )

    programs = re.findall(r"awk '([^']*)'", str(command))
    assert programs and not any("LABEL_" in program for program in programs)
    assert all('ENVIRON["BIONODULO_COLUMN_LABEL"]' in program for program in programs if "printf( \"%s" in program)
