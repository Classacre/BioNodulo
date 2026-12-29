"""Re-layout template workflows and emit thumbnail PNGs with embedded workflow.

Each template named is re-laid-out into columns by topological depth, then
rendered as a 640x400 thumbnail. The original JSON is embedded into the PNG via
the BioNodulo tEXt chunk used everywhere else in the codebase, so the thumbnail
itself can be drag-and-dropped to load the workflow. A template with frames
(nodes of type ``group``) is not re-laid-out: columns would leave its frames
behind. Its thumbnail draws each frame as a tinted box with its title, as the
editor's thumbnails do.

Node sizes come from ``--measurements`` (sizes measured in the editor) when
given, otherwise from ``estimate_node_height``, which follows the estimate the
editor's thumbnails use (``estimateNodeHeight`` in
web/src/utils/workflowThumbnail.ts): the geometry constants are those of
web/src/utils/nodeLayout.ts, under the same names, and the parameters a node
shows by default follow ``partitionParams`` in web/src/utils/paramVisibility.ts
(required, changed and linked ones, and those a changed one switches on; all
of them on a node with ``ALWAYS_SHOWN_PARAMS`` or fewer).
tests/templates/test_thumbnails.py fails when
a constant here and there differ.

``--render-only`` draws the thumbnail from the JSON as it stands, without moving
a node: the way to redraw a template with frames, or one laid out by hand.

Usage:
    python -m scripts.relayout_templates [--dry-run] [template.json ...]
    python -m scripts.relayout_templates --render-only template.json [...]

Naming no template takes all of them, which replaces hand-made layouts.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict, deque
from functools import lru_cache
from pathlib import Path
from typing import Any

from bionodulo import __version__
from bionodulo.provenance.workflow_embed import _embed_in_png

REPO_ROOT = Path(__file__).resolve().parent.parent
TEMPLATES_DIR = REPO_ROOT / "templates"

# The node geometry of the editor canvas (web/src/utils/nodeLayout.ts).
NODE_WIDTH = 220
NODE_NOTE_WIDTH = 260
NODE_HEADER_H = 32
NODE_PIN_H = 22
NODE_FIELD_ROW_H = 24
NODE_LINKED_ROW_H = 18
NODE_TEXT_FIELD_H = 50
NODE_TEXT_LINE_H = 18
NODE_TEXT_MAX_LINES = 8
NODE_FILE_FIELD_H = 46
NODE_FIELDS_PAD = 10
NODE_TEXT_BOX_TEXT_W = 182
NODE_NOTE_TEXT_W = 242
NODE_NOTE_PAD = 12
TEXT_CHAR_W = 7
TEXT_SPACE_W = 3.5
TEXT_TAB_W = 8 * TEXT_SPACE_W
# A node with at most this many parameter fields shows all of them
# (web/src/utils/paramVisibility.ts).
ALWAYS_SHOWN_PARAMS = 6
COL_GAP = 360  # column-to-column distance in workflow space
ROW_GAP = 60   # vertical gap between stacked nodes in the same column
ORIGIN_X = 80
ORIGIN_Y = 80
# A frame's size when it has none of its own (GROUP_DEFAULT_SIZE in web/src/utils/nodeColor.ts).
FRAME_DEFAULT_W = 320
FRAME_DEFAULT_H = 200
FRAME_DEFAULT_COLOR = "#6366f1"

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError as exc:  # pragma: no cover - dev tooling
    print(f"Pillow is required: {exc}", file=sys.stderr)
    sys.exit(1)


@lru_cache(maxsize=1)
def _object_info() -> dict[str, dict[str, Any]]:
    """The catalogue the API serves: each node's inputs and outputs drive its drawn height.

    Loaded on first use, because it imports every node module.
    """
    from bionodulo.nodes.registry import NodeRegistry

    registry = NodeRegistry.create_isolated()
    registry.load_builtin_nodes()
    return registry.object_info()


def is_note(node: dict[str, Any]) -> bool:
    return node.get("type") == "note"


def is_reroute(node: dict[str, Any]) -> bool:
    return node.get("type") == "reroute"


def is_frame(node: dict[str, Any]) -> bool:
    return node.get("type") == "group"


def _spec_parts(spec: Any) -> tuple[Any, dict[str, Any], list[Any] | None]:
    """(type, options dict, choices) of an input spec.

    The registry returns node specs as ``(type, options_dict)`` tuples, a list
    of choices standing for the type; the frontend normalizes those into flat
    dicts. Both are accepted.
    """
    if isinstance(spec, (list, tuple)) and spec:
        type_name = spec[0]
        config = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
    elif isinstance(spec, dict):
        type_name = spec.get("type")
        config = spec
    else:
        return None, {}, None
    if isinstance(type_name, (list, tuple)) and type_name:
        return "STRING", config, list(type_name)
    options = config.get("options")
    return type_name, config, list(options) if isinstance(options, (list, tuple)) else None


def _is_interactive_spec(spec: Any) -> bool:
    """Mirror isInteractiveWidgetSpec in web/src/utils/nodeLayout.ts: the parameter is a field on the node."""
    type_name, config, options = _spec_parts(spec)
    if config.get("forceInput") or config.get("link"):
        return False
    return bool(options) or type_name in ("BOOLEAN", "INT", "FLOAT", "JSON", "STRING")


def _is_inline_file(meta: dict[str, Any], key: str, spec: Any) -> bool:
    """Mirror isInlineFileValueSpec: Input File's path is both a port and a field."""
    return meta.get("id") == "input_file" and key == "file" and _spec_parts(spec)[0] == "FILE"


