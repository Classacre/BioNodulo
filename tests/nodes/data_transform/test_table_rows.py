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
from bionodulo.nodes.builtin.data_transform_family.table_rows import cell_texts, read_rows, row_text, table_for_program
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


@pytest.mark.parametrize("delimiter", ["\t", ","])
@pytest.mark.parametrize("takes", ["\t", ",\t"])
def test_a_program_that_divides_every_line_finds_the_same_cells(delimiter: str, takes: str, tmp_path: Path) -> None:
    dice = random.Random(203)
    given, copies = 0, 0
    path = tmp_path / "t.txt"
    signs = [delimiter, "a", '"', '""', "\n", "\r\n", "\t", ",", " ", "#", "\r"]
    for _ in range(500):
        text = "".join(dice.choices(signs, [6, 6, 2, 1, 3, 1, 1, 1, 1, 1, 0.2], k=dice.randint(1, 14)))
        path.write_bytes((dice.choice(["", "", "", "\ufeff"]) + text).encode())
        try:
            table = table_for_program(path, delimiter, tmp_path / "copy" / "t.tsv", program="it", takes=takes)
        except ValueError as exc:
            assert "line " in str(exc) or "Table row " in str(exc)
            continue
        given += table.path == path
        copies += table.path != path
        assert table.delimiter in takes and bool(table.note) is (table.path != path)

        asked = [row for row in csv.reader(io.StringIO(text, newline=""), delimiter=delimiter) if row]
        if not asked:
            continue
        lines = table.path.read_bytes().decode().removesuffix("\n").split("\n")
        # The program hands on the text of a cell, and who reads its result knows quotes again.
        found = [[next(csv.reader([f"{cell}\t"], delimiter="\t"))[0] for cell in line.split(table.delimiter)] for line in lines]
        assert found == asked, text

    assert copies > 30 and (given > 30 or delimiter not in takes)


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


GFF3 = [
    "chr2\tx\tgene\t9\t20\t.\t+\t.\tID=b\n",
    "chr2\tx\tmRNA\t9\t20\t.\t+\t.\tID=b1;Parent=b\n",
    "###\n",
    "chr1\tx\tgene\t100\t200\t.\t+\t.\tID=a\n",
    "###\n",
    "chr1\tx\tgene\t1\t5\t.\t-\t.\tID=c\n",
    "###\n",
]


@pytest.mark.asyncio
@pytest.mark.parametrize("top", ["", "##gff-version 3\n##sequence-region chr1 1 900\n"])
async def test_a_gff3_file_is_sorted_with_one_break_below_its_rows(tmp_path: Path, top: str) -> None:
    (written,) = await _run(
        "sort_file", tmp_path, top + "".join(GFF3), "a.gff3", sort_column="3", sort_type="numeric", has_header=False
    )

    assert written.decode() == top + GFF3[5] + GFF3[0] + GFF3[1] + GFF3[3] + "###\n"


@pytest.mark.asyncio
async def test_rows_that_stay_in_their_order_keep_the_breaks_that_close_them(tmp_path: Path) -> None:
    given = "seqid\tkind\n" + "a\t1\na\t2\n###\nb\t3\n###\n###\na\t4\n###\n"

    async def kept(value: str) -> str:
        (written,) = await _run("filter_rows", tmp_path, given, column="seqid", operator="not_equals", value=value)
        return written.decode()

    assert await kept("z") == given
    assert await kept("b") == "seqid\tkind\na\t1\na\t2\n###\na\t4\n###\n"


@pytest.mark.asyncio
async def test_the_break_behind_a_first_feature_that_is_taken_for_the_header_stays(tmp_path: Path) -> None:
    given = "".join([GFF3[3], GFF3[2], *GFF3[5:]])

    assert await _run("sample_subset", tmp_path, given, n=5, mode="first_n") == [given.encode()]


@pytest.mark.asyncio
async def test_a_line_with_words_between_the_rows_is_still_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="row 3 has 1 fields; expected 2"):
        await _run("sort_file", tmp_path, "id\tn\nb\t1\n### second half\na\t2\n", sort_column="id")


