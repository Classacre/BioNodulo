"""What a datamash step gives the program for a table that is not a plain one, and what it says about it."""

from __future__ import annotations

import random
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.posix_shell import posix_shell_program
from tests.support.builtin_registry import builtin_node_class
from tests.support.table_programs import TableStep

STEPS = ("datamash_ops", "datamash_reverse", "datamash_transpose")


async def _run(step: str, folder: Path, content: str | bytes, name: str = "t.tsv", **settings: Any) -> tuple[str, TableStep]:
    """What *step* writes for a file with *content*, and what ran."""
    given = folder / name
    given.write_bytes(content.encode() if isinstance(content, str) else content)
    context = TableStep(folder / "step")
    settings = {"input_ext": given.suffix[1:], **settings}
    (written,) = await builtin_node_class(step)().run(context=context, in_file=str(given), **settings)
    return Path(written).read_bytes().decode("utf-8", "surrogateescape"), context


@pytest.mark.asyncio
@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize(("form", "divider"), [("tsv", "\t"), ("csv", ",")])
async def test_a_plain_table_gets_to_datamash_as_it_is(step: str, form: str, divider: str, tmp_path: Path) -> None:
    table = "id\tn\ngenes\t007\nZoë\t1e5\n".replace("\t", divider)

    _text, context = await _run(step, tmp_path, table, f"t.{form}")

    asked = {"in_file": str(tmp_path / f"t.{form}"), "input_ext": form, "output": str(tmp_path / "step" / step)}
    assert context.commands == [builtin_node_class(step).render_command(asked)]
    assert context.said == []
    assert [path.name for path in (tmp_path / "step" / step).iterdir()] == ["out_file.tsv"]


@pytest.mark.asyncio
async def test_a_group_whose_name_has_quotes_in_some_rows_is_one_group(tmp_path: Path) -> None:
    table = 'group,n\r\n"a, b",1\r\n"c",2\r\nc,3\r\n"a, b",4\r\n'

    text, context = await _run(
        "datamash_ops", tmp_path, table, "t.csv", grouping="1", need_sort=True, header_in=True, op_name="sum", op_column=2
    )

    assert text == "a, b\t5\nc\t5\n"
    ((level, said),) = context.said
    assert level == "info"
    assert "a copy of t.csv without Windows line ends, quotes and commas between the columns." in said


@pytest.mark.asyncio
async def test_blank_lines_are_no_rows(tmp_path: Path) -> None:
    text, context = await _run("datamash_reverse", tmp_path, "\nid\tn\n\na\t1\n\n")

    assert text == "n\tid\n1\ta\n"
    assert "without blank lines." in context.said[0][1]


@pytest.mark.asyncio
async def test_a_table_in_another_encoding_and_a_very_long_cell_come_through(tmp_path: Path) -> None:
    latin = b"id\tname\r\n1\tM\xfcller\r\n"
    text, _context = await _run("datamash_reverse", tmp_path, latin)
    assert text.encode("utf-8", "surrogateescape") == b"name\tid\nM\xfcller\t1\n"

    given = tmp_path / "long.tsv"
    given.write_bytes(b'"id"\tsequence\n1\t' + b"ACGT" * 50_000 + b"\n")
    changed, _note = builtin_node_class("datamash_reverse")._with_table_for_datamash({"in_file": given}, tmp_path)
    assert Path(changed["in_file"]).read_bytes() == b"id\tsequence\n1\t" + b"ACGT" * 50_000 + b"\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize(
    ("name", "table", "said"),
    [
        ("t.tsv", 'id\tn\n1\t"a\tb"\n', r"t\.tsv: line 2, column 2: the cell `a\\tb` holds a tab"),
        ("t.tsv", 'id\tn\n1\t2\n"a\nb"\t1\n', r"t\.tsv: line 3, column 1: the cell `a\\nb` holds a line break"),
        ("t.tsv", "id\tn\n1\n", r"t\.tsv: line 2 has 1 cell and line 1 has 2, "),
        ("t.tsv", "n\tm\nr1\t1\t2\nr2\t3\t4\n", r"t\.tsv: line 2 has 3 cells and line 1 has 2, "),
        ("t.tsv", "\n# made by hand\nid\tn\n1\t2\n", r"t\.tsv: line 2 is a comment above the table, `# made by hand`, "),
        ("t.tsv", 'id\tn\n1\t"2\n2\t3\n', r"t\.tsv: Table row 2 has a cell that begins with a quote and is not closed"),
        ("t.tsv", 'id\n"a"\n\nb\n', r"t\.tsv: line 3 has 0 cells and line 1 has 1, "),
        ("t.csv", "id,n\n1,a\tb\n", r"t\.csv: line 2, column 2: the cell `a\\tb` holds a tab"),
        ("t.csv", 'id,n\n1,""\ta\n', r"t\.csv: line 2, column 2: the cell `\\ta` holds a tab"),
        ("t.csv", 'id,n\n1,"a,b"\n2,"a\tb"\n', r"t\.csv: line 3, column 2: the cell `a\\tb` holds a tab"),
    ],
)
async def test_the_step_stops_and_names_the_line(step: str, name: str, table: str, said: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=said):
        await _run(step, tmp_path, table, name)

    assert [path for path in (tmp_path / "step").rglob("*") if path.is_file()] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("form", [None, "tabular", "tsv"])
