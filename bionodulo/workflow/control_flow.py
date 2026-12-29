"""Which nodes a loop or try/catch node runs itself.

A node class that sets ``EXECUTES_LOOP_BODY`` (while, foreach, parallel_for)
runs the nodes downstream of its ``iteration`` output once per round; one that
sets ``EXECUTES_TRY_CATCH_BRANCHES`` runs the nodes downstream of its ``try``
and ``catch`` outputs. Those nodes are its body: they are not part of the
outer graph's order, and a link from the body back into its control node is
the next round's state, not a cycle.

:func:`control_bodies` is the one place the bodies are found. The engine
plans a run from its answer and validation checks a workflow against the
same answer, so the two cannot disagree about which control node runs a
step, nor about which wiring is a cycle. The answer follows from the wiring
alone: it is the same for every order of a workflow's node list and edge
list, with the one exception :func:`_owners` names. It also lists what would
lose a value without a word: the links by which a step reads a result of the
loop or try/catch node it runs in, which exists only after that node has ended,
and the steps that the passes of two separate loops feed. Neither side runs such
a workflow.
"""

from __future__ import annotations

from collections.abc import Callable, Container, Iterable, Mapping
from typing import Any, NamedTuple

from bionodulo.workflow.graph import EdgeRef, edge_source, edge_source_port, edge_target, edge_target_port, reachable
from bionodulo.workflow.ui_nodes import node_flag

LOOP_BODY_PORTS = ("iteration",)
TRY_CATCH_PORTS = ("try", "catch")
# The inputs of a control node a body hands its result back on, by kind of
# control node. The engine reads them on a node of that kind also where the
# node's class does not declare them, and on no other kind: a link into
# ``body_result`` of a try/catch node is read by nothing.
LOOP_RESULT_INPUTS = frozenset({"body_result", "_body_result"})
PARALLEL_RESULT_INPUTS = frozenset({"_parallel_results", "body_result", "_body_result"})
TRY_CATCH_RESULT_INPUTS = frozenset({"_try_result", "_catch_result"})


class OwnResultRead(NamedTuple):
    """The node *reader*, somewhere in the body of *control*, has a link from its *output*, which that body never gets."""

    reader: str
    control: str
    output: str


class MeetingStep(NamedTuple):
    """The passes of *loops*, sorted by id and none of them inside another, all feed the node *step*."""

    step: str
    loops: tuple[str, ...]


class ControlBodies(NamedTuple):
    """What the loop and try/catch nodes of one workflow level run themselves, and what is left to the outer graph.

    *loop_bodies* holds, per loop node, what it runs in every pass: its
    steps and the providers it pulled in. Every loop node is a key, also one
    whose body is empty. *branches* holds the ``try`` and the ``catch``
    branch of every try/catch node.

    *steps* is what a control node reaches by itself and runs: a loop's body
    without the providers it pulled in, both branches of a try/catch node.
    *owner_of* names, for every node a control node runs, that control node.

    *outer* are the nodes of the outer graph: those no control node runs,
    and the pulled-in providers that run there as well. *waits* lists
    ``(provider, control node)`` for every outer node that a step somewhere
    inside that outer control node reads: the control node has to wait for
    it. *circled* are the control nodes that sit in each other's body, which
    nothing can start.

    *own_results* are the links that can never carry a value, because the
    outputs of a loop other than ``iteration`` exist only after its last
    pass, and those of a try/catch node other than the one that starts the
    branch only after it has ended (:func:`_reads_of_own_results`).

    *meeting_steps* are the steps where the passes of separate loops meet
    (:func:`_steps_of_separate_loops`).
    """

    loop_bodies: dict[str, set[str]]
    branches: dict[str, dict[str, set[str]]]
    steps: dict[str, set[str]]
    owner_of: dict[str, str]
    outer: set[str]
    waits: list[tuple[str, str]]
    circled: set[str]
    own_results: list[OwnResultRead]
    meeting_steps: list[MeetingStep]

    @property
    def try_catch_regions(self) -> dict[str, set[str]]:
        """try/catch node id -> both of its branches together."""
        return {control_id: _together(branches) for control_id, branches in self.branches.items()}

    @property
    def bodies(self) -> dict[str, set[str]]:
        """control node id -> everything it runs, loops and try/catch nodes together."""
        return {**self.loop_bodies, **self.try_catch_regions}


