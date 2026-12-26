"""The files a workflow names that a cloud machine does not have.

A cloud run starts on an empty machine. It has the files uploaded with the
run, the application's own templates/data, the example data the input steps
fetch, and whatever a web address leads to. A step that names any other file
fails there, after the machine was started and paid for, so the website asks
for this list (``preflight.cloud_missing_files`` of POST /api/workflow/validate)
and refuses the run when it is not empty.

The rule would rather miss a file than refuse a run that works:

* Only the values a run is sure to read count. A step that is muted,
  bypassed or set to continue on failure is left out with everything inside
  it, and so is every step behind a muted or bypassed one or behind a step
  that decides at run time where its data goes (If, Switch, Gate, Try/Catch).
  The steps in the body of a loop count.
* Only inputs declared as a file or a folder are judged, and texts of which
  the step's class says where a file stands in them (``FILES_IN_TEXT``, the
  shapes in bionodulo/core/files_read.py): the file in ``scores.tsv:delta`` is
  named by itself. A path in any other text field, a command or a script is
  not seen.
* A text that may be something else (a name, a placeholder the step fills in,
  a place of the machine itself) is not taken for a missing file.

It can refuse a run that might work in one case: a step names a relative path
that an earlier step writes into the workspace, without a link between the two.

A file inside a longer text is named and not uploaded (``whole_value`` false).
The worker replaces whole texts only, by keys the website has checked against
the person's uploads, and a path written into the middle of a text would have
to follow the rules of that text: the name of an upload can hold the comma,
the colon or the quote that ends the path there.

A web address counts as held here. Whether the step that holds it can do
anything with it is a second question about the same values, asked by
:func:`unfetchable_addresses` for every run, not only one in the cloud.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path
from types import MappingProxyType
from typing import Any, NamedTuple

from bionodulo.contract.preflight import CLOUD_FILE_TYPES, CLOUD_FOLDER_TYPES
from bionodulo.core.files_read import is_looked_up, paths_in, text_shapes
from bionodulo.core.paths import resolve_inside
from bionodulo.workflow.graph import WorkflowGraph, reachable
from bionodulo.workflow.ui_nodes import node_flag, port_types
from bionodulo.workflow.validation import (
    MAX_SUBGRAPH_DEPTH,
    SUBGRAPH_NODE_TYPE,
    WORKFLOW_PARAMETER_REFERENCE_RE,
    subgraph_inner_workflow,
)

# Shapes of a text that may as well hold data: a value to compare, the names in
# a JSON list. Only what is written like a file is taken for one there: a full
# path or a single word, with an ending and without a character that no file
# name holds. The editor has the same pattern (web/src/utils/workflowFiles.ts).
_FILE_OR_DATA = frozenset({"path", "json"})
_WRITTEN_LIKE_A_FILE = re.compile(
    r"""(?:(?:~?[/\\]|[A-Z]:[/\\])[^<>"|?*=\r\n]*|[^\s<>"|?*=]+)\.[A-Z][A-Z0-9]*""", re.IGNORECASE
)
# Shapes in which each file stands behind a name: a text without one names none.
_BEHIND_A_NAME = frozenset({"name path", "name:path"})
# Tool steps that open files only, so an address among the files is sure to fail.
_OPENS_FILES_ONLY = frozenset({"campaign_config_builder"})

# Types of data files that some steps also use for a word (gtf22, NA12878). An
# input of one counts as a file input, and as in every tool step a text without
# a slash is then taken for a word. They are not among the types of the
# contract, whose lists say that any value is a file; the editor keeps the same
# list (FILE_OR_WORD_TYPES in web/src/utils/workflowFiles.ts), and
# tests/fixtures/cloud_file_cases.json, which both read, holds the two together.
FILE_OR_WORD_TYPES: frozenset[str] = frozenset({"GFF3", "TGZ", "PAF", "HMM", "TXT"})

# What a text the worker replaces by an uploaded file becomes here. It reads
# as an address, so it is held, also at the start of a longer path.
_UPLOADED = "uploaded://file"

# An address has a scheme of two letters or more: C:// is a drive.
_ADDRESS = re.compile(r"(?!file:)[a-z][a-z0-9+.-]+://", re.IGNORECASE)
# file:// is its own case: the engine refuses the scheme outright, so the text
# is an address that fails, not a file name the machine might have.
_FILE_ADDRESS = re.compile(r"file://", re.IGNORECASE)
# {{name}}, {name}, $NAME or ${NAME}: something still to be filled in.
_PLACEHOLDER = re.compile(r"\{\s*[A-Za-z_][\w.-]*\s*\}|\$\{?[A-Za-z_]")
# Folders of the machine itself: what they hold there is not known here.
_MACHINE_PLACE = re.compile(r"/(?:tmp|dev|usr|opt|etc|proc|app|var|bin|lib|lib64)(?:/|$)")
_SEVERAL = re.compile(r"[,;\t]")
_MAX_PATH_LENGTH = 4096

_TEMPLATE_DATA = "templates/data/"
_TEMPLATE_DATA_DIR = Path(__file__).resolve().parents[2] / "templates" / "data"

# A value that only the run will know (a link, a placeholder), and no value at all.
_UNKNOWN: Any = object()
_NOT_SET: Any = object()


class _Given(NamedTuple):
    """A value as the workflow holds it, and the parameters of the level it stands in."""

    raw: Any
    parameters: dict[str, Any]

    @property
    def bound(self) -> Any:
        from bionodulo.execution.engine.inputs import bind_workflow_parameters

        return bind_workflow_parameters(self.raw, self.parameters)


def files_the_cloud_lacks(
    workflow: dict[str, Any],
    registry: Any,
    *,
    parameters: dict[str, Any] | None = None,
    uploaded: Collection[str] = (),
) -> list[dict[str, Any]]:
    """The files a cloud run of *workflow* would not find, as ``CloudMissingFile`` entries in workflow order.

    *parameters* are the run's values of the workflow parameters and
    *uploaded* the texts the worker replaces by an uploaded file: every text
    of the workflow and of the parameters that equals one of them, whole and
    exact, before any parameter is bound.
    """
    if uploaded:
        keys = frozenset(uploaded)
        workflow = _with_uploads(workflow, keys)
        parameters = _with_uploads(parameters, keys)
    return [
        {
            "node": "/".join(path),
            "titles": list(titles),
            "input": missing.input,
            "path": missing.path,
            "kind": missing.kind,
            "whole_value": missing.whole_value,
        }
        for path, titles, step in _steps_sure_to_run(_Level.read(workflow, registry, parameters))
        for missing in dict.fromkeys(step.missing_files())
    ]


class StepAddress(NamedTuple):
    """An address in a file input of a step that cannot fetch it, or probably cannot."""

    path: tuple[str, ...]
    """The ids of the subgraphs around the step, the outermost first, and the step's own."""
    type: str
    input: str
    scheme: str
    fetches: bool
    """The step is an input step: it fetches addresses, but none of this scheme."""
    certain: bool
    """The step fails. Otherwise it is a tool, and a few of them open an address themselves."""
    reads_locally: bool = False
    """The step's own source is set to a file on the computer, so it reads the address as a path."""