def _js_string(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _same_value(actual: Any, expected: Any) -> bool:
    """A stored value and a default or expected value are the same setting ("4" and 4 are)."""
    if actual is None or expected is None:
        return actual is expected
    return _js_string(actual) == _js_string(expected)


def _is_visible(spec: Any, specs: dict[str, Any], params: dict[str, Any]) -> bool:
    """Mirror isNodeInputVisible in web/src/utils/nodeInputVisibility.ts (``displayOptions.show``)."""
    show = (_spec_parts(spec)[1].get("displayOptions") or {}).get("show") or {}
    for controller, expected in show.items():
        actual = params[controller] if controller in params else _spec_parts(specs.get(controller))[1].get("default")
        expected_values = expected if isinstance(expected, list) else [expected]
        if not any(_same_value(actual, value) for value in expected_values):
            return False
    return True


def _is_changed(params: dict[str, Any], key: str, default: Any) -> bool:
    """Mirror isParamChanged in web/src/utils/paramVisibility.ts."""
    if params.get(key) is None:
        return False
    stored = params[key]
    if isinstance(stored, (dict, list)) or isinstance(default, (dict, list)):
        return json.dumps(stored, separators=(",", ":")) != json.dumps(default, separators=(",", ":"))
    return default is None or not _same_value(stored, default)


def _is_switched_on(spec: Any, specs: dict[str, Any], params: dict[str, Any]) -> bool:
    """Mirror switchedOn in web/src/utils/paramVisibility.ts: a changed parameter brought this one up."""
    show = (_spec_parts(spec)[1].get("displayOptions") or {}).get("show") or {}
    changed = [
        controller for controller in show
        if controller in specs and _is_changed(params, controller, _spec_parts(specs[controller])[1].get("default"))
    ]
    if not changed:
        return False
    at_defaults = {key: value for key, value in params.items() if key not in changed}
    return not _is_visible(spec, specs, at_defaults)


def wrapped_line_count(text: str, width: float) -> int:
    """Mirror wrappedLineCount in web/src/utils/nodeLayout.ts: lines of ``text`` wrapped in ``width`` px."""
    per_line = max(1, int(width // TEXT_CHAR_W))
    lines = 0
    for paragraph in text.split("\n"):
        lines += 1
        used = 0.0
        for word in re.findall(r"[^ \t]+|[ \t]", paragraph):
            if word == "\t":
                used = (used // TEXT_TAB_W + 1) * TEXT_TAB_W
            elif word == " ":
                used += TEXT_SPACE_W
            elif used + len(word) * TEXT_CHAR_W <= width:
                used += len(word) * TEXT_CHAR_W
            else:
                # The word starts a new line, and one too long for a line is broken.
                if used > 0:
                    lines += 1
                rest = (len(word) - 1) % per_line + 1
                lines += (len(word) - rest) // per_line
                used = rest * TEXT_CHAR_W
    return lines


def _node_meta(node_type: str) -> dict[str, Any]:
    """Return a frontend-shaped metadata dict for a node type."""
    raw = _object_info().get(node_type) or {}
    if "input_types" in raw:
        return raw
    inputs = raw.get("input") or {}
    return {
        "id": raw.get("name") or node_type,
        "description": raw.get("description"),
        "input_types": {
            "required": (inputs.get("required") or {}),
            "optional": (inputs.get("optional") or {}),
        },
        "return_types": list(raw.get("output") or []),
    }


def _stored_width(node: dict[str, Any]) -> int | None:
    """The width stored on a node (given when it was added, or by resizing), as drawnWidth reads it."""
    width = (node.get("ui") or {}).get("width")
    return int(width) if isinstance(width, (int, float)) and not isinstance(width, bool) and width > 0 else None


def _field_height(meta: dict[str, Any], key: str, spec: Any, value: Any, text_width: float = NODE_TEXT_BOX_TEXT_W) -> int:
    type_name, config, _ = _spec_parts(spec)
    if config.get("multiline") or type_name == "JSON":
        shown = value if value is not None else config.get("default")
        text = shown if isinstance(shown, str) else "" if shown is None else json.dumps(shown, indent=2)
        lines = min(wrapped_line_count(text, text_width), NODE_TEXT_MAX_LINES)
        return NODE_TEXT_FIELD_H + (lines - 1) * NODE_TEXT_LINE_H
    shown = value if value is not None else config.get("default")
    if config.get("multiple") is True and not config.get("options") and type_name in ("STRING", "INT", "FLOAT") and isinstance(shown, list):
        # Several values stand one on each line.
        return NODE_FIELD_ROW_H + (min(max(len(shown), 1), NODE_TEXT_MAX_LINES) - 1) * NODE_TEXT_LINE_H
    return NODE_FILE_FIELD_H if _is_inline_file(meta, key, spec) else NODE_FIELD_ROW_H


def estimate_node_height(node: dict[str, Any], linked: frozenset[str] = frozenset()) -> int:
    """Estimate the height the canvas draws a node at, for the laid-out positions.

    The canvas measures the DOM; this follows estimateNodeHeight in
    web/src/utils/workflowThumbnail.ts at the default parameter density, which
    errs towards a taller node. ``linked`` names the parameters a link feeds.
    """
    ui = node.get("ui") or {}
    if is_reroute(node):
        return 20
    if ui.get("collapsed"):
        return NODE_HEADER_H
    if ui.get("height"):
        return int(ui["height"])
    params = node.get("params") or {}
    if is_note(node):
        lines = wrapped_line_count(str(params.get("text") or ""), NODE_NOTE_TEXT_W)
        return NODE_HEADER_H + 2 + NODE_NOTE_PAD + lines * NODE_TEXT_LINE_H

    # A type outside the catalogue (a subgraph) is described by the metadata saved with the node.
    node_type = node.get("type") or ""
    meta = _node_meta(node_type) if node_type in _object_info() else node.get("node_info") or _node_meta(node_type)
    input_types = meta.get("input_types") or {}
    required = input_types.get("required") or {}
    all_specs = {**required, **(input_types.get("optional") or {})}
    visible = {key: spec for key, spec in all_specs.items() if _is_visible(spec, all_specs, params)}
    entries = [
        (key, spec) for key, spec in visible.items()
        if _is_interactive_spec(spec) or _is_inline_file(meta, key, spec)
    ]
    shown, more, advanced = entries, [], []
    if len(entries) > ALWAYS_SHOWN_PARAMS:
        kept = ui.get("shownParams") or []
        shown = []
        for key, spec in entries:
            config = _spec_parts(spec)[1]
            if (
                key in required or key in linked or key in kept or _is_changed(params, key, config.get("default"))
                or _is_switched_on(spec, all_specs, params)
            ):
                shown.append((key, spec))
            elif config.get("advanced"):
                advanced.append((key, spec))
            else:
                more.append((key, spec))
    expanded = ui.get("paramsExpanded")
    if not expanded:
        drawn = shown
    elif expanded == "more" and more:
        drawn = shown + more
    else:
        drawn = shown + more + advanced
    toggles = (1 if more else 0) + (1 if advanced and (not more or expanded) else 0)
    # A text box wraps in the room a wider node gives it.
    text_width = NODE_TEXT_BOX_TEXT_W + max(0, (_stored_width(node) or NODE_WIDTH) - NODE_WIDTH)
    fields = sum(
        NODE_LINKED_ROW_H if key in linked else _field_height(meta, key, spec, params.get(key), text_width)
        for key, spec in drawn
    ) + toggles * NODE_FIELD_ROW_H

    field_keys = {key for key, _ in entries}
    inputs = sum(1 for key, spec in visible.items() if key not in field_keys or _is_inline_file(meta, key, spec))
    ports = max(inputs, len(meta.get("return_types") or [])) * NODE_PIN_H
    # The port rows' padding above them, and the node's border (2 px wide on a subgraph).
    border = 4 if node.get("type") == "subgraph" else 2
    return NODE_HEADER_H + 2 + ports + (fields + NODE_FIELDS_PAD if fields else 0) + border


def topological_layers(nodes: list[dict[str, Any]], edges: list[dict[str, Any]]) -> dict[str, int]:
    """Assign a column index to each non-note, non-reroute node by longest-path depth."""
    adj: dict[str, list[str]] = defaultdict(list)
    in_deg: dict[str, int] = defaultdict(int)
    ids = {node["id"] for node in nodes if not is_note(node)}
    for node_id in ids:
        in_deg.setdefault(node_id, 0)
    for edge in edges:
        a = edge.get("from", {}).get("node")
        b = edge.get("to", {}).get("node")
        if a in ids and b in ids:
            adj[a].append(b)
            in_deg[b] += 1
    queue: deque[str] = deque(node_id for node_id, deg in in_deg.items() if deg == 0)
    order: list[str] = []
    while queue:
        node_id = queue.popleft()
        order.append(node_id)
        for nxt in adj[node_id]:
            in_deg[nxt] -= 1
            if in_deg[nxt] == 0:
                queue.append(nxt)
    layer: dict[str, int] = {node_id: 0 for node_id in ids}
    for node_id in order:
        for nxt in adj[node_id]:
            if layer[nxt] < layer[node_id] + 1:
                layer[nxt] = layer[node_id] + 1
    return layer


def _node_dimensions(
    node: dict[str, Any], measurements: dict[str, Any], linked: frozenset[str] = frozenset(),
) -> tuple[int, int]:
    if is_frame(node):
        ui = node.get("ui") or {}
        return int(ui.get("width") or FRAME_DEFAULT_W), int(ui.get("height") or FRAME_DEFAULT_H)
    measured = measurements.get(node["id"], {})
    default = 20 if is_reroute(node) else _stored_width(node) or (NODE_NOTE_WIDTH if is_note(node) else NODE_WIDTH)
    width = int(measured.get("width") or default)
    height = int(measured.get("height") or estimate_node_height(node, linked))
    return width, height


def _node_sizes(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]], measurements: dict[str, Any] | None,
) -> dict[str, dict[str, int]]:
    """The size of every node: measured where given, else estimated knowing which parameters links feed."""
    linked: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        linked[edge.get("to", {}).get("node")].add(edge.get("to", {}).get("input"))
    sizes = {}
    for node in nodes:
        width, height = _node_dimensions(node, measurements or {}, frozenset(linked[node["id"]]))
        sizes[node["id"]] = {"width": width, "height": height}
    return sizes


def relayout(workflow: dict[str, Any], measurements: dict[str, Any] | None = None) -> dict[str, Any]:
    nodes = list(workflow.get("nodes") or [])
    if any(is_frame(node) for node in nodes):
        raise ValueError("it has frames, which a column layout would leave behind; arrange it in the editor")
    edges = list(workflow.get("edges") or [])
    layer = topological_layers(nodes, edges)

    columns: dict[int, list[dict[str, Any]]] = defaultdict(list)
    notes: list[dict[str, Any]] = []
    for node in nodes:
        if is_note(node):
            notes.append(node)
            continue
        columns[layer.get(node["id"], 0)].append(node)

    # Stable ordering within a column: keep edge-source order where possible,
    # falling back to insertion order to keep diffs minimal.
    incoming_index: dict[str, int] = {}
    for index, edge in enumerate(edges):
        target = edge.get("to", {}).get("node")
        if target and target not in incoming_index:
            incoming_index[target] = index

    measurements = _node_sizes(nodes, edges, measurements)
    parents: dict[str, list[str]] = defaultdict(list)
    for edge in edges:
        parents[edge.get("to", {}).get("node")].append(edge.get("from", {}).get("node"))
    working = [node for node in nodes if not is_note(node)]
    total_height = sum(_node_dimensions(node, measurements)[1] + ROW_GAP for node in working)
    tallest = max((_node_dimensions(node, measurements)[1] for node in working), default=0)
    target_height = max(tallest + ROW_GAP, min(1400, math.ceil(math.sqrt(total_height * COL_GAP / 1.7))))
    assigned: dict[str, tuple[int, int]] = {}
    column_heights: dict[int, int] = defaultdict(int)
    column_widths: dict[int, int] = defaultdict(int)

    # A wide set of independent plots or source nodes must not become one
    # several-thousand-pixel tower. Spill full columns to the right, while
    # keeping every target strictly to the right of all its own parents.
    for col_index in sorted(columns):
        column_nodes = sorted(
            columns[col_index],
            key=lambda n: (incoming_index.get(n["id"], 10_000 + nodes.index(n)), n.get("id") or ""),
        )
        for node in column_nodes:
            width, height = _node_dimensions(node, measurements)
            column = max((assigned[parent][0] + 1 for parent in parents[node["id"]] if parent in assigned), default=0)
            while column_heights[column] and column_heights[column] + height > target_height:
                column += 1
            assigned[node["id"]] = (column, column_heights[column])
            column_heights[column] += height + ROW_GAP
            column_widths[column] = max(column_widths[column], width)

    column_x = {}
    next_x = ORIGIN_X
    for column in sorted(column_heights):
        column_x[column] = next_x
        next_x += column_widths[column] + COL_GAP - NODE_WIDTH
    full_height = max(column_heights.values(), default=0)
    new_nodes = []
    for node in working:
        column, y = assigned[node["id"]]
        new_nodes.append({**node, "position": [column_x[column], ORIGIN_Y + y + (full_height - column_heights[column]) // 2]})

    # Stack notes vertically on the left at negative X so they stay out of the main flow.
    note_y = ORIGIN_Y
    for note in notes:
        new_note = dict(note)
        width, height = _node_dimensions(note, measurements)
        new_note["position"] = [ORIGIN_X - width - ROW_GAP * 2, note_y]
        new_nodes.append(new_note)
        note_y += height + ROW_GAP

    # Preserve original ordering so JSON diffs are smaller.
    by_id = {node["id"]: node for node in new_nodes}
    ordered = [by_id[node["id"]] for node in nodes if node["id"] in by_id]

    out = dict(workflow)
    out["nodes"] = ordered
    return out


def render_thumbnail(
    workflow: dict[str, Any], width: int = 640, height: int = 400,
    measurements: dict[str, Any] | None = None,
) -> Image.Image:
    # Native saves accept both editor {x, y} positions and legacy [x, y]
    # positions. Normalize a local copy so thumbnail rendering neither fails
    # for newer templates nor rewrites their embedded source graph.
    nodes = []
    for node in workflow.get("nodes") or []:
        position = node.get("position", [0, 0])
        if isinstance(position, dict):
            position = [position.get("x", 0), position.get("y", 0)]
        nodes.append({**node, "position": position})
    edges = workflow.get("edges") or []
    measurements = _node_sizes(nodes, edges, measurements)
    if not nodes:
        img = Image.new("RGB", (width, height), color=(15, 23, 42))
        return img

    min_x = min(node["position"][0] for node in nodes)
    min_y = min(node["position"][1] for node in nodes)
    max_x = max(node["position"][0] + _node_dimensions(node, measurements)[0] for node in nodes)
    max_y = max(node["position"][1] + _node_dimensions(node, measurements)[1] for node in nodes)

    pad = 24
    bbox_w = max_x - min_x + pad * 2
    bbox_h = max_y - min_y + pad * 2
    scale = min(width / bbox_w, height / bbox_h)
    off_x = (width - bbox_w * scale) / 2 + (pad - min_x) * scale
    off_y = (height - bbox_h * scale) / 2 + (pad - min_y) * scale

    def to_screen(x: float, y: float) -> tuple[float, float]:
        return x * scale + off_x, y * scale + off_y

    img = Image.new("RGB", (width, height), color=(15, 23, 42))
    draw = ImageDraw.Draw(img, "RGBA")

    try:
        font = ImageFont.truetype("arial.ttf", max(10, int(11 * scale)))
    except OSError:
        font = ImageFont.load_default()

    # Frames first, behind everything they hold.
    for frame in (node for node in nodes if is_frame(node)):
        fw, fh = _node_dimensions(frame, measurements)
        x0, y0 = to_screen(*frame["position"])
        x1, y1 = to_screen(frame["position"][0] + fw, frame["position"][1] + fh)
        color = (frame.get("ui") or {}).get("color") or FRAME_DEFAULT_COLOR
        draw.rounded_rectangle(
            [x0, y0, x1, y1], radius=max(2, int(8 * scale)),
            fill=_hex_to_rgba(color, 20), outline=_hex_to_rgba(color, 150), width=1,
        )
        title = (frame.get("ui") or {}).get("title") or ""
        if draw.textlength(title, font=font) > x1 - x0 - 8:
            while title and draw.textlength(title + "...", font=font) > x1 - x0 - 8:
                title = title[:-1]
            title = title + "..." if title else ""
        bounds = draw.textbbox((0, 0), title, font=font)
        if title and bounds[3] - bounds[1] <= y1 - y0 - 4:
            draw.text((x0 + 4, y0 + 2 - bounds[1]), title, fill=_hex_to_rgba(color), font=font)

    # Edges next so nodes draw over them.
    by_id = {node["id"]: node for node in nodes}
    for edge in edges:
        a = by_id.get(edge.get("from", {}).get("node"))
        b = by_id.get(edge.get("to", {}).get("node"))
        if not a or not b:
            continue
        a_w, a_h = _node_dimensions(a, measurements)
        _, b_h = _node_dimensions(b, measurements)
        ax, ay = to_screen(a["position"][0] + a_w, a["position"][1] + a_h / 2)
        bx, by = to_screen(b["position"][0], b["position"][1] + b_h / 2)
        # Cheap cubic-ish curve via two segments.
        midx = (ax + bx) / 2
        draw.line([(ax, ay), (midx, ay), (midx, by), (bx, by)], fill=(148, 163, 184), width=2)

    for node in nodes:
        if is_frame(node):
            continue
        nx, ny = node["position"]
        nw, nh = _node_dimensions(node, measurements)
        x0, y0 = to_screen(nx, ny)
        x1, y1 = to_screen(nx + nw, ny + nh)
        ui = node.get("ui") or {}
        color = ui.get("color") or _color_for_type(node.get("type", ""))
        if is_note(node):
            fill = (245, 158, 11, 60)
            border = (245, 158, 11, 255)
        elif is_reroute(node):
            cx = (x0 + x1) / 2
            cy = (y0 + y1) / 2
            r = max(3, min((x1 - x0), (y1 - y0)) / 2)
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=_hex_to_rgba(color), outline=(255, 255, 255, 220), width=1)
            continue
        else:
            fill = (30, 41, 59, 230)
            border = _hex_to_rgba(color)
        draw.rounded_rectangle([x0, y0, x1, y1], radius=max(2, int(8 * scale)), fill=fill, outline=border, width=max(1, int(1.5)))
        # Header band in the node color.
        header_h = max(6, int(NODE_HEADER_H * scale))
        draw.rounded_rectangle([x0, y0, x1, y0 + header_h], radius=max(2, int(8 * scale)), fill=_hex_to_rgba(color))
        # Fit by actual pixel bounds. At overview scale a minimum character
        # count can be wider/taller than the entire node, spilling labels onto
        # neighboring nodes. Tiny headers remain a clean colored overview.
        label = ui.get("title") or node.get("type", "node")
        available_width = max(0, x1 - x0 - 8)
        available_height = max(0, min(header_h, y1 - y0) - 4)
        if draw.textlength(label, font=font) > available_width:
            while label and draw.textlength(label + "...", font=font) > available_width:
                label = label[:-1]
            label = label + "..." if label else ""
        bounds = draw.textbbox((0, 0), label, font=font)
        text_height = bounds[3] - bounds[1]
        if label and text_height <= available_height:
            title_y = y0 + (header_h - text_height) / 2 - bounds[1]
            draw.text((x0 + 4, title_y), label, fill=(255, 255, 255), font=font)

    # Subtle frame so the thumbnail reads as a single asset on light/dark UIs.
    draw.rounded_rectangle([0, 0, width - 1, height - 1], radius=8, outline=(45, 212, 191, 90), width=1)
    return img


def _hex_to_rgba(value: str, alpha: int = 255) -> tuple[int, int, int, int]:
    text = value.lstrip("#") if isinstance(value, str) else ""
    if len(text) == 6:
        try:
            return (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16), alpha)
        except ValueError:
            pass
    return (45, 212, 191, alpha)


_CATEGORY_COLORS = {
    # Exact Title-Case categories from the legacy frontend COLORS table.
    "Input": "#0d9488",
    "Quality Control": "#ec4899",
    "Read Preprocessing": "#f59e0b",
    "Alignment": "#3b82f6",
    "SAM/BAM Processing": "#60a5fa",
    "Variant Calling": "#ef4444",
    "Assembly": "#22c55e",
    "Annotation": "#a855f7",
    "Phylogenetics": "#14b8a6",
    "RNA-Seq": "#f97316",
    "Metagenomics": "#8b5cf6",
    "ChIP-Seq": "#06b6d4",
    "Single Cell": "#d946ef",
    "HPC": "#6366f1",
    "Utility": "#64748b",
}

# Lowercase substring rules — mirror COLOR_KEYWORD_RULES in
# web/src/utils/nodeColor.ts. Order matters: first match
# wins, so specific keywords come before generic ones.
_KEYWORD_RULES: list[tuple[str, str]] = [
    ("input", "#0d9488"),
    ("qc", "#ec4899"),
    ("quality", "#ec4899"),
    ("preprocess", "#f59e0b"),
    ("trim", "#f59e0b"),
    ("cutadapt", "#f59e0b"),
    ("fastp", "#f59e0b"),
    ("samtools", "#60a5fa"),
    ("sam/bam", "#60a5fa"),
    ("align", "#3b82f6"),
    ("hisat", "#3b82f6"),
    ("bowtie", "#3b82f6"),
    ("bwa", "#3b82f6"),
    ("minimap", "#3b82f6"),
    ("star", "#3b82f6"),
    ("variant", "#ef4444"),
    ("gatk", "#ef4444"),
    ("bcftools", "#ef4444"),
    ("freebayes", "#ef4444"),
    ("vcftools", "#ef4444"),
    ("assembly", "#22c55e"),
    ("spades", "#22c55e"),
    ("canu", "#22c55e"),
    ("flye", "#22c55e"),
    ("unicycler", "#22c55e"),
    ("megahit", "#22c55e"),
    ("quast", "#22c55e"),
    ("annotation", "#a855f7"),
    ("prokka", "#a855f7"),
    ("bakta", "#a855f7"),
    ("eggnog", "#a855f7"),
    ("phylo", "#14b8a6"),
    ("mafft", "#14b8a6"),
    ("iqtree", "#14b8a6"),
    ("fasttree", "#14b8a6"),
    ("raxml", "#14b8a6"),
    ("clustalo", "#14b8a6"),
    ("single", "#d946ef"),
    ("cellranger", "#d946ef"),
    ("metag", "#8b5cf6"),
    ("kraken", "#8b5cf6"),
    ("bracken", "#8b5cf6"),
    ("metaphlan", "#8b5cf6"),
    ("humann", "#8b5cf6"),
    ("checkm", "#8b5cf6"),
    ("maxbin", "#8b5cf6"),
    ("quantif", "#a855f7"),
    ("count", "#a855f7"),
    ("featurecounts", "#a855f7"),
    ("kallisto", "#a855f7"),
    ("salmon", "#a855f7"),
    ("stringtie", "#a855f7"),
    ("differential", "#ef4444"),
    ("deseq", "#ef4444"),
    ("expression", "#a855f7"),
    ("peak", "#06b6d4"),
    ("macs", "#06b6d4"),
    ("chip", "#06b6d4"),
    ("deeptools", "#3b82f6"),
    ("bedtools", "#60a5fa"),
    ("hpc", "#6366f1"),
    ("biopython", "#a855f7"),
    ("biostrings", "#a855f7"),
    ("blast", "#a855f7"),
    ("plot", "#ec4899"),
    ("heatmap", "#ec4899"),
    ("viz", "#ec4899"),
    ("note", "#f59e0b"),
]


def _color_for_type(node_type: str) -> str:
    meta = _object_info().get(node_type) or {}
    category = meta.get("category") or ""
    if category in _CATEGORY_COLORS:
        return _CATEGORY_COLORS[category]
    haystack = f"{category} {node_type} {meta.get('display_name', '')}".lower()
    for keyword, color in _KEYWORD_RULES:
        if keyword in haystack:
            return color
    return "#64748b"


def write_thumbnail_with_workflow(
    workflow: dict[str, Any], out_path: Path, measurements: dict[str, Any] | None = None,
) -> None:
    img = render_thumbnail(workflow, measurements=measurements)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    _embed_in_png(out_path, {"workflow": workflow, "bionodulo_version": __version__})


def process_one(
    path: Path, *, dry_run: bool, measurements: dict[str, Any] | None = None, render_only: bool = False,
) -> str:
    workflow = json.loads(path.read_text(encoding="utf-8"))
    thumbnail_path = path.with_suffix(".png")
    if render_only:
        if dry_run:
            return f"  dry-run: would redraw {thumbnail_path.name}"
    else:
        workflow = relayout(workflow, measurements)
        if dry_run:
            return f"  dry-run: would update {path.name}"
        path.write_text(json.dumps(workflow, indent=2, ensure_ascii=True) + "\n", encoding="utf-8", newline="\n")
    write_thumbnail_with_workflow(workflow, thumbnail_path, measurements)
    return f"  ok: {path.name} -> {thumbnail_path.name}"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="Report what would change without writing.")
    parser.add_argument("--render-only", action="store_true",
                        help="Redraw the thumbnail of the named templates; their JSON is not touched.")
    parser.add_argument("--measurements", type=Path, help="JSON mapping of template filenames to measured node dimensions.")
    parser.add_argument("templates", nargs="*", help="Specific template JSON files (default: all).")
    args = parser.parse_args(argv)
    if args.render_only and not args.templates:
        parser.error("--render-only needs the templates to redraw")
    measurements = json.loads(args.measurements.read_text(encoding="utf-8")) if args.measurements else {}

    targets: list[Path]
    if args.templates:
        targets = [Path(name) if "/" in name or "\\" in name else TEMPLATES_DIR / name for name in args.templates]
    else:
        targets = sorted(TEMPLATES_DIR.glob("*.json"))

    print(f"{'Redrawing' if args.render_only else 'Re-laying out'} {len(targets)} templates in {TEMPLATES_DIR}")
    for target in targets:
        if not target.exists():
            print(f"  skip (missing): {target}")
            continue
        try:
            print(process_one(target, dry_run=args.dry_run, measurements=measurements.get(target.name),
                              render_only=args.render_only))
        except Exception as exc:  # noqa: BLE001 - dev tool, report per-file
            print(f"  fail: {target.name}: {exc}")


if __name__ == "__main__":
    main()
