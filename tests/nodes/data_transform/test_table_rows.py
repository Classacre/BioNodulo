"""Rows and cells keep the text they have in the file, and nothing is lost where that cannot be."""

from __future__ import annotations

import csv
import io
import json
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.builtin.data_transform_family.adapter import read_table, write_table
from bionodulo.nodes.builtin.data_transform_family.table_rows import cell_texts, read_rows, row_text
from tests.support.builtin_registry import builtin_node_class


async def _run(step: str, folder: Path, content: str | bytes, name: str = "t.tsv", **settings: Any) -> list[bytes]:
    """The files *step* writes for one file with *content*."""
    given = folder / name
    given.write_bytes(content.encode() if isinstance(content, str) else content)
    node_class = builtin_node_class(step)
    first = next(iter(node_class.INPUT_TYPES()["required"]))
    context = SimpleNamespace(node_dir=folder / "step", log=lambda *_: None)
    result = await node_class().run(context=context, **{first: str(given), **settings})
    written = Path(result[0])
    return [path.read_bytes() for path in (sorted(written.iterdir()) if written.is_dir() else [written])]


# --- The reader and the writer -----------------------------------------------------------------------


@pytest.mark.parametrize("delimiter", ["\t", ",", " "])
def test_the_text_of_every_cell_is_found_as_the_csv_module_reads_it(delimiter: str) -> None:
    dice = random.Random(193)
    several = 0
    for _ in range(20000):
        line = "".join(dice.choices(['"', delimiter, "a", " ", "\n", "\r\n"], [5, 4, 4, 1, 1, 1], k=dice.randint(1, 12)))
        lines = io.StringIO(line + "\n", newline="").readlines()
        expected = list(csv.reader(lines, delimiter=delimiter))
        try:
            rows = list(read_rows(lines, delimiter))
        except ValueError:
            continue
        assert [row.cells for row in rows] == expected
        assert "".join(row.text for row in rows) == line + "\n"
        for row in rows:
            texts = cell_texts(row, delimiter)
            assert texts == row.cells
            if row.cells:
                body = row.text.rstrip("\r\n")
                assert row_text(texts, delimiter).rstrip("\n") == (body or '""')
                several += len(row.cells) > 1 and '"' in body
                # Written anew, the values are the same in either format.
                for other in ("\t", ","):
                    anew = io.StringIO(row_text(row.cells, other), newline="")
                    assert next(csv.reader(anew, delimiter=other)) == row.cells
    assert several > 1000


def test_a_quote_that_is_not_closed_swallows_no_row() -> None:
    for lines in (['a\t"b\n', "c\td\n"], ['a\t"b\n', 'c\t"d\n', "e\tf\n"], ['a\t"b\n']):
        with pytest.raises(ValueError, match="Table row 1 has a cell that begins with a quote and is not closed by one"):
            list(read_rows(lines, "\t"))
        assert "".join(row.text for row in read_rows(lines, "\t", open_quotes=True)) == "".join(lines)


def test_a_table_of_one_column_keeps_its_empty_cells(tmp_path: Path) -> None:
    write_table(tmp_path / "one.tsv", ["a"], [{"a": "x"}, {"a": ""}, {"a": "y"}], "\t")

    assert [row["a"] for row in read_table(tmp_path / "one.tsv", "\t")[1]] == ["x", "", "y"]


# --- Rows handed on whole ----------------------------------------------------------------------------

GTF_TOP = "#!genome-build GRCh38.p14\n#!genome-version GRCh38\n"
GTF = [
    '2\thavana\tgene\t0100\t200\t.\t+\t.\tgene_id "ENSG2"; gene_name "B";\n',
    '1\thavana\tgene\t9\t1e3\t.\t-\t.\tgene_id "ENSG1"; note "a, b";\n',
    '1\thavana\texon\t1\t5\t.\t-\t0\tgene_id "ENSG1"; exon_number "1";\n',
]


@pytest.mark.asyncio
@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
async def test_a_gtf_file_is_sorted_line_by_line(tmp_path: Path, line_end: str) -> None:
    content = (GTF_TOP + "".join(GTF)).replace("\n", line_end)

    (got,) = await _run("sort_file", tmp_path, content, "genes.gtf", sort_column="0,3", has_header=False)

    assert got.decode() == (GTF_TOP + GTF[2] + GTF[1] + GTF[0]).replace("\n", line_end)


@pytest.mark.asyncio
async def test_a_row_that_was_last_gets_the_line_end_of_the_others(tmp_path: Path) -> None:
    (got,) = await _run("sort_file", tmp_path, "id\tv\r\nb\t2\r\na\t1", sort_column="id")

    assert got == b"id\tv\r\na\t1\r\nb\t2\r\n"