def unfetchable_addresses(
    workflow: dict[str, Any],
    registry: Any,
    *,
    parameters: dict[str, Any] | None = None,
    uploaded: Collection[str] = (),
) -> list[StepAddress]:
    """The addresses that steps of *workflow* hold and cannot fetch, in workflow order, one per input and scheme.

    *parameters* and *uploaded* as in :func:`files_the_cloud_lacks`, but
    without *parameters* the run's values are not known, and a text with a
    ``{{name}}`` in it is not judged. Nothing is said of an input step from
    outside the application, or of one that resolves its source in its own
    way: it may fetch what the built-in ones do not.
    """
    if uploaded:
        keys = frozenset(uploaded)
        workflow = _with_uploads(workflow, keys)
        parameters = _with_uploads(parameters, keys)
    level = _Level.read(workflow, registry, parameters, settled=parameters is not None)
    return [
        StepAddress(path, step.type, *address)
        for path, _titles, step in _steps_sure_to_run(level)
        for address in dict.fromkeys(step.addresses())
    ]


def _with_uploads(value: Any, keys: frozenset[str]) -> Any:
    """*value* with every text the worker replaces replaced: whole texts at any depth, never the names of fields."""
    if isinstance(value, dict):
        return {key: _with_uploads(item, keys) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_uploads(item, keys) for item in value]
    return _UPLOADED if isinstance(value, str) and value in keys else value


