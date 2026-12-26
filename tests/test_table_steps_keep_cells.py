"""A table step changes only what it was asked to change.

Every step that takes a table and hands on its rows or some of its columns runs
here on the same difficult cells and the same difficult files, as TSV and as
CSV. What it writes is held against the text that went in: a cell nobody asked
to change keeps its quotes, its zeros and its blanks. A new step of this kind
fails the last test until it stands on the list.

The steps that hand the table to datamash or to awk, sort and join run here
too, with those programs (tests/support/table_programs.py). For the csvtk
steps see tests/nodes/csvtk_family/test_rewritten_cells.py.
"""

from __future__ import annotations

import ast
import asyncio
import csv
import io
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.table_programs import TableStep

DIVIDERS = {"tsv": "\t", "csv": ","}
MARK = "\ufeff"
Table = list[list[str]]


@dataclass(frozen=True)
class Cell:
    """A cell as a TSV and as a CSV file hold it, and how each is written when a step has to write it anew."""

    tsv: str
    csv: str
    new_tsv: str | None = None
    new_csv: str | None = None
    # As a program is given it that knows no quotes, where that is not the text of the TSV file.
    bare: str | None = None

    def text(self, form: str) -> str:
        return str(getattr(self, form))

    def anew(self, form: str) -> str:
        new = getattr(self, f"new_{form}")
        return self.text(form) if new is None else str(new)


CELLS = {
    "a GTF attribute": Cell(
        'gene_id "A"; gene_name "B";', '"gene_id ""A""; gene_name ""B"";"', new_tsv='"gene_id ""A""; gene_name ""B"";"'
    ),
    "a comma": Cell("a,b", '"a,b"'),
    "a comma in quotes": Cell('"a,b"', '"a,b"', new_tsv="a,b", bare="a,b"),
    "a tab in quotes": Cell('"a\tb"', '"a\tb"', new_csv="a\tb"),
    "a line break in quotes": Cell('"a\nb"', '"a\nb"'),
    "quotes nobody needs": Cell('"plain"', '"plain"', "plain", "plain", "plain"),
    "NA in quotes": Cell('"NA"', '"NA"', "NA", "NA", "NA"),
    "a quote at the start": Cell('"""A"" b"', '"""A"" b"'),
    "a quote in the middle": Cell('5" pipe', '5" pipe', '"5"" pipe"', '"5"" pipe"'),
    **{
        text: Cell(text, text)
        for text in ("007", "1e5", "1.10", "0.1000", "12345678901234567890", "NA", "NaN", "None", "TRUE", "2024-03-01", "MARCH1", "1-Mar")
    },
    "nothing": Cell("", ""),
    "blanks around it": Cell(" a ", " a "),
    "umlauts": Cell("Müller ß", "Müller ß"),
}

# What can be difficult about a file.
MARKED = "a byte order mark"
WINDOWS = "Windows line ends"
OPEN_END = "no line end at the end"
COMMENTS = "comment lines above the table"
TWICE = "a column name that is there twice"
SHORT = "a row that is too short"
LONG = "a row that is too long"
FILES = (MARKED, WINDOWS, OPEN_END, COMMENTS, TWICE, SHORT, LONG)
COMMENT_LINES = "# made by hand\n#!genome-build X\n"

HEADER = ["id", "group", "cell", "value", "end"]
NOTES = [["id", "note"], ["r3", "@"], ["r2", "n"]]


def _table(cell: str) -> Table:
    """The difficult cell in the middle of a row and at the end of one, and a row whose last cell is empty."""
    return [list(HEADER), ["r3", "g1", cell, "3", cell], ["r1", "g2", "other", "10", ""], ["r2", "g1", cell, "2", "y"]]


def _columns(table: Table, *names: str) -> Table:
    return [[row[HEADER.index(name)] for name in names] for row in table]


def _with_notes(table: Table) -> Table:
    return [[*table[0], "note"], [*table[1], table[1][2]], [*table[2], ""], [*table[3], "n"]]


