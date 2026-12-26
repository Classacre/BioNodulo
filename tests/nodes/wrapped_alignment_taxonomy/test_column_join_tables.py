"""What Column join makes of tables that awk, sort and join do not read right as they stand."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.support.builtin_registry import builtin_node_class
from tests.support.table_programs import TableStep

NODE = builtin_node_class("collection_column_join")
NOTES = "id\tnote\nb\tn1\nc\tn2\n"


async def _join(folder: Path, *tables: str, names: tuple[str, ...] = (), **settings: Any) -> tuple[list[str], TableStep]:
    """The lines Column join writes for these tables, and what ran."""
    paths = []
    for number, table in enumerate(tables):
        path = folder / (names[number] if names else f"t{number + 1}.tsv")
        path.write_bytes(table.encode())
        paths.append(str(path))
    context = TableStep(folder / "step")
    settings = {"has_header": 1, "old_col_in_header": False, **settings}
    (written,) = await NODE().run(context=context, input_tabular=paths, **settings)
    return Path(written).read_bytes().decode().split("\n"), context


@pytest.mark.asyncio
async def test_plain_tables_get_to_the_script_as_they_are(tmp_path: Path) -> None:
    lines, context = await _join(tmp_path, "id\tn\na\t007\nb\t\n", NOTES)

    assert lines == ["id\tt1.tsv\tt2.tsv", "a\t007\t.", "b\t.\tn1", "c\t.\tn2", ""]
    asked = {"input_tabular": [str(tmp_path / "t1.tsv"), str(tmp_path / "t2.tsv")], "has_header": 1}
    output = str(tmp_path / "step" / "collection_column_join")
    assert context.commands == [NODE.render_command({**asked, "old_col_in_header": False, "output": output})]
    assert context.said == []


@pytest.mark.asyncio
@pytest.mark.parametrize("table", ["id\tn\nb\t1\n\n", "\nid\tn\nb\t1\n", '"id"\t"n"\n"b"\t"1"\n', "\ufeffid\tn\r\nb\t1\r\n"])
async def test_rows_meet_whatever_stands_around_the_cells(table: str, tmp_path: Path) -> None:
    """A blank line at the end took all columns of its table, and "b" did not meet b."""
    for first, second, expected in (
        (table, NOTES, ["id\tt1.tsv\tt2.tsv", "b\t1\tn1", "c\t.\tn2", ""]),
        (NOTES, table, ["id\tt1.tsv\tt2.tsv", "b\tn1\t1", "c\tn2\t.", ""]),
    ):
        lines, context = await _join(tmp_path, first, second)

        assert lines == expected
        assert [level for level, _said in context.said] == ["info"]


@pytest.mark.asyncio
async def test_a_file_called_csv_is_read_with_commas_and_keeps_its_name(tmp_path: Path) -> None:
    lines, context = await _join(tmp_path, 'id,n\nb,"x, y"\n', NOTES, names=("a.csv", "b.tsv"), old_col_in_header=True)
    assert lines == ["id\ta.csv_n\tb.tsv_note", "b\tx, y\tn1", "c\t.\tn2", ""]
    assert "a copy of a.csv without quotes and commas between the columns." in context.said[0][1]

    lines, context = await _join(tmp_path, "id\tn\nb\tx,y\n", NOTES, names=("a.csv", "b.tsv"))
    assert lines[1] == "b\tx,y\tn1"
    assert context.said == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("header", "column", "name"),
    [("gene id\tn", 1, "gene id"), ("my id\tgene", 2, "gene"), ("\tgene", 2, "gene"), ("GC%\tn", 1, "GC%"), ("a%sb\tn", 1, "a%sb")],
)
async def test_the_name_of_the_key_is_whole(header: str, column: int, name: str, tmp_path: Path) -> None:
    lines, _context = await _join(tmp_path, f"{header}\nx\ty\n", f"{header}\nx\ty\n", identifier_column=column)

    assert lines[0] == f"{name}\tt1.tsv\tt2.tsv"


@pytest.mark.asyncio
async def test_every_line_of_a_header_keeps_its_first_cell(tmp_path: Path) -> None:
    lines, _context = await _join(
        tmp_path, "id\tn\nkey\tmm\nb\t1\n", "id\tm\nkey\tkg\nb\t2\n", has_header=2, old_col_in_header=True
    )

    assert lines == ["id\tt1.tsv_n\tt2.tsv_m", "key\tt1.tsv_mm\tt2.tsv_kg", "b\t1\t2", ""]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("table", "settings", "said"),
    [
        ("# by hand\nid\tn\nb\t1\n", {}, r"t2\.tsv: line 1 is a comment above the table, `# by hand`"),
        ('id\tn\nb\t"1\t2"\n', {}, r"t2\.tsv: line 2, column 2: the cell `1\\t2` holds a tab"),
        ("id\tn\tm\nb\t1\t2\nc\t1\n", {}, r"t2\.tsv: line 3 has 2 cells and line 1 has 3"),
        ("id\tn\n\nb\t1\n", {"has_header": 2}, r"t2\.tsv: line 2 has 0 cells and line 1 has 2"),
        ("id\tn\n", {}, r"t2\.tsv has no row below its header"),
        ("", {"has_header": 0}, r"t2\.tsv has no row, "),
    ],
)
async def test_the_step_stops_and_names_the_table_and_the_line(
    table: str, settings: dict[str, Any], said: str, tmp_path: Path
) -> None:
    first = "id\tn\nmm\t1\nb\t1\n"
    with pytest.raises(ValueError, match=said):
        await _join(tmp_path, first, table, first, **settings)


def test_the_text_of_the_tables_says_what_is_refused() -> None:
    text = NODE.INPUT_TYPES()["required"]["input_tabular"][1]["description"]

    assert "stops and names the table and the line where a cell holds a tab or a line break" in text
    assert "lines of comment" in text and "a table without rows" in text
