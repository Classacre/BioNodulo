"""Per-edge semantic contract checking over a BioNodulo workflow graph.

Implements the design of dossier section 8.2: forward state propagation
(each node applies its guarantee transforms, Liquid-style contract
transformers [S23]), per-edge subsumption checks with blame-explained
rejection [S24], and legal-coercion search with auto-insertion of the
cheapest converter (the deployed Galaxy and Blender precedent [S5][S51]).

The checker is deliberately tolerant of the two edge shapes found in the
wild (nested ``{"from": {"node", "output"}, "to": {...}}`` template form and
the flat ``from_node``/``to_node`` API form) and of nodes without contracts
(gradual typing: unknown state is warned about, never rejected [S26]).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from bionodulo.nodes.semantic_contracts import (
    UNKNOWN,
    CoercionRule,
    Guarantee,
    NodeSemanticContract,
    SemanticContractLibrary,
)
from bionodulo.workflow.graph import Link, WorkflowGraph, edge_ref
from bionodulo.workflow.ui_nodes import bypass_assignment, bypass_ports, is_ui_only, node_flag


# --------------------------------------------------------------------------
# Results


@dataclass
class SuggestedFix:
    """A legal coercion that would repair one violated edge."""

    edge_id: str
    rule: CoercionRule
    dimension: str
    from_value: str
    to_value: str
    explanation: str

    @property
    def converter_node_type(self) -> str:
        return self.rule.converter_node_type


@dataclass
class Violation:
    """A blame-attributed contract failure on one edge [S24]."""

    edge_id: str
    dimension: str
    producer_node: str
    producer_guarantee: str
    consumer_node: str
    consumer_assumption: str
    observed_value: str | None = None
    required_value: str | None = None

    def explanation(self) -> str:
        return (
            f"Edge {self.edge_id} violates the {self.dimension} contract: "
            f"node '{self.producer_node}' guarantees {self.dimension}="
            f"{self.observed_value}, but node '{self.consumer_node}' assumes "
            f"{self.dimension}={self.required_value}."
        )


@dataclass
class SemanticCheckResult:
    ok: bool = True
    violations: list[Violation] = field(default_factory=list)
    suggestions: list[SuggestedFix] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    node_states: dict[str, dict[str, dict[str, str]]] = field(default_factory=dict)
    checks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        for suggestion in payload["suggestions"]:
            suggestion["rule"] = suggestion["rule"].model_dump()
        payload["verification"] = (
            "violated" if not self.ok else
            "unverified" if self.warnings or not self.checks or any(c["status"] == "unverified" for c in self.checks)
            else "satisfied"
        )
        payload["scope"] = (
            "static declared contracts only; file contents and binary identity are not "
            "inspected here. Successful artifact-validation nodes emit separate runtime evidence"
        )
        payload["evidence_basis"] = {
            "edge_states": "declared_postconditions",
            "artifact_contents": "not_inspected",
            "binary_identity": "not_inspected",
        }
        return payload

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return "semantic contracts satisfied"
        parts = [f"{len(self.violations)} violation(s), {len(self.suggestions)} suggestion(s)"]
        if self.warnings:
            parts.append(f"{len(self.warnings)} warning(s)")
        return ", ".join(parts)


# --------------------------------------------------------------------------
# Checking


def _merge_states(
    states: list[dict[str, str]], node_id: str, result: SemanticCheckResult
) -> dict[str, str]:
    """Merge inbound states; disagreeing known values on one dimension is a
    conflict (two producers guaranteeing different assemblies)."""
    merged: dict[str, str] = {}
    for state in states:
        for dimension, value in state.items():
            existing = merged.get(dimension)
            if existing is None or existing == UNKNOWN:
                merged[dimension] = value
            elif value != UNKNOWN and value != existing:
                result.violations.append(
                    Violation(
                        edge_id="graph",
                        dimension=dimension,
                        producer_node=node_id,
                        producer_guarantee=existing,
                        consumer_node=node_id,
                        consumer_assumption=value,
                        observed_value=existing,
                        required_value=value,
                    )
                )
                result.ok = False
    return merged


def _apply_guarantees(
    contract: NodeSemanticContract,
    merged_input_state: dict[str, str],
    node_params: dict[str, Any],
    guarantee_key: str,
    input_states: dict[str, dict[str, str]] | None = None,
) -> dict[str, str]:
    state = dict(merged_input_state)
    for guarantee in contract.outputs.get(guarantee_key, []):
        state[guarantee.dimension] = _resolve_guarantee(
            guarantee,
            (input_states or {}).get(guarantee.from_port, {}) if guarantee.from_port else merged_input_state,
            node_params,
        )
    return state


def _resolve_guarantee(
    guarantee: Guarantee, input_state: dict[str, str], node_params: dict[str, Any]
) -> str:
    if guarantee.op == "set":
        return guarantee.value or UNKNOWN
    if guarantee.op == "unknown":
        return UNKNOWN
    if guarantee.op == "param_map":
        if guarantee.param is None:
            return UNKNOWN
        raw = (node_params or {}).get(guarantee.param)
        if raw is None:
            return UNKNOWN
        return guarantee.param_map.get(str(raw), UNKNOWN)
    if guarantee.op == "param_tuple_map":
        if not guarantee.params:
            return UNKNOWN
        raw_values: list[str] = []
        for name in guarantee.params:
            if name not in (node_params or {}):
                return UNKNOWN
            raw_values.append(str(node_params[name]))
        return guarantee.param_map.get("|".join(raw_values), UNKNOWN)
    # propagate
    return input_state.get(guarantee.dimension, UNKNOWN)


def _find_coercion(
    library: SemanticContractLibrary,
    dimension: str,
    observed: str | None,
    required: str,
) -> CoercionRule | None:
    for rule in sorted(library.coercions_for(dimension), key=lambda rule: rule.cost):
        if rule.detection:
            continue
        if rule.from_value == observed and rule.to_value == required:
            return rule
    return None


def _find_detection(
    library: SemanticContractLibrary, dimension: str, observed: str | None
) -> CoercionRule | None:
    if observed not in (None, UNKNOWN):
        return None
    rules = [rule for rule in library.coercions_for(dimension) if rule.detection]
    return min(rules, key=lambda rule: rule.cost) if rules else None


def _bypassed_output_states(
    graph: WorkflowGraph,
    node_id: str,
    incoming: list[tuple[Link, dict[str, str]]],
) -> dict[str, dict[str, str]]:
    """Return the state on each output a bypassed node fills.

    The engine does not run a bypassed node: it hands each output one of the
    incoming connections, chosen by the bypass rule, so that output carries the
    connection's state unchanged and the other outputs carry nothing. The
    node's declared ports come from its class (``node["_node_class"]`` when the
    caller attached it, else the registry); without one no output is filled
    here and the node's state stays unknown.
    """
    ports = bypass_ports(graph.nodes[node_id], graph.node_class(node_id), graph.input_types(node_id))

    fed: dict[str, dict[str, str]] = {}
    for link, state in incoming:
        port = link.ref.target_port or ""
        # Several edges into one port are passed on together: only what they
        # agree on is known about the result.
        fed[port] = (
            {dimension: value for dimension, value in fed[port].items() if state.get(dimension) == value}
            if port in fed
            else dict(state)
        )
    return {output: dict(fed[source]) for output, source in bypass_assignment(ports, fed).items()}


def _edge_id(edge: Any, fallback: str) -> str:
    edge_id = edge.get("id") if isinstance(edge, dict) else getattr(edge, "id", None)
    return fallback if edge_id is None else edge_id


def check_workflow_semantics(
    workflow: dict[str, Any],
    library: SemanticContractLibrary | None = None,
    *,
    registry: Any | None = None,
    graph: WorkflowGraph | None = None,
    fed_inputs: frozenset[tuple[str, str]] | None = None,
) -> SemanticCheckResult:
    """Propagate semantic state through the graph and check every edge.

    *graph* is the workflow already read (validation passes the one it
    built); without it the workflow is read here, with *registry*. A muted
    node and what it feeds are unknown. A bypassed node is checked as the
    engine runs it: see :func:`_bypassed_output_states`. A parameter that a
    link feeds has no known value here, whatever its field or its default
    says: the run replaces both with what the link delivers. *fed_inputs* are
    the inputs, as (node id, input), that a port of the subgraph around this
    level fills: the same thing from one level up, so their fields are not
    judged either. A link from a loop or try/catch body back into its control
    node is the next round's state, not a cycle.
    """
    if library is None:
        library = SemanticContractLibrary.bundled()
    if graph is None:
        graph = WorkflowGraph.read(workflow, registry)
    fed = fed_inputs or frozenset()
    result = SemanticCheckResult()
    nodes = graph.nodes
    states: dict[str, dict[str, dict[str, str]]] = {}

    # A graph with cycles cannot be fully checked: nodes inside a cycle are
    # ordered by declaration, so some of their edges resolve out of order.
    # Warn instead of silently skipping.
    held_back = graph.cycle_nodes
    if held_back:
        result.warnings.append(
            "graph contains a cycle through nodes "
            + ", ".join(sorted(held_back))
            + "; edges inside the cycle are not contract-checked"
        )
    for edge in graph.unreadable_edges:
        result.warnings.append(
            f"edge {_edge_id(edge, '<unidentified>')} has an unrecognized"
            " shape and was skipped"
        )
    for link in graph.links:
        source, target = link.ref.source, link.ref.target
        if source == target:
            result.warnings.append(
                f"edge {_edge_id(link.edge, source)} is a self-edge on node"
                f" '{source}' and was not contract-checked"
            )
        elif source not in nodes or target not in nodes:
            result.warnings.append(
                f"edge {_edge_id(link.edge, source)} references a missing node"
                f" ({source if source not in nodes else target}) and was skipped"
            )

    contracted_nodes: set[str] = set()
    passed_through: set[str] = set()
    contract_review: dict[str, str] = {}

    for node_id in graph.order:
        node = nodes[node_id]
        node_type = graph.node_type(node_id)
        if is_ui_only(node_type):
            states[node_id] = {}
            continue
        contract = library.contract_for(node_type)
        muted = bool(node.get("muted")) or node_flag(node, "muted")
        bypassed = not muted and (bool(node.get("bypassed")) or node_flag(node, "bypassed"))
        if muted or bypassed:
            contract = None
        # What the run hands the step where no link feeds it. The other branch
        # is only reached for a muted, bypassed or uncontracted node, whose
        # params no clause reads, so it keeps asking what the fields hold.
        params = graph.values_with_defaults(node_id) if contract is not None else graph.values(node_id)
        linked = {link.ref.target_port for link in graph.incoming.get(node_id, ())}
        params = {
            name: value for name, value in params.items()
            if name not in linked and (node_id, name) not in fed
        }

        # Resolve inbound states from predecessors that have been processed.
        # An edge whose source is not yet processed (cycle), whose output port
        # the producer does not declare, or whose producer has no contract is
        # surfaced as a warning or treated as fully-unknown state, never
        # silently dropped.
        incoming: list[tuple[Link, dict[str, str]]] = []
        for link in graph.incoming.get(node_id, ()):
            source, source_output = link.ref.source, link.ref.source_port or ""
            if source not in states:
                continue
            source_states = states[source]
            if source not in contracted_nodes:
                # Gradual: an uncontracted producer supplies unknown state,
                # which the assumption check below reports per dimension. A
                # bypassed producer is not unknown: it hands on, unchanged,
                # the state of the connection the engine passes to that output.
                incoming.append((link, source_states.get(source_output, {}) if source in passed_through else {}))
                continue
            output_state = source_states.get(source_output)
            if output_state is None:
                result.warnings.append(
                    f"edge {_edge_id(link.edge, source)} references output port"
                    f" '{source_output}' which node '{source}' does not declare;"
                    " its state is unchecked"
                )
                continue
            incoming.append((link, output_state))

        if bypassed:
            passed = _bypassed_output_states(graph, node_id, incoming)
            if passed:
                states[node_id] = passed
                passed_through.add(node_id)
                continue

        merged = _merge_states(
            [state for _, state in incoming], node_id, result
        )
        if contract is None:
            states[node_id] = {}
            if node_type:
                result.warnings.append(
                    f"node '{node_id}' (type {node_type}) has no semantic contract;"
                    " its data state is unknown"
                )
            continue
        contracted_nodes.add(node_id)
        contract_review[node_id] = contract.review_status

        # An assumption nobody feeds is unchecked; say so.
        supplied_ports = {link.ref.target_port or "" for link, _ in incoming}
        for port, clauses in contract.inputs.items():
            if port in supplied_ports:
                continue
            if any(clause.operator != "any" for clause in clauses):
                result.warnings.append(
                    f"node '{node_id}' assumes {clauses[0].dimension} on port"
                    f" '{port}' but no incoming edge supplies state for it;"
                    " the assumption is unchecked"
                )

        # Check assumptions on every incoming edge, with blame and coercions.
        for link, output_state in incoming:
            edge, source, target_input = link.edge, link.ref.source, link.ref.target_port or ""
            edge_id = _edge_id(edge, f"{source}->{node_id}")
            clauses = contract.inputs.get(target_input, [])
            for template_clause in clauses:
                clause = template_clause.resolve_required(params)
                if clause.operator == "any":
                    if template_clause.operator == "param_map":
                        result.warnings.append(
                            f"node '{node_id}' has an unresolved {template_clause.dimension} assumption parameter '{template_clause.param}'; the assumption is unverified"
                        )
                    continue
                observed = output_state.get(clause.dimension)
                accepted = clause.accepts(observed)
                result.checks.append({
                    "edge_id": edge_id,
                    "producer_node": source, "consumer_node": node_id,
                    "input_port": target_input, "dimension": clause.dimension,
                    "expected": clause.value if clause.operator == "eq" else list(clause.values),
                    "observed": observed or UNKNOWN,
                    "status": "satisfied" if accepted else "unverified" if observed in (None, UNKNOWN) else "violated",
                    "evidence_level": "declared",
                    "producer_contract_review": contract_review.get(source, "unknown"),
                    "consumer_contract_review": contract.review_status,
                })
                if accepted:
                    continue
                if observed in (None, UNKNOWN):
                    detection = _find_detection(library, clause.dimension, observed)
                    if detection is not None:
                        result.suggestions.append(
                            SuggestedFix(
                                edge_id=edge_id,
                                rule=detection,
                                dimension=clause.dimension,
                                from_value=UNKNOWN,
                                to_value=UNKNOWN,
                                explanation=(
                                    f"Node '{node_id}' assumes {clause.describe()} but the"
                                    f" state from '{source}' is unknown; a runtime"
                                    f" detection step ({detection.converter_node_type})"
                                    " can resolve it before execution."
                                ),
                            )
                        )
                    else:
                        result.warnings.append(
                            f"edge into '{node_id}' port {target_input}:"
                            f" {clause.dimension} is unknown and cannot be checked"
                        )
                    continue
                required_description = clause.value or "|".join(clause.values)
                violation = Violation(
                    edge_id=edge_id,
                    dimension=clause.dimension,
                    producer_node=source,
                    producer_guarantee=observed or "unknown",
                    consumer_node=node_id,
                    consumer_assumption=required_description,
                    observed_value=observed,
                    required_value=required_description,
                )
                result.violations.append(violation)
                result.ok = False
                coercion = (
                    _find_coercion(
                        library, clause.dimension, observed, clause.value or ""
                    )
                    if clause.operator == "eq"
                    else None
                )
                if coercion is not None:
                    result.suggestions.append(
                        SuggestedFix(
                            edge_id=violation.edge_id,
                            rule=coercion,
                            dimension=clause.dimension,
                            from_value=observed or "",
                            to_value=clause.value or "",
                            explanation=(
                                f"Insert {coercion.converter_node_type} to convert"
                                f" {clause.dimension} from {observed} to {clause.value}."
                                + (f" Requires: {', '.join(coercion.requires)}." if coercion.requires else "")
                            ),
                        )
                    )

        # Produce output states.
        node_states: dict[str, dict[str, str]] = {}
        port_states: dict[str, dict[str, str]] = {}
        for link, state in incoming:
            port_states[link.ref.target_port or ""] = state
        for output_port, guarantees in contract.outputs.items():
            if not guarantees:
                node_states[output_port] = dict(merged)
                continue
            node_states[output_port] = _apply_guarantees(
                contract, merged, params, output_port, port_states
            )
        states[node_id] = node_states

    result.node_states = states
    return result


# --------------------------------------------------------------------------
# Auto-fix insertion


def _make_edge(
    edge: dict[str, Any], *, source: str, source_output: str, target: str, target_input: str
) -> dict[str, Any]:
    """Clone the edge shape of the original workflow with new endpoints."""
    if isinstance(edge.get("from"), dict):
        return {
            "id": f"{source}-to-{target}",
            "from": {"node": source, "output": source_output},
            "to": {"node": target, "input": target_input},
        }
    return {
        "id": f"{source}-to-{target}",
        "from_node": source,
        "from_output": source_output,
        "to_node": target,
        "to_input": target_input,
    }


def apply_suggestions(
    workflow: dict[str, Any],
    result: SemanticCheckResult,
    *,
    only_edges: set[str] | None = None,
) -> dict[str, Any]:
    """Insert converter nodes for non-detection suggestions and rewire edges.

    Detection suggestions (runtime checks that resolve unknown state) are
    reported but not auto-inserted, because they need reference data such as
    a gene model BED and belong in the user's judgement.
    """
    workflow = dict(workflow)
    nodes = workflow.get("nodes", [])
    edges = [dict(edge) if isinstance(edge, dict) else dict(edge) for edge in workflow.get("edges", [])]
    if isinstance(nodes, dict):
        node_map = {node_id: dict(node) for node_id, node in nodes.items()}
    else:
        node_map = {
            node["id"]: dict(node) for node in nodes if isinstance(node, dict) and node.get("id")
        }

    inserted = 0
    for suggestion in result.suggestions:
        if suggestion.rule.detection:
            continue
        if only_edges is not None and suggestion.edge_id not in only_edges:
            continue
        target_index = next(
            (i for i, edge in enumerate(edges) if edge.get("id") == suggestion.edge_id), None
        )
        if target_index is None:
            continue
        edge = edges[target_index]
        ref = edge_ref(edge)
        if ref is None:
            continue
        source, target = ref.source, ref.target
        source_output, target_input = ref.source_port or "", ref.target_port or ""
        converter_id = f"auto_{suggestion.rule.converter_node_type}_{inserted + 1}"
        inserted += 1
        node_map[converter_id] = {
            "id": converter_id,
            "type": suggestion.rule.converter_node_type,
            "params": dict(suggestion.rule.params),
            "position": {"x": 0.0, "y": 0.0},
        }
        edges[target_index] = _make_edge(
            edge,
            source=source,
            source_output=source_output,
            target=converter_id,
            target_input=suggestion.rule.converter_input_port,
        )
        edges.append(
            _make_edge(
                edge,
                source=converter_id,
                source_output=suggestion.rule.converter_output_port,
                target=target,
                target_input=target_input,
            )
        )

    workflow["edges"] = edges
    workflow["nodes"] = node_map if isinstance(nodes, dict) else list(node_map.values())
    return workflow
