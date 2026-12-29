"""Mute and Bypass as the editor saves them.

The editor writes the toggles to ``node.ui`` and templates to ``node.meta``;
the engine honours both. A bypassed node runs nothing and hands its main
input on to its first output when their declared types are compatible; an
output that gets nothing is inactive, so its consumers skip instead of
receiving a made-up value. The run then says what was left empty. The rule
itself is pinned in ``test_bypass_main_path.py``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.ui_nodes import BypassPorts, bypass_assignment, node_flag, port_types


class Source:
    RETURN_TYPES = ("FASTQ",)
    RETURN_NAMES = ("reads",)
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"sample": ("STRING", {"default": "S1"})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, sample: str) -> dict[str, Any]:
        Source.calls.append(context.node_id)
        return {"outputs": {"reads": f"{sample}.fastq"}}


class Trim:
    RETURN_TYPES = ("FASTQ", "HTML", "INT")
    RETURN_NAMES = ("trimmed", "report", "kept")
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"reads": ("FASTQ", {})},
            "optional": {"min_length": ("INT", {"default": 20}), "adapter": ("STRING", {"default": "AGAT"})},
            "hidden": {},
        }

    async def run(self, context: Any, reads: str, **_: Any) -> dict[str, Any]:
        Trim.calls.append(context.node_id)
        return {"outputs": {"trimmed": f"trimmed-{reads}", "report": "report.html", "kept": 10}}


class Relabel:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("result",)
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"label": ("STRING", {"default": "x"}), "data": ("FASTQ", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        Relabel.calls.append(context.node_id)
        return {"outputs": {"result": "relabelled"}}


class Sink:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("value",)
    received: dict[str, Any] = {}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any) -> dict[str, Any]:
        Sink.received[context.node_id] = value
        return {"outputs": {"value": value}}


class Registry:
    def get(self, node_type: str) -> type | None:
        return {"source": Source, "trim": Trim, "relabel": Relabel, "sink": Sink}.get(node_type)


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    Source.calls = []
    Trim.calls = []
    Relabel.calls = []
    Sink.received = {}


def _node(node_id: str, node_type: str, params: dict[str, Any] | None = None, **ui: Any) -> dict[str, Any]:
    """A node as the editor saves it."""
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": [0, 0], "params": params or {}}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}-{target}-{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


async def _run(
    tmp_path: Path, workflow: dict[str, Any], registry: Any = None
) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry or Registry())
    result = await executor.execute("run", workflow, force=True, emit=lambda event, data: events.append((event, data)))
    return result, events


def _statuses(result: dict[str, Any]) -> dict[str, str]:
    return {node_id: entry["status"] for node_id, entry in result["node_results"].items()}


def test_node_flag_reads_the_editor_and_the_template_location() -> None:
    assert node_flag({"ui": {"muted": True}}, "muted")
    assert node_flag({"meta": {"bypassed": True}}, "bypassed")
    assert not node_flag({"ui": {"muted": False}, "meta": {}}, "muted")
    assert not node_flag({"ui": {"bypassed": True}}, "muted")
    assert not node_flag({"ui": None, "meta": "x"}, "muted")


@pytest.mark.asyncio
async def test_a_node_muted_in_the_editor_does_not_run(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "source", muted=True), _node("sink", "sink")],
        "edges": [_edge("src", "reads", "sink", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Source.calls == []
    assert _statuses(result) == {"src": "muted", "sink": "skipped"}
    assert result["node_results"]["sink"]["reason"] == "inactive_branch"
    assert ("node_skip", {"run_id": "run", "node_id": "src", "reason": "muted", "scope": "outer"}) in events


@pytest.mark.asyncio
async def test_a_node_muted_in_a_template_still_does_not_run(tmp_path: Path) -> None:
    source = _node("src", "source")
    source["meta"] = {"muted": True}

    result, _events = await _run(tmp_path, {"nodes": [source], "edges": []})

    assert Source.calls == []
    assert _statuses(result) == {"src": "muted"}


@pytest.mark.asyncio
async def test_a_bypassed_node_passes_its_fed_input_through_by_type(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("src", "source", {"sample": "S7"}),
            _node("trim", "trim", {"min_length": 50, "adapter": "CTGT"}, bypassed=True),
            _node("reads_sink", "sink"),
            _node("report_sink", "sink"),
            _node("count_sink", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("trim", "trimmed", "reads_sink", "value"),
            _edge("trim", "report", "report_sink", "value"),
            _edge("trim", "kept", "count_sink", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Trim.calls == []
    assert result["node_results"]["trim"] == {
        "status": "bypassed",
        "outputs": {"trimmed": "S7.fastq"},
        "passed": {"trimmed": "reads"},
    }
    assert (
        "node_bypass",
        {
            "run_id": "run",
            "node_id": "trim",
            "outputs": {"trimmed": "S7.fastq"},
            "passed": {"trimmed": "reads"},
            "inactive_outputs": ["kept", "report"],
            "scope": "outer",
        },
    ) in events
    assert Sink.received == {"reads_sink": "S7.fastq"}
    # No HTML or INT input is fed: the widget value 50 is not a count of
    # kept reads, so those consumers skip rather than receive it.
    assert _statuses(result) == {
        "src": "completed",
        "trim": "bypassed",
        "reads_sink": "completed",
        "report_sink": "skipped",
        "count_sink": "skipped",
    }
    assert result["node_results"]["count_sink"]["upstream"] == {"source_node": "trim", "source_output": "kept"}


@pytest.mark.asyncio
async def test_a_bypassed_any_output_is_not_filled_from_a_typed_input(tmp_path: Path) -> None:
    """A node that turns reads into "anything" is a transform: its input is not its result."""
    workflow = {
        "nodes": [
            _node("src", "source", {"sample": "S2"}),
            _node("relabel", "relabel", {"label": "literal"}, bypassed=True),
            _node("sink", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "relabel", "data"),
            _edge("relabel", "result", "sink", "value"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert Relabel.calls == []
    assert result["node_results"]["relabel"] == {"status": "bypassed", "outputs": {}, "passed": {}}
    assert Sink.received == {}
    assert result["node_results"]["sink"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "relabel", "source_output": "result"},
    }


@pytest.mark.asyncio
async def test_a_bypassed_node_without_fed_inputs_deactivates_its_outputs(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("trim", "trim", {"reads": "typed.fastq"}, bypassed=True), _node("sink", "sink")],
        "edges": [_edge("trim", "trimmed", "sink", "value")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Trim.calls == []
    assert result["node_results"]["trim"] == {"status": "bypassed", "outputs": {}, "passed": {}}
    assert result["node_results"]["sink"]["status"] == "skipped"
    assert Sink.received == {}


# ---------------------------------------------------------------------------
# The bypass rule: the main input to the first output, by compatible declared type
# ---------------------------------------------------------------------------


def _stub(inputs: dict[str, Any], outputs: list[tuple[str, Any]], defaults: dict[str, Any] | None = None) -> type:
    """A node class with the given typed inputs and ``(name, type)`` outputs; ``calls`` records its runs."""

    class Stub:
        RETURN_NAMES = tuple(name for name, _type in outputs)
        RETURN_TYPES = tuple(port_type for _name, port_type in outputs)
        calls: list[dict[str, Any]] = []

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {},
                "optional": {
                    name: (port_type, {"default": (defaults or {})[name]} if name in (defaults or {}) else {})
                    for name, port_type in inputs.items()
                },
                "hidden": {},
            }

        async def run(self, context: Any, **values: Any) -> dict[str, Any]:
            type(self).calls.append({"node_id": context.node_id, **values})
            return {"outputs": {name: f"{context.node_id}.{name}" for name in type(self).RETURN_NAMES}}

    return Stub


class Pair:
    """Two read files and a list holding both, as a paired-end source gives them."""

    RETURN_TYPES = ("FASTQ", "FASTQ", "FASTQ_LIST", "BAM", "VCF_INDEX")
    RETURN_NAMES = ("r1", "r2", "both", "bam", "tbi")

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {
            "outputs": {
                "r1": "sample_R1.fastq.gz",
                "r2": "sample_R2.fastq.gz",
                "both": ["sample_R1.fastq.gz", "sample_R2.fastq.gz"],
                "bam": "sample.bam",
                "tbi": "calls.vcf.gz.tbi",
            }
        }


class _Classes:
    """A registry of the module's stubs plus the classes a test adds; real node classes on request."""

    def __init__(self, extra: dict[str, type] | None = None, real: tuple[str, ...] = ()) -> None:
        self._classes: dict[str, type] = {"pair": Pair, "sink": Sink, "source": Source, **(extra or {})}
        self._real = NodeRegistry.create_isolated() if real else None
        self._real_types = real

    def get(self, node_type: str) -> type | None:
        if node_type in self._real_types and self._real is not None:
            return self._real.get(node_type)
        return self._classes.get(node_type)


