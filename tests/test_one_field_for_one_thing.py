"""One field for one thing: a step offers no older second name of an input, and a saved workflow that holds one keeps its result.

``OLDER_INPUTS`` of a class (bionodulo/core/older_inputs.py) says which names
its inputs had. The engine, the check, the dry run and the CWL export read
them; the editor moves what they hold when a workflow opens. The cases of the
rule itself stand in tests/fixtures/older_inputs.json, which the editor's
tests (web/src/test/olderInputs.test.ts) read too.
"""

from __future__ import annotations

import ast
import inspect
import json
import re
import textwrap
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.converter.cwl_converter import export_to_cwl
from bionodulo.core.older_inputs import (
    OlderInput,
    held_values,
    in_two_words,
    is_empty,
    older_inputs,
    older_inputs_info,
    under_todays_names,
)
from bionodulo.execution.engine.inputs import values_for_step, with_defaults
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.command_node import render_command_for_run
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import (
    RANDOM_NAME,
    as_the_engine_gives_them,
    declared_inputs,
    made_up_file,
    made_up_inputs,
)

FIXTURES = Path(__file__).parent / "fixtures"
RULE = json.loads((FIXTURES / "older_inputs.json").read_text(encoding="utf-8"))
MADE_UP = json.loads((FIXTURES / "node_library_rules.json").read_text(encoding="utf-8"))

# Every older name of the library: the input it is today, the default it had and a value a workflow may hold. The
# defaults are part of the key of every stored result of these steps, also of those that never used an older name:
# with another default, or without the entry, all of them are lost. NONE stands for an input that had no default.
NONE = object()
OLDER: dict[str, dict[str, tuple[str, Any, Any]]] = {
    "bcftools_annotate": {
        "vcf": ("input_file", NONE, "old.vcf.gz"),
        "annotation_file": ("annotations", NONE, "old.bed"),
        "annotation_columns": ("columns", "", "CHROM,FROM,TO,ID"),
    },
    "bcftools_call": {"method": ("caller", "", "consensus")},
    "bcftools_cnv": {"AF_file": ("af_file", "", "old.tsv")},
    "bcftools_convert_to_vcf": {"convert_from": ("mode", "", "gvcf")},
    "bcftools_csq": {"annotation": ("gff_annot", "", "old.gff3")},
    "bcftools_filter": {"expr": ("include", "", "QUAL>20"), "vcf": ("input_file", "", "old.vcf.gz")},
    "bcftools_mpileup": {"reference_source": ("no_reference", "", "none")},
    "bcftools_norm": {
        "vcf": ("input_file", "", "old.vcf.gz"),
        "multiallelic_mode": ("multiallelics", "", "split"),
        "deduplicate": ("rm_dup", "", "exact"),
    },
    "bcftools_plugin_mendelian": {"trio_file": ("ped", "", "old.tsv")},
    "bcftools_plugin_split_vep": {"a": ("annotation", "", "ANN"), "c": ("columns", "", "Gene")},
    "bcftools_query": {"input_file": ("input_files", "", "old.vcf.gz")},
    "ensembl_gene_lookup": {"query": ("gene_symbol", "", "TP53")},
    "featurecounts": {
        "bam": ("alignment", "", "old.bam"),
        "gtf": ("reference_gene_sets", "", "old.gtf"),
        "annotation": ("reference_gene_sets", NONE, "old.gtf"),
        "strandness": ("strand_specificity", "0", "2"),
        "feature_type": ("gff_feature_type", "", "gene"),
        "attribute": ("gff_feature_attribute", "", "ID"),
    },
    "gatk_genotype_gvcfs": {"gvcfs": ("gvcf", None, ["old.g.vcf.gz"])},
    "geo_query": {
        "accession": ("query", "", "GSE1"),
        "search_query": ("query", "", "liver"),
        "dataset_type": ("query_type", "", "sample"),
    },
    "merge_tables": {"right_suffix": ("suffix_b", "", "_right")},
    "ncbi_efetch": {"id_list": ("accessions", "", ["123", "456"])},
    "pdb_retrieve": {"pdb_id": ("pdb_ids", "", "1TUP")},
    "pivot_table": {
        "index_columns": ("index_column", "", "gene"),
        "columns_column": ("names_from", "", "sample"),
        "values_column": ("values_from", "", "count"),
        "id_vars": ("id_columns", "", "gene"),
        "value_vars": ("value_columns", "", "a,b"),
        "variable_name": ("var_name", "variable", "sample"),
    },
    "prinseq": {"paired": ("input_mode", False, True)},
    "rseqc_tin": {
        "inputs": ("input", None, ["old.bam"]),
        "minCov": ("min_cov", None, 25),
        "samplesize": ("sample_size", None, 50),
        "subtractbackground": ("subtract_background", None, True),
    },
    "samtools_sort": {"bam": ("alignment", NONE, "old.bam")},
    "samtools_view": {"sam": ("alignment", NONE, "old.sam")},
    "sra_download": {"accession": ("accessions", "", "SRR000001"), "format": ("output_format", "", "fasta")},
    "uniprot_retrieve": {"accession": ("uniprot_ids", "", "P04637")},
    "uniprot_search": {"size": ("max_results", None, 7)},
}
OLDER |= {"feature_counts": OLDER["featurecounts"], "sra_fetch": OLDER["sra_download"]}
#: The words that are others today.
WORDS = {"none": True, "split": "-both", True: "paired"}
PAIRS = [pytest.param(step, older, *row, id=f"{step}.{older}") for step, rows in OLDER.items() for older, row in rows.items()]


