"""Which nodes do not run, and what a muted, bypassed or skipped node hands on."""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from typing import Any, Callable, NamedTuple

from bionodulo.execution.engine.inputs import NO_VALUE, edge_value, gathered, list_input_ports
from bionodulo.execution.engine.node_policy import (
    allows_inactive_inputs,
    declared_input_types,
    made_from_what_arrived,
    node_class_for,
    routes_flow,
)
from bionodulo.execution.engine.plan import (
    body_nodes_in_workflow_order,
    body_order,
    body_sinks,
    find_loop_body,
    find_try_catch_branch,
    loop_body_edge_map,
    try_catch_branch_edge_map,
)
from bionodulo.execution.events import NODE_BYPASS, NODE_SKIP
from bionodulo.workflow.control_flow import (
    executes_loop_body,
    executes_try_catch_branches,
    leaves_its_body,
    runner_in,
)
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port
from bionodulo.workflow.ui_nodes import (
    bypass_assignment,
    bypass_ports,
    is_parameter_spec,
    node_flag,
    why_bypass_passes_nothing,
)


class EmptyOutputs:
    """What a run's muted and bypassed nodes left empty, and what was skipped for it.

    A run still ends "completed" when a muted or bypassed node kept later
    steps from running, so the run has to say so: :meth:`warnings` gives one
    line per such node. It is fed with the run's own node events, which also
    covers nodes inside loop and try/catch bodies.

    A warning means that something was kept from running. A muted node whose
    outputs are read by muted nodes only took nothing away from the run and
    writes none, so a chain that is muted on purpose stays quiet.

    A branch that a flow-control node did not take is ordinary control flow
    and writes no warning, at any depth: a subgraph, a loop and a try/catch
    node are added only for the ports a muted or bypassed node inside them
    left empty, and a skipped node is counted only when the connection it
    names goes back to such a node.

    A node inside a loop or try/catch body hands its outputs on inside that
    body only. One that a node outside the body is connected to is added
    with the cause ``inner``: that connection carries nothing.

    A bypassed node still hands data on, so it also says what it passed:
    :meth:`bypass_note` gives its line for the run log.
    """

    def __init__(self, edges: list[dict[str, Any]], nodes: dict[str, dict[str, Any]]) -> None:
        self._connected: dict[str, set[str]] = {}
        self._readers: dict[tuple[str, str], set[str]] = {}
        self._feeds: dict[tuple[str, str], list[str]] = {}
        for edge in edges:
            source, port = edge_source(edge), edge_source_port(edge)
            self._connected.setdefault(source, set()).add(port)
            self._readers.setdefault((source, port), set()).add(edge_target(edge))
            self._feeds.setdefault((edge_target(edge), edge_target_port(edge)), []).append(f"{source}.{port}")
        self._muted = {node_id for node_id, node in nodes.items() if node_flag(node, "muted")}
        self._sources: dict[str, dict[str, Any]] = {}
        self._cause_of_skip: dict[str, str] = {}
        self._bypassed: dict[str, dict[str, Any]] = {}

    def add(
        self, node_id: str, cause: str, outputs: Any = None, why: str = "", readers: set[str] | None = None
    ) -> None:
        """Record that *node_id* left *outputs* (default: all of them) without a value.

        Only outputs something is connected to are kept: an empty output
        nobody reads is not worth a warning. *readers* names the nodes that
        find the outputs empty when not everything connected to them does.
        """
        connected = self._connected.get(node_id, set())
        empty = sorted(connected if outputs is None else connected.intersection(outputs))
        if empty or outputs is None:
            self._sources.setdefault(
                node_id, {"cause": cause, "outputs": empty, "why": why, "skipped_nodes": [], "readers": readers}
            )

    def observe(self, event: str, data: dict[str, Any]) -> None:
        # Events of a subgraph's inner run belong to that run's own record.
        if event not in (NODE_SKIP, NODE_BYPASS) or data.get("subgraph_path"):
            return
        node_id = str(data.get("node_id", ""))
        if event == NODE_BYPASS:
            self.add(
                node_id,
                "bypassed",
                data.get("inactive_outputs") or (),
                "a bypassed node passes on its main input only",
            )
        elif data.get("reason") == "muted":
            self.add(node_id, "muted")
        elif data.get("reason") == "inactive_branch":
            upstream = data.get("upstream")
            upstream = upstream if isinstance(upstream, dict) else {}
            source = str(upstream.get("source_node", ""))
            if self._withholds(source, upstream.get("source_output")):
                cause: str | None = source
            else:
                cause = self._cause_of_skip.get(source)
            if cause is not None and node_id not in self._cause_of_skip:
                self._cause_of_skip[node_id] = cause
                self._sources[cause]["skipped_nodes"].append(node_id)

    def _withholds(self, node_id: str, port: Any) -> bool:
        """Whether a skip that names *port* of *node_id* goes back to a mute or bypass.

        Every output of a muted node does. Any other node also hands on
        outputs that are not empty, or that are empty because a branch was
        not taken, so of those only the ports the node was added for count.
        """
        source = self._sources.get(node_id)
        return source is not None and (source["cause"] == "muted" or port in source["outputs"])

    def _read_by_a_live_node(self, node_id: str, outputs: list[str], readers: set[str] | None) -> bool:
        """Whether a node that is not muted itself finds one of *outputs* of *node_id* empty."""
        return any(
            reader not in self._muted and (readers is None or reader in readers)
            for port in outputs
            for reader in self._readers.get((node_id, port), ())
        )

    def bypass_note(self, data: dict[str, Any]) -> dict[str, Any] | None:
        """Return what a ``node_bypass`` event says for the run log, once per outcome.

        The line names each output the node filled with the connection its
        data came from, and the outputs it left empty. A node that filled none
        says why, as the event gives it: which input was its main input and
        why that did not fit. A node in a loop body is bypassed once per
        iteration: its line is repeated only when what it passed on changed.
        """
        # A subgraph's inner run writes the lines of its own nodes.
        if data.get("subgraph_path"):
            return None
        node_id = str(data.get("node_id", ""))
        passed = {str(output): str(source) for output, source in (data.get("passed") or {}).items()}
        empty = [str(port) for port in data.get("inactive_outputs") or ()]

        def origin(source: str) -> str:
            # An input without an edge is fed by a port of the subgraph around this run.
            return " + ".join(self._feeds.get((node_id, source), ())) or f"input {source}"

        carried = ", ".join(f"{output} carries {origin(source)}" for output, source in passed.items())
        if not carried:
            why = str(data.get("why_nothing_passed") or "")
            carried = f"passed nothing on ({why})" if why else "passed nothing on"
        message = f"Bypassed {node_id}: {carried}"
        if empty:
            message += f"; left empty: {', '.join(empty)}"
        note = {"node_id": node_id, "passed": passed, "empty_outputs": empty, "message": message}
        if self._bypassed.get(node_id) == note:
            return None
        self._bypassed[node_id] = note
        return note

    def bypassed(self) -> list[dict[str, Any]]:
        """What each bypassed node passed on, as last seen."""
        return list(self._bypassed.values())

    def warnings(self) -> list[dict[str, Any]]:
        """One entry per node that kept another from running or from getting an input.

        That is a node something was skipped for, or one that left an output
        empty that a node which is not muted itself reads (a Merge that ran on
        its other inputs, for example).
        """
        found: list[dict[str, Any]] = []
        for node_id, source in self._sources.items():
            outputs: list[str] = source["outputs"]
            skipped: list[str] = source["skipped_nodes"]
            if not skipped and not self._read_by_a_live_node(node_id, outputs, source["readers"]):
                continue
            named = f"output{'s' if len(outputs) != 1 else ''} {', '.join(outputs)}" if outputs else "outputs"
            why = f" ({source['why']})" if source["why"] else ""
            if source["cause"] == "muted":
                message = f'Muted node "{node_id}" did not run: its {named} carr{"ies" if len(outputs) == 1 else "y"} nothing.'
            elif source["cause"] == "bypassed":
                message = f'Bypassed node "{node_id}" left its {named} empty{why}.'
            elif source["cause"] == "subgraph":
                message = f'Subgraph "{node_id}" left its {named} empty{why}.'
            elif source["cause"] == "inner":
                message = (
                    f'Node "{node_id}" runs inside "{source["why"]}": its {named} cannot be read outside it.'
                    f' Connect an output of "{source["why"]}" instead.'
                )
            else:
                message = f'"{node_id}" left its {named} empty{why}.'
            if skipped:
                listed = ", ".join(skipped[:8]) + (f" and {len(skipped) - 8} more" if len(skipped) > 8 else "")
                message += (
                    f" {len(skipped)} node{' was' if len(skipped) == 1 else 's were'}"
                    f" skipped because of it: {listed}."
                )
            found.append(
                {
                    "node_id": node_id,
                    "cause": source["cause"],
                    "empty_outputs": outputs,
                    "skipped_nodes": skipped,
                    "message": message,
                }
            )
        return found