@pytest.mark.asyncio
async def test_a_header_that_begins_with_a_hash_is_no_comment(tmp_path: Path) -> None:
    content = "## made by hand\n#chrom\tstart\nchr2\t5\nchr1\t7\n"

    (got,) = await _run("sort_file", tmp_path, content, "peaks.bed", sort_column="#chrom")

    assert got.decode() == "## made by hand\n#chrom\tstart\nchr1\t7\nchr2\t5\n"


HEADER_SHORTER_THAN_ITS_ROWS = "#chrom\tstart\tend\nchr2\t5\t9\tb\nchr1\t1\t4\ta\nchr0\t2\t3\tc\n"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("step", "settings", "message"),
    [
        ("sort_file", {"sort_column": "0"}, "Delimited row 2 has 4 fields; expected 3"),
        ("filter_rows", {"column": "#chrom", "operator": "equals", "value": "chr1"}, "Table row 2 has 4 fields; expected 3"),
    ],
)
async def test_a_header_shorter_than_its_rows_is_no_comment(
    tmp_path: Path, step: str, settings: dict[str, Any], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        await _run(step, tmp_path, HEADER_SHORTER_THAN_ITS_ROWS, **settings)


@pytest.mark.asyncio
async def test_a_sample_takes_no_row_for_the_header_that_is_shorter(tmp_path: Path) -> None:
    got = await _run("sample_subset", tmp_path, HEADER_SHORTER_THAN_ITS_ROWS, mode="first_n", n=1)

    assert got == [b"#chrom\tstart\tend\nchr2\t5\t9\tb\n"]


@pytest.mark.asyncio
@pytest.mark.parametrize("comment", ["## by\thand", "#!by\thand", "# by\thand", "#by hand"])
async def test_a_comment_above_the_table_stays_there(tmp_path: Path, comment: str) -> None:
    table = f"{comment}\n#chrom\tstart\tend\nchr2\t5\t9\nchr1\t1\t4\n"

    got = await _run("sort_file", tmp_path, table, sort_column="0")

    assert got == [f"{comment}\n#chrom\tstart\tend\nchr1\t1\t4\nchr2\t5\t9\n".encode()]


@pytest.mark.asyncio
async def test_a_provenance_footer_is_no_row(tmp_path: Path) -> None:
    settings = {"column": "id", "operator": "is_not_empty", "value": ""}

    (got,) = await _run("filter_rows", tmp_path, "id\tv\na\t1\n<!-- empty join -->\n", **settings)

    assert got == b"id\tv\na\t1\n"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("step", "settings"),
    [
        ("sort_file", {"sort_column": "id"}),
        ("filter_rows", {"column": "id", "operator": "equals", "value": "a"}),
        ("sample_subset", {"mode": "first_n", "n": 1}),
        ("extract_columns", {"columns": "v"}),
        ("split_file", {"split_mode": "by_column_value", "split_column": "id"}),
        ("split_file", {"split_mode": "by_line_count", "output_type": "CSV"}),
    ],
)
async def test_rows_after_an_open_quote_are_not_lost_without_a_word(tmp_path: Path, step: str, settings: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="is not closed by one"):
        await _run(step, tmp_path, 'id\tv\na\t"x\nb\ty\n', **settings)


@pytest.mark.asyncio
async def test_a_sample_of_reads_ends_its_lines_like_the_file(tmp_path: Path) -> None:
    reads = b"@a\nAC\n+\nII\n@b\nGT\n+\nII\n"

    assert await _run("sample_subset", tmp_path, reads, "reads.fastq", mode="first_n", n=1) == [reads[:11]]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("settings", "expected"),
    [
        ({"search": "a", "replace": "b"}, b"x \r\nb \nb"),
        ({"search": r"\s+$", "replace": "", "use_regex": True}, b"xaa"),
        ({"search": " $", "replace": "!", "use_regex": True}, b"x!\r\na!\na"),
        ({"search": "a", "replace": "b", "affected_lines_only": True}, b"b \nb"),
    ],
)
async def test_replaced_text_keeps_the_line_ends(tmp_path: Path, settings: dict[str, Any], expected: bytes) -> None:
    assert await _run("replace_text", tmp_path, b"x \r\na \na", "a.txt", **settings) == [expected]


@pytest.mark.asyncio
async def test_a_line_end_that_is_the_replacement_stays_at_the_end_of_the_file(tmp_path: Path) -> None:
    got = await _run("replace_text", tmp_path, b"x\na;", "a.txt", search=";", replace=r"\n", use_regex=True)

    assert got == [b"x\na\n"]