def _together(branches: Mapping[str, set[str]]) -> set[str]:
    """Both branches of a try/catch node."""
    return set().union(*branches.values())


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


class _Wiring:
    """One workflow level as the walks read it: its control nodes, and its links indexed once.

    *nodes* are the nodes that run (no note, no frame), by id. *links* is
    every link of the level in any shape a workflow writes, also one that
    names only one of its ends: the node such a link goes into is no source
    without inputs. *node_class* gives the class of a node id, or None.
    """

    def __init__(self, nodes: Mapping[str, Any], links: Iterable[Any], node_class: Callable[[str], Any]) -> None:
        self.nodes = nodes
        self.node_class = node_class
        # The ports that start a control node's own body, by control node, in the order of the node list.
        self.body_ports: dict[str, tuple[str, ...]] = {}
        for node_id in nodes:
            found = node_class(node_id)
            if executes_loop_body(found):
                self.body_ports[node_id] = LOOP_BODY_PORTS
            elif executes_try_catch_branches(found):
                self.body_ports[node_id] = TRY_CATCH_PORTS
        self.links: list[EdgeRef] = []
        self.ends: list[tuple[str, str]] = []
        self.into: dict[str, list[tuple[str, str]]] = {}
        self.out_of: dict[str, list[tuple[str, str]]] = {}
        for link in links:
            source, target = edge_source(link), edge_target(link)
            source_port, target_port = edge_source_port(link), edge_target_port(link)
            self.links.append(EdgeRef(source, source_port, target, target_port))
            self.ends.append((source, target))
            self.into.setdefault(target, []).append((source, target_port))
            self.out_of.setdefault(source, []).append((source_port, target))
        self._reaches: dict[str, set[str]] = {}

    def is_loop(self, node_id: str) -> bool:
        return self.body_ports.get(node_id) is LOOP_BODY_PORTS

    def is_off(self, node_id: str) -> bool:
        """Whether *node_id* is muted or bypassed itself."""
        return any(node_flag(self.nodes[node_id], flag) for flag in ("muted", "bypassed"))

    def walk(self, control_id: str, ports: tuple[str, ...], *, through_nested: bool = True) -> set[str]:
        """The nodes downstream of the body *ports* of a control node.

        The walk never enters the control node itself, so a link back into it
        does not pull it into its own body. It passes a loop or try/catch node
        nested in the body by that node's ordinary outputs only: what follows
        the ports that start the nested node's own body belongs to the nested
        node, which runs it itself. Without *through_nested* a nested control
        node is reached and not passed.

        This is what the control node reaches, not yet its body: a step of a
        nested node that also reads a value of this body is reached from here
        as well, and through its link back into the nested node the walk finds
        that the nested node belongs in this body. :func:`find_loop_body` and
        :func:`find_try_catch_branch` leave such a step to the nested node.
        """
        found: set[str] = set()
        pending = [target for port, target in self.out_of.get(control_id, ()) if port in ports]
        while pending:
            node_id = pending.pop()
            if node_id == control_id or node_id in found or node_id not in self.nodes:
                continue
            found.add(node_id)
            own_ports = self.body_ports.get(node_id, ())
            if own_ports and not through_nested:
                continue
            pending.extend(target for port, target in self.out_of.get(node_id, ()) if port not in own_ports)
        return found

    def branch_reach(self, control_id: str, branch_port: str, return_port: str) -> set[str]:
        """What one branch of a try/catch node reaches: its walk, narrowed to what a handed-back result is made from."""
        downstream = self.walk(control_id, (branch_port,))
        return_sources = {
            source for source, port in self.into.get(control_id, ()) if port == return_port and source in downstream
        }
        if not return_sources:
            return downstream
        made_from = {
            target: [source for source, _port in self.into.get(target, ()) if source in downstream]
            for target in downstream
        }
        return reachable(return_sources, made_from)

    def reach(self, control_id: str) -> set[str]:
        """What a loop or try/catch node reaches by itself (both branches of a try/catch node)."""
        if control_id not in self._reaches:
            if self.is_loop(control_id):
                self._reaches[control_id] = self.walk(control_id, LOOP_BODY_PORTS)
            else:
                self._reaches[control_id] = _together(
                    {branch: self.branch_reach(control_id, branch, _RETURN_PORT[branch]) for branch in TRY_CATCH_PORTS}
                )
        return self._reaches[control_id]

    def own_steps(self, control_id: str, own: set[str]) -> set[str]:
        """*own*, what *control_id* reaches, without the nodes a control node nested among them runs itself."""
        reached = {control_id: own}
        pending = list(own)
        while pending:
            node_id = pending.pop()
            if node_id not in reached and node_id in self.body_ports:
                reached[node_id] = self.reach(node_id)
                pending.extend(reached[node_id])
        return innermost_bodies(reached)[control_id]

    def loop_steps(self, loop_id: str) -> set[str]:
        return self.own_steps(loop_id, self.reach(loop_id))

    def branch(self, control_id: str, branch_port: str, return_port: str) -> set[str]:
        # Narrowed to what the result is made from first, and only then
        # without the nested bodies: a branch step that only a nested body
        # reads is part of what the result is made from through that body.
        return self.own_steps(control_id, self.branch_reach(control_id, branch_port, return_port))

    def feeding(self, loop_id: str) -> set[str]:
        """The nodes with a link into an input of the loop node itself, a link that hands back a body's result aside."""
        result_inputs = control_result_inputs(self.node_class(loop_id), self.nodes[loop_id].get("type"))
        return {source for source, port in self.into.get(loop_id, ()) if port not in result_inputs}

    def loop_body(self, loop_id: str, steps: set[str], reads_loop_state: Callable[[str], bool]) -> set[str]:
        """*steps* of a loop and the providers the loop pulls into its body: what it runs in every pass.

        State providers: nodes that declare the hidden ``_loop_state`` input
        (e.g. read-only counter_accumulator readers) but sit upstream of the
        body's ``iteration`` frontier. Evaluated once outside, they can never
        see the accumulator the body writes, so loop-carried state (best
        candidate, policy) silently resets to the initial value every
        iteration. Pulled into the body, they re-run per iteration with the
        live loop state injected.

        Pure sources (no incoming link, e.g. constants) that feed the body
        join too: without them, their links vanish in body context and the
        input silently falls back to another provider (the foreach item).
        A pure source the loop node reads itself stays outside: it is an
        input of the loop, which the body steps read from the level around
        the pass like any other outer value. Pulled in, it would no longer
        feed the loop node (a For Each without items), and a constant must
        never become the value a While loop is handed back after a pass. A
        source wired into the loop's result input alone is no input of the
        loop: it stays the result every pass hands back.

        A provider joins when it feeds a step or a provider that joined
        before it, until nothing joins: what a pulled-in reader reads is in
        the body with it, whichever link is listed first. One that reads the
        loop node or one of its *steps* stays outside (a merge node that
        feeds the loop's value input): it would add a feedback link inside
        the body. Reading a provider that was pulled in is no such reading.
        """
        feeds_the_loop_node = self.feeding(loop_id)
        fed_by_the_loop = {target for source in (loop_id, *steps) for _port, target in self.out_of.get(source, ())}
        body = set(steps)
        pending = list(steps)
        while pending:
            for provider, _port in self.into.get(pending.pop(), ()):
                if provider in body or provider == loop_id or provider not in self.nodes or self.is_loop(provider):
                    continue
                if not reads_loop_state(provider) and (provider in self.into or provider in feeds_the_loop_node):
                    continue
                if provider in fed_by_the_loop:
                    continue
                body.add(provider)
                pending.append(provider)
        return body

    def in_each_other_s_reach(self) -> set[str]:
        """The control nodes on a circle of "the walk of this one reaches that one".

        The walk starts at a control node's body ports and stops at the
        first control node it meets on a path, and a try branch is not
        narrowed to what its result is made from. So a step of a try branch
        wired into an input of the loop that runs the try/catch node puts
        the two on a circle, whether the branch's result is made from that
        step or not. Walking on through a nested control node would also
        refuse workflows in which a step beside a badly wired loop does its
        work.
        """
        meets = {
            control_id: self.walk(control_id, ports, through_nested=False).intersection(self.body_ports)
            for control_id, ports in self.body_ports.items()
        }
        return {control_id for control_id, met in meets.items() if control_id in reachable(met, meets)}


