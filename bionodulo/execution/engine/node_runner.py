"""Running one node: its ``run()``, retries, memory escalation and inline output checks."""

from __future__ import annotations

import asyncio
import dis
import weakref
from typing import TYPE_CHECKING, Any, Callable

from bionodulo.execution.engine.artifacts import record_run_event, tag_subgraph_path
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.inputs import note_ignored_run_plumbing, resolve_file_paths, without_run_plumbing
from bionodulo.execution.engine.node_policy import (
    bump_memory_directive,
    declared_hidden_inputs,
    error_code,
    node_class_for,
    retry_delay,
    retry_matches_exception,
    retry_policy_for_node,
)
from bionodulo.execution.engine.subgraph import execute_subgraph_node, is_subgraph_node
from bionodulo.execution.errors import (
    NodeCancelledError,
    NodeMemoryError,
)

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor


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
    if node_class is not None and hasattr(node_class, "run"):
        kwargs = {**inputs, **ctx.params}
        hidden_inputs = declared_hidden_inputs(node_class)
        kwargs = {
            k: v
            for k, v in kwargs.items()
            if not str(k).startswith("_") or k in hidden_inputs
        }
        kept = without_run_plumbing(node_class, kwargs)
        if len(kept) != len(kwargs):
            note_ignored_run_plumbing(ctx, sorted(set(kwargs) - set(kept)))
        kwargs = resolve_file_paths(executor.workspace_dir, node_class, kept)
        node_instance = node_class()
        if asyncio.iscoroutinefunction(node_class.run) and run_body_awaits(
            node_class.run
        ):
            raw = await node_instance.run(context=ctx, **kwargs)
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
        return normalize_result(raw, node_class)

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


async def execute_node_with_retry(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    upstream_nodes: set[str],
    emit: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    """Execute a node and apply the nearest applicable retry policy."""
    policy = retry_policy_for_node(ctx.node_id, upstream_nodes, ctx.run_metadata)
    max_retries = max(0, int(policy.get("max_retries", 0) or 0)) if policy else 0
    max_attempts = max_retries + 1
    attempts = 0

    while True:
        attempts += 1
        try:
            result = await execute_node(executor, ctx, node, inputs)
            result["attempts"] = attempts
            return result
        except NodeCancelledError:
            # A cancelled run is not a failure to retry.
            raise
        except Exception as exc:
            if attempts >= max_attempts or not retry_matches_exception(policy, exc):
                setattr(exc, "attempts", attempts)
                raise
            next_attempt = attempts + 1
            emit(
                "node_retry",
                {
                    "run_id": ctx.run_id,
                    "node_id": ctx.node_id,
                    "attempt": next_attempt,
                    "max_attempts": max_attempts,
                },
            )
            record_run_event(
                executor.run_store,
                ctx.run_id,
                "node_retry",
                tag_subgraph_path(
                    ctx.run_metadata,
                    {
                        "node_id": ctx.node_id,
                        "attempt": next_attempt,
                        "max_attempts": max_attempts,
                        "error_code": error_code(exc),
                    },
                ),
            )
            if isinstance(exc, NodeMemoryError):
                apply_memory_escalation(executor.run_store, ctx, policy, next_attempt, emit)
            delay = retry_delay(policy, attempts)
            if delay > 0:
                await asyncio.sleep(delay)


def apply_memory_escalation(
    run_store: Any,
    ctx: ExecutionContext,
    policy: dict[str, Any] | None,
    attempt: int,
    emit: Callable[[str, dict[str, Any]], None],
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
    emit("node_escalate", {"run_id": ctx.run_id, **record})
    record_run_event(run_store, ctx.run_id, "node_escalate", tag_subgraph_path(ctx.run_metadata, record))


def normalize_result(
    raw: Any,
    node_class: Any,
) -> dict[str, Any]:
    """Normalize node return value to dict format expected by the executor."""
    if isinstance(raw, dict):
        outputs = raw.get("outputs")
        if not isinstance(outputs, dict):
            raise ValueError("Node result dict must return an 'outputs' mapping")
        return raw
    if isinstance(raw, tuple):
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