# ---------------------------------------------------------------------------
# The levels of a workflow, and which steps of them are sure to run
# ---------------------------------------------------------------------------


@dataclass(eq=False)
class _Level:
    """One level of the workflow, its parameter values and the levels inside its subgraphs."""

    graph: WorkflowGraph
    parameters: dict[str, Any]
    inner: dict[str, _Level] = field(default_factory=dict)
    # False while the run may still give the parameters other values.
    settled: bool = True

    @classmethod
    def read(
        cls, workflow: dict[str, Any], registry: Any, run_values: Any, depth: int = 0, *, settled: bool = True
    ) -> _Level:
        from bionodulo.execution.engine.inputs import resolve_workflow_parameters

        try:
            parameters = resolve_workflow_parameters(workflow.get("parameters"), run_values)
        except ValueError:
            parameters = {}  # such a run is refused for its parameters
        level = cls(WorkflowGraph.read(workflow, registry), parameters, settled=settled)
        if depth < MAX_SUBGRAPH_DEPTH:
            for node_id, node in level.graph.nodes.items():
                embedded = subgraph_inner_workflow(node) if node.get("type") == SUBGRAPH_NODE_TYPE else None
                if embedded is not None:
                    # An inner workflow knows only the parameters it declares itself.
                    level.inner[node_id] = cls.read(embedded, registry, None, depth + 1)
        return level

    @cached_property
    def linked(self) -> set[tuple[str, str | None]]:
        return {(link.ref.target, link.ref.target_port) for link in self.graph.links}

    @cached_property
    def may_not_run(self) -> set[str]:
        """The steps a run may skip: those behind a step whose output may stay empty."""
        feedback = {id(link) for link in self.graph.feedback_links}
        behind: dict[str, list[str]] = {}
        starts: set[str] = set()
        for link in self.graph.links:
            if id(link) in feedback:
                continue
            behind.setdefault(link.ref.source, []).append(link.ref.target)
            if self.output_may_stay_empty(link.ref.source, link.ref.source_port):
                starts.add(link.ref.target)
        return reachable(starts, behind)

    def output_may_stay_empty(self, node_id: str, port: str | None) -> bool:
        """Whether the step itself, running, may hand nothing on through *port*."""
        from bionodulo.execution.engine.node_policy import routes_flow
        from bionodulo.execution.engine.subgraph import subgraph_ports

        node = self.graph.nodes.get(node_id, {})
        if _is_off(node):
            return True
        inner = self.inner.get(node_id)
        if inner is not None:
            return any(
                exported["name"] == port
                and (
                    exported["inner_node_id"] in inner.may_not_run
                    or inner.output_may_stay_empty(exported["inner_node_id"], exported["inner_slot"])
                )
                for exported in subgraph_ports(_mapping(node.get("params")).get("output_ports"))
            )
        node_class = self.graph.node_class(node_id)
        return routes_flow(node_class) and not getattr(node_class, "EXECUTES_LOOP_BODY", False)


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _is_off(node: dict[str, Any]) -> bool:
    return any(bool(node.get(flag)) or node_flag(node, flag) for flag in ("muted", "bypassed"))


def _steps_sure_to_run(
    level: _Level,
    path: tuple[str, ...] = (),
    titles: tuple[str, ...] = (),
    handed: Mapping[tuple[str, str], list[Any]] = MappingProxyType({}),
) -> Iterator[tuple[tuple[str, ...], tuple[str, ...], _Step]]:
    """Each step of *level* and of the levels inside it that a run is sure to run, with its ids and titles.

    *handed* is what the subgraph around the level hands in.
    """
    from bionodulo.execution.engine.node_policy import continues_on_fail

    for node_id, node in level.graph.nodes.items():
        if level.graph.is_ui_only(node_id) or _is_off(node) or continues_on_fail(node) or node_id in level.may_not_run:
            continue
        step = _Step(level, node_id, node, handed)
        step_path, step_titles = (*path, node_id), (*titles, step.title)
        inner = level.inner.get(node_id)
        if inner is None:
            yield step_path, step_titles, step
        else:
            yield from _steps_sure_to_run(inner, step_path, step_titles, step.handed_to_inner())


