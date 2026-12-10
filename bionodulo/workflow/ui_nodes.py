"""What the editor decides about a node that the engine has to honour.

A ``note`` carries documentation text and a ``group`` is the frame drawn
around a set of nodes. Both are saved as ordinary workflow nodes, so every
layer that reads a workflow for execution (dependency resolution, validation,
ordering, the executor, run records) has to leave them out; otherwise a frame
is reported as an uninstalled custom node and fails the run.

The Mute and Bypass toggles live here too, with the rule that says which
connection a bypassed node hands to which output: the engine, its dry run and
the semantic check all read it from this module, so they cannot disagree.
"""

from __future__ import annotations

import logging
import weakref
from typing import Any, Iterable, NamedTuple

logger = logging.getLogger(__name__)

UI_ONLY_NODE_TYPES: frozenset[str] = frozenset({"note", "group"})


def is_ui_only(node_type: Any) -> bool:
    """Return True for a node type that is drawn on the canvas and never executed."""
    return isinstance(node_type, str) and node_type in UI_ONLY_NODE_TYPES


def node_flag(node: Any, name: str) -> bool:
    """Return whether the ``muted`` or ``bypassed`` toggle *name* is on for *node*.

    The editor stores the toggles under ``node.ui`` and saved templates under
    ``node.meta``; either one turns the behaviour on.
    """
    if not isinstance(node, dict):
        return False
    for section in ("ui", "meta"):
        values = node.get(section)
        if isinstance(values, dict) and values.get(name):
            return True
    return False


ANY_TYPES: frozenset[str] = frozenset({"ANY", "*"})

# A node class that sets one of these decides only when it runs where its data
# goes (if/else, switch, gate), joins branches (merge) or runs a body (loops,
# try/catch). The engine reads the same flags to route, merge and iterate.
CONTROL_FLOW_FLAGS: tuple[str, ...] = (
    "ROUTES_FLOW",
    "ALLOW_INACTIVE_INPUTS",
    "EXECUTES_LOOP_BODY",
    "EXECUTES_TRY_CATCH_BRANCHES",
)

# The types of a node's parameters. The editor draws an input of such a type
# as a widget on the node; the user can still give it a connection.
WIDGET_TYPES: frozenset[str] = frozenset({"BOOLEAN", "INT", "FLOAT", "JSON", "STRING"})

# These say nothing about what a port holds: two FILE ports can be a table and
# its log. Position alone is no reason to pair two of them.
ROLELESS_TYPES: frozenset[str] = frozenset({"FILE", "ANY"}) | WIDGET_TYPES

_BYPASS_MAPS_REPORTED: weakref.WeakSet[Any] = weakref.WeakSet()


def port_types(declared: Any) -> frozenset[str]:
    """Return the type names a declared port accepts or produces.

    A union is a tuple of names or one string joined with ``|`` or ``,``.
    A choice list, a missing declaration and anything else give no type.
    """
    if isinstance(declared, str):
        names: Iterable[Any] = declared.replace(",", "|").split("|")
    elif isinstance(declared, tuple) and declared and all(isinstance(member, str) for member in declared):
        names = declared
    else:
        return frozenset()
    return frozenset(name.strip().upper() for name in names if name.strip())


class BypassPorts(NamedTuple):
    """A node's ports as the bypass rule reads them (see :func:`bypass_assignment`).

    *outputs* and *inputs* hold the declared types in declaration order,
    *required* names the inputs the node cannot run without and *parameters*
    the inputs that are a setting of the node rather than a data port.
    *declared* is the node class's own ``BYPASS`` map when it has one.
    *control_flow* marks a node that routes, merges or iterates, and
    *same_name_first* a subgraph node, whose ports are paired by name before
    anything else.
    """

    outputs: list[tuple[str, frozenset[str]]]
    inputs: dict[str, frozenset[str]]
    required: frozenset[str] = frozenset()
    parameters: frozenset[str] = frozenset()
    declared: dict[str, str] | None = None
    control_flow: bool = False
    same_name_first: bool = False


def _declared_bypass(
    node_class: Any,
    outputs: list[tuple[str, frozenset[str]]],
    inputs: dict[str, frozenset[str]],
) -> dict[str, str] | None:
    """Return the ``BYPASS`` map of *node_class*, or ``None`` when it declares none.

    An entry that names an output or an input the node does not have is left
    out, and said once per class in the server log: a map that silently does
    nothing would look like a bypass that passes its data on.
    """
    raw = getattr(node_class, "BYPASS", None)
    if not isinstance(raw, dict):
        return None
    wanted = {str(output): str(source) for output, source in raw.items()}
    known = {output: wanted[output] for output, _types in outputs if wanted.get(output) in inputs}
    unknown = sorted(f"{output} <- {source}" for output, source in wanted.items() if output not in known)
    if unknown and node_class not in _BYPASS_MAPS_REPORTED:
        _BYPASS_MAPS_REPORTED.add(node_class)
        logger.warning(
            "BYPASS of %s names ports the node does not have; ignored: %s",
            getattr(node_class, "NODE_ID", None) or getattr(node_class, "__name__", node_class),
            ", ".join(unknown),
        )
    return known