def _step(node_id: str) -> type[BaseNode]:
    node_class = shared_builtin_registry().get(node_id)
    assert node_class is not None, node_id
    return node_class


def _todays(step: str, now: str, value: Any) -> Any:
    """*value* as a person enters it in today's input."""
    if step in ("bcftools_mpileup", "bcftools_norm", "prinseq") and value in WORDS:
        return WORDS[value]
    options = next(options for _section, name, _kind, options in declared_inputs(_step(step)) if name == now)
    if options.get("multiple") is True:
        return value if isinstance(value, list) else [value]
    return value[0] if isinstance(value, list) and len(value) == 1 else value


# --- the rule


class _FixtureStep(BaseNode):
    NODE_ID = "step"
    OLDER_INPUTS = {
        name: OlderInput(
            entry["now"],
            ("STRING", {"default": entry["default"]} if "default" in entry else {}),
            words=dict(entry.get("words", [])),
            always=entry.get("always", False),
        )
        for name, entry in RULE["step"]["older"].items()
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {}, "optional": {name: ("STRING", spec) for name, spec in RULE["step"]["inputs"].items()}}

    async def run(self, **kwargs: Any) -> tuple[Any, ...]:
        return ()


@pytest.mark.parametrize("case", RULE["cases"], ids=lambda case: case["name"])
def test_the_step_gets_what_the_editor_shows(case: dict[str, Any]) -> None:
    given = dict(case["given"])
    got = under_todays_names(_FixtureStep, given)
    assert given == case["given"], "the workflow's own values are changed"
    assert not got.keys() & _FixtureStep.OLDER_INPUTS.keys()
    assert {name: value for name, value in got.items() if not is_empty(value) and str(value).strip()} == case["gets"]
    two = [
        [held.now, *((held.value, held.beside) if held.used else (held.beside, held.value))]
        for held in held_values(_FixtureStep, given)
        if in_two_words(held)
    ]
    assert two == case["two"]
    assert under_todays_names(_FixtureStep, got) is got


def test_the_catalogue_tells_the_editor_the_same() -> None:
    assert older_inputs_info(_FixtureStep) == RULE["step"]["older"]


@pytest.mark.parametrize(("older", "why"), [("strand", "is still an input"), ("strandness", "does not declare")])
def test_a_type_cannot_offer_an_older_name_or_send_it_nowhere(older: str, why: str) -> None:
    class Wrong(_FixtureStep):
        OLDER_INPUTS = {older: OlderInput("strand" if older == "strand" else "gone", ("STRING", {}))}

    with pytest.raises(ValueError, match=why):
        Wrong.validate_metadata_contract()


# --- the library


