"""Workflow validation for BioNodulo.

Checks that a workflow can be read, its node types exist, its links join
ports that exist, it has no cycles and every required input is fed. The
editor's Validate, ``POST /api/workflow/validate``, ``POST /api/runs`` and the
assistant all use :func:`validate_workflow` (a run through
:func:`validate_for_run`, as do a retry, a due trigger and the start-up
recovery), so a workflow one of them accepts the others accept.

Every error is reported twice: as a line of text in ``errors`` and as an entry
``{code, message, input?}`` in ``node_errors`` (keyed by the node it concerns)
or ``graph_errors``. The codes are stable; the editor marks nodes by them:

========================== =====================================================
missing_required_input     a required port nothing feeds (``input`` names it)
missing_required_value     a required parameter without a value, or any input that holds
                           only ``***`` where a credential belongs, or an
                           address its step cannot fetch (``input``)
unregistered_type          a node type the catalogue does not have
unknown_port               a link from or into a port the node does not have
invalid_node_id            a node id that cannot be the name of a folder
duplicate_node_id          two nodes of one level with the same id, also after case folding
empty_node                 a node without data
invalid_node               a node that is not an object
missing_node_id            a node without an id
missing_type               a node without a type
invalid_type               a node whose type is not text
invalid_node_values        a node whose params, widgets or inputs is not an object, or a name
                           that is no R package in the list an R script step brings (``input``)
unknown_parameter          a ``{{name}}`` no workflow parameter defines
cycle                      a cycle, in the graph or inside a control node's body (``node_ids``
                           names the nodes of one circle, in link order), or a step inside a loop
                           that reads the results of that loop or a step that two separate loops
                           feed (both without ``node_ids``)
missing_subgraph_workflow  a subgraph node without its embedded workflow
invalid_subgraph_port      a subgraph port list that is malformed or names a missing node
semantic_violation         a link that breaks a declared data contract
invalid_nodes              ``nodes`` is neither a list nor an object
invalid_edges              ``edges`` is not a list
invalid_edge               a link that is not an object or does not name both its ends
invalid_parameter          a malformed workflow parameter definition
unknown_node               a link to or from a node the workflow does not have
unknown_target_node        a run of selected nodes names a node the workflow does not have
subgraph_too_deep          subgraphs nested deeper than ``MAX_SUBGRAPH_DEPTH``
========================== =====================================================

An error of a node inside a subgraph is reported on the subgraph node, with
its own code and the message prefixed by the subgraph.
"""

from __future__ import annotations

import fnmatch
import logging
import re
from collections import Counter
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from typing import Any, NamedTuple

from bionodulo.core.credentials import REDACTED, is_only_a_mask, parse_json_container, redact_tree
from bionodulo.core.older_inputs import held_values, in_two_words, is_empty, older_inputs, told
from bionodulo.core.paths import plain_name_problem, printable_name
from bionodulo.workflow.control_flow import (
    body_ordering_links,
    control_result_inputs,
    meeting_step_text,
    own_result_text,
)
from bionodulo.workflow.graph import (
    EdgeRef,
    WorkflowGraph,
    broken_link_text,
    cycle_message,
    cycle_path,
    edge_ref,
    edge_source,
    edge_target,
    listed_edges,
    topological_order,
    cycle_nodes,
    upstream_nodes,
)
from bionodulo.workflow.ui_nodes import WIDGET_TYPES, is_parameter_spec, is_ui_only, node_flag, port_types

logger = logging.getLogger(__name__)

WORKFLOW_PARAMETER_REFERENCE_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*\}\}")
NODE_LOCAL_TEMPLATE_FIELDS = {
    "custom_prompt",
    "custom_script",
    "prompt",
    "system_prompt",
    "template",
    "workflow_template",
}

SUBGRAPH_NODE_TYPE = "subgraph"
# The executor injects this workflow parameter into every subgraph's inner
# execution, so inner nodes may bind {{subgraph_seed}} without a declaration.
SUBGRAPH_IMPLICIT_PARAMETERS = frozenset({"subgraph_seed"})
# Subgraph params whose contents are validated by the recursive inner pass
# rather than against the outer workflow's parameter set.
_SUBGRAPH_PARAM_KEYS = {"workflow", "input_ports", "output_ports"}
# A subgraph embedding itself (directly or transitively) would recurse
# forever; the executor has the same bound on nesting depth.
MAX_SUBGRAPH_DEPTH = 8


class Issue(NamedTuple):
    """One error: the node it concerns (None for the whole graph), its code, its text, the input and the circle it names.

    *node_ids* are the nodes of a circle, each feeding the next; one inside a
    subgraph is ``<subgraph id>/<node id>``.
    """

    node_id: str | None
    code: str
    message: str
    input: str | None = None
    node_ids: tuple[str, ...] = ()


@dataclass
class ValidationResult:
    """Result of workflow validation."""

    valid: bool = False
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    sorted_node_order: list[str] = field(default_factory=list)
    semantics: dict[str, Any] = field(default_factory=dict)
    node_errors: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    graph_errors: list[dict[str, Any]] = field(default_factory=list)


class _Report:
    """The issues and warnings of one workflow level, in the order they were found."""

    def __init__(self) -> None:
        self.issues: list[Issue] = []
        self.warnings: list[str] = []

    def node(
        self, node_id: str, code: str, message: str, input: str | None = None, *, node_ids: Iterable[str] = (),
    ) -> None:
        self.issues.append(Issue(node_id, code, message, input, tuple(node_ids)))

    def graph(self, code: str, message: str, *, node_ids: Iterable[str] = ()) -> None:
        self.issues.append(Issue(None, code, message, node_ids=tuple(node_ids)))

    def result(self, sorted_order: list[str], semantics: dict[str, Any]) -> ValidationResult:
        node_errors: dict[str, list[dict[str, Any]]] = {}
        graph_errors: list[dict[str, Any]] = []
        for issue in self.issues:
            entry: dict[str, Any] = {"code": issue.code, "message": issue.message}
            if issue.node_ids:
                entry["node_ids"] = list(issue.node_ids)
            if issue.node_id is None:
                graph_errors.append(entry)
                continue
            if issue.input is not None:
                entry["input"] = issue.input
            node_errors.setdefault(issue.node_id, []).append(entry)
        valid = not self.issues
        return ValidationResult(
            valid=valid,
            errors=[issue.message for issue in self.issues],
            warnings=self.warnings,
            sorted_node_order=sorted_order if valid else [],
            semantics=semantics,
            node_errors=node_errors,
            graph_errors=graph_errors,
        )


def validate_workflow(
    workflow: dict[str, Any],
    registry: Any,
    *,
    extra_parameters: Iterable[str] = (),
    parameters: dict[str, Any] | None = None,
    uploaded: Collection[str] = (),
) -> ValidationResult:
    """Validate a workflow for structural and semantic correctness.

    *parameters* are the values a run gives the workflow parameters, None when
    they are not known, and *uploaded* the texts a cloud run replaces by an
    uploaded file; both only decide which addresses check 8 can judge.

    Checks:
    1. The workflow can be read: nodes are objects with ids, values are
       objects, links are a list and each names both its ends.
    2. Node ids are plain names, unique at their level also after case
       folding (see :func:`node_id_errors`), and node types are registered
       (``subgraph`` nodes instead carry an embedded workflow that is
       validated recursively with these same rules; UI-only nodes such as
       notes and group frames are never executed and are skipped). A step
       that will run and whose type was withdrawn is a warning with the
       reason, which also says so when that step can only fail.
    3. Links join nodes and ports that exist; two links into an input that
       takes one value are a warning, and so are a link from an output its
       node does not make with its settings and one whose declared types
       disagree for certain.
    4. No cycles (DAG); a loop or try/catch node's body is ordered on its own.
    5. Required inputs are connected, also through a port of the subgraph
       they are in, set or have defaults (a number counts
       only when it is one, not an empty text), and no input holds
       only ``***`` where a credential belongs (muted and bypassed nodes do
       not run and are not checked).
    6. ``{{name}}`` references name a workflow parameter or one of
       *extra_parameters* (the values a run supplies).
    7. The declared data contracts of the links hold.
    8. No step that is sure to run holds an address it cannot fetch; one in a
       tool step, which may open it by itself, is a warning.
    9. A number field that holds a text the step refuses, such as "50" from an
       older workflow, is a warning, and so are two different values for one
       input, one of them under a name it had before.
    10. A Retry step that lists a step which is not on its level, and a Filter
       Rows step that picks the rows of a group or loop the workflow does not
       have, are warnings. A check of selected steps leaves this out: it does
       not see the whole workflow.
    """
    report, graph, sorted_order = _check_level(workflow, registry, frozenset(extra_parameters), depth=0)
    _report_addresses(report, workflow, registry, parameters, uploaded)
    _report_masked_parameters(report, workflow, parameters)
    if graph is not None:
        _warn_of_names_without_a_step(report, workflow, registry)
    return _with_semantics(report, graph, sorted_order, workflow, registry)


def _with_semantics(
    report: _Report,
    graph: WorkflowGraph | None,
    sorted_order: list[str],
    workflow: dict[str, Any],
    registry: Any,
    fed_inputs: frozenset[tuple[str, str]] | None = None,
) -> ValidationResult:
    if graph is None:
        return report.result([], {})
    from bionodulo.workflow.semantic_checks import check_workflow_semantics

    semantics = check_workflow_semantics(workflow, registry=registry, graph=graph, fed_inputs=fed_inputs)
    for violation in semantics.violations:
        if violation.consumer_node in graph.nodes:
            report.node(violation.consumer_node, "semantic_violation", violation.explanation())
        else:
            report.graph("semantic_violation", violation.explanation())
    report.warnings.extend(semantics.warnings)
    return report.result(sorted_order, semantics.to_dict())


