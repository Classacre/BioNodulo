"""What a workflow becomes before any pipeline language is chosen."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from os import access
from os.path import exists
from pathlib import Path
from typing import Any

import pytest

from bionodulo.converter import portable
from bionodulo.converter.portable import PortableError, names_beside, portable_pipeline, step_ids, without_plan
from bionodulo.converter.rendering import rendering, shell_line
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.command_node import CommandNode, only_runs_its_command
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.control_flow import control_bodies
from bionodulo.workflow.export import PIPELINE_FORMATS, export_pipeline
from bionodulo.workflow.graph import edge_source, edge_target, listed_edges
from bionodulo.workflow.ui_nodes import is_ui_only, node_flag
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.templates import load_template, template_paths

TEMPLATES = [path.stem for path in template_paths()]
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]*")
_PLACE_OF_A_COMPUTER = re.compile(r"(?<!\w)[A-Za-z]:[\\/](?!/)|(?<![\w.:/])/(?:home|Users|mnt|root|tmp)/")


def _export(nodes: list[dict[str, Any]], *links: tuple[str, str, str, str], registry: Any = None, **fields: Any) -> Any:
    edges = [
        {"id": f"e{number}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}
        for number, (source, output, target, port) in enumerate(links)
    ]
    return portable_pipeline({"name": "Try", "nodes": nodes, "edges": edges, **fields}, registry or shared_builtin_registry())


def _step(pipeline: Any, node_id: str) -> Any:
    return next(step for step in pipeline.steps if step.node_id == node_id)


# -- every shipped template -------------------------------------------------


@pytest.mark.parametrize("name", TEMPLATES)
def test_every_template_is_a_list_of_steps_in_running_order(name: str) -> None:
    registry = shared_builtin_registry()
    workflow = load_template(name)
    before = json.dumps(workflow, sort_keys=True)
    pipeline = portable_pipeline(workflow, registry)
    assert json.dumps(workflow, sort_keys=True) == before

    nodes = {
        node["id"]: node for node in workflow["nodes"]
        if not is_ui_only(node["type"]) and not node_flag(node, "muted") and not node_flag(node, "bypassed")
    }
    owner_of = control_bodies(
        nodes, listed_edges(workflow), lambda node_id: registry.get(nodes[node_id]["type"]), lambda _node_id: False,
        lambda _node_id: set(),
    ).owner_of

    def run_by(node_id: str) -> str:
        while node_id in owner_of:
            node_id = owner_of[node_id]
        return node_id

    covered = [step.node_id for step in pipeline.steps]
    assert len(covered) == len(set(covered))
    assert {run_by(node_id) for node_id in nodes} == set(covered)

    place = {step.id: number for number, step in enumerate(pipeline.steps)}
    assert len({step.id.casefold() for step in pipeline.steps}) == len(pipeline.steps)
    for number, step in enumerate(pipeline.steps):
        assert _ID.fullmatch(step.id)
        assert all(place[before] < number for before in step.after), step.id
        assert "\n" not in step.command
        assert step.needs_bionodulo == (step.kind == "engine")
    by_node = {step.node_id: step for step in pipeline.steps}
    for edge in listed_edges(workflow):
        source, target = run_by(str(edge_source(edge))), run_by(str(edge_target(edge)))
        if source in by_node and target in by_node and source != target:
            assert by_node[source].id in by_node[target].after

    written = json.dumps(
        [pipeline.workflow, sorted(pipeline.support), pipeline.notes, [vars(entry) for entry in pipeline.files],
         [{**vars(step), "outputs": dict(step.outputs)} for step in pipeline.steps]],
        ensure_ascii=False,
    )
    assert not _PLACE_OF_A_COMPUTER.search(written)
    assert "bionodulo-export-" not in written
    for step in pipeline.steps:
        # A backslash may stand in a regular expression, never in a path.
        assert not re.search(r"results\\|data\\", step.command + step.shown), step.id


def test_a_template_has_steps_that_run_without_bionodulo() -> None:
    pipeline = portable_pipeline(load_template("variant_calling_pipeline"), shared_builtin_registry())
    view = _step(pipeline, "view_001")
    assert view.kind == "tool" and view.packages == ("samtools=1.23.1",) and view.threads == 4
    assert view.command == (
        "mkdir -p results/view_001/samtools_view && (cd results/view_001 && samtools view -b -@ 4 "
        "-o samtools_view/bam.bam ../../results/bwa_001/bwa_mem/alignment.sam) "
        "&& test -e results/view_001/samtools_view/bam.bam"
    )
    assert view.outputs == {"bam": "results/view_001/samtools_view/bam.bam"}
    # What the tool prints goes into the file the engine would write it to.
    assert " > samtools_flagstat/stats.stats.txt)" in _step(pipeline, "flagstat_001").command


def test_a_long_workflow_asks_each_step_type_once_for_its_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    """A hundred steps take under a second, as long as the work for a type is not done again for each of them."""
    registry = shared_builtin_registry()
    nodes: list[dict[str, Any]] = [{"id": "in", "type": "input_file", "params": {"file": "data/a.bam"}}]
    links = []
    for number in range(99):
        nodes.append({"id": f"s{number}", "type": "gate", "params": {}})
        links.append((nodes[number]["id"], "output" if number else "file", f"s{number}", "value"))
    gate = registry.get("gate")
    asked: list[int] = []
    declared = gate.INPUT_TYPES
    monkeypatch.setattr(gate, "INPUT_TYPES", lambda: asked.append(1) or declared())
    pipeline = _export(nodes, *links, registry=registry)
    assert len(pipeline.steps) == 100
    # Credentials, packages and the check of the workflow each look at a type in their own way.
    assert len(asked) < 20


# -- names ------------------------------------------------------------------


def test_every_id_becomes_a_name_of_its_own() -> None:
    ids = ["ok_1", "a b", "a-b", "a_b", "1st", "étape 2", "анализ", "данные", "A_B", "x" * 200, "step"]
    names = step_ids(ids)
    assert names["ok_1"] == "ok_1" and names["a_b"] == "a_b" and names["1st"] == "step_1st"
    assert names["étape 2"] == "etape_2"
    assert len({name.casefold() for name in names.values() if name not in ("a_b", "A_B")}) == len(ids) - 2
    assert all(_ID.fullmatch(name) and len(name) <= 60 for name in names.values())
    # The name of a step does not change with the steps beside it or their order.
    assert step_ids(reversed(ids)) == names


# -- files ------------------------------------------------------------------


@pytest.mark.parametrize(
    "given, path",
    [
        ("data/a,b.fq", "data/a_b.fq"),
        ("./top.txt", "top.txt"),
        ("data/reads.fq", "data/reads.fq"),
        ("./reads/a+b.fq", "reads/a+b.fq"),
        ("plain.txt", "plain.txt"),
        (r"C:\Users\me\My Data\reads 1.fq", "data/reads_1.fq"),
        ("/home/me/reads.fq", "data/reads.fq"),
        ("~/reads.fq", "data/reads.fq"),
        (r"\\server\share\reads.fq", "data/reads.fq"),
        ("../other/reads.fq", "data/reads.fq"),
        ("results/old/reads.fq", "data/reads.fq"),
        ("with space/it's #1.fq", "data/it_s_1.fq"),
        ("uploads/team_1/9f8e7d6c__reads.fq", "data/reads.fq"),
        ("-rf/x.fq", "data/x.fq"),
        (r"\\?\C:\Users\me\reads.fq", "data/reads.fq"),
        (r"\\?\UNC\server\share\reads.fq", "data/reads.fq"),
        # An input step takes each sign for a part of the name.
        ("data/o'brien $HOME {x}.txt", "data/o_brien_HOME_x_.txt"),
        ("data/a?b*.txt", "data/a_b_.txt"),
        # Names that a format has for a file of its own.
        ("Snakefile", "data/Snakefile"),
        ("tools/x.fq", "data/x.fq"),
        ("Logs/x.fq", "data/x.fq"),
        (".snakemake/x.fq", "data/x.fq"),
    ],
)
def test_a_file_of_the_person_gets_a_relative_place(given: str, path: str) -> None:
    pipeline = _export([{"id": "in", "type": "input_file", "params": {"file": given}}])
    assert [entry.path for entry in pipeline.files] == [path]
    assert pipeline.workflow["nodes"][0]["params"]["file"] == path
    assert _step(pipeline, "in").files == (path,)
    assert not _PLACE_OF_A_COMPUTER.search(json.dumps([pipeline.workflow, vars(pipeline.files[0]), pipeline.notes]))


def test_an_input_step_with_an_open_parameter_brings_no_file() -> None:
    pipeline = _export([{"id": "in", "type": "input_file", "params": {"file": "data/{{ sample }}.fq"}}])
    assert pipeline.files == () and any("holds `data/{{ sample }}.fq`" in note for note in pipeline.notes)


@pytest.mark.parametrize("fmt", PIPELINE_FORMATS)
def test_a_file_of_the_person_never_has_the_name_of_one_the_format_writes(fmt: str) -> None:
    nodes = [{"id": "in", "type": "input_file", "params": {"file": "data/a.bam"}},
             {"id": "sort", "type": "samtools_sort", "params": {"bam": "data/b.bam"}}]
    written = {name.split("/")[0] for name in export_pipeline({"nodes": nodes, "edges": []}, fmt, shared_builtin_registry())}
    assert "workflow.json" in written
    for name in written:
        nodes[0]["params"]["file"] = name
        assert _step(_export(nodes), "in").files == (f"data/{name}",)


def test_a_step_says_what_it_looks_for_beside_its_files() -> None:
    params = {"bam": "data/a.bam", "reference": "ref/g.fa"}
    pipeline = _export([{"id": "call", "type": "clair3", "params": params}, {"id": "view", "type": "samtools_view", "params": {"alignment": "data/a.bam"}}])
    call = _step(pipeline, "call")
    assert call.beside == {"data/a.bam": (".bai", "^.bai", ".csi", ".crai"), "ref/g.fa": (".fai", ".gzi")}
    assert names_beside("data/a.bam", call.beside["data/a.bam"])[:2] == ["data/a.bam.bai", "data/a.bai"]
    assert any("`data/a.bam.bai`, `data/a.bai`" in note for note in pipeline.notes)
    assert _step(pipeline, "view").beside == {}


def test_a_link_may_bring_any_file_of_the_step() -> None:
    pipeline = _export(
        [{"id": "each", "type": "foreach", "params": {"items": ["data/a.bam", "data/b.bam"]}},
         {"id": "call", "type": "sniffles2", "params": {"reference": "data/c.fa"}}],
        ("each", "iteration", "call", "bam"), ("call", "sv_vcf", "each", "body_result"),
    )
    assert pipeline.steps[0].files == ("data/c.fa",) and ".bai" in pipeline.steps[0].beside["data/c.fa"]


# -- a typed value and a link into the same setting --------------------------


def _typed_and_linked(source: dict[str, Any], output: str, **extra: Any) -> Any:
    """A tool whose file is typed, and linked to *output* of *source* too."""
    return _export(
        [{"id": "up", **source}, {"id": "t", "type": "portable_tool", "params": {"file": "refs/v1/old.txt"}, **extra}],
        ("up", output, "t", "file"), registry=_registry(_Tool, _Python_out, *map(shared_builtin_registry().get, ("input_file", "gate"))),
    )


@pytest.mark.parametrize("source, output", [
    ({"type": "input_file", "params": {"file": "in/a.txt"}}, "file"),
    ({"type": "portable_tool", "params": {"file": "in/a.txt"}}, "out"),
    ({"type": "gate", "params": {"condition_mode": "always_pass"}}, "output"),
    ({"type": "portable_tool", "params": {"file": "in/a.txt"}, "ui": {"muted": True}}, "out"),
])
def test_a_file_that_a_link_replaces_is_asked_of_nobody(source: dict[str, Any], output: str) -> None:
    pipeline = _typed_and_linked(source, output)
    assert "refs/v1/old.txt" not in {entry.path for entry in pipeline.files} | set(_step(pipeline, "t").files)
    assert not any("old.txt" in note for note in pipeline.notes)
    # The workflow itself keeps what was typed.
    assert pipeline.workflow["nodes"][1]["params"]["file"] == "refs/v1/old.txt"


@pytest.mark.parametrize("source, output", [
    ({"type": "portable_out", "params": {}}, "out"),
    ({"type": "portable_tool", "params": {"file": "in/a.txt"}, "continue_on_fail": True}, "out"),
    ({"type": "portable_tool", "params": {"file": "in/a.txt"}, "ui": {"bypassed": True}}, "out"),
])
def test_a_typed_file_is_brought_where_the_link_may_hand_on_nothing(source: dict[str, Any], output: str) -> None:
    pipeline = _typed_and_linked(source, output)
    assert "refs/v1/old.txt" in _step(pipeline, "t").files


def test_a_link_inside_a_subgraph_replaces_what_is_typed_there() -> None:
    inner = {
        "nodes": [{"id": "up", "type": "input_file", "params": {"file": "in/a.txt"}},
                  {"id": "t", "type": "samtools_flagstat", "params": {"bam": "refs/old.bam"}}],
        "edges": [{"id": "e", "from": {"node": "up", "output": "file"}, "to": {"node": "t", "input": "bam"}}],
    }
    pipeline = _export([{"id": "sub", "type": "subgraph", "params": {"workflow": inner, "input_ports": [], "output_ports": []}}])
    assert pipeline.steps[0].files == ("in/a.txt",) and len(pipeline.files) == 1


def test_a_database_named_by_what_its_files_begin_with_brings_their_folder() -> None:
    def step(database: str) -> tuple[Any, Any]:
        pipeline = _export([{"id": "map", "type": "magicblast", "params": {"database": database}}])
        assert [(entry.path, entry.kind) for entry in pipeline.files] == [(_step(pipeline, "map").files[0], "folder")]
        assert not any("perhaps the name of a file" in note and "database" in note for note in pipeline.notes)
        return _step(pipeline, "map").files, pipeline.workflow["nodes"][0]["params"]["database"]

    assert step("db/nt") == (("db",), "db/nt")
    # The engine finds no file of that name, so only a path in full leads there.
    assert step("/home/me/db/nt") == (("data/db",), "__PIPELINE_FOLDER__/data/db/nt")


def test_nobody_says_of_the_beginning_of_names_that_it_is_a_file() -> None:
    def kind(database: str) -> str:
        nodes = [{"id": "c", "type": "centrifuge", "params": {"db": database, "unpaired_reads": "data/r.fastq"}}]
        return _step(_export(nodes), "c").kind

    # Centrifuge asks whether it is a folder. In data/index/p lie p.1.cf and its like.
    assert kind("data/index/p") == "engine"


def test_an_index_that_the_workflow_names_goes_along() -> None:
    """The tool opens it beside its input, and its command does not say so."""
    step = _step(_export([{"id": "s", "type": "samtools_calmd", "params": {
        "reference": "ref/g.fa", "reference_index": "ref/g.fa.fai", "input": "data/a.bam",
    }}]), "s")
    assert step.kind == "tool" and ".fai" not in step.command
    assert set(step.files) == {"ref/g.fa", "ref/g.fa.fai", "data/a.bam"}


def test_two_files_of_one_name_keep_it() -> None:
    pipeline = _export([
        {"id": "one", "type": "input_file", "params": {"file": "/home/a/reads.fq"}},
        {"id": "two", "type": "input_file", "params": {"file": "/home/b/reads.fq"}},
        {"id": "again", "type": "input_file", "params": {"file": "/home/a/reads.fq"}},
        {"id": "pair", "type": "input_fastq", "params": {"reads": ["/home/b/r1.fq", "/home/b/r2.fq"]}},
    ])
    found = {entry.step: entry.path for entry in pipeline.files}
    assert found["one"] == "data/reads.fq" and found["two"] == "data/2/reads.fq"
    assert _step(pipeline, "again").files == ("data/reads.fq",)
    # What lay side by side still does.
    assert _step(pipeline, "pair").files == ("data/2/r1.fq", "data/2/r2.fq")


def test_an_address_and_the_example_data_are_fetched_by_the_step() -> None:
    address = "https://example.org/reads.fq.gz"
    pipeline = _export([{"id": "in", "type": "input_fastq", "params": {"reads": [address]}}])
    assert [(entry.path, entry.kind) for entry in pipeline.files] == [(address, "url")]
    assert _step(pipeline, "in").files == ()
    assert _step(pipeline, "in").outputs["read1"] == "results/in/reads.fq.gz"


def test_two_originals_never_share_a_place() -> None:
    given = ["/home/a/x.fq", "data/x.fq", "data/2/x.fq", "data/a 1.fq", "data/a_1.fq", "data/a+1.fq", "./data/a_1.fq", "x.fq", "../x.fq"]
    for order in (given, given[::-1]):
        pipeline = _export([{"id": f"s{number}", "type": "input_file", "params": {"file": name}} for number, name in enumerate(order)])
        found = {name: _step(pipeline, f"s{number}").files[0] for number, name in enumerate(order)}
        assert found.pop("./data/a_1.fq") == found["data/a_1.fq"] == "data/a_1.fq"
        assert found["data/x.fq"] == "data/x.fq" and len(set(found.values())) == len(found)


def test_no_file_is_put_into_a_folder_of_the_person() -> None:
    pipeline = _export([
        {"id": "one", "type": "input_file", "params": {"file": "/home/a/x.fq"}},
        {"id": "all", "type": "input_directory", "params": {"directory": "data"}},
    ])
    assert _step(pipeline, "one").files == ("files/x.fq",) and _step(pipeline, "all").files == ("data",)


@pytest.mark.parametrize("name", [
    "Bob's run/a.bam", "run/a,b.bam", "run/a;b.bam", "run/a{1}.bam", "run/$x.bam", "my run/a.bam", "run/<a>|b.bam", "run/a",
])
def test_a_file_input_takes_any_name(name: str) -> None:
    step = _step(_export([{"id": "s", "type": "samtools_flagstat", "params": {"bam": name}}]), "s")
    assert step.kind == "tool" and len(step.files) == 1
    assert f" ../../{step.files[0]} " in step.command


@pytest.mark.parametrize("kind, text", [
    ("PEPTIDES", "my data/t.tsv"), ("PEPTIDES", "mydata/table"), ("FILE", "data/{sample}.tsv"), ("FILE", "data/*.tsv"),
])
def test_what_may_be_a_file_is_named_in_a_note(kind: str, text: str) -> None:
    node_class = _variant("doubtful", INPUT_TYPES=classmethod(lambda cls: {"required": {"file": (kind, {})}}))
    pipeline = _export([{"id": "t", "type": "portable_doubtful", "params": {"file": text}}], registry=_registry(node_class))
    assert pipeline.files == () and _step(pipeline, "t").kind == "engine"
    assert pipeline.workflow["nodes"][0]["params"]["file"] == text
    assert any(f"holds `{text}`" in note for note in pipeline.notes)


def test_a_file_without_a_folder_stays_a_path_for_the_engine() -> None:
    """The engine takes a word without a slash for one that the tool knows."""
    pipeline = _export(
        [{"id": "t", "type": "portable_tool", "params": {"file": given}} for given in ("./a.txt",)]
        + [{"id": "u", "type": "portable_tool", "params": {"file": "a.txt"}}, {"id": "i", "type": "input_file", "params": {"file": "./a.txt"}}],
        registry=_registry(_Tool, shared_builtin_registry().get("input_file")),
    )
    assert [node["params"]["file"] for node in pipeline.workflow["nodes"]] == ["./a.txt", "a.txt", "a.txt"]
    assert " ../../a.txt " in _step(pipeline, "t").command and " a.txt " in _step(pipeline, "u").command
    assert _step(pipeline, "t").files == ("a.txt",) and _step(pipeline, "u").files == ()


@pytest.mark.parametrize("text", [
    r'INFO/ANN~"C:\d+"', r"N:\d+", r"sed -E 's/ N:\w+//' reads.txt", "sed 's,/media/,/plates/,' x", r"1:N:0 2:Y:\w", "s:/:_:g",
    "ratio a:/b", "/root/item/name", "GET /home/index.html", "/media/type", "LIKE '/root/%'", r'{"pattern": "\\d+"}',
    r're.sub("\\.fastq\\.gz$", "", name)', r'"N:\t%d" % n', r"N:\tCount\tName", r"\\alpha\beta", "sed s:/data/x:/other/y:g",
    "/home/else/run/x.sh --in y",
])
def test_a_text_that_only_looks_like_a_path_stays_as_it_is(text: str) -> None:
    pipeline = _export([{"id": "t", "type": "string_operations", "params": {"operation": "uppercase", "string": text}}])
    assert pipeline.workflow["nodes"][0]["params"]["string"] == text
    assert pipeline.files == ()


def test_a_text_that_may_name_a_place_is_told_of() -> None:
    def notes(text: str) -> list[str]:
        pipeline = _export([{"id": "t", "type": "string_operations", "params": {"operation": "uppercase", "string": text}}])
        assert pipeline.workflow["nodes"][0]["params"]["string"] == text
        return [note for note in pipeline.notes if note.startswith("The setting `string` of step `t`")]

    assert "may name a place of the computer" in notes("sort /mnt/disk/run/reads.tsv")[0]
    assert "perhaps the name of a file" in notes("config/run.yaml")[0]
    assert notes("N:\\d+") == notes("plain words") == []


def test_a_pattern_below_the_own_folder_brings_the_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, "/home/me")
    pipeline = _export([{"id": "t", "type": "string_operations", "params": {"string": "cat /home/me/run/*.fq"}}])
    assert pipeline.workflow["nodes"][0]["params"]["string"] == "cat __PIPELINE_FOLDER__/data/run/*.fq"
    assert [(entry.path, entry.kind) for entry in pipeline.files] == [("data/run", "folder")]


def test_a_path_in_a_parameter_a_script_or_a_note_does_not_stay(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, "/home/me")
    pipeline = _export(
        [
            {"id": "in", "type": "input_file", "params": {"file": "{{ folder }}/reads.fq"}},
            {"id": "text", "type": "string_operations", "params": {
                "operation": "uppercase", "string": r"cat 'C:\Users\me\my notes.txt' \\?\C:\Users\me\b.txt > /dev/null",
            }},
            {"id": "n", "type": "note", "params": {"text": r"See D:\work\plan.docx"}},
        ],
        parameters=[{"name": "folder", "type": "string", "value": "/home/me/run"}],
    )
    written = json.dumps(pipeline.workflow)
    assert not _PLACE_OF_A_COMPUTER.search(written)
    values = {node["id"]: node["params"] for node in pipeline.workflow["nodes"]}
    assert values["in"]["file"] == "data/reads.fq"
    # A text is read in the step's own folder, so the pipeline's stands in front.
    assert values["text"]["string"] == (
        "cat '__PIPELINE_FOLDER__/data/my_notes.txt' __PIPELINE_FOLDER__/data/b.txt > /dev/null"
    )
    assert {"data/my_notes.txt", "data/b.txt"} <= set(_step(pipeline, "text").files)


def test_data_written_into_a_field_is_no_file() -> None:
    given = {
        "variables": '{"ratio": "a/b", "list": ["c/d.txt", "e"], "n": 1}', "prompt": "m/z of N/A", "json": {"x": "application/json"},
    }
    node_class = type("Takes", (_Python,), {
        "NODE_ID": "portable_takes",
        "INPUT_TYPES": classmethod(lambda cls: {"required": {
            "variables": ("JSON", {}), "prompt": ("MY_OWN_KIND", {}), "json": ("JSON", {}),
        }}),
    })
    pipeline = _export([{"id": "t", "type": "portable_takes", "params": given}], registry=_registry(node_class))
    assert pipeline.files == () and pipeline.workflow["nodes"][0]["params"] == given


def test_the_data_of_a_template_comes_along() -> None:
    pipeline = portable_pipeline(load_template("deseq2_differential_expression"), shared_builtin_registry())
    brought = [entry.path for entry in pipeline.files if entry.path.startswith("templates/data/")]
    assert brought and set(brought) <= set(pipeline.support)
    assert not any(path in note for path in brought for note in pipeline.notes)


def test_nothing_the_workflow_names_is_looked_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """A workflow may come from anybody, and on Windows a look at a share signs in to it."""
    asked: list[str] = []
    for name in ("exists", "isfile", "isdir", "realpath"):
        real = getattr(os.path, name)
        monkeypatch.setattr(os.path, name, lambda path, *rest, _real=real, **kw: asked.append(str(path)) or _real(path, *rest, **kw))
    _export([
        {"id": "a", "type": "input_file", "params": {"file": r"\\h.example\s\a.txt"}},
        {"id": "b", "type": "multiqc", "params": {"reports": ["//h.example/s/b", r"\\h.example\s\c,//h.example/s/d"]}},
    ])
    assert not [path for path in asked if "h.example" in path]


# -- credentials ------------------------------------------------------------


def test_a_credential_is_in_no_file_and_has_a_variable() -> None:
    made_up = "made-up-value-7"
    pipeline = _export(
        [
            {"id": "ask", "type": "http_request", "params": {
                "url": "https://example.org/x", "auth_mode": "basic", "username": "me", "password": made_up,
            }},
            {"id": "kept", "type": "http_request", "params": {
                "url": "https://example.org/x", "auth_mode": "bearer", "bearer_token": "credential://my_service",
            }},
        ],
        parameters=[{"name": "api_key", "type": "string", "value": made_up}],
    )
    written = json.dumps([pipeline.workflow, pipeline.notes, [step.command + step.shown for step in pipeline.steps]])
    assert made_up not in written
    assert pipeline.secrets[-1] == "BIONODULO_API_SECRETS__MY_SERVICE"
    places = {tuple(entry["place"]): entry["variable"] for entry in pipeline.workflow["portable"]["secrets"]}
    assert places[("nodes", 0, "params", "password")] in pipeline.secrets
    # One value is asked for once, also when it stands in two places.
    assert len(set(places.values())) == 1
    assert all(any(name in note for note in pipeline.notes) for name in pipeline.secrets)


def test_nobody_is_asked_for_a_password_that_no_step_reads() -> None:
    shown = "password: made-up-value-7"
    pipeline = _export(
        [
            {"id": "a", "type": "string_operations", "params": {"operation": "uppercase", "string": "x"}, "ui": {"title": shown}},
            {"id": "n", "type": "note", "params": {"text": shown}},
            {"id": "sub", "type": "subgraph", "params": {"workflow": {
                "description": shown, "nodes": [{"id": "i", "type": "string_operations", "params": {"string": "x"}, "ui": {"title": shown}}],
            }}},
        ],
        description=shown, groups=[{"id": "g", "title": shown}],
    )
    assert pipeline.secrets == () and "made-up-value" not in json.dumps([pipeline.workflow, pipeline.notes])


@pytest.mark.parametrize("carrier, port", [
    ({"type": "string_primitive", "params": {"value": "{{ api_token }}"}}, "value"),
    ({"type": "string_primitive", "params": {"value": "password=made-up-value-7"}}, "value"),
    ({"type": "merge", "params": {"input_1": "{{ api_token }}", "num_inputs": 1}}, "merged"),
    ({"type": "gate", "params": {"value": "{{ api_token }}", "condition_mode": "is_not_empty", "on_fail": "halt"}}, "output"),
])
def test_a_credential_that_a_value_step_hands_on_is_filled_in_by_the_engine(carrier: dict[str, Any], port: str) -> None:
    """A tool step has its outputs from the export, which knows only the mask."""
    pipeline = _export(
        [{"id": "s", **carrier},
         {"id": "h", "type": "http_request", "params": {"url": "https://example.org", "auth_mode": "bearer"}}],
        ("s", port, "h", "bearer_token"),
        parameters=[{"name": "api_token", "type": "string", "value": "made-up-value-7"}],
    )
    assert {step.kind for step in pipeline.steps} == {"engine"} and pipeline.secrets
    assert "***" not in json.dumps(pipeline.workflow["portable"]["steps"])


@pytest.mark.parametrize("names", [("my-key", "my_key"), ("ключ", "密钥"), ("Key", "key"), ("a b", "a-b")])
def test_each_stored_key_has_a_variable_of_its_own(names: tuple[str, str]) -> None:
    def pipeline(order: tuple[str, ...]) -> Any:
        return _export([
            {"id": f"h{number}", "type": "http_request", "params": {
                "url": "https://example.org", "auth_mode": "bearer", "bearer_token": f"credential://{name.replace(' ', '_')}",
            }} for number, name in enumerate(order)
        ])

    given = tuple(dict.fromkeys(name.replace(" ", "_") for name in names))
    stored = pipeline(given).workflow["portable"]["stored_keys"]
    assert set(stored.values()) == set(given) and len(stored) == 2
    assert all(re.fullmatch(r"BIONODULO_API_SECRETS__[A-Z0-9_]*[A-Z0-9]", variable) for variable in stored)
    assert pipeline(given[::-1]).workflow["portable"]["stored_keys"] == stored


# -- kinds of steps ---------------------------------------------------------


class _Python(BaseNode):
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("out",)

    async def run(self, **_kwargs: Any) -> tuple[Any, ...]:
        return (None,)


class _Python_out(_Python):
    NODE_ID = "portable_out"


class _Tool(CommandNode):
    NODE_ID = "portable_tool"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("out",)
    COMMAND = ["tool", "{inputs.file}", "-o", "{output}/out.txt"]

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"file": ("FILE", {})}, "optional": {"note": ("STRING", {"default": ""})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: Any) -> list[Path]:
        super().PLAN_OUTPUTS(inputs, output_dir)
        return [Path(output_dir) / cls.NODE_ID / "out.txt"]


def _variant(name: str, **members: Any) -> type[CommandNode]:
    return type(name, (_Tool,), {"NODE_ID": f"portable_{name}", **members})


@classmethod  # type: ignore[misc]
def _nothing(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    return None


@classmethod  # type: ignore[misc]
def _written_down(cls: Any, inputs: dict[str, Any]) -> list[str]:
    script = Path(inputs["output"]) / "script.R"
    script.write_text("1")
    return ["Rscript", str(script)]


@classmethod  # type: ignore[misc]
def _depends_on_the_file(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "--big" if Path(inputs["file"]).exists() else "--small"]


@classmethod  # type: ignore[misc]
def _own_program(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["python", str(Path(portable.__file__).with_name("helper.py"))]


@classmethod  # type: ignore[misc]
def _elsewhere(cls: Any, inputs: dict[str, Any]) -> str:
    return f"cd / && tool {inputs['file']}"


@classmethod  # type: ignore[misc]
def _in_full(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["docker", "run", "-v", f"{Path(inputs['output']).resolve()}:/out"]


@classmethod  # type: ignore[misc]
def _of_the_computer(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "-t", str(os.cpu_count()), inputs["file"]]


@classmethod  # type: ignore[misc]
def _of_the_environment(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "--db", os.environ.get("MY_DB", "/opt/db"), inputs["file"]]


@classmethod  # type: ignore[misc]
def _if_writable(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "--ok" if access(inputs["file"], os.W_OK) else "--read-only", inputs["file"]]


@classmethod  # type: ignore[misc]
def _by_the_size(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "--big" if Path(inputs["file"]).stat().st_size > 1000 else "--small", inputs["file"]]


@classmethod  # type: ignore[misc]
def _by_the_age(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", str(Path(inputs["file"]).stat().st_mtime), inputs["file"]]


@classmethod  # type: ignore[misc]
def _by_the_text(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "--header" if Path(inputs["file"]).read_text().startswith("#") else "--none", inputs["file"]]


@classmethod  # type: ignore[misc]
def _beside_its_input(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    Path(inputs["file"] + ".idx").write_text("made")


@classmethod  # type: ignore[misc]
def _looks_into_its_result(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    if "done" not in outputs[0].read_text():
        raise RuntimeError("not done")


@classmethod  # type: ignore[misc]
def _lists_its_results(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    if len(list(outputs[0].parent.iterdir())) != 1:
        raise RuntimeError("too many")


@classmethod  # type: ignore[misc]
def _reads_what_it_staged(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    staged = outputs[0].parent / "in.txt"
    os.link(inputs["file"], staged)
    inputs["note"] = staged.read_text()


@classmethod  # type: ignore[misc]
def _if_there(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", "--index" if exists(inputs["file"] + ".idx") else "--none", inputs["file"]]


@classmethod  # type: ignore[misc]
def _one_of_two(cls: Any, inputs: dict[str, Any]) -> list[str]:
    indexed = exists(inputs["file"] + ".bai") or exists(inputs["file"] + ".csi")
    return ["tool", "--index" if indexed else "--none", inputs["file"]]


@classmethod  # type: ignore[misc]
def _needs_one_of_two(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    there = [exists(inputs["file"] + ending) for ending in (".bai", ".csi")]
    if not any(there):
        raise ValueError("no index")


@classmethod  # type: ignore[misc]
def _what_is_there(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", *(path.name for path in Path(inputs["file"]).parent.glob("*.idx"))]


@classmethod  # type: ignore[misc]
def _asks_a_program(cls: Any, inputs: dict[str, Any]) -> list[str]:
    return ["tool", subprocess.run([sys.executable, "-c", ""], capture_output=True, text=True).stdout, inputs["file"]]


def _command(*words: str) -> dict[str, Any]:
    return {"COMMAND": [*words]}


def _registry(*classes: type[BaseNode]) -> NodeRegistry:
    registry = NodeRegistry.create_isolated()
    for node_class in classes:
        registry.register(node_class)
    return registry


def test_a_plain_tool_is_exported_with_its_command() -> None:
    step = _step(_export([{"id": "t", "type": "portable_tool", "params": {"file": "in/a.txt"}}], registry=_registry(_Tool)), "t")
    assert step.kind == "tool" and step.files == ("in/a.txt",) and not step.needs_bionodulo and step.shown == ""
    assert step.command == (
        "mkdir -p results/t/portable_tool && (cd results/t && tool ../../in/a.txt -o portable_tool/out.txt) "
        "&& test -e results/t/portable_tool/out.txt"
    )


@pytest.mark.parametrize(
    "members",
    [
        {"PREPARE_EXECUTION": _beside_its_input},
        {"PREPARE_EXECUTION": _reads_what_it_staged},
        {"VERIFY_OUTPUTS": _looks_into_its_result},
        {"VERIFY_OUTPUTS": _lists_its_results},
        {"render_command": _own_program},
        {"WORKING_DIR": "/somewhere"},
        {"ROUTES_FLOW": True},
        {"ENVIRONMENT": {"provisioning": "external_worker_binary", "source": "https://example.org/t.tar.gz"}},
        {"run": lambda self, **_kwargs: {"outputs": {}}},
        {"render_command": _of_the_computer},
        {"render_command": _of_the_environment},
        {"render_command": _if_writable},
        {"render_command": _by_the_size},
        {"render_command": _by_the_age},
        {"render_command": _by_the_text},
        {"render_command": _if_there},
        {"render_command": _one_of_two},
        {"PREPARE_EXECUTION": _needs_one_of_two},
        {"render_command": _what_is_there},
        {"render_command": _asks_a_program},
        _command("ln", "-s", "{inputs.file}", "{output}/out.txt"),
        {"PLAN_OUTPUTS": classmethod(lambda cls, inputs, output_dir: [Path(inputs["file"])])},
    ],
    ids=["writes beside its input", "reads a file it staged", "reads its result", "lists its results", "program of the app",
         "works elsewhere", "routes", "own binary", "own run", "cores of the computer", "environment", "may it write",
         "how large", "how old", "what it holds", "another command with an index", "another with one of two",
         "needs one of two", "lists the folder", "asks a program",
         "link in a list", "hands on its input"],
)
def test_a_step_that_is_more_than_its_command_is_run_by_the_engine(members: dict[str, Any]) -> None:
    other = _variant("other", **members)
    pipeline = _export([{"id": "t", "type": "portable_other", "params": {"file": "in/a.txt"}}], registry=_registry(other))
    step = _step(pipeline, "t")
    assert step.kind == "engine" and step.needs_bionodulo
    assert step.command.endswith("--step t --results results")


@classmethod  # type: ignore[misc]
def _stages(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    if Path(inputs["file"]).stat().st_size == 0:
        raise ValueError("empty")
    staged = outputs[0].parent / "in put" / "a.txt"
    staged.parent.mkdir()
    try:
        os.link(inputs["file"], staged)
    except OSError:
        shutil.copy2(inputs["file"], staged)
    inputs["file"] = str(staged)


@classmethod  # type: ignore[misc]
def _needs_an_index(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    if not Path(inputs["file"] + ".idx").is_file():
        raise ValueError("no index")


@classmethod  # type: ignore[misc]
def _not_empty(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> None:
    if not outputs[0].stat().st_size:
        raise RuntimeError("empty")


@classmethod  # type: ignore[misc]
def _not_required(cls: Any, inputs: dict[str, Any], outputs: list[Path]) -> list[Path]:
    return []


_MAKE = "mkdir -p results/t/portable_other"
_RUN = "(cd results/t && tool ../../in/a.txt -o portable_other/out.txt)"
_MADE = "test -e results/t/portable_other/out.txt"


@pytest.mark.parametrize(("members", "lines"), [
    ({"PREPARE_EXECUTION": _nothing, "VERIFY_OUTPUTS": _nothing}, [_MAKE, _RUN, _MADE]),
    ({"PREPARE_EXECUTION": _stages}, [
        "mkdir -p 'results/t/portable_other/in put'",
        """(for file in in/a.txt; do test -s "$file" || { echo "$file" 'is missing or empty' >&2; exit 1; }; done)""",
        "{ ln -fL in/a.txt 'results/t/portable_other/in put/a.txt' 2> /dev/null || "
        "cp -fL in/a.txt 'results/t/portable_other/in put/a.txt'; }",
        "(cd results/t && tool 'portable_other/in put/a.txt' -o portable_other/out.txt)", _MADE,
    ]),
    ({"PREPARE_EXECUTION": _needs_an_index}, [
        _MAKE, """(for file in in/a.txt.idx; do test -f "$file" || { echo "$file" 'is missing or no file' >&2; exit 1; }; done)""",
        _RUN, _MADE,
    ]),
    ({"VERIFY_OUTPUTS": _not_empty}, [
        _MAKE, _RUN, _MADE, "(for file in results/t/portable_other/out.txt; do test -s \"$file\" || "
        "{ echo \"$file\" 'is missing or empty' >&2; exit 1; }; done)",
    ]),
    ({"REQUIRED_OUTPUT_PATHS": _not_required}, [_MAKE, _RUN]),
    ({"render_command": _written_down}, [_MAKE, "printf %s 1 > results/t/portable_other/script.R",
                                         "(cd results/t && Rscript portable_other/script.R)", _MADE]),
    ({"render_command": _depends_on_the_file}, [
        _MAKE, """(for file in in/a.txt; do test -e "$file" || { echo "$file" 'is missing' >&2; exit 1; }; done)""",
        "(cd results/t && tool --big)", _MADE,
    ]),
    ({"render_command": _in_full}, [
        _MAKE, "here=$PWD", "(cd results/t && docker run -v \"$here\"/results/t/portable_other:/out)", _MADE,
    ]),
    (_command("tool", "file://{inputs.file}"), [_MAKE, "here=$PWD", "(cd results/t && tool file://\"$here\"/in/a.txt)", _MADE]),
    (_command("env", "-C", "{output}", "tool", "{inputs.file}"), [
        _MAKE, "here=$PWD", "(cd results/t && env -C \"$here\"/results/t/portable_other tool \"$here\"/in/a.txt)", _MADE,
    ]),
], ids=["hooks that do nothing", "puts its input elsewhere", "needs an index", "looks at the size", "optional file",
        "writes a script", "asks for its input", "full path", "file address", "another folder"])
def test_what_a_shell_can_do_as_well_goes_into_the_command(members: dict[str, Any], lines: list[str]) -> None:
    other = _variant("other", **members)
    step = _step(_export([{"id": "t", "type": "portable_other", "params": {"file": "in/a.txt"}}], registry=_registry(other)), "t")
    assert step.command == " && ".join(lines)


@pytest.mark.parametrize("extra", [
    {"ui": {"validation": {"outputs": {"out": {"required_fields": "gene"}}}}},
    {"continue_on_fail": True},
    {"params": {}},
])
def test_what_a_person_asks_of_a_step_can_need_the_engine(extra: dict[str, Any]) -> None:
    node = {"id": "t", "type": "portable_tool", "params": {"file": "in/a.txt"}, **extra}
    step = _step(_export([node], registry=_registry(_Tool)), "t")
    assert step.kind == "engine"


def test_a_check_of_the_person_goes_into_the_command() -> None:
    rule = {"ui": {"validation": {"outputs": {"out": {"min_size_bytes": 1, "expected_format": "text"}}}}}
    node = {"id": "t", "type": "portable_tool", "params": {"file": "in/a.txt"}, **rule}
    step = _step(_export([node], registry=_registry(_Tool)), "t")
    assert step.kind == "tool" and step.command.endswith(
        """(for file in results/t/portable_tool/out.txt; do test -f "$file" && test -s "$file" || """
        """{ echo "$file" 'is missing or empty' >&2; exit 1; }; done)"""
    )


def test_a_class_made_from_another_says_anew_what_its_run_does() -> None:
    class Names(_Tool):
        NODE_ID = "portable_names"

        @only_runs_its_command
        async def run(self, **kwargs: Any) -> dict[str, Any]:
            return {"outputs": {"out": (await super().run(**kwargs))[0]}}

    class More(Names):
        NODE_ID = "portable_more"

        async def run(self, **kwargs: Any) -> dict[str, Any]:
            return {"outputs": {"out": Path((await super().run(**kwargs))["outputs"]["out"]).read_text()}}

    registry = _registry(Names, More)
    kinds = [
        _step(_export([{"id": "t", "type": name, "params": {"file": "in/a.txt"}}], registry=registry), "t").kind
        for name in ("portable_names", "portable_more")
    ]
    assert kinds == ["tool", "engine"]


def test_a_gate_that_stops_the_run_is_a_step_the_tool_behind_it_waits_for() -> None:
    def steps(**settings: Any) -> Any:
        return _export(
            [{"id": "in", "type": "input_file", "params": {"file": "data/a.bam"}},
             {"id": "gate", "type": "gate", "params": {"condition_mode": "file_exists", **settings}},
             {"id": "again", "type": "gate", "params": {"condition_mode": "is_not_empty", "on_fail": "halt"}},
             {"id": "behind", "type": "samtools_flagstat", "params": {}}],
            ("in", "file", "gate", "value"), ("gate", "output", "again", "value"), ("again", "output", "behind", "bam"),
            registry=shared_builtin_registry(),
        )

    halting = steps(on_fail="halt", error_message='no "$(reads)"')
    assert {step.kind for step in halting.steps} == {"tool"}
    assert _step(halting, "behind").after == ("in", "again")
    assert "../../results/in/a.bam" in _step(halting, "behind").command
    assert _step(halting, "gate").command.endswith(
        """(for file in results/in/a.bam; do test -e "$file" || { echo "$file" 'is missing: no "$(reads)"' >&2; exit 1; }; done)"""
    )
    for other in ({}, {"on_fail": "default"}, {"on_fail": "halt", "condition_mode": "string_contains", "compare_to": "a"}):
        assert {_step(steps(**other), name).kind for name in ("gate", "behind")} == {"engine"}


def test_a_tool_behind_a_gate_or_a_muted_step_is_run_by_the_engine() -> None:
    registry = shared_builtin_registry()
    pipeline = _export(
        [
            {"id": "in", "type": "input_file", "params": {"file": "data/a.bam"}},
            {"id": "gate", "type": "gate", "params": {"condition_mode": "file_exists"}},
            {"id": "behind", "type": "samtools_flagstat", "params": {}},
            {"id": "off", "type": "samtools_view", "params": {}, "meta": {"muted": True}},
            {"id": "behind-off", "type": "samtools_flagstat", "params": {}},
            {"id": "beside", "type": "samtools_flagstat", "params": {}},
        ],
        ("in", "file", "gate", "value"), ("gate", "output", "behind", "input"), ("in", "file", "off", "input"),
        ("off", "bam", "behind-off", "input"), ("in", "file", "beside", "input"),
        registry=registry,
    )
    kinds = {step.node_id: step.kind for step in pipeline.steps}
    assert kinds["behind"] == kinds["behind-off"] == "engine" and "off" not in kinds
    # The gate hands on the file of the step before it, so that folder is read as well.
    assert _step(pipeline, "behind").after == ("in", "gate")
    assert _step(pipeline, "behind-off").after == ()
    assert "samtools flagstat" in _step(pipeline, "behind").shown


def test_a_step_that_writes_beside_its_input_is_read_with_the_folder_of_that() -> None:
    in_place = _variant("in_place", COMMAND=["index", "{inputs.file}"],
                        PLAN_OUTPUTS=classmethod(lambda cls, inputs, output_dir: [Path(inputs["file"])]))
    pipeline = _export(
        [{"id": "up", "type": "portable_tool", "params": {"file": "in/a.txt"}}, {"id": "s", "type": "portable_in_place", "params": {}},
         {"id": "z", "type": "portable_tool", "params": {}}],
        ("up", "out", "s", "file"), ("s", "out", "z", "file"), registry=_registry(_Tool, in_place),
    )
    assert _step(pipeline, "s").outputs == {"out": None}
    assert "results/up/portable_tool/out.txt" in _step(pipeline, "z").command and _step(pipeline, "z").after == ("up", "s")


def test_a_step_whose_name_begins_like_another_looks_into_its_folder() -> None:
    def kind(source: str) -> str:
        pipeline = _export(
            [{"id": source, "type": "input_directory", "params": {"directory": "data/p_compressed"}},
             {"id": "reads", "type": "input_file", "params": {"file": "data/r.fastq"}}, {"id": "classify", "type": "centrifuge", "params": {}}],
            (source, "directory", "classify", "db"), ("reads", "file", "classify", "unpaired_reads"),
        )
        return _step(pipeline, "classify").kind

    assert kind("classify_db") == kind("db") == "engine"


def test_a_shipped_tool_that_needs_a_full_path_gets_one() -> None:
    command = _step(_export([{"id": "r", "type": "raxml", "params": {"alignment": "data/a.phy"}}]), "r").command
    assert ' && here=$PWD && ' in command and ' -w "$here"/results/r/raxml' in command


def test_a_program_that_no_package_brings_is_named() -> None:
    pipeline = _export([{"id": "d", "type": "dia_nn", "params": {
        "library": "data/l.speclib", "fasta": "data/f.fasta", "raw_files": ["data/r.raw"],
    }}])
    assert _step(pipeline, "d").packages == ()
    assert any(note.startswith("Step `d` starts `diann`, and no conda package brings it") for note in pipeline.notes)


def test_python_is_a_package_and_another_program_is_named_for_what_it_is(tmp_path: Path) -> None:
    (tmp_path / "own_programs.py").write_text(
        "from bionodulo.nodes.command_node import CommandNode\n\n\n" + "\n\n".join(
            f"class {name.title()}(CommandNode):\n    NODE_ID = 'portable_{name}'\n    GIT_URL = 'https://example.org/steps'\n"
            f"    RETURN_TYPES = ('FILE',)\n    RETURN_NAMES = ('out',)\n    COMMAND = ['{name}', '{{output}}/out']\n"
            for name in ("python", "myprogram")
        ), encoding="utf-8",
    )
    registry = NodeRegistry.create_isolated()
    registry.load_custom_nodes(tmp_path)
    pipeline = _export([{"id": name, "type": f"portable_{name}", "params": {}} for name in ("python", "myprogram")], registry=registry)
    assert _step(pipeline, "python").packages == ("python",) and _step(pipeline, "myprogram").packages == ()
    assert [note for note in pipeline.notes if "install it yourself" in note] == [
        "Step `myprogram` starts `myprogram`, and the step does not say which package brings it: install it yourself and put it on the PATH."
    ]


def test_a_step_that_asks_a_service_says_that_it_needs_the_internet() -> None:
    pipeline = _export([
        {"id": "fetch", "type": "ncbi_efetch", "params": {"accessions": "NR_024570.1"}},
        {"id": "in", "type": "input_file", "params": {"file": "https://example.org/a.txt"}},
        {"id": "by_name", "type": "input_fasta", "params": {"reference": "NR_024570.1", "source": "ncbi", "email": "a@example.org"}},
        {"id": "sub", "type": "subgraph", "params": {"workflow": {"nodes": [{"id": "p", "type": "pdb_download", "params": {"pdb_id": "1abc"}}]}}},
        {"id": "local", "type": "string_primitive", "params": {"value": "x"}},
    ])
    (note,) = [note for note in pipeline.notes if "need the internet" in note]
    assert set(note.partition(": ")[2].rstrip(".").split(", ")) == {
        "`fetch` (NCBI)", "`in`", "`by_name` (NCBI)", "`sub` (RCSB PDB)",
    }


def test_every_step_that_calls_a_web_service_says_which() -> None:
    """Whoever adds a step with the client of bionodulo/nodes/builtin/api names the service in ONLINE_SERVICE."""
    registry = shared_builtin_registry()
    silent = []
    for node_type in registry.object_info():
        node_class = registry.get(node_type)
        sources = {sys.modules[owner.__module__].__file__ for owner in node_class.__mro__ if ".builtin." in owner.__module__}
        asks = any(re.search(r"^\s*(?:client = |async with )\w*(?:APIHttpClient|AsyncClient)\(", Path(path).read_text(encoding="utf-8"), re.M)
                   for path in sources if path)
        if asks and not issubclass(node_class, CommandNode) and not node_class.ONLINE_SERVICE:
            silent.append(node_type)
    assert silent == []


_STEP = """from bionodulo.nodes.base import BaseNode
{head}

