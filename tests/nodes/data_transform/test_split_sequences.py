"""Split File never cuts a FASTA or FASTQ record in two, whatever the file is called and however it is packed."""

from __future__ import annotations

import bz2
import gzip
import lzma
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.builtin.data_transform_family.split_file import SplitFileNode

FASTA = "".join(f">prot_{number} hypothetical\tprotein\nMKTAYIAKQRQISF\nVKSH\n" for number in range(9))
# Quality lines that begin like a header of either kind.
FASTQ = "".join(f"@read_{number}\nACGTACGTAC\n+\n{'>@'[number % 2]}IIIIIIIII\n" for number in range(9))
FASTA_ENDINGS = [".fa", ".fasta", ".fna", ".faa", ".ffn", ".frn", ".fas", ".fsa", ".pep", ".FAA"]
FASTQ_ENDINGS = [".fq", ".fastq"]
BOTH_MODES = ["by_file_size", "by_record_count"]
# By size a chunk is full in the middle of a record, by count it holds two.
SMALL = {"max_size_mb": 40 / 1024 / 1024, "records_per_chunk": 2}
PACK = {".gz": gzip.compress, ".bgz": gzip.compress, ".bz2": bz2.compress, ".xz": lzma.compress}


async def _chunks(tmp_path: Path, name: str, content: bytes, **settings: Any) -> list[Path]:
    path = tmp_path / name
    path.write_bytes(content)
    context = SimpleNamespace(node_dir=tmp_path / "step")
    (folder,) = await SplitFileNode().run(file=str(path), context=context, **{**SMALL, **settings})
    return sorted(Path(folder).iterdir())


def _assert_whole(chunks: list[Path], text: str, lines_per_record: int) -> None:
    assert len(chunks) > 2
    texts = [chunk.read_text(encoding="utf-8") for chunk in chunks]
    assert all(part.startswith(text[0]) and part.count("\n") % lines_per_record == 0 for part in texts)
    assert "".join(texts) == text


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
@pytest.mark.parametrize("ending", FASTA_ENDINGS + FASTQ_ENDINGS)
async def test_the_ending_tells_which_records_stay_whole(tmp_path: Path, ending: str, split_mode: str) -> None:
    text, lines = (FASTQ, 4) if ending in FASTQ_ENDINGS else (FASTA, 3)

    chunks = await _chunks(tmp_path, f"proteins{ending}", text.encode(), split_mode=split_mode)

    _assert_whole(chunks, text, lines)
    assert [chunk.name for chunk in chunks[:2]] == [f"proteins.chunk_00{n}{ending.lower()}" for n in (1, 2)]


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
@pytest.mark.parametrize("name", ["proteins.txt", "proteins", "proteins.dat", "proteins.faa"])
@pytest.mark.parametrize(("output_type", "text", "lines"), [("FASTA", FASTA, 3), ("FASTQ", FASTQ, 4)])
async def test_output_type_tells_it_for_any_other_ending(
    tmp_path: Path, output_type: str, text: str, lines: int, name: str, split_mode: str
) -> None:
    chunks = await _chunks(tmp_path, name, text.encode(), split_mode=split_mode, output_type=output_type)

    _assert_whole(chunks, text, lines)
    assert {chunk.suffix for chunk in chunks} == {f".{output_type.lower()}"}


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
@pytest.mark.parametrize(
    ("name", "text", "lines", "output_type"),
    [("reads.fastq", FASTQ, 4, "FASTA"), ("contigs.fasta", FASTA, 3, "FASTQ"), ("reads.fa", FASTQ, 4, "AUTO")],
)
async def test_a_choice_or_an_ending_that_names_the_other_kind_cuts_no_record(
    tmp_path: Path, name: str, text: str, lines: int, output_type: str, split_mode: str
) -> None:
    _assert_whole(await _chunks(tmp_path, name, text.encode(), split_mode=split_mode, output_type=output_type), text, lines)


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
@pytest.mark.parametrize("packing", PACK)
async def test_a_packed_file_is_unpacked_first(tmp_path: Path, packing: str, split_mode: str) -> None:
    chunks = await _chunks(tmp_path, f"proteins.faa{packing}", PACK[packing](FASTA.encode()), split_mode=split_mode)

    _assert_whole(chunks, FASTA, 3)
    assert chunks[0].parent.name == "proteins_chunks" and chunks[0].name == "proteins.chunk_001.faa"


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
async def test_a_packed_file_whose_name_does_not_say_so_is_unpacked_too(tmp_path: Path, split_mode: str) -> None:
    _assert_whole(await _chunks(tmp_path, "proteins.faa", gzip.compress(FASTA.encode()), split_mode=split_mode), FASTA, 3)


