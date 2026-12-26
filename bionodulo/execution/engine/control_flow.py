"""Loop, parallel-for, while and try/catch nodes, which run their body nodes themselves.

Each of them hands its body to a :class:`BodyRunner`. One pass through a body
(an iteration, a parallel chunk, one attempt of a try or catch branch) is a
region: a run state of its own, made from the state the control node runs in.
A body node goes through the stages of
:mod:`~bionodulo.execution.engine.node_runner` on that state like a node of
the outer graph on the run's, so mute, bypass, retry, thread scaling, output
validation, previews and events are the same in both places, and a control
node in a body runs its own body from there. The constructs keep what differs
between them: what they iterate over, and what a failed pass means.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
from dataclasses import dataclass, replace
from itertools import accumulate
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.core.credentials import (
    redact_error_text,
)
from bionodulo.execution.engine import node_runner
from bionodulo.execution.engine.artifacts import PassRecord
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.engine.inputs import NO_VALUE, edge_value
from bionodulo.execution.engine.made_from import beside_the_value, digest, says_it_all, starts_a_run
from bionodulo.execution.engine.mute_bypass import emptied_by_mute_or_bypass, unfed_body_result
from bionodulo.execution.engine.node_policy import (
    attached_node_class,
    continues_on_fail,
    node_class_for,
    sharing_cores,
)
from bionodulo.execution.engine.plan import (
    ExecutionPlan,
    body_nodes_in_workflow_order,
    body_order,
    body_sinks,
    loop_body_edge_map,
    try_catch_branch_edge_map,
)
from bionodulo.execution.engine.run_state import with_scope
from bionodulo.execution.engine.subgraph import is_subgraph_node
from bionodulo.execution.errors import (
    EnvironmentMissingError,
    LinuxOnlyError,
    NodeCancelledError,
    NodeError,
)
from bionodulo.execution.events import NODE_ERROR, SCOPE_LOOP_BODY, SCOPE_TRY_CATCH
from bionodulo.workflow.control_flow import is_parallel_for, runner_in
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port
from bionodulo.workflow.ui_nodes import (
    node_flag,
)

if TYPE_CHECKING:
    from bionodulo.execution.engine.run_state import RunState
    from bionodulo.execution.executor import WorkflowExecutor

# What a pass through a body hands back when it has no result: the link into
# the control node's result carried nothing, or the body's last step did not
# run. It is never replaced by the output of another body node, by an empty
# value or by ``None``.
NO_RESULT: Any = object()

# The inputs of a control node a body hands its result back on. A later group
# is read only when no link goes into an earlier one.
LOOP_RESULT_PORTS: tuple[tuple[str, ...], ...] = (("body_result", "_body_result"),)
PARALLEL_RESULT_PORTS: tuple[tuple[str, ...], ...] = (("_parallel_results",), ("body_result", "_body_result"))


@dataclass(frozen=True)
class Body:
    """The nodes one control node runs itself.

    *plan* is the body as the graph a pass executes: its nodes in the order
    of the workflow, the links into them and the order they run in. *returns*
    holds the links from the body into the control node by the input they go
    into, and *sinks* the body nodes no other body node reads, in the order
    they run. The last of them is the *result_source*: its output is the
    result when no link names one, so the result follows from the graph
    alone, and muting or bypassing a step never makes another step's output
    the result.
    """

    control_id: str
    plan: ExecutionPlan
    returns: dict[str, list[dict[str, Any]]]
    sinks: list[str]

    @property
    def result_source(self) -> str | None:
        return self.sinks[-1] if self.sinks else None


def body_of(state: RunState, control_id: str, node_ids: set[str], branch: str | None = None) -> Body:
    """The body of a loop node, or the *branch* of a try/catch node; ValueError when its nodes form a cycle."""
    plan = state.plan
    nodes = body_nodes_in_workflow_order(node_ids, plan.all_nodes)
    if branch is None:
        edge_map = loop_body_edge_map(node_ids, plan.edges)
    else:
        edge_map = try_catch_branch_edge_map(control_id, branch, node_ids, plan.edges)
    order = body_order(nodes, plan.edges, plan.owner_of)
    returns: dict[str, list[dict[str, Any]]] = {}
    for edge in plan.edges:
        if edge_target(edge) == control_id and edge_source(edge) in nodes:
            returns.setdefault(edge_target_port(edge), []).append(edge)
    return Body(
        control_id=control_id,
        # A body node's retry policy is looked for along what it reads from,
        # in its body and beyond it; the outer graph does not hold body nodes.
        plan=replace(
            plan,
            nodes=nodes,
            edge_map=edge_map,
            upstream_of=plan.reads_from,
            downstream_of={},
            order=order,
            resume=None,
        ),
        returns=returns,
        sinks=body_sinks(order, plan.edges, plan.owner_of),
    )


class BodyRunner:
    """Runs the body of one control node, pass by pass.

    *state* is the level the control node itself runs in (the run, or a
    pass through the body around it) and *ctx* the control node's context.
    *scope* is what the events of the body nodes say about where they run,
    *kind* how a cancelled pass names the construct, and *loop_signals*
    whether a break or continue node ends a pass early. *passes* is the record
    of the passes made here: a new runner begins it anew.
    """

    def __init__(
        self,
        state: RunState,
        ctx: ExecutionContext,
        body: Body,
        *,
        scope: str,
        kind: str,
        loop_signals: bool = False,
    ) -> None:
        self.state = state
        self.ctx = ctx
        self.body = body
        self.scope = scope
        self.kind = kind
        self.loop_signals = loop_signals
        self.passes = PassRecord(ctx.node_dir)
        # What the passes before this one were made from: a loop's state, and a
        # value fed back into the loop, come from them. Passes that run side by
        # side have none before them.
        self.passes_before = digest("no pass yet")
        self.settled_keys = state.settled_keys if state.settled_keys is not None else {}
        # Asked for a forced body only: whether its steps have to note that they were made again.
        self.stores_results = ctx.force and any(
            runner_in({ctx.node_id}, node_id, state.plan.owner_of) is not None
            and (is_subgraph_node(node) or starts_a_run(node_class_for(state.executor.registry, node)))
            for node_id, node in state.plan.all_nodes.items()
        )

    def note_result_step(self, port_groups: tuple[tuple[str, ...], ...], where: str = "body") -> None:
        """Say once per run which step's output is the result, when the body leaves that open.

        A body with several last steps and no link into the control node's
        result has no step that is the result by its wiring. The engine
        takes the last one in the order the body runs; the log and the
        run's metadata say which, because that choice is not visible on the
        canvas.
        """
        step = self.body.result_source
        if len(self.body.sinks) < 2 or any(self.body.returns.get(port) for ports in port_groups for port in ports):
            return
        noted = self.ctx.run_metadata.setdefault("result_steps", [])
        if any(note["node_id"] == self.ctx.node_id and note["step"] == step for note in noted):
            return
        message = (
            f'No link hands a result back to "{self.ctx.node_id}": it takes the output of "{step}", '
            f"the last step of its {where}."
        )
        noted.append({"node_id": self.ctx.node_id, "step": step, "message": message})
        self.ctx.log("info", message)

    def check_cancelled(self) -> None:
        """Stop the construct when the run was cancelled: a cancel is not a failed pass."""
        if self.ctx.cancel_event.is_set():
            raise NodeCancelledError(f"{self.kind} {self.ctx.node_id} cancelled")

    def open_region(
        self,
        segment: str,
        folder: Path,
        seed: dict[str, Any],
        tags: dict[str, Any],
        hidden: dict[str, Any] | None = None,
        *,
        seed_key: str | None = None,
        hidden_keys: dict[str, str] | None = None,
    ) -> RunState:
        """The state of one pass through the body.

        The pass sees what the level around it has produced and skipped so
        far, and *seed* as the outputs of its control node. What its own
        nodes produce, skip and leave empty stays in it. Each body node
        works in a folder of its own under *folder*, and its events are
        named behind *segment* and carry *tags*. The nodes always run: a
        result cached for one pass is not replayed for another.

        *hidden* is what the pass hands the nodes that declare it (a loop's
        state and pass number). A region opened without it keeps what the
        level around it hands on, so a try or catch branch inside a loop
        pass still sees that pass's state. *seed_key* and *hidden_keys* are
        the keys of what *seed* and *hidden* hold: a subgraph in the body
        stores its results and has to tell one pass from the next.
        """
        state, body = self.state, self.body
        scope, prefix = self.scope, f"{self.ctx.scoped_id}@{segment}/"
        emit_around = state.emit
        self.passes.opened(folder)

        def emit(event: str, data: dict[str, Any]) -> None:
            emit_around(event, with_scope(event, data, scope, prefix, tags))

        return replace(
            state,
            plan=body.plan,
            emit=emit,
            run_root=folder,
            force=self.ctx.force,
            stop_on_error=True,
            node_results={},
            node_cache_keys={**state.node_cache_keys, body.control_id: seed_key},
            node_outputs={**state.node_outputs, body.control_id: seed},
            # Inside its own body a body node's outputs are read like any
            # other's, whatever the level around the body was told of them.
            node_inactive_outputs={
                node_id: ports
                for node_id, ports in state.node_inactive_outputs.items()
                if node_id not in body.plan.nodes
            },
            node_withheld_outputs=dict(state.node_withheld_outputs),
            failed_nodes=state.failed_nodes - body.plan.nodes.keys(),
            skipped_nodes=set(state.skipped_nodes),
            cancelled_at=None,
            scope=scope,
            scoped_prefix=prefix,
            event_tags=tags,
            hidden_inputs=state.hidden_inputs if hidden is None else hidden,
            node_records={},
            folder_numbers={},
            hidden_keys=state.hidden_keys if hidden_keys is None else hidden_keys,
            settled_keys=self.settled_keys,
            stores_results=self.stores_results,
            files_read=None,
            files_read_here=self.ctx.files_read,
        )

    def open_pass(self, number: int, value: Any, loop_state: dict[str, Any], key: str | None) -> RunState:
        """The state of pass *number* of a loop, which hands *value*, whose key is *key*, to its body."""
        segment = f"{number:04d}"
        return self.open_region(
            segment,
            pass_folder(self.ctx.node_dir, self.state.plan.all_nodes[self.ctx.node_id], segment),
            {"iteration": value},
            {"loop_parent": self.ctx.node_id, "iteration": number},
            {"_loop_state": loop_state, "_iteration": number - 1},
            seed_key=key,
            hidden_keys={"_loop_state": self.passes_before, "_iteration": str(number)},
        )

    def key_of_input(self, port: str) -> str | None:
        """The key of what comes into input *port* of the control node, None when that has none."""
        return self.state.key_into(self.ctx.node_id, port)

    def _note_what_ran(self, region: RunState, name: str) -> None:
        """Add what the steps of *region* were made from, as *name*, to the key the control node hands on."""
        ran = {node_id: region.node_cache_keys.get(node_id) for node_id in region.node_results}
        self.ctx.inside[name] = digest("ran", ran)
        if self.loop_signals:  # One pass after the other.
            self.passes_before = digest("passes", self.passes_before, self.ctx.inside[name])

    async def run_step(self, region: RunState, index: int, node_id: str) -> dict[str, Any] | None:
        """Take one body node through the stages every node goes through.

        Returns the result of a node that ran, and ``None`` for one that
        did not (muted, skipped or bypassed) or that failed, before or in
        its own work, and lets the run go on. Any other failure is raised:
        what it means for the pass is for the construct to say.
        """
        self.check_cancelled()
        node = region.plan.nodes[node_id]
        step = node_runner.NodeStep(
            node_id=node_id, node=node, node_type=str(node.get("type", "unknown")), started_at=time.time()
        )
        try:
            outcome = node_runner.gate_node(region, step, index)
            if outcome is None:
                outcome = await node_runner.prepare_node(region, step)
            if outcome is None:
                result = await node_runner.run_node(region, step)
                await node_runner.finish_node(region, step, result)
                return result
        except NodeCancelledError:
            raise
        except Exception as exc:
            node_runner.fail_node(region, step, exc)
            if not continues_on_fail(node):
                raise
            return None
        if node_id in region.failed_nodes and not continues_on_fail(node):
            # It failed before its own work started (an input, its folder) and is
            # recorded. Raised out here, so that it is not reported twice.
            raise RuntimeError(str(region.node_results[node_id].get("error") or f"Node '{node_id}' could not start"))
        return None

    async def run(self, region: RunState, name: str) -> str:
        """Run the body once, in *region*; return the loop signal that ended the pass early, else ``"none"``.

        *name* tells the pass from the others: its number, or the branch.
        """
        try:
            for index, node_id in enumerate(self.body.plan.order):
                result = await self.run_step(region, index, node_id)
                if self.loop_signals and result is not None:
                    signal = loop_control_signal(result)
                    if signal != "none":
                        return signal
            return "none"
        finally:
            self._note_what_ran(region, name)
            steps = {step: str(entry.get("folder") or step) for step, entry in region.node_records.items()}
            self.passes.ended(region.run_root, steps)

    def _carried(self, region: RunState, edge: dict[str, Any]) -> Any:
        """What *edge* carried in this pass, or ``NO_VALUE``: its source did not run, or left that output empty."""
        source = edge_source(edge)
        if source not in region.node_outputs:
            return NO_VALUE
        if edge_source_port(edge) in region.node_inactive_outputs.get(source, ()):
            return NO_VALUE
        return edge_value(edge, region.node_outputs)

    def fed_back(self, region: RunState, port: str, fallback: Any) -> Any:
        """What the pass sent into input *port* of the control node; *fallback* when no link carried a value."""
        values = [
            value for edge in self.body.returns.get(port, ()) if (value := self._carried(region, edge)) is not NO_VALUE
        ]
        if len(values) == 1:
            return values[0]
        return values if values else fallback

    def returned(self, region: RunState, port_groups: tuple[tuple[str, ...], ...]) -> Any:
        """What the pass hands back to its control node, or ``NO_RESULT``.

        With a link into one of the result inputs, the value that link
        carried, and nothing when it carried none. Without one, the output
        of the body's last step (its only value, or the mapping of its
        outputs), and nothing when that step did not run in this pass or
        has no output to hand on.
        """
        for ports in port_groups:
            links = [edge for port in ports for edge in self.body.returns.get(port, ())]
            if links:
                values = [value for edge in links if (value := self._carried(region, edge)) is not NO_VALUE]
                if len(values) == 1:
                    return values[0]
                return values if values else NO_RESULT
        source = self.body.result_source
        if source is None or source not in region.node_outputs:
            return NO_RESULT
        outputs = region.node_outputs[source]
        if not outputs or set(outputs) <= region.node_inactive_outputs.get(source, set()):
            return NO_RESULT
        if len(outputs) == 1:
            return next(iter(outputs.values()))
        return outputs

    def kept_back_by(self, region: RunState, port_groups: tuple[tuple[str, ...], ...]) -> str:
        """Say which mute or bypass kept the body from handing back a result in *region*, or "" when none did."""
        plan = region.plan
        sources: list[tuple[str, Any]] = []
        for ports in port_groups:
            sources = [
                (edge_source(edge), edge_source_port(edge))
                for port in ports
                for edge in self.body.returns.get(port, ())
            ]
            if sources:
                break
        if not sources and self.body.result_source is not None:
            sources = [(self.body.result_source, None)]
        for source, port in sources:
            if not emptied_by_mute_or_bypass(
                region.executor.registry,
                source,
                port,
                plan.edge_map,
                region.skipped_nodes,
                region.node_inactive_outputs,
                plan.all_nodes,
                plan.edges,
                frozenset({self.body.control_id}),
                frozenset(),
                region.node_withheld_outputs,
                plan.owner_of,
            ):
                continue
            node = plan.all_nodes.get(source, {})
            if node_flag(node, "muted"):
                return f'its step "{source}" is muted'
            if node_flag(node, "bypassed"):
                return f'its step "{source}" is bypassed and passes nothing on'
            return f'its step "{source}" did not run because of a muted or bypassed step'
        return ""


def pass_folder(control_dir: Path, control_node: dict[str, Any], segment: str) -> Path:
    """Where the body nodes of a loop node work in the pass named *segment*, under the loop node's own folder."""
    return control_dir / ("parallel" if is_parallel_for_node(control_node) else "iterations") / segment


