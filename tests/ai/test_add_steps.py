"""The assistant adds the steps of a workflow with their settings and links in one call, or nothing at all."""
from __future__ import annotations

import copy
import json
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai.assistant import TOOL_RESULT_MAX_BYTES, chat_with_tools
from bionodulo.ai.placing import Box
from bionodulo.ai.tools import ToolContext, aexecute_tool, execute_tool, tool_available, tool_result_for_model
from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.node_size import NODE_WIDTH, estimate_node_height, node_meta
from tests.support.builtin_registry import shared_builtin_registry

READS = ["data/sampleA_R1.fastq.gz", "data/sampleA_R2.fastq.gz"]
STEPS = [
    {"name": "reads", "type": "input_fastq", "params": {"reads": READS}},
    {"name": "trim", "type": "fastp", "params": {"length_required": 50}},
    {"name": "check", "type": "fastqc", "params": {"threads": 8}},
    {"name": "report", "type": "multiqc"},
    {"name": "view", "type": "html_preview"},
]


def _link(source: str, output: str, target: str, port: str) -> dict[str, str]:
    return {"from_node": source, "from_output": output, "to_node": target, "to_input": port}


LINKS = [
    _link("reads", "reads", "trim", "reads"),
    _link("trim", "trimmed_reads", "check", "reads"),
    _link("check", "report_dir", "report", "reports"),
    _link("trim", "report", "report", "reports"),
    _link("report", "report", "view", "file"),
]


def _ctx(nodes: list[dict[str, Any]] | None = None, edges: list[dict[str, Any]] | None = None) -> ToolContext:
    workflow = {"id": "wf", "nodes": nodes or [], "edges": edges or []}
    return ToolContext(workflow=workflow, workflow_id="wf", registry=shared_builtin_registry())


def _add(ctx: ToolContext, steps: Any, links: Any = None) -> dict[str, Any]:
    return execute_tool("add_steps", {"steps": steps, "links": links}, ctx)


def _ids(answer: dict[str, Any]) -> dict[str, str]:
    assert answer["status"] == "ok", answer
    return {step["name"]: step["id"] for step in answer["result"]["added_steps"]}


def _mistakes(ctx: ToolContext, steps: Any, links: Any = None) -> list[str]:
    """What the call complains of, after a look that it changed nothing."""
    before = copy.deepcopy(ctx.workflow)
    answer = _add(ctx, steps, links)
    assert answer["status"] == "error", answer
    assert ctx.workflow == before
    return answer["result"]["mistakes"]


def _wired(workflow: dict[str, Any], names: dict[str, str]) -> list[tuple[str, str, str, str]]:
    """The links of a workflow in order, each node by its name."""
    name_of = {node_id: name for name, node_id in names.items()}
    return [(name_of[edge["from"]["node"]], edge["from"]["output"], name_of[edge["to"]["node"]], edge["to"]["input"])
            for edge in workflow["edges"]]


def _boxes(workflow: dict[str, Any]) -> dict[str, Box]:
    """Where the canvas draws each step, by its own estimate."""
    graph = WorkflowGraph.read(workflow)
    boxes = {}
    for node in workflow["nodes"]:
        linked = frozenset(str(link.ref.target_port) for link in graph.incoming.get(node["id"], ()))
        meta = node_meta(shared_builtin_registry().object_info(node["type"]))
        boxes[node["id"]] = Box(*node["position"], NODE_WIDTH, estimate_node_height(node, meta, linked))
    return boxes


def _touching(workflow: dict[str, Any]) -> list[tuple[str, str]]:
    boxes = list(_boxes(workflow).items())
    return [
        (one, other) for index, (one, a) in enumerate(boxes) for other, b in boxes[index + 1:]
        if a.x < b.right + 20 and b.x < a.right + 20 and a.y < b.bottom + 20 and b.y < a.bottom + 20
    ]


def _links_back(workflow: dict[str, Any]) -> list[tuple[str, str]]:
    """The links that do not lead to the right."""
    boxes = _boxes(workflow)
    return [(edge["from"]["node"], edge["to"]["node"]) for edge in workflow["edges"]
            if boxes[edge["from"]["node"]].right >= boxes[edge["to"]["node"]].x]


# ---------------------------------------------------------------------------
# All of it
# ---------------------------------------------------------------------------


