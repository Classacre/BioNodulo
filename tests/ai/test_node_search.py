"""The assistant finds steps by words, and looks several of them up in one call."""
from __future__ import annotations

import json
from typing import Any

import pytest

from bionodulo.ai.assistant import TOOL_RESULT_MAX_BYTES
from bionodulo.ai.node_search import NodeSearch, search_of
from bionodulo.ai.tools import ToolContext, execute_tool, tool_result_for_model
from tests.support.builtin_registry import shared_builtin_registry


def _ctx() -> ToolContext:
    return ToolContext(workflow={"nodes": [], "edges": []}, registry=shared_builtin_registry())


def _search(**arguments: Any) -> dict[str, Any]:
    """What the model reads of a search: whole JSON within what it is sent of any answer."""
    ctx = _ctx()
    answer = tool_result_for_model(
        "list_available_nodes", execute_tool("list_available_nodes", arguments, ctx), ctx,
    )
    assert answer["status"] == "ok", answer
    assert len(json.dumps(answer, default=str)) <= TOOL_RESULT_MAX_BYTES
    return answer["result"]


def _ids(result: dict[str, Any]) -> list[str]:
    return [node["id"] for node in result["nodes"]]


@pytest.mark.parametrize(("query", "expected"), [
    ("paired fastq", {"input_fastq", "fastp", "cutadapt"}),
    ("quality report", {"fastqc", "quast"}),
    ("adapter trimming", {"fastp", "cutadapt", "trimmomatic", "trim_galore"}),
    ("count matrix", {"tximport_salmon"}),
    ("phylogenetic tree", {"iqtree", "fasttree", "phylo_tree_viewer"}),
    ("variant annotation", {"snpeff", "vep", "annovar"}),
    ("maximum likelihood tree", {"iqtree", "raxml", "raxml_ng"}),
    ("gene counts", {"featurecounts", "htseq_count"}),
    ("RNA-seq alignment", {"hisat2_align", "star_align"}),
    ("sorting bam files", {"samtools_sort"}),
    ("trim adapters", {"fastp", "cutadapt"}),
])
def test_a_few_words_find_the_usual_steps_on_the_first_page(query: str, expected: set[str]) -> None:
    result = _search(query=query)
    assert expected <= set(_ids(result)), _ids(result)
    assert "note" not in result
    assert all("lacks" not in node for node in result["nodes"])


@pytest.mark.parametrize(("query", "first"), [
    ("fastqc", "fastqc"), ("FastQC", "fastqc"), ("MultiQC", "multiqc"), ("multi qc", "multiqc"), ("IQ-TREE", "iqtree"),
    ("hisat2_align", "hisat2_align"), ("hisat2-align", "hisat2_align"), ("volcano plots", "volcano_plot"),
    ("Input FASTQ", "input_fastq"), ("html previews", "html_preview"), ("deepvariant", "deepvariant"),
    ("the tool for FastQC", "fastqc"), ("MultiQC report", "multiqc"), ("adapter trimming with fastp", "fastp"),
])
def test_a_step_called_like_the_search_comes_first(query: str, first: str) -> None:
    assert _ids(_search(query=query))[0] == first


def test_a_doi_is_one_word_in_every_way_it_is_written() -> None:
    doi = "10.1186/s13059-014-0550-8"
    for query in (doi, f"https://doi.org/{doi}", f"doi:{doi}", f"DESeq2 {doi}"):
        assert set(_ids(_search(query=query))) == {"deseq2", "deseq2_analysis"}, query


def test_steps_that_lack_a_word_are_marked_when_none_has_them_all() -> None:
    result = _search(query="adapter trimming unicorn")
    assert {"fastp", "cutadapt"} <= set(_ids(result))
    assert "No step has all of these words" in result["note"]
    assert all(node["lacks"] == ["unicorn"] for node in result["nodes"])


def test_a_step_named_in_the_search_is_found_although_it_lacks_a_word() -> None:
    """Only shovill has all three words, and the step that was asked for by name is SPAdes."""
    nodes = {node["id"]: node for node in _search(query="bacterial assembly SPAdes")["nodes"]}
    assert "lacks" not in nodes["shovill"]
    assert nodes["spades"]["lacks"] == ["bacterial"]


def test_nothing_is_found_for_words_no_step_has() -> None:
    assert _search(query="unicorn") == {"nodes": [], "count": 0, "total": 0, "offset": 0, "has_more": False}


def _step(name: str, *aliases: str, description: str = "", **flags: bool) -> dict[str, Any]:
    return {"display_name": name, "search_aliases": list(aliases), "description": description, "category": "x", **flags}


