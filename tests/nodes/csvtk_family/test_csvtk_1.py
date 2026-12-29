"""What the command cases of the csvtk nodes cannot show: accepted inputs, texts and cache versions.

The behaviour of csvtk was read in its sources at v0.31.0, commit 4818152b6fb38954203ec1a570836949dea84091.
"""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.builtin.csvtk_family.convert import CsvtkConvertNode
from bionodulo.nodes.builtin.csvtk_family.csvtk_cat import CsvtkCatNode
from bionodulo.nodes.builtin.csvtk_family.csvtk_filter import CsvtkFilterNode
from bionodulo.nodes.builtin.csvtk_family.csvtk_fix_quotes import CsvtkFixQuotesNode
from bionodulo.nodes.builtin.csvtk_family.csvtk_fmtdate import CsvtkFmtdateNode
from bionodulo.nodes.builtin.csvtk_family.csvtk_mutate import CsvtkMutateNode
from bionodulo.nodes.builtin.csvtk_family.cut import CsvtkCutNode
from bionodulo.nodes.builtin.csvtk_family.headers import CsvtkHeadersNode


def _table(folder: Path, name: str, text: str) -> str:
    path = folder / name
    if name.endswith(".gz"):
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write(text)
    else:
        path.write_text(text, encoding="utf-8", newline="\n")
    return str(path)


@pytest.mark.parametrize(("name", "text", "refused"), [
    ("a.csv", "a,b\n1,2\n", True),
    ("a.csv.gz", "a,b\n1,2\n", True),
    ("a.csv", "# made by hand, with a comma\na,b\n", True),
    ("a.csv", "a\tb\n1\t2\n", False),
    ("a.csv", "only one column\n1\n", False),
    ("a.tsv", "a,b\n", False),
])
def test_only_a_csv_file_separated_by_commas_is_refused_with_tabs(
    tmp_path: Path, name: str, text: str, refused: bool
) -> None:
    table = _table(tmp_path, name, text)
    for node, more in ((CsvtkConvertNode, {"to": "markdown"}), (CsvtkHeadersNode, {})):
        assert (node.VALIDATE_INPUTS({"table": table, **more}) is not True) is refused
        assert node.VALIDATE_INPUTS({"table": table, "delimiter": "comma", **more}) is True


@pytest.mark.parametrize(("header", "columns", "accepted"), [
    ("gene\tcount", "Gene,COUNT", True),
    ("Gene\tcount", "count", True),
    ("Gene\tcount", "1,2", True),
    ("Gene\tcount", "1-2", True),
    ("gene\tcount", "-Count", True),
    ("Gene\tcount", "-gene", True),
    ("Gene\tcount", "gene", False),
    ("Gene\tcount", "-count", False),
])
def test_ignore_case_is_refused_only_where_csvtk_would_lose_a_column(
    tmp_path: Path, header: str, columns: str, accepted: bool
) -> None:
    table = _table(tmp_path, "a.tsv", f"{header}\nx\t1\n")
    inputs: dict[str, Any] = {"table": table, "columns": columns, "ignore_case": True, "allow_missing_col": True}
    assert (CsvtkCutNode.VALIDATE_INPUTS(inputs) is True) is accepted
    assert CsvtkCutNode.VALIDATE_INPUTS({**inputs, "ignore_case": False}) is True


def test_a_table_that_is_not_there_yet_is_left_to_csvtk() -> None:
    assert CsvtkCutNode.VALIDATE_INPUTS({"table": "/no/such.tsv", "columns": "gene", "ignore_case": True}) is True
    assert CsvtkConvertNode.VALIDATE_INPUTS({"table": "/no/such.csv", "to": "tab"}) is True


def test_tab_input_of_cut_is_rendered_as_before() -> None:
    assert CsvtkCutNode.render_command({"table": "a.tsv", "columns": "a"}) == ["csvtk", "cut", "-t", "-T", "-f", "a", "a.tsv"]


@pytest.mark.parametrize(("node", "version"), [
    (CsvtkCutNode, "0.31.0-tsv"),
    (CsvtkCatNode, "0.31.0-lines"),
    (CsvtkConvertNode, "0.31.0-unique-names"),
    (CsvtkHeadersNode, "0.31.0-delimiter"),
])
def test_a_changed_result_is_not_replayed(node: Any, version: str) -> None:
    assert node.CACHE_VERSION == version


@pytest.mark.parametrize(("node", "name", "words"), [
    (CsvtkFilterNode, "any", "comes before the first cell that meets the condition"),
    (CsvtkFmtdateNode, "keep_unparsed", "without this it is emptied"),
    (CsvtkMutateNode, "fields", "the one column"),
    (CsvtkMutateNode, "remove", "one place too far right"),
    (CsvtkCutNode, "ignore_case", "does not lower-case the header"),
    (CsvtkFixQuotesNode, "comment_char", "copy as it is"),
    (CsvtkFixQuotesNode, "table", "are copied as they are"),
])
def test_the_text_says_what_csvtk_does(node: Any, name: str, words: str) -> None:
    types = node.INPUT_TYPES()
    spec = {**types["required"], **types["optional"]}[name]
    assert words in spec[1]["description"]
