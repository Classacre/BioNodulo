"""A workflow as a list of steps any pipeline language can run.

The exporters write each step of :func:`portable_pipeline` as a rule, process
or tool of their format. No step type is known here by name: how a step runs
decides what it becomes.

* A **tool** step runs one command and nothing else, on files whose names are
  known before anything runs. It is exported with that command.
* An **engine** step is any other: a table or a gate in Python, a tool whose
  files are prepared first, a loop with its body, a step a gate can skip. It is
  exported as a call of :mod:`bionodulo.converter.run_step`.

What passes between two steps is the folder ``results/<step>/``. The rules of a
run (order, values, what is skipped or bypassed) are the engine's, asked here
and not written a second time.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import posixpath
import re
import shlex
import sys
import unicodedata
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bionodulo import __version__
from bionodulo.converter.rendering import Relative, rendering, scratch_folder, shell_line
from bionodulo.converter.run_step import FOLDER, PLAN_KEY, in_every_text
from bionodulo.core.credentials import CREDENTIAL_REFERENCE_PREFIX, REDACTED, credential_reference_key, is_only_a_mask
from bionodulo.core.files_read import TEXT_SHAPES, is_looked_up, text_shapes
from bionodulo.environments.custom_steps import is_custom_step
from bionodulo.environments.plan import node_environment_identity, nodes_at_every_level, workflow_to_environment_plan
from bionodulo.execution import external_binary
from bionodulo.execution.capabilities import explicit_dorado_cpu_mode
from bionodulo.execution.engine.inputs import (
    NO_VALUE,
    bind_workflow_parameters,
    edge_value,
    file_parameter_names,
    inputs_without_a_value,
    resolve_file_paths,
    resolve_inputs,
    resolve_workflow_parameters,
    values_for_step,
    with_defaults,
)
from bionodulo.execution.engine.mute_bypass import bypass_outputs, skip_decision
from bionodulo.execution.engine.node_policy import (
    continues_on_fail,
    declared_hidden_inputs,
    declared_input_types,
    evaluating_input_types_once,
    node_class_for,
    routes_flow,
    without_run_plumbing,
)
from bionodulo.execution.engine.node_runner import inline_output_validation_rules
from bionodulo.execution.engine.plan import ExecutionPlan, PlanError, build_execution_plan
from bionodulo.execution.engine.subgraph import is_subgraph_node, subgraph_ports
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.known_credentials import TypedCredentials
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from bionodulo.nodes.custom_nodes import custom_folder_of
from bionodulo.nodes.planned_outputs import outputs_by_name, outputs_known_before
from bionodulo.workflow.cloud_files import (
    _ADDRESS,
    _PLACEHOLDER,
    _WRITTEN_LIKE_A_FILE,
    _is_example_data,
    _is_template_data,
    _kind,
)
from bionodulo.workflow.graph import NODE_VALUE_KEYS, edge_source, edge_source_port, edge_target_port
from bionodulo.workflow.ui_nodes import is_ui_only, node_flag
from bionodulo.workflow.workflow_file import workflow_for_result

logger = logging.getLogger(__name__)


class PortableError(ValueError):
    """Why the workflow cannot be exported, in a sentence for the person: BioNodulo could not run it either."""


@dataclass(frozen=True)
class PortableFile:
    """A file or folder the person has to bring, or an address that the step itself downloads."""

    path: str
    """Relative POSIX path the steps use, such as ``data/reads_1.fastq.gz``; for an address the address."""
    original: str
    """What the workflow says, without a folder of this computer in it."""
    kind: str
    """``file``, ``folder`` or ``url``."""
    step: str
    port: str


@dataclass(frozen=True)
class PortableStep:
    id: str
    node_id: str
    label: str
    kind: str
    """``tool`` or ``engine``."""
    command: str
    """One POSIX sh command line, run from the pipeline's folder. It makes ``results/<id>/`` itself."""
    shown: str
    after: tuple[str, ...]
    files: tuple[str, ...]
    folder: str
    outputs: Mapping[str, str | list[str] | None]
    packages: tuple[str, ...]
    needs_bionodulo: bool
    threads: int
    memory_mb: int | None
    gpu: bool
    linux_only: bool


@dataclass(frozen=True)
class PortablePipeline:
    name: str
    slug: str
    steps: tuple[PortableStep, ...]
    files: tuple[PortableFile, ...]
    workflow: dict[str, Any]
    support: Mapping[str, str]
    secrets: tuple[str, ...]
    notes: tuple[str, ...]
    package_spec: str


def portable_pipeline(workflow: dict[str, Any], registry: Any) -> PortablePipeline:
    """The steps, files and packages of *workflow*. Reads nothing the workflow names, and changes nothing.

    Raises :class:`PortableError` for a workflow that BioNodulo cannot run either.
    """
    with evaluating_input_types_once(), scratch_folder() as scratch:
        return _Export(workflow, registry, scratch).pipeline()


def without_plan(workflow: dict[str, Any]) -> dict[str, Any]:
    """:attr:`PortablePipeline.workflow` as an editor stores it, without what only its steps read."""
    return {key: value for key, value in workflow.items() if key != PLAN_KEY}


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


def _ascii(text: str, other: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_]+", other, plain).strip("_")


def step_ids(node_ids: Iterable[str]) -> dict[str, str]:
    """A name for each node that every pipeline language takes: ``[A-Za-z][A-Za-z0-9_]*``, and no two alike.

    An id that is such a name keeps it. Two others that would read alike, also
    without regard to case, are told apart by a part of their hash, so a name
    does not change with the other nodes' order.
    """
    node_ids = list(node_ids)
    names: dict[str, str] = {}
    for node_id in node_ids:
        name = _ascii(node_id, "_")
        names[node_id] = name if name[:1].isalpha() else f"step_{name}".rstrip("_")
    raw = {node_id.casefold() for node_id in node_ids}
    count: dict[str, int] = {}
    for name in names.values():
        count[name.casefold()] = count.get(name.casefold(), 0) + 1
    for node_id, name in names.items():
        if name == node_id and len(name) <= 60:
            continue
        if count[name.casefold()] > 1 or name.casefold() in raw or len(name) > 60 or name == "step":
            names[node_id] = f"{name[:50]}_{hashlib.sha256(node_id.encode()).hexdigest()[:8]}"
    return names


def _package_spec() -> str:
    release = re.sub(
        r"(a|b|rc)(\d+)$", lambda kind: f"-{ {'a': 'alpha', 'b': 'beta', 'rc': 'rc'}[kind[1]]}.{kind[2]}", __version__
    )
    return f"bionodulo @ https://github.com/Classacre/BioNodulo/archive/refs/tags/desktop-v{release}.tar.gz"


# ---------------------------------------------------------------------------
# Credentials
# ---------------------------------------------------------------------------


# Fields of a workflow and of a step that the editor shows and no run reads.
_ONLY_SHOWN = frozenset({
    "name", "title", "label", "description", "notes", "note", "comment", "groups", "metadata", "meta", "tags", "author",
})


