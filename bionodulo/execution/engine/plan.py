"""The graph a run executes: which nodes, in which order, and which of them a control node runs itself."""

from __future__ import annotations

import gzip
import json
from collections import deque
from pathlib import Path
from typing import Any

from bionodulo.execution.engine.node_policy import declared_hidden_inputs, node_class_for
from bionodulo.workflow.control_flow import executes_loop_body, executes_try_catch_branches
from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port


def order_control_nodes_after_body_providers(
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    loop_bodies: dict[str, set[str]],
    try_catch_regions: dict[str, dict[str, set[str]]],
    upstream_of: dict[str, list[str]],
    downstream_of: dict[str, list[str]],
) -> None:
    """Add an ordering edge from every outer provider of a body node to the body's control node."""
    internal_owner: dict[str, str] = {}
    for owner, body_node_ids in loop_bodies.items():
        for body_node_id in body_node_ids:
            internal_owner.setdefault(body_node_id, owner)
    for owner, branches in try_catch_regions.items():
        for body_node_id in branches.get("try", set()) | branches.get("catch", set()):
            internal_owner.setdefault(body_node_id, owner)
    for edge in edges:
        src = edge_source(edge)
        owner = internal_owner.get(edge_target(edge))
        if owner is None or src == owner or src not in nodes or owner not in nodes:
            continue
        upstream_of[owner].append(src)
        downstream_of[src].append(owner)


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


def find_loop_body(
    registry: Any,
    loop_node_id: str,
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    body: set[str] = set()
    queue: deque[str] = deque()
    for edge in edges:
        if edge_source(edge) != loop_node_id:
            continue
        if edge_source_port(edge) != "iteration":
            continue
        target = edge_target(edge)
        if target in nodes and target != loop_node_id:
            body.add(target)
            queue.append(target)

    while queue:
        current = queue.popleft()
        # Nested loop nodes own their own bodies; stop the outer body at
        # the nested node so its feedback edges stay out of this graph.
        if current != loop_node_id and executes_loop_body(node_class_for(registry, nodes.get(current, {}))):
            continue
        for edge in edges:
            if edge_source(edge) != current:
                continue
            next_node = edge_target(edge)
            if next_node == loop_node_id or next_node not in nodes or next_node in body:
                continue
            body.add(next_node)
            queue.append(next_node)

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

    required = set(target_nodes)
    queue = deque(target_nodes)
    while queue:
        current = queue.popleft()
        for upstream in upstream_of.get(current, []):
            if upstream in required:
                continue
            required.add(upstream)
            queue.append(upstream)
    return required


def downstream_closure(
    start_node: str,
    nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> set[str]:
    """Return start node plus all executable downstream dependents."""
    downstream_of: dict[str, list[str]] = {nid: [] for nid in nodes}
    for edge in edges:
        src = edge_source(edge)
        tgt = edge_target(edge)
        if src in nodes and tgt in nodes:
            downstream_of[src].append(tgt)

    reachable = {start_node}
    queue = deque([start_node])
    while queue:
        current = queue.popleft()
        for downstream in downstream_of.get(current, []):
            if downstream in reachable:
                continue
            reachable.add(downstream)
            queue.append(downstream)
    return reachable


def restrict_graph_for_resume(
    *,
    resume_node_id: str,
    nodes: dict[str, dict[str, Any]],
    outer_edges: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the executable downstream subgraph for checkpoint resume."""
    if resume_node_id not in nodes:
        raise ValueError(f"Resume checkpoint node '{resume_node_id}' is not executable in this workflow")

    resume_nodes = downstream_closure(resume_node_id, nodes, outer_edges)
    restricted_nodes = {
        node_id: node
        for node_id, node in nodes.items()
        if node_id in resume_nodes
    }
    restricted_edges = [
        edge
        for edge in outer_edges
        if edge_source(edge) in restricted_nodes
        and edge_target(edge) in restricted_nodes
        and edge_target(edge) != resume_node_id
    ]

    upstream_of: dict[str, list[str]] = {nid: [] for nid in restricted_nodes}
    downstream_of: dict[str, list[str]] = {nid: [] for nid in restricted_nodes}
    edge_map: dict[str, list[dict[str, Any]]] = {nid: [] for nid in restricted_nodes}

    for edge in restricted_edges:
        src = edge_source(edge)
        tgt = edge_target(edge)
        upstream_of[tgt].append(src)
        downstream_of[src].append(tgt)
        edge_map[tgt].append(edge)

    execution_order = topological_sort(restricted_nodes, upstream_of, downstream_of)
    return {
        "nodes": restricted_nodes,
        "outer_edges": restricted_edges,
        "edge_map": edge_map,
        "upstream_of": upstream_of,
        "downstream_of": downstream_of,
        "execution_order": execution_order,
    }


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
            "try": find_try_catch_branch(node_id, "try", "_try_result", edges, nodes),
            "catch": find_try_catch_branch(node_id, "catch", "_catch_result", edges, nodes),
        }
    return regions


def find_try_catch_branch(
    control_node_id: str,
    branch_port: str,
    return_port: str,
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    reachable: set[str] = set()
    queue: deque[str] = deque()
    for edge in edges:
        if edge_source(edge) != control_node_id or edge_source_port(edge) != branch_port:
            continue
        target = edge_target(edge)
        if target in nodes and target != control_node_id:
            reachable.add(target)
            queue.append(target)

    while queue:
        current = queue.popleft()
        for edge in edges:
            if edge_source(edge) != current:
                continue
            next_node = edge_target(edge)
            if next_node == control_node_id or next_node not in nodes or next_node in reachable:
                continue
            reachable.add(next_node)
            queue.append(next_node)

    return_sources = {
        edge_source(edge)
        for edge in edges
        if edge_target(edge) == control_node_id
        and edge_target_port(edge) == return_port
        and edge_source(edge) in reachable
    }
    if not return_sources:
        return reachable

    reverse_edges: dict[str, list[str]] = {node_id: [] for node_id in reachable}
    for edge in edges:
        source = edge_source(edge)
        target = edge_target(edge)
        if source in reachable and target in reachable:
            reverse_edges.setdefault(target, []).append(source)

    branch: set[str] = set(return_sources)
    queue = deque(return_sources)
    while queue:
        current = queue.popleft()
        for upstream in reverse_edges.get(current, []):
            if upstream in branch:
                continue
            branch.add(upstream)
            queue.append(upstream)
    return branch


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


def loop_body_order(
    body_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> list[str]:
    upstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    downstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    for edge in edges:
        source = edge_source(edge)
        target = edge_target(edge)
        if source in body_nodes and target in body_nodes:
            upstream_of[target].append(source)
            downstream_of[source].append(target)
    return topological_sort(body_nodes, upstream_of, downstream_of)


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


def try_catch_branch_order(
    body_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
) -> list[str]:
    upstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    downstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    for edge in edges:
        source = edge_source(edge)
        target = edge_target(edge)
        if source in body_nodes and target in body_nodes:
            upstream_of[target].append(source)
            downstream_of[source].append(target)
    return topological_sort(body_nodes, upstream_of, downstream_of)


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
