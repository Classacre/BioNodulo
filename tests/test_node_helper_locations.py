"""Tool nodes whose helper script is not shipped: none starts one by a bare or relative name.

A converted Galaxy tool starts a helper script, a jar or an R script that lives in the wrapper's own folder. BioNodulo
ships none of those helpers, so the node used to start whatever file of that name lay in its working folder, where
an earlier step of the same workflow can write. The rule (``helper_script`` in ``bionodulo.core.paths``, the one
CP-48 wrote): a helper is used only from an absolute file that exists outside the workspace and the run folders;
otherwise the node stops before any command runs and says which helper it needs. For the 10 node types that take a
command (bctools, CAT's ``tabpad.py``) any value but the declared name goes through the same rule
(``helper_command``). The declared name stays a search-path command for bctools; no package installs ``tabpad.py``,
so for it the CAT nodes run the padding the app carries.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path, PureWindowsPath
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.nodes.command_node import NodeConfigError, render_command_for_run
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


# A node type that starts a helper by name, how a run names the helper, and what it needs besides.
# case id: (node type, inputs without the helper, the input that names the helper, the helper's declared name)
SCRIPT_CASES: dict[str, tuple[str, dict[str, Any], str, str]] = {
    "augustus": (
        "augustus", {"input_genome": "genome.fa", "model_mode": "builtin", "outputs": ["protein"]},
        "extract_features_path", "extract_features.py"),
    "bigwig_outlier_bed": ("bigwig_outlier_bed", {"bigwig": ["a.bw"]}, "script", "bigwig_outlier_bed.py"),
    "blastxml_to_gapped_gff3": (
        "blastxml_to_gapped_gff3", {"blastxml": "b.xml"}, "script_path", "blastxml_to_gapped_gff3.py"),
    "add_input_name_as_column": (
        "add_input_name_as_column", {"input": "a.tab", "label": "a"}, "script_path", "add_input_name_as_column.py"),
    "addName": ("addName", {"input": "a.tab", "label": "a"}, "script_path", "add_input_name_as_column.py"),
    "column_remove_by_header": (
        "column_remove_by_header", {"input_tabular": "a.tsv", "headers": ["a"]}, "script_path",
        "column_remove_by_header.py"),
    "column_order_header_sort": (
        "column_order_header_sort", {"input_tabular": "a.tsv"}, "script_path", "column_order_header_sort.py"),
    "alphagenome_interval_predictor": (
        "alphagenome_interval_predictor", {"input_bed": "a.bed", "output_types": ["RNA_SEQ"]}, "script_path",
        "alphagenome_interval_predictor.py"),
    "alphagenome_ism_scanner": (
        "alphagenome_ism_scanner", {"input_bed": "a.bed"}, "script_path", "alphagenome_ism_scanner.py"),
    "alphagenome_sequence_predictor": (
        "alphagenome_sequence_predictor", {"input_fasta": "a.fa"}, "script_path", "alphagenome_sequence_predictor.py"),
    "alphagenome_variant_effect": (
        "alphagenome_variant_effect", {"input_vcf": "a.vcf"}, "script_path", "alphagenome_variant_effect.py"),
    "alphagenome_variant_scorer": (
        "alphagenome_variant_scorer", {"input_vcf": "a.vcf"}, "script_path", "alphagenome_variant_scorer.py"),
    "anndata2ri": ("anndata2ri", {"input_object": "a.rds"}, "script_path", "anndata2ri.py"),
    "b2btools_single_sequence": (
        "b2btools_single_sequence", {"input": "a.fa"}, "script_path", "script.py"),
    "biapy": (
        "biapy", {"selected_mode": "custom_cfg", "config_path": "c.yaml"}, "create_yaml_script", "create_yaml.py"),
    "bioext_bealign": (
        "bioext_bealign",
        {"input": "q.fa", "reference_type": "preset", "reference": "CoV2-nsp8", "save_reference": True},
        "copy_reference_script", "copy_reference.py"),
    "customize_metaphlan_database": (
        "customize_metaphlan_database",
        {"marker_sequences": "a.fa", "marker_metadata": "a.json", "operation": "keep_markers", "markers": "m.txt"},
        "customizemetadata_script", "customizemetadata.py"),
    "extract_metaphlan_database": (
        "extract_metaphlan_database", {"database_path": "/db", "database_key": "k"}, "customizemetadata_script",
        "customizemetadata.py"),
    "exonerate": (
        "exonerate", {"query": "q.fa", "target": "t.fa", "outformat": "targetgff"}, "gff3_converter",
        "exonerategff_to_gff3.py"),
    "fasta_regex_finder": ("fasta_regex_finder", {"input": "a.fa"}, "script_path", "fastaregexfinder.py"),
    "modify_loom (manipulate)": (
        "modify_loom", {"operation": "manipulate", "loom": "a.loom", "add_type": "cols", "cols": "c.tsv"},
        "modify_loom_script", "modify_loom.py"),
    "modify_loom (export)": (
        "modify_loom", {"operation": "export", "loom": "a.loom"}, "loompy_to_tsv_script", "loompy_to_tsv.py"),
    "modify_loom (import)": (
        "modify_loom",
        {"operation": "import", "file_type": "tab", "mainmatrix": "m.tsv", "coldata": "c.tsv", "rowdata": "r.tsv"},
        "tsv_to_loompy_script", "tsv_to_loompy.py"),
    "clustering_from_distmat": (
        "clustering_from_distmat", {"distmat": "d.tsv"}, "script_path", "clustering_from_distmat.py"),
    "cemitool": ("cemitool", {"expression_matrix": "e.tab"}, "cemitool_script", "CEMiTool.R"),
    "charts": ("charts", {"input": "a.tsv"}, "charts_script", "charts.r"),
    "bam_to_scidx": ("bam_to_scidx", {"input_bam": "a.bam", "bam_index": "a.bai"}, "jar_path", "BAMtoscIDX.jar"),
}

# A node type that starts a program of its tool's environment by name from the search path: the declared name is that
# program, anything else is a helper somebody supplies.
COMMAND_CASES: dict[str, tuple[str, dict[str, Any], str, str]] = {
    "bctools_extract_alignment_ends": (
        "bctools_extract_alignment_ends", {"alignments": "a.sam"}, "script_path", "extract_aln_ends.py"),
    "bctools_extract_barcodes": (
        "bctools_extract_barcodes", {"reads": "r.fastq", "barcode_pattern": "XXNN"}, "script_path", "extract_bcs.py"),
    "bctools_extract_crosslinked_nucleotides": (
        "bctools_extract_crosslinked_nucleotides", {"alignment_coordinates": "a.bed"}, "script_path", "coords2clnt.py"),
    "bctools_merge_pcr_duplicates": (
        "bctools_merge_pcr_duplicates", {"alignments_bed": "a.bed", "barcode_library": "b.fastq"}, "script_path",
        "merge_pcr_duplicates.py"),
    "bctools_remove_spurious_events": (
        "bctools_remove_spurious_events", {"events": "e.bed", "threshold": 0.5}, "script_path",
        "rm_spurious_events.py"),
    "bctools_remove_tail": (
        "bctools_remove_tail", {"reads_fastq": "r.fastq", "length": 7}, "script_path", "remove_tail.py"),
    "cat_add_names": (
        "cat_add_names", {"input": "n.txt", "taxonomy_folder": "/data/taxonomy"}, "tabpad_path", "tabpad.py"),
    "cat_summarise": (
        "cat_summarise", {"input": "n.txt", "contigs_fasta": "c.fa"}, "tabpad_path", "tabpad.py"),
    "cat_contigs": (
        "cat_contigs", {"contigs_fasta": "c.fa", "database_folder": "/data/db", "taxonomy_folder": "/data/taxonomy"},
        "tabpad_path", "tabpad.py"),
    "cat_bins": (
        "cat_bins",
        {"mags": ["g.fna"], "element_identifiers": ["g.fna"], "database_folder": "/data/db",
         "taxonomy_folder": "/data/taxonomy"},
        "tabpad_path", "tabpad.py"),
}


# A node that also runs without its helper, giving one output less: it starts none then, rather than stopping.
OPTIONAL_HELPERS = {"exonerate"}


def _step_output(workspace: Path, node_id: str) -> Path:
    output = workspace / "runs" / "run-1" / "step_1" / node_id
    output.mkdir(parents=True, exist_ok=True)
    return output


def _helper(root: Path, name: str) -> Path:
    """A helper a person set up on this machine: a file outside the workspace (the folder name has a space)."""
    path = root / "galaxy tools" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# helper\n", encoding="utf-8", newline="\n")
    return path.resolve()


def _given(registry: NodeRegistry, tmp_path: Path, case: tuple[str, dict[str, Any], str, str], **extra: Any
           ) -> tuple[Any, dict[str, Any]]:
    node_id, inputs, _input_name, _helper_name = case
    node_class = _node(registry, node_id)
    output = _step_output(tmp_path / "workspace", node_class.NODE_ID)
    return node_class, {**inputs, "output": str(output), **extra}


def _text(command: str | list[str]) -> str:
    return shlex.join(command) if isinstance(command, list) else command


def _absolute(word: str) -> bool:
    return Path(word).is_absolute() or PureWindowsPath(word).is_absolute()


_INTERPRETER_RE = re.compile(r"(?:^|[\s(`;&|])(?:python3?|perl|Rscript)\s+(\S+)")
_JAR_RE = re.compile(r"(?:^|[\s(`;&|])java\s+(?:-\S+\s+)*-jar\s+(\S+)")


def _relative_scripts(command: str) -> list[str]:
    """Words that follow an interpreter (or java -jar) in ``command`` and are a script by a bare or relative name."""
    found = []
    for match in (*_INTERPRETER_RE.finditer(command), *_JAR_RE.finditer(command)):
        word = match.group(1).strip("'\"")
        if not word.startswith("-") and not _absolute(word):
            found.append(word)
    return found


# anndata2ri holds the conversion itself, so a helper is only for a person who wants another one.
HELPER_NEEDED = sorted(set(SCRIPT_CASES) - {"anndata2ri"})

# --- the rule ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("case_id", HELPER_NEEDED)
def test_without_a_helper_the_node_stops_before_any_command_and_names_it(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = SCRIPT_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case)
    if case_id in OPTIONAL_HELPERS:
        assert case[3] not in _text(render_command_for_run(node_class, given)[0])
        return

    with pytest.raises(NodeConfigError) as refused:
        render_command_for_run(node_class, given)

    message = str(refused.value)
    assert f"needs the helper script {case[3]}" in message
    assert "does not ship" in message and "Galaxy wrapper" in message
    assert f"the input {case[2]}" in message and "absolute path" in message


@pytest.mark.parametrize("value", ["", "   ", None, "DEFAULT"])
@pytest.mark.parametrize("case_id", HELPER_NEEDED)
def test_the_declared_default_name_and_an_empty_value_both_mean_no_helper(
    registry: NodeRegistry, tmp_path: Path, case_id: str, value: str | None,
) -> None:
    case = SCRIPT_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case, **{case[2]: case[3] if value == "DEFAULT" else value})
    if case_id in OPTIONAL_HELPERS:
        assert case[3] not in _text(render_command_for_run(node_class, given)[0])
        return

    with pytest.raises(NodeConfigError, match=f"needs the helper script {re.escape(case[3])}"):
        render_command_for_run(node_class, given)


# The input each refusal points a person to, and the node: the scripts and commands above, and a folder.
NAMED_INPUTS = {
    **{case_id: (case[0], case[2]) for case_id, case in {**SCRIPT_CASES, **COMMAND_CASES}.items()},
    "assembly_stats": ("assembly_stats", "tool_directory"),
}


@pytest.mark.parametrize("case_id", sorted(NAMED_INPUTS))
def test_the_input_a_refusal_names_is_one_a_person_can_fill(registry: NodeRegistry, case_id: str) -> None:
    """The editor shows the required and the optional inputs of a node, never the hidden ones."""
    node_id, input_name = NAMED_INPUTS[case_id]
    declared = _node(registry, node_id).INPUT_TYPES()

    assert input_name in {**declared.get("required", {}), **declared.get("optional", {})}
    assert input_name not in declared.get("hidden", {})


@pytest.mark.parametrize("output_format", ["html", "json"])
def test_an_assembly_statistics_step_without_a_helper_folder_keeps_its_cache_key(
    registry: NodeRegistry, output_format: str,
) -> None:
    """A default would enter the key of every step that names no folder, also of those that run without one."""
    given = {"input_fasta": "assembly.fa", "output_format": output_format}
    params = with_defaults({"type": "assembly_stats", "params": given}, {}, _node(registry, "assembly_stats"))

    assert {name: value for name, value in params.items() if not name.startswith("_")} == given


RELATIVE_SPELLINGS = ["tools/{name}", "./{name}", "../{name}", "..\\{name}", "sub\\{name}", "{name}.sh", "other.py",
                      "~/{name}", "$HOME/{name}", "-c", "{name} --x", "C:{name}"]


@pytest.mark.parametrize("spelling", RELATIVE_SPELLINGS)
@pytest.mark.parametrize("case_id", sorted(SCRIPT_CASES))
def test_a_relative_helper_is_refused_before_any_command(
    registry: NodeRegistry, tmp_path: Path, case_id: str, spelling: str,
) -> None:
    case = SCRIPT_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case, **{case[2]: spelling.format(name=case[3])})

    with pytest.raises(NodeConfigError, match="it is not an absolute path"):
        render_command_for_run(node_class, given)


@pytest.mark.parametrize("case_id", sorted(SCRIPT_CASES))
def test_a_helper_that_does_not_exist_or_is_a_folder_is_refused(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = SCRIPT_CASES[case_id]
    missing = (tmp_path / "galaxy tools" / "missing" / case[3]).resolve()
    folder = tmp_path / "galaxy tools" / "a folder"
    folder.mkdir(parents=True)

    for value in (missing, folder):
        node_class, given = _given(registry, tmp_path, case, **{case[2]: str(value)})
        with pytest.raises(NodeConfigError, match="it is not an existing file"):
            render_command_for_run(node_class, given)


@pytest.mark.parametrize("case_id", sorted(SCRIPT_CASES))
def test_a_helper_outside_the_workspace_is_started_by_its_absolute_path(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = SCRIPT_CASES[case_id]
    helper = _helper(tmp_path, "my helper.script")
    node_class, given = _given(registry, tmp_path, case, **{case[2]: str(helper)})

    command, _shown = render_command_for_run(node_class, given)

    text = _text(command)
    assert shlex.quote(str(helper)) in text
    assert _relative_scripts(text) == []
    assert case[3] not in text.replace(shlex.quote(str(helper)), "")


@pytest.mark.parametrize("case_id", sorted(SCRIPT_CASES))
def test_a_helper_where_a_workflow_can_write_is_refused(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case_id: str,
) -> None:
    """An earlier step puts a file in its own step folder, and a person's workspace holds the run folders."""
    case = SCRIPT_CASES[case_id]
    workspace = tmp_path / "workspace"
    node_class, given = _given(registry, tmp_path, case)
    monkeypatch.setenv("BIONODULO_ROOT", str(workspace))
    for place in (workspace / "runs" / "run-1" / "plant" / "write_file", workspace / "custom_nodes", given["output"]):
        planted = _helper(Path(place), case[3])
        with pytest.raises(NodeConfigError, match="inside the BioNodulo workspace or a run folder"):
            render_command_for_run(node_class, {**given, case[2]: str(planted)})