# ---------------------------------------------------------------------------
# One step: the values its file inputs get
# ---------------------------------------------------------------------------


class _Missing(NamedTuple):
    input: str
    path: str
    kind: str
    whole_value: bool


class _Input(NamedTuple):
    """A declared input: whether it takes a "file" or a "directory" (None for anything else), and its options."""

    kind: str | None
    options: dict[str, Any]


def _declared(spec: Any) -> _Input:
    parts = spec if isinstance(spec, (list, tuple)) else (spec,)
    declared = parts[0] if parts else None
    options = parts[1] if len(parts) > 1 else None
    return _Input(_kind(declared) if isinstance(declared, (str, tuple)) else None, _mapping(options))


@lru_cache(maxsize=4096)
def _kind(declared: str | tuple[Any, ...]) -> str | None:
    """What an input of this type takes: a folder where it takes a file or a folder, None where it takes neither."""
    names = {
        name.strip().removesuffix("_LIST") for joined in port_types(declared) for name in re.split(r"[+/]", joined)
    }
    if any(name in CLOUD_FOLDER_TYPES or name.endswith("_DIR") for name in names):
        return "directory"
    files = (*CLOUD_FILE_TYPES, *FILE_OR_WORD_TYPES)
    return "file" if any(name in files or name.endswith("_FILE") for name in names) else None


