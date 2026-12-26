"""Bypass passes data along a node's main path only, and says what it passed.

A bypassed node used to pair every output with any incoming connection of a
fitting type. Run over the real catalogue that handed a dbSNP file on as a
sample's variant calls, a reference annotation as assembled transcripts and a
switch's selector text down one of its branches, each in a run that ended
"completed" without a word. These tests pin the narrower rule (the main input
to the first output, mates kept apart, nothing else), the real classes it was
written for, and the line every bypass now writes to the run log.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.ui_nodes import (
    CONTROL_FLOW_FLAGS,
    BypassPorts,
    bypass_assignment,
    bypass_ports,
    why_bypass_passes_nothing,
)

FASTQ, FASTA, BAM, BAI, HTML = (frozenset({name}) for name in ("FASTQ", "FASTA", "BAM", "BAI", "HTML"))
VCF_GZ, VCF_INDEX, FILE, ANY = (frozenset({name}) for name in ("VCF_GZ", "VCF_INDEX", "FILE", "ANY"))


# ---------------------------------------------------------------------------
# The rule
# ---------------------------------------------------------------------------


def test_the_main_input_is_the_first_connected_required_input() -> None:
    ports = BypassPorts(
        [("filtered", VCF_GZ)], {"known_sites": VCF_GZ, "variants": VCF_GZ}, required=frozenset({"variants"})
    )

    assert bypass_assignment(ports, ["known_sites", "variants"]) == {"filtered": "variants"}
    # Only when no required input is connected does the first connected one count.
    assert bypass_assignment(ports, ["known_sites"]) == {"filtered": "known_sites"}
    assert bypass_assignment(ports, []) == {}


def test_a_main_input_of_another_kind_passes_nothing_at_all() -> None:
    """The shape of a variant caller: alignments in, calls out, a known-sites file beside them."""
    ports = BypassPorts(
        [("vcf", VCF_GZ), ("vcf_index", VCF_INDEX)],
        {
            "bam": BAM,
            "bam_index": BAI,
            "reference": FASTA,
            "dbsnp": frozenset({"VCF", "VCF_GZ"}),
            "dbsnp_index": VCF_INDEX,
        },
        required=frozenset({"bam", "bam_index", "reference"}),
    )

    # The known-sites file has the type of the calls, and is not the calls.
    assert bypass_assignment(ports, ["bam", "bam_index", "reference", "dbsnp", "dbsnp_index"]) == {}


def test_the_first_output_takes_the_main_input_of_an_equal_or_union_type() -> None:
    sort = BypassPorts(
        [("sorted_bam", BAM), ("report", HTML)], {"alignment": frozenset({"SAM", "BAM"})}, frozenset({"alignment"})
    )

    assert bypass_assignment(sort, ["alignment"]) == {"sorted_bam": "alignment"}


def test_any_is_a_type_of_its_own() -> None:
    def one(output: frozenset[str], source: frozenset[str]) -> dict[str, str]:
        return bypass_assignment(BypassPorts([("out", output)], {"value": source}, frozenset({"value"})), ["value"])

    assert one(ANY, ANY) == {"out": "value"}
    assert one(frozenset({"*"}), ANY) == {"out": "value"}
    # A selector of any type is not the BAM a typed output promises ...
    assert one(BAM, ANY) == {}
    # ... and a node that turns reads into "anything" is a transform.
    assert one(ANY, FASTQ) == {}


def test_mates_stay_on_their_own_outputs() -> None:
    trimmer = BypassPorts(
        [("trimmed_1", FASTQ), ("trimmed_2", FASTQ), ("singletons", FASTQ), ("report", HTML)],
        {"reads_1": FASTQ, "reads_2": FASTQ, "adapters": FASTA},
        required=frozenset({"reads_1"}),
    )

    assert bypass_assignment(trimmer, ["reads_1", "reads_2", "adapters"]) == {
        "trimmed_1": "reads_1",
        "trimmed_2": "reads_2",
    }
    # Single-end: the second output has no mate to carry.
    assert bypass_assignment(trimmer, ["reads_1", "adapters"]) == {"trimmed_1": "reads_1"}


def test_the_main_run_ends_where_the_inputs_stop_lining_up() -> None:
    outputs = [("out_1", FASTQ), ("out_2", FASTQ), ("out_3", FASTQ)]

    def assign(inputs: dict[str, frozenset[str]], connected: list[str]) -> dict[str, str]:
        return bypass_assignment(BypassPorts(outputs, inputs, frozenset({"r1"})), connected)

    # A connected input of another type between the mates ends the run.
    assert assign({"r1": FASTQ, "adapters": FASTA, "r2": FASTQ}, ["r1", "adapters", "r2"]) == {"out_1": "r1"}
    # An unconnected one of another type is not in the way.
    assert assign({"r1": FASTQ, "adapters": FASTA, "r2": FASTQ}, ["r1", "r2"]) == {"out_1": "r1", "out_2": "r2"}
    # An unconnected mate ends it too: the third input does not move up to the second output.
    assert assign({"r1": FASTQ, "r2": FASTQ, "singles": FASTQ}, ["r1", "singles"]) == {"out_1": "r1"}
    # "Exactly the main input's types": a union that merely contains it is another kind of port.
    assert assign({"r1": FASTQ, "r2": frozenset({"FASTQ", "FASTA"})}, ["r1", "r2"]) == {"out_1": "r1"}


def test_only_outputs_of_the_first_output_s_type_continue_the_pairing() -> None:
    ports = BypassPorts(
        [("trimmed_1", FASTQ), ("report", HTML), ("trimmed_2", FASTQ)],
        {"reads_1": FASTQ, "reads_2": FASTQ},
        frozenset({"reads_1"}),
    )

    assert bypass_assignment(ports, ["reads_1", "reads_2"]) == {"trimmed_1": "reads_1"}


@pytest.mark.parametrize("roleless", [FILE, ANY, frozenset({"STRING"})])
def test_ports_of_a_type_without_a_role_are_not_paired_by_position(roleless: frozenset[str]) -> None:
    """Two FILE inputs and two FILE outputs can be a table, a log and anything else."""
    ports = BypassPorts(
        [("outfile", roleless), ("errfile", roleless)],
        {"asequence": roleless, "bsequence": roleless},
        frozenset({"asequence", "bsequence"}),
    )

    assert bypass_assignment(ports, ["asequence", "bsequence"]) == {"outfile": "asequence"}


def test_a_connection_into_an_undeclared_port_is_any_and_comes_last() -> None:
    assert bypass_assignment(BypassPorts([("out", ANY)], {}), ["b", "a"]) == {"out": "a"}
    assert bypass_assignment(BypassPorts([("out", BAM)], {}), ["a"]) == {}
    declared_first = BypassPorts([("out", BAM)], {"alignment": BAM})
    assert bypass_assignment(declared_first, ["aaa_undeclared", "alignment"]) == {"out": "alignment"}


def _class(inputs: dict[str, Any], outputs: list[tuple[str, str]], **attributes: Any) -> type:
    """A node class with required *inputs*, ``(name, type)`` *outputs* and extra class attributes.

    An input is given as its type, or as the whole ``(type, options)`` declaration.
    """

    class Stub:
        RETURN_NAMES = tuple(name for name, _type in outputs)
        RETURN_TYPES = tuple(port_type for _name, port_type in outputs)

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {
                "required": {name: spec if isinstance(spec, tuple) else (spec, {}) for name, spec in inputs.items()},
                "optional": {},
            }

    for name, value in attributes.items():
        setattr(Stub, name, value)
    return Stub


def _assign(node_class: type, connected: list[str]) -> dict[str, str]:
    return bypass_assignment(bypass_ports({}, node_class, node_class.INPUT_TYPES()), connected)


def test_a_connected_parameter_is_not_the_main_input_while_a_port_is_connected() -> None:
    """A sample name or a thread count can be given a connection in the editor; it stays a setting."""
    sort = _class(
        {"sample_name": "STRING", "threads": "INT", "mode": (["fast", "exact"], {}), "alignment": "BAM"},
        [("sorted_bam", "BAM"), ("label", "STRING")],
    )

    assert _assign(sort, ["sample_name", "threads", "mode", "alignment"]) == {"sorted_bam": "alignment"}
    # With no port connected the parameter is all there is, and a name is not a BAM.
    assert _assign(sort, ["sample_name"]) == {}


def test_a_node_of_parameters_only_passes_its_first_connected_one() -> None:
    upper = _class({"text": "STRING", "suffix": "STRING"}, [("result", "STRING"), ("original", "STRING")])
    length = _class({"text": "STRING"}, [("length", "INT")])

    # Passed on, and not paired: the second text is not the second result.
    assert _assign(upper, ["text", "suffix"]) == {"result": "text"}
    assert _assign(length, ["text"]) == {}


def test_a_parameter_type_declared_as_a_port_counts_as_one() -> None:
    declared_first = {"sample_sheet": ("STRING", {"forceInput": True}), "alignment": "BAM"}

    assert _assign(_class(declared_first, [("sorted_bam", "BAM")]), ["sample_sheet", "alignment"]) == {}
    assert _assign(_class(declared_first, [("sheet", "STRING")]), ["sample_sheet", "alignment"]) == {
        "sheet": "sample_sheet"
    }


def test_a_declared_bypass_map_is_the_whole_rule() -> None:
    """A polisher takes reads first and the draft second; the draft is what it improves."""
    ports = {"reads": "FASTA", "draft": "FASTA", "model": "FILE"}
    undeclared = _class(ports, [("polished", "FASTA"), ("log", "FILE")])
    declared = _class(ports, [("polished", "FASTA"), ("log", "FILE")], BYPASS={"polished": "draft"})
    crossing_types = _class(ports, [("polished", "FASTA"), ("log", "FILE")], BYPASS={"log": "model", "polished": "draft"})
    nothing = _class(ports, [("polished", "FASTA"), ("log", "FILE")], BYPASS={})

    assert _assign(undeclared, ["reads", "draft", "model"]) == {"polished": "reads"}
    assert _assign(declared, ["reads", "draft", "model"]) == {"polished": "draft"}
    # The map decides, not the declared types or the declaration order; the result is in output order.
    assert list(_assign(crossing_types, ["reads", "draft", "model"]).items()) == [("polished", "draft"), ("log", "model")]
    # An output is filled only when the input it names is connected.
    assert _assign(declared, ["reads", "model"]) == {}
    # An empty map: this node is never passed through.
    assert _assign(nothing, ["reads", "draft", "model"]) == {}


def test_unknown_names_in_a_bypass_map_are_ignored_and_reported_once(caplog: pytest.LogCaptureFixture) -> None:
    node_class = _class(
        {"reads": "FASTQ"},
        [("trimmed", "FASTQ")],
        BYPASS={"trimmed": "reads", "trimmed_2": "reads", "report": "no_such_input"},
        NODE_ID="typo_trimmer",
    )

    with caplog.at_level(logging.WARNING, logger="bionodulo.workflow.ui_nodes"):
        assert _assign(node_class, ["reads"]) == {"trimmed": "reads"}
        assert _assign(node_class, ["reads"]) == {"trimmed": "reads"}

    reported = [record.getMessage() for record in caplog.records]
    assert reported == [
        "BYPASS of typo_trimmer names ports the node does not have; ignored:"
        " report <- no_such_input, trimmed_2 <- reads"
    ]


@pytest.mark.parametrize("flag", CONTROL_FLOW_FLAGS)
def test_a_control_flow_node_passes_nothing(flag: str) -> None:
    """Where a switch, a merge or a loop sends its data is decided when it runs, not by its port types."""
    plain = _class({"value": "ANY", "passthrough_data": "ANY"}, [("output_1", "ANY"), ("output_2", "ANY")])
    control = _class(
        {"value": "ANY", "passthrough_data": "ANY"}, [("output_1", "ANY"), ("output_2", "ANY")], **{flag: True}
    )
    opted_in = _class({"value": "ANY"}, [("output", "ANY")], BYPASS={"output": "value"}, **{flag: True})

    assert _assign(plain, ["value", "passthrough_data"]) == {"output_1": "value"}
    assert _assign(control, ["value", "passthrough_data"]) == {}
    # A control-flow class that says what it passes is taken at its word.
    assert _assign(opted_in, ["value"]) == {"output": "value"}


def test_a_subgraph_pairs_ports_of_the_same_name_first() -> None:
    def subgraph(inputs: list[tuple[str, str]], outputs: list[tuple[str, str]]) -> dict[str, Any]:
        return {
            "type": "subgraph",
            "params": {
                "input_ports": [{"name": name, "type": port_type} for name, port_type in inputs],
                "output_ports": [{"name": name, "type": port_type} for name, port_type in outputs],
            },
        }

    def assign(node: dict[str, Any], connected: list[str]) -> dict[str, str]:
        return bypass_assignment(bypass_ports(node, None, None), connected)

    named = subgraph([("aligned", "BAM"), ("reads", "FASTQ")], [("reads", "FASTQ"), ("sample", "BAM")])
    assert assign(named, ["aligned", "reads"]) == {"reads": "reads", "sample": "aligned"}
    # A shared name with types that do not fit is no pair.
    mistyped = subgraph([("reads", "FASTQ")], [("reads", "BAM")])
    assert assign(mistyped, ["reads"]) == {}
    # Names the editor gives never match: the main path rule alone applies.
    editor_made = subgraph(
        [("in__t__reads", "FASTQ"), ("in__t__adapters", "FASTA")], [("out__t__trimmed", "FASTQ"), ("out__t__report", "HTML")]
    )
    assert assign(editor_made, ["in__t__reads", "in__t__adapters"]) == {"out__t__trimmed": "in__t__reads"}


def test_a_bypass_that_passes_nothing_says_which_input_was_main_and_why_it_did_not_fit() -> None:
    def why(node_class: type, connected: list[str]) -> str:
        ports = bypass_ports({}, node_class, node_class.INPUT_TYPES())
        # Only asked when the rule fills nothing.
        assert bypass_assignment(ports, connected) == {}
        return why_bypass_passes_nothing(ports, connected)

    clip = _class({"input_bed": "BED", "input_bam": "BAM", "threads": "INT"}, [("clipped_bam", "BAM")])
    assert why(clip, ["input_bed", "input_bam", "threads"]) == "main input input_bed is BED, output clipped_bam needs BAM"
    # A parameter given a connection is not the main input while a port is connected.
    sort = _class({"threads": "INT", "alignment": ("SAM|BAM", {})}, [("sorted", "CRAM")])
    assert why(sort, ["threads", "alignment"]) == "main input alignment is BAM|SAM, output sorted needs CRAM"
    assert why(_class({"value": "ANY"}, [("out", "BAM")]), ["value"]) == "main input value is ANY, output out needs BAM"
    assert why(_class({"value": (["a", "b"], {})}, [("out", "BAM")]), ["value"]) == (
        "main input value has no type, output out needs BAM"
    )
    assert why(clip, []) == "no input carries a value"
    assert why(_class({"bam": "BAM"}, []), ["bam"]) == "it has no outputs"
    assert why(_class({"value": "ANY"}, [("out", "ANY")], ROUTES_FLOW=True), ["value"]) == (
        "a control-flow node passes nothing"
    )
    polish = _class({"reads": "FASTA", "draft": "FASTA"}, [("polished", "FASTA")], BYPASS={"polished": "draft"})
    assert why(polish, ["reads"]) == "it passes on only draft, and nothing is connected there"
    assert why(_class({"reads": "FASTA"}, [("polished", "FASTA")], BYPASS={}), ["reads"]) == (
        "this kind of node passes nothing when bypassed"
    )


# ---------------------------------------------------------------------------
# Runs: stubs, the real classes of the catalogue, and what the run says
# ---------------------------------------------------------------------------


class Files:
    """One of every file a pipeline step is handed in these tests."""

    RETURN_NAMES = ("r1", "r2", "bam", "bai", "fasta", "fai", "dict", "vcf_gz", "tbi", "gtf", "text", "bed")
    RETURN_TYPES = (
        "FASTQ", "FASTQ", "BAM", "BAI", "FASTA", "FASTA_INDEX", "SEQUENCE_DICTIONARY", "VCF_GZ", "VCF_INDEX", "GTF", "ANY",
        "BED",
    )  # fmt: skip
    VALUES = {
        "r1": "sample_R1.fastq.gz",
        "r2": "sample_R2.fastq.gz",
        "bam": "sample.bam",
        "bai": "sample.bam.bai",
        "fasta": "hg38.fa",
        "fai": "hg38.fa.fai",
        "dict": "hg38.dict",
        "vcf_gz": "dbsnp_156.vcf.gz",
        "tbi": "dbsnp_156.vcf.gz.tbi",
        "gtf": "gencode.v44.gtf",
        "text": "paired",
        "bed": "primers.bed",
    }

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": dict(self.VALUES)}


class Sink:
    RETURN_TYPES = ("ANY",)
    RETURN_NAMES = ("value",)
    received: dict[str, Any] = {}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"value": ("ANY", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, value: Any = None, **_: Any) -> dict[str, Any]:
        Sink.received[context.node_id] = value
        return {"outputs": {"value": value}}


class PairedTrim:
    """A paired-end trimmer: two read files in, two out, a report, and an adapter file beside them."""

    RETURN_TYPES = ("FASTQ", "FASTQ", "HTML")
    RETURN_NAMES = ("trimmed_r1", "trimmed_r2", "report")
    calls: list[str] = []

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"r1": ("FASTQ", {})},
            "optional": {"r2": ("FASTQ", {}), "adapters": ("FASTA", {}), "min_length": ("INT", {"default": 20})},
            "hidden": {},
        }

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        PairedTrim.calls.append(context.node_id)
        return {"outputs": {"trimmed_r1": "t1.fastq.gz", "trimmed_r2": "t2.fastq.gz", "report": "report.html"}}


class Polish:
    """Reads first, the draft assembly second; by its own map the draft is what goes through."""

    RETURN_TYPES = ("FASTA",)
    RETURN_NAMES = ("polished",)
    BYPASS = {"polished": "draft"}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {"reads": (("FASTA", "FASTQ"), {}), "draft": ("FASTA", {})}, "optional": {}, "hidden": {}}

    async def run(self, context: Any, **_: Any) -> dict[str, Any]:
        return {"outputs": {"polished": "polished.fa"}}


class Registry:
    """The stubs above, and the real classes of the catalogue by name."""

    def __init__(self) -> None:
        self._stubs: dict[str, type] = {"files": Files, "sink": Sink, "paired_trim": PairedTrim, "polish": Polish}
        self._real = NodeRegistry.create_isolated()

    def get(self, node_type: str) -> type | None:
        return self._stubs.get(node_type) or self._real.get(node_type)


@pytest.fixture(autouse=True)
def _reset_calls() -> None:
    Sink.received = {}
    PairedTrim.calls = []


def _node(node_id: str, node_type: str, params: dict[str, Any] | None = None, **ui: Any) -> dict[str, Any]:
    """A node as the editor saves it."""
    node: dict[str, Any] = {"id": node_id, "type": node_type, "position": [0, 0], "params": params or {}}
    if ui:
        node["ui"] = ui
    return node


def _edge(source: str, output: str, target: str, port: str) -> dict[str, Any]:
    return {"id": f"{source}.{output}-{target}.{port}", "from": {"node": source, "output": output}, "to": {"node": target, "input": port}}


def _executor(tmp_path: Path) -> WorkflowExecutor:
    return WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=Registry())


async def _run(tmp_path: Path, workflow: dict[str, Any]) -> tuple[dict[str, Any], list[tuple[str, dict[str, Any]]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    result = await _executor(tmp_path).execute(
        "run", workflow, force=True, emit=lambda event, data: events.append((event, data))
    )
    return result, events


def _logs(events: list[tuple[str, dict[str, Any]]], level: str) -> list[dict[str, Any]]:
    return [data for event, data in events if event == "log" and data.get("level") == level]


def _bypassed(node_id: str, node_type: str, fed: dict[str, str], reads: list[str]) -> dict[str, Any]:
    """``files -> node (bypassed) -> one sink per output in *reads*``; *fed* maps the node's inputs to file outputs."""
    return {
        "nodes": [
            _node("src", "files"),
            _node(node_id, node_type, None, bypassed=True),
            *[_node(f"after_{output}", "sink") for output in reads],
        ],
        "edges": [
            *[_edge("src", output, node_id, port) for port, output in fed.items()],
            *[_edge(node_id, output, f"after_{output}", "value") for output in reads],
        ],
    }


