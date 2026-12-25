from __future__ import annotations

import re
import shlex
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.node_runner import normalize_result
from bionodulo.nodes.planned_outputs import outputs_by_name
from bionodulo.nodes.scripts import script_path

from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import as_the_engine_gives_them
from tests.test_node_value_injection import _shell, needs_shell


def test_charts_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["charts"]

    assert node_info["display_name"] == "Charts"
    assert node_info["category"] == "visualization"
    assert node_info["description"] == "Generate tabular chart data from tabular inputs with Galaxy Charts R modules."
    assert node_info["output"] == ["TSV"]
    assert node_info["output_name"] == ["output"]
    assert node_info["required_executables"] == ["Rscript"]
    assert node_info["required_conda_packages"] == ["r-getopt", "r-matrix"]
    assert node_info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/charts"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/galaxyproject/tools-iuc/tree/main/tools/charts"]
    assert "Chart Utilities" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "histogramdiscrete" in node_info["search_aliases"]
    assert node_info["version"] == "1.0.1"
    assert node_info["input"]["required"]["input"][0] == "TSV"
    assert node_info["input"]["optional"]["module"][1]["default"] == "boxplot"
    assert node_info["input"]["optional"]["module"][1]["options"] == [
        "boxplot",
        "heatmap",
        "histogram",
        "histogramdiscrete",
    ]
    assert node_info["input"]["optional"]["columns"][1]["default"] == ""
    assert node_info["input"]["optional"]["settings"][1]["default"] == ""


def test_charts_renders_rscript_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("charts")
    inputs = {
        "input": "tabular data.tsv",
        "module": "histogram",
        "columns": "key1: 2, key2: 3",
        "settings": "bins: 10",
        "output": "/work/charts",
    }

    with pytest.raises(ValueError, match="needs the helper script charts.r"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "charts.r") / "charts.r"
    assert node_class.render_command({**inputs, "charts_script": str(helper)}) == (
        "mkdir -p /work/charts && cd /work/charts && "
        f"Rscript {shlex.quote(str(helper))} -w {shlex.quote(helper.parent.as_posix() + '/')} "
        "-m histogram -i 'tabular data.tsv' -c 'key1: 2, key2: 3' "
        "-s 'bins: 10' -o /work/charts/output.tsv"
    )
    assert node_class.render_command(
        {
            "input": "matrix.tsv",
            "module": "heatmap",
            "columns": "key1: 1, key2: 2, key3: 3",
            "settings": "",
            "charts_script": str(helper),
            "charts_workdir": "/tools/charts/",
            "output": "/work/charts",
        }
    ) == (
        "mkdir -p /work/charts && cd /work/charts && "
        f"Rscript {shlex.quote(str(helper))} -w /tools/charts/ -m heatmap -i matrix.tsv "
        "-c 'key1: 1, key2: 2, key3: 3' -s '' -o /work/charts/output.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "charts" / "output.tsv"]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "table.tsv", "module": "density"}) == (
        "module must be one of: boxplot, heatmap, histogram, histogramdiscrete"
    )
    assert node_class.VALIDATE_INPUTS({"input": "table.tsv", "module": "boxplot", "columns": "key1: 2"}) is True


def test_bbgtobigwig_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["bbgtobigwig"]

    assert node_info["display_name"] == "BAM BED GFF coverage bigWigs"
    assert node_info["category"] == "genomics"
    assert node_info["description"] == "Convert BAM, BED, or GFF coverage over a reference genome into a bigWig track."
    assert node_info["output"] == ["BIGWIG"]
    assert node_info["output_name"] == ["output"]
    assert node_info["required_executables"] == ["bedtools", "bedGraphToBigWig", "python"]
    assert node_info["required_conda_packages"] == ["ucsc-bedgraphtobigwig", "bedtools", "coreutils", "python"]
    assert node_info["documentation_url"] == "https://doi.org/10.1093/bioinformatics/btq351"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btq351"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btq351"]
    assert "BigWig and BigBed" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "bedGraphToBigWig" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input1"][0] == "FILE"
    assert node_info["input"]["required"]["chromfile"][0] == "FILE"
    assert node_info["input"]["optional"]["genosrc"][1]["default"] == "history"
    assert node_info["input"]["optional"]["genosrc"][1]["options"] == ["indexed", "history"]
    assert node_info["input"]["optional"]["input_format"][1]["default"] == "auto"
    assert node_info["input"]["optional"]["input_format"][1]["options"] == ["auto", "bam", "bed", "gff", "gff3"]


def test_bbgtobigwig_renders_bam_coverage_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bbgtobigwig")

    assert node_class.render_command(
        {
            "input1": "featureCounts_input1.bam",
            "chromfile": "/refs/hg38.len",
            "input_format": "bam",
            "genosrc": "indexed",
            "output": "/work/bbgtobigwig",
        }
    ) == (
        "ln -s /refs/hg38.len ./CHROMFILE && ln -s featureCounts_input1.bam input2 && "
        "bedtools genomecov -bg -split -ibam input2 | LC_COLLATE=C sort -k1,1 -k2,2n > temp.bg && "
        "bedGraphToBigWig temp.bg ./CHROMFILE /work/bbgtobigwig/output.bigwig"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bbgtobigwig" / "output.bigwig"]


def test_bbgtobigwig_renders_gff_conversion_command(tmp_path: Path) -> None:
    node_class = _node_class("bbgtobigwig")

    assert node_class.render_command(
        {
            "input1": "test5.gff3",
            "chromfile": "testing.len",
            "input_format": "gff3",
            "output": "/work/bbgtobigwig",
        }
    ) == (
        "ln -s testing.len ./CHROMFILE && awk -F '\\t' -v 'OFS=\\t' "
        "'{sub(/\\r$/, \"\")} !/^#/ && $4 ~ /^[0-9]+$/ && $5 ~ /^[0-9]+$/ {print $1, $4 - 1, $5, 0}' "
        "test5.gff3 > input2 && bedtools genomecov -bg -i input2 -g ./CHROMFILE | "
        "LC_COLLATE=C sort -k1,1 -k2,2n > temp.bg && "
        "bedGraphToBigWig temp.bg ./CHROMFILE /work/bbgtobigwig/output.bigwig"
    )


def test_bbgtobigwig_auto_detects_bed_input_and_validates_options() -> None:
    node_class = _node_class("bbgtobigwig")

    assert node_class.render_command(
        {
            "input1": "intervals file.bed",
            "chromfile": "testing.len",
            "output": "/work/bbgtobigwig",
        }
    ) == (
        "ln -s testing.len ./CHROMFILE && ln -s 'intervals file.bed' input2 && "
        "bedtools genomecov -bg -i input2 -g ./CHROMFILE | LC_COLLATE=C sort -k1,1 -k2,2n > temp.bg && "
        "bedGraphToBigWig temp.bg ./CHROMFILE /work/bbgtobigwig/output.bigwig"
    )
    assert node_class.VALIDATE_INPUTS({}) == "input1 is required"
    assert node_class.VALIDATE_INPUTS({"input1": "reads.bam"}) == "chromfile is required"
    assert node_class.VALIDATE_INPUTS({"input1": "reads.bam", "chromfile": "hg38.len", "genosrc": "bad"}) == (
        "genosrc must be one of: indexed, history"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "reads.bam", "chromfile": "hg38.len", "input_format": "bad"}) == (
        "input_format must be one of: auto, bam, bed, gff, gff3"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "reads.txt", "chromfile": "hg38.len"}) == (
        "input_format could not be auto-detected from input1"
    )
    assert node_class.VALIDATE_INPUTS({"input1": "reads.bam", "chromfile": "hg38.len"}) is True


def test_calculate_contrast_threshold_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["calculate_contrast_threshold"]

    assert info["display_name"] == "Calculate Contrast threshold"
    assert info["category"] == "visualization"
    assert info["description"] == "Calculate heatmap contrast thresholds from tag pileup CDT matrices."
    assert info["input"]["required"]["input_file"][0] == "TXT"
    assert info["input"]["optional"]["header"][1]["default"] is True
    assert info["input"]["optional"]["start_col"][1]["default"] == 2
    assert info["input"]["optional"]["col_num"][1]["default"] == 300
    assert info["input"]["optional"]["row_num"][1]["default"] == 600
    assert info["input"]["optional"]["quantile_type_selector"][1]["default"] == "b_option"
    assert info["input"]["optional"]["quantile_type_selector"][1]["options"] == ["b_option", "t_option"]
    assert info["input"]["optional"]["quantile"][1]["default"] == 95.0
    assert info["input"]["optional"]["min_contrast"][1]["default"] == 0.0
    assert info["input"]["optional"]["quantile2"][1]["default"] == 0.0
    assert info["input"]["optional"]["script_path"][1]["default"] == "calculate_contrast_threshold.py"
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["threshold_output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["python", "numpy"]
    assert info["documentation_url"] == (
        "https://github.com/CEGRcode/ChIP-QC-tools/tree/master/calculate_contrast_threshold"
    )
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/CEGRcode/ChIP-QC-tools/tree/master/calculate_contrast_threshold",
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/calculate_contrast_threshold",
        "http://www.pughlab.psu.edu/",
    ]
    assert "unpublished Pugh Lab" in info["citation_text"]
    assert "tag pileup CDT" in info["search_aliases"]


