"""Which credentials this application knows: those of a run and those it keeps itself.

:class:`bionodulo.core.known_values.KnownValues` hides them by their value in
what the assistant's model or an MCP program reads. A Sub-Workflow step starts
a run of another workflow, which the queue does not list: its credentials are
read from the workflow the step wrote into its folder before it began. A run
that started from a checkpoint names the run that wrote it, whose credentials
count too. Not known are a password that reaches a step over a link from
another step or in a file, one a program makes itself, and what was typed into
a run that is no longer in the history.

:class:`TypedCredentials` hides those of one run in the files the run writes
about itself.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Iterator
from functools import cached_property
from pathlib import Path
from typing import Any

from bionodulo.core.credentials import is_secret_key, redact_tree, redact_value_tree
from bionodulo.core.known_values import KnownValues, secret_values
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
        | secret_values({"parameters": parameters})
        | secret_values({"api_secrets": options.get("api_secrets") or {}})
    )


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


def inner_run_credentials(runs: Path, run_id: str, registry: Any = None, *, folder: Path | None = None) -> set[str]:
    """The credentials typed into the workflows that the Sub-Workflow steps of a run started, also further inside.

    With *folder* only the steps that work below it are asked: those of one subgraph of the run.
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
                found |= run_credentials(workflow, {}, registry)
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
    """The credentials a person typed into one run, for the files the run writes about itself.

    They lie among its results, where everybody in the team can read them. A
    value is hidden under a name that says what it is, as in the parameters
    of a step, and also where the run used it as a credential: ``item`` handed
    to a Sub-Workflow says nothing, but ``api_key: {{item}}`` in there does.
    *folder* is where the steps work when it is not the run's own in *runs*,
    as for the inner workflow of a subgraph.
    """

    def __init__(
        self,
        workflow: dict[str, Any],
        options: dict[str, Any],
        registry: Any,
        runs: Path,
        run_id: str,
        folder: Path | None = None,
    ) -> None:
        self._workflow, self._options, self._registry = workflow, options, registry
        self._runs, self._run_id, self._folder = runs, run_id, folder
        self._typed: set[str] | None = None

    def _known(self) -> KnownValues:
        """What is known now: a Sub-Workflow step adds what was typed into its workflow when it starts."""
        try:
            if self._typed is None:
                self._typed = run_credentials(self._workflow, self._options, self._registry)
            inner: set[str] = set()
            if starts_runs(self._workflow):
                inner = inner_run_credentials(self._runs, self._run_id, self._registry, folder=self._folder)
            return KnownValues(self._typed | inner)
        except Exception as exc:
            # The type alone: a message can quote the value that could not be read.
            logger.warning(
                "The credentials typed into run %s could not be read (%s): its files go by names alone",
                self._run_id, type(exc).__name__,
            )
            return KnownValues(())

    def without_them(self, record: dict[str, Any]) -> dict[str, Any]:
        """*record*, that of the run or of the Sub-Workflow step that started it, as it is written to a file."""
        known = self._known()

        def shown(part: dict[str, Any]) -> dict[str, Any]:
            return {
                key: _hidden(value, known) if key in _TYPED_VALUES
                else shown(value) if key == "executor_metadata" and isinstance(value, dict)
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
