"""The settings pepstats, revseq and transeq gained later, and the results stored before they had them."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import with_defaults
from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.executor import WorkflowExecutor
from tests.support.builtin_registry import builtin_node_class

ADDED = {
    "emboss_pepstats": {"termini", "aadata", "mwdata", "pkdata"},
    "emboss_revseq": {"tag"},
    "emboss_transeq": {"regions", "clean", "alternative", "methionine"},
}


def _command(node_id: str, **inputs: Any) -> list[str]:
    command = builtin_node_class(node_id).render_command({"sequence": "in.fasta", "output": "out", **inputs})
    return [Path(part).as_posix() for part in command]


def _defaults(node_id: str) -> dict[str, Any]:
    optional = builtin_node_class(node_id).INPUT_TYPES()["optional"]
    return {name: optional[name][1]["default"] for name in ADDED[node_id] if "default" in optional[name][1]}


@pytest.mark.parametrize(
    ("node_id", "command"),
    [
        ("emboss_pepstats", ["pepstats", "-sequence", "in.fasta", "-outfile", "stdout"]),
        ("emboss_revseq", ["revseq", "-sequence", "in.fasta", "-outseq", "out/reverse_complement.fasta"]),
        ("emboss_transeq", ["transeq", "-sequence", "in.fasta", "-outseq", "out/translated.fasta"]),
    ],
)
def test_at_their_defaults_they_are_not_in_the_command(node_id: str, command: list[str]) -> None:
    assert _command(node_id) == command
    assert _command(node_id, **_defaults(node_id)) == command
    assert _command(node_id, **dict.fromkeys(ADDED[node_id], "")) == command


def test_a_table_of_spaces_alone_is_no_table() -> None:
    """The key takes it for the program's own table, so the command must too."""
    assert _command("emboss_pepstats", aadata="  ", mwdata=" ", pkdata="\t") == _command("emboss_pepstats")


@pytest.mark.parametrize(
    ("node_id", "inputs", "options"),
    [
        ("emboss_pepstats", {"termini": False}, ["-notermini"]),
        ("emboss_pepstats", {"aadata": "/d/a.dat"}, ["-aadata", "/d/a.dat"]),
        (
            "emboss_pepstats",
            {"mwdata": "/d/m.dat", "pkdata": "/d/p.dat"},
            ["-mwdata", "/d/m.dat", "-pkdata", "/d/p.dat"],
        ),
        ("emboss_revseq", {"tag": False}, ["-notag"]),
        ("emboss_transeq", {"regions": " 4-57,78-94 "}, ["-regions", "4-57,78-94"]),
        ("emboss_transeq", {"clean": True}, ["-clean"]),
        ("emboss_transeq", {"alternative": True, "frame": "-1"}, ["-frame", "-1", "-alternative"]),
        ("emboss_transeq", {"methionine": False}, ["-nomethionine"]),
    ],
)
def test_each_one_reaches_the_program(node_id: str, inputs: dict[str, Any], options: list[str]) -> None:
    assert _command(node_id, **inputs) == [*_command(node_id), *options]
    assert builtin_node_class(node_id).VALIDATE_INPUTS({"sequence": "in.fasta", **inputs}) is True


@pytest.mark.parametrize(
    "regions", ["4-57,78-94", "24-45, 56-78", "1:45, 67=99;765..888", "1,5,8,10,23,45,57,99", "24+10"]
)
def test_the_ways_the_program_describes_to_write_regions_are_taken(regions: str) -> None:
    assert builtin_node_class("emboss_transeq").VALIDATE_INPUTS({"sequence": "in.fasta", "regions": regions}) is True


@pytest.mark.parametrize("regions", ["4-57,78", "57", "exon1 4-57", "@regions.txt", "-4-57", "4-"])
def test_regions_that_are_no_pairs_of_positions_are_refused(regions: str) -> None:
    answer = builtin_node_class("emboss_transeq").VALIDATE_INPUTS({"sequence": "in.fasta", "regions": regions})
    assert answer == "regions must be pairs of positions, such as 4-57,78-94"


@pytest.mark.parametrize("frame", ["2", "-1", "6"])
def test_regions_go_with_frame_1_only(frame: str) -> None:
    transeq = builtin_node_class("emboss_transeq")
    answer = transeq.VALIDATE_INPUTS({"sequence": "in.fasta", "regions": "1-30", "frame": frame})
    assert isinstance(answer, str) and "frame 1" in answer
    assert transeq.VALIDATE_INPUTS({"sequence": "in.fasta", "regions": "", "frame": frame}) is True


@pytest.mark.parametrize("node_id", sorted(ADDED))
def test_a_result_stored_before_is_found_until_one_of_them_is_changed(tmp_path: Path, node_id: str) -> None:
    served = builtin_node_class(node_id)
    assert served.KEYED_WHEN_CHANGED == ADDED[node_id]

    class AsItWas(served):  # type: ignore[misc, valid-type]
        """The type before it had them."""

        KEYED_WHEN_CHANGED = frozenset()

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
            inputs = served.INPUT_TYPES()
            optional = {name: spec for name, spec in inputs["optional"].items() if name not in ADDED[node_id]}
            return {**inputs, "optional": optional}

    sequence, table = tmp_path / "in.fasta", tmp_path / "my.dat"
    sequence.write_text(">a\nATGAAA\n", encoding="utf-8")
    table.write_text("A 1\n", encoding="utf-8")
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache")

    def key(node_class: Any, **set_values: Any) -> str | None:
        node = {"id": "n", "type": node_id, "params": {"sequence": str(sequence), **set_values}}
        params = with_defaults(node, {}, node_class)
        return node_cache_key(
            executor, node_type=node_id, node_class=node_class, params=params, inputs={}, upstream_keys={}
        )

    before = key(AsItWas)
    assert before is not None
    assert key(served) == before
    assert key(served, **_defaults(node_id)) == before
    assert key(served, **dict.fromkeys(ADDED[node_id], "")) == before
    changed = {"regions": "1-3", **dict.fromkeys(("aadata", "mwdata", "pkdata"), str(table))}
    keys = {name: key(served, **{name: changed.get(name, not _defaults(node_id).get(name))}) for name in ADDED[node_id]}
    assert len({before, *keys.values()}) == len(ADDED[node_id]) + 1
    executor.cache.close()