def _sinks(node_id: str, outputs: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """One sink per output of *node_id*, named after the output."""
    return (
        [_node(output, "sink") for output in outputs],
        [_edge(node_id, output, output, "value") for output in outputs],
    )


def test_port_types_reads_single_types_and_unions() -> None:
    assert port_types("fastq") == {"FASTQ"}
    assert port_types(("SAM", "BAM")) == {"SAM", "BAM"}
    assert port_types("SAM|BAM, cram") == {"SAM", "BAM", "CRAM"}
    # A choice list is a widget, not a socket type.
    assert port_types(["fast", "slow"]) == frozenset()
    assert port_types(None) == frozenset()
    assert port_types(("BAM", 3)) == frozenset()


def _assign(outputs: list[tuple[str, frozenset[str]]], connections: list[tuple[str, frozenset[str]]]) -> dict[str, str]:
    """The rule for a node whose declared inputs are *connections*, all of them connected."""
    return bypass_assignment(BypassPorts(outputs, dict(connections)), [name for name, _types in connections])


def test_bypass_assignment_follows_the_main_input_in_declaration_order() -> None:
    fastq, bam, anything = frozenset({"FASTQ"}), frozenset({"BAM"}), frozenset({"ANY"})

    assert _assign([("o1", fastq), ("o2", fastq), ("o3", fastq)], [("a", fastq), ("b", fastq)]) == {"o1": "a", "o2": "b"}
    # The first connected input is the main one; a later input of the right type is not looked for.
    assert _assign([("o1", fastq)], [("b", bam), ("a", fastq)]) == {}
    assert _assign([("o1", bam)], [("u", frozenset({"SAM", "BAM"}))]) == {"o1": "u"}
    # ANY is a type of its own: it is filled by ANY and fills ANY, nothing else.
    assert _assign([("o1", anything), ("o2", anything)], [("a", fastq), ("b", bam)]) == {}
    assert _assign([("o1", bam)], [("a", anything)]) == {}
    assert _assign([("o1", frozenset({"*"}))], [("a", anything)]) == {"o1": "a"}
    # A connection into a port the node does not declare is ANY.
    assert bypass_assignment(BypassPorts([("o1", frozenset({"*"}))], {}), ["a"]) == {"o1": "a"}


def test_bypass_assignment_matches_nothing_wider_than_equal_or_member_of_a_union() -> None:
    def single(name: str) -> frozenset[str]:
        return frozenset({name})

    # A list of T is not a T, and a T is not a list of T.
    assert _assign([("o", single("FASTQ"))], [("reads", single("FASTQ_LIST"))]) == {}
    assert _assign([("o", single("FASTQ_LIST"))], [("reads", single("FASTQ"))]) == {}
    # A shared name prefix is not a shared type: the index of a VCF is not the VCF.
    assert _assign([("vcf", single("VCF_GZ"))], [("index", single("VCF_INDEX"))]) == {}
    assert _assign([("vcf", single("VCF_GZ"))], [("plain", single("VCF"))]) == {}
    assert _assign([("index", single("FASTA_INDEX"))], [("reference", single("FASTA"))]) == {}
    # An input declared without a type fills nothing.
    assert _assign([("o", single("BAM"))], [("mystery", frozenset())]) == {}
    assert _assign([("o", single("ANY"))], [("mystery", frozenset())]) == {}


@pytest.mark.asyncio
async def test_bypass_pairs_the_second_output_with_the_second_input_of_a_type(tmp_path: Path) -> None:
    dedupe = _stub({"a": "FASTQ", "b": "FASTQ"}, [("o1", "FASTQ"), ("o2", "FASTQ"), ("o3", "FASTQ")])
    sinks, sink_edges = _sinks("dedupe", ["o1", "o2", "o3"])
    workflow = {
        "nodes": [_node("src", "pair"), _node("dedupe", "dedupe", bypassed=True), *sinks],
        "edges": [_edge("src", "r1", "dedupe", "a"), _edge("src", "r2", "dedupe", "b"), *sink_edges],
    }

    result, _events = await _run(tmp_path, workflow, _Classes({"dedupe": dedupe}))

    assert dedupe.calls == []
    assert result["node_results"]["dedupe"]["outputs"] == {"o1": "sample_R1.fastq.gz", "o2": "sample_R2.fastq.gz"}
    assert Sink.received == {"o1": "sample_R1.fastq.gz", "o2": "sample_R2.fastq.gz"}
    assert result["node_results"]["o3"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "dedupe", "source_output": "o3"},
    }