_RETURN_PORT = {"try": "_try_result", "catch": "_catch_result"}


def find_loop_body(
    loop_node_id: str,
    links: Iterable[Any],
    nodes: Mapping[str, Any],
    node_class: Callable[[str], Any],
    reads_loop_state: Callable[[str], bool],
) -> set[str]:
    """The nodes one loop node runs in every pass.

    What its walk reaches, without the nodes a loop or try/catch node nested
    among them runs itself, and with the providers it pulls in. The same set
    :func:`control_bodies` gives for the loop, for a caller that asks about
    one loop only.
    """
    wiring = _Wiring(nodes, links, node_class)
    return wiring.loop_body(loop_node_id, wiring.loop_steps(loop_node_id), reads_loop_state)


def find_try_catch_branch(
    control_node_id: str,
    branch_port: str,
    return_port: str,
    links: Iterable[Any],
    nodes: Mapping[str, Any],
    node_class: Callable[[str], Any],
) -> set[str]:
    """The nodes of one branch of a try/catch node.

    Everything downstream of the branch port, or, when the branch hands a
    result back, only what that result is made from. The body of a loop or
    try/catch node nested in the branch is not part of it, also where one of
    its steps reads a value of the branch.
    """
    return _Wiring(nodes, links, node_class).branch(control_node_id, branch_port, return_port)