def is_parameter_spec(spec: Any) -> bool:
    """Whether a declared input is a setting the editor draws as a widget, not a data port.

    The same test as the editor's: a choice list or one of ``WIDGET_TYPES``,
    unless the declaration asks for a port with ``forceInput`` or ``link``.
    """
    parts = spec if isinstance(spec, (list, tuple)) else (spec,)
    options = parts[1] if len(parts) > 1 and isinstance(parts[1], dict) else {}
    if options.get("forceInput") or options.get("link"):
        return False
    types = port_types(parts[0] if parts else None)
    return not types or types <= WIDGET_TYPES or bool(options.get("options"))


def bypass_ports(
    node: dict[str, Any],
    node_class: Any,
    input_types: dict[str, Any] | None,
) -> BypassPorts:
    """Return a node's output ports and input ports as the bypass rule reads them.

    Both are in declaration order. A node class declares them in
    ``RETURN_TYPES`` / ``RETURN_NAMES`` and ``INPUT_TYPES`` (pass the evaluated
    *input_types*); a subgraph node has no class and keeps its ports in
    ``params.input_ports`` / ``params.output_ports``, where a port saved
    without a type is ``ANY`` and every input port counts as required. A node
    with neither falls back to the names under ``node["outputs"]``, all
    ``ANY``.
    """

    def subgraph_ports(key: str) -> list[tuple[str, frozenset[str]]]:
        params = node.get("params")
        raw = params.get(key) if isinstance(params, dict) else None
        return [
            (str(entry["name"]), port_types(entry.get("type") or "ANY"))
            for entry in (raw if isinstance(raw, (list, tuple)) else ())
            if isinstance(entry, dict) and entry.get("name")
        ]

    inputs: dict[str, frozenset[str]] = {}
    required: set[str] = set()
    parameters: set[str] = set()
    is_subgraph = False
    return_types = list(getattr(node_class, "RETURN_TYPES", ()) or ()) if node_class is not None else []
    if return_types:
        return_names = list(getattr(node_class, "RETURN_NAMES", ()) or ())
        outputs = [
            (str(return_names[index]) if index < len(return_names) else f"output_{index}", port_types(return_type))
            for index, return_type in enumerate(return_types)
        ]
    elif node_class is None and node.get("type") == "subgraph":
        is_subgraph = True
        outputs = subgraph_ports("output_ports")
        inputs = dict(subgraph_ports("input_ports"))
        required.update(inputs)
    else:
        declared = node.get("outputs")
        outputs = [(str(name), ANY_TYPES) for name in (declared if isinstance(declared, dict) else {})]

    for section in ("required", "optional"):
        section_inputs = (input_types or {}).get(section) or {}
        if isinstance(section_inputs, dict):
            for name, spec in section_inputs.items():
                if str(name) in inputs:
                    continue
                inputs[str(name)] = port_types(spec[0] if isinstance(spec, (list, tuple)) and spec else spec)
                if section == "required":
                    required.add(str(name))
                if is_parameter_spec(spec):
                    parameters.add(str(name))
    return BypassPorts(
        outputs=outputs,
        inputs=inputs,
        required=frozenset(required),
        parameters=frozenset(parameters),
        declared=_declared_bypass(node_class, outputs, inputs),
        control_flow=any(getattr(node_class, flag, False) for flag in CONTROL_FLOW_FLAGS),
        same_name_first=is_subgraph,
    )


def _same_any(types: frozenset[str]) -> frozenset[str]:
    """Write ``*`` as ``ANY``, so the two spellings compare equal."""
    return frozenset("ANY" if name in ANY_TYPES else name for name in types)


def _rule_inputs(ports: BypassPorts, fed: set[str]) -> dict[str, frozenset[str]]:
    """Return the inputs the rule weighs: the declared ones, then undeclared connections as ``ANY``."""
    inputs = {name: _same_any(types) for name, types in ports.inputs.items()}
    for name in sorted(fed.difference(inputs)):
        inputs[name] = _same_any(ANY_TYPES)
    return inputs


def _main_input(ports: BypassPorts, inputs: dict[str, frozenset[str]], fed: set[str]) -> str | None:
    """Return the main input of rule 3 of :func:`bypass_assignment`, or ``None`` when nothing is connected."""
    order = list(inputs)
    return min(
        (name for name in order if name in fed),
        key=lambda name: (name in ports.parameters, name not in ports.required, order.index(name)),
        default=None,
    )