@pytest.mark.asyncio
async def test_bypassed_bbduk_keeps_the_mates_apart(tmp_path: Path) -> None:
    sinks, sink_edges = _sinks("bbduk", ["forward_unmatched", "reverse_unmatched", "forward_matched", "stats"])
    workflow = {
        "nodes": [_node("src", "pair"), _node("bbduk", "bbtools_bbduk", bypassed=True), *sinks],
        "edges": [_edge("src", "r1", "bbduk", "read1"), _edge("src", "r2", "bbduk", "read2"), *sink_edges],
    }

    result, _events = await _run(tmp_path, workflow, _Classes(real=("bbtools_bbduk",)))

    assert result["status"] == "completed"
    assert result["node_results"]["bbduk"]["outputs"] == {
        "forward_unmatched": "sample_R1.fastq.gz",
        "reverse_unmatched": "sample_R2.fastq.gz",
    }
    # The reads that matched a contaminant are not "all reads", and the
    # statistics table is not a read file: both carry nothing.
    assert Sink.received == {"forward_unmatched": "sample_R1.fastq.gz", "reverse_unmatched": "sample_R2.fastq.gz"}
    assert _statuses(result)["forward_matched"] == "skipped"
    assert _statuses(result)["stats"] == "skipped"


@pytest.mark.asyncio
async def test_bypassed_samtools_sort_passes_the_incoming_bam_on(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "pair"), _node("sort", "samtools_sort", bypassed=True), _node("sink", "sink")],
        "edges": [_edge("src", "bam", "sort", "alignment"), _edge("sort", "sorted_bam", "sink", "value")],
    }

    result, _events = await _run(tmp_path, workflow, _Classes(real=("samtools_sort",)))

    assert result["node_results"]["sort"] == {
        "status": "bypassed",
        "outputs": {"sorted_bam": "sample.bam"},
        "passed": {"sorted_bam": "alignment"},
    }
    assert Sink.received == {"sink": "sample.bam"}