def control_bodies(
    nodes: Mapping[str, Any],
    links: Iterable[Any],
    node_class: Callable[[str], Any],
    reads_loop_state: Callable[[str], bool],
    list_inputs: Callable[[str], Container[str]],
) -> ControlBodies:
    """Find what every loop and try/catch node among *nodes* runs itself, and what is left to the outer graph.

    *nodes* are the nodes that run (no note, no frame), by id, and *links*
    every link of the level, also one that does not name both its ends.
    *node_class* gives the class of a node id (None when there is none),
    *reads_loop_state* says whether that class declares the hidden input
    ``_loop_state``, and *list_inputs* names the inputs that gather the values
    of all their links.

    A body is what the walk from the control node's body ports reaches
    (``_Wiring.walk``). A node the walks of two nested control nodes both
    reach (a step of an inner loop that also reads a value of the loop
    around it) belongs to the innermost one (:func:`innermost_bodies`); a
    try branch that hands a result back is only what that result is made
    from; a loop also runs the providers it pulls in.
    """
    wiring = _Wiring(nodes, links, node_class)
    loop_ids = [control_id for control_id in wiring.body_ports if wiring.is_loop(control_id)]
    # The loops before the try/catch nodes, each kind in the order of the node list: see _owners.
    steps = {loop_id: wiring.loop_steps(loop_id) for loop_id in loop_ids}
    loop_bodies = {loop_id: wiring.loop_body(loop_id, steps[loop_id], reads_loop_state) for loop_id in loop_ids}
    branches: dict[str, dict[str, set[str]]] = {}
    for control_id in wiring.body_ports:
        if control_id not in steps:
            branches[control_id] = {
                branch: wiring.branch(control_id, branch, _RETURN_PORT[branch]) for branch in TRY_CATCH_PORTS
            }
            steps[control_id] = _together(branches[control_id])
    inside = {
        control_id: reachable({control_id}, {other: own & steps.keys() for other, own in steps.items()}) - {control_id}
        for control_id in steps
    }
    off = {control_id for control_id in steps if wiring.is_off(control_id)}
    off |= {control_id for control_id in steps if any(control_id in inside[around] for around in off)}
    # A loop that does not run comes after those that do. A step that a loop beside it reaches as well is then a step of
    # that one, and the link from the loop that is off leaves its body: it carries nothing, so the step is skipped and
    # says why. The loops go by id beyond that, so the order of the node list decides nothing between them.
    first_loops = sorted(loop_ids, key=lambda loop_id: (loop_id in off, loop_id))
    owner_of = _owners(loop_bodies, {control_id: steps[control_id] for control_id in dict.fromkeys([*first_loops, *steps])})
    # Control nodes that each sit in the other's body have no node that
    # starts them: a run would end "completed" with none of them run.
    circled = nested_in_themselves(owner_of) | wiring.in_each_other_s_reach()

    behind_the_loop = {loop_id: wiring.reach(loop_id) for loop_id in loop_ids}
    # A provider a loop pulled into its body (a constant, a state reader)
    # depends on nothing the loop hands out, so a node outside the body may
    # read it as well: it then also runs once in the outer graph.
    shared = {
        source
        for source, target in wiring.ends
        if _leaves_the_body(source, target, owner_of) and source not in behind_the_loop.get(owner_of[source], nodes)
    }
    shared |= _state_readers_beside_their_loop(
        wiring, loop_bodies, branches, owner_of, behind_the_loop, reads_loop_state
    )
    # Whatever runs in the outer graph this way takes along the providers it
    # reads that a loop pulled in like it (the constant behind a state
    # reader), whichever loop that is: left behind, they would not exist at
    # the level the node now also runs in.
    shared = reachable(shared, _pulled_in_providers(wiring, loop_bodies, branches, behind_the_loop))
    outer = {node_id for node_id in nodes if node_id not in owner_of or node_id in shared}
    return ControlBodies(
        loop_bodies=loop_bodies,
        branches=branches,
        steps=steps,
        owner_of=owner_of,
        outer=outer,
        waits=_control_ordering_links(outer, wiring.ends, owner_of),
        circled=circled,
        # Two control nodes in each other's body are refused first, and have no body to be inside of.
        own_results=[] if circled else _reads_of_own_results(wiring, branches, owner_of, list_inputs),
        meeting_steps=[] if circled else _steps_of_separate_loops(wiring, steps, inside, off),
    )