@pytest.mark.asyncio
async def test_a_table_of_one_column_has_no_breaks(tmp_path: Path) -> None:
    assert await _run("sort_file", tmp_path, "word\nb\n###\na\n", sort_column="word") == [b"word\n###\na\nb\n"]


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


BED = ["chr1\t1\t5\tx\n", "chr1\t9\t12\ty\n", "chr2\t1\t5\tz\n"]
TWO_COMMENTS = "# made by hand\n#!build X\n"


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", ["by_line_count", "by_record_count"])
@pytest.mark.parametrize(
    ("name", "top", "rows"),
    [
        ("t.tsv", TWO_COMMENTS + "chrom\tstart\n", ["a\t1\n", "b\t2\n", "c\t3\n"]),
        ("t.tsv", "\ufeff" + TWO_COMMENTS + "\nchrom\tstart\n", ["a\t1\n", "b\t2\n", "c\t3\n"]),
        ("t.vcf", "##fileformat=VCFv4.2\n#CHROM\tPOS\n", ["1\t1\n", "1\t2\n", "1\t3\n"]),
        ("t.tsv", "#chrom\tstart\n", ["a\t1\n", "b\t2\n", "c\t3\n"]),
        ("t.gtf", GTF_TOP, GTF),
        ("t.gtf", "", GTF),
        ("t.gff3", "##gff-version 3\n", [GFF3[0], GFF3[1], GFF3[3]]),
        ("t.bed", "# regions\n", BED),
        ("t.bed", 'track name="x"\n', BED),
    ],
)
async def test_every_chunk_has_the_comments_and_the_names_and_no_row_twice(
    tmp_path: Path, name: str, top: str, rows: list[str], split_mode: str
) -> None:
    size = {"by_line_count": "lines_per_chunk", "by_record_count": "records_per_chunk"}[split_mode]

    written = await _run("split_file", tmp_path, top + "".join(rows), name, split_mode=split_mode, **{size: 2})

    assert [chunk.decode() for chunk in written] == [top + rows[0] + rows[1], top + rows[2]]


@pytest.mark.asyncio
async def test_without_a_header_the_comments_are_lines_like_the_others(tmp_path: Path) -> None:
    given = TWO_COMMENTS + "".join(BED)

    written = await _run("split_file", tmp_path, given, split_mode="by_line_count", lines_per_chunk=2, has_header=False)

    assert written == [TWO_COMMENTS.encode(), (BED[0] + BED[1]).encode(), BED[2].encode()]


@pytest.mark.asyncio
async def test_a_table_with_comments_is_split_by_column_and_written_as_csv(tmp_path: Path) -> None:
    given = TWO_COMMENTS + "id\tg\nx\ta,b\ny\tc\n"

    written = await _run("split_file", tmp_path, given, split_mode="by_column_value", split_column="g", output_type="CSV")

    assert written == [(TWO_COMMENTS + row).encode() for row in ('id,g\nx,"a,b"\n', "id,g\ny,c\n")]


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


@pytest.mark.asyncio
@pytest.mark.parametrize("sort_type", ["numeric", "auto"])
async def test_long_whole_numbers_sort_by_their_last_digits_too(tmp_path: Path, sort_type: str) -> None:
    numbers = ["12345678901234567892", "12345678901234567890", "12345678901234567891", "1.5", "-3"]

    (got,) = await _run("sort_file", tmp_path, "\n".join(["n", *numbers, ""]), sort_column="n", sort_type=sort_type)

    assert got.decode().split() == ["n", "-3", "1.5", "12345678901234567890", "12345678901234567891", "12345678901234567892"]


