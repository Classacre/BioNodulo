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

from typing import Any, Iterable, Sequence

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


def bypass_ports(
    node: dict[str, Any],
    node_class: Any,
    input_types: dict[str, Any] | None,
) -> tuple[list[tuple[str, frozenset[str]]], dict[str, frozenset[str]]]:
    """Return a node's output ports and input ports with their declared types.

    Outputs are in declaration order. A node class declares them in
    ``RETURN_TYPES`` / ``RETURN_NAMES`` and ``INPUT_TYPES`` (pass the evaluated
    *input_types*); a subgraph node has no class and keeps its ports in
    ``params.input_ports`` / ``params.output_ports``, where a port saved
    without a type is ``ANY``. A node with neither falls back to the names
    under ``node["outputs"]``, all ``ANY``.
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
    return_types = list(getattr(node_class, "RETURN_TYPES", ()) or ()) if node_class is not None else []
    if return_types:
        return_names = list(getattr(node_class, "RETURN_NAMES", ()) or ())
        outputs = [
            (str(return_names[index]) if index < len(return_names) else f"output_{index}", port_types(return_type))
            for index, return_type in enumerate(return_types)
        ]
    elif node_class is None and node.get("type") == "subgraph":
        outputs = subgraph_ports("output_ports")
        inputs = dict(subgraph_ports("input_ports"))
    else:
        declared = node.get("outputs")
        outputs = [(str(name), ANY_TYPES) for name in (declared if isinstance(declared, dict) else {})]

    for section in ("required", "optional"):
        section_inputs = (input_types or {}).get(section) or {}
        if isinstance(section_inputs, dict):
            for name, spec in section_inputs.items():
                inputs.setdefault(str(name), port_types(spec[0] if isinstance(spec, (list, tuple)) and spec else spec))
    return outputs, inputs


def bypass_assignment(
    outputs: Sequence[tuple[str, frozenset[str]]],
    connections: Sequence[tuple[str, frozenset[str]]],
) -> dict[str, str]:
    """Decide which incoming connection each output of a bypassed node passes on.

    The bypass rule: outputs are filled in declaration order, each from the
    first incoming connection, in input declaration order, that is not used
    yet and whose declared type is compatible. A connection is used at most
    once, so the second output of a type gets the second input of that type.
    Compatible means the two declared types are equal, the output type is a
    member of the input's union, or either side is ``ANY``. Nothing wider
    counts: a list of T does not fill a T output, and neither does a type that
    merely shares a name prefix (an index is not the file it indexes). An
    output that finds no connection carries nothing.

    *outputs* and *connections* are ``(port, declared types)`` pairs;
    *connections* holds only the inputs that are fed by an edge. Returns
    ``{output port: input port}`` for the outputs that are filled.
    """
    assignment: dict[str, str] = {}
    used: set[str] = set()
    for output, wanted in outputs:
        for source, offered in connections:
            if source in used:
                continue
            if wanted & ANY_TYPES or offered & (wanted | ANY_TYPES):
                assignment[output] = source
                used.add(source)
                break
    return assignment
