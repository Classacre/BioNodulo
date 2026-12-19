"""Which nodes a loop or try/catch node runs itself.

A node class that sets ``EXECUTES_LOOP_BODY`` (while, foreach, parallel_for)
runs the nodes downstream of its ``iteration`` output once per round; one that
sets ``EXECUTES_TRY_CATCH_BRANCHES`` runs the nodes downstream of its ``try``
and ``catch`` outputs. Those nodes are its body: they are not part of the
outer graph's order, and a link from the body back into its control node is
the next round's state, not a cycle. The validator and the engine read the
bodies from here so that they cannot disagree about them.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from bionodulo.workflow.graph import EdgeRef

LOOP_BODY_PORTS = ("iteration",)
TRY_CATCH_PORTS = ("try", "catch")
# The inputs of a control node a body hands its result back on. The engine
# reads them on every loop, parallel and try/catch node, also where the
# node's class does not declare them.
CONTROL_RESULT_PORTS = frozenset({"body_result", "_body_result", "_parallel_results", "_try_result", "_catch_result"})


class ControlBodies(NamedTuple):
    """control node id -> the ids of the nodes it runs, per kind of control node.

    Every loop node is a key of *loop_bodies*, also one whose body is empty.
    """

    loop_bodies: dict[str, set[str]]
    try_catch_regions: dict[str, set[str]]

    @property
    def bodies(self) -> dict[str, set[str]]:
        """Both kinds together."""
        return {**self.loop_bodies, **self.try_catch_regions}

    @property
    def body_nodes(self) -> set[str]:
        """Every node some control node runs."""
        return {node_id for body in self.bodies.values() for node_id in body}


def executes_loop_body(node_class: Any) -> bool:
    return bool(getattr(node_class, "EXECUTES_LOOP_BODY", False))


def executes_try_catch_branches(node_class: Any) -> bool:
    return bool(getattr(node_class, "EXECUTES_TRY_CATCH_BRANCHES", False))


def control_bodies(
    nodes: Mapping[str, Any],
    edges: Iterable[EdgeRef],
    node_class: Callable[[str], Any],
) -> ControlBodies:
    """Find the body of every loop and try/catch node among *nodes*.

    *node_class* gives the class of a node id (None when there is none). A
    body is every node reachable from the control node's body ports. The walk
    never enters the control node itself, so a link back into it does not pull
    it into its own body, and it stops at a nested control node, which owns
    the nodes behind it.
    """
    kinds: dict[str, str] = {}
    for node_id in nodes:
        cls = node_class(node_id)
        if executes_loop_body(cls):
            kinds[node_id] = "loop"
        elif executes_try_catch_branches(cls):
            kinds[node_id] = "try"
    outgoing: dict[str, list[EdgeRef]] = defaultdict(list)
    for ref in edges:
        outgoing[ref.source].append(ref)

    loops: dict[str, set[str]] = {}
    regions: dict[str, set[str]] = {}
    for control_id, kind in kinds.items():
        ports = LOOP_BODY_PORTS if kind == "loop" else TRY_CATCH_PORTS
        body: set[str] = set()
        pending: list[str] = []
        for ref in outgoing.get(control_id, ()):
            if (ref.source_port or "default") not in ports:
                continue
            if ref.target in nodes and ref.target != control_id and ref.target not in body:
                body.add(ref.target)
                pending.append(ref.target)
        while pending:
            current = pending.pop()
            if current in kinds:
                continue
            for ref in outgoing.get(current, ()):
                if ref.target in nodes and ref.target != control_id and ref.target not in body:
                    body.add(ref.target)
                    pending.append(ref.target)
        (loops if kind == "loop" else regions)[control_id] = body
    return ControlBodies(loop_bodies=loops, try_catch_regions=regions)
