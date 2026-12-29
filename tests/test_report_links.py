"""Several links into one input: the HTML report shows them all, the validator and the counter keep one.

The inputs are read by the engine's own ``resolve_inputs`` from links written
like the edges of a workflow. Every file has content of its own, because the
engine's result cache goes by content.
"""

from __future__ import annotations

import asyncio
import csv
import gzip
import html
import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.engine.inputs import list_input_ports, resolve_inputs
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.validation import validate_workflow
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry

REPO_ROOT = Path(__file__).resolve().parents[1]
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"><title>{}</title></svg>'
OPEN_IT = "Open it from the step that wrote it."


def _table(path: Path, marker: str) -> str:
    """A small table whose one cell is *marker*; its path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"name\tvalue\n{marker}\t1\n", encoding="utf-8")
    return str(path)


def _picture(path: Path, marker: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(SVG.format(marker), encoding="utf-8")
    return str(path)


def _linked(node_type: str, params: dict[str, Any] | None = None, **values: Any) -> dict[str, Any]:
    """What the engine hands a step of *node_type*: each name in *values* gets one link per listed value."""
    edges, outputs = [], {}
    for name, sent in values.items():
        for index, value in enumerate(sent):
            source = f"{name}_{index}"
            outputs[source] = {"out": value}
            edges.append({"from": {"node": source, "output": "out"}, "to": {"node": "step", "input": name}})
    node = {"id": "step", "type": node_type, "params": params or {}}
    resolved = resolve_inputs(shared_builtin_registry(), "step", node, {"step": edges}, outputs)
    return {**(params or {}), **resolved}


def _report(tmp_path: Path, *, workspace: Path | None = None, **inputs: Any) -> str:
    context = SimpleNamespace(node_dir=tmp_path / "report-step", workspace_dir=workspace or tmp_path)
    result = asyncio.run(builtin_node_class("html_report")().run(context=context, **{"title": "T", **inputs}))
    return Path(result["outputs"]["html_report"]).read_text(encoding="utf-8")


def _linked_report(tmp_path: Path, params: dict[str, Any] | None = None, **values: Any) -> str:
    return _report(tmp_path, **_linked("html_report", params, **values))


def _sections(report: str) -> list[tuple[str, str]]:
    """The heading and the body of every section, in the order of the report."""
    found = re.findall(r'<section id="section-\d+"[^>]*><h2>(.*?)</h2>(.*?)</section>', report, re.DOTALL)
    return [(html.unescape(name), body) for name, body in found]


def _contents(report: str) -> list[str]:
    return [html.unescape(name) for name in re.findall(r'<li><a href="#section-\d+">(.*?)</a></li>', report)]


# The report shows every link


def test_every_linked_table_and_picture_has_a_section_pictures_first(tmp_path: Path) -> None:
    tables = [_table(tmp_path / f"t{index}.tsv", f"all-links-{index}") for index in range(4)]
    images = [_picture(tmp_path / f"p{index}.svg", f"all-links-{index}") for index in range(2)]

    report = _linked_report(tmp_path, {"section_names": "P0,P1,T0,T1,T2,T3"}, tables=tables, images=images)

    sections = _sections(report)
    assert [name for name, _ in sections] == ["P0", "P1", "T0", "T1", "T2", "T3"]
    assert _contents(report) == ["P0", "P1", "T0", "T1", "T2", "T3"]
    for index in range(2):
        assert "data:image/svg+xml;base64," in sections[index][1]
        assert f"<figcaption>p{index}.svg</figcaption>" in sections[index][1]
    for index in range(4):
        assert f"<td>all-links-{index}</td>" in sections[2 + index][1]


def test_the_engine_and_the_check_both_know_the_report_gathers_its_links() -> None:
    registry = shared_builtin_registry()
    nodes = [{"id": "report", "type": "html_report", "params": {"title": "T"}}]
    edges = []
    for name in ("images", "tables"):
        for index in range(2):
            nodes.append({"id": f"{name}{index}", "type": "cwl_file_input", "params": {"path": f"{name}{index}.tsv"}})
            edges.append(
                {"from": {"node": f"{name}{index}", "output": "file"}, "to": {"node": "report", "input": name}}
            )
    workflow = {"nodes": nodes, "edges": edges}

    assert list_input_ports(registry, nodes[0]) == {"images", "tables"}
    assert WorkflowGraph.read(workflow, registry).list_input_names("report") == {"images", "tables"}
    checked = validate_workflow(workflow, registry)
    assert not [warning for warning in checked.warnings if "takes one value" in warning]


def test_one_link_hands_over_plain_text(tmp_path: Path) -> None:
    table = _table(tmp_path / "one.tsv", "one-link")

    inputs = _linked("html_report", tables=[table])

    assert inputs["tables"] == table
    sections = _sections(_report(tmp_path, **inputs))
    assert [name for name, _ in sections] == ["one"]
    assert (
        "<thead><tr><th>name</th><th>value</th></tr></thead><tbody><tr><td>one-link</td><td>1</td></tr></tbody>"
        in sections[0][1]
    )


def test_comma_separated_text_gives_a_section_per_file(tmp_path: Path) -> None:
    first = _table(tmp_path / "first.tsv", "typed-first")
    second = _table(tmp_path / "second.tsv", "typed-second")

    sections = _sections(_report(tmp_path, tables=f"{first}, {second},"))

    assert [name for name, _ in sections] == ["first", "second"]


@pytest.mark.parametrize("name", ["images", "tables"])
def test_a_missing_file_that_is_the_only_value_still_fails_the_step(tmp_path: Path, name: str) -> None:
    missing = str(tmp_path / "never-written.svg")

    with pytest.raises(FileNotFoundError, match="Report input file not found"):
        _linked_report(tmp_path, **{name: [missing]})
    with pytest.raises(FileNotFoundError, match="Report input file not found"):
        _report(tmp_path, **{name: missing})


def test_a_missing_file_in_typed_text_still_fails_the_step(tmp_path: Path) -> None:
    there = _table(tmp_path / "there.tsv", "typed-beside-missing")

    with pytest.raises(FileNotFoundError, match="Report input file not found"):
        _report(tmp_path, tables=f"{there},{tmp_path / 'never-written.tsv'}")


@pytest.mark.parametrize("nothing", ["", None, "  "])
def test_an_empty_output_has_no_section_and_uses_up_its_name(tmp_path: Path, nothing: Any) -> None:
    a = _table(tmp_path / "a.tsv", f"beside-empty-a-{nothing!r}")
    c = _table(tmp_path / "c.tsv", f"beside-empty-c-{nothing!r}")

    report = _linked_report(tmp_path, {"section_names": "NA,NB,NC"}, tables=[a, nothing, c])

    sections = _sections(report)
    assert [name for name, _ in sections] == ["NA", "NC"]
    assert "beside-empty-a" in sections[0][1]
    assert "beside-empty-c" in sections[1][1]
    assert _contents(report) == ["NA", "NC"]


def test_an_empty_picture_leaves_the_names_of_the_tables_in_place(tmp_path: Path) -> None:
    picture = _picture(tmp_path / "p.svg", "after-empty")
    table = _table(tmp_path / "t.tsv", "after-empty-picture")

    report = _linked_report(
        tmp_path, {"section_names": "none,picture,table"}, images=["", picture], tables=[table]
    )

    assert [name for name, _ in _sections(report)] == ["picture", "table"]


def test_links_that_are_all_empty_give_no_section(tmp_path: Path) -> None:
    assert _sections(_linked_report(tmp_path, tables=["", None], images=[""])) == []


# What the report cannot show


@pytest.mark.parametrize("name", ["images", "tables"])
def test_a_linked_folder_is_named_and_hides_nothing(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "quast & co"
    folder.mkdir()
    shown = _picture(tmp_path / "x.svg", "folder") if name == "images" else _table(tmp_path / "x.tsv", "by-folder")

    sections = _sections(_linked_report(tmp_path, **{name: [str(folder), shown]}))

    assert len(sections) == 2
    assert "quast &amp; co is a folder" in sections[0][1]
    assert OPEN_IT in sections[0][1]
    assert "<img" in sections[1][1] or "<td>by-folder</td>" in sections[1][1]


@pytest.mark.parametrize("name", ["images", "tables"])
def test_a_folder_as_the_only_link_is_named(tmp_path: Path, name: str) -> None:
    folder = tmp_path / "only"
    folder.mkdir()

    sections = _sections(_linked_report(tmp_path, **{name: [str(folder)]}))

    assert len(sections) == 1
    assert "only is a folder" in sections[0][1]


def test_files_that_are_no_table_are_named_beside_one_that_is(tmp_path: Path) -> None:
    page = tmp_path / "nanoplot.HTML"
    page.write_text("<html><body>page among tables</body></html>", encoding="utf-8")
    packed = tmp_path / "calls.vcf.gz"
    packed.write_bytes(gzip.compress(b"##vcf\n#CHROM\tPOS\n"))
    binary = tmp_path / "reads.bin"
    binary.write_bytes(b"BAM\x01\x00\x00")
    long_field = tmp_path / "long.tsv"
    long_field.write_text("name\tvalue\nx\t" + "A" * (csv.field_size_limit() + 1) + "\n", encoding="utf-8")
    table = _table(tmp_path / "t.tsv", "beside-odd-files")

    sections = _sections(
        _linked_report(tmp_path, tables=[str(page), str(packed), str(binary), str(long_field), table])
    )

    assert len(sections) == 5
    for (_, body), sentence in zip(
        sections,
        (
            "nanoplot.HTML is a web page",
            "calls.vcf.gz is a compressed or binary file",
            "reads.bin is a compressed or binary file",
            "long.tsv could not be read as a table",
        ),
        strict=False,
    ):
        assert sentence in body
        assert OPEN_IT in body
        assert "<table>" not in body
    assert "<td>beside-odd-files</td>" in sections[4][1]


def test_files_that_are_no_picture_are_named_beside_one_that_is(tmp_path: Path) -> None:
    page = tmp_path / "chart.html"
    page.write_text("<html><body>page among pictures</body></html>", encoding="utf-8")
    document = tmp_path / "plot.pdf"
    document.write_bytes(b"%PDF-1.4 among pictures")
    picture = _picture(tmp_path / "p.svg", "beside-odd-pictures")

    sections = _sections(_linked_report(tmp_path, images=[str(page), str(document), picture]))

    assert len(sections) == 3
    assert "chart.html is a web page" in sections[0][1]
    assert "plot.pdf is a PDF" in sections[1][1]
    assert all(OPEN_IT in body and "<img" not in body for _, body in sections[:2])
    assert "<img" in sections[2][1]


@pytest.mark.parametrize("name", ["images", "tables"])
def test_a_missing_file_among_several_is_named_and_the_others_are_shown(tmp_path: Path, name: str) -> None:
    write = _picture if name == "images" else _table
    suffix = "svg" if name == "images" else "tsv"
    first = write(tmp_path / f"first.{suffix}", f"around-missing-1-{name}")
    last = write(tmp_path / f"last.{suffix}", f"around-missing-2-{name}")
    missing = str(tmp_path / f"never-written.{suffix}")

    sections = _sections(_linked_report(tmp_path, {"section_names": "A,B,C"}, **{name: [first, missing, last]}))

    assert [heading for heading, _ in sections] == ["A", "B", "C"]
    assert (
        f"never-written.{suffix} is not there: the step before this one named it but did not write it."
        in sections[1][1]
    )
    assert str(tmp_path) not in sections[1][1]
    assert all("is not there" not in sections[index][1] for index in (0, 2))


def test_a_missing_file_with_a_comma_in_its_folder_uses_up_one_name(tmp_path: Path) -> None:
    table = _table(tmp_path / "t.tsv", "after-missing-comma")

    sections = _sections(
        _linked_report(
            tmp_path, {"section_names": "A,B"}, tables=[str(tmp_path / "Doe, J" / "never.tsv"), table]
        )
    )

    assert [name for name, _ in sections] == ["A", "B"]
    assert "never.tsv is not there" in sections[0][1]


def test_very_long_text_among_the_links_is_cut(tmp_path: Path) -> None:
    table = _table(tmp_path / "t.tsv", "beside-long-text")

    sections = _sections(_linked_report(tmp_path, tables=["x" * 50_000, table]))

    assert len(sections) == 2
    assert "is not there" in sections[0][1]
    assert len(sections[0][0]) + len(sections[0][1]) < 1_000


# Which file it is


def test_a_path_with_a_comma_in_a_folder_name_works(tmp_path: Path) -> None:
    comma = _table(tmp_path / "Doe, J" / "c.tsv", "comma-folder")
    other = _table(tmp_path / "o.tsv", "beside-comma-folder")

    assert ["c"] == [name for name, _ in _sections(_linked_report(tmp_path, tables=[comma]))]
    assert ["c", "o"] == [name for name, _ in _sections(_linked_report(tmp_path, tables=[comma, other]))]


def test_a_file_of_a_run_is_shown_with_the_folder_of_its_step(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    tables = [
        _table(workspace / "runs" / "r1" / "first" / "transpose_table" / "t.tsv", "step-folder-1"),
        _table(workspace / "runs" / "r0" / "second" / "transpose_table" / "t.tsv", "step-folder-2"),
        _table(tmp_path / "private folder" / "own.tsv", "own-table"),
        str(workspace / "runs" / "r1" / "third" / "transpose_table" / "t.tsv"),
    ]
    images = [
        _picture(workspace / "runs" / "r1" / "draw" / "bar_chart" / "bar_chart.svg", "step-folder-3"),
        _picture(workspace / "loose" / "own.svg", "own-picture"),
    ]

    report = _report(tmp_path, workspace=workspace, **_linked("html_report", tables=tables, images=images))

    bodies = [body for _, body in _sections(report)]
    assert "<figcaption>draw/bar_chart/bar_chart.svg</figcaption>" in bodies[0]
    assert "<figcaption>own.svg</figcaption>" in bodies[1]
    assert '<p class="report-meta">first/transpose_table/t.tsv</p>' in bodies[2]
    assert '<p class="report-meta">second/transpose_table/t.tsv</p>' in bodies[3]
    assert '<p class="report-meta">own.tsv</p>' in bodies[4]
    assert "third/transpose_table/t.tsv is not there" in bodies[5]
    for private in ("private folder", "loose", tmp_path.name):
        assert private not in report


# The validator and the counter keep one value


def _validate(tmp_path: Path, **inputs: Any) -> tuple[Any, ...]:
    context = SimpleNamespace(node_dir=tmp_path / "validate-step", workspace_dir=tmp_path)
    return asyncio.run(builtin_node_class("data_validator")().run(context=context, **inputs))


def test_the_validator_takes_the_one_link_that_has_a_value(tmp_path: Path) -> None:
    reads = tmp_path / "reads.fastq"
    reads.write_text("@one-of-two\nACGT\n+\nIIII\n", encoding="utf-8")
    edges = [
        {"from": {"node": source, "output": "out"}, "to": {"node": "check", "input": "input"}}
        for source in ("ran", "did_not_run")
    ]
    node = {"id": "check", "type": "data_validator", "params": {}}

    inputs = resolve_inputs(shared_builtin_registry(), "check", node, {"check": edges}, {"ran": {"out": str(reads)}})

    assert inputs["input"] == str(reads)
    passthrough, passed, _, _, validated_fastq = _validate(tmp_path, **inputs)
    assert passthrough == str(reads)
    assert passed is True
    assert validated_fastq == str(reads)


def test_files_joined_by_a_merge_node_are_all_validated(tmp_path: Path) -> None:
    good, also_good, broken = (tmp_path / name for name in ("a.fasta", "b.fasta", "c.fasta"))
    good.write_text(">a\nACGT\n", encoding="utf-8")
    also_good.write_text(">b\nGGCC\n", encoding="utf-8")
    broken.write_text("no header here\n", encoding="utf-8")

    def merged(*files: Path) -> Any:
        links = {f"input_{index}": str(path) for index, path in enumerate(files)}
        return asyncio.run(builtin_node_class("merge")().run(num_inputs=len(files), **links))["outputs"]["merged"]

    _, passed, report, _, _ = _validate(tmp_path, input=merged(good, also_good))
    assert passed is True
    assert json.loads(report)["checks"]["file_count"] == 2
    with pytest.raises(RuntimeError, match="c.fasta"):
        _validate(tmp_path, input=merged(good, broken))


def test_the_seed_counter_of_the_shipped_template_uses_the_seed_not_the_round() -> None:
    template = json.loads((REPO_ROOT / "templates" / "robust_designer.json").read_text(encoding="utf-8"))
    inner = next(node for node in template["nodes"] if node["id"] == "e2")["params"]["workflow"]
    counter = next(node for node in inner["nodes"] if node["id"] == "b1_seed_acc")
    links = [edge for edge in inner["edges"] if edge["to"] == {"node": "b1_seed_acc", "input": "operand"}]
    assert {edge["from"]["node"] for edge in links} == {"b1_wl", "b1_x_seed"}

    inputs = resolve_inputs(
        shared_builtin_registry(),
        "b1_seed_acc",
        counter,
        {"b1_seed_acc": links},
        {"b1_wl": {"iteration": 3}, "b1_x_seed": {"text": "4711"}},
    )

    assert inputs["operand"] == "4711"
