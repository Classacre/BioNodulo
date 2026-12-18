"""Loop, parallel-for, while and try/catch nodes, which run their body nodes themselves."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from bionodulo.core.credentials import (
    redact_error_text,
)
from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.artifacts import make_step_folder
from bionodulo.execution.engine.context import ExecutionContext, api_secrets_for_options
from bionodulo.execution.engine.env_prefix import env_prefix_for_node
from bionodulo.execution.engine.inputs import resolve_inputs, with_defaults
from bionodulo.execution.engine.mute_bypass import (
    announce_skip,
    body_result_source,
    bypass_node,
    inactive_output_ports,
    skip_decision,
    unfed_body_result,
)
from bionodulo.execution.engine.node_policy import attached_node_class, declared_hidden_inputs, node_class_for
from bionodulo.execution.engine.plan import (
    body_nodes_in_workflow_order,
    find_loop_body,
    loop_body_edge_map,
    loop_body_order,
    try_catch_branch_edge_map,
    try_catch_branch_order,
)
from bionodulo.execution.errors import (
    NodeCancelledError,
)
from bionodulo.execution.events import NODE_COMPLETE, NODE_ERROR, NODE_START
from bionodulo.workflow.control_flow import executes_loop_body
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port
from bionodulo.workflow.ui_nodes import (
    node_flag,
)

if TYPE_CHECKING:
    from bionodulo.execution.executor import WorkflowExecutor


async def execute_body_node(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    node_outputs: dict[str, dict[str, Any]],
    outer_skipped: set[str],
    outer_inactive: dict[str, set[str]],
    options: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    """Execute one loop-body node, recursing into nested loop nodes."""
    if executes_loop_body(node_class_for(executor.registry, node)):
        return await execute_loop_node(
            executor,
            ctx=ctx,
            node=node,
            inputs=inputs,
            all_nodes=all_nodes,
            edges=edges,
            body_node_ids=find_loop_body(executor.registry, str(node.get("id", "")), edges, all_nodes),
            node_outputs=node_outputs,
            outer_skipped=outer_skipped,
            outer_inactive=outer_inactive,
            options=options,
            emit=emit,
        )
    return await node_runner.execute_node(executor, ctx, node, inputs)


async def execute_loop_node(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    body_node_ids: set[str],
    node_outputs: dict[str, dict[str, Any]],
    outer_skipped: set[str],
    outer_inactive: dict[str, set[str]],
    options: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    """Execute a ForEach-style node by re-running its body subgraph."""
    if is_while_loop_node(node):
        return await execute_while_loop_node(
            executor,
            ctx=ctx,
            node=node,
            inputs=inputs,
            all_nodes=all_nodes,
            edges=edges,
            body_node_ids=body_node_ids,
            node_outputs=node_outputs,
            outer_skipped=outer_skipped,
            outer_inactive=outer_inactive,
            options=options,
            emit=emit,
        )

    if is_parallel_for_node(node):
        return await execute_parallel_for_node(
            executor,
            ctx=ctx,
            node=node,
            inputs=inputs,
            all_nodes=all_nodes,
            edges=edges,
            body_node_ids=body_node_ids,
            node_outputs=node_outputs,
            outer_skipped=outer_skipped,
            outer_inactive=outer_inactive,
            options=options,
            emit=emit,
        )

    if not body_node_ids:
        return await node_runner.execute_node(executor, ctx, node, inputs)

    items = coerce_loop_items(inputs.get("items", []))
    iteration_mode = str(inputs.get("iteration_mode", "single") or "single")
    collect_mode = str(inputs.get("collect_mode", "list") or "list")
    stop_on_error = bool(inputs.get("stop_on_error", True))
    max_iterations = max(1, int(inputs.get("max_iterations", 1000) or 1000))
    batches = loop_batches(items, iteration_mode, int(inputs.get("batch_size", 1) or 1))

    if len(batches) > max_iterations:
        raise RuntimeError(f"Loop {ctx.node_id} would exceed max_iterations={max_iterations}")

    body_nodes = body_nodes_in_workflow_order(body_node_ids, all_nodes)
    body_edge_map = loop_body_edge_map(body_node_ids, edges)
    body_order = loop_body_order(body_nodes, edges)
    result_source = body_result_source(
        executor.registry,
        ctx.node_id, body_nodes, body_edge_map, body_order, outer_skipped, outer_inactive, all_nodes, edges
    )
    collected: list[Any] = []
    processed_count = 0
    all_succeeded = True
    loop_state: dict[str, Any] = {}

    for iteration_index, batch in enumerate(batches):
        if ctx.cancel_event.is_set():
            raise NodeCancelledError(f"Loop {ctx.node_id} cancelled")
        iteration_value: Any = batch if iteration_mode == "batch" else batch[0]
        local_outputs: dict[str, dict[str, Any]] = {
            ctx.node_id: {"iteration": iteration_value},
        }
        local_inactive_outputs: dict[str, set[str]] = dict(outer_inactive)
        local_skipped_nodes: set[str] = set(outer_skipped)
        loop_signal = "none"

        try:
            for body_node_id in body_order:
                if ctx.cancel_event.is_set():
                    raise NodeCancelledError(f"Loop {ctx.node_id} cancelled")
                body_node = body_nodes[body_node_id]
                body_type = str(body_node.get("type", "unknown"))
                body_class = node_class_for(executor.registry, body_node)
                visible_iteration = iteration_index + 1
                emit(
                    NODE_START,
                    {
                        "run_id": ctx.run_id,
                        "node_id": body_node_id,
                        "node_type": body_type,
                        "loop_parent": ctx.node_id,
                        "iteration": visible_iteration,
                    },
                )

                skip = skip_decision(
                    executor.registry,
                    body_node_id,
                    body_node,
                    body_class,
                    body_edge_map,
                    local_skipped_nodes,
                    local_inactive_outputs,
                    all_nodes,
                    edges,
                )
                if skip is not None:
                    local_skipped_nodes.add(body_node_id)
                    announce_skip(
                        emit, ctx.run_id, body_node_id, skip, loop_parent=ctx.node_id, iteration=visible_iteration
                    )
                    continue

                combined_outputs = {**node_outputs, **local_outputs}
                body_inputs = resolve_inputs(
                    executor.registry,
                    body_node_id,
                    body_node,
                    body_edge_map,
                    combined_outputs,
                    ctx.run_metadata.get("workflow_parameters", {}),
                )
                if node_flag(body_node, "bypassed"):
                    local_outputs[body_node_id] = bypass_node(
                        executor.registry,
                        emit,
                        ctx.run_id,
                        body_node_id,
                        body_node,
                        body_edge_map,
                        combined_outputs,
                        body_inputs,
                        None,
                        edges,
                        local_inactive_outputs,
                        loop_parent=ctx.node_id,
                        iteration=visible_iteration,
                    )["outputs"]
                    continue
                body_params = with_defaults(
                    body_node,
                    body_inputs,
                    body_class,
                    ctx.run_metadata.get("workflow_parameters", {}),
                )
                hidden_inputs = declared_hidden_inputs(body_class)
                if "_loop_state" in hidden_inputs:
                    body_params["_loop_state"] = loop_state
                if "_iteration" in hidden_inputs:
                    body_params["_iteration"] = iteration_index
                body_dir = make_step_folder(
                    ctx.node_dir / "iterations" / f"{visible_iteration:04d}", body_node_id
                    )
                body_ctx = ExecutionContext(
                    run_id=ctx.run_id,
                    node_id=body_node_id,
                    node_type=body_type,
                    node_dir=body_dir,
                    workspace_dir=executor.workspace_dir,
                    params=body_params,
                    api_secrets=api_secrets_for_options(executor.settings, options),
                    emit=emit,
                    cancel_event=ctx.cancel_event,
                    env_prefix=env_prefix_for_node(executor.registry, body_node, ctx.workflow_env),
                    run_metadata=ctx.run_metadata,
                    executor=ctx.executor or executor,
                    registry=ctx.registry if ctx.registry is not None else executor.registry,
                    hpc_backend=ctx.hpc_backend,
                    workflow_env=ctx.workflow_env,
                )
                body_result = await execute_body_node(
                    executor,
                    ctx=body_ctx,
                    node=body_node,
                    inputs=body_inputs,
                    all_nodes=all_nodes,
                    edges=edges,
                    node_outputs=combined_outputs,
                    outer_skipped=local_skipped_nodes,
                    outer_inactive=local_inactive_outputs,
                    options=options,
                    emit=emit,
                )
                outputs = body_result.get("outputs", {})
                inactive_outputs = inactive_output_ports(
                    body_result,
                    outputs,
                    body_class,
                )
                if inactive_outputs:
                    local_inactive_outputs[body_node_id] = inactive_outputs
                local_outputs[body_node_id] = outputs
                emit(
                    NODE_COMPLETE,
                    {
                        "run_id": ctx.run_id,
                        "node_id": body_node_id,
                        "outputs": outputs,
                        "loop_parent": ctx.node_id,
                        "iteration": visible_iteration,
                    },
                )
                loop_signal = loop_control_signal(body_result)
                if loop_signal in {"break", "continue"}:
                    break

            if loop_signal == "break":
                processed_count += len(batch)
                break
            if loop_signal != "continue":
                body_value = loop_body_result(ctx.node_id, edges, local_outputs, body_order, result_source)
                append_loop_result(collected, body_value, collect_mode)
            processed_count += len(batch)
        except NodeCancelledError:
            # A cancel is not a failed iteration: stop the loop now.
            raise
        except Exception as exc:
            all_succeeded = False
            reason = redact_error_text(str(exc))
            emit(
                NODE_ERROR,
                {
                    "run_id": ctx.run_id,
                    "node_id": ctx.node_id,
                    "error": f"Loop iteration {iteration_index + 1} failed: {reason}",
                },
            )
            if stop_on_error:
                raise
            append_loop_result(
                collected,
                {"iteration": iteration_index + 1, "error": reason},
                collect_mode,
            )
            processed_count += len(batch)

        if loop_signal == "break":
            break

    return {
        "outputs": {
            "iteration": None,
            "results": collected,
            "count": processed_count,
            "all_succeeded": all_succeeded,
        },
        "inactive_outputs": ["iteration"],
    }


async def execute_while_loop_node(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    body_node_ids: set[str],
    node_outputs: dict[str, dict[str, Any]],
    outer_skipped: set[str],
    outer_inactive: dict[str, set[str]],
    options: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    """Execute a WhileLoop node by re-running its body until complete."""
    if not body_node_ids:
        return await node_runner.execute_node(executor, ctx, node, inputs)

    body_nodes = body_nodes_in_workflow_order(body_node_ids, all_nodes)
    body_edge_map = loop_body_edge_map(body_node_ids, edges)
    body_order = loop_body_order(body_nodes, edges)
    result_source = body_result_source(
        executor.registry,
        ctx.node_id, body_nodes, body_edge_map, body_order, outer_skipped, outer_inactive, all_nodes, edges
    )
    current_value = inputs.get("value")
    loop_result = await node_runner.execute_node(executor, ctx, node, inputs)
    flow_control = loop_result.get("flow_control", {})
    loop_state = dict(flow_control.get("loop_state", {})) if isinstance(flow_control, dict) else {}

    while isinstance(flow_control, dict) and not bool(flow_control.get("is_complete", True)):
        visible_iteration = int(loop_state.get("iteration", 0) or 0) + 1
        if ctx.cancel_event.is_set():
            raise NodeCancelledError(f"Loop {ctx.node_id} cancelled")

        local_outputs: dict[str, dict[str, Any]] = {
            ctx.node_id: {"iteration": current_value},
        }
        local_inactive_outputs: dict[str, set[str]] = dict(outer_inactive)
        local_skipped_nodes: set[str] = set(outer_skipped)
        loop_signal = "none"

        for body_node_id in body_order:
            if ctx.cancel_event.is_set():
                raise NodeCancelledError(f"Loop {ctx.node_id} cancelled")
            body_node = body_nodes[body_node_id]
            body_type = str(body_node.get("type", "unknown"))
            body_class = node_class_for(executor.registry, body_node)
            emit(
                NODE_START,
                {
                    "run_id": ctx.run_id,
                    "node_id": body_node_id,
                    "node_type": body_type,
                    "loop_parent": ctx.node_id,
                    "iteration": visible_iteration,
                },
            )

            skip = skip_decision(
                executor.registry,
                body_node_id,
                body_node,
                body_class,
                body_edge_map,
                local_skipped_nodes,
                local_inactive_outputs,
                all_nodes,
                edges,
            )
            if skip is not None:
                local_skipped_nodes.add(body_node_id)
                announce_skip(
                    emit, ctx.run_id, body_node_id, skip, loop_parent=ctx.node_id, iteration=visible_iteration
                )
                continue

            combined_outputs = {**node_outputs, **local_outputs}
            body_inputs = resolve_inputs(
                executor.registry,
                body_node_id,
                body_node,
                body_edge_map,
                combined_outputs,
                ctx.run_metadata.get("workflow_parameters", {}),
            )
            if node_flag(body_node, "bypassed"):
                local_outputs[body_node_id] = bypass_node(
                    executor.registry,
                    emit,
                    ctx.run_id,
                    body_node_id,
                    body_node,
                    body_edge_map,
                    combined_outputs,
                    body_inputs,
                    None,
                    edges,
                    local_inactive_outputs,
                    loop_parent=ctx.node_id,
                    iteration=visible_iteration,
                )["outputs"]
                continue
            body_params = with_defaults(
                body_node,
                body_inputs,
                body_class,
                ctx.run_metadata.get("workflow_parameters", {}),
            )
            hidden_inputs = declared_hidden_inputs(body_class)
            if "_loop_state" in hidden_inputs:
                body_params["_loop_state"] = loop_state
            if "_iteration" in hidden_inputs:
                body_params["_iteration"] = visible_iteration - 1
            body_dir = make_step_folder(
                ctx.node_dir / "iterations" / f"{visible_iteration:04d}", body_node_id
                )
            body_ctx = ExecutionContext(
                run_id=ctx.run_id,
                node_id=body_node_id,
                node_type=body_type,
                node_dir=body_dir,
                workspace_dir=executor.workspace_dir,
                params=body_params,
                api_secrets=api_secrets_for_options(executor.settings, options),
                emit=emit,
                cancel_event=ctx.cancel_event,
                env_prefix=env_prefix_for_node(executor.registry, body_node, ctx.workflow_env),
                run_metadata=ctx.run_metadata,
                executor=ctx.executor or executor,
                registry=ctx.registry if ctx.registry is not None else executor.registry,
                hpc_backend=ctx.hpc_backend,
                workflow_env=ctx.workflow_env,
            )
            body_result = await execute_body_node(
                executor,
                ctx=body_ctx,
                node=body_node,
                inputs=body_inputs,
                all_nodes=all_nodes,
                edges=edges,
                node_outputs=combined_outputs,
                outer_skipped=local_skipped_nodes,
                outer_inactive=local_inactive_outputs,
                options=options,
                emit=emit,
            )
            outputs = body_result.get("outputs", {})
            inactive_outputs = inactive_output_ports(body_result, outputs, body_class)
            if inactive_outputs:
                local_inactive_outputs[body_node_id] = inactive_outputs
            local_outputs[body_node_id] = outputs
            emit(
                NODE_COMPLETE,
                {
                    "run_id": ctx.run_id,
                    "node_id": body_node_id,
                    "outputs": outputs,
                    "loop_parent": ctx.node_id,
                    "iteration": visible_iteration,
                },
            )
            loop_signal = loop_control_signal(body_result)
            if loop_signal in {"break", "continue"}:
                break

        if loop_signal == "break":
            processed = list(loop_state.get("processed", []))
            loop_state["iteration"] = visible_iteration
            loop_state["processed"] = processed
            loop_state["is_complete"] = True
            return {
                "outputs": {
                    "results": processed,
                    "iterations": visible_iteration,
                    "converged": False,
                },
                "inactive_outputs": [],
                "flow_control": {
                    "type": "while_loop",
                    "phase": "break",
                    "is_complete": True,
                    "loop_state": dict(loop_state),
                },
            }

        body_result_value = loop_body_result(ctx.node_id, edges, local_outputs, body_order, result_source)
        current_value = loop_feedback_value(
            ctx.node_id,
            "value",
            edges,
            local_outputs,
            fallback=body_result_value,
        )
        loop_inputs = {
            **inputs,
            "value": current_value,
            # A dedicated condition operand (convergence stopping) refreshes
            # per iteration like value; without feedback edges it keeps the
            # initial condition so the loop is purely value-driven.
            "condition": loop_feedback_value(
                ctx.node_id,
                "condition",
                edges,
                local_outputs,
                fallback=inputs.get("condition"),
            ),
            "_loop_state": loop_state,
            "_is_loop_iteration": True,
            "_body_result": None if loop_signal == "continue" else loop_feedback_value(
                ctx.node_id,
                "_body_result",
                edges,
                local_outputs,
                fallback=body_result_value,
            ),
        }
        loop_ctx = replace(ctx, params={**ctx.params, **loop_inputs})
        loop_result = await node_runner.execute_node(executor, loop_ctx, node, loop_inputs)
        flow_control = loop_result.get("flow_control", {})
        loop_state = dict(flow_control.get("loop_state", {})) if isinstance(flow_control, dict) else loop_state

    return loop_result


def is_while_loop_node(node: dict[str, Any]) -> bool:
    node_class = attached_node_class(node)
    node_id = str(getattr(node_class, "NODE_ID", "") or node.get("type", ""))
    return node_id == "while_loop" or node_id.endswith("/while_loop")


def is_parallel_for_node(node: dict[str, Any]) -> bool:
    node_class = attached_node_class(node)
    node_id = str(getattr(node_class, "NODE_ID", "") or node.get("type", ""))
    return node_id == "parallel_for" or node_id.endswith("/parallel_for")


async def execute_parallel_for_node(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    body_node_ids: set[str],
    node_outputs: dict[str, dict[str, Any]],
    outer_skipped: set[str],
    outer_inactive: dict[str, set[str]],
    options: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    """Execute a ParallelFor body subgraph and gather its body results."""
    if not body_node_ids:
        return await node_runner.execute_node(executor, ctx, node, inputs)

    initial = await node_runner.execute_node(executor, ctx, node, inputs)
    flow_control = initial.get("flow_control", {})
    chunks = flow_control.get("chunks", []) if isinstance(flow_control, dict) else []
    if not isinstance(chunks, list):
        chunks = []
    max_concurrency = 1
    if isinstance(flow_control, dict):
        try:
            max_concurrency = max(1, int(flow_control.get("max_concurrency", 1) or 1))
        except (TypeError, ValueError):
            max_concurrency = 1

    body_nodes = body_nodes_in_workflow_order(body_node_ids, all_nodes)
    body_edge_map = loop_body_edge_map(body_node_ids, edges)
    body_order = loop_body_order(body_nodes, edges)
    result_source = body_result_source(
        executor.registry,
        ctx.node_id, body_nodes, body_edge_map, body_order, outer_skipped, outer_inactive, all_nodes, edges
    )
    loop_state: dict[str, Any] = {}
    semaphore = asyncio.Semaphore(max_concurrency)

    async def run_chunk(chunk_index: int, chunk: Any) -> tuple[int, Any, bool]:
        async with semaphore:
            if ctx.cancel_event.is_set():
                raise NodeCancelledError(f"Parallel loop {ctx.node_id} cancelled")

            visible_iteration = chunk_index + 1
            iteration_value: Any = chunk[0] if isinstance(chunk, list) and len(chunk) == 1 else chunk
            local_outputs: dict[str, dict[str, Any]] = {
                ctx.node_id: {"iteration": iteration_value},
            }
            local_inactive_outputs: dict[str, set[str]] = dict(outer_inactive)
            local_skipped_nodes: set[str] = set(outer_skipped)

            try:
                for body_node_id in body_order:
                    if ctx.cancel_event.is_set():
                        raise NodeCancelledError(f"Parallel loop {ctx.node_id} cancelled")
                    body_node = body_nodes[body_node_id]
                    body_type = str(body_node.get("type", "unknown"))
                    body_class = node_class_for(executor.registry, body_node)
                    emit(
                        NODE_START,
                        {
                            "run_id": ctx.run_id,
                            "node_id": body_node_id,
                            "node_type": body_type,
                            "loop_parent": ctx.node_id,
                            "iteration": visible_iteration,
                        },
                    )

                    skip = skip_decision(
                        executor.registry,
                        body_node_id,
                        body_node,
                        body_class,
                        body_edge_map,
                        local_skipped_nodes,
                        local_inactive_outputs,
                        all_nodes,
                        edges,
                    )
                    if skip is not None:
                        local_skipped_nodes.add(body_node_id)
                        announce_skip(
                            emit, ctx.run_id, body_node_id, skip, loop_parent=ctx.node_id, iteration=visible_iteration
                        )
                        continue

                    combined_outputs = {**node_outputs, **local_outputs}
                    body_inputs = resolve_inputs(
                        executor.registry,
                        body_node_id,
                        body_node,
                        body_edge_map,
                        combined_outputs,
                        ctx.run_metadata.get("workflow_parameters", {}),
                    )
                    if node_flag(body_node, "bypassed"):
                        local_outputs[body_node_id] = bypass_node(
                            executor.registry,
                            emit,
                            ctx.run_id,
                            body_node_id,
                            body_node,
                            body_edge_map,
                            combined_outputs,
                            body_inputs,
                            None,
                            edges,
                            local_inactive_outputs,
                            loop_parent=ctx.node_id,
                            iteration=visible_iteration,
                        )["outputs"]
                        continue
                    body_params = with_defaults(
                        body_node,
                        body_inputs,
                        body_class,
                        ctx.run_metadata.get("workflow_parameters", {}),
                    )
                    hidden_inputs = declared_hidden_inputs(body_class)
                    if "_loop_state" in hidden_inputs:
                        body_params["_loop_state"] = loop_state
                    if "_iteration" in hidden_inputs:
                        body_params["_iteration"] = chunk_index
                    body_dir = make_step_folder(
                        ctx.node_dir / "parallel" / f"{visible_iteration:04d}", body_node_id
                        )
                    body_ctx = ExecutionContext(
                        run_id=ctx.run_id,
                        node_id=body_node_id,
                        node_type=body_type,
                        node_dir=body_dir,
                        workspace_dir=executor.workspace_dir,
                        params=body_params,
                        api_secrets=api_secrets_for_options(executor.settings, options),
                        emit=emit,
                        cancel_event=ctx.cancel_event,
                        env_prefix=env_prefix_for_node(executor.registry, body_node, ctx.workflow_env),
                        run_metadata=ctx.run_metadata,
                        executor=ctx.executor or executor,
                        registry=ctx.registry if ctx.registry is not None else executor.registry,
                        hpc_backend=ctx.hpc_backend,
                        workflow_env=ctx.workflow_env,
                    )
                    body_result = await node_runner.execute_node(executor, body_ctx, body_node, body_inputs)
                    outputs = body_result.get("outputs", {})
                    inactive_outputs = inactive_output_ports(
                        body_result,
                        outputs,
                        body_class,
                    )
                    if inactive_outputs:
                        local_inactive_outputs[body_node_id] = inactive_outputs
                    local_outputs[body_node_id] = outputs
                    emit(
                        NODE_COMPLETE,
                        {
                            "run_id": ctx.run_id,
                            "node_id": body_node_id,
                            "outputs": outputs,
                            "loop_parent": ctx.node_id,
                            "iteration": visible_iteration,
                        },
                    )

                return (
                    chunk_index,
                    loop_feedback_value(
                        ctx.node_id,
                        "_parallel_results",
                        edges,
                        local_outputs,
                        fallback=loop_body_result(
                            ctx.node_id, edges, local_outputs, body_order, result_source
                        ),
                    ),
                    True,
                )
            except NodeCancelledError:
                raise
            except Exception as exc:
                emit(
                    NODE_ERROR,
                    {
                        "run_id": ctx.run_id,
                        "node_id": ctx.node_id,
                        "error": redact_error_text(f"Parallel loop iteration {visible_iteration} failed: {exc}"),
                    },
                )
                return chunk_index, None, False

    # Wait for every chunk before acting on a cancellation, so no chunk is
    # left running unobserved; each one stops at its next body node.
    outcomes = await asyncio.gather(
        *(run_chunk(chunk_index, chunk) for chunk_index, chunk in enumerate(chunks)),
        return_exceptions=True,
    )
    chunk_results: list[tuple[int, Any, bool]] = []
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
        chunk_results.append(outcome)
    chunk_results.sort(key=lambda item: item[0])
    parallel_results = [result for _chunk_index, result, _succeeded in chunk_results]
    all_succeeded = all(succeeded for _chunk_index, _result, succeeded in chunk_results)

    loop_inputs = {**inputs, "_parallel_results": parallel_results}
    loop_ctx = replace(ctx, params={**ctx.params, **loop_inputs})
    gathered = await node_runner.execute_node(executor, loop_ctx, node, loop_inputs)
    if not all_succeeded and isinstance(gathered.get("outputs"), dict):
        gathered["outputs"]["all_succeeded"] = False
    return gathered


def loop_control_signal(result: dict[str, Any]) -> str:
    flow_control = result.get("flow_control")
    if isinstance(flow_control, dict) and flow_control.get("type") == "break_continue":
        action = str(flow_control.get("action", "none") or "none").lower()
        if flow_control.get("triggered") is True and action in {"break", "continue"}:
            return action
    return "none"


def coerce_loop_items(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, (tuple, set)):
        return list(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, list):
                return parsed
        path = Path(text)
        if path.exists() and path.is_file():
            return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if "\n" in text or "," in text:
            return [item.strip() for item in text.replace("\n", ",").split(",") if item.strip()]
        return [text]
    return [value]


def loop_batches(items: list[Any], iteration_mode: str, batch_size: int) -> list[list[Any]]:
    if not items:
        return []
    if iteration_mode != "batch":
        return [[item] for item in items]
    size = max(1, batch_size)
    return [items[index:index + size] for index in range(0, len(items), size)]


def last_sink_outputs(local_outputs: dict[str, dict[str, Any]], result_source: str | None) -> Any:
    """Return what a body hands back when no edge names its result.

    That is the output of *result_source*, the body's last sink as
    :func:`body_result_source` chose it once for the whole loop: its only
    value, or the mapping of its outputs. In an iteration where that node
    did not run (an if/else in the body sent the item elsewhere) the result
    is an empty mapping, as it was before the node was picked per item,
    and never the output of another body node such as a QC step beside it.
    """
    outputs = local_outputs.get(result_source, {}) if result_source is not None else {}
    if len(outputs) == 1:
        return next(iter(outputs.values()))
    return outputs


def loop_body_result(
    loop_node_id: str,
    edges: list[dict[str, Any]],
    local_outputs: dict[str, dict[str, Any]],
    body_order: list[str],
    result_source: str | None,
) -> Any:
    values: list[Any] = []
    for edge in edges:
        if edge_target(edge) != loop_node_id or edge_target_port(edge) not in {"body_result", "_body_result"}:
            continue
        source = edge_source(edge)
        source_port = edge_source_port(edge)
        outputs = local_outputs.get(source, {})
        if source_port in outputs:
            values.append(outputs[source_port])
        elif "default" in outputs:
            values.append(outputs["default"])
    if len(values) == 1:
        return values[0]
    if values:
        return values
    if not body_order:
        return None
    return last_sink_outputs(local_outputs, result_source)


def loop_feedback_value(
    loop_node_id: str,
    target_input: str,
    edges: list[dict[str, Any]],
    local_outputs: dict[str, dict[str, Any]],
    fallback: Any = None,
) -> Any:
    values: list[Any] = []
    for edge in edges:
        if edge_target(edge) != loop_node_id or edge_target_port(edge) != target_input:
            continue
        source = edge_source(edge)
        source_port = edge_source_port(edge)
        outputs = local_outputs.get(source, {})
        if source_port in outputs:
            values.append(outputs[source_port])
        elif "default" in outputs:
            values.append(outputs["default"])
    if len(values) == 1:
        return values[0]
    if values:
        return values
    return fallback


def append_loop_result(collected: list[Any], value: Any, collect_mode: str) -> None:
    if collect_mode == "concat" and isinstance(value, (list, tuple)):
        collected.extend(value)
        return
    if collect_mode == "merge" and isinstance(value, dict):
        if not collected or not isinstance(collected[-1], dict):
            collected.append({})
        collected[-1].update(value)
        return
    collected.append(value)


async def execute_try_catch_node(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    branch_node_ids: dict[str, set[str]],
    node_outputs: dict[str, dict[str, Any]],
    outer_skipped: set[str],
    outer_inactive: dict[str, set[str]],
    options: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], None],
) -> dict[str, Any]:
    """Execute a Try/Catch control node and its internal branch subgraphs."""
    initial = await node_runner.execute_node(executor, ctx, node, inputs)
    try_value = initial.get("outputs", {}).get("try")
    retry_count = 0

    while True:
        try:
            try_result = await execute_try_catch_branch(
                executor,
                ctx=ctx,
                control_node=node,
                branch_name="try",
                branch_value=try_value,
                return_port="_try_result",
                body_node_ids=branch_node_ids.get("try", set()),
                all_nodes=all_nodes,
                edges=edges,
                node_outputs=node_outputs,
                outer_skipped=outer_skipped,
                outer_inactive=outer_inactive,
                options=options,
                emit=emit,
                branch_run_id=f"try-{retry_count + 1}",
            )
            phase = await execute_try_catch_phase(
                executor,
                ctx,
                node,
                inputs,
                phase="try_result",
                try_result=try_result,
                try_error="",
                retry_count=retry_count,
            )
            return phase
        except NodeCancelledError:
            # A cancel must not reach the retry or catch phase.
            raise
        except Exception as exc:
            # The catch branch, the node's error output and the run's
            # stored result all show this reason.
            try_error = redact_error_text(str(exc))
            phase = await execute_try_catch_phase(
                executor,
                ctx,
                node,
                inputs,
                phase="try_result",
                try_result=None,
                try_error=try_error,
                retry_count=retry_count,
            )
            flow_phase = phase.get("flow_control", {}).get("phase")
            outputs = phase.get("outputs", {})

            if flow_phase == "retrying":
                retry_count = int(outputs.get("retry_count", retry_count + 1) or 0)
                try_value = outputs.get("try")
                continue

            if flow_phase == "catching":
                unfed, _stopped = unfed_body_result(
                    executor.registry,
                    ctx.node_id,
                    node_class_for(executor.registry, node),
                    outer_skipped,
                    outer_inactive,
                    all_nodes,
                    edges,
                    branch="catch",
                )
                if unfed is not None:
                    # The handler cannot produce a result, so the failure
                    # stands; an empty catch result would hide it.
                    raise RuntimeError(
                        f"{try_error} (the catch branch cannot run: its node"
                        f" '{unfed['source_node']}' is muted or gets no input)"
                    ) from exc
                catch_result = await execute_try_catch_branch(
                    executor,
                    ctx=ctx,
                    control_node=node,
                    branch_name="catch",
                    branch_value=outputs.get("catch"),
                    return_port="_catch_result",
                    body_node_ids=branch_node_ids.get("catch", set()),
                    all_nodes=all_nodes,
                    edges=edges,
                    node_outputs=node_outputs,
                    outer_skipped=outer_skipped,
                    outer_inactive=outer_inactive,
                    options=options,
                    emit=emit,
                    branch_run_id="catch",
                )
                return await execute_try_catch_phase(
                    executor,
                    ctx,
                    node,
                    inputs,
                    phase="catch_result",
                    try_result=None,
                    try_error=str(outputs.get("error_info", try_error) or try_error),
                    catch_result=catch_result,
                    retry_count=int(outputs.get("retry_count", retry_count) or 0),
                )

            raise RuntimeError(str(outputs.get("error_info", try_error) or try_error))


async def execute_try_catch_phase(
    executor: WorkflowExecutor,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
    *,
    phase: str,
    try_result: Any = None,
    try_error: str = "",
    catch_result: Any = None,
    retry_count: int = 0,
) -> dict[str, Any]:
    params = {
        **ctx.params,
        "_phase": phase,
        "_try_result": try_result,
        "_try_error": try_error,
        "_catch_result": catch_result,
        "_retry_count": retry_count,
    }
    return await node_runner.execute_node(executor, replace(ctx, params=params), node, inputs)


async def execute_try_catch_branch(
    executor: WorkflowExecutor,
    *,
    ctx: ExecutionContext,
    control_node: dict[str, Any],
    branch_name: str,
    branch_value: Any,
    return_port: str,
    body_node_ids: set[str],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    node_outputs: dict[str, dict[str, Any]],
    outer_skipped: set[str],
    outer_inactive: dict[str, set[str]],
    options: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], None],
    branch_run_id: str,
) -> Any:
    if not body_node_ids:
        return branch_value

    body_nodes = body_nodes_in_workflow_order(body_node_ids, all_nodes)
    body_edge_map = try_catch_branch_edge_map(ctx.node_id, branch_name, body_node_ids, edges)
    body_order = try_catch_branch_order(body_nodes, edges)
    result_source = body_result_source(
        executor.registry,
        ctx.node_id, body_nodes, body_edge_map, body_order, outer_skipped, outer_inactive, all_nodes, edges
    )
    local_outputs: dict[str, dict[str, Any]] = {
        ctx.node_id: {branch_name: branch_value},
    }
    local_inactive_outputs: dict[str, set[str]] = dict(outer_inactive)
    local_skipped_nodes: set[str] = set(outer_skipped)

    for body_node_id in body_order:
        if ctx.cancel_event.is_set():
            raise NodeCancelledError(f"Try/catch {ctx.node_id} cancelled")
        body_node = body_nodes[body_node_id]
        body_type = str(body_node.get("type", "unknown"))
        body_class = node_class_for(executor.registry, body_node)
        emit(
            NODE_START,
            {
                "run_id": ctx.run_id,
                "node_id": body_node_id,
                "node_type": body_type,
                "try_catch_parent": ctx.node_id,
                "branch": branch_name,
            },
        )

        skip = skip_decision(
            executor.registry,
            body_node_id,
            body_node,
            body_class,
            body_edge_map,
            local_skipped_nodes,
            local_inactive_outputs,
            all_nodes,
            edges,
        )
        if skip is not None:
            local_skipped_nodes.add(body_node_id)
            announce_skip(
                emit, ctx.run_id, body_node_id, skip, try_catch_parent=ctx.node_id, branch=branch_name
            )
            continue

        combined_outputs = {**node_outputs, **local_outputs}
        body_inputs = resolve_inputs(
            executor.registry,
            body_node_id,
            body_node,
            body_edge_map,
            combined_outputs,
            ctx.run_metadata.get("workflow_parameters", {}),
        )
        if node_flag(body_node, "bypassed"):
            local_outputs[body_node_id] = bypass_node(
                executor.registry,
                emit,
                ctx.run_id,
                body_node_id,
                body_node,
                body_edge_map,
                combined_outputs,
                body_inputs,
                None,
                edges,
                local_inactive_outputs,
                try_catch_parent=ctx.node_id,
                branch=branch_name,
            )["outputs"]
            continue
        body_params = with_defaults(
            body_node,
            body_inputs,
            body_class,
            ctx.run_metadata.get("workflow_parameters", {}),
        )
        body_dir = make_step_folder(ctx.node_dir / "try_catch" / branch_run_id, body_node_id)
        body_ctx = ExecutionContext(
            run_id=ctx.run_id,
            node_id=body_node_id,
            node_type=body_type,
            node_dir=body_dir,
            workspace_dir=executor.workspace_dir,
            params=body_params,
            api_secrets=api_secrets_for_options(executor.settings, options),
            emit=emit,
            cancel_event=ctx.cancel_event,
            env_prefix=env_prefix_for_node(executor.registry, body_node, ctx.workflow_env),
            run_metadata=ctx.run_metadata,
            executor=ctx.executor or executor,
            registry=ctx.registry if ctx.registry is not None else executor.registry,
            hpc_backend=ctx.hpc_backend,
            workflow_env=ctx.workflow_env,
        )
        body_result = await node_runner.execute_node(executor, body_ctx, body_node, body_inputs)
        outputs = body_result.get("outputs", {})
        inactive_outputs = inactive_output_ports(
            body_result,
            outputs,
            body_class,
        )
        if inactive_outputs:
            local_inactive_outputs[body_node_id] = inactive_outputs
        local_outputs[body_node_id] = outputs
        emit(
            NODE_COMPLETE,
            {
                "run_id": ctx.run_id,
                "node_id": body_node_id,
                "outputs": outputs,
                "try_catch_parent": ctx.node_id,
                "branch": branch_name,
            },
        )

    return try_catch_branch_result(ctx.node_id, return_port, edges, local_outputs, body_order, result_source)


def try_catch_branch_result(
    control_node_id: str,
    return_port: str,
    edges: list[dict[str, Any]],
    local_outputs: dict[str, dict[str, Any]],
    body_order: list[str],
    result_source: str | None,
) -> Any:
    values: list[Any] = []
    for edge in edges:
        if edge_target(edge) != control_node_id or edge_target_port(edge) != return_port:
            continue
        source = edge_source(edge)
        source_port = edge_source_port(edge)
        outputs = local_outputs.get(source, {})
        if source_port in outputs:
            values.append(outputs[source_port])
        elif "default" in outputs:
            values.append(outputs["default"])
    if len(values) == 1:
        return values[0]
    if values:
        return values
    if not body_order:
        return None
    return last_sink_outputs(local_outputs, result_source)