def _wide(table: Table) -> Table:
    _header, r3, r1, r2 = table
    return [["id", "end", "g1", "g2"], ["r3", r3[4], r3[2], ""], ["r1", r1[4], "", r1[2]], ["r2", r2[4], r2[2], ""]]


def _long(table: Table) -> Table:
    rows = [[row[0], row[2], name, row[HEADER.index(name)]] for row in table[1:] for name in ("value", "end")]
    return [["id", "cell", "variable", "value"], *rows]


def _side_by_side(table: Table) -> Table:
    """The table and the notes as Column join puts them together: in the order of the key, with a dot in empty cells."""
    header, r3, r1, r2 = table
    names = [header[0], *(f"a_{name}" for name in header[1:]), "b_note"]
    return [names, *([cell or "." for cell in row] for row in ([*r1, ""], [*r2, "n"], [*r3, r3[2]]))]


@dataclass(frozen=True)
class Case:
    """A step, its settings, and the tables it was asked for, in the text of the cells that went in."""

    step: str
    settings: dict[str, Any]
    asked: Callable[[Table], list[Table]]
    # Rows that are handed on whole keep their line ends too.
    whole: bool = False
    # The format of the output, where the settings leave no choice.
    form: str | None = None
    # The file is handed on line by line, in one or in many pieces, with nothing added behind its last line.
    exact: bool = False
    # The step writes a new table from the values it read.
    anew: bool = False
    # A program that knows no quotes gets the table, without those a cell does not need.
    bare: bool = False
    # What the step refuses with a sentence, and what it refuses in one format only.
    refuses: frozenset[str] = frozenset()
    refuses_tsv: frozenset[str] = frozenset()
    # What comes out changed all the same, and why.
    changes: dict[str, str] = field(default_factory=dict)

    @property
    def label(self) -> str:
        shown = ("sort_type", "mode", "keep", "split_mode", "operation", "op_name", "direction", "output_format")
        return " ".join([self.step, *(str(self.settings[key]) for key in shown if key in self.settings)])


STRICT = frozenset({COMMENTS, TWICE, SHORT, LONG})
DIVIDED = "a tab in quotes"
NO_PROGRAM_READS = frozenset({"a line break in quotes", COMMENTS, SHORT, LONG})
STRIPPED = "the step compares names of genes, which have no blanks around them"