def first_pass_folder(control_dir: Path, control_node: dict[str, Any], branch: str | None = None) -> Path:
    """Where the body nodes of a control node work in its first pass, which is the one a dry run plans."""
    if branch is not None:
        return control_dir / "try_catch" / ("try-1" if branch == "try" else branch)
    return pass_folder(control_dir, control_node, "0001")


def without_result(result: dict[str, Any], port: str, because: str) -> dict[str, Any]:
    """Leave output *port* of a control node's *result* empty: no pass through its body handed a result back.

    The nodes that read the port are then skipped like behind any other
    empty connection, instead of running on an empty collection. *because*
    names the muted or bypassed body node that is the reason, when one is
    (:meth:`BodyRunner.kept_back_by`): the run then warns about it.
    """
    result["inactive_outputs"] = sorted({*(str(name) for name in result.get("inactive_outputs") or ()), port})
    if because:
        result["withheld_outputs"] = [port]
        result["withheld_because"] = because
    return result


async def execute_loop_node(
    state: RunState,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Execute a foreach, while or parallel-for node by running its body once per pass."""
    body_node_ids = state.plan.loop_bodies.get(ctx.node_id, set())
    if not body_node_ids:
        return await node_runner.execute_node(state.executor, ctx, node, inputs)
    body = body_of(state, ctx.node_id, body_node_ids)
    if is_parallel_for_node(node):
        runner = BodyRunner(state, ctx, body, scope=SCOPE_LOOP_BODY, kind="Parallel loop")
        runner.note_result_step(PARALLEL_RESULT_PORTS)
        return await run_parallel_for(runner, node, inputs)
    runner = BodyRunner(state, ctx, body, scope=SCOPE_LOOP_BODY, kind="Loop", loop_signals=True)
    runner.note_result_step(LOOP_RESULT_PORTS)
    if is_while_loop_node(node):
        return await run_while(runner, node, inputs)
    return await run_foreach(runner, inputs)


async def run_foreach(runner: BodyRunner, inputs: dict[str, Any]) -> dict[str, Any]:
    """One pass per item or batch, in order.

    A failed pass ends the loop; with ``stop_on_error`` off it is collected
    as an error entry instead and the loop goes on.
    """
    ctx = runner.ctx
    items = coerce_loop_items(inputs.get("items", []))
    iteration_mode = str(inputs.get("iteration_mode", "single") or "single")
    collect_mode = str(inputs.get("collect_mode", "list") or "list")
    stop_on_error = bool(inputs.get("stop_on_error", True))
    max_iterations = max(1, int(inputs.get("max_iterations", 1000) or 1000))
    batches = loop_batches(items, iteration_mode, int(inputs.get("batch_size", 1) or 1))

    if len(batches) > max_iterations:
        raise RuntimeError(f"Loop {ctx.node_id} would exceed max_iterations={max_iterations}")

    collected: list[Any] = []
    contributed = False
    processed_count = 0
    all_succeeded = True
    loop_state: dict[str, Any] = {}
    region: RunState | None = None
    items_key = runner.key_of_input("items")
    given_out = 0

    for iteration_index, batch in enumerate(batches):
        runner.check_cancelled()
        value = batch if iteration_mode == "batch" else batch[0]
        key = item_key(items_key, given_out, len(batch))
        given_out += len(batch)
        region = runner.open_pass(iteration_index + 1, value, loop_state, key)
        try:
            loop_signal = await runner.run(region, str(iteration_index + 1))
            if loop_signal == "break":
                processed_count += len(batch)
                break
            if loop_signal != "continue":
                body_value = runner.returned(region, LOOP_RESULT_PORTS)
                if body_value is not NO_RESULT:
                    append_loop_result(collected, body_value, collect_mode)
                    contributed = True
            processed_count += len(batch)
        except NodeCancelledError:
            # A cancel is not a failed iteration: stop the loop now.
            raise
        except Exception as exc:
            all_succeeded = False
            reason = redact_error_text(str(exc))
            ctx.emit(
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
            contributed = True
            processed_count += len(batch)

    result: dict[str, Any] = {
        "outputs": {
            "iteration": None,
            "results": collected,
            "count": processed_count,
            "all_succeeded": all_succeeded,
        },
        "inactive_outputs": ["iteration"],
    }
    if region is not None and not contributed:
        return without_result(result, "results", runner.kept_back_by(region, LOOP_RESULT_PORTS))
    return result


async def run_while(runner: BodyRunner, node: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    """One pass per round until the loop node says it is complete. A failed pass fails the loop."""
    executor, ctx = runner.state.executor, runner.ctx
    current_value = inputs.get("value")
    loop_result = await node_runner.execute_node(executor, ctx, node, inputs)
    flow_control = loop_result.get("flow_control", {})
    loop_state = dict(flow_control.get("loop_state", {})) if isinstance(flow_control, dict) else {}
    contributed = False
    region: RunState | None = None

    while isinstance(flow_control, dict) and not bool(flow_control.get("is_complete", True)):
        visible_iteration = int(loop_state.get("iteration", 0) or 0) + 1
        runner.check_cancelled()
        key = runner.key_of_input("value") if region is None else runner.passes_before
        region = runner.open_pass(visible_iteration, current_value, loop_state, key)
        loop_signal = await runner.run(region, str(visible_iteration))

        if loop_signal == "break":
            processed = list(loop_state.get("processed", []))
            loop_state["iteration"] = visible_iteration
            loop_state["processed"] = processed
            loop_state["is_complete"] = True
            loop_result = {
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
            break

        body_value = runner.returned(region, LOOP_RESULT_PORTS)
        # A pass without a result leaves the loop's value as it was.
        current_value = runner.fed_back(region, "value", current_value if body_value is NO_RESULT else body_value)
        body_result = (
            NO_RESULT if loop_signal == "continue" else runner.fed_back(region, "_body_result", body_value)
        )
        contributed = contributed or body_result is not NO_RESULT
        if body_result is None:
            # The node takes None for a pass without a result and leaves it
            # out of its list, so a None the pass did return is added here.
            loop_state = {**loop_state, "processed": [*(loop_state.get("processed") or ()), None]}
        loop_inputs = {
            **inputs,
            "value": current_value,
            # A dedicated condition operand (convergence stopping) refreshes
            # per iteration like value; without feedback edges it keeps the
            # initial condition so the loop is purely value-driven.
            "condition": runner.fed_back(region, "condition", inputs.get("condition")),
            "_loop_state": loop_state,
            "_is_loop_iteration": True,
            "_body_result": None if body_result is NO_RESULT else body_result,
        }
        loop_ctx = replace(ctx, params={**ctx.params, **loop_inputs})
        loop_result = await node_runner.execute_node(executor, loop_ctx, node, loop_inputs)
        flow_control = loop_result.get("flow_control", {})
        loop_state = dict(flow_control.get("loop_state", {})) if isinstance(flow_control, dict) else loop_state

    if region is not None and not contributed:
        return without_result(loop_result, "results", runner.kept_back_by(region, LOOP_RESULT_PORTS))
    return loop_result


def is_while_loop_node(node: dict[str, Any]) -> bool:
    node_class = attached_node_class(node)
    node_id = str(getattr(node_class, "NODE_ID", "") or node.get("type", ""))
    return node_id == "while_loop" or node_id.endswith("/while_loop")


def is_parallel_for_node(node: dict[str, Any]) -> bool:
    return is_parallel_for(attached_node_class(node), node.get("type", ""))


async def run_parallel_for(runner: BodyRunner, node: dict[str, Any], inputs: dict[str, Any]) -> dict[str, Any]:
    """One pass per chunk, several at a time. A failed pass is a failed chunk: the others go on."""
    executor, ctx = runner.state.executor, runner.ctx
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

    loop_state: dict[str, Any] = {}
    semaphore = asyncio.Semaphore(max_concurrency)
    regions: list[RunState] = []
    items_key = runner.key_of_input("items")
    sizes = [len(chunk) if isinstance(chunk, list) else 1 for chunk in chunks]
    before = list(accumulate(sizes, initial=0))

    async def run_chunk(chunk_index: int, chunk: Any) -> tuple[Any, bool]:
        async with semaphore:
            runner.check_cancelled()
            region = runner.open_pass(
                chunk_index + 1,
                chunk[0] if isinstance(chunk, list) and len(chunk) == 1 else chunk,
                loop_state,
                item_key(items_key, before[chunk_index], sizes[chunk_index]),
            )
            regions.append(region)
            try:
                await runner.run(region, str(chunk_index + 1))
                return runner.returned(region, PARALLEL_RESULT_PORTS), True
            except NodeCancelledError:
                raise
            except Exception as exc:
                ctx.emit(
                    NODE_ERROR,
                    {
                        "run_id": ctx.run_id,
                        "node_id": ctx.node_id,
                        "error": redact_error_text(f"Parallel loop iteration {chunk_index + 1} failed: {exc}"),
                    },
                )
                return None, False

    # Wait for every chunk before acting on a cancellation, so no chunk is
    # left running unobserved; each one stops at its next body node.
    with sharing_cores(min(max_concurrency, len(chunks))):
        outcomes = await asyncio.gather(
            *(run_chunk(chunk_index, chunk) for chunk_index, chunk in enumerate(chunks)),
            return_exceptions=True,
        )
    chunk_results: list[tuple[Any, bool]] = []
    for outcome in outcomes:
        if isinstance(outcome, BaseException):
            raise outcome
        chunk_results.append(outcome)
    # A failed chunk stays in the list as None; one without a result is left out.
    parallel_results = [value for value, _succeeded in chunk_results if value is not NO_RESULT]
    all_succeeded = all(succeeded for _value, succeeded in chunk_results)

    loop_inputs = {**inputs, "_parallel_results": parallel_results}
    loop_ctx = replace(ctx, params={**ctx.params, **loop_inputs})
    gathered = await node_runner.execute_node(executor, loop_ctx, node, loop_inputs)
    if isinstance(gathered.get("outputs"), dict):
        # The node sees only values and takes every None for a failed pass; a
        # step may return one all the same. Which passes succeeded is known here.
        gathered["outputs"]["all_succeeded"] = all_succeeded
        gathered["outputs"]["completed_count"] = sum(
            succeeded and value is not NO_RESULT for value, succeeded in chunk_results
        )
    if regions and not parallel_results:
        return without_result(gathered, "results", runner.kept_back_by(regions[-1], PARALLEL_RESULT_PORTS))
    return gathered


def item_key(items_key: str | None, before: int, count: int) -> str | None:
    """The key of *count* items of a loop behind the first *before* ones; None when the items have none.

    It holds the place of the items and not the settings of the loop, so a
    subgraph in the body keeps its results when only those change.
    """
    if items_key is None:
        return None
    key = digest("items", items_key, before, count)
    return key if says_it_all(items_key) else beside_the_value(key)


def planned_passes(params: dict[str, Any], *, items_linked: bool) -> int:
    """How many passes a Parallel For node with *params* would run side by side, as far as a dry run can tell.

    Items that come in through a link and are not known before the run count
    as enough for ``max_concurrency`` passes. A ``max_concurrency`` that is
    not known counts as the node's default. It may read a file the items
    name, so callers run it in a worker thread, and it never raises.
    """
    try:
        side_by_side = max(1, int(params.get("max_concurrency", 4)))
    except (TypeError, ValueError, OverflowError):
        side_by_side = 4
    items = params.get("items")
    if items_linked and not isinstance(items, (list, tuple, set)):
        return side_by_side
    try:
        chunks = math.ceil(len(coerce_loop_items(items)) / max(1, int(params.get("chunk_size", 1))))
    except Exception:  # noqa: BLE001 - the run refuses this node; a preview must not fail over it
        return 1
    return max(1, min(side_by_side, chunks))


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
    state: RunState,
    ctx: ExecutionContext,
    node: dict[str, Any],
    inputs: dict[str, Any],
) -> dict[str, Any]:
    """Execute a Try/Catch node: its try branch, again while it retries, and its catch branch after a failure."""
    executor, plan = state.executor, state.plan
    branch_node_ids = plan.try_catch_regions.get(ctx.node_id, {"try": set(), "catch": set()})
    # A branch whose steps form a circle cannot run at all. Found here, that
    # is this node's failure, as it is for a loop: found in the try below it
    # would count as a failed attempt, and the catch branch would hide it.
    bodies = {
        branch: body_of(state, ctx.node_id, node_ids, branch)
        for branch, node_ids in branch_node_ids.items()
        if node_ids
    }
    initial = await node_runner.execute_node(executor, ctx, node, inputs)
    try_value = initial.get("outputs", {}).get("try")
    retry_count = 0

    while True:
        previews: list[dict[str, Any]] = []
        try:
            try_result, because = await run_try_catch_branch(
                state, ctx, "try", try_value, bodies.get("try"), f"try-{retry_count + 1}", previews
            )
            phase = await execute_try_catch_phase(
                executor,
                ctx,
                node,
                inputs,
                phase="try_result",
                # The node takes a missing result for a failure; a branch
                # that ran and handed nothing back did not fail.
                try_result={} if try_result is NO_RESULT else try_result,
                try_error="",
                retry_count=retry_count,
            )
            if try_result is NO_RESULT and isinstance(phase.get("outputs"), dict):
                phase["outputs"]["output"] = None
                return without_result(phase, "output", because)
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
                # Nothing installs the tools while the run waits, so another
                # attempt would be refused the same way.
                may_retry=not isinstance(exc, EnvironmentMissingError),
            )
            flow_phase = phase.get("flow_control", {}).get("phase")
            outputs = phase.get("outputs", {})
            # A refusal keeps its type, so that a retry policy around this node
            # does not repeat it, and the steps beside a step that runs on
            # Linux only go on.
            failure = type(exc) if isinstance(exc, EnvironmentMissingError) else RuntimeError

            if flow_phase == "retrying":
                retry_count = int(outputs.get("retry_count", retry_count + 1) or 0)
                try_value = outputs.get("try")
                previews.clear()  # The next attempt shows its own.
                continue

            if flow_phase == "catching":
                unfed, _stopped = unfed_body_result(
                    executor.registry,
                    ctx.node_id,
                    node_class_for(executor.registry, node),
                    state.skipped_nodes,
                    state.node_inactive_outputs,
                    plan.all_nodes,
                    plan.edges,
                    branch="catch",
                    withheld=state.node_withheld_outputs,
                    owner_of=plan.owner_of,
                )
                if unfed is not None:
                    # The handler cannot produce a result, so the failure
                    # stands; an empty catch result would hide it.
                    raise failure(
                        f"{try_error} (the catch branch cannot run: its node"
                        f" '{unfed['source_node']}' is muted or gets no input)"
                    ) from exc
                try:
                    catch_result, because = await run_try_catch_branch(
                        state, ctx, "catch", outputs.get("catch"), bodies.get("catch"), "catch", state.previews
                    )
                except EnvironmentMissingError as refused:
                    if issubclass(failure, EnvironmentMissingError):
                        if isinstance(refused, LinuxOnlyError) and failure is not LinuxOnlyError:
                            # The try branch lacks its tools, so Linux is not
                            # the only reason and the run does not go on.
                            raise EnvironmentMissingError(str(refused)) from refused
                        raise
                    # The try branch failed for a reason of its own. Another
                    # attempt may get past it, and then needs no handler.
                    raise NodeError(str(refused)) from refused
                caught = await execute_try_catch_phase(
                    executor,
                    ctx,
                    node,
                    inputs,
                    phase="catch_result",
                    try_result=None,
                    try_error=str(outputs.get("error_info", try_error) or try_error),
                    catch_result=None if catch_result is NO_RESULT else catch_result,
                    retry_count=int(outputs.get("retry_count", retry_count) or 0),
                )
                # The handler ran, so the failure is handled; the node still
                # reports it, and has no output when the handler made none.
                return without_result(caught, "output", because) if catch_result is NO_RESULT else caught

            raise failure(str(outputs.get("error_info", try_error) or try_error))
        finally:
            state.previews.extend(previews)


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
    may_retry: bool = True,
) -> dict[str, Any]:
    params = {
        **ctx.params,
        "_phase": phase,
        "_try_result": try_result,
        "_try_error": try_error,
        "_catch_result": catch_result,
        "_retry_count": retry_count,
    }
    if not may_retry:
        params["max_retries"] = 0
    return await node_runner.execute_node(executor, replace(ctx, params=params), node, inputs)


async def run_try_catch_branch(
    state: RunState,
    ctx: ExecutionContext,
    branch_name: str,
    branch_value: Any,
    body: Body | None,
    branch_run_id: str,
    previews: list[dict[str, Any]],
) -> tuple[Any, str]:
    """Run *body*, one branch of a try/catch node, once. A failure in it is raised.

    What its nodes have to show is added to *previews*. Returns what the branch handed back, and, when that is ``NO_RESULT``,
    the mute or bypass that is the reason ("" when none is). A branch
    without nodes (no *body*) hands *branch_value* back.
    """
    if body is None:
        return branch_value, ""
    return_ports = ((f"_{branch_name}_result",),)
    runner = BodyRunner(state, ctx, body, scope=SCOPE_TRY_CATCH, kind="Try/catch")
    runner.note_result_step(return_ports, f"{branch_name} branch")
    seed_key = runner.key_of_input("try_input")
    if branch_name == "catch":
        # It is handed the error as well, and that follows from what the try branch did.
        seed_key = digest("caught", seed_key, ctx.inside.get("try"))
    region = runner.open_region(
        branch_run_id,
        ctx.node_dir / "try_catch" / branch_run_id,
        {branch_name: branch_value},
        {"try_catch_parent": ctx.node_id, "branch": branch_name},
        seed_key=seed_key,
    )
    region.previews = previews
    try:
        # By the branch and not by the attempt: only the last one counts.
        await runner.run(region, branch_name)
    except Exception:
        # A failed attempt: another one, or the catch branch, may stand in for it.
        runner.passes.begin()
        raise
    result = runner.returned(region, return_ports)
    return result, runner.kept_back_by(region, return_ports) if result is NO_RESULT else ""