def test_calculate_contrast_threshold_renders_quantile_and_absolute_commands(tmp_path: Path) -> None:
    node_class = _node_class("calculate_contrast_threshold")
    helper = _galaxy_helper(tmp_path, "calculate_contrast_threshold.py") / "calculate_contrast_threshold.py"

    assert node_class.render_command(
        {
            "input_file": "pileup matrix.tabular",
            "header": True,
            "start_col": 2,
            "row_num": 600,
            "col_num": 300,
            "quantile_type_selector": "b_option",
            "quantile": 95,
            "min_contrast": 5,
            "script_path": str(helper),
            "output": "/work/calculate_contrast_threshold",
        }
    ) == (
        "mkdir -p /work/calculate_contrast_threshold && "
        "cd /work/calculate_contrast_threshold && "
        f"python {shlex.quote(str(helper))} -i 'pileup matrix.tabular' "
        "-q 95 -m 5 -d T -s 2 -r 600 -l 300 && "
        "cp calcThreshold.txt /work/calculate_contrast_threshold/threshold_output.txt"
    )
    absolute = {
        "input_file": "pileup.tabular",
        "header": False,
        "quantile_type_selector": "t_option",
        "quantile2": 10.0,
        "output": "/work/calculate_contrast_threshold",
    }
    with pytest.raises(ValueError, match="needs the helper script calculate_contrast_threshold.py"):
        node_class.render_command(absolute)
    assert node_class.render_command({**absolute, "script_path": str(helper)}) == (
        "mkdir -p /work/calculate_contrast_threshold && "
        "cd /work/calculate_contrast_threshold && "
        f"python {shlex.quote(str(helper))} -i pileup.tabular -t 10.0 -m 0 -d F -s 2 -r 600 -l 300 && "
        "cp calcThreshold.txt /work/calculate_contrast_threshold/threshold_output.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "calculate_contrast_threshold" / "threshold_output.txt"
    ]


def test_calculate_contrast_threshold_validates_required_inputs_modes_and_ranges() -> None:
    node_class = _node_class("calculate_contrast_threshold")

    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "quantile_type_selector": "bad"}) == (
        "quantile_type_selector must be one of: b_option, t_option"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "quantile": -1}) == (
        "quantile -1 stops the script: give a value above 0 and at most 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "quantile": 101}) == (
        "quantile 101 stops the script: give a value above 0 and at most 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "min_contrast": -1}) == (
        "min_contrast must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "quantile_type_selector": "t_option", "quantile2": -1}) == (
        "quantile2 must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "start_col": -1}) == (
        "start_col must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "row_num": 0}) == (
        "row_num must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular", "col_num": 0}) == (
        "col_num must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "pileup.tabular"}) is True
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "pileup.tabular", "quantile_type_selector": "t_option", "quantile2": 10.0}
    ) is True


def test_bandage_nodes_expose_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()

    assert info["bandage_info"]["output"] == ["TSV"]
    assert info["bandage_info"]["output_name"] == ["outfile"]
    assert info["bandage_image"]["output"] == ["IMAGE"]
    assert info["bandage_image"]["output_name"] == ["outfile"]


def test_bandage_info_renders_headless_statistics_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bandage_info")

    assert node_class.render_command(
        {
            "input_file": "assembly graph.gfa",
            "tsv": True,
            "output": "/work/bandage_info",
        }
    ) == [
        "set",
        "-o",
        "pipefail",
        "&&",
        "ln",
        "-sf",
        "assembly graph.gfa",
        "/work/bandage_info/input.gfa",
        "&&",
        "export",
        "QT_QPA_PLATFORM=offscreen",
        "&&",
        "Bandage",
        "info",
        "/work/bandage_info/input.gfa",
        "--tsv",
        "|",
        "sed",
        r"s/:\s\+/:\t/g",
        ">",
        "/work/bandage_info/out.tab",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bandage_info" / "out.tab",
    ]


def test_bandage_image_renders_graph_image_command_and_dynamic_output(tmp_path: Path) -> None:
    node_class = _node_class("bandage_image")

    assert node_class.render_command(
        {
            "input_file": "assembly.fastg",
            "output_format": "svg",
            "height": 800,
            "width": 1200,
            "fontsize": 12,
            "nodewidth": 8.5,
            "names": True,
            "lengths": True,
            "output": "/work/bandage_image",
        }
    ) == [
        "ln",
        "-sf",
        "assembly.fastg",
        "/work/bandage_image/input.gfa",
        "&&",
        "export",
        "QT_QPA_PLATFORM=offscreen",
        "&&",
        "Bandage",
        "image",
        "/work/bandage_image/input.gfa",
        "/work/bandage_image/out.svg",
        "--height",
        "800",
        "--width",
        "1200",
        "--fontsize",
        "12",
        "--nodewidth",
        "8.5",
        "--names",
        "--lengths",
    ]
    assert node_class.PLAN_OUTPUTS({"output_format": "svg"}, tmp_path) == [
        tmp_path / "bandage_image" / "out.svg",
    ]


def test_circos_renders_plot_command_outputs_and_validation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    node_class = _node_class("circos")
    info = shared_builtin_registry().object_info()["circos"]

    assert info["display_name"] == "Circos"
    assert info["category"] == "visualization"
    assert info["description"] == "Visualize genomic data in a circular layout with the Galaxy IUC Circos wrapper."
    assert info["input"]["required"]["reference_source"][1]["default"] == "preset"
    assert info["input"]["required"]["reference_source"][1]["options"] == [
        "preset",
        "history",
        "cached",
        "karyotype",
        "lengths",
    ]
    assert info["input"]["optional"]["preset_karyotype"][1]["default"] == "karyotype.human.hg38.txt"
    assert info["input"]["optional"]["genome_fasta"][0] == "FASTA"
    assert info["input"]["optional"]["input_karyotype"][0] == "TSV"
    assert info["input"]["optional"]["input_lengths"][0] == "TSV"
    assert info["input"]["optional"]["cached_lengths"][0] == "TSV"
    assert info["input"]["optional"]["units"][1]["options"] == ["bases", "kb", "mb", "gb"]
    assert info["input"]["optional"]["data_tracks"][1]["is_list"] is True
    assert info["input"]["optional"]["link_tracks"][1]["is_list"] is True
    assert info["input"]["optional"]["output_png"][1]["default"] is True
    assert info["input"]["optional"]["output_svg"][1]["default"] is False
    assert info["input"]["optional"]["output_tar"][1]["default"] is False
    assert info["output"] == ["IMAGE", "IMAGE", "TAR", "TSV"]
    assert info["output_name"] == ["output_png", "output_svg", "output_tar", "karyotype_txt"]
    assert info["required_executables"] == ["python", "grep", "cp", "ln", "head", "tar", "circos"]
    assert info["required_conda_packages"] == [
        "circos",
        "bcbiogff",
        "biopython",
        "pybigwig",
        "circos-tools",
        "grep",
        "tar",
    ]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "circular layout" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    monkeypatch.delenv("BIONODULO_CIRCOS_TOOL_DIR", raising=False)
    with pytest.raises(ValueError, match="BIONODULO_CIRCOS_TOOL_DIR"):
        node_class.render_command({"reference_source": "preset", "output": "/work/circos"})
    tools = _galaxy_helper(
        tmp_path, "karyotype-from-fasta.py", "karyotype-from-lengths.py", "karyotype-colors.py",
        "karyotype/karyotype.mouse.mm10.txt", "colours/cg.conf",
    )
    monkeypatch.setenv("BIONODULO_CIRCOS_TOOL_DIR", str(tools))

    def tool(name: str) -> str:
        return shlex.quote(str(tools.joinpath(*name.split("/"))))

    def without_the_configuration(command: str) -> str:
        written = re.findall(r"printf %s '[^']*' > /work/circos/circos/conf/([a-z]+\.conf) && ", command)
        assert written == ["circos.conf", "ticks.conf", "ideogram.conf", "data.conf", "links.conf"]
        return re.sub(r"printf %s '[^']*' > \S+ && ", "", command)

    assert without_the_configuration(node_class.render_command(
        {
            "reference_source": "history",
            "genome_fasta": "reference genome.fa",
            "data_tracks": ["histogram track.tsv", "scatter.tsv"],
            "link_tracks": ["links track.tsv"],
            "output_svg": True,
            "output_tar": True,
            "colour_profile": "cg",
            "output": "/work/circos",
        }
    )) == (
        "mkdir -p /work/circos/circos/conf /work/circos/circos/data && "
        "ln -s 'reference genome.fa' /work/circos/genomeref.fa && "
        f"python {tool('karyotype-from-fasta.py')} /work/circos/genomeref.fa "
        "> /work/circos/circos/conf/karyotype.txt && "
        f"python {tool('karyotype-colors.py')} `grep -c '^chr\\s' /work/circos/circos/conf/karyotype.txt` "
        "> /work/circos/circos/conf/karyotype-colors.conf && "
        "touch /work/circos/circos/conf/karyotype-colors.conf && "
        f"cat {tool('colours/cg.conf')} >> /work/circos/circos/conf/karyotype-colors.conf && "
        "cp /work/circos/circos/conf/karyotype.txt /work/circos/karyotype.txt && "
        "cp 'histogram track.tsv' /work/circos/circos/data/data-0.txt && "
        "cp scatter.tsv /work/circos/circos/data/data-1.txt && "
        "cp 'links track.tsv' /work/circos/circos/data/links-0.txt && "
        "tar -czf /work/circos/circos.tar.gz -C /work/circos circos && "
        "cd /work/circos && circos -conf circos/conf/circos.conf -noparanoid"
    )
    assert without_the_configuration(node_class.render_command(
        {
            "reference_source": "preset",
            "preset_karyotype": "karyotype.mouse.mm10.txt",
            "output": "/work/circos",
        }
    )) == (
        "mkdir -p /work/circos/circos/conf /work/circos/circos/data && "
        f"cp {tool('karyotype/karyotype.mouse.mm10.txt')} /work/circos/circos/conf/karyotype.txt && "
        f"python {tool('karyotype-colors.py')} `grep -c '^chr\\s' /work/circos/circos/conf/karyotype.txt` "
        "> /work/circos/circos/conf/karyotype-colors.conf && "
        "touch /work/circos/circos/conf/karyotype-colors.conf && "
        "cd /work/circos && circos -conf circos/conf/circos.conf -noparanoid"
    )
    assert without_the_configuration(node_class.render_command(
        {
            "reference_source": "cached",
            "cached_lengths": "genome lengths.tsv",
            "limit_chromosomes": "hs1;hs2",
            "output_png": False,
            "output_tar": True,
            "output": "/work/circos",
        }
    )) == (
        "mkdir -p /work/circos/circos/conf /work/circos/circos/data && "
        f"python {tool('karyotype-from-lengths.py')} 'genome lengths.tsv' > /work/circos/circos/conf/karyotype.txt && "
        f"python {tool('karyotype-colors.py')} `grep -c '^chr\\s' /work/circos/circos/conf/karyotype.txt` "
        "> /work/circos/circos/conf/karyotype-colors.conf && "
        "touch /work/circos/circos/conf/karyotype-colors.conf && "
        "cp /work/circos/circos/conf/karyotype.txt /work/circos/karyotype.txt && "
        "tar -czf /work/circos/circos.tar.gz -C /work/circos circos"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos" / "circos.png"]
    assert node_class.PLAN_OUTPUTS(
        {"reference_source": "history", "output_svg": True, "output_tar": True},
        tmp_path,
    ) == [
        tmp_path / "circos" / "circos.png",
        tmp_path / "circos" / "circos.svg",
        tmp_path / "circos" / "circos.tar.gz",
        tmp_path / "circos" / "karyotype.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"reference_source": "karyotype", "output_png": False, "output_svg": True}, tmp_path) == [
        tmp_path / "circos" / "circos.svg",
    ]

    assert node_class.VALIDATE_INPUTS({"reference_source": "bad"}) == (
        "reference_source must be one of: preset, history, cached, karyotype, lengths"
    )
    assert node_class.VALIDATE_INPUTS({"reference_source": "history"}) == (
        "genome_fasta is required when reference_source is history"
    )
    assert node_class.VALIDATE_INPUTS({"reference_source": "lengths"}) == (
        "input_lengths is required when reference_source is lengths"
    )
    assert node_class.VALIDATE_INPUTS({"reference_source": "cached"}) == (
        "cached_lengths is required when reference_source is cached"
    )
    assert node_class.VALIDATE_INPUTS({"reference_source": "karyotype"}) == (
        "input_karyotype is required when reference_source is karyotype"
    )
    assert node_class.VALIDATE_INPUTS({"output_png": False}) == (
        "at least one of output_png, output_svg, output_tar, or generated karyotype_txt must be selected"
    )
    assert node_class.VALIDATE_INPUTS({"units": "bp"}) == "units must be one of: bases, kb, mb, gb"
    assert node_class.VALIDATE_INPUTS({"data_tracks": ["track.tsv", ""]}) == "data_tracks values must not be empty"
    assert node_class.VALIDATE_INPUTS({"link_tracks": ["links.tsv"]}) is True


def test_circos_resample_renders_track_downsampling_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("circos_resample")
    info = shared_builtin_registry().object_info()["circos_resample"]

    assert info["display_name"] == "Circos: Resample 1/2D data"
    assert info["category"] == "visualization"
    assert info["description"] == "Reduce dense 1D/2D Circos data tracks before plotting."
    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["optional"]["bins"][1]["default"] == 1000000
    assert info["input"]["optional"]["bins"][1]["min"] == 1
    assert info["input"]["optional"]["method"][1]["options"] == ["-avg", "-min", "-max", "-sum", "-count"]
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["resample", "sed"]
    assert info["required_conda_packages"] == ["circos", "circos-tools"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "Circos" in info["search_aliases"]
    assert "downsample" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "input": "dense track.tsv",
            "bins": 10000000,
            "method": "-sum",
            "output": "/work/circos_resample",
        }
    ) == "resample -bin 10000000 -sum < 'dense track.tsv' | sed 's/ /\\t/g' > /work/circos_resample/resampled.tabular"
    assert node_class.render_command(
        {
            "input": "track.tsv",
            "method": "-count",
            "output": "/work/circos_resample",
        }
    ) == "resample -bin 1000000 -count < track.tsv | sed 's/ /\\t/g' > /work/circos_resample/resampled.tabular"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_resample" / "resampled.tabular"]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "track.tsv", "bins": 0}) == "bins must be greater than or equal to 1"
    assert node_class.VALIDATE_INPUTS({"input": "track.tsv", "bins": "bad"}) == "bins must be an integer"
    assert node_class.VALIDATE_INPUTS({"input": "track.tsv", "method": "-median"}) == (
        "method must be one of: -avg, -min, -max, -sum, -count"
    )
    assert node_class.VALIDATE_INPUTS({"input": "track.tsv"}) is True


