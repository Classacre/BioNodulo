"""Lean ownership, evidence, argv, and output checks for the focused wrapper family."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import re
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.builtin import wrapped_sequence_visualization_family as family
from bionodulo.nodes.builtin.wrapped_sequence_visualization_family import adapter, contracts
from bionodulo.nodes.scripts import script_path


CASES: dict[str, tuple[type[BaseNode], dict[str, Any], str, tuple[str, ...], tuple[str, ...]]] = {
    "barrnap": (
        family.BarrnapNode,
        {"fasta_file": "genome.fa"},
        "barrnap --quiet",
        ("rrna.gff3",),
        ("rrna_gff",),
    ),
    "fasta-stats": (
        family.FastaStatsNode,
        {"fasta": "genome.fa"},
        "--fasta genome.fa",
        ("stats.tsv",),
        ("stats_output",),
    ),
    "chopper": (
        family.ChopperNode,
        {"input": "reads.fastq"},
        "chopper --input",
        ("fq_filt.fastq",),
        ("fq_filt",),
    ),
    "chopin2": (
        family.Chopin2Node,
        {"dataset": "data.csv"},
        "chopin2 --dataset",
        ("summary.txt",),
        ("summary",),
    ),
    "cite_seq_count": (
        family.CiteSeqCountNode,
        {
            "input_type": "repeat",
            "input1": ["r1.fq.gz"],
            "input2": ["r2.fq.gz"],
            "tags": "tags.csv",
        },
        "CITE-seq-Count --threads",
        (
            "run_report.yaml",
            "read_count_features.tsv",
            "read_count_barcodes.tsv",
            "read_count_matrix.mtx",
            "umi_count_features.tsv",
            "umi_count_barcodes.tsv",
            "umi_count_matrix.mtx",
        ),
        (
            "report",
            "output_features",
            "output_barcodes",
            "output_matrix",
            "output_features_filtered",
            "output_barcodes_filtered",
            "output_matrix_filtered",
        ),
    ),
    "cialign": (
        family.CIAlignNode,
        {"input": "alignment.fa"},
        "CIAlign --infile",
        ("output_cleaned.fasta", "output_removed.txt"),
        ("output_cleaned", "output_removed"),
    ),
    "chromap": (
        family.ChromapNode,
        {"read_type": "single", "ref": "ref.fa", "single_reads": ["reads.fq"]},
        "chromap -i",
        ("mapping.bed", "summary.txt"),
        ("mapping_out", "summary_out"),
    ),
    "circexplorer2": (
        family.CIRCexplorer2Node,
        {"mode": "align", "gtf": "genes.gtf", "genome": "ref.fa", "fastq": ["reads.fq"]},
        "CIRCexplorer2 align",
        ("alignment.tgz",),
        ("alignment",),
    ),
    "circos": (
        family.CircosNode,
        {"reference_source": "preset"},
        "circos -conf",
        ("circos.png",),
        ("output_png",),
    ),
    "circos_resample": (
        family.CircosResampleNode,
        {"input": "track.tsv"},
        "resample -bin",
        ("resampled.tabular",),
        ("output",),
    ),
    "circos_gc_skew": (
        family.CircosGCSkewNode,
        {"reference_genome_source": "history", "history_item": "ref.fa"},
        "gc_skew.py",
        ("gc_skew.bw",),
        ("output",),
    ),
    "circos_wiggle_to_scatter": (
        family.CircosWiggleToScatterNode,
        {"input": "track.bw"},
        "circos_wiggle_to_scatter.py",
        ("scatter.tabular",),
        ("output",),
    ),
    "circos_interval_to_text": (
        family.CircosIntervalToTextNode,
        {"ref_source": "bed", "input": "labels.bed"},
        "text-from-bed.py",
        ("text_labels.tabular",),
        ("output",),
    ),
    "circos_interval_to_tile": (
        family.CircosIntervalToTileNode,
        {"ref_source": "bed", "input": "tiles.bed"},
        "tiles-from-bed.py",
        ("tiles.tabular",),
        ("output",),
    ),
    "circos_aln_to_links": (
        family.CircosAlignmentsToLinksNode,
        {"input": "alignment.maf", "input_ext": "maf"},
        "circos_alignments_to_links.py",
        ("links.tabular",),
        ("output",),
    ),
    "circos_binlinks": (
        family.CircosBinlinksNode,
        {"linksfile": "links.tsv"},
        "binlinks -bin_size",
        ("link_density.tabular",),
        ("outfile",),
    ),
    "circos_bundlelinks": (
        family.CircosBundlelinksNode,
        {"linksfile": "links.tsv"},
        "bundlelinks",
        ("bundled_links.tabular",),
        ("outfile",),
    ),
    "circos_wiggle_to_stacked": (
        family.CircosWiggleToStackedNode,
        {"input": ["one.bw", "two.bw"]},
        "circos_wiggle_to_stacked.py",
        ("stacked_histogram.tabular",),
        ("output",),
    ),
    "circos_tableviewer": (
        family.CircosTableviewerNode,
        {"table": "table.tsv"},
        "parse-table -file",
        ("circos.png",),
        ("output_png",),
    ),
    "filtlong": (
        family.FiltlongNode,
        {"input_file": "reads.fastq", "min_length": "1000"},
        "filtlong",
        ("output.fastq",),
        ("outfile",),
    ),
}


def _owned_node_classes(module: Any) -> list[type[BaseNode]]:
    return [
        value
        for value in vars(module).values()
        if inspect.isclass(value)
        and issubclass(value, BaseNode)
        and value is not BaseNode
        and value.__module__ == module.__name__
        and bool(value.__dict__.get("NODE_ID"))
    ]


def test_exactly_twenty_stable_ids_have_one_focused_owner() -> None:
    assert set(CASES) == set(contracts.NODE_EVIDENCE)
    assert len(CASES) == 20
    assert _owned_node_classes(adapter) == []

    for node_id, (node_class, *_rest) in CASES.items():
        owner = importlib.import_module(node_class.__module__)
        assert _owned_node_classes(owner) == [node_class]
        assert node_class.NODE_ID == node_id


@pytest.mark.parametrize("node_id", sorted(CASES))
def test_every_owner_has_exact_pinned_wrapper_evidence(node_id: str) -> None:
    node_class = CASES[node_id][0]
    evidence = contracts.NODE_EVIDENCE[node_id]

    assert node_class.GIT_COMMIT == contracts.TOOLS_IUC_GIT_COMMIT
    assert node_class.GALAXY_WRAPPER_GIT_COMMIT == contracts.TOOLS_IUC_GIT_COMMIT
    assert node_class.GALAXY_WRAPPER_PATH == evidence.wrapper_path
    assert node_class.GALAXY_WRAPPER_VERSION == evidence.wrapper_version
    assert node_class.PACKAGE_CONSTRAINTS == evidence.package_constraints
    assert node_class.SOURCE_URL == evidence.source_url
    assert node_class.EXIT_SEMANTICS
    assert node_class.AUDIT_STATUS == "contract-checked-no-external-execution"


# The Galaxy wrapper files that BioNodulo does not ship; a person names the folder that holds them.
GALAXY_TOOL_FILES = (
    "fasta-stats.py", "karyotype-colors.py", "karyotype/karyotype.human.hg38.txt", "gc_skew.py",
    "text-from-bed.py", "tiles-from-bed.py",
)


@pytest.mark.parametrize("node_id", sorted(CASES))
def test_representative_contract_validates_renders_and_maps_outputs(
    node_id: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class, raw_inputs, command_fragment, expected_files, expected_ports = CASES[node_id]
    tools = tmp_path / "galaxy-tools"
    for name in GALAXY_TOOL_FILES:
        (tools / name).parent.mkdir(parents=True, exist_ok=True)
        (tools / name).write_text("# helper\n", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_CIRCOS_TOOL_DIR", str(tools))
    inputs = {**raw_inputs, "output": f"/work/{node_id}"}
    if node_id == "fasta-stats":
        inputs["script_path"] = str(tools / "fasta-stats.py")

    assert node_class.VALIDATE_INPUTS(inputs) is True
    command = node_class.render_command(inputs)
    rendered = " ".join(command) if isinstance(command, list) else command
    assert command_fragment in rendered

    planned = node_class.PLAN_OUTPUTS(inputs, tmp_path)
    assert tuple(path.name for path in planned) == expected_files
    assert tuple(node_class.MAP_PLANNED_OUTPUTS(planned)) == expected_ports


@pytest.mark.parametrize(
    ("node_class", "inputs", "expected_ports"),
    [
        (family.BarrnapNode, {"fasta_file": "genome.fa", "outseq": True}, ("rrna_gff", "rrna_sequences")),
        (family.FastaStatsNode, {"fasta": "genome.fa", "gaps_option": True}, ("stats_output", "gaps_output")),
        (family.Chopin2Node, {"dataset": "data.csv", "enable_fs": True}, ("summary", "selection")),
        (
            family.CiteSeqCountNode,
            {
                "input_type": "repeat",
                "input1": ["r1.fq.gz"],
                "input2": ["r2.fq.gz"],
                "tags": "tags.csv",
                "dense": True,
            },
            (
                "report",
                "output_features",
                "output_barcodes",
                "output_matrix",
                "output_features_filtered",
                "output_barcodes_filtered",
                "output_matrix_filtered",
                "dense_output_matrix",
            ),
        ),
        (
            family.CIAlignNode,
            {"input": "alignment.fa", "plot_output": True},
            ("output_cleaned", "output_removed", "plot_output"),
        ),
        (
            family.CIRCexplorer2Node,
            {"mode": "parse", "fusion_file": "junctions.txt"},
            ("parse",),
        ),
        (
            family.CIRCexplorer2Node,
            {"mode": "annotate", "ref": "genes.txt", "genome": "ref.fa", "bed": "junctions.bed", "low_confidence": True},
            ("annotate", "annotate_low"),
        ),
        (
            family.CircosNode,
            {"reference_source": "preset", "output_png": False, "output_svg": True, "output_tar": False},
            ("output_svg",),
        ),
        (
            family.CircosNode,
            {"reference_source": "history", "genome_fasta": "ref.fa", "output_png": False, "output_svg": True},
            ("output_svg", "karyotype_txt"),
        ),
        (
            family.CircosTableviewerNode,
            {"table": "table.tsv", "output_png": False, "output_svg": True, "output_tar": False},
            ("output_svg",),
        ),
    ],
)
def test_conditional_outputs_keep_their_documented_port_names(
    node_class: type[BaseNode],
    inputs: dict[str, Any],
    expected_ports: tuple[str, ...],
    tmp_path: Path,
) -> None:
    assert node_class.VALIDATE_INPUTS(inputs) is True
    planned = node_class.PLAN_OUTPUTS(inputs, tmp_path)
    assert tuple(node_class.MAP_PLANNED_OUTPUTS(planned)) == expected_ports


def _circos_configuration(command: str) -> dict[str, list[str]]:
    """The configuration files a command writes, each as its lines."""
    written = re.findall(r"printf %s '([^']*)' > \S+?/circos/conf/([a-z]+\.conf)", command)
    return {name: text.splitlines() for text, name in written}


def _circos_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, **inputs: Any) -> str:
    tools = tmp_path / "galaxy-tools"
    for name in ("karyotype-colors.py", "karyotype/karyotype.human.hg38.txt"):
        (tools / name).parent.mkdir(parents=True, exist_ok=True)
        (tools / name).write_text("# helper\n", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_CIRCOS_TOOL_DIR", str(tools))
    given = {**inputs, "output": "/work/circos"}
    assert family.CircosNode.VALIDATE_INPUTS(given) is True
    return family.CircosNode.render_command(given)


def test_circos_writes_its_configuration_from_the_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The wrapper has no configuration files to copy: it writes them for each job (macros_conffiles.xml)."""
    command = _circos_command(
        tmp_path,
        monkeypatch,
        units="kb",
        limit_chromosomes="hs1;hs2:0-500",
        chromosomes_reverse="hs2",
        image_radius=900,
        ideogram_radius=0.8,
        ideogram_thickness=12,
        angle_offset=10,
        max_ticks=300,
        max_ideograms=250,
        max_links=400,
        max_points_per_track=500,
        output_svg=True,
        data_tracks=["one.tsv", "two.tsv"],
        link_tracks=["links.tsv"],
    )

    files = _circos_configuration(command)

    assert {
        "chromosomes_units = 1000",
        "chromosomes = hs1;hs2:0-500",
        "chromosomes_order = hs1,hs2",
        "chromosomes_display_default = no",
        "chromosomes_reverse = hs2",
        "radius* = 900p",
        "angle_offset = 10",
        "png = yes",
        "svg = yes",
        "max_ticks* = 300",
        "max_ideograms* = 250",
        "max_links* = 400",
        "max_points_per_track* = 500",
        "karyotype = karyotype.txt",
        "<<include ticks.conf>>",
    } <= set(files["circos.conf"])
    assert {"radius = 0.8r", "thickness = 12p"} <= set(files["ideogram.conf"])
    assert "multiplier = 1e-3" in files["ticks.conf"]
    data = files["data.conf"]
    assert data.count("<plot>") == 2
    assert {"file = data/data-0.txt", "file = data/data-1.txt", "r1 = 0.89r", "r0 = 0.8r"} <= set(data)
    assert {"r1 = 0.79r", "r0 = 0.7r"} <= set(data), "the second track is one ring further in"
    assert {"file = data/links-0.txt", "radius = 0.7r", "ribbon = yes"} <= set(files["links.conf"])