def test_a_whole_workflow_in_one_call_validates() -> None:
    ctx = _ctx()
    ids = _ids(_add(ctx, STEPS, LINKS))

    nodes = {node["id"]: node for node in ctx.workflow["nodes"]}
    assert set(ids) == {step["name"] for step in STEPS}
    assert {ids[step["name"]]: step["type"] for step in STEPS} == {node_id: node["type"] for node_id, node in nodes.items()}
    assert len(set(ids.values())) == len(STEPS) and not set(ids) & set(ids.values())
    assert _wired(ctx.workflow, ids) == [tuple(link.values()) for link in LINKS]
    assert nodes[ids["reads"]]["params"]["reads"] == READS
    # What is not given keeps its default, as with add_node.
    assert nodes[ids["trim"]]["params"]["length_required"] == 50
    assert nodes[ids["check"]]["params"]["threads"] == 8 and "kmers" in nodes[ids["check"]]["params"]
    checked = execute_tool("validate_workflow", {}, ctx)["result"]
    assert checked["valid"], checked["errors"]
    assert [text for text in checked["warnings"] if "has no semantic contract" not in text] == []


def test_it_builds_what_add_node_and_add_edge_build() -> None:
    together, one_by_one = _ctx(), _ctx()
    _ids(_add(together, STEPS, LINKS))
    ids = {step["name"]: execute_tool("add_node", {"node_type": step["type"], "params": step.get("params")}, one_by_one)
           ["result"]["added_node"]["id"] for step in STEPS}
    for link in LINKS:
        ends = {**link, "from_node": ids[link["from_node"]], "to_node": ids[link["to_node"]]}
        assert execute_tool("add_edge", ends, one_by_one)["status"] == "ok"

    def without_ids(workflow: dict[str, Any]) -> Any:
        place = {node["id"]: index for index, node in enumerate(workflow["nodes"])}
        return (
            [{key: value for key, value in node.items() if key not in {"id", "position"}} for node in workflow["nodes"]],
            [(place[edge["from"]["node"]], edge["from"]["output"], place[edge["to"]["node"]], edge["to"]["input"])
             for edge in workflow["edges"]],
        )

    assert without_ids(together.workflow) == without_ids(one_by_one.workflow)


def test_links_reach_the_steps_that_are_there() -> None:
    ctx = _ctx()
    first = _ids(_add(ctx, STEPS[:2], LINKS[:1]))
    before = copy.deepcopy(ctx.workflow["nodes"])
    second = _ids(_add(ctx, STEPS[2:4], [
        _link(first["trim"], "trimmed_reads", "check", "reads"), _link("check", "report_dir", "report", "reports"),
    ]))
    assert ctx.workflow["nodes"][:2] == before
    assert _wired(ctx.workflow, {**first, **second}) == [tuple(link.values()) for link in LINKS[:3]]
    # Only links, between what is there.
    assert _add(ctx, [], [_link(first["trim"], "report", second["report"], "reports")])["result"]["added_links"] == 1


def test_the_model_reads_the_ids_and_not_the_whole_draft() -> None:
    ctx = _ctx()
    answer = _add(ctx, STEPS, LINKS)
    assert answer["result"]["workflow"] == ctx.workflow
    read = tool_result_for_model("add_steps", answer, ctx)
    assert read["result"] == {key: value for key, value in answer["result"].items() if key != "workflow"}
    assert len(json.dumps(read)) < 600


def test_a_mask_the_model_copies_is_told_by_the_name_of_the_step() -> None:
    ctx = _ctx()
    answer = _add(ctx, [{"name": "ask", "type": "http_request", "params": {"url": "https://example.org", "bearer_token": "***"}}])
    assert "'bearer_token' of node 'ask' has no value" in answer["result"]["warning"]


@pytest.mark.parametrize("as_text", [False, True])
def test_other_ways_to_write_the_call_are_read(as_text: bool) -> None:
    """A list as text, the names add_node has, and links as the workflow file writes them."""
    steps = [{"name": "reads", "node_type": "input_fastq"}, {"name": "trim", "type": "fastp", "params": None}]
    links = [{"from": {"node": "reads", "output": "reads"}, "to": {"node": "trim", "input": "reads"}}]
    ctx = _ctx()
    ids = _ids(_add(ctx, json.dumps(steps) if as_text else steps, json.dumps(links) if as_text else links))
    assert _wired(ctx.workflow, ids) == [("reads", "reads", "trim", "reads")]


