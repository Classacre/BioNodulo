from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from bionodulo.provenance.workflow_embed import extract_workflow
from tests.support.templates import TEMPLATES_DIR as TEMPLATES
from tests.support.templates import load_template


MEASUREMENTS = json.loads(
    (Path(__file__).parents[1] / "fixtures" / "template_node_measurements.json").read_text(encoding="utf-8")
)


@pytest.mark.parametrize(
    "template", sorted(TEMPLATES.glob("*.json")), ids=lambda path: path.stem,
)
def test_template_thumbnail_restores_the_current_workflow(template: Path) -> None:
    """Dragging a gallery PNG must restore the same graph as opening its JSON."""
    embedded = extract_workflow(template.with_suffix(".png"))
    assert embedded is not None, f"{template.stem} thumbnail has no workflow provenance"
    assert embedded["workflow"] == load_template(template.stem)


@pytest.mark.parametrize("filename", sorted(MEASUREMENTS))
def test_template_positions_separate_browser_measured_node_rectangles(filename: str) -> None:
    """Dimensions were measured in Chromium with the real editor and registry."""
    workflow = json.loads((TEMPLATES / filename).read_text(encoding="utf-8"))
    dimensions = MEASUREMENTS[filename]
    assert {node["id"] for node in workflow["nodes"]} == set(dimensions)
    boxes = {}
    for node in workflow["nodes"]:
        position = node["position"]
        x, y = (position["x"], position["y"]) if isinstance(position, dict) else position
        measured = dimensions[node["id"]]
        boxes[node["id"]] = (x, y, x + measured["width"], y + measured["height"])
    entries = list(boxes.items())
    for index, (left_id, left) in enumerate(entries):
        for right_id, right in entries[index + 1:]:
            assert not (left[0] < right[2] and right[0] < left[2] and left[1] < right[3] and right[1] < left[3]), (
                f"{filename}: {left_id} overlaps {right_id} using actual editor dimensions"
            )
    for edge in workflow["edges"]:
        assert boxes[edge["from"]["node"]][2] < boxes[edge["to"]["node"]][0], (
            f"{filename}: edge {edge['id']} does not flow left to right"
        )


def test_template_renderer_keeps_every_title_within_its_header(monkeypatch: pytest.MonkeyPatch) -> None:
    """Check real font bounds for all layouts, including dictionary positions."""
    pytest.importorskip("PIL")
    from PIL import ImageDraw
    from scripts.relayout_templates import render_thumbnail

    original_rectangle = ImageDraw.ImageDraw.rounded_rectangle
    original_text = ImageDraw.ImageDraw.text
    current_header = None
    rendered_titles = 0

    def rectangle(draw, coordinates, *args, **kwargs):
        nonlocal current_header
        current_header = coordinates
        return original_rectangle(draw, coordinates, *args, **kwargs)

    def text(draw, coordinates, value, *args, **kwargs):
        nonlocal rendered_titles
        bounds = draw.textbbox(coordinates, value, font=kwargs.get("font"))
        assert current_header is not None
        assert bounds[0] >= current_header[0]
        assert bounds[1] >= current_header[1]
        assert bounds[2] <= current_header[2]
        assert bounds[3] <= current_header[3]
        rendered_titles += 1
        return original_text(draw, coordinates, value, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "rounded_rectangle", rectangle)
    monkeypatch.setattr(ImageDraw.ImageDraw, "text", text)
    for template in sorted(TEMPLATES.glob("*.json")):
        if template.stem != "robust_designer":
            render_thumbnail(json.loads(template.read_text(encoding="utf-8")), measurements=MEASUREMENTS[template.name])
    assert rendered_titles > 0


def _canvas_constants() -> dict[str, float]:
    """The numeric geometry constants of the canvas, by name."""
    sources = [
        Path(__file__).resolve().parents[2] / "web" / "src" / "utils" / name
        for name in ("nodeLayout.ts", "paramVisibility.ts")
    ]
    constants = {}
    for source in sources:
        text = source.read_text(encoding="utf-8")
        for name, value in re.findall(r"^(?:export )?const ([A-Z][A-Z0-9_]+) = (\d+(?:\.\d+)?);", text, re.M):
            constants[name] = float(value)
    return constants


# Every geometry constant the canvas and bionodulo/workflow/node_size.py share. A constant added to or
# dropped from either side has to be added or dropped here and on the other side.
_SHARED_GEOMETRY = {
    "ALWAYS_SHOWN_PARAMS",
    "NODE_FIELDS_PAD", "NODE_FIELD_ROW_H", "NODE_FILE_FIELD_H", "NODE_HEADER_H", "NODE_LINKED_ROW_H",
    "NODE_NOTE_PAD", "NODE_NOTE_TEXT_W", "NODE_NOTE_WIDTH", "NODE_PIN_H", "NODE_TEXT_BOX_TEXT_W",
    "NODE_TEXT_FIELD_H", "NODE_TEXT_LINE_H", "NODE_TEXT_MAX_LINES", "NODE_WIDTH",
    "TEXT_CHAR_W", "TEXT_SPACE_W",
}


