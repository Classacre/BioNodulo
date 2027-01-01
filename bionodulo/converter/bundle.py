"""What every exported pipeline brings besides its own file: the environments and the guide.

The tools of a step get an environment of their own. BioNodulo is installed
once, apart from them: it needs a newer Python than some tools allow, and with
its packages it takes most of a gigabyte, which no pipeline should install once
per step. A step finds it through the variable ``BIONODULO_PYTHON``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from bionodulo.converter.portable import PortablePipeline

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
            first = step.packages[0].split("=", 1)[0].split("::")[-1]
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


def guide(
    pipeline: PortablePipeline, *, format_name: str, install: str, start: str, about: Sequence[str] = (),
) -> str:
    """README.md: what the person has to do, in the order they do it.

    *install* and *start* are Markdown of the format: what has to be there, and
    how the pipeline is started. *about* are further sentences of the format.
    """
    own = [step for step in pipeline.steps if step.needs_bionodulo]
    lines = [
        f"# {pipeline.name}", "",
        f"This is a BioNodulo workflow as a {format_name} pipeline of {_count(len(pipeline.steps), 'step')}.", "",
        "## 1. Install", "", install.strip(), "",
    ]
    if own:
        lines += [
            f"{_count(len(own), 'step')} of this pipeline "
            f"{'calls' if len(own) == 1 else 'call'} the free BioNodulo package, which does the work of steps that are no "
            "command line tool, such as tables, plots, checks and loops. It is installed once, from "
            f"`{BIONODULO_ENVIRONMENT}`.", "",
        ]
    brought = [entry for entry in pipeline.files if entry.kind != "url"]
    lines += ["## 2. Put your files here", ""]
    if brought:
        lines += ["Beside this file, under exactly these names:", "", "| Put here | In BioNodulo it was | Used by |", "| --- | --- | --- |"]
        labels = {step.node_id: step.label for step in pipeline.steps}
        lines += [
            f"| `{_cell(entry.path)}{'/' if entry.kind == 'folder' else ''}` | `{_cell(entry.original)}` | {_cell(labels.get(entry.step, entry.step))} |"
            for entry in brought
        ]
    else:
        lines.append("Nothing: the pipeline brings or downloads everything it reads.")
    addresses = [entry for entry in pipeline.files if entry.kind == "url"]
    if addresses:
        lines += ["", "The pipeline downloads these itself:", "", *(f"- {entry.original}" for entry in addresses)]
    if pipeline.secrets:
        lines += [
            "", "Passwords and keys are never exported. Set them as environment variables before you start:", "",
            *(f"- `{name}`" for name in pipeline.secrets),
        ]
    lines += ["", "## 3. Start", "", start.strip(), "", "Each step writes its results to `results/<step>/`."]
    notes = [*about, *pipeline.notes]
    if notes:
        lines += ["", "## Good to know", "", *(f"- {note}" for note in notes)]
    lines += ["", "To open the workflow in BioNodulo again, import `workflow.json`.", ""]
    return "\n".join(lines)


def _count(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")
