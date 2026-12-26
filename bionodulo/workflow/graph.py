"""The one reading of a workflow's graph.

Every layer that follows a workflow's links reads them here: the executor,
the queue, validation, the semantic check and the pipeline converters. A link
is written in several shapes (the editor's nested ``from``/``to``, the flat
API forms, the camelCase form of older clients); :func:`edge_ref` accepts all
of them, and :func:`topological_order` is the only ordering of a graph.

:class:`WorkflowGraph` is the view the checks share: the nodes by id, the
links with an index per node, each node's class and the bodies of its loop and
try/catch nodes, read once per workflow.
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Any, NamedTuple

from bionodulo.core.older_inputs import under_todays_names, with_older_inputs
from bionodulo.core.paths import printable_name
from bionodulo.workflow.ui_nodes import is_ui_only

if TYPE_CHECKING:
    from bionodulo.workflow.control_flow import ControlBodies


class EdgeRef(NamedTuple):
    """Where a link starts and ends. A port is None when the link does not name it."""

    source: str
    source_port: str | None
    target: str
    target_port: str | None


# The editor's own ``from``/``to`` objects first where they name both ends in
# full; otherwise the flat keys, in the order the engine has always read them.
_SOURCE_KEYS = ("source", "from_node", "source_node", "fromNode")
_TARGET_KEYS = ("target", "to_node", "target_node", "toNode")
_SOURCE_PORT_KEYS = ("source_output", "from_output", "output", "fromOutput", "source_port")
_TARGET_PORT_KEYS = ("target_input", "to_input", "input", "toInput", "target_port")


def _read(edge: Any, key: str) -> Any:
    if isinstance(edge, dict):
        return edge.get(key)
    return getattr(edge, key, None)


def _first(edge: Any, keys: tuple[str, ...]) -> Any:
    for key in keys:
        value = _read(edge, key)
        if value is not None and value != "":
            return value
    return None


def _nested_complete(edge: Any) -> bool:
    """Whether the editor's own form names BOTH ends of *edge* in full.

    The same rule as ``nestedLink`` in web/src/utils/workflowEdges.ts, and both
    ends together, not one at a time: a link that carries the editor's form and
    flat keys that name other steps is then read as the editor draws it, so the
    two sides never run a connection the other does not see. A per-end rule
    would disagree with the editor on a link whose nested form is complete at
    one end only. Only a file made by a script carries both forms.
    """
    if not isinstance(edge, dict):
        return False
    for side, port in (("from", "output"), ("to", "input")):
        end = edge.get(side)
        if not isinstance(end, dict):
            return False
        if any(end.get(key) is None or end.get(key) == "" for key in ("node", port)):
            return False
    return True


def _nested_node(edge: Any, nested: str) -> Any:
    if not isinstance(edge, dict) or nested not in edge:
        return None
    end = edge[nested]
    return end.get("node") if isinstance(end, dict) else end


def _nested_port(edge: Any, nested: str, name: str) -> Any:
    if isinstance(edge, dict) and isinstance(edge.get(nested), dict):
        return edge[nested].get(name)
    return None


def _node_of(edge: Any, flat: tuple[str, ...], nested: str, nested_first: bool = False) -> str | None:
    value = _nested_node(edge, nested) if nested_first else None
    if value is None or value == "":
        value = _first(edge, flat)
    if value is None or value == "":
        value = _nested_node(edge, nested)
    return None if value is None or value == "" else str(value)


def _port_of(edge: Any, flat: tuple[str, ...], nested: str, name: str, nested_first: bool = False) -> str | None:
    value = _nested_port(edge, nested, name) if nested_first else None
    if value is None or value == "":
        value = _first(edge, flat)
    if value is None or value == "":
        value = _nested_port(edge, nested, name)
    return None if value is None or value == "" else str(value)


def edge_ref(edge: Any) -> EdgeRef | None:
    """Return the ends of *edge* in any shape a workflow writes, or None when it names no source or no target."""
    nested_first = _nested_complete(edge)
    source = _node_of(edge, _SOURCE_KEYS, "from", nested_first)
    target = _node_of(edge, _TARGET_KEYS, "to", nested_first)
    if source is None or target is None:
        return None
    return EdgeRef(
        source,
        _port_of(edge, _SOURCE_PORT_KEYS, "from", "output", nested_first),
        target,
        _port_of(edge, _TARGET_PORT_KEYS, "to", "input", nested_first),
    )


def edge_source(edge: Any) -> str:
    """Return the source node id of *edge*, or "" when it names none."""
    return _node_of(edge, _SOURCE_KEYS, "from", _nested_complete(edge)) or ""


def edge_target(edge: Any) -> str:
    """Return the target node id of *edge*, or "" when it names none."""
    return _node_of(edge, _TARGET_KEYS, "to", _nested_complete(edge)) or ""


def edge_source_port(edge: Any, default: str = "default") -> str:
    """Return the output port *edge* leaves from, or *default* when it names none."""
    return _port_of(edge, _SOURCE_PORT_KEYS, "from", "output", _nested_complete(edge)) or default


def edge_target_port(edge: Any, default: str = "default") -> str:
    """Return the input port *edge* goes into, or *default* when it names none."""
    return _port_of(edge, _TARGET_PORT_KEYS, "to", "input", _nested_complete(edge)) or default


def listed_edges(workflow: Mapping[str, Any]) -> list[Any]:
    """The workflow's list of links; empty when it has none, or something else in its place."""
    edges = workflow.get("edges")
    return edges if isinstance(edges, list) else []


