"""Which output of a node each of its files belongs to: one rule for the run, the dry run and Validate.

A node lists the files it writes in ``PLAN_OUTPUTS`` and names its outputs in
``RETURN_NAMES``. A node that writes only the files a person chose says beside
that which file is which output, with ``MAP_PLANNED_OUTPUTS`` or with
``OUTPUT_NAME_BY_BASENAME`` (see :class:`~bionodulo.nodes.command_node.CommandNode`).
"""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from bionodulo.nodes.in_shell import ShellStep

# What divides the paths of a text that holds several: a list, lines, or JSON.
_BETWEEN_PATHS = re.compile(r"([\s,;\"'\[\]{}]+)")


def planned_output_paths(
    node_class: Any,
    resolved_params: dict[str, Any],
    node_dir: Path,
) -> list[Path] | dict[str, Any]:
    """Plan node outputs without invoking the node's run method."""
    if node_class is None or not hasattr(node_class, "PLAN_OUTPUTS"):
        return []

    with tempfile.TemporaryDirectory(prefix="bionodulo-dry-run-") as scratch:
        scratch_dir = Path(scratch)
        plan_inputs = dict(resolved_params)
        scratch_output_dir = scratch_dir / str(getattr(node_class, "NODE_ID", "") or "")
        plan_inputs["output"] = str(scratch_output_dir)
        plan_inputs["output_dir"] = str(scratch_output_dir)
        planned = node_class.PLAN_OUTPUTS(plan_inputs, scratch_dir)
        return remap_planned_paths(planned, scratch_dir, node_dir)


def remap_planned_paths(
    value: Any,
    scratch_dir: Path,
    node_dir: Path,
) -> Any:
    if isinstance(value, Path):
        try:
            return node_dir / value.relative_to(scratch_dir)
        except ValueError:
            return value
    if isinstance(value, str):
        try:
            path = Path(value)
            return str(node_dir / path.relative_to(scratch_dir))
        except ValueError:
            return value
    if isinstance(value, list):
        return [remap_planned_paths(item, scratch_dir, node_dir) for item in value]
    if isinstance(value, tuple):
        return tuple(remap_planned_paths(item, scratch_dir, node_dir) for item in value)
    if isinstance(value, dict):
        return {
            key: remap_planned_paths(item, scratch_dir, node_dir)
            for key, item in value.items()
        }
    return value


def says_which_output(node_class: Any) -> bool:
    """Whether the node itself says which file is which output, by a mapper or a table."""
    return callable(getattr(node_class, "MAP_PLANNED_OUTPUTS", None)) or bool(
        getattr(node_class, "OUTPUT_NAME_BY_BASENAME", None)
    )


def outputs_by_name(
    node_class: Any,
    planned: list[Path] | tuple[Any, ...] | dict[str, Any],
) -> dict[str, Any]:
    """The files of a step under the names of the outputs they belong to.

    The node's ``MAP_PLANNED_OUTPUTS`` decides, else its table
    ``OUTPUT_NAME_BY_BASENAME``, else the position in ``RETURN_NAMES``. With
    the table, several files of one output become a list in the order of the
    plan. A file the table does not know is named ``output_<position>``: it
    never stands under another output's name, and nothing is raised, because
    the tool may have run for hours by the time this is asked.
    """
    custom_mapper = getattr(node_class, "MAP_PLANNED_OUTPUTS", None)
    if callable(custom_mapper):
        mapped = custom_mapper(planned)
        if not isinstance(mapped, dict):
            raise TypeError(
                f"{getattr(node_class, 'NODE_ID', node_class)!r} "
                "MAP_PLANNED_OUTPUTS must return a mapping"
            )
        return {str(name): _with_text_paths(value) for name, value in mapped.items()}

    if isinstance(planned, dict):
        return {str(name): str(path) if isinstance(path, Path) else path for name, path in planned.items()}

    table: dict[str, str] = getattr(node_class, "OUTPUT_NAME_BY_BASENAME", None) or {}
    return_names = getattr(node_class, "RETURN_NAMES", ()) or ()
    files: dict[str, list[Any]] = {}
    for position, path in enumerate(planned or []):
        by_position = str(return_names[position]) if position < len(return_names) else f"output_{position}"
        name = table.get(Path(path).name, f"output_{position}") if table else by_position
        files.setdefault(name, []).append(str(path) if isinstance(path, Path) else path)
    return {name: paths if len(paths) > 1 else paths[0] for name, paths in files.items()}