class _Step:
    """A step that will run, read the way the engine resolves its inputs."""

    def __init__(
        self, level: _Level, node_id: str, node: dict[str, Any], handed: Mapping[tuple[str, str], list[Any]],
    ) -> None:
        self.level = level
        self.node_id = node_id
        self.node = node
        self.handed = handed
        self.type = level.graph.node_type(node_id)
        self.node_class = level.graph.node_class(node_id)

    @property
    def title(self) -> str:
        given = _mapping(self.node.get("ui")).get("title")
        title = given if isinstance(given, str) and given.strip() else getattr(self.node_class, "DISPLAY_NAME", "")
        return str(title or self.type or self.node_id)

    @cached_property
    def gathering(self) -> set[str]:
        return self.level.graph.list_input_names(self.node_id)

    def handed_in(self, name: str) -> list[Any]:
        """What the ports of the subgraph around the step hand to *name*: every value where it gathers, else the last."""
        values = self.handed.get((self.node_id, name), [])
        return values if name in self.gathering else values[-1:]

    def given(self, name: str) -> Any:
        """The value the input *name* gets, ``_UNKNOWN`` when a link brings it, ``_NOT_SET`` when nothing does.

        The engine's order: a link, what the subgraph around the step hands
        in, the step's ``inputs``, then its widgets before its params. A step
        without ``inputs`` has its params taken for them, so there the params
        go before the widgets. A subgraph node reads no widgets, and its
        params only when it has no ``inputs``. Several values gathered into
        one input are no single value: ``_UNKNOWN`` too (see ``brought``), and
        so is a text with a parameter whose value is not settled.
        """
        handed = self.handed_in(name)
        if (self.node_id, name) in self.level.linked or len(handed) > 1:
            return _UNKNOWN
        if handed:
            return handed[0]
        inputs = _mapping(self.node.get("inputs"))
        if name in inputs:
            entry = inputs[name]
            raw = entry["value"] if isinstance(entry, dict) and "value" in entry else entry
            return self._written(raw)
        sources: tuple[str, ...]
        if self.node_id in self.level.inner:
            sources = () if inputs else ("params",)
        else:
            sources = ("widgets", "params") if inputs else ("params", "widgets")
        for source in sources:
            values = _mapping(self.node.get(source))
            if name in values:
                return self._written(values[name])
        return _NOT_SET

    def _written(self, raw: Any) -> Any:
        """A value as this level holds it, without what an unsettled parameter still decides."""
        if not self.level.settled:
            raw = _without_references(raw)
        return _UNKNOWN if raw is _UNKNOWN else _Given(raw, self.level.parameters)

    def brought(self, name: str) -> list[Any]:
        """The known values the run reads for *name*; none when a link brings it or nothing is set.

        An input that gathers takes what every port hands in, also beside a
        link inside the subgraph.
        """
        values = (self.handed_in(name) if name in self.gathering else []) or [self.given(name)]
        return [value for value in values if value is not _UNKNOWN and value is not _NOT_SET]

    def handed_to_inner(self) -> dict[tuple[str, str], list[Any]]:
        """What this subgraph's input ports hand to the steps inside it, in the order of the ports."""
        from bionodulo.execution.engine.subgraph import subgraph_ports

        handed: dict[tuple[str, str], list[Any]] = {}
        for port in subgraph_ports(_mapping(self.node.get("params")).get("input_ports")):
            if not port["inner_node_id"] or not port["inner_slot"]:
                continue
            value = self.given(port["name"])
            if port["name"] == "seed" and value is _NOT_SET:
                value = _UNKNOWN  # the engine hands in a number
            if value is not _NOT_SET:
                handed.setdefault((port["inner_node_id"], port["inner_slot"]), []).append(value)
        return handed

    @cached_property
    def inputs(self) -> dict[str, _Input]:
        declared = self.level.graph.input_types(self.node_id) or {}
        return {
            str(name): _declared(spec)
            for section in ("required", "optional")
            for name, spec in _mapping(declared.get(section)).items()
        }

    def value(self, name: str) -> Any:
        """The value the step will see for *name*, its declared default included, or ``_UNKNOWN``."""
        given = self.given(name)
        if given is _UNKNOWN:
            return _UNKNOWN
        if given is _NOT_SET:
            return self.level.graph.values_with_defaults(self.node_id).get(name)
        bound = given.bound
        return _UNKNOWN if isinstance(bound, str) and WORKFLOW_PARAMETER_REFERENCE_RE.search(bound) else bound

    def is_shown(self, options: dict[str, Any]) -> bool:
        """The editor's rule for an input that another value switches on (web/src/utils/nodeInputVisibility.ts)."""
        for controller, expected in _mapping(_mapping(options.get("displayOptions")).get("show")).items():
            actual = self.value(str(controller))
            if actual is _UNKNOWN or not any(
                _same_choice(actual, choice) for choice in (expected if isinstance(expected, (list, tuple)) else [expected])
            ):
                return False
        return True

    @cached_property
    def sources(self) -> tuple[str, ...]:
        """The names of the one source an input step reads; none for any other step."""
        return tuple(getattr(self.node_class, "SOURCE_KEYS", None) or ())

    def missing_files(self) -> Iterator[_Missing]:
        for name, kind in self._file_inputs():
            for text, whole in self._named_in(name, kind):
                if not _is_held(text, fetches=bool(self.sources)):
                    yield _Missing(name, text, kind or "file", whole)

    def addresses(self) -> Iterator[tuple[str, str, bool, bool, bool]]:
        """The addresses the step cannot fetch.

        Per address: input, scheme, whether it is an input step, whether it is
        sure to fail, and whether the step reads the text as a path on the
        computer because its own source says so.
        """
        for name, kind in self._file_inputs():
            if kind is None and self.shapes[name] in _FILE_OR_DATA:
                continue  # an address may be the data
            for text, _whole in self._named_in(name, kind):
                stripped = text.strip()
                address = _ADDRESS.match(stripped) or _FILE_ADDRESS.match(stripped)
                if address is None or stripped.startswith(_UPLOADED):
                    continue
                scheme = address.group().removesuffix("://").lower()
                if self._may_fetch(scheme):
                    continue
                fetches = bool(self.sources)
                certain = fetches or self.type in _OPENS_FILES_ONLY
                yield name, scheme, fetches, certain, fetches and self._reads_locally

    @cached_property
    def _reads_locally(self) -> bool:
        """Whether the step's own source is set to a file on the computer, so an address is read as a path."""
        origin = self.value("source") if self.sources else _UNKNOWN
        return origin is not _UNKNOWN and str(origin or "").strip().lower() == "local"

    def _may_fetch(self, scheme: str) -> bool:
        """Whether the step brings files into the run and may fetch an address of this scheme."""
        if not self.sources:
            return str(getattr(self.node_class, "CATEGORY", "")).strip().lower() == "input"
        from bionodulo.nodes.builtin.input_family.adapter import URL_SCHEMES, CopyInputNode

        # The engine refuses any other scheme outright, and with the source set
        # to a local file it never fetches at all: it opens the text as a path,
        # which a cloud machine does not have.
        if scheme not in URL_SCHEMES or self._reads_locally:
            built_in = str(getattr(self.node_class, "__module__", "")).startswith("bionodulo.nodes.builtin.")
            resolves = getattr(getattr(self.node_class, "_resolve_source", None), "__func__", None)
            shared = getattr(CopyInputNode._resolve_source, "__func__", None)
            return not built_in or resolves is not shared
        return True

    @cached_property
    def shapes(self) -> dict[str, str]:
        """The inputs that hold files inside a text, each with its shape; without commands and scripts."""
        return {name: shape for name, shape in text_shapes(self.node_class).items() if is_looked_up(shape)}

    def _file_inputs(self) -> Iterator[tuple[str, str | None]]:
        """The inputs that name files the step reads, each with the kind it takes; None for a text that holds files."""
        from bionodulo.execution.cache import directory_input_roles, writes_to_directory

        if self.sources:
            origin = self.value("source")
            if origin is _UNKNOWN or str(origin or "").strip().lower() == "ncbi":
                return  # the value is an accession, or may be one
            source = self._filled_source(self.sources)
            if source is not None:
                # An older name of the same input is not declared; it takes what the first one takes.
                declared = self.inputs.get(source) or self.inputs.get(self.sources[0])
                yield source, (declared and declared.kind) or "file"
        written, read = directory_input_roles(self.type, self.node_class)
        for name, (kind, options) in self.inputs.items():
            if name in self.sources or not (kind or name in self.shapes) or not self.is_shown(options):
                continue
            if not (kind == "directory" and writes_to_directory(name, written, read)):
                yield name, kind

    def _filled_source(self, sources: tuple[str, ...]) -> str | None:
        """The one input an input step reads: the first that is filled; None when a link fills it, or nothing does."""
        for name in sources:
            given = self.given(name)
            if given is _UNKNOWN:
                return None
            if given is not _NOT_SET and given.bound:
                return name
        return None

    def _named_in(self, name: str, kind: str | None) -> Iterator[tuple[str, bool]]:
        """The texts of the input that may name a file, each with whether it is a whole text of the workflow."""
        declared, shape = self.inputs.get(name), self.shapes.get(name)
        for given in self.brought(name):
            if declared is not None and "default" in declared.options and given.bound == declared.options["default"]:
                continue
            for text, whole in _texts(given.raw, given.parameters, deep=shape == "json"):
                # A blank around the text does not make its one path a part of it.
                inside = [path for path in paths_in(text, shape) if path != text.strip()] if shape else []
                if inside:
                    yield from ((path, False) for path in inside if _may_be_a_file(path, shape, kind))
                elif shape not in _BEHIND_A_NAME and _may_be_a_file(text, shape, kind):
                    yield text, whole