@dataclass
class _Secrets:
    """What the export leaves out, and the environment variables that bring it back."""

    entries: list[dict[str, Any]] = field(default_factory=list)
    _variables: dict[str, str] = field(default_factory=dict)

    def leave_out(self, workflow: dict[str, Any], registry: Any, ids: Mapping[str, str]) -> dict[str, Any]:
        """A copy of *workflow* without the credentials a person typed, each noted with its place."""
        typed = TypedCredentials(workflow, {}, registry, Path("runs"), "")
        masked = workflow_for_result(typed.workflow, registry)
        return self._walk(copy.deepcopy(workflow), masked, (), ids, read=True)

    def _walk(self, given: Any, masked: Any, place: tuple[Any, ...], ids: Mapping[str, str], *, read: bool) -> Any:
        if isinstance(given, dict) and isinstance(masked, dict):
            read = read and not (place[-2:-1] == ("nodes",) and is_ui_only(given.get("type")))
            return {key: self._walk(item, masked.get(key), (*place, key), ids, read=read) for key, item in given.items()}
        if isinstance(given, list) and isinstance(masked, list) and len(given) == len(masked):
            return [
                self._walk(item, other, (*place, index), ids, read=read)
                for index, (item, other) in enumerate(zip(given, masked))
            ]
        left_out_before = isinstance(given, str) and place and is_only_a_mask(given, place[-1])
        if (given == masked and not left_out_before) or given is None or given in ("", [], {}):
            return given
        if credential_reference_key(given):
            return given  # the name of a key, not the key
        if not (read and self._is_read(place)):
            return masked if isinstance(masked, str) else REDACTED
        return self._note(given, masked, place, ids)

    @staticmethod
    def _is_read(place: tuple[Any, ...]) -> bool:
        """Whether a step can read what stands at *place*: nobody is asked for a password in a title or a description."""
        while place[2:4] == ("params", "workflow") and place[4:]:
            place = place[4:]
        if place[0] != "nodes" or len(place) < 3:
            return place[0] not in _ONLY_SHOWN
        return place[2] not in _ONLY_SHOWN and (place[2] != "ui" or "validation" in place)

    def _note(self, given: Any, masked: Any, place: tuple[Any, ...], ids: Mapping[str, str]) -> Any:
        inside, value = False, given
        if isinstance(given, str) and isinstance(masked, str) and masked != REDACTED and REDACTED in masked:
            # A password inside a longer text: only that is asked for, when it is one.
            before, _, after = masked.partition(REDACTED)
            behind = after.partition(REDACTED)[0]
            end = given.find(behind, len(before)) if behind != after else len(given) - len(after)
            piece = given[len(before): end]
            if piece and REDACTED not in given and masked.replace(REDACTED, piece) == given:
                inside, value = True, piece
        node, names = self._named(place, ids)
        variable = self._variable(value, names)
        self.entries.append({
            "variable": variable,
            "place": list(place),
            "what": f"{names[-1]} of {names[0]}" if len(names) > 1 else names[0],
            **({"node": node} if node is not None else {}),
            **({"inside": True} if inside else {}),
            **({"json": True} if not isinstance(given, str) else {}),
        })
        return masked if inside else REDACTED

    def _variable(self, value: Any, names: list[str]) -> str:
        text = json.dumps(value, sort_keys=True, default=str)
        if value != REDACTED and text in self._variables.values():
            return next(name for name, known in self._variables.items() if known == text)
        name = first = "SECRET_" + (_ascii("_".join(names), "_").upper() or "VALUE")
        number = 1
        while name in self._variables:
            number += 1
            name = f"{first}_{number}"
        self._variables[name] = text
        return name

    @staticmethod
    def _named(place: tuple[Any, ...], ids: Mapping[str, str]) -> tuple[str | None, list[str]]:
        """The step of the outermost level a place belongs to, and the words that name the place."""
        node_id = ids.get(str(place[1])) if place[0] == "nodes" and len(place) > 1 else None
        words = [str(part) for part in place[2 if place[0] == "nodes" else 0:] if isinstance(part, str)]
        words = [word for word in words if word not in (*NODE_VALUE_KEYS, "nodes", "workflow", "value", "default")]
        if place[0] == "parameters":
            return None, [f"parameter {place[1]}" if len(place) > 1 else "parameters"]
        return node_id, [node_id or "workflow", *(words or ["value"])]


# ---------------------------------------------------------------------------
# The files a person brings
# ---------------------------------------------------------------------------

# What may be a place of the computer the workflow was made on: with a drive, on
# a share, or below a folder that holds people's files. _is_a_place decides.
_ROOT = (
    r"(?:(?:(?<![\w/\\])|(?<=\s-[A-Za-z])|(?<=\A-[A-Za-z]))[A-Za-z]:[\\/](?!/)|(?<![\w:/\\])\\\\(?=[\w\\])"
    r"|(?:(?<![\w.:/\\~*-])|(?<=\s-[A-Za-z])|(?<=\A-[A-Za-z]))/(?:home|Users|root|mnt|media|Volumes|srv|scratch)/)"
)
_PLACE_IN_TEXT = re.compile(rf"""(["'])(?P<quoted>{_ROOT}[^"'\r\n]*)\1|(?P<bare>{_ROOT}[^\s"'`,;|<>()\[\]&]*)""")
_ENDING = re.compile(r"[^.]\.[A-Za-z]\w{0,9}\Z")
# The beginning of a sign in a text or a pattern: \\t, \\n, \\d.
_MAY_BE_A_SIGN = re.compile(r"[abdfnrstvwxDSWB]")


def _is_a_place(text: str, *, whole: bool) -> bool | None:
    """Whether *text*, all there is (*whole*) or a piece of something longer, is a path of a computer; None when it may be.

    A pattern, a line of code or an address looks much alike (``N:\\t``,
    ``s:/:_:``, ``/root/item``), and a step that gets another text than in
    BioNodulo gives another result without an error. A path that is left in
    only fails to open.
    """
    if whole and re.search(r"\.[A-Za-z]\w*\s|\s--?\w", text):
        return False  # a command line, whose words are asked about one by one
    path = re.sub(r"\\+", "/", text[2:] if text.startswith("\\\\") else text)
    home = os.path.expanduser("~").replace("\\", "/")
    if home.count("/") > 1 and f"{path}/".casefold().startswith(f"{home}/".casefold()):
        return True
    drive = re.match(r"[A-Za-z]:/", path)
    share = not drive and text.startswith("\\\\")
    names = [name for name in path[3 if drive else 0:].split("/") if name]
    if not names or any(re.search(r"[*?{}^|<>\":]" if whole else r"[*?{}^|<>\":()+$%\[\]]", name) for name in names):
        return False
    with_ending = _ENDING.search(names[-1]) is not None
    if drive:
        if names[0].casefold() == "users" and len(names) > 2:
            return True
        if not whole and ("\\" not in text and drive[0][0].islower() or any(len(name) < 2 for name in names[:-1])):
            return False  # s:/a/b
        if with_ending and (len(names) > 1 or whole and len(names[0]) > 4):
            return True
        if len(names) < 2:
            return None if whole and len(names[0]) > 2 else False
        return True if whole and not ("\\" in text and all(map(_MAY_BE_A_SIGN.match, names))) else None
    if share:
        if len(names) < 3 or not re.fullmatch(r"[A-Za-z0-9][\w.-]+(?:@\w+)?", names[0]):
            return False
        return True if with_ending else None
    if len(names) < 3:
        return False
    return True if whole and with_ending and names[0] != "root" else None


_ABSOLUTE = re.compile(r"[\\/]|~[\w.-]*[\\/]|[A-Za-z]:[\\/]")
# Something to be filled in, or a pattern for several files: no name of a file, in all likelihood.
_TO_FILL_IN = re.compile(r"\{+\s*[A-Za-z_][\w.-]*\s*\}|[*?]")
_NO_PLACE_OF_A_PERSON = re.compile(r"/(?:dev|proc)(?:/|$)")
_SAFE_PART = re.compile(r"[\w.+@=][\w.+@=-]*")
# Names in the pipeline's folder that are taken.
_TAKEN = frozenset({"results", "custom_nodes", "work", "workflow.json", "envs", "readme.md"})
# An uploaded file of the hosted editor: uploads/<team>/<id>__<name>.
_CLOUD_KEY = re.compile(r"uploads/[^/]+/[0-9A-Za-z-]+__([^/]+)")
_SEVERAL = re.compile(r"[,;\t\r\n]")


def _is_one_path(text: str) -> bool:
    """Whether the commas in *text* belong to one name, as in ``data/a,b.bam``.

    The engine asks the disk, which an export does not. So the ending has to
    be behind the last comma, and every folder in front of the first.
    """
    first, *others = text.split(",")
    return (
        bool(others) and "\n" not in text and re.search(r"[\\/]", first) is not None
        and not any(re.search(r"[\\/]", piece) for piece in others)
        and not any(_ENDING.search(piece.strip()) for piece in (first, *others[:-1]))
        and _ENDING.search(others[-1].strip()) is not None
    )


# What names a file when it is a parameter of the workflow and no step.
_OF_THE_WORKFLOW = "(workflow)"


class _Files:
    """The person's files under the names the pipeline gives them."""

    def __init__(self) -> None:
        self.found: dict[tuple[str, str], PortableFile] = {}
        self.read_by: dict[str, dict[str, None]] = {}
        """The paths that each step names, without addresses."""
        self.only_plain = True
        """The first time through the workflow: names that stay as they are go first, the others are put around them."""
        self._named: dict[str, str] = {}
        self._folders: dict[str, str] = {}
        self._taken: dict[str, str] = {}

    def place(self, original: str) -> str:
        """The path of *original* in the pipeline: itself when that is relative and plain, else ``data/<name>``."""
        key = original.strip().replace("\\", "/").rstrip("/")
        absolute = _ABSOLUTE.match(original.strip()) is not None
        if not absolute:
            key = posixpath.normpath(key)
        if key in self._named:
            return self._named[key]
        parts = key.split("/")
        plain = (
            not absolute and all(map(_SAFE_PART.fullmatch, parts)) and ".." not in parts
            and parts[0].lower() not in _TAKEN and not _CLOUD_KEY.fullmatch(key)
        )
        if self.only_plain and not plain:
            return original
        path = key if plain else self._in_data(key)
        self._taken[path.casefold()] = key
        self._named[key] = path
        return path

    def _in_data(self, original: str) -> str:
        around, _, name = original.rpartition("/")
        cloud = _CLOUD_KEY.fullmatch(original)
        name = re.sub(r"[^\w.+@=-]+", "_", cloud.group(1) if cloud else name).lstrip("-") or "file"
        # What lies beside a file, such as its index, is looked for beside it: one folder stays one folder.
        number = 1
        # Nothing is put into a folder that a person brings as a whole.
        base = next((base for base in ("data", "files", "more_files") if base not in self._taken), "other_files")
        folder = self._folders.setdefault(around, base)
        while self._taken.get(f"{folder}/{name}".casefold(), original) != original:
            number += 1
            folder = f"{base}/{number}"
        self._folders[around] = folder
        return f"{folder}/{name}"

    def note(self, path: str, original: str, kind: str, step: str, port: str) -> None:
        if self.only_plain:
            return
        if kind != "url":
            self.read_by.setdefault(step, {})[path] = None
        shown = original.strip()
        if _ABSOLUTE.match(shown) and kind != "url":
            shown = re.split(r"[\\/]+", shown.rstrip("\\/"))[-1]
        self.found.setdefault((path, kind), PortableFile(path, shown, kind, step, port))