def _with_text_paths(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, list):
        return [_with_text_paths(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_with_text_paths(item) for item in value)
    if isinstance(value, dict):
        return {str(name): _with_text_paths(item) for name, item in value.items()}
    return value


def _says_of_its_run(node_class: Any, name: str) -> bool:
    """Whether the method *name* holds for ``run``: what a class says holds for its own, not for that of a class made from it."""
    return name == next(
        (found for owner in getattr(node_class, "__mro__", ()) for found in (name, "run") if found in vars(owner)), None
    )


def _is_changed(node_class: Any, name: str) -> bool:
    from bionodulo.nodes.base import BaseNode

    return next((owner for owner in getattr(node_class, "__mro__", ()) if name in vars(owner)), BaseNode) is not BaseNode


def says_what_it_hands_on(node_class: Any) -> bool:
    """Whether ``OUTPUTS_BEFORE_THE_RUN`` of *node_class* was written for its ``run``."""
    from bionodulo.nodes.command_node import runs_as_its_command

    name = "OUTPUTS_BEFORE_THE_RUN"
    return _is_changed(node_class, name) and (_says_of_its_run(node_class, name) or runs_as_its_command(node_class))


def outputs_known_before(
    node_class: Any, values: dict[str, Any], planned: list[Path] | dict[str, Any], node_dir: Path
) -> dict[str, Any] | None:
    """What a run of the step hands on when *values* alone say it, None when only the run can tell.

    A step that runs its command and nothing else hands on the files of its
    plan (*planned*). Any other says so itself (``OUTPUTS_BEFORE_THE_RUN``), or
    names the inputs it passes on (``PASSES_ON``), and then an output that is
    not in the answer is known after the run only.
    """
    from bionodulo.nodes.command_node import runs_as_its_command

    names_files = runs_as_its_command(node_class) and not _is_changed(node_class, "OUTPUTS_BEFORE_THE_RUN")
    if names_files:
        found = outputs_by_name(node_class, planned)
    elif says_what_it_hands_on(node_class):
        found = node_class.OUTPUTS_BEFORE_THE_RUN(values, node_dir)
    elif isinstance(passed_on := getattr(node_class, "PASSES_ON", None), dict) and _says_of_its_run(node_class, "PASSES_ON"):
        found = {output: values[name] for output, name in passed_on.items() if name in values}
    else:
        found = None
    return found if isinstance(found, dict) else None


def shell_step_of(node_class: Any, values: dict[str, Any], step_dir: Path) -> ShellStep | None:
    """What a run of a step without a tool does, as commands of a shell, None when only Python can do it (``IN_A_SHELL``)."""
    step = node_class.IN_A_SHELL(values, step_dir) if _says_of_its_run(node_class, "IN_A_SHELL") else None
    return step if isinstance(step, ShellStep) else None


def outputs_not_made(node_class: Any, outputs: dict[str, Any]) -> list[str]:
    """The declared outputs a step has no file for, in the order the node declares them."""
    return [name for name in getattr(node_class, "RETURN_NAMES", ()) or () if outputs.get(name) in (None, [], ())]


def plan_names_all_outputs(node_class: Any) -> bool:
    """Whether the plan of *node_class* alone tells which outputs a run of it makes.

    Not for a ``run`` method of the node's own, which may add an output it
    finds only when the tool has run.
    """
    from bionodulo.nodes.command_node import CommandNode

    return says_which_output(node_class) and getattr(node_class, "run", None) is CommandNode.run


def outputs_made_with(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """The outputs a step makes with *values*, from its plan alone. Raises what planning raises.

    Asked when somebody opens a workflow, which may come from anybody: the
    plan gets no folder a value names, only the name of the file in it, so it
    cannot look up a place on another machine.
    """
    declared = node_class.INPUT_TYPES() or {}
    offered: dict[str, set[str]] = {}
    for section in ("required", "optional"):
        for name, spec in (declared.get(section) or {}).items():
            offered[str(name)] = _offered_texts(spec)
    names_only = {name: _without_folders(value, offered.get(name, set())) for name, value in values.items()}
    return outputs_by_name(node_class, planned_output_paths(node_class, names_only, Path("step")))


def _offered_texts(spec: Any) -> set[str]:
    """The texts among the options an input declares."""
    kind = spec[0] if isinstance(spec, (list, tuple)) and spec else spec
    options = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 and isinstance(spec[1], dict) else {}
    choices = [
        *(options.get("options") or options.get("choices") or ()),
        *(kind if isinstance(kind, (list, tuple)) else ()),
    ]
    texts = [choice.get("value") if isinstance(choice, dict) else choice for choice in choices]
    return {text for text in texts if isinstance(text, str)}


def _without_folders(value: Any, kept: set[str]) -> Any:
    if isinstance(value, Path):
        value = str(value)
    if isinstance(value, str):
        return value if value in kept else "".join(map(_file_name, _BETWEEN_PATHS.split(value)))
    if isinstance(value, dict):
        return {_without_folders(key, kept): _without_folders(item, kept) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_without_folders(item, kept) for item in value]
    return value


def _file_name(path: str) -> str:
    """The last part of *path*; a path that is nothing but slashes stays a value."""
    if "/" not in path and "\\" not in path:
        return path
    return re.split(r"[/\\]", path.rstrip("/\\"))[-1] or "."