def test_the_shared_editor_has_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    assert tool_available("add_steps", _ctx())
    assert not tool_available("run_workflow", _ctx())


# ---------------------------------------------------------------------------
# Or nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("change", "says"), [
    (("trim", {"type": "fastpp"}), ["Step 2 (trim)", "'fastpp' not found", "fastp"]),
    (("trim", {"type": "adapter trimming"}), ["'adapter trimming' not found", "trim_galore"]),
    (("trim", {"type": None}), ["Step 2 (trim)", "not found"]),
    (("trim", {"params": {"min_length": 50}}), ["Step 2 (trim)", "no setting 'min_length'", "length_required"]),
    (("reads", {"params": {"files": READS}}), ["Step 1 (reads)", "no setting 'files'", "reads"]),
    (("trim", {"params": [1]}), ["Step 2 (trim)", "params are not an object"]),
    (("trim", {"settings": {}}), ["Step 2 (trim)", "no field 'settings'", "name, type and params"]),
])
def test_a_mistake_in_a_step_says_what_would_be_right(change: tuple[str, dict[str, Any]], says: list[str]) -> None:
    name, other = change
    steps = [{**step, **other} if step["name"] == name else step for step in STEPS]
    told = _mistakes(_ctx(), steps, LINKS)
    # The links of that step are not counted as mistakes of their own.
    assert len(told) == 1, told
    assert all(text in told[0] for text in says), told[0]


@pytest.mark.parametrize(("link", "says"), [
    (_link("trim", "trimmed", "check", "contaminants"), ["Output 'trimmed' is not valid for node 'trim'", "trimmed_reads (FASTQ_LIST)"]),
    (_link("trim", "trimmed_reads", "check", "fastq"), ["Input 'fastq' is not valid for node 'check'", "reads (FASTQ_LIST)"]),
    (_link("trimming", "trimmed_reads", "view", "file"), ["Source node 'trimming' not found", "trim"]),
    (_link("trim", "json_report", "viewer", "file"), ["Target node 'viewer' not found", "view"]),
    (_link("trim", "report", "view", "file"), ["Input 'file' on node 'view' is already connected"]),
    (_link("report", "report", "view", "file"), ["already exists"]),
    ({"from_node": "trim", "to_node": "check", "to_input": "adapters"}, ["does not say which output of node 'trim'", "trimmed_reads"]),
    ({"from_node": "trim"}, ["does not say which node it goes to"]),
    ("trim -> check", ["is not an object"]),
])
def test_a_mistake_in_a_link_says_what_would_be_right(link: Any, says: list[str]) -> None:
    told = _mistakes(_ctx(), STEPS, [*LINKS, link])
    assert len(told) == 1, told
    assert told[0].startswith("Link 6")
    assert all(text in told[0] for text in says), told[0]


def test_data_that_does_not_fit_is_refused_with_what_fits() -> None:
    told = _mistakes(_ctx(), STEPS[:3], [LINKS[0], _link("trim", "report", "check", "reads")])
    assert told == [
        "Link 2: Output 'report' of 'trim' brings HTML_REPORT, but input 'reads' of 'check' takes FASTQ_LIST. "
        "This fits: output 'trimmed_reads' of 'trim'"
    ]
    steps = [{"name": "tree", "type": "input_gff"}, {"name": "sort", "type": "samtools_sort"}]
    told = _mistakes(_ctx(), steps, [_link("tree", "annotation", "sort", "alignment")])
    assert "No other output or input fits: link a step that makes BAM or SAM" in told[0]


def test_a_circle_is_refused() -> None:
    steps = [{"name": name, "type": "samtools_sort"} for name in ("one", "two")]
    told = _mistakes(_ctx(), steps, [
        _link("one", "sorted_bam", "two", "alignment"), _link("two", "sorted_bam", "one", "alignment"),
    ])
    assert told == ["The links make a circle, which cannot run: one -> two -> one. Leave one out"]


