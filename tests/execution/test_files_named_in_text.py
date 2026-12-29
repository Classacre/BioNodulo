"""A step runs again after any file it reads was changed, also one that no input is the path of.

Such a file is named inside a longer text (``table.tsv:column``, a list, JSON,
a command), lies beside an input (the index of a BAM file) or stands in a file
that lists it. A node class says so, and the key of the step holds what the
file holds. A path relative to the workspace is found in every file field.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest

import bionodulo.execution.cache as cache
from bionodulo.execution.cache import CacheStore
from bionodulo.execution.engine.inputs import file_parameter_names, refuse_app_files, resolve_file_paths
from bionodulo.execution.engine.node_policy import node_cache_key
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.base import BaseNode
from bionodulo.core.files_read import TEXT_SHAPES, beside, each_path, listed_in, paths_in, text_shapes
from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.executor_doubles import StubRegistry

MIB = 1024 * 1024


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A workspace, with the app started in another folder."""
    (tmp_path / "program").mkdir()
    monkeypatch.chdir(tmp_path / "program")
    (tmp_path / "ws" / "data").mkdir(parents=True)
    return tmp_path / "ws"


@pytest.fixture
def engine(workspace: Path) -> Any:
    """An executor of the shipped steps."""
    executor = WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace.parent / "cache", registry=shared_builtin_registry(),
    )
    yield executor
    executor.cache.close()


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def key_of(executor: WorkflowExecutor, node_class: type, values: dict[str, Any]) -> str | None:
    return node_cache_key(
        executor, node_type=node_class.NODE_ID, node_class=node_class, params=dict(values), inputs={}, upstream_keys={},
    )


async def outcome(executor: WorkflowExecutor, node_type: str, params: dict[str, Any]) -> tuple[str, Any]:
    """How the step ended and what it handed on; the dry run just before must have foretold it, with the same key."""
    workflow = {"nodes": [{"id": "n", "type": node_type, "params": params}], "edges": []}
    planned = (await executor.dry_run("plan", workflow))["nodes"][0]["cache"]
    result = await executor.execute("run", workflow, options={"embed_provenance": False})
    done = result["node_results"]["n"]
    assert (planned["hit"], planned["key"]) == (done["status"] == "cached", done.get("cache_key"))
    return done["status"], done.get("outputs") or done.get("error")


# ---------------------------------------------------------------------------
# The steps of the library
# ---------------------------------------------------------------------------

