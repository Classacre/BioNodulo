"""What the csvtk nodes make of what csvtk 0.31.0 writes, where a command alone cannot show it."""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Any

import pytest


def _round(builtin_registry: Any, tmp_path: Path, before: str, after: str, **inputs: Any) -> None:
    """Ask the node about a table and the table ``csvtk round`` wrote from it."""
    table = tmp_path / "table.tsv"
    table.write_text(before, encoding="utf-8", newline="\n")
    output = tmp_path / "csvtk_round.out"
    output.write_text(after, encoding="utf-8", newline="\n")
    builtin_registry.get("csvtk_round").VERIFY_OUTPUTS({"table": str(table), **inputs}, [output])


# round.go matches these cells as numbers, drops the parse error and writes 0.00.
@pytest.mark.parametrize("cell", ["", ".", "-", "1,234"])
def test_round_stops_when_a_cell_without_a_number_became_zero(
    builtin_registry: Any, tmp_path: Path, cell: str
) -> None:
    with pytest.raises(RuntimeError) as refusal:
        _round(builtin_registry, tmp_path, f"id\tscore\na\t1.234\nb\t{cell}\n", "id\tscore\na\t1.23\nb\t0.00\n")
    assert repr(cell) in str(refusal.value)
    assert "'score'" in str(refusal.value)


def test_round_accepts_rounded_numbers_and_untouched_words(builtin_registry: Any, tmp_path: Path) -> None:
    _round(
        builtin_registry,
        tmp_path,
        "id\tscore\tother\na\t1.2345\t.\nb\tNA\t-\nc\t1.5e3\t\nd\te5\t\n",
        "id\tscore\tother\na\t1.23\t.\nb\tNA\t-\nc\t1.50e3\t\nd\te5\t\n",
    )


def test_round_keeps_rows_together_past_comment_and_empty_lines(builtin_registry: Any, tmp_path: Path) -> None:
    before = '#made by me\nid,score\n\na,1.234\n#note\n"b\n#not a comment",2.5\nc,\n'
    after = 'id,score\na,1.23\n"b\n#not a comment",2.50\nc,0.00\n'
    with pytest.raises(RuntimeError, match="''"):
        _round(builtin_registry, tmp_path, before, after, delimiter="comma")


def test_round_reads_another_comment_character_and_a_gzipped_table(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "table.tsv.gz"
    with gzip.open(table, "wt", encoding="utf-8", newline="\n") as handle:
        handle.write("$ note\n#id\tscore\na\t.\n")
    output = tmp_path / "csvtk_round.out"
    output.write_text("#id\tscore\na\t0.00\n", encoding="utf-8", newline="\n")
    with pytest.raises(RuntimeError, match="'score'"):
        builtin_registry.get("csvtk_round").VERIFY_OUTPUTS({"table": str(table), "comment_char": "$"}, [output])


def test_round_does_not_pass_on_a_table_it_cannot_look_into(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "table.tsv.zst"
    table.write_bytes(b"\x28\xb5\x2f\xfd\x00\x00\x00")
    output = tmp_path / "csvtk_round.out"
    output.write_text("id\tscore\n", encoding="utf-8", newline="\n")
    with pytest.raises(RuntimeError, match="zstd"):
        builtin_registry.get("csvtk_round").VERIFY_OUTPUTS({"table": str(table)}, [output])


def test_round_results_made_before_the_check_are_not_replayed(builtin_registry: Any) -> None:
    assert builtin_registry.get("csvtk_round").CACHE_VERSION == "0.31.0-missing"


def test_split_returns_its_folder_as_a_folder_too(builtin_registry: Any) -> None:
    node = builtin_registry.get("csvtk_split")
    assert node.RETURN_TYPES == ("FILE", "DIRECTORY")
    assert node.RETURN_NAMES == ("output", "folder")
    assert node.CACHE_VERSION == "0.31.0-flat"


def test_texts_say_what_the_tool_does(builtin_registry: Any) -> None:
    def text(node_id: str, name: str) -> str:
        types = builtin_registry.get(node_id).INPUT_TYPES()
        return {**types["required"], **types["optional"]}[name][1]["description"]

    assert text("csvtk_pretty", "align_center").startswith("align center")
    assert "1,234" in text("csvtk_round", "fields")
    assert 'use -p ""' not in text("csvtk_split", "out_prefix")
    assert "use_regexp" in text("csvtk_sep", "ignore_case")
    assert "CSV" in text("csvtk_stats", "delimiter")
    assert "clear-screen" in text("csvtk_watch", "dump")
    assert "full path" in text("csvtk_sort", "levels")