@pytest.mark.asyncio
@pytest.mark.parametrize("union", [("SAM", "BAM"), "SAM|BAM"])
async def test_bypass_passes_a_union_typed_input_on(tmp_path: Path, union: Any) -> None:
    sort = _stub({"alignment": union}, [("sorted_bam", "BAM")])
    workflow = {
        "nodes": [_node("src", "pair"), _node("sort", "sort", bypassed=True), _node("sink", "sink")],
        "edges": [_edge("src", "bam", "sort", "alignment"), _edge("sort", "sorted_bam", "sink", "value")],
    }

    result, _events = await _run(tmp_path, workflow, _Classes({"sort": sort}))

    assert result["node_results"]["sort"]["outputs"] == {"sorted_bam": "sample.bam"}
    assert Sink.received == {"sink": "sample.bam"}


@pytest.mark.asyncio
async def test_bypass_does_not_hand_a_list_or_an_index_to_a_single_file_output(tmp_path: Path) -> None:
    trim = _stub({"reads": "FASTQ_LIST", "index": "VCF_INDEX"}, [("trimmed", "FASTQ"), ("vcf", "VCF_GZ")])
    sinks, sink_edges = _sinks("trim", ["trimmed", "vcf"])
    workflow = {
        "nodes": [_node("src", "pair"), _node("trim", "trim", bypassed=True), *sinks],
        "edges": [_edge("src", "both", "trim", "reads"), _edge("src", "tbi", "trim", "index"), *sink_edges],
    }

    result, _events = await _run(tmp_path, workflow, _Classes({"trim": trim}))

    assert result["node_results"]["trim"] == {"status": "bypassed", "outputs": {}, "passed": {}}
    assert Sink.received == {}
    assert _statuses(result) == {"src": "completed", "trim": "bypassed", "trimmed": "skipped", "vcf": "skipped"}