# For each step that says it reads such files: the values that name one, where
# {data} is a folder of the workspace, and the file in it that is changed.
IN_TEXT: dict[str, tuple[dict[str, Any], str]] = {
    "abyss-pe": ({"libraries": [{"type": "lib", "reads": ["{data}/r1.fq", "{data}/r2.fq"]}]}, "r2.fq"),
    "abyss_pe": ({"libraries": '[{"type": "lib", "reads": ["{data}/r1.fq", "{data}/r2.fq"]}]'}, "r2.fq"),
    "ai_report_generator": ({"additional_files": "{data}/a.txt, {data}/b.txt"}, "b.txt"),
    "annotate_vcf": ({"header_lines": "-\n{data}/lines,1.hdr"}, "lines,1.hdr"),
    "barcode_splitter": ({"flexible_seqfiles": [{"input": "{data}/r1.fq", "readtype": "single"}]}, "r1.fq"),
    "campaign_config_builder": ({"targets": "one\t{data}/one.fa\ntwo {data}/two x.fa"}, "two x.fa"),
    "cherri_train": ({"experiments": '[{"exp_name": "e", "genome_fasta": "{data}/g.fa"}]'}, "g.fa"),
    "chromap": ({"paired_collection": {"forward": "{data}/r1.fq", "reverse": "{data}/r2.fq"}}, "r2.fq"),
    "cite_seq_count": ({"input_collection": {"forward": "{data}/r1.fq", "reverse": "{data}/r2.fq"}}, "r2.fq"),
    "collection_column_join": ({"input_tabular": "{data}/a.tsv,{data}/b.tsv"}, "b.tsv"),
    "compare_results": ({"result_a": "{data}/a.tsv", "result_b": "{data}/b.tsv"}, "b.tsv"),
    "cooler": ({"input_data": "{data}/m.mcool::/resolutions/1000", "mode": "balance"}, "m.mcool"),
    "cooltools_compartments": ({"cooler_uri": "{data}/m.mcool::/resolutions/1000"}, "m.mcool"),
    "cooltools_insulation": ({"cooler_uri": "{data}/m.mcool::/resolutions/1000"}, "m.mcool"),
    "csvtk_sort": ({"levels": "size:{data}/size.txt,name:{data}/name.txt"}, "name.txt"),
    "data_validator": ({"input": "{data}/a.tsv"}, "a.tsv"),
    "dss_dmr": ({"methylation_files": "{data}/a.tsv\n{data}/b.tsv"}, "b.tsv"),
    "hyphy_relax": ({"input_data_and_tree": [{"input_file": "{data}/a.fa", "input_nhx": "{data}/a.nwk"}]}, "a.nwk"),
    "paired_stats": ({"values_a": "{data}/a.tsv:v", "values_b": "{data}/b.tsv:v"}, "b.tsv"),
    "seqsero2": ({"input_collection": {"forward": "{data}/r1.fq", "reverse": "{data}/r2.fq"}}, "r1.fq"),
    "taxonkit_cami_filter": ({"taxids_file": "{data}/a.txt,{data}/b.txt"}, "b.txt"),
    "unikmer_locate": ({"genome": "{data}/a.fa,{data}/b.fa"}, "b.fa"),
    "unikmer_map": ({"genome": "{data}/a.fa,{data}/b.fa"}, "a.fa"),
    "unikmer_view": ({"genome": "{data}/a.fa,{data}/b.fa"}, "a.fa"),
    # Lists of paths in inputs whose type is a file already.
    "html_report": ({"title": "t", "images": "{data}/p.png,{data}/q.png"}, "q.png"),
    "pdf_report": ({"title": "t", "tables": "{data}/a.csv, {data}/b.csv"}, "a.csv"),
    "phylogenetic_tree_builder": ({"tree_files": "{data}/a.nwk\n{data}/b.nwk"}, "b.nwk"),
    "gridss": ({"bams": "{data}/a.bam,{data}/b.bam"}, "b.bam"),
    # Each EMBOSS program takes the address of a sequence, which may name its format and its entry.
    "emboss_transeq": ({"sequence": "fasta::{data}/a.fa:seq1"}, "a.fa"),
    "emboss_revseq": ({"sequence": "{data}/a.fa:seq1[1:20]"}, "a.fa"),
    "emboss_seqret": ({"sequence": "@{data}/a.txt"}, "a.txt"),
    "emboss_mwcontam": ({"files": "{data}/a.txt,{data}/b.txt"}, "b.txt"),
}
# A command or a script works in the step's own folder: only a full path in it names a file of the workspace.
IN_COMMANDS: dict[str, tuple[dict[str, Any], str]] = {
    "deepvariant": ({"regions": "chr1 {data}/more.bed"}, "more.bed"),
    "generic_command": ({"command": "sort -k1 '{data}/a b.tsv' | head > o"}, "a b.tsv"),
    "r_plot": ({"custom_script": 'd <- read.csv("{data}/a.csv")'}, "a.csv"),
    "r_script": ({"args": "--table={data}/a.tsv --n 3"}, "a.tsv"),
    "seqkit_bam": ({"tool": "{AlnContext: {Ref: '{data}/ref.fa', Upstream: -100}}"}, "ref.fa"),
}
BESIDE: dict[str, tuple[dict[str, Any], str]] = {
    "bcftools_roh": ({"af_file": "{data}/af.tsv.gz"}, "af.tsv.gz.tbi"),
    "bmtagger": ({"reference": "{data}/hg38"}, "hg38.bitmask"),
    "bwameth": ({"reference_path": "{data}/ref.fa"}, "ref.fa.bwameth.c2t.pac"),
    "centrifuge": ({"db": "{data}/p"}, "p.3.cf"),
    "clair3": ({"bam": "{data}/a.bam", "reference": "{data}/ref.fa"}, "a.bam.bai"),
    "cutesv": ({"bam": "{data}/a.bam"}, "a.bai"),
    "deepvariant": ({"bam": "{data}/a.bam", "reference": "{data}/ref.fa"}, "ref.fa.fai"),
    "magicblast": ({"database": "{data}/nt"}, "nt.00.nsq"),
    "melt_mobile_elements": ({"bam": "{data}/a.bam"}, "a.bam.bai"),
    "platypus": ({"bam": "{data}/a.bam,{data}/b.bam"}, "b.bam.bai"),
    "smoove": ({"bam": "{data}/a.bam"}, "a.bam.csi"),
    "sniffles2": ({"bam": "{data}/a.bam"}, "a.bam.bai"),
    "sniffles2_call": ({"bam": "{data}/a.bam"}, "a.bam.bai"),
    "som.py": ({"reference_path": "{data}/ref.fa"}, "ref.fa.fai"),
    "strelka2": ({"bam": "{data}/a.bam", "normal_bam": "{data}/n.bam"}, "n.bam.bai"),
    "svim": ({"bam": "{data}/a.bam"}, "a.bam.bai"),
    "tabix_query": ({"bgzf": "{data}/a.bed.gz"}, "a.bed.gz.tbi"),
    "vcflib_vcffilter": ({"input": "{data}/a.vcf.gz", "region": "chr1"}, "a.vcf.gz.tbi"),
}
LISTED: dict[str, tuple[dict[str, Any], str, dict[str, str]]] = {
    "accession_gate": (
        {"manifest": "{data}/m.tsv"}, "reads.fq", {"m.tsv": "accession\tsha256\tfile\nERR1\tabc\treads.fq\n"},
    ),
    "biapy": ({"config_path": "{data}/c.yaml"}, "cell.tif", {"c.yaml": "DATA:\n  TEST:\n    PATH: {data}/cell.tif\n"}),
    "cat_bins": ({"db_src": "history", "cat_db": "{data}/cat_db.txt"}, "taxonomy/nodes.dmp", {"cat_db.txt": "CAT"}),
    "cat_contigs": ({"db_src": "history", "cat_db": "{data}/cat_db.txt"}, "CAT_database/a.dmnd", {"cat_db.txt": "CAT"}),
    "generic_command": ({"command": "cat a.tsv", "working_dir": "{data}"}, "a.tsv", {}),
    "pangenome_gene": ({"annotations": "{data}/list.txt"}, "one.gff", {"list.txt": "{data}/one.gff\n{data}/two.gff\n"}),
    # The second file of a pair, which the tool finds by the name of the first.
    "seqfu_trim": ({"r1": "{data}/x_R1.fastq"}, "x_R2.fastq", {"x_R1.fastq": "@r\nA\n+\nI\n"}),
    "platypus": ({"bam": "{data}/bams.txt"}, "one.bam.bai", {"bams.txt": "{data}/one.bam\n"}),
    "emboss_seqret": ({"sequence": "@{data}/list.txt"}, "b.fa", {"list.txt": "{data}/a.fa\nfasta::{data}/b.fa:s\n"}),
}


