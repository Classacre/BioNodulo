"""Every file of a tool node comes out at the output it belongs to.

The run, the dry run and Validate name the files of a step by one rule
(bionodulo/nodes/planned_outputs.py). A node that writes only the files a
person chose used to hand them on by position, so a file arrived at the output
of one that was left out. An output that is not made is absent, the step's log
says so, and Validate warns about a link from it. The last tests run the
commands of nodes whose tool wants to make its folder itself, and every mode of
the nodes whose program writes other files in each.
"""

from __future__ import annotations

import builtins
import json
import os
import shlex
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.node_runner import normalize_result
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.posix_shell import PosixShellUnavailableError, posix_shell_program
from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.planned_outputs import (
    outputs_by_name,
    outputs_made_with,
    outputs_not_made,
    plan_names_all_outputs,
    planned_output_paths,
)
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.made_up_inputs import (
    WritesWhatIsPlanned,
    as_the_engine_gives_them,
    declared_inputs,
    made_up_file,
    made_up_inputs,
)

TEMPLATES = sorted((Path(__file__).parents[1] / "templates").glob("*.json"))
KNOWN = json.loads((Path(__file__).parent / "fixtures" / "node_library_rules.json").read_text(encoding="utf-8"))


@pytest.fixture
def helpers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The helper scripts a person brings along, so that a node that needs one makes its command."""
    for variable, names in KNOWN["helper_folders"].items():
        for name in names:
            made_up_file(tmp_path / variable, name)
        monkeypatch.setenv(variable, str(tmp_path / variable))


# --- One rule for the names ------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.usefixtures("helpers")
@pytest.mark.parametrize(
    ("node_id", "settings", "expected"),
    [
        ("cemitool", {}, {"output_html": "report.html"}),
        (
            "cemitool",
            {"outputs": ["tables"]},
            {
                "module": "module.tsv", "modules_genes": "modules_genes.gmt", "parameters": "parameters.tsv",
                "selected_genes": "selected_genes.txt", "summary_eigengene": "summary_eigengene.tsv",
                "summary_mean": "summary_mean.tsv", "summary_median": "summary_median.tsv",
            },
        ),
        (
            "eastr",
            {"input_select": "gtf", "optional_outputs": ["kept"]},
            {"removed_junctions": "removed_junctions.bed", "kept_junctions": "kept_junctions.bed"},
        ),
        ("vsearch_search", {"outputs": ["matched"]}, {"matched": "matched.fasta"}),
        (
            "plasmidfinder",
            {},
            {
                "hit_file": "Hit_in_genome_seq.fsa", "plasmid_file": "Plasmid_seqs.fsa",
                "result_file": "results_tab.tsv", "raw_file": "results.txt",
            },
        ),
        ("anndata2ri", {"direction": "anndata2sce"}, {"output_sce": "outfile.rds"}),
        ("chewbbaca_createschema", {"show_cds_coord": True}, {"schema": "schema_seed.zip", "tsv_file": "cds_coordinates.tsv"}),
        (
            "chewbbaca_allelecall",
            {"output_selector": ["output_novel"]},
            {
                "allelecall_results": ["results_alleles.tsv"], "allelecall_log": ["logging_info.txt"],
                "novel_fasta": "novel_alleles.fasta", "allelic_profiles": "results_alleles.tsv",
            },
        ),
        (
            "chewbbaca_allelecallevaluator",
            {"output_selector": ["presence_absence.tsv"]},
            {"html_file": "output.html", "presence_absence": "presence_absence.tsv"},
        ),
        (
            "prinseq",
            {"input_mode": "paired", "input_mate1": "@", "input_mate2": "@"},
            {
                "good_sequences_1": "good_sequences_1.fastq.gz", "good_sequences_1_singletons": "good_sequences_1_singletons.fastq.gz",
                "rejected_sequences_1": "rejected_sequences_1.fastq.gz", "good_sequences_2": "good_sequences_2.fastq.gz",
                "good_sequences_2_singletons": "good_sequences_2_singletons.fastq.gz",
                "rejected_sequences_2": "rejected_sequences_2.fastq.gz",
            },
        ),
        (
            "art_solid",
            {"generate_choice": "paired_end", "sam": True},
            {"output_fq1_paired": "output_F3.fq", "output_fq2_paired": "output_F5.fq", "output_sam": "output.sam"},
        ),
        (
            "art_solid",
            {"generate_choice": "mate_pair"},
            {"output_fq1_mate": "output_F3.fq", "output_fq2_mate": "output_R3.fq"},
        ),
        (
            "bmtagger",
            {"sequence_type": "paired", "reads_reverse": "@"},
            {"out_pair": ["forward.fastq.gz", "reverse.fastq.gz"]},
        ),
        ("bmtagger", {"reads_ext": "fasta"}, {"out_single": "out_single.fasta"}),
        (
            "bmtagger",
            {"sequence_type": "paired", "reads_reverse": "@", "reads_ext": "fasta.gz"},
            {"out_pair": ["forward.fasta.gz", "reverse.fasta.gz"]},
        ),
        ("eukrep", {"seq_names": True, "prokarya": True}, {"eukaryote_names": "eukaryote_names.txt", "prokaryote_names": "prokaryote_names.txt"}),
        ("eukrep", {"prokarya": True}, {"eukaryote_sequences": "output.fa", "prokaryote_sequences": "output_prokarya.fa"}),
        # breseq writes its HTML report as report/index.html, so the table is keyed by that basename.
        ("breseq", {"formats": ["html"]}, {"report": "index.html"}),
        (
            "breseq",
            {"formats": ["html", "gd", "zip", "log"]},
            {"report": "index.html", "output": "output.gd", "zip_output": "results.tar.gz", "log": "log.txt"},
        ),
        # MMseqs2 easy-taxonomy writes its report files without an extension.
        ("mmseqs2_easy_taxonomy", {}, {"lca_results": "result_lca.tsv", "kraken_report": "result_report"}),
        (
            "mmseqs2_easy_taxonomy",
            {"output_selection": ["report", "tophit_aln", "tophit_report"]},
            {
                "lca_results": "result_lca.tsv", "kraken_report": "result_report",
                "top_hit_alignments": "result_tophit_aln", "top_hit_report": "result_tophit_report",
            },
        ),
        (
            "celltypist",
            {"dotplot_generate": "yes", "dotplot_format": "pdf", "majority_voting": True},
            {"anndata_out": "anndata.h5ad", "out_pdf": "CellTypist_dotplot_.pdf"},
        ),
        (
            "checkm_taxonomy_wf",
            {"taxon": "Prokaryote", "extra_outputs": ["marker_file"]},
            {"results": "results.tsv", "marker_file": "Prokaryote.ms"},
        ),
        (
            "taxpasta",
            {"action": "merge", "output_format": "BIOM", "infile": ["@one.tsv", "@two.tsv"]},
            {"biom_output": "biom_output.biom"},
        ),
        ("bbtools_bbnorm", {"input_type": "single_end", "read1": "@"}, {"normalised_R1": "normalised_R1.fastq"}),
        (
            "bbtools_bbnorm",
            {"input_type": "PE_1file", "read1": "@", "save_kmer_hists": True},
            {
                "normalised_R1": "normalised_R1.fastq", "kmer_hist_input": "kmer_hist_input.tabular",
                "kmer_hist_output": "kmer_hist_output.tabular",
            },
        ),
        (
            "bbtools_bbnorm",
            {"save_discarded_reads": True},
            {
                "normalised_R1": "normalised_R1.fastq", "normalised_R2": "normalised_R2.fastq",
                "normalised_pair": ["normalised_R1.fastq", "normalised_R2.fastq"], "discarded_reads": "discarded.fastq",
            },
        ),
        (
            "bbtools_bbnorm",
            {"input_type": "paired", "reads_collection": "@"},
            {
                "normalised_R1": "normalised_R1.fastq", "normalised_R2": "normalised_R2.fastq",
                "normalised_pair": ["normalised_R1.fastq", "normalised_R2.fastq"],
            },
        ),
        ("bcftools_consensus", {"chain": True}, {"consensus_fasta": "consensus.fa", "chain": "consensus.chain"}),
    ],
)
async def test_the_run_and_the_dry_run_name_each_file_by_what_it_is(
    tmp_path: Path, node_id: str, settings: dict[str, Any], expected: dict[str, Any]
) -> None:
    node_class = builtin_node_class(node_id)
    inputs = _given(node_class, tmp_path, settings)
    step = tmp_path / "step"

    raw = await node_class().run(context=WritesWhatIsPlanned(node_class, inputs, step), **inputs)
    made = normalize_result(raw, node_class)["outputs"]

    assert {name: _file_names(value) for name, value in made.items()} == expected
    assert outputs_by_name(node_class, planned_output_paths(node_class, inputs, step)) == made


def _given(node_class: Any, tmp_path: Path, settings: dict[str, Any]) -> dict[str, Any]:
    """What the node gets with made-up files, the inputs it needs besides to start, and *settings*."""
    extra = {**KNOWN["extra_inputs"].get(node_class.NODE_ID, {}), **settings}
    return as_the_engine_gives_them(node_class, made_up_inputs(node_class, tmp_path / "data", extra))


def _file_names(value: Any) -> Any:
    return [Path(item).name for item in value] if isinstance(value, list) else Path(value).name


RNA_SEQUENCE = "GGGGAAAACCCC"
RNA_MFE = "((((....))))"
RNA_CENTROID = "((((.....)))"


class PrintsWhatTheToolPrints(WritesWhatIsPlanned):
    """As :class:`WritesWhatIsPlanned`, and the text the tool prints is what the tool really prints."""

    def __init__(self, node_class: Any, inputs: dict[str, Any], node_dir: Path, printed: str) -> None:
        super().__init__(node_class, inputs, node_dir)
        self.printed = printed

    async def run_command(self, cmd: Any, **kwargs: Any) -> dict[str, Any]:
        answer = await super().run_command(cmd, **kwargs)
        Path(kwargs["stdout_path"]).write_text(self.printed, encoding="utf-8")
        return answer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("node_id", "printed", "structure_lines"),
    [
        (
            "rnafold_mfe",
            f">query\n{RNA_SEQUENCE}\n{RNA_MFE} ( -3.10)\n",
            [">query", RNA_SEQUENCE, RNA_MFE],
        ),
        (
            "rnafold_partition",
            f">query\n{RNA_SEQUENCE}\n{RNA_MFE} (-3.10)\n{RNA_MFE} [-3.90]\n{RNA_CENTROID} {{-2.60 d=1.20}}\n"
            " frequency of mfe structure in ensemble 0.3245; ensemble diversity 5.42  \n",
            [">query", RNA_SEQUENCE, RNA_MFE, RNA_CENTROID],
        ),
    ],
)
async def test_rnafold_gives_the_structures_at_structure_and_its_printed_text_at_raw_output(
    tmp_path: Path, node_id: str, printed: str, structure_lines: list[str]
) -> None:
    """The dot-bracket file is the structure; what RNAfold printed is the raw output, not the other way round."""
    node_class = builtin_node_class(node_id)
    inputs = _given(node_class, tmp_path, {"sequence": RNA_SEQUENCE, "fasta": ""})
    step = tmp_path / "step"

    raw = await node_class().run(context=PrintsWhatTheToolPrints(node_class, inputs, step, printed), **inputs)
    made = normalize_result(raw, node_class)["outputs"]

    assert Path(made["structure"]).name == "structure.dbn"
    assert Path(made["structure"]).read_text(encoding="utf-8").splitlines() == structure_lines
    assert Path(made["raw_output"]).name == "fold_stdout.txt"
    assert Path(made["raw_output"]).read_text(encoding="utf-8") == printed


class Chooses(CommandNode):
    """Writes only the files that were chosen, and says which output each is."""

    NODE_ID = "chooses"
    RETURN_TYPES = ("TSV", "FASTQ", "TXT")
    RETURN_NAMES = ("table", "reads", "log")
    OUTPUT_NAME_BY_BASENAME = {"table.tsv": "table", "forward.fq": "reads", "reverse.fq": "reads", "run.log": "log"}
    CHOICES = ["table.tsv", "forward.fq", "reverse.fq", "run.log"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"sample": ("FILE", {})},
            "optional": {
                "files": ("STRING_LIST", {"default": ["run.log"], "options": cls.CHOICES, "multiple": True}),
                "extra": ("FILE", {"default": ""}),
                "names": ("STRING_LIST", {"default": []}),
            },
            "hidden": {},
        }

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        out = Path(output_dir) / cls.NODE_ID
        out.mkdir(parents=True, exist_ok=True)
        return [out / name for name in inputs["files"]] + ([out / "table.tsv"] if inputs.get("extra") else [])

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["write", *inputs["files"]]


class ByPosition(Chooses):
    NODE_ID = "by_position"
    OUTPUT_NAME_BY_BASENAME = {}


class WithAMapper(Chooses):
    NODE_ID = "with_a_mapper"

    @classmethod
    def MAP_PLANNED_OUTPUTS(cls, planned_paths: list[Path]) -> dict[str, Any]:
        return {"reads": planned_paths, "log": ()}


def test_the_table_names_a_file_and_makes_a_list_of_several() -> None:
    planned = [Path("a/reverse.fq"), Path("a/run.log"), Path("a/forward.fq")]
    assert outputs_by_name(Chooses, planned) == {
        "reads": [str(Path("a/reverse.fq")), str(Path("a/forward.fq"))], "log": str(Path("a/run.log")),
    }


def test_a_file_the_table_does_not_know_never_stands_under_another_name() -> None:
    planned = [Path("new.txt"), Path("table.tsv"), Path("other.txt")]
    assert outputs_by_name(Chooses, planned) == {"output_0": "new.txt", "table": "table.tsv", "output_2": "other.txt"}


def test_a_node_without_a_table_keeps_its_positions() -> None:
    planned = [Path("run.log"), Path("b"), Path("c"), Path("d")]
    assert outputs_by_name(ByPosition, planned) == {"table": "run.log", "reads": "b", "log": "c", "output_3": "d"}
    assert outputs_by_name(ByPosition, {"log": Path("run.log"), "count": 3}) == {"log": "run.log", "count": 3}


def test_a_mapper_goes_before_the_table() -> None:
    assert outputs_by_name(WithAMapper, [Path("table.tsv")]) == {"reads": ["table.tsv"], "log": ()}

    class Wrong(Chooses):
        MAP_PLANNED_OUTPUTS = staticmethod(lambda planned: planned)

    with pytest.raises(TypeError, match="'chooses' MAP_PLANNED_OUTPUTS must return a mapping"):
        outputs_by_name(Wrong, [Path("table.tsv")])


def test_only_files_of_a_node_with_a_rule_are_named_by_it() -> None:
    assert normalize_result(("x/run.log",), Chooses) == {"outputs": {"log": str(Path("x/run.log"))}}
    assert normalize_result((Path("x/run.log"),), Chooses) == {"outputs": {"log": str(Path("x/run.log"))}}
    assert normalize_result(("x/run.log",), ByPosition) == {"outputs": {"table": "x/run.log"}}
    assert normalize_result(("x/run.log", 3), Chooses) == {"outputs": {"table": "x/run.log", "reads": 3}}
    assert normalize_result((), WithAMapper) == {"outputs": {}}
    handed_on = {"outputs": {"table": "x/run.log"}}
    assert normalize_result(handed_on, Chooses) is handed_on


def test_an_output_without_a_file_counts_as_not_made() -> None:
    assert outputs_not_made(Chooses, {"table": "a", "reads": []}) == ["reads", "log"]
    assert outputs_not_made(Chooses, {"table": "a", "reads": ["b"], "log": "c"}) == []


# --- The engine ------------------------------------------------------------------------------------


class Registry:
    CLASSES: dict[str, type] = {"chooses": Chooses, "by_position": ByPosition}

    def get(self, node_type: str) -> type | None:
        return self.CLASSES.get(node_type) or shared_builtin_registry().get(node_type)


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path / "ws", cache_dir=tmp_path / "cache", registry=Registry())


def _link(source: str, output: str, target: str, input_name: str) -> dict[str, Any]:
    return {"from": {"node": source, "output": output}, "to": {"node": target, "input": input_name}}


@pytest.mark.asyncio
async def test_the_log_of_a_step_says_which_outputs_it_did_not_make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run_command(self: ExecutionContext, cmd: list[str], **_kwargs: Any) -> dict[str, Any]:
        for name in cmd[1:]:
            (self.node_dir / self.node_type / name).write_text("made up\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(ExecutionContext, "run_command", run_command)
    logged: list[tuple[str, str]] = []

    def emit(event: str, data: dict[str, Any]) -> None:
        if event == "log" and "Not made" in str(data.get("message")):
            logged.append((data["node_id"], data["message"]))

    sample = tmp_path / "sample.txt"
    sample.write_text("made up\n", encoding="utf-8")
    nodes = [
        {"id": "some", "type": "chooses", "params": {"sample": str(sample), "files": ["forward.fq"]}},
        {"id": "all", "type": "chooses", "params": {"sample": str(sample), "files": Chooses.CHOICES}},
        {"id": "position", "type": "by_position", "params": {"sample": str(sample), "files": ["run.log"]}},
        # Its link comes from an output that is not made, so it keeps the value it holds itself.
        {"id": "after", "type": "chooses", "params": {"sample": str(sample), "extra": "", "files": ["run.log"]}},
    ]
    result = await _executor(tmp_path).execute(
        "run",
        {"nodes": nodes, "edges": [_link("some", "table", "after", "extra")]},
        options={"embed_provenance": False},
        emit=emit,
    )

    assert result["status"] == "completed", result
    assert sorted(logged) == [
        ("after", "Not made with these settings: table, reads"),
        ("some", "Not made with these settings: table, log"),
    ]
    assert list(result["node_results"]["some"]["outputs"]) == ["reads"]


@pytest.mark.asyncio
async def test_a_workflow_with_cell_ranger_cooler_or_modkit_dmr_can_be_previewed(tmp_path: Path) -> None:
    steps = {
        "cellranger_count": {"create_bam": True, "run_id": "raw_feature_bc_matrix"},
        "cooler": {"mode": "csort", "chrom_sizes": "@"},
        "modkit_dmr": {"segment": True, "output_prefix": "a.segments.bed"},
    }
    nodes = [
        {"id": node_id, "type": node_id, "params": made_up_inputs(builtin_node_class(node_id), tmp_path / "data", settings)}
        for node_id, settings in steps.items()
    ]

    plan = await _executor(tmp_path).dry_run("plan", {"nodes": nodes, "edges": []})

    assert plan["status"] == "dry_run"
    planned = {
        entry["node_id"]: {name: Path(path).name for name, path in entry["planned_outputs"].items()} for entry in plan["nodes"]
    }
    assert planned == {
        "cellranger_count": {
            "output_dir": "raw_feature_bc_matrix", "web_summary": "web_summary.html", "metrics_summary": "metrics_summary.csv",
            "filtered_feature_bc_matrix": "filtered_feature_bc_matrix",
            "filtered_feature_bc_matrix_h5": "filtered_feature_bc_matrix.h5",
            "raw_feature_bc_matrix": "raw_feature_bc_matrix", "raw_feature_bc_matrix_h5": "raw_feature_bc_matrix.h5",
            "possorted_bam": "possorted_genome_bam.bam",
        },
        "cooler": {"sorted_pairs": "sorted.pairs.gz", "sorted_pairs_index": "sorted.pairs.gz.px2"},
        "modkit_dmr": {"dmr": "a.segments.bed.dmr.bed", "segments": "a.segments.bed.segments.bed", "log": "a.segments.bed.dmr.log"},
    }


# --- Validate --------------------------------------------------------------------------------------

CEMI = {"id": "cemi", "type": "cemitool", "params": {"expression_matrix": "matrix.tsv"}}
VIEWER = {"id": "viewer", "type": "multiqc", "params": {}}


def _not_made(nodes: list[dict[str, Any]], edges: list[dict[str, Any]], registry: Any = None, **workflow: Any) -> list[str]:
    result = validate_workflow({"nodes": nodes, "edges": edges, **workflow}, registry or Registry())
    return [warning for warning in result.warnings if "does not make its output" in warning]


def _with(node: dict[str, Any], **params: Any) -> dict[str, Any]:
    return {**node, "params": {**node["params"], **params}}


def test_a_link_from_an_output_that_is_not_made_is_named() -> None:
    links = [
        _link("cemi", "plots", "viewer", "reports"), _link("cemi", "output_html", "viewer", "reports"),
        _link("cemi", "module", "other", "reports"),
    ]
    assert _not_made([CEMI, VIEWER, {**VIEWER, "id": "other"}], links) == [
        f"Node 'cemi' (cemitool) does not make its output '{port}' with these settings, so the link into '{target}' "
        "carries nothing; it makes: output_html"
        for port, target in (("plots", "viewer"), ("module", "other"))
    ]


def test_a_step_that_makes_nothing_says_so() -> None:
    assert _not_made(
        [{"id": "a", "type": "chooses", "params": {"sample": "x", "files": []}}, VIEWER], [_link("a", "log", "viewer", "reports")]
    ) == [
        "Node 'a' (chooses) does not make its output 'log' with these settings, so the link into 'viewer' carries nothing; "
        "it makes: nothing"
    ]


@pytest.mark.parametrize(
    ("source", "more_nodes", "more_links"),
    [
        (_with(CEMI, outputs=["report", "tables", "plots"]), [], []),
        # The setting comes over a link, so what it chooses is not known.
        (CEMI, [{"id": "text", "type": "text_input", "params": {}}], [_link("text", "text", "cemi", "outputs")]),
        (_with(CEMI, outputs=["{{chosen}}"]), [], []),
        ({**CEMI, "ui": {"muted": True}}, [], []),
        ({**CEMI, "ui": {"bypassed": True}}, [], []),
    ],
    ids=["made", "linked setting", "parameter", "muted", "bypassed"],
)
def test_no_warning_where_the_output_is_made_or_nobody_can_tell(
    source: dict[str, Any], more_nodes: list[dict[str, Any]], more_links: list[dict[str, Any]]
) -> None:
    parameters = [{"name": "chosen", "type": "STRING", "default": "plots"}]
    links = [_link("cemi", "plots", "viewer", "reports"), *more_links]
    assert _not_made([source, VIEWER, *more_nodes], links, parameters=parameters) == []


def test_no_warning_when_planning_fails() -> None:
    class CannotPlan(Chooses):
        @classmethod
        def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
            raise ValueError("needs the file itself")

    class Broken(Registry):
        CLASSES = {"chooses": CannotPlan}

    nodes = [{"id": "a", "type": "chooses", "params": {"sample": "x"}}, VIEWER]
    assert _not_made(nodes, [_link("a", "table", "viewer", "reports")], Broken()) == []


def test_a_file_that_comes_over_a_link_counts_as_given() -> None:
    source = {"id": "a", "type": "chooses", "params": {"sample": "x"}}
    links = [_link("a", "table", "viewer", "reports")]
    assert len(_not_made([source, VIEWER], links)) == 1
    linked = [*links, _link("file", "file_path", "a", "extra")]
    assert _not_made([source, VIEWER, {"id": "file", "type": "file_input", "params": {}}], linked) == []


def test_a_run_method_of_its_own_may_add_an_output_the_plan_does_not_know() -> None:
    cell_ranger = {"id": "count", "type": "cellranger_count", "params": {"fastq_dir": "f", "transcriptome": "t", "create_bam": True}}
    assert _not_made([cell_ranger, VIEWER], [_link("count", "possorted_bam_index", "viewer", "reports")]) == []
    assert not plan_names_all_outputs(builtin_node_class("cellranger_count"))


def _subgraph(inner_node: dict[str, Any], port: dict[str, Any], links: list[dict[str, Any]], **node: Any) -> dict[str, Any]:
    return {
        "id": "sub", "type": "subgraph", **node,
        "params": {"workflow": {"nodes": [inner_node, VIEWER], "edges": links}, "input_ports": [port], "output_ports": []},
    }


def test_inside_a_subgraph_a_setting_that_comes_through_a_port_is_not_judged() -> None:
    links = [_link("cemi", "plots", "viewer", "reports")]
    port = {"name": "which", "innerNodeId": "cemi", "innerSlot": "outputs"}
    text = {"id": "text", "type": "text_input", "params": {}}

    (warning,) = _not_made([_subgraph(CEMI, port, links)], [])
    assert warning.startswith("Subgraph 'sub': Node 'cemi' (cemitool) does not make its output 'plots'")
    assert _not_made([_subgraph(CEMI, port, links), text], [_link("text", "text", "sub", "which")]) == []
    assert _not_made([_subgraph(CEMI, port, links, ui={"muted": True})], []) == []

    file_port = {"name": "matrix", "innerNodeId": "cemi", "innerSlot": "expression_matrix"}
    assert len(_not_made([_subgraph(CEMI, file_port, links), text], [_link("text", "text", "sub", "matrix")])) == 1


@pytest.mark.parametrize("template", TEMPLATES, ids=[path.stem for path in TEMPLATES])
def test_no_template_links_an_output_its_step_does_not_make(template: Path) -> None:
    workflow = json.loads(template.read_text(encoding="utf-8"))
    result = validate_workflow(workflow, shared_builtin_registry())
    assert result.errors == []
    assert not [warning for warning in result.warnings if "does not make its output" in warning]


HOST = "h.example"
PLACES = [f"//{HOST}/s/x", rf"\\{HOST}\s\x", f"a,//{HOST}/s/x.bam", f'[{{"path": "//{HOST}/s/x", "type": "lib"}}]', f"file://{HOST}/s/x"]


@pytest.fixture
def lookups(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Each look at the disk that names the host. It is answered here, so nothing leaves the machine."""
    seen: list[str] = []

    def watch(owner: Any, name: str, answer: Callable[[], Any]) -> None:
        real = getattr(owner, name)

        def spy(path: Any = ".", *args: Any, **kwargs: Any) -> Any:
            if HOST not in str(path):
                return real(path, *args, **kwargs)
            seen.append(f"{name} {path}")
            return answer()

        monkeypatch.setattr(owner, name, spy)

    def missing() -> Any:
        raise FileNotFoundError(HOST)

    for name in ("stat", "lstat", "scandir", "listdir", "mkdir", "open", "readlink"):
        watch(os, name, missing)
    for name in ("exists", "lexists", "isfile", "isdir"):
        watch(os.path, name, lambda: False)
    watch(builtins, "open", missing)
    return seen