def _may_be_a_file(text: str, shape: str | None, kind: str | None) -> bool:
    """Whether *text* is written like a file, where the input takes other texts as well."""
    return kind is not None or shape not in _FILE_OR_DATA or bool(_WRITTEN_LIKE_A_FILE.fullmatch(text.strip()))


def _without_references(raw: Any) -> Any:
    """*raw* without the texts that hold a ``{{name}}``; ``_UNKNOWN`` when nothing else is in it."""
    if isinstance(raw, str):
        return _UNKNOWN if WORKFLOW_PARAMETER_REFERENCE_RE.search(raw) else raw
    if not isinstance(raw, (list, tuple)):
        return raw
    kept = [item for item in map(_without_references, raw) if item is not _UNKNOWN]
    return kept if kept or not raw else _UNKNOWN


def _same_choice(actual: Any, expected: Any) -> bool:
    """Whether two values are the same choice for the editor, which compares them as text."""
    if actual is None or expected is None:
        return actual is expected
    return _choice_text(actual) == _choice_text(expected)


def _choice_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


# ---------------------------------------------------------------------------
# One text: whether the machine can have what it names
# ---------------------------------------------------------------------------


def _texts(raw: Any, parameters: dict[str, Any], *, deep: bool = False) -> Iterator[tuple[str, bool]]:
    """The texts of a value with the parameters bound, each with whether an upload under that text would replace it.

    The worker replaces whole texts, and before the parameters are bound: a
    path put together from a parameter and other text is never one of them.
    With *deep* the values of an object count too.
    """
    if isinstance(raw, (list, tuple)) or (deep and isinstance(raw, dict)):
        for item in raw.values() if isinstance(raw, dict) else raw:
            yield from _texts(item, parameters, deep=deep)
        return
    if not isinstance(raw, str):
        return
    bound = _Given(raw, parameters).bound
    if WORKFLOW_PARAMETER_REFERENCE_RE.fullmatch(raw) and bound is not raw:
        yield from _texts(bound, {}, deep=deep)
    elif isinstance(bound, str):
        yield bound, bound == raw


