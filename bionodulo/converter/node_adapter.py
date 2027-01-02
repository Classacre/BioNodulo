"""A workflow read from a file of another program, in the shape the canvas takes."""

from __future__ import annotations

from typing import Any


def node_parameters(node: dict[str, Any]) -> dict[str, Any]:
    """Editor ``params`` are authoritative; reject conflicting legacy values."""
    params = node.get("params") or {}
    widgets = node.get("widgets") or {}
    if not isinstance(params, dict) or not isinstance(widgets, dict):
        raise ValueError(f"Node {node.get('id')!r} params/widgets must be objects")
    conflict = {name for name in params.keys() & widgets.keys() if params[name] != widgets[name]}
    if conflict:
        raise ValueError(f"Node {node.get('id')!r} has conflicting params/widgets: {', '.join(sorted(conflict))}")
    return {**widgets, **params}


def canonicalize_foreign_workflow(workflow: dict[str, Any]) -> dict[str, Any]:
    """Give structural foreign imports the canvas' actual node/edge shape."""
    nodes = workflow.get("nodes", [])
    node_by_id = {node["id"]: node for node in nodes}
    canonical_nodes: list[dict[str, Any]] = []
    for node in nodes:
        inputs = node.get("inputs") or {}
        outputs = node.get("outputs") or {}
        position = node.get("position", node.get("pos", [100, 100]))
        params = node_parameters(node)
        canonical_nodes.append({
            "id": node["id"], "type": node["type"], "position": position,
            "params": params, "meta": node.get("meta", {}),
            "node_info": {
                "id": node["type"], "display_name": "Imported tool — review before run",
                "category": "imported", "input_types": {
                    "required": {name: {"type": (spec.get("type", "FILE") if isinstance(spec, dict) else "FILE")}
                                 for name, spec in inputs.items()},
                },
                "return_names": list(outputs),
                "return_types": [(spec.get("type", "FILE") if isinstance(spec, dict) else "FILE")
                                 for spec in outputs.values()],
            },
        })
    canonical_edges: list[dict[str, Any]] = []
    from bionodulo.workflow.graph import edge_source, edge_source_port, edge_target, edge_target_port

    for edge in workflow.get("edges", []):
        source, target = str(edge_source(edge)), str(edge_target(edge))
        source_port, target_port = edge_source_port(edge), edge_target_port(edge)
        source_outputs = node_by_id[source].get("outputs") or {}
        target_inputs = node_by_id[target].get("inputs") or {}
        if source_port == "default" and len(source_outputs) == 1:
            source_port = next(iter(source_outputs))
        if target_port == "default" and len(target_inputs) == 1:
            target_port = next(iter(target_inputs))
        if source_port not in source_outputs or target_port not in target_inputs:
            raise ValueError("Foreign workflow edge cannot be mapped to an editor port")
        canonical_edges.append({
            "id": edge.get("id") or f"edge_{source}_{target}_{target_port}",
            "from": {"node": source, "output": source_port},
            "to": {"node": target, "input": target_port},
        })
    return {
        "version": "2.0", "app": "bionodulo", "description": "",
        "groups": [], "outputs": {}, "parameters": [], "comments": [],
        **workflow, "nodes": canonical_nodes, "edges": canonical_edges,
    }