def test_circos_gc_skew_renders_bigwig_command_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_gc_skew")
    tools = _galaxy_helper(tmp_path, 'gc_skew.py')
    monkeypatch.setenv("BIONODULO_CIRCOS_TOOL_DIR", str(tools))
    info = shared_builtin_registry().object_info()["circos_gc_skew"]

    assert info["display_name"] == "GC Skew"
    assert info["category"] == "visualization"
    assert info["description"] == "Calculate GC skew over genomic sequences for Circos tracks."
    assert info["input"]["required"]["reference_genome_source"][1]["options"] == ["history", "builtin"]
    assert info["input"]["optional"]["history_item"][0] == "FASTA"
    assert info["input"]["optional"]["builtin_path"][0] == "FASTA"
    assert info["input"]["optional"]["window"][1]["default"] == 100000
    assert info["input"]["optional"]["window"][1]["min"] == 1
    assert info["output"] == ["BIGWIG"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python", "ln"]
    assert info["required_conda_packages"] == ["circos", "pybigwig", "biopython"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Circos: an information aesthetic" in info["citation_text"]
    assert "GC skew" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "reference_genome_source": "history",
            "history_item": "ref genome.fa",
            "window": 2,
            "output": "/work/circos_gc_skew",
        }
    ) == (
        "mkdir -p /work/circos_gc_skew && cd /work/circos_gc_skew && ln -s -f 'ref genome.fa' reference.fa && "
        f"python {shlex.quote(str(tools / 'gc_skew.py'))} reference.fa 2 /work/circos_gc_skew/gc_skew.bw"
    )
    assert node_class.render_command(
        {
            "reference_genome_source": "builtin",
            "builtin_path": "/indexes/hg38.fa",
            "output": "/work/circos_gc_skew",
        }
    ) == (
        "mkdir -p /work/circos_gc_skew && cd /work/circos_gc_skew && ln -s -f /indexes/hg38.fa reference.fa && "
        f"python {shlex.quote(str(tools / 'gc_skew.py'))} reference.fa 100000 /work/circos_gc_skew/gc_skew.bw"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_gc_skew" / "gc_skew.bw"]

    assert node_class.VALIDATE_INPUTS({}) == "history_item is required when reference_genome_source is history"
    assert node_class.VALIDATE_INPUTS({"reference_genome_source": "bad", "history_item": "ref.fa"}) == (
        "reference_genome_source must be one of: history, builtin"
    )
    assert node_class.VALIDATE_INPUTS({"reference_genome_source": "builtin"}) == (
        "builtin_path is required when reference_genome_source is builtin"
    )
    assert node_class.VALIDATE_INPUTS({"history_item": "ref.fa", "window": 0}) == (
        "window must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"history_item": "ref.fa", "window": "bad"}) == "window must be an integer"
    assert node_class.VALIDATE_INPUTS({"history_item": "ref.fa"}) is True


def test_circos_wiggle_to_scatter_renders_bigwig_conversion_command_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_wiggle_to_scatter")
    monkeypatch.delenv("BIONODULO_CIRCOS_TOOL_DIR", raising=False)
    info = shared_builtin_registry().object_info()["circos_wiggle_to_scatter"]

    assert info["display_name"] == "Circos: bigWig to Scatter"
    assert info["category"] == "visualization"
    assert info["description"] == "Convert bigWig data into Circos scatter, line, or histogram tracks."
    assert info["input"]["required"]["input"][0] == "BIGWIG"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["circos", "pybigwig"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "scatter" in info["search_aliases"]
    assert "bigWig" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "input": "signal track.bw",
            "output": "/work/circos_wiggle_to_scatter",
        }
    ) == (
        f"python {shlex.quote(str(script_path('circos_wiggle_to_scatter.py')))} 'signal track.bw' "
        "> /work/circos_wiggle_to_scatter/scatter.tabular"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "circos_wiggle_to_scatter" / "scatter.tabular"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "signal.bw"}) is True


def test_circos_interval_to_text_renders_bed_gff3_commands_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_interval_to_text")
    tools = _galaxy_helper(tmp_path, 'text-from-bed.py', 'text-from-gff3.py')
    monkeypatch.setenv("BIONODULO_CIRCOS_TOOL_DIR", str(tools))
    info = shared_builtin_registry().object_info()["circos_interval_to_text"]

    assert info["display_name"] == "Circos: Interval to Circos Text Labels"
    assert info["category"] == "visualization"
    assert info["description"] == "Convert BED6+ or GFF3 intervals into Circos text-label tracks."
    assert info["input"]["required"]["ref_source"][1]["options"] == ["bed", "gff3"]
    assert info["input"]["optional"]["input"][0] == "FILE"
    assert info["input"]["optional"]["attr"][1]["default"] == ""
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["circos", "bcbiogff", "biopython"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "text labels" in info["search_aliases"]
    assert "GFF3" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "ref_source": "bed",
            "input": "labels bed6.bed",
            "output": "/work/circos_interval_to_text",
        }
    ) == (
        f"python {shlex.quote(str(tools / 'text-from-bed.py'))} 'labels bed6.bed' "
        "> /work/circos_interval_to_text/text_labels.tabular"
    )
    assert node_class.render_command(
        {
            "ref_source": "gff3",
            "input": "annotations.gff3",
            "attr": "Name",
            "output": "/work/circos_interval_to_text",
        }
    ) == (
        f"python {shlex.quote(str(tools / 'text-from-gff3.py'))} annotations.gff3 Name "
        "> /work/circos_interval_to_text/text_labels.tabular"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "circos_interval_to_text" / "text_labels.tabular"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"ref_source": "bad", "input": "labels.bed"}) == (
        "ref_source must be one of: bed, gff3"
    )
    assert node_class.VALIDATE_INPUTS({"ref_source": "gff3", "input": "annotations.gff3"}) == (
        "attr is required when ref_source is gff3"
    )
    assert node_class.VALIDATE_INPUTS({"ref_source": "bed", "input": "labels.bed"}) is True
    assert node_class.VALIDATE_INPUTS({"ref_source": "gff3", "input": "annotations.gff3", "attr": "Name"}) is True


