"""A report is made from the results that did arrive, and says which are missing.

A step before it is muted, was skipped because of a muted step, or stands on a
branch that was not taken: HTML Report, PDF Report, QC Dashboard and MultiQC
run all the same, on what the other links brought. Each missing result is
named by the title of its step, in the report, in its log and in the record of
the run, and keeps its place, so that no section carries the name of another.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.builtin.qc_family.multiqc import MultiQCNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.ui_nodes import CONTROL_FLOW_FLAGS, bypass_ports

SEEN: list[dict[str, Any]] = []


class Table:
    """Writes a table that names the step."""

    DISPLAY_NAME = "Count table"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("table",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"value": ("ANY", {}), "word": ("STRING", {"default": ""})}, "hidden": {}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: Path) -> list[Path]:
        return [Path(output_dir) / "made.tsv"]

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        path = Path(context.node_dir) / "made.tsv"
        path.write_text(f"step\nmade by {context.node_id}\n", encoding="utf-8")
        return {"outputs": {"table": str(path)}}


class Tables(Table):
    """Hands on a list of two tables."""

    RETURN_TYPES = ("FILE_LIST",)

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        paths = [Path(context.node_dir) / name for name in ("one.tsv", "two.tsv")]
        for path in paths:
            path.write_text(f"step\nmade by {context.node_id}\n", encoding="utf-8")
        return {"outputs": {"table": [str(path) for path in paths]}}


class MakesNothing(Table):
    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {}}


class Words(Table):
    DISPLAY_NAME = "Summary"
    RETURN_TYPES = ("STRING",)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: Path) -> dict[str, Any]:
        return {"table": inputs.get("word")}

    async def run(self, context: Any, word: str = "", **_: Any) -> dict[str, Any]:
        return {"outputs": {"table": word}}


class NoMultiQC(MultiQCNode):
    """MultiQC up to its command."""

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        context = kwargs.pop("context")
        SEEN.append({"reports": kwargs.get("reports"), "title": kwargs.get("title")})
        report = Path(context.node_dir) / "multiqc_report.html"
        report.write_text("page", encoding="utf-8")
        return {"outputs": {"report": str(report), "data_dir": str(context.node_dir)}}


class Registry:
    STUBS: dict[str, type] = {
        "table": Table, "tables": Tables, "nothing": MakesNothing, "words": Words, "multiqc": NoMultiQC
    }

    def __init__(self) -> None:
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self.STUBS.get(node_type) or self._real.get(node_type)


REGISTRY = Registry()


@pytest.fixture(autouse=True)
def _nothing_seen() -> None:
    SEEN.clear()


def _node(node_id: str, node_type: str, title: str = "", *flags: str, **params: Any) -> dict[str, Any]:
    ui = {**({"title": title} if title else {}), **dict.fromkeys(flags, True)}
    if node_type in ("table", "tables"):
        # Two steps with the same values share one stored result.
        params = {"word": node_id, **params}
    return {"id": node_id, "type": node_type, "position": [0, 0], "params": params, "ui": ui}


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {
        "id": f"{source}.{output}-{target}.{port}",
        "from": {"node": source, "output": output},
        "to": {"node": target, "input": port},
    }


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=REGISTRY)


async def _run(tmp_path: Path, workflow: dict[str, Any], run_id: str = "run") -> tuple[dict[str, Any], list[str]]:
    logged: list[str] = []
    result = await _executor(tmp_path).execute(
        run_id, workflow, emit=lambda event, data: logged.append(str(data.get("message"))) if event == "log" else None
    )
    assert result["status"] == "completed", result.get("error")
    return result, logged


def ten_results(report: dict[str, Any], port: str = "tables") -> dict[str, Any]:
    """Ten tables, each named by its number, into one input of *report*."""
    tables = [_node(f"t{number}", "table", f"Sample {number}") for number in range(10)]
    return {"nodes": [*tables, report], "edges": [_edge(node["id"], "table", report["id"], port) for node in tables]}


def _set(workflow: dict[str, Any], node_id: str, **ui: Any) -> dict[str, Any]:
    next(node for node in workflow["nodes"] if node["id"] == node_id)["ui"].update(ui)
    return workflow


def html_report(**params: Any) -> dict[str, Any]:
    return _node("report", "html_report", "", section_names=",".join(f"N{number}" for number in range(10)), **params)


def _sections(result: dict[str, Any], node_id: str = "report") -> dict[str, str]:
    """The sections of an HTML report by their heading."""
    page = Path(result["node_results"][node_id]["outputs"]["html_report"]).read_text(encoding="utf-8")
    return dict(re.findall(r'<section id="section-\d+".*?<h2>(.*?)</h2>(.*?)</section>', page, re.DOTALL))


def _items(section: str) -> list[str]:
    return re.findall(r"<li>(.*?)</li>", section)


def _made_by(sections: dict[str, str]) -> dict[str, str]:
    return {name: made[0] for name, body in sections.items() if (made := re.findall(r"made by (\w+)", body))}


NOTE = "Made without the result of '{}' ({}) for input '{}': {}."


# ---------------------------------------------------------------------------
# One of ten is muted
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_an_html_report_is_made_from_nine_and_names_the_tenth(tmp_path: Path) -> None:
    result, logged = await _run(tmp_path, _set(ten_results(html_report()), "t3", muted=True))

    sections = _sections(result)
    assert next(iter(sections)) == "Missing results"
    assert _items(sections["Missing results"]) == ["Sample 3: muted"]
    # The names keep their places: none of the nine carries the name of the tenth.
    assert _made_by(sections) == {f"N{number}": f"t{number}" for number in range(10) if number != 3}
    note = NOTE.format("t3", "Sample 3", "tables", "muted")
    assert note in logged
    assert {"node_id": "report", "message": note} in result["metadata"]["links_without_a_value"]


@pytest.mark.asyncio
async def test_unmuting_gives_the_complete_report_and_no_stored_one_is_taken_for_the_other(tmp_path: Path) -> None:
    whole = ten_results(html_report())
    gap = _set(ten_results(html_report()), "t3", muted=True)

    # A key settles with the second run, whose tables come from the store.
    await _run(tmp_path, gap, "zero")
    first, _ = await _run(tmp_path, gap, "one")
    complete, _ = await _run(tmp_path, whole, "two")
    assert "Missing results" not in _sections(complete)
    assert len(_made_by(_sections(complete))) == 10
    again, logged = await _run(tmp_path, gap, "three")
    assert again["node_results"]["report"]["status"] == "cached"
    assert _sections(again) == _sections(first)
    # A stored report does not take the message away.
    assert NOTE.format("t3", "Sample 3", "tables", "muted") in logged

    renamed, _ = await _run(tmp_path, _set(gap, "t3", title="Control"), "four")
    assert _items(_sections(renamed)["Missing results"]) == ["Control: muted"]


@pytest.mark.asyncio
async def test_a_pdf_report_says_the_same(tmp_path: Path) -> None:
    report = _node("report", "pdf_report", section_names=",".join(f"N{number}" for number in range(10)))
    result, _ = await _run(tmp_path, _set(ten_results(report), "t3", muted=True))

    page = Path(result["node_results"]["report"]["outputs"]["pdf_report"]).read_bytes().decode("latin-1")
    lines = re.findall(r"\((.*)\) Tj", page)
    assert lines[lines.index("Missing results") + 1] == "Sample 3: muted"
    assert "N3" not in lines
    for number in (0, 2, 4, 9):
        assert lines[lines.index(f"N{number}") + 1 :][:2] == ["step", f"made by t{number}"]


@pytest.mark.asyncio
async def test_multiqc_runs_on_nine_and_the_run_names_the_tenth(tmp_path: Path) -> None:
    result, logged = await _run(tmp_path, _set(ten_results(_node("report", "multiqc"), "reports"), "t3", muted=True))

    assert [Path(path).parent.name for path in SEEN[0]["reports"]] == [f"t{n}" for n in range(10) if n != 3]
    note = NOTE.format("t3", "Sample 3", "reports", "muted")
    assert note in logged
    assert {"node_id": "report", "message": note} in result["metadata"]["links_without_a_value"]


@pytest.mark.asyncio
async def test_a_qc_dashboard_is_made_without_one_of_its_inputs(tmp_path: Path) -> None:
    stats = tmp_path / "metrics.json"
    stats.write_text('{"total_variants": 7}', encoding="utf-8")
    workflow = {
        "nodes": [
            _node("depth", "table", "Coverage", "muted"),
            _node("path", "words", word=str(stats)),
            _node("report", "qc_dashboard"),
        ],
        "edges": [_edge("depth", "table", "report", "coverage_stats"), _edge("path", "table", "report", "variant_stats")],
    }

    result, _ = await _run(tmp_path, workflow)

    page = Path(result["node_results"]["report"]["outputs"]["qc_dashboard"]).read_text(encoding="utf-8")
    assert "<h2>Missing results</h2><ul><li>Coverage: muted</li></ul>" in page
    assert '<div class="metric-value">7</div>' in page


# ---------------------------------------------------------------------------
# Why a result is missing
# ---------------------------------------------------------------------------


def _with_one_more(*nodes: dict[str, Any], edges: tuple[dict[str, Any], ...]) -> dict[str, Any]:
    """A report with the table of ``live`` and what *edges* bring."""
    return {
        "nodes": [_node("live", "table", "Alive"), *nodes, _node("report", "html_report")],
        "edges": [*edges, _edge("live", "table", "report", "tables")],
    }


GAPS: dict[str, tuple[dict[str, Any], list[str]]] = {
    "skipped behind a muted step": (
        _with_one_more(
            _node("raw", "table", "Raw reads", "muted"),
            _node("trim", "table", "Trimmed"),
            edges=(_edge("raw", "table", "trim", "value"), _edge("trim", "table", "report", "tables")),
        ),
        ["Trimmed: skipped, because &quot;Raw reads&quot; before it is muted"],
    ),
    "a bypassed step that passes nothing on": (
        _with_one_more(
            _node("only", "table", "Starts here", "bypassed"),
            edges=(_edge("only", "table", "report", "tables"),),
        ),
        ["Starts here: bypassed, and it passes nothing on here"],
    ),
    "on a branch that was not taken": (
        _with_one_more(
            _node("choose", "if_condition", "Is it paired?", value="", condition_mode="not_empty"),
            _node("pairs", "table", "Merge pairs"),
            edges=(_edge("choose", "true", "pairs", "value"), _edge("pairs", "table", "report", "tables")),
        ),
        ["Merge pairs: on a branch that was not taken"],
    ),
    "behind a reroute": (
        _with_one_more(
            _node("off", "table", "Off", "muted"),
            _node("dot", "reroute"),
            edges=(_edge("off", "table", "dot", "input"), _edge("dot", "output", "report", "tables")),
        ),
        ["Off: muted"],
    ),
    "two of one name": (
        _with_one_more(
            _node("a", "table", "", "muted"),
            _node("b", "table", "", "muted"),
            edges=(_edge("a", "table", "report", "tables"), _edge("b", "table", "report", "images")),
        ),
        ["Count table (a): muted", "Count table (b): muted"],
    ),
    "a muted step inside a subgraph": (
        _with_one_more(
            _node(
                "group", "subgraph", "Counting",
                workflow={"nodes": [_node("in", "table", "", "muted")], "edges": []},
                input_ports=[],
                output_ports=[{"name": "out", "inner_node_id": "in", "inner_slot": "table"}],
            ),
            edges=(_edge("group", "out", "report", "tables"),),
        ),
        ["Counting: a step inside it is muted or bypassed"],
    ),
    "a step inside a try branch": (
        _with_one_more(
            _node("guard", "try_catch", "Careful", retry_delay=0, max_retries=0),
            _node("step", "table", "Risky"),
            edges=(
                _edge("guard", "try", "step", "value"),
                _edge("step", "table", "guard", "_try_result"),
                _edge("step", "table", "report", "tables"),
            ),
        ),
        ["Risky: it runs inside &quot;Careful&quot;, and can only be read there"],
    ),
    "a loop whose steps are muted": (
        _with_one_more(
            _node("loop", "foreach", "Each sample", items=["a"]),
            _node("step", "table", "Per sample", "muted"),
            edges=(
                _edge("loop", "iteration", "step", "value"),
                _edge("step", "table", "loop", "body_result"),
                _edge("loop", "results", "report", "tables"),
            ),
        ),
        ["Each sample: skipped, because &quot;Per sample&quot; before it is muted"],
    ),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("gap", GAPS)
async def test_the_report_says_why_a_result_is_missing(tmp_path: Path, gap: str) -> None:
    workflow, lines = GAPS[gap]

    result, _ = await _run(tmp_path, workflow)

    sections = _sections(result)
    assert _items(sections["Missing results"]) == lines
    assert set(_made_by(sections).values()) == {"live"}


@pytest.mark.asyncio
@pytest.mark.parametrize("gap", [name for name in GAPS if name != "on a branch that was not taken"])
async def test_the_dry_run_plans_the_same_report(tmp_path: Path, gap: str) -> None:
    """Which branch is taken is known only in the run."""
    workflow, _lines = GAPS[gap]
    result, _ = await _run(tmp_path, workflow)
    plan = await _executor(tmp_path).dry_run("plan", workflow)

    (entry,) = [entry for entry in plan["nodes"] if entry["node_id"] == "report"]
    noted = [note["message"] for note in result["metadata"]["links_without_a_value"] if note["node_id"] == "report"]
    assert entry["missing_results"] == noted


# ---------------------------------------------------------------------------
# Where the report stands
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_inside_a_subgraph(tmp_path: Path) -> None:
    inner = _set(ten_results(html_report()), "t3", muted=True)
    workflow = {
        "nodes": [
            _node(
                "group", "subgraph", workflow=inner, input_ports=[],
                output_ports=[{"name": "page", "inner_node_id": "report", "inner_slot": "html_report"}],
            )
        ],
        "edges": [],
    }

    result, _ = await _run(tmp_path, workflow)

    page = result["node_results"]["group"]["outputs"]["page"]
    sections = _sections({"node_results": {"report": {"outputs": {"html_report": page}}}})
    assert _items(sections["Missing results"]) == ["Sample 3: muted"]
    assert _made_by(sections) == {f"N{number}": f"t{number}" for number in range(10) if number != 3}
    noted = [note for note in result["metadata"]["subgraph_notes"] if note.get("missing")]
    assert [note["message"] for note in noted] == [NOTE.format("t3", "Sample 3", "tables", "muted")]


@pytest.mark.asyncio
async def test_inside_the_body_of_a_loop(tmp_path: Path) -> None:
    """Also where the muted step stands outside the loop."""
    inner = _set(ten_results(html_report()), "t3", muted=True)
    workflow = {
        "nodes": [_node("loop", "foreach", items=["a", "b"]), *inner["nodes"]],
        "edges": [
            _edge("loop", "iteration", "t1", "value"),
            _edge("report", "html_report", "loop", "body_result"),
            *inner["edges"],
        ],
    }

    result, _ = await _run(tmp_path, workflow)

    pages = result["node_results"]["loop"]["outputs"]["results"]
    assert len(pages) == 2
    for page in pages:
        sections = _sections({"node_results": {"report": {"outputs": {"html_report": page}}}})
        assert _items(sections["Missing results"]) == ["Sample 3: muted"]
        assert _made_by(sections)["N1"] == "t1" and _made_by(sections)["N4"] == "t4"
    noted = [note["message"] for note in result["metadata"]["links_without_a_value"]]
    assert noted == [NOTE.format("t3", "Sample 3", "tables", "muted")]


# ---------------------------------------------------------------------------
# Names, settings and what is still skipped
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_missing_picture_does_not_move_the_names_of_the_tables(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("plot", "table", "Plot", "muted"),
            _node("t", "table", "Counts"),
            _node("report", "html_report", section_names="Picture,Counts"),
        ],
        "edges": [_edge("plot", "table", "report", "images"), _edge("t", "table", "report", "tables")],
    }

    result, _ = await _run(tmp_path, workflow)

    assert _made_by(_sections(result)) == {"Counts": "t"}


@pytest.mark.asyncio
async def test_behind_a_missing_list_a_section_has_the_name_of_its_file(tmp_path: Path) -> None:
    """Nobody knows how many files the muted step would have handed on."""
    workflow = {
        "nodes": [
            _node("t0", "table"),
            _node("many", "tables", "Many", "muted"),
            _node("t1", "table"),
            _node("report", "html_report", section_names="First,Second,Third,Fourth"),
        ],
        "edges": [_edge(node_id, "table", "report", "tables") for node_id in ("t0", "many", "t1")],
    }

    result, _ = await _run(tmp_path, workflow)

    assert _made_by(_sections(result)) == {"First": "t0", "made": "t1"}


@pytest.mark.asyncio
async def test_a_step_that_ran_and_made_nothing_keeps_its_place_too(tmp_path: Path) -> None:
    """The run's log says it as before; it is no result that a mute or a branch kept back."""
    workflow = ten_results(html_report())
    workflow["nodes"][3] = _node("t3", "nothing", "Sample 3")

    result, logged = await _run(tmp_path, workflow)

    sections = _sections(result)
    assert "Missing results" not in sections
    assert _made_by(sections) == {f"N{number}": f"t{number}" for number in range(10) if number != 3}
    assert any("The list in input 'tables' is not complete" in message for message in logged)