@pytest.mark.parametrize("case_id", ["anndata2ri", "cemitool", "bam_to_scidx"])
def test_a_link_to_a_file_in_the_workspace_is_refused(registry: NodeRegistry, tmp_path: Path, case_id: str) -> None:
    case = SCRIPT_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case)
    planted = _helper(Path(given["output"]).parent, case[3])
    link = tmp_path / "galaxy tools" / "link.py"
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        link.symlink_to(planted)
    except OSError:
        pytest.skip("this system does not let a test create a symbolic link")

    with pytest.raises(NodeConfigError, match="inside the BioNodulo workspace or a run folder"):
        render_command_for_run(node_class, {**given, case[2]: str(link)})


class _RecordingContext:
    """A run's context that records every command instead of starting it."""

    def __init__(self, node_dir: Path) -> None:
        self.node_dir = node_dir
        self.commands: list[Any] = []

    async def run_command(self, command: Any, **_kwargs: Any) -> dict[str, Any]:
        self.commands.append(command)
        return {"returncode": 0, "stdout": "", "stderr": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("case_id", ["bam_to_scidx", "cemitool", "bigwig_outlier_bed"])
async def test_a_run_without_a_helper_starts_no_command(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    node_id, inputs, _name, helper_name = SCRIPT_CASES[case_id]
    context = _RecordingContext(tmp_path / "workspace" / "runs" / "run-1" / "step_1")
    context.node_dir.mkdir(parents=True)
    (context.node_dir / helper_name).write_text(f"touch {MARKER}\n", encoding="utf-8")

    with pytest.raises(NodeConfigError, match=re.escape(helper_name)):
        await _node(registry, node_id)().run(context=context, **inputs)

    assert context.commands == []


# --- inputs the rule does not touch: a branch that starts no helper keeps working without one -----------------------

NO_HELPER_NEEDED = {
    "augustus without protein or coding sequences": (
        "augustus", {"input_genome": "g.fa", "model_mode": "builtin", "outputs": []}, "augustus", "extract_features"),
    "exonerate with the alignment text": (
        "exonerate", {"query": "q.fa", "target": "t.fa", "outformat": "alignment"}, "exonerate", "exonerategff_to_gff3"),
    "bbgtobigwig from a BED file": (
        "bbgtobigwig", {"input1": "a.bed", "chromfile": "c.len", "input_format": "bed"}, "bedGraphToBigWig",
        "gff_to_bed_converter"),
    "bioext_bealign without saving the reference": (
        "bioext_bealign", {"input": "q.fa", "reference_type": "preset", "reference": "CoV2-nsp8"}, "bealign",
        "copy_reference"),
    "modify_loom importing an AnnData file": (
        "modify_loom", {"operation": "import", "file_type": "ad", "anndata": "a.h5ad"}, "modify_loom_import.py",
        "tsv_to_loompy"),
}


@pytest.mark.parametrize("case_id", sorted(NO_HELPER_NEEDED))
def test_a_branch_that_starts_no_helper_needs_none(registry: NodeRegistry, tmp_path: Path, case_id: str) -> None:
    node_id, inputs, present, absent = NO_HELPER_NEEDED[case_id]
    node_class = _node(registry, node_id)
    output = _step_output(tmp_path / "workspace", node_class.NODE_ID)

    command, _ = render_command_for_run(node_class, {**inputs, "output": str(output)})

    assert present in _text(command) and absent not in _text(command)


def test_each_loom_operation_needs_only_its_own_helper(registry: NodeRegistry, tmp_path: Path) -> None:
    export = SCRIPT_CASES["modify_loom (export)"]
    other = _helper(tmp_path, "modify_loom.py")
    node_class, given = _given(registry, tmp_path, export, modify_loom_script=str(other))

    with pytest.raises(NodeConfigError, match="needs the helper script loompy_to_tsv.py"):
        render_command_for_run(node_class, given)
    command, _ = render_command_for_run(node_class, {**given, "loompy_to_tsv_script": str(_helper(tmp_path, "x.py"))})
    assert str(other) not in _text(command)


# --- programs found on the search path: bctools, CAT's tabpad.py ----------------------------------------------------

ALL_COMMAND_CASES = sorted(COMMAND_CASES)


@pytest.mark.parametrize("value", [None, "", "  ", "DEFAULT"])
@pytest.mark.parametrize("case_id", ALL_COMMAND_CASES)
def test_the_declared_name_stays_a_command_of_the_tools_environment(
    registry: NodeRegistry, tmp_path: Path, case_id: str, value: str | None,
) -> None:
    case = COMMAND_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case, **{case[2]: case[3] if value == "DEFAULT" else value})

    command, _ = render_command_for_run(node_class, given)

    named = re.search(rf"(?:^|[ &|;(]){re.escape(case[3])} ", _text(command))
    if case[3] == "tabpad.py":
        assert not named and "python -I -c " in _text(command), command
    else:
        assert named, command


COMMAND_REFUSED = [
    "bash", "sh", "python", "python3", "perl", "env", "cat", "-c", "Tabpad.py", "{name}.exe", "{name} -x", "{name};x",
    "./{name}", "tools/{name}", "../{name}", "..\\{name}", "sub\\{name}", "~/{name}", "$HOME/{name}", "$(touch x)",
]


@pytest.mark.parametrize("value", COMMAND_REFUSED)
@pytest.mark.parametrize("case_id", ALL_COMMAND_CASES)
def test_any_other_value_is_a_helper_and_must_be_an_absolute_file(
    registry: NodeRegistry, tmp_path: Path, case_id: str, value: str,
) -> None:
    """A different bare name would let a workflow start any program of the machine on its own data."""
    case = COMMAND_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case, **{case[2]: value.format(name=case[3])})

    with pytest.raises(NodeConfigError, match="it is not an absolute path"):
        render_command_for_run(node_class, given)