def _check_level(
    workflow: dict[str, Any],
    registry: Any,
    implicit_parameters: frozenset[str],
    *,
    depth: int,
    fed_inputs: frozenset[tuple[str, str]] | None = frozenset(),
    port_inputs: frozenset[tuple[str, str]] = frozenset(),
) -> tuple[_Report, WorkflowGraph | None, list[str]]:
    """The structural checks of one workflow level; the graph is None when its nodes cannot be read.

    ``fed_inputs`` are the inputs, as (node id, input), whose value a run takes from the level around a subgraph;
    None for the inside of a subgraph that does not run, whose values no run uses. ``port_inputs`` are then the inputs
    its ports lead to: what would come in there is not known, so none of them counts as empty.
    """
    report = _Report()
    if depth > MAX_SUBGRAPH_DEPTH:
        report.graph("subgraph_too_deep", f"Subgraph nesting exceeds the maximum depth of {MAX_SUBGRAPH_DEPTH}")
        return report, None, []

    nodes_raw = workflow.get("nodes", {})
    for node_id, code, message in _level_node_id_problems(nodes_raw):
        report.node(node_id, code, message)
    graph = WorkflowGraph.read(workflow, registry)
    if not isinstance(nodes_raw, (dict, list)):
        report.graph("invalid_nodes", "Invalid workflow: 'nodes' must be a dict or list")
        return report, None, []
    unreadable: set[str] = set()
    for problem in graph.problems:
        if problem.code in {"empty_node", "invalid_node", "invalid_type"} and problem.node_id is not None:
            unreadable.add(problem.node_id)
        if problem.code in {"empty_node", "invalid_node"} and problem.node_id is not None:
            continue  # reported in node order below, where an empty node always was
        if problem.node_id is None:
            report.graph(problem.code, problem.message)
        else:
            report.node(problem.node_id, problem.code, problem.message)
    problems_by_node = {
        problem.node_id: problem for problem in graph.problems if problem.code in {"empty_node", "invalid_node"}
    }

    nodes = graph.nodes
    parameter_names = _validate_workflow_parameters(workflow.get("parameters", []), report)
    if depth and fed_inputs is not None:
        # Nobody is asked for a parameter of a subgraph.
        _report_masked_parameters(report, workflow, {})

    # Check 1: All node types exist
    #
    # Imported here: the environment plan imports this module.
    from bionodulo.environments.plan import packages_for_script

    subgraph_orders: dict[str, list[str]] = {}
    for node_id, node in nodes.items():
        if node_id in problems_by_node:
            problem = problems_by_node[node_id]
            report.node(node_id, problem.code, problem.message)
            continue
        if node_id in unreadable:
            continue
        node_type = graph.node_type(node_id)
        if not node_type:
            report.node(node_id, "missing_type", f"Node '{node_id}' has no type")
            continue
        if is_ui_only(node_type):
            continue
        if node_type == SUBGRAPH_NODE_TYPE:
            given: set[str] | None = None
            if fed_inputs is not None and not _does_not_run(node) and not _held_by_a_part_that_does_not_run(
                graph, node_id
            ):
                given = {str(link.ref.target_port) for link in graph.incoming.get(node_id, ())}
                given |= graph.literal_input_names(node_id) | set(graph.values(node_id))
                given |= {name for inner_id, name in fed_inputs if inner_id == node_id}
            subgraph_orders[node_id] = _validate_subgraph_node(node_id, node, registry, report, depth, given)
            continue
        node_class = graph.node_class(node_id)
        if registry is not None and node_class is None:
            report.node(node_id, "unregistered_type", f"Node '{node_id}' uses unregistered type '{node_type}'")
            continue
        try:
            packages_for_script({**node, "id": node_id}, node_class)
        except ValueError as exc:
            # Also for a step that does not run: the environment is planned for every step of the workflow.
            report.node(node_id, "invalid_node_values", str(exc), node_class.R_PACKAGES_INPUT)
        if (
            getattr(node_class, "DEPRECATED", False)
            and fed_inputs is not None
            and not _does_not_run(node)
            and not _held_by_a_part_that_does_not_run(graph, node_id)
        ):
            # The editor finds the step, the reason and what follows from it in this sentence
            # (web/src/features/issues/engineIssues.ts).
            reason = str(getattr(node_class, "DEPRECATION_MESSAGE", "") or "").strip()
            if reason and _is_refused_as_withdrawn(node_class, graph.values(node_id)):
                reason = f"{reason} {_ALWAYS_FAILS}"
            report.warnings.append(f"Node '{node_id}' ({node_type}) was withdrawn" + (f": {reason}" if reason else ""))
        saved_version = _saved_node_version(node)
        registry_version = _registry_node_version(node_class)
        if saved_version and registry_version and saved_version != registry_version:
            report.warnings.append(
                f"Node '{node_id}' ({node_type}) was saved with version {saved_version} "
                f"but registry has {registry_version}"
            )
            migration = _matching_migration(node_class, saved_version)
            if migration:
                from_version = str(migration.get("from_version", "") or saved_version)
                to_version = str(migration.get("to_version", "") or registry_version)
                description = str(migration.get("description", "") or "No description provided.")
                report.warnings.append(
                    f"Node '{node_id}' ({node_type}) has a migration available from "
                    f"{from_version} to {to_version}: {description}"
                )

    # Check 2: Edges reference valid nodes and ports
    #
    # Imported here: the engine imports this module.
    from bionodulo.execution.engine.node_policy import error_output_ports

    control = graph.control
    for edge in graph.unreadable_edges:
        for end, label in ((edge_source(edge), "source"), (edge_target(edge), "target")):
            if end and end not in nodes:
                report.graph("unknown_node", f"Edge references unknown {label} node '{end}'")
    unknown_inputs: set[tuple[str, str]] = set()
    for link in graph.links:
        src, dst = link.ref.source, link.ref.target
        if src not in nodes:
            report.graph("unknown_node", f"Edge references unknown source node '{src}'")
        if dst not in nodes:
            report.graph("unknown_node", f"Edge references unknown target node '{dst}'")
        if src == dst:
            report.warnings.append(f"Self-loop on node '{src}'")

        target_port = link.ref.target_port
        if dst in nodes and target_port and target_port != "default":
            if graph.node_type(dst) == SUBGRAPH_NODE_TYPE:
                if target_port not in _subgraph_port_names(nodes[dst], "input_ports"):
                    report.node(
                        dst,
                        "unknown_port",
                        f"Edge into subgraph node '{dst}' references unknown input port '{target_port}'",
                        target_port,
                    )
            elif (dst, target_port) not in unknown_inputs and _input_is_unknown(graph, dst, target_port):
                # The engine hands the node a value under a name it does not
                # read, so the value would be dropped without a word.
                unknown_inputs.add((dst, target_port))
                report.node(
                    dst,
                    "unknown_port",
                    f"Edge into node '{dst}' ({graph.node_type(dst)}) references unknown input port '{target_port}'",
                    target_port,
                )

        source_port = link.ref.source_port
        if not source_port or source_port == "default" or src not in nodes:
            continue
        source_type = nodes[src].get("type", "")
        output_names: Iterable[Any]
        if graph.node_type(src) == SUBGRAPH_NODE_TYPE:
            # A subgraph's visible output ports are exactly its declared
            # output_ports (plus the executor-provided subgraph_dir).
            output_names = _subgraph_port_names(nodes[src], "output_ports") | {"subgraph_dir"}
        else:
            output_names = getattr(graph.node_class(src), "RETURN_NAMES", ()) or ()
        if output_names:
            output_names = {*output_names, *error_output_ports(nodes[src])}
        # Loop control nodes drive their body through a virtual ``iteration``
        # output the executor provides at run time; it is not part of the
        # node's declared RETURN_NAMES, so exempt it here.
        if src in control.loop_bodies and source_port == "iteration":
            output_names = ()
        if output_names and source_port not in {str(name) for name in output_names}:
            report.node(
                src,
                "unknown_port",
                f"Edge from node '{src}' ({source_type}) references unknown output port '{source_port}'",
            )
    _warn_of_links_into_one_value(graph, report)
    if fed_inputs is not None:
        _warn_of_types_that_disagree(graph, report)
        _warn_of_outputs_not_made(graph, fed_inputs, report)

    # Check 3: No cycles.
    #
    # Loop and try/catch control nodes own their bodies: the executor
    # re-runs body nodes inside the control node and rewires a feedback edge
    # (body -> control node) into loop state, so those nodes and edges never
    # form part of the outer DAG. The outer graph and each body are checked
    # as the run orders them: the same nodes, by the same links.
    refs = [link.ref for link in graph.links]
    position = {nid: index for index, nid in enumerate(nodes)}

    def in_order(node_ids: set[str]) -> tuple[list[str], list[EdgeRef]]:
        """The nodes of a body in the order of the node list, and the links the engine orders that body by."""
        listed = sorted(node_ids, key=position.__getitem__)
        out_of_the_body = (link.ref for nid in listed for link in graph.outgoing.get(nid, ()))
        pairs = body_ordering_links(node_ids, out_of_the_body, control.owner_of)
        return listed, [EdgeRef(source, None, reader, None) for source, reader in pairs]

    # The outer graph: a control node also waits for what the steps inside it read.
    outer_ids = [nid for nid in nodes if nid in control.outer]
    waits = [EdgeRef(provider, None, control_id, None) for provider, control_id in control.waits]
    held_back = cycle_nodes(outer_ids, [*refs, *waits])
    if held_back:
        report.graph(
            "cycle", f"Cycle detected: {cycle_message(held_back)}", node_ids=cycle_path(outer_ids, [*refs, *waits])
        )

    if control.circled:
        # Control nodes that each sit in the other's body: nothing starts them.
        # No circle is named where the bodies as they end up do not show one: a
        # try branch narrowed to its result can leave out the step that closed it.
        runs = [
            EdgeRef(control.owner_of[nid], None, nid, None)
            for nid in nodes if nid in control.circled and nid in control.owner_of
        ]
        report.graph(
            "cycle",
            f"Cycle detected: {cycle_message(control.circled)}",
            node_ids=cycle_path([nid for nid in nodes if nid in control.circled], runs),
        )

    # Not inside a subgraph that does not run: the engine never plans that level.
    if fed_inputs is not None:
        for read in control.own_results:
            report.node(read.reader, "cycle", own_result_text(read, control))
        for meeting in control.meeting_steps:
            report.node(meeting.step, "cycle", meeting_step_text(meeting))

    # The list of steps starts with the nodes no control node reaches by
    # itself. A provider a loop pulled into its body is one of them: it is
    # listed where it stands on the canvas, not among that loop's steps.
    in_a_body = set().union(*control.steps.values())
    sorted_order = topological_order([nid for nid in nodes if nid not in in_a_body and not graph.is_ui_only(nid)], refs)
    for control_id in sorted(control.steps):
        if control_id in control.loop_bodies:
            run_together = [control.loop_bodies[control_id]]
        else:
            run_together = [branch for branch in control.branches[control_id].values() if branch]
        for body in run_together:
            body_held_back = cycle_nodes(*in_order(body))
            if body_held_back:
                report.node(
                    control_id,
                    "cycle",
                    f"Cycle detected inside control body of '{control_id}': {cycle_message(body_held_back)}",
                    node_ids=cycle_path(*in_order(body)),
                )
                break
        sorted_order.extend(topological_order(*in_order(control.steps[control_id])))

    for subgraph_id, inner_order in sorted(subgraph_orders.items()):
        sorted_order.extend(f"{subgraph_id}/{inner_id}" for inner_id in inner_order)

    # Check 4: Required inputs connected, fed through a port of the subgraph, set or defaulted
    fed_from_outside = port_inputs if fed_inputs is None else fed_inputs
    for node_id in nodes:
        if node_id in unreadable or not nodes[node_id] or _does_not_run(nodes[node_id]):
            continue
        if fed_inputs is not None:
            _report_masks(graph, node_id, fed_inputs, report)
            _warn_of_values_without_a_shape(graph, node_id, fed_inputs, report)
            _warn_of_texts_for_numbers(graph, node_id, fed_inputs, report)
            _warn_of_two_words(graph, node_id, fed_inputs, report)
        required = (graph.input_types(node_id) or {}).get("required", {})
        if not isinstance(required, dict) or not required:
            continue
        connected = {link.ref.target_port for link in graph.incoming.get(node_id, ())}
        # Whether a NAME has a value at all, which is not the same question as
        # which value the run uses (graph.run_values): a required input whose
        # only entry is null or a bare type description is still missing, and
        # the person is stopped here instead of on a paid machine.
        values = graph.values(node_id)
        literal = graph.literal_inputs(node_id)
        older_names: dict[str, list[str]] = {}
        for older, entry in older_inputs(graph.node_class(node_id)).items():
            older_names.setdefault(entry.now, []).append(older)
        for in_name, spec in required.items():
            if in_name in connected or (node_id, str(in_name)) in fed_from_outside:
                continue
            # The run takes what stands under an older name of the input.
            if any(
                older in connected
                or (node_id, older) in fed_from_outside
                or not is_empty(literal.get(older, values.get(older)))
                for older in older_names.get(str(in_name), ())
            ):
                continue
            if _is_a_number_without_default(spec):
                # An empty text is no number: the run refuses the step. In a
                # part that does not run no value is judged.
                if fed_inputs is None:
                    continue
                if literal.get(in_name, values.get(in_name)) not in (None, ""):
                    continue
            # A required input is also satisfied when its schema declares a
            # default value: the engine will substitute it at run time, so
            # the user never needs to wire or set it.
            elif in_name in values or in_name in literal or _spec_has_default(spec):
                continue
            report.node(
                node_id,
                "missing_required_value" if is_parameter_spec(spec) else "missing_required_input",
                f"Node '{node_id}' ({graph.node_type(node_id)}) missing required input '{in_name}'",
                str(in_name),
            )

    _validate_workflow_parameter_references(nodes, parameter_names | implicit_parameters, report)
    return report, graph, sorted_order