@pytest.mark.asyncio
async def test_an_edge_from_a_port_a_bypassed_node_does_not_declare_skips_its_consumer(tmp_path: Path) -> None:
    """Nothing reads a bypassed node's output and finds it merely missing."""
    workflow = {
        "nodes": [
            _node("src", "source"),
            _node("trim", "trim", bypassed=True),
            _node("known", "sink"),
            _node("ghost", "sink", {"value": "the sink's own widget value"}),
        ],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("trim", "trimmed", "known", "value"),
            _edge("trim", "renamed_long_ago", "ghost", "value"),
        ],
    }

    result, _events = await _run(tmp_path, workflow)

    assert Sink.received == {"known": "S1.fastq"}
    assert result["node_results"]["ghost"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "trim", "source_output": "renamed_long_ago"},
    }


# ---------------------------------------------------------------------------
# A bypassed subgraph
# ---------------------------------------------------------------------------


def _subgraph(node_id: str, inner: dict[str, Any], inputs: list[dict[str, Any]], outputs: list[dict[str, Any]], **ui: Any) -> dict[str, Any]:
    return _node(node_id, "subgraph", {"workflow": inner, "input_ports": inputs, "output_ports": outputs}, **ui)


def _port(name: str, inner_node: str, inner_slot: str, port_type: str | None = None) -> dict[str, Any]:
    port = {"name": name, "innerNodeId": inner_node, "innerSlot": inner_slot}
    if port_type is not None:
        port["type"] = port_type
    return port


@pytest.mark.asyncio
@pytest.mark.parametrize("port_type", ["FASTQ", None])
async def test_a_bypassed_subgraph_passes_its_port_input_on(tmp_path: Path, port_type: str | None) -> None:
    align = _stub({"reads": "STRING"}, [("bam", "BAM")], defaults={"reads": "demo/example_reads.fastq"})
    workflow = {
        "nodes": [
            _node("src", "source", {"sample": "S9"}),
            _subgraph(
                "sub",
                {"nodes": [_node("t", "trim")], "edges": []},
                [_port("reads", "t", "reads", port_type)],
                [_port("trimmed", "t", "trimmed", port_type)],
                bypassed=True,
            ),
            _node("aln", "align", {"reads": "demo/example_reads.fastq"}),
        ],
        "edges": [_edge("src", "reads", "sub", "reads"), _edge("sub", "trimmed", "aln", "reads")],
    }

    result, _events = await _run(tmp_path, workflow, _Classes({"trim": Trim, "align": align}))

    assert Trim.calls == []
    assert result["node_results"]["sub"] == {
        "status": "bypassed",
        "outputs": {"trimmed": "S9.fastq"},
        "passed": {"trimmed": "reads"},
    }
    assert [call["reads"] for call in align.calls] == ["S9.fastq"]


@pytest.mark.asyncio
async def test_a_bypassed_subgraph_output_without_a_matching_input_skips_its_consumer(tmp_path: Path) -> None:
    align = _stub({"reads": "STRING"}, [("bam", "BAM")], defaults={"reads": "demo/example_reads.fastq"})
    workflow = {
        "nodes": [
            _node("src", "source"),
            _subgraph(
                "sub",
                {"nodes": [_node("t", "trim")], "edges": []},
                [_port("reads", "t", "reads", "FASTQ")],
                [_port("report", "t", "report", "HTML")],
                bypassed=True,
            ),
            _node("aln", "align", {"reads": "demo/example_reads.fastq"}),
            _node("where", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "sub", "reads"),
            _edge("sub", "report", "aln", "reads"),
            # A running subgraph also reports its directory; a bypassed one has none.
            _edge("sub", "subgraph_dir", "where", "value"),
        ],
    }

    result, _events = await _run(tmp_path, workflow, _Classes({"trim": Trim, "align": align}))

    assert result["status"] == "completed"
    # Not completed on its own saved widget value or its INPUT_TYPES default.
    assert align.calls == []
    assert result["node_results"]["aln"] == {
        "status": "skipped",
        "reason": "inactive_branch",
        "upstream": {"source_node": "sub", "source_output": "report"},
    }
    assert _statuses(result)["where"] == "skipped"