@dataclass
class BodyJudgement:
    """What a loop or try/catch body does before it starts, as far as every iteration does the same.

    *records* holds the result of each body node that will not run, or that
    is bypassed and leaves an output empty; *not_running* those nodes and the
    enclosing scope's skipped ones, *empty_ports* every port known to carry
    nothing, and *fills_nothing* the bypassed body nodes that pass on nothing
    at all.
    """

    records: dict[str, dict[str, Any]]
    not_running: set[str]
    empty_ports: dict[str, set[str]]
    fills_nothing: set[str] = field(default_factory=set)


def skip_decision(
    registry: Any,
    node_id: str,
    node: dict[str, Any],
    node_class: Any,
    edge_map: dict[str, list[dict[str, Any]]],
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    _within: frozenset[str] = frozenset(),
    withheld: dict[str, list[str]] | None = None,
    owner_of: dict[str, str] | None = None,
) -> dict[str, Any] | None:
    """Return why a node does not run, or ``None`` when it does.

    The one rule every runner applies (the outer graph, loop and try/catch
    bodies, the dry run): a muted node does not run, and neither does a
    node with a connected input whose source carries nothing, because that
    source was muted or skipped or left that output inactive. Such a node
    is skipped with ``inactive_branch``; it never runs on its own widget
    value, its ``INPUT_TYPES`` default or ``None`` in place of the
    connection. A loop or try/catch node is skipped the same way when no
    node of its body would run.

    The returned record is the node's result. For a skipped control node
    it also lists, under ``body``, the records of the body nodes that are
    the reason. Of several connections that carry nothing, the one named
    is one a mute or a bypass emptied, when there is one: *withheld* holds
    the outputs a subgraph, a loop or a try/catch node left empty for that
    reason, which the node itself does not show. *owner_of* is the plan's:
    with it a body is judged in the order the run gives it.
    """
    if node_flag(node, "muted"):
        return {"status": "muted"}
    body: dict[str, dict[str, Any]] = {}

    def emptied(source: str, port: Any) -> EmptiedBy | None:
        return emptied_by_mute_or_bypass(
            registry,
            source,
            port,
            edge_map,
            skipped_nodes,
            node_inactive_outputs,
            all_nodes,
            edges,
            _within,
            frozenset({node_id}),
            withheld,
            owner_of,
        )

    upstream = inactive_upstream(node_id, edge_map, skipped_nodes, node_inactive_outputs, node_class, emptied)
    if upstream is None:
        upstream, body = unfed_body_result(
            registry,
            node_id, node_class, skipped_nodes, node_inactive_outputs, all_nodes, edges, _within, withheld=withheld,
            owner_of=owner_of,
        )
    if upstream is None:
        return None
    decision: dict[str, Any] = {"status": "skipped", "reason": "inactive_branch", "upstream": upstream}
    if body:
        decision["body"] = body
    return decision


