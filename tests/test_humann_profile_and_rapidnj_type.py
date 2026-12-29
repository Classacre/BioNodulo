"""Two steps that ended green with a result nobody asked for.

HUMAnN was handed the species of a sample and a threshold, and searched the
whole database all the same. RapidNJ read DNA as protein when nobody touched
its settings. What a repair does to the results stored before it stands here
as well.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.execution.engine.node_policy import cache_version
from tests.support.builtin_registry import builtin_node_class
from tests.support.step_keys import step_key, without_own_is_changed

MISSING = object()


def _description(node_id: str, name: str) -> str:
    sections = builtin_node_class(node_id).INPUT_TYPES()
    return str({**sections["required"], **sections["optional"]}[name][1]["description"])


# HUMAnN.


@pytest.fixture
def sample(tmp_path: Path) -> dict[str, Any]:
    """The four things HUMAnN needs, as small files."""
    for folder, member in (("chocophlan", "g__A.s__b.centroids.v201901_v31.ffn"), ("uniref", "uniref90_201901b.dmnd")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / member).write_text("x", encoding="utf-8")
    (tmp_path / "reads.fq").write_text("@r\nACGT\n+\nIIII\n", encoding="utf-8")
    (tmp_path / "profile.tsv").write_text("#mpa_v30\nk__Bacteria|g__A|s__b\t2\t100\t\n", encoding="utf-8")
    return {
        "input": str(tmp_path / "reads.fq"),
        "taxonomic_profile": str(tmp_path / "profile.tsv"),
        "nucleotide_database": str(tmp_path / "chocophlan"),
        "protein_database": str(tmp_path / "uniref"),
    }


def test_humann_gets_the_profile_and_the_threshold_and_nothing_that_switches_them_off(sample: dict[str, Any]) -> None:
    command = builtin_node_class("humann").render_command({**sample, "prescreen_threshold": 50.0, "output": "/work/humann"})
    assert command[command.index("--taxonomic-profile") + 1] == sample["taxonomic_profile"]
    assert command[command.index("--prescreen-threshold") + 1] == "50.0"
    # Each of the three sets bypass_prescreen in humann/humann.py.
    assert not {"--bypass-prescreen", "--bypass-nucleotide-index", "--bypass-nucleotide-search"} & set(command)


def test_no_humann_result_from_a_search_of_the_whole_database_is_used_again(
    tmp_path: Path, sample: dict[str, Any]
) -> None:
    served = builtin_node_class("humann")
    before = type(served.__name__, (served,), {"CACHE_VERSION": None})
    key, older = step_key(tmp_path, served, **sample), step_key(tmp_path, before, **sample)
    assert key and older
    assert key != older
    assert key == step_key(tmp_path, served, **sample)
    assert json.loads(cache_version(served) or "null") == ["3.9", served.CACHE_VERSION]


def test_humann_says_what_the_profile_and_the_threshold_decide() -> None:
    assert "searched in the nucleotide database" in _description("humann", "taxonomic_profile")
    threshold = _description("humann", "prescreen_threshold")
    assert "percent" in threshold and "protein" in threshold


# RapidNJ.


def _rapidnj(alignment_type: Any = MISSING, **params: Any) -> dict[str, Any]:
    if alignment_type is not MISSING:
        params["alignment_type"] = alignment_type
    return {"alignments": "a.fa", **params}


def _in_a_run(params: dict[str, Any]) -> dict[str, Any]:
    return with_defaults({"params": params}, {}, builtin_node_class("rapidnj"))


def _command(inputs: dict[str, Any]) -> list[str]:
    text = builtin_node_class("rapidnj").render_command({**inputs, "output": "/work/rapidnj"})
    return shlex.split(text.rsplit(" && ", 1)[1])


@pytest.mark.parametrize("given", [MISSING, "", None, "auto"], ids=["missing", "empty", "null", "auto"])
def test_rapidnj_finds_out_the_kind_itself_unless_a_person_says_it(given: Any) -> None:
    params = _rapidnj(given)
    node = builtin_node_class("rapidnj")
    # With the defaults a run fills in, and without, as in a check or a preview.
    for inputs in (_in_a_run(params), params):
        assert node.VALIDATE_INPUTS(dict(inputs)) is True
        # The program knows no "auto": it finds out the kind when the option is left out.
        assert not {"--alignment-type", "-t", "auto"} & set(_command(inputs))


def test_a_new_rapidnj_step_starts_at_auto() -> None:
    options = builtin_node_class("rapidnj").INPUT_TYPES()["optional"]["alignment_type"][1]
    assert options["default"] == "auto"
    assert options["options"] == ["p", "d", "auto"]
    assert "starts at protein" not in options["description"]


@pytest.mark.parametrize("chosen", ["p", "d"])
def test_a_saved_rapidnj_step_writes_the_command_it_always_wrote(chosen: str) -> None:
    assert _command(_in_a_run(_rapidnj(chosen))) == [
        "rapidnj", "/work/rapidnj/input.fa", "--input-format", "fa", "--output-format", "t",
        "--evolution-model", "kim", "--cores", "1", "--alignment-type", chosen,
        ">", "/work/rapidnj/distances.nhx",
    ]  # fmt: skip


@pytest.fixture
def keys(tmp_path: Path) -> Any:
    (tmp_path / "a.fa").write_text(">a\nACGT\n>b\nACGA\n", encoding="utf-8")
    served = builtin_node_class("rapidnj")

    def key(given: Any, node_class: Any = served) -> str:
        found = step_key(tmp_path, node_class, **{**_rapidnj(given), "alignments": str(tmp_path / "a.fa")})
        assert found
        return found

    return key


def _before() -> Any:
    """RapidNJ as it was: it started at protein and said nothing of its own about the key."""
    served = without_own_is_changed(builtin_node_class("rapidnj"))

    def input_types(cls: Any) -> dict[str, Any]:
        sections = builtin_node_class("rapidnj").INPUT_TYPES()
        kind, options = sections["optional"]["alignment_type"]
        return {**sections, "optional": {**sections["optional"], "alignment_type": (kind, {**options, "default": "p"})}}

    return type(served.__name__, (served,), {"INPUT_TYPES": classmethod(input_types)})


@pytest.mark.parametrize("chosen", ["p", "d", "auto"])
def test_a_stored_tree_whose_kind_was_written_down_stays_good(keys: Any, chosen: str) -> None:
    assert keys(chosen) == keys(chosen, _before())


@pytest.mark.parametrize("given", [MISSING, "", None], ids=["missing", "empty", "null"])
def test_a_tree_made_as_protein_because_nothing_was_said_is_not_used_again(keys: Any, given: Any) -> None:
    before = _before()
    # What a stored result of such a step can lie under: the empty value itself, or the protein that was filled in.
    assert keys(given) not in {keys(given, before), keys("p", before)}


def test_a_step_that_says_nothing_shares_its_tree_with_auto(keys: Any) -> None:
    assert keys(MISSING) == keys("auto")