# The real classes the first rule handed the wrong file through: (type, what is
# connected, the output a later step reads).
WRONG_KIND: dict[str, tuple[str, dict[str, str], str]] = {
    "variant caller with known sites": (
        "gatk_haplotype_caller",
        {"bam": "bam", "bam_index": "bai", "reference": "fasta", "dbsnp": "vcf_gz", "dbsnp_index": "tbi"},
        "vcf",
    ),
    "somatic caller with a germline resource": (
        "mutect2",
        {
            "tumor_bam": "bam",
            "tumor_bam_index": "bai",
            "reference": "fasta",
            "germline_resource": "vcf_gz",
            "germline_resource_index": "tbi",
        },
        "vcf",
    ),
    "assembler with a reference annotation": ("stringtie", {"bam": "bam", "gtf": "gtf"}, "transcripts"),
    "switch with a selector and data": ("switch", {"value": "text", "passthrough_data": "bam"}, "output_1"),
}
# What the run log says about each of them.
WHY_NOTHING_PASSED: dict[str, str] = {
    "variant caller with known sites": "main input bam is BAM, output vcf needs VCF_GZ",
    "somatic caller with a germline resource": "main input tumor_bam is BAM, output vcf needs VCF_GZ",
    "assembler with a reference annotation": "main input bam is BAM|CRAM|SAM, output transcripts needs GTF",
    "switch with a selector and data": "a control-flow node passes nothing",
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(WRONG_KIND))
async def test_a_bypassed_step_of_another_kind_skips_what_reads_it(tmp_path: Path, name: str) -> None:
    node_type, fed, read = WRONG_KIND[name]
    workflow = _bypassed("step", node_type, fed, [read])
    registry = Registry()
    node_class = registry.get(node_type)
    assert node_class is not None

    # The rule, on the real class: no output is filled.
    assert bypass_assignment(bypass_ports(workflow["nodes"][1], node_class, node_class.INPUT_TYPES()), fed) == {}

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert result["node_results"]["step"] == {"status": "bypassed", "outputs": {}, "passed": {}}
    skipped = {"status": "skipped", "reason": "inactive_branch", "upstream": {"source_node": "step", "source_output": read}}
    assert result["node_results"][f"after_{read}"] == skipped
    assert Sink.received == {}
    # The run says so: a warning in the record and in the log ...
    (warning,) = result["metadata"]["warnings"]
    assert warning["node_id"] == "step" and warning["cause"] == "bypassed"
    assert warning["empty_outputs"] == [read] and warning["skipped_nodes"] == [f"after_{read}"]
    assert _logs(events, "warn") == [{"run_id": "run", "node_id": "step", "level": "warn", "message": warning["message"]}]
    # ... and the line every bypass writes, which says why nothing went through.
    (line,) = _logs(events, "info")
    assert line["node_id"] == "step"
    assert line["message"].startswith(f"Bypassed step: passed nothing on ({WHY_NOTHING_PASSED[name]}); left empty: ")
    assert read in line["message"].split("left empty: ")[1].split(", ")

    # The dry run plans the same.
    plan = await _executor(tmp_path / "plan").dry_run("plan", workflow)
    planned = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert planned["step"]["status"] == "bypassed" and planned["step"]["passed"] == {}
    assert read in planned["step"]["inactive_outputs"]
    assert {key: planned[f"after_{read}"][key] for key in ("status", "reason", "upstream")} == skipped