# What the check says of a withdrawn step that cannot succeed. It stays a warning:
# the step may stand in a branch the run never takes.
_ALWAYS_FAILS = "This step always fails: the run will stop there, unless the workflow goes on after a failed step."


def _is_refused_as_withdrawn(node_class: Any, values: dict[str, Any]) -> bool:
    """Whether a withdrawn step answers its *values* with the reason it was withdrawn for, so that no tool ever starts.

    Other withdrawn steps still work where a person installed the tool by hand.
    """
    try:
        return node_class.VALIDATE_INPUTS(dict(values)) == node_class.DEPRECATION_MESSAGE
    except Exception:  # noqa: BLE001 - a node's own check may expect the values a link brings
        return False


def _does_not_run(node: dict[str, Any]) -> bool:
    """Whether the engine skips the node: a muted node does not run and a bypassed one hands its inputs on."""
    return any(bool(node.get(flag)) or node_flag(node, flag) for flag in ("muted", "bypassed"))


def _held_by_a_part_that_does_not_run(graph: WorkflowGraph, node_id: str) -> bool:
    """Whether a loop or try/catch node that does not run has *node_id* in its body, at any depth.

    Read from the bodies the plan and Validate share (``graph.control``). A
    subgraph in such a body is treated like a muted subgraph node: its inside
    is still listed under Issues, as it is for a muted one, but no value a
    port would have filled is judged and no mask error is raised for those
    inputs. Silencing the whole inside of a part that will not run is a
    decision of its own and is not made here.
    """
    owner_of = graph.control.owner_of
    seen: set[str] = set()
    owner = owner_of.get(node_id)
    while owner is not None and owner not in seen:
        seen.add(owner)
        host = graph.nodes.get(owner)
        if host is not None and _does_not_run(host):
            return True
        owner = owner_of.get(owner)
    return False


def _report_masks(
    graph: WorkflowGraph, node_id: str, fed_inputs: frozenset[tuple[str, str]], report: _Report,
) -> None:
    """An error for each input whose own value a run would use and that holds only ``***`` where a credential belongs.

    The asterisks come from a masked copy of the workflow: one an AI program
    wrote back, or one opened from an export or an output file. Such a copy
    also has them in a member of a JSON value, and on the port of a subgraph
    that leads to a credential inside, whatever these are called.
    """
    if graph.is_ui_only(node_id):
        return
    node = graph.nodes[node_id]
    # What the node is handed: a value under a name it does not declare is dropped, and a subgraph takes its ports only.
    # None where the class does not say.
    read = _subgraph_port_names(node, "input_ports") if _node_is_subgraph(node) else graph.declared_input_names(node_id) or None
    linked = {link.ref.target_port for link in graph.incoming.get(node_id, ())}
    literals = graph.literal_input_names(node_id)
    own = {str(name): entry for name, entry in node["inputs"].items()} if literals else {}
    values = graph.values(node_id) | {
        name: own[name]["value"] if isinstance(own[name], dict) else own[name] for name in literals
    }
    is_a_subgraph = _node_is_subgraph(node)
    types = {
        str(name): spec
        for section in (graph.input_types(node_id) or {}).values() if isinstance(section, dict)
        for name, spec in section.items()
    }
    for name, value in values.items():
        if name in linked or (node_id, name) in fed_inputs:
            continue
        if read is not None and name not in read and name not in literals:
            continue
        if not is_only_a_mask(value, name) and not (value == REDACTED and is_a_subgraph):
            # Asterisks in a text are text, unless the input takes JSON.
            spec = types.get(name)
            is_json = spec is None or (isinstance(spec, (list, tuple)) and bool(spec) and spec[0] == "JSON")
            if not _holds_a_masked_member(value, is_json):
                continue
        report.node(
            node_id,
            "missing_required_value",
            f"Node '{node_id}' ({graph.node_type(node_id)}): '{name}' holds *** where a credential belongs. "
            "Enter the real value: a run would send the asterisks.",
            str(name),
        )


def _holds_a_masked_member(value: Any, is_json: bool) -> bool:
    """Whether an object or a list, or with *is_json* the text of one, holds ``***`` under a secret's name, at any depth."""
    members = parse_json_container(value) if is_json and isinstance(value, str) and REDACTED in value else value
    pending = [members] if isinstance(members, (dict, list)) else []
    while pending:
        for name, item in _named_items(pending.pop()):
            # A pair such as {"name": "API_KEY", "value": "***"} is asked about as a whole.
            if is_only_a_mask(item, name):
                return True
            if isinstance(item, (dict, list)):
                pending.append(item)
    return False


def _named_items(container: dict[str, Any] | list[Any]) -> Iterable[tuple[str, Any]]:
    return container.items() if isinstance(container, dict) else (("", item) for item in container)


def _report_masked_parameters(
    report: _Report, workflow: dict[str, Any], parameters: dict[str, Any] | None,
) -> None:
    """An error for each workflow parameter that a run would send as ``***``, which an export left in the place of a password.

    *parameters* are the values of the run. While they are not known, the
    editor still has to ask for them, so there it is a warning.
    """
    # Imported here: the engine imports this module.
    from bionodulo.execution.engine.inputs import masked_parameter, masked_parameter_text

    declared = workflow.get("parameters")
    for parameter in declared if isinstance(declared, list) else ():
        name = masked_parameter(parameter, parameters or {})
        if name is None:
            continue
        if parameters is None:
            report.warnings.append(f"Workflow parameter '{name}' holds *** in the place of a value; the run must supply it")
        else:
            report.graph("invalid_parameter", masked_parameter_text(name))