def test_circos_interval_to_tile_renders_bed_gff3_commands_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_interval_to_tile")
    tools = _galaxy_helper(tmp_path, 'tiles-from-bed.py', 'tiles-from-gff3.py')
    monkeypatch.setenv("BIONODULO_CIRCOS_TOOL_DIR", str(tools))
    info = shared_builtin_registry().object_info()["circos_interval_to_tile"]

    assert info["display_name"] == "Circos: Interval to Tiles"
    assert info["category"] == "visualization"
    assert info["description"] == "Convert BED3+ or GFF3 intervals into Circos tile tracks."
    assert info["input"]["required"]["ref_source"][1]["options"] == ["bed", "gff3"]
    assert info["input"]["optional"]["input"][0] == "FILE"
    assert info["input"]["optional"]["attr"][1]["default"] == ""
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["circos", "bcbiogff", "biopython"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Circos: an information aesthetic" in info["citation_text"]
    assert "tile tracks" in info["search_aliases"]
    assert "BED3" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "ref_source": "bed",
            "input": "features.bed",
            "output": "/work/circos_interval_to_tile",
        }
    ) == (
        f"python {shlex.quote(str(tools / 'tiles-from-bed.py'))} features.bed "
        "> /work/circos_interval_to_tile/tiles.tabular"
    )
    assert node_class.render_command(
        {
            "ref_source": "gff3",
            "input": "annotations file.gff3",
            "attr": "Name",
            "output": "/work/circos_interval_to_tile",
        }
    ) == (
        f"python {shlex.quote(str(tools / 'tiles-from-gff3.py'))} 'annotations file.gff3' Name "
        "> /work/circos_interval_to_tile/tiles.tabular"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_interval_to_tile" / "tiles.tabular"]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"ref_source": "bad", "input": "features.bed"}) == (
        "ref_source must be one of: bed, gff3"
    )
    assert node_class.VALIDATE_INPUTS({"ref_source": "gff3", "input": "annotations.gff3"}) == (
        "attr is required when ref_source is gff3"
    )
    assert node_class.VALIDATE_INPUTS({"ref_source": "bed", "input": "features.bed"}) is True
    assert node_class.VALIDATE_INPUTS({"ref_source": "gff3", "input": "annotations.gff3", "attr": "Name"}) is True


def test_circos_aln_to_links_renders_alignment_conversion_command_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_aln_to_links")
    monkeypatch.delenv("BIONODULO_CIRCOS_TOOL_DIR", raising=False)
    info = shared_builtin_registry().object_info()["circos_aln_to_links"]

    assert info["display_name"] == "Circos: Alignments to links"
    assert info["category"] == "visualization"
    assert info["description"] == "Convert MAF, XMFA, or Stockholm alignments into Circos link tracks."
    assert info["input"]["required"]["input"][0] == "FILE"
    assert info["input"]["optional"]["input_ext"][1]["default"] == "maf"
    assert info["input"]["optional"]["input_ext"][1]["options"] == ["maf", "xmfa", "stockholm"]
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["circos", "biopython"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "alignment links" in info["search_aliases"]
    assert "Stockholm" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "input": "pairwise alignments.maf",
            "input_ext": "maf",
            "output": "/work/circos_aln_to_links",
        }
    ) == (
        f"python {shlex.quote(str(script_path('circos_alignments_to_links.py')))} 'pairwise alignments.maf' maf "
        "> /work/circos_aln_to_links/links.tabular"
    )
    assert node_class.render_command(
        {
            "input": "blocks.xmfa",
            "input_ext": "xmfa",
            "output": "/work/circos_aln_to_links",
        }
    ) == (
        f"python {shlex.quote(str(script_path('circos_alignments_to_links.py')))} blocks.xmfa xmfa "
        "> /work/circos_aln_to_links/links.tabular"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_aln_to_links" / "links.tabular"]

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "blocks.nex", "input_ext": "nexus"}) == (
        "input_ext must be one of: maf, xmfa, stockholm"
    )
    assert node_class.VALIDATE_INPUTS({"input": "blocks.xmfa", "input_ext": "xmfa"}) is True
    assert node_class.VALIDATE_INPUTS({"input": "blocks.maf"}) is True


