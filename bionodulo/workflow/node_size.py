"""How large the canvas draws a node, for whoever places nodes without an editor.

The canvas measures what it has drawn. This follows its estimate
(``estimateNodeHeight`` in web/src/utils/workflowThumbnail.ts), which errs
towards a taller node: the geometry constants are those of
web/src/utils/nodeLayout.ts, under the same names, and the parameters a node
shows by default follow ``partitionParams`` in web/src/utils/paramVisibility.ts
(required, changed and linked ones, and those a changed one switches on; all
of them on a node with ``ALWAYS_SHOWN_PARAMS`` or fewer).
tests/templates/test_thumbnails.py fails when a constant here and there differ.
"""

from __future__ import annotations

import json
import re
from typing import Any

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


def is_note(node: dict[str, Any]) -> bool:
    return node.get("type") == "note"


def is_reroute(node: dict[str, Any]) -> bool:
    return node.get("type") == "reroute"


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


def is_inline_file(spec: Any) -> bool:
    """Mirror isInlineFileValueSpec: what an input step brings in is both a port and a field."""
    return bool(_spec_parts(spec)[1].get("brings_in"))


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


def node_meta(raw: dict[str, Any], node_type: str = "") -> dict[str, Any]:
    """What the catalogue (``NodeRegistry.object_info()``) says of a node type, in the shape the editor reads."""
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


def stored_width(node: dict[str, Any]) -> int | None:
    """The width stored on a node (given when it was added, or by resizing), as drawnWidth reads it."""
    width = (node.get("ui") or {}).get("width")
    return int(width) if isinstance(width, (int, float)) and not isinstance(width, bool) and width > 0 else None


def _field_height(spec: Any, value: Any, text_width: float = NODE_TEXT_BOX_TEXT_W) -> int:
    type_name, config, _ = _spec_parts(spec)
    if config.get("multiline") or type_name == "JSON":
        shown = value if value is not None else config.get("default")
        text = shown if isinstance(shown, str) else "" if shown is None else json.dumps(shown, indent=2)
        lines = min(wrapped_line_count(text, text_width), NODE_TEXT_MAX_LINES)
        return NODE_TEXT_FIELD_H + (lines - 1) * NODE_TEXT_LINE_H
    shown = value if value is not None else config.get("default")
    is_path = is_inline_file(spec)
    row = NODE_FILE_FIELD_H if is_path else NODE_FIELD_ROW_H
    gathers = config.get("multiple") is True or "LIST" in str(type_name).upper()
    if gathers and not config.get("options") and (is_path or type_name in ("STRING", "INT", "FLOAT")) and isinstance(shown, list):
        # Several values stand one on each line.
        return row + (min(max(len(shown), 1), NODE_TEXT_MAX_LINES) - 1) * NODE_TEXT_LINE_H
    return row


def estimate_node_height(node: dict[str, Any], meta: dict[str, Any], linked: frozenset[str] = frozenset()) -> int:
    """The height the canvas draws a node at, at the default parameter density, or a little more.

    ``meta`` is what the catalogue says of its type (:func:`node_meta`), or the metadata saved with a node the
    catalogue does not know (a subgraph). ``linked`` names the parameters a link feeds.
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

    input_types = meta.get("input_types") or {}
    required = input_types.get("required") or {}
    all_specs = {**required, **(input_types.get("optional") or {})}
    visible = {key: spec for key, spec in all_specs.items() if _is_visible(spec, all_specs, params)}
    entries = [
        (key, spec) for key, spec in visible.items()
        if _is_interactive_spec(spec) or is_inline_file(spec)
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
    text_width = NODE_TEXT_BOX_TEXT_W + max(0, (stored_width(node) or NODE_WIDTH) - NODE_WIDTH)
    fields = sum(
        NODE_LINKED_ROW_H if key in linked else _field_height(spec, params.get(key), text_width)
        for key, spec in drawn
    ) + toggles * NODE_FIELD_ROW_H

    field_keys = {key for key, _ in entries}
    inputs = sum(1 for key, spec in visible.items() if key not in field_keys or is_inline_file(spec))
    ports = max(inputs, len(meta.get("return_types") or [])) * NODE_PIN_H
    # The port rows' padding above them, and the node's border (2 px wide on a subgraph).
    border = 4 if node.get("type") == "subgraph" else 2
    return NODE_HEADER_H + 2 + ports + (fields + NODE_FIELDS_PAD if fields else 0) + border
