"""Nodes that wrote a Galaxy slot variable now read a threads input instead.

Nothing in BioNodulo sets GALAXY_SLOTS, so ``${GALAXY_SLOTS:-N}`` always reached
the tool as the number written after it, whatever the machine. An input called
``threads`` is what the engine raises to the cores a step may use
(:func:`~bionodulo.execution.engine.node_policy.auto_scale_threads`), so a node
that wants the machine's cores needs that input and has to pass its value.

The guard below is for the whole library and stays small on purpose: it does not
pin which nodes use the variable, only that a node which still renders it has an
input behind it, or stands in :data:`LEFT` with its reason. A node in that list
has no such input, whatever way it writes its number.
"""

from __future__ import annotations

import json
import re
import tempfile
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.node_policy import auto_scale_threads
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import made_up_inputs


KNOWN: dict[str, Any] = json.loads(
    (Path(__file__).parent.parent / "fixtures" / "node_library_rules.json").read_text(encoding="utf-8")
)

# node id -> (the number that stood in the command, the option the tool reads it with)
CONVERTED: dict[str, tuple[int, str]] = {
    "adapter_removal": (8, "--threads"),
    "amas_concat": (1, "--cores"),
    "amas_remove": (1, "--cores"),
    "amas_replicate": (1, "--cores"),
    "amas_split": (1, "--cores"),
    "amas_summary": (1, "--cores"),
    "arriba": (1, "-@"),
    "arriba_draw_fusions": (1, "-@"),
    "artic_minion": (1, "--threads"),
    "barrnap": (1, "--threads"),
    "falco": (2, "--threads"),
    "mashmap": (1, "--threads"),
    "mlst": (1, "--threads"),
    "roary": (1, "-p"),
    "staramr_search": (1, "--nprocs"),
}

# Settings a node needs before the place that reads the threads shows up at all.
MORE: dict[str, dict[str, Any]] = {
    "arriba": {"output_fusion_bams": True},
}

# A node whose result can change with the number of threads keeps its fixed
# number: the engine raises a threads input to the machine's cores for every
# node and has no per-node opt-out, so the input would let the size of the
# machine decide what a stored workflow computes.
LEFT: dict[str, str] = {
    "bwameth": "bwa mem sizes its batch by the thread count unless -K is given, so the pair insert size it estimates, and the mapping, change with it",
    "cd_hit": "without -g 1 a sequence joins the first cluster that fits, and the threads decide which one it meets first",
    "cherri_train": "a model trained with another number of jobs is another model",
    "chopper": "above one thread it writes the reads in the order its workers finish, another one in every run",
    "chopper_filter": "above one thread it writes the reads in the order its workers finish, another one in every run",
    "raven": "an assembler: its contigs depend on how many threads assembled them",
    "seqsero2": "its allele workflow assembles the reads, and the assembly depends on the thread count",
    "shovill": "an assembler: its contigs depend on how many threads assembled them",
    "snippy": "it assembles the unmapped reads, and that assembly depends on the thread count",
}

THREAD_INPUT_NAMES = frozenset({"threads", "jobs", "max_workers"})


def _rendered(node_class: Any, node_id: str, folder: Path, step: Path, extra: dict[str, Any]) -> str:
    inputs = made_up_inputs(node_class, folder, KNOWN["extra_inputs"].get(node_id))
    inputs.update(MORE.get(node_id, {}))
    inputs.update(extra)
    inputs["output"] = str(step)
    command = node_class.render_command(inputs)
    return command if isinstance(command, str) else " ".join(str(part) for part in command)


def _thread_inputs(node_class: Any) -> set[str]:
    declared = node_class.INPUT_TYPES() or {}
    return {name for section in ("required", "optional") for name in (declared.get(section) or {})} & THREAD_INPUT_NAMES


def _values_after(command: str, option: str) -> list[str]:
    return re.findall(rf"(?<!\S){re.escape(option)}[= ]\s*'?([^\s']+)'?", command)


@pytest.mark.parametrize("node_id", sorted(CONVERTED))
def test_the_tool_gets_the_threads_input_everywhere_it_reads_them(tmp_path: Path, node_id: str) -> None:
    default, option = CONVERTED[node_id]
    node_class = shared_builtin_registry().all()[node_id]
    data = tmp_path / "data"

    with_defaults = _rendered(node_class, node_id, data, tmp_path / "steps" / "a", {})
    assert "GALAXY_SLOTS" not in with_defaults
    assert _values_after(with_defaults, option) == [str(default)] * len(
        _values_after(with_defaults, option)
    )
    assert _values_after(with_defaults, option), f"{node_id} renders no {option}"

    with_seven = _rendered(node_class, node_id, data, tmp_path / "steps" / "b", {"threads": 7})
    assert _values_after(with_seven, option) == ["7"] * len(_values_after(with_defaults, option))


def test_the_threads_input_is_declared_with_the_number_that_stood_in_the_command() -> None:
    library = shared_builtin_registry().all()
    for node_id, (default, _option) in sorted(CONVERTED.items()):
        declared = library[node_id].INPUT_TYPES() or {}
        optional = declared.get("optional") or {}
        assert "threads" in optional, f"{node_id} declares no threads input"
        assert optional["threads"][1]["default"] == default, node_id
        assert optional["threads"][1]["min"] == 1, node_id


def test_no_node_renders_a_galaxy_slot_without_an_input_behind_it() -> None:
    """The guard for the whole library; it names no node that keeps the rule."""
    library = shared_builtin_registry().all()
    base = Path(tempfile.mkdtemp())
    data = base / "data"
    without_an_input: dict[str, str] = {}
    for number, (node_id, node_class) in enumerate(sorted(library.items())):
        step = base / "steps" / str(number)
        step.mkdir(parents=True)
        try:
            command = _rendered(node_class, node_id, data, step, {})
        except Exception:  # a node that needs more than made-up inputs is another rule's business
            continue
        if "GALAXY_SLOTS" not in command:
            continue
        if not _thread_inputs(node_class):
            without_an_input[node_id] = command

    wrong = [
        *(
            f"{node_id} renders a Galaxy slot variable with no input behind it"
            for node_id in sorted(without_an_input.keys() - LEFT.keys())
        ),
        *(
            f"{node_id} has an input for its threads, take it out of LEFT"
            for node_id in sorted(LEFT)
            if _thread_inputs(library[node_id])
        ),
    ]
    assert wrong == []


@pytest.mark.parametrize(("node_id", "option"), [("cd_hit", "-T"), ("chopper", "--threads"), ("chopper_filter", "--threads")])
def test_a_tool_whose_result_depends_on_its_threads_gets_one_on_every_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str, option: str
) -> None:
    monkeypatch.setenv("BIONODULO_MAX_THREADS", "32")
    node_class = shared_builtin_registry().all()[node_id]
    # A workflow stored when the node had the input still holds a value for it.
    stored = auto_scale_threads({"threads": 8}, node_class=node_class)
    assert _values_after(_rendered(node_class, node_id, tmp_path / "data", tmp_path / "step", stored), option) == ["1"]