@dataclass(frozen=True)
class _FileInput:
    """How an input names files."""

    shape: str
    """The shape of its text (``core/files_read.py``), or ``whole``."""
    folder: bool
    source: bool
    """It is what an input step brings into the workflow."""
    sure: bool
    """Its type is one of files. The engine takes any type it does not know for one, a JSON value too."""


def _file_inputs(registry: Any, node: dict[str, Any]) -> dict[str, _FileInput]:
    """The inputs of *node* that take files, by the engine's own rules; those of a subgraph by the steps inside it."""
    if is_subgraph_node(node):
        params = node.get("params")
        params = params if isinstance(params, dict) else {}
        inner = {str(step.get("id", "")): step for step in _nodes(params.get("workflow"))}
        found = {}
        for port in subgraph_ports(params.get("input_ports")):
            taken = _file_inputs(registry, inner.get(port["inner_node_id"], {})).get(port["inner_slot"])
            if taken is not None:
                found[port["name"]] = taken
        return found
    node_class = node_class_for(registry, node)
    if node_class is None:
        return {}
    declared = declared_input_types(node_class) or {}
    kinds = {
        name: _kind(kind)
        for section in ("required", "optional", "hidden")
        for name, spec in (declared.get(section) or {}).items()
        if isinstance(kind := spec[0] if isinstance(spec, (list, tuple)) and spec else spec, (str, tuple))
    }
    shapes = dict.fromkeys(file_parameter_names(node_class), "list")
    in_texts = {name: shape for name, shape in text_shapes(node_class).items() if is_looked_up(shape)}
    shapes |= in_texts
    sources = tuple(getattr(node_class, "SOURCE_KEYS", None) or ())
    if str(_typed_value(node, "source") or "").strip().lower() == "ncbi":
        shapes = {name: shape for name, shape in shapes.items() if name not in sources}
        sources = ()
    # An input step takes the whole text for one path.
    shapes |= dict.fromkeys(sources, "whole")
    whole_folder = getattr(node_class, "EXPECTED_KIND", "") == "directory"
    return {
        name: _FileInput(
            shape, kinds.get(name) == "directory" or (name in sources and whole_folder), name in sources,
            name in sources or name in in_texts or kinds.get(name) is not None,
        )
        for name, shape in shapes.items()
    }


def _typed_value(node: dict[str, Any], name: str) -> Any:
    for key in NODE_VALUE_KEYS:
        held = node.get(key)
        if isinstance(held, dict) and name in held:
            value = held[name]
            return value.get("value") if isinstance(value, dict) and "value" in value else value
    return None


def _nodes(workflow: Any) -> list[dict[str, Any]]:
    """The steps of one level, each with its id, as the dicts of *workflow* themselves."""
    raw = workflow.get("nodes") if isinstance(workflow, dict) else None
    if isinstance(raw, dict):
        for node_id, node in raw.items():
            if isinstance(node, dict):
                node.setdefault("id", str(node_id))
        raw = list(raw.values())
    return [node for node in raw or [] if isinstance(node, dict) and not is_ui_only(node.get("type"))]


# ---------------------------------------------------------------------------
# The export
# ---------------------------------------------------------------------------


@dataclass
class _Known:
    """What is known of a step's part of the pipeline before anything runs."""

    settled: bool = False
    """It is sure to run, and what it hands on is known."""
    tool: bool = False
    # Of a tool step: the folders it needs, the command and the line shown.
    command: str = ""
    shown: str = ""
    threads: int = 1
    outputs: dict[str, str | list[str] | None] = field(default_factory=dict)
    after: tuple[str, ...] = ()
    files: tuple[str, ...] = ()
    # What a value it hands on may name besides its own folder.
    passes_after: tuple[str, ...] = ()
    passes_files: tuple[str, ...] = ()