def unfed_body_result(
    registry: Any,
    control_node_id: str,
    node_class: Any,
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    within: frozenset[str] = frozenset(),
    branch: str = "try",
    withheld: dict[str, list[str]] | None = None,
    owner_of: dict[str, str] | None = None,
) -> tuple[dict[str, str] | None, dict[str, dict[str, Any]]]:
    """Find the connection that shows a control node's body has nothing to run.

    What the body nodes do that is the same for every pass is known before
    the body starts (:func:`judge_body`). A control node is never kept from
    running by what is muted, bypassed or skipped inside its body as long as
    one body node would still run, or would pass something on when bypassed:
    the steps before a muted last step run, and the body then hands back no
    result. Only when no node of the body is left is there nothing to run
    the control node for. The connection named then is a link into the
    control node's result that carries nothing, or else a body sink (a node
    no other body node reads) that a mute or a bypass stopped, when there is
    one. Returns that connection and the records of the body nodes, or
    ``(None, {})``. A try/catch node is judged by its try *branch* before it
    starts; its catch branch runs only after a failure and is judged then.
    *within* holds the control nodes already being judged, so two loops
    wired into each other's bodies cannot recurse forever. With *owner_of*,
    the plan's, the body is ordered as the run orders it: a control node in
    it stands behind every body node that a step nested in it reads, so a
    muted step is judged before the loop whose steps read it, wherever the
    two stand in the node list.
    """
    if control_node_id in within:
        return None, {}
    if executes_loop_body(node_class):
        body_node_ids = find_loop_body(registry, control_node_id, edges, all_nodes)
        body_edge_map = loop_body_edge_map(body_node_ids, edges)
    elif executes_try_catch_branches(node_class):
        body_node_ids = find_try_catch_branch(
            registry, control_node_id, branch, f"_{branch}_result", edges, all_nodes
        )
        body_edge_map = try_catch_branch_edge_map(control_node_id, branch, body_node_ids, edges)
    else:
        return None, {}
    body_nodes = body_nodes_in_workflow_order(body_node_ids, all_nodes)
    try:
        order = body_order(body_nodes, edges, owner_of)
    except ValueError:
        return None, {}

    within = within | {control_node_id}
    judged = judge_body(
        registry,
        body_nodes, body_edge_map, order, skipped_nodes, node_inactive_outputs, all_nodes, edges, within, withheld,
        owner_of,
    )
    if not judged.records or any(
        node_id not in judged.not_running and node_id not in judged.fills_nothing for node_id in order
    ):
        return None, {}

    for edge in edges:
        if edge_target(edge) == control_node_id and edge_source(edge) in body_nodes:
            return {"source_node": edge_source(edge), "source_output": edge_source_port(edge)}, judged.records
    sinks = body_sinks(order, edges, owner_of)
    cause = next(
        (
            sink
            for sink in reversed(sinks)
            if emptied_by_mute_or_bypass(
                registry,
                sink,
                None,
                body_edge_map,
                judged.not_running,
                judged.empty_ports,
                all_nodes,
                edges,
                within,
                frozenset(),
                withheld,
                owner_of,
            )
        ),
        sinks[-1],
    )
    return {"source_node": cause}, judged.records