@pytest.mark.parametrize("place", PLACES)
def test_validate_looks_up_no_place_a_workflow_names(lookups: list[str], place: str) -> None:
    judged = 0
    for node_id, node_class in shared_builtin_registry().all().items():
        if not plan_names_all_outputs(node_class):
            continue
        given = {
            name: [place] if options.get("multiple") is True or "LIST" in str(kind) else place
            for _section, name, kind, options in declared_inputs(node_class)
            if not (options.get("options") or isinstance(kind, list) or kind in ("INT", "FLOAT", "BOOLEAN"))
        }
        _not_made(
            [{"id": "a", "type": node_id, "params": given}, VIEWER],
            [_link("a", name, "viewer", "reports") for name in node_class.RETURN_NAMES],
            shared_builtin_registry(),
        )
        judged += 1
    assert judged >= 80  # a floor against an empty loop; nodes with a `run` of their own are left out
    assert lookups == []
    os.path.exists(place)  # answered by the recorder, so a look would have been seen
    assert lookups != []


def test_the_plan_gets_the_names_of_files_and_no_folders(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    class Looks(Chooses):
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            types = super().INPUT_TYPES()
            types["optional"]["mode"] = ("STRING", {"options": ["a/b", {"value": "c/d", "label": "C"}]})
            return types

        @classmethod
        def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
            seen.update(inputs)
            return []

    given = {
        "sample": rf"\\{HOST}\s\my reads.fq", "extra": {"//h/a.txt": ["C:/b/c.txt", Path("d/e.txt")]}, "names": ("x/", "/", "plain", 3),
        "mode": "a/b", "files": f'[{{"path": "//{HOST}/s/x.bam", "n": 2}}]', "none": None,
    }
    before = json.dumps(given, default=str)
    outputs_made_with(Looks, given)

    assert {name: value for name, value in seen.items() if not name.startswith("output")} == {
        "sample": "my reads.fq", "extra": {"a.txt": ["c.txt", "e.txt"]}, "names": ["x", ".", "plain", 3], "mode": "a/b",
        "files": '[{"path": "x.bam", "n": 2}]', "none": None,
    }
    assert json.dumps(given, default=str) == before


# --- No folder in the way --------------------------------------------------------------------------


def _bash() -> str | None:
    try:
        return posix_shell_program()
    except PosixShellUnavailableError:
        return None


BASH = _bash()

# What each tool does with its folders, as its source at the pinned version says.
STAND_INS = {
    # CEMiTool 1.34.0, generate_report: stops when its folder exists and force is FALSE.
    "Rscript": '[ -e Reports/Report ] && exit 1; [ -n "$DRAWS_NOTHING" ] || { mkdir -p Reports/Report; echo r > Reports/Report/report.html; }',
    # shovill 1.4.2, line 120 and make_folder: stops when the folder exists.
    "shovill": 'mkdir "$2" && touch "$2/shovill.log" "$2/contigs.fa" "$2/spades.gfa"',
    # CheckM2 1.1.0: check_empty_dir; Predictor.__init__ and DiamondRunner.__init__ make the two folders in every run.
    "checkm2": 'for out; do :; done; [ -z "$(ls -A "$out")" ] && mkdir "$out/protein_files" "$out/diamond_output" && touch "$out/quality_report.tsv"',
    # chewBBACA 3.3.10, chewBBACA.py: CreateSchema stops, AlleleCall goes one level deeper, ExtractCgMLST takes the folder it is given.
    "chewBBACA.py": """for out; do :; done
case "$1" in
  CreateSchema) mkdir "$out" && mkdir "$out/schema_seed" ;;
  AlleleCall) [ -e "$out" ] && out="$out/results_20260101T000000"; mkdir "$out" && touch "$out/results_alleles.tsv" "$out/logging_info.txt" ;;
  ExtractCgMLST) mkdir -p "$out" && touch "$out/cgMLST95.tsv" ;;
esac""",
    "zip": 'touch "$2"',
    "unzip": "exit 0",
    # snippy: stops when its folder exists, else makes it.
    "snippy": 'mkdir "$2" && touch "$2/snps.vcf" "$2/snps.tab"',
    "tar": 'touch "$2"',
    "metabat2": "touch bins/bin.1.fa",
    "run_comebin.sh": "mkdir -p outputs/comebin_res/comebin_res_bins && touch outputs/comebin_res/comebin_res_bins/1.fa",
    "dRep": "mkdir -p outdir/dereplicated_genomes outdir/log && touch outdir/dereplicated_genomes/a.fasta outdir/log/logger.log",
    # fARGene 0.1: makes both folders in every run, retrievedFragments only with --meta.
    "fargene": """mkdir -p fargene_output/hmmsearchresults fargene_output/predictedGenes fargene_output/retrievedFragments
touch fargene_analysis.log fargene_output/results_summary.txt fargene_output/hmmsearchresults/hit.txt""",
    "convert_fasta_bins_to_biobox_format.py": 'touch "$2"',
}


def _stand_ins(tmp_path: Path, scripts: dict[str, str]) -> Path:
    """A folder with a program for each of *scripts*."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for name, script in scripts.items():
        (tools / name).write_text(f"#!/bin/bash\n{script}\n", encoding="utf-8", newline="\n")
        (tools / name).chmod(0o755)
    return tools


class RunsInBash:
    """Runs the real command of a step in bash, with the stand-ins for its tools first on the path."""

    def __init__(self, node_dir: Path, tools: Path, env: dict[str, str]) -> None:
        self.node_dir, self.tools, self.env = node_dir, tools, env

    async def run_command(self, cmd: str | list[str], *, cwd: Any, **_kwargs: Any) -> dict[str, Any]:
        assert BASH is not None
        line = f'PATH="$(cd {self.tools.as_posix()!r} && pwd):$PATH"; {cmd if isinstance(cmd, str) else shlex.join(cmd)}'
        done = subprocess.run(
            [BASH, "-c", line], cwd=cwd, capture_output=True, text=True, timeout=120, check=False, env={**os.environ, **self.env}
        )
        return {"returncode": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


@pytest.mark.asyncio
@pytest.mark.usefixtures("helpers")
@pytest.mark.skipif(BASH is None, reason="needs a POSIX bash")
@pytest.mark.parametrize(
    ("node_id", "settings", "output", "holds"),
    [
        ("cemitool", {}, "output_html", None),
        ("cemitool", {"outputs": ["plots"]}, "plots", []),
        ("shovill", {}, "contigs", None),
        ("checkm2", {}, "protein_files", []),
        ("checkm2", {}, "diamond_files", []),
        ("chewbbaca_createschema", {}, "schema", None),
        ("chewbbaca_allelecall", {}, "allelic_profiles", None),
        ("chewbbaca_extractcgmlst", {}, "output_collection", ["cgMLST95.tsv"]),
        ("snippy", {}, "snpvcf", None),
        ("metabat2", {}, "bins", ["bin.1.fa"]),
        ("metabat2", {"onlyLabel": True}, "bin_onlyLabel", ["bin.1.fa"]),
        ("comebin", {}, "bins", ["1.fa"]),
        ("drep_dereplicate", {"select_outputs": ["log"]}, "dereplicated_genomes", ["a.fasta"]),
        ("fargene", {}, "hmmsearchresults", ["hit.txt"]),
        ("fargene", {}, "predicted_genes", []),
        ("cami_amber_convert", {}, "binning_collection", ["files_1.tsv", "files_2.tsv"]),
    ],
)
async def test_a_tool_that_makes_its_own_folder_finds_none_in_its_way(
    tmp_path: Path, node_id: str, settings: dict[str, Any], output: str, holds: list[str] | None
) -> None:
    """*holds* are the names in the folder the output is; None for an output that is a file."""
    tools = _stand_ins(tmp_path, STAND_INS)
    node_class = builtin_node_class(node_id)
    inputs = _given(node_class, tmp_path, settings)
    step = tmp_path / "step"
    context = RunsInBash(step, tools, {"DRAWS_NOTHING": "1"} if holds == [] else {})

    made = normalize_result(await node_class().run(context=context, **inputs), node_class)["outputs"]

    path = Path(made[output])
    assert path.is_file() if holds is None else sorted(child.name for child in path.iterdir()) == holds


# --- Every mode of a program -----------------------------------------------------------------------

# Where each program puts its files in each of its modes, as its source at the pinned version says. Each file holds its name.
PROGRAMS = {
    # CIRCexplorer2 2.3.8, align.py, parse.py, annotate.py, assemble.py and denovo.py. create_dir empties a folder that is there.
    "CIRCexplorer2": """write() { for path; do echo "${path##*/}" > "$path"; done; }
fresh() { rm -rf "$1" && mkdir "$1"; }
mode=$1; shift
out=denovo
while [ $# -gt 0 ]; do
  case "$1" in
    -o|--output) out=$2; shift ;;
    -d|--cuff) cuff=$2; shift ;;
    --abs) abs=$2; shift ;;
    --bw) bw=1 ;;
    --low-confidence) low=1 ;;
  esac
  shift
