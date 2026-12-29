"""A step that takes a column or a sample by its number stops when the file does not have it, and says so.

What the programs do otherwise was seen with bedtools 2.31.1, taxonkit 0.20.0, Krona 2.8.1, vcflib 1.0.15, MAGeCK
0.5.9.5 and MMseqs2 17: they read another column or sample, or write an empty result, and end with exit code 0.
"""

from __future__ import annotations

import asyncio
import bz2
import gzip
import lzma
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.command_node import CommandNode
from tests.support.builtin_registry import builtin_node_class

BED = "chr1\t10\t20\ta\t5\t+\nchr1\t15\t30\tb\t7\t-\n"
CAMI = "@SampleID:x\n@@TAXID\tRANK\tTAXPATH\tTAXPATHSN\tPERCENTAGE\n\n10\tgenus\t1|10\ta|b\t100\textra\n"
STEPS: list[tuple[str, str, dict[str, Any], str, str, str]] = [
    ("bedtools_groupbybed", "inputA", {"columns": "5", "operation": "sum"}, "group", "1,{}", BED),
    ("bedtools_groupbybed", "inputA", {"columns": "5", "operation": "sum"}, "group", "1-{}", BED),
    ("bedtools_groupbybed", "inputA", {"group": "1", "operation": "sum"}, "columns", "{}", BED),
    ("bedtools_map", "inputB", {"operations": "sum"}, "columns", "{}", BED),
    ("bedtools_mergebed", "input", {"operations": "sum"}, "columns", "4,{}", BED),
    ("krona", "classification", {"taxonomy": "tax"}, "taxid_column", "{}", BED),
    ("krona", "classification", {"taxonomy": "tax"}, "query_column", "{}", BED),
    ("taxonkit_lineage", "input", {}, "taxid_field", "{}", BED),
    ("taxonkit_lca", "input", {}, "taxids_field", "{}", BED),
    ("taxonkit_filter", "input", {}, "taxid_field", "{}", BED),
    ("taxonkit_cami_filter", "input", {}, "field_taxid", "{}", CAMI),
    ("taxonkit_cami_filter", "input", {}, "field_rank", "{}", CAMI),
    ("taxonkit_cami_filter", "input", {}, "field_taxpath", "{}", CAMI),
    ("taxonkit_cami_filter", "input", {}, "field_taxpathsn", "{}", CAMI),
    ("taxonkit_cami_filter", "input", {}, "field_percentage", "{}", CAMI),
    ("taxonkit_name2taxid", "input", {"data_source": "cached"}, "name_field", "{}", BED),
    ("taxonkit_profile2cami", "input_file", {"taxonomy": "tax"}, "abundance_field", "{}", BED),
    ("taxonkit_profile2cami", "input_file", {"taxonomy": "tax"}, "taxid_field", "{}", BED),
]


def _number(step: str, text: str, number: int) -> Any:
    return text.format(number) if step.startswith("bedtools") else number


def _check(step: str, inputs: dict[str, Any]) -> None:
    builtin_node_class(step).CHECK_FILES(inputs)


def _file(folder: Path, name: str, text: str) -> str:
    (folder / name).write_text(text, encoding="utf-8", newline="")
    return str(folder / name)


@pytest.mark.parametrize(("step", "table", "given", "name", "text", "content"), STEPS)
def test_the_step_stops_at_a_column_behind_the_last_one(
    step: str, table: str, given: dict[str, Any], name: str, text: str, content: str, tmp_path: Path
) -> None:
    path = _file(tmp_path, "t.bed", content)

    _check(step, {table: path, **given, name: _number(step, text, 6)})
    line = 4 if content is CAMI else 1
    said = f"t.bed has 6 columns in line {line}, so it has no column 7 there, which {name} asks for. Columns are counted from 1"
    with pytest.raises(ValueError, match=said):
        _check(step, {table: path, **given, name: _number(step, text, 7)})


def _refused_run(step: str, inputs: dict[str, Any], folder: Path) -> str:
    class Context:
        node_dir = folder

        async def run_command(self, *_args: object, **_kwargs: object) -> dict[str, Any]:
            raise AssertionError("the program was started")

    with pytest.raises(ValueError) as refused:
        asyncio.run(builtin_node_class(step)().run(context=Context(), output_dir=str(folder), **inputs))
    return str(refused.value)