def judge_body(
    registry: Any,
    body_nodes: dict[str, dict[str, Any]],
    body_edge_map: dict[str, list[dict[str, Any]]],
    order: list[str],
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    within: frozenset[str],
    withheld: dict[str, list[str]] | None = None,
    owner_of: dict[str, str] | None = None,
) -> BodyJudgement:
    """Decide for a body, before it starts, what is the same in every iteration.

    Mute flags and the enclosing scope's skipped nodes and inactive ports
    are known before the body starts, so the body nodes they stop are
    known too, and so is what a bypassed body node passes on. *within*
    holds the control nodes being judged, the one that owns this body
    included.
    """
    # Inside its own body a body node's outputs are read like any other's,
    # whatever the level around the body was told about them.
    judged = BodyJudgement(
        records={},
        not_running=set(skipped_nodes),
        empty_ports={node_id: ports for node_id, ports in node_inactive_outputs.items() if node_id not in body_nodes},
    )
    for body_node_id in order:
        body_node = body_nodes[body_node_id]
        decision = skip_decision(
            registry,
            body_node_id,
            body_node,
            node_class_for(registry, body_node),
            body_edge_map,
            judged.not_running,
            judged.empty_ports,
            all_nodes,
            edges,
            within,
            withheld,
            owner_of,
        )
        if decision is not None:
            judged.records[body_node_id] = decision
            judged.not_running.add(body_node_id)
        elif node_flag(body_node, "bypassed"):
            _outputs, inactive, passed, why = bypass_outputs(
                registry,
                body_node_id, body_node, body_edge_map, {}, {}, None, edges, planned=True
            )
            if not passed:
                judged.fills_nothing.add(body_node_id)
            if inactive:
                judged.empty_ports[body_node_id] = inactive
                record: dict[str, Any] = {
                    "status": "bypassed",
                    "outputs": {},
                    "passed": passed,
                    "inactive_outputs": sorted(inactive),
                }
                if why:
                    record["why_nothing_passed"] = why
                judged.records[body_node_id] = record
    return judged


class EmptiedBy(NamedTuple):
    """The step whose mute or bypass emptied a link, and *how*: ``muted``, ``bypassed``, or ``inside`` for one it runs itself."""

    node_id: str
    how: str


def emptied_by_mute_or_bypass(
    registry: Any,
    source: str,
    port: Any,
    edge_map: dict[str, list[dict[str, Any]]],
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    within: frozenset[str],
    seen: frozenset[str],
    withheld: dict[str, list[str]] | None = None,
    owner_of: dict[str, str] | None = None,
) -> EmptiedBy | None:
    """The mute or bypass because of which *port* of *source* carries nothing, None when that is not the reason.

    The other reason is a branch a flow-control node did not take, which
    is ordinary control flow. A muted source is such a cause, and so is a
    bypassed one that left *port* empty (any output when *port* is
    ``None``), and a subgraph, a loop or a try/catch node that ran and left
    *port* empty because of a mute or bypass among the nodes it runs
    (*withheld*). A skipped source carries nothing for the reason its own
    skip names, which is followed back to where it began; for a loop or
    try/catch node skipped because of its body, through the body nodes
    that are the reason. *seen* holds the nodes on the way, so a damaged
    graph cannot send this round in circles.
    """
    on_the_way = set(seen)
    while source not in on_the_way:
        node = all_nodes.get(source)
        if node is None:
            return None
        if node_flag(node, "muted"):
            return EmptiedBy(source, "muted")
        if source not in skipped_nodes:
            left_empty = node_inactive_outputs.get(source, set())
            if node_flag(node, "bypassed") and (port in left_empty if port is not None else bool(left_empty)):
                return EmptiedBy(source, "bypassed")
            held_back = (withheld or {}).get(source, ())
            if port in held_back if port is not None else bool(held_back):
                return EmptiedBy(source, "inside")
            return None
        on_the_way.add(source)
        node_class = node_class_for(registry, node)
        emptied = functools.partial(
            emptied_by_mute_or_bypass,
            registry,
            edge_map=edge_map,
            skipped_nodes=skipped_nodes,
            node_inactive_outputs=node_inactive_outputs,
            all_nodes=all_nodes,
            edges=edges,
            within=within,
            seen=frozenset(on_the_way),
            withheld=withheld,
            owner_of=owner_of,
        )
        reason = inactive_upstream(source, edge_map, skipped_nodes, node_inactive_outputs, node_class, emptied)
        if reason is None:
            reason, body = unfed_body_result(
                registry,
                source, node_class, skipped_nodes, node_inactive_outputs, all_nodes, edges, within, withheld=withheld,
                owner_of=owner_of,
            )
            while reason is not None and reason["source_node"] in body:
                record = body[reason["source_node"]]
                if record["status"] != "skipped":
                    # Muted, or bypassed with this output left empty.
                    return EmptiedBy(reason["source_node"], record["status"])
                reason = record.get("upstream")
        if reason is None:
            return None
        source, port = reason["source_node"], reason.get("source_output")
    return None


