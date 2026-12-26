"""The files a cloud run would not find (bionodulo/workflow/cloud_files.py).

The cases of tests/fixtures/cloud_file_cases.json are read by the editor's
tests too (web/src/test/cloudFilesAtDepth.test.ts): what the rule asks to be
uploaded, the editor has to upload.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.files_read import is_looked_up, text_shapes
from bionodulo.execution.engine.inputs import resolve_inputs, with_defaults
from bionodulo.workflow import cloud_files
from bionodulo.workflow.cloud_files import files_the_cloud_lacks, unfetchable_addresses
from bionodulo.workflow.validation import MAX_SUBGRAPH_DEPTH, preflight_facts

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests" / "fixtures" / "cloud_file_cases.json").read_text(encoding="utf-8"))
TEMPLATES = sorted((ROOT / "templates").glob("*.json"))
CONSTRUCTS = "data/constructs.tsv"
RYOS = "data/openvaccine/RYOS_FULL_23Jul2021.json"
GLORI = "data/glori/GSM6432590_293T-mRNA-1_35bp_m2.totalm6A.FDR.csv.gz"


def _template(name: str) -> dict[str, Any]:
    workflow: dict[str, Any] = json.loads((ROOT / "templates" / name).read_text(encoding="utf-8"))
    return workflow


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_every_case(case: dict[str, Any], builtin_registry: Any) -> None:
    before = copy.deepcopy(case["workflow"])

    found = files_the_cloud_lacks(
        case["workflow"], builtin_registry, parameters=case.get("parameters"), uploaded=case.get("uploaded", ())
    )

    assert found == case["expected"]
    assert case["workflow"] == before


@pytest.mark.parametrize("inputs", [None, {}, {"name": "reads"}, {"file": "data/inputs.txt"}])
@pytest.mark.parametrize("others", [("widgets",), ("params",), ("widgets", "params")], ids="+".join)
def test_the_value_judged_is_the_one_the_engine_runs(
    inputs: dict[str, str] | None, others: tuple[str, ...], builtin_registry: Any
) -> None:
    node: dict[str, Any] = {"id": "reads", "type": "input_file", **{key: {"file": f"data/{key}.txt"} for key in others}}
    if inputs is not None:
        node["inputs"] = inputs
    runs = with_defaults(node, resolve_inputs(builtin_registry, "reads", node, {}, {}))

    found = files_the_cloud_lacks({"nodes": [node], "edges": []}, builtin_registry)

    assert [entry["path"] for entry in found] == [runs["file"]]


@pytest.mark.parametrize("path", TEMPLATES, ids=[path.stem for path in TEMPLATES])
def test_the_shipped_workflows_name_no_missing_file_but_one(path: Path, builtin_registry: Any) -> None:
    found = files_the_cloud_lacks(_template(path.name), builtin_registry)

    if path.name != "robust_designer.json":
        assert found == []
        return
    assert sorted((entry["node"], entry["input"], entry["path"]) for entry in found) == [
        ("constructs_in", "file", CONSTRUCTS),
        ("e1_aug/cfg_aug", "targets", "data/egfp_u55762.fasta"),
        ("e1_aug/cfg_aug", "targets", "data/luc_m15077.fasta"),
        ("e2/cfg_abl", "targets", "data/egfp_u55762.fasta"),
        ("e2/cfg_abl", "targets", "data/il12b_nm002187.fasta"),
        ("e2/cfg_abl", "targets", "data/insulin_nm000207.fasta"),
        ("e2/cfg_abl", "targets", "data/luc_m15077.fasta"),
        ("e2/cfg_abl", "targets", "data/rbd_nc045512_22517_23185.fasta"),
        ("e2/cfg_abl", "targets", "data/wt1_nm000378.fasta"),
        ("e4/glori", "file", GLORI),
        ("ov_in", "file", RYOS),
    ]
    assert len({entry["path"] for entry in found}) == 9


def test_robust_designer_runs_once_its_files_are_uploads_and_addresses(builtin_registry: Any) -> None:
    workflow = _template("robust_designer.json")
    uploads = [CONSTRUCTS, RYOS, GLORI]

    with_uploads = files_the_cloud_lacks(workflow, builtin_registry, uploaded=uploads)
    addressed = json.loads(json.dumps(workflow).replace("\\tdata/", "\\thttps://example.org/data/"))

    assert {entry["node"] for entry in with_uploads} == {"e1_aug/cfg_aug", "e2/cfg_abl"}
    assert len(with_uploads) == 8
    assert not any(entry["whole_value"] for entry in with_uploads)
    assert files_the_cloud_lacks(addressed, builtin_registry, uploaded=uploads) == []


def test_nothing_a_node_type_declares_is_taken_for_a_missing_file(builtin_registry: Any) -> None:
    accused: list[tuple[str, str, str]] = []
    for node_type, node_class in builtin_registry.all().items():
        declared = node_class.INPUT_TYPES()
        for section in ("required", "optional"):
            for name, spec in (declared.get(section) or {}).items():
                options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                choices = [*(options.get("options") or []), *(spec[0] if isinstance(spec[0], list) else [])]
                for value in (options.get("default"), options.get("placeholder"), *choices):
                    if not isinstance(value, (str, list)):
                        continue
                    node = {"id": "step", "type": node_type, "params": {name: value}}
                    found = files_the_cloud_lacks({"nodes": [node], "edges": []}, builtin_registry)
                    accused.extend((node_type, entry["input"], entry["path"]) for entry in found)

    assert accused == []


def test_a_file_as_deep_as_a_workflow_may_be_nested_is_found(builtin_registry: Any) -> None:
    workflow: dict[str, Any] = {"nodes": [{"id": "reads", "type": "input_file", "params": {"file": "data/a.txt"}}]}
    for _level in range(MAX_SUBGRAPH_DEPTH):
        workflow = {"nodes": [{"id": "sub", "type": "subgraph", "params": {"workflow": workflow}}]}

    [found] = files_the_cloud_lacks(workflow, builtin_registry)

    assert found["node"] == "sub/" * MAX_SUBGRAPH_DEPTH + "reads"
    assert len(found["titles"]) == MAX_SUBGRAPH_DEPTH + 1


def test_the_parts_of_a_loop_do_not_make_the_loop_uncertain(builtin_registry: Any) -> None:
    """An If in the body hands its result back to the loop; the loop and what follows it run all the same."""
    workflow = {
        "nodes": [
            {"id": "loop", "type": "foreach", "params": {"items": "[1]"}},
            {"id": "if", "type": "if_condition", "params": {}},
            {"id": "index", "type": "samtools_faidx", "params": {"reference": "data/genome.fa"}},
        ],
        "edges": [
            {"id": "1", "from": {"node": "loop", "output": "iteration"}, "to": {"node": "if", "input": "value"}},
            {"id": "2", "from": {"node": "if", "output": "true"}, "to": {"node": "loop", "input": "result"}},
            {"id": "3", "from": {"node": "loop", "output": "count"}, "to": {"node": "index", "input": "threads"}},
        ],
    }

    assert [entry["node"] for entry in files_the_cloud_lacks(workflow, builtin_registry)] == ["index"]


def test_an_install_without_its_templates_does_not_accuse_template_data(
    builtin_registry: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(cloud_files, "_TEMPLATE_DATA_DIR", tmp_path / "nowhere")
    node = {"id": "a", "type": "input_file", "params": {"file": "templates/data/unknown.tsv"}}

    assert files_the_cloud_lacks({"nodes": [node]}, builtin_registry) == []


@pytest.mark.parametrize("workflow", [
    {},
    {"nodes": None, "edges": None},
    {"nodes": [None, 3, {"id": "a"}, {"id": "b", "type": "subgraph", "params": {"workflow": {"nodes": "x"}, "input_ports": 4}}]},
    {"nodes": {"a": None, "b": {"type": "input_file", "params": [], "inputs": "x", "ui": 4, "meta": 4}}, "edges": [{}, 7]},
    {"nodes": [{"id": "a", "type": "input_file", "params": {"file": {"x": 1}}}], "parameters": "x"},
    {"nodes": [{"id": "a", "type": "no_such_type", "params": {"file": "data/a.txt"}}]},
])
def test_a_workflow_that_cannot_be_read_names_no_file(workflow: dict[str, Any], builtin_registry: Any) -> None:
    assert files_the_cloud_lacks(workflow, builtin_registry) == []


def test_a_failure_of_the_search_leaves_the_key_out(
    builtin_registry: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("no luck")

    monkeypatch.setattr(cloud_files, "files_the_cloud_lacks", broken)

    facts = preflight_facts({"nodes": [], "edges": []}, builtin_registry, [])

    assert facts == {"execution_node_ids": [], "requires_gpu": False, "gpu_nodes": [], "reserved_node_types": []}
    assert "files a cloud run would lack" in caplog.text


# A text of each shape that names /home/me/one.tsv, and where the shape allows it a second file.
IN_TEXT = {
    "path": ("/home/me/one.tsv", ["/home/me/one.tsv"]),
    "list": ("/home/me/one.tsv,\n/home/me/two.tsv", ["/home/me/one.tsv", "/home/me/two.tsv"]),
    "lines": ("/home/me/one.tsv\n-\n/home/me/two.tsv", ["/home/me/one.tsv", "/home/me/two.tsv"]),
    "path:column": ("/home/me/one.tsv:score", ["/home/me/one.tsv"]),
    "path::group": ("/home/me/one.tsv::/resolutions/1000", ["/home/me/one.tsv"]),
    "name:path": ("name:/home/me/one.tsv,size:/home/me/two.tsv", ["/home/me/one.tsv", "/home/me/two.tsv"]),
    "name path": ("a\t/home/me/one.tsv\nb /home/me/two.tsv", ["/home/me/one.tsv", "/home/me/two.tsv"]),
    "address": ("tsv::/home/me/one.tsv:s1[1:20],@/home/me/two.tsv", ["/home/me/one.tsv", "/home/me/two.tsv"]),
    "json": ('{"a": ["/home/me/one.tsv"], "name": "a/b", "b": "/home/me/two.tsv"}', ["/home/me/one.tsv", "/home/me/two.tsv"]),
}


def test_every_step_that_says_where_a_file_stands_in_a_text_is_asked(builtin_registry: Any) -> None:
    asked = 0
    unnamed: list[tuple[str, str, list[str]]] = []
    for node_type, node_class in builtin_registry.all().items():
        for name, shape in text_shapes(node_class).items():
            if not is_looked_up(shape):
                continue
            asked += 1
            text, files = IN_TEXT[shape]
            step = {"id": "step", "type": node_type, "params": {name: text}}
            found = files_the_cloud_lacks({"nodes": [step], "edges": []}, builtin_registry)
            if [entry["path"] for entry in found if entry["input"] == name] != files:
                unnamed.append((node_type, name, [entry["path"] for entry in found]))

    assert asked > 250
    assert unnamed == []


def test_an_address_inside_a_text_is_a_warning_and_no_missing_file(builtin_registry: Any) -> None:
    """Most tools open files only, but some read an address themselves; Campaign Config Builder never does."""
    steps = [
        {"id": "stats", "type": "paired_stats", "params": {"values_a": "file:///data/a.tsv:score", "values_b": "1,2"}},
        {"id": "same", "type": "compare_results", "params": {"result_a": "https://a.org/x.tsv", "result_b": "x"}},
        {"id": "campaign", "type": "campaign_config_builder", "params": {"targets": "egfp https://a.org/x.fa"}},
    ]
    workflow = {"nodes": steps, "edges": []}

    assert files_the_cloud_lacks(workflow, builtin_registry) == []
    assert [(address.path, address.scheme, address.certain) for address in unfetchable_addresses(workflow, builtin_registry)] == [
        (("stats",), "file", False), (("campaign",), "https", True),
    ]
