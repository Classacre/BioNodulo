"""The graph a run executes: which nodes, in which order, and which of them a control node runs itself.

:func:`build_execution_plan` is the one place a workflow is turned into that
graph. The run and its no-execute preview both consume the
:class:`ExecutionPlan` it returns, so they cannot disagree about which nodes
run or in which order.
"""

from __future__ import annotations

import gzip
import json
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.execution.engine.inputs import resolve_workflow_parameters
from bionodulo.execution.engine.node_policy import coerce_node_id_set, declared_hidden_inputs, node_class_for
from bionodulo.workflow.control_flow import (
    LOOP_BODY_PORTS,
    TRY_CATCH_PORTS,
    executes_loop_body,
    executes_try_catch_branches,
)
from bionodulo.workflow.graph import (
    EdgeRef,
    cycle_nodes,
    edge_source,
    edge_source_port,
    edge_target,
    edge_target_port,
    reachable,
    topological_order,
)
from bionodulo.workflow.ui_nodes import is_ui_only

if TYPE_CHECKING:
    from bionodulo.execution.engine.env_prefix import WorkflowEnv


class PlanError(ValueError):
    """A workflow that cannot be planned.

    The text is what the caller is told; *announce* is what the run's
    ``error`` event says when that differs.
    """

    def __init__(self, message: str, announce: str | None = None) -> None:
        super().__init__(message)
        self.announce = announce or message


@dataclass(frozen=True)
class ResumeState:
    """The checkpoint a run restarts from. Its node is restored from *outputs*, not run."""

    checkpoint: dict[str, Any]
    node_id: str
    outputs: dict[str, Any]


@dataclass
class ExecutionPlan:
    """What a run executes.

    *all_nodes* and *edges* are the selected part of the workflow, body nodes
    included: the control nodes and the skip rules read them. *nodes*,
    *edge_map*, *upstream_of*, *downstream_of* and *order* describe the outer
    graph, the nodes the scheduler runs itself. *upstream_of* and
    *downstream_of* also hold the ordering links that make a control node
    wait for the outer providers of its body, which *edge_map* does not: no
    value travels along those.

    *owner_of* names, for every node a control node runs itself, that control
    node. What such a node hands on exists only inside its control node's
    body: *inner_outputs* lists the outputs something outside that body is
    connected to, which carry nothing there. *reads_from* is every node's
    direct providers anywhere in the workflow, without the links a body hands
    its result back on; the retry policy of a body node is found along it.

    *workflow_env* is the environment of the run, decided once. A nested
    level (a subgraph's inner run) builds its own plan and so its own value.
    """

    workflow_parameters: dict[str, Any]
    target_nodes: set[str]
    all_nodes: dict[str, dict[str, Any]]
    edges: list[dict[str, Any]]
    nodes: dict[str, dict[str, Any]]
    edge_map: dict[str, list[dict[str, Any]]]
    upstream_of: dict[str, list[str]]
    downstream_of: dict[str, list[str]]
    order: list[str]
    loop_bodies: dict[str, set[str]]
    try_catch_regions: dict[str, dict[str, set[str]]]
    owner_of: dict[str, str]
    inner_outputs: dict[str, set[str]]
    reads_from: dict[str, list[str]]
    resume: ResumeState | None = None
    workflow_env: WorkflowEnv | None = None


def workflow_nodes(workflow: dict[str, Any]) -> list[Any]:
    """The workflow's nodes as a list, whether they are stored as a list or keyed by id."""
    raw = workflow.get("nodes", [])
    if not isinstance(raw, dict):
        return list(raw or [])
    listed: list[Any] = []
    for node_id, node in raw.items():
        if isinstance(node, dict):
            node_data = dict(node)
        elif hasattr(node, "model_dump"):
            node_data = node.model_dump()
        else:
            node_data = dict(getattr(node, "__dict__", {}))
        node_data.setdefault("id", str(node_id))
        listed.append(node_data)
    return listed