def test_every_older_name_is_known_and_keeps_its_default() -> None:
    found = {
        node_id: {
            name: (entry.now, entry.declared[1].get("default", NONE)) for name, entry in older_inputs(node_class).items()
        }
        for node_id, node_class in shared_builtin_registry().all().items()
        if older_inputs(node_class)
    }
    assert found == {step: {older: row[:2] for older, row in rows.items()} for step, rows in OLDER.items()}


@pytest.mark.parametrize(("step", "older", "now", "default", "value"), PAIRS)
def test_a_value_under_an_older_name_is_a_value_of_the_input(
    step: str, older: str, now: str, default: Any, value: Any,
) -> None:
    node_class = _step(step)
    declared = {name: options for _section, name, _kind, options in declared_inputs(node_class)}
    assert older not in declared, "the older field is still offered"

    def step_gets(params: dict[str, Any]) -> dict[str, Any]:
        node = {"type": step, "params": params}
        return values_for_step(node_class, with_defaults(node, dict(params), node_class))

    todays = _todays(step, now, value)
    entered = step_gets({now: todays})
    assert entered[now] == todays
    assert step_gets({older: value}) == entered
    if "default" in declared[now]:
        at_its_default = declared[now]["default"]
        assert step_gets({now: at_its_default, older: value}) == entered
        # Nothing is left behind that could speak against the default a person chooses.
        assert step_gets({now: at_its_default})[now] == at_its_default
        assert step_gets({now: at_its_default} | ({} if default is NONE else {older: default}))[now] == at_its_default