@pytest.mark.parametrize(
    ("step", "content", "inputs", "said"),
    [
        ("bedtools_groupbybed", BED, {"inputA": "{}", "group": "9", "columns": "5", "operation": "sum"}, "no column 9"),
        ("bedtools_mergebed", BED, {"input": "{}", "distance": 0, "columns": "9", "operations": "sum"}, "no column 9"),
        ("krona", BED, {"classification": "{}", "taxonomy": "tax", "query_column": 2, "taxid_column": 9}, "no column 9"),
        ("taxonkit_lineage", BED, {"input": "{}", "taxid_field": 9}, "no column 9"),
        ("taxonkit_name2taxid", BED,
         {"input": "{}", "name_field": 9, "data_source": "cached", "taxonomy_dir": "tax"}, "no column 9"),
        ("taxonkit_profile2cami", BED, {"input_file": "{}", "taxonomy": "tax", "abundance_field": 9}, "no column 9"),
        ("vcflib_popstats", "#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\ta\n",
         {"input": "{}", "target": "1", "type": "GT"}, "no sample 1"),
        ("mageck_test", "sgRNA\tGene\tA\tB\ns\tg\t1\t2\n", {"count_table": "{}", "treatment_labels": ["-1"]}, "no sample -1"),
    ],
)
def test_the_program_is_not_started(step: str, content: str, inputs: dict[str, Any], said: str, tmp_path: Path) -> None:
    path = _file(tmp_path, "t.tsv", content)
    given = {name: path if value == "{}" else value for name, value in inputs.items()}

    assert said in _refused_run(step, given, tmp_path)


def test_the_file_is_read_off_the_event_loop(tmp_path: Path) -> None:
    class Slow(CommandNode):
        NODE_ID = ""

        @classmethod
        def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
            time.sleep(0.2)
            raise ValueError("looked into the file")

    async def ticks_meanwhile() -> int:
        step, ticks = asyncio.ensure_future(Slow().run(output_dir=str(tmp_path))), 0
        while not step.done():
            await asyncio.sleep(0.02)
            ticks += 1
        with pytest.raises(ValueError, match="looked into the file"):
            await step
        return ticks

    assert asyncio.run(ticks_meanwhile()) >= 2


# --- taxonkit


def test_taxonkit_needs_the_column_in_every_line(tmp_path: Path) -> None:
    """From the first line on that is too short it reads the last column, also of a comment."""
    for name, text, line in (
        ("note.tsv", "# note\nr1\t30\nr2\t31\n", 1),
        ("late.tsv", "r1\t30\n\nr2\t31\nend\n", 4),
    ):
        with pytest.raises(ValueError, match=f"{name} has 1 column in line {line}, .*also a header or a comment"):
            _check("taxonkit_lineage", {"input": _file(tmp_path, name, text), "taxid_field": 2})


def test_taxonkit_gets_what_it_reads_right(tmp_path: Path) -> None:
    ragged = _file(tmp_path, "ragged.tsv", "# note\n30\nr\t31\n")
    _check("taxonkit_lineage", {"input": ragged, "taxid_field": 1})
    _check("taxonkit_lineage", {"input": ragged})
    _check("taxonkit_lineage", {"input": _file(tmp_path, "blank.tsv", "\n \r\nr1\t30\r\n\r\n"), "taxid_field": 2})
    _check("taxonkit_filter", {"input": ragged, "taxid_field": 9, "list_ranks": True})
    _check("taxonkit_profile2cami", {"input_file": _file(tmp_path, "p.tsv", "30\t1\n# end\n")})