def test_circos_binlinks_renders_link_density_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("circos_binlinks")
    info = shared_builtin_registry().object_info()["circos_binlinks"]

    assert info["display_name"] == "Circos: Link Density Track"
    assert info["category"] == "visualization"
    assert info["description"] == "Reduce Circos links to binned density tracks."
    assert info["input"]["required"]["linksfile"][0] == "TSV"
    assert info["input"]["optional"]["bin_size"][1]["default"] == 1000000
    assert info["input"]["optional"]["bin_size"][1]["min"] == 1
    assert info["input"]["optional"]["link_end"][1]["options"] == ["", "0", "1", "2"]
    assert info["input"]["optional"]["output_style"][1]["options"] == ["", "0", "1", "2", "3"]
    assert info["input"]["optional"]["num"][1]["default"] is False
    assert info["input"]["optional"]["log"][1]["default"] is False
    assert info["input"]["optional"]["normalize"][1]["default"] is False
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["outfile"]
    assert info["required_executables"] == ["binlinks", "sed"]
    assert info["required_conda_packages"] == ["circos", "circos-tools"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "link density" in info["search_aliases"]
    assert "stacked histogram" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "linksfile": "links track.tsv",
            "bin_size": 500000,
            "link_end": "2",
            "output_style": "3",
            "num": True,
            "log": True,
            "normalize": True,
            "output": "/work/circos_binlinks",
        }
    ) == (
        "binlinks -bin_size 500000 -link_end 2 -output_style 3 -num -log -normalize "
        "< 'links track.tsv' | sed 's/ /\\t/g' > /work/circos_binlinks/link_density.tabular"
    )
    assert node_class.render_command(
        {
            "linksfile": "links.tsv",
            "output": "/work/circos_binlinks",
        }
    ) == "binlinks -bin_size 1000000 < links.tsv | sed 's/ /\\t/g' > /work/circos_binlinks/link_density.tabular"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_binlinks" / "link_density.tabular"]

    assert node_class.VALIDATE_INPUTS({}) == "linksfile is required"
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "bin_size": "bad"}) == "bin_size must be an integer"
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "bin_size": 0}) == (
        "bin_size 0 is not possible: binlinks divides by it, so give 1 or more bases"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "link_end": "start"}) == (
        "link_end must be one of: , 0, 1, 2"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "output_style": "4"}) == (
        "output_style must be one of: , 0, 1, 2, 3"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv"}) is True


def test_circos_bundlelinks_renders_link_bundling_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("circos_bundlelinks")
    info = shared_builtin_registry().object_info()["circos_bundlelinks"]

    assert info["display_name"] == "Circos: Bundle Links"
    assert info["category"] == "visualization"
    assert info["description"] == "Bundle adjacent Circos links before plotting."
    assert info["input"]["required"]["linksfile"][0] == "TSV"
    assert info["input"]["optional"]["max_gap"][1]["default"] == ""
    assert info["input"]["optional"]["max_gap"][1]["min"] == 1
    assert info["input"]["optional"]["min_bundle_membership"][1]["default"] == 0
    assert info["input"]["optional"]["min_bundle_membership"][1]["min"] == 0
    assert info["input"]["optional"]["min_bundle_extent"][1]["min"] == 0
    assert info["input"]["optional"]["min_bundle_size"][1]["min"] == 0
    assert info["input"]["optional"]["min_bundle_identity"][1]["min"] == 0
    assert info["input"]["optional"]["min_bundle_identity"][1]["max"] == 1
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["outfile"]
    assert info["required_executables"] == ["bundlelinks", "sed"]
    assert info["required_conda_packages"] == ["circos", "circos-tools"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "bundle links" in info["search_aliases"]
    assert "ribbon" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "linksfile": "links track.tsv",
            "max_gap": 1000000,
            "min_bundle_membership": 2,
            "min_bundle_extent": 10,
            "min_bundle_size": 5,
            "min_bundle_identity": 0.75,
            "output": "/work/circos_bundlelinks",
        }
    ) == (
        "bundlelinks -max_gap 1000000 -min_bundle_membership 2 "
        "-min_bundle_size 5 -min_bundle_identity 0.75 < 'links track.tsv' "
        "| awk '$3 - $2 + 1 >= 10 && $6 - $5 + 1 >= 10' "
        "| sed 's/ /\\t/g' > /work/circos_bundlelinks/bundled_links.tabular"
    )
    assert node_class.render_command(
        {
            "linksfile": "links.tsv",
            "output": "/work/circos_bundlelinks",
        }
    ) == (
        "bundlelinks -min_bundle_membership 0 < links.tsv "
        "| sed 's/ /\\t/g' > /work/circos_bundlelinks/bundled_links.tabular"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_bundlelinks" / "bundled_links.tabular"]

    assert node_class.VALIDATE_INPUTS({}) == "linksfile is required"
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "max_gap": 0}) == (
        "max_gap must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "min_bundle_membership": -1}) == (
        "min_bundle_membership must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "min_bundle_extent": "bad"}) == (
        "min_bundle_extent must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "min_bundle_size": -1}) == (
        "min_bundle_size must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv", "min_bundle_identity": 1.1}) == (
        "min_bundle_identity must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"linksfile": "links.tsv"}) is True


def test_circos_wiggle_to_stacked_renders_multi_bigwig_command_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_wiggle_to_stacked")
    monkeypatch.delenv("BIONODULO_CIRCOS_TOOL_DIR", raising=False)
    info = shared_builtin_registry().object_info()["circos_wiggle_to_stacked"]

    assert info["display_name"] == "Circos: Stack bigWigs as Histogram"
    assert info["category"] == "visualization"
    assert info["description"] == "Convert multiple bigWig tracks into Circos stacked-histogram rows."
    assert info["input"]["required"]["input"][0] == "BIGWIG"
    assert info["input"]["required"]["input"][1]["is_list"] is True
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["circos", "pybigwig"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "stacked histogram" in info["search_aliases"]
    assert "bigWig" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert node_class.render_command(
        {
            "input": ["first signal.bw", "second.bw", "third.bw"],
            "output": "/work/circos_wiggle_to_stacked",
        }
    ) == (
        f"python {shlex.quote(str(script_path('circos_wiggle_to_stacked.py')))} 'first signal.bw' second.bw third.bw "
        "> /work/circos_wiggle_to_stacked/stacked_histogram.tabular"
    )
    assert node_class.render_command(
        {
            "input": "signal.bw",
            "output": "/work/circos_wiggle_to_stacked",
        }
    ) == (
        f"python {shlex.quote(str(script_path('circos_wiggle_to_stacked.py')))} signal.bw "
        "> /work/circos_wiggle_to_stacked/stacked_histogram.tabular"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "circos_wiggle_to_stacked" / "stacked_histogram.tabular"
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one input value is required"
    assert node_class.VALIDATE_INPUTS({"input": []}) == "at least one input value is required"
    assert node_class.VALIDATE_INPUTS({"input": ["first.bw", ""]}) == "input values must not be empty"
    assert node_class.VALIDATE_INPUTS({"input": ["first.bw", "second.bw"]}) is True
    assert node_class.VALIDATE_INPUTS({"input": "signal.bw"}) is True


def test_circos_tableviewer_renders_table_plot_command_outputs_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("circos_tableviewer")
    monkeypatch.delenv("BIONODULO_CIRCOS_TOOL_DIR", raising=False)

    def without_the_configuration(command: str) -> str:
        """The command without the two files it writes, checking that it writes them."""
        first = command.index("printf %s ")
        last = command.index("parse-table -file")
        written = command[first:last]
        assert "> /work/circos_tableviewer/circos/etc/circos.conf && printf %s " in written
        assert written.endswith("> /work/circos_tableviewer/parse_table.conf && ")
        return command[:first] + command[last:]

    info = shared_builtin_registry().object_info()["circos_tableviewer"]

    assert info["display_name"] == "Circos: Table viewer"
    assert info["category"] == "visualization"
    assert info["description"] == "Create Circos tableviewer plots from tabular matrix data."
    assert info["input"]["required"]["table"][0] == "TSV"
    assert info["input"]["optional"]["output_png"][1]["default"] is True
    assert info["input"]["optional"]["output_svg"][1]["default"] is False
    assert info["input"]["optional"]["output_tar"][1]["default"] is False
    assert info["input"]["optional"]["segment_label_size"][1]["default"] == 50
    assert info["input"]["optional"]["tick_label_size"][1]["default"] == 24
    assert info["input"]["optional"]["segment_font"][1]["options"] == [
        "light",
        "normal",
        "default",
        "semibold",
        "bold",
        "italic",
        "bolditalic",
        "italicbold",
    ]
    assert info["input"]["optional"]["max_ticks"][1]["default"] == 5000
    assert info["input"]["optional"]["max_ticks"][1]["min"] == 200
    assert info["input"]["optional"]["max_ideograms"][1]["default"] == 200
    assert info["input"]["optional"]["max_links"][1]["default"] == 25000
    assert info["input"]["optional"]["max_points_per_track"][1]["default"] == 25000
    assert info["output"] == ["IMAGE", "IMAGE", "TAR"]
    assert info["output_name"] == ["output_png", "output_svg", "output_tar"]
    assert info["required_executables"] == ["parse-table", "make-conf", "circos", "tar"]
    assert info["required_conda_packages"] == ["circos", "circos-tools", "tar"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/circos"
    assert info["citation_dois"] == ["10.1093/gigascience/giaa065", "10.1101/gr.092759.109"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1093/gigascience/giaa065",
        "https://doi.org/10.1101/gr.092759.109",
    ]
    assert "Galactic Circos" in info["citation_text"]
    assert "tableviewer" in info["search_aliases"]
    assert "matrix table" in info["search_aliases"]
    assert info["version"] == "0.69.8+galaxy12"

    assert without_the_configuration(node_class.render_command(
        {
            "table": "matrix table.tsv",
            "output": "/work/circos_tableviewer",
        }
    )) == (
        "mkdir -p /work/circos_tableviewer/circos/data /work/circos_tableviewer/circos/etc && "
        "parse-table -file 'matrix table.tsv' "
        "-conf /work/circos_tableviewer/parse_table.conf "
        "> /work/circos_tableviewer/tmp && make-conf -dir /work/circos_tableviewer/circos/data "
        "< /work/circos_tableviewer/tmp && tar -czf /work/circos_tableviewer/circos.tar.gz "
        "-C /work/circos_tableviewer circos && cd /work/circos_tableviewer/circos && "
        "circos -conf etc/circos.conf && mv circos.png ../circos.png"
    )
    assert without_the_configuration(node_class.render_command(
        {
            "table": "matrix.tsv",
            "output_svg": True,
            "output_tar": True,
            "output": "/work/circos_tableviewer",
        }
    )) == (
        "mkdir -p /work/circos_tableviewer/circos/data /work/circos_tableviewer/circos/etc && "
        "parse-table -file matrix.tsv "
        "-conf /work/circos_tableviewer/parse_table.conf "
        "> /work/circos_tableviewer/tmp && make-conf -dir /work/circos_tableviewer/circos/data "
        "< /work/circos_tableviewer/tmp && tar -czf /work/circos_tableviewer/circos.tar.gz "
        "-C /work/circos_tableviewer circos && cd /work/circos_tableviewer/circos && "
        "circos -conf etc/circos.conf && mv circos.png ../circos.png && mv circos.svg ../circos.svg"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "circos_tableviewer" / "circos.png"]
    assert node_class.PLAN_OUTPUTS({"output_svg": True, "output_tar": True}, tmp_path) == [
        tmp_path / "circos_tableviewer" / "circos.png",
        tmp_path / "circos_tableviewer" / "circos.svg",
        tmp_path / "circos_tableviewer" / "circos.tar.gz",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "table is required"
    assert node_class.VALIDATE_INPUTS({"table": "matrix.tsv", "output_png": False}) == (
        "at least one of output_png, output_svg, or output_tar must be selected"
    )
    assert node_class.VALIDATE_INPUTS({"table": "matrix.tsv", "max_ticks": 199}) == (
        "max_ticks must be greater than or equal to 200"
    )
    assert node_class.VALIDATE_INPUTS({"table": "matrix.tsv", "segment_label_size": "big"}) == (
        "segment_label_size must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"table": "matrix.tsv", "segment_font": "giant"}) == (
        "segment_font must be one of: light, normal, default, semibold, bold, italic, bolditalic, italicbold"
    )
    assert node_class.VALIDATE_INPUTS({"table": "matrix.tsv"}) is True


def test_bellavista_prepare_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["bellavista_prepare"]

    assert info["display_name"] == "Bellavista"
    assert info["category"] == "visualization"
    assert info["description"] == "Prepare large images for bellavista visualizer."
    assert info["input"]["required"]["images"][0] == "FILE"
    assert info["input"]["required"]["images"][1]["is_list"] is True
    assert info["input"]["optional"]["technology"][1]["default"] == "MERSCOPE"
    assert info["input"]["optional"]["technology"][1]["options"] == ["Xenium", "MERSCOPE"]
    assert info["input"]["optional"]["transcript_filename"][0] == "FILE"
    assert info["input"]["optional"]["um_to_px_transform"][0] == "CSV"
    assert info["input"]["optional"]["config"][1]["default"] is True
    assert info["input"]["optional"]["script_path"][1]["default"] == "bellavista.bash"
    assert info["output"] == ["TGZ", "JSON"]
    assert info["output_name"] == ["bellavista_output", "config"]
    assert info["required_executables"] == ["bash", "cat", "chmod", "cp", "mkdir", "tar"]
    assert info["required_conda_packages"] == []
    assert info["documentation_url"] == "https://github.com/pkosurilab/BellaVista"
    assert info["citation_dois"] == ["10.1016/j.bpj.2024.11.3199"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1016/j.bpj.2024.11.3199",
        "https://github.com/pkosurilab/BellaVista",
    ]
    assert "Imaging-Based Spatial Transcriptomics" in info["citation_text"]
    assert "spatial transcriptomics" in info["search_aliases"]


def test_bellavista_prepare_renders_merscope_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("bellavista_prepare")
    helper = _galaxy_helper(tmp_path, "bellavista.bash") / "bellavista.bash"
    inputs = {
        "technology": "MERSCOPE",
        "images": ["mosaic PolyT z3.tif", "mosaic_PolyT_z4.ome.tiff"],
        "plot_transcripts": True,
        "transcript_filename": "detected transcripts.csv",
        "plot_all_genes": "No",
        "selected_genes": "Actb, Gapdh",
        "plot_cell_seg": True,
        "cell_segmentation": "cell boundaries.parquet",
        "plot_nuclear_seg": False,
        "um_to_px_transform": "micron transform.csv",
        "z_plane": 3,
        "transcript_point_size": 2,
        "rotate_angle": -90,
        "timeout": 42,
        "script_path": "bellavista.bash",
        "output": "/work/bellavista_prepare",
    }
    with pytest.raises(ValueError, match="needs the helper script bellavista.bash"):
        node_class.render_command(inputs)

    assert node_class.render_command(
        {
            "technology": "MERSCOPE",
            "images": ["mosaic PolyT z3.tif", "mosaic_PolyT_z4.ome.tiff"],
            "plot_transcripts": True,
            "transcript_filename": "detected transcripts.csv",
            "plot_all_genes": "No",
            "selected_genes": "Actb, Gapdh",
            "plot_cell_seg": True,
            "cell_segmentation": "cell boundaries.parquet",
            "plot_nuclear_seg": False,
            "um_to_px_transform": "micron transform.csv",
            "z_plane": 3,
            "transcript_point_size": 2,
            "rotate_angle": -90,
            "timeout": 42,
            "script_path": str(helper),
            "output": "/work/bellavista_prepare",
        }
    ) == (
        "export TIME_LIMIT_SECONDS=42 && export BELLAVISTA_DIR=/work/bellavista_prepare/input/ && "
        "mkdir -p /work/bellavista_prepare/input /work/bellavista_prepare/input/BellaVista_output "
        "/work/bellavista_prepare/input/data && "
        "chmod -R 777 /work/bellavista_prepare/input/ && "
        "cp 'detected transcripts.csv' /work/bellavista_prepare/input/data/transcripts.csv && "
        "cp 'mosaic PolyT z3.tif' /work/bellavista_prepare/input/data/image_1.tif && "
        "cp mosaic_PolyT_z4.ome.tiff /work/bellavista_prepare/input/data/image_2.ome.tiff && "
        "cp 'cell boundaries.parquet' /work/bellavista_prepare/input/data/cell_segmentation.parquet && "
        "cp 'micron transform.csv' /work/bellavista_prepare/input/data/micron_to_mosaic_pixel_transform.csv && "
        "printf %s '"
        '{"system":"MERSCOPE","data_folder":"./","create_bellavista_inputs":true,'
        '"visualization_parameters":{"plot_image":true,"plot_transcripts":true,"plot_cell_seg":true,'
        '"plot_nuclear_seg":false,"genes_visible_on_startup":false,"plot_allgenes":false,'
        '"selected_genes":["Actb","Gapdh"],"rotate_angle":-90,"transcript_point_size":2},'
        '"input_files":{"images":["data/image_1.tif","data/image_2.ome.tiff"],'
        '"cell_segmentation":"data/cell_segmentation.parquet",'
        '"um_to_px_transform":"data/micron_to_mosaic_pixel_transform.csv",'
        '"transcript_filename":"data/transcripts.csv","z_plane":3}}'
        "' > /work/bellavista_prepare/input/config.json && "
        "cat /work/bellavista_prepare/input/config.json && "
        "cp /work/bellavista_prepare/input/config.json /work/bellavista_prepare/input/config_orig.json && "
        f"cd /work/bellavista_prepare/input/ && bash {shlex.quote(str(helper))} && "
        "cd /work/bellavista_prepare && tar -czf /work/bellavista_prepare/bellavista.tar.gz input/"
    )
    assert node_class.PLAN_OUTPUTS({"config": True}, tmp_path) == [
        tmp_path / "bellavista_prepare" / "bellavista.tar.gz",
        tmp_path / "bellavista_prepare" / "input" / "config_orig.json",
    ]
    assert node_class.PLAN_OUTPUTS({"config": False}, tmp_path) == [
        tmp_path / "bellavista_prepare" / "bellavista.tar.gz",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "images is required"
    assert node_class.VALIDATE_INPUTS({"images": ["mosaic.tif"], "technology": "bad"}) == (
        "technology must be one of: Xenium, MERSCOPE"
    )
    assert node_class.VALIDATE_INPUTS({"images": ["mosaic.tif"], "technology": "MERSCOPE"}) == (
        "um_to_px_transform is required for MERSCOPE"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "images": ["mosaic.tif"],
            "technology": "Xenium",
            "plot_transcripts": True,
        }
    ) == "transcript_filename is required when plot_transcripts is true"
    assert node_class.VALIDATE_INPUTS(
        {
            "images": ["mosaic.tif"],
            "technology": "Xenium",
            "plot_transcripts": True,
            "transcript_filename": "detected.csv",
            "plot_all_genes": "No",
        }
    ) == "selected_genes is required when plot_all_genes is No"
    assert node_class.VALIDATE_INPUTS(
        {
            "images": ["mosaic.tif"],
            "technology": "Xenium",
            "plot_transcripts": False,
            "plot_cell_seg": True,
        }
    ) == "cell_segmentation is required when plot_cell_seg is true"
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "images": ["mosaic.tif"],
                "technology": "Xenium",
                "plot_transcripts": False,
                "plot_cell_seg": False,
                "plot_nuclear_seg": False,
            }
        )
        is True
    )


def test_biapy_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["biapy"]

    assert info["display_name"] == "Build a workflow with BiaPy"
    assert info["category"] == "ai"
    assert info["description"] == "Run BiaPy deep-learning workflows for bioimage analysis."
    assert info["input"]["optional"]["selected_mode"][1]["default"] == "custom_cfg"
    assert info["input"]["optional"]["selected_mode"][1]["options"] == ["custom_cfg", "create_new_cfg"]
    assert info["input"]["optional"]["workflow"][1]["options"] == [
        "semantic",
        "instance",
        "detection",
        "denoising",
        "sr",
        "cls",
        "sr2",
        "i2i",
    ]
    assert info["input"]["optional"]["phase"][1]["options"] == ["train_test", "train", "test"]
    assert info["input"]["optional"]["selected_outputs"][1]["multiple"] is True
    assert info["input"]["optional"]["raw_train"][0] == "FILE"
    assert info["input"]["optional"]["raw_train"][1]["is_list"] is True
    assert info["output"] == ["DIRECTORY", "DIRECTORY", "DIRECTORY", "DIRECTORY", "DIRECTORY", "YAML"]
    assert info["output_name"] == [
        "predictions_raw",
        "predictions_post_proc",
        "test_metrics",
        "train_charts",
        "train_logs",
        "config_file",
    ]
    assert info["required_executables"] == ["biapy", "ln", "mkdir", "mktemp", "mv", "python3"]
    assert info["required_conda_packages"] == []
    assert info["documentation_url"] == "https://biapy.readthedocs.io/"
    assert info["citation_dois"] == ["10.1038/s41592-025-02699-y"]
    assert info["citation_urls"] == ["https://doi.org/10.1038/s41592-025-02699-y"]
    assert "accessible deep learning on bioimages" in info["citation_text"]
    assert "BioImage Model Zoo" in info["search_aliases"]


def test_biapy_renders_create_new_config_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biapy")
    helper = _galaxy_helper(tmp_path, "create_yaml.py") / "create_yaml.py"

    assert node_class.render_command(
        {
            "selected_mode": "create_new_cfg",
            "workflow": "semantic",
            "is_3d": "2d",
            "obj_slices": "",
            "obj_size": "0-25",
            "img_channel": 1,
            "model_source": "bmz_pretrained",
            "bmz_model_name": "sensible-cat",
            "phase": "test",
            "raw_test": ["im 0000.png"],
            "gt_test": ["mask_0000.png"],
            "selected_outputs": ["raw", "metrics"],
            "create_yaml_script": str(helper),
            "threads": 4,
            "output": "/work/biapy",
        }
    ) == (
        "set -xeu && export OPENCV_IO_ENABLE_OPENEXR=0 && "
        "WORKTMP=$(mktemp -d galaxy-torchinductor.XXXXXX) && "
        "export TORCHINDUCTOR_CACHE_DIR=$WORKTMP/torchinductor && mkdir -p $TORCHINDUCTOR_CACHE_DIR && "
        "mkdir -p /work/biapy/output /work/biapy/output/my_experiment/checkpoints && "
        f"python3 {shlex.quote(str(helper))} --new_config --num_cpus ${{GALAXY_SLOTS:-4}} "
        "--out_config_path /work/biapy/config.yaml --biapy_version 3.6.8 --workflow semantic --dims 2d "
        "--obj_slices '' --obj_size 0-25 --img_channel 1 --model_source bmz --model sensible-cat "
        "--test_raw_path /work/biapy/dataset/test/raw --test_gt_path /work/biapy/dataset/test/gt && "
        "mkdir -p /work/biapy/dataset/test/raw && ln -fs 'im 0000.png' /work/biapy/dataset/test/raw/test-0.png && "
        "mkdir -p /work/biapy/dataset/test/gt && ln -fs mask_0000.png /work/biapy/dataset/test/gt/test-gt-0.png && "
        "biapy --config /work/biapy/config.yaml --result_dir /work/biapy/output --name my_experiment --run_id 1 "
        "--gpu ${GALAXY_BIAPY_GPU_STRING:-\"\"} && "
        "{ if [ -d /work/biapy/output/my_experiment/results/my_experiment_1/per_image_instances ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/per_image_instances/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/full_image_instances ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/full_image_instances/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/per_image_binarized ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/per_image_binarized/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/full_image_binarized ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/full_image_binarized/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/full_image ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/full_image/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/per_image_local_max_check ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/per_image_local_max_check/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/as_3d_stack_binarized ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/as_3d_stack_binarized/* /work/biapy/raw/; "
        "elif [ -d /work/biapy/output/my_experiment/results/my_experiment_1/per_image ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/per_image/* /work/biapy/raw/; "
        "elif [ -f /work/biapy/output/my_experiment/results/my_experiment_1/predictions.csv ]; "
        "then mkdir -p /work/biapy/raw && mv /work/biapy/output/my_experiment/results/my_experiment_1/predictions.csv /work/biapy/raw/; fi; } && "
        "{ if [ -f /work/biapy/output/my_experiment/results/my_experiment_1/test_results_metrics.csv ]; then mkdir -p /work/biapy/metrics && "
        "mv /work/biapy/output/my_experiment/results/my_experiment_1/test_results_metrics.csv /work/biapy/metrics/; fi; }"
    )
    assert node_class.PLAN_OUTPUTS({"selected_outputs": ["raw", "metrics"], "gt_test": ["mask.png"]}, tmp_path) == [
        tmp_path / "biapy" / "raw",
        tmp_path / "biapy" / "metrics",
        tmp_path / "biapy" / "config.yaml",
    ]

    assert node_class.VALIDATE_INPUTS({"selected_mode": "bad"}) == (
        "selected_mode must be one of: custom_cfg, create_new_cfg"
    )
    assert node_class.VALIDATE_INPUTS({"selected_mode": "custom_cfg"}) == "config_path is required for custom_cfg mode"
    assert node_class.VALIDATE_INPUTS({"selected_mode": "create_new_cfg", "workflow": "bad"}) == (
        "workflow must be one of: semantic, instance, detection, denoising, sr, cls, sr2, i2i"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "selected_mode": "create_new_cfg",
            "workflow": "semantic",
            "phase": "test",
            "model_source": "bmz_pretrained",
        }
    ) == "raw_test is required when phase includes test"
    assert node_class.VALIDATE_INPUTS(
        {
            "selected_mode": "create_new_cfg",
            "workflow": "semantic",
            "phase": "test",
            "raw_test": ["im.png"],
            "model_source": "bmz_pretrained",
            "bmz_model_name": "",
        }
    ) == "bmz_model_name is required for BioImage Model Zoo models"
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "selected_mode": "create_new_cfg",
                "workflow": "semantic",
                "phase": "test",
                "raw_test": ["im.png"],
                "model_source": "bmz_pretrained",
                "bmz_model_name": "sensible-cat",
            }
        )
        is True
    )