# --- Split File --------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", ["by_line_count", "by_record_count", "by_file_size"])
@pytest.mark.parametrize("name", ["genes.tsv", "genes.gtf", "genes.txt", "genes"])
async def test_a_csv_file_has_no_tabs_whatever_the_file_was_called(tmp_path: Path, name: str, split_mode: str) -> None:
    got = await _run(
        "split_file", tmp_path, "#!top\n" + "".join(GTF), name, split_mode=split_mode, output_type="CSV", has_header=False
    )

    rows = list(csv.reader(io.StringIO(b"".join(got).decode(), newline="")))
    assert rows == [["#!top"], *(line.rstrip("\n").split("\t") for line in GTF)]


@pytest.mark.asyncio
async def test_chunks_in_another_format_keep_to_their_size_and_their_rows(tmp_path: Path) -> None:
    table = "".join(f'S{number}\t"two\nlines"\tx,{number}\n' for number in range(30))

    got = await _run("split_file", tmp_path, table, split_mode="by_file_size", max_size_mb=60 / 1024 / 1024, output_type="CSV")

    assert len(got) == 15 and all(len(part) <= 60 for part in got)
    assert b"".join(got).decode() == "".join(f'S{number},"two\nlines","x,{number}"\n' for number in range(30))


@pytest.mark.asyncio
async def test_bytes_that_are_no_table_stay_what_they_are_when_cut_for_csv(tmp_path: Path) -> None:
    content = b"\x00\x01\tBAM\xff\n\xfe\t\n"

    got = await _run("split_file", tmp_path, content, "reads.bam", split_mode="by_file_size", output_type="CSV")

    assert b"".join(got) == content


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "row"), [("scores.pep", ">S{}\t{}\n"), ("scores.faa", ">S{}\t{}\n"), ("scores.fastq", "@S{}\t{}\n")]
)
async def test_a_table_with_rows_that_begin_like_a_sequence_is_split_as_a_table(tmp_path: Path, name: str, row: str) -> None:
    header, *rows = ["# scores\nname\tscore\n", *(row.format(number, number) for number in range(4))]

    got = await _run("split_file", tmp_path, header + "".join(rows), name, split_mode="by_line_count", lines_per_chunk=2, has_header=False)
    assert [part.count(b"\n") for part in got] == [2, 2, 2]

    (tmp_path / "count").mkdir()
    got = await _run(
        "split_file", tmp_path / "count", header + "".join(rows), name, split_mode="by_record_count", records_per_chunk=1, has_header=False
    )
    assert len(got) == 6 and b"".join(got).decode() == header + "".join(rows)


# --- Cells of new rows -------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("number", ["12345678901234567890", "0.1000", "1.10", "007", "1e5", "-0"])
@pytest.mark.parametrize(("largest", "other"), [(True, "-9"), (False, "9e99")])
async def test_the_smallest_and_the_largest_number_are_handed_on_as_they_are(
    tmp_path: Path, number: str, largest: bool, other: str
) -> None:
    table = f"g\tn\tv\na\tx\t{other}\na\tx\t{number}\n"
    function = "max" if largest else "min"
    settings = {
        "aggregate": {"group_columns": "g", "agg_column": "v", "agg_function": function},
        "aggregate_by_group": {"group_by": "g", "value_column": "v", "operation": function},
        "pivot_table": {
            "operation": "pivot_table_agg", "index_columns": "g", "names_from": "n", "values_from": "v", "agg_func": function,
        },
    }
    for step, more in settings.items():
        (folder := tmp_path / step).mkdir()
        (got,) = await _run(step, folder, table, **more)
        assert got.decode().splitlines()[1] == f"a\t{number}"


@pytest.mark.asyncio
@pytest.mark.parametrize("function", ["min", "max", "median", "sum"])
async def test_a_nan_shows_in_the_result_wherever_it_stands(tmp_path: Path, function: str) -> None:
    for number, values in enumerate((["NaN", "1", "2"], ["1", "NaN", "2"], ["1", "2", "NaN"])):
        table = "g\tn\tv\n" + "".join(f"a\tx\t{value}\n" for value in values)
        (folder := tmp_path / str(number)).mkdir()
        (got,) = await _run("aggregate", folder, table, group_columns="g", agg_column="v", agg_function=function)
        assert got.decode().splitlines()[1] == "a\tnan"
        (got,) = await _run(
            "pivot_table", folder, table, operation="pivot_table_agg", index_columns="g", names_from="n", values_from="v", agg_func=function
        )
        assert got.decode().splitlines()[1] == "a\tnan"


@pytest.mark.asyncio
async def test_a_repeated_column_nobody_uses_disturbs_no_group(tmp_path: Path) -> None:
    (got,) = await _run("aggregate", tmp_path, "g\tx\tx\tv\na\t1\t2\t3\n", group_columns="g", agg_column="v", agg_function="sum")

    assert got == b"g\tsum_v\na\t3\n"