def filled(value: Any, data: str) -> Any:
    if isinstance(value, dict):
        return {name: filled(item, data) for name, item in value.items()}
    if isinstance(value, list):
        return [filled(item, data) for item in value]
    return value.replace("{data}", data)


def keys_around_a_change(engine: WorkflowExecutor, node_type: str, values: dict[str, Any], file: Path) -> tuple[Any, ...]:
    """The key with the file as it was, asked twice, after the file was changed, and as it was again."""
    node_class = builtin_node_class(node_type)
    write(file, "one")
    keys = [key_of(engine, node_class, values), key_of(engine, node_class, values)]
    write(file, "two")
    keys.append(key_of(engine, node_class, values))
    write(file, "one")
    return (*keys, key_of(engine, node_class, values))


@pytest.mark.parametrize("written", ["in full", "relative", "relative, started in the workspace"])
@pytest.mark.parametrize("node_type", sorted(IN_TEXT))
def test_a_file_inside_a_text_is_part_of_the_key(
    engine: WorkflowExecutor, workspace: Path, monkeypatch: pytest.MonkeyPatch, node_type: str, written: str,
) -> None:
    values, name = IN_TEXT[node_type]
    if written.endswith("workspace"):
        monkeypatch.chdir(workspace)
    data = (workspace / "data").as_posix() if written == "in full" else "data"
    for other in ("r1.fq", "r2.fq", "a.tsv", "b.tsv", "a.txt", "one.fa", "g.fa", "a.fa", "b.fa", "size.txt", "a.nwk", "b.nwk",
                  "p.png", "b.csv", "a.bam", "ref.fa"):
        write(workspace / "data" / other, "another file")

    first, again, changed, as_before = keys_around_a_change(engine, node_type, filled(values, data), workspace / "data" / name)

    assert first is not None
    assert first == again == as_before != changed


@pytest.mark.parametrize("node_type", sorted(IN_COMMANDS))
def test_a_file_in_a_command_or_a_script_is_part_of_the_key(
    engine: WorkflowExecutor, workspace: Path, node_type: str
) -> None:
    values, name = IN_COMMANDS[node_type]
    given = filled(values, (workspace / "data").as_posix())

    first, again, changed, _ = keys_around_a_change(engine, node_type, given, workspace / "data" / name)

    assert first is not None and first == again != changed
    # The step is handed the command as the person wrote it.
    relative = filled(values, "data")
    assert resolve_file_paths(workspace, builtin_node_class(node_type), relative) == relative


