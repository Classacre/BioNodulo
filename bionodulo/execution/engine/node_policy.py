"""What a node's class and the run's settings say about how the node is run."""

from __future__ import annotations

import contextvars
import functools
import json
import logging
import math
import os
import re
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Awaitable, Callable, TypeVar, cast

from bionodulo.core.credentials import (
    redact_error_text,
)
from bionodulo.core.older_inputs import with_older_inputs
from bionodulo.execution.engine.scheduler import detected_vcpus
from bionodulo.execution.errors import (
    EnvironmentMissingError,
    NodeExitCodeError,
    NodeMemoryError,
    NodeTimeoutError,
)

if TYPE_CHECKING:
    from bionodulo.execution.cache import Fingerprints
    from bionodulo.execution.executor import WorkflowExecutor

logger = logging.getLogger(__name__)


# INPUT_TYPES() results of the run in progress, by node class. A default may
# be computed when INPUT_TYPES is called (the newest model in a folder, a
# setting), so a result is kept for one run only and the next run asks again.
_RUN_INPUT_TYPES: contextvars.ContextVar[dict[Any, dict[str, Any] | None] | None] = contextvars.ContextVar(
    "bionodulo_run_input_types", default=None
)


_Run = TypeVar("_Run", bound=Callable[..., Awaitable[Any]])


def input_types_once_per_run(method: _Run) -> _Run:
    """Make ``declared_input_types`` evaluate each class once for the whole call.

    A nested call (a subgraph's inner execution) shares the outer run's
    results. Tasks and worker threads started inside the call see them too,
    because both copy the context they are started from.
    """

    @functools.wraps(method)
    async def wrapper(*args: Any, **kwargs: Any) -> Any:
        with evaluating_input_types_once():
            return await method(*args, **kwargs)

    return cast(_Run, wrapper)


@contextmanager
def evaluating_input_types_once() -> Iterator[None]:
    """:func:`input_types_once_per_run` for a block of code: an export asks each class several times too."""
    if _RUN_INPUT_TYPES.get() is not None:
        yield
        return
    token = _RUN_INPUT_TYPES.set({})
    try:
        yield
    finally:
        _RUN_INPUT_TYPES.reset(token)


def declared_input_types(node_class: Any) -> dict[str, Any] | None:
    """Return ``node_class.INPUT_TYPES()``, evaluated once per class per run.

    With the inputs the class had under older names: a workflow may still hold
    a value, a file or a link under one, and its cache key holds their defaults.

    ``None`` when the class has no ``INPUT_TYPES`` or it fails. Outside a run
    every call evaluates it. Callers must not modify the returned mapping: it
    is shared by every later call of the same run.
    """
    method = getattr(node_class, "INPUT_TYPES", None) if node_class is not None else None
    if method is None:
        return None
    evaluated = _RUN_INPUT_TYPES.get()
    try:
        if evaluated is not None and node_class in evaluated:
            return evaluated[node_class]
    except TypeError:
        evaluated = None
    try:
        spec = method()
    except Exception:
        spec = None
    if not isinstance(spec, dict):
        spec = None
    else:
        spec = with_older_inputs(node_class, spec)
    if evaluated is not None:
        evaluated[node_class] = spec
    return spec


# Names the executor itself hands a node's run: the step's own folder and the
# run's context. A value a workflow gives or links under one of them is dropped
# unless the node's type declares an input of that name.
RUN_PLUMBING = frozenset({"output_dir", "context"})