def _is_held(value: str, *, fetches: bool) -> bool:
    """Whether a cloud machine has what *value* names, or it may be no file at all.

    *fetches* says the step is an input step: it takes a plain name for a
    file, where a tool step may mean a word (BLOSUM62), and fetches the
    example data.
    """
    text = value.strip()
    if not text or len(text) > _MAX_PATH_LENGTH or "\n" in text or "\r" in text:
        return True
    # An address is no file name: it is reported as an address, once, by
    # :meth:`_Step.addresses`, and never also as a file that is missing.
    if _PLACEHOLDER.search(text) or _ADDRESS.match(text) or _FILE_ADDRESS.match(text) or _MACHINE_PLACE.match(text):
        return True
    if text in (".", "..", "./", "../", "/") or (not fetches and "/" not in text and "\\" not in text):
        return True
    if _is_template_data(text) or (fetches and _is_example_data(text)) or _is_json(text):
        return True
    # Several paths in one text: missing only when one of them is.
    parts = _SEVERAL.split(text)
    return len(parts) > 1 and all(_is_held(part, fetches=fetches) for part in parts)


def _is_json(text: str) -> bool:
    """Whether the text is a list or an object written out: what a step takes from it is not known here."""
    if text[0] not in "[{":
        return False
    try:
        json.loads(text)
    except (ValueError, RecursionError):
        return False
    return True


def _is_template_data(text: str) -> bool:
    """Whether the worker image has the file: it copies templates/data whole, as this backend has it."""
    relative = text.removeprefix("./")
    if not relative.startswith(_TEMPLATE_DATA) or ".." in relative.replace("\\", "/").split("/"):
        return False
    try:
        place = resolve_inside(relative.removeprefix(_TEMPLATE_DATA), _TEMPLATE_DATA_DIR)
    except (OSError, ValueError):
        return False
    return not _TEMPLATE_DATA_DIR.is_dir() or place.exists()


def _is_example_data(text: str) -> bool:
    """Whether an input step fetches the text as example data: ``examples/data/<category>[/<file or folder>]``.

    Read as the input steps read it, which look for the folder anywhere in the path.
    """
    parts = [part for part in text.replace("\\", "/").split("/") if part]
    start = parts.index("examples") if "examples" in parts else len(parts)
    if parts[start + 1:start + 2] != ["data"] or len(parts) < start + 3:
        return False
    return "/".join(parts[start + 2:]) in _example_places()


@lru_cache(maxsize=1)
def _example_places() -> frozenset[str]:
    """Every category, folder and file of the example data, relative to examples/data."""
    from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST

    places: set[str] = set()
    for entry in EXAMPLE_DATA_MANIFEST:
        parts = [entry.category, *entry.filename.split("/")]
        places.update("/".join(parts[:end]) for end in range(1, len(parts) + 1))
    return frozenset(places)