@pytest.mark.parametrize("data", ["in full", "data"])
@pytest.mark.parametrize("node_type", sorted(BESIDE))
def test_an_index_beside_an_input_is_part_of_the_key(
    engine: WorkflowExecutor, workspace: Path, node_type: str, data: str
) -> None:
    values, name = BESIDE[node_type]
    for other in ("af.tsv.gz", "ref.fa", "a.bam", "b.bam", "n.bam", "a.bed.gz", "a.vcf.gz", "p.txt"):
        write(workspace / "data" / other, "the input itself")
    prefix = data == "data" and node_type in ("bmtagger", "centrifuge", "magicblast")
    given = filled(values, (workspace / "data").as_posix() if data == "in full" else data)

    first, again, changed, _ = keys_around_a_change(engine, node_type, given, workspace / "data" / name)

    if prefix:
        # What the files of a database begin with is itself no file: written relative it is not found, and the step says so.
        assert first is changed is None
    else:
        assert first is not None and first == again != changed
        (workspace / "data" / name).unlink()
        assert key_of(engine, builtin_node_class(node_type), given) not in (None, first, changed)


@pytest.mark.parametrize("node_type", sorted(LISTED))
def test_a_file_that_another_file_names_is_part_of_the_key(
    engine: WorkflowExecutor, workspace: Path, node_type: str
) -> None:
    values, name, files = LISTED[node_type]
    data = (workspace / "data").as_posix()
    for sheet, text in files.items():
        write(workspace / "data" / sheet, filled(text, data))

    first, again, changed, _ = keys_around_a_change(engine, node_type, filled(values, data), workspace / "data" / name)

    assert first is not None and first == again != changed


@pytest.mark.parametrize("listed", ["@{data}/inner.txt", "list::{data}/inner.txt"])
def test_a_file_of_an_emboss_list_inside_a_list_is_part_of_the_key(
    engine: WorkflowExecutor, workspace: Path, listed: str
) -> None:
    data = workspace / "data"
    # The inner list also names itself and the outer one: each is read once.
    write(data / "outer.txt", f"{data}/a.fa\n{listed.format(data=data)}\n")
    write(data / "inner.txt", f"fasta::{data}/b.fa:s[1:20]\n@{data}/inner.txt\n@{data}/outer.txt\n")
    write(data / "a.fa", ">s\nACGT\n")
    values = {"sequence": f"@{data}/outer.txt"}

    first, again, changed, as_before = keys_around_a_change(engine, "emboss_seqret", values, data / "b.fa")
    write(data / "no-list-names-it.fa", ">s\nTTTT\n")

    assert first is not None
    assert first == again == as_before != changed
    assert key_of(engine, builtin_node_class("emboss_seqret"), values) == first


def test_every_step_of_the_library_that_says_so_has_a_case_above() -> None:
    declares: dict[str, set[str]] = {"text": set(), "beside": set(), "other": set()}
    for node_type, node_class in shared_builtin_registry().all().items():
        types = node_class.INPUT_TYPES()
        inputs = {name for section in types.values() for name in section}
        if shapes := text_shapes(node_class):
            if set(shapes.values()) != {"address"}:
                declares["text"].add(node_type)
            assert set(shapes) <= inputs and set(shapes.values()) <= set(TEXT_SHAPES), node_type
        if node_class.FILES_BESIDE:
            declares["beside"].add(node_type)
            assert set(node_class.FILES_BESIDE) <= inputs, node_type
        if getattr(node_class.OTHER_FILES_READ, "__func__", None) is not BaseNode.OTHER_FILES_READ.__func__:
            if not node_type.startswith("emboss_"):
                declares["other"].add(node_type)

    assert declares["text"] <= IN_TEXT.keys() | IN_COMMANDS.keys()
    assert declares["beside"] == BESIDE.keys()
    assert declares["other"] == {node_type for node_type in LISTED if not node_type.startswith("emboss_")}


# ---------------------------------------------------------------------------
# Real steps, in the run and in the dry run
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("written", ["{data}", "data"])
async def test_paired_stats_reads_a_corrected_table_again(engine: WorkflowExecutor, workspace: Path, written: str) -> None:
    data = written.replace("{data}", (workspace / "data").as_posix())
    table = write(workspace / "data" / "a.tsv", "v\n1\n2\n3\n4\n5\n")
    write(workspace / "data" / "b.tsv", "v\n1\n3\n2\n5\n7\n")
    params = {"values_a": f"{data}/a.tsv:v", "values_b": f"{data}/b.tsv:v"}

    async def mean_and_status() -> tuple[str, float]:
        status, outputs = await outcome(engine, "paired_stats", params)
        return status, json.loads(Path(outputs["stats"]).read_text(encoding="utf-8"))["effect_mean_a"]

    assert await mean_and_status() == ("completed", 3.0)
    assert await mean_and_status() == ("cached", 3.0)
    write(table, "v\n6\n2\n3\n4\n5\n")
    assert await mean_and_status() == ("completed", 4.0)


