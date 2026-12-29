"""What the csvtk steps say about the cells that csvtk writes otherwise than they stood in the table.

``fixtures/csvtk_cells.json`` holds single cells and what csvtk 0.31.0 itself made of each, as TSV and as CSV: written
by ``head`` (as by every command that hands on cells), ``del-quotes``, ``fix-quotes`` and ``csv2json``; null where the
program stopped.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.builtin.csvtk_family import _rewritten_cells as cells

DELIMITERS = {"tsv": "\t", "csv": ","}
RECORDED = [
    (form, entry)
    for form, entries in json.loads((Path(__file__).parent / "fixtures" / "csvtk_cells.json").read_text("utf-8")).items()
    for entry in entries
]


def _table(folder: Path, text: str, name: str = "t.tsv") -> Path:
    path = folder / name
    path.write_bytes(text.encode())
    return path


def _with_cell(folder: Path, form: str, cell: str) -> Path:
    d = DELIMITERS[form]
    return _table(folder, f"id{d}cell{d}end\n1{d}{cell}{d}z\n", f"t.{form}")


def _value(cell: str, form: str) -> str:
    return str(next(csv.reader(io.StringIO(f"{cell}{DELIMITERS[form]}", newline=""), delimiter=DELIMITERS[form]))[0])


def _of(command: str) -> list[Any]:
    return [
        pytest.param(form, entry["cell"], entry[command], id=f"{form} {entry['cell']!a}")
        for form, entry in RECORDED
        if entry[command] is not None
    ]


@pytest.mark.parametrize(("form", "cell", "written"), _of("head"))
def test_every_cell_that_csvtk_writes_otherwise_is_named(tmp_path: Path, form: str, cell: str, written: str) -> None:
    note = cells.quotes_written_anew(_with_cell(tmp_path, form, cell), DELIMITERS[form], "#")

    assert cells.as_csvtk_writes(_value(cell, form), DELIMITERS[form]) == written
    if cell == written:
        assert note is None
    else:
        assert note is not None and f"`{cell}` in row 2, column 'cell' becomes `{written}`" in note


@pytest.mark.parametrize(("form", "cell", "written"), _of("fix-quotes"))
def test_a_cell_that_fix_quotes_makes_worse_is_named(tmp_path: Path, form: str, cell: str, written: str) -> None:
    note = cells.quotes_doubled_again(_with_cell(tmp_path, form, cell), DELIMITERS[form], "#")

    broken_before = '"' in cell and not cell.startswith('"')
    assert (note is not None) is (not broken_before and _value(cell, form) != _value(written, form))


@pytest.mark.parametrize(("form", "cell", "written"), _of("del-quotes"))
def test_del_quotes_stops_where_nobody_can_read_the_cell_back(tmp_path: Path, form: str, cell: str, written: str) -> None:
    value = _value(cell, form)
    # Where the delimiter is in it, the cell keeps its quotes; otherwise its text is the value.
    readable = _value(written, form) == value if DELIMITERS[form] in value else written == value and "\n" not in value
    table = _with_cell(tmp_path, form, cell)

    if readable:
        cells.refuse_a_cell_that_needs_its_quotes(table, DELIMITERS[form], "#")
    else:
        with pytest.raises(RuntimeError, match="in row 2, column 'cell' holds"):
            cells.refuse_a_cell_that_needs_its_quotes(table, DELIMITERS[form], "#")


@pytest.mark.parametrize(("form", "cell", "written"), _of("csv2json"))
def test_a_cell_that_is_no_text_in_the_json_is_named(tmp_path: Path, form: str, cell: str, written: str) -> None:
    table = _with_cell(tmp_path, form, cell)
    made = tmp_path / "converted.json"
    made.write_bytes(f'[{{"id":"1","cell":{written},"end":"z"}}]\n'.encode())
    try:
        read = json.loads(made.read_bytes())[0]["cell"]
    except json.JSONDecodeError:
        with pytest.raises(RuntimeError, match="nobody can read the file"):
            cells.refuse_json_nobody_can_read(made)
        return
    cells.refuse_json_nobody_can_read(made)

    note = cells.words_that_json_has_another_way(table, DELIMITERS[form], "#")
    if isinstance(read, str) or not _value(cell, form):
        assert note is None
    else:
        assert note is not None and f"`{cell}` in row 2, column 'cell' is {json.dumps(read)} " in note


@pytest.mark.parametrize(
    ("text", "place"),
    [
        ('\ufeff"id"\tcell\n', "row 1, column 'id'"),
        ('# "a"\n\nid\tcell\r\n1\t\r\n2\t"b"\r\n', "row 3, column 'cell'"),
        ('id\tcell\n1\t"b"', "row 2, column 'cell'"),
        ('id\tcell\n"x\ny"\t"b"\n', "row 2, column 'cell'"),
        ('id\n1\t"b"\n', "row 2, column '2'"),
        ('id\tcell\n1\t"b, ""c"" \tx"\n', None),
        ('id\tcell\n1\t"x\t""b""\ty"\n', None),
        ("", None),
    ],
)
def test_the_first_such_cell_of_a_file_is_found(tmp_path: Path, text: str, place: str | None) -> None:
    note = cells.quotes_written_anew(_table(tmp_path, text), "\t", "#")

    assert (note is None) if place is None else (note is not None and f"in {place} becomes" in note)


def test_a_cell_far_down_and_a_long_one_are_found(tmp_path: Path) -> None:
    text = "id\tcell\n" + "".join(f'{number}\t"needs, ""them"""\n' for number in range(60_000))
    table = _table(tmp_path, text + '"' + "A" * 200_000 + '"\tx\n')

    note = cells.quotes_written_anew(table, "\t", "#")

    assert note is not None and "in row 60002, column 'id'" in note and len(note) < 500