@pytest.mark.asyncio
async def test_a_report_in_a_loop_goes_without_the_loop_beside_it_that_is_muted(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("off", "foreach", "Regions", "muted", items=["r"]),
            _node("far", "table", "Per region"),
            _node("on", "foreach", "Samples", items=["a"]),
            _node("near", "table", "Per sample"),
            _node("report", "html_report"),
        ],
        "edges": [
            _edge("off", "iteration", "far", "value"),
            _edge("on", "iteration", "near", "value"),
            _edge("far", "table", "report", "tables"),
            _edge("near", "table", "report", "tables"),
        ],
    }

    for number, nodes in enumerate((workflow["nodes"], workflow["nodes"][::-1])):
        result, _ = await _run(tmp_path, {**workflow, "nodes": nodes}, f"run{number}")
        (page,) = result["node_results"]["on"]["outputs"]["results"]
        sections = _sections({"node_results": {"report": {"outputs": {"html_report": page}}}})
        assert _items(sections["Missing results"]) == ["Per region: it runs inside &quot;Regions&quot;, which is muted"]
        assert set(_made_by(sections).values()) == {"near"}


@pytest.mark.asyncio
async def test_a_linked_title_or_text_falls_back_to_the_field_and_is_named(tmp_path: Path) -> None:
    workflow = _with_one_more(
        _node("name", "words", "Name of the study", "muted", word="linked"),
        _node("text", "words", "Written summary", "muted", word="linked"),
        edges=(_edge("name", "table", "report", "title"), _edge("text", "table", "report", "text_sections")),
    )
    workflow["nodes"][-1]["params"].update(title="Typed title", text_sections="# Typed\nTyped text")

    result, _ = await _run(tmp_path, workflow)

    page = Path(result["node_results"]["report"]["outputs"]["html_report"]).read_text(encoding="utf-8")
    assert "<h1>Typed title</h1>" in page and "Typed text" in page
    assert _items(_sections(result)["Missing results"]) == ["Name of the study: muted", "Written summary: muted"]