@pytest.mark.asyncio
@pytest.mark.parametrize(("node_type", "values", "name"), [
    ("html_report", {"title": "t", "tables": "{data}/a.csv,{data}/b.csv"}, "b.csv"),
    ("campaign_config_builder", {"targets": "one\t{data}/one.fa"}, "one.fa"),
])
@pytest.mark.parametrize("written", ["{data}", "data"])
async def test_so_do_steps_with_a_list_and_with_rows(
    engine: WorkflowExecutor, workspace: Path, node_type: str, values: dict[str, str], name: str, written: str,
) -> None:
    write(workspace / "data" / "a.csv", "x,y\n1,2\n")
    file = write(workspace / "data" / name, ">s\nATGAAATAA\n" if name.endswith(".fa") else "x,y\n3,4\n")
    params = filled(values, written.replace("{data}", (workspace / "data").as_posix()))

    assert [(await outcome(engine, node_type, params))[0] for _ in range(2)] == ["completed", "cached"]
    write(file, ">s\nATGCCCTAA\n" if name.endswith(".fa") else "x,y\n5,6\n")
    assert [(await outcome(engine, node_type, params))[0] for _ in range(2)] == ["completed", "cached"]


@pytest.mark.asyncio
async def test_a_path_in_a_text_that_leads_nowhere_is_never_answered_with_an_older_result(
    engine: WorkflowExecutor, workspace: Path
) -> None:
    status, said = await outcome(engine, "campaign_config_builder", {"targets": "one\tdata/gone.fa"})
    assert status == "failed" and "gone.fa" in str(said)
    assert key_of(engine, builtin_node_class("campaign_config_builder"), {"targets": "one\tdata/gone.fa"}) is None
    # Numbers and JSON typed into the same field are no paths.
    paired = builtin_node_class("paired_stats")
    assert key_of(engine, paired, {"values_a": "1,2,3", "values_b": "[1, 2, 4]"}) is not None


# ---------------------------------------------------------------------------
# What a node author may declare
# ---------------------------------------------------------------------------


class Reads(BaseNode):
    NODE_ID = "reads"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("text",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {},
            "optional": {
                "table": ("TSV", {}), "folder": ("DIRECTORY", {}), "either": (("FASTA", "FILE"), {}),
                "several": ("BAM,CRAM", {}), "matrix": ("FILE", {"default": "BLOSUM62"}),
                "anything": ("ANY", {}), "out_dir": ("DIRECTORY", {}), "note": ("STRING", {}), "data": ("JSON", {}),
            },
        }

    async def run(self, **given: Any) -> dict[str, Any]:
        return {"outputs": {"text": " ".join(f"{name}={given[name]}" for name in sorted(given) if name != "context")}}


def test_an_unknown_shape_is_refused_when_the_node_is_registered() -> None:
    class Misspelt(Reads):
        NODE_ID = "misspelt"
        FILES_IN_TEXT = {"note": "colon"}

    with pytest.raises(ValueError, match=r"misspelt\.FILES_IN_TEXT\['note'\] must be one of: path, list"):
        NodeRegistry.create_isolated().register(Misspelt)


def test_a_node_that_cannot_say_what_it_reads_runs_without_a_key(engine: WorkflowExecutor) -> None:
    class Fails(Reads):
        @classmethod
        def OTHER_FILES_READ(cls, inputs: dict[str, Any]) -> list[str]:
            raise KeyError("sheet")

    assert key_of(engine, Fails, {"note": "a"}) is None
    assert key_of(engine, Reads, {"note": "a"}) is not None


