"""A step says which of its required texts may stay empty, and only where it really takes an empty one.

A field of a required text says "Required" while it is empty, and Issues names
it before the run. ``"may_be_empty": True`` in the declaration takes both away
(web/src/components/canvas/ParamControl.tsx, web/src/features/issues/graphChecks.ts).
``MAY_BE_EMPTY`` lists the inputs that have it, each with what the step does
with the empty text, and runs the step to show it. Every other required text
whose default is empty is refused by its step. A new one is put into the list
or gets the word "Required"; nothing decides that by itself.
"""

from __future__ import annotations

import asyncio
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, NamedTuple

import pytest

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.node_info import node_info
from tests.support.builtin_registry import builtin_node_class
from tests.support.step_keys import step_key

# The library as the editor gets it; the CI compares the file with the step classes.
CATALOGUE = Path(__file__).parents[1] / "bionodulo" / "nodes" / "node_metadata.json"
TABLE = "sample,score\ns2,2\n,1\n"
FASTA = ">a\nMVL\n>b\nMVK\n>c\nMIL\n"


class Accepted(NamedTuple):
    """Why an empty text is fine, the values beside it, and a part of what the step then gives, or asks a model."""

    why: str
    values: dict[str, Any]
    gives: str


MAY_BE_EMPTY = {
    ("ai_data_extraction", "input_text"): Accepted("input_file stands in for it", {"input_file": "{table}"}, "s2,2"),
    ("ai_embedding", "input_data"): Accepted("no text gives a table without rows", {}, "NO_INPUT_RECORDS"),
    ("embedding_generation", "input_data"): Accepted("no text gives a table without rows", {}, "NO_INPUT_RECORDS"),
    ("ai_report_generator", "analysis_data"): Accepted(
        "additional_files stand in for it", {"additional_files": "{table}"}, "s2,2"
    ),
    ("cache_control", "cache_key"): Accepted("the step makes a key from the data", {"input": "a"}, "cache_control_"),
    ("extract_columns", "columns"): Accepted(
        "column_indices stand in for it", {"table": "{table}", "column_indices": "1"}, "score\n2\n1\n"
    ),
    ("filter_rows", "value"): Accepted(
        "a cell is compared with nothing", {"table": "{table}", "column": "sample"}, "sample,score\n,1\n"
    ),
    ("if_condition", "compare_to"): Accepted("most conditions compare with nothing", {"value": True}, "'condition_result': True"),
    ("join_tables", "join_keys"): Accepted(
        "the rows are joined by their place", {"table_a": "{table}", "table_b": "{table}"}, "s2"
    ),
    ("kegg_pathway", "query"): Accepted("list_pathways asks for none", {"query_type": "list_pathways"}, "hsa00010"),
    ("list_operations", "items"): Accepted("a list may be empty", {"operation": "append", "item": "a"}, '["a"]'),
    ("model_inference", "model_name"): Accepted(
        "the backend chosen at the start has a model of its own", {"input_data": "a text"}, "fixture"
    ),
    ("note", "text"): Accepted("a note takes no part in a run", {}, "()"),
    ("regex_extract", "text"): Accepted("nothing is found in it", {"pattern": "a"}, "('[]', 0)"),
    ("replace_text", "replace"): Accepted(
        "what is found is taken out", {"file": "{table}", "search": "s2"}, "sample,score\n,2\n,1\n"
    ),
    ("sort_file", "sort_column"): Accepted(
        "the rows are sorted by all their columns", {"file": "{table}"}, "sample,score\n,1\ns2,2\n"
    ),
    ("string_operations", "string"): Accepted("a text may be empty", {"string_b": "b"}, "('b', 1, False)"),
    ("string_primitive", "value"): Accepted("a text may be empty", {}, "('',)"),
    ("switch", "cases"): Accepted(
        "rules stand in for them",
        {"value": "a", "rules": '[{"branch_index": 1, "pattern": "a"}]'},
        "'output_2': 'a'",
    ),
    ("text_template", "template"): Accepted("an empty template gives an empty text", {}, "('',)"),
    ("write_file", "content"): Accepted("an empty file is written", {"file_path": "empty.txt"}, ", 0)"),
}