def _warn_of_values_without_a_shape(
    graph: WorkflowGraph, node_id: str, fed_inputs: frozenset[tuple[str, str]], report: _Report,
) -> None:
    """A warning for each input the run hands something no field of it can hold.

    ``null`` and a bare type description (``{"type": "FILE"}``, which the
    Galaxy importer writes) are values the step receives, so the checks read
    them (``graph.run_values``) and then judge nothing about them: their shape
    is not the input's. The person is told once per input, and no workflow is
    refused for it - a required input that holds only such an entry is already
    refused above, by name.
    """
    if graph.is_ui_only(node_id):
        return
    declared = graph.declared_input_names(node_id) or None
    linked = {link.ref.target_port for link in graph.incoming.get(node_id, ())}
    types = graph.input_types(node_id) or {}
    specs = {
        str(name): spec
        for section in ("required", "optional", "hidden") if isinstance(types.get(section), dict)
        for name, spec in types[section].items()
    }
    for name, value in graph.run_values(node_id).items():
        if name in linked or (node_id, name) in fed_inputs or (declared is not None and name not in declared):
            continue
        if value is None:
            held = "nothing"
        elif isinstance(value, dict) and not _takes_an_object(specs.get(name)):
            held = "a description of a value, not a value"
        else:
            continue
        report.warnings.append(
            f"Node '{node_id}' ({graph.node_type(node_id)}): '{name}' holds {held}, so the run hands the step "
            "that entry as it stands and the checks judge nothing about it. Enter a value for this input."
        )


def _warn_of_texts_for_numbers(
    graph: WorkflowGraph, node_id: str, fed_inputs: frozenset[tuple[str, str]], report: _Report,
) -> None:
    """A warning for each number field that holds a text on which the run would stop.

    The values are judged as the step gets them: an empty text counts as no
    number, and a text that names one of the numbers to choose from as that
    number. ``threads`` may be a number written as text: the engine raises it
    to the cores of the machine and makes a number of it. Nothing is said
    about a ``{{parameter}}``, whose value the run brings. It is no error,
    because the step may stand in a branch that never runs. The editor reads the sentence (web/src/features/issues/engineIssues.ts);
    tests/fixtures/number_texts.json holds both sides to it.
    """
    from bionodulo.execution.engine.inputs import without_empty_numbers

    node_class = graph.node_class(node_id)
    if node_class is None or graph.is_ui_only(node_id):
        return
    types = graph.input_types(node_id) or {}
    specs = {
        str(name): spec if isinstance(spec, (list, tuple)) and spec else (spec,)
        for section in ("required", "optional") if isinstance(types.get(section), dict)
        for name, spec in types[section].items()
    }
    fed = {str(link.ref.target_port) for link in graph.incoming.get(node_id, ())}
    fed |= {name for inner_id, name in fed_inputs if inner_id == node_id}
    values = without_empty_numbers(node_class, graph.values_with_defaults(node_id))
    texts = {
        name: str(spec[0]) for name, spec in specs.items()
        if spec[0] in ("INT", "FLOAT") and name not in fed and _holds_a_text(values.get(name))
        and not (name == "threads" and re.fullmatch(r"\s*\d+\s*", str(values[name])))
        and not _iter_workflow_parameter_references(values[name], name)
    }
    if not texts or not _run_asks_its_check(node_class) or _held_by_a_part_that_does_not_run(graph, node_id):
        return
    several = graph.list_input_names(node_id)
    given = {name: _without_folders(value) for name, value in values.items()}
    for name in fed & specs.keys():
        given[name] = [_made_up(specs[name])] if name in several else _made_up(specs[name])
    for name, kind in texts.items():
        if _refuses_a_text(node_class, kind, name, given, _made_up(specs[name])):
            report.warnings.append(
                f"Node '{node_id}' ({graph.node_type(node_id)}): '{name}' holds a text where this step takes a number, "
                "and the step refuses it: the run will stop there, unless the workflow goes on after a failed step. "
                "Enter the number again."
            )


class _LinkedValue:
    """Stands for a value that a link or a port of the subgraph brings."""

    def __repr__(self) -> str:
        return "what its connection brings"


def _warn_of_two_words(
    graph: WorkflowGraph, node_id: str, fed_inputs: frozenset[tuple[str, str]], report: _Report,
) -> None:
    """A warning for each input that the workflow gives two different values, one of them under an older name.

    Only a saved workflow can: a step has one field for one thing, and the
    editor moves the older value to it when it opens the workflow. The run
    goes on as it did, and the person reads which of the two it uses.
    """
    node_class = graph.node_class(node_id)
    if node_class is None or not older_inputs(node_class):
        return
    fed = {str(link.ref.target_port) for link in graph.incoming.get(node_id, ())}
    fed |= {name for inner_id, name in fed_inputs if inner_id == node_id}
    given = graph.run_values(node_id) | {name: _LinkedValue() for name in fed}
    for held in held_values(node_class, given):
        if not in_two_words(held):
            continue
        shown = redact_tree({held.older: held.value, held.now: held.beside})
        report.warnings.append(
            f"Node '{node_id}' ({graph.node_type(node_id)}): {told(held, shown[held.older], shown[held.now])}. "
            f"Remove '{held.older}' from the workflow, or open it in the editor and save it, to keep one of them."
        )


def _holds_a_text(value: Any) -> bool:
    """Whether a value, or an item of a list, is a text that is not empty (an empty one is a missing number)."""
    return any(isinstance(item, str) and item for item in (value if isinstance(value, (list, tuple)) else (value,)))


def _without_folders(value: Any) -> Any:
    """*value* with the last part of each path for the path: a step's check may look for a file, and none is looked for before a run."""
    if isinstance(value, str):
        return re.split(r"[\\/]", value)[-1]
    if isinstance(value, (list, tuple)):
        return [_without_folders(item) for item in value]
    if isinstance(value, dict):
        return {key: _without_folders(item) for key, item in value.items()}
    return value


def _made_up(spec: Any) -> Any:
    """A value an input takes, for one that a link will bring: its default, or a plain one of its type."""
    options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    default = options.get("default")
    if spec[0] == "BOOLEAN":
        return bool(default)
    if spec[0] in ("INT", "FLOAT"):
        is_number = isinstance(default, (int, float)) and not isinstance(default, bool)
        return default if is_number else options.get("min", 1)
    return default if default not in (None, "") else "linked"


def _refuses_a_text(node_class: Any, kind: str, name: str, given: dict[str, Any], a_number: Any) -> bool:
    """Whether the step stops on the text that *given* holds for *name*, where it would go on with a number.

    Many steps read a number from a text, so the step's own check is asked,
    with the text and, where it does not answer in the usual words, with the
    number the text names (*a_number* when it names none).
    """
    def answer(value: Any) -> Any:
        try:
            return node_class.VALIDATE_INPUTS({**given, name: value})
        except Exception as exc:  # noqa: BLE001 - the step would stop on it too
            return type(exc)

    held = given[name]
    said = answer(held)
    if said is True:
        return False
    if said == f"Input '{name}' must be {'an integer' if kind == 'INT' else 'a number'}":
        return True
    try:
        number: Any = int(held) if kind == "INT" else float(held)
    except (TypeError, ValueError):
        number = a_number
    return answer(number) is True


def _run_asks_its_check(node_class: Any) -> bool:
    """Whether the node's ``run`` asks ``VALIDATE_INPUTS``: itself, through a function it calls or the ``run`` it extends.

    The engine does not ask it, and some nodes that work in the app's own
    Python make a number of whatever they are given.
    """
    runs = [vars(owner)["run"] for owner in getattr(node_class, "__mro__", ()) if "run" in vars(owner)]
    for run in runs:
        code = getattr(run, "__code__", None)
        if code is None:
            return False
        called = (getattr(run, "__globals__", {}).get(name) for name in code.co_names)
        if any("VALIDATE_INPUTS" in step.co_names for step in (code, *(getattr(item, "__code__", code) for item in called))):
            return True
        if "super" not in code.co_names:
            return False
    return False


def _takes_an_object(spec: Any) -> bool:
    """Whether an input declares a type that an object is a value of (JSON, or anything)."""
    kinds = port_types(spec[0] if isinstance(spec, (list, tuple)) and spec else spec)
    return not kinds or bool({kind.removesuffix("_LIST") for kind in kinds} & {"JSON", "ANY"})


def _report_addresses(
    report: _Report,
    workflow: dict[str, Any],
    registry: Any,
    parameters: dict[str, Any] | None,
    uploaded: Collection[str] = (),
) -> None:
    """An error for each address a step is sure to fail on, a warning for one in a tool step.

    The texts name the scheme and never the address, which can hold a key. The
    editor reads the sentences (web/src/features/issues/engineIssues.ts);
    tests/fixtures/address_messages.json holds both sides to them. A search
    that fails must not fail the validation.
    """
    from bionodulo.workflow.cloud_files import unfetchable_addresses

    try:
        found = unfetchable_addresses(workflow, registry, parameters=parameters, uploaded=uploaded)
    except Exception:
        logger.warning("Could not look for addresses no step can fetch", exc_info=True)
        return
    for address in found:
        *hosts, node_id = address.path
        from_s3 = address.scheme == "s3"
        if not address.certain:
            source = "S3 Download" if from_s3 else "Input File, or the input step for this kind of file,"
            outcome = f"which most tools cannot open. Put {source} in front of it and link the two."
        elif address.reads_locally:
            # Saying that the step fetches http, https and ftp would be untrue:
            # with its source set to a local file it fetches nothing at all.
            outcome = (
                "which this step reads as a path on the computer: its source is set to a file there. "
                "Set the source to a web address, or choose a file."
            )
        elif not address.fetches:
            outcome = "which this step cannot fetch: it opens files only. Name files it can open."
        else:
            advice = "Use S3 Download in its place." if from_s3 else "Choose a file or give an https address."
            outcome = f"which this step cannot fetch: it fetches http, https and ftp. {advice}"
        message = "".join(f"Subgraph '{host}': " for host in hosts) + (
            f"Node '{node_id}' ({address.type}): '{address.input}' holds an address that begins with "
            f"{address.scheme}://, {outcome}"
        )
        if address.certain:
            report.node(address.path[0], "missing_required_value", message, None if hosts else address.input)
        else:
            report.warnings.append(message)