@pytest.mark.parametrize(("shape", "text", "expected", "found"), [
    ("path:column", "{d}/a.tsv:v", "<a.tsv>:v", ["a.tsv"]),
    ("path:column", "{d}/a.tsv", "<a.tsv>", []),
    ("path:column", "1:2", "1:2", ["1"]),
    ("path::group", "{d}/a.tsv::/res/1", "<a.tsv>::/res/1", ["a.tsv"]),
    ("list", " {d}/a.tsv ,\n{d}/b c.tsv", " <a.tsv> ,\n<b c.tsv>", ["a.tsv", "b c.tsv"]),
    ("list", "{d}/with, comma.tsv", "<with, comma.tsv>", []),
    ("lines", "-\r\n{d}/with, comma.tsv", "-\r\n<with, comma.tsv>", ["-", "with, comma.tsv"]),
    ("name:path", "size:{d}/a.tsv,n:{d}/b c.tsv", "size:<a.tsv>,n:<b c.tsv>", ["a.tsv", "b c.tsv"]),
    ("name path", "x\t{d}/a.tsv;y  {d}/b c.tsv\nz\t gone ", "x\t<a.tsv>;y  <b c.tsv>\nz\t gone ", ["a.tsv", "b c.tsv", "gone"]),
    ("address", "fasta::{d}/a.tsv:s1", "fasta::<a.tsv>:s1", ["a.tsv"]),
    ("address", "@{d}/a.tsv,{d}/b c.tsv", "@<a.tsv>,<b c.tsv>", ["a.tsv", "b c.tsv"]),
    ("address", "fasta::{d}/a.tsv:s1[2:9:r]", "fasta::<a.tsv>:s1[2:9:r]", ["a.tsv"]),
    ("address", "{d}/a.tsv[1:20],{d}/b c.tsv:s", "<a.tsv>[1:20],<b c.tsv>:s", ["a.tsv", "b c.tsv"]),
    ("address", "taxon:9606", "taxon:9606", ["taxon"]),
    ("json", '{"n": 1, "f": ["{d}/a.tsv"]}', '{"n": 1, "f": ["<a.tsv>"]}', ["a.tsv"]),
    ("json", '{"n":1,"f":["gone"]}', '{"n":1,"f":["gone"]}', ["gone"]),
    ("json", {"f": "{d}/a.tsv"}, {"f": "<a.tsv>"}, []),
    ("json", '{"broken": ', '{"broken": ', []),
    ("words", "x --in={d}/a.tsv", "x --in=<a.tsv>", ["x", "--in", "a.tsv"]),
    ("words", "bash -c 'wc {d}/a.tsv'", "bash -c 'wc <a.tsv>'", ["bash", "-c", "wc a.tsv", "wc", "a.tsv"]),
    ("path", "{d}/a.tsv,{d}/a.tsv", "{d}/a.tsv,{d}/a.tsv", []),
])
def test_how_a_text_is_taken_apart(tmp_path: Path, shape: str, text: Any, expected: Any, found: list[str]) -> None:
    folder = tmp_path.as_posix()
    for name in ("a.tsv", "b c.tsv", "with, comma.tsv"):
        write(tmp_path / name, "one")

    def marked(path: str) -> str:
        return f"<{Path(path).name}>" if path.startswith(folder) and Path(path).is_file() else path

    def put(value: Any) -> Any:
        return {k: put(v) for k, v in value.items()} if isinstance(value, dict) else value.replace("{d}", folder)

    assert each_path(put(text), shape, marked) == put(expected)
    assert [path.replace(f"{folder}/", "") for path in paths_in(put(text), shape)] == found


def test_what_lies_beside_a_file_and_what_a_file_lists(tmp_path: Path) -> None:
    folder = tmp_path.as_posix()
    for name in ("nt.00.nhr", "nt.nal", "nt2.nhr"):
        write(tmp_path / name, "one")

    assert beside(f"{folder}/a.bam", (".bai", "^.bai")) == [f"{folder}/a.bam.bai", f"{folder}/a.bai"]
    assert beside([f"{folder}/a.gz", "", None], (".tbi",)) == [f"{folder}/a.gz.tbi"]
    assert [Path(path).name for path in beside(f"{folder}/nt", (".*",))] == ["nt.00.nhr", "nt.nal"]
    assert beside("nt", (".*",)) == beside(f"{folder}/none/nt", (".*",)) == []

    sheet = write(tmp_path / "s.tsv", f"name\tfile\nx 1.5\treads 1.fq\ny\t{folder}/b.fq\n")
    names = listed_in(sheet, tmp_path, "")
    assert os.path.join(folder, "b.fq").replace("\\", "/") in names
    assert os.path.join(str(tmp_path), "reads 1.fq") in names and os.path.join(".", "reads 1.fq") in names
    assert not any("1.5" == Path(name).name for name in names)
    assert listed_in(tmp_path / "gone") == listed_in(None) == listed_in("") == []