def test_a_circle_that_was_there_is_no_mistake_of_the_call() -> None:
    ctx = _ctx()
    ids = _ids(_add(ctx, [{"name": "a", "type": "fastp"}, {"name": "b", "type": "fastp"}], []))
    # Two links that together make a circle, as add_edge takes them one by one.
    for source, target in (("a", "b"), ("b", "a")):
        linked = execute_tool("add_edge", {"from_node": ids[source], "from_output": "trimmed_reads",
                                           "to_node": ids[target], "to_input": "reads"}, ctx)
        assert linked["status"] == "ok", linked
    _ids(_add(ctx, [{"name": "check", "type": "fastqc"}], [_link(ids["b"], "trimmed_reads", "check", "reads")]))
    # The check of the whole workflow is the one that tells it.
    assert not execute_tool("validate_workflow", {}, ctx)["result"]["valid"]


@pytest.mark.parametrize("preview", ["html_preview", "image_preview", "table_preview", "text_preview"])
def test_a_step_without_outputs_gives_nothing_to_link(preview: str) -> None:
    ctx = _ctx()
    steps = [{"name": "p", "type": preview}, {"name": "plot", "type": "volcano_plot"}]
    [mistake] = _mistakes(ctx, steps, [_link("p", "table", "plot", "results_table")])
    assert "Output 'table' is not valid for node 'p'. Valid outputs: none" in mistake


def test_a_name_has_to_mean_one_step() -> None:
    ctx = _ctx([{"id": "trim", "type": "fastp", "position": [0, 0], "params": {}}])
    told = _mistakes(ctx, [STEPS[1], STEPS[2], STEPS[2], {"type": "multiqc"}, {"name": "x" * 41, "type": "multiqc"}, 7])
    assert [text.split(":")[0] for text in told] == [
        "Step 1 (trim)", "Step 3 (check)", "Step 4", f"Step 5 ({'x' * 40})", "Step 6 is not an object with name, type and params",
    ]
    assert "has a node with this id already" in told[0] and "has the same name" in told[1] and "has no name" in told[2]


def test_every_mistake_is_told_at_once_and_the_next_call_succeeds() -> None:
    ctx = _ctx()
    steps = [STEPS[0], {**STEPS[1], "params": {"min_length": 50, "thread": 2}}, {**STEPS[2], "type": "fast_qc"}, *STEPS[3:]]
    links = [LINKS[0], _link("trim", "reads", "check", "reads"), LINKS[2], _link("trim", "html", "report", "report"), LINKS[4]]
    told = _mistakes(ctx, steps, links)
    assert [text.split(":")[0] for text in told] == ["Step 2 (trim)", "Step 3 (check)", "Link 2", "Link 4"]
    assert "'min_length' or 'thread'" in told[0]
    # One link, two wrong ends.
    assert "Output 'html'" in told[3] and "Input 'report'" in told[3]
    # Each mistake holds the name that is right.
    for text, right in zip(told, ("length_required", "fastqc", "trimmed_reads", "reports")):
        assert right in text
    assert _add(ctx, STEPS, LINKS)["status"] == "ok"


@pytest.mark.asyncio
async def test_a_refused_call_leaves_no_draft_behind() -> None:
    ctx = _ctx()
    answer = await aexecute_tool("add_steps", {"steps": STEPS, "links": [_link("trim", "nope", "check", "reads")]}, ctx)
    assert answer["status"] == "error"
    assert not ctx.has_unapplied_changes()


@pytest.mark.parametrize("arguments", [
    {"steps": []}, {"steps": "two steps"}, {"steps": {"name": "trim"}}, {"steps": [], "links": "none"},
])
def test_a_call_that_is_no_list_is_told_the_form(arguments: dict[str, Any]) -> None:
    answer = execute_tool("add_steps", arguments, _ctx())
    assert answer["status"] == "error" and "name, type and params" in answer["error"]


# ---------------------------------------------------------------------------
# A big call
# ---------------------------------------------------------------------------


def _many(count: int, name: str = "a_rather_long_name_for_a_step_{:03d}") -> list[dict[str, Any]]:
    return [{"name": name.format(number), "type": "mmseqs2_easy_linclust_clustering"} for number in range(count)]


def test_the_largest_call_has_all_its_ids_in_what_the_model_reads() -> None:
    ctx = _ctx()
    answer = _add(ctx, _many(40))
    read = json.dumps(tool_result_for_model("add_steps", answer, ctx))
    assert len(read) <= TOOL_RESULT_MAX_BYTES
    assert all(node["id"] in read for node in ctx.workflow["nodes"])
    assert _touching(ctx.workflow) == []


