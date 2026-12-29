"""What the csvtk nodes make of what csvtk 0.31.0 writes, where a command alone cannot show it."""

from __future__ import annotations

import asyncio
import gzip
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest


def _run_round(builtin_registry: Any, tmp_path: Path, table: Path, after: str, **inputs: Any) -> Any:
    """Run the node on a table, with a stand-in for csvtk that writes ``after``."""

    async def run_command(command: list[str], **_: Any) -> dict[str, Any]:
        Path(command[command.index("--out-file") + 1]).write_text(after, encoding="utf-8", newline="\n")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    context = SimpleNamespace(node_dir=tmp_path / "step", run_command=run_command)
    return asyncio.run(builtin_registry.get("csvtk_round")().run(context=context, table=str(table), **inputs))


def _round(builtin_registry: Any, tmp_path: Path, before: str, after: str, **inputs: Any) -> Any:
    """Run the node on the table ``before``, from which csvtk writes ``after``."""
    table = tmp_path / "table.tsv"
    table.write_text(before, encoding="utf-8", newline="\n")
    return _run_round(builtin_registry, tmp_path, table, after, **inputs)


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
    after = "id\tscore\tother\na\t1.23\t.\nb\tNA\t-\nc\t1.50e3\t\nd\te5\t\n"
    result = _round(
        builtin_registry, tmp_path, "id\tscore\tother\na\t1.2345\t.\nb\tNA\t-\nc\t1.5e3\t\nd\te5\t\n", after
    )
    assert len(result) == 1
    assert Path(result[0]).read_text(encoding="utf-8") == after


def test_round_compares_the_tables_off_the_event_loop(
    builtin_registry: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bionodulo.nodes.builtin.csvtk_family import _round_cells

    threads: list[int] = []
    monkeypatch.setattr(_round_cells, "refuse_zeroed_cells", lambda *_: threads.append(threading.get_ident()))
    _round(builtin_registry, tmp_path, "id\n1.234\n", "id\n1.23\n")
    # asyncio.run keeps the event loop on the thread of this test.
    assert len(threads) == 1
    assert threads[0] != threading.get_ident()


def test_round_keeps_rows_together_past_comment_and_empty_lines(builtin_registry: Any, tmp_path: Path) -> None:
    before = '#made by me\nid,score\n\na,1.234\n#note\n"b\n#not a comment",2.5\nc,\n'
    after = 'id,score\na,1.23\n"b\n#not a comment",2.50\nc,0.00\n'
    with pytest.raises(RuntimeError, match="''"):
        _round(builtin_registry, tmp_path, before, after, delimiter="comma")


def test_round_reads_another_comment_character_and_a_gzipped_table(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "table.tsv.gz"
    with gzip.open(table, "wt", encoding="utf-8", newline="\n") as handle:
        handle.write("$ note\n#id\tscore\na\t.\n")
    with pytest.raises(RuntimeError, match="'score'"):
        _run_round(builtin_registry, tmp_path, table, "#id\tscore\na\t0.00\n", comment_char="$")


def test_round_does_not_pass_on_a_table_it_cannot_look_into(builtin_registry: Any, tmp_path: Path) -> None:
    table = tmp_path / "table.tsv.zst"
    table.write_bytes(b"\x28\xb5\x2f\xfd\x00\x00\x00")
    with pytest.raises(RuntimeError, match="zstd"):
        _run_round(builtin_registry, tmp_path, table, "id\tscore\n")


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