def bypass_assignment(ports: BypassPorts, connected: Iterable[str]) -> dict[str, str]:
    """Decide which incoming connection each output of a bypassed node passes on.

    The bypass rule is "main path only": a bypassed node hands on what flows
    along its main path and nothing else, so a reference, an index or a
    database connected beside the main input never becomes its result.

    1. A node class that declares ``BYPASS = {output: input}`` is bypassed
       exactly by that map: an output is filled when the input it names is
       connected. An empty map passes nothing.
    2. A control-flow node (``CONTROL_FLOW_FLAGS``) passes nothing: where its
       data would have gone is only decided when it runs.
    3. Otherwise the main input is the first connected required port in
       declaration order, or the first connected port when no required one is
       connected. A parameter that was given a connection (a thread count, a
       sample name) is the main input only when no port is connected. The
       first output is filled from the main input when their declared types
       are compatible: equal, or the output's type is a member of the input's
       union. ``ANY`` is a type of its own here, so an ``ANY`` input fills
       only an ``ANY`` output. When the two are not compatible the node passes
       nothing at all.
    4. Paired data: the inputs that directly follow the main input, are
       connected and declare exactly the main input's types continue the main
       run, and output k is filled from the k-th input of that run for as long
       as it declares exactly the first output's types. That keeps R1 on the
       first and R2 on the second output of a paired-end step. The run ends at
       a connected input of another type and at an unconnected input of the
       same type, so no output takes the input of another position. Ports of
       a type in ``ROLELESS_TYPES`` are never paired this way.
    5. No other output is filled.

    A subgraph node first pairs each output with the connected input of the
    same name, then applies 3 to 5 to the ports that are left. A connection
    into a port the node does not declare comes after the declared inputs, as
    ``ANY``. Nothing wider than rule 3 is compatible: a list of T does not
    fill a T output, and neither does a type that merely shares a name prefix
    (an index is not the file it indexes).

    *connected* names the inputs that are fed by a connection. Returns
    ``{output port: input port}`` for the outputs that are filled, in output
    declaration order; every other output carries nothing.
    """
    fed = {str(name) for name in connected}
    if ports.declared is not None:
        return {output: source for output, source in ports.declared.items() if source in fed}
    if ports.control_flow:
        return {}

    inputs = _rule_inputs(ports, fed)
    outputs = [(name, _same_any(types)) for name, types in ports.outputs]

    assignment: dict[str, str] = {}
    if ports.same_name_first:
        for output, types in outputs:
            if output in fed and types & inputs[output]:
                assignment[output] = output
        outputs = [(output, types) for output, types in outputs if output not in assignment]
        for name in assignment:
            del inputs[name]

    order = list(inputs)
    main = _main_input(ports, inputs, fed)
    if main is not None and outputs and outputs[0][1] & inputs[main]:
        main_run = [main]
        following = [] if (inputs[main] | outputs[0][1]) & ROLELESS_TYPES else order[order.index(main) + 1 :]
        for name in following:
            if inputs[name] != inputs[main]:
                if name in fed:
                    break
                continue
            if name not in fed:
                break
            main_run.append(name)
        for (output, types), source in zip(outputs, main_run):
            if types != outputs[0][1]:
                break
            assignment[output] = source
    return {output: assignment[output] for output, _types in ports.outputs if output in assignment}


def _type_names(types: frozenset[str]) -> str:
    return "|".join(sorted(types))


def why_bypass_passes_nothing(ports: BypassPorts, connected: Iterable[str]) -> str:
    """Say why :func:`bypass_assignment` fills no output of these *ports*, for the run log.

    Of the main path rule that is the input it took as the main one and the
    type the first output asks for, for example
    ``main input input_bed is BED, output clipped_bam needs BAM``.
    """
    fed = {str(name) for name in connected}
    if ports.declared is not None:
        named = sorted(set(ports.declared.values()))
        if not named:
            return "this kind of node passes nothing when bypassed"
        return f"it passes on only {', '.join(named)}, and nothing is connected there"
    if ports.control_flow:
        return "a control-flow node passes nothing"
    if not ports.outputs:
        return "it has no outputs"
    inputs = _rule_inputs(ports, fed)
    main = _main_input(ports, inputs, fed)
    if main is None:
        return "no input carries a value"
    output, output_types = ports.outputs[0]
    source_part = f"is {_type_names(inputs[main])}" if inputs[main] else "has no type"
    output_types = _same_any(output_types)
    output_part = f"needs {_type_names(output_types)}" if output_types else "has no type"
    return f"main input {main} {source_part}, output {output} {output_part}"