def _warn_of_names_without_a_step(report: _Report, workflow: dict[str, Any], registry: Any) -> None:
    """A warning for each setting that names a step or a folder of the workflow which is not there.

    The run passes over such a name without a word: the step is not tried
    again, and the table comes out empty. Workflows opened from the gallery
    by an older version have them. The editor reads the sentences
    (web/src/features/issues/engineIssues.ts); tests/fixtures/names_without_a_step.json
    holds both sides to them.
    """
    steps = list(running_steps(workflow, registry))
    # The column "subgraph" holds folders of this run only where Campaign Results Builder reads this run.
    has_table_of_loops = any(
        graph.node_type(node_id) == "campaign_results_builder" and is_empty(values.get("run_dir", "from a link"))
        for _hosts, graph, node_id, values in steps
    )
    for hosts, graph, node_id, values in steps:
        node_type = graph.node_type(node_id)
        said: list[str] = []
        if node_type == "retry":
            missing = _steps_not_beside(graph, values.get("only_retry_specific_nodes"))
            if missing:
                names = ", ".join(f"'{printable_name(name)}'" for name in missing)
                said.append(
                    f"'only_retry_specific_nodes' names no step beside this one with {names}, so nothing is tried again "
                    "for it. Enter the id of the step again, or open the template again."
                )
        elif node_type == "filter_rows" and has_table_of_loops:
            for number in ("", "_2"):
                text = str(values.get(f"value{number}") or "").strip()
                operator = str(values.get(f"operator{number}") or "").strip()
                if (
                    values.get(f"column{number}") == "subgraph" and text and operator in ("equals", "==", "startswith")
                    and not _is_a_folder_of_the_run(workflow, text, may_end_early=operator == "startswith")
                ):
                    said.append(
                        f"'value{number}' names no group or loop of this workflow with '{printable_name(text)}', so no row "
                        "matches it. Open the template again, or enter the folder again."
                    )
        for sentence in said:
            report.warnings.append(
                "".join(f"Subgraph '{host}': " for host in hosts) + f"Node '{node_id}' ({node_type}): {sentence}"
            )


def running_steps(
    workflow: dict[str, Any], registry: Any, hosts: tuple[str, ...] = (), fed: frozenset[tuple[str, str]] = frozenset(),
) -> Iterable[tuple[tuple[str, ...], WorkflowGraph, str, dict[str, Any]]]:
    """Each step that runs, at any depth, with the subgraphs around it, its level and its own values.

    Left out are the values that a link, a port of the subgraph (*fed*) or a
    ``{{parameter}}`` replaces in the run.
    """
    graph = WorkflowGraph.read(workflow, registry)
    for node_id, node in graph.nodes.items():
        if not node or graph.is_ui_only(node_id) or _does_not_run(node) or _held_by_a_part_that_does_not_run(graph, node_id):
            continue
        if _node_is_subgraph(node):
            inner = subgraph_inner_workflow(node)
            if inner is not None and len(hosts) < MAX_SUBGRAPH_DEPTH:
                ports = _inputs_fed_through_ports(_node_params(node).get("input_ports"), _subgraph_port_names(node, "input_ports"))
                yield from running_steps(inner, registry, (*hosts, node_id), ports)
            continue
        replaced = {link.ref.target_port for link in graph.incoming.get(node_id, ())}
        replaced |= {name for inner_id, name in fed if inner_id == node_id}
        yield hosts, graph, node_id, {
            name: value for name, value in graph.values_with_defaults(node_id).items()
            if name not in replaced and not _iter_workflow_parameter_references(value, name)
        }


def _steps_not_beside(graph: WorkflowGraph, listed: Any) -> list[str]:
    """The names in the list of a Retry step that no step on its level has.

    A step inside a group counts as there when the list names the group too:
    the editor leaves its name beside the one of the group for when the group
    is unpacked.
    """
    names = [str(item).strip() for item in (listed if isinstance(listed, list) else str(listed or "").split(","))]
    names = [name for name in dict.fromkeys(names) if name]
    there = set(graph.nodes)
    for name in names:
        if name in graph.nodes:
            there |= _ids_within(graph.nodes[name])
    return [name for name in names if name not in there]


def _ids_within(node: Any, depth: int = 0) -> set[str]:
    """The ids of the steps inside a subgraph node, at any depth."""
    inner = subgraph_inner_workflow(node) if _node_is_subgraph(node) else None
    if inner is None or depth > MAX_SUBGRAPH_DEPTH:
        return set()
    nodes = WorkflowGraph.read(inner).nodes
    return set(nodes).union(*(_ids_within(held, depth + 1) for held in nodes.values()))


def _is_a_folder_of_the_run(workflow: dict[str, Any], text: str, *, may_end_early: bool) -> bool:
    """Whether *text*, such as ``group/loop/``, begins with the ids of a group or loop and of the groups around it.

    What stands behind a loop, or another step, is not judged: its passes are
    numbered in the run. With *may_end_early* the last id may be cut short.
    """
    parts = text.casefold().split("/")
    if not parts[-1]:
        parts.pop()
        may_end_early = False
    level: dict[str, Any] | None = workflow
    for position, part in enumerate(parts, 1):
        nodes = {node_id.casefold(): node for node_id, node in WorkflowGraph.read(level or {}).nodes.items()}
        # A step that may not write to its folder again works in <id>-run2 and so on.
        node = nodes.get(part) or nodes.get(re.sub(r"-run\d+\Z", "", part))
        if node is None:
            return may_end_early and position == len(parts) and any(node_id.startswith(part) for node_id in nodes)
        level = subgraph_inner_workflow(node) if _node_is_subgraph(node) else None
        if level is None:
            return True
    return True


def _input_is_unknown(graph: WorkflowGraph, node_id: str, port: str) -> bool:
    """Whether a link into *port* of a node that runs its class goes into an input the node does not have.

    A node counts as having the inputs its class declares, the names listed
    in its own ``inputs`` object (the form importers write) and, on a loop,
    parallel or try/catch node, the inputs the engine reads the result of
    its body from on that kind of node.
    Nothing is known about a node whose class does not say what it takes, nor
    about one that declares no input at all (the base class's default): it may
    read whatever it is given by keyword.
    """
    if graph.is_ui_only(node_id) or _does_not_run(graph.nodes[node_id]):
        return False
    declared = graph.declared_input_names(node_id)
    if not declared or port in declared:
        return False
    own_inputs = graph.nodes[node_id].get("inputs")
    if isinstance(own_inputs, dict) and port in own_inputs:
        return False
    return port not in control_result_inputs(graph.node_class(node_id), graph.node_type(node_id))


def _warn_of_links_into_one_value(graph: WorkflowGraph, report: _Report) -> None:
    """A warning for each input that takes one value and has more than one link into it.

    The engine keeps the last link that carries a value. It is not an error:
    two branches of which only one runs may feed the same input. A body's
    link back into its own control node is the next round's state, not a
    second value. A node whose class does not say what it takes (a
    subgraph, an unknown type) is not judged.
    """
    feedback = {id(link) for link in graph.feedback_links}
    counts: dict[str, Counter[str]] = {}
    for link in graph.links:
        dst, port = link.ref.target, link.ref.target_port
        if id(link) in feedback or dst not in graph.nodes or not port or port == "default":
            continue
        counts.setdefault(dst, Counter())[port] += 1
    for node_id, ports in counts.items():
        if _does_not_run(graph.nodes[node_id]) or graph.input_types(node_id) is None:
            continue
        list_inputs = graph.list_input_names(node_id)
        for port, count in ports.items():
            if count > 1 and port not in list_inputs:
                report.warnings.append(
                    f"Node '{node_id}' ({graph.node_type(node_id)}) input '{port}' takes one value but "
                    f"{count} links go into it: the run uses only the last of them that has a value"
                )


def _warn_of_types_that_disagree(graph: WorkflowGraph, report: _Report) -> None:
    """A warning for each link that brings a kind of data its input does not take.

    Never an error: the declared types are not always right, and the step
    itself has the last word when the run reaches it. The editor finds both
    steps, the input and the types in this sentence
    (web/src/features/issues/engineIssues.ts).
    """
    from bionodulo.workflow.link_types import input_types_of, output_types, types_disagree

    for link in graph.links:
        src, dst, output, port = link.ref.source, link.ref.target, link.ref.source_port, link.ref.target_port
        if src not in graph.nodes or dst not in graph.nodes or not output or not port:
            continue
        if any(_does_not_run(graph.nodes[node_id]) for node_id in (src, dst)):
            continue
        brings, takes = output_types(graph, src, output), input_types_of(graph, dst, port)
        if types_disagree(brings, takes):
            report.warnings.append(
                f"Node '{dst}' ({graph.node_type(dst)}): '{port}' takes {_type_list(takes)}, but the link from "
                f"'{src}' ({graph.node_type(src)}), output '{output}', brings {_type_list(brings)}"
            )


def _type_list(names: Collection[str]) -> str:
    return " or ".join(sorted(names))