def broken_link_text(position: int, edge: Any) -> str:
    """Why :func:`edge_ref` cannot read *edge*, the link at *position* (from 1) in its workflow's list."""
    if not isinstance(edge, dict):
        return f"Link {position} is not an object"
    edge_id = edge.get("id")
    link = f"Link {position}" + (f" ('{printable_name(edge_id)}')" if isinstance(edge_id, str) and edge_id else "")
    source, target = edge_source(edge), edge_target(edge)
    if source:
        return f"{link} from node '{printable_name(source)}' does not say which node it goes to"
    if target:
        return f"{link} into node '{printable_name(target)}' does not say which node it comes from"
    return f"{link} names neither of its nodes"


def _as_ref(edge: Any) -> EdgeRef | None:
    return edge if isinstance(edge, EdgeRef) else edge_ref(edge)


def _kahn(node_ids: Iterable[Any], edges: Iterable[Any]) -> tuple[list[str], list[str]]:
    """Kahn's algorithm: the ordered nodes, then the nodes a cycle holds back, both in declaration order.

    Ready nodes are taken first in, first out, and the nodes one node frees
    are queued in declaration order, so the same graph always gives the same
    order whatever order its links are listed in.
    """
    ids = list(dict.fromkeys(str(node_id) for node_id in node_ids))
    position = {node_id: index for index, node_id in enumerate(ids)}
    indegree = dict.fromkeys(ids, 0)
    children: dict[str, list[str]] = {node_id: [] for node_id in ids}
    for edge in edges:
        ref = _as_ref(edge)
        if ref is None or ref.source not in position or ref.target not in position:
            continue
        indegree[ref.target] += 1
        children[ref.source].append(ref.target)
    ready = deque(node_id for node_id in ids if indegree[node_id] == 0)
    order: list[str] = []
    while ready:
        node_id = ready.popleft()
        order.append(node_id)
        for child in sorted(children[node_id], key=position.__getitem__):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    emitted = set(order)
    return order, [node_id for node_id in ids if node_id not in emitted]


def topological_order(node_ids: Iterable[Any], edges: Iterable[Any]) -> list[str]:
    """Every node of *node_ids* in an order that puts each after the nodes it reads from.

    Links whose ends are not both among *node_ids* are ignored. Nodes held
    back by a cycle come last, in declaration order: call :func:`cycle_nodes`
    to tell whether there is one.
    """
    order, held_back = _kahn(node_ids, edges)
    return order + held_back