def nodes_for_semantic_check(workflow: dict[str, Any], options: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The nodes the semantic check reads, by id.

    The check is told about notes and frames as well, and about every node
    when a target is not one of them: an unknown target is refused by the
    plan, with its own message.
    """
    raw = workflow.get("nodes", [])
    if isinstance(raw, dict):
        nodes = {str(key): {**value, "id": str(key)} for key, value in raw.items() if isinstance(value, dict)}
    else:
        nodes = {str(node["id"]): node for node in raw if isinstance(node, dict) and "id" in node}
    targets = coerce_node_id_set(options.get("target_nodes"))
    if targets and targets <= set(nodes):
        selected = upstream_closure(targets, nodes, workflow.get("edges", []))
        nodes = {key: value for key, value in nodes.items() if key in selected}
    return nodes


def build_execution_plan(
    workflow: dict[str, Any],
    options: dict[str, Any] | None,
    registry: Any,
    *,
    resolve_env: Callable[[], WorkflowEnv] | None = None,
) -> ExecutionPlan:
    """Plan a run of *workflow*, or raise :class:`PlanError`.

    Notes and frames are left out, a run of target nodes keeps the targets
    and what they read from, and the nodes a loop or try/catch node runs
    itself are taken out of the outer graph. *resolve_env* decides the run's
    environment; it may raise ``ValueError`` for a declaration it cannot read.
    """
    options = options or {}
    try:
        workflow_parameters = resolve_workflow_parameters(
            workflow.get("parameters", []),
            options.get("parameters", {}),
        )
    except ValueError as exc:
        raise PlanError(str(exc)) from exc
    workflow_env: WorkflowEnv | None = None
    if resolve_env is not None:
        try:
            workflow_env = resolve_env()
        except ValueError as exc:
            raise PlanError(f"Invalid environment declaration: {exc}") from exc

    listed = workflow_nodes(workflow)
    all_nodes: dict[str, dict[str, Any]] = {
        str(node["id"]): node
        for node in listed
        if isinstance(node, dict) and node.get("id") is not None and not is_ui_only(node.get("type"))
    }
    edges: list[dict[str, Any]] = list(workflow.get("edges", []) or [])
    target_nodes = coerce_node_id_set(options.get("target_nodes"))
    if target_nodes:
        known = {str(node["id"]) for node in listed if isinstance(node, dict) and node.get("id") is not None}
        unknown = sorted(target_nodes - known)
        if unknown:
            raise PlanError(f"Unknown target node(s): {', '.join(unknown)}")
        executable_targets = target_nodes & set(all_nodes)
        if executable_targets:
            required = upstream_closure(executable_targets, all_nodes, edges)
            all_nodes = {node_id: node for node_id, node in all_nodes.items() if node_id in required}
            edges = [edge for edge in edges if edge_source(edge) in all_nodes and edge_target(edge) in all_nodes]
        else:
            all_nodes = {}
            edges = []

    loop_bodies = find_loop_bodies(registry, all_nodes, edges)
    try_catch_regions = find_try_catch_regions(registry, all_nodes, edges)
    owner_of = _body_owners(loop_bodies, try_catch_regions)
    leaving = [edge for edge in edges if leaves_its_body(edge, owner_of)]
    # A provider a loop pulled into its body (a constant, a state reader)
    # depends on nothing the loop hands out, so a node outside the body may
    # read it as well: it then also runs once in the outer graph.
    behind_the_loop = {
        owner: body_walk(registry, owner, LOOP_BODY_PORTS, edges, all_nodes)
        for owner in {owner_of[edge_source(edge)] for edge in leaving}
        if owner in loop_bodies
    }
    shared = {
        edge_source(edge)
        for edge in leaving
        if edge_source(edge) not in behind_the_loop.get(owner_of[edge_source(edge)], all_nodes)
    }
    nodes = {node_id: node for node_id, node in all_nodes.items() if node_id not in owner_of or node_id in shared}
    outer_edges = [edge for edge in edges if edge_source(edge) in nodes and edge_target(edge) in nodes]
    waits = control_ordering_links(nodes, edges, owner_of)
    inner_outputs: dict[str, set[str]] = {}
    for edge in leaving:
        if edge_source(edge) not in shared:
            inner_outputs.setdefault(edge_source(edge), set()).add(edge_source_port(edge))

    resume: ResumeState | None = None
    checkpoint = options.get("resume_checkpoint")
    if checkpoint:
        try:
            if not isinstance(checkpoint, dict):
                raise ValueError("resume_checkpoint must be an object")
            resume = ResumeState(
                checkpoint=checkpoint,
                node_id=str(checkpoint.get("node_id", "") or ""),
                outputs=resume_checkpoint_outputs(checkpoint),
            )
            nodes, outer_edges, waits = _restrict_for_resume(resume.node_id, nodes, outer_edges, waits)
        except ValueError as exc:
            raise PlanError(str(exc)) from exc

    upstream_of: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    downstream_of: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    edge_map: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in nodes}
    for edge in outer_edges:
        source, target = edge_source(edge), edge_target(edge)
        upstream_of[target].append(source)
        downstream_of[source].append(target)
        edge_map[target].append(edge)
    for source, control_node in waits:
        upstream_of[control_node].append(source)
        downstream_of[source].append(control_node)
    # A connection out of a body carries nothing outside it. The node it goes
    # into is told so like for any other empty connection, so the link is one
    # of its inputs here although no value and no ordering comes with it.
    for edge in leaving:
        target = edge_target(edge)
        if edge_source(edge) in inner_outputs and target in edge_map and (resume is None or target != resume.node_id):
            edge_map[target].append(edge)
    reads_from: dict[str, list[str]] = {}
    for edge in edges:
        if owner_of.get(edge_source(edge)) != edge_target(edge):
            reads_from.setdefault(edge_target(edge), []).append(edge_source(edge))

    ordering = [*outer_edges, *(EdgeRef(source, None, control_node, None) for source, control_node in waits)]
    held_back = cycle_nodes(nodes, ordering)
    if held_back:
        message = f"Cycle detected involving nodes: {held_back}"
        raise PlanError(message, announce=f"Cycle detected: {message}")

    return ExecutionPlan(
        workflow_parameters=workflow_parameters,
        target_nodes=target_nodes,
        all_nodes=all_nodes,
        edges=edges,
        nodes=nodes,
        edge_map=edge_map,
        upstream_of=upstream_of,
        downstream_of=downstream_of,
        order=topological_order(nodes, ordering),
        loop_bodies=loop_bodies,
        try_catch_regions=try_catch_regions,
        owner_of=owner_of,
        inner_outputs=inner_outputs,
        reads_from=reads_from,
        resume=resume,
        workflow_env=workflow_env,
    )


def _body_owners(
    loop_bodies: dict[str, set[str]],
    try_catch_regions: dict[str, dict[str, set[str]]],
) -> dict[str, str]:
    """body node id -> the control node that runs it (the first one found, for a node two of them reach)."""
    owner_of: dict[str, str] = {}
    for owner, body_node_ids in loop_bodies.items():
        for body_node_id in body_node_ids:
            owner_of.setdefault(body_node_id, owner)
    for owner, branches in try_catch_regions.items():
        for body_node_id in branches.get("try", set()) | branches.get("catch", set()):
            owner_of.setdefault(body_node_id, owner)
    return owner_of


def leaves_its_body(edge: Any, owner_of: dict[str, str]) -> bool:
    """Whether *edge* starts at a body node and ends outside the body that node runs in.

    The link back into the control node is how the body hands on its result,
    and a body nested deeper inside reads the bodies around it: neither
    leaves.
    """
    owner = owner_of.get(edge_source(edge))
    target = edge_target(edge)
    if owner is None or target == owner:
        return False
    seen: set[str] = set()
    while target in owner_of and target not in seen:
        seen.add(target)
        target = owner_of[target]
        if target == owner:
            return False
    return True


def control_ordering_links(
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    owner_of: dict[str, str],
) -> list[tuple[str, str]]:
    """``(provider, control node)`` for every outer node a body node of that control node reads from.

    A control node resolves the inputs of its body nodes from the outputs of
    the outer graph while it runs. The edge from such a provider into the
    body is not an edge of the outer graph, so without these links nothing
    makes the control node wait for the provider, and the body can read an
    output that has not landed yet. A provider a loop pulls into its body is
    not an outer node and gets no link.
    """
    links: list[tuple[str, str]] = []
    for edge in edges:
        source = edge_source(edge)
        owner = owner_of.get(edge_target(edge))
        if owner is None or source == owner or source not in nodes or owner not in nodes:
            continue
        links.append((source, owner))
    return links


def _restrict_for_resume(
    resume_node_id: str,
    nodes: dict[str, dict[str, Any]],
    outer_edges: list[dict[str, Any]],
    waits: list[tuple[str, str]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    """Keep what a run resumed at *resume_node_id* executes.

    That is the resumed node, everything that depends on it, and every node
    those read from that is not behind the resumed node: such a provider is
    planned again, and replays from the cache when it completed before.
    Dropping it instead would leave its consumer without the connected input.
    The resumed node is restored from its checkpoint, so its own inputs are
    not planned. A control node depends on the providers of its body
    (*waits*) like on any other input.
    """
    if resume_node_id not in nodes:
        raise ValueError(f"Resume checkpoint node '{resume_node_id}' is not executable in this workflow")

    reads: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    feeds: dict[str, list[str]] = {node_id: [] for node_id in nodes}
    for source, target in [*((edge_source(edge), edge_target(edge)) for edge in outer_edges), *waits]:
        reads[target].append(source)
        feeds[source].append(target)

    rerun = reachable({resume_node_id}, feeds)
    providers = {source for node_id in rerun - {resume_node_id} for source in reads[node_id]} - rerun
    kept = rerun | reachable(providers, reads)
    return (
        {node_id: node for node_id, node in nodes.items() if node_id in kept},
        [
            edge
            for edge in outer_edges
            if edge_source(edge) in kept and edge_target(edge) in kept and edge_target(edge) != resume_node_id
        ],
        [
            (source, target)
            for source, target in waits
            if source in kept and target in kept and target != resume_node_id
        ],
    )


def find_loop_bodies(
    registry: Any,
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> dict[str, set[str]]:
    bodies: dict[str, set[str]] = {}
    for node_id, node in nodes.items():
        if executes_loop_body(node_class_for(registry, node)):
            bodies[node_id] = find_loop_body(registry, node_id, edges, nodes)
    return bodies


def body_walk(
    registry: Any,
    control_node_id: str,
    body_ports: tuple[str, ...],
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    """The nodes downstream of the *body_ports* of a control node.

    The walk never enters the control node itself, so a link back into it
    does not pull it into its own body. It passes a loop or try/catch node
    nested in the body by that node's ordinary outputs only: what follows
    the ports that start the nested node's own body belongs to the nested
    node, which runs it itself.
    """
    own_ports: dict[str, tuple[str, ...]] = {}
    for node_id, node in nodes.items():
        node_class = node_class_for(registry, node)
        if executes_loop_body(node_class):
            own_ports[node_id] = LOOP_BODY_PORTS
        elif executes_try_catch_branches(node_class):
            own_ports[node_id] = TRY_CATCH_PORTS
    first: list[str] = []
    feeds: dict[str, list[str]] = {}
    for edge in edges:
        source, target = edge_source(edge), edge_target(edge)
        if target not in nodes or target == control_node_id:
            continue
        port = edge_source_port(edge)
        if source == control_node_id:
            if port in body_ports:
                first.append(target)
        elif port not in own_ports.get(source, ()):
            feeds.setdefault(source, []).append(target)
    return reachable(first, feeds)


def find_loop_body(
    registry: Any,
    loop_node_id: str,
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    body = body_walk(registry, loop_node_id, LOOP_BODY_PORTS, edges, nodes)

    # State providers: nodes that declare the hidden ``_loop_state`` input
    # (e.g. read-only counter_accumulator readers) but sit upstream of the
    # body's ``iteration`` frontier. Evaluated once outside, they can never
    # see the accumulator the body writes, so loop-carried state — best
    # candidate, policy — silently resets to the initial value every
    # iteration. Pull them into the body so they re-run per iteration with
    # the live loop state injected.
    # Pure sources (no incoming edges, e.g. constants) feeding body inputs
    # join too: without them, their edges vanish in body context and the
    # input silently falls back to another provider (the foreach item).
    for edge in edges:
        provider = edge_source(edge)
        consumer = edge_target(edge)
        if provider in body or provider == loop_node_id or consumer not in body:
            continue
        if provider not in nodes or executes_loop_body(node_class_for(registry, nodes.get(provider, {}))):
            continue
        declares_state = "_loop_state" in declared_hidden_inputs(
            node_class_for(registry, nodes.get(provider, {}))
        )
        is_pure_source = not any(edge_target(other) == provider for other in edges)
        if not (declares_state or is_pure_source):
            continue
        # Providers that consume the loop's iteration output or any body
        # output (e.g. a merge node feeding the loop's value input) would
        # add a feedback edge inside the body and break its topological
        # order.
        consumes_from_loop = any(
            edge_target(other) == provider
            and (edge_source(other) == loop_node_id or edge_source(other) in body)
            for other in edges
        )
        if consumes_from_loop:
            continue
        body.add(provider)
    return body


def upstream_closure(
    target_nodes: set[str],
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> set[str]:
    """Return target nodes plus all executable upstream dependencies."""
    upstream_of: dict[str, list[str]] = {nid: [] for nid in nodes}
    for edge in edges:
        src = edge_source(edge)
        tgt = edge_target(edge)
        if src in nodes and tgt in nodes:
            upstream_of[tgt].append(src)
    return reachable(target_nodes, upstream_of)


def load_checkpoint_payload(checkpoint_entry: dict[str, Any]) -> dict[str, Any]:
    checkpoint_path = Path(str(checkpoint_entry.get("checkpoint_path", ""))).expanduser()
    if not checkpoint_path.is_file():
        raise ValueError(f"Resume checkpoint artifact was not found: {checkpoint_path}")

    try:
        if checkpoint_path.suffix == ".gz" or bool(checkpoint_entry.get("compressed")):
            raw_text = gzip.decompress(checkpoint_path.read_bytes()).decode("utf-8")
        else:
            raw_text = checkpoint_path.read_text(encoding="utf-8")
        payload = json.loads(raw_text)
    except (OSError, gzip.BadGzipFile, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Resume checkpoint artifact is unreadable: {checkpoint_path}") from exc
    if not isinstance(payload, dict):
        raise ValueError("Resume checkpoint artifact must contain a JSON object")
    if "data" not in payload:
        raise ValueError("Resume checkpoint artifact is missing data")
    return payload


def resume_checkpoint_outputs(checkpoint_entry: dict[str, Any]) -> dict[str, Any]:
    payload = load_checkpoint_payload(checkpoint_entry)
    normalized_entry = dict(checkpoint_entry)
    normalized_entry["checkpoint_path"] = str(Path(str(normalized_entry.get("checkpoint_path", ""))).expanduser())
    return {
        "passthrough": payload["data"],
        "checkpoint_file": normalized_entry["checkpoint_path"],
        "checkpoint_info": json.dumps(normalized_entry, sort_keys=True, default=str),
    }


def find_try_catch_regions(
    registry: Any,
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> dict[str, dict[str, set[str]]]:
    regions: dict[str, dict[str, set[str]]] = {}
    for node_id, node in nodes.items():
        if not executes_try_catch_branches(node_class_for(registry, node)):
            continue
        regions[node_id] = {
            "try": find_try_catch_branch(registry, node_id, "try", "_try_result", edges, nodes),
            "catch": find_try_catch_branch(registry, node_id, "catch", "_catch_result", edges, nodes),
        }
    return regions


def find_try_catch_branch(
    registry: Any,
    control_node_id: str,
    branch_port: str,
    return_port: str,
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    """The nodes of one branch of a try/catch node.

    Everything downstream of the branch port, or, when the branch hands a
    result back, only what that result is made from. The body of a loop or
    try/catch node nested in the branch is not part of it.
    """
    downstream = body_walk(registry, control_node_id, (branch_port,), edges, nodes)
    return_sources = {
        edge_source(edge)
        for edge in edges
        if edge_target(edge) == control_node_id
        and edge_target_port(edge) == return_port
        and edge_source(edge) in downstream
    }
    if not return_sources:
        return downstream

    made_from: dict[str, list[str]] = {}
    for edge in edges:
        source = edge_source(edge)
        target = edge_target(edge)
        if source in downstream and target in downstream:
            made_from.setdefault(target, []).append(source)
    return reachable(return_sources, made_from)


def loop_body_edge_map(
    body_node_ids: set[str],
    edges: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Return every edge into each body node.

    That includes an edge from a node outside the body: the body node
    reads that provider's output of the enclosing scope, and is skipped
    when the provider carries nothing. Leaving such an edge out made the
    body node run on its own default instead of the connected data.
    """
    edge_map: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in body_node_ids}
    for edge in edges:
        target = edge_target(edge)
        if target in body_node_ids:
            edge_map[target].append(edge)
    return edge_map