@pytest.mark.asyncio
async def test_a_packed_table_is_split_like_the_table_in_it(tmp_path: Path) -> None:
    table = b"sample,group\nS1,a\nS2,b\nS3,a\n"

    chunks = await _chunks(tmp_path, "samples.csv.gz", gzip.compress(table), split_mode="by_line_count", lines_per_chunk=2)
    assert {chunk.name: chunk.read_text(encoding="utf-8") for chunk in chunks} == {
        "samples.chunk_001.csv": "sample,group\nS1,a\nS2,b\n", "samples.chunk_002.csv": "sample,group\nS3,a\n",
    }
    (tmp_path / "by_value").mkdir()
    chunks = await _chunks(
        tmp_path / "by_value", "samples.csv.gz", gzip.compress(table), split_mode="by_column_value", split_column="group"
    )
    assert [chunk.name for chunk in chunks] == ["samples.a.csv", "samples.b.csv"]


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", ["by_line_count", *BOTH_MODES])
@pytest.mark.parametrize(
    ("name", "start", "packing"),
    [("proteins.faa.zst", b"\x28\xb5\x2f\xfd", "zstd"), ("proteins.zip", b"PK\x03\x04", "zip"), ("proteins.faa", b"PK\x03\x04", "zip")],
)
async def test_what_cannot_be_unpacked_is_refused_with_a_sentence(
    tmp_path: Path, name: str, start: bytes, packing: str, split_mode: str
) -> None:
    with pytest.raises(ValueError, match=f"{name} is packed with {packing}, which Split File cannot unpack: unpack it first"):
        await _chunks(tmp_path, name, start + b"\x00" * 90, split_mode=split_mode)

    assert not (tmp_path / "step").exists()


@pytest.mark.asyncio
async def test_a_bam_cut_by_size_stays_the_bytes_it_is(tmp_path: Path) -> None:
    """It begins like a gzip file, but it is no packed text: its pieces only make sense put together again."""
    bam = gzip.compress(b"BAM\x01" + bytes(range(256)) * 9, mtime=0) + b"\nmore\n"

    chunks = await _chunks(tmp_path, "reads.bam", bam, split_mode="by_file_size")

    assert b"".join(chunk.read_bytes() for chunk in chunks) == bam


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
async def test_a_fastq_with_records_of_more_lines_is_refused_and_not_cut(tmp_path: Path, split_mode: str) -> None:
    wrapped = "".join(f"@read_{number}\nACGTAC\nGTAC\n+\nIIIIII\nIIII\n" for number in range(9))

    with pytest.raises(ValueError, match="wrapped.fastq: line 3 does not fit a FASTQ file with four lines per record"):
        await _chunks(tmp_path, "wrapped.fastq", wrapped.encode(), split_mode=split_mode)