@pytest.mark.asyncio
async def test_the_line_of_a_bypass_that_passed_nothing_names_its_main_input(tmp_path: Path) -> None:
    """The primer clipper declares its BED before its BAM, so by the rule the BED is its main input."""
    workflow = _bypassed("clip", "samtools_ampliconclip", {"input_bed": "bed", "input_bam": "bam"}, ["clipped_bam"])

    result, events = await _run(tmp_path, workflow)

    why = "main input input_bed is BED, output clipped_bam needs BAM"
    message = f"Bypassed clip: passed nothing on ({why}); left empty: clipped_bam, primer_counts"
    assert _logs(events, "info") == [{"run_id": "run", "node_id": "clip", "level": "info", "message": message}]
    (event,) = [data for name, data in events if name == "node_bypass"]
    assert event["passed"] == {} and event["why_nothing_passed"] == why
    # The node's result keeps its shape; the run record keeps the line.
    assert result["node_results"]["clip"] == {"status": "bypassed", "outputs": {}, "passed": {}}
    assert [note["message"] for note in result["metadata"]["bypassed"]] == [message]
    assert result["node_results"]["after_clipped_bam"]["upstream"] == {"source_node": "clip", "source_output": "clipped_bam"}


def _merge_behind_an_if_else(branch: str, *, untaken_first: bool) -> dict[str, Any]:
    """``if`` takes its true branch, which ends in *branch*'s step, and not ``b``; both feed a Merge.

    ``use`` reads what the Merge hands on. *untaken_first* lists the
    connection from ``b`` into the Merge first.
    """
    taken_nodes, taken_edges, into_merge = {
        "muted": ([_node("a", "sink", None, muted=True)], [_edge("if", "true", "a", "value")], ("a", "value")),
        "bypassed and passing nothing": (
            [_node("a", "polish", None, bypassed=True)],
            [_edge("if", "true", "a", "reads")],
            ("a", "polished"),
        ),
        "muted one step before the Merge": (
            [_node("a", "sink", None, muted=True), _node("a2", "sink")],
            [_edge("if", "true", "a", "value"), _edge("a", "value", "a2", "value")],
            ("a2", "value"),
        ),
    }[branch]
    from_taken, from_untaken = (
        _edge(*into_merge, "m", "input_1" if untaken_first else "input_0"),
        _edge("b", "value", "m", "input_0" if untaken_first else "input_1"),
    )
    return {
        "nodes": [
            _node("src", "files"),
            _node("if", "if_condition", {"condition_mode": "not_empty", "compare_to": ""}),
            *taken_nodes,
            _node("b", "sink"),
            _node("m", "merge", {"num_inputs": 2, "strategy": "first_valid"}),
            _node("use", "sink"),
        ],
        "edges": [
            _edge("src", "text", "if", "value"),
            *taken_edges,
            _edge("if", "false", "b", "value"),
            *([from_untaken, from_taken] if untaken_first else [from_taken, from_untaken]),
            _edge("m", "merged", "use", "value"),
        ],
    }