def test_a_call_that_is_too_large_says_how_to_go_on() -> None:
    ctx = _ctx()
    for steps, links in ((_many(41), []), (_many(1), [LINKS[0]] * 121)):
        answer = _add(ctx, steps, links)
        assert answer["status"] == "error" and "second call" in answer["error"]
    assert ctx.workflow["nodes"] == []


def test_more_mistakes_than_fit_are_counted() -> None:
    steps = [{**step, "params": {"no_such_setting": 1}} for step in _many(40)]
    ctx = _ctx()
    answer = _add(ctx, steps, [_link("nowhere", "x", "nobody", "y")] * 120)
    read = json.dumps(tool_result_for_model("add_steps", answer, ctx))
    assert len(read) <= TOOL_RESULT_MAX_BYTES
    told = json.loads(read)["result"]
    assert "160 mistakes" in told["error"]
    assert len(told["mistakes"]) + told["more_mistakes"] == 160


# ---------------------------------------------------------------------------
# Its place on the canvas
# ---------------------------------------------------------------------------

BRANCHED = (
    [
        {"name": "reads", "type": "input_fastq", "params": {"reads": READS}},
        {"name": "genome", "type": "input_fasta"},
        {"name": "genes", "type": "input_gff"},
        {"name": "trim", "type": "fastp"},
        {"name": "check", "type": "fastqc"},
        {"name": "index", "type": "hisat2_build"},
        {"name": "align", "type": "hisat2_align"},
        {"name": "sort", "type": "samtools_sort"},
        {"name": "count", "type": "featurecounts"},
        {"name": "report", "type": "multiqc"},
        {"name": "view", "type": "html_preview"},
    ],
    [
        _link("reads", "reads", "trim", "reads"),
        _link("trim", "trimmed_reads", "check", "reads"),
        _link("genome", "reference", "index", "reference"),
        _link("trim", "trimmed_reads", "align", "reads"),
        _link("index", "index", "align", "index"),
        _link("align", "alignment", "sort", "alignment"),
        _link("sort", "sorted_bam", "count", "alignment"),
        _link("genes", "annotation", "count", "reference_gene_sets"),
        _link("check", "report_dir", "report", "reports"),
        _link("report", "report", "view", "file"),
    ],
)


@pytest.mark.parametrize(("steps", "links"), [(STEPS, LINKS), BRANCHED], ids=["chain", "branches"])
def test_the_steps_stand_left_to_right_and_on_nothing(steps: list[Any], links: list[Any]) -> None:
    ctx = _ctx()
    _ids(_add(ctx, steps, links))
    assert _links_back(ctx.workflow) == []
    assert _touching(ctx.workflow) == []
    # Columns of one width, level with the step they read from where there is room.
    assert {(box.x - 100) % 300 for box in _boxes(ctx.workflow).values()} == {0}


def test_a_chain_stands_on_one_line() -> None:
    ctx = _ctx()
    ids = _ids(_add(ctx, STEPS, LINKS))
    boxes = _boxes(ctx.workflow)
    assert [boxes[ids[step["name"]]][:2] for step in STEPS] == [(100 + 300 * column, 100) for column in range(5)]


def test_new_steps_keep_clear_of_the_steps_that_are_there() -> None:
    """Behind the step they read from, where something stands already, and nothing that is there moves."""
    ctx = _ctx()
    first = _ids(_add(ctx, STEPS, LINKS))
    for _ in range(3):
        before = {node["id"]: node["position"] for node in ctx.workflow["nodes"]}
        _ids(_add(ctx, [{"name": "again", "type": "fastqc"}, {"name": "sum", "type": "multiqc"}], [
            _link(first["trim"], "trimmed_reads", "again", "reads"), _link("again", "report_dir", "sum", "reports"),
        ]))
        assert {node["id"]: node["position"] for node in ctx.workflow["nodes"] if node["id"] in before} == before
        assert _touching(ctx.workflow) == [] and _links_back(ctx.workflow) == []


def test_a_step_that_feeds_one_that_is_there_stands_left_of_it() -> None:
    ctx = _ctx([{"id": "count", "type": "featurecounts", "position": [900, 400], "params": {}}])
    _ids(_add(ctx, [{"name": "genes", "type": "input_gff"}], [_link("genes", "annotation", "count", "reference_gene_sets")]))
    assert ctx.workflow["nodes"][1]["position"] == [600, 400]