def cycle_nodes(node_ids: Iterable[Any], edges: Iterable[Any]) -> list[str]:
    """The nodes a cycle holds back (members of a cycle and what they feed), in declaration order."""
    return _kahn(node_ids, edges)[1]


def cycle_path(node_ids: Iterable[Any], edges: Iterable[Any]) -> list[str]:
    """The nodes of one circle, each feeding the next and the last the first; empty when there is none.

    The node declared first stands first. Unlike :func:`cycle_nodes` it
    leaves out what a circle only feeds, and of several circles it names one.
    """
    links = [ref for edge in edges if (ref := _as_ref(edge)) is not None]
    held_back = cycle_nodes(node_ids, links)
    if not held_back:
        return []
    position = {node_id: index for index, node_id in enumerate(held_back)}
    # Every node that is held back waits for another one that is, so walking
    # backwards from any of them comes round to a node it has passed.
    waits_for: dict[str, str] = {}
    for ref in links:
        if ref.source in position and ref.target in position:
            waits_for.setdefault(ref.target, ref.source)
    trail: dict[str, int] = {}
    node_id = held_back[0]
    while node_id not in trail:
        trail[node_id] = len(trail)
        node_id = waits_for[node_id]
    circle = list(trail)[trail[node_id]:][::-1]
    first = circle.index(min(circle, key=position.__getitem__))
    return circle[first:] + circle[:first]


def reachable(start: Iterable[str], adjacency: Mapping[str, Iterable[str]]) -> set[str]:
    """*start* and every node that following *adjacency* from it leads to."""
    found = set(start)
    pending = deque(found)
    while pending:
        for neighbour in adjacency.get(pending.popleft(), ()):
            if neighbour not in found:
                found.add(neighbour)
                pending.append(neighbour)
    return found


def cycle_message(held_back: Iterable[str]) -> str:
    """How a cycle is reported: the nodes it holds back, sorted."""
    names = ", ".join(repr(node_id) for node_id in sorted(held_back))
    return f"Workflow contains a cycle. Remaining nodes: {{{names}}}"


def _workflow_node_ids(workflow: dict[str, Any]) -> list[str]:
    nodes = workflow.get("nodes", {})
    if isinstance(nodes, dict):
        return [str(node_id) for node_id in nodes]
    if isinstance(nodes, list):
        return [str(node["id"]) for node in nodes]
    return []


def topological_sort(workflow: dict[str, Any]) -> list[str]:
    """Return the workflow's node ids in topological order.

    Raises ValueError if the graph contains a cycle.
    """
    order, held_back = _kahn(_workflow_node_ids(workflow), listed_edges(workflow))
    if held_back:
        raise ValueError(cycle_message(held_back))
    return order


def upstream_nodes(
    workflow: dict[str, Any],
    start_node_ids: list[str],
) -> list[str]:
    """Find all nodes upstream of the given start nodes (reverse BFS)."""
    reverse_adj: dict[str, list[str]] = defaultdict(list)
    for edge in listed_edges(workflow):
        src = edge_source(edge)
        dst = edge_target(edge)
        if src and dst:
            reverse_adj[dst].append(src)

    visited: set[str] = set(start_node_ids)
    queue = deque(start_node_ids)
    result: list[str] = []

    while queue:
        current = queue.popleft()
        for neighbor in reverse_adj.get(current, []):
            if neighbor not in visited:
                visited.add(neighbor)
                result.append(neighbor)
                queue.append(neighbor)

    return result


def registry_class(registry: Any, node_type: Any) -> Any:
    """The node class *registry* holds for *node_type*, or None (also for a registry that cannot be asked)."""
    lookup = getattr(registry, "get", None)
    if not callable(lookup) or not isinstance(node_type, str) or not node_type:
        return None
    return lookup(node_type)


class Link(NamedTuple):
    """One link of a workflow: the edge as the workflow holds it, and its ends."""

    edge: Any
    ref: EdgeRef


class ReadProblem(NamedTuple):
    """Something in a workflow's form that keeps a node or link from being read.

    *node_id* is None when the problem is not about one node.
    """

    node_id: str | None
    code: str
    message: str