# Nothing in these steps looks at the text: it goes to the model as it is, and what comes back is the provider's matter.
THE_MODEL_DECIDES = {("llm_decision", "criteria"), ("llm_decision", "input_data"), ("llm_prompt", "prompt")}

# Texts a step takes, for those that do not take just any: they show that it is the empty one that is refused.
GOOD = {
    "accessions": "SRR000001",
    "cds": "ATGGCCTAA",
    "coordinates": "chr1:100-200",
    "formula": "age",
    "pdb_ids": "1TUP",
    "polymers": '{"A": {"type": "protein", "sequence": "MVL"}}',
    "sequence": "ACGU",
    "sequences": "MVLSPADK",
    "structure": "....",
    "target": "ACGU",
    "uniprot_ids": "P04637",
    "url": "https://example.org",
    "window_size": "10",
    "email": "a@example.org",
}
GOOD_FOR = {
    ("aggregate", "group_columns"): "sample",
    ("aggregate", "agg_column"): "score",
    ("ebi_clustal_omega", "sequences"): "{fasta}",
    ("ncbi_blast", "query_sequence"): "ACGT",
    ("nim_evo2_generate", "sequence"): "ACGT",
    ("nim_evo2_score", "sequence"): "ACGT",
    ("vcflib_wcfst", "background"): "5,6,7,8,9",
    ("vcflib_wcfst", "target"): "0,1,2,3,4",
}


def _options(spec: Any) -> dict[str, Any]:
    return spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 else {}


def _declared() -> dict[tuple[str, str], tuple[str, str, dict[str, Any]]]:
    """Section, type and options of every input of the library."""
    return {
        (node_id, name): (section, spec[0], spec[1])
        for node_id, info in json.loads(CATALOGUE.read_text(encoding="utf-8")).items()
        for section, inputs in info["input"].items()
        for name, spec in inputs.items()
    }


def _needed_texts() -> list[tuple[str, str]]:
    """The required texts that a new step holds empty and that the step does not declare as fine."""
    return sorted(
        place
        for place, (section, kind, options) in _declared().items()
        if section == "required" and kind == "STRING" and options.get("default") == ""
        and not options.get("options") and "may_be_empty" not in options
    )


@pytest.fixture
def context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.delenv("BIONODULO_EMAIL", raising=False)
    (tmp_path / "table.csv").write_text(TABLE, encoding="utf-8", newline="\n")
    (tmp_path / "three.fasta").write_text(FASTA, encoding="utf-8", newline="\n")
    return SimpleNamespace(
        node_dir=tmp_path / "step", run_dir=tmp_path, workspace_dir=tmp_path, cache_dir=tmp_path / "cache",
        run_metadata={}, run_id="run", settings=None, log=lambda *_: None,
    )


def _values(node_id: str, given: dict[str, Any], folder: Path) -> dict[str, Any]:
    """What the engine hands the step: *given*, and the default of every other input that has one."""
    declared = builtin_node_class(node_id).INPUT_TYPES()
    defaults = {
        name: _options(spec)["default"]
        for section in ("required", "optional")
        for name, spec in declared.get(section, {}).items()
        if "default" in _options(spec)
    }
    files = {"{table}": str(folder / "table.csv"), "{fasta}": str(folder / "three.fasta")}
    return {**defaults, **{name: files.get(value, value) for name, value in given.items()}}


def _what_it_gave(result: Any) -> str:
    """The result as text, with the content of every small file it names."""
    outputs = result["outputs"] if isinstance(result, dict) and "outputs" in result else result
    texts = [str(result)]
    for value in outputs.values() if isinstance(outputs, dict) else outputs:
        path = Path(value) if isinstance(value, str) and value else None
        if path is not None and path.is_file() and path.suffix != ".npy":
            texts.append(path.read_text(encoding="utf-8"))
    return "\n".join(texts)