def _owners(loop_bodies: Mapping[str, set[str]], steps: Mapping[str, set[str]]) -> dict[str, str]:
    """node id -> the control node that runs it.

    A node is run by the control node in whose *steps* it is, never by a
    loop that only pulled it in. A provider that loops only pulled in (it is
    in a loop's body and in no control node's steps) is run by the outermost
    of those loops, the one none of the others is around; of loops side by
    side, by the one whose id sorts first. So such a provider runs in the
    outer graph only when a node outside all those loops reads it, or when
    its own loop node needs it to start.

    Where two control nodes of which neither is inside the other both reach
    a node by themselves, the first one of *steps* has it: loops come before
    try/catch nodes. Two loops are refused where the step would run
    (:func:`_steps_of_separate_loops`); a loop beside a try/catch node is not.
    Between two try/catch nodes the answer follows the order of the node list,
    for that shape alone: which of them should run the step is not decided by
    the wiring.
    """
    owner_of: dict[str, str] = {}
    for control_id, own in steps.items():
        for node_id in own:
            owner_of.setdefault(node_id, control_id)

    pulled_in_by: dict[str, list[str]] = {}
    for loop_id, body in loop_bodies.items():
        for node_id in body:
            if node_id not in owner_of:
                pulled_in_by.setdefault(node_id, []).append(loop_id)
    of_the_providers: dict[str, str] = {}
    for node_id, loop_ids in pulled_in_by.items():
        outermost = [loop_id for loop_id in loop_ids if not set(loop_ids).intersection(_around(loop_id, owner_of))]
        of_the_providers[node_id] = min(outermost or loop_ids)
    return {**owner_of, **of_the_providers}


def _around(node_id: str, owner_of: Mapping[str, str]) -> list[str]:
    """The control nodes around *node_id*, the innermost first."""
    found: list[str] = []
    owner = owner_of.get(node_id)
    while owner is not None and owner not in found:
        found.append(owner)
        owner = owner_of.get(owner)
    return found


def branches_that_run(
    node_id: str, control_id: str, branches: Mapping[str, Mapping[str, set[str]]], owner_of: Mapping[str, str]
) -> tuple[str, ...]:
    """The branches of the try/catch node *control_id* in which *node_id* runs, however deep in a control node there.

    Both for a step the two branches share, none for a node outside them and for a loop's *control_id*.
    """
    direct = next((step for step in (node_id, *_around(node_id, owner_of)) if owner_of.get(step) == control_id), None)
    return tuple(name for name, steps in branches.get(control_id, {}).items() if direct in steps)