def announce_skip(
    emit: Callable[[str, dict[str, Any]], None],
    run_id: str,
    node_id: str,
    decision: dict[str, Any],
    **scope: Any,
) -> dict[str, Any]:
    """Emit ``node_skip`` for a :func:`skip_decision` and return the record to keep.

    *scope* tags the event of a body node with its loop or try/catch
    parent. The body nodes that stopped a control node are announced
    first, so a reader of the events can follow the skip back to its cause.
    """
    record = {key: value for key, value in decision.items() if key != "body"}
    for body_node_id, body_record in decision.get("body", {}).items():
        if body_record["status"] == "bypassed":
            bypass_event = {
                "run_id": run_id,
                "node_id": body_node_id,
                "outputs": {},
                "passed": body_record["passed"],
                "inactive_outputs": body_record["inactive_outputs"],
            }
            if "why_nothing_passed" in body_record:
                bypass_event["why_nothing_passed"] = body_record["why_nothing_passed"]
            emit(NODE_BYPASS, bypass_event)
        else:
            announce_skip(emit, run_id, body_node_id, body_record)
    event = {"run_id": run_id, "node_id": node_id, "reason": record.get("reason", record["status"])}
    if "upstream" in record:
        event["upstream"] = record["upstream"]
    emit(NODE_SKIP, {**event, **scope})
    return record


def inactive_upstream(
    node_id: str,
    edge_map: dict[str, list[dict[str, Any]]],
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    node_class: Any = None,
    emptied: Callable[[str, Any], Any] | None = None,
) -> dict[str, str] | None:
    """Return the first upstream branch edge that should prevent execution.

    A node that allows inactive inputs (Merge, a report) runs on the inputs
    that did arrive, so it is stopped only when every connection it has carries
    nothing: with no input at all it would hand on a made-up empty result.
    Only its data inputs count for that, not a setting with a connection. A
    report whose only links are settings, such as its title, is not stopped by
    them: it has what is typed into its fields.
    Any node names a connection that a mute or a bypass emptied, when
    *emptied* finds one, whatever the order of its edges: a branch not
    taken beside it is ordinary control flow and would hide that cause.
    """
    incoming = edge_map.get(node_id, [])
    carries_nothing = [
        edge
        for edge in incoming
        if edge_source(edge) in skipped_nodes
        or edge_source_port(edge) in node_inactive_outputs.get(edge_source(edge), set())
    ]
    if not carries_nothing:
        return None
    named = carries_nothing[0]
    if allows_inactive_inputs(node_class):
        # What it merges are its data inputs. A setting that was given a
        # connection (a strategy, a count) is nothing to run on: a live one
        # does not keep a Merge without data running.
        settings = _parameter_inputs(node_class)
        data = [edge for edge in incoming if edge_target_port(edge) not in settings]
        if not data:
            if made_from_what_arrived(node_class):
                return None
            data = incoming
        empty = [edge for edge in carries_nothing if edge in data]
        if len(empty) < len(data):
            return None
        carries_nothing = empty
        named = empty[0]
    if emptied is not None and len(carries_nothing) > 1:
        named = next((edge for edge in carries_nothing if emptied(edge_source(edge), edge_source_port(edge))), named)
    return {"source_node": edge_source(named), "source_output": edge_source_port(named)}


def _parameter_inputs(node_class: Any) -> set[str]:
    """The inputs of *node_class* that are settings, drawn as a widget, and not data ports."""
    declared = declared_input_types(node_class) or {}
    return {
        str(name)
        for section in ("required", "optional")
        for name, spec in (declared.get(section) or {}).items()
        if is_parameter_spec(spec)
    }