PIVOT = {"operation": "pivot_wide", "index_columns": "gene", "names_from": "sample", "values_from": "n"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("rows", "message"),
    [
        (["A\tS1\t10", "A\tS1\t12"], "Two values, '10' and '12', for column 'S1' of the row 'A'"),
        (["A\t\t10"], "The value '10' has no column to go to: 'sample' is empty in its row"),
        (["A\tgene\t10"], "Column 'sample' holds the name of an index column: gene"),
    ],
)
async def test_a_pivot_loses_no_value_without_a_word(tmp_path: Path, rows: list[str], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        await _run("pivot_table", tmp_path, "\n".join(["gene\tsample\tn", *rows]), **PIVOT)


@pytest.mark.asyncio
async def test_a_pivot_takes_the_same_value_twice_and_an_empty_one_without_a_name(tmp_path: Path) -> None:
    (got,) = await _run("pivot_table", tmp_path, "gene\tsample\tn\nA\tS1\t10\nA\tS1\t10\nB\t\t\n", **PIVOT)

    assert got == b"gene\tS1\nA\t10\nB\t\n"


@pytest.mark.asyncio
async def test_a_cell_that_becomes_a_column_name_keeps_its_text(tmp_path: Path) -> None:
    content = 'id\tn\tv\nr1\tgene_id "A";\t1\nr1\t"q"\t2\n'

    (got,) = await _run("pivot_table", tmp_path, content, operation="pivot_wide", index_columns="id", names_from="n", values_from="v")
    assert got.decode() == 'id\tgene_id "A";\t"q"\nr1\t1\t2\n'
    (got,) = await _run("transpose_table", tmp_path, content, id_column="n")
    assert got.decode() == 'n\tgene_id "A";\t"q"\nid\tr1\tr1\nv\t1\t2\n'


@pytest.mark.asyncio
async def test_set_fields_copies_a_cell_and_writes_a_number_as_it_was_typed(tmp_path: Path) -> None:
    assignments = '{"copy": "{a}", "part": "{a} b", "x": 1.10, "y": 1.0, "z": 12345678901234567890, "w": 1e5}'

    (got,) = await _run("set_fields", tmp_path, 'a\nid "A";\n', assignments=assignments)

    assert got.decode() == 'a\tcopy\tpart\tx\ty\tz\tw\nid "A";\tid "A";\t"id ""A""; b"\t1.10\t1.0\t12345678901234567890\t1e5\n'


@pytest.mark.asyncio
async def test_a_number_from_json_stands_in_the_table_as_it_stood_there(tmp_path: Path) -> None:
    records = '[{"a": 1.10, "b": 12345678901234567890, "c": 1e5, "d": NaN, "e": null, "f": "007"}]'

    (got,) = await _run("format_converter", tmp_path, records, "t.json", output_format="tsv")
    assert got == b"a\tb\tc\td\te\tf\n1.10\t12345678901234567890\t1e5\tNaN\t\t007\n"

    (got,) = await _run("format_converter", tmp_path, "{" + '"a": 1.10' + "}\n", "t.jsonl", output_format="json")
    assert json.loads(got) == [{"a": 1.1}]


@pytest.mark.asyncio
async def test_tables_join_on_the_value_of_a_key_and_keep_the_text_of_their_cells(tmp_path: Path) -> None:
    other = tmp_path / "other.csv"
    other.write_bytes('\ufeff"id","note"\r\n"r1","a ""b"""\r\n'.encode())

    for step, keys in (("join_tables", {"join_keys": "id"}), ("merge_tables", {"join_key": "id"})):
        (got,) = await _run(step, tmp_path, 'id\t"v"\nr1\t"007"\n', table_b=str(other), **keys)
        assert got.decode() == 'id\t"v"\tnote\nr1\t"007"\t"a ""b"""\n'


# --- Gene lists and typed tables ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_first_gene_of_a_list_with_a_byte_order_mark_is_found(tmp_path: Path) -> None:
    sets = tmp_path / "sets.json"
    sets.write_text('{"repair": ["TP53", "BRCA1"]}', encoding="utf-8-sig")

    (got,) = await _run("intersect_genes", tmp_path, "\ufeffTP53\nBRCA1\n", "genes.txt", database=str(sets))

    assert got == b"gene\tgene_set\nTP53\trepair\nBRCA1\trepair\n"


@pytest.mark.asyncio
async def test_a_typed_table_has_plain_line_ends(tmp_path: Path) -> None:
    settings = {"x_column": "x", "x_values": "007,1.10", "y_column": "y", "y_values": 'NA,"a,b"'}

    (path,) = await builtin_node_class("r_dataframe_builder")().run(context=SimpleNamespace(node_dir=tmp_path), **settings)

    assert Path(path).read_bytes() == b'x,y\n007,NA\n1.10,"a,b"\n'