def test_steps_without_links_stand_below_what_is_there_and_outside_its_frames() -> None:
    frame = {"id": "frame", "type": "group", "position": [0, 0], "params": {}, "ui": {"width": 900, "height": 700}}
    ctx = _ctx([frame])
    _ids(_add(ctx, [{"name": f"sample{number}", "type": "input_fastq"} for number in range(6)]))
    new = ctx.workflow["nodes"][1:]
    assert min(node["position"][1] for node in new) > 700
    assert len({node["position"][0] for node in new}) == 4 and len({node["position"][1] for node in new}) == 2
    assert _touching({"nodes": new, "edges": []}) == []


# ---------------------------------------------------------------------------
# The task that took a model 13 calls and ended without a link (evaluation of January 2027)
# ---------------------------------------------------------------------------


class _Scripted:
    """A model that knows only which kinds of step it wants, and takes everything else from what the tools answer."""

    PLAN = ("paired-end FASTQ input", "adapter trimming fastp", "FastQC quality", "MultiQC report")

    def __init__(self) -> None:
        self.rounds = 0
        self.longest_answer = 0

    async def acompletion(self, **request: Any) -> Any:
        self.rounds += 1
        answers = []
        for message in reversed(request["messages"]):
            if message["role"] != "tool":
                break
            self.longest_answer = max(self.longest_answer, len(message["content"]))
            answers.insert(0, json.loads(message["content"])["result"])
        calls = [self.look_up, self.inspect, self.build, self.check, self.report][self.rounds - 1](answers)
        text = calls if isinstance(calls, str) else ""
        message = SimpleNamespace(content=text, tool_calls=[] if text else [
            SimpleNamespace(id=f"call_{self.rounds}_{index}", type="function",
                            function=SimpleNamespace(name=name, arguments=json.dumps(arguments)))
            for index, (name, arguments) in enumerate(calls)
        ])
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop" if text else "tool_calls")])

    def look_up(self, _answers: list[Any]) -> Any:
        return [("list_available_nodes", {"queries": list(self.PLAN)})]

    def inspect(self, answers: list[Any]) -> Any:
        return [("get_node_info", {"node_type": search["nodes"][0]["id"]}) for search in answers[0]["searches"]]

    def build(self, answers: list[Any]) -> Any:
        steps = [{"name": f"step{number}", "type": info["id"]} for number, info in enumerate(answers)]
        field = next(name for name, spec in answers[0]["inputs"]["required"].items() if spec[1].get("brings_in") == "file")
        steps[0]["params"] = {field: READS}
        links = []
        for number, (source, target) in enumerate(zip(answers, answers[1:])):
            output, port = next(
                (name, other) for name, made in zip(source["outputs"], source["return_types"])
                for other, spec in target["inputs"]["required"].items() if made in spec[0].split("|")
            )
            links.append(_link(f"step{number}", output, f"step{number + 1}", port))
        return [("add_steps", {"steps": steps, "links": links})]

    def check(self, answers: list[Any]) -> Any:
        assert len(answers[0]["added_steps"]) == len(self.PLAN)
        return [("validate_workflow", {})]

    def report(self, answers: list[Any]) -> Any:
        assert answers[0]["valid"] is True, answers
        return "The reads are trimmed, checked and summed up in one report. Apply the changes to see them."


@pytest.mark.asyncio
async def test_the_quality_control_task_takes_five_rounds(monkeypatch: pytest.MonkeyPatch) -> None:
    model = _Scripted()
    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=model.acompletion))
    response = await chat_with_tools(
        f"I have paired Illumina reads in {READS[0]} and {READS[1]}. Please build a workflow that trims them, checks their "
        "quality after that and gives me one report to open. No need to look up papers.",
        workflow=None, history=[], registry=shared_builtin_registry(), api_key="test",
    )
    assert response.reply.startswith("The reads are trimmed"), response.steps[-1]
    assert model.rounds <= 5
    assert model.longest_answer <= TOOL_RESULT_MAX_BYTES
    workflow = response.proposed_workflow
    assert workflow is not None
    type_of = {node["id"]: node["type"] for node in workflow["nodes"]}
    assert [(type_of[edge["from"]["node"]], type_of[edge["to"]["node"]]) for edge in workflow["edges"]] == [
        ("input_fastq", "fastp"), ("fastp", "fastqc"), ("fastqc", "multiqc"),
    ]
    assert _touching(workflow) == [] and _links_back(workflow) == []