def _reads_of_own_results(
    wiring: _Wiring,
    branches: Mapping[str, Mapping[str, set[str]]],
    owner_of: Mapping[str, str],
    list_inputs: Callable[[str], Container[str]],
) -> list[OwnResultRead]:
    """The links by which a node in the body of a loop or try/catch node, at any depth, reads what that body never gets.

    While a pass runs, a loop has handed out its ``iteration`` and nothing
    else, and a try/catch node the output that starts the branch: the reader
    would run on the value it holds itself, every time and without a word. A
    link that names no output of the control node carries nothing either.

    Not listed is a link that does no such harm: into a node that does not
    run, being muted or bypassed itself or by a control node around it; into
    an input a control node takes its body's result on, which the engine
    fills from that body only; and into an input that another link fills in
    the same pass, unless it gathers a list, which would come out short. A
    step that the reader itself runs fills nothing in that sense: it hands
    its value back for the reader's next pass, and the first one starts
    without it.
    """

    def handed_out(control_id: str, reader: str) -> tuple[str, ...]:
        if wiring.is_loop(control_id):
            return LOOP_BODY_PORTS
        return branches_that_run(reader, control_id, branches, owner_of)

    empty: list[EdgeRef] = []
    filled_from: dict[tuple[str, str | None], list[str]] = {}
    for link in wiring.links:
        if (
            link.source in wiring.body_ports
            and link.source in _around(link.target, owner_of)
            and link.source_port not in handed_out(link.source, link.target)
        ):
            empty.append(link)
        else:
            filled_from.setdefault((link.target, link.target_port), []).append(link.source)

    def runs(node_id: str) -> bool:
        return not any(wiring.is_off(member) for member in (node_id, *_around(node_id, owner_of)))

    found: set[OwnResultRead] = set()
    for link in empty:
        reader = link.target
        if link.target_port in control_result_inputs(wiring.node_class(reader), wiring.nodes[reader].get("type")):
            continue
        others = filled_from.get((reader, link.target_port), ())
        filled = any(source in wiring.nodes and reader not in _around(source, owner_of) for source in others)
        if filled and link.target_port not in list_inputs(reader):
            continue
        if runs(reader):
            found.add(OwnResultRead(reader, link.source, str(link.source_port)))
    return sorted(found)


# What the step of a branch can read of its own try/catch node, by the branch.
_BRANCH_INPUT = {
    "try": "output 'try' of '{control}', the value this attempt starts from",
    "catch": "output 'catch' of '{control}', the input and the error the try branch ended with",
}


def own_result_text(read: OwnResultRead, control: ControlBodies) -> str:
    """Why a workflow with *read*, one of the ``own_results`` of *control*, is refused, and what to do instead."""
    reader, around, output = read
    if around in control.loop_bodies:
        return (
            f"Node '{reader}' is inside the loop '{around}' and reads its output '{output}', which exists "
            f"only after the last pass: use output 'iteration' of '{around}', the item or value of the current pass, "
            f"or move '{reader}' behind the loop"
        )
    runs_in = branches_that_run(reader, around, control.branches, control.owner_of)
    place = f"in the {runs_in[0]} branch" if len(runs_in) == 1 else "in both branches"
    instead = " or ".join(_BRANCH_INPUT[branch].format(control=around) for branch in runs_in)
    if output in TRY_CATCH_PORTS:
        return (
            f"Node '{reader}' is {place} of '{around}' and reads its output '{output}', which only the steps of the "
            f"{output} branch get: use {instead}, or move '{reader}' to the {output} branch"
        )
    return (
        f"Node '{reader}' is {place} of '{around}' and reads its output '{output}', which exists only after "
        f"'{around}' has ended: use {instead}, or move '{reader}' behind '{around}'"
    )