def test_circos_asks_for_the_files_it_is_told_to_make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    svg_only = _circos_configuration(_circos_command(tmp_path, monkeypatch, output_png=False, output_svg=True))
    defaults = _circos_configuration(_circos_command(tmp_path, monkeypatch))

    assert "svg = yes" in svg_only["circos.conf"] and "png = yes" not in svg_only["circos.conf"]
    assert "png = yes" in defaults["circos.conf"] and "svg = yes" not in defaults["circos.conf"]
    assert "chromosomes_units = 1000000" in defaults["circos.conf"]
    assert not any(line.startswith("chromosomes =") for line in defaults["circos.conf"])


@pytest.mark.parametrize(
    ("inputs", "named"),
    [
        ({"limit_chromosomes": "hs1\n<image>"}, "limit_chromosomes"),
        ({"image_radius": 100}, "between 500 and 5000"),
        ({"angle_offset": 200}, "between -180 and 180"),
        ({"ideogram_thickness": -1}, "0 or more"),
        ({"colour_profile": "neon"}, "neon"),
    ],
)
def test_circos_refuses_settings_it_cannot_write(inputs: dict[str, Any], named: str) -> None:
    assert named in str(family.CircosNode.VALIDATE_INPUTS(inputs))


def _script(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, script_path(f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_circos_links_of_a_minus_strand_maf_row_are_on_the_forward_strand(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """MAF counts the start of a minus-strand row from the start of the reverse complement."""
    pytest.importorskip("Bio")
    maf = tmp_path / "a.maf"
    maf.write_text(
        "##maf version=1\na score=1\ns hg.chr1 2 3 - 100 ACG\ns mm.chr2 5 3 + 200 ACG\n\n", encoding="utf-8"
    )

    _script("circos_alignments_to_links").main(str(maf), "maf")

    assert capsys.readouterr().out == "hg.chr1\t95\t98\tmm.chr2\t5\t8\n"


class _BigWig:
    """pyBigWig's reader: ``intervals`` answers None for a sequence without data."""

    FILES = {
        "one.bw": {"chr1": ((0, 10, 1.0),), "empty": None},
        "two.bw": {"chr1": ((0, 10, 2.0),), "empty": None},
        "other.bw": {"chr1": None, "empty": None},
    }

    def __init__(self, path: str) -> None:
        self.data = self.FILES[path]

    def chroms(self) -> dict[str, int]:
        return dict.fromkeys(self.data, 100)

    def intervals(self, chrom: str) -> Any:
        return self.data[chrom]


def test_circos_bigwig_conversions_skip_a_sequence_without_data(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "pyBigWig", types.SimpleNamespace(open=_BigWig))

    _script("circos_wiggle_to_scatter").main("one.bw")
    assert capsys.readouterr().out == "chr1\t0\t10\t1.0\n"

    _script("circos_wiggle_to_stacked").main(["one.bw", "two.bw"])
    assert capsys.readouterr().out == "chr1\t0\t10\t1.0,2.0\n"

    with pytest.raises(SystemExit, match="chr1 .* none in: other.bw"):
        _script("circos_wiggle_to_stacked").main(["one.bw", "other.bw"])


def test_chromap_writes_bed_for_single_end_reads_with_the_hic_preset(builtin_registry: Any) -> None:
    node = builtin_registry.get("chromap")
    inputs = {"ref": "ref.fa", "single_reads": ["a.fq"], "preset": "hic", "out_format": "", "output": "/work/chromap"}

    assert node.VALIDATE_INPUTS(inputs) is True
    assert "--preset hic" in node.render_command(inputs) and " --BED " in node.render_command(inputs)


def test_cialign_takes_a_decimal_pseudocount(builtin_registry: Any) -> None:
    node = builtin_registry.get("cialign")

    assert node.INPUT_TYPES()["optional"]["pwm_alphaval"][0] == "FLOAT"
    assert node.VALIDATE_INPUTS({"input": "a.fa", "pwm_input": True, "pwm_alphaval": 0.5}) is True
    assert "pwm_alphaval" in str(node.VALIDATE_INPUTS({"input": "a.fa", "pwm_alphaval": -0.5}))


def test_cialign_keeps_a_stored_frequency_type_that_no_matrix_uses(builtin_registry: Any) -> None:
    node = builtin_registry.get("cialign")

    assert node.VALIDATE_INPUTS({"input": "a.fa", "pwm_freqtype": "calc2", "pwm_start": 3}) is True


def test_cialign_with_all_on_passes_the_matrix_settings_and_refuses_a_broken_one(builtin_registry: Any) -> None:
    """With "all" CIAlign makes the matrices itself, so the settings must reach it or be refused."""
    node = builtin_registry.get("cialign")

    command = node.render_command({"input": "a.fa", "all": True, "output": "/work/cialign"})

    assert "--pwm_freqtype equal --pwm_alphatype calc --pwm_alphaval 1" in command
    assert node.VALIDATE_INPUTS({"input": "a.fa", "all": True, "pwm_freqtype": "calc2"}) == (
        "pwm_freqtype 'calc2' does not work in CIAlign 1.1.4; use 'equal' or 'calc'"
    )