def without_run_plumbing(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """``values`` without the run plumbing a workflow gave or linked, unless the type declares it as an input.

    The executor alone says where a step runs: ``output_dir`` would become
    the folder a tool runs in and writes to (another step's, or the
    server's when empty), and ``context`` is the run's own context.
    """
    input_types = declared_input_types(node_class) or {}
    declared = {
        str(name)
        for section in ("required", "optional", "hidden")
        for name in input_types.get(section) or {}
    }
    return {key: value for key, value in values.items() if key not in RUN_PLUMBING or key in declared}


def without_unnamed_packages(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """``values`` without a list of R packages that names none: it asks for nothing, like one that was never there."""
    field = getattr(node_class, "R_PACKAGES_INPUT", "")
    if not field or field not in values or str(values[field] or "").strip():
        return values
    return {key: value for key, value in values.items() if key != field}


def without_unchanged_additions(node_class: Any, values: dict[str, Any]) -> dict[str, Any]:
    """``values`` without the inputs of ``KEYED_WHEN_CHANGED`` that are empty or at their default.

    A class names there the inputs its type gained after results of it had
    been stored. At its default such an input changes nothing the step does,
    so it does not change the key either, and those results stay good.
    """
    additions = getattr(node_class, "KEYED_WHEN_CHANGED", ())
    if not any(name in values for name in additions):
        return values
    optional = (declared_input_types(node_class) or {}).get("optional") or {}

    def _unchanged(name: str, value: Any) -> bool:
        empty = value is None or (isinstance(value, str) and not value.strip())
        return empty or bool(value == optional[name][1].get("default"))

    return {
        name: value for name, value in values.items() if name not in additions or not _unchanged(name, value)
    }


def cache_hash_mode(settings: Any) -> str:
    """Input-file fingerprint mode for cache keys: 'fast', 'strong', or 'off'.

    Sourced from ``settings.execution.content_hashing`` (default 'fast').
    """
    execution = getattr(settings, "execution", None) if settings is not None else None
    mode = getattr(execution, "content_hashing", None) if execution is not None else None
    mode = str(mode).lower() if mode is not None else "fast"
    return mode if mode in {"fast", "strong", "off"} else "fast"


def cache_version(node_class: Any) -> str | None:
    """Retain the tool version while allowing an adapter-only cache revision."""
    version = getattr(node_class, "VERSION", None)
    revision = getattr(node_class, "CACHE_VERSION", None)
    if revision is None:
        return version
    return json.dumps([version, revision], separators=(",", ":"))


def cache_policy(node_class: Any) -> str:
    return str(getattr(node_class, "EXECUTOR_CACHE_POLICY", "cacheable") or "cacheable")


def node_cache_key(
    executor: WorkflowExecutor,
    *,
    node_type: str,
    node_class: Any,
    params: dict[str, Any],
    inputs: dict[str, Any],
    upstream_keys: dict[str, str | None],
    seen: Fingerprints | None = None,
) -> str | None:
    """Return a node's cache key, or ``None`` when the node must run uncached.

    It reads the input files to fingerprint them, so callers run it in a
    worker thread. The run and the dry run both ask here, and the files are
    the ones the run hands the node (see
    :func:`~bionodulo.execution.engine.inputs.values_read_for_key`) and the
    ones it reads besides
    (:func:`~bionodulo.execution.engine.inputs.files_read_besides`). *seen* is
    filled with the paths that were asked about.
    """
    # Imported here because inputs.py imports this module.
    from bionodulo.execution.engine.inputs import files_read_besides, values_read_for_key

    given = params
    params, inputs = (
        without_unchanged_additions(node_class, without_unnamed_packages(node_class, values))
        for values in (params, inputs)
    )
    read_params = values_read_for_key(executor.workspace_dir, node_type, node_class, params)
    read_inputs = values_read_for_key(executor.workspace_dir, node_type, node_class, inputs)
    if read_params is None or read_inputs is None:
        return None
    is_changed: str | None = None
    if overrides_is_changed(node_class):
        # ComfyUI semantics: a class that overrides IS_CHANGED adds its own
        # notion of "changed" to the key (a seed in random mode returns a
        # new value on every call), or nothing with None. A failing hook or
        # a NaN never matches.
        # It is asked about everything the step is given, also an input that is
        # left out of the key because it is empty: there that may mean something.
        run_inputs = {key: value for key, value in {**given, **read_params}.items() if not str(key).startswith("_")}
        try:
            value = node_class.IS_CHANGED(run_inputs)
        except Exception:
            logger.warning("IS_CHANGED failed for %s; running it without the cache", node_type, exc_info=True)
            return None
        if isinstance(value, float) and math.isnan(value):
            return None
        is_changed = None if value is None else str(value)
    read_params = without_run_plumbing(node_class, read_params)
    read_inputs = without_run_plumbing(node_class, read_inputs)
    try:
        also_read = files_read_besides(node_class, {**read_inputs, **read_params})
    except Exception:
        logger.warning("Could not list the files %s reads; running it without the cache", node_type, exc_info=True)
        return None
    # A workflow's value for the step's folder or the run's context never
    # reaches the node, so it does not make a different key either.
    return executor.cache.compute_key(
        node_type=node_type,
        params=without_run_plumbing(node_class, params),
        inputs=without_run_plumbing(node_class, inputs),
        read_params=read_params,
        read_inputs=read_inputs,
        also_read=also_read,
        upstream_keys=upstream_keys,
        tool_version=cache_version(node_class),
        hash_mode=cache_hash_mode(executor.settings),
        is_changed=is_changed,
        node_class=node_class,
        seen=seen,
    )


def overrides_is_changed(node_class: Any) -> bool:
    """Whether *node_class* defines its own ``IS_CHANGED`` instead of BaseNode's."""
    method = getattr(node_class, "IS_CHANGED", None) if node_class is not None else None
    if method is None:
        return False
    from bionodulo.nodes.base import BaseNode

    default = getattr(BaseNode.IS_CHANGED, "__func__", None)
    return getattr(method, "__func__", method) is not default


def routes_flow(node_class: Any) -> bool:
    return bool(getattr(node_class, "ROUTES_FLOW", False))


def allows_inactive_inputs(node_class: Any) -> bool:
    return bool(getattr(node_class, "ALLOW_INACTIVE_INPUTS", False)) or made_from_what_arrived(node_class)


def made_from_what_arrived(node_class: Any) -> bool:
    """Whether the node is a report: it is made from the results that did arrive, and is told which are missing."""
    return bool(getattr(node_class, "MADE_FROM_WHAT_ARRIVED", False))


def upstream_node_ids(node_id: str, upstream_of: dict[str, list[str]]) -> set[str]:
    """Return all upstream ancestors for a node in the execution graph."""
    upstream_nodes: set[str] = set()
    queue: deque[str] = deque(upstream_of.get(node_id, []))
    while queue:
        upstream = queue.popleft()
        if upstream in upstream_nodes:
            continue
        upstream_nodes.add(upstream)
        queue.extend(upstream_of.get(upstream, []))
    return upstream_nodes


def continues_on_fail(node: dict[str, Any]) -> bool:
    meta = node.get("meta", {})
    if not isinstance(meta, dict):
        meta = {}
    return any(
        bool(container.get(key))
        for container in (node, meta)
        for key in ("continueOnFail", "continue_on_fail")
        if isinstance(container, dict)
    )


# What a step set to continue on failure hands on instead of its results.
ERROR_OUTPUTS = ("error", "error_message", "error_type", "traceback", "attempts")


def error_output_ports(node: dict[str, Any]) -> set[str]:
    """The ports :func:`error_outputs_for` gives *node* a value on when it fails; none when a failure stops the run.

    A node that lists its own ``outputs`` hands on the ports it lists only.
    """
    if not continues_on_fail(node):
        return set()
    listed = node.get("outputs")
    return set(ERROR_OUTPUTS) & set(listed) if isinstance(listed, dict) and listed else set(ERROR_OUTPUTS)


def error_outputs_for(
    *,
    node: dict[str, Any],
    error: Exception,
    message: str,
    traceback_text: str,
    attempts: int,
    hide: Callable[[str], str] = redact_error_text,
) -> dict[str, Any]:
    declared_outputs = node.get("outputs", {})
    output_ports = list(declared_outputs) if isinstance(declared_outputs, dict) else []
    values: dict[str, Any] = {
        "error": message,
        "error_message": hide(str(error)),
        "error_type": type(error).__name__,
        "traceback": traceback_text,
        "attempts": attempts,
    }
    if not output_ports:
        return values
    return {port: values.get(port, None) for port in output_ports}


def attached_node_class(node: dict[str, Any]) -> type | None:
    """The class a caller attached to *node* as ``_node_class``, if it is one.

    Only a class counts, as in validation. A workflow read from JSON cannot
    carry one, so a ``_node_class`` value in a submitted payload never takes
    the place of the node's type.
    """
    attached = node.get("_node_class")
    return attached if isinstance(attached, type) else None


def node_class_for(registry: Any, node: dict[str, Any]) -> Any:
    """The class that runs *node*: an attached one, else the registry's class for the node's type."""
    node_class: Any = attached_node_class(node)
    if node_class is None and registry is not None and hasattr(registry, "get"):
        node_class = registry.get(str(node.get("type", "unknown")))
    return node_class


def coerce_node_id_set(value: Any) -> set[str]:
    """Normalize an option value into a set of non-empty node IDs."""
    if value is None:
        return set()
    if isinstance(value, str):
        values = [value]
    else:
        try:
            values = list(value)
        except TypeError:
            values = [value]
    return {
        str(node_id).strip()
        for node_id in values
        if node_id is not None and str(node_id).strip()
    }


def declared_hidden_inputs(node_class: Any) -> set[str]:
    input_types = declared_input_types(node_class)
    if input_types is None:
        return set()
    hidden = input_types.get("hidden") or {}
    return {str(name) for name in hidden}


def bump_memory_directive(value: str, multiplier: float) -> str:
    """Scale a scheduler memory directive (``"32G"``, ``"512M"``, ``"16000"``)."""
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([KMGTP]?)(?:i?B)?\s*", value, re.IGNORECASE)
    if match is None:
        return value
    amount = float(match.group(1))
    unit = match.group(2).upper()
    scaled = max(1, int(round(amount * multiplier)))
    return f"{scaled}{unit or ''}"


def error_code(exc: Exception) -> str:
    return getattr(exc, "code", "") or ""


def retry_policy_for_node(
    node_id: str,
    upstream_nodes: set[str],
    run_metadata: dict[str, Any],
) -> dict[str, Any] | None:
    policies = run_metadata.get("retry_policies", [])
    if not isinstance(policies, list):
        return None
    for policy in reversed(policies):
        if not isinstance(policy, dict):
            continue
        policy_node_id = str(policy.get("node_id", ""))
        if policy_node_id not in upstream_nodes:
            continue
        target_nodes = coerce_node_id_set(policy.get("target_nodes", []))
        if target_nodes and node_id not in target_nodes:
            continue
        return policy
    return None


def retry_matches_exception(policy: dict[str, Any] | None, exc: Exception) -> bool:
    if not policy or isinstance(exc, EnvironmentMissingError):
        # Nothing installs the environment while the run waits: every further
        # attempt would be refused the same way.
        return False
    retry_on = str(policy.get("retry_on", "all") or "all").lower()
    if retry_on == "all":
        return True
    # Typed dispatch first: the taxonomy carries the failure class. Memory
    # is checked before exit code because OOM failures surface as non-zero
    # exits too and the memory diagnosis is the more specific match.
    if isinstance(exc, NodeMemoryError):
        return retry_on == "memory"
    if isinstance(exc, NodeTimeoutError):
        return retry_on == "timeout"
    if isinstance(exc, NodeExitCodeError):
        return retry_on == "exit_code"
    # Fallback for third-party node errors raising generic exceptions.
    message = str(exc).lower()
    if retry_on == "timeout":
        return isinstance(exc, TimeoutError) or "timeout" in message or "timed out" in message
    if retry_on == "memory":
        return "memory" in message or "oom" in message
    if retry_on == "exit_code":
        return "exit code" in message or "returncode" in message or "returned non-zero" in message
    return False


def retry_delay(policy: dict[str, Any] | None, completed_attempts: int) -> float:
    if not policy:
        return 0.0
    delays = policy.get("delays_seconds")
    if isinstance(delays, list) and completed_attempts - 1 < len(delays):
        return max(0.0, float(delays[completed_attempts - 1] or 0.0))
    delay_seconds = max(0.0, float(policy.get("delay_seconds", 0.0) or 0.0))
    backoff_multiplier = max(1.0, float(policy.get("backoff_multiplier", 1.0) or 1.0))
    max_delay = max(0.0, float(policy.get("max_delay", delay_seconds) or delay_seconds))
    delay = delay_seconds * (backoff_multiplier ** max(0, completed_attempts - 1))
    return min(delay, max_delay) if max_delay > 0 else delay


# How many passes of Parallel For nodes run side by side where this is read.
# The tasks, the worker threads and the inner run of a subgraph that a pass
# starts see it too, because each copies the context it is started from.
_PASSES_SIDE_BY_SIDE: contextvars.ContextVar[int] = contextvars.ContextVar(
    "bionodulo_passes_side_by_side", default=1
)


@contextmanager
def sharing_cores(passes: int) -> Iterator[None]:
    """Let *passes* passes started in this block share the cores; inside another such block they share its share."""
    token = _PASSES_SIDE_BY_SIDE.set(_PASSES_SIDE_BY_SIDE.get() * max(1, passes))
    try:
        yield
    finally:
        _PASSES_SIDE_BY_SIDE.reset(token)


def threads_for_pass(node_class: Any, params: dict[str, Any]) -> dict[str, Any]:
    """A copy of *params* with ``threads`` raised to what the node may use in the pass it runs in."""
    return auto_scale_threads(dict(params), _PASSES_SIDE_BY_SIDE.get(), node_class)


def _declared_maximum(node_class: Any, name: str) -> int | None:
    """The ``max`` the type declares for its input *name*, or ``None`` when it declares none."""
    input_types = declared_input_types(node_class) or {}
    for section in ("required", "optional", "hidden"):
        declaration = (input_types.get(section) or {}).get(name)
        options = declaration[1] if isinstance(declaration, (list, tuple)) and len(declaration) > 1 else None
        maximum = options.get("max") if isinstance(options, dict) else None
        if isinstance(maximum, (int, float)) and not isinstance(maximum, bool) and math.isfinite(maximum):
            return int(maximum)
    return None


def auto_scale_threads(params: dict[str, Any], passes: int = 1, node_class: Any = None) -> dict[str, Any]:
    """Universal thread auto-scaling: raise a node's ``threads`` param to
    the cores this machine can use.

    Bioinformatics tools (samtools, bwa, minimap2, seqkit, etc.) expose a
    ``threads`` parameter that defaults to a conservative 1-4. On a
    16-vCPU cloud VM that means 75%+ of paid compute sits idle.

    Rules:
      - Only scales up: a value at or above the cap is kept.
      - Any lower value is raised to the cap, an explicit ``threads=1``
        included; there is no per-node opt-out.
      - The cap is ``BIONODULO_MAX_THREADS`` when set (the dispatch sets
        it to the provisioned VM's vCPU count), else the detected vCPUs.
      - *passes* passes side by side in a Parallel For share the cap
        evenly, each getting at least 1 (:func:`threads_for_pass`).
      - With *node_class* the value is raised no further than the ``max``
        its ``threads`` input declares: many nodes refuse to run above it.
        A higher value the workflow gives is kept, for the node's own check
        to answer.
      - A node's cache key holds the value scaled to the whole cap, never
        the share and never the declared maximum, so a result is found
        again when the number of passes or the declaration changes.
      - Works on any node with a ``threads`` param; no workflow-specific
        knowledge is required.
    """
    if "threads" not in params:
        return params

    # Respect explicit env override
    max_threads_env = os.environ.get("BIONODULO_MAX_THREADS", "").strip()
    if max_threads_env:
        try:
            cap = max(1, int(max_threads_env))
        except (TypeError, ValueError):
            cap = detected_vcpus()
    else:
        cap = detected_vcpus()
    cap = cap // max(1, passes)
    maximum = _declared_maximum(node_class, "threads")
    if maximum is not None:
        cap = min(cap, maximum)
    cap = max(1, cap)

    try:
        current = int(params.get("threads", 1))
    except (TypeError, ValueError):
        return params

    if current >= cap:
        # Already using enough. Written as text it is the same number: a step
        # that takes whole numbers only would refuse the text.
        if isinstance(params["threads"], str):
            params["threads"] = current
        return params

    # Scale up to the cap
    params["threads"] = cap
    return params
