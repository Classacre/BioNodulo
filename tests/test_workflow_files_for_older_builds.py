"""Every file the engine writes with a workflow inside carries a list of groups.

Desktop builds from before frames became nodes (d5a2a8de is the one people
have installed) compute their undo history with ``workflow.groups.map`` and
add no default when they open a file, so a workflow file without the list
breaks adding nodes and undo there. The editor of this build takes an empty
list away again when it reads one.
"""

from __future__ import annotations

import copy
import json
import struct
import zlib
from pathlib import Path
from typing import Any

import pytest

import bionodulo.ai.tools as tools_module
from bionodulo.ai.tools import ToolContext, execute_tool
from bionodulo.converter.roundtrip import (
    restore_workflow_bundle,
    restore_workflow_document,
    restore_workflow_source,
)
from bionodulo.provenance.rocrate_export import write_run_crate
from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs, extract_workflow
from bionodulo.workflow.export import export_workflow
from bionodulo.workflow.workflow_file import workflow_for_file


def _workflow() -> dict[str, Any]:
    """A workflow as this build's editor sends it: a frame node holding two steps, no list of groups."""
    return {
        "id": "files-for-older-builds",
        "version": "2.0",
        "app": "bionodulo",
        "name": "QC for older builds",
        "description": "",
        "nodes": [
            {"id": "qc_frame", "type": "group", "position": [-30, -56], "params": {},
             "ui": {"title": "QC", "width": 700, "height": 300}},
            {"id": "qc", "type": "fastqc", "position": [0, 0], "params": {}, "parentId": "qc_frame",
             "outputs": {"report_dir": {"path": "results/qc/report_dir_output"}}},
            {"id": "summary", "type": "multiqc", "position": [400, 0], "params": {}, "parentId": "qc_frame",
             "inputs": {"reports": {"type": "FILE"}},
             "outputs": {"report": {"path": "results/summary/report_output"},
                         "data_dir": {"path": "results/summary/data_dir_output"}}},
        ],
        "edges": [{"id": "qc-summary", "from": {"node": "qc", "output": "report_dir"},
                   "to": {"node": "summary", "input": "reports"}}],
        "outputs": {},
        "parameters": [],
    }


def _table_workflow() -> dict[str, Any]:
    """The same with a table step in the frame, which the CWL export handles."""
    workflow = _workflow()
    workflow["nodes"] = [workflow["nodes"][0], {
        "id": "norm", "type": "normalize_data", "position": [0, 0], "parentId": "qc_frame",
        "inputs": {"table": {"type": "FILE"}},
        "params": {"method": "min_max", "id_columns": "gene", "axis": "columns", "output_type": "TSV"},
        "outputs": {"normalized_table": {"path": "results/norm/normalized.tsv"}},
    }]
    workflow["edges"] = []
    return workflow


def _as_file(workflow: dict[str, Any]) -> dict[str, Any]:
    return {**workflow, "groups": []}