def _steps_of_separate_loops(
    wiring: _Wiring, steps: Mapping[str, set[str]], inside: Mapping[str, set[str]], off: Container[str]
) -> list[MeetingStep]:
    """The steps that get values from the passes of two loops of which neither is inside the other.

    Only one of the loops can run such a step, and it would run there without
    the value of the other. Named is the step where the loops meet, not every
    step behind it: one that a link from each of them reaches directly or
    through steps of that loop alone. A bypassed step hands on what it was
    given, so there the loops meet in the step that reads it.

    A loop in which the step sits by way of a try/catch node counts as well. A
    loop beside a try/catch node that is in no loop of its own does not.
    Neither does a loop that does not run, being muted or bypassed itself or by
    a control node around it, and a step so marked is not listed. *inside* names
    the control nodes in the body of each control node, at any depth, and *off*
    those that do not run.

    Read from *steps* and not from the owners, whose choice for just these
    steps follows the order of the node list.
    """
    runners: dict[str, list[str]] = {}
    for control_id, own in steps.items():
        for node_id in own:
            runners.setdefault(node_id, []).append(control_id)
    if all(len(found) < 2 for found in runners.values()):
        return []

    running = {control_id for control_id in steps if control_id not in off}

    def loops_that_run(control_ids: Iterable[str]) -> set[str]:
        """The innermost loops around what *control_ids* run, a loop itself included."""
        found: set[str] = set()
        for control_id in running.intersection(control_ids):
            around = {control_id} if wiring.is_loop(control_id) else {
                loop_id for loop_id in running if wiring.is_loop(loop_id) and control_id in inside[loop_id]
            }
            found |= {loop_id for loop_id in around if not around & inside[loop_id]}
        return found

    def separate(loop_ids: set[str]) -> set[str]:
        """Those of *loop_ids* that have another one beside them, neither being inside the other."""
        return {
            one
            for one in loop_ids
            if any(one != other and one not in inside[other] and other not in inside[one] for other in loop_ids)
        }

    shared = {node_id: loops for node_id, found in runners.items() if (loops := separate(loops_that_run(found)))}
    into: dict[str, list[EdgeRef]] = {}
    for link in wiring.links:
        if link.target in shared:
            into.setdefault(link.target, []).append(link)

    def brought_into(node_id: str, seen: frozenset[str] = frozenset()) -> set[str]:
        """The loops whose passes a link into *node_id* brings a value of, without passing another shared step."""
        found: set[str] = set()
        for link in into.get(node_id, ()):
            source = link.source
            if source in wiring.body_ports and link.source_port in wiring.body_ports[source]:
                found |= loops_that_run([source])
            elif source not in shared:
                found |= loops_that_run(runners.get(source, ()))
            elif source not in seen and node_flag(wiring.nodes[source], "bypassed"):
                found |= brought_into(source, seen | {node_id})
        return found

    return sorted(
        MeetingStep(node_id, tuple(sorted(loops)))
        for node_id, loops in shared.items()
        if not wiring.is_off(node_id) and separate(brought_into(node_id))
    )


def meeting_step_text(meeting: MeetingStep) -> str:
    """Why a workflow with *meeting* is refused, and what to do instead."""
    *others, last = [f"'{loop_id}'" for loop_id in meeting.loops]
    return (
        f"Node '{meeting.step}' gets values from the passes of the loops {', '.join(others)} and {last}, which are not "
        "inside each other, so no pass has all of them: put one loop inside the other by connecting a value of the outer "
        f"loop's pass to the inner loop, or let '{meeting.step}' read output 'results' of one of the loops instead"
    )


def _leaves_the_body(source: str, target: str, owner_of: Mapping[str, str]) -> bool:
    owner = owner_of.get(source)
    if owner is None or target == owner:
        return False
    seen: set[str] = set()
    while target in owner_of and target not in seen:
        seen.add(target)
        target = owner_of[target]
        if target == owner:
            return False
    return True


def leaves_its_body(edge: Any, owner_of: Mapping[str, str]) -> bool:
    """Whether *edge* starts at a body node and ends outside the body that node runs in.

    The link back into the control node is how the body hands on its result,
    and a body nested deeper inside reads the bodies around it: neither
    leaves.
    """
    return _leaves_the_body(edge_source(edge), edge_target(edge), owner_of)