class MissingResult(NamedTuple):
    """A link into a report that brought it nothing.

    *place* is how many values stand before it in the list of its *input*,
    where that gathers one, and *one_place* whether it would have taken exactly
    one place there: a step that hands on a list may have taken several. *step*
    is the title of the step the result is missing from and *why* the reason;
    both are empty when that step ran and gave nothing, or failed. The
    engine says that by itself, and the report only has to keep the place.
    """

    input: str
    place: int
    one_place: bool
    step: str
    why: str
    node_id: str

    def line(self) -> str:
        """How the report names it."""
        return f"{self.step}: {self.why}"

    def note(self) -> str:
        """How the log of the report and the details of the run name it."""
        return f"Made without the result of '{self.node_id}' ({self.step}) for input '{self.input}': {self.why}."


def missing_results(
    registry: Any,
    node_id: str,
    node: dict[str, Any],
    incoming: list[dict[str, Any]],
    node_outputs: dict[str, dict[str, Any]],
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    owner_of: dict[str, str],
    withheld: dict[str, list[str]],
    handed_in: dict[str, Any] | None = None,
) -> list[MissingResult]:
    """The links into a report that bring nothing, in the order of the links; empty for any other node.

    *handed_in* holds what a port of the subgraph around the node gives it by
    input; those values stand first in a list. The dry run asks here too.
    """
    if not made_from_what_arrived(node_class_for(registry, node)):
        return []
    lists = list_input_ports(registry, node)
    before = {name: len(gathered([value])) for name, value in (handed_in or {}).items() if name in lists}
    titles = {edge_source(edge): _title(registry, edge_source(edge), all_nodes) for edge in incoming}
    found: list[MissingResult] = []
    for edge in incoming:
        source, name = edge_source(edge), edge_target_port(edge)
        place = before.get(name, 0)
        if source in skipped_nodes or edge_source_port(edge) in node_inactive_outputs.get(source, set()):
            edge = _behind_a_reroute(edge, all_nodes, edges)
            source = edge_source(edge)
            why = _why_it_is_missing(
                registry, edge, skipped_nodes, node_inactive_outputs, all_nodes, edges, owner_of, withheld
            )
            title = titles.setdefault(source, _title(registry, source, all_nodes))
            if list(titles.values()).count(title) > 1:
                title = f"{title} ({source})"
        else:
            value = edge_value(edge, node_outputs)
            if value is not NO_VALUE:
                before[name] = place + len(gathered([value]))
                continue
            title = why = ""
        found.append(MissingResult(name, place, _is_one_value(registry, edge, all_nodes), title, why, source))
        before[name] = place + 1
    return found


def without_typed_stand_ins(inputs: dict[str, Any], missing: list[MissingResult], node_class: Any, linked: set[str]) -> None:
    """Empty each data input of a report whose links all brought nothing, in *inputs*.

    What is typed into the field below a link is not the result the link stands
    for. A setting, such as the title, does fall back to its field. *linked*
    names the inputs that some link filled.
    """
    settings = _parameter_inputs(node_class)
    for result in missing:
        if result.why and result.input not in settings and result.input not in linked:
            inputs[result.input] = None


def note_missing_in_key(upstream_keys: dict[str, str | None], missing: list[MissingResult]) -> None:
    """Add to the keys a node's own key is made from what it is told about *missing* results.

    So a report with a gap is not taken for the complete one, nor for one whose
    gap has another name, reason or place.
    """
    for number, result in enumerate(missing):
        upstream_keys[f"missing {number}->{result.input}"] = f"{result.place} {result.one_place}\n{result.line()}"


def _title(registry: Any, node_id: str, all_nodes: dict[str, dict[str, Any]]) -> str:
    """What the canvas calls a step."""
    node = all_nodes.get(node_id, {})
    ui = node.get("ui")
    title = ui.get("title") if isinstance(ui, dict) else ""
    return str(title or getattr(node_class_for(registry, node), "DISPLAY_NAME", "") or node.get("type") or node_id)


def _behind_a_reroute(
    edge: dict[str, Any], all_nodes: dict[str, dict[str, Any]], edges: list[dict[str, Any]]
) -> dict[str, Any]:
    """The link a chain of reroutes hands on: a person knows the step at its start, not the point in the line."""
    seen: set[str] = set()
    while True:
        source = edge_source(edge)
        node = all_nodes.get(source, {})
        into = [other for other in edges if edge_target(other) == source]
        if node.get("type") != "reroute" or node_flag(node, "muted") or source in seen or len(into) != 1:
            return edge
        seen.add(source)
        edge = into[0]


def _is_one_value(registry: Any, edge: dict[str, Any], all_nodes: dict[str, dict[str, Any]]) -> bool:
    """Whether the output *edge* starts at is declared as a single value of a known type."""
    node_class = node_class_for(registry, all_nodes.get(edge_source(edge), {}))
    names = list(getattr(node_class, "RETURN_NAMES", ()) or ())
    types = list(getattr(node_class, "RETURN_TYPES", ()) or ())
    port = edge_source_port(edge)
    declared = types[names.index(port)] if port in names and names.index(port) < len(types) else ""
    return isinstance(declared, str) and bool(declared) and declared not in ("ANY", "*") and "LIST" not in declared


