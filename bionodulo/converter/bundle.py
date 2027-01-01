"""What every exported pipeline brings besides its own file: the environments and the guide.

The tools of a step get an environment of their own. BioNodulo is installed
once, apart from them: it needs a newer Python than some tools allow, and with
its packages it takes most of a gigabyte, which no pipeline should install once
per step. A step finds it through the variable ``BIONODULO_PYTHON``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from bionodulo.converter.portable import PortablePipeline
from bionodulo.converter.readme_text import code, code_in_table, plain

CHANNELS = ("conda-forge", "bioconda")
BIONODULO_ENVIRONMENT = "envs/bionodulo.yaml"
# The oldest and the newest that the package and everything it needs are tested with.
_PYTHON = "python>=3.11,<3.14"


@dataclass(frozen=True)
class Environments:
    files: Mapping[str, str]
    """Path beside the pipeline -> the YAML text of a conda environment."""
    tools: Mapping[str, str | None]
    """Step id -> the environment of its tools; None for a step that needs no package."""


def environments(pipeline: PortablePipeline) -> Environments:
    """One environment for each set of packages, named after the first tool in it."""
    paths: dict[tuple[str, ...], str] = {}
    files: dict[str, str] = {}
    tools: dict[str, str | None] = {}
    for step in pipeline.steps:
        packages = tuple(sorted(step.packages))
        if not packages:
            tools[step.id] = None
            continue
        if packages not in paths:
            first = re.split(r"[=<>!~ ]", step.packages[0], maxsplit=1)[0].split("::")[-1]
            name = "".join(letter if letter.isalnum() or letter in "-_" else "-" for letter in first)
            path = f"envs/{name}.yaml"
            number = 2
            while path in files or path == BIONODULO_ENVIRONMENT:
                path = f"envs/{name}-{number}.yaml"
                number += 1
            paths[packages] = path
            files[path] = _environment(packages)
        tools[step.id] = paths[packages]
    if needs_bionodulo(pipeline):
        files[BIONODULO_ENVIRONMENT] = _environment((_PYTHON, "pip"), pip=(pipeline.package_spec,))
    return Environments(files=files, tools=tools)


def needs_bionodulo(pipeline: PortablePipeline) -> bool:
    return any(step.needs_bionodulo for step in pipeline.steps)


def _environment(packages: Sequence[str], *, pip: Sequence[str] = ()) -> str:
    lines = ["channels:", *(f"  - {channel}" for channel in CHANNELS), "  - nodefaults", "dependencies:"]
    lines += [f"  - {_quoted(package)}" for package in packages]
    if pip:
        lines += ["  - pip:", *(f"      - {_quoted(package)}" for package in pip)]
    return "\n".join(lines) + "\n"


def _quoted(text: str) -> str:
    # A version range or an address is no plain YAML word.
    return f'"{text}"' if any(letter in text for letter in '<>*|@:#{}[],&!% ') else text


# What the formats that run in the pipeline's own folder say about their results.
RESULTS_IN_THE_FOLDER = (
    "Each step writes its results to `results/<step>/`. Give every export a folder of its own, and delete `results/` "
    "before you start another export or another format in this one: what lies there may be taken for its results."
)


def guide(
    pipeline: PortablePipeline, *, format_name: str, install: str, start: str, results: str, log: str, again: str,
    about: Sequence[str] = (),
) -> str:
    """README.md: what the person has to do, in the order they do it.

    All but *pipeline* is Markdown of the format: *install* and *start*, what
    has to be there and how the pipeline is started, *results*, where they are
    then, *log*, the sentence that says where the output of a step is found,
    *again*, the one that says how a step that failed is repeated, and
    *about*, further sentences. A text of the workflow goes through
    :mod:`~bionodulo.converter.readme_text`.
    """
    own = [step for step in pipeline.steps if step.needs_bionodulo]
    lines = [
        f"# {plain(pipeline.name)}", "",
        f"This is a BioNodulo workflow as a {format_name} pipeline of {_count(len(pipeline.steps), 'step')}.", "",
        "## 1. Install", "", install.strip(), "",
    ]
    if own:
        lines += [
            f"{_count(len(own), 'step')} of this pipeline "
            f"{'calls' if len(own) == 1 else 'call'} the free BioNodulo package. It does the work of steps that are no "
            "command line tool, such as tables, plots, checks and loops, and starts the tools whose command is only known "
            f"during the run. It is installed once, from `{BIONODULO_ENVIRONMENT}`.", "",
        ]
    brought = [
        entry for entry in pipeline.files
        # What lies among the files of the pipeline is asked of nobody.
        if entry.kind != "url" and not any(f"{path}/".startswith(f"{entry.path}/") for path in pipeline.support)
    ]
    lines += ["## 2. Put your files here", ""]
    if brought:
        lines += ["Beside this file, under exactly these names:", "", "| Put here | In BioNodulo it was | Used by |", "| --- | --- | --- |"]
        labels = {step.id: step.label for step in pipeline.steps}
        for entry in brought:
            place = code_in_table(entry.path + ("/" if entry.kind == "folder" else ""))
            reader = plain(labels.get(entry.step, entry.step)) if entry.step else "A parameter of the workflow"
            lines.append(f"| {place} | {code_in_table(entry.original)} | {reader} |")
    else:
        lines.append("Nothing: the pipeline brings or downloads everything it reads.")
    addresses = dict.fromkeys(code(entry.original) for entry in pipeline.files if entry.kind == "url")
    if addresses:
        lines += ["", "The pipeline downloads these itself:", "", *(f"- {address}" for address in addresses)]
    if pipeline.secrets:
        lines += [
            "", "Passwords and keys are never exported. Set them as environment variables before you start:", "",
            *(f"- `{name}`" for name in pipeline.secrets),
        ]
    lines += ["", "## 3. Start", "", start.strip(), "", results]
    notes = [*about, *pipeline.notes]
    if pipeline.without_a_command:
        notes.append(
            f"These steps start a tool, and its command is only known during the run: {_listed(pipeline.without_a_command)}. {log}"
        )
    if pipeline.repeated:
        notes.append(
            "Steps with a tool of their own are not started again after an error, as "
            f"{_listed(pipeline.repeated)} {'asks' if len(pipeline.repeated) == 1 else 'ask'}. {again}"
        )
    if notes:
        lines += ["", "## Good to know", "", *(f"- {note}" for note in notes)]
    lines += ["", "To open the workflow in BioNodulo again, import `workflow.json`.", ""]
    return "\n".join(lines)


def _count(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"


def _listed(steps: Sequence[str]) -> str:
    return ", ".join(f"`{step}`" for step in steps)