def _control_ordering_links(
    outer: Container[str],
    ends: Iterable[tuple[str, str]],
    owner_of: Mapping[str, str],
) -> list[tuple[str, str]]:
    """``(provider, control node)`` for every outer node a body node of that control node reads from.

    A control node resolves the inputs of its body nodes from the outputs of
    the outer graph while it runs. The link from such a provider into the
    body is not a link of the outer graph, so without these pairs nothing
    makes the control node wait for the provider, and the body can read an
    output that has not landed yet. The reader may sit in the body of a
    control node nested in that body, at any depth: the control node that
    waits is the outer one that runs it all. A provider a loop pulls into
    its body is not an outer node and gets no pair.
    """
    pairs: list[tuple[str, str]] = []
    for source, target in ends:
        if source not in outer:
            continue
        runner = runner_in(outer, target, owner_of)
        if runner is not None and runner != source:
            pairs.append((source, runner))
    return pairs


def _state_readers_beside_their_loop(
    wiring: _Wiring,
    loop_bodies: Mapping[str, set[str]],
    branches: Mapping[str, dict[str, set[str]]],
    owner_of: Mapping[str, str],
    behind_the_loop: Mapping[str, set[str]],
    reads_loop_state: Callable[[str], bool],
) -> set[str]:
    """The state readers a loop pulled into its body that also feed the loop node itself.

    Such a node runs in every pass, where it sees the loop's state. The loop
    node needs its value before the first pass as well (the items of a For
    Each, the starting value of a While), so it also runs once at the level
    the loop node runs in. A reader that only hands the body's result back
    gives the loop nothing to start from and stays as it is. What such a
    node reads is not looked at here: :func:`control_bodies` takes that
    along for every node that also runs in the outer graph.

    A reader the control node around the loop already runs is left alone:
    that body runs it at the loop node's level, and one more run in the
    outer graph could miss inputs that exist only inside that body.
    """
    beside: set[str] = set()
    for loop_id, body in loop_bodies.items():
        feeders = {provider for provider in wiring.feeding(loop_id) & body if reads_loop_state(provider)}
        if not feeders:
            continue
        around = owner_of.get(loop_id)
        if around is None:
            runs_already: set[str] = set()
        elif around in loop_bodies:
            runs_already = loop_bodies[around]
        else:
            runs_already = _together(branches[around])
        beside |= feeders - behind_the_loop[loop_id] - runs_already
    return beside


def _pulled_in_providers(
    wiring: _Wiring,
    loop_bodies: Mapping[str, set[str]],
    branches: Mapping[str, dict[str, set[str]]],
    behind_the_loop: Mapping[str, set[str]],
) -> dict[str, list[str]]:
    """node id -> the providers it reads that a loop pulled into its body as well.

    The two need not sit in the body of the same loop: a list that also
    feeds a step of the loop around is held by that loop, while the reader
    behind it is held by the loop inside.

    Only where nothing a control node hands out reaches either end of the
    link. A node behind a loop or in a try/catch branch stays a step of
    that body when a loop nested there pulled it in as well: taken along
    into the outer graph it would wait for the control node that runs it,
    while that control node waits for the node that took it along.
    """
    reached: set[str] = set().union(
        *behind_the_loop.values(),
        *(branch for of_one_node in branches.values() for branch in of_one_node.values()),
    )
    pulled_in: set[str] = set().union(*loop_bodies.values()) - reached
    reads: dict[str, list[str]] = {}
    for source, target in wiring.ends:
        if source in pulled_in and target in pulled_in:
            reads.setdefault(target, []).append(source)
    return reads


def body_ordering_links(
    body: Container[str],
    links: Iterable[Any],
    owner_of: Mapping[str, str] | None,
) -> list[tuple[str, str]]:
    """``(source, reader)`` for every link that makes one node of *body* wait for another, in the order of *links*.

    The reader is the node the link goes into, or, with *owner_of*, the
    control node of *body* that runs that node somewhere inside its own
    body: a step nested deeper reads the bodies around it, and nothing else
    orders the two. A link from a node into itself is listed, so that the
    body it is in has no order.
    """
    pairs: list[tuple[str, str]] = []
    for link in links:
        source, target = edge_source(link), edge_target(link)
        if source not in body:
            continue
        if target in body:
            pairs.append((source, target))
        elif owner_of is not None:
            runner = runner_in(body, target, owner_of)
            if runner is not None and runner != source:
                pairs.append((source, runner))
    return pairs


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