def _why_it_is_missing(
    registry: Any,
    edge: dict[str, Any],
    skipped_nodes: set[str],
    node_inactive_outputs: dict[str, set[str]],
    all_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    owner_of: dict[str, str],
    withheld: dict[str, list[str]],
) -> str:
    """Why the link *edge* carries nothing, in the words of the canvas."""
    source, port = edge_source(edge), edge_source_port(edge)
    # Every link of the level: in a body, too, the reason can lie outside. What
    # a body hands back to its control node is no reason why that did not run.
    into: dict[str, list[dict[str, Any]]] = {}
    for link in edges:
        if runner_in({edge_target(link)}, edge_source(link), owner_of) is None:
            into.setdefault(edge_target(link), []).append(link)

    def named(node_id: str) -> str:
        return f'"{_title(registry, node_id, all_nodes)}"'

    cause = emptied_by_mute_or_bypass(
        registry, source, port, into, skipped_nodes, node_inactive_outputs, all_nodes, edges, frozenset(), frozenset(),
        withheld, owner_of,
    )
    if cause is not None and cause.node_id == source:
        return {
            "muted": "muted",
            "bypassed": "bypassed, and it passes nothing on here",
            "inside": "a step inside it is muted or bypassed",
        }[cause.how]
    if cause is not None:
        how = {
            "muted": "is muted",
            "bypassed": "is bypassed and passes nothing on",
            "inside": "holds a step that is muted or bypassed",
        }[cause.how]
        return f"skipped, because {named(cause.node_id)} before it {how}"

    # No mute and no bypass: follow the skips back to the link they began at.
    began, seen = edge, {source}
    while edge_source(began) in skipped_nodes:
        reason = inactive_upstream(
            edge_source(began), into, skipped_nodes, node_inactive_outputs,
            node_class_for(registry, all_nodes.get(edge_source(began), {})),
        )
        if reason is None or reason["source_node"] in seen:
            break
        seen.add(reason["source_node"])
        began = next(
            link for link in into[edge_source(began)]
            if edge_source(link) == reason["source_node"] and edge_source_port(link) == reason["source_output"]
        )
    first = edge_source(began)
    first_class = node_class_for(registry, all_nodes.get(first, {}))
    if leaves_its_body(began, owner_of) and first not in skipped_nodes:
        around = owner_of[first]
        text = f"runs inside {named(around)}, " + (
            "which is muted" if node_flag(all_nodes.get(around, {}), "muted") else "and can only be read there"
        )
    elif executes_loop_body(first_class) or executes_try_catch_branches(first_class):
        text = "gave no result"
    else:
        return "on a branch that was not taken"
    return f"it {text}" if first == source else f"skipped, because {named(first)} before it {text}"


def inactive_output_ports(
    result: dict[str, Any],
    outputs: dict[str, Any],
    node_class: Any,
) -> set[str]:
    """Extract inactive output ports from flow-control and subgraph results."""
    if "subgraph" in result:
        # A subgraph reports the exported ports its inner nodes left empty.
        return {str(port) for port in result.get("inactive_outputs") or ()}
    if not routes_flow(node_class):
        return set()
    raw = result.get("inactive_outputs")
    if raw is not None:
        return {str(port) for port in raw}
    branch_meta = result.get("_branch_meta")
    if isinstance(branch_meta, dict):
        raw = branch_meta.get("inactive_ports")
        if raw is not None:
            return {str(port) for port in raw}
        active_ports = branch_meta.get("active_ports")
        if active_ports is not None:
            return set(outputs) - {str(port) for port in active_ports}
    return {str(port) for port, value in outputs.items() if value is None}


def apply_skip_downstream(
    run_id: str,
    source_node_id: str,
    result: dict[str, Any],
    node_class: Any,
    nodes: dict[str, dict[str, Any]],
    node_results: dict[str, dict[str, Any]],
    skipped_nodes: set[str],
    emit: Callable[[str, dict[str, Any]], None],
) -> set[str]:
    """Mark branch-meta skip_downstream nodes as skipped before they run."""
    skipped = skip_downstream_node_ids(result, node_class, nodes)
    skipped.discard(source_node_id)
    applied: set[str] = set()
    for node_id in sorted(skipped):
        if node_id in node_results:
            continue
        node_results[node_id] = {
            "status": "skipped",
            "reason": "skip_downstream",
            "upstream": {"source_node": source_node_id},
        }
        skipped_nodes.add(node_id)
        applied.add(node_id)
        emit(
            NODE_SKIP,
            {
                "run_id": run_id,
                "node_id": node_id,
                "reason": "skip_downstream",
                "upstream": {"source_node": source_node_id},
            },
        )
    return applied