@pytest.mark.asyncio
@pytest.mark.parametrize(("step", "older", "now", "default", "value"), PAIRS)
async def test_the_key_says_what_the_saved_workflow_holds(
    step: str, older: str, now: str, default: Any, value: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The names and values a key is made from are the workflow's own, with the defaults the step declared while it had both fields."""
    keyed: list[dict[str, Any]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=shared_builtin_registry())
    monkeypatch.setattr(executor.cache, "compute_key", lambda **given: keyed.append(given) or "key")
    others = {name: row[1] for name, row in OLDER[step].items() if row[1] is not NONE}

    async def key_of(params: dict[str, Any]) -> dict[str, Any]:
        keyed.clear()
        await executor.dry_run("plan", {"nodes": [{"id": "s", "type": step, "params": params}], "edges": []})
        assert len(keyed) == 1
        assert keyed[0]["inputs"] == params
        return keyed[0]["params"]

    held = await key_of({older: value})
    assert held.items() >= (others | {older: value}).items()
    todays = dict((name, options.get("default")) for _s, name, _k, options in declared_inputs(_step(step)))[now]
    assert held.get(now) == todays, "the value has moved before the key was made"

    plain = await key_of({now: _todays(step, now, value)})
    assert {name: plain[name] for name in OLDER[step] if name in plain} == others


# --- the check, the run and the export


def _node(params: dict[str, Any], node_type: str = "featurecounts") -> dict[str, Any]:
    return {"id": "count", "type": node_type, "params": params, "position": [0, 0]}


def _about_the_names(workflow: dict[str, Any]) -> list[str]:
    return [text for text in validate_workflow(workflow, shared_builtin_registry()).warnings if "an older name of" in text]


def test_the_check_says_which_of_two_values_counts() -> None:
    params = {"alignment": "a.bam", "strand_specificity": "0", "strandness": "2"}
    assert _about_the_names({"nodes": [_node(params)], "edges": []}) == [
        "Node 'count' (featurecounts): 'strand_specificity' is 0 and 'strandness', an older name of the same input, is 2: "
        "the step uses 2. Remove 'strandness' from the workflow, or open it in the editor and save it, to keep one of them."
    ]
    [chosen] = _about_the_names({"nodes": [_node(params | {"strand_specificity": "1"})], "edges": []})
    assert "is 1 and 'strandness', an older name of the same input, is 2: the step uses 1." in chosen


@pytest.mark.parametrize("params", [
    {"alignment": "a.bam", "strandness": "2"},
    {"alignment": "a.bam", "strand_specificity": "2", "strandness": "0", "gtf": "", "feature_type": ""},
    {"alignment": "a.bam", "strand_specificity": "2", "strandness": "2"},
])
def test_the_check_is_silent_where_the_workflow_says_one_thing(params: dict[str, Any]) -> None:
    assert _about_the_names({"nodes": [_node(params)], "edges": []}) == []


def test_a_link_into_an_older_name_fills_a_required_input() -> None:
    source = {"id": "in", "type": "input_file", "params": {"file": "a.bam"}, "position": [0, 0]}
    link = {"id": "e", "from": {"node": "in", "output": "file"}, "to": {"node": "count", "input": "bam"}}
    assert validate_workflow({"nodes": [source, _node({})], "edges": [link]}, shared_builtin_registry()).valid
    # An older field that nobody filled is no input.
    refused = validate_workflow({"nodes": [_node({"bam": ""})], "edges": []}, shared_builtin_registry())
    assert refused.errors == ["Node 'count' (featurecounts) missing required input 'alignment'"]
    typed = {"nodes": [source, _node({"alignment": "b.bam"})], "edges": [link]}
    [warning] = _about_the_names(typed)
    assert "'alignment' is b.bam and 'bam', an older name of the same input, is what its connection brings" in warning
    assert "the step uses b.bam" in warning


@pytest.mark.asyncio
async def test_a_run_uses_the_older_field_says_so_and_finds_its_result_again(tmp_path: Path) -> None:
    for name in ("a.tsv", "b.tsv"):
        (tmp_path / name).write_text("gene\tcount\ng1\t1\n", encoding="utf-8", newline="\n")
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=shared_builtin_registry())
    logged: list[str] = []

    async def run(run_id: str, params: dict[str, Any]) -> dict[str, Any]:
        logged.clear()
        tables = {"table_a": str(tmp_path / "a.tsv"), "table_b": str(tmp_path / "b.tsv"), "join_key": "gene"}
        result = await executor.execute(
            run_id, {"nodes": [_node(tables | params, "merge_tables")], "edges": []},
            emit=lambda event, data: logged.append(str(data.get("message"))) if event == "log" else None,
        )
        return result["node_results"]["count"]

    def header(result: dict[str, Any]) -> str:
        return Path(result["outputs"]["merged_table"]).read_text(encoding="utf-8").splitlines()[0]

    first = await run("first", {"suffix_b": "_b", "right_suffix": "_old"})
    assert header(first) == "gene\tcount_a\tcount_old"
    said = [text for text in logged if "older name" in text]
    assert said == ["'suffix_b' is _b and 'right_suffix', an older name of the same input, is _old: the step uses _old."]
    again = await run("again", {"suffix_b": "_b", "right_suffix": "_old"})
    assert again["status"] == "cached"
    # The default that a person chooses, once the workflow holds one value.
    assert header(await run("chosen", {"suffix_b": "_b"})) == "gene\tcount_a\tcount_b"
    assert not [text for text in logged if "older name" in text]


def test_the_cwl_export_carries_the_value_that_counts() -> None:
    params = {"table_a": "", "table_b": "", "suffix_b": "_b", "right_suffix": "_old"}
    inputs = [
        {"id": name, "type": "replace_text", "params": {"search": "x"}, "position": [0, 0]} for name in ("one", "two")
    ]
    links = [
        {"id": name, "from": {"node": name, "output": "replaced_file"}, "to": {"node": "count", "input": table}}
        for name, table in (("one", "table_a"), ("two", "table_b"))
    ]
    files = export_to_cwl(
        {"id": "w", "nodes": [*inputs, _node(params, "merge_tables")], "edges": links}, registry=shared_builtin_registry()
    )
    tool = json.loads(files["tools/count.cwl"])
    assert tool["inputs"]["suffix_b"]["default"] == "_old"
    assert "right_suffix" not in tool["inputs"]


# --- a new step