class _Export:
    def __init__(self, workflow: dict[str, Any], registry: Any, scratch: Path) -> None:
        self.registry = registry
        self.scratch = scratch
        self.relative = Relative(scratch)
        self.notes: list[str] = []
        self.support: dict[str, str] = {}
        self.files = _Files()
        self.secrets = _Secrets()
        given = copy.deepcopy(workflow)
        self._refuse_what_cannot_run(given)
        listed = _nodes(given)
        self.ids = step_ids(str(node["id"]) for node in listed if node.get("id") is not None)
        raw = given.get("nodes")
        placed = raw.items() if isinstance(raw, dict) else enumerate(raw or [])
        by_place = {str(place): str(node.get("id", place)) for place, node in placed if isinstance(node, dict)}
        self.workflow = self.secrets.leave_out(given, registry, by_place)
        for level in _levels(self.workflow):
            for node in _nodes(level):
                # What the editor shows of a step comes from the catalogue; that of a custom one names its folder here.
                node.pop("node_info", None)
        # Per step and setting, a text that may name a file and is left as it is.
        self.doubtful: dict[tuple[str, str], str] = {}
        self.file_by_name: dict[tuple[str, str], str] = {}
        self.may_name_a_place: dict[tuple[str, str], None] = {}
        self.runs_others: set[str] = set()
        self._name_the_files()

        self.plan = self._planned()
        self.known: dict[str, _Known] = {}
        self.node_outputs: dict[str, dict[str, Any]] = {}
        self.skipped: set[str] = set()
        self.empty: dict[str, set[str]] = {source: set(ports) for source, ports in self.plan.inner_outputs.items()}

    def _refuse_what_cannot_run(self, workflow: dict[str, Any]) -> None:
        if not isinstance(workflow, dict) or not _nodes(workflow):
            raise PortableError("The workflow has no step to export.")
        unknown = sorted({
            str(node.get("type")) for level in _levels(workflow) for node in _nodes(level)
            if not is_subgraph_node(node) and not node_flag(node, "muted") and node_class_for(self.registry, node) is None
        })
        if unknown:
            raise PortableError(f"These steps are not installed here: {', '.join(unknown)}. Install them and export again.")
        executor = WorkflowExecutor(
            workspace_dir=self.scratch, cache_dir=self.scratch / ".cache", registry=self.registry
        )
        try:
            semantics = executor.check_semantics(workflow, {})
        except ValueError as exc:
            raise PortableError(str(exc)) from exc
        finally:
            executor.cache.close()
        if not semantics.ok:
            raise PortableError("; ".join(violation.explanation() for violation in semantics.violations))

    def _planned(self) -> ExecutionPlan:
        workflow = in_every_text(self.workflow, lambda text: text.replace(FOLDER, self.scratch.as_posix()))
        for parameter in workflow.get("parameters") or []:
            for key in ("value", "default"):
                if isinstance(parameter, dict) and parameter.get(key) == REDACTED:
                    # The run gets it from the environment; a value that is only the mask would be refused.
                    parameter[key] = f"{REDACTED} "
        try:
            return build_execution_plan(workflow, {}, self.registry)
        except PlanError as exc:
            raise PortableError(str(exc)) from exc

    # -- files ---------------------------------------------------------------

    def _name_the_files(self) -> None:
        """Give every file of the person its place in the pipeline, everywhere the workflow names it."""
        self._name_the_files_once(copy.deepcopy(self.workflow))
        self.files.only_plain = False
        self.doubtful.clear()
        self._name_the_files_once(self.workflow)
        self.workflow = self._without_other_places(self.workflow)
        self._add_template_data()

    def _name_the_files_once(self, workflow: dict[str, Any]) -> None:
        for level, step in _levels_with_steps(workflow, self.ids):
            try:
                parameters = resolve_workflow_parameters(level.get("parameters"), {})
            except ValueError:
                parameters = {}
            for node in _nodes(level):
                step_id = step or self.ids.get(str(node.get("id")), "")
                inputs = _file_inputs(self.registry, node)
                counts = not node_flag(node, "muted") and not node_flag(node, "bypassed")
                for held in [node[key] for key in NODE_VALUE_KEYS if isinstance(node.get(key), dict)]:
                    for name in [name for name in held if name in inputs]:
                        entry = held[name]
                        wrapped = isinstance(entry, dict) and "value" in entry
                        value = entry["value"] if wrapped else entry
                        changed = self._with_files(value, inputs[name], parameters, step_id if counts else "", name)
                        held[name] = {**entry, "value": changed} if wrapped else changed
                if _runs_another_workflow(node_class_for(self.registry, node)) and counts:
                    self._name_the_inner_workflow(node, parameters, step_id)

    def _name_the_inner_workflow(self, node: dict[str, Any], parameters: dict[str, Any], step: str) -> None:
        """List the workflow file that a Sub-Workflow step opens, where the step looks for it."""
        self.runs_others.add(step)
        given = bind_workflow_parameters(_typed_value(node, "workflow_path"), parameters)
        text = given.strip() if isinstance(given, str) else ""
        if not text or REDACTED in text or _TO_FILL_IN.search(text) or _ADDRESS.match(text):
            return
        if _ABSOLUTE.match(text) or re.search(r"[\\/]", text):
            place = self.files.place(text)
            for held in (node[key] for key in NODE_VALUE_KEYS if isinstance(node.get(key), dict)):
                if "workflow_path" in held:
                    wrapped = isinstance(held["workflow_path"], dict)
                    held["workflow_path"] = {**held["workflow_path"], "value": place} if wrapped else place
        else:
            # The name of a workflow that BioNodulo keeps, or of one of its templates.
            place = f"workflows/{text}" if text.endswith(".json") else f"workflows/{text}.json"
        self.files.note(place, text, "file", step, "workflow_path")

    def _with_files(self, value: Any, taken: _FileInput, parameters: dict[str, Any], step: str, port: str) -> Any:
        if isinstance(value, list):
            return [self._with_files(item, taken, parameters, step, port) for item in value]
        if isinstance(value, dict) and taken.shape == "json":
            return {key: self._with_files(item, taken, parameters, step, port) for key, item in value.items()}
        if not isinstance(value, str):
            return value
        bound = bind_workflow_parameters(value, parameters)
        if not isinstance(bound, str):
            changed = self._with_files(bound, taken, {}, step, port)
            return value if changed == bound else changed

        def named(text: str) -> str:
            return self._named_file(text, taken, step, port)

        changed = self._in_shape(bound, taken.shape, named)
        return value if changed == bound else changed

    def _in_shape(self, text: str, shape: str, named: Callable[[str], str]) -> str:
        """*text* with each path in it, as its shape says (``core/files_read.py``), as *named* gives it.

        ``each_path`` there asks the disk whether the whole text is a file. A
        workflow may come from anybody, and an export looks at nothing it names.
        """
        if shape == "json" and text.lstrip()[:1] in ("[", "{"):
            try:
                parsed = json.loads(text)
            except (ValueError, RecursionError):
                return text
            changed = in_every_text(parsed, named)
            return text if changed == parsed else json.dumps(changed, ensure_ascii=False)
        if shape == "list" and text.lstrip()[:1] in ("[", "{"):
            return text
        pattern = TEXT_SHAPES.get(shape)
        if pattern is None or not pattern.search(text) or (shape == "list" and _is_one_path(text)):
            return named(text)

        def replaced(found: re.Match[str]) -> str:
            group = found.lastindex or 0
            piece = found.group(group)
            path = piece.strip()
            start = found.start(group) - found.start()
            whole = found.group()
            return whole[:start] + piece.replace(path, named(path), 1) + whole[start + len(piece):] if path else whole

        return pattern.sub(replaced, text)

    def _named_file(self, text: str, taken: _FileInput, step: str, port: str) -> str:
        """The path of the pipeline for *text*, a path in a file input; *text* itself when it names no file of the person."""
        path = text.strip()
        if not path or len(path) > 4096 or "\n" in path or REDACTED in path or path in (".", "..", "/"):
            return text
        if _ADDRESS.match(path):
            if step:
                self.files.note(path, path, "url", step, port)
            return text
        if _NO_PLACE_OF_A_PERSON.match(path) or path[0] in "[{":
            return text
        absolute = bool(_ABSOLUTE.match(path))
        if not absolute:
            if not taken.source and "/" not in path and "\\" not in path:
                return text  # a word the tool knows, by the engine's rule
            if taken.source and _is_example_data(path):
                if step:
                    self.files.note(path, path, "url", step, port)
                return text
            # A type the app does not know may be one of files, and a value of it may be data.
            may_be_data = taken.shape in ("path", "json") or not taken.sure
            if may_be_data and not _WRITTEN_LIKE_A_FILE.fullmatch(path):
                if taken.shape not in ("path", "json") and (_ENDING.search(path) or not re.search(r"\s", path)):
                    self._doubt(step, port, text)
                return text
        if _TO_FILL_IN.search(path) or (not taken.sure and (_PLACEHOLDER.search(path) or _SEVERAL.search(path))):
            self._doubt(step, port, text)
            return text
        place = self.files.place(path)
        if step:
            folder = taken.folder and not _ENDING.search(path)
            self.files.note(place, path, "folder" if folder or path[-1] in "\\/" else "file", step, port)
        # A text without a slash is a word to every step but one that brings files in.
        return place if taken.source or "/" in place else f"./{place}"

    def _doubt(self, step: str, port: str, text: str) -> None:
        if step and step != _OF_THE_WORKFLOW:
            self.doubtful.setdefault((step, port), " ".join(text.split()))

    def _without_other_places(self, value: Any, step: str = "", port: str = "", *, runs: bool = False) -> Any:
        """*value* without a place of this computer in any text, also in a script, a note or a title."""
        if isinstance(value, dict):
            node_id = value.get("id")
            if isinstance(value.get("type"), str) and node_id is not None and str(node_id) in self.ids and not step:
                step, runs = self.ids[str(node_id)], not (node_flag(value, "muted") or node_flag(value, "bypassed"))
            if node_id is not None and any(isinstance(value.get(key), dict) for key in NODE_VALUE_KEYS):
                port = ""  # a step, also one inside a subgraph: its settings have names of their own
            return {
                key: self._without_other_places(item, step or _OF_THE_WORKFLOW, "", runs=True)
                if key == "parameters" and not port and not step
                else self._without_other_places(
                    item, step, port if port or key in (*NODE_VALUE_KEYS, "value") else str(key),
                    runs=runs and key not in ("ui", "meta", "position"),
                )
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [self._without_other_places(item, step, port, runs=runs) for item in value]
        if not isinstance(value, str):
            return value
        whole = value.strip()
        if "\n" not in whole and re.match(_ROOT, whole) and _is_a_place(whole, whole=True):
            return self._place_for(whole, step, port, runs)
        if runs and port and step != _OF_THE_WORKFLOW and (step, port) not in self.doubtful:
            self._note_a_file_by_name(whole, step, port)

        def replaced(found: re.Match[str]) -> str:
            kind = found.lastgroup or "bare"
            # What ends a sentence is no part of the path.
            text = found[kind] if kind == "quoted" else found[kind].rstrip(".:!?")
            sure = _is_a_place(text, whole=False)
            if sure:
                start = found.start(kind) - found.start()
                return found[0][:start] + self._place_for(text, step, port, runs) + found[0][start + len(text):]
            if sure is None and runs and step != _OF_THE_WORKFLOW:
                self.may_name_a_place.setdefault((step, port))
            return found[0]

        return _PLACE_IN_TEXT.sub(replaced, value)

    def _place_for(self, text: str, step: str, port: str, runs: bool) -> str:
        """The place in the pipeline for *text*, a path of this computer that stands in any text."""
        share = text.startswith("\\\\")
        path, rest = ("//" if share else "") + re.sub(r"\\+", "/", text).lstrip("/" if share else ""), ""
        pattern = re.search(r"/[^/]*[*?{}$]", path)
        if pattern:
            # Several files, or a name that is still to be filled in: the folder they lie in is brought.
            path, rest = path[:pattern.start()], path[pattern.start():]
        place = self.files.place(path)
        if runs:
            self.files.note(place, path, "folder" if rest else "file", "" if step == _OF_THE_WORKFLOW else step, port)
        return (f"{FOLDER}/{place}" if step else place) + rest

    def _note_a_file_by_name(self, text: str, step: str, port: str) -> None:
        """Remember a text that is no file input and reads like a relative path: the step may open it in the workspace."""
        if "/" not in text or not _WRITTEN_LIKE_A_FILE.fullmatch(text) or _ABSOLUTE.match(text) or _ADDRESS.match(text):
            return
        name = text.removeprefix("./")
        if _PLACEHOLDER.search(text) or any((name, kind) in self.files.found for kind in ("file", "folder", "url")):
            return
        self.file_by_name.setdefault((step, port), text)

    def _add_template_data(self) -> None:
        """Bring the data files of the app's own templates along: no package of BioNodulo has them."""
        root = Path(__file__).resolve().parents[2]
        for entry in self.files.found.values():
            template = root / "templates" / f"{entry.original.removesuffix('.json')}.json"
            if entry.port == "workflow_path" and re.fullmatch(r"[\w-]+(?:\.json)?", entry.original) and template.is_file():
                # A Sub-Workflow step takes a template by its name.
                self._add_text(template, entry.path)
                for name in set(re.findall(r"templates/data/[\w./-]+", self.support.get(entry.path, ""))):
                    if (root / name).is_file():
                        self._add_text(root / name, name)
            if entry.kind == "url" or not _is_template_data(entry.path):
                continue
            place = root / entry.path
            for path in sorted(place.rglob("*")) if place.is_dir() else [place]:
                if path.is_file():
                    self._add_text(path, path.relative_to(root).as_posix())

    def _add_text(self, path: Path, name: str) -> None:
        why = "it is not a text file"
        try:
            if path.stat().st_size > _LARGEST_TEXT:
                why = "it is too large to go along"
            else:
                self.support[name] = path.read_bytes().decode("utf-8").replace("\r\n", "\n")
                return
        except (OSError, UnicodeDecodeError):
            pass
        self.notes.append(f"Copy the file {name} beside the pipeline yourself: {why}.")

    # -- steps ---------------------------------------------------------------

    def pipeline(self) -> PortablePipeline:
        steps: list[PortableStep] = []
        for node_id in self.plan.order:
            node = self.plan.nodes[node_id]
            node_class = node_class_for(self.registry, node)
            known = self.known[node_id] = self._known(node_id, node, node_class)
            if not node_flag(node, "muted") and not node_flag(node, "bypassed"):
                steps.append(self._step(node_id, node, node_class, known))
        if not steps:
            raise PortableError("Every step of the workflow is muted or bypassed, so there is nothing to export.")
        self._add_custom_steps()
        return self._assembled(steps)

    def _reads(self, node_id: str) -> list[str]:
        """The steps whose folders *node_id* reads: a muted or bypassed one before it has none, so those before that."""
        found: dict[str, None] = {}
        for source in self.plan.upstream_of[node_id]:
            node = self.plan.nodes[source]
            if node_flag(node, "muted"):
                continue
            found.update(dict.fromkeys(self._reads(source) if node_flag(node, "bypassed") else [source]))
        return list(found)

    def _known(self, node_id: str, node: dict[str, Any], node_class: Any) -> _Known:
        """Work out, as the preview of a run does, what *node_id* gets and hands on."""
        plan, registry = self.plan, self.registry
        step_dir = self.scratch / "results" / self.ids[node_id]
        # Shown only, for an output whose file name the run decides.
        names = list(getattr(node_class, "RETURN_NAMES", ()) or ())
        if is_subgraph_node(node):
            names = [port["name"] for port in subgraph_ports((node.get("params") or {}).get("output_ports"))]
        self.node_outputs[node_id] = {str(name): f"{step_dir.as_posix()}/{name}" for name in names}
        reads = self._reads(node_id)
        known = _Known(after=self._folders_behind(node_id, reads), files=self._files_of(node_id, reads))
        if skip_decision(
            registry, node_id, node, node_class, plan.edge_map, self.skipped, self.empty, plan.all_nodes, plan.edges,
            owner_of=plan.owner_of,
        ) is not None:
            self.skipped.add(node_id)
            return known
        settled = all(self.known[source].settled for source in plan.upstream_of[node_id])
        if node_flag(node, "bypassed"):
            inputs = resolve_inputs(registry, node_id, node, plan.edge_map, self.node_outputs, plan.workflow_parameters)
            passed_on, left_empty, _passed, _why = bypass_outputs(
                registry, node_id, node, plan.edge_map, self.node_outputs, inputs, None, plan.edges
            )
            self.node_outputs[node_id] = passed_on
            if left_empty:
                self.empty[node_id] = left_empty
            known.settled = settled
            known.passes_after, known.passes_files = known.after, known.files
            return known
        for edge in plan.edge_map[node_id]:
            settled = settled and edge_value(edge, self.node_outputs) is not NO_VALUE
        if node_class is None or is_subgraph_node(node) or node_id in plan.owner_of.values():
            known.passes_after, known.passes_files = known.after, known.files
            known.threads = max(map(self._threads, self._part(node_id)), default=1)
            return known

        kwargs = self._values(node_id, node, node_class, known.files)
        known.threads = _count(kwargs.get("threads"))
        handed_on = None
        if hasattr(node_class, "render_command"):
            handed_on = self._render(node_id, node, node_class, kwargs, step_dir, known, settled)
        elif settled:
            handed_on = self._outputs_before_the_run(node_class, kwargs, step_dir)
        fixed = (
            handed_on is not None and not routes_flow(node_class) and not continues_on_fail(node)
            and not self.relative.is_made_of_it(json.dumps(handed_on, default=str))
        )
        if fixed:
            self.node_outputs[node_id] = handed_on or {}
        known.settled = settled and fixed
        if known.settled:
            known.outputs = {name: self._output_path(value, step_dir) for name, value in self.node_outputs[node_id].items()}
        if not fixed or not self._stays_in(handed_on, step_dir):
            known.passes_after, known.passes_files = known.after, known.files
        return known

    def _stays_in(self, value: Any, step_dir: Path) -> bool:
        """Whether no text in *value* names a place of the pipeline outside of *step_dir*, such as the step's own input."""
        elsewhere = rf"{re.escape(self.scratch.as_posix())}/(?!results/{re.escape(step_dir.name)}(?![\w.-]))"
        return re.search(elsewhere, json.dumps(value, default=str, ensure_ascii=False)) is None

    def _outputs_before_the_run(self, node_class: Any, kwargs: dict[str, Any], step_dir: Path) -> dict[str, Any] | None:
        try:
            with rendering(step_dir, node_class):
                return _as_text(outputs_known_before(node_class, dict(kwargs), [], step_dir))
        except Exception:  # noqa: BLE001 - then only the run can tell
            return None

    def _values(self, node_id: str, node: dict[str, Any], node_class: Any, files: tuple[str, ...]) -> dict[str, Any]:
        """What the step's run is handed, with the paths below the scratch folder in place of the pipeline's."""
        plan = self.plan
        inputs = resolve_inputs(
            self.registry, node_id, node, plan.edge_map, self.node_outputs, plan.workflow_parameters
        )
        given = values_for_step(node_class, with_defaults(node, inputs, node_class, plan.workflow_parameters))
        hidden = declared_hidden_inputs(node_class)
        given = {name: value for name, value in given.items() if not str(name).startswith("_") or name in hidden}
        self._make_stand_ins(files)
        found = resolve_file_paths(self.scratch, node_class, without_run_plumbing(node_class, given))
        # On Windows the engine writes a file it found with backslashes.
        written = re.compile(rf"{re.escape(str(self.scratch))}(?:\\[\w.+@=-]+)*")
        return in_every_text(found, lambda text: written.sub(lambda place: place.group().replace("\\", "/"), text))

    def _make_stand_ins(self, files: tuple[str, ...]) -> None:
        """Empty files where the person's will be: the engine writes a path in full only when something is there."""
        for path in files:
            place = self.scratch / path
            if place.exists():
                continue
            place.parent.mkdir(parents=True, exist_ok=True)
            if (path, "folder") in self.files.found:
                place.mkdir()
            else:
                place.touch()

    def _render(
        self, node_id: str, node: dict[str, Any], node_class: Any, kwargs: dict[str, Any], step_dir: Path,
        known: _Known, settled: bool,
    ) -> dict[str, Any] | None:
        """Render the step's command the way its run does; returns what it hands on when that is known before the run."""
        node_out = step_dir / str(node_class.NODE_ID)
        node_out.mkdir(parents=True, exist_ok=True)
        values = {**kwargs, "output": node_out.as_posix(), "output_dir": node_out.as_posix()}
        planned: Any = None
        planned_names: dict[str, Any] | None = None
        handed_on: dict[str, Any] | None = None
        command: str | list[str] | None = None
        valid: Any = False
        with rendering(step_dir, node_class) as look:
            try:
                valid = node_class.VALIDATE_INPUTS(values)
            except Exception as exc:  # noqa: BLE001 - the run will say it to the person
                valid = str(exc)
            checked_on_disk = look.outside
            try:
                planned = node_class.PLAN_OUTPUTS(values, step_dir)
                handed_on = _as_text(outputs_known_before(node_class, dict(values), planned, step_dir))
                planned_names = _as_text(outputs_by_name(node_class, planned))
                look.in_full = False
                command, _shown = render_command_for_run(node_class, values)
            except Exception as exc:  # noqa: BLE001 - it can depend on what only the run knows
                logger.debug("%s cannot be rendered before the run: %s", node_id, exc)
        made = list(step_dir.rglob("*"))
        if planned_names is not None and handed_on is None:
            self.node_outputs[node_id] = planned_names
        if not command:
            return handed_on
        plain = (
            settled
            and isinstance(node_class, type) and issubclass(node_class, CommandNode)
            and node_class.run is CommandNode.run
            and not any(
                _overrides(node_class, hook)
                for hook in ("PREPARE_EXECUTION", "CHECK_FILES", "VERIFY_OUTPUTS", "REQUIRED_OUTPUT_PATHS")
            )
            and external_binary.spec_for(node_class) is None
            and not node_class.WORKING_DIR
            and valid is True and not checked_on_disk and not look.outside
            # A path the class asked for from the root of the disk has a reason, and there is none before the run.
            and not look.in_full
            and not any(step == self.ids[node_id] for step, _port in self.doubtful)
            and not inputs_without_a_value(node_class, kwargs)
            and not inline_output_validation_rules(node)
            and not continues_on_fail(node)
            and not routes_flow(node_class)
            and isinstance(planned, (list, tuple))
            and self._stays_in([str(path) for path in _as_text(planned)], step_dir)
            and not any(path.is_file() or path.is_symlink() for path in made)
        )
        folders = sorted({path for path in made if path.is_dir()} | {node_out})
        in_own = bool(node_class.RUN_IN_NODE_OUTPUT_DIR) if hasattr(node_class, "RUN_IN_NODE_OUTPUT_DIR") else False
        working = f"results/{self.ids[node_id]}" + (f"/{node_class.NODE_ID}" if in_own else "")
        if node_class.REQUIRES_EXTERNAL_TOOLS and not any(path.is_file() for path in made):
            # Not when it starts a script that rendering wrote: the next one has another name.
            known.shown = self._shown_line(command, working)
        if plain:
            line = self._tool_line(node_class, command, [Path(path) for path in planned], folders, working)
            if line is not None:
                known.tool, known.command = True, self._checks_of(known.files, line) + line
                direct = {self.ids[source] for source in self._reads(node_id)}
                known.after = tuple(step for step in known.after if step in direct or _names(line, f"results/{step}"))
        return handed_on

    def _checks_of(self, files: tuple[str, ...], line: str) -> str:
        """The start of a tool's command that stops it at a packed file of the person that breaks off.

        The engine reads such a file to its end before each step, because many
        tools take the place where it breaks off for its end. With -f a file
        that is not packed passes, and 2 is the word of gzip about a few bytes
        behind the packed data: BioNodulo takes both too.
        """
        packed = [
            path for path in files
            if path.lower().endswith((".gz", ".bgz", ".tgz")) and (path, "file") in self.files.found and _names(line, path)
        ]
        if not packed:
            return ""
        return (
            f"(for file in {shlex.join(packed)}; do gzip -cdf \"$file\" > /dev/null; [ $? -ne 1 ] || "
            '{ echo "$file breaks off: it is not complete, or damaged" >&2; exit 1; }; done) && '
        )

    def _shown_line(self, command: str | list[str], working: str) -> str:
        written = self._written(command, working)
        if written is None:
            return ""
        line = written if isinstance(written, str) else shlex.join(written)
        return " ".join(line.split()) if "\n" in line else line

    def _written(self, command: str | list[str], working: str) -> str | list[str] | None:
        if isinstance(command, str):
            return self.relative.written(command, working)
        words = [self.relative.written(str(word), working) for word in command]
        return None if None in words else [str(word) for word in words]

    def _tool_line(
        self, node_class: type[CommandNode], command: str | list[str], planned: list[Path], folders: list[Path],
        working: str,
    ) -> str | None:
        """The command line of a tool step as ``CommandNode.run`` runs it, None when the engine has to run it."""
        written = self._written(command, working)
        if not written or REDACTED in (text := written if isinstance(written, str) else "\0".join(written)) or "\n" in text:
            return None
        if _LEAVES_ITS_FOLDER.search(written if isinstance(written, str) else " ".join(written)):
            # Paths from the working folder lead nowhere from another one, and nowhere from a link.
            return None
        line, several = shell_line(written)
        redirections = []
        target: str | None
        for index, operator in ((node_class.STDOUT_OUTPUT_INDEX, ">"), (node_class.STDERR_OUTPUT_INDEX, "2>")):
            if index is None:
                continue
            if isinstance(index, bool) or not 0 <= index < len(planned):
                return None
            target = self.relative.written(planned[index].as_posix(), working)
            if target is None:
                return None
            redirections.append(f" {operator} {shlex.quote(target)}")
        if redirections and several:
            line = f"( {line} )"
        line += "".join(redirections)
        settings = []
        for name, given in (node_class.ENV_VARS or {}).items():
            value = self.relative.written(str(given), working)
            if value is None or not re.fullmatch(r"[A-Za-z_]\w*", name):
                return None
            settings.append(f"export {name}={shlex.quote(value)} && ")
        made = [self.relative.written(path.as_posix(), "") for path in folders]
        # The parents come with the deepest ones.
        deepest = [path for path in made if path and not any(other and other.startswith(f"{path}/") for other in made)]
        results = [self.relative.written(path.as_posix(), "") for path in planned]
        if None in results:
            return None
        checks = "".join(f" && test -e {shlex.quote(str(path))}" for path in dict.fromkeys(results))
        return (
            f"mkdir -p {shlex.join(deepest)} && (cd {shlex.quote(working)} && {''.join(settings)}{line}){checks}"
        )

    def _output_path(self, value: Any, step_dir: Path) -> str | list[str] | None:
        if isinstance(value, (list, tuple)):
            paths = [self._output_path(item, step_dir) for item in value]
            return [str(path) for path in paths] if paths and all(isinstance(path, str) for path in paths) else None
        if not isinstance(value, str) or not value.startswith(f"{step_dir.as_posix()}/"):
            return None
        return value[len(self.scratch.as_posix()) + 1:]

    def _part(self, node_id: str) -> list[dict[str, Any]]:
        """The nodes one step runs: itself, and at any depth what a loop or Try/Catch runs in its body."""
        found, pending = {node_id: None}, [node_id]
        while pending:
            control = pending.pop()
            body = set(self.plan.loop_bodies.get(control, set())).union(*self.plan.try_catch_regions.get(control, {}).values())
            pending += [inner for inner in body if inner not in found]
            found.update(dict.fromkeys(sorted(body)))
        nodes = [self.plan.all_nodes[found_id] for found_id in found]
        return [node for node in nodes if not node_flag(node, "muted")]

    def _threads(self, node: dict[str, Any]) -> int:
        """The threads a node asks for; of a subgraph the most a step inside it does."""
        inner = (node.get("params") or {}).get("workflow") if is_subgraph_node(node) else None
        if isinstance(inner, dict):
            return max(map(self._threads, _nodes(inner)), default=1)
        node_class = node_class_for(self.registry, node)
        given = with_defaults(node, {}, node_class, self.plan.workflow_parameters)
        return _count(values_for_step(node_class, given).get("threads"))

    def _folders_behind(self, node_id: str, reads: list[str]) -> tuple[str, ...]:
        """The folders of *reads*, and those a value one of them hands on may name."""
        found: dict[str, None] = {}
        for source in reads:
            found[self.ids[source]] = None
            if self._may_pass_a_path_on(source, node_id):
                found.update(dict.fromkeys(self.known[source].passes_after))
        order = {self.ids[node]: place for place, node in enumerate(self.plan.order)}
        return tuple(sorted(found, key=order.__getitem__))

    def _files_of(self, node_id: str, reads: list[str]) -> tuple[str, ...]:
        """The person's files the step reads: those its own part of the workflow names, and those handed on to it."""
        part = json.dumps(
            bind_workflow_parameters(self._part(node_id), self.plan.workflow_parameters), ensure_ascii=False, default=str
        )
        named = {path for node in self._part(node_id) for path in self.files.read_by.get(self.ids.get(str(node.get("id")), ""), ())}
        found = {
            path: None for path, kind in self.files.found
            # Without a folder in front, a name may be any word of the workflow.
            if kind != "url" and (path in named or ("/" in path and _names(part, path)))
        }
        for source in reads:
            if self._may_pass_a_path_on(source, node_id):
                found.update(dict.fromkeys(self.known[source].passes_files))
        return tuple(found)

    def _may_pass_a_path_on(self, source: str, reader: str) -> bool:
        """Whether a value *reader* gets from *source* may name a file that *source* did not make itself."""
        node_class = node_class_for(self.registry, self.plan.nodes[source])
        if is_subgraph_node(self.plan.nodes[source]) or node_class is None:
            return True
        types = dict(zip(getattr(node_class, "RETURN_NAMES", ()) or (), getattr(node_class, "RETURN_TYPES", ()) or ()))
        ports = {
            edge_source_port(edge) for edge in self.plan.edges
            if edge_source(edge) == source and edge_target_port(edge) is not None
        }
        return any(str(types.get(port)).upper() not in _NUMBERS for port in ports) or not ports

    # -- what a step needs ---------------------------------------------------

    def _step(self, node_id: str, node: dict[str, Any], node_class: Any, known: _Known) -> PortableStep:
        step_id = self.ids[node_id]
        part = self._part(node_id)
        ui = node.get("ui")
        title = ui.get("title") if isinstance(ui, dict) else ""
        classes = [node_class_for(self.registry, inner) for inner in nodes_at_every_level({"nodes": part})]
        command = known.command if known.tool else (
            '"${BIONODULO_PYTHON:-python}" -m bionodulo.converter.run_step '
            f"--workflow workflow.json --step {step_id} --results results"
        )
        return PortableStep(
            id=step_id,
            node_id=node_id,
            label=" ".join(str(title or getattr(node_class, "DISPLAY_NAME", "") or node.get("type") or node_id).split()),
            kind="tool" if known.tool else "engine",
            command=command,
            shown="" if known.tool else known.shown,
            after=known.after,
            files=known.files,
            folder=f"results/{step_id}",
            outputs=known.outputs or {str(name): None for name in self._ports(node, node_class)},
            packages=self._packages(node_id, part),
            needs_bionodulo=not known.tool,
            threads=known.threads,
            memory_mb=None,
            gpu=any(self._needs_gpu(inner, top) for inner, top in _with_level(part)),
            linux_only=any(bool(getattr(found, "LINUX_ONLY", "")) for found in classes),
        )

    @staticmethod
    def _ports(node: dict[str, Any], node_class: Any) -> list[str]:
        if is_subgraph_node(node):
            return [port["name"] for port in subgraph_ports((node.get("params") or {}).get("output_ports"))]
        return list(getattr(node_class, "RETURN_NAMES", ()) or ())

    def _needs_gpu(self, node: dict[str, Any], top: bool) -> bool:
        return bool(getattr(node_class_for(self.registry, node), "REQUIRES_GPU", False)) and not explicit_dorado_cpu_mode(
            node, self.plan.edges, nested=not top, node_id=str(node.get("id", ""))
        )

    def _packages(self, node_id: str, part: list[dict[str, Any]]) -> tuple[str, ...]:
        """The packages of the step alone with the versions the app pins, as conda writes them."""
        try:
            environment = workflow_to_environment_plan({"nodes": part}, self.registry)
            identities = [
                identity for node in nodes_at_every_level({"nodes": part})
                if (identity := node_environment_identity(node, self.registry, environment.named_versions))
            ]
        except ValueError as exc:
            raise PortableError(str(exc)) from exc
        found: dict[str, str] = {}
        for identity in identities:
            for package, constraint in identity["packages"].items():
                spec = _conda_spec(package, constraint)
                if found.setdefault(package, spec) != spec:
                    self.notes.append(
                        f"The steps inside {self.ids[node_id]} use {package} in two versions ({found[package]} and {spec}). "
                        "BioNodulo keeps them apart; here they share one environment, which holds the first."
                    )
        return tuple(found[package] for package in sorted(found))

    # -- the rest ------------------------------------------------------------

    def _add_custom_steps(self) -> None:
        """Bring the code of the person's own steps along, with what that code names of the folder it lies in."""
        classes = {
            node_class: None for level in _levels(self.workflow) for node in _nodes(level)
            if is_custom_step(node_class := node_class_for(self.registry, node))
        }
        if self.runs_others:
            # Which steps the other workflow has is known when it runs.
            classes.update({self.registry.get(node_type): None for node_type in self.registry.custom_node_ids()})
        pending: list[tuple[Path, Path | None]] = []
        for node_class in classes:
            # A class may come from one in another file of the person.
            for owner in dict.fromkeys((node_class, *(owner for owner in node_class.__mro__ if custom_folder_of(owner)))):
                source = getattr(sys.modules.get(owner.__module__), "__file__", None)
                if not source:
                    raise PortableError(
                        f"The code of your own step '{node_class.NODE_ID}' was not found, so it cannot go along."
                    )
                found_in = custom_folder_of(owner)
                folder = Path(found_in) if found_in else None
                pending.append((_package_of(Path(source), folder), folder))
        added: set[Path] = set()
        while pending:
            root, folder = pending.pop(0)
            if root in added:
                continue
            added.add(root)
            code = []
            for path in [root] if root.is_file() else sorted(root.rglob("*")):
                inside = path.relative_to(folder or root.parent).parts
                if path.is_file() and not any(part.startswith(".") or part == "__pycache__" for part in inside):
                    name = "/".join(("custom_nodes", *inside))
                    self._add_text(path, name)
                    code += [self.support[name]] if name.endswith(".py") and name in self.support else []
            if code and folder is not None:
                text = "\n".join(code)
                pending += [
                    (entry, folder) for entry in sorted(folder.iterdir())
                    if entry not in added and not entry.name.startswith((".", "__")) and _mentions(text, entry)
                ]
        if added:
            self.notes.append(
                "The code of your own steps is in custom_nodes/ as you wrote it. Look through it for passwords and "
                "private paths before you share the pipeline, and install what it imports besides BioNodulo. Each step "
                "gets the folders of the steps it is linked to and keeps only its own, so a file it writes beside its "
                "input, such as an index, does not reach the step after it."
            )

    def _assembled(self, steps: list[PortableStep]) -> PortablePipeline:
        files = tuple(self.files.found.values())
        stored_keys = dict(self._stored_key_pairs())
        secrets = tuple(dict.fromkeys([*(entry["variable"] for entry in self.secrets.entries), *stored_keys]))
        plan = {
            "version": 1,
            "steps": {
                step.id: {
                    "node": step.node_id, "kind": step.kind, "threads": step.threads,
                    **({"outputs": self._stored_outputs(step.node_id)} if step.kind == "tool" else {}),
                }
                for step in steps
            },
            "files": [entry.path for entry in files if entry.kind != "url"],
            **({"secrets": self.secrets.entries} if self.secrets.entries else {}),
            **({"stored_keys": stored_keys} if stored_keys else {}),
        }
        name = " ".join(str(self.workflow.get("name") or "").split()) or "BioNodulo workflow"
        return PortablePipeline(
            name=name,
            slug=_ascii(name, "_").lower()[:60].strip("_") or "workflow",
            steps=tuple(steps),
            files=files,
            workflow={**self.workflow, PLAN_KEY: plan},
            support=self.support,
            secrets=secrets,
            notes=tuple(dict.fromkeys([*self._plain_notes(steps, files), *self.notes])),
            package_spec=_package_spec(),
        )

    def _stored_outputs(self, node_id: str) -> dict[str, Any]:
        """The outputs of a tool step as the steps behind it read them (:class:`~bionodulo.converter.run_step.Places`)."""
        start = f"{self.scratch.as_posix()}/"
        return in_every_text(
            self.node_outputs[node_id], lambda text: f"./{text[len(start):]}" if text.startswith(start) else text
        )

    def _plain_notes(self, steps: list[PortableStep], files: tuple[PortableFile, ...]) -> Iterator[str]:
        for entry in files:
            if entry.kind == "url":
                continue
            if entry.path in self.support or any(name.startswith(f"{entry.path}/") for name in self.support):
                continue
            renamed = "" if entry.original == entry.path else f" (in the workflow: {entry.original})"
            reader = f"step {entry.step} reads it" if entry.step else "a parameter of the workflow names it"
            yield f"Put the {entry.kind} {entry.path}{renamed} beside the pipeline: {reader}."
        downloads = [entry for entry in files if entry.kind == "url"]
        if downloads:
            yield "These steps download their data themselves and need the internet: " + ", ".join(
                dict.fromkeys(entry.step for entry in downloads)
            ) + "."
        for secret in self.secrets.entries:
            yield f"Set the environment variable {secret['variable']} to the credential for {secret['what']}. It is in no file."
        for step_id in sorted(self.runs_others):
            # Only BioNodulo has the workflows that are saved in it, and the export looks into none.
            yield (
                f"Step {step_id} runs another workflow. Export that from BioNodulo as JSON for the file named above. Files "
                "that the other workflow names are not listed here, and a step does not get them: let it read addresses, or "
                "use a subgraph in its place."
            )
        for (step_id, port), text in self.doubtful.items():
            yield (
                f"The setting {port} of step {step_id} holds '{text}'. If that names files, the step will not find them: "
                "bring them into the workflow with an input step and export again."
            )
        for (step_id, port), text in self.file_by_name.items():
            yield (
                f"The setting {port} of step {step_id} holds '{text}', perhaps the name of a file. A pipeline program that "
                "runs each step in a folder of its own does not bring it: use a file input for it."
            )
        for step_id, port in self.may_name_a_place:
            yield (
                f"The setting {port} of step {step_id} holds a text that may name a place of the computer the workflow was "
                "made on. It was left as it is: look whether it has to change."
            )
        for step in steps:
            programs = self._programs_to_install(step)
            if programs:
                yield (
                    f"Step {step.id} starts {', '.join(programs)}, which no conda package brings: install it yourself and "
                    "put it on the PATH."
                )
        keeps = [step.id for step in steps if hasattr(node_class_for(self.registry, self.plan.nodes[step.node_id]), "_cache_dir")]
        if keeps:
            yield (
                f"Cache Control and Memoize keep nothing from one run of the pipeline to the next, and know only what the "
                f"steps before them have stored: {', '.join(keeps)}."
            )
        for variable, name in self._stored_key_pairs():
            yield f"Set the environment variable {variable} to the key that BioNodulo keeps under the name {name}."
        beside = {
            step.id: names for step in steps for names in [self._reads_beside(step.node_id)] if names and step.files
        }
        for step_id, endings in beside.items():
            yield f"Step {step_id} also reads files beside its inputs when they are there: put them in the same folder ({endings})."
        bypassed = [self.ids[node_id] for node_id, node in self.plan.nodes.items() if node_flag(node, "bypassed")]
        if bypassed:
            yield f"Bypassed steps are left out and pass their input on, as in BioNodulo: {', '.join(bypassed)}."
        muted = [self.ids[node_id] for node_id, node in self.plan.nodes.items() if node_flag(node, "muted")]
        if muted:
            yield f"Muted steps are left out; a step behind one is skipped, as in BioNodulo: {', '.join(muted)}."
        if any(step.needs_bionodulo for step in steps):
            yield (
                "The steps that call bionodulo.converter.run_step are run by the engine of BioNodulo, which decides, "
                "checks and skips exactly as in the app. Tool steps run without it."
            )

    def _programs_to_install(self, step: PortableStep) -> list[str]:
        """The programs a step starts and no package of the export brings."""
        found: dict[str, None] = {}
        for node in nodes_at_every_level({"nodes": self._part(step.node_id)}):
            node_class = node_class_for(self.registry, node)
            if (
                step.packages or not getattr(node_class, "REQUIRES_EXTERNAL_TOOLS", False)
                or external_binary.spec_for(node_class) is not None
            ):
                continue
            named = list(getattr(node_class, "REQUIRED_EXECUTABLES", None) or ())
            written = getattr(node_class, "COMMAND", None)
            if not named and is_custom_step(node_class) and isinstance(written, (list, tuple)) and written:
                named = [str(written[0])]
            found.update(dict.fromkeys(name for name in map(str, named) if re.fullmatch(r"[\w.+-]+", name)))
        return [name for name in found if name not in _ON_EVERY_COMPUTER]

    def _stored_key_pairs(self) -> Iterator[tuple[str, str]]:
        for name in dict.fromkeys(_stored_keys_named(self.workflow)):
            yield f"BIONODULO_API_SECRETS__{_ascii(name, '_').upper()}", name

    def _reads_beside(self, node_id: str) -> str:
        beside = getattr(node_class_for(self.registry, self.plan.nodes[node_id]), "FILES_BESIDE", None) or {}
        return ", ".join(dict.fromkeys(ending for endings in beside.values() for ending in (
            (endings,) if isinstance(endings, str) else endings
        )))


_NUMBERS = frozenset({"INT", "FLOAT", "BOOLEAN"})
# Code of a person, or a table beside it, is text of a few kilobytes; what is larger is data.
_LARGEST_TEXT = 5 * 1024 * 1024
_ON_EVERY_COMPUTER = frozenset({
    "awk", "bash", "cat", "cp", "cut", "echo", "env", "grep", "gzip", "head", "ln", "mkdir", "mv", "paste", "printf", "sed",
    "sh", "sort", "tail", "tar", "tee", "touch", "tr", "uniq", "wc",
})
# A command that changes its folder, makes a link or names a file by an address needs paths from the root of the disk.
_LEAVES_ITS_FOLDER = re.compile(
    r"(?<![\w.-])(?:cd|pushd|ln)\s|\b(?:chdir|setwd|symlink|symlink_to)\b|--chdir\b|(?<!\w)file:[./]"
    r"|(?<![\w.-])(?:env|git|g?make|ninja|tar)\s(?:[^|;&]*\s)?(?:-\w*C|--directory)"
)


def _levels(workflow: Any) -> Iterator[dict[str, Any]]:
    """*workflow* and every workflow inside one of its subgraphs."""
    for level, _step in _levels_with_steps(workflow, {}):
        yield level


def _levels_with_steps(workflow: Any, ids: Mapping[str, str], step: str = "") -> Iterator[tuple[dict[str, Any], str]]:
    """Every level, with the step of the outermost level it stands in ("" for that level itself)."""
    if not isinstance(workflow, dict):
        return
    yield workflow, step
    for node in _nodes(workflow):
        params = node.get("params")
        if is_subgraph_node(node) and isinstance(params, dict):
            yield from _levels_with_steps(params.get("workflow"), ids, step or ids.get(str(node.get("id")), ""))


def _with_level(part: list[dict[str, Any]]) -> Iterator[tuple[dict[str, Any], bool]]:
    """The nodes of one step at every level, each with whether it stands at the outermost one."""
    top = {id(node) for node in part}
    for node in nodes_at_every_level({"nodes": part}):
        yield node, id(node) in top


def _overrides(node_class: type[CommandNode], hook: str) -> bool:
    return getattr(getattr(node_class, hook), "__func__", None) is not getattr(getattr(CommandNode, hook), "__func__", None)


def _count(value: Any) -> int:
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return 1


def _as_text(value: Any) -> Any:
    """*value* with each path as text with slashes; None stays None."""
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {name: _as_text(item) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_as_text(item) for item in value) if type(value) in (list, tuple) else value
    return value


def _names(text: str, path: str) -> bool:
    """Whether *path* stands in *text* by itself, not as the beginning of a longer name."""
    return re.search(rf"(?<![\w.-]){re.escape(path)}(?![\w-]|\.\w)", text) is not None


def _conda_spec(package: str, constraint: str | dict[str, str]) -> str:
    fields = constraint if isinstance(constraint, dict) else {"version": constraint}
    version = fields["version"].removeprefix("==").strip()
    if version in ("", "*"):
        spec = package
    elif version[0] in "<>!~=":
        spec = f"{package}{version}"
    else:
        spec = f"{package}={version}" + (f"={fields['build']}" if "build" in fields else "")
    return f"{fields['channel']}::{spec}" if "channel" in fields else spec


def _package_of(source: Path, folder: Path | None) -> Path:
    """The file, or the outermost package folder below *folder*, that brings the module of *source*."""
    root = source.resolve()
    while root.parent != folder and ((root.parent / "__init__.py").is_file() or (root.parent / "bionodulo.toml").is_file()):
        root = root.parent
    return root


def _mentions(code: str, entry: Path) -> bool:
    """Whether *code* imports *entry*, a file or folder beside it, or has its name in a text."""
    name = re.escape(entry.stem if entry.suffix == ".py" else entry.name)
    imported = rf"\b(?:import|from)\s+(?:[\w.]+\s*,\s*)*{name}\b|[\"']{name}(?:\.py)?[\"'/\\]"
    return re.search(imported, code) is not None


def _runs_another_workflow(node_class: Any) -> bool:
    return hasattr(node_class, "_resolve_workflow_path")


_REFERENCE = re.compile(re.escape(CREDENTIAL_REFERENCE_PREFIX) + r"([^\s,;\"'\\]+)", re.IGNORECASE)


def _stored_keys_named(workflow: dict[str, Any]) -> list[str]:
    """The names of the keys BioNodulo keeps that the steps ask for."""
    from bionodulo.contract.secret_keys import STORED_SECRET_NAME_PARAMETERS

    found: list[str] = []
    for level in _levels(workflow):
        for node in _nodes(level):
            held = {key: node[key] for key in NODE_VALUE_KEYS if key in node}
            found += _REFERENCE.findall(json.dumps(held, ensure_ascii=False, default=str))
            for name in STORED_SECRET_NAME_PARAMETERS.get(str(node.get("type")), ()):
                value = _typed_value(node, name)
                if isinstance(value, str) and value and value != REDACTED:
                    found.append(value)
    return found


__all__ = [
    "PortableError", "PortableFile", "PortablePipeline", "PortableStep", "portable_pipeline", "step_ids", "without_plan",
]