@pytest.mark.asyncio
async def test_a_path_typed_below_the_link_does_not_stand_in_for_the_result(tmp_path: Path) -> None:
    typed = tmp_path / "typed.tsv"
    typed.write_text("step\nmade by hand\n", encoding="utf-8")
    workflow = {
        "nodes": [
            _node("off", "table", "Off", "muted"),
            _node("live", "table"),
            _node("report", "pdf_report", images="", tables=str(typed)),
        ],
        "edges": [_edge("off", "table", "report", "tables"), _edge("live", "table", "report", "images")],
    }

    result, _ = await _run(tmp_path, workflow)

    assert b"made by hand" not in Path(result["node_results"]["report"]["outputs"]["pdf_report"]).read_bytes()


@pytest.mark.asyncio
@pytest.mark.parametrize("report", ["html_report", "pdf_report", "qc_dashboard", "multiqc"])
async def test_a_report_whose_only_result_is_muted_is_skipped_with_its_reason(tmp_path: Path, report: str) -> None:
    port = {"qc_dashboard": "coverage_stats", "multiqc": "reports"}.get(report, "tables")
    workflow = {
        "nodes": [_node("off", "table", "Off", "muted"), _node("report", report)],
        "edges": [_edge("off", "table", "report", port)],
    }

    result, _ = await _run(tmp_path, workflow)

    assert result["node_results"]["report"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "off", "source_output": "table"},
    }
    assert result["metadata"]["warnings"][0]["skipped_nodes"] == ["report"]


@pytest.mark.asyncio
async def test_any_other_step_is_skipped_as_before(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("off", "table", "Off", "muted"),
            _node("live", "table"),
            _node("next", "table"),
        ],
        "edges": [_edge("off", "table", "next", "value"), _edge("live", "table", "next", "word")],
    }

    result, _ = await _run(tmp_path, workflow)

    assert result["node_results"]["next"]["status"] == "skipped"


@pytest.mark.parametrize("report", ["html_report", "pdf_report", "qc_dashboard", "multiqc"])
def test_a_bypassed_report_passes_on_what_it_did_before(report: str) -> None:
    """A report is no control node: that one would pass nothing on."""
    node_class = REGISTRY.get(report)
    assert not any(getattr(node_class, flag, False) for flag in CONTROL_FLOW_FLAGS)
    ports = bypass_ports(_node("report", report), node_class, node_class.INPUT_TYPES())
    assert not ports.control_flow