CASES = [
    Case("sort_file", {"sort_column": "id"}, lambda t: [[t[0], t[2], t[3], t[1]]], True, refuses=frozenset({SHORT, LONG})),
    Case(
        "sort_file",
        {"sort_column": "value", "sort_type": "numeric", "ascending": False},
        lambda t: [[t[0], t[2], t[1], t[3]]],
        True,
        refuses=frozenset({SHORT, LONG}),
    ),
    Case("sample_subset", {"mode": "first_n", "n": 2}, lambda t: [t[:3]], True),
    Case("sample_subset", {"mode": "every_nth", "every_n": 2}, lambda t: [[t[0], t[2]]], True),
    Case("sample_subset", {"mode": "random", "n": 9}, lambda t: [t], True),
    Case(
        "sample_subset",
        {"mode": "stratified", "n": 9, "stratify_column": "group"},
        lambda t: [[t[0], t[1], t[3], t[2]]],
        True,
    ),
    Case(
        "filter_rows",
        {"column": "group", "operator": "equals", "value": "g1"},
        lambda t: [[t[0], t[1], t[3]]],
        True,
        refuses=STRICT - {COMMENTS},
    ),
    Case(
        "deduplicate",
        {"subset_columns": "group"},
        lambda t: [t[:3], [t[0], t[3]]],
        True,
        refuses=STRICT - {COMMENTS},
    ),
    *(
        Case(
            "split_file",
            {"split_mode": mode, setting: 2},
            lambda t: [t[:3], [t[0], t[3]]],
            True,
        )
        for mode, setting in (("by_line_count", "lines_per_chunk"), ("by_record_count", "records_per_chunk"))
    ),
    Case(
        "split_file",
        {"split_mode": "by_column_value", "split_column": "group"},
        lambda t: [[t[0], t[1], t[3]], [t[0], t[2]]],
        True,
    ),
    Case("split_file", {"split_mode": "by_file_size", "max_size_mb": 1e-9}, lambda t: [t], True, exact=True),
    Case("extract_columns", {"columns": "end,cell,id"}, lambda t: [_columns(t, "end", "cell", "id")], refuses=STRICT),
    Case(
        "set_fields",
        {"assignments": '{"value": "new"}'},
        lambda t: [[t[0], *([*row[:3], "new", row[4]] for row in t[1:])]],
        refuses=STRICT,
    ),
    Case("transpose_table", {}, lambda t: [[list(column) for column in zip(*t, strict=True)]], refuses=STRICT),
    Case(
        "join_tables",
        {"table_b": "@notes", "join_keys": "id", "how": "left"},
        lambda t: [_with_notes(t)],
        form="tsv",
        refuses=STRICT,
    ),
    Case(
        "merge_tables",
        {"table_b": "@notes", "join_key": "id", "join_type": "left"},
        lambda t: [_with_notes(t)],
        refuses=STRICT,
    ),
    Case(
        "aggregate",
        {
            "group_columns": "cell,end",
            "agg_column": "value",
            "agg_function": "sum",
            "agg_column_2": "cell",
            "agg_function_2": "first",
        },
        lambda t: [[["cell", "end", "sum_value", "first_cell"], *([row[2], row[4], row[3], row[2]] for row in t[1:])]],
        refuses=STRICT - {SHORT},
    ),
    Case(
        "aggregate_by_group",
        {"group_by": "cell", "operation": "count"},
        lambda t: [[["cell", "count_rows"], [t[1][2], "2"], [t[2][2], "1"]]],
        form="tsv",
        refuses=STRICT,
    ),
    Case(
        "normalize_data",
        {"id_columns": "id,group,cell,end", "method": "min_max", "axis": "rows"},
        lambda t: [
            [
                ["id", "group", "cell", "end", "value"],
                *([*row[:3], row[4], scaled] for row, scaled in zip(t[1:], ("0.125", "1", "0"), strict=True)),
            ]
        ],
        refuses=STRICT - {SHORT},
    ),
    Case(
        "pivot_table",
        {"operation": "pivot_wide", "index_columns": "id,end", "names_from": "group", "values_from": "cell"},
        lambda t: [_wide(t)],
        refuses=STRICT - {SHORT},
    ),
    Case(
        "pivot_table",
        {"operation": "pivot_table_agg", "index_columns": "cell,end", "names_from": "group", "values_from": "value"},
        lambda t: [
            [
                ["cell", "end", "g1", "g2"],
                [t[1][2], t[1][4], "3", ""],
                [t[2][2], t[2][4], "", "10"],
                [t[3][2], t[3][4], "2", ""],
            ]
        ],
        refuses=STRICT - {SHORT},
    ),
    Case(
        "pivot_table",
        {"operation": "melt_long", "id_columns": "id,cell", "value_columns": "value,end"},
        lambda t: [_long(t)],
        refuses=STRICT - {SHORT},
    ),
    Case(
        "reshape_table",
        {"direction": "long", "id_vars": "id,cell", "value_vars": "value,end"},
        lambda t: [_long(t)],
        refuses=STRICT - {SHORT},
    ),
    Case(
        "reshape_table",
        {"direction": "wide", "id_vars": "id,end", "names_from": "group", "values_from": "cell"},
        lambda t: [_wide(t)],
        refuses=STRICT - {SHORT},
    ),
    *(
        Case("format_converter", {"output_format": form}, lambda t: [t], form=form, refuses=STRICT)
        for form in ("tsv", "csv", "json", "jsonl")
    ),
    Case(
        "replace_text",
        {"search": "r1", "replace": "R1"},
        lambda t: [[*t[:2], ["R1", *t[2][1:]], t[3]]],
        True,
        exact=True,
    ),
    Case(
        "intersect_genes",
        {"input_column": "cell", "database": "@sets"},
        lambda t: [[["gene", "gene_set"], [t[1][2], "s1"]]],
        form="tsv",
        anew=True,
        refuses=frozenset({COMMENTS, TWICE}),
        changes={"nothing": "an empty cell names no gene", "blanks around it": STRIPPED},
    ),
    Case(
        "csv_to_json",
        {},
        lambda t: [t],
        form="json",
        refuses=frozenset({COMMENTS, TWICE, LONG}),
    ),
    *(
        Case(step, settings, asked, form="tsv", bare=True, refuses=NO_PROGRAM_READS, refuses_tsv=frozenset({DIVIDED}))
        for step, settings, asked in (
            (
                "datamash_ops",
                {"op_name": "count", "grouping": "2", "header_in": True, "need_sort": True, "print_full_line": True},
                lambda t: [[[*t[1], "2"], [*t[2], "1"]]],
            ),
            (
                "datamash_ops",
                {"op_name": "unique", "op_column": 3, "grouping": "1", "header_in": True},
                lambda t: [[[row[0], row[2]] for row in t[1:]]],
            ),
            ("datamash_reverse", {}, lambda t: [[row[::-1] for row in t]]),
            ("datamash_transpose", {}, lambda t: [[list(column) for column in zip(*t, strict=True)]]),
        )
    ),
    Case(
        "collection_column_join",
        {"input_tabular": "@notes", "has_header": 1},
        lambda t: [_side_by_side(t)],
        form="tsv",
        bare=True,
        refuses=NO_PROGRAM_READS | {DIVIDED},
    ),
]
# The steps that can be asked for the other table format.
BOTH_WAYS = [case for case in CASES if "output_type" in builtin_node_class(case.step).INPUT_TYPES()["optional"]]