def _run(registry: Any, step: str, tmp_path: Path, written: str = "id\tcell\n", **inputs: Any) -> list[tuple[str, str]]:
    """Run the step, with a stand-in for csvtk that writes *written*. Returns the lines of its log."""
    said: list[tuple[str, str]] = []

    async def run_command(command: list[str], stdout_path: Path | None = None, **_: Any) -> dict[str, Any]:
        flag = next((flag for flag in ("--out-file", "-o") if flag in command), None)
        target = Path(command[command.index(flag) + 1]) if flag else Path(str(stdout_path))
        target.write_text(written, encoding="utf-8", newline="\n")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    context = SimpleNamespace(
        node_dir=tmp_path / "step", run_command=run_command, log=lambda level, message: said.append((level, message))
    )
    asyncio.run(registry.get(step)().run(context=context, **inputs))
    return said


def test_a_step_says_it_in_its_log(builtin_registry: Any, tmp_path: Path) -> None:
    table = _table(tmp_path, 'id\tcell\nr1\t"NA"\n')

    ((level, message),) = _run(builtin_registry, "csvtk_sort", tmp_path, table=str(table))

    assert level == "warn"
    assert "`\"NA\"` in row 2, column 'cell' becomes `NA`" in message


def test_a_step_says_nothing_about_a_table_that_stays_as_it_is(builtin_registry: Any, tmp_path: Path) -> None:
    table = _table(tmp_path, 'id\tcell\nr1\t"x ""y"""\nr2\tNA\n')

    assert _run(builtin_registry, "csvtk_sort", tmp_path, table=str(table)) == []


def test_of_several_tables_the_log_names_the_one(builtin_registry: Any, tmp_path: Path) -> None:
    plain = _table(tmp_path, "id\tcell\n", "plain.tsv")
    quoted = _table(tmp_path, 'id\tcell\n"r1"\tx\n', "quoted.tsv")

    ((_level, message),) = _run(builtin_registry, "csvtk_concat", tmp_path, table=[str(plain), str(quoted)])

    assert message.startswith("quoted.tsv: csvtk puts quotes")


@pytest.mark.parametrize("step", ["csvtk_cut", "csvtk_freq", "csvtk_fold", "csvtk_inter"])
def test_a_column_that_is_not_handed_on_is_not_spoken_of(builtin_registry: Any, tmp_path: Path, step: str) -> None:
    table = _table(tmp_path, 'id\tcell\nr1\t"NA"\n')
    inputs = {
        "csvtk_cut": {"columns": "id"},
        "csvtk_fold": {"vfield": "id"},
        "csvtk_inter": {"table": [str(table), str(table)]},
    }.get(step, {})

    assert _run(builtin_registry, step, tmp_path, "id\tfrequency\nr1\t1\n", **{"table": str(table), **inputs}) == []
    assert len(_run(builtin_registry, step, tmp_path, "id\tcell\nr1\tNA\n", **{"table": str(table), **inputs})) >= 1