def _warn_of_outputs_not_made(
    graph: WorkflowGraph, fed_inputs: frozenset[tuple[str, str]], report: _Report,
) -> None:
    """A warning for each link from an output its node does not make with the settings it has.

    Only of a node whose plan alone says which outputs a run makes, and only
    when all of its settings are known: one a link or a port of the subgraph
    feeds, or that holds a ``{{parameter}}``, may choose another output in
    the run. Then nothing is said, as when the plan cannot be made: a wrong
    warning is worse than a missing one.
    """
    from bionodulo.nodes.planned_outputs import outputs_not_made, plan_names_all_outputs

    made_by: dict[str, dict[str, Any] | None] = {}
    for link in graph.links:
        src, port, dst = link.ref.source, link.ref.source_port, link.ref.target
        if src not in graph.nodes or dst not in graph.nodes or not port:
            continue
        if any(_does_not_run(graph.nodes[node_id]) for node_id in (src, dst)):
            continue
        node_class = graph.node_class(src)
        if node_class is None or not plan_names_all_outputs(node_class) or port not in node_class.RETURN_NAMES:
            continue
        if src not in made_by:
            made_by[src] = _outputs_made(graph, src, fed_inputs)
        made = made_by[src]
        if made is None or port not in (missing := outputs_not_made(node_class, made)):
            continue
        rest = ", ".join(name for name in node_class.RETURN_NAMES if name not in missing) or "nothing"
        report.warnings.append(
            f"Node '{src}' ({graph.node_type(src)}) does not make its output '{port}' with these settings, "
            f"so the link into '{dst}' carries nothing; it makes: {rest}"
        )


def _outputs_made(
    graph: WorkflowGraph, node_id: str, fed_inputs: frozenset[tuple[str, str]],
) -> dict[str, Any] | None:
    """The outputs a run of the node makes, or None when that cannot be told before the run."""
    from bionodulo.execution.engine.inputs import without_empty_numbers
    from bionodulo.nodes.planned_outputs import outputs_made_with

    declared = graph.input_types(node_id) or {}
    specs = {
        str(name): spec
        for section in ("required", "optional") if isinstance(declared.get(section), dict)
        for name, spec in declared[section].items()
    }
    fed = {str(link.ref.target_port) for link in graph.incoming.get(node_id, ())}
    fed |= {name for inner_id, name in fed_inputs if inner_id == node_id}
    if any(_is_a_setting(specs[name]) for name in fed & specs.keys()):
        return None
    values = graph.values_with_defaults(node_id)
    several = graph.list_input_names(node_id)
    values |= {name: ["linked"] if name in several else "linked" for name in fed & specs.keys()}
    if _iter_workflow_parameter_references(values, node_id):
        return None
    node_class = graph.node_class(node_id)
    try:
        return outputs_made_with(node_class, without_empty_numbers(node_class, values))
    except Exception:  # noqa: BLE001 - what cannot be planned is not judged
        logger.debug("The outputs of %s could not be planned", node_id, exc_info=True)
        return None


def _is_a_setting(spec: Any) -> bool:
    """Whether an input takes a value that is no file: a widget of the editor, a list of plain values or a port for one."""
    kinds = port_types(spec[0] if isinstance(spec, (list, tuple)) and spec else spec)
    return is_parameter_spec(spec) or {kind.removesuffix("_LIST") for kind in kinds} <= WIDGET_TYPES


def _is_a_number_without_default(spec: Any) -> bool:
    """Whether an input takes a number and its declaration gives none: no default, or an empty one."""
    parts = spec if isinstance(spec, (list, tuple)) else (spec,)
    if not parts or parts[0] not in ("INT", "FLOAT"):
        return False
    options = parts[1] if len(parts) > 1 and isinstance(parts[1], dict) else {}
    default = options.get("default")
    return options.get("multiple") is not True and (not isinstance(default, (int, float)) or isinstance(default, bool))


def _spec_has_default(spec: Any) -> bool:
    """Return True when an input spec declares a default value.

    Specs come in three shapes: a flat dict ``{"type": "INT", "default": ...}``,
    a tuple ``("INT", {"default": ...})`` carried verbatim from INPUT_TYPES(),
    or a bare type name string with no options. Only the first two can carry a
    default; treat the third as "no default".
    """
    if isinstance(spec, dict):
        return "default" in spec
    if isinstance(spec, (list, tuple)):
        if len(spec) >= 2 and isinstance(spec[1], dict):
            return "default" in spec[1]
    return False


def _is_subgraph_type(node_type: Any) -> bool:
    return str(node_type or "") == SUBGRAPH_NODE_TYPE


def _node_is_subgraph(node: Any) -> bool:
    if isinstance(node, dict):
        return _is_subgraph_type(node.get("type", ""))
    return _is_subgraph_type(getattr(node, "type", ""))


def _node_params(node: Any) -> dict[str, Any]:
    params = node.get("params", {}) if isinstance(node, dict) else getattr(node, "params", {})
    return params if isinstance(params, dict) else {}


def subgraph_inner_workflow(node: Any) -> dict[str, Any] | None:
    """Return the workflow embedded in a ``subgraph`` node, or None when it has none."""
    inner_workflow = _node_params(node).get("workflow")
    if not isinstance(inner_workflow, dict) or not inner_workflow.get("nodes"):
        return None
    return inner_workflow


def _subgraph_port_names(node: Any, key: str) -> set[str]:
    """Declared port names on a subgraph node (``input_ports``/``output_ports``)."""
    names: set[str] = set()
    raw = _node_params(node).get(key)
    if not isinstance(raw, (list, tuple)):
        return names
    for entry in raw:
        if isinstance(entry, dict):
            name = str(entry.get("name", "") or "")
            if name:
                names.add(name)
    return names


def _level_node_id_problems(nodes_raw: Any) -> list[tuple[str, str, str]]:
    """``(node id, code, message)`` for each node id of one workflow level that cannot name its folder.

    A node id is the name of the folder the node works in, so it must be a
    plain name, and no two nodes of a level may have the same id, also when
    they differ only in upper and lower case: Windows and macOS would put
    both nodes in one folder.
    """
    if isinstance(nodes_raw, dict):
        # The executor takes a node's own id over its key, the checks before
        # it the key: both have to be plain names.
        candidates = [
            name
            for key, node in nodes_raw.items()
            for name in (key, node.get("id") if isinstance(node, dict) else None)
            if name is not None
        ]
        effective = [
            str(node.get("id", key) if isinstance(node, dict) else key) for key, node in nodes_raw.items()
        ]
    elif isinstance(nodes_raw, list):
        candidates = [node["id"] for node in nodes_raw if isinstance(node, dict) and node.get("id") is not None]
        effective = [str(candidate) for candidate in candidates]
    else:
        return []
    problems: list[tuple[str, str, str]] = []
    for node_id in dict.fromkeys(str(candidate) for candidate in candidates):
        problem = plain_name_problem(node_id)
        if problem is not None:
            problems.append((
                node_id,
                "invalid_node_id",
                f"Node '{printable_name(node_id)}' has an id that cannot be the name of its folder: {problem}",
            ))
    counts = Counter(effective)
    first_spelling: dict[str, str] = {}
    reported: set[str] = set()
    for node_id in effective:
        first = first_spelling.setdefault(node_id.casefold(), node_id)
        if node_id in reported or (counts[node_id] == 1 and first == node_id):
            continue
        reported.add(node_id)
        if counts[node_id] > 1:
            message = f"Node id '{printable_name(node_id)}' is used by more than one node"
        else:
            message = (
                f"Node ids '{printable_name(first)}' and '{printable_name(node_id)}' differ only in upper "
                "and lower case: on Windows and macOS both nodes would work in one folder"
            )
        problems.append((node_id, "duplicate_node_id", message))
    return problems


def node_id_errors(workflow: dict[str, Any]) -> list[str]:
    """An error for each node, at every level, whose id cannot be the name of its folder.

    A node's id is the name of the folder it works in, inside its run's
    folder (or its subgraph's, loop's or branch's), so it must be one plain
    folder name (:func:`bionodulo.core.paths.plain_name_problem`) that no
    other node of its level has, also after case folding. The errors of a
    subgraph's nodes are prefixed with the subgraph, as in
    :func:`validate_workflow`; levels deeper than ``MAX_SUBGRAPH_DEPTH``,
    which validation refuses, are checked when their own execution starts.
    """
    return [issue.message for issue in _node_id_issues(workflow, 0)]


def _node_id_issues(workflow: dict[str, Any], depth: int) -> list[Issue]:
    """:func:`node_id_errors` as issues, each on the top-level node it concerns (a subgraph for its inner nodes)."""
    nodes_raw = workflow.get("nodes")
    issues = [Issue(node_id, code, message) for node_id, code, message in _level_node_id_problems(nodes_raw)]
    if depth >= MAX_SUBGRAPH_DEPTH:
        return issues
    if isinstance(nodes_raw, dict):
        nodes = [(node.get("id", key), node) for key, node in nodes_raw.items() if isinstance(node, dict)]
    elif isinstance(nodes_raw, list):
        nodes = [(node.get("id"), node) for node in nodes_raw if isinstance(node, dict)]
    else:
        nodes = []
    for node_id, node in nodes:
        inner = subgraph_inner_workflow(node) if _node_is_subgraph(node) else None
        if inner is not None:
            issues.extend(
                Issue(str(node_id), issue.code, f"Subgraph '{printable_name(str(node_id))}': {issue.message}")
                for issue in _node_id_issues(inner, depth + 1)
            )
    return issues


