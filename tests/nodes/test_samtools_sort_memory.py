"""The memory of ``samtools sort`` does not grow with the machine.

It takes its memory per thread, and the engine raises a step's threads to the
cores of the machine. Every node that sorts is asked for its command on a
machine with 128 cores.
"""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.node_policy import auto_scale_threads
from bionodulo.nodes.builtin._samtools_sort import MOST_SORT_THREADS
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.made_up_inputs import as_the_engine_gives_them, choices, made_up_file, made_up_inputs

KNOWN = json.loads((Path(__file__).parents[1] / "fixtures" / "node_library_rules.json").read_text(encoding="utf-8"))
UNITS = {"": 1 / (1 << 20), "K": 1 / (1 << 10), "M": 1, "G": 1 << 10}
DEFAULT_MB = 768  # samtools' own, for each thread
SORT_ENDS = {"&&", "||", "|", ";", ">"}


def sorts(command: str | list[str]) -> list[tuple[int, float]]:
    """Threads and MiB per thread of each ``samtools sort`` in *command*."""
    if isinstance(command, str):
        # Quoted, the shell would hand samtools the text of the variable instead of a number.
        assert not re.search(r"'-@\$", command), command
        text = re.sub(r"\$\{GALAXY_SLOTS:-(\d+)\}", r"\1", command)
        command = shlex.split(text.replace("\n", " ; "), posix=True)
    words = [re.sub(r"\$\{GALAXY_SLOTS:-(\d+)\}", r"\1", str(word)) for word in command]
    found = []
    for start in range(len(words) - 1):
        if words[start].endswith("samtools") and words[start + 1] == "sort":
            end = next((at for at in range(start, len(words)) if words[at] in SORT_ENDS), len(words))
            part = words[start + 2 : end]
            threads, memory = 1, float(DEFAULT_MB)
            for at, word in enumerate(part):
                if word.startswith("-@"):
                    threads = int(word[2:] or part[at + 1])
                if word == "-m":
                    number, unit = re.fullmatch(r"(\d+)([KMG]?)", part[at + 1]).groups()
                    memory = int(number) * UNITS[unit]
            found.append((max(threads, 1), memory))
    return found


def test_no_node_of_the_library_sorts_with_more_memory_on_a_larger_machine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BIONODULO_MAX_THREADS", "128")
    for variable, names in KNOWN["helper_folders"].items():
        for name in names:
            made_up_file(tmp_path / variable, name)
        monkeypatch.setenv(variable, str(tmp_path / variable))
    folder, step = tmp_path / "data", (tmp_path / "steps").as_posix()
    seen: dict[str, float] = {}
    for node_id, node_class in shared_builtin_registry().all().items():
        tools = {*(getattr(node_class, "REQUIRED_CONDA_PACKAGES", None) or ()), *(getattr(node_class, "REQUIRED_EXECUTABLES", None) or ())}
        if "samtools" not in tools or not issubclass(node_class, CommandNode):
            continue
        extra = KNOWN["extra_inputs"].get(node_id) or {}
        given = [
            as_the_engine_gives_them(node_class, made_up_inputs(node_class, folder, {**extra, **settings}))
            for settings in ({}, *(KNOWN["more_choices"].get(node_id) or ()))
        ]
        for inputs in [changed for start in given for _label, changed in choices(node_class, start, folder)]:
            scaled = auto_scale_threads({**inputs, "output": step, "output_dir": step}, node_class=node_class)
            try:
                answer = node_class.VALIDATE_INPUTS(dict(scaled))
                command = render_command_for_run(node_class, scaled)[0] if answer is True else []
            except ValueError:
                continue
            for threads, memory in sorts(command):
                seen[node_id] = max(seen.get(node_id, 0), threads * memory)

    # The nodes that sort are found at all, among them one of every way the command is written.
    assert {"arriba", "bbtools_bbmap", "bioext_bealign", "bowtie2", "bwa_mem2", "rasusa", "samtools_sort"} <= seen.keys()
    limit = MOST_SORT_THREADS * DEFAULT_MB
    assert {node_id: total for node_id, total in seen.items() if total > limit} == {}


@pytest.mark.parametrize(
    ("cores", "expected"),
    [(1, ["-@", "1", "-m", "4096M"]), (16, ["-@", "8", "-m", "512M"]), (128, ["-@", "8", "-m", "512M"])],
)
@pytest.mark.parametrize("choice", [{"do_viz": "yes"}, {"output_fusion_bams": True}])
def test_arriba_shares_a_fixed_amount_among_the_threads_of_its_sort(
    monkeypatch: pytest.MonkeyPatch, cores: int, expected: list[str], choice: dict[str, Any]
) -> None:
    monkeypatch.setenv("BIONODULO_MAX_THREADS", str(cores))
    arriba = builtin_node_class("arriba")
    inputs = {
        "input": "/w/a.bam", "genome_assembly": "/w/g.fa", "annotation": "/w/a.gtf", "output": "/w/out",
        "threads": 1, **choice,
    }
    command = arriba.render_command(auto_scale_threads(inputs, node_class=arriba))
    sort, = (part for part in command.split(" && ") if part.startswith("samtools sort"))
    assert shlex.split(sort)[2:6] == expected


@pytest.mark.parametrize(("cores", "threads"), [(4, "4"), (16, "16"), (64, "16")])
def test_samtools_sort_keeps_the_memory_a_person_set_for_each_thread(
    monkeypatch: pytest.MonkeyPatch, cores: int, threads: str
) -> None:
    monkeypatch.setenv("BIONODULO_MAX_THREADS", str(cores))
    node_class = builtin_node_class("samtools_sort")
    inputs = {"alignment": "/w/a.bam", "output": "/w", "threads": 4, "memory_per_thread": "2G"}
    command = node_class.render_command(auto_scale_threads(inputs, node_class=node_class))
    assert command[2:6] == ["-@", threads, "-m", "2G"]