def test_the_tables_are_read_off_the_event_loop(
    builtin_registry: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    threads: list[int] = []
    step = builtin_registry.get("csvtk_sort")
    monkeypatch.setattr(step, "changed_cells", classmethod(lambda *_: threads.append(threading.get_ident())))
    _run(builtin_registry, "csvtk_sort", tmp_path, table=str(_table(tmp_path, "id\n1\n")))

    # asyncio.run keeps the event loop on the thread of this test.
    assert len(threads) == 1 and threads[0] != threading.get_ident()


def test_another_comment_character_and_a_packed_table_are_read(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "t.tsv.gz"
    table.write_bytes(gzip.compress(b'$ "a"\n#id\tcell\nr1\t"NA"\n'))

    ((_level, message),) = _run(builtin_registry, "csvtk_sort", tmp_path, table=str(table), comment_char="$")

    assert "in row 2, column 'cell'" in message


def test_a_table_that_cannot_be_read_again_fails_no_step(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "t.tsv.zst"
    table.write_bytes(b"\x28\xb5\x2f\xfd and more")

    ((_level, message),) = _run(builtin_registry, "csvtk_sort", tmp_path, table=str(table))

    assert "could not be read again" in message


def test_del_quotes_ends_the_step_when_a_row_falls_apart(builtin_registry: Any, tmp_path: Path) -> None:
    table = _table(tmp_path, 'id\tcell\nr1\t"a\nb"\n')

    with pytest.raises(RuntimeError, match="holds a line break"):
        _run(builtin_registry, "csvtk_del_quotes", tmp_path, table=str(table))


def test_fix_quotes_warns_about_a_table_that_needs_no_fixing(builtin_registry: Any, tmp_path: Path) -> None:
    table = _table(tmp_path, '# "x ""y"""\nid\tcell\nr1\t"x ""y"""\n')

    ((_level, message),) = _run(builtin_registry, "csvtk_fix_quotes", tmp_path, table=str(table))

    assert "in line 3 were doubled already" in message


@pytest.mark.parametrize(
    ("to", "form", "written", "speaks"),
    [
        ("tab", "tsv", "id\tcell\nr1\tNA\n", "becomes `NA`"),
        ("tab", "csv", "id\tcell\nr1\tNA\n", None),
        ("comma", "tsv", "id,cell\nr1,NA\n", None),
        ("json", "tsv", '[{"id":"r1","cell":null}]\n', "is null and no text"),
        ("markdown", "tsv", "|id|cell|\n", None),
    ],
)
def test_convert_speaks_of_quotes_only_in_the_same_format(
    builtin_registry: Any, tmp_path: Path, to: str, form: str, written: str, speaks: str | None
) -> None:
    table = _table(tmp_path, f'id{DELIMITERS[form]}cell\nr1{DELIMITERS[form]}"NA"\n', f"t.{form}")
    mode = {"tsv": "tab", "csv": "comma"}[form]

    said = _run(builtin_registry, "csvtk_convert", tmp_path, written, table=str(table), to=to, delimiter=mode)

    assert (said == []) if speaks is None else speaks in said[0][1]


def test_json_with_a_tab_in_a_text_ends_the_step(builtin_registry: Any, tmp_path: Path) -> None:
    table = _table(tmp_path, 'id\tcell\nr1\t"a\tb"\n')

    with pytest.raises(RuntimeError, match="nobody can read the file"):
        _run(builtin_registry, "csvtk_convert", tmp_path, '[{"id":"r1","cell":"a\tb"}]\n', table=str(table), to="json")


# The commands that write no cell of their table anew, and why.
NO_CELLS = {
    "csvtk_cat": "copies the file",
    "csvtk_dim": "counts",
    "csvtk_headers": "prints the names of the columns",
    "csvtk_ncol": "counts",
    "csvtk_nrow": "counts",
    "csvtk_plot": "draws",
    "csvtk_pretty": "lays the table out for reading",
    "csvtk_space2tab": "takes quotes for text",
    "csvtk_splitxlsx": "reads and writes a workbook",
    "csvtk_stats": "calculates; its text says what happens to the first and the last cell",
    "csvtk_xlsx2csv": "reads a workbook",
}
# These speak of quotes in their own words.
OWN_WORDS = {"csvtk_del_quotes", "csvtk_fix_quotes"}


def test_every_step_that_hands_on_cells_says_what_becomes_of_the_quotes(builtin_registry: Any) -> None:
    steps = {name: node for name, node in builtin_registry.all().items() if node.CATEGORY == "csvtk"}

    assert {name for name, node in steps.items() if not node.HANDS_ON_CELLS} == set(NO_CELLS)
    silent = [
        name
        for name, node in steps.items()
        if name not in (NO_CELLS.keys() - {"csvtk_stats"}) | OWN_WORDS
        and "writes the quotes of a table anew" not in node.INPUT_TYPES()["required"]["table"][1]["description"]
    ]
    assert silent == []