def body_nodes_in_workflow_order(
    body_node_ids: set[str],
    all_nodes: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Return a body's nodes in the order of the workflow's node list.

    The body is found as a set. Its iteration order changes with Python's
    hash seed, that is from one server start to the next, and the order of
    this mapping decides which of two independent body nodes runs first
    and which one is the last. Taking it from the workflow makes a run
    repeat.
    """
    return {node_id: node for node_id, node in all_nodes.items() if node_id in body_node_ids}


def body_sinks(body_order: list[str], edges: list[dict[str, Any]]) -> list[str]:
    """Return, in body order, the body nodes that no other body node reads."""
    body = set(body_order)
    read = {
        edge_source(edge)
        for edge in edges
        if edge_source(edge) in body and edge_target(edge) in body and edge_target(edge) != edge_source(edge)
    }
    return [node_id for node_id in body_order if node_id not in read]


def body_order(
    body_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> list[str]:
    """The order a body's nodes run in, or ValueError when they form a cycle."""
    upstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    downstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    for edge in edges:
        source = edge_source(edge)
        target = edge_target(edge)
        if source in body_nodes and target in body_nodes:
            upstream_of[target].append(source)
            downstream_of[source].append(target)
    return topological_sort(body_nodes, upstream_of, downstream_of)


def body_result_source(order: list[str], edges: list[dict[str, Any]]) -> str | None:
    """The body node whose output is the body's result when no link names one.

    The last of the body's sinks in the order the body runs, so it follows
    from the graph alone: muting or bypassing a step never makes another
    step's output the result. ``None`` for a body without nodes.
    """
    sinks = body_sinks(order, edges)
    return sinks[-1] if sinks else None


def try_catch_branch_edge_map(
    control_node_id: str,
    branch_port: str,
    body_node_ids: set[str],
    edges: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    edge_map: dict[str, list[dict[str, Any]]] = {node_id: [] for node_id in body_node_ids}
    for edge in edges:
        target = edge_target(edge)
        if target not in body_node_ids:
            continue
        source = edge_source(edge)
        if source == control_node_id:
            if edge_source_port(edge) == branch_port:
                edge_map[target].append(edge)
            continue
        edge_map[target].append(edge)
    return edge_map


def topological_sort(
    nodes: dict[str, dict[str, Any]],
    upstream_of: dict[str, list[str]],
    downstream_of: dict[str, list[str]],
) -> list[str]:
    """Return node IDs in topological order (Kahn's algorithm)."""
    in_degree = {nid: len(upstream_of[nid]) for nid in nodes}
    queue = deque(nid for nid, deg in in_degree.items() if deg == 0)
    order: list[str] = []

    while queue:
        nid = queue.popleft()
        order.append(nid)
        for downstream in downstream_of.get(nid, []):
            in_degree[downstream] -= 1
            if in_degree[downstream] == 0:
                queue.append(downstream)

    if len(order) != len(nodes):
        remaining = [nid for nid in nodes if nid not in order]
        raise ValueError(f"Cycle detected involving nodes: {remaining}")

    return order