def _validate_subgraph_node(
    node_id: str,
    node: Any,
    registry: Any,
    report: _Report,
    depth: int,
    given_ports: set[str] | None,
) -> list[str]:
    """Validate a subgraph node's ports and its embedded inner workflow.

    ``given_ports`` names the inputs of the node that a link, a value of its
    own or a port of the subgraph around it feeds; None when the node does not
    run.

    Returns the inner workflow's sorted node order (prefixed by the caller)
    so the outer result exposes ``<subgraph_id>/<inner_id>`` ordering.
    """
    params = _node_params(node)
    inner_workflow = subgraph_inner_workflow(node)
    if inner_workflow is None:
        report.node(node_id, "missing_subgraph_workflow", f"Subgraph node '{node_id}' is missing its embedded workflow")
        _validate_subgraph_port_lists(node_id, params, set(), report)
        return []

    # The inner inputs a port of this subgraph fills: the structural checks and
    # the data check read the same set, so neither judges the value a field
    # inside still holds where the run replaces it.
    port_inputs = _inputs_fed_through_ports(params.get("input_ports"), given_ports)
    fed_inputs = None if given_ports is None else port_inputs
    inner_report, inner_graph, inner_order = _check_level(
        inner_workflow, registry, SUBGRAPH_IMPLICIT_PARAMETERS,
        depth=depth + 1, fed_inputs=fed_inputs, port_inputs=port_inputs,
    )
    inner = _with_semantics(inner_report, inner_graph, inner_order, inner_workflow, registry, fed_inputs)
    for issue in inner_report.issues:
        report.node(
            node_id,
            issue.code,
            f"Subgraph '{node_id}': {issue.message}",
            node_ids=[f"{node_id}/{inner_id}" for inner_id in issue.node_ids],
        )
    for warning in inner.warnings:
        report.warnings.append(f"Subgraph '{node_id}': {warning}")

    inner_ids = set(inner_graph.nodes) if inner_graph is not None else set()
    _validate_subgraph_port_lists(node_id, params, inner_ids, report)
    return inner.sorted_node_order


def _inputs_fed_through_ports(input_ports: Any, given_ports: set[str] | None) -> frozenset[tuple[str, str]]:
    """The inner inputs, as (node id, input), that the engine fills from the *given_ports* of a subgraph, or from all of them."""
    return frozenset(
        (str(entry.get("innerNodeId", entry.get("inner_node_id", "")) or ""),
         str(entry.get("innerSlot", entry.get("inner_slot", "")) or ""))
        for entry in (input_ports if isinstance(input_ports, (list, tuple)) else ())
        if isinstance(entry, dict) and (given_ports is None or str(entry.get("name", "") or "") in given_ports)
    )


def _validate_subgraph_port_lists(
    node_id: str,
    params: dict[str, Any],
    inner_node_ids: set[str],
    report: _Report,
) -> None:
    for key, label in (("input_ports", "input"), ("output_ports", "output")):
        raw = params.get(key)
        if raw is None:
            continue
        if not isinstance(raw, list):
            report.node(node_id, "invalid_subgraph_port", f"Subgraph node '{node_id}' {key} must be a list")
            continue
        for entry in raw:
            if not isinstance(entry, dict) or not str(entry.get("name", "") or "").strip():
                report.node(
                    node_id, "invalid_subgraph_port", f"Subgraph node '{node_id}' has a {label} port without a name"
                )
                continue
            inner_node = str(
                entry.get("innerNodeId", entry.get("inner_node_id", "")) or ""
            )
            if inner_node_ids and inner_node not in inner_node_ids:
                report.node(
                    node_id,
                    "invalid_subgraph_port",
                    f"Subgraph '{node_id}' {label} port '{entry.get('name')}' "
                    f"references unknown inner node '{inner_node}'",
                )


def _saved_node_version(node: Any) -> str:
    """Return the version cached in a workflow node's stored node_info."""
    node_info = node.get("node_info", {}) if isinstance(node, dict) else {}
    if not isinstance(node_info, dict):
        return ""
    version = node_info.get("version", "")
    return str(version) if version else ""


def _registry_node_version(node_class: Any) -> str:
    """Return the current registry version of a node class."""
    version = getattr(node_class, "VERSION", "")
    return str(version) if version else ""


def _matching_migration(node_class: Any, saved_version: str) -> dict[str, Any] | None:
    migrations = getattr(node_class, "MIGRATIONS", [])
    if not isinstance(migrations, list):
        return None
    for migration in migrations:
        if not isinstance(migration, dict):
            continue
        from_version = str(migration.get("from_version", "") or "")
        if not from_version or _version_matches(saved_version, from_version):
            return migration
    return None


def _version_matches(saved_version: str, pattern: str) -> bool:
    if pattern.endswith(".x"):
        return saved_version.startswith(pattern[:-1])
    return saved_version == pattern or fnmatch.fnmatch(saved_version, pattern)


def _validate_workflow_parameters(raw_parameters: Any, report: _Report) -> frozenset[str]:
    """Validate workflow-level parameter definitions."""
    if raw_parameters in (None, {}):
        return frozenset()
    if not isinstance(raw_parameters, list):
        report.graph("invalid_parameter", "Workflow parameters must be a list")
        return frozenset()

    seen: set[str] = set()
    for index, parameter in enumerate(raw_parameters):
        if not isinstance(parameter, dict):
            report.graph("invalid_parameter", f"Workflow parameter at index {index} must be an object")
            continue
        raw_name = parameter.get("name", "")
        name = raw_name.strip() if isinstance(raw_name, str) else ""
        if not name:
            report.graph("invalid_parameter", f"Workflow parameter at index {index} must have a non-empty name")
            continue
        if name in seen:
            report.graph("invalid_parameter", f"Workflow parameter '{name}' is defined more than once")
        seen.add(name)

        raw_type = parameter.get("type", "STRING")
        param_type = raw_type.strip() if isinstance(raw_type, str) else ""
        if not param_type:
            report.graph("invalid_parameter", f"Workflow parameter '{name}' must have a non-empty type")

        # A required parameter with neither value nor default cannot resolve
        # from the definition alone. It is NOT an error: the run may supply it
        # (the executor accepts runtime overrides), and some templates require a
        # user-provided file by design — a custom SnpEff predictor, say. But it
        # is worth surfacing, because if the submission also omits it the run
        # dies on the worker after a VM has booted and a credit is spent, which
        # is how two official templates failed at ~41s into a paid run.
        if bool(parameter.get("required", False)):
            if parameter.get("value") is None and parameter.get("default") is None:
                report.warnings.append(
                    f"Required workflow parameter '{name}' has no value or default; "
                    "the run must supply it"
                )
    return frozenset(seen)


def _validate_workflow_parameter_references(
    nodes: dict[str, dict[str, Any]],
    known: frozenset[str],
    report: _Report,
) -> None:
    """Validate ``{{name}}`` references in execution-bound node values."""
    for node_id, node in nodes.items():
        for root_key in ("params", "inputs", "widgets"):
            value = node.get(root_key)
            if not isinstance(value, dict):
                continue
            if root_key == "params" and _node_is_subgraph(node):
                # The embedded workflow's own references are validated by the
                # recursive subgraph pass against the INNER parameter set.
                value = {
                    key: item
                    for key, item in value.items()
                    if key not in _SUBGRAPH_PARAM_KEYS
                }
            for path, name in _iter_workflow_parameter_references(value, root_key):
                if name not in known:
                    report.node(
                        node_id,
                        "unknown_parameter",
                        f"Node '{node_id}' references unknown workflow parameter '{name}' in {path}",
                    )


def _iter_workflow_parameter_references(value: Any, path: str) -> list[tuple[str, str]]:
    """Return parameter references found in a nested node value."""
    references: list[tuple[str, str]] = []
    if isinstance(value, dict):
        for key, item in value.items():
            key_text = str(key)
            if key_text in NODE_LOCAL_TEMPLATE_FIELDS:
                continue
            references.extend(_iter_workflow_parameter_references(item, f"{path}.{key_text}"))
        return references
    if isinstance(value, list):
        for index, item in enumerate(value):
            references.extend(_iter_workflow_parameter_references(item, f"{path}[{index}]"))
        return references
    if not isinstance(value, str):
        return references

    for match in WORKFLOW_PARAMETER_REFERENCE_RE.finditer(value):
        references.append((path, match.group(1)))
    return references


# ---------------------------------------------------------------------------
# A run: the part that runs, and the one check before anything is queued
# ---------------------------------------------------------------------------


def run_scope(workflow: dict[str, Any], target_nodes: Iterable[str]) -> dict[str, Any]:
    """The part of ``workflow`` a run of ``target_nodes`` executes: the targets and every node they read from.

    The same part the executor plans (``bionodulo.execution.engine.plan.upstream_closure``).
    A target the workflow does not have refuses the run there, and here
    (ValueError). An ``edges`` that is no list stays as it is, for the check
    of the part to refuse.
    """
    targets = [str(node_id) for node_id in target_nodes]
    raw = workflow.get("nodes", [])
    if isinstance(raw, dict):
        ids = {str(key) for key in raw}
    else:
        ids = {str(node["id"]) for node in raw or [] if isinstance(node, dict) and node.get("id") is not None}
    unknown = sorted(set(targets) - ids)
    if unknown:
        raise ValueError(f"Unknown target node(s): {', '.join(unknown)}")
    scope = set(targets) | set(upstream_nodes(workflow, targets))
    nodes: Any = (
        {key: value for key, value in raw.items() if str(key) in scope}
        if isinstance(raw, dict)
        else [node for node in raw or [] if isinstance(node, dict) and str(node.get("id")) in scope]
    )
    edges: Any = workflow.get("edges") or []
    if isinstance(edges, list):
        edges = [edge for edge in edges if edge_source(edge) in scope and edge_target(edge) in scope]
    return {**workflow, "nodes": nodes, "edges": edges}


def _script_packages_outside_selection(workflow: dict[str, Any], scope: dict[str, Any], registry: Any) -> list[Issue]:
    """An ``invalid_node_values`` error for each step outside *scope* whose list of R packages cannot be read.

    The environment is planned for every step of the workflow, whichever are
    run, so one wrong name stops a run of the others too.
    """
    inside = WorkflowGraph.read(scope).nodes
    return [issue for issue in _script_package_issues(workflow, registry, 0) if issue.node_id not in inside]