# The values a node holds. Each is an object of name -> value when present.
NODE_VALUE_KEYS = ("params", "widgets", "inputs")


def node_run_values(node: Mapping[str, Any]) -> dict[str, Any]:
    """:meth:`WorkflowGraph.run_values` of a node that is at hand itself."""
    raw_params, raw_widgets = node.get("params"), node.get("widgets")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    widgets: dict[str, Any] = raw_widgets if isinstance(raw_widgets, dict) else {}
    raw = node.get("inputs")
    held = (
        {str(name): entry.get("value") if isinstance(entry, dict) and "value" in entry else entry
         for name, entry in raw.items()}
        if isinstance(raw, dict) else {}
    )
    if not held:
        return {**widgets, **params}
    return {**params, **widgets, **held}


@dataclass(eq=False)
class WorkflowGraph:
    """One workflow level read once: nodes by id, links with indexes, classes and control bodies.

    Build it with :meth:`read`. The reading never raises: what it cannot
    read is left out and listed in :attr:`problems`, for validation to
    report. A node whose form is broken is kept as an empty node so that
    links into it are not reported as links to a missing node as well.
    """

    nodes: dict[str, dict[str, Any]]
    links: list[Link]
    unreadable_edges: list[Any]
    registry: Any = None
    problems: list[ReadProblem] = field(default_factory=list)
    _classes: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _input_types: dict[str, dict[str, Any] | None] = field(default_factory=dict, init=False, repr=False)

    @classmethod
    def read(cls, workflow: dict[str, Any], registry: Any = None) -> WorkflowGraph:
        problems: list[ReadProblem] = []
        nodes: dict[str, dict[str, Any]] = {}
        raw_nodes = workflow.get("nodes", [])
        if isinstance(raw_nodes, dict):
            for key, node in raw_nodes.items():
                node_id = str(key)
                if not isinstance(node, dict) or not node:
                    problems.append(ReadProblem(
                        node_id,
                        "empty_node" if not node else "invalid_node",
                        f"Node '{node_id}' has no data" if not node else f"Node '{node_id}' is not an object",
                    ))
                    node = {}
                nodes[node_id] = node
        elif isinstance(raw_nodes, list):
            for index, node in enumerate(raw_nodes):
                if not isinstance(node, dict):
                    problems.append(ReadProblem(None, "invalid_node", f"Node at index {index} is not an object"))
                    continue
                if node.get("id") is None or node.get("id") == "":
                    problems.append(ReadProblem(None, "missing_node_id", f"Node at index {index} has no id"))
                    continue
                nodes[str(node["id"])] = node
        else:
            problems.append(ReadProblem(None, "invalid_nodes", "Invalid workflow: 'nodes' must be a dict or list"))

        for node_id, node in nodes.items():
            node_type = node.get("type")
            if node_type is not None and not isinstance(node_type, str):
                problems.append(ReadProblem(node_id, "invalid_type", f"Node '{node_id}' has a type that is not text"))
            for key in NODE_VALUE_KEYS:
                if key in node and node[key] is not None and not isinstance(node[key], dict):
                    problems.append(ReadProblem(
                        node_id, "invalid_node_values", f"Node '{node_id}' has {key} that is not an object"
                    ))

        raw_edges = workflow.get("edges") or []
        if not isinstance(raw_edges, list):
            problems.append(ReadProblem(None, "invalid_edges", "Invalid workflow: 'edges' must be a list"))
            raw_edges = []
        links: list[Link] = []
        unreadable: list[Any] = []
        for position, edge in enumerate(raw_edges, 1):
            ref = edge_ref(edge)
            if ref is None:
                unreadable.append(edge)
                problems.append(ReadProblem(None, "invalid_edge", broken_link_text(position, edge)))
            else:
                links.append(Link(edge, ref))
        return cls(nodes=nodes, links=links, unreadable_edges=unreadable, registry=registry, problems=problems)

    @cached_property
    def incoming(self) -> dict[str, list[Link]]:
        """node id -> the links into it, in workflow order."""
        result: dict[str, list[Link]] = defaultdict(list)
        for link in self.links:
            result[link.ref.target].append(link)
        return result

    @cached_property
    def outgoing(self) -> dict[str, list[Link]]:
        """node id -> the links out of it, in workflow order."""
        result: dict[str, list[Link]] = defaultdict(list)
        for link in self.links:
            result[link.ref.source].append(link)
        return result

    def node_type(self, node_id: str) -> str:
        """The node's type, or "" when it has none that is text."""
        node_type = self.nodes.get(node_id, {}).get("type")
        return node_type if isinstance(node_type, str) else ""

    def is_ui_only(self, node_id: str) -> bool:
        return is_ui_only(self.node_type(node_id))

    def node_class(self, node_id: str) -> Any:
        """The class that runs the node: one the caller attached as ``_node_class``, else the registry's.

        Only a class counts as attached. A workflow read from JSON cannot carry
        one, so a ``_node_class`` value in a submitted payload never replaces
        the registry lookup of the node's type.
        """
        if node_id not in self._classes:
            node = self.nodes.get(node_id, {})
            attached = node.get("_node_class")
            self._classes[node_id] = (
                attached if isinstance(attached, type) else registry_class(self.registry, self.node_type(node_id))
            )
        return self._classes[node_id]

    def input_types(self, node_id: str) -> dict[str, Any] | None:
        """The node class's ``INPUT_TYPES()``, or None when there is no class or it cannot say.

        With the inputs it had under older names: a saved workflow may hold a
        value or a link under one, and the run takes it for today's input.
        """
        if node_id not in self._input_types:
            node_class = self.node_class(node_id)
            declared: Any = None
            if node_class is not None and hasattr(node_class, "INPUT_TYPES"):
                try:
                    declared = node_class.INPUT_TYPES()
                except Exception:
                    declared = None
            self._input_types[node_id] = with_older_inputs(node_class, declared) if isinstance(declared, dict) else None
        return self._input_types[node_id]

    def reads_loop_state(self, node_id: str) -> bool:
        """Whether the node's class declares the hidden input ``_loop_state``, the state a loop hands on per pass."""
        hidden = (self.input_types(node_id) or {}).get("hidden") or ()
        return isinstance(hidden, Iterable) and "_loop_state" in {str(name) for name in hidden}

    def declared_input_names(self, node_id: str) -> set[str] | None:
        """The inputs the node class declares (required, optional and hidden), or None when it cannot say."""
        declared = self.input_types(node_id)
        if declared is None:
            return None
        return {
            str(name)
            for section in ("required", "optional", "hidden")
            if isinstance(declared.get(section), dict)
            for name in declared[section]
        }

    def list_input_names(self, node_id: str) -> set[str]:
        """The inputs that gather the values of all their links into one list.

        The engine's rule (``list_input_ports``): a required or optional input
        whose type contains ``LIST`` or whose options say ``multiple=True``.
        Any other input takes one value.
        """
        declared = self.input_types(node_id) or {}
        names: set[str] = set()
        for section in ("required", "optional"):
            entries = declared.get(section)
            if not isinstance(entries, dict):
                continue
            for name, spec in entries.items():
                sequence = isinstance(spec, (list, tuple))
                type_token = spec[0] if sequence and spec else spec
                options = spec[1] if sequence and len(spec) > 1 and isinstance(spec[1], dict) else {}
                if (isinstance(type_token, str) and "LIST" in type_token.upper()) or options.get("multiple") is True:
                    names.add(str(name))
        return names

    def literal_inputs(self, node_id: str) -> dict[str, Any]:
        """The values under the node's ``inputs`` object that the engine runs with.

        The engine reads ``inputs`` before anything else: an entry is a value,
        or ``{"value": ...}`` around one. A dict without ``value`` is a type
        description (importers write ``{"type": "FILE"}`` there) and None is no
        value; neither counts.
        """
        raw = self.nodes.get(node_id, {}).get("inputs")
        if not isinstance(raw, dict):
            return {}
        entries = {str(name): entry.get("value") if isinstance(entry, dict) else entry for name, entry in raw.items()}
        return {name: value for name, value in entries.items() if value is not None}

    def literal_input_names(self, node_id: str) -> set[str]:
        """The names of :meth:`literal_inputs`."""
        return set(self.literal_inputs(node_id))

    def values(self, node_id: str) -> dict[str, Any]:
        """The node's params, with its widgets over them.

        What a FIELD of the node holds, which is not always what the run hands
        the step: for that, ask :meth:`run_values`. Only those two keys: the
        values a node holds under ``inputs`` are :meth:`literal_inputs`.
        """
        node = self.nodes.get(node_id, {})
        values: dict[str, Any] = {}
        for key in ("params", "widgets"):
            if isinstance(node.get(key), dict):
                values.update(node[key])
        return values

    def run_values(self, node_id: str) -> dict[str, Any]:
        """The values a run hands the step where no link feeds it, by the engine's own rule.

        The engine (``resolve_inputs`` and ``with_defaults`` in
        execution/engine/inputs.py) reads a node this way:

        * every entry of the ``inputs`` object counts, ``{"value": X}``
          unwrapped to ``X``. ``None`` and a dict without ``value`` (the type
          description ``{"type": "FILE"}`` an importer writes, or a plain JSON
          object) are values the step receives, not the absence of one;
        * with a non-empty ``inputs`` object the widgets beat the params for
          every other name; without one the params beat the widgets, because
          the engine then starts from the params and lays them over everything.

        So a workflow file can hold two different values for one input, and
        this is the one that is used. The checks follow it, so that they judge
        what a run really does.
        """
        return node_run_values(self.nodes.get(node_id, {}))

    def values_with_defaults(self, node_id: str) -> dict[str, Any]:
        """What the node runs on where no link feeds it: :meth:`run_values`, then the defaults its class declares.

        A value under an older name of an input stands under the name the step reads.
        """
        values = self.run_values(node_id)
        for section in (self.input_types(node_id) or {}).values():
            if not isinstance(section, dict):
                continue
            for name, spec in section.items():
                if isinstance(spec, (tuple, list)) and len(spec) > 1 and isinstance(spec[1], dict) and "default" in spec[1]:
                    values.setdefault(name, spec[1]["default"])
        return under_todays_names(self.node_class(node_id), values)

    @cached_property
    def control(self) -> ControlBodies:
        """What the loop and try/catch nodes of this level run themselves, as the engine plans it.

        Read from the nodes that run and from every link, also one that
        names only one of its ends: the engine reads those too.
        """
        # control_flow reads links with this module's helpers, so it is imported here and not at the top.
        from bionodulo.workflow.control_flow import control_bodies

        running = {node_id: node for node_id, node in self.nodes.items() if not self.is_ui_only(node_id)}
        links = [*(link.ref for link in self.links), *self.unreadable_edges]
        return control_bodies(running, links, self.node_class, self.reads_loop_state, self.list_input_names)

    @cached_property
    def feedback_links(self) -> list[Link]:
        """Links from a step back into the loop or try/catch node that runs it.

        The engine turns such a link into the control node's state for the
        next round, so it is not an edge of the graph's order. A link from a
        provider a loop pulled into its body is none: the loop node reads it
        as an input, and waits for it.
        """
        steps = self.control.steps
        return [link for link in self.links if link.ref.source in steps.get(link.ref.target, ())]

    @cached_property
    def _ordering(self) -> tuple[list[str], list[str]]:
        feedback = {id(link) for link in self.feedback_links}
        return _kahn(self.nodes, (link.ref for link in self.links if id(link) not in feedback))

    @property
    def order(self) -> list[str]:
        """Every node, each after the nodes it reads from; nodes a cycle holds back come last."""
        ordered, held_back = self._ordering
        return ordered + held_back

    @property
    def cycle_nodes(self) -> list[str]:
        """The nodes a cycle holds back, not counting a body's links back into its control node."""
        return self._ordering[1]