def test_the_node_sizes_use_the_canvas_geometry() -> None:
    """Node sizes are estimated with the editor's constants, under the same names."""
    import bionodulo.workflow.node_size as script

    canvas = _canvas_constants()
    scripted = {name for name, value in vars(script).items()
                if name.startswith(("NODE_", "TEXT_", "ALWAYS_")) and isinstance(value, (int, float))}
    assert _SHARED_GEOMETRY <= set(canvas), sorted(_SHARED_GEOMETRY - set(canvas))
    # TEXT_TAB_W is derived from TEXT_SPACE_W on both sides.
    assert scripted - {"TEXT_TAB_W"} == _SHARED_GEOMETRY
    for name in _SHARED_GEOMETRY:
        assert getattr(script, name) == canvas[name], f"{name} is {canvas[name]} in the editor"


@pytest.mark.parametrize("filename", sorted(MEASUREMENTS))
def test_relayout_estimate_is_never_shorter_than_the_editor_draws(filename: str) -> None:
    """Laid out with the script's estimate, no node would reach into the one below it."""
    from scripts.relayout_templates import _node_sizes

    workflow = json.loads((TEMPLATES / filename).read_text(encoding="utf-8"))
    estimated = _node_sizes(workflow["nodes"], workflow["edges"], None)
    for node_id, measured in MEASUREMENTS[filename].items():
        assert estimated[node_id]["width"] == measured["width"], node_id
        assert estimated[node_id]["height"] >= measured["height"], node_id


def test_relayout_estimate_counts_a_parameter_a_changed_one_switches_on() -> None:
    """Choosing bearer brings the token field onto the node, typed or not (as the editor draws it)."""
    from scripts.relayout_templates import estimate_node_height

    def node(**params: str) -> dict:
        return {"id": "h", "type": "http_request", "position": [0, 0], "params": {"url": "https://example.org", **params}}

    with_token = estimate_node_height(node(auth_mode="bearer", bearer_token="abc"))
    assert estimate_node_height(node(auth_mode="bearer")) == with_token
    assert estimate_node_height(node()) < with_token


def test_relayout_estimate_reads_the_width_a_node_was_given() -> None:
    """A node added wider than the default (or resized) is that wide, and its text box wraps in the room it gives."""
    from scripts.relayout_templates import NODE_WIDTH, _node_dimensions, estimate_node_height

    text = " ".join(["word"] * 60)
    narrow = {"id": "s", "type": "string_primitive", "position": [0, 0], "params": {"value": text}}
    wide = {**narrow, "ui": {"width": 340}}
    assert _node_dimensions(narrow, {})[0] == NODE_WIDTH
    assert _node_dimensions(wide, {})[0] == 340
    assert estimate_node_height(wide) < estimate_node_height(narrow)


def test_relayout_estimate_gives_a_line_to_each_of_several_values() -> None:
    """A list stands one value on each line of its field; one text takes one line."""
    from bionodulo.workflow.node_size import NODE_TEXT_LINE_H
    from scripts.relayout_templates import estimate_node_height

    def height(names: object) -> int:
        return estimate_node_height({"id": "a", "type": "aldex2", "position": [0, 0], "params": {"group_names": names}})

    assert height(["Control", "Treated", "Late"]) - height(["Control"]) == 2 * NODE_TEXT_LINE_H
    assert height("Control, Treated") == height(["Control"]) == height([])


def test_relayout_script_draws_frames_and_never_lays_them_out() -> None:
    """A frame is drawn at its stored size behind its nodes; a column layout would leave it behind."""
    pytest.importorskip("PIL")
    from scripts.relayout_templates import _node_dimensions, relayout, render_thumbnail

    workflow = json.loads((TEMPLATES / "robust_designer.json").read_text(encoding="utf-8"))
    frames = [node for node in workflow["nodes"] if node["type"] == "group"]
    assert len(frames) == 7
    for frame in frames:
        assert _node_dimensions(frame, {}) == (frame["ui"]["width"], frame["ui"]["height"])
    assert render_thumbnail(workflow).size == (640, 400)
    with pytest.raises(ValueError, match="frames"):
        relayout(workflow)


def test_importing_the_relayout_script_loads_no_node_catalogue() -> None:
    result = subprocess.run(
        [sys.executable, "-c",
         "import sys, scripts.relayout_templates; print(any(m.startswith('bionodulo.nodes.builtin') for m in sys.modules))"],
        capture_output=True, text=True, cwd=Path(__file__).parents[2], check=True,
    )
    assert result.stdout.strip() == "False"


def test_render_only_redraws_a_framed_template_and_leaves_its_json(tmp_path: Path) -> None:
    pytest.importorskip("PIL")
    from PIL import Image

    from scripts.relayout_templates import main

    template = tmp_path / "robust_designer.json"
    template.write_bytes((TEMPLATES / "robust_designer.json").read_bytes())
    before = template.read_bytes()

    main(["--render-only", str(template)])

    assert template.read_bytes() == before
    thumbnail = template.with_suffix(".png")
    assert extract_workflow(thumbnail)["workflow"] == load_template("robust_designer")
    with Image.open(thumbnail) as image:
        assert image.size == (640, 400)


def test_render_only_never_redraws_every_template(capsys: pytest.CaptureFixture[str]) -> None:
    from scripts.relayout_templates import main

    with pytest.raises(SystemExit):
        main(["--render-only"])
    assert "needs the templates" in capsys.readouterr().err