done
case "$mode" in
  align)
    fresh alignment && mkdir alignment/tophat alignment/tophat_fusion && write back_spliced_junction.bed
    [ -z "$bw" ] || write alignment/tophat/accepted_hits.bw ;;
  parse) write back_spliced_junction.bed ;;
  annotate)
    write circularRNA_known.txt
    [ -z "$low" ] || write low_conf_circularRNA_known.txt ;;
  assemble) fresh assemble && write assemble/transcripts_ref.txt ;;
  denovo)
    fresh "$out" && write "$out/circularRNA_full.txt" "$out/annotated_circ.txt" "$out/novel_circ.txt"
    [ ! -f "$cuff/transcripts_ref.txt" ] || write "$out/combined_ref.txt"
    [ -z "$abs" ] || { fresh "$abs" && write "$abs/a5bs.txt" "$abs/a3bs.txt"; } ;;
esac""",
    # The node packs a folder, or unpacks one of the archives an earlier step packed.
    "tar": 'case "$1" in -x*|-zx*) mkdir -p alignment assemble && touch assemble/transcripts_ref.txt ;; *) [ -d "$3" ] && echo "$2" > "$2" ;; esac',
    # autoBIGS.cli 0.6.2: st.py writes its last argument and info.py what stands behind --csv, which is the last one here.
    "autoBIGS": 'for path; do :; done; echo "${path##*/}" > "$path"',
    # Cactus 2.9.9, make_vg_indexes and make_vcf of cactus_graphmap_join.py: the GFA graph and the VCF are packed.
    "cactus-pangenome": """while [ $# -gt 0 ]; do
  case "$1" in
    --outDir) out=$2; shift ;;
    --outName) name=$2; shift ;;
    --gbz) files="$files gbz" ;;
    --vcf) files="$files vcf.gz vcf.gz.tbi" ;;
    --odgi) files="$files full.og" ;;
    --gfa) echo "$name.gfa" | gzip > "$out/$name.gfa.gz" ;;
  esac
  shift