# ---------------------------------------------------------------------------
# One rule for paths in the workspace
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("started_in_the_workspace", [False, True])
@pytest.mark.parametrize(("name", "written", "place"), [
    ("table", "data/t.tsv", "data/t.tsv"),
    ("table", " data/t.tsv", "data/t.tsv"),
    ("folder", "data/db", "data/db"),
    ("either", "data/t.tsv", "data/t.tsv"),
    ("several", "data/t.tsv", "data/t.tsv"),
])
def test_a_relative_path_is_found_whatever_the_type_of_the_file_is(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, started_in_the_workspace: bool, name: str, written: str, place: str,
) -> None:
    write(workspace / "data" / "t.tsv", "one")
    write(workspace / "data" / "db" / "x", "one")
    if started_in_the_workspace:
        monkeypatch.chdir(workspace)

    assert resolve_file_paths(workspace, Reads, {name: written}) == {name: str((workspace / place).resolve())}


@pytest.mark.parametrize("values", [
    {"matrix": "BLOSUM62"}, {"table": "t.tsv"}, {"folder": "db"}, {"either": "t.tsv"},
    {"table": "data/none.tsv"}, {"table": "https://example.org/data/t.tsv"}, {"table": ""}, {"table": None}, {"folder": 3},
    # Compared, passed on or written into: not a file field.
    {"anything": "data/t.tsv"}, {"note": "data/t.tsv"}, {"out_dir": "data/db"}, {"data": {"file": "data/t.tsv"}},
    # Longer than a file name can be.
    {"table": "a/" + "b" * 6000}, {"data": '{"long": "' + "x/y" * 3000 + '"}'},
], ids=lambda values: str(values)[:50])
def test_any_other_value_reaches_the_step_as_it_was_written(workspace: Path, values: dict[str, Any]) -> None:
    for name in ("t.tsv", "BLOSUM62", "db/x", "data/t.tsv", "data/db/x"):
        write(workspace / name, "one")

    assert resolve_file_paths(workspace, Reads, dict(values)) == values


def test_every_file_input_of_the_library_is_looked_up() -> None:
    """All but those that take a value of any kind and the folders a step writes to, which are names in its own folder."""
    left_out = {
        f"{node_type}.{name}"
        for node_type, node_class in shared_builtin_registry().all().items()
        for section in node_class.INPUT_TYPES().values()
        for name, spec in section.items()
        if isinstance(spec, (list, tuple)) and spec and isinstance(spec[0], (str, tuple))
        and any(kind in str(spec[0]).upper() for kind in ("TSV", "DIR", "FILE", "FASTA", "BAM", "VCF", "TXT", "CSV", "INDEX"))
        and name not in file_parameter_names(node_class)
    }

    assert left_out == {
        "bedops-sort-bed.tmpdir", "bedops_sort_bed.tmpdir", "deepvariant.intermediate_results_dir",
        "generic_command.working_dir", "mzmine_batch_processing.temp_dir",
    }


@pytest.mark.asyncio
async def test_a_step_with_a_relative_table_runs_and_is_asked_again(workspace: Path) -> None:
    executor = WorkflowExecutor(
        workspace_dir=workspace, cache_dir=workspace.parent / "own", registry=StubRegistry({"reads": Reads}),
    )
    table = write(workspace / "data" / "t.tsv", "one")
    handed_on = {"text": f"anything=a/b matrix=BLOSUM62 table={table.resolve()}"}
    params = {"table": "data/t.tsv", "anything": "a/b"}

    assert await outcome(executor, "reads", params) == ("completed", handed_on)
    assert await outcome(executor, "reads", params) == ("cached", handed_on)
    write(table, "two")
    assert await outcome(executor, "reads", params) == ("completed", handed_on)
    executor.cache.close()


@pytest.mark.parametrize("value", ["data/../collab.db:v", "{ws}/collab.db:v"])
def test_a_text_that_names_a_file_of_the_app_is_refused(workspace: Path, value: str) -> None:
    write(workspace / "collab.db", "the app's own")
    write(workspace / "data" / "t.tsv", "v\n1\n")
    node_class = builtin_node_class("paired_stats")
    settings = type("Settings", (), {"project_root": workspace})()

    def check(text: str) -> None:
        refuse_app_files(workspace, node_class, {"values_a": text}, settings, workspace / "runs" / "r" / "n")

    check("data/t.tsv:v")
    with pytest.raises(ValueError, match="points at collab.db"):
        check(value.replace("{ws}", workspace.as_posix()))


# ---------------------------------------------------------------------------
# A blank around a path
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("relative", [False, True])
@pytest.mark.parametrize(("before", "behind"), [(" ", ""), ("", " "), ("\t", " \n")])
def test_a_blank_around_a_path_does_not_hide_the_file(
    engine: WorkflowExecutor, workspace: Path, relative: bool, before: str, behind: str
) -> None:
    table = workspace / "data" / "t.csv"
    written = f"{before}{'data/t.csv' if relative else table.as_posix()}{behind}"
    transpose = builtin_node_class("transpose_table")

    first, again, changed, _ = keys_around_a_change(engine, "transpose_table", {"table": written}, table)

    assert first is not None and first == again != changed
    assert first == key_of(engine, transpose, {"table": str(table)})
    # A text field that names a file by its full path too.
    if not relative:
        a_text = {"note": written}
        write(table, "one")
        one = key_of(engine, Reads, a_text)
        write(table, "two")
        assert key_of(engine, Reads, a_text) != one