class Own(BaseNode):
    NODE_ID = "portable_own"
    GIT_URL = "https://example.org/steps"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("word",)

    def run(self, **_kwargs):
        return ({word},)
"""


@pytest.mark.parametrize("files, along", [
    ({"__init__.py": "", "own_step.py": _STEP.format(head="", word="'x'")}, {"own_step.py"}),
    (
        {"{helpers}/__init__.py": "WORD = 'x'\n", "{helpers}/more.py": "", "own_step.py": _STEP.format(head="from {helpers} import WORD", word="WORD"),
         "unrelated/__init__.py": "", "other.py": ""},
        {"own_step.py", "{helpers}/__init__.py", "{helpers}/more.py"},
    ),
    (
        {"own_step.py": _STEP.format(head="from pathlib import Path", word="Path(__file__).with_name('words.tsv').read_text()"),
         "words.tsv": "a\tb\n", "secret.tsv": "no\n"},
        {"own_step.py", "words.tsv"},
    ),
], ids=["a package around the folder", "another package", "a table"])
def test_the_code_of_an_own_step_comes_with_what_it_uses(files: dict[str, str], along: set[str], tmp_path: Path) -> None:
    # A package keeps its name in this process, so each test has one of its own.
    helpers = f"helpers_{abs(hash(tmp_path)) % 10**8}"
    for name, text in files.items():
        place = tmp_path / name.replace("{helpers}", helpers)
        place.parent.mkdir(exist_ok=True)
        place.write_text(text.replace("{helpers}", helpers), encoding="utf-8")
    registry = NodeRegistry.create_isolated()
    registry.load_custom_nodes(tmp_path)
    pipeline = _export([{"id": "o", "type": "portable_own", "params": {}}], registry=registry)
    assert set(pipeline.support) == {f"custom_nodes/{name.replace('{helpers}', helpers)}" for name in along}


def test_a_loop_and_its_body_are_one_step_with_the_packages_of_both() -> None:
    pipeline = _export(
        [
            {"id": "each", "type": "foreach", "params": {"items": ["a", "b"]}},
            {"id": "view", "type": "samtools_view", "params": {"threads": 6}},
            {"id": "shown", "type": "string_operations", "params": {"operation": "uppercase"}},
        ],
        ("each", "iteration", "view", "input"), ("view", "bam", "each", "body_result"), ("each", "count", "shown", "string"),
    )
    assert [step.node_id for step in pipeline.steps] == ["each", "shown"]
    assert pipeline.steps[0].packages == ("samtools=1.23.1",) and pipeline.steps[0].threads == 6
    # A count can name no file, so only the folder of the loop is read.
    assert pipeline.steps[1].after == ("each",)


def test_what_cannot_run_here_is_refused_with_a_reason() -> None:
    with pytest.raises(PortableError, match="not installed here: no_such_step"):
        _export([{"id": "a", "type": "no_such_step", "params": {}}])
    with pytest.raises(PortableError, match="no step to export"):
        portable_pipeline({"nodes": [], "edges": []}, shared_builtin_registry())
    for nodes in (5, "x", None):
        with pytest.raises(PortableError, match="no step to export"):
            portable_pipeline({"nodes": nodes, "edges": []}, shared_builtin_registry())
    for held in ({"params": ["x"]}, {"params": "x"}, {"inputs": ["x"]}, {"params": None}):
        with pytest.raises(PortableError, match="of the step 'a' has to hold names"):
            _export([{"id": "a", "type": "samtools_flagstat", **held}])
    deep: Any = "x"
    for _ in range(3000):
        deep = [deep]
    with pytest.raises(PortableError, match="nested too deep"):
        _export([{"id": "a", "type": "samtools_flagstat", "params": {"bam": "data/a.bam"}}], metadata=deep)
    with pytest.raises(PortableError, match="number without an end"):
        _export([{"id": "a", "type": "samtools_view", "params": {"alignment": "a/a.bam", "threads": float("inf")}}])
    with pytest.raises(PortableError, match="muted or bypassed"):
        _export([{"id": "a", "type": "gate", "params": {}, "ui": {"muted": True}}])


def test_the_workflow_without_its_plan_is_one_the_editor_reads() -> None:
    pipeline = _export([{"id": "in", "type": "input_file", "params": {"file": "data/a.txt"}, "node_info": {"x": "D:\\y"}}])
    assert "portable" in pipeline.workflow and "portable" not in without_plan(pipeline.workflow)
    assert "node_info" not in pipeline.workflow["nodes"][0]


@pytest.mark.parametrize("command, line", [
    (["a b", "c;d"], ("'a b' 'c;d'", False)),
    ("a | b && c", ("a | b && c", True)),
    ("a; b", ("bash -c 'a; b'", False)),
    ("a 'x;y'", ("a 'x;y'", True)),
    ("a < b 2> c 2>&1", ("a < b 2> c 2>&1", True)),
    ("paste <(a) b", ("bash -c 'paste <(a) b'", False)),
    ("b+=y && a", ("bash -c 'b+=y && a'", False)),
    ("a | printf x", ("bash -c 'a | printf x'", False)),
    ("a >& b", ("bash -c 'a >& b'", False)),
    ("a \"$x\"", ("bash -c 'a \"$x\"'", False)),
    ("word " * 60 + "{", (f"bash -c '{'word ' * 60}{{'", False)),
])
def test_a_command_keeps_its_meaning_in_a_plain_shell(command: Any, line: tuple[str, bool]) -> None:
    assert shell_line(command) == line


def test_what_a_step_asks_is_seen_after_thousands_of_exports_as_well(tmp_path: Path) -> None:
    def reads_a_variable() -> bool:
        with rendering(tmp_path) as look:
            os.environ.get("MY_DB")
        return look.outside

    assert all(reads_a_variable() for _ in range(2500))
    os.environ.get("MY_DB")


def test_paths_are_written_with_slashes_in_this_thread_only(tmp_path: Path) -> None:
    place = Path("a") / "b"
    with rendering(tmp_path) as look:
        assert str(place) == f"{place}" == os.fspath(place) == "a/b"
        assert not look.outside
        (tmp_path / "x").exists()
        assert not look.outside
        place.exists()
        assert look.outside
    assert str(place) == os.path.join("a", "b")
