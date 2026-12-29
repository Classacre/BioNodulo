"""Which credentials this application knows: those of a run and those it keeps itself.

:class:`bionodulo.core.known_values.KnownValues` hides them by their value in
what the assistant's model or an MCP program reads. A Sub-Workflow step starts
a run of another workflow, which the queue does not list: its credentials are
read from the workflow the step wrote into its folder before it began. A run
that started from a checkpoint names the run that wrote it, whose credentials
count too. Not known are a password that reaches a step over a link from
another step or in a file, one a program makes itself, and what was typed into
a run that is no longer in the history.

:class:`TypedCredentials` hides those of one run in its errors and in the
files the run writes about itself.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Iterator
from functools import cached_property
from pathlib import Path
from typing import Any

from bionodulo.core.credentials import (
    is_secret_key,
    parse_json_container,
    redact_error_text,
    redact_tree,
    redact_value_tree,
)
from bionodulo.core.known_values import MIN_LENGTH, KnownValues, secret_values
from bionodulo.execution.engine.inputs import bind_workflow_parameters, resolve_workflow_parameters
from bionodulo.workflow.graph import NODE_VALUE_KEYS
from bionodulo.workflow.workflow_file import workflow_for_file, workflow_for_result

logger = logging.getLogger(__name__)

# The working directory of a shell, which the rule for names reads as a password.
_NO_CREDENTIALS = frozenset({"PWD", "OLDPWD"})
# What a Sub-Workflow step (SubWorkflowNode) puts between the id of its run and its own to name the run it starts, the
# file in which it leaves the workflow of that run, its inputs in place, and its type.
_STARTED_BY = "_sub_"
_PREPARED_WORKFLOW = "sub_workflow_prepared.json"
_SUB_WORKFLOW = "sub_workflow"
# A Batch Submitter step leaves such workflows too, one for each row of its table.
_FILLED_WORKFLOW_RE = re.compile(re.escape(_PREPARED_WORKFLOW) + r"|batch_job_[0-9]+\.json")
_BATCH_SUBMITTER = "batch_submitter"
# Where the record of a run, or of a Sub-Workflow step, holds values as a person typed them.
_TYPED_VALUES = frozenset({"workflow_parameters", "input_overrides", "resume_checkpoint", "inputs"})
# Where they hold texts of the run, which can repeat such a value: of the record, and of each step in it.
_TEXTS = frozenset({
    "error", "provenance_error", "warnings", "made_again", "start_notes", "subgraph_notes", "links_without_a_value"
})
_TEXTS_OF_A_STEP = frozenset({"error", "traceback", "output_summary"})
# A value of these characters alone changes nothing in how the text around it is read.
_PLAIN_VALUE_RE = re.compile(r"[\w.~/+=-]*")


def run_credentials(workflow: dict[str, Any], options: dict[str, Any], registry: Any = None) -> set[str]:
    """The credentials typed into the steps and the parameters of a run, and the keys given to this run alone.

    The steps are read with the run's parameters in place, as the run reads
    them. ``registry`` tells a default of a step, which is no credential.
    """
    given, declared = options.get("parameters"), workflow.get("parameters")
    if isinstance(declared, list):
        # One that nobody gave stops the run, and must not keep the others from being known.
        declared = [{**one, "required": False} if isinstance(one, dict) else one for one in declared]
    try:
        parameters = resolve_workflow_parameters(declared, given)
    except ValueError:
        parameters = given if isinstance(given, dict) else {}
    bound = workflow_for_file(bind_workflow_parameters(workflow, parameters))
    return (
        secret_values(bound, workflow_for_result(bound, registry))
        | _parameters_in_the_place_of_one(bound, parameters, registry)
        | secret_values({"parameters": parameters})
        | secret_values({"api_secrets": options.get("api_secrets") or {}})
    )


def _parameters_in_the_place_of_one(bound: dict[str, Any], parameters: dict[str, Any], registry: Any) -> set[str]:
    """The parameters that stand where a credential does in the workflow with the parameters in place.

    A quote in a value breaks the JSON text it is put into, and the rules find
    only a piece of it there. They read the same place with a plain word in it.
    """
    values = [
        value for value in {str(given) for given in parameters.values() if isinstance(given, str)}
        if len(value) >= MIN_LENGTH and not _PLAIN_VALUE_RE.fullmatch(value)
    ]
    if not values:
        return set()
    words = {value: f"Bionodulo{index}Parameter{index}Value" for index, value in enumerate(values)}
    # The longest first: one value can be the beginning of another.
    value_re = re.compile("|".join(map(re.escape, sorted(values, key=len, reverse=True))))

    def with_words(part: Any) -> Any:
        if isinstance(part, str):
            return value_re.sub(lambda found: words[found.group()], part)
        if isinstance(part, dict):
            return {key: with_words(item) for key, item in part.items()}
        return [with_words(item) for item in part] if isinstance(part, list) else part

    plain = with_words(bound)
    # Of a JSON text that is hidden as a whole each member is judged by itself.
    hidden = [text for text in secret_values(plain, workflow_for_result(plain, registry)) if parse_json_container(text) is None]
    return {value for value, word in words.items() if any(word in text for text in hidden)}


def run_and_those_around(run_id: str) -> list[str]:
    """The ids of the runs whose Sub-Workflow steps led to this one, as its id says, and its own at the end.

    A run or a step may have such a part in its name, so one of them may not exist.
    """
    return [run_id[: part.start()] for part in re.finditer(f"(?={_STARTED_BY})", run_id)] + [run_id]


def resumed_from(options: dict[str, Any]) -> str:
    """The id of the run whose checkpoint a run with these options started from, or "" when they name none."""
    checkpoint = options.get("resume_checkpoint")
    run_id = checkpoint.get("run_id") if isinstance(checkpoint, dict) else None
    return run_id if isinstance(run_id, str) else ""


def starts_runs(workflow: Any) -> bool:
    """Whether a step of this workflow, at any depth, may be a Sub-Workflow, or a Batch Submitter, which fills in others."""
    text = json.dumps(workflow, default=str)
    return _SUB_WORKFLOW in text or _BATCH_SUBMITTER in text


def inner_run_credentials(
    runs: Path, run_id: str, registry: Any = None, *, folder: Path | None = None, given: Any = None
) -> set[str]:
    """The credentials typed into the workflows that the Sub-Workflow steps of a run started, also further inside.

    With *folder* only the steps that work below it are asked: those of one subgraph of the run. *given* are the
    parameters of the run, which its steps may have handed on.
    """
    prepared = set(_prepared_workflows(runs, run_id) if folder is None else _prepared_below(folder))
    if any(_SUB_WORKFLOW in text for text in prepared):
        # The runs that those started: the name of each folder begins with the id of this one.
        for name in os.listdir(runs):
            if name.startswith(run_id + _STARTED_BY):
                prepared.update(_prepared_workflows(runs, name))
    found: set[str] = set()
    for text in prepared:
        try:
            workflow = json.loads(text)
            if isinstance(workflow, dict):
                found |= run_credentials(workflow, {"parameters": given}, registry)
        except (ValueError, TypeError, AttributeError, RecursionError):
            # Any step of the run can write into this folder: what is no workflow holds nothing typed into one.
            continue
    return found


def _prepared_workflows(runs: Path, run_id: str) -> Iterator[str]:
    """The workflows that the Sub-Workflow steps of one run left in its folder, inside loops and subgraphs too."""
    # An inner run is named by its steps, with blanks and accents too and at any length. No id leads out of the folder.
    if run_id in {"", ".."} or Path(run_id).name != run_id:
        return
    yield from _prepared_below(runs / run_id)


def _prepared_below(folder: Path) -> Iterator[str]:
    try:
        found = [
            Path(place, name) for place, _, names in os.walk(folder) for name in names if _FILLED_WORKFLOW_RE.fullmatch(name)
        ]
    except ValueError:
        # The id holds a character that no name of a folder can have.
        return
    for path in found:
        try:
            yield path.read_text(encoding="utf-8")
        except (OSError, ValueError):
            continue


def application_credentials(settings: Any, settings_manager: Any = None) -> set[str]:
    """The keys a step can get from this application: the stored ones, those of the settings and of its environment."""
    get_all = getattr(settings_manager, "get_all", None)
    # Of the other variables only an address may hold a credential, that of its user.
    environment = {
        name: value for name, value in os.environ.items()
        if name not in _NO_CREDENTIALS and (is_secret_key(name) or "://" in value)
    }
    return (
        secret_values({"api_secrets": getattr(settings, "api_secrets", None) or {}})
        | secret_values(get_all() if callable(get_all) else {})
        | secret_values(environment)
    )


class TypedCredentials:
    """The credentials a person typed into one run, for its errors and the files the run writes about itself.

    They lie among its results, where everybody in the team can read them. A
    value is hidden under a name that says what it is, as in the parameters
    of a step, and also where the run used it as a credential: ``item`` handed
    to a Sub-Workflow says nothing, but ``api_key: {{item}}`` in there does.
    *folder* is where the steps work when it is not the run's own in *runs*,
    as for the inner workflow of a subgraph. *handed_in* are the values that
    subgraph gives its steps, by step and input, and *around* what is known of
    the run this one is a part of. *kept* gives the keys of the application: a
    step can get one of them, and an error can quote it.
    """

    def __init__(
        self,
        workflow: dict[str, Any],
        options: dict[str, Any],
        registry: Any,
        runs: Path,
        run_id: str,
        folder: Path | None = None,
        *,
        handed_in: dict[str, dict[str, Any]] | None = None,
        around: TypedCredentials | None = None,
        kept: Callable[[], set[str]] | None = None,
    ) -> None:
        self._workflow, self._options, self._registry = workflow, options, registry
        self._runs, self._run_id, self._folder = runs, run_id, folder
        self._handed_in, self._around, self._kept = handed_in or {}, around, kept
        self._inside: set[str] = set()

    @cached_property
    def _own(self) -> set[str]:
        return run_credentials(self._workflow, self._options, self._registry) | secret_values(self._handed_in)

    @property
    def _typed(self) -> set[str]:
        """What was typed into this run, those around it and those that have begun inside it."""
        typed = self._own | self._inside
        return typed if self._around is None else typed | self._around._typed

    def tell_the_run_around(self, *, of_its_own: bool) -> None:
        """Let the run around this one know what is known here: a step behind this one can repeat it.

        The workflow of a subgraph is a part of the workflow around it, so
        only what came in through its ports is new there. A run *of_its_own*,
        that of a Sub-Workflow step, brings another workflow.
        """
        if self._around is None:
            return
        try:
            found = self._own if of_its_own else secret_values(self._handed_in)
        except Exception as exc:
            self._nothing_known(exc)
            return
        run: TypedCredentials | None = self._around
        while run is not None and not found <= run._inside:
            run._inside |= found
            run.__dict__.pop("_known_in_errors", None)
            run = run._around

    def _known(self) -> KnownValues:
        """What is known now: a Sub-Workflow step adds what was typed into its workflow when it starts."""
        try:
            inner: set[str] = set()
            if starts_runs(self._workflow):
                inner = inner_run_credentials(
                    self._runs, self._run_id, self._registry, folder=self._folder, given=self._options.get("parameters")
                )
            return KnownValues(self._typed | inner)
        except Exception as exc:
            return self._nothing_known(exc)

    def _nothing_known(self, exc: Exception) -> KnownValues:
        # The type alone: a message can quote the value that could not be read.
        logger.warning(
            "The credentials typed into run %s could not be read (%s): its files go by names alone",
            self._run_id, type(exc).__name__,
        )
        return KnownValues(())

    @cached_property
    def _known_in_errors(self) -> KnownValues:
        try:
            return KnownValues(self._typed | (self._kept() if self._kept is not None else set()))
        except Exception as exc:
            return self._nothing_known(exc)

    def hide(self, text: str) -> str:
        """An error text without what the rules recognise in it, and without the credentials that are known here."""
        return self._known_in_errors.read_text(text, redact_error_text)

    def without_them(self, record: dict[str, Any]) -> dict[str, Any]:
        """*record*, that of the run or of the Sub-Workflow step that started it, as it is written to a file."""
        known = self._known()

        def step_shown(step: Any) -> Any:
            if not isinstance(step, dict):
                return step
            return {key: known.read(value, value) if key in _TEXTS_OF_A_STEP else value for key, value in step.items()}

        def shown(part: dict[str, Any]) -> dict[str, Any]:
            return {
                key: _hidden(value, known) if key in _TYPED_VALUES
                else shown(value) if key == "executor_metadata" and isinstance(value, dict)
                else known.read(value, value) if key in _TEXTS
                else {name: step_shown(step) for name, step in value.copy().items()}
                if key == "nodes" and isinstance(value, dict)
                else value
                for key, value in part.items()
            }

        return shown(record)

    @cached_property
    def workflow(self) -> dict[str, Any]:
        """The workflow at the end of its run, without the credentials that the names of a step's values do not show.

        Those are the default of a parameter, what a Sub-Workflow is handed,
        also as JSON text, and a known one that stands somewhere else as well.
        What stands under a name that says so goes when the workflow is
        written (``workflow_for_result``).
        """
        known = self._known()

        def shown(part: Any) -> Any:
            if isinstance(part, str):
                return known.read(part, part)
            if isinstance(part, list):
                return [shown(item) for item in part]
            if not isinstance(part, dict):
                return part
            # The schema a node carries describes its values and holds none.
            copy = {key: value if key == "node_info" else shown(value) for key, value in part.items()}
            if str(part.get("type", "")).rsplit("/", 1)[-1] == _SUB_WORKFLOW:
                for section in NODE_VALUE_KEYS:
                    values = copy.get(section)
                    if isinstance(values, dict) and "inputs" in values:
                        copy[section] = {**values, "inputs": _hidden(values["inputs"], known)}
            return copy

        workflow: dict[str, Any] = shown(self._workflow)
        parameters = workflow.get("parameters")
        if isinstance(parameters, list):
            workflow["parameters"] = [_without_its_default(one, known) for one in parameters]
        return workflow


def _without_its_default(parameter: Any, known: KnownValues) -> Any:
    if not isinstance(parameter, dict) or parameter.get("default") in (None, ""):
        return parameter
    name = str(parameter.get("name", ""))
    return {**parameter, "default": _hidden({name: parameter["default"]}, known)[name]}


def _hidden(value: Any, known: KnownValues) -> Any:
    return known.read(value, redact_value_tree(redact_tree(value, keep_empty=True)))