done
for ending in $files; do echo "$name.$ending" > "$out/$name.$ending"; done""",
}
DENOVO = {"mode": "denovo", "ref": "@", "bed": "@", "assemble_file": "@"}
DENOVO_FILES = {
    "denovo_combined": "denovo/combined_ref.txt", "denovo_circularRNA": "denovo/circularRNA_full.txt",
    "denovo_annotated": "denovo/annotated_circ.txt", "denovo_novel": "denovo/novel_circ.txt",
}
GRAPHS = {"seq_file": "SEQFILE", "reference": "a"}


@pytest.mark.asyncio
@pytest.mark.skipif(BASH is None, reason="needs a POSIX bash")
@pytest.mark.parametrize(
    ("node_id", "settings", "expected"),
    [
        ("circexplorer2", {}, {"alignment": "alignment.tgz"}),
        (
            "circexplorer2",
            {"bw": True},
            {"alignment": "alignment.tgz", "fusion_junction_bw": "alignment/tophat/accepted_hits.bw"},
        ),
        ("circexplorer2", {"mode": "parse", "fusion_file": "@"}, {"parse": "back_spliced_junction.bed"}),
        ("circexplorer2", {"mode": "annotate", "ref": "@", "bed": "@"}, {"annotate": "circularRNA_known.txt"}),
        (
            "circexplorer2",
            {"mode": "annotate", "ref": "@", "bed": "@", "low_confidence": True},
            {"annotate": "circularRNA_known.txt", "annotate_low": "low_conf_circularRNA_known.txt"},
        ),
        ("circexplorer2", {"mode": "assemble", "ref": "@", "tophat": "@"}, {"assemble": "assemble.tgz"}),
        ("circexplorer2", DENOVO, DENOVO_FILES),
        (
            "circexplorer2",
            {**DENOVO, "abs": True},
            {**DENOVO_FILES, "denovo_abs5": "abs/a5bs.txt", "denovo_abs3": "abs/a3bs.txt"},
        ),
        ("autobigs-cli", {"operation": "st"}, {"mlst_profiles_output": "mlst_profiles_output.csv"}),
        ("autobigs-cli", {"operation": "info"}, {"info_schemes_out": "info_schemes_out.csv"}),
        (
            "minigraph_cactus",
            {**GRAPHS, "out_name": "two genomes.v1", "odgi": True},
            {
                "graph_gbz": "two_genomes.v1.gbz", "variants_vcf": "two_genomes.v1.vcf.gz",
                "variants_vcf_index": "two_genomes.v1.vcf.gz.tbi", "graph_gfa": "two_genomes.v1.gfa",
                "graph_odgi": "two_genomes.v1.full.og",
            },
        ),
        ("minigraph_cactus", {**GRAPHS, "vcf": False, "gfa": False}, {"graph_gbz": "pangenome.gbz"}),
    ],
)
async def test_every_mode_finishes_with_each_file_the_program_writes_at_its_own_output(
    tmp_path: Path, node_id: str, settings: dict[str, Any], expected: dict[str, str]
) -> None:
    node_class = builtin_node_class(node_id)
    if settings.get("seq_file"):
        seq_file = tmp_path / "seqfile.txt"
        seq_file.write_text("a a.fa\nb b.fa\n", encoding="utf-8")
        settings = {**settings, "seq_file": seq_file.as_posix()}
    inputs = _given(node_class, tmp_path, settings)
    step = tmp_path / "step"
    context = RunsInBash(step, _stand_ins(tmp_path, PROGRAMS), {})

    made = normalize_result(await node_class().run(context=context, **inputs), node_class)["outputs"]

    own = step / node_id
    assert {name: Path(path).relative_to(own).as_posix() for name, path in made.items()} == expected
    assert {name: Path(path).read_text(encoding="utf-8").strip() for name, path in made.items()} == {
        name: Path(path).name for name, path in expected.items()
    }