def test_biapy_renders_custom_config_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("biapy")
    inputs = {
        "selected_mode": "custom_cfg",
        "config_path": "example.yaml",
        "biapy_model_path": "checkpoint.safetensors",
        "raw_train": ["train-a.tif"],
        "gt_train": ["mask-a.tif"],
        "raw_test": ["test-a.tif"],
        "selected_outputs": ["tlogs", "checkpoint"],
        "create_yaml_script": "create_yaml.py",
        "threads": 2,
        "output": "/work/biapy",
    }

    with pytest.raises(ValueError, match="needs the helper script create_yaml.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "create_yaml.py") / "create_yaml.py"
    assert node_class.render_command({**inputs, "create_yaml_script": str(helper)}) == (
        "set -xeu && export OPENCV_IO_ENABLE_OPENEXR=0 && "
        "WORKTMP=$(mktemp -d galaxy-torchinductor.XXXXXX) && "
        "export TORCHINDUCTOR_CACHE_DIR=$WORKTMP/torchinductor && mkdir -p $TORCHINDUCTOR_CACHE_DIR && "
        "mkdir -p /work/biapy/output /work/biapy/output/my_experiment/checkpoints && "
        "ln -fs checkpoint.safetensors /work/biapy/output/my_experiment/checkpoints/checkpoint.safetensors && "
        f"python3 {shlex.quote(str(helper))} --input_config_path example.yaml --num_cpus ${{GALAXY_SLOTS:-2}} "
        "--out_config_path /work/biapy/config.yaml --biapy_version 3.6.8 "
        "--raw_train /work/biapy/dataset/train/raw --gt_train /work/biapy/dataset/train/gt "
        "--test_raw_path /work/biapy/dataset/test/raw "
        "--model /work/biapy/output/my_experiment/checkpoints/checkpoint.safetensors --model_source biapy && "
        "mkdir -p /work/biapy/dataset/train/raw && ln -fs train-a.tif /work/biapy/dataset/train/raw/training-0.tif && "
        "mkdir -p /work/biapy/dataset/train/gt && ln -fs mask-a.tif /work/biapy/dataset/train/gt/training-gt-0.tif && "
        "mkdir -p /work/biapy/dataset/test/raw && ln -fs test-a.tif /work/biapy/dataset/test/raw/test-0.tif && "
        "biapy --config /work/biapy/config.yaml --result_dir /work/biapy/output --name my_experiment --run_id 1 "
        "--gpu ${GALAXY_BIAPY_GPU_STRING:-\"\"} && "
        "{ if [ -d /work/biapy/output/my_experiment/train_logs ]; then "
        "for f in /work/biapy/output/my_experiment/train_logs/*.txt; do "
        'if [ -f "$f" ]; then mkdir -p /work/biapy/train_logs && cp "$f" /work/biapy/train_logs/; fi; done; fi; }'
    )


BIAPY_COLLECTIONS = ["raw", "post_proc", "metrics", "tcharts", "tlogs", "checkpoint"]
BIAPY_TESTS = ["predictions_raw", "predictions_post_proc"]
BIAPY_TRAINS = ["train_charts", "train_logs"]


@pytest.mark.parametrize(
    ("settings", "made"),
    [
        ({"phase": "train"}, BIAPY_TRAINS),
        ({"phase": "train", "gt_test": ["mask.tif"]}, BIAPY_TRAINS),
        ({"phase": "test"}, BIAPY_TESTS),
        ({"phase": "test", "gt_test": ["mask.tif"]}, [*BIAPY_TESTS, "test_metrics"]),
        ({"phase": "train_test"}, [*BIAPY_TESTS, *BIAPY_TRAINS]),
        ({"phase": "train_test", "gt_test": ["mask.tif"]}, [*BIAPY_TESTS, "test_metrics", *BIAPY_TRAINS]),
        ({"phase": "train", "selected_outputs": ["raw"]}, []),
        ({"phase": "test", "selected_outputs": ["tlogs"]}, []),
    ],
)
def test_biapy_plans_the_collections_its_phase_fills_and_makes_no_folder(
    tmp_path: Path, settings: dict[str, Any], made: list[str]
) -> None:
    node_class = _node_class("biapy")

    planned = node_class.PLAN_OUTPUTS({"selected_outputs": BIAPY_COLLECTIONS, **settings}, tmp_path)

    assert list(outputs_by_name(node_class, planned)) == [*made, "config_file"]
    assert not any((tmp_path / "biapy").iterdir())


class _BiaPyStandIn:
    """Runs the command of a BiaPy step in a shell, with *writes* in the place of BiaPy."""

    def __init__(self, folder: Path, writes: str) -> None:
        self.node_dir, self.writes = folder / "step", writes

    async def run_command(self, cmd: str, **_kwargs: Any) -> dict[str, Any]:
        # BiaPy 3.6.8 writes below --result_dir, in the folder of the job and of the run.
        found = 'while [ $# -gt 0 ]; do [ "$1" = --result_dir ] && out="$2/my_experiment"; shift; done; run="$out/results/my_experiment_1"'
        config = 'while [ $# -gt 0 ]; do [ "$1" = --out_config_path ] && touch "$2"; shift; done'
        programs = {"python3": config, "biapy": f"{found}; mkdir -p \"$run\"; {self.writes}"}
        done = _shell(self.node_dir, cmd, programs)
        return {"returncode": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


async def _run_biapy(tmp_path: Path, writes: str, **settings: Any) -> dict[str, Any]:
    node_class = _node_class("biapy")
    helper = _galaxy_helper(tmp_path, "create_yaml.py") / "create_yaml.py"
    mask = tmp_path / "mask.tif"
    mask.touch()
    inputs = as_the_engine_gives_them(
        node_class,
        {
            "config_path": "a.yaml", "create_yaml_script": str(helper), "phase": "train_test", "gt_test": [str(mask)],
            "selected_outputs": BIAPY_COLLECTIONS, **settings,
        },
    )
    raw = await node_class().run(context=_BiaPyStandIn(tmp_path, writes), **inputs)
    return normalize_result(raw, node_class)["outputs"]


@needs_shell
@pytest.mark.asyncio
async def test_biapy_hands_on_the_folders_it_filled_and_no_empty_one(tmp_path: Path) -> None:
    """A workflow without post-processing, a chart or a metric says so only by what it does not write."""
    made = await _run_biapy(tmp_path, 'mkdir -p "$run/full_image" "$run/charts" "$out/train_logs"; touch "$run/full_image/a.tif" "$out/train_logs/l.txt"')

    assert list(made) == ["predictions_raw", "train_logs", "config_file"]
    assert [path.name for path in Path(made["predictions_raw"]).iterdir()] == ["a.tif"]
    assert [path.name for path in Path(made["train_logs"]).iterdir()] == ["l.txt"]


@needs_shell
@pytest.mark.asyncio
async def test_biapy_hands_on_every_collection_it_filled(tmp_path: Path) -> None:
    filled = (
        'mkdir -p "$run/per_image" "$run/full_image_post_processing" "$run/charts" "$out/train_logs"; '
        'touch "$run/per_image/a.tif" "$run/full_image_post_processing/a.tif" "$run/charts/c.png" "$out/train_logs/l.txt"; '
        'echo iou > "$run/test_results_metrics.csv"'
    )
    made = await _run_biapy(tmp_path, filled)

    assert list(made) == [*BIAPY_TESTS, "test_metrics", *BIAPY_TRAINS, "config_file"]
    assert [path.name for path in Path(made["test_metrics"]).iterdir()] == ["test_results_metrics.csv"]


@needs_shell
@pytest.mark.asyncio
@pytest.mark.parametrize("selected", [["raw"], ["raw", "metrics"], ["metrics", "tlogs"]])
async def test_a_biapy_that_fails_fails_the_step(tmp_path: Path, selected: list[str]) -> None:
    """The command ended in "|| true" with metrics chosen, and a failed run came out well with empty folders."""
    with pytest.raises(RuntimeError, match=r"Command failed \(exit 7\)"):
        await _run_biapy(tmp_path, "exit 7", selected_outputs=selected)


def test_export2graphlan_renders_conversion_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("export2graphlan")
    info = shared_builtin_registry().object_info()["export2graphlan"]

    assert info["output"] == ["TXT", "TXT"]
    assert info["output_name"] == ["tree", "annotation"]
    assert info["input"]["required"]["lefse_input"][0] == "FILE"
    assert "10.7717/peerj.1029" in info["citation_dois"]
    assert node_class.render_command(
        {
            "lefse_input": "profile table.tsv",
            "lefse_output": "lefse result.tsv",
            "annotations": "2,3",
            "external_annotations": "4",
            "background_levels": "1,2",
            "background_clades": "k__Bacteria,p__Firmicutes",
            "background_colors": "(0;0;0.9),(60;0.4;0.8)",
            "title": "Microbiome tree",
            "title_font_size": 18,
            "def_clade_size": 10,
            "min_clade_size": 20,
            "max_clade_size": 200,
            "def_font_size": 10,
            "min_font_size": 8,
            "max_font_size": 12,
            "annotation_legend_font_size": 10,
            "abundance_threshold": 20.5,
            "most_abundant": 15,
            "least_biomarkers": 3,
            "fname_row": 0,
            "sname_row": 1,
            "metadata_rows": 2,
            "skip_rows": "0,1",
            "sperc": 75.0,
            "fperc": 80.0,
            "stop": 6,
            "ftop": 8,
            "output": "/work/export2graphlan",
        }
    ) == [
        "export2graphlan.py",
        "--lefse_input",
        "profile table.tsv",
        "--lefse_output",
        "lefse result.tsv",
        "-t",
        "/work/export2graphlan/tree.txt",
        "-a",
        "/work/export2graphlan/annotation.txt",
        "--annotations",
        "2,3",
        "--external_annotations",
        "4",
        "--background_levels",
        "1,2",
        "--background_clades",
        "k__Bacteria,p__Firmicutes",
        "--background_colors",
        "(0;0;0.9),(60;0.4;0.8)",
        "--title",
        "Microbiome tree",
        "--title_font_size",
        "18",
        "--def_clade_size",
        "10",
        "--min_clade_size",
        "20",
        "--max_clade_size",
        "200",
        "--def_font_size",
        "10",
        "--min_font_size",
        "8",
        "--max_font_size",
        "12",
        "--annotation_legend_font_size",
        "10",
        "--abundance_threshold",
        "20.5",
        "--most_abundant",
        "15",
        "--least_biomarkers",
        "3",
        "--fname_row",
        "0",
        "--sname_row",
        "1",
        "--metadata_rows",
        "2",
        "--skip_rows",
        "0,1",
        "--sperc",
        "75",
        "--fperc",
        "80",
        "--stop",
        "6",
        "--ftop",
        "8",
    ]

    assert node_class.render_command({"lefse_input": "profile.tsv", "output": "/work/export2graphlan"}) == [
        "export2graphlan.py",
        "--lefse_input",
        "profile.tsv",
        "-t",
        "/work/export2graphlan/tree.txt",
        "-a",
        "/work/export2graphlan/annotation.txt",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "export2graphlan" / "tree.txt",
        tmp_path / "export2graphlan" / "annotation.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "lefse_input is required"
    assert node_class.VALIDATE_INPUTS({"lefse_input": "profile.tsv", "title_font_size": 0}) == "title_font_size must be >= 1"
    assert node_class.VALIDATE_INPUTS({"lefse_input": "profile.tsv", "abundance_threshold": -0.1}) == (
        "abundance_threshold must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"lefse_input": "profile.tsv", "skip_rows": "0,two"}) == (
        "skip_rows must be comma-separated integer row indexes"
    )
    assert node_class.VALIDATE_INPUTS({"lefse_input": "profile.tsv"}) is True


def test_graphlan_annotate_renders_annotation_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("graphlan_annotate")
    info = shared_builtin_registry().object_info()["graphlan_annotate"]

    assert info["output"] == ["PHYLOXML"]
    assert info["output_name"] == ["output_tree"]
    assert info["input"]["required"]["input_tree"][0] == "PHYLOGENY_TREE"
    assert "10.7717/peerj.1029" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_tree": "tree.nwk",
            "annot": "annotation.txt",
            "output": "/work/graphlan_annotate",
        }
    ) == [
        "graphlan_annotate.py",
        "--annot",
        "annotation.txt",
        "tree.nwk",
        "/work/graphlan_annotate/output_tree.phyloxml",
    ]
    assert node_class.render_command({"input_tree": "tree.nhx", "output": "/work/graphlan_annotate"}) == [
        "graphlan_annotate.py",
        "tree.nhx",
        "/work/graphlan_annotate/output_tree.phyloxml",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "graphlan_annotate" / "output_tree.phyloxml",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_tree is required"
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.nwk"}) is True


def test_graphlan_renders_tree_image_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("graphlan")
    info = shared_builtin_registry().object_info()["graphlan"]

    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["image"]
    assert info["input"]["required"]["input_tree"][0] == "PHYLOGENY_TREE"
    assert info["input"]["optional"]["image_format"][1]["options"] == ["png", "pdf", "ps", "eps", "svg"]
    assert "10.7717/peerj.1029" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_tree": "intermediary_tree.xml",
            "image_format": "png",
            "dpi": 100,
            "size": 7,
            "pad": 2,
            "output": "/work/graphlan",
        }
    ) == [
        "graphlan.py",
        "--format",
        "png",
        "--size",
        "7",
        "--pad",
        "2",
        "--dpi",
        "100",
        "intermediary_tree.xml",
        "/work/graphlan/image.png",
    ]
    assert node_class.render_command(
        {
            "input_tree": "intermediary_tree.xml",
            "image_format": "svg",
            "size": 10,
            "output": "/work/graphlan",
        }
    ) == [
        "graphlan.py",
        "--format",
        "svg",
        "--size",
        "10",
        "intermediary_tree.xml",
        "/work/graphlan/image.svg",
    ]
    assert node_class.PLAN_OUTPUTS({"image_format": "pdf"}, tmp_path) == [
        tmp_path / "graphlan" / "image.pdf",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_tree is required"
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.xml", "image_format": "jpg"}) == (
        "image_format must be one of: png, pdf, ps, eps, svg"
    )
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.xml", "size": 0}) == "size must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.xml", "image_format": "png", "dpi": 0}) == "dpi must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input_tree": "tree.xml", "image_format": "svg"}) is True