@pytest.mark.skipif(os.name == "nt", reason="Windows drops a blank at the end of a name")
def test_a_file_whose_name_ends_in_a_blank_is_itself(workspace: Path) -> None:
    write(workspace / "data" / "t.csv", "one")
    own = write(workspace / "data" / "t.csv ", "another")

    assert CacheStore.fingerprint_inputs({"a": str(own)}) != CacheStore.fingerprint_inputs({"a": str(own).strip()})
    assert resolve_file_paths(workspace, Reads, {"table": "data/t.csv "}) == {"table": str(own)}


# ---------------------------------------------------------------------------
# How much of a file is read
# ---------------------------------------------------------------------------


def fingerprint(path: Path, mode: str = "fast") -> str:
    return CacheStore.fingerprint_inputs({"file": str(path)}, mode)["file"]


@pytest.mark.parametrize("size", [2 * MIB, 2 * MIB + 1, 5 * MIB])
def test_an_edit_in_the_middle_of_a_table_is_seen(tmp_path: Path, size: int) -> None:
    table = tmp_path / "t.tsv"
    content = bytearray(b"0" * size)
    table.write_bytes(content)
    seen = {fingerprint(table)}
    # Between the first and the middle sample, and between the middle and the last.
    for place in (int(1.2 * MIB), size - int(1.2 * MIB)):
        edited = bytearray(content)
        edited[place] = ord("1")
        table.write_bytes(edited)
        seen.add(fingerprint(table))

    assert len(seen) == 3


def test_only_a_file_above_the_limit_is_sampled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "WHOLE_FILE_LIMIT", 4 * MIB)
    whole, large = tmp_path / "whole", tmp_path / "large"
    whole.write_bytes(b"0" * 4 * MIB)
    large.write_bytes(b"0" * (4 * MIB + 1))

    assert fingerprint(whole) == fingerprint(whole, "strong")
    assert fingerprint(large).startswith("sc:")
    with large.open("r+b") as handle:
        before = fingerprint(large)
        handle.seek(int(1.5 * MIB))
        handle.write(b"1")
        handle.flush()
        # The documented limit of the default setting; "strong" reads every byte.
        assert fingerprint(large) == before


def test_a_small_file_keeps_the_fingerprint_it_had(tmp_path: Path) -> None:
    """Whatever results are stored under it stay good: the samples of such a file were all of it."""
    small = tmp_path / "small"
    small.write_bytes(bytes(range(256)) * 8192)

    assert small.stat().st_size == 2 * MIB
    assert fingerprint(small) == "sc:ba1609565820f1d364cdfedf"


def test_the_files_of_a_step_are_read_whole_up_to_a_limit_together(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cache, "WHOLE_FILES_LIMIT", 7 * MIB)
    paths = []
    for number in range(3):
        paths.append(tmp_path / f"{number}.fq")
        paths[-1].write_bytes(bytes([48 + number]) * 3 * MIB)

    listed = CacheStore.fingerprint_inputs({"b": str(paths[2]), "a": [str(paths[0]), str(paths[1])]})
    other_order = CacheStore.fingerprint_inputs({"a": [str(paths[0]), str(paths[1])], "b": str(paths[2])})

    assert [listed[name].split(":")[0] for name in ("a[0]", "a[1]", "b")] == ["sha256", "sha256", "sc"]
    assert listed == other_order


def test_a_file_that_can_be_edited_in_the_app_is_read_whole_beyond_that_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cache, "WHOLE_FILES_LIMIT", 0)
    table, reads, large = tmp_path / "t.csv", tmp_path / "r.fq", tmp_path / "large.csv"
    for path, size in ((table, 5 * MIB), (reads, 5 * MIB), (large, 5 * MIB + 1)):
        path.write_bytes(b"0" * size)
    before = {path: fingerprint(path) for path in (table, reads, large)}
    for path in before:
        with path.open("r+b") as handle:
            handle.seek(int(1.5 * MIB))
            handle.write(b"1")

    assert fingerprint(table) != before[table]
    # What cannot be edited there keeps the key its stored results have.
    assert [fingerprint(path) for path in (reads, large)] == [before[reads], before[large]]