class Refused(Exception):
    """The step stopped with a sentence."""


def _join(rows: Table, form: str, line_end: str = "\n") -> str:
    return "".join(DIVIDERS[form].join(row) + line_end for row in rows)


def _file(table: Table, form: str, problem: str | None) -> str:
    """The text of the file a step is given."""
    table = [list(row) for row in table]
    if problem == TWICE:
        for number, row in enumerate(table):
            row.append(f"d{number}" if number else "cell")
    elif problem == SHORT:
        table[2].pop()
    elif problem == LONG:
        table[2].append("more")
    text = _join(table, form, "\r\n" if problem == WINDOWS else "\n")
    if problem == OPEN_END:
        text = text[:-1]
    return {MARKED: MARK, COMMENTS: COMMENT_LINES}.get(problem or "", "") + text


async def _run(case: Case, form: str, table: Table, problem: str | None, folder: Path, **more: Any) -> list[bytes]:
    """The files the step writes for *table*."""
    folder.mkdir(parents=True)
    given = folder / f"t.{form}"
    given.write_bytes(_file(table, form, problem).encode())
    beside = {
        "@notes": [[table[1][2] if cell == "@" else cell for cell in row] for row in NOTES],
        "@sets": [["gene_set", "gene"], ["s1", table[1][2]], ["s2", "nobody"]],
    }
    settings = {**case.settings, **more}
    for key, value in settings.items():
        if value in beside:
            settings[key] = str(folder / f"{key}.{form}")
            Path(settings[key]).write_bytes(_join(beside[value], form).encode())
    node_class = builtin_node_class(case.step)
    first = next(iter(node_class.INPUT_TYPES()["required"]))
    if first == "table_a" or "table" in first or "file" in first or first == "input_genes":
        settings[first] = str(given)
    elif first == "input_tabular":
        both = {"a": str(given), "b": settings[first]}
        settings[first] = [{"element_identifier": name, "path": path} for name, path in both.items()]
    if "input_ext" in node_class.INPUT_TYPES()["optional"]:
        settings["input_ext"] = form
    context = TableStep(folder / "step")
    try:
        result = await node_class().run(context=context, **settings)
    except ValueError as exc:
        raise Refused(str(exc)) from exc
    written = Path(str(result[0]))
    files = sorted(written.iterdir()) if written.is_dir() else [Path(str(path)) for path in result]
    return [path.read_bytes() for path in files if path.is_file()]