def test_a_column_left_at_its_default_is_looked_for_too(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no column 5 there, which field_percentage asks for"):
        _check("taxonkit_cami_filter", {"input": _file(tmp_path, "c.tsv", "10\tgenus\t1\ta\n")})


@pytest.mark.parametrize("pack", [gzip.compress, bz2.compress, lzma.compress])
def test_a_packed_table_is_read_as_taxonkit_reads_it(pack: Callable[[bytes], bytes], tmp_path: Path) -> None:
    packed = tmp_path / "packed"
    packed.write_bytes(pack(b"a\tb\r\nc\td\r\n"))

    _check("taxonkit_lineage", {"input": str(packed), "taxid_field": 2})
    with pytest.raises(ValueError, match="packed has 2 columns in line 1, so it has no column 3"):
        _check("taxonkit_lineage", {"input": str(packed), "taxid_field": 3})


def test_a_packed_table_that_breaks_off_stops_the_step(tmp_path: Path) -> None:
    broken = tmp_path / "broken.gz"
    broken.write_bytes(gzip.compress(b"a\tb\n" * 5000)[:-20])
    with pytest.raises(ValueError, match="broken.gz could not be read to its end"):
        _check("taxonkit_lineage", {"input": str(broken), "taxid_field": 2})


# --- Krona


def test_krona_needs_the_taxid_in_every_row(tmp_path: Path) -> None:
    inputs = {"query_column": 2, "taxid_column": 3}
    _check("krona", {"classification": _file(tmp_path, "good.tsv", "# c\nC\tr1\t30\n\nU\tr2\t0\n"), **inputs})
    with pytest.raises(ValueError, match="short.tsv has 2 columns in line 2, so it has no column 3 there, which taxid_column"):
        _check("krona", {"classification": _file(tmp_path, "short.tsv", "C\tr1\t30\nC\tr2\n"), **inputs})


def test_krona_takes_a_list_of_taxids_without_read_ids(tmp_path: Path) -> None:
    _check("krona", {"classification": _file(tmp_path, "list.tsv", "30\n31\n"), "query_column": 2, "taxid_column": 1})


def test_krona_and_bedtools_do_not_get_a_packing_they_take_for_text(tmp_path: Path) -> None:
    (tmp_path / "k.gz").write_bytes(gzip.compress(b"C\tr1\t30\n"))
    (tmp_path / "b.bz2").write_bytes(bz2.compress(BED.encode()))
    with pytest.raises(ValueError, match="k.gz is packed with gzip, which Krona does not read"):
        _check("krona", {"classification": str(tmp_path / "k.gz")})
    with pytest.raises(ValueError, match="b.bz2 is packed with bzip2, which bedtools does not read"):
        _check("bedtools_groupbybed", {"inputA": str(tmp_path / "b.bz2"), "group": "1", "columns": "5"})


# --- bedtools


def _group(path: str, group: str = "1", columns: str = "5") -> None:
    _check("bedtools_groupbybed", {"inputA": path, "group": group, "columns": columns})


def test_bedtools_header_lines_are_no_rows(tmp_path: Path) -> None:
    header = "chr 1\nCHROM\tstart\tend\nVisibility 3\n>x\n!y\nTrack\nbrowser\n# c\n\n"
    path = _file(tmp_path, "h.bed", header + BED)
    _group(path)
    with pytest.raises(ValueError, match="h.bed has 6 columns in line 10, so it has no column 7"):
        _group(path, group="7")


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("chr\tstart\tend\n" + BED, "3 columns in line 1 and 6 in line 2"),
        (BED + "   \n" + BED, "6 columns in line 1 and 1 in line 3"),
        ("\r\n" + BED.replace("\n", "\r\n"), "1 column in line 1 and 6 in line 2"),
    ],
)
def test_bedtools_finds_no_column_where_the_first_rows_differ(text: str, said: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=f"r.bed has {said}, and bedtools finds no column"):
        _group(_file(tmp_path, "r.bed", text))


def test_an_empty_table_gives_an_empty_result_but_not_for_map(tmp_path: Path) -> None:
    empty = _file(tmp_path, "e.bed", "# nothing\n")
    _group(empty)
    _check("bedtools_mergebed", {"input": empty, "columns": "5", "operations": "sum"})
    with pytest.raises(ValueError, match="e.bed has no rows, so it has no column 5, which columns asks for"):
        _check("bedtools_map", {"inputB": empty, "columns": "5"})


def test_merge_without_columns_reads_nothing_first(tmp_path: Path) -> None:
    _check("bedtools_mergebed", {"input": _file(tmp_path, "r.bed", "chr\tstart\n" + BED), "columns": ""})


@pytest.mark.parametrize("start", [gzip.compress(b"BAM\x01\x00\x00\n"), b"CRAM\x03\x00\n"], ids=["bam", "cram"])
def test_an_alignment_file_has_eleven_columns(start: bytes, tmp_path: Path) -> None:
    path = tmp_path / "a.bam"
    path.write_bytes(start)
    _check("bedtools_mergebed", {"input": str(path), "columns": "1,5,11"})
    for column in (2, 12):
        with pytest.raises(ValueError, match=f"columns asks for column {column} of a.bam"):
            _check("bedtools_mergebed", {"input": str(path), "columns": f"5,{column}"})


# --- sample numbers