@pytest.mark.asyncio
async def test_a_number_with_an_underscore_is_a_word(tmp_path: Path) -> None:
    table = "n\tv\na\t1_2\nb\t7\nc\t30\n"

    assert await _run("filter_rows", tmp_path, table, column="v", operator="greater_than", value="5") == [b"n\tv\nb\t7\nc\t30\n"]
    # Sorted in auto mode, words stand behind the numbers.
    assert await _run("sort_file", tmp_path, table, sort_column="v") == [b"n\tv\nb\t7\nc\t30\na\t1_2\n"]
    for step, settings in (
        ("sort_file", {"sort_column": "v", "sort_type": "numeric"}),
        ("aggregate", {"group_columns": "n", "agg_column": "v", "agg_function": "sum"}),
        ("aggregate_by_group", {"group_by": "n", "value_column": "v", "operation": "sum"}),
        ("normalize_data", {"id_columns": "n"}),
    ):
        with pytest.raises(ValueError):
            await _run(step, tmp_path, table, **settings)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("values", "expected"),
    [
        (["9007199254740993", "9007199254740993"], {"sum": "18014398509481986", "mean": "9007199254740993", "median": "9007199254740993"}),
        (["9007199254740993", "2", "1"], {"sum": "9007199254740996", "mean": "3002399751580332", "median": "2"}),
        (["1", "2"], {"sum": "3", "mean": "1.5", "median": "1.5"}),
        (["1", "0.5", "1e3"], {"sum": "1001.5", "mean": "333.8333333333333", "median": "1"}),
        (["0.1", "0.2"], {"sum": "0.30000000000000004", "mean": "0.15000000000000002", "median": "0.15000000000000002"}),
    ],
)
async def test_whole_numbers_are_added_with_every_digit(tmp_path: Path, values: list[str], expected: dict[str, str]) -> None:
    table = "g\tn\tv\n" + "".join(f"a\tx\t{value}\n" for value in values)
    for function, result in expected.items():
        for step, settings in (
            ("aggregate", {"group_columns": "g", "agg_column": "v", "agg_function": function}),
            ("pivot_table", {"operation": "pivot_table_agg", "index_columns": "g", "names_from": "n", "values_from": "v", "agg_func": function}),
            ("aggregate_by_group", {"group_by": "g", "value_column": "v", "operation": function}),
        ):
            if step == "aggregate_by_group" and function == "median":
                continue  # It has no median.
            (got,) = await _run(step, tmp_path, table, **settings)
            assert got.decode().splitlines()[1] == f"a\t{result}", (step, function)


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
async def test_true_and_a_list_from_json_stay_json_in_a_table(tmp_path: Path) -> None:
    records = '[{"a": true, "b": false, "c": [1.10, "x", null], "d": {"e": 1e5, "f": "\u00fc"}, "g": []}]'
    expected = [["a", "b", "c", "d", "g"], ["true", "false", '[1.10, "x", null]', '{"e": 1e5, "f": "\u00fc"}', "[]"]]

    for output_format, divider in (("tsv", "\t"), ("csv", ",")):
        (got,) = await _run("format_converter", tmp_path, records, "t.json", output_format=output_format)
        assert list(csv.reader(io.StringIO(got.decode(), newline=""), delimiter=divider)) == expected

    (got,) = await _run("set_fields", tmp_path, "id\nx\n", assignments='{"ok": true, "tags": [1.10, 2]}')
    assert got == b"id\tok\ttags\nx\ttrue\t[1.10, 2]\n"


@pytest.mark.asyncio
async def test_a_name_that_json_has_twice_loses_no_value_without_a_word(tmp_path: Path) -> None:
    for content, name in (('[{"a": 1, "b": 2, "a": 3}]', "t.json"), ('{"x": {"a": 1, "a": 3}}\n', "t.jsonl")):
        with pytest.raises(ValueError, match="has the name 'a' twice"):
            await _run("format_converter", tmp_path, content, name, output_format="tsv")
    with pytest.raises(ValueError, match="has the name 'a' twice"):
        await _run("set_fields", tmp_path, "id\nx\n", assignments='{"a": 1, "a": 2}')


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["t.json", "t.jsonl"])
async def test_a_byte_order_mark_before_json_is_read_past(tmp_path: Path, name: str) -> None:
    assert await _run("format_converter", tmp_path, '\ufeff{"a": 1}\n', name, output_format="tsv") == [b"a\n1\n"]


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