def _value(text: str) -> str:
    return text if '"' not in text else next(csv.reader(io.StringIO(text, newline="")))[0]


async def found(case: Case, form: str, cell: Cell, folder: Path, problem: str | None = None, output: str | None = None) -> str:
    """What became of the table: "" when only what was asked for has changed, and what is wrong otherwise."""
    table = _table(cell.text(form))
    more = {"output_type": output.upper()} if output else {}
    out = case.form or output or form
    try:
        got = [part.decode() for part in await _run(case, form, table, problem, folder, **more)]
    except Refused as refusal:
        return f"refused: {refusal}"

    asked = case.asked(table)
    if problem == TWICE or problem in (SHORT, LONG) and case.whole:  # Rows are handed on as they are, whatever they hold.
        rows = [row.split(DIVIDERS[form]) for row in _file(table, form, problem).splitlines()]
        asked = case.asked([*rows])
    if out in ("json", "jsonl"):
        records = [json.loads(line) for line in got[0].splitlines()] if out == "jsonl" else json.loads(got[0])
        header, *rows = [[_value(text) for text in row] for row in asked[0]]
        wanted: Any = [dict(zip(header, row, strict=True)) for row in rows]
        return "" if records == wanted else f"changed: {records} is not {wanted}"
    if case.bare:
        bare = cell.tsv if cell.bare is None else cell.bare
        asked = [[[bare if text == cell.text(form) else text for text in row] for row in rows] for rows in asked]
    elif out != form or case.anew:
        asked = [[[cell.anew(out) if text == cell.text(form) else text for text in row] for row in rows] for rows in asked]
    kept = case.whole and out == form
    expected = [_join(rows, out, "\r\n" if problem == WINDOWS and kept else "\n") for rows in asked]
    if case.exact:
        got = ["".join(got)]
        if problem == OPEN_END and out == form:
            expected = [part.removesuffix("\n") for part in expected]
    got = got[: len(expected)] if case.step in ("intersect_genes", "csv_to_json") else got
    if problem == MARKED:
        # An overlap of two gene lists is another table, and a program would take the mark for a part of the first cell.
        # Every other output begins like the file does.
        if not (case.anew or case.bare) and not all(part.startswith(MARK) for part in got):
            return "changed: the byte order mark is lost"
        got = [part.removeprefix(MARK) for part in got]
    if problem == COMMENTS:
        expected = [COMMENT_LINES + part for part in expected]
    if got == expected:
        return ""
    if [part.replace("\r\n", "\n") for part in got] == [part.replace("\r\n", "\n") for part in expected]:
        return f"line ends: {got[0]!r}"
    return f"changed: {got} is not {expected}"


async def everything(case: Case, form: str, folder: Path, output: str | None = None) -> dict[str, str]:
    """What is not as it was asked, by the cell or the file it happened with."""
    runs = [found(case, form, cell, folder / f"c{number}", output=output) for number, cell in enumerate(CELLS.values())]
    for number, problem in enumerate(FILES):
        runs.append(found(case, form, CELLS["a GTF attribute"], folder / f"f{number}", problem, output))
    results = zip([*CELLS, *FILES], await asyncio.gather(*runs), strict=True)
    return {name: result for name, result in results if result}


def _as_named(case: Case, form: str) -> dict[str, str]:
    refused = case.refuses | (case.refuses_tsv if form == "tsv" else frozenset())
    return {**dict.fromkeys(refused, "refused"), **dict.fromkeys(case.changes, "changed")}