# What the Merge names, and the nodes skipped because of ``a``.
MERGE_CAUSES: dict[str, tuple[dict[str, str], list[str]]] = {
    "muted": ({"source_node": "a", "source_output": "value"}, ["m", "use"]),
    "bypassed and passing nothing": ({"source_node": "a", "source_output": "polished"}, ["m", "use"]),
    "muted one step before the Merge": ({"source_node": "a2", "source_output": "value"}, ["a2", "m", "use"]),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("untaken_first", [False, True], ids=["taken-edge-first", "untaken-edge-first"])
@pytest.mark.parametrize("branch", sorted(MERGE_CAUSES))
async def test_a_merge_without_input_names_the_mute_or_bypass_whatever_the_edge_order(
    tmp_path: Path, branch: str, untaken_first: bool
) -> None:
    """The branch an if/else did not take is ordinary control flow; the mute or bypass on the other one is the cause."""
    named, skipped_because = MERGE_CAUSES[branch]
    workflow = _merge_behind_an_if_else(branch, untaken_first=untaken_first)

    result, events = await _run(tmp_path, workflow)

    assert result["node_results"]["b"]["upstream"] == {"source_node": "if", "source_output": "false"}
    assert result["node_results"]["m"] == {"status": "skipped", "reason": "inactive_branch", "upstream": named}
    assert result["node_results"]["use"]["upstream"] == {"source_node": "m", "source_output": "merged"}
    assert Sink.received == {}
    (warning,) = result["metadata"]["warnings"]
    assert warning["node_id"] == "a" and warning["skipped_nodes"] == skipped_because
    assert [line["message"] for line in _logs(events, "warn")] == [warning["message"]]


@pytest.mark.asyncio
async def test_a_bypassed_paired_end_trimmer_keeps_the_mates_apart_and_says_so(tmp_path: Path) -> None:
    workflow = _bypassed(
        "trim", "paired_trim", {"r1": "r1", "r2": "r2", "adapters": "fasta"}, ["trimmed_r1", "trimmed_r2", "report"]
    )

    result, events = await _run(tmp_path, workflow)

    assert PairedTrim.calls == []
    passed = {"trimmed_r1": "r1", "trimmed_r2": "r2"}
    outputs = {"trimmed_r1": "sample_R1.fastq.gz", "trimmed_r2": "sample_R2.fastq.gz"}
    assert result["node_results"]["trim"] == {"status": "bypassed", "outputs": outputs, "passed": passed}
    assert Sink.received == {"after_trimmed_r1": "sample_R1.fastq.gz", "after_trimmed_r2": "sample_R2.fastq.gz"}
    assert result["node_results"]["after_report"]["upstream"] == {"source_node": "trim", "source_output": "report"}

    message = "Bypassed trim: trimmed_r1 carries src.r1, trimmed_r2 carries src.r2; left empty: report"
    assert _logs(events, "info") == [{"run_id": "run", "node_id": "trim", "level": "info", "message": message}]
    # The event, the node's result and the stored record carry the same map.
    assert [data for event, data in events if event == "node_bypass"] == [
        {
            "run_id": "run",
            "node_id": "trim",
            "outputs": outputs,
            "passed": passed,
            "inactive_outputs": ["report"],
            "scope": "outer",
        }
    ]
    assert result["metadata"]["bypassed"] == [
        {"node_id": "trim", "passed": passed, "empty_outputs": ["report"], "message": message}
    ]


@pytest.mark.asyncio
async def test_the_real_paired_end_and_sort_classes_pass_their_main_input_on(tmp_path: Path) -> None:
    bbduk = _bypassed(
        "bbduk", "bbtools_bbduk", {"read1": "r1", "read2": "r2"}, ["forward_unmatched", "reverse_unmatched", "stats"]
    )
    sort = _bypassed("sort", "samtools_sort", {"alignment": "bam"}, ["sorted_bam"])

    paired, paired_events = await _run(tmp_path / "bbduk", bbduk)
    sorted_run, sorted_events = await _run(tmp_path / "sort", sort)

    assert paired["node_results"]["bbduk"]["passed"] == {"forward_unmatched": "read1", "reverse_unmatched": "read2"}
    assert paired["node_results"]["bbduk"]["outputs"] == {
        "forward_unmatched": "sample_R1.fastq.gz",
        "reverse_unmatched": "sample_R2.fastq.gz",
    }
    assert paired["node_results"]["after_stats"]["status"] == "skipped"
    (paired_line,) = _logs(paired_events, "info")
    assert paired_line["message"].startswith(
        "Bypassed bbduk: forward_unmatched carries src.r1, reverse_unmatched carries src.r2; left empty: "
    )

    assert sorted_run["node_results"]["sort"] == {
        "status": "bypassed",
        "outputs": {"sorted_bam": "sample.bam"},
        "passed": {"sorted_bam": "alignment"},
    }
    assert Sink.received["after_sorted_bam"] == "sample.bam"
    assert [line["message"] for line in _logs(sorted_events, "info")] == [
        "Bypassed sort: sorted_bam carries src.bam"
    ]
    assert "warnings" not in sorted_run["metadata"]


@pytest.mark.asyncio
async def test_a_class_with_a_bypass_map_passes_exactly_what_the_map_names(tmp_path: Path) -> None:
    workflow = _bypassed("polish", "polish", {"reads": "r1", "draft": "fasta"}, ["polished"])

    result, events = await _run(tmp_path, workflow)

    assert result["node_results"]["polish"] == {
        "status": "bypassed",
        "outputs": {"polished": "hg38.fa"},
        "passed": {"polished": "draft"},
    }
    assert Sink.received == {"after_polished": "hg38.fa"}
    assert [line["message"] for line in _logs(events, "info")] == ["Bypassed polish: polished carries src.fasta"]


@pytest.mark.asyncio
async def test_the_dry_run_shows_what_a_bypass_will_pass_on(tmp_path: Path) -> None:
    workflow = _bypassed("trim", "paired_trim", {"r1": "r1", "r2": "r2"}, ["trimmed_r1", "trimmed_r2", "report"])

    plan = await _executor(tmp_path).dry_run("plan", workflow)

    planned = {entry["node_id"]: entry for entry in plan["nodes"]}
    assert planned["trim"]["status"] == "bypassed"
    assert planned["trim"]["passed"] == {"trimmed_r1": "r1", "trimmed_r2": "r2"}
    assert planned["trim"]["inactive_outputs"] == ["report"]
    assert "status" not in planned["after_trimmed_r2"]
    assert planned["after_report"]["status"] == "skipped"


@pytest.mark.asyncio
async def test_a_bypassed_node_in_a_loop_body_writes_its_line_once(tmp_path: Path) -> None:
    workflow = {
        "nodes": [
            {"id": "loop", "type": "foreach", "inputs": {"items": {"value": ["S1", "S2", "S3"]}}},
            _node("tap", "sink", None, bypassed=True),
            _node("after", "sink"),
        ],
        "edges": [
            _edge("loop", "iteration", "tap", "value"),
            _edge("tap", "value", "loop", "body_result"),
            _edge("loop", "results", "after", "value"),
        ],
    }

    result, events = await _run(tmp_path, workflow)

    assert result["status"] == "completed"
    assert Sink.received == {"after": ["S1", "S2", "S3"]}
    assert len([data for event, data in events if event == "node_bypass"]) == 3
    assert [line["message"] for line in _logs(events, "info")] == ["Bypassed tap: value carries loop.iteration"]
    assert [note["node_id"] for note in result["metadata"]["bypassed"]] == ["tap"]


@pytest.mark.asyncio
async def test_a_bypassed_node_fed_by_a_subgraph_port_names_that_input(tmp_path: Path) -> None:
    port = {"innerNodeId": "t", "type": "FASTQ"}
    subgraph = _node(
        "sub",
        "subgraph",
        {
            "workflow": {"nodes": [_node("t", "paired_trim", None, bypassed=True)], "edges": []},
            "input_ports": [{"name": "reads", "innerSlot": "r1", **port}],
            "output_ports": [{"name": "trimmed", "innerSlot": "trimmed_r1", **port}],
        },
    )
    workflow = {
        "nodes": [_node("src", "files"), subgraph, _node("after", "sink")],
        "edges": [_edge("src", "r1", "sub", "reads"), _edge("sub", "trimmed", "after", "value")],
    }

    result, events = await _run(tmp_path, workflow)

    assert Sink.received == {"after": "sample_R1.fastq.gz"}
    # The inner run writes the line; it reaches the log tagged with the subgraph it is in.
    assert _logs(events, "info") == [
        {
            "run_id": "run",
            "node_id": "t",
            "level": "info",
            "message": "Bypassed t: trimmed_r1 carries input r1; left empty: report, trimmed_r2",
            "scoped_id": "sub/t",
            "subgraph_path": "sub",
        }
    ]
    assert "bypassed" not in result["metadata"]


@pytest.mark.asyncio
async def test_the_stored_run_log_shows_what_a_bypass_passed_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    workflow = _bypassed("trim", "paired_trim", {"r1": "r1", "r2": "r2"}, ["trimmed_r1", "trimmed_r2", "report"])
    result = await _executor(tmp_path).execute("run_bypassed", workflow, force=True)
    assert result["status"] == "completed"

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_bypassed/logs").json()

    closing = [(line["node_id"], line["level"], line["message"]) for line in body["logs"][-3:]]
    assert closing == [
        ("trim", "info", "Bypassed trim: trimmed_r1 carries src.r1, trimmed_r2 carries src.r2; left empty: report"),
        (
            "trim",
            "warn",
            'Bypassed node "trim" left its output report empty (a bypassed node passes on its main input only).'
            " 1 node was skipped because of it: after_report.",
        ),
        ("engine", "success", "Workflow completed"),
    ]
    assert body["logs"][-3]["timestamp"] == body["finished_at"]


def _subgraph(node_id: str, inner: dict[str, Any], inner_node_id: str) -> dict[str, Any]:
    """A subgraph node around *inner*, whose reads go into *inner_node_id*'s r1 and come out of its trimmed_r1."""
    port = {"innerNodeId": inner_node_id, "type": "FASTQ"}
    return _node(
        node_id,
        "subgraph",
        {
            "workflow": inner,
            "input_ports": [{"name": "reads", "innerSlot": "r1", **port}],
            "output_ports": [{"name": "trimmed", "innerSlot": "trimmed_r1", **port}],
        },
    )


@pytest.mark.asyncio
async def test_the_stored_run_log_shows_a_bypass_inside_a_subgraph(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The inner run writes the line to its own metadata; the outer one keeps it for the log read after a reload."""
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    inner = {"nodes": [_node("t", "paired_trim", None, bypassed=True)], "edges": []}
    # The same subgraph, unfed, one level deeper: its line comes up with the whole path.
    nested = {"nodes": [_subgraph("deep", inner, "t")], "edges": []}
    workflow = {
        "nodes": [
            _node("src", "files"),
            _subgraph("sub", inner, "t"),
            _node("nest", "subgraph", {"workflow": nested, "input_ports": [], "output_ports": []}),
            _node("after", "sink"),
        ],
        "edges": [_edge("src", "r1", "sub", "reads"), _edge("sub", "trimmed", "after", "value")],
    }
    result = await _executor(tmp_path).execute("run_subgraph_bypass", workflow, force=True)
    assert result["status"] == "completed"
    assert "bypassed" not in result["metadata"]

    with TestClient(create_app()) as client:
        body = client.get("/api/runs/run_subgraph_bypass/logs").json()
        only_sub = client.get("/api/runs/run_subgraph_bypass/logs", params={"node_id": "sub"}).json()

    line = "Bypassed t: trimmed_r1 carries input r1; left empty: report, trimmed_r2"
    kept = [
        (entry["node_id"], entry["level"], entry["message"], entry.get("subgraph_path"), entry.get("inner_node_id"))
        for entry in body["logs"]
        if "subgraph_path" in entry
    ]
    unfed = "Bypassed t: passed nothing on (no input carries a value); left empty: report, trimmed_r1, trimmed_r2"
    # Each with its subgraph node's section, in the order the two ran.
    assert sorted(kept) == [("nest", "info", unfed, "nest.deep", "t"), ("sub", "info", line, "sub", "t")]
    # The line is the subgraph node's: it comes with that node's log, right after its status line.
    sub_lines = [entry["message"] for entry in only_sub["logs"]]
    assert sub_lines[:2] == ["Node completed", line]