def _script_package_issues(workflow: dict[str, Any], registry: Any, depth: int) -> list[Issue]:
    """Each step of *workflow* whose list of R packages cannot be read, one inside a subgraph on the subgraph's node."""
    # Imported here: the environment plan imports this module.
    from bionodulo.environments.plan import packages_for_script

    graph = WorkflowGraph.read(workflow, registry)
    issues: list[Issue] = []
    for node_id, node in graph.nodes.items():
        inner = subgraph_inner_workflow(node) if graph.node_type(node_id) == SUBGRAPH_NODE_TYPE else None
        if inner is not None and depth < MAX_SUBGRAPH_DEPTH:
            issues.extend(
                Issue(node_id, issue.code, f"Subgraph '{node_id}': {issue.message}")
                for issue in _script_package_issues(inner, registry, depth + 1)
            )
            continue
        node_class = graph.node_class(node_id)
        try:
            packages_for_script({**node, "id": node_id}, node_class)
        except ValueError as exc:
            issues.append(Issue(node_id, "invalid_node_values", str(exc), node_class.R_PACKAGES_INPUT))
    return issues


def _broken_links_of_selection(workflow: dict[str, Any], scope: dict[str, Any]) -> list[Issue]:
    """An ``invalid_edge`` error for each link of *workflow* that cannot be read and may have fed a node of *scope*.

    :func:`run_scope` leaves such links out, so the part alone does not show
    them. One that names a target outside the part cannot have fed it.
    """
    part = WorkflowGraph.read(scope).nodes
    return [
        Issue(None, "invalid_edge", broken_link_text(position, edge))
        for position, edge in enumerate(listed_edges(workflow), 1)
        if edge_ref(edge) is None and (not edge_target(edge) or edge_target(edge) in part)
    ]


def validate_selection(
    workflow: dict[str, Any],
    registry: Any,
    target_nodes: Iterable[str],
    *,
    parameters: dict[str, Any] | None = None,
    uploaded: Collection[str] = (),
) -> tuple[ValidationResult, dict[str, Any] | None]:
    """Validate what a run of *target_nodes* executes (the whole workflow when there are none).

    *parameters* and *uploaded* as in :func:`validate_workflow`.

    Returns the result and the part validated, None when a target is not in
    the workflow. The engine refuses a node id that is no plain name before
    anything runs, wherever in the workflow that node is, so those errors of
    the whole workflow are part of the result, and so is every link that
    cannot be read and may have fed one of the nodes.
    """
    targets = list(target_nodes)
    if not targets:
        return validate_workflow(workflow, registry, parameters=parameters, uploaded=uploaded), workflow
    try:
        scope = run_scope(workflow, targets)
    except ValueError as exc:
        report = _Report()
        report.graph("unknown_target_node", str(exc))
        return report.result([], {}), None
    report, graph, sorted_order = _check_level(scope, registry, frozenset(), depth=0)
    known = {issue.message for issue in report.issues}
    report.issues[:0] = [
        *(issue for issue in _node_id_issues(workflow, 0) if issue.message not in known),
        *_broken_links_of_selection(workflow, scope),
        *_script_packages_outside_selection(workflow, scope, registry),
    ]
    _report_addresses(report, scope, registry, parameters, uploaded)
    _report_masked_parameters(report, scope, parameters)
    return _with_semantics(report, graph, sorted_order, scope, registry), scope


class RunRefusal(NamedTuple):
    """Why a workflow is not queued.

    *kind* is ``blocked`` (catalogue definitions that cannot execute; *detail*
    lists them), ``unnamable`` (node ids that cannot name a folder; *detail*
    is the text), ``invalid`` (*detail* is the :class:`ValidationResult`),
    ``refused`` (the engine's own check refused it; *detail* is the text) or
    ``semantics`` (*detail* is the semantic check's result).
    """

    kind: str
    detail: Any

    def reasons(self) -> list[str]:
        """The refusal as lines of text: the errors, the blocked definitions or the broken contracts."""
        if self.kind == "invalid":
            return list(self.detail.errors)
        if self.kind == "blocked":
            return [str(blocker) for blocker in self.detail]
        if self.kind == "semantics":
            explained = [violation.explanation() for violation in self.detail.violations]
            return explained or ["Workflow violates semantic contracts"]
        return [str(self.detail)]


class RunRefusedError(Exception):
    """A run that :func:`validate_for_run` refused; the refusal is :attr:`refusal`."""

    def __init__(self, refusal: RunRefusal) -> None:
        super().__init__("; ".join(refusal.reasons()))
        self.refusal = refusal


def validate_for_run(
    workflow: dict[str, Any],
    registry: Any,
    *,
    check_semantics: Callable[[dict[str, Any], dict[str, Any]], Any] | None,
    options: dict[str, Any] | None = None,
) -> RunRefusal | None:
    """The one check before a workflow is queued: None when it may run, else why not.

    The structure is checked by :func:`validate_workflow`, the same function
    ``POST /api/workflow/validate`` uses, over the part of the workflow a run
    of ``options["target_nodes"]`` executes, with the run's
    ``options["parameters"]`` counted as defined, and an address a step cannot
    fetch is looked for with the values the run will use. The data contracts are then
    checked once, by *check_semantics* (the engine's
    ``WorkflowExecutor.check_semantics``), with the values the run will use;
    without one (no engine at hand) they are not checked here.
    """
    from bionodulo.nodes.registry_catalog import registry_execution_blockers

    options = options or {}
    blockers = registry_execution_blockers(workflow)
    if blockers:
        return RunRefusal("blocked", blockers)
    unnamable = node_id_errors(workflow)
    if unnamable:
        return RunRefusal("unnamable", "; ".join(unnamable))

    parameters = options.get("parameters")
    extra = frozenset(str(name) for name in parameters) if isinstance(parameters, dict) else frozenset()
    target_nodes = options.get("target_nodes")
    try:
        scope = run_scope(workflow, target_nodes) if target_nodes else workflow
    except ValueError as exc:
        report = _Report()
        report.graph("unknown_target_node", str(exc))
        return RunRefusal("invalid", report.result([], {}))
    report, _graph, sorted_order = _check_level(scope, registry, extra, depth=0)
    if target_nodes:
        report.issues[:0] = [
            *_broken_links_of_selection(workflow, scope),
            *_script_packages_outside_selection(workflow, scope, registry),
        ]
    given = parameters if isinstance(parameters, dict) else {}
    _report_addresses(report, scope, registry, given)
    _report_masked_parameters(report, scope, given)
    if report.issues:
        return RunRefusal("invalid", report.result(sorted_order, {}))

    if check_semantics is None:
        return None
    try:
        semantics = check_semantics(workflow, options)
    except ValueError as exc:
        return RunRefusal("refused", str(exc))
    if not semantics.ok:
        return RunRefusal("semantics", semantics)
    return None


def preflight_facts(
    workflow: dict[str, Any],
    registry: Any,
    sorted_node_order: list[str],
    *,
    parameters: dict[str, Any] | None = None,
    uploaded: Collection[str] = (),
) -> dict[str, Any]:
    """What the website needs to admit a cloud run of *workflow*.

    ``execution_node_ids`` are the nodes that execute, in run order (the
    validated order, which leaves out notes and frames). ``gpu_nodes`` are
    those whose class needs a GPU, by the engine's rule: a Dorado basecaller
    set to CPU at the top level does not. ``reserved_node_types`` are the
    catalogue definitions that cannot execute. ``non_commercial_nodes`` are
    those whose program is licensed for non-commercial research only, which a
    paid cloud may not run (``NON_COMMERCIAL`` of the class). ``cloud_missing_files`` are the
    files the machine would not have, for a run with these *parameters* and
    *uploaded* files (bionodulo.workflow.cloud_files); it is left out when
    looking for them failed, which must not fail the validation.
    """
    from bionodulo.execution.capabilities import explicit_dorado_cpu_mode
    from bionodulo.nodes.registry_catalog import registry_definition_types
    from bionodulo.workflow.cloud_files import files_the_cloud_lacks

    gpu_nodes: list[dict[str, str]] = []
    non_commercial: list[dict[str, str]] = []

    def visit(level: dict[str, Any], prefix: str, depth: int) -> None:
        graph = WorkflowGraph.read(level, registry)
        edges = listed_edges(level)
        for node_id, node in graph.nodes.items():
            # The engine's own reading of the toggles: what it runs must be counted here, also a
            # step with a flag in a place it does not read.
            if graph.is_ui_only(node_id) or node_flag(node, "muted") or node_flag(node, "bypassed"):
                continue
            if graph.node_type(node_id) == SUBGRAPH_NODE_TYPE:
                inner = subgraph_inner_workflow(node)
                if inner is not None and depth < MAX_SUBGRAPH_DEPTH:
                    visit(inner, f"{prefix}{node_id}/", depth + 1)
                continue
            reason = str(getattr(graph.node_class(node_id), "NON_COMMERCIAL", "") or "")
            if reason:
                non_commercial.append(
                    {"id": f"{prefix}{node_id}", "type": graph.node_type(node_id), "reason": reason}
                )
            if not getattr(graph.node_class(node_id), "REQUIRES_GPU", False):
                continue
            if explicit_dorado_cpu_mode(node, edges, nested=depth > 0, node_id=node_id):
                continue
            gpu_nodes.append({"id": f"{prefix}{node_id}", "type": graph.node_type(node_id)})

    visit(workflow, "", 0)
    facts: dict[str, Any] = {
        "execution_node_ids": list(sorted_node_order),
        "requires_gpu": bool(gpu_nodes),
        "gpu_nodes": gpu_nodes,
        "reserved_node_types": registry_definition_types(workflow),
        "non_commercial_nodes": non_commercial,
    }
    try:
        facts["cloud_missing_files"] = files_the_cloud_lacks(
            workflow, registry, parameters=parameters, uploaded=uploaded
        )
    except Exception:
        logger.warning("Could not look for the files a cloud run would lack", exc_info=True)
    return facts