@pytest.mark.asyncio
@pytest.mark.parametrize("form", DIVIDERS)
@pytest.mark.parametrize("case", CASES, ids=lambda case: case.label)
async def test_only_what_was_asked_for_has_changed(case: Case, form: str, tmp_path: Path) -> None:
    results = await everything(case, form, tmp_path)

    assert {name: result.partition(":")[0] for name, result in results.items()} == _as_named(case, form), results


@pytest.mark.asyncio
@pytest.mark.parametrize(("form", "output"), [("tsv", "csv"), ("csv", "tsv")])
@pytest.mark.parametrize("case", BOTH_WAYS, ids=lambda case: case.label)
async def test_in_the_other_table_format_every_cell_has_the_same_value(
    case: Case, form: str, output: str, tmp_path: Path
) -> None:
    results = await everything(case, form, tmp_path, output)

    assert {name: result.partition(":")[0] for name, result in results.items()} == _as_named(case, form), results


# --- The list ----------------------------------------------------------------------------------------

OWN_RESULTS = "makes a table of its own results"
HANDS_ON = "hands the file on as it is"
NOT_SHIPPED = "runs a script of Galaxy that is not a part of BioNodulo"
# The steps with a table on both sides that are not on the list above, and why.
OTHERS = {
    **dict.fromkeys(
        ("Add_a_column1", "addName", "add_input_name_as_column", "column_order_header_sort", "column_remove_by_header"),
        NOT_SHIPPED,
    ),
    **dict.fromkeys(
        (
            "ai_data_extraction",
            "ai_variant_interpretation",
            "bedmethyl_feature_builder",
            "bp_seq_stats",
            "ensembl_vep",
            "m6a_validation_metrics",
            "mirna_seed_scanner",
            "ncbi_blast",
            "ncbi_blast_parse",
            "simple_predictor_score",
            "simple_predictor_train",
            "string_db",
        ),
        OWN_RESULTS,
    ),
    **dict.fromkeys(
        (
            "collect_files",
            "cwl_file_input",
            "input_file",
            "input_gff",
            "input_sample_sheet",
            "input_vcf",
            "validate_semantic_artifact",
        ),
        HANDS_ON,
    ),
    "compress_file": "packs the file as it is",
    "fine_tune_llm": "makes a model",
}
TABLES = {"FILE", "TSV", "CSV", "GTF", "GFF", "GFF3", "GFF_GTF", "BED", "VCF", "SAMPLE_SHEET"}


def _types(declared: Any) -> set[str]:
    return {name for part in (declared if isinstance(declared, (tuple, list)) else [declared]) for name in str(part).split(",")}


def _may_hand_on_a_table(node_class: Any) -> bool:
    """Whether a step takes and gives files that can be tables, and does it here or stands among the table steps.

    The type of a port does not tell more, so what is no table step stands in OTHERS.
    """
    among_them = node_class.CATEGORY == "data_transform"
    if node_class.REQUIRES_EXTERNAL_TOOLS and not among_them:
        return False
    inputs = node_class.INPUT_TYPES()
    taken = {name for part in ("required", "optional") for spec in inputs.get(part, {}).values() for name in _types(spec[0])}
    return bool(taken & (TABLES | {"TXT"} | ({"JSON"} if among_them else set()))) and bool(
        _types(node_class.RETURN_TYPES) & (TABLES | {"DIRECTORY"})
    )


def test_every_step_that_hands_on_a_table_is_on_the_list() -> None:
    found_steps = {name for name, node_class in shared_builtin_registry().all().items() if _may_hand_on_a_table(node_class)}
    listed = {case.step for case in CASES} - {"csv_to_json"}  # Its table becomes JSON, which no rule tells.

    assert found_steps - listed - set(OTHERS) == set(), "Put a new table step in CASES, or in OTHERS with the reason."
    assert listed <= found_steps and set(OTHERS) <= found_steps and not listed & set(OTHERS)


