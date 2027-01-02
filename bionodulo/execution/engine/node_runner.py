"""Running one node of a run.

:func:`take_through_the_stages` leads a node through :func:`gate_node`,
:func:`prepare_node`, :func:`check_files_brought_in` and either
:func:`replay_cache_hit` or :func:`run_node` and :func:`finish_node`;
:func:`run_one_node` is the node's own work under a retry policy, and
:func:`execute_node` one attempt of it. :func:`process_node` does this for a node of
the outer graph, and :class:`~bionodulo.execution.engine.control_flow.BodyRunner`
for one in the body of a loop or try/catch node, on the state of the pass it
runs in. What an error means (:func:`fail_node`, :func:`cancel_node`) is up to
these two.
"""

from __future__ import annotations

import asyncio
import contextlib
import dis
import enum
import functools
import json
import logging
import re
import threading
import time
import traceback
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.core.older_inputs import older_inputs
from bionodulo.environments.provision import refusal_on_this_computer
from bionodulo.execution.cache import Fingerprints, files_of_result
from bionodulo.execution.engine import control_flow
from bionodulo.execution.engine.artifacts import (
    collect_previews,
    folder_name,
    later_folder,
    make_step_folder,
    record_run_event,
    registered_previews,
    replayed_previews,
    tag_subgraph_path,
)
from bionodulo.execution.engine.attempts import FinishedSteps, clear_attempt, folder_entries
from bionodulo.execution.engine.context import ExecutionContext, api_secrets_for_options
from bionodulo.execution.engine.env_prefix import env_prefix_for_node, result_cache_key, result_cache_keys
from bionodulo.execution.engine.inputs import (
    NO_VALUE,
    edge_value,
    files_brought_in,
    inputs_without_a_value,
    links_without_a_value,
    list_input_ports,
    missing_input_reason,
    note_ignored_run_plumbing,
    note_links_without_a_value,
    note_older_names,
    refuse_app_files,
    resolve_file_paths,
    resolve_inputs,
    values_for_step,
    with_defaults,
)
from bionodulo.execution.engine.made_from import (
    digest,
    made_from_key,
    passes_on,
    saves_checkpoint,
    says_it_all,
    source_key,
    starts_a_run,
    texts_in,
)
from bionodulo.execution.engine.mute_bypass import (
    MissingResult,
    announce_skip,
    apply_skip_downstream,
    bypass_node,
    inactive_output_ports,
    missing_results,
    note_missing_in_key,
    skip_decision,
    without_typed_stand_ins,
)
from bionodulo.execution.engine.node_policy import (
    auto_scale_threads,
    bump_memory_directive,
    cache_hash_mode,
    cache_policy,
    continues_on_fail,
    declared_hidden_inputs,
    error_code,
    error_outputs_for,
    node_cache_key,
    node_class_for,
    retry_delay,
    retry_matches_exception,
    retry_policy_for_node,
    threads_for_pass,
    upstream_node_ids,
    without_run_plumbing,
)
from bionodulo.execution.engine.plan import workflow_nodes
from bionodulo.execution.engine.resume_check import record_of
from bionodulo.execution.engine.run_state import RunState
from bionodulo.execution.engine.scheduler import until_stopped
from bionodulo.execution.engine.subgraph import execute_subgraph_node, is_subgraph_node
from bionodulo.execution.errors import LinuxOnlyError, NodeCancelledError, NodeMemoryError
from bionodulo.execution.events import (
    NODE_CACHE_HIT,
    NODE_COMPLETE,
    NODE_ERROR,
    NODE_ESCALATE,
    NODE_FINISHED,
    NODE_RESUME,
    NODE_RETRY,
    NODE_START,
    RUN_CANCELLED,
)
from bionodulo.nodes.packed_files import reading_for, reading_of_step, require_whole
from bionodulo.nodes.planned_outputs import outputs_by_name, outputs_not_made, says_which_output
from bionodulo.nodes.stored_answers import Asking, asking_for
from bionodulo.workflow.control_flow import (
    control_result_inputs,
    executes_loop_body,
    executes_try_catch_branches,
    runner_in,
)
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target_port
from bionodulo.workflow.ui_nodes import node_flag

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor

logger = logging.getLogger(__name__)


# Holds its keys (run functions) weakly so node classes defined at runtime
# (tests, custom nodes) can still be collected.
_RUN_AWAITS_CACHE: weakref.WeakKeyDictionary[Any, bool] = weakref.WeakKeyDictionary()


# Opcodes that suspend a coroutine (await, async for, async with) across the
# supported Python versions: SETUP_ASYNC_WITH is pre-3.11, and from 3.14 on
# async with awaits through GET_AWAITABLE instead of BEFORE_ASYNC_WITH.
_AWAIT_OPCODES = frozenset(
    {
        "GET_AWAITABLE",
        "GET_AITER",
        "GET_ANEXT",
        "BEFORE_ASYNC_WITH",
        "SETUP_ASYNC_WITH",
        "END_ASYNC_FOR",
        "SEND",
    }
)


def _function_body_awaits(function: Any) -> bool:
    """Return True when the body of an ``async def`` awaits anything.

    Decided from the function's bytecode, so no source is read or parsed.
    Only the function's own code object counts: a nested function, lambda or
    generator expression is a separate code object, and a comment or a string
    produces no instruction. A callable without bytecode is assumed to await.
    """
    try:
        instructions = dis.get_instructions(function)
    except TypeError:
        return True
    return any(instruction.opname in _AWAIT_OPCODES for instruction in instructions)