def skip_downstream_node_ids(
    result: dict[str, Any],
    node_class: Any,
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    """Extract known downstream node IDs from flow-control skip metadata."""
    if not routes_flow(node_class):
        return set()
    raw = result.get("skip_downstream")
    branch_meta = result.get("_branch_meta")
    if raw is None and isinstance(branch_meta, dict):
        raw = branch_meta.get("skip_downstream")
    if raw is None:
        return set()
    if isinstance(raw, str):
        candidates = [raw]
    else:
        try:
            candidates = list(raw)
        except TypeError:
            candidates = [raw]
    return {str(node_id) for node_id in candidates if str(node_id) in nodes}


def bypass_outputs(
    registry: Any,
    node_id: str,
    node: dict[str, Any],
    edge_map: dict[str, list[dict[str, Any]]],
    node_outputs: dict[str, dict[str, Any]],
    resolved_inputs: dict[str, Any],
    input_overrides: dict[str, dict[str, Any]] | None = None,
    edges: list[dict[str, Any]] | None = None,
    *,
    planned: bool = False,
) -> tuple[dict[str, Any], set[str], dict[str, str], str]:
    """Pass a bypassed node's main input through to its outputs.

    Which input goes to which output is the bypass rule of
    :func:`bionodulo.workflow.ui_nodes.bypass_assignment`. Only an input
    fed by an upstream edge or a subgraph port counts as a connection: a
    literal parameter value is never passed on, because a number typed
    into a widget is not a result. Outputs that get nothing are returned
    as inactive, so their consumers skip with ``inactive_branch`` instead
    of receiving a made-up value. With *edges*, that also covers any port
    an edge leaves this node from that the node does not declare: nothing
    can read a bypassed node's output and find it merely missing.

    Returns the outputs that are filled, the ports left inactive,
    ``{output: input}`` for the filled ones, and, when none is filled,
    why (:func:`~bionodulo.workflow.ui_nodes.why_bypass_passes_nothing`).

    Before a run the values are not known yet. With *planned*, every
    incoming edge counts as a connection (the caller has already ruled out
    the ones that carry nothing), and so does every input named in
    *input_overrides*, whatever value it holds there. A filled output
    holds the planned value, or ``None`` when there is none.
    """
    node_class = node_class_for(registry, node)
    ports = bypass_ports(node, node_class, declared_input_types(node_class))

    fed_ports: set[str] = set()
    for edge in edge_map.get(node_id, []):
        if planned or edge_value(edge, node_outputs) is not NO_VALUE:
            fed_ports.add(edge_target_port(edge))
    fed_ports.update((input_overrides or {}).get(node_id, {}))

    connected = [name for name in fed_ports if planned or resolved_inputs.get(name) is not None]
    passed = bypass_assignment(ports, connected)
    outputs = {port: resolved_inputs.get(source) for port, source in passed.items()}
    inactive = {port for port, _types in ports.outputs if port not in outputs}
    inactive.update(
        edge_source_port(edge)
        for edge in edges or ()
        if edge_source(edge) == node_id and edge_source_port(edge) not in outputs
    )
    return outputs, inactive, passed, "" if passed else why_bypass_passes_nothing(ports, connected)


def bypass_node(
    registry: Any,
    emit: Callable[[str, dict[str, Any]], None],
    run_id: str,
    node_id: str,
    node: dict[str, Any],
    edge_map: dict[str, list[dict[str, Any]]],
    node_outputs: dict[str, dict[str, Any]],
    resolved_inputs: dict[str, Any],
    input_overrides: dict[str, dict[str, Any]] | None,
    edges: list[dict[str, Any]],
    inactive_outputs: dict[str, set[str]],
    **scope: Any,
) -> dict[str, Any]:
    """Bypass a node in the outer graph or in a body and return its result.

    The result holds what the node passes on (``outputs``) and, under
    ``passed``, the input each filled output carries. The ``node_bypass``
    event carries the same map and names the outputs left empty, which are
    added to *inactive_outputs*; when nothing was passed it says why under
    ``why_nothing_passed``. *scope* tags the event of a body node.
    """
    outputs, inactive, passed, why = bypass_outputs(
        registry,
        node_id, node, edge_map, node_outputs, resolved_inputs, input_overrides, edges
    )
    event: dict[str, Any] = {"run_id": run_id, "node_id": node_id, "outputs": outputs, "passed": passed, **scope}
    if inactive:
        inactive_outputs[node_id] = inactive
        event["inactive_outputs"] = sorted(inactive)
    if why:
        event["why_nothing_passed"] = why
    emit(NODE_BYPASS, event)
    return {"status": "bypassed", "outputs": outputs, "passed": passed}