# ---------------------------------------------------------------------------
# The run says what a mute or a bypass left empty
# ---------------------------------------------------------------------------


def _warnings(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {warning["node_id"]: warning for warning in result["metadata"].get("warnings", [])}


def _warning_logs(events: list[tuple[str, dict[str, Any]]]) -> list[dict[str, Any]]:
    return [data for event, data in events if event == "log" and data.get("level") == "warn"]


@pytest.mark.asyncio
async def test_a_mute_that_skips_later_steps_is_named_in_the_run(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "source", muted=True), _node("trim", "trim"), _node("sink", "sink")],
        "edges": [_edge("src", "reads", "trim", "reads"), _edge("trim", "trimmed", "sink", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert _statuses(result) == {"src": "muted", "trim": "skipped", "sink": "skipped"}
    warning = _warnings(result)["src"]
    assert warning["cause"] == "muted"
    assert warning["empty_outputs"] == ["reads"]
    assert warning["skipped_nodes"] == ["trim", "sink"]
    assert warning["message"] == (
        'Muted node "src" did not run: its output reads carries nothing.'
        " 2 nodes were skipped because of it: trim, sink."
    )
    assert _warning_logs(events) == [
        {"run_id": "run", "node_id": "src", "level": "warn", "message": warning["message"]}
    ]
    # The warning comes before the run reports that it is complete.
    assert [event for event, _data in events][-2:] == ["log", "complete"]
    stored = json.loads((tmp_path / "runs" / "run" / "run_metadata.json").read_text(encoding="utf-8"))
    assert stored["warnings"] == [warning]


@pytest.mark.asyncio
async def test_a_bypass_that_leaves_connected_outputs_empty_is_named_in_the_run(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("src", "source"),
            _node("trim", "trim", bypassed=True),
            _node("reads_sink", "sink"),
            _node("report_sink", "sink"),
            _node("after_report", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("trim", "trimmed", "reads_sink", "value"),
            _edge("trim", "report", "report_sink", "value"),
            _edge("report_sink", "value", "after_report", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    warning = _warnings(result)["trim"]
    assert warning["cause"] == "bypassed"
    # "kept" is empty too, but nothing reads it.
    assert warning["empty_outputs"] == ["report"]
    assert warning["skipped_nodes"] == ["report_sink", "after_report"]
    assert warning["message"] == (
        'Bypassed node "trim" left its output report empty'
        " (a bypassed node passes on its main input only)."
        " 2 nodes were skipped because of it: report_sink, after_report."
    )
    assert [data["node_id"] for data in _warning_logs(events)] == ["trim"]


@pytest.mark.asyncio
async def test_a_mute_or_bypass_that_costs_nothing_downstream_gives_no_warning(tmp_path: Path) -> None:
    lonely = _node("lonely", "source", muted=True)
    workflow = {
        "nodes": [_node("src", "source"), _node("trim", "trim", bypassed=True), _node("sink", "sink"), lonely],
        "edges": [_edge("src", "reads", "trim", "reads"), _edge("trim", "trimmed", "sink", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert Sink.received == {"sink": "S1.fastq"}
    assert "warnings" not in result["metadata"]
    assert _warning_logs(events) == []


@pytest.mark.asyncio
async def test_a_muted_node_read_by_muted_nodes_only_gives_no_warning(tmp_path: Path) -> None:
    """Muting a whole chain on purpose keeps nothing from running that would have run."""
    workflow = {
        "nodes": [
            _node("src", "source", muted=True),
            _node("trim", "trim", muted=True),
            _node("sink", "sink", muted=True),
            _node("qc", "sink", muted=True),
        ],
        "edges": [
            _edge("src", "reads", "trim", "reads"),
            _edge("src", "reads", "qc", "value"),
            _edge("trim", "trimmed", "sink", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert _statuses(result) == {"src": "muted", "trim": "muted", "sink": "muted", "qc": "muted"}
    assert "warnings" not in result["metadata"]
    assert _warning_logs(events) == []


@pytest.mark.asyncio
async def test_only_the_muted_node_that_stops_a_live_step_is_named(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "source", muted=True), _node("trim", "trim", muted=True), _node("sink", "sink")],
        "edges": [_edge("src", "reads", "trim", "reads"), _edge("trim", "trimmed", "sink", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert _statuses(result) == {"src": "muted", "trim": "muted", "sink": "skipped"}
    # "src" feeds a muted node only; "trim" is what the sink is waiting for.
    assert list(_warnings(result)) == ["trim"]
    assert _warnings(result)["trim"]["skipped_nodes"] == ["sink"]
    assert [data["node_id"] for data in _warning_logs(events)] == ["trim"]


@pytest.mark.asyncio
async def test_a_muted_node_with_one_live_reader_among_muted_ones_is_named(tmp_path: Path) -> None:
    workflow = {
        "nodes": [_node("src", "source", muted=True), _node("trim", "trim", muted=True), _node("sink", "sink")],
        "edges": [_edge("src", "reads", "trim", "reads"), _edge("src", "reads", "sink", "value")],
    }

    result, _events = await _run(tmp_path, workflow)

    assert list(_warnings(result)) == ["src"]
    assert _warnings(result)["src"]["skipped_nodes"] == ["sink"]


@pytest.mark.asyncio
async def test_a_phase_with_a_muted_chain_beside_a_live_one_runs_without_a_warning(tmp_path: Path) -> None:
    """The shape of a shipped template: a phase subgraph that keeps a muted smoke-test chain next to its real steps."""
    inner = {
        "nodes": [
            _node("trim", "trim"),
            _node("smoke_reads", "source", muted=True),
            _node("smoke_trim", "trim", muted=True),
            _node("smoke_report", "sink", muted=True),
            _node("smoke_count", "sink", muted=True),
            _node("smoke_check", "sink", muted=True),
        ],
        "edges": [
            _edge("smoke_reads", "reads", "smoke_trim", "reads"),
            _edge("smoke_trim", "report", "smoke_report", "value"),
            _edge("smoke_trim", "kept", "smoke_count", "value"),
            _edge("smoke_report", "value", "smoke_check", "value"),
        ],
    }
    workflow = {
        "nodes": [
            _node("src", "source", {"sample": "S4"}),
            _subgraph(
                "phase",
                inner,
                [_port("reads", "trim", "reads", "FASTQ")],
                [_port("trimmed", "trim", "trimmed", "FASTQ")],
            ),
            _node("sink", "sink"),
        ],
        "edges": [_edge("src", "reads", "phase", "reads"), _edge("phase", "trimmed", "sink", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Sink.received == {"sink": "trimmed-S4.fastq"}
    assert "warnings" not in result["metadata"]
    # Not from the phase's own run either.
    assert _warning_logs(events) == []
    inner_record = json.loads((tmp_path / "runs" / "run" / "phase" / "run_metadata.json").read_text(encoding="utf-8"))
    assert "warnings" not in inner_record
    muted_inside = {data["node_id"] for event, data in events if event == "node_skip" and data.get("reason") == "muted"}
    assert muted_inside == {"smoke_reads", "smoke_trim", "smoke_report", "smoke_count", "smoke_check"}


# ---------------------------------------------------------------------------
# Merge runs on the inputs that arrived; with none it does not run
# ---------------------------------------------------------------------------


def _merge(strategy: str, **sources_ui: dict[str, Any]) -> dict[str, Any]:
    """``a`` and ``b`` into a Merge, and a step that reads what it merged."""
    return {
        "nodes": [
            _node("a", "source", {"sample": "A"}, **sources_ui.get("a", {})),
            _node("b", "source", {"sample": "B"}, **sources_ui.get("b", {})),
            _node("m", "merge", {"num_inputs": 2, "strategy": strategy}),
            _node("use", "sink"),
        ],
        "edges": [
            _edge("a", "reads", "m", "input_0"),
            _edge("b", "reads", "m", "input_1"),
            _edge("m", "merged", "use", "value"),
        ],
    }


MERGE_SKIPPED = {
    "m": {"status": "skipped", "reason": "inactive_branch", "upstream": {"source_node": "a", "source_output": "reads"}},
    "use": {"status": "skipped", "reason": "inactive_branch", "upstream": {"source_node": "m", "source_output": "merged"}},
}


@pytest.mark.asyncio
@pytest.mark.parametrize("strategy", ["first_valid", "append"])
async def test_a_merge_whose_inputs_were_all_muted_is_skipped_and_so_is_its_consumer(
    tmp_path: Path, strategy: str
) -> None:
    workflow = _merge(strategy, a={"muted": True}, b={"muted": True})

    result, _events = await _run(tmp_path, workflow, _Classes(real=("merge",)))

    assert result["status"] == "completed"
    # Not completed on None or on an empty list.
    assert Sink.received == {}
    assert {node_id: result["node_results"][node_id] for node_id in ("m", "use")} == MERGE_SKIPPED
    warnings = _warnings(result)
    assert warnings["a"]["skipped_nodes"] == ["m", "use"]
    # The other source is named too: the Merge is not muted and was waiting for it.
    assert warnings["b"]["skipped_nodes"] == [] and warnings["b"]["empty_outputs"] == ["reads"]


@pytest.mark.asyncio
async def test_the_dry_run_skips_a_merge_without_input_like_the_run(tmp_path: Path) -> None:
    workflow = _merge("first_valid", a={"muted": True}, b={"muted": True})
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=_Classes(real=("merge",)))

    plan = await executor.dry_run("plan", workflow)

    planned = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert {
        node_id: {key: planned[node_id][key] for key in ("status", "reason", "upstream")} for node_id in ("m", "use")
    } == MERGE_SKIPPED


@pytest.mark.asyncio
@pytest.mark.parametrize(("strategy", "merged"), [("first_valid", "B.fastq"), ("append", ["B.fastq"])])
async def test_a_merge_with_one_live_input_runs_on_it(tmp_path: Path, strategy: str, merged: Any) -> None:
    workflow = _merge(strategy, a={"muted": True})

    result, _events = await _run(tmp_path, workflow, _Classes(real=("merge",)))

    assert _statuses(result) == {"a": "muted", "b": "completed", "m": "completed", "use": "completed"}
    assert Sink.received == {"use": merged}
    # The Merge ran, but one of its inputs did not arrive because of the mute.
    assert list(_warnings(result)) == ["a"]
    assert _warnings(result)["a"]["skipped_nodes"] == []


@pytest.mark.asyncio
async def test_a_merge_with_nothing_connected_still_runs(tmp_path: Path) -> None:
    workflow = {"nodes": [_node("m", "merge", {"num_inputs": 2, "strategy": "append"})], "edges": []}

    result, _events = await _run(tmp_path, workflow, _Classes(real=("merge",)))

    assert _statuses(result) == {"m": "completed"}


@pytest.mark.asyncio
async def test_a_merge_fed_only_by_a_branch_not_taken_is_skipped_without_a_warning(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            _node("src", "source"),
            _node("if", "if_condition", {"condition_mode": "not_empty", "compare_to": ""}),
            _node("m", "merge", {"num_inputs": 2, "strategy": "first_valid"}),
            _node("use", "sink"),
        ],
        "edges": [
            _edge("src", "reads", "if", "value"),
            _edge("if", "false", "m", "input_0"),
            _edge("m", "merged", "use", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow, _Classes(real=("merge", "if_condition")))

    assert _statuses(result) == {"src": "completed", "if": "completed", "m": "skipped", "use": "skipped"}
    assert result["node_results"]["m"]["upstream"] == {"source_node": "if", "source_output": "false"}
    assert Sink.received == {}
    # A branch that was not taken is ordinary control flow.
    assert "warnings" not in result["metadata"]
    assert _warning_logs(events) == []
