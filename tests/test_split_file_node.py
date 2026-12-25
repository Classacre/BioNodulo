from __future__ import annotations

import csv
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class


def _context(tmp_path: Path, name: str) -> SimpleNamespace:
    node_dir = tmp_path / name
    node_dir.mkdir()
    return SimpleNamespace(node_dir=node_dir)


def _write_table(path: Path, rows: list[dict[str, Any]], delimiter: str = "\t") -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def test_split_file_is_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    assert info["split_file"]["display_name"] == "Split File"
    assert info["split_file"]["category"] == "data_transform"
    assert info["split_file"]["output_name"] == ["chunks_dir"]
    assert info["split_file"]["output"] == ["DIRECTORY"]


@pytest.mark.asyncio
async def test_split_file_splits_tsv_by_line_count_preserving_header(tmp_path: Path) -> None:
    table = tmp_path / "samples.tsv"
    _write_table(table, [
        {"sample": "S1", "condition": "case"},
        {"sample": "S2", "condition": "case"},
        {"sample": "S3", "condition": "control"},
    ])

    result = await builtin_node_class("split_file")().run(
        file=str(table),
        split_mode="by_line_count",
        lines_per_chunk=2,
        has_header=True,
        output_type="TSV",
        context=_context(tmp_path, "split-lines"),
    )

    chunks = sorted(Path(result[0]).glob("samples.chunk_*.tsv"))
    assert [path.name for path in chunks] == ["samples.chunk_001.tsv", "samples.chunk_002.tsv"]
    assert chunks[0].read_text(encoding="utf-8") == (
        "sample\tcondition\n"
        "S1\tcase\n"
        "S2\tcase\n"
    )
    assert chunks[1].read_text(encoding="utf-8") == (
        "sample\tcondition\n"
        "S3\tcontrol\n"
    )


@pytest.mark.asyncio
async def test_split_file_splits_tsv_by_column_value(tmp_path: Path) -> None:
    table = tmp_path / "samples.tsv"
    _write_table(table, [
        {"sample": "S1", "condition": "case"},
        {"sample": "S2", "condition": "control"},
        {"sample": "S3", "condition": "case"},
    ])

    result = await builtin_node_class("split_file")().run(
        file=str(table),
        split_mode="by_column_value",
        split_column="condition",
        has_header=True,
        output_type="TSV",
        context=_context(tmp_path, "split-column"),
    )

    chunks = {path.name: path.read_text(encoding="utf-8") for path in Path(result[0]).glob("samples.*.tsv")}
    assert chunks == {
        "samples.case.tsv": "sample\tcondition\nS1\tcase\nS3\tcase\n",
        "samples.control.tsv": "sample\tcondition\nS2\tcontrol\n",
    }


@pytest.mark.asyncio
async def test_split_file_splits_tsv_by_record_count_preserving_header(tmp_path: Path) -> None:
    table = tmp_path / "samples.tsv"
    _write_table(table, [
        {"sample": "S1", "condition": "case"},
        {"sample": "S2", "condition": "case"},
        {"sample": "S3", "condition": "control"},
    ])

    result = await builtin_node_class("split_file")().run(
        file=str(table),
        split_mode="by_record_count",
        records_per_chunk=2,
        has_header=True,
        output_type="TSV",
        context=_context(tmp_path, "split-records-table"),
    )

    chunks = sorted(Path(result[0]).glob("samples.chunk_*.tsv"))
    assert [path.name for path in chunks] == ["samples.chunk_001.tsv", "samples.chunk_002.tsv"]
    assert chunks[0].read_text(encoding="utf-8") == (
        "sample\tcondition\n"
        "S1\tcase\n"
        "S2\tcase\n"
    )
    assert chunks[1].read_text(encoding="utf-8") == (
        "sample\tcondition\n"
        "S3\tcontrol\n"
    )


@pytest.mark.asyncio
async def test_split_file_by_file_size_never_cuts_a_sequence_record(tmp_path: Path) -> None:
    fastq = tmp_path / "reads.fastq"
    fastq.write_text("".join(f"@r{i}\nACGTACGTAC\n+\nIIIIIIIIII\n" for i in range(6)), encoding="utf-8")
    fasta = tmp_path / "contigs.fasta"
    fasta.write_text("".join(f">c{i}\nACGTACGTAC\nACGTACGTAC\nACG\n" for i in range(6)), encoding="utf-8")
    node_class = builtin_node_class("split_file")

    for path, size_mb in ((fastq, 40 / 1024 / 1024), (fasta, 40 / 1024 / 1024)):
        result = await node_class().run(
            file=str(path), split_mode="by_file_size", max_size_mb=size_mb, context=_context(tmp_path, path.stem)
        )
        chunks = sorted(Path(result[0]).iterdir())
        assert len(chunks) > 1
        starts = "@" if path.suffix == ".fastq" else ">"
        for chunk in chunks:
            lines = chunk.read_text(encoding="utf-8").splitlines()
            assert lines[0].startswith(starts)
            assert len(lines) % 4 == 0
        assert "".join(c.read_text(encoding="utf-8") for c in chunks) == path.read_text(encoding="utf-8")