@pytest.mark.asyncio
async def test_a_fastq_that_breaks_off_is_refused_by_record_count(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Incomplete FASTQ record"):
        await _chunks(tmp_path, "reads.fastq", FASTQ.encode() + b"@last\nACGT\n", split_mode="by_record_count")


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
async def test_lines_before_the_first_record_and_blank_lines_after_the_last_start_no_chunk(
    tmp_path: Path, split_mode: str
) -> None:
    text = f"\n;made by hand\n{FASTA}\n\n"
    chunks = await _chunks(tmp_path, "proteins.faa", text.encode(), split_mode=split_mode)

    texts = [chunk.read_text(encoding="utf-8") for chunk in chunks]
    assert "".join(texts) == text
    assert all(part.startswith(">") for part in texts[1:])

    (tmp_path / "reads").mkdir()
    reads = FASTQ + "\n" * 4
    chunks = await _chunks(tmp_path / "reads", "reads.fastq", reads.encode(), split_mode=split_mode)
    texts = [chunk.read_text(encoding="utf-8") for chunk in chunks]
    assert "".join(texts) == reads and all(part.startswith("@") for part in texts)


@pytest.mark.asyncio
@pytest.mark.parametrize("records_per_chunk", [1, 2])
@pytest.mark.parametrize("split_mode", BOTH_MODES)
@pytest.mark.parametrize(("name", "text", "lines"), [("proteins.faa", FASTA, 3), ("reads.fastq", FASTQ, 4)])
async def test_a_byte_order_mark_hides_no_record(
    tmp_path: Path, name: str, text: str, lines: int, split_mode: str, records_per_chunk: int
) -> None:
    content = b"\xef\xbb\xbf" + text.encode()

    chunks = await _chunks(tmp_path, name, content, split_mode=split_mode, records_per_chunk=records_per_chunk)

    parts = [chunk.read_bytes() for chunk in chunks]
    assert len(parts) > 2 and b"".join(parts) == content
    assert all(part.startswith(text[0].encode()) for part in parts[1:])
    assert all(part.count(b"\n") % lines == 0 for part in parts)
    if split_mode == "by_record_count":
        assert all(part.count(b"\n") == lines * records_per_chunk for part in parts[:-1])


@pytest.mark.asyncio
async def test_a_tab_in_a_header_survives_a_split_by_lines(tmp_path: Path) -> None:
    chunks = await _chunks(
        tmp_path, "proteins.faa", FASTA.encode(), split_mode="by_line_count", lines_per_chunk=3, has_header=False
    )
    _assert_whole(chunks, FASTA, 3)


@pytest.mark.asyncio
async def test_a_table_is_still_split_by_its_rows(tmp_path: Path) -> None:
    chunks = await _chunks(tmp_path, "samples.txt", b"a\tb\n1\t2\n3\t4\n5\t6\n", split_mode="by_record_count")
    assert [chunk.read_text(encoding="utf-8") for chunk in chunks] == ["a\tb\n1\t2\n3\t4\n", "a\tb\n5\t6\n"]


@pytest.mark.asyncio
@pytest.mark.parametrize(("output_type", "separator"), [("TSV", "\t"), ("CSV", ",")])
async def test_a_table_that_is_called_one_is_split_by_its_rows_whatever_its_ending(
    tmp_path: Path, output_type: str, separator: str
) -> None:
    header, *rows = [f"{left}{separator}{right}\n" for left, right in [("name", "score"), *((f"S{n}", n) for n in range(30))]]
    table = "".join([header, *rows]).encode()

    by_count = await _chunks(tmp_path, "scores.pep", table, split_mode="by_record_count", output_type=output_type)
    assert [chunk.read_text(encoding="utf-8") for chunk in by_count] == [header + "".join(rows[n : n + 2]) for n in range(0, 30, 2)]

    (tmp_path / "by_size").mkdir()
    by_size = await _chunks(tmp_path / "by_size", "scores.pep", table, split_mode="by_file_size", output_type=output_type)
    parts = [chunk.read_bytes() for chunk in by_size]
    assert len(parts) > 2 and b"".join(parts) == table
    assert all(len(part) <= 40 and part.endswith(b"\n") for part in parts)


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
@pytest.mark.parametrize("output_type", ["TSV", "CSV"])
@pytest.mark.parametrize(("name", "text", "lines"), [("proteins.faa", FASTA, 3), ("reads.fastq", FASTQ, 4)])
async def test_sequences_that_are_called_a_table_stay_whole(
    tmp_path: Path, name: str, text: str, lines: int, output_type: str, split_mode: str
) -> None:
    _assert_whole(await _chunks(tmp_path, name, text.encode(), split_mode=split_mode, output_type=output_type), text, lines)


# --- Tables ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("ending", [*FASTA_ENDINGS, *FASTQ_ENDINGS])
async def test_a_table_named_like_a_sequence_file_is_split_by_its_rows(tmp_path: Path, ending: str) -> None:
    header, *rows = ["name\tscore\n", *(f"S{number}\t{number}\n" for number in range(30))]
    table = "".join([header, *rows]).encode()

    by_count = await _chunks(tmp_path, f"scores{ending}", table, split_mode="by_record_count")
    assert [chunk.read_text(encoding="utf-8") for chunk in by_count] == [header + "".join(rows[n : n + 2]) for n in range(0, 30, 2)]

    (tmp_path / "by_size").mkdir()
    by_size = await _chunks(tmp_path / "by_size", f"scores{ending}.gz", gzip.compress(table), split_mode="by_file_size")
    parts = [chunk.read_bytes() for chunk in by_size]
    assert len(parts) > 2 and b"".join(parts) == table
    assert all(len(part) <= 40 and part.endswith(b"\n") for part in parts)


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
async def test_a_fastq_that_begins_in_the_middle_of_a_record_is_no_table(tmp_path: Path, split_mode: str) -> None:
    with pytest.raises(ValueError, match="line 1 does not fit a FASTQ file with four lines per record"):
        await _chunks(tmp_path, "reads.fastq", FASTQ.partition("\n")[2].encode(), split_mode=split_mode)


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", BOTH_MODES)
async def test_an_empty_sequence_file_gives_no_chunk(tmp_path: Path, split_mode: str) -> None:
    assert await _chunks(tmp_path, "proteins.faa", b"", split_mode=split_mode) == []


GTF = [
    'chr1\tx\texon\t1\t5\t.\t+\t.\tgene_id "A"; gene_name "B";\n',
    'chr2\tx\texon\t7\t9\t.\t+\t.\tgene_id "C";\n',
]


@pytest.mark.asyncio
@pytest.mark.parametrize("split_mode", ["by_line_count", "by_record_count"])
@pytest.mark.parametrize(
    ("name", "rows"),
    [
        ("genes.gtf", GTF),
        ("names.txt", ['"Smith, J",5\n', '5" pipe,"6"\n']),
        ("names.csv", ['"Smith, J",5\n', '"plain",6\n']),
        # A line end inside a cell ends no row.
        ("notes.csv", ['"two\nlines",5\n', "x,6\n"]),
    ],
)
async def test_a_row_is_written_as_it_was(tmp_path: Path, name: str, rows: list[str], split_mode: str) -> None:
    """Written anew, the attributes of a GTF file got quotes around them and doubled ones inside, which no reader takes."""
    content = "".join(rows).encode()
    settings = {"split_mode": split_mode, "has_header": False, "lines_per_chunk": 1, "records_per_chunk": 1}

    chunks = await _chunks(tmp_path, name, content, **settings)

    assert [chunk.read_bytes().decode() for chunk in chunks] == rows


@pytest.mark.asyncio
async def test_a_quality_line_that_begins_with_a_quote_ends_where_it_ends(tmp_path: Path) -> None:
    reads = ['@a\nACGT\n+\n"III\n', '@b\nACGT\n+\nII"I\n']

    chunks = await _chunks(
        tmp_path, "reads.fastq", "".join(reads).encode(), split_mode="by_line_count", lines_per_chunk=4, has_header=False
    )
    assert [chunk.read_bytes().decode() for chunk in chunks] == reads


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("name", "output_type", "given", "written"),
    [
        ("a.csv", "TSV", b'k,v\r\n"a\tb",1\r\n"c,d",2\r\n', b'k\tv\n"a\tb"\t1\nc,d\t2\n'),
        ("a.tsv", "CSV", b"k\tv\na,b\t1\n", b'k,v\n"a,b",1\n'),
        ("a.tab", "CSV", b"k\tv\na\t1\n", b"k,v\na,1\n"),
    ],
)
async def test_another_table_format_divides_the_columns_anew(
    tmp_path: Path, name: str, output_type: str, given: bytes, written: bytes
) -> None:
    (chunk,) = await _chunks(tmp_path, name, given, split_mode="by_line_count", output_type=output_type)
    assert chunk.read_bytes() == written


@pytest.mark.asyncio
async def test_a_split_by_value_keeps_every_row_as_it_was(tmp_path: Path) -> None:
    """Values that give one file name used to overwrite each other's rows, and the lines ended like on Windows."""
    table = b'group\tattributes\na/b\tgene_id "A";\na_b\tgene_id "B";\nA_B\tx\n\n\ty\na/b\tz\nshort\n'

    chunks = await _chunks(tmp_path, "t.tsv", table, split_mode="by_column_value", split_column="group")

    header = "group\tattributes\n"
    assert {chunk.name: chunk.read_bytes().decode() for chunk in chunks} == {
        "t.a_b.tsv": header + 'a/b\tgene_id "A";\na/b\tz\n',
        "t.a_b_2.tsv": header + 'a_b\tgene_id "B";\n',
        "t.A_B_3.tsv": header + "A_B\tx\n",
        "t.blank.tsv": header + "\ty\n",
        "t.short.tsv": header + "short\n",
    }