def test_the_order_is_by_where_the_words_stand() -> None:
    search = NodeSearch({
        "a_text": _step("Alpha", description="A heat map of the samples"),
        "b_alias": _step("Beta", "heat map"),
        "c_name": _step("Clustered Heat-Map"),
        "d_hidden": _step("Heat Map drawn", hidden=True),
        "e_exact": _step("Heat map"),
        "f_name": _step("Large heat maps"),
        "g_other": _step("Map of heath"),
        "h_none": _step("Heater"),
    })
    found = search.find("heat map")
    assert found.ids[0] == "e_exact"
    assert found.ids.index("c_name") < found.ids.index("b_alias") < found.ids.index("a_text")
    # Both have the two words in their name; only one is hidden.
    assert found.ids.index("f_name") < found.ids.index("d_hidden") < found.ids.index("b_alias")
    assert "h_none" not in found.ids
    assert found.lacking == {}


@pytest.mark.parametrize("flag", ["hidden", "visual_only", "deprecated"])
def test_of_two_equal_steps_the_one_that_stands_back_comes_last(flag: str) -> None:
    search = NodeSearch({"a": _step("Read counter", **{flag: True}), "b": _step("Read counter")})
    assert search.find("read count").ids == ["b", "a"]


def test_a_category_narrows_a_search() -> None:
    result = _search(category="Trimming", query="paired fastq")
    assert "cutadapt" in _ids(result)
    assert {node["category"] for node in result["nodes"]} == {"trimming"}


def test_pages_follow_each_other_without_a_gap() -> None:
    everything: list[str] = []
    while True:
        page = _search(query="variant", max_results=30, offset=len(everything))
        everything += _ids(page)
        if not page["has_more"]:
            break
        assert page["count"] > 0
    assert len(everything) == len(set(everything)) == page["total"]


def test_the_answer_to_one_search_keeps_its_shape() -> None:
    result = _search(query="fastqc")
    assert set(result) == {"nodes", "count", "total", "offset", "has_more"}
    assert set(result["nodes"][0]) == {
        "id", "display_name", "category", "description", "inputs", "outputs", "return_types", "requires_tools",
        "required_executables", "hidden", "visual_only",
    }


def test_one_call_answers_the_searches_of_a_whole_plan() -> None:
    queries = ["paired fastq", "adapter trimming", "fastqc", "multiqc", "html preview"]
    result = _search(queries=queries)
    assert [search["query"] for search in result["searches"]] == queries
    for search, wanted in zip(result["searches"], ("input_fastq", "fastp", "fastqc", "multiqc", "html_preview")):
        assert wanted in _ids(search), search["query"]
        assert search["count"] == len(search["nodes"])
        assert search["has_more"] == (search["count"] < search["total"])
        assert {"id", "display_name", "inputs", "outputs", "return_types"} <= set(search["nodes"][0])


def test_the_largest_steps_fit_an_answer_to_as_many_searches_as_a_call_takes() -> None:
    info = shared_builtin_registry().object_info()
    largest = sorted(info, key=lambda node_id: -len(json.dumps([info[node_id]["input"], info[node_id]["output_name"]])))
    result = _search(queries=largest[:8], max_results=30)
    assert [search["nodes"][0]["id"] for search in result["searches"]] == largest[:8]
    assert any("more_inputs" in search["nodes"][0] for search in result["searches"])


def test_searches_past_the_limit_are_named_and_not_dropped_in_silence() -> None:
    result = _search(queries=[f"fastqc {number}" for number in range(10)])
    assert len(result["searches"]) == 8
    assert result["not_searched"] == ["fastqc 8", "fastqc 9"]


def test_long_searches_leave_an_answer_the_model_can_read() -> None:
    long = [f"fastqc {' '.join(f'größer{letter}{number}' for letter in 'abcdefghijklmn')}" for number in range(12)]
    assert all(search["nodes"][0]["lacks"] for search in _search(queries=long)["searches"])
    assert _search(query=long[0])["nodes"]


@pytest.mark.parametrize("arguments", [
    {"queries": "fastqc"}, {"query": ["fastqc"]}, {"query": "fastqc", "queries": ["", 3, None, " "]},
])
def test_a_search_in_another_form_is_still_read(arguments: dict[str, Any]) -> None:
    assert [_ids(search)[0] for search in _search(**arguments)["searches"]] == ["fastqc"]


def test_the_catalogue_is_read_once_until_it_changes() -> None:
    catalogue = {"a": _step("Read counter")}
    search = search_of(catalogue)
    assert search_of(catalogue) is search
    assert search_of(dict(catalogue)) is not search