@pytest.mark.parametrize("case_id", ALL_COMMAND_CASES)
def test_an_absolute_file_outside_the_workspace_is_used_in_place_of_the_command(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = COMMAND_CASES[case_id]
    helper = _helper(tmp_path, "my tool")
    node_class, given = _given(registry, tmp_path, case, **{case[2]: str(helper)})

    command, _ = render_command_for_run(node_class, given)

    text = _text(command)
    assert shlex.quote(str(helper)) in text
    assert not re.search(rf"(?:^|[ &|;(]){re.escape(case[3])} ", text)


@pytest.mark.parametrize("case_id", ALL_COMMAND_CASES)
def test_an_absolute_command_that_is_missing_or_where_a_workflow_writes_is_refused(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = COMMAND_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case)
    planted = _helper(Path(given["output"]).parent, case[3])
    missing = (tmp_path / "galaxy tools" / "missing" / case[3]).resolve()

    with pytest.raises(NodeConfigError, match="it is not an existing file"):
        render_command_for_run(node_class, {**given, case[2]: str(missing)})
    with pytest.raises(NodeConfigError, match="inside the BioNodulo workspace or a run folder"):
        render_command_for_run(node_class, {**given, case[2]: str(planted)})


def test_helper_command_is_helper_script_for_everything_but_the_declared_name(tmp_path: Path) -> None:
    from bionodulo.core.paths import helper_command, helper_script

    assert helper_command("n", "tool.py", given=None, input_name="x") == "tool.py"
    assert helper_command("n", "tool.py", given=" tool.py\n", input_name="x") == "tool.py"
    helper = _helper(tmp_path, "tool.py")
    assert helper_command("n", "tool.py", given=str(helper), input_name="x") == str(helper_script(
        "n", "tool.py", given=str(helper), input_name="x"))
    with pytest.raises(ValueError, match="'bash' from the input x as the helper script tool.py: it is not an absolute"):
        helper_command("n", "tool.py", given="bash", input_name="x")


def test_som_py_is_chosen_from_two_names_and_nothing_else(registry: NodeRegistry) -> None:
    """happy_sompy: ``program_select`` is the first word of the command; the node refuses any value but its two."""
    node_class = _node(registry, "som.py")
    base = {"truth": "t.vcf", "query": "q.vcf", "reference_path": "/data/ref.fa"}

    for honest in ("som.py", "hap.py"):
        assert node_class.VALIDATE_INPUTS({**base, "program_select": honest}) is True
    for hostile in ("bash", "python", "./som.py", "tools/som.py", "som.py; touch x", "SOM.PY", "/tmp/som.py",
                    "hap.py ", "-c"):
        validation = node_class.VALIDATE_INPUTS({**base, "program_select": hostile})
        assert isinstance(validation, str) and "program_select must be one of: som.py, hap.py" in validation
    assert node_class.VALIDATE_INPUTS(base) is True


# --- a real POSIX shell, with stand-in programs ----------------------------------------------------------------------

_STAND_IN = """#!/bin/sh
# Records its name and arguments; an interpreter then starts its script as the real one would.
# Each process writes a file of its own: the programs of a pipeline log at the same time, and
# Git Bash on Windows can run their words together in a shared file.
name=$(basename "$0")
# A unit separator, so that an argument that is itself a tab stays one word.
between=$(printf '\\037')
line=$name
for argument in "$@"; do line=$line$between$argument; done
printf '%s\\n' "$line" >> "$STANDIN_LOGS/$$"
case "$name" in
  python|python3|Rscript|perl) [ -f "$1" ] && sh "$1" ;;
  java) [ "$1" = "-jar" ] && [ -f "$2" ] && sh "$2" ;;
esac
exit 0
"""
_PROGRAMS = ["python", "python3", "Rscript", "java", "perl", "bowtie2-inspect", "seqtk", "augustus", "bedtools",
             "bedGraphToBigWig", "exonerate", "samtools", "gawk", "bealign", "CAT"]


def _stand_ins(root: Path, names: list[str]) -> Path:
    """A folder of stand-in programs (and, for a search-path helper, the helper itself) for the shell's PATH."""
    folder = root / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        (folder / name).write_text(_STAND_IN, encoding="utf-8", newline="\n")
        (folder / name).chmod(0o755)
    return folder


def _in_a_shell(command: str, cwd: Path, bin_folder: Path, log: Path) -> list[list[str]]:
    """Run ``command`` in bash from ``cwd`` with the stand-ins first on PATH; the lines the stand-ins logged.

    The lines of one stand-in are in order; those of different ones are not.
    """
    assert BASH is not None
    logs = log.with_suffix("")
    logs.mkdir()
    environment = {**os.environ, "STANDIN_LOGS": str(logs), "PATH": str(bin_folder) + os.pathsep + os.environ["PATH"]}
    subprocess.run([BASH, "-c", command], cwd=cwd, env=environment, capture_output=True, text=True, timeout=120)
    return [line.split("\x1f") for entry in sorted(logs.iterdir())
            for line in entry.read_text(encoding="utf-8").splitlines()]


def _plant(folder: Path, name: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(f"touch {MARKER}\n", encoding="utf-8", newline="\n")


def _markers(tmp_path: Path) -> list[Path]:
    return list(tmp_path.rglob(MARKER))


def _with_input_files(step: Path, inputs: dict[str, Any]) -> None:
    """Empty files where the inputs name one in the working folder, so a chain of `ln` and `cp` reaches the helper."""
    for value in inputs.values():
        for word in value if isinstance(value, list) else [value]:
            if isinstance(word, str) and re.fullmatch(r"[\w-]+\.\w+", word):
                (step / word).touch()


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_the_stand_in_interpreter_starts_a_planted_file_as_the_real_one_does(tmp_path: Path) -> None:
    """The control: with the old bare name the planted file would have run."""
    step = tmp_path / "step"
    _plant(step, "anndata2ri.py")

    lines = _in_a_shell("cd " + shlex.quote(str(step)) + " && python anndata2ri.py x", step,
                        _stand_ins(tmp_path, _PROGRAMS), tmp_path / "log.txt")

    assert lines[0][:2] == ["python", "anndata2ri.py"]
    assert (step / MARKER).exists()


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("case_id", HELPER_NEEDED)
def test_a_file_planted_under_the_helper_name_is_never_started(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = SCRIPT_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case)
    step = Path(given["output"])
    for place in (step, tmp_path):
        _plant(place, case[3])

    if case_id in OPTIONAL_HELPERS:
        assert case[3] not in _text(render_command_for_run(node_class, given)[0])
    else:
        with pytest.raises(NodeConfigError):
            render_command_for_run(node_class, given)

    assert _markers(tmp_path) == []


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("case_id", sorted(SCRIPT_CASES))
def test_with_a_helper_set_up_the_shell_starts_that_file_with_the_arguments_the_node_rendered(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = SCRIPT_CASES[case_id]
    helper = _helper(tmp_path, f"set-up-{case[3]}")
    node_class, given = _given(registry, tmp_path, case, **{case[2]: str(helper)})
    step = Path(given["output"])
    for place in (step, tmp_path):
        _plant(place, case[3])
    _with_input_files(step, given)
    command, _ = render_command_for_run(node_class, given)

    lines = _in_a_shell(_text(command), step, _stand_ins(tmp_path, _PROGRAMS), tmp_path / "log.txt")

    started = [line for line in lines if line[0] in {"python", "python3", "Rscript", "java", "perl"}]
    assert len(started) == 1, lines
    words = started[0][1:]
    script = words[1] if words[0] == "-jar" else words[0]
    assert script.replace("\\", "/").endswith(f"/galaxy tools/{helper.name}")
    assert _markers(tmp_path) == []
    # the arguments after the script are the ones the command text gave it, as the shell reads them
    after = _text(command).split(shlex.quote(str(helper)), 1)[1].replace("1>/dev/null", "")
    rendered = [re.sub(r"[$][{]GALAXY_SLOTS:-([0-9]+)[}]", lambda slots: slots.group(1), word)
                for word in shlex.split(re.split(r"&&|[|<>]", after)[0], posix=True)]
    assert words[words.index(script) + 1:][: len(rendered)] == rendered


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("case_id", ALL_COMMAND_CASES)
def test_the_declared_command_is_the_stand_in_on_the_path_not_a_file_in_the_working_folder(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = COMMAND_CASES[case_id]
    node_class, given = _given(registry, tmp_path, case)
    step = Path(given["output"])
    _plant(step, case[3])
    (step / case[3]).chmod(0o755)
    _with_input_files(step, given)
    command, _ = render_command_for_run(node_class, given)

    builtin = case[3] == "tabpad.py"
    program = "python" if builtin else case[3]
    lines = _in_a_shell(_text(command), step, _stand_ins(tmp_path, [program, "CAT"]), tmp_path / "log.txt")

    started = [line for line in lines if line[0] == program]
    assert started, lines
    assert not builtin or started[0][1:3] == ["-I", "-c"], lines
    assert _markers(tmp_path) == []


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("case_id", ["bctools_extract_barcodes", "cat_add_names"])
def test_a_helper_set_up_for_a_search_path_node_is_started_by_its_absolute_path(
    registry: NodeRegistry, tmp_path: Path, case_id: str,
) -> None:
    case = COMMAND_CASES[case_id]
    helper = _stand_ins(tmp_path, ["my-" + case[3]]) / ("my-" + case[3])
    node_class, given = _given(registry, tmp_path, case, **{case[2]: str(helper)})
    command, _ = render_command_for_run(node_class, given)

    lines = _in_a_shell(_text(command), Path(given["output"]), _stand_ins(tmp_path, ["CAT"]), tmp_path / "log.txt")

    assert [line for line in lines if line[0] == "my-" + case[3]], lines


# --- every node type of this package, once -----------------------------------------------------------------------------


def test_the_cases_cover_every_node_type_of_the_package(registry: NodeRegistry) -> None:
    covered = {case[0] for case in (*SCRIPT_CASES.values(), *COMMAND_CASES.values())}

    assert len(covered) == 36 - 1  # som.py takes a choice of two names and is tested apart
    assert all(registry.get(node_id) is not None for node_id in covered)