def test_the_steps_that_take_an_empty_text_are_the_reviewed_ones() -> None:
    declared = {place: spec for place, spec in _declared().items() if "may_be_empty" in spec[2]}
    assert set(declared) == set(MAY_BE_EMPTY), "review the input, then change MAY_BE_EMPTY: see docs/node-authoring.md"
    for place, (section, kind, options) in declared.items():
        assert (section, kind, options["may_be_empty"]) == ("required", "STRING", True), place
        assert options.get("default") == "" and not options.get("options"), place


@pytest.mark.parametrize("place", MAY_BE_EMPTY, ids=".".join)
def test_a_step_that_says_so_runs_with_an_empty_text(
    place: tuple[str, str], context: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    node_id, name = place
    accepted = MAY_BE_EMPTY[place]
    step = builtin_node_class(node_id)

    asked: list[str] = []

    async def answer(_config: Any, messages: list[dict[str, str]], **_kwargs: Any) -> SimpleNamespace:
        asked.extend(message["content"] for message in messages)
        return SimpleNamespace(content="{}", model="m", usage={}, error=None)

    async def pathways(_resource: str) -> str:
        return "hsa00010\tGlycolysis\n"

    module = importlib.import_module(step.__module__)
    if hasattr(module, "call_llm"):
        monkeypatch.setattr(module, "call_llm", answer)
    if node_id == "kegg_pathway":
        monkeypatch.setattr(module, "_request_text", pathways)

    values = {**_values(node_id, accepted.values, tmp_path), name: ""}
    assert step.VALIDATE_INPUTS(values) is True
    gave = _what_it_gave(asyncio.run(step().run(**values, context=context)))
    assert accepted.gives in "\n".join([gave, *asked])


@pytest.mark.parametrize("place", _needed_texts(), ids=".".join)
def test_every_other_required_text_is_refused_when_it_is_empty(
    place: tuple[str, str], context: SimpleNamespace, tmp_path: Path
) -> None:
    node_id, name = place
    if place in THE_MODEL_DECIDES:
        return
    step = builtin_node_class(node_id)
    if step.DEPRECATED and step.VALIDATE_INPUTS({}) == step.DEPRECATION_MESSAGE:
        return  # It refuses every value.

    given: dict[str, Any] = {}
    for other, spec in step.INPUT_TYPES()["required"].items():
        if "default" not in _options(spec):
            given[other] = 1 if spec[0] in ("INT", "FLOAT") else GOOD_FOR.get((node_id, other), "{table}")
        elif _options(spec)["default"] == "" and not _options(spec).get("options"):
            given[other] = GOOD_FOR.get((node_id, other), GOOD.get(other, "1,2"))
    whole = _values(node_id, given, tmp_path)
    assert step.VALIDATE_INPUTS(whole) is True, "GOOD needs a text that this step takes"

    empty = {**whole, name: ""}
    said = step.VALIDATE_INPUTS(empty)
    if said is True:
        # It looks only when it runs, and stops there before it asks another computer.
        with pytest.raises(ValueError) as stopped:
            asyncio.run(step().run(**empty, context=context))
        said = str(stopped.value)
    # The refusal is about this input: it names it, or says that something is empty.
    words = [word.rstrip("s") for word in name.split("_") if len(word) > 2]
    assert any(word in str(said).lower() for word in ["empty", *words]), said


def test_the_key_changes_no_stored_result(tmp_path: Path) -> None:
    def with_options(**options: Any) -> type[BaseNode]:
        class Step(BaseNode):
            NODE_ID = "a_step_with_a_text"

            @classmethod
            def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
                return {"required": {"text": ("STRING", {"default": "", **options})}}

        return Step

    plain, marked = with_options(), with_options(may_be_empty=True)
    assert step_key(tmp_path, marked) == step_key(tmp_path, plain) is not None
    # The editor gets the key as it stands in the declaration.
    assert node_info(marked)["input"]["required"]["text"] == ("STRING", {"default": "", "may_be_empty": True})
    assert node_info(marked)["version"] == node_info(plain)["version"]
