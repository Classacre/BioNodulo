"""What the generated tool nodes share: checks of their inputs, and files returned only when asked for."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.builtin._generated_inputs import input_refusal, parts, paths, switched_on
from bionodulo.nodes.builtin.csvtk_family.csvtk_filter2 import CsvtkFilter2Node
from bionodulo.nodes.builtin.csvtk_family.csvtk_mutate2 import CsvtkMutate2Node
from bionodulo.nodes.builtin.csvtk_family.csvtk_mutate3 import CsvtkMutate3Node
from bionodulo.nodes.builtin.csvtk_family.csvtk_splitxlsx import CsvtkSplitxlsxNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_cat import SeqfuCatNode
from bionodulo.nodes.builtin.seqfu_family.seqfu_trim import SeqfuTrimNode
from bionodulo.nodes.builtin.seqkit_family.seqkit_merge_slides import SeqkitMergeSlidesNode
from bionodulo.nodes.builtin.seqkit_family.seqkit_rmdup import SeqkitRmdupNode
from bionodulo.nodes.builtin.seqkit_family.seqkit_tab2fx import SeqkitTab2fxNode
from bionodulo.nodes.builtin.vcflib_family.vcflib_vcfannotate import VcflibVcfannotateNode


def _node(**declared: Any) -> Any:
    types = declared.pop("types")
    return type("Made", (), {"INPUT_TYPES": classmethod(lambda cls: types), **declared})


def test_paths_and_parts_read_one_value_and_several() -> None:
    assert paths("a.fa") == ["a.fa"]
    assert paths(["a.fa", "", None, "b, c.fa"]) == ["a.fa", "b, c.fa"]
    assert paths(None) == paths("") == []
    assert parts(" s1, s2\ns3 ,") == ["s1", "s2", "s3"]
    assert parts(["s 1", " "]) == ["s 1"]


@pytest.mark.parametrize(("value", "on"), [
    ("yes", True), ("sampleA", True), (True, True), ("", False), (None, False), (False, False), ("No", False),
    ("false", False), ("0", False), ("target", False),
])
def test_a_text_that_stands_for_a_switch(value: Any, on: bool) -> None:
    assert switched_on(value, ("target",)) is on


@pytest.mark.parametrize(("inputs", "refusal"), [
    ({"name": "a"}, None),
    ({"name": " "}, "Input 'name' must not be empty"),
    ({"name": "a", "mark": " "}, None),
    ({"name": "a", "mark": "\t"}, None),
    ({"name": "a", "mark": ""}, "Input 'mark' must not be empty"),
    ({"name": "a", "kind": "b"}, "Input 'kind' is 'b'; use one of: empty, a"),
    ({"name": "a", "share": 1.5}, "Input 'share' is 1.5; use 1 or less"),
    ({"name": "a", "number": 1.5}, "Input 'number' is 1.5; use a whole number"),
    ({"name": "a", "number": 3, "share": 0.5}, "Inputs number and share cannot be used together; set only one of number and share"),
    # A page leaves out a default of zero, so zero asks for nothing.
    ({"name": "a", "number": 3, "share": 0}, None),
    ({"name": "a", "keep": True}, "Input 'keep' works only together with 'fast'; set 'fast' too or leave 'keep' out"),
    ({"name": "a", "keep": True, "fast": True}, None),
])
def test_a_refusal_names_the_input_and_what_to_use(inputs: dict[str, Any], refusal: str | None) -> None:
    node = _node(
        types={
            "required": {"name": ("STRING", {"default": ""}), "mark": ("STRING", {"default": ""})},
            "optional": {
                "kind": ("STRING", {"default": "", "options": ["", "a"]}), "number": ("FLOAT", {}),
                "share": ("FLOAT", {"max": 1}), "keep": ("BOOLEAN", {"default": False}),
                "fast": ("BOOLEAN", {"default": False}),
            },
        },
        WHOLE_NUMBERS=("number",),
        BLANK_TEXTS=("mark",),
        INPUT_RULES=(("only_one", "number", "share"), ("needs", "keep", "fast")),
    )

    assert input_refusal(node, {"mark": ",", **inputs}) == refusal


def _run(node: type, folder: Path, written: list[str], **inputs: Any) -> dict[str, Any] | tuple[Any, ...]:
    async def run_command(_command: Any, **_streams: Any) -> dict[str, Any]:
        for name in written:
            (folder / node.NODE_ID / name).write_text("x", encoding="utf-8")  # type: ignore[attr-defined]
        return {"returncode": 0, "stdout": "", "stderr": ""}

    return asyncio.run(node().run(context=SimpleNamespace(node_dir=folder, run_command=run_command), **inputs))


def test_a_further_file_is_returned_under_its_own_name_and_only_when_written(tmp_path: Path) -> None:
    step = tmp_path / SeqkitRmdupNode.NODE_ID

    both = _run(SeqkitRmdupNode, tmp_path, ["seqkit_rmdup.out", "sub/dups.fa"], sequence="a.fa", dup_seqs_file="sub/dups.fa")
    unasked = _run(SeqkitRmdupNode, tmp_path, ["seqkit_rmdup.out"], sequence="a.fa")
    unwritten = _run(SeqkitRmdupNode, tmp_path, ["seqkit_rmdup.out"], sequence="a.fa", dup_num_file="n.txt")

    main = str(step / "seqkit_rmdup.out")
    assert both == {"outputs": {"output": main, "dup_seqs_file": str(step / "sub" / "dups.fa")}}
    assert unasked == unwritten == {"outputs": {"output": main}}


def test_the_main_file_of_a_node_with_further_files_must_be_written(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match="seqkit_rmdup.out"):
        _run(SeqkitRmdupNode, tmp_path, ["n.txt"], sequence="a.fa", dup_num_file="n.txt")


def test_listing_the_sheets_does_not_ask_for_a_workbook(tmp_path: Path) -> None:
    sheets = ["csvtk_splitxlsx.sheets.tsv"]

    _run(CsvtkSplitxlsxNode, tmp_path, sheets, table="a.xlsx", list_sheets=True)
    with pytest.raises(RuntimeError, match="csvtk_splitxlsx.xlsx"):
        _run(CsvtkSplitxlsxNode, tmp_path, sheets, table="a.xlsx")


@pytest.mark.parametrize(("node", "name", "says"), [
    # csvtk 0.31.0 reads '.' as a number and drops the error, so a missing value passes "< 0.05".
    (CsvtkFilter2Node, "filter", "only '.' counts as 0"),
    (CsvtkMutate2Node, "expression", "only '.' counts as 0"),
    (CsvtkMutate3Node, "expression", "only '.' counts as 0"),
    (SeqfuCatNode, "report", "the new and the original name"),
    (SeqfuTrimNode, "input", "Input FASTQ file"),
    (SeqkitMergeSlidesNode, "sequence", "one window name per line"),
    (SeqkitTab2fxNode, "sequence", "Tab-separated file"),
    (VcflibVcfannotateNode, "default", "write this value under key"),
])
def test_an_input_says_what_its_help_line_does_not(node: Any, name: str, says: str) -> None:
    declared = node.INPUT_TYPES()

    assert says in {**declared["required"], **declared["optional"]}[name][1]["description"]
