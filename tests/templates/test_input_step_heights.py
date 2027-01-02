"""The steps that bring a file in are drawn with a field for it, and the layout script counts that field."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.support.templates import TEMPLATES_DIR as TEMPLATES

FIELDS = {
    "cwl_file_input": ["file"],
    "input_directory": ["directory"],
    "input_fasta": ["reference"],
    "input_fastq": ["reads"],
    "input_file": ["file"],
    "input_gff": ["annotation"],
    "input_sample_sheet": ["sample_sheet"],
    "input_vcf": ["vcf", "vcf_index"],
}


def test_the_script_gives_a_file_field_to_the_inputs_the_editor_gives_one() -> None:
    """The same list as in web/src/test/inputStepFields.test.tsx, over every step of the catalogue."""
    from bionodulo.workflow.node_size import is_inline_file
    from scripts.relayout_templates import _node_meta, _object_info

    found: dict[str, list[str]] = {}
    for node_type in _object_info():
        meta = _node_meta(node_type)
        inputs = {**meta["input_types"]["required"], **meta["input_types"]["optional"]}
        both = [key for key, spec in inputs.items() if is_inline_file(spec)]
        if both:
            found[node_type] = both
    assert found == FIELDS


def _height(node_type: str, params: dict[str, Any], linked: tuple[str, ...] = ()) -> int:
    from scripts.relayout_templates import estimate_node_height

    return estimate_node_height({"id": "n", "type": node_type, "position": [0, 0], "params": params}, frozenset(linked))


@pytest.mark.parametrize("node_type", sorted(FIELDS))
def test_a_field_makes_the_step_taller_and_a_link_takes_it_away(node_type: str) -> None:
    from bionodulo.workflow.node_size import NODE_FILE_FIELD_H, NODE_LINKED_ROW_H

    fields = FIELDS[node_type]
    assert _height(node_type, {}) - _height(node_type, {}, tuple(fields)) == len(fields) * (NODE_FILE_FIELD_H - NODE_LINKED_ROW_H)


def test_each_further_read_file_takes_a_line() -> None:
    from bionodulo.workflow.node_size import NODE_TEXT_LINE_H

    one = _height("input_fastq", {"reads": ["R1.fq"]})
    assert _height("input_fastq", {"reads": ["R1.fq", "R2.fq"]}) == one + NODE_TEXT_LINE_H
    assert _height("input_fastq", {"reads": "R1.fq"}) == one == _height("input_fastq", {})


@pytest.mark.parametrize("template", sorted(TEMPLATES.glob("*.json")), ids=lambda path: path.stem)
def test_no_step_of_a_template_reaches_the_one_below_it(template: Any) -> None:
    """With the height the script expects, the field included, every step keeps clear of its neighbours.

    A subgraph is left out: the script counts a field for each of its text ports, which the canvas does not draw.
    web/src/test/templateLayouts.test.ts looks at those, and inside them, with the editor's own estimate.
    """
    from scripts.relayout_templates import _node_sizes, is_frame

    workflow = json.loads(template.read_text(encoding="utf-8"))
    sizes = _node_sizes(workflow["nodes"], workflow["edges"], None)
    boxes = []
    for node in workflow["nodes"]:
        if is_frame(node) or node["type"] == "subgraph":
            continue
        position = node["position"]
        x, y = (position["x"], position["y"]) if isinstance(position, dict) else position
        boxes.append((node["id"], x, y, x + sizes[node["id"]]["width"], y + sizes[node["id"]]["height"]))
    touching = [
        (first[0], second[0])
        for index, first in enumerate(boxes) for second in boxes[index + 1:]
        if first[1] < second[3] and second[1] < first[3] and first[2] <= second[4] and second[2] <= first[4]
    ]
    assert touching == []