@pytest.mark.parametrize(
    ("category", "external", "takes", "gives", "found"),
    [
        ("utils", False, "FILE", "TSV", True),
        ("utils", False, "FASTQ,CSV", "DIRECTORY", True),
        ("data_transform", True, "TSV", "TSV", True),
        ("utils", False, "FASTA", "TSV", False),
        ("alignment", True, "TSV", "TSV", False),
    ],
)
def test_a_new_table_step_is_found(category: str, external: bool, takes: str, gives: str, found: bool) -> None:
    step = SimpleNamespace(
        CATEGORY=category,
        REQUIRES_EXTERNAL_TOOLS=external,
        INPUT_TYPES=lambda: {"required": {"table": (takes, {})}},
        RETURN_TYPES=(gives,),
    )

    assert _may_hand_on_a_table(step) is found


# --- The line ends of what a step writes ----------------------------------------------------------------

STEPS = Path(__file__).resolve().parents[1] / "bionodulo" / "nodes" / "builtin"
# Where every text a step writes has to say how its lines end. The other steps that write text are not held to it yet.
HELD_TO_LINE_ENDS = (
    "data_transform_family/*.py",
    "utility_file_format_family/*.py",
    "crispr_family/guide_rna_design.py",
    "llm_family/ai_data_extraction.py",
    "llm_family/ai_sequence_classification.py",
    "llm_family/ai_variant_interpretation.py",
    "llm_family/model_inference.py",
    "ncbi_family/blast_parse.py",
)


def _calls(source: str) -> list[tuple[str, ast.Call]]:
    calls = [node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.Call)]
    return [(str(getattr(call.func, "attr", getattr(call.func, "id", ""))), call) for call in calls]


def _writers_with_windows_line_ends(source: str) -> list[int]:
    """The lines on which csv.writer or csv.DictWriter is called without lineterminator: they write CR LF everywhere."""
    return [
        call.lineno
        for name, call in _calls(source)
        if name in ("writer", "DictWriter") and all(keyword.arg != "lineterminator" for keyword in call.keywords)
    ]


def _texts_with_the_line_ends_of_the_computer(source: str) -> list[int]:
    """The lines on which text is written without newline: it gets CR LF on Windows."""
    found_lines = []
    for name, call in _calls(source):
        words = [part.value for part in (*call.args, *(keyword.value for keyword in call.keywords)) if isinstance(part, ast.Constant)]
        writes = name == "open" and any(word in ("w", "wt", "a", "at", "x", "xt") for word in words)
        if (writes or name == "write_text") and all(keyword.arg != "newline" for keyword in call.keywords):
            found_lines.append(call.lineno)
    return found_lines


def test_no_step_writes_a_table_with_the_line_ends_of_windows() -> None:
    wrong = {path.relative_to(STEPS).as_posix(): _writers_with_windows_line_ends(path.read_text("utf-8")) for path in STEPS.rglob("*.py")}

    assert {path: lines for path, lines in wrong.items() if lines} == {}, 'Give the writer lineterminator="\\n".'


def test_the_table_steps_end_their_lines_the_same_way_on_every_computer() -> None:
    files = [path for pattern in HELD_TO_LINE_ENDS for path in STEPS.glob(pattern)]
    wrong = {path.relative_to(STEPS).as_posix(): _texts_with_the_line_ends_of_the_computer(path.read_text("utf-8")) for path in files}

    assert len(files) >= len(HELD_TO_LINE_ENDS)
    assert {path: lines for path, lines in wrong.items() if lines} == {}, 'Say newline="\\n", or "" for a csv writer.'


def test_a_writer_with_the_wrong_line_ends_is_found() -> None:
    source = (
        "csv.writer(handle)\ncsv.writer(handle, lineterminator='\\n')\nDictWriter(handle, fieldnames=[])\n"
        "path.write_text(text)\npath.write_text(text, newline='\\n')\npath.open('w')\nopen(path, 'rb')\nopen(path, mode='a')\n"
    )

    assert _writers_with_windows_line_ends(source) == [1, 3]
    assert _texts_with_the_line_ends_of_the_computer(source) == [4, 6, 8]