HEAD = "##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT"
VCF = HEAD + "\ts0\ts1\ts2\ts3\ts4\ts5\n1\t10\t.\tA\tC\t50\tPASS\t.\tGT" + "\t0/1" * 6 + "\n"
VCF_STEPS = [
    ("vcflib_abba_baba", ("tree",)),
    ("vcflib_bfst", ("target", "background")),
    ("vcflib_genotypesummary", ("target",)),
    ("vcflib_pfst", ("target", "background")),
    ("vcflib_popstats", ("target",)),
    ("vcflib_pvst", ("target", "background")),
    ("vcflib_wcfst", ("target", "background")),
]


@pytest.mark.parametrize(("step", "lists"), VCF_STEPS)
def test_vcflib_stops_at_a_sample_the_vcf_does_not_have(step: str, lists: tuple[str, ...], tmp_path: Path) -> None:
    right = {"input": _file(tmp_path, "v.vcf", VCF), **dict.fromkeys(lists, "0, 1,2,5")}

    _check(step, right)
    for name in lists:
        with pytest.raises(ValueError, match=(
            f"v.vcf has 6 samples, so it has no sample 6, which {name} asks for. The samples are counted from 0, so 0 to 5"
        )):
            _check(step, {**right, name: "3,4,5,6"})


@pytest.mark.parametrize("entries", ["", ",", "0,1,", "s0,s1", "0-4", "-1", "1 2"])
def test_vcflib_gets_no_entry_that_it_would_take_for_another_sample(entries: str, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="target holds .* which is no sample number, .*v.vcf has 6 samples"):
        _check("vcflib_popstats", {"input": _file(tmp_path, "v.vcf", VCF), "target": entries})


def test_the_samples_of_a_packed_and_of_a_windows_vcf_are_counted(tmp_path: Path) -> None:
    (tmp_path / "v.vcf.gz").write_bytes(gzip.compress(VCF.encode()))
    for path in (str(tmp_path / "v.vcf.gz"), _file(tmp_path, "w.vcf", VCF.replace("\n", "\r\n"))):
        _check("vcflib_popstats", {"input": path, "target": "5"})
        with pytest.raises(ValueError, match="has no sample 6"):
            _check("vcflib_popstats", {"input": path, "target": "6"})


def test_a_vcf_without_samples_stops_vcflib(tmp_path: Path) -> None:
    for text in (HEAD.removesuffix("\tFORMAT") + "\n", HEAD + "\n", "##fileformat=VCFv4.2\n"):
        with pytest.raises(ValueError, match="names no samples in a line that starts with #CHROM, so it has no sample 0"):
            _check("vcflib_popstats", {"input": _file(tmp_path, "v.vcf", text), "target": "0"})


@pytest.mark.parametrize(("name", "between"), [("c.txt", "\t"), ("c.csv", ",")])
def test_mageck_stops_at_a_sample_the_count_table_does_not_have(name: str, between: str, tmp_path: Path) -> None:
    table = _file(tmp_path, name, "sgRNA\tGene\tA\tB\tC\ns1\tg\t1\t2\t3\n".replace("\t", between))
    _check("mageck_test", {"count_table": table, "treatment_labels": ["0,2"], "control_labels": ["1"]})
    _check("mageck_test", {"count_table": table, "treatment_labels": ["A,-1", "nothing"]})
    for key, number in (("treatment_labels", -1), ("control_labels", 3)):
        with pytest.raises(ValueError, match=f"{name} has 3 samples, so it has no sample {number}, which {key} asks for"):
            _check("mageck_test", {"count_table": table, "treatment_labels": ["0"], key: [f"0,{number}"]})


def test_mmseqs2_refuses_a_column_its_result_does_not_have() -> None:
    node = builtin_node_class("mmseqs2_taxonomy_assignment")
    given = {"input_fasta": "c.fna", "target_database": "/db/tax"}
    for column in range(4):
        assert node.VALIDATE_INPUTS({**given, "target_column": column}) is True
    for column in (4, 9):
        assert "its result has 3 columns" in str(node.VALIDATE_INPUTS({**given, "target_column": column}))


def test_a_file_that_is_not_there_is_left_to_the_program(tmp_path: Path) -> None:
    missing = str(tmp_path / "missing")
    _check("taxonkit_lineage", {"input": missing, "taxid_field": 9})
    _check("krona", {"classification": missing})
    _group(missing, group="9")
    _check("vcflib_popstats", {"input": missing, "target": "9"})
    _check("mageck_test", {"count_table": missing, "treatment_labels": ["9"]})