def test_qq_manhattan_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["qq_manhattan"]

    assert info["display_name"] == "Manhattan Plots"
    assert info["category"] == "visualization"
    assert info["description"] == "Create a GWAS Manhattan plot PDF from a tabular association-results file."
    assert info["output"] == ["PDF"]
    assert info["output_name"] == ["manhattan"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["r-qqman", "r-optparse"]
    assert info["documentation_url"] == "https://cran.r-project.org/package=qqman"
    assert info["citation_dois"] == ["10.1101/005165", "10.21105/joss.00731"]
    assert info["citation_urls"] == ["https://doi.org/10.1101/005165", "https://doi.org/10.21105/joss.00731"]
    assert "qqman" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "GWAS Manhattan plot" in info["search_aliases"]
    assert info["input"]["required"]["data"][0] == "TSV"
    assert info["input"]["optional"]["pval"][1]["default"] == "P"
    assert info["input"]["optional"]["chr"][1]["default"] == "CHR"
    assert info["input"]["optional"]["bp"][1]["default"] == "BP"
    assert info["input"]["optional"]["snp"][1]["default"] == "SNP"
    assert info["input"]["optional"]["name"][1]["default"] == "Manhattan Plot"


def test_qq_manhattan_renders_rscript_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("qq_manhattan")

    assert node_class.render_command(
        {
            "data": "assoc results.tsv",
            "pval": "P_BOLT_LMM",
            "chr": "#CHR",
            "bp": "POS",
            "snp": "rsid",
            "name": "Height GWAS",
            "script_path": "/tools/qq_tools/manhattan.R",
            "output": "/work/qq_manhattan",
        }
    ) == (
        "Rscript /tools/qq_tools/manhattan.R --file 'assoc results.tsv' --pval P_BOLT_LMM "
        "--chr '#CHR' --bp POS --snp rsid --name 'Height GWAS'"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "qq_manhattan" / "manhattan.pdf",
    ]


def test_qq_manhattan_validates_required_columns_and_title() -> None:
    node_class = _node_class("qq_manhattan")

    assert node_class.VALIDATE_INPUTS({}) == "data is required"
    assert node_class.VALIDATE_INPUTS({"data": "assoc.tsv", "pval": ""}) == "pval column name is required"
    assert node_class.VALIDATE_INPUTS({"data": "assoc.tsv", "chr": ""}) == "chr column name is required"
    assert node_class.VALIDATE_INPUTS({"data": "assoc.tsv", "bp": ""}) == "bp column name is required"
    assert node_class.VALIDATE_INPUTS({"data": "assoc.tsv", "snp": ""}) == "snp column name is required"
    assert node_class.VALIDATE_INPUTS({"data": "assoc.tsv", "name": ""}) == "plot title is required"
    assert node_class.VALIDATE_INPUTS({"data": "assoc.tsv"}) is True