#: Two inputs of a step that look like one thing and are none, with the reason.
TWO_THINGS = {
    ("bbtools_bbmerge", "adapter1", "adapter2"): "two adapters, and either may be given alone",
    ("bcftools_annotate", "header_file", "header_lines"): "a file, or the lines themselves",
    ("bin_refiner", "input_bins_2", "input_bins_3"): "further sets of bins, and any two of them do",
    ("bin_refiner", "input_bins_2", "input_bins_4"): "further sets of bins, and any two of them do",
    ("bin_refiner", "input_bins_3", "input_bins_4"): "further sets of bins, and any two of them do",
    ("export2graphlan", "metadata_row_list", "metadata_rows"): "one row or several; the step refuses both together",
    ("kallisto_quant", "r1", "reads"): "a list of files, or the two mates apart; the step refuses both together",
    ("minigraph_cactus", "max_cores", "threads"): "the cores of the whole run and of the step; no result depends on them",
    ("rasusa", "reads", "reads1"): "a list of files, or the two mates apart",
    ("rnafold_mfe", "fasta", "sequence"): "a file, or the sequence itself, which its text says is second",
    ("rnafold_partition", "fasta", "sequence"): "a file, or the sequence itself, which its text says is second",
    ("rnaplfold_accessibility", "fasta", "sequence"): "a file, or the sequence itself, which its text says is second",
    ("salmon_quant", "r1", "reads"): "a list of files, or the two mates apart; the step refuses both together",
    ("string_operations", "prefix", "string_b"): "string_b is the second text of every operation and says so",
    ("string_operations", "string_b", "substring"): "string_b is the second text of every operation and says so",
    ("string_operations", "string_b", "suffix"): "string_b is the second text of every operation and says so",
    ("ucsc_wigtobigwig", "chromfile", "index_len_path"): "genome_type_select says which of the two is read",
    ("vcflib_normalize_ihs", "f", "input"): "a path written in f is read instead of the link, as its text says",
    ("vcflib_segmentfst", "f", "input"): "a path written in f is read instead of the link, as its text says",
    ("vcflib_segmentihs", "f", "input"): "a path written in f is read instead of the link, as its text says",
    ("vcflib_vcffilter", "info_filter", "info_filter_2"): "two filters that are combined",
}
_WHAT_TO_DO = (
    "A step has one field for one thing. Where it has an older one for saved workflows, take that one out of "
    "INPUT_TYPES and name it in OLDER_INPUTS (bionodulo/core/older_inputs.py). Where they are two things, add them to "
    "TWO_THINGS with the reason."
)


def _values_to_try(kind: Any, options: dict[str, Any], a_file: str, words: list[str]) -> list[Any]:
    """Values an input takes and that another input of the step may take too."""
    offered = options.get("options") or (kind if isinstance(kind, list) else ())
    if offered:
        return [word for word in words if word in offered]
    if kind == "BOOLEAN":
        return [True]
    if kind in ("INT", "FLOAT"):
        return [37]
    return ["made_up_word", a_file, "37", *words] if kind == "STRING" else [a_file]


def _choices_of(node_class: Any) -> list[str]:
    """One text of each choice of the step that is not its default."""
    found = {
        next((text for text in offered if isinstance(text, str) and text and text != options.get("default")), "")
        for _section, _name, kind, options in declared_inputs(node_class)
        if (offered := options.get("options") or (kind if isinstance(kind, list) else ()))
    }
    return sorted(found - {""})