@pytest.mark.parametrize(
    "table",
    [
        pytest.param("id,n\na,1\n", id="plain"),
        pytest.param('\n"id","n"\n"a","1"\n', id="blank line and quotes"),
        pytest.param("\ufeffid,n\r\na,1\r\n", id="mark and Windows line ends"),
        pytest.param("id," + "x" * 200_000 + "\na,1\n", id="long cell"),
    ],
)
async def test_a_table_with_commas_that_is_said_to_have_tabs_stops_the_step(
    step: str, form: str | None, table: str, tmp_path: Path
) -> None:
    """Each line would be one cell: Reverse would give the table back as it was."""
    settings = {} if form is None else {"input_ext": form}
    given = tmp_path / "t.csv"
    given.write_bytes(table.encode())
    context = TableStep(tmp_path / "step")

    with pytest.raises(ValueError, match=rf"t\.csv has commas between its columns, but input_ext is {form or 'tabular'}, .* to csv$"):
        await builtin_node_class(step)().run(context=context, in_file=str(given), **settings)
    assert context.commands == []


@pytest.mark.parametrize(
    ("name", "table", "read"),
    [
        ("t.csv", "id\tn\na,b\t1\n", "id\tn\na,b\t1\n"),
        ("t.csv", "id\na\n", "id\na\n"),
        ("t.csv", '"a, b"\n"c"\n', "a, b\nc\n"),
        ("t.txt", "id,n\na,1\n", "id,n\na,1\n"),
    ],
)
def test_a_table_that_may_be_one_with_tabs_is_read_as_said(name: str, table: str, read: str, tmp_path: Path) -> None:
    given = tmp_path / name
    given.write_text(table, encoding="utf-8", newline="")
    changed, _note = builtin_node_class("datamash_reverse")._with_table_for_datamash({"in_file": str(given)}, tmp_path)
    assert Path(changed.get("in_file", given)).read_text(encoding="utf-8") == read


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("step", "name", "table_input"),
    [
        ("datamash_reverse", "_with_table_for_datamash", "in_file"),
        ("collection_column_join", "_with_tables_for_join", "input_tabular"),
    ],
)
async def test_a_large_table_is_not_read_on_the_event_loop(
    step: str, name: str, table_input: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def read(*_args: Any) -> Any:
        raise ValueError(f"read by {threading.current_thread() is threading.main_thread()}")

    monkeypatch.setattr(builtin_node_class(step), name, read)
    with pytest.raises(ValueError, match="read by False"):
        await builtin_node_class(step)().run(context=TableStep(tmp_path), **{table_input: "a.tsv,b.tsv"})


def _table(dice: random.Random) -> str:
    return "".join(f"{'x' * dice.choice([0, 1, 5, 20])}\t{number}\n" for number in range(dice.randint(1, 30)))


def test_no_chunk_of_a_large_table_is_empty(tmp_path: Path) -> None:
    """An empty chunk would be a column of empty cells in the result."""
    dice = random.Random(203)
    transpose = builtin_node_class("datamash_transpose")
    script = []
    for number in range(15):
        folder = tmp_path / str(number)
        folder.mkdir()
        (folder / "t.tsv").write_text(_table(dice), encoding="utf-8", newline="\n")
        inputs = {"in_file": str(folder / "t.tsv"), "large_file_mode": True, "chunk_count": dice.randint(2, 20), "output": "out"}
        changed, _note = transpose._with_table_for_datamash(inputs, folder)
        command = transpose.render_command({**inputs, **changed, "in_file": "t.tsv"})
        script.append(f"(cd {number} && {command.partition(' && ')[0]})")
    subprocess.run([posix_shell_program(), "-c", " && ".join(script)], cwd=tmp_path, check=True, timeout=120)

    chunks = list(tmp_path.rglob("split_input_*"))
    assert len(chunks) > 60
    assert [chunk for chunk in chunks if not chunk.stat().st_size] == []


def test_a_large_table_keeps_the_chunks_that_were_asked_for(tmp_path: Path) -> None:
    table = tmp_path / "t.tsv"
    table.write_text("a\t1\n" * 100, encoding="utf-8", newline="\n")
    transpose = builtin_node_class("datamash_transpose")

    for chunks, given in ((2, {}), (100, {}), (101, {"chunk_count": 100})):
        inputs = {"in_file": str(table), "large_file_mode": True, "chunk_count": chunks}
        assert transpose._with_table_for_datamash(inputs, tmp_path) == (given, "")


def test_a_datamash_step_can_be_the_first_step_that_is_loaded() -> None:
    """The app loads the module of a step when it is asked for, in any order."""
    load = "from bionodulo.nodes.registry import NodeRegistry; print(NodeRegistry.create_isolated().get('datamash_ops'))"

    ran = subprocess.run([sys.executable, "-c", load], capture_output=True, text=True, timeout=120)

    assert "DatamashOpsNode" in ran.stdout, ran.stderr


def test_the_text_of_the_table_input_says_what_is_refused() -> None:
    for step in STEPS:
        text = builtin_node_class(step).INPUT_TYPES()["required"]["in_file"][1]["description"]
        assert re.search("stops and names the line where a cell holds a tab or a line break, .* comment", text)
