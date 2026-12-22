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
from collections.abc import Callable, Container, Iterable, Mapping
from typing import TYPE_CHECKING, Any, NamedTuple

if TYPE_CHECKING:
    from bionodulo.workflow.graph import EdgeRef

LOOP_BODY_PORTS = ("iteration",)
TRY_CATCH_PORTS = ("try", "catch")
# The inputs of a control node a body hands its result back on, by kind of
# control node. The engine reads them on a node of that kind also where the
# node's class does not declare them, and on no other kind: a link into
# ``body_result`` of a try/catch node is read by nothing.
LOOP_RESULT_INPUTS = frozenset({"body_result", "_body_result"})
PARALLEL_RESULT_INPUTS = frozenset({"_parallel_results", "body_result", "_body_result"})
TRY_CATCH_RESULT_INPUTS = frozenset({"_try_result", "_catch_result"})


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

    @property
    def owner_of(self) -> dict[str, str]:
        """node id -> the control node whose body holds it (the first one of *bodies* for a node in two)."""
        owner_of: dict[str, str] = {}
        for control_id, body in self.bodies.items():
            for node_id in body:
                owner_of.setdefault(node_id, control_id)
        return owner_of


def executes_loop_body(node_class: Any) -> bool:
    return bool(getattr(node_class, "EXECUTES_LOOP_BODY", False))


def executes_try_catch_branches(node_class: Any) -> bool:
    return bool(getattr(node_class, "EXECUTES_TRY_CATCH_BRANCHES", False))


def is_parallel_for(node_class: Any, node_type: Any) -> bool:
    """Whether a loop node gathers its passes like Parallel For: by its class's node id, else by its type."""
    node_id = str(getattr(node_class, "NODE_ID", "") or node_type or "")
    return node_id == "parallel_for" or node_id.endswith("/parallel_for")


def control_result_inputs(node_class: Any, node_type: Any) -> frozenset[str]:
    """The inputs the engine reads a body's result from on a node of *node_class*; none on a node that runs no body."""
    if executes_try_catch_branches(node_class):
        return TRY_CATCH_RESULT_INPUTS
    if not executes_loop_body(node_class):
        return frozenset()
    return PARALLEL_RESULT_INPUTS if is_parallel_for(node_class, node_type) else LOOP_RESULT_INPUTS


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
    the nodes behind it. A node the walks of two nested control nodes both
    reach (a step of an inner loop that also reads a value of the loop around
    it) belongs to the innermost one: see :func:`innermost_bodies`.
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
    innermost = innermost_bodies({**loops, **regions})
    return ControlBodies(
        loop_bodies={control_id: innermost[control_id] for control_id in loops},
        try_catch_regions={control_id: innermost[control_id] for control_id in regions},
    )


def innermost_bodies(reached: Mapping[str, set[str]]) -> dict[str, set[str]]:
    """Give every node to the innermost control node that reaches it.

    *reached* holds, per control node, the nodes found by walking on from its
    body ports. Such a walk also finds the steps of a control node nested in
    the body when one of them reads a value of the body around it, and those
    steps are run by the nested node, once per pass of its own. So a control
    node keeps what it reached except everything below a control node among
    it: what that one reached, and what the control nodes among those
    reached, and so on. The nested control node itself stays.

    Two control nodes that are each below the other are a cycle and keep
    what they reached, so that the cycle is still found. The result does not
    depend on the order of *reached*: only unreduced sets are taken away.
    """

    closures: dict[str, set[str]] = {}

    def below(control_id: str) -> set[str]:
        if control_id not in closures:
            found: set[str] = set()
            seen = {control_id}
            pending = [control_id]
            while pending:
                for member in reached[pending.pop()]:
                    found.add(member)
                    if member in reached and member not in seen:
                        seen.add(member)
                        pending.append(member)
            closures[control_id] = found
        return closures[control_id]

    bodies: dict[str, set[str]] = {}
    for control_id, members in reached.items():
        nested: set[str] = set()
        for member in members:
            if member == control_id or member not in reached:
                continue
            below_member = below(member)
            if control_id not in below_member:
                nested |= below_member
        bodies[control_id] = set(members) - nested
    return bodies


def runner_in(level: Container[str], node_id: str, owner_of: Mapping[str, str]) -> str | None:
    """The node of *level* that runs *node_id*, however deep in its body, or None.

    *owner_of* names the control node that runs a body node. The answer is
    the first control node around *node_id* that is a node of *level*: the
    one that has to wait for whatever *node_id* reads from that level. None
    when no control node around it is in *level*, also when the owners go in
    a circle.
    """
    seen: set[str] = set()
    owner = owner_of.get(node_id)
    while owner is not None and owner not in seen:
        if owner in level:
            return owner
        seen.add(owner)
        owner = owner_of.get(owner)
    return None


def nested_in_themselves(owner_of: Mapping[str, str]) -> set[str]:
    """The nodes that sit, through the bodies around them, in their own body.

    Two control nodes that each run the other have no node that starts them:
    neither is ever run, and nothing in their bodies either.
    """
    circled: set[str] = set()
    for node_id in owner_of:
        seen: set[str] = set()
        owner = owner_of.get(node_id)
        while owner is not None and owner != node_id and owner not in seen:
            seen.add(owner)
            owner = owner_of.get(owner)
        if owner == node_id:
            circled.add(node_id)
    return circled