async def execute_node(
    executor: WorkflowExecutor,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Execute a single node via its ``run()`` method."""
    if is_subgraph_node(node):
        return await execute_subgraph_node(executor, ctx, node, inputs)
    node_class = node_class_for(executor.registry, node)
    refusal = refusal_on_this_computer(node_class)
    if refusal:
        raise LinuxOnlyError(refusal)
    if node_class is not None and hasattr(node_class, "run"):
        # The params of a node without inputs stand in the inputs as well, so
        # what prepare_node left out of the params is left out here again.
        kwargs = values_for_step(node_class, {**inputs, **ctx.params})
        hidden_inputs = declared_hidden_inputs(node_class)
        kwargs = {
            k: v
            for k, v in kwargs.items()
            if not str(k).startswith("_") or k in hidden_inputs
        }
        kept = without_run_plumbing(node_class, kwargs)
        if len(kept) != len(kwargs):
            note_ignored_run_plumbing(ctx, sorted(set(kwargs) - set(kept)))
        # In a worker thread: a folder input is listed in full to find links to
        # the app's own files. The walk stops when the run is cancelled, and
        # also when this coroutine is cancelled without the run's event (an
        # event loop that closes cancels its tasks): asyncio.to_thread leaves
        # the thread running, and it would walk on.
        abandoned = threading.Event()
        try:
            await asyncio.to_thread(
                refuse_app_files,
                executor.workspace_dir,
                node_class,
                kept,
                executor.settings,
                ctx.node_dir,
                node_type=str(node.get("type", "")),
                stop=lambda: ctx.cancel_event.is_set() or abandoned.is_set(),
            )
        except asyncio.CancelledError:
            abandoned.set()
            raise
        kwargs = resolve_file_paths(executor.workspace_dir, node_class, kept)
        node_instance = node_class()
        if asyncio.iscoroutinefunction(node_class.run) and run_body_awaits(
            node_class.run
        ):
            raw = await until_stopped(
                node_instance.run(context=ctx, **kwargs),
                ctx.cancel_event,
                starts_programs=lambda: ctx.commands_running > 0,
                name=ctx.node_id,
            )
        elif asyncio.iscoroutinefunction(node_class.run):
            # Declared async but never awaits (a widespread builtin bug
            # class): the body executes synchronously on the first send, so
            # awaiting it inline would run blocking work on the server's
            # event loop. Execute it in a worker thread on a private loop
            # instead, exactly like a plain sync node body.
            def _run_coro() -> Any:
                return asyncio.run(node_instance.run(context=ctx, **kwargs))

            raw = await asyncio.to_thread(_run_coro)
        else:
            # Run synchronous (often CPU- or IO-bound) node bodies off the
            # event loop so a single blocking node cannot stall the server,
            # the queue, or sibling nodes running concurrently.
            raw = await asyncio.to_thread(node_instance.run, context=ctx, **kwargs)
        result = normalize_result(raw, node_class)
        if says_which_output(node_class):
            not_made = outputs_not_made(node_class, result["outputs"])
            if not_made:
                ctx.log("info", f"Not made with these settings: {', '.join(not_made)}")
        return result

    raise RuntimeError(
        f"Node class not found for '{node.get('type', 'unknown')}'. "
        "Ensure the node is registered in the node registry."
    )


def run_body_awaits(run_method: Any) -> bool:
    """Return True when an async ``run`` body actually awaits something.

    Many builtin nodes declare ``async def run`` yet contain no ``await``;
    such bodies execute their entire (often blocking) body inline when
    awaited, stalling the server's event loop for the duration of the
    node. Inspecting the bytecode separates genuinely cooperative coroutines
    from misdeclared synchronous ones. The answer is kept per function, so
    the bytecode is scanned once per node class rather than on every
    execution.
    """
    function = getattr(run_method, "__func__", run_method)
    try:
        return _RUN_AWAITS_CACHE[function]
    except (KeyError, TypeError):
        pass
    awaits = _function_body_awaits(function)
    try:
        _RUN_AWAITS_CACHE[function] = awaits
    except TypeError:
        pass
    return awaits


async def run_one_node(
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    policy: dict[str, Any] | None,
) -> dict[str, Any]:
    """Run one node's own work under a retry policy and return its result.

    The work is the node's ``run()``, or the inner workflow of a subgraph. It
    is repeated while *policy* (see
    :func:`~bionodulo.execution.engine.node_policy.retry_policy_for_node`)
    allows another attempt for the failure; ``None`` means one attempt. The
    result carries the number of attempts, and so does the exception that
    ends them. A cancelled run is never retried.
    """
    executor = ctx.executor
    if executor is None:
        raise RuntimeError(f"Node '{ctx.node_id}' has no executor to run in")
    max_retries = max(0, int(policy.get("max_retries", 0) or 0)) if policy else 0
    max_attempts = max_retries + 1
    attempts = 0
    if not is_subgraph_node(node) and (
        # The subgraph around this step is tried again. The step finished in
        # an earlier attempt of it, and nothing can replay that result.
        ctx.finished_steps.nobody_holds(ctx.node_dir) or _was_cut_off(executor, ctx, node)
    ):
        await _start_clean(ctx, node, 1, frozenset())
    staged = folder_entries(ctx.node_dir) if max_attempts > 1 else frozenset()

    while True:
        attempts += 1
        try:
            result = await execute_node(executor, ctx, node, inputs)
            result["attempts"] = attempts
            return result
        except NodeCancelledError:
            raise
        except Exception as exc:
            if attempts >= max_attempts or not retry_matches_exception(policy, exc):
                setattr(exc, "attempts", attempts)
                raise
            next_attempt = attempts + 1
            delay = retry_delay(policy, attempts)
            # Why the last attempt failed and how long the next one waits: nothing else says it while the run goes.
            again = {
                "attempt": next_attempt,
                "max_attempts": max_attempts,
                "error": ctx.hide_credentials(str(exc) or type(exc).__name__),
                "delay_seconds": delay,
            }
            ctx.emit(NODE_RETRY, {"run_id": ctx.run_id, "node_id": ctx.node_id, **again})
            record_run_event(
                executor.run_store,
                ctx.run_id,
                NODE_RETRY,
                tag_subgraph_path(
                    ctx.run_metadata,
                    {
                        "node_id": ctx.node_id,
                        **again,
                        "error_code": error_code(exc),
                        **ctx.scope_tags,
                    },
                ),
            )
            if isinstance(exc, NodeMemoryError):
                apply_memory_escalation(executor.run_store, ctx, policy, next_attempt)
            ctx.forget_previews()
            staged = await _start_clean(ctx, node, attempts, staged)
            if delay > 0 and not ctx.cancel_event.is_set():
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(ctx.cancel_event.wait(), delay)
            if ctx.cancel_event.is_set():
                raise NodeCancelledError(f"Node '{ctx.node_id}' was cancelled before attempt {next_attempt}") from exc


def _was_cut_off(executor: WorkflowExecutor, ctx: ExecutionContext, node: dict[str, Any]) -> bool:
    """Whether the step's folder holds what it had made when its machine was taken away, and it cannot go on from that.

    A tool refuses a folder it finds in use, or takes the half for its own
    work. A node class that can go on says so with ``GOES_ON_FROM_OWN_FILES``.
    """
    if not executor.takes_over or not folder_entries(ctx.node_dir):
        return False
    return not getattr(node_class_for(executor.registry, node), "GOES_ON_FROM_OWN_FILES", False)


async def _start_clean(
    ctx: ExecutionContext, node: dict[str, Any], attempt: int, staged: frozenset[str]
) -> frozenset[str]:
    """Clear a step's folder of its last *attempt* before the next one starts.

    What a subgraph's inner steps finished stays: another step may be using
    those files, and the next attempt replays them. The deleting is done in a
    worker thread, because it can take many seconds; it stops when the run is
    cancelled. Returns *staged*, the names that are not the attempts' own,
    with the folder the logs went to.
    """
    params = node.get("params")
    inner = params.get("workflow") if is_subgraph_node(node) and isinstance(params, dict) else None
    inner_steps = workflow_nodes(inner) if isinstance(inner, dict) else []
    abandoned = threading.Event()
    try:
        cleared = await asyncio.to_thread(
            clear_attempt,
            ctx.node_dir,
            attempt,
            staged=staged,
            kept=ctx.finished_steps.below(ctx.node_dir),
            taken=[str(step.get("id", "")) for step in inner_steps if isinstance(step, dict)],
            stop=lambda: ctx.cancel_event.is_set() or abandoned.is_set(),
        )
    except asyncio.CancelledError:
        abandoned.set()
        raise
    if cleared.removed:
        ctx.log("info", f"Removed {cleared.removed} item(s) an earlier attempt left, so the next one starts clean")
    if cleared.log_folder is None:
        return staged
    ctx.log("info", f"The logs of the earlier attempt are in {cleared.log_folder}")
    return staged | {cleared.log_folder}


def apply_memory_escalation(
    run_store: Any,
    ctx: ExecutionContext,
    policy: dict[str, Any] | None,
    attempt: int,
) -> None:
    """Record (and where possible apply) a memory escalation on OOM retry.

    The multiplier is only honoured where the engine can actually deliver
    it today: nodes exposing a ``memory`` directive parameter (the
    ``hpc_submit_job`` family feeds it straight into the scheduler's mem
    directive, so the resubmission carries the bumped value). Nodes without
    such a parameter record the escalation intent only — no fake bumps.
    """
    escalate = policy.get("escalate") if isinstance(policy, dict) else None
    multiplier = 1.0
    if isinstance(escalate, dict):
        try:
            multiplier = max(1.0, float(escalate.get("memory_multiplier", 1.0) or 1.0))
        except (TypeError, ValueError):
            multiplier = 1.0
    elif escalate is None:
        return
    applied = False
    bumped = ""
    current = ctx.params.get("memory")
    if multiplier > 1.0 and isinstance(current, str) and current:
        bumped = bump_memory_directive(current, multiplier)
        if bumped and bumped != current:
            ctx.params["memory"] = bumped
            applied = True
    record = {
        "node_id": ctx.node_id,
        "attempt": attempt,
        "memory_multiplier": multiplier,
        "applied": applied,
    }
    if applied:
        record["memory"] = bumped
    ctx.run_metadata.setdefault("escalations", []).append(record)
    ctx.emit(NODE_ESCALATE, {"run_id": ctx.run_id, **record})
    record_run_event(
        run_store, ctx.run_id, NODE_ESCALATE, tag_subgraph_path(ctx.run_metadata, {**record, **ctx.scope_tags})
    )


def normalize_result(
    raw: Any,
    node_class: Any,
) -> dict[str, Any]:
    """Normalize node return value to dict format expected by the executor.

    The files of a node that says which file is which output are named by that
    rule, the same as in the dry run; any other tuple is named by position.
    """
    if isinstance(raw, dict):
        outputs = raw.get("outputs")
        if not isinstance(outputs, dict):
            raise ValueError("Node result dict must return an 'outputs' mapping")
        return raw
    if isinstance(raw, tuple):
        if raw and says_which_output(node_class) and all(isinstance(value, (str, Path)) for value in raw):
            return {"outputs": outputs_by_name(node_class, [Path(value) for value in raw])}
        return_names = getattr(node_class, "RETURN_NAMES", ()) or ()
        outputs: dict[str, Any] = {}
        for idx, val in enumerate(raw):
            name = return_names[idx] if idx < len(return_names) else f"output_{idx}"
            outputs[name] = val
        return {"outputs": outputs}
    if raw is None:
        raise ValueError("Node did not return outputs")
    # Single scalar value
    return_names = getattr(node_class, "RETURN_NAMES", ()) or ()
    name = return_names[0] if return_names else "default"
    return {"outputs": {name: raw}}


def inline_output_validation_rules(node: dict[str, Any]) -> dict[str, dict[str, Any]]:
    ui = node.get("ui")
    if not isinstance(ui, dict):
        return {}
    validation = ui.get("validation")
    if not isinstance(validation, dict):
        return {}
    outputs = validation.get("outputs")
    if not isinstance(outputs, dict):
        return {}
    rules: dict[str, dict[str, Any]] = {}
    for output_name, raw_rule in outputs.items():
        if not isinstance(raw_rule, dict):
            continue
        if raw_rule.get("enabled") is False:
            continue
        rules[str(output_name)] = dict(raw_rule)
    return rules


async def apply_inline_output_validations(
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    outputs: dict[str, Any],
) -> dict[str, Any]:
    rules = inline_output_validation_rules(node)
    if not rules:
        return outputs

    if ctx.registry is not None:
        # The registry imports node modules under its lock. Importing the
        # family here first could meet another thread half way through it. When
        # the lookup finds nothing, the import below raises the real error.
        await asyncio.to_thread(ctx.registry.get, "data_validator")
    try:
        from bionodulo.nodes.builtin.workflow_enhancement import DataValidatorNode
    except Exception as exc:  # pragma: no cover - import failure is environment-specific
        raise RuntimeError(f"Inline validation could not load Data Validator: {exc}") from exc

    validator = DataValidatorNode()
    validation_records = ctx.run_metadata.setdefault("inline_validations", [])
    for output_name, rule in rules.items():
        if output_name not in outputs:
            raise RuntimeError(f"Inline validation output '{output_name}' not found for node '{ctx.node_id}'")
        validator_kwargs = without_run_plumbing(DataValidatorNode, dict(rule))
        validator_kwargs.pop("enabled", None)
        validator_kwargs["input"] = outputs[output_name]
        validator_kwargs.setdefault("fail_on_error", True)
        _, passed, report, report_file, _ = await validator.run(context=ctx, **validator_kwargs)
        validation_records.append(
            {
                "node_id": ctx.node_id,
                "output": output_name,
                "passed": bool(passed),
                "report": report,
                "report_file": report_file,
            }
        )
    return outputs


class NodeOutcome(enum.Enum):
    """How a node left the stages."""

    DONE = "done"  # ran, was replayed from the cache, restored from a checkpoint or bypassed
    SKIPPED = "skipped"  # muted, or fed by a connection that carries nothing
    FAILED = "failed"  # failed, and the run goes on
    STOP = "stop"  # cancelled, or failed in a run that stops on the first error
    REFUSED = "refused"  # not started on this computer: what is behind it does not run, all others do


@dataclass
class NodeStep:
    """One node on its way through the stages, and what each stage worked out for the next."""

    node_id: str
    node: dict[str, Any]
    node_type: str
    node_class: Any = None
    started_at: float = 0.0
    inputs: dict[str, Any] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    upstream_keys: dict[str, str | None] = field(default_factory=dict)
    # Of a report: the links that brought it nothing.
    missing: list[MissingResult] = field(default_factory=list)
    cache_key: str | None = None
    # When a person asked for a new result: every key an older one may be found under.
    older_keys: tuple[str, ...] = ()
    # The same for a step without a stored result: the key it hands on, which a new result takes over.
    remade_key: str | None = None
    marker: dict[str, Any] | None = None
    ctx: ExecutionContext | None = None
    # What the step handed back when it did its own work now.
    result: dict[str, Any] | None = None

    def context(self) -> ExecutionContext:
        if self.ctx is None:
            raise RuntimeError(f"Node '{self.node_id}' was not prepared")
        return self.ctx


async def process_node(state: RunState, index: int, node_id: str) -> str:
    """Take one node of the outer graph through the stages.

    This is what the scheduler calls per node: ``"stop"`` ends the
    dispatching of further nodes, ``"done"`` lets the nodes behind this one
    start, and ``"refused"`` keeps only those from starting. An error in any stage, the decision whether the node runs and a
    check that fails on a result replayed from the cache included, is a
    failure of this node.
    """
    node = state.plan.nodes[node_id]
    step = NodeStep(
        node_id=node_id, node=node, node_type=node.get("type", "unknown"), started_at=time.time()
    )
    try:
        outcome = await take_through_the_stages(state, step, index)
    except Exception as exc:
        outcome = cancel_node(state, step) if was_cancelled(state, exc) else fail_node(state, step, exc)
    return outcome.value if outcome in (NodeOutcome.STOP, NodeOutcome.REFUSED) else "done"


async def take_through_the_stages(state: RunState, step: NodeStep, index: int) -> NodeOutcome:
    """Decide on, prepare, check and run one node, or replay its stored result.

    The one way for a node of the graph and for one of a body. They differ in
    what an error means, which is for the caller to say; whatever is asked
    before a node runs belongs in here.
    """
    outcome = gate_node(state, step, index)
    if outcome is None:
        outcome = await prepare_node(state, step)
    if outcome is not None:
        return outcome
    ctx = step.context()
    asking = Asking(ctx.force, state.asked, state.executor.cache.last_cleared())
    with reading_for(reading_of_step(ctx, _cores_for(step))), asking_for(asking):
        await check_files_brought_in(state, step)
        if step.marker is not None:
            return await replay_cache_hit(state, step, step.marker)
        step.result = await run_node(state, step)
        await finish_node(state, step, step.result)
    return NodeOutcome.DONE


def was_cancelled(state: RunState, exc: Exception) -> bool:
    """Whether *exc* ended a node because the run was stopped. One that says so in a run nobody stopped has failed."""
    return isinstance(exc, NodeCancelledError) and state.cancel_event.is_set()


def gate_node(state: RunState, step: NodeStep, index: int) -> NodeOutcome | None:
    """Decide whether the node runs at all; ``None`` when it does.

    A cancelled run stops here. The node a run resumes from is restored from
    its checkpoint, a muted node and one fed by a connection that carries
    nothing are skipped, and a bypassed node hands its main input on. The
    node's inputs are resolved here because a bypass needs them.
    """
    run_id, node_id, node, plan = state.run_id, step.node_id, step.node, state.plan
    registry = state.executor.registry
    if state.cancel_event.is_set():
        state.emit(RUN_CANCELLED, {"run_id": run_id, "node_id": node_id})
        state.note_cancelled_at(node_id)
        return NodeOutcome.STOP

    # Until it hands on something: a body can hold a step that also ran around it.
    state.node_cache_keys[node_id] = None
    state.files_read_by(node_id)
    # Already skipped by a flow-control node upstream (skip_downstream).
    if node_id in state.skipped_nodes and node_id in state.node_results:
        return NodeOutcome.SKIPPED

    resume = plan.resume
    if resume is not None and node_id == resume.node_id:
        state.emit(
            NODE_RESUME,
            {"run_id": run_id, "node_id": node_id, "checkpoint": resume.checkpoint, "outputs": resume.outputs},
        )
        state.record_node(
            node_id,
            {"status": "resumed", "outputs": resume.outputs, "checkpoint": resume.checkpoint},
            cache_key=None,
        )
        state.node_outputs[node_id] = resume.outputs
        state.node_cache_keys[node_id] = resume.hands_on
        return NodeOutcome.DONE

    step.started_at = time.time()
    started = {"run_id": run_id, "node_id": node_id, "node_type": step.node_type}
    if not state.in_body:
        # A position among the steps of the run; a body's nodes are no steps of it.
        started["progress"] = f"{index + 1}/{len(plan.order)}"
    state.emit(NODE_START, started)
    # Durable start time: the run log reports when each step actually ran,
    # after a reload as much as live.
    state.record_event(NODE_START, {"node_id": node_id, "node_type": step.node_type})

    step.node_class = node_class_for(registry, node)
    skip = skip_decision(
        registry,
        node_id,
        node,
        step.node_class,
        plan.edge_map,
        state.skipped_nodes,
        state.node_inactive_outputs,
        plan.all_nodes,
        plan.edges,
        withheld=state.node_withheld_outputs,
        owner_of=plan.owner_of,
    )
    if skip is not None:
        state.node_results[node_id] = announce_skip(state.emit, run_id, node_id, skip)
        state.skipped_nodes.add(node_id)
        return NodeOutcome.SKIPPED

    try:
        step.inputs = resolve_inputs(
            registry,
            node_id,
            node,
            plan.edge_map,
            state.node_outputs,
            plan.workflow_parameters,
            input_overrides=state.input_overrides,
        )
    except Exception as exc:
        return _fail_before_run(state, step, f"Input resolution failed for {node_id}: {exc}", exc)

    if node_flag(node, "bypassed"):
        state.node_results[node_id] = bypass_node(
            registry,
            state.emit,
            run_id,
            node_id,
            node,
            plan.edge_map,
            state.node_outputs,
            step.inputs,
            state.input_overrides,
            plan.edges,
            state.node_inactive_outputs,
        )
        state.node_outputs[node_id] = state.node_results[node_id]["outputs"]
        state.node_cache_keys[node_id] = _keys_passed_on(state, node_id, node, state.node_results[node_id]["passed"])
        return NodeOutcome.DONE
    step.missing = missing_results(
        registry,
        node_id,
        node,
        plan.edge_map.get(node_id, []),
        state.node_outputs,
        state.skipped_nodes,
        state.node_inactive_outputs,
        plan.all_nodes,
        plan.edges,
        plan.owner_of,
        state.node_withheld_outputs,
        state.input_overrides.get(node_id),
    )
    without_typed_stand_ins(step.inputs, step.missing, step.node_class, _filled_ports(state, node_id))
    return None


def _filled_ports(state: RunState, node_id: str) -> set[str]:
    """The inputs of a node that a link, or a port of the subgraph around it, gave a value."""
    linked = {
        edge_target_port(edge)
        for edge in state.plan.edge_map.get(node_id, ())
        if edge_value(edge, state.node_outputs) is not NO_VALUE
    }
    return linked | set(state.input_overrides.get(node_id, {}))


def _key_into(state: RunState, node_id: str, node: dict[str, Any], port: str) -> str | None:
    """One key for everything that comes into *port* of the node, None when nothing there has one."""
    return state.key_into(node_id, port, gathers=port in list_input_ports(state.executor.registry, node))


def _keys_passed_on(
    state: RunState, node_id: str, node: dict[str, Any], passed: dict[str, str]
) -> dict[str, str | None]:
    """The keys of a node whose outputs *passed* hold the value of an input, by output."""
    return {output: _key_into(state, node_id, node, source) for output, source in passed.items()}


def _linked_inputs(state: RunState, node_id: str, node: dict[str, Any]) -> dict[str, bool]:
    """The inputs whose value comes through a link, each with whether the keys of what comes in there say it all."""
    lists = list_input_ports(state.executor.registry, node)
    ports = [edge_target_port(edge) for edge in state.plan.edge_map.get(node_id, ())]
    ports += state.input_overrides.get(node_id, {})
    keys = {port: state.keys_into(node_id, port, gathers=port in lists) for port in dict.fromkeys(ports)}
    return {port: all(says_it_all(key) for key in found) for port, found in keys.items() if found}


def _is_a_source(state: RunState, step: NodeStep, linked: dict[str, bool]) -> bool:
    """Whether nothing but its content says what the node hands on: it always runs, and nothing came in through a link."""
    return (
        cache_policy(step.node_class) == "always_run"
        and not linked
        and not passes_on(step.node_class)
        and state.filled_in.key_for(step.node_id) is None
    )


async def _key_without_a_stored_result(
    state: RunState, step: NodeStep, params: dict[str, Any], linked: dict[str, bool]
) -> str | dict[str, str | None] | None:
    """What a node hands on whose result is not stored (see :mod:`~bionodulo.execution.engine.made_from`)."""
    node_id, node, node_class = step.node_id, step.node, step.node_class
    passed = passes_on(node_class)
    is_a_source = _is_a_source(state, step, linked)
    reads, by = state.files_read_by(node_id), _shown_place(state, node_id)
    key: str | None = None
    if reads is not None or not (passed or is_a_source):
        declared = declared_hidden_inputs(node_class)
        try:
            key = await asyncio.to_thread(
                made_from_key,
                state.executor,
                node_type=step.node_type,
                node_class=node_class,
                params=params,
                linked=linked,
                upstream_keys=step.upstream_keys,
                hidden={name: value for name, value in state.hidden_keys.items() if name in declared},
                by=by,
                runs_others=executes_loop_body(node_class) or executes_try_catch_branches(node_class),
                settled=state.settled_keys,
                reads=reads,
            )
        except Exception:
            # The step itself needs no key. Those behind it must not take an
            # older result for this one, so it hands on a key no other run has.
            logger.warning("Could not say what step %s was made from", node_id, exc_info=True)
            key = digest("nobody knows", state.run_id, by)
            if reads is not None:
                reads.note_unknown(by)
        if reads is not None and saves_checkpoint(node_class):
            saved = [step.inputs.get(name) for name in passed.values()]
            await asyncio.to_thread(reads.note_value, saved, cache_hash_mode(state.executor.settings), by)
    if passed:
        return _keys_passed_on(state, node_id, node, passed)
    return None if is_a_source else key


def _note_called(state: RunState, step: NodeStep, key: str, *, remade: bool) -> None:
    """Note for a later resume what the result of *key* is called, which this step hands on; *remade* when it is made again now."""
    reads, cache = state.files_read_by(step.node_id), state.executor.cache
    if reads is not None:
        reads.note_called(key, cache.key_made_in(key, state.run_id) if remade else cache.key_for_readers(key))


async def _hand_on_without_a_stored_result(state: RunState, step: NodeStep, params: dict[str, Any]) -> None:
    """Give the steps behind a node whose result is not stored the key to know it by.

    A person may have asked for the node because of a change no key sees. Its
    key is the same then, so the steps behind it need the making of it too, as
    for a stored result. A source has no key at all, and gets one by that
    request only. When a whole body runs again, the control node around it says
    so to the steps outside, and only a subgraph or a Sub-Workflow in the body
    has stored results that could be taken for the new ones. Without one the
    steps of the body note nothing: a loop of many passes makes one note then.
    """
    linked = _linked_inputs(state, step.node_id, step.node)
    is_a_source = _is_a_source(state, step, linked)
    key = await _key_without_a_stored_result(state, step, params, linked)
    if is_a_source:
        key = source_key(step.node_type, params)
    if isinstance(key, str):
        if step.node_id in state.force_nodes or (state.force and state.stores_results):
            step.remade_key = key
        known = state.executor.cache.key_for_readers(key)
        _note_called(state, step, key, remade=step.remade_key is not None)
        key = None if is_a_source and known == key else known
    state.node_cache_keys[step.node_id] = key


def _shown_place(state: RunState, node_id: str) -> str:
    """The node's id behind the steps it runs in, the same in every pass."""
    return re.sub(r"@[^/]+", "", f"{state.scoped_prefix}{node_id}")


def _fail_before_run(state: RunState, step: NodeStep, reason: str, exc: Exception) -> NodeOutcome:
    """Record a node that failed before its own work started.

    It is announced with ``node_error``, not with the run-level ``error``:
    only that turns the node red on the canvas. It is stored like any other
    failure, so the run log and the run history can still say why after the
    live stream is gone. The run goes on behind a node set to continue on
    failure, with its error outputs, as it does after a later failure.
    """
    message = state.typed.hide(reason)
    code = error_code(exc)
    state.emit(NODE_ERROR, {"run_id": state.run_id, "node_id": step.node_id, "error": message})
    state.record_event(
        NODE_ERROR, {"node_id": step.node_id, "error": message, "error_code": code, "attempts": 0}
    )
    failure: dict[str, Any] = {"status": "failed", "error": message, **_named_code(code)}
    goes_on = continues_on_fail(step.node)
    if goes_on:
        handed_on = error_outputs_for(
            node=step.node, error=exc, message=message, traceback_text="", attempts=0, hide=state.typed.hide
        )
        failure["continue_on_fail"] = True
        failure["outputs"] = handed_on
        state.node_outputs[step.node_id] = handed_on
    state.record_node(step.node_id, failure, cache_key=None, started_at=step.started_at, error=message)
    state.failed_nodes.add(step.node_id)
    if goes_on:
        return NodeOutcome.FAILED
    return NodeOutcome.STOP if state.stop_on_error else NodeOutcome.FAILED


def _named_code(code: Any) -> dict[str, str]:
    """The ``error_code`` a failed node's stored result carries.

    A library's exception may carry anything as its ``code`` (an HTTP status,
    a method); the stored result keeps names only.
    """
    return {"error_code": code} if isinstance(code, str) and code else {}


async def prepare_node(state: RunState, step: NodeStep) -> NodeOutcome | None:
    """Work out what the node runs on: parameters, cache key, step folder, environment and context."""
    executor, plan = state.executor, state.plan
    node_id, node, node_class = step.node_id, step.node, step.node_class
    params = with_defaults(node, step.inputs, node_class, plan.workflow_parameters)
    if state.hidden_inputs:
        declared = declared_hidden_inputs(node_class)
        params.update({name: value for name, value in state.hidden_inputs.items() if name in declared})
    step.params = threads_for_pass(node_class, values_for_step(node_class, params))

    missing = inputs_without_a_value(node_class, step.params)
    if missing:
        reason = missing_input_reason(
            executor.registry, {**node, "id": node_id}, missing, plan.edge_map.get(node_id, []), plan.all_nodes
        )
        return _fail_before_run(state, step, reason, ValueError(reason))

    for edge in plan.edge_map.get(node_id, []):
        source = edge_source(edge)
        step.upstream_keys[f"{source}:{edge_source_port(edge)}->{edge_target_port(edge)}"] = state.key_behind(edge)
    for port, handed_in in state.input_keys.get(node_id, {}).items():
        if handed_in is not None:
            step.upstream_keys[f"->{port}"] = handed_in
    written_in = state.filled_in.key_for(node_id)
    if written_in is not None:
        step.upstream_keys["{{}}"] = written_in
    note_missing_in_key(step.upstream_keys, step.missing)

    asked_again = state.force or node_id in state.force_nodes
    # A subgraph, a loop and a try/catch node always run again: what they
    # run inside keeps its own caching. So does every node of a body.
    not_whole: str | None = None
    always_runs = (
        state.in_body
        or is_subgraph_node(node)
        or executes_loop_body(node_class)
        or executes_try_catch_branches(node_class)
        or cache_policy(node_class) == "always_run"
    )
    if always_runs:
        if not is_subgraph_node(node):
            await _hand_on_without_a_stored_result(state, step, params)
    else:
        # Keyed on content fingerprints instead of absolute paths, so a
        # rerun in a fresh run directory still hits entries from an earlier
        # run whose inputs are byte-identical. Hashing reads the input
        # files, so it runs off the event loop.
        seen = Fingerprints()
        try:
            key = await asyncio.to_thread(
                node_cache_key,
                executor,
                node_type=step.node_type,
                node_class=node_class,
                # Not the share of a pass, and not the values as the node gets
                # them: the key must not change with the number of passes, and an
                # empty number and a declared maximum keep the key they always had.
                params=auto_scale_threads(params),
                inputs=step.inputs,
                upstream_keys=step.upstream_keys,
                seen=seen,
            )
        except (TypeError, ValueError):
            # A value no key can hold, such as an object of another step. It
            # does not keep a step from running whose stored result nobody wants.
            if not asked_again:
                raise
            key = None
        reads = state.files_read_by(node_id)
        if reads is not None:
            linked = _linked_inputs(state, node_id, node)
            reads.note(seen, _shown_place(state, node_id), texts_in([step.inputs.get(port) for port in linked]))
        if asked_again and key is not None:
            # The older result is not looked for, and the new one takes its place.
            step.cache_key, step.older_keys = result_cache_keys(executor, node, key, plan.workflow_env)
        else:
            # A key that does not depend on paths lets a rerun hit entries written
            # by an earlier run, whose outputs point at that run's directory. The
            # lookup treats an entry whose files are not what they were as a miss,
            # so the node then runs again under this run.
            step.cache_key, step.marker, not_whole = await result_cache_key(
                executor, node, key, plan.workflow_env, trust_times=not executor.takes_over
            )
        if step.cache_key is not None:
            state.node_cache_keys[node_id] = executor.cache.key_for_readers(step.cache_key)
            _note_called(state, step, step.cache_key, remade=bool(step.older_keys))
        else:
            # It runs without the cache, but those behind it still have to see what it was made from.
            await _hand_on_without_a_stored_result(state, step, params)

    try:
        node_dir = make_step_folder(state.run_root, state.folder_names.get(node_id, node_id))
    except ValueError as exc:
        return _fail_before_run(state, step, str(exc), exc)

    step.ctx = ExecutionContext(
        run_id=state.run_id,
        node_id=node_id,
        node_type=step.node_type,
        node_dir=node_dir,
        workspace_dir=executor.workspace_dir,
        params=step.params,
        api_secrets=api_secrets_for_options(executor.settings, state.options),
        emit=state.emit,
        cancel_event=state.cancel_event,
        env_prefix=env_prefix_for_node(executor.registry, node, plan.workflow_env),
        run_metadata=state.run_metadata,
        executor=executor,
        registry=executor.registry,
        hpc_backend=executor.hpc_backend,
        workflow_env=plan.workflow_env,
        scope_tags=state.scope_tags(node_id),
        # A step of the run's own graph starts a record; one inside a subgraph adds to that subgraph's.
        finished_steps=state.finished_steps if state.finished_steps is not None else FinishedSteps(state.stored_before),
        typed=state.typed,
        force=asked_again,
        input_keys=(
            {port: _key_into(state, node_id, node, port) for port in _linked_inputs(state, node_id, node)}
            if is_subgraph_node(node) or starts_a_run(node_class)
            else {}
        ),
        filled_in=state.filled_in,
        files_read=state.files_read_by(node_id),
        # Only a step of the run's own graph can be resumed from.
        made_from=(
            functools.partial(record_of, state, node_id)
            if state.files_read is not None and saves_checkpoint(node_class)
            else None
        ),
        missing_results=step.missing,
    )
    if step.marker is None and not_whole is not None:
        message = f"Runs again, because its stored result is not whole: {not_whole}"
        step.ctx.log("info", message)
        # The stored log of the run says it as well.
        state.run_metadata.setdefault("made_again", []).append({"node_id": node_id, "message": message})
    if older_inputs(node_class):
        # Without its class: the values the workflow holds, and none of the type's defaults.
        note_older_names(step.ctx, node_class, with_defaults(node, step.inputs, None, plan.workflow_parameters))
    note_links_without_a_value(step.ctx, [
        *(result.note() for result in step.missing if result.why), *_empty_links(state, step),
    ])
    return None


def _cores_for(step: NodeStep) -> int:
    """How many cores the step may use: its threads, or without such an input its share of the machine."""
    try:
        return int(step.params["threads"])
    except (KeyError, TypeError, ValueError):
        return int(threads_for_pass(None, {"threads": 1})["threads"])


async def check_files_brought_in(state: RunState, step: NodeStep) -> None:
    """Stop the step when a packed file that a person gave it breaks off (:mod:`bionodulo.nodes.packed_files`).

    It is asked before a stored result is handed on, too: one that was made
    from such a file before anybody looked must not come back. The key of the
    step stays what it was, so a result of a whole file is used again. A node
    that runs others itself opens no file: each of those is asked by itself.
    """
    node_class = step.node_class
    if is_subgraph_node(step.node) or executes_loop_body(node_class) or executes_try_catch_branches(node_class):
        return
    # What a person typed into the loop or Try/Catch around a body comes in without a key, and is no step's work.
    typed_around = {control for control in state.plan.owner_of.values() if state.node_cache_keys.get(control) is None}
    linked = {
        edge_target_port(edge)
        for edge in state.plan.edge_map.get(step.node_id, ())
        if edge_value(edge, state.node_outputs) is not NO_VALUE and edge_source(edge) not in typed_around
    }
    for port in state.input_overrides.get(step.node_id, {}):
        # What a person typed on the port of a subgraph comes in without a key. So does the copy that an input
        # step made, which is known to be whole.
        if state.input_keys.get(step.node_id, {}).get(port) is None:
            linked.discard(port)
        else:
            linked.add(port)

    def check() -> None:
        executor, ctx = state.executor, step.context()
        try:
            require_whole(files_brought_in(
                executor.workspace_dir, node_class, step.params, linked, node_type=step.node_type
            ))
        except ValueError:
            # A place the step may not read at all is the first thing to say.
            refuse_app_files(
                executor.workspace_dir, node_class, step.params, executor.settings, ctx.node_dir,
                node_type=step.node_type, stop=ctx.cancel_event.is_set,
            )
            raise

    await asyncio.to_thread(check)


def _empty_links(state: RunState, step: NodeStep) -> list[str]:
    """What :func:`links_without_a_value` says of the links this node waited for.

    Left out are the links by which a body hands its result back to this
    control node, and those a skipped step or a branch not taken left empty:
    only a Merge runs behind one of these, and the run warns by itself where
    a mute or a bypass is the reason.
    """
    plan, node_id = state.plan, step.node_id
    results = control_result_inputs(step.node_class, step.node_type)
    waited_for = [
        edge
        for edge in plan.edge_map.get(node_id, [])
        if edge_target_port(edge) not in results
        and runner_in({node_id}, edge_source(edge), plan.owner_of) is None
        and edge_source(edge) not in state.skipped_nodes
        and edge_source_port(edge) not in state.node_inactive_outputs.get(edge_source(edge), ())
    ]
    return links_without_a_value(
        state.executor.registry, step.node, waited_for, plan.all_nodes, state.node_outputs, state.failed_nodes,
        state.input_overrides.get(node_id, {}),
    )


def _leave_stored_files_alone(state: RunState, step: NodeStep) -> None:
    """Have a step that is about to run work beside the files a stored result leads to, not among them.

    The step may have finished in its folder before: in an earlier attempt of
    the subgraph around it, or before the run's machine was reclaimed. When it
    runs again, its key is another one or it has none, and the older result
    stays good for its own key. A subgraph, loop or try/catch node keeps its
    folder, because the steps inside it are each asked for themselves.
    """
    ctx, number = step.context(), 1
    if ctx.finished_steps.is_free(ctx.node_dir):
        return
    older = ctx.node_dir
    taken = {str(node_id).casefold() for node_id in state.plan.all_nodes}
    while not ctx.finished_steps.is_free(ctx.node_dir):
        number += 1
        if folder_name(step.node_id, number).casefold() not in taken:
            ctx.node_dir = make_step_folder(state.run_root, step.node_id, number)
    state.folder_numbers[step.node_id] = number
    ctx.log("info", f"Runs in {ctx.node_dir.name}, because a stored result still uses the files in {older.name}")


async def replay_cache_hit(state: RunState, step: NodeStep, marker: dict[str, Any]) -> NodeOutcome:
    """Hand on the outputs an earlier execution stored for the same key instead of running the node."""
    run_id, node_id, node_class = state.run_id, step.node_id, step.node_class
    ctx = step.context()
    if marker.get("files") is None and step.cache_key is not None:
        # Stored by an older version. It counts as it is, and from now on a change to its files is seen.
        files = await asyncio.to_thread(files_of_result, marker.get("outputs", {}), _runs_of(state))
        state.executor.cache.note_files(step.cache_key, marker, files)
    cached_outputs = await apply_inline_output_validations(ctx=ctx, node=step.node, outputs=marker.get("outputs", {}))
    inactive = inactive_output_ports(marker, cached_outputs, node_class)
    if inactive:
        state.node_inactive_outputs[node_id] = inactive
    apply_skip_downstream(
        run_id, node_id, marker, node_class, state.plan.nodes, state.node_results, state.skipped_nodes, state.emit
    )
    # The files can be those of an earlier attempt that worked beside a still
    # older result: whoever looks for them by the record needs to know.
    folder = later_folder(state.run_root, node_id, cached_outputs, state.plan.all_nodes)
    state.emit(
        NODE_CACHE_HIT,
        {
            "run_id": run_id, "node_id": node_id, "cache_key": step.cache_key, "outputs": cached_outputs,
            "folder": str(state.run_root / folder if folder else state.folder_of(node_id)),
        },
    )
    state.record_node(
        node_id,
        {"status": "cached", "cache_key": step.cache_key, "outputs": cached_outputs},
        cache_key=step.cache_key,
        started_at=step.started_at,
        **({"folder": folder} if folder else {}),
    )
    # Replay pointer: a cached node materialises no files under this run,
    # so consumers that scan the run tree (campaign results, audits) see an
    # empty folder for a fully replayed branch. A small pointer file records
    # where the real outputs live without copying them. A folder with the
    # files of a stored result is not empty, and nothing is added to it.
    if ctx.finished_steps.is_free(ctx.node_dir):
        try:
            ctx.node_dir.mkdir(parents=True, exist_ok=True)
            (ctx.node_dir / "replay.json").write_text(
                json.dumps({"cache_key": step.cache_key, "outputs": cached_outputs}, sort_keys=True),
                encoding="utf-8",
            )
        except OSError:
            logger.debug("replay pointer not written for %s", node_id, exc_info=True)
    # Durable progress record: a healthy run must leave evidence in the run
    # events, not just workspace files. Live-only events made a 15 hour
    # field run indistinguishable from a hang.
    state.record_event(NODE_CACHE_HIT, {"node_id": node_id, "node_type": step.node_type})
    state.node_outputs[node_id] = cached_outputs
    state.previews.extend(replayed_previews(ctx, {**marker, "outputs": cached_outputs}, node_class))
    return NodeOutcome.DONE


async def run_node(state: RunState, step: NodeStep) -> dict[str, Any]:
    """Do the node's own work and return its result.

    A loop or try/catch node runs its body nodes itself, at any depth; any
    other node runs under the nearest retry policy upstream of it.
    """
    plan, node_id = state.plan, step.node_id
    ctx = step.context()
    if executes_loop_body(step.node_class):
        return await control_flow.execute_loop_node(state, ctx, step.node, step.inputs)
    if executes_try_catch_branches(step.node_class):
        return await control_flow.execute_try_catch_node(state, ctx, step.node, step.inputs)
    if not is_subgraph_node(step.node):
        _leave_stored_files_alone(state, step)
        ctx.finished_steps.starts_again(ctx.node_dir)
    policy = retry_policy_for_node(node_id, upstream_node_ids(node_id, plan.upstream_of), state.run_metadata)
    try:
        return await run_one_node(ctx, step.node, step.inputs, policy)
    finally:
        if state.finished_steps is None:
            ctx.finished_steps.store_now()


def _in_place_of_older_results(state: RunState, step: NodeStep, store: Callable[[], None] | None) -> str | None:
    """Let no older result of a step that was run again on request be found any more, and *store* the new one.

    Without a new result (*store* is None: the step failed) the older one goes
    all the same: whoever asked for a new result knows that it is out of date.
    Returns the key the steps behind it put into their own, which differs from
    the one they had for the older result.
    """
    cache, ctx = state.executor.cache, step.context()

    def replace() -> None:
        for key in step.older_keys:
            cache.made_again(key, state.run_id)
        if store is not None:
            store()

    if state.finished_steps is None:
        replace()
    else:
        ctx.finished_steps.store_later(ctx.node_dir, replace)
    return None if step.cache_key is None else cache.key_made_in(step.cache_key, state.run_id)


def _count_as_made_again(state: RunState, step: NodeStep) -> None:
    """Let the steps behind a node without a stored result, run again on request, not find what was made from an older one.

    A node that a cancelled run stopped does not come here.
    """
    if step.remade_key is not None:
        state.node_cache_keys[step.node_id] = state.executor.cache.made_again(step.remade_key, state.run_id)


def _runs_of(state: RunState) -> Path:
    return state.executor.workspace_dir / "runs"


async def finish_node(state: RunState, step: NodeStep, result: dict[str, Any]) -> None:
    """Record a node that ran: its outputs, cache entry, previews and events."""
    run_id, node_id, node_class = state.run_id, step.node_id, step.node_class
    ctx = step.context()
    outputs = await apply_inline_output_validations(ctx=ctx, node=step.node, outputs=result.get("outputs", {}))
    result["outputs"] = outputs
    # Before the files are noted: a preview can lie in a folder the node hands on.
    previews = collect_previews(ctx, result, node_class)
    files = None if step.cache_key is None else await asyncio.to_thread(files_of_result, outputs, _runs_of(state))
    inactive = inactive_output_ports(result, outputs, node_class)
    if inactive:
        state.node_inactive_outputs[node_id] = inactive
        # A port left empty by a branch not taken skips its consumers like
        # any other, without a warning. A subgraph, a loop and a try/catch
        # node say which of their empty ports go back to a mute or bypass.
        runs_others = (
            is_subgraph_node(step.node) or executes_loop_body(node_class) or executes_try_catch_branches(node_class)
        )
        withheld = list(result.get("withheld_outputs") or ()) if runs_others else []
        if withheld:
            state.node_withheld_outputs[node_id] = withheld
            if is_subgraph_node(step.node):
                cause, why = "subgraph", "; ".join(result["subgraph"]["empty_outputs"][port] for port in withheld)
            else:
                cause, why = "body", str(result.get("withheld_because") or "")
            state.empty_outputs.add(node_id, cause, withheld, why)
    skip_downstream = apply_skip_downstream(
        run_id, node_id, result, node_class, state.plan.nodes, state.node_results, state.skipped_nodes, state.emit
    )
    _count_as_made_again(state, step)
    if is_subgraph_node(step.node):
        state.node_cache_keys[node_id] = result.pop("output_keys", None)
    elif ctx.inside and state.node_cache_keys[node_id] is not None:
        state.node_cache_keys[node_id] = digest("with", state.node_cache_keys[node_id], ctx.inside)
    attempts = result.get("attempts", 1)
    state.record_node(
        node_id,
        {"status": "completed", "outputs": outputs, "cache_key": step.cache_key, "attempts": attempts},
        cache_key=step.cache_key,
        started_at=step.started_at,
        stored=not step.older_keys or state.finished_steps is None,
    )
    # Durable progress record, as for a cache hit.
    state.record_event(NODE_FINISHED, {"node_id": node_id, "node_type": step.node_type, "attempts": attempts})
    state.node_outputs[node_id] = outputs
    if step.cache_key is not None:
        store = functools.partial(
            state.executor.cache.write_marker,
            cache_key=step.cache_key,
            outputs=outputs,
            params=step.params,
            inputs=step.inputs,
            upstream_keys=step.upstream_keys,
            inactive_outputs=sorted(inactive) if inactive else None,
            skip_downstream=sorted(skip_downstream) if skip_downstream else None,
            previews=registered_previews(ctx),
            files=files,
        )
        if step.older_keys:
            state.node_cache_keys[node_id] = _in_place_of_older_results(state, step, store)
        else:
            store()
    state.previews.extend(previews)
    # The cloud worker keeps what is in this folder when the run breaks off later.
    folder = str(state.folder_of(node_id))
    state.emit(NODE_COMPLETE, {"run_id": run_id, "node_id": node_id, "outputs": outputs, "folder": folder})


def cancel_node(state: RunState, step: NodeStep) -> NodeOutcome:
    """Record a node whose work stopped because the run was cancelled.

    A subprocess was killed, or a loop or try/catch body stopped. The node
    is cancelled, not failed, and nothing more is dispatched.
    """
    state.cancel_event.set()
    state.note_cancelled_at(step.node_id)
    state.record_node(step.node_id, {"status": "cancelled"}, cache_key=step.cache_key, started_at=step.started_at)
    return NodeOutcome.STOP


def fail_node(state: RunState, step: NodeStep, exc: Exception) -> NodeOutcome:
    """Record a node whose work failed.

    The reason often quotes the command line that failed. It leaves the
    engine in the ``node_error`` event, the durable run event, the node's
    result, run_metadata.json and the error outputs of a continue-on-fail
    node, all without the credentials that are recognised or known.
    """
    run_id, node_id, node = state.run_id, step.node_id, step.node
    if step.older_keys and step.ctx is not None:
        state.node_cache_keys[node_id] = _in_place_of_older_results(state, step, None)
    _count_as_made_again(state, step)
    trace = state.typed.hide(traceback.format_exc())
    message = state.typed.hide(f"Execution failed for {node_id}: {exc}")
    attempts = getattr(exc, "attempts", 1)
    code = error_code(exc)
    state.emit(NODE_ERROR, {"run_id": run_id, "node_id": node_id, "error": message, "traceback": trace})
    state.record_event(
        NODE_ERROR, {"node_id": node_id, "error": message, "error_code": code, "attempts": attempts}
    )
    failure: dict[str, Any] = {
        "status": "failed", "error": message, "traceback": trace, "attempts": attempts, **_named_code(code)
    }
    goes_on = continues_on_fail(node)
    handed_on = error_outputs_for(
        node=node, error=exc, message=message, traceback_text=trace, attempts=attempts, hide=state.typed.hide
    )
    if goes_on:
        failure["continue_on_fail"] = True
        failure["outputs"] = handed_on
    state.record_node(
        node_id,
        failure,
        cache_key=step.cache_key,
        started_at=step.started_at,
        error=message,
        attempts=attempts,
    )
    state.failed_nodes.add(node_id)
    if goes_on:
        state.node_outputs[node_id] = handed_on
        return NodeOutcome.FAILED
    if not state.stop_on_error:
        return NodeOutcome.FAILED
    # The person was told before the run that this step cannot run on a Mac, and ran the rest.
    return NodeOutcome.REFUSED if isinstance(exc, LinuxOnlyError) else NodeOutcome.STOP