def _pairs_with_one_command(node_class: Any, folder: Path, step_folder: Path) -> set[tuple[str, str]]:
    """Two inputs that make the step's command the same way: with the same value in either, or each instead of the other."""
    given = as_the_engine_gives_them(
        node_class, made_up_inputs(node_class, folder, MADE_UP["extra_inputs"].get(node_class.NODE_ID))
    )
    given |= {"output": step_folder.as_posix(), "output_dir": step_folder.as_posix()}

    def command(values: dict[str, Any]) -> str | None:
        try:
            return RANDOM_NAME.sub("-", json.dumps(render_command_for_run(node_class, dict(values))[0], default=str))
        except Exception:  # noqa: BLE001 - a step may refuse the value, or miss the input that was taken out
            return None

    # None for a step that needs one of several inputs, whichever it is.
    plain = command(given)
    inputs = list(declared_inputs(node_class))
    # Nothing is at the path: a step that looks into a file would refuse one that holds something else.
    a_file, words = (folder / "another.dat").as_posix(), _choices_of(node_class)
    made: dict[tuple[str, str], list[str]] = defaultdict(list)
    pairs: set[tuple[str, str]] = set()
    for _section, name, kind, options in inputs:
        for value in _values_to_try(kind, options, a_file, words):
            if (line := command(given | {name: value})) not in (None, plain):
                made[str(value), line].append(name)
        value = given.get(name)
        if is_empty(value) or not isinstance(value, (str, list)) or value == options.get("default") or options.get("options"):
            continue
        for without in ({other: held for other, held in given.items() if other != name}, given | {name: ""}):
            if plain is None or command(without) == plain:
                continue
            for _section, other, other_kind, other_options in inputs:
                if other != name and other_kind not in ("INT", "FLOAT", "BOOLEAN") and not other_options.get("options"):
                    if command(without | {other: value}) == plain:
                        pairs.add((min(name, other), max(name, other)))
    for names in made.values():
        pairs |= {(min(one, two), max(one, two)) for at, one in enumerate(names) for two in names[at + 1:]}
    return pairs


def _reads(expression: ast.AST) -> list[str]:
    """The names an expression reads out of the step's values: ``values.get("a")``, ``values["a"]``."""
    return [
        name.value
        for part in ast.walk(expression)
        for name in ([part.slice] if isinstance(part, ast.Subscript) else part.args[:1] if isinstance(part, ast.Call) else [])
        if isinstance(name, ast.Constant) and isinstance(name.value, str)
    ]


def _pairs_read_in_turn(node_class: Any) -> Iterator[tuple[str, str]]:
    """Two inputs of which a step that works in the app's own Python reads the second when the first holds nothing."""
    declared = {name for _section, name, _kind, _options in declared_inputs(node_class)}
    for owner in node_class.__mro__:
        if not owner.__module__.startswith("bionodulo.nodes.builtin"):
            continue
        for part in ast.walk(ast.parse(textwrap.dedent(inspect.getsource(owner)))):
            if isinstance(part, ast.BoolOp) and isinstance(part.op, ast.Or):
                turns = [_reads(value) for value in part.values]
            elif isinstance(part, ast.Call) and isinstance(part.func, ast.Attribute) and part.func.attr == "get" and len(part.args) == 2:
                turns = [_reads(part)[:1], _reads(part.args[1])]
            elif isinstance(part, ast.Call):
                # A helper that is given the values and the names to look under.
                turns = [[name.value] for name in part.args if isinstance(name, ast.Constant) and isinstance(name.value, str)]
            else:
                continue
            for first, second in zip(turns, turns[1:]):
                if first[:1] and second[:1] and {first[0], second[0]} <= declared and first[0] != second[0]:
                    yield min(first[0], second[0]), max(first[0], second[0])


def test_no_step_has_two_fields_for_one_thing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.chdir(folder)
    for name, files in MADE_UP["helper_folders"].items():
        monkeypatch.setenv(name, (tmp_path / name).as_posix())
        for file in files:
            made_up_file(tmp_path / name, file)
    found: set[tuple[str, str, str]] = set()
    for node_id, node_class in shared_builtin_registry().all().items():
        if hasattr(node_class, "render_command"):
            pairs = _pairs_with_one_command(node_class, folder, tmp_path / "run" / node_id)
        else:
            pairs = set(_pairs_read_in_turn(node_class))
        found |= {(node_id, *pair) for pair in pairs}
    assert found - TWO_THINGS.keys() == set(), _WHAT_TO_DO
    assert TWO_THINGS.keys() - found == set(), "These are no longer found: take them out of TWO_THINGS."


def test_no_help_text_speaks_of_an_older_name() -> None:
    older = re.compile(r"\bolder (name|switch|field)|\balias (of|for)\b|\bcompatib\w+ alias|backward-compatible|legacy alias", re.I)
    found = [
        f"{node_id}.{name}: {options['description']}"
        for node_id, node_class in shared_builtin_registry().all().items()
        for _section, name, _kind, options in declared_inputs(node_class)
        if older.search(str(options.get("description", "")))
    ]
    assert found == [], _WHAT_TO_DO
