"""The graph a run executes: which nodes, in which order, and which of them a control node runs itself.

:func:`build_execution_plan` is the one place a workflow is turned into that
graph. The run and its no-execute preview both consume the
:class:`ExecutionPlan` it returns, so they cannot disagree about which nodes
run or in which order. Which nodes a loop or try/catch node runs itself is
found in :mod:`bionodulo.workflow.control_flow`, where validation reads it
too; this module finds no body by itself.
"""

from __future__ import annotations

import gzip
import json
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bionodulo.execution.engine.inputs import list_input_ports, resolve_workflow_parameters
from bionodulo.execution.engine.made_from import HandedOn, digest
from bionodulo.execution.engine.node_policy import coerce_node_id_set, declared_hidden_inputs, node_class_for
from bionodulo.workflow import control_flow
from bionodulo.workflow.control_flow import (
    ControlBodies,
    body_ordering_links,
    control_bodies,
    leaves_its_body,
    meeting_step_text,
    own_result_text,
)
from bionodulo.workflow.graph import (
    EdgeRef,
    cycle_nodes,
    edge_source,
    edge_source_port,
    edge_target,
    listed_edges,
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
    """The checkpoint a run restarts from. Its node is restored from *outputs*, not run.

    *record* is what the checkpoint says it was made from (see
    :mod:`~bionodulo.execution.engine.resume_check`), empty for one that says
    nothing, and *hands_on* the key its outputs have for the nodes behind it.
    """

    checkpoint: dict[str, Any]
    node_id: str
    outputs: dict[str, Any]
    record: dict[str, Any]
    hands_on: HandedOn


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
    level (a subgraph's inner run) builds its own plan and is handed the
    same value.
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
        selected = upstream_closure(targets, nodes, listed_edges(workflow))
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
    itself are taken out of the outer graph. A step that reads the results of
    the loop or try/catch node it runs in is refused: they exist only after
    that node has ended.
    *resolve_env* decides the run's environment; it may raise ``ValueError``
    for a declaration it cannot read.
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

    control = _control_bodies(registry, all_nodes, edges)
    # Control nodes that each sit in the other's body have no node that
    # starts them: without this the run would end "completed" with none of
    # them run.
    if control.circled:
        message = f"Cycle detected involving nodes: {[node_id for node_id in all_nodes if node_id in control.circled]}"
        raise PlanError(message, announce=f"Cycle detected: {message}")
    refused = [
        *(own_result_text(read, control) for read in control.own_results),
        *(meeting_step_text(meeting) for meeting in control.meeting_steps),
    ]
    if refused:
        raise PlanError("; ".join(refused))
    owner_of = control.owner_of
    _refuse_unordered_nested_bodies(control, all_nodes, edges)
    nodes = {node_id: node for node_id, node in all_nodes.items() if node_id in control.outer}
    outer_edges = [edge for edge in edges if edge_source(edge) in nodes and edge_target(edge) in nodes]
    waits = control.waits
    leaving = [edge for edge in edges if leaves_its_body(edge, owner_of)]
    inner_outputs: dict[str, set[str]] = {}
    for edge in leaving:
        # A provider a loop pulled into its body may run in the outer graph
        # as well, and there it hands its outputs on like any outer node.
        if edge_source(edge) not in nodes:
            inner_outputs.setdefault(edge_source(edge), set()).add(edge_source_port(edge))

    resume: ResumeState | None = None
    checkpoint = options.get("resume_checkpoint")
    if checkpoint:
        try:
            if not isinstance(checkpoint, dict):
                raise ValueError("resume_checkpoint must be an object")
            _refuse_foreign_checkpoint(registry, checkpoint, nodes)
            resume = _resume_state(checkpoint)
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
        loop_bodies=control.loop_bodies,
        try_catch_regions=control.branches,
        owner_of=owner_of,
        inner_outputs=inner_outputs,
        reads_from=reads_from,
        resume=resume,
        workflow_env=workflow_env,
    )


def _class_readers(
    registry: Any, nodes: dict[str, dict[str, Any]]
) -> tuple[Callable[[str], Any], Callable[[str], bool]]:
    """How the body discovery asks about a node of *nodes*: its class, and whether that class reads a loop's state."""

    def node_class(node_id: str) -> Any:
        return node_class_for(registry, nodes[node_id])

    def reads_loop_state(node_id: str) -> bool:
        return "_loop_state" in declared_hidden_inputs(node_class(node_id))

    return node_class, reads_loop_state


def _control_bodies(registry: Any, nodes: dict[str, dict[str, Any]], edges: list[dict[str, Any]]) -> ControlBodies:
    """What the loop and try/catch nodes among *nodes* run themselves, with the classes *registry* holds."""
    return control_bodies(
        nodes, edges, *_class_readers(registry, nodes), lambda node_id: list_input_ports(registry, nodes[node_id])
    )


def _refuse_unordered_nested_bodies(
    control: ControlBodies, nodes: dict[str, dict[str, Any]], edges: list[dict[str, Any]]
) -> None:
    """Refuse a control node inside a body whose own body is wired in a circle.

    A control node of the outer graph fails by itself over such a body. For
    one further in, the Try/Catch or the loop around it would take that for a
    failed attempt or pass, and the run could end "completed".
    """
    for control_id in control.owner_of:
        for body in (control.loop_bodies.get(control_id, set()), *control.branches.get(control_id, {}).values()):
            try:
                body_order(body_nodes_in_workflow_order(body, nodes), edges, control.owner_of)
            except ValueError as exc:
                raise PlanError(f"The body of '{control_id}' cannot be ordered: {exc}") from exc


def find_loop_body(
    registry: Any,
    loop_node_id: str,
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    """The nodes one loop node runs in every pass: the walk for this loop alone, not the whole discovery."""
    return control_flow.find_loop_body(loop_node_id, edges, nodes, *_class_readers(registry, nodes))


def find_try_catch_branch(
    registry: Any,
    control_node_id: str,
    branch_port: str,
    return_port: str,
    edges: list[dict[str, Any]],
    nodes: dict[str, dict[str, Any]],
) -> set[str]:
    """The nodes of one branch of one try/catch node: the walk for this node alone, not the whole discovery."""
    node_class, _reads_loop_state = _class_readers(registry, nodes)
    return control_flow.find_try_catch_branch(control_node_id, branch_port, return_port, edges, nodes, node_class)


def _checkpoint_inside_a_subgraph(node_id: str, subgraph_path: str) -> ValueError:
    return ValueError(
        f"Resume checkpoint node '{node_id}' is inside subgraph '{subgraph_path}'; "
        "only a step of the run's own graph can be resumed from"
    )


def _refuse_foreign_checkpoint(
    registry: Any, checkpoint: dict[str, Any], nodes: dict[str, dict[str, Any]]
) -> None:
    """Raise ValueError when *checkpoint* was written by another step than the one of *nodes* it names.

    Node ids are numbered anew inside a subgraph, so the id alone does not
    say whose data a checkpoint holds. The entry names the subgraph it was
    written in, and the type of its step. Types are compared by their class,
    because a type may have more than one name. An entry that says neither
    (an old one, or one written by hand) is not refused here.
    """
    node_id = str(checkpoint.get("node_id", "") or "")
    subgraph_path = str(checkpoint.get("subgraph_path", "") or "")
    if subgraph_path:
        raise _checkpoint_inside_a_subgraph(node_id, subgraph_path)
    written_by = str(checkpoint.get("node_type", "") or "")
    node = nodes.get(node_id)
    if node is None or not written_by:
        return
    node_type = str(node.get("type", "unknown"))
    if node_type != written_by and node_class_for(registry, node) is not node_class_for(
        registry, {"type": written_by}
    ):
        raise ValueError(
            f"Resume checkpoint of node '{node_id}' was written by a '{written_by}' step, "
            f"but '{node_id}' is a '{node_type}' step"
        )


def executed_when_resumed(
    resume_node_id: str, reads: Mapping[str, Iterable[str]], feeds: Mapping[str, Iterable[str]]
) -> set[str]:
    """The nodes a run resumed at *resume_node_id* has in its graph.

    That is the resumed node, everything that depends on it, and every node
    those read from that is not behind the resumed node: such a provider is
    planned again, and replays from the cache when it completed before.
    Dropping it instead would leave its consumer without the connected input.
    *reads* and *feeds* hold every node's direct providers and consumers, the
    ordering links of control nodes included.
    """
    rerun = reachable({resume_node_id}, feeds)
    providers = {source for node_id in rerun - {resume_node_id} for source in reads.get(node_id, ())} - rerun
    return rerun | reachable(providers, reads)


def _restrict_for_resume(
    resume_node_id: str,
    nodes: dict[str, dict[str, Any]],
    outer_edges: list[dict[str, Any]],
    waits: list[tuple[str, str]],
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[tuple[str, str]]]:
    """Keep what a run resumed at *resume_node_id* executes (:func:`executed_when_resumed`).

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

    kept = executed_when_resumed(resume_node_id, reads, feeds)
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


def _subgraph_path_in(payload: dict[str, Any]) -> str:
    """The subgraph a checkpoint file says it was written in, or "" when it names none.

    Only the metadata in the file says so for a checkpoint of an older
    version, whose manifest entry does not. A Checkpoint node can be set to
    leave its metadata out; then nothing does.
    """
    found: Any = payload
    for key in ("run_metadata", "workflow", "subgraph_path"):
        found = found.get(key) if isinstance(found, dict) else None
    return str(found or "")


def _resume_state(checkpoint_entry: dict[str, Any]) -> ResumeState:
    node_id = str(checkpoint_entry.get("node_id", "") or "")
    payload = load_checkpoint_payload(checkpoint_entry)
    subgraph_path = _subgraph_path_in(payload)
    if subgraph_path:
        raise _checkpoint_inside_a_subgraph(node_id, subgraph_path)
    normalized_entry = dict(checkpoint_entry)
    normalized_entry["checkpoint_path"] = str(Path(str(normalized_entry.get("checkpoint_path", ""))).expanduser())
    record = payload.get("made_from")
    record = record if isinstance(record, dict) else {}
    return ResumeState(
        checkpoint=checkpoint_entry,
        node_id=node_id,
        outputs={
            "passthrough": payload["data"],
            "checkpoint_file": normalized_entry["checkpoint_path"],
            "checkpoint_info": json.dumps(normalized_entry, sort_keys=True, default=str),
        },
        record=record,
        # Without a word of its own a checkpoint is known by its file, so that
        # what is made from one is never taken for what was made from another.
        hands_on=(
            record.get("hands_on")
            if record
            else digest("checkpoint", normalized_entry["checkpoint_path"], str(payload.get("timestamp", "")))
        ),
    )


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


def body_sinks(
    body_order: list[str],
    edges: list[dict[str, Any]],
    owner_of: dict[str, str] | None = None,
) -> list[str]:
    """Return, in body order, the body nodes that no other body node reads.

    With *owner_of*, a node that a step in the body of a nested control node
    reads is read: it is not a last step of this body.
    """
    read = {source for source, reader in body_ordering_links(set(body_order), edges, owner_of) if reader != source}
    return [node_id for node_id in body_order if node_id not in read]


def body_order(
    body_nodes: dict[str, dict[str, Any]],
    edges: list[dict[str, Any]],
    owner_of: dict[str, str] | None = None,
) -> list[str]:
    """The order a body's nodes run in, or ValueError when they form a cycle.

    With *owner_of*, a control node in the body also waits for every body
    node that a step of its own body reads, at any depth: nothing else
    orders the two, and the step would read a value that does not exist yet.
    """
    upstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    downstream_of: dict[str, list[str]] = {node_id: [] for node_id in body_nodes}
    for source, reader in body_ordering_links(body_nodes, edges, owner_of):
        upstream_of[reader].append(source)
        downstream_of[source].append(reader)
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
