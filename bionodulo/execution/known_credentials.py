"""Which credentials this application knows: those of a run and those it keeps itself.

:class:`bionodulo.core.known_values.KnownValues` hides them by their value in
what the assistant's model or an MCP program reads. A Sub-Workflow step starts
a run of another workflow, which the queue does not list: its credentials are
read from the workflow the step wrote into its folder before it began. A run
that started from a checkpoint names the run that wrote it, whose credentials
count too. Not known are a password that reaches a step over a link from
another step or in a file, one a program makes itself, and what was typed into
a run that is no longer in the history.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from bionodulo.core.credentials import is_secret_key
from bionodulo.core.known_values import secret_values
from bionodulo.execution.engine.inputs import bind_workflow_parameters, resolve_workflow_parameters
from bionodulo.workflow.workflow_file import workflow_for_file, workflow_for_result

# The working directory of a shell, which the rule for names reads as a password.
_NO_CREDENTIALS = frozenset({"PWD", "OLDPWD"})
# What a Sub-Workflow step (SubWorkflowNode) puts between the id of its run and its own to name the run it starts, the
# file in which it leaves the workflow of that run, its inputs in place, and its type.
_STARTED_BY = "_sub_"
_PREPARED_WORKFLOW = "sub_workflow_prepared.json"
_SUB_WORKFLOW = "sub_workflow"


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
    """Whether a step of this workflow, at any depth, may be a Sub-Workflow."""
    return _SUB_WORKFLOW in json.dumps(workflow, default=str)


def inner_run_credentials(runs: Path, run_id: str, registry: Any = None) -> set[str]:
    """The credentials typed into the workflows that the Sub-Workflow steps of a run started, also further inside."""
    prepared = set(_prepared_workflows(runs, run_id))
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
    try:
        folders = [place for place, _, files in os.walk(runs / run_id) if _PREPARED_WORKFLOW in files]
    except ValueError:
        # The id holds a character that no name of a folder can have.
        return
    for place in folders:
        try:
            yield Path(place, _PREPARED_WORKFLOW).read_text(encoding="utf-8")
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