def _png() -> bytes:
    """A real 1 x 1 PNG."""
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)
    pixels = zlib.compress(b"\x00\x00\x00\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels) + chunk(b"IEND", b"")


def test_the_json_export_carries_an_empty_list() -> None:
    workflow = _workflow()
    assert json.loads(export_workflow(workflow, "json")) == _as_file(workflow)


RESTORE = {
    "snakemake": lambda content: restore_workflow_source(content, "#"),
    "nextflow": lambda content: restore_workflow_source(content, "//"),
    "galaxy": lambda content: restore_workflow_document(json.loads(content)),
    "cwl": lambda content: restore_workflow_bundle(json.loads(content)),
}


@pytest.mark.parametrize("fmt", sorted(RESTORE))
def test_a_converter_export_restores_with_an_empty_list(fmt: str) -> None:
    # What the import of an older engine hands its editor: the workflow the export embedded.
    workflow = _table_workflow() if fmt == "cwl" else _workflow()
    restored = RESTORE[fmt](export_workflow(workflow, fmt))
    assert restored == _as_file(workflow)


def test_a_run_s_pictures_and_sidecars_carry_an_empty_list(tmp_path: Path) -> None:
    picture = tmp_path / "plot.png"
    picture.write_bytes(_png())
    table = tmp_path / "counts.tsv"
    table.write_text("gene\tcount\n", encoding="utf-8")
    workflow = _workflow()

    embedded = embed_workflow_in_outputs(workflow, [str(picture), {"path": str(table)}], run_dir=tmp_path)

    assert embedded == [str(picture), str(table)]
    for path in (picture, table):
        payload = extract_workflow(path)
        assert payload is not None
        assert payload["workflow"] == _as_file(workflow)
    assert table.read_text(encoding="utf-8") == "gene\tcount\n"


def test_the_run_crate_s_workflow_file_carries_an_empty_list(tmp_path: Path) -> None:
    workflow = _workflow()
    write_run_crate(tmp_path / "crate", workflow)
    written = json.loads((tmp_path / "crate" / "workflow" / "bionodulo-workflow.json").read_text(encoding="utf-8"))
    assert written == _as_file(workflow)


def test_a_template_the_assistant_saves_carries_an_empty_list(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)
    ctx = ToolContext(workflow=_workflow(), workflow_id="files-for-older-builds")

    result = execute_tool("save_as_template", {"name": "Older builds", "description": "kept"}, ctx)

    assert result["status"] == "ok", result
    saved = json.loads((tmp_path / "older_builds.json").read_text(encoding="utf-8"))
    assert saved["groups"] == []
    assert [node["id"] for node in saved["nodes"]] == ["qc_frame", "qc", "summary"]


def test_every_writer_keeps_a_list_a_workflow_still_holds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = [{"id": "g1", "name": "Kept", "position": [0, 0], "width": 300, "height": 200,
               "color": "#f59e0b", "collapsed": False}]
    workflow = {**_workflow(), "groups": copy.deepcopy(listed)}

    assert json.loads(export_workflow(workflow, "json"))["groups"] == listed
    assert RESTORE["snakemake"](export_workflow(workflow, "snakemake"))["groups"] == listed
    picture = tmp_path / "plot.png"
    picture.write_bytes(_png())
    embed_workflow_in_outputs(workflow, [str(picture)], run_dir=tmp_path)
    assert extract_workflow(picture)["workflow"]["groups"] == listed
    write_run_crate(tmp_path / "crate", workflow)
    crate_file = tmp_path / "crate" / "workflow" / "bionodulo-workflow.json"
    assert json.loads(crate_file.read_text(encoding="utf-8"))["groups"] == listed
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path / "templates")
    execute_tool("save_as_template", {"name": "Kept", "description": ""}, ToolContext(workflow=workflow))
    assert json.loads((tmp_path / "templates" / "kept.json").read_text(encoding="utf-8"))["groups"] == listed


def test_writers_leave_the_workflow_they_are_given_as_it_was(tmp_path: Path) -> None:
    workflow = _workflow()
    before = copy.deepcopy(workflow)
    picture = tmp_path / "plot.png"
    picture.write_bytes(_png())

    export_workflow(workflow, "json")
    export_workflow(workflow, "snakemake")
    embed_workflow_in_outputs(workflow, [str(picture)], run_dir=tmp_path)
    write_run_crate(tmp_path / "crate", workflow)

    assert workflow == before


def test_workflow_for_file_adds_an_empty_list_and_keeps_one_that_is_there() -> None:
    plain = _workflow()
    file = workflow_for_file(plain)
    assert file == _as_file(plain)
    assert file is not plain
    assert "groups" not in plain

    listed = {**plain, "groups": [{"id": "g1"}]}
    assert workflow_for_file(listed)["groups"] is listed["groups"]
    # Anything that is not a list is no list an older build could read.
    assert workflow_for_file({**plain, "groups": {"g1": {"id": "g1"}}})["groups"] == []
    assert workflow_for_file({**plain, "groups": None})["groups"] == []
