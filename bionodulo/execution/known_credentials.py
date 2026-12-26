"""Which credentials this application knows: those of a run and those it keeps itself.

:class:`bionodulo.core.known_values.KnownValues` hides them by their value in
what the assistant's model or an MCP program reads. Not known are a password
that reaches a step over a link from another step or in a file, one a program
makes itself, and what was typed into a run that is no longer in the history.
"""

from __future__ import annotations

import os
from typing import Any

from bionodulo.core.credentials import is_secret_key
from bionodulo.core.known_values import secret_values
from bionodulo.execution.engine.inputs import bind_workflow_parameters, resolve_workflow_parameters
from bionodulo.workflow.workflow_file import workflow_for_file, workflow_for_result

# The working directory of a shell, which the rule for names reads as a password.
_NO_CREDENTIALS = frozenset({"PWD", "OLDPWD"})


def run_credentials(workflow: dict[str, Any], options: dict[str, Any], registry: Any = None) -> set[str]:
    """The credentials typed into the steps and the parameters of a run, and the keys given to this run alone.

    The steps are read with the run's parameters in place, as the run reads
    them. ``registry`` tells a default of a step, which is no credential.
    """
    given = options.get("parameters")
    try:
        parameters = resolve_workflow_parameters(workflow.get("parameters"), given)
    except ValueError:
        parameters = given if isinstance(given, dict) else {}
    bound = workflow_for_file(bind_workflow_parameters(workflow, parameters))
    return (
        secret_values(bound, workflow_for_result(bound, registry))
        | secret_values({"parameters": parameters})
        | secret_values({"api_secrets": options.get("api_secrets") or {}})
    )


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
