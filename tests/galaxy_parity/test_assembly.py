from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from bionodulo.nodes.planned_outputs import outputs_by_name
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_berokka_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["berokka"]

    assert node_info["display_name"] == "Berokka"
    assert node_info["category"] == "assembly"
    assert node_info["description"] == "Trim, circularise, orient and filter long read bacterial genome assemblies."
    assert node_info["output"] == ["FASTA", "TSV"]
    assert node_info["output_name"] == ["trimmed", "results"]
    assert node_info["required_executables"] == ["berokka"]
    assert node_info["required_conda_packages"] == ["berokka"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/berokka"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/berokka"]
    assert "Faster Trim, circularise and orient" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Circlator" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_file"][0] == "FASTA"
    assert node_info["input"]["optional"]["filter_fasta"][0] == "FASTA"
    assert node_info["input"]["optional"]["read_length"][1]["default"] == 60000
    assert node_info["input"]["optional"]["read_length"][1]["min"] == 28
    assert node_info["input"]["optional"]["fuzz"][1]["default"] == 5
    assert node_info["input"]["optional"]["anno"][1]["default"] is True


def test_berokka_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("berokka")

    assert node_class.render_command(
        {
            "input_file": "assembly.fasta",
            "output": "/work/berokka",
        }
    ) == (
        "berokka --outdir /work/berokka/default assembly.fasta --readlen 60000 --fuzz 5 && "
        "cp /work/berokka/default/02.trimmed.fa /work/berokka/trimmed.fasta && "
        "cp /work/berokka/default/03.results.tab /work/berokka/results.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "berokka" / "trimmed.fasta",
        tmp_path / "berokka" / "results.tsv",
    ]


def test_berokka_renders_filter_and_no_annotation_options() -> None:
    node_class = _node_class("berokka")

    assert node_class.render_command(
        {
            "input_file": "long read assembly.fasta",
            "filter_fasta": "pacbio control.fasta",
            "read_length": 100,
            "fuzz": 50,
            "anno": False,
            "output": "/work/berokka",
        }
    ) == (
        "berokka --outdir /work/berokka/default 'long read assembly.fasta' --filter 'pacbio control.fasta' "
        "--readlen 100 --fuzz 50 --noanno && cp /work/berokka/default/02.trimmed.fa "
        "/work/berokka/trimmed.fasta && cp /work/berokka/default/03.results.tab /work/berokka/results.tsv"
    )


def test_berokka_validates_required_input_and_numeric_bounds() -> None:
    node_class = _node_class("berokka")

    assert node_class.VALIDATE_INPUTS({}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "assembly.fasta", "read_length": 27}) == (
        "read_length must be at least 28"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "assembly.fasta", "read_length": "bad"}) == (
        "read_length must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "assembly.fasta", "fuzz": "bad"}) == "fuzz must be an integer"
    assert node_class.VALIDATE_INPUTS({"input_file": "assembly.fasta", "read_length": 28, "fuzz": 0}) is True


def test_busco_renders_galaxy_aligned_completeness_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("busco")

    cmd = node_class.render_command(
        {
            "input": "assembly.fasta",
            "mode": "genome",
            "lineage_dataset": "bacteria_odb10",
            "lineage_mode": "select_lineage",
            "gene_predictor": "miniprot",
            "threads": 8,
            "offline": True,
            "download_path": "/db/busco",
            "evalue": 0.001,
            "limit": 3,
            "contig_break": 10,
            "output": "/work/busco",
        }
    )

    assert cmd[:2] == ["bash", "-c"]
    assert cmd[2] == (
        "busco --in assembly.fasta --mode genome --out busco_galaxy --out_path /work/busco --cpu 8 "
        "--evalue 0.001 --limit 3 --contig_break 10 --offline --download_path /db/busco "
        "--lineage_dataset bacteria_odb10 --miniprot && "
        "summary=$(ls /work/busco/busco_galaxy/short_summary.specific.*.txt | head -n 1) && "
        'lineage=$(basename "$summary" .busco_galaxy.txt) && '
        "lineage=${lineage#short_summary.specific.} && "
        'cp "$summary" /work/busco/short_summary.txt && '
        'cp /work/busco/busco_galaxy/run_"$lineage"/full_table.tsv /work/busco/full_table.tsv && '
        'cp /work/busco/busco_galaxy/run_"$lineage"/missing_busco_list.tsv /work/busco/missing_buscos.tsv && '
        "mkdir -p /work/busco/BUSCO_summaries && "
        'cp "$summary" /work/busco/BUSCO_summaries/ && '
        "generate_plot.py -wd /work/busco/BUSCO_summaries -rt specific && "
        "cp /work/busco/BUSCO_summaries/busco_figure.png /work/busco/summary.png"
    )

    outputs = node_class.PLAN_OUTPUTS({}, tmp_path)
    assert outputs == [
        tmp_path / "busco" / "short_summary.txt",
        tmp_path / "busco" / "full_table.tsv",
        tmp_path / "busco" / "missing_buscos.tsv",
        tmp_path / "busco" / "summary.png",
    ]


def test_gfa_to_fa_exposes_galaxy_metadata_inputs_outputs_and_spec_citation() -> None:
    node_info = shared_builtin_registry().object_info()["gfa_to_fa"]

    assert node_info["display_name"] == "GFA to FASTA"
    assert node_info["category"] == "assembly"
    assert node_info["description"] == "Convert Graphical Fragment Assembly files to FASTA format."
    assert node_info["output"] == ["FASTA"]
    assert node_info["output_name"] == ["out_fa"]
    assert node_info["required_executables"] == ["python"]
    assert node_info["required_conda_packages"] == ["python"]
    assert node_info["documentation_url"] == "http://gfa-spec.github.io/GFA-spec/GFA1.html"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["http://gfa-spec.github.io/GFA-spec/GFA1.html"]
    assert "GFA v1 specification" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "GFA to FASTA" in node_info["search_aliases"]
    assert node_info["input"]["required"]["in_gfa"][0] == "GFA"
    assert node_info["input"]["optional"]["script_path"][1]["default"] == "gfa_to_fa.py"
    assert node_info["input"]["optional"]["script_path"][1]["advanced"] is True


def test_gfa_to_fa_renders_default_conversion_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("gfa_to_fa")
    inputs = {
        "in_gfa": "graph.gfa",
        "output": "/work/gfa_to_fa",
    }

    command = node_class.render_command(inputs)
    assert command.startswith("cat graph.gfa | python -u -c '")
    assert command.endswith(" > /work/gfa_to_fa/out.fa")
    assert 'line.startswith("S")' in command
    # The converter is built in, as in the Galaxy wrapper: a script path changes nothing.
    assert node_class.render_command({**inputs, "script_path": "/elsewhere/gfa_to_fa.py"}) == command
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "gfa_to_fa" / "out.fa"]


def test_gfa_to_fa_quotes_the_gfa_input() -> None:
    node_class = _node_class("gfa_to_fa")

    assert node_class.render_command(
        {"in_gfa": "assembly graph.gfa", "output": "/work/gfa_to_fa"}
    ).startswith("cat 'assembly graph.gfa' | python -u -c '")


def test_gfa_to_fa_validates_required_gfa_input() -> None:
    node_class = _node_class("gfa_to_fa")

    assert node_class.VALIDATE_INPUTS({}) == "in_gfa is required"
    assert node_class.VALIDATE_INPUTS({"in_gfa": "graph.gfa"}) is True


def test_assembly_stats_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["assembly_stats"]

    assert info["output"] == ["HTML_REPORT", "JSON"]
    assert info["output_name"] == ["output_html", "output_json"]


def test_assembly_stats_renders_html_visualisation_command_and_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class = _node_class("assembly_stats")
    inputs = {"input_fasta": "assembly.fasta", "output_format": "html", "output": "/work/assembly_stats"}
    monkeypatch.delenv("BIONODULO_ASSEMBLY_STATS_TOOL_DIR", raising=False)

    with pytest.raises(ValueError, match="needs d3-tip.js and assembly-stats.html"):
        node_class.render_command(inputs)
    tools = _galaxy_helper(tmp_path, "d3-tip.js", "assembly-stats.html")
    page = shlex.quote(str(tools / "assembly-stats.html"))
    assert node_class.render_command({**inputs, "tool_directory": str(tools)}) == (
        'SRC="$(dirname $(which asm2stats.pl))/../opt/assembly-stats" && '
        "mkdir -p /work/assembly_stats/json && "
        'cp -r "$SRC/css/" /work/assembly_stats && '
        'cp -r "$SRC/js/" /work/assembly_stats && '
        f"cp {shlex.quote(str(tools / 'd3-tip.js'))} /work/assembly_stats/js/d3-tip.js && "
        f"cp {page} /work/assembly_stats/output.html && "
        "asm2stats.minmaxgc.pl assembly.fasta > "
        "/work/assembly_stats/json/output.assembly-stats.json"
    )

    assert node_class.PLAN_OUTPUTS({"output_format": "html"}, tmp_path) == [
        tmp_path / "assembly_stats" / "output.html",
    ]
    assert node_class.CACHE_VERSION == "17.02-outputs-by-name-assets"


def test_assembly_stats_renders_json_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("assembly_stats")

    assert node_class.render_command(
        {
            "input_fasta": "assembly.fasta",
            "output_format": "json",
            "output": "/work/assembly_stats",
        }
    ) == "asm2stats.minmaxgc.pl assembly.fasta > /work/assembly_stats/output.json"

    assert node_class.PLAN_OUTPUTS({"output_format": "json"}, tmp_path) == [
        tmp_path / "assembly_stats" / "output.json",
    ]


def test_raven_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["raven"]

    assert node_info["display_name"] == "Raven"
    assert node_info["category"] == "assembly"
    assert node_info["description"] == "Assemble Oxford Nanopore or other long uncorrected reads with Raven."
    assert node_info["output"] == ["FASTA", "GFA"]
    assert node_info["output_name"] == ["out_fasta", "out_gfa"]
    assert node_info["required_executables"] == ["raven"]
    assert node_info["required_conda_packages"] == ["raven-assembler"]
    assert node_info["documentation_url"] == "https://github.com/lbcb-sci/raven"
    assert node_info["citation_dois"] == ["10.1038/s43588-021-00073-4"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1038/s43588-021-00073-4"]
    assert "Time- and memory-efficient genome assembly with Raven" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Oxford Nanopore" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input_reads"][0] == "FILE"
    assert node_info["input"]["optional"]["kmer_len"][1]["default"] == 15
    assert node_info["input"]["optional"]["window_len"][1]["default"] == 5
    assert node_info["input"]["optional"]["frequency"][1]["default"] == 0.001
    assert node_info["input"]["optional"]["graphical_fragment_assembly"][1]["default"] is True
    assert node_info["input"]["optional"]["use_micromizers"][1]["default"] is False


def test_raven_renders_galaxy_default_and_optional_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("raven")

    assert node_class.render_command(
        {
            "input_reads": "ERA476754.fastq.gz",
            "input_format": "fastq.gz",
            "output": "/work/raven",
        }
    ) == (
        "ln -s ERA476754.fastq.gz ./input.fq.gz && "
        "raven --kmer-len 15 --window-len 5 --frequency 0.001 --polishing-rounds 2 "
        "--match 3 --mismatch -5 --gap -4 --kMaxNumOverlaps 32 --identity 0 "
        "--min-unitig-size 9999 --graphical-fragment-assembly /work/raven/out.gfa "
        "--disable-checkpoints -t ${GALAXY_SLOTS:-4} ./input.fq.gz > /work/raven/out.fasta"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "raven" / "out.fasta",
        tmp_path / "raven" / "out.gfa",
    ]

    assert node_class.render_command(
        {
            "input_reads": "long reads.fastq",
            "input_format": "fastq",
            "kmer_len": 19,
            "window_len": 7,
            "frequency": 0.0025,
            "polishing_rounds": 4,
            "match": 5,
            "mismatch": -6,
            "gap": -3,
            "kMaxNumOverlaps": 64,
            "identity": 0.02,
            "min_unitig_size": 15000,
            "graphical_fragment_assembly": False,
            "use_micromizers": True,
            "output": "/work/raven",
        }
    ) == (
        "ln -s 'long reads.fastq' ./input.fq && "
        "raven --kmer-len 19 --window-len 7 --frequency 0.0025 --polishing-rounds 4 "
        "--match 5 --mismatch -6 --gap -3 --kMaxNumOverlaps 64 --identity 0.02 "
        "--min-unitig-size 15000 --use-micromizers --disable-checkpoints -t ${GALAXY_SLOTS:-4} "
        "./input.fq > /work/raven/out.fasta"
    )
    assert node_class.PLAN_OUTPUTS({"graphical_fragment_assembly": False}, tmp_path) == [
        tmp_path / "raven" / "out.fasta",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_reads is required"
    assert node_class.VALIDATE_INPUTS({"input_reads": "reads.txt", "input_format": "txt"}) == (
        "input_format must be one of: fasta, fasta.gz, fastq, fastq.gz"
    )
    assert node_class.VALIDATE_INPUTS({"input_reads": "reads.fastq", "kmer_len": 0}) == (
        "kmer_len must be greater than or equal to 1"
    )
    assert node_class.VALIDATE_INPUTS({"input_reads": "reads.fastq", "frequency": -0.1}) == (
        "frequency must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_reads": "reads.fastq", "gap": 0}) == "gap must be less than or equal to -1"
    assert node_class.VALIDATE_INPUTS({"input_reads": "reads.fastq"}) is True


def test_shovill_exposes_galaxy_metadata_inputs_outputs_and_citation_url() -> None:
    node_info = shared_builtin_registry().object_info()["shovill"]

    assert node_info["display_name"] == "Shovill"
    assert node_info["category"] == "assembly"
    assert node_info["description"] == "Assemble bacterial isolate genomes from Illumina paired-end reads with Shovill."
    assert node_info["output"] == ["TXT", "FASTA", "TXT", "BAM", "GFA"]
    assert node_info["output_name"] == ["shovill_std_log", "contigs", "contigs_graph", "bamfiles", "skesa_gfa"]
    assert node_info["required_executables"] == ["shovill"]
    assert node_info["required_conda_packages"] == ["shovill"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/shovill"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/shovill"]
    assert "Faster SPAdes assembly of Illumina reads" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Illumina paired-end" in node_info["search_aliases"]
    assert node_info["input"]["required"]["lib_type"][1]["default"] == "paired"
    assert node_info["input"]["required"]["lib_type"][1]["options"] == ["paired", "collection"]
    assert node_info["input"]["optional"]["trim"][1]["default"] is False
    assert node_info["input"]["optional"]["assembler"][1]["default"] == "spades"
    assert node_info["input"]["optional"]["assembler"][1]["options"] == ["skesa", "megahit", "velvet", "spades"]
    assert node_info["input"]["optional"]["namefmt"][1]["default"] == "contig%05d"
    assert node_info["input"]["optional"]["log"][1]["default"] is True


def test_shovill_renders_default_and_collection_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("shovill")

    assert node_class.render_command(
        {
            "lib_type": "paired",
            "R1": "mutant_R1.fastq",
            "R2": "mutant_R2.fastq",
            "R1_format": "fastqsanger",
            "R2_format": "fastqsanger",
            "output": "/work/shovill",
        }
    ) == (
        "ln -s mutant_R1.fastq fastq_r1.fastqsanger && "
        "ln -s mutant_R2.fastq fastq_r2.fastqsanger && "
        "GALAXY_MEMORY_GB=$((${GALAXY_MEMORY_MB:-8192}/1024)) && "
        "SHOVILL_RAM=${SHOVILL_RAM:-${GALAXY_MEMORY_GB}} && "
        "shovill --outdir /work/shovill/out --cpus ${GALAXY_SLOTS:-1} --ram ${SHOVILL_RAM:-8} "
        "--R1 fastq_r1.fastqsanger --R2 fastq_r2.fastqsanger --namefmt 'contig%05d' --depth 100 "
        "--minlen 0 --mincov 2 --assembler spades --nocorr"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "shovill" / "out" / "shovill.log",
        tmp_path / "shovill" / "out" / "contigs.fa",
        tmp_path / "shovill" / "out" / "spades.gfa",
    ]

    assert node_class.render_command(
        {
            "lib_type": "collection",
            "input_collection": {"forward": "sample R1.fastq.gz", "reverse": "sample R2.fastq.gz"},
            "R1_format": "fastqsanger.gz",
            "R2_format": "fastqsanger.gz",
            "trim": True,
            "assembler": "spades",
            "plasmid": True,
            "namefmt": "contig%03d",
            "depth": 0,
            "gsize": "4.8M",
            "kmers": "21,33,55",
            "opts": "--careful --cov-cutoff auto",
            "minlen": 500,
            "mincov": 5,
            "nocorr": "yes_correction",
            "keepfiles": True,
            "output": "/work/shovill",
        }
    ) == (
        "cp 'sample R1.fastq.gz' fastq_r1.fastqsanger.gz && "
        "cp 'sample R2.fastq.gz' fastq_r2.fastqsanger.gz && "
        "GALAXY_MEMORY_GB=$((${GALAXY_MEMORY_MB:-8192}/1024)) && "
        "SHOVILL_RAM=${SHOVILL_RAM:-${GALAXY_MEMORY_GB}} && "
        "shovill --outdir /work/shovill/out --cpus ${GALAXY_SLOTS:-1} --ram ${SHOVILL_RAM:-8} "
        "--R1 fastq_r1.fastqsanger.gz --R2 fastq_r2.fastqsanger.gz --trim --namefmt 'contig%03d' "
        "--depth 0 --gsize 4.8M --kmers 21,33,55 --opts '--careful --cov-cutoff auto' "
        "--minlen 500 --mincov 5 --assembler spades --plasmid --keepfiles"
    )
    assert node_class.PLAN_OUTPUTS({"nocorr": "yes_correction", "keepfiles": True}, tmp_path) == [
        tmp_path / "shovill" / "out" / "shovill.log",
        tmp_path / "shovill" / "out" / "contigs.fa",
        tmp_path / "shovill" / "out" / "spades.gfa",
        tmp_path / "shovill" / "out" / "shovill.bam",
    ]
    # bin/shovill 1.4.2 lines 408-419 move the graph to "<assembler>.<ext>", and skesa writes none.
    assert node_class.PLAN_OUTPUTS({"assembler": "skesa", "log": False}, tmp_path) == [
        tmp_path / "shovill" / "out" / "contigs.fa",
    ]
    assert node_class.PLAN_OUTPUTS({"assembler": "megahit"}, tmp_path) == [
        tmp_path / "shovill" / "out" / "shovill.log",
        tmp_path / "shovill" / "out" / "contigs.fa",
        tmp_path / "shovill" / "out" / "megahit.fastg",
    ]
    assert node_class.PLAN_OUTPUTS({"assembler": "velvet"}, tmp_path) == [
        tmp_path / "shovill" / "out" / "shovill.log",
        tmp_path / "shovill" / "out" / "contigs.fa",
        tmp_path / "shovill" / "out" / "velvet.LastGraph",
    ]
    # Whichever file a setting leaves out, the rest keep their own ports.
    assert outputs_by_name(node_class, node_class.PLAN_OUTPUTS({"assembler": "megahit", "log": False}, tmp_path)) == {
        "contigs": str(tmp_path / "shovill" / "out" / "contigs.fa"),
        "contigs_graph": str(tmp_path / "shovill" / "out" / "megahit.fastg"),
    }

    assert node_class.VALIDATE_INPUTS({}) == "R1 is required for paired input"
    assert node_class.VALIDATE_INPUTS({"R1": "R1.fq"}) == "R2 is required for paired input"
    assert node_class.VALIDATE_INPUTS({"lib_type": "collection"}) == (
        "input_collection with forward and reverse reads is required for collection input"
    )
    assert node_class.VALIDATE_INPUTS({"lib_type": "paired", "R1": "R1.fq", "R2": "R2.fq", "assembler": "bad"}) == (
        "assembler must be one of: skesa, megahit, velvet, spades"
    )
    assert node_class.VALIDATE_INPUTS({"R1": "R1.fq", "R2": "R2.fq", "plasmid": True, "assembler": "skesa"}) == (
        "plasmid mode is only available with the spades assembler"
    )
    assert node_class.VALIDATE_INPUTS({"R1": "R1.fq", "R2": "R2.fq", "depth": -1}) == (
        "depth must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"R1": "R1.fq", "R2": "R2.fq", "nocorr": "bad"}) == (
        "nocorr must be one of: no_correction, yes_correction"
    )
    assert node_class.VALIDATE_INPUTS({"R1": "R1.fq", "R2": "R2.fq"}) is True


def test_minia_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["minia"]

    assert node_info["display_name"] == "Minia"
    assert node_info["category"] == "assembly"
    assert node_info["description"].startswith("Assemble short reads")
    assert node_info["output"] == ["FASTA"]
    assert node_info["output_name"] == ["contigs"]
    assert node_info["required_executables"] == ["minia"]
    assert node_info["required_conda_packages"] == ["minia"]
    assert node_info["documentation_url"] == "https://github.com/GATB/minia"
    assert node_info["citation_dois"] == ["10.1186/1748-7188-8-22"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/1748-7188-8-22"]
    assert "de Bruijn graph" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Bloom filter" in node_info["search_aliases"]


def test_minia_renders_assembly_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("minia")

    assert node_class.render_command(
        {
            "in": "reads sample.fastq.gz",
            "kmer_size": 55,
            "abundance_min": 3,
            "abundance_max": 120,
            "threads": 6,
            "output": "/work/minia",
        }
    ) == (
        "ln -s 'reads sample.fastq.gz' infile.fastq.gz && "
        "minia -in infile.fastq.gz -kmer-size 55 -abundance-min 3 -abundance-max 120 "
        "-nb-cores ${GALAXY_SLOTS:-6} -out /work/minia/output"
    )
    assert node_class.render_command(
        {
            "in": "reads.fa",
            "kmer_size": 31,
            "output": "/work/minia",
        }
    ) == (
        "ln -s reads.fa infile.fa && "
        "minia -in infile.fa -kmer-size 31 -nb-cores ${GALAXY_SLOTS:-1} -out /work/minia/output"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "minia" / "output.contigs.fa",
    ]
    assert node_class.VALIDATE_INPUTS({"in": ""}) == "input reads are required"
    assert node_class.VALIDATE_INPUTS({"in": "reads.fa", "kmer_size": 0}) == "kmer_size must be >= 1"
    assert node_class.VALIDATE_INPUTS({"in": "reads.fa", "abundance_min": -1}) == "abundance_min must be >= 0"
    assert node_class.VALIDATE_INPUTS({"in": "reads.fa", "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"in": "reads.fa", "kmer_size": 31, "threads": 1}) is True


def test_genomescope_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["genomescope"]

    assert node_info["display_name"] == "GenomeScope"
    assert node_info["category"] == "assembly"
    assert node_info["description"].startswith("Profile genomes from k-mer frequency histograms")
    assert node_info["input"]["required"]["input"][0] == "TSV"
    assert node_info["input"]["required"]["kmer_length"][1]["default"] == 21
    assert node_info["input"]["optional"]["output_files"][1]["multiple"] is True
    assert node_info["input"]["optional"]["ploidy"][1]["max"] == 6
    assert node_info["output"] == ["IMAGE", "IMAGE", "IMAGE", "IMAGE", "TEXT", "TEXT", "TEXT", "TSV"]
    assert node_info["output_name"] == [
        "linear_plot",
        "log_plot",
        "transformed_linear_plot",
        "transformed_log_plot",
        "model",
        "summary",
        "progress",
        "model_params",
    ]
    assert node_info["required_executables"] == ["genomescope2"]
    assert node_info["required_conda_packages"] == ["genomescope2"]
    assert node_info["documentation_url"] == "https://github.com/tbenavi1/genomescope2.0"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btx153", "10.1038/s41467-020-14998-3"]
    assert node_info["citation_urls"] == [
        "https://doi.org/10.1093/bioinformatics/btx153",
        "https://doi.org/10.1038/s41467-020-14998-3",
    ]
    assert "GenomeScope 2.0" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "reference-free genome profiling" in node_info["search_aliases"]


def test_genomescope_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("genomescope")

    assert node_class.render_command(
        {
            "input": "kmer histogram.tsv",
            "kmer_length": 21,
            "output": "/work/genomescope",
        }
    ) == (
        "genomescope2 --input 'kmer histogram.tsv' --output /work/genomescope --kmer_length 21"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "genomescope" / "linear_plot.png",
        tmp_path / "genomescope" / "log_plot.png",
        tmp_path / "genomescope" / "transformed_linear_plot.png",
        tmp_path / "genomescope" / "transformed_log_plot.png",
    ]


def test_genomescope_renders_advanced_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("genomescope")

    assert node_class.render_command(
        {
            "input": "hist.tsv",
            "kmer_length": 31,
            "output_files": ["model_output", "summary_output", "progress_output"],
            "no_unique_sequence": True,
            "testing": True,
            "trace_flag": True,
            "ploidy": 4,
            "lambda": 42,
            "max_kmercov": 1000,
            "topology": 2,
            "initial_repetitiveness": 0.15,
            "initial_heterozygosities": "0.04,0.01,0.02",
            "transform_exp": 2,
            "true_params": "1000,0.02,0.4",
            "num_rounds": 6,
            "output": "/work/genomescope",
        }
    ) == (
        "genomescope2 --input hist.tsv --output /work/genomescope --kmer_length 31 "
        "--no_unique_sequence --testing --trace_flag --ploidy 4 --lambda 42 --max_kmercov 1000 "
        "--topology 2 --initial_repetitiveness 0.15 --initial_heterozygosities 0.04,0.01,0.02 "
        "--transform_exp 2 --true_params 1000,0.02,0.4 --num_rounds 6"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "output_files": ["model_output", "summary_output", "progress_output"],
            "testing": True,
        },
        tmp_path,
    ) == [
        tmp_path / "genomescope" / "linear_plot.png",
        tmp_path / "genomescope" / "log_plot.png",
        tmp_path / "genomescope" / "transformed_linear_plot.png",
        tmp_path / "genomescope" / "transformed_log_plot.png",
        tmp_path / "genomescope" / "model.txt",
        tmp_path / "genomescope" / "summary.txt",
        tmp_path / "genomescope" / "progress.txt",
        tmp_path / "genomescope" / "SIMULATED_testing.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"input": "", "kmer_length": 21}) == "input histogram is required"
    assert node_class.VALIDATE_INPUTS({"input": "hist.tsv", "kmer_length": 0}) == "kmer_length must be >= 1"
    assert node_class.VALIDATE_INPUTS({"input": "hist.tsv", "kmer_length": 21, "ploidy": 7}) == (
        "ploidy must be between 1 and 6"
    )
    assert node_class.VALIDATE_INPUTS({"input": "hist.tsv", "kmer_length": 21, "initial_repetitiveness": 1.5}) == (
        "initial_repetitiveness must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "hist.tsv", "kmer_length": 21, "output_files": ["bogus"]}) == (
        "output_files contains unsupported values: bogus"
    )
    assert node_class.VALIDATE_INPUTS({"input": "hist.tsv", "kmer_length": 21, "num_rounds": 0}) == (
        "num_rounds must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"input": "hist.tsv", "kmer_length": 21}) is True


def test_miniasm_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["miniasm"]

    assert node_info["display_name"] == "Miniasm"
    assert node_info["category"] == "assembly"
    assert node_info["description"].startswith("Assemble noisy long reads")
    assert node_info["output"] == ["GFA"]
    assert node_info["output_name"] == ["assembly_graph"]
    assert node_info["required_executables"] == ["miniasm"]
    assert node_info["required_conda_packages"] == ["miniasm"]
    assert node_info["documentation_url"] == "https://github.com/lh3/miniasm"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btw152"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btw152"]
    assert "fast mapping and de novo assembly" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "noisy long reads" in node_info["search_aliases"]


def test_miniasm_renders_galaxy_wrapper_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("miniasm")

    assert node_class.render_command(
        {
            "read_file": "reads sample.fq.gz",
            "paf": "overlaps sample.paf.gz",
            "min_match": 99,
            "min_iden": 0.04,
            "min_span": 999,
            "min_cov": 2,
            "min_ovlp": 999,
            "max_hang": 999,
            "int_thres": 0.7,
            "max_gap_diff": 999,
            "max_bub_dist": 45000,
            "min_utg_size": 3,
            "n_rounds": 2,
            "final_drop_ratio": 0.7,
            "output": "/work/miniasm",
        }
    ) == (
        "miniasm -f 'reads sample.fq.gz' -m 99 -i 0.04 -s 999 -c 2 "
        "-o 999 -h 999 -I 0.7 -g 999 -d 45000 -e 3 -n 2 -F 0.7 "
        "'overlaps sample.paf.gz' > /work/miniasm/assembly_graph.gfa"
    )
    assert node_class.render_command(
        {
            "read_file": "reads.fq",
            "paf": "overlaps.paf",
            "output": "/work/miniasm",
        }
    ) == (
        "miniasm -f reads.fq -m 100 -i 0.05 -s 1000 -c 3 "
        "-o 1000 -h 1000 -I 0.08 -g 1000 -d 50000 -e 4 -n 3 -F 0.8 "
        "overlaps.paf > /work/miniasm/assembly_graph.gfa"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "miniasm" / "assembly_graph.gfa",
    ]
    assert node_class.VALIDATE_INPUTS({"read_file": "", "paf": "overlaps.paf"}) == "sequence reads are required"
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fq", "paf": ""}) == "PAF overlaps are required"
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fq", "paf": "overlaps.paf", "min_match": -1}) == (
        "min_match must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fq", "paf": "overlaps.paf", "min_iden": -0.1}) == (
        "min_iden must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"read_file": "reads.fq", "paf": "overlaps.paf"}) is True


def test_megahit_contig2fastg_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["megahit_contig2fastg"]

    assert info["display_name"] == "megahit contig2fastg"
    assert info["category"] == "assembly"
    assert info["description"] == "Convert MEGAHIT contigs into FASTG assembly graph format."
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["fastg"]
    assert info["required_executables"] == ["megahit_toolkit"]
    assert info["required_conda_packages"] == ["megahit"]
    assert info["documentation_url"] == "https://github.com/voutcn/megahit"
    assert info["citation_dois"] == ["10.1093/bioinformatics/btv033"]
    assert info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btv033"]
    assert "ultra-fast single-node solution" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "contig2fastg" in info["search_aliases"]
    assert info["version"] == "1.1.3+galaxy1"
    assert info["input"]["required"]["contigs"][0] == "FASTA"
    assert info["input"]["optional"]["kmer"][1]["default"] == 99


def test_megahit_contig2fastg_renders_conversion_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("megahit_contig2fastg")

    assert node_class.render_command(
        {
            "contigs": "k21 contigs.fa",
            "kmer": 21,
            "output": "/work/megahit_contig2fastg",
        }
    ) == "megahit_toolkit contig2fastg 21 'k21 contigs.fa' > /work/megahit_contig2fastg/contigs.fastg"
    assert node_class.render_command(
        {
            "contigs": "k99.contigs.fa",
            "output": "/work/megahit_contig2fastg",
        }
    ) == "megahit_toolkit contig2fastg 99 k99.contigs.fa > /work/megahit_contig2fastg/contigs.fastg"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "megahit_contig2fastg" / "contigs.fastg",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "contigs is required"
    assert node_class.VALIDATE_INPUTS({"contigs": "k99.contigs.fa", "kmer": 0}) == "kmer must be greater than 0"
    assert node_class.VALIDATE_INPUTS({"contigs": "k99.contigs.fa", "kmer": "bad"}) == "kmer must be an integer"
    assert node_class.VALIDATE_INPUTS({"contigs": "k99.contigs.fa"}) is True


def test_hybpiper_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["hybpiper"]

    assert info["display_name"] == "HybPiper"
    assert info["category"] == "phylogeny"
    assert info["description"] == "Analyse targeted sequence capture data with HybPiper."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HybPiper",
        "targeted sequence capture",
        "target loci assembly",
        "check targetfile",
        "fix targetfile",
        "retrieve sequences",
        "recovery heatmap",
        "paralog warnings",
    ]
    assert info["version"] == "2.1.6"
    assert info["output"] == [
        "FASTA",
        "TEXT",
        "TSV",
        "FILE",
        "DIRECTORY",
        "DIRECTORY",
        "DIRECTORY",
        "DIRECTORY",
        "DIRECTORY",
        "DIRECTORY",
        "TEXT",
    ]
    assert info["output_name"] == [
        "fixed_targetfile",
        "targetfile_ctl_file",
        "targetfile_report",
        "hybpiper_archive",
        "hybpiper_stats",
        "hybpiper_heatmaps",
        "dna_sequences",
        "aa_sequences",
        "intron_sequences",
        "supercontig_sequences",
        "dummy_output",
    ]
    assert info["required_executables"] == ["hybpiper"]
    assert info["required_conda_packages"] == ["hybpiper", "setuptools"]
    assert info["documentation_url"] == "https://github.com/mossmatters/HybPiper"
    assert info["citation_dois"] == ["10.3732/apps.1600016"]
    assert info["citation_urls"] == ["https://doi.org/10.3732/apps.1600016"]
    assert info["citation_text"] == (
        "HybPiper: Extracting coding sequence and introns for phylogenetics from "
        "high-throughput sequencing reads using target enrichment."
    )

    assert info["input"]["required"]["targetfile_dna"][0] == "FASTA"
    assert info["input"]["optional"]["hybpiper_job"][1]["default"] == "assemble"
    assert info["input"]["optional"]["hybpiper_job"][1]["options"] == [
        "check_and_fix_targetfile",
        "assemble",
        "stats",
    ]
    assert info["input"]["optional"]["paired_forward"][0] == "FASTQ"
    assert info["input"]["optional"]["paired_reverse"][0] == "FASTQ"
    assert info["input"]["optional"]["sample_name"][0] == "STRING"
    assert info["input"]["optional"]["hybpiper_results"][0] == "FILE"
    assert info["input"]["optional"]["hybpiper_results"][1]["multiple"] is True
    assert info["input"]["optional"]["sample_names"][1]["multiple"] is True
    assert info["input"]["optional"]["stats_type_select"][1]["default"] == ["gene"]
    assert info["input"]["optional"]["stats_type_select"][1]["options"] == ["gene", "supercontig"]
    assert info["input"]["optional"]["heatmap"][1]["default"] is False
    assert info["input"]["optional"]["sequence_type_select"][1]["default"] == ["dna"]
    assert info["input"]["optional"]["sequence_type_select"][1]["options"] == [
        "dna",
        "aa",
        "intron",
        "supercontig",
    ]
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_hybpiper_renders_check_fix_and_assemble_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hybpiper")

    assert node_class.render_command(
        {
            "targetfile_dna": "targets/test targets.fasta.gz",
            "hybpiper_job": "check_and_fix_targetfile",
            "output": "/work/hybpiper",
        }
    ) == (
        "ln -s 'targets/test targets.fasta.gz' ./target_file.fasta && "
        "hybpiper check_targetfile --targetfile_dna target_file.fasta && "
        "mv fix_targetfile*.ctl hybpiper.ctl && "
        "hybpiper fix_targetfile --targetfile_dna target_file.fasta --allow_gene_removal hybpiper.ctl && "
        "cp target_file_fixed.fasta hybpiper.ctl fix_targetfile_report.tsv /work/hybpiper"
    )

    assert node_class.PLAN_OUTPUTS({"hybpiper_job": "check_and_fix_targetfile"}, tmp_path) == [
        tmp_path / "hybpiper" / "target_file_fixed.fasta",
        tmp_path / "hybpiper" / "hybpiper.ctl",
        tmp_path / "hybpiper" / "fix_targetfile_report.tsv",
    ]

    assert node_class.render_command(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "assemble",
            "paired_forward": "reads/NZ874_R1.fastq.gz",
            "paired_reverse": "reads/NZ874_R2.fastq.gz",
            "sample_name": "NZ874",
            "threads": 12,
            "output": "/work/hybpiper",
        }
    ) == (
        "ln -s targets.fasta ./target_file.fasta && "
        "hybpiper assemble --readfiles reads/NZ874_R1.fastq.gz reads/NZ874_R2.fastq.gz "
        "--targetfile_dna target_file.fasta --diamond --cpu 12 --prefix NZ874 && "
        "tar -cvf /work/hybpiper/hybpiper_archive.tar --directory=NZ874 ."
    )

    assert node_class.PLAN_OUTPUTS({"hybpiper_job": "assemble"}, tmp_path) == [
        tmp_path / "hybpiper" / "hybpiper_archive.tar",
    ]


def test_hybpiper_renders_stats_command_and_dynamic_outputs(tmp_path: Path) -> None:
    node_class = _node_class("hybpiper")

    assert node_class.render_command(
        {
            "targetfile_dna": "test_targets.fasta.gz",
            "hybpiper_job": "stats",
            "hybpiper_results": ["NZ874.tar.gz", "sample two.tar"],
            "sample_names": ["NZ874", "sample-two"],
            "stats_type_select": ["gene", "supercontig"],
            "heatmap": True,
            "sequence_type_select": ["dna", "aa", "intron", "supercontig"],
            "output": "/work/hybpiper",
        }
    ) == (
        "ln -s test_targets.fasta.gz ./target_file.fasta && "
        "mkdir -p NZ874 && tar -xf NZ874.tar.gz -C NZ874 && echo NZ874 >> namelist.txt && "
        "mkdir -p sample-two && tar -xf 'sample two.tar' -C sample-two && echo sample-two >> namelist.txt && "
        "hybpiper stats --targetfile_dna target_file.fasta --stats_filename stats.gene "
        "--seq_lengths_filename seq_lengths.gene gene namelist.txt && "
        "hybpiper recovery_heatmap --heatmap_filename heatmap.gene --heatmap_filetype svg "
        "seq_lengths.gene.tsv && "
        "hybpiper stats --targetfile_dna target_file.fasta --stats_filename stats.supercontig "
        "--seq_lengths_filename seq_lengths.supercontig supercontig namelist.txt && "
        "hybpiper recovery_heatmap --heatmap_filename heatmap.supercontig --heatmap_filetype svg "
        "seq_lengths.supercontig.tsv && "
        "mkdir fasta.dna && hybpiper retrieve_sequences --targetfile_dna target_file.fasta "
        "--sample_names namelist.txt --fasta_dir fasta.dna dna && "
        "mkdir fasta.aa && hybpiper retrieve_sequences --targetfile_dna target_file.fasta "
        "--sample_names namelist.txt --fasta_dir fasta.aa aa && "
        "mkdir fasta.intron && hybpiper retrieve_sequences --targetfile_dna target_file.fasta "
        "--sample_names namelist.txt --fasta_dir fasta.intron intron && "
        "mkdir fasta.supercontig && hybpiper retrieve_sequences --targetfile_dna target_file.fasta "
        "--sample_names namelist.txt --fasta_dir fasta.supercontig supercontig && "
        "mkdir -p /work/hybpiper/hybpiper_stats && "
        "cp stats.gene.tsv /work/hybpiper/hybpiper_stats/stats.gene.tsv && "
        "cp seq_lengths.gene.tsv /work/hybpiper/hybpiper_stats/seq_lengths.gene.tsv && "
        "cp stats.supercontig.tsv /work/hybpiper/hybpiper_stats/stats.supercontig.tsv && "
        "cp seq_lengths.supercontig.tsv /work/hybpiper/hybpiper_stats/seq_lengths.supercontig.tsv && "
        "mkdir -p /work/hybpiper/hybpiper_heatmaps && "
        "cp heatmap.gene.svg /work/hybpiper/hybpiper_heatmaps/heatmap.gene.svg && "
        "cp heatmap.supercontig.svg /work/hybpiper/hybpiper_heatmaps/heatmap.supercontig.svg && "
        "cp -r fasta.dna /work/hybpiper/dna_sequences && "
        "cp -r fasta.aa /work/hybpiper/aa_sequences && "
        "cp -r fasta.intron /work/hybpiper/intron_sequences && "
        "cp -r fasta.supercontig /work/hybpiper/supercontig_sequences && "
        "cp namelist.txt /work/hybpiper/namelist.txt"
    )

    assert node_class.PLAN_OUTPUTS(
        {
            "hybpiper_job": "stats",
            "stats_type_select": ["gene", "supercontig"],
            "heatmap": True,
            "sequence_type_select": ["dna", "aa", "intron", "supercontig"],
        },
        tmp_path,
    ) == [
        tmp_path / "hybpiper" / "hybpiper_stats",
        tmp_path / "hybpiper" / "hybpiper_heatmaps",
        tmp_path / "hybpiper" / "dna_sequences",
        tmp_path / "hybpiper" / "aa_sequences",
        tmp_path / "hybpiper" / "intron_sequences",
        tmp_path / "hybpiper" / "supercontig_sequences",
        tmp_path / "hybpiper" / "namelist.txt",
    ]


def test_hybpiper_validates_wrapper_inputs() -> None:
    node_class = _node_class("hybpiper")

    assert node_class.VALIDATE_INPUTS({}) == "HybPiper target FASTA is required"
    assert node_class.VALIDATE_INPUTS({"targetfile_dna": "targets.fasta", "hybpiper_job": "download"}) == (
        "Unsupported HybPiper job: download"
    )
    assert node_class.VALIDATE_INPUTS(
        {"targetfile_dna": "targets.fasta", "hybpiper_job": "assemble", "paired_forward": "R1.fastq"}
    ) == "HybPiper assemble requires paired forward and reverse reads"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "assemble",
            "paired_forward": "R1.fastq",
            "paired_reverse": "R2.fastq",
            "sample_name": "NZ 874",
        }
    ) == "HybPiper sample identifiers may only contain letters, numbers, underscores, and hyphens"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "stats",
            "hybpiper_results": [],
        }
    ) == "At least one HybPiper assemble archive is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "stats",
            "hybpiper_results": ["NZ874.tar.gz"],
            "sample_names": ["NZ 874"],
        }
    ) == "HybPiper sample identifiers may only contain letters, numbers, underscores, and hyphens"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "stats",
            "hybpiper_results": ["NZ874.tar.gz"],
            "stats_type_select": [],
            "sequence_type_select": [],
        }
    ) == "At least one HybPiper statistics or sequence output must be selected"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "stats",
            "hybpiper_results": ["NZ874.tar.gz"],
            "stats_type_select": [],
            "heatmap": True,
            "sequence_type_select": ["dna"],
        }
    ) == "HybPiper heatmap requires at least one statistics output"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "stats",
            "hybpiper_results": ["NZ874.tar.gz"],
            "stats_type_select": ["gene", "exon"],
        }
    ) == "Unsupported HybPiper statistics output: exon"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "stats",
            "hybpiper_results": ["NZ874.tar.gz"],
            "sequence_type_select": ["dna", "protein"],
        }
    ) == "Unsupported HybPiper sequence output: protein"
    assert node_class.VALIDATE_INPUTS(
        {
            "targetfile_dna": "targets.fasta",
            "hybpiper_job": "assemble",
            "paired_forward": "R1.fastq",
            "paired_reverse": "R2.fastq",
            "sample_name": "NZ874",
        }
    ) is True


def test_abyss_pe_renders_paired_and_long_read_assembly_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("abyss_pe")
    info = shared_builtin_registry().object_info()["abyss_pe"]

    assert info["output"] == ["FASTA", "FASTA", "FASTA", "FASTA", "FASTA", "TSV"]
    assert info["output_name"] == ["unitigs", "contigs", "scaffolds", "long_scaffolds", "indels", "stats"]
    assert "10.1101/gr.214346.116" in info["citation_dois"]
    assert "10.1101/gr.089532.108" in info["citation_dois"]
    assert node_class.render_command(
        {
            "libraries": [
                {"type": "lib", "forward": "reads R1.fastq.gz", "reverse": "reads R2.fastq.gz"},
                {"type": "long", "reads": ["long reads.fa"]},
            ],
            "k": 50,
            "K": 25,
            "q": 4,
            "SS": True,
            "s": 500,
            "N": "15-20",
            "threads": 8,
            "memory_mb": 16000,
            "output": "/work/abyss_pe",
        }
    ) == [
        "ln",
        "-sf",
        "reads R1.fastq.gz",
        "/work/abyss_pe/lib_forward_0.fastq.gz",
        "&&",
        "ln",
        "-sf",
        "reads R2.fastq.gz",
        "/work/abyss_pe/lib_reverse_0.fastq.gz",
        "&&",
        "ln",
        "-sf",
        "long reads.fa",
        "/work/abyss_pe/long_1.fa",
        "&&",
        "abyss-pe",
        "name=abyss",
        "j=8",
        "B=14400M",
        "k=50",
        "K=25",
        "q=4",
        "SS=--SS",
        "s=500",
        "N=15-20",
        "lib=lib0",
        "long=long1",
        "lib0=/work/abyss_pe/lib_forward_0.fastq.gz /work/abyss_pe/lib_reverse_0.fastq.gz",
        "long1=/work/abyss_pe/long_1.fa",
    ]

    assert node_class.PLAN_OUTPUTS({"libraries": [{"type": "lib"}, {"type": "long"}]}, tmp_path) == [
        tmp_path / "abyss_pe" / "abyss-unitigs.fa",
        tmp_path / "abyss_pe" / "abyss-contigs.fa",
        tmp_path / "abyss_pe" / "abyss-scaffolds.fa",
        tmp_path / "abyss_pe" / "abyss-long-scaffs.fa",
        tmp_path / "abyss_pe" / "abyss-indel.fa",
        tmp_path / "abyss_pe" / "abyss-stats.tab",
    ]
    assert node_class.PLAN_OUTPUTS({"libraries": [{"type": "se", "reads": ["reads.fastq.gz"]}]}, tmp_path) == [
        tmp_path / "abyss_pe" / "abyss-unitigs.fa",
        tmp_path / "abyss_pe" / "abyss-indel.fa",
        tmp_path / "abyss_pe" / "abyss-stats.tab",
    ]


def test_abyss_pe_galaxy_id_exposes_existing_metadata() -> None:
    node_info = shared_builtin_registry().object_info()

    canonical_info = node_info["abyss_pe"]
    galaxy_info = node_info["abyss-pe"]

    assert galaxy_info["display_name"] == "ABySS (Galaxy)"
    assert galaxy_info["category"] == canonical_info["category"]
    assert galaxy_info["description"] == canonical_info["description"]
    assert galaxy_info["output"] == canonical_info["output"]
    assert galaxy_info["output_name"] == canonical_info["output_name"]
    assert galaxy_info["required_executables"] == canonical_info["required_executables"]
    assert galaxy_info["required_conda_packages"] == canonical_info["required_conda_packages"]
    assert galaxy_info["documentation_url"] == canonical_info["documentation_url"]
    assert galaxy_info["citation_dois"] == canonical_info["citation_dois"]
    assert galaxy_info["citation_urls"] == canonical_info["citation_urls"]
    assert galaxy_info["citation_text"] == canonical_info["citation_text"]
    assert "abyss-pe" in galaxy_info["search_aliases"]


def test_abyss_pe_galaxy_id_renders_single_end_command_outputs(tmp_path: Path) -> None:
    node_class = _node_class("abyss-pe")

    assert node_class.render_command(
        {
            "libraries": [{"type": "se", "reads": ["reads 1.fastq.gz", "reads 2.fastq.gz"]}],
            "k": 50,
            "output": "/work/abyss-pe",
        }
    ) == [
        "ln",
        "-sf",
        "reads 1.fastq.gz",
        "/work/abyss-pe/se_0_0.fastq.gz",
        "&&",
        "ln",
        "-sf",
        "reads 2.fastq.gz",
        "/work/abyss-pe/se_0_1.fastq.gz",
        "&&",
        "abyss-pe",
        "name=abyss",
        "j=1",
        "B=1843M",
        "k=50",
        "se=/work/abyss-pe/se_0_0.fastq.gz /work/abyss-pe/se_0_1.fastq.gz",
    ]

    assert node_class.PLAN_OUTPUTS(
        {"libraries": [{"type": "se", "reads": ["reads 1.fastq.gz", "reads 2.fastq.gz"]}]},
        tmp_path,
    ) == [
        tmp_path / "abyss-pe" / "abyss-unitigs.fa",
        tmp_path / "abyss-pe" / "abyss-indel.fa",
        tmp_path / "abyss-pe" / "abyss-stats.tab",
    ]


def test_bellerophon_renders_chimeric_read_filter_merge_command_output(tmp_path: Path) -> None:
    node_class = _node_class("bellerophon")
    info = shared_builtin_registry().object_info()["bellerophon"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["merged_bam"]
    assert "10.1038/s41586-021-03451-0" in info["citation_dois"]
    assert node_class.render_command(
        {
            "forward": "forward reads.bam",
            "reverse": "reverse reads.sam",
            "forward_format": "bam",
            "reverse_format": "sam",
            "quality": 12,
            "threads": 6,
            "output": "/work/bellerophon",
        }
    ) == [
        "ln",
        "-s",
        "forward reads.bam",
        "/work/bellerophon/forward_input.bam",
        "&&",
        "ln",
        "-s",
        "reverse reads.sam",
        "/work/bellerophon/reverse_input.sam",
        "&&",
        "bellerophon",
        "--forward",
        "/work/bellerophon/forward_input.bam",
        "--reverse",
        "/work/bellerophon/reverse_input.sam",
        "--quality",
        "12",
        "--output",
        "/work/bellerophon/merged_out.bam",
        "--threads",
        "6",
        "&&",
        "samtools",
        "sort",
        "--no-PG",
        "-O",
        "BAM",
        "-o",
        "/work/bellerophon/merged.bam",
        "-@",
        "6",
        "/work/bellerophon/merged_out.bam",
    ]

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bellerophon" / "merged.bam",
    ]


def test_biscot_renders_scaffolding_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("biscot")
    info = shared_builtin_registry().object_info()["biscot"]

    assert info["output"] == ["TXT", "FASTA", "AGP"]
    assert info["output_name"] == ["log", "fasta", "agp"]
    assert info["input"]["optional"]["secondary_map_cmap_2"][1]["default"] == ""
    assert "10.7717/peerj.10150" in info["citation_dois"]
    assert node_class.render_command(
        {
            "cmap_ref": "anchor reference.cmap",
            "cmap_1": "query map.cmap",
            "xmap_1": "primary alignment.xmap",
            "key": "bionano key.tsv",
            "contigs": "assembly contigs.fa",
            "log_file": True,
            "output": "/work/biscot",
        }
    ) == [
        "biscot",
        "--cmap-ref",
        "anchor reference.cmap",
        "--cmap-1",
        "query map.cmap",
        "--xmap-1",
        "primary alignment.xmap",
        "--key",
        "bionano key.tsv",
        "--contigs",
        "assembly contigs.fa",
        "&&",
        "cp",
        "biscot/biscot.log",
        "/work/biscot/biscot.log",
        "&&",
        "cp",
        "biscot/scaffolds.fasta",
        "/work/biscot/scaffolds.fasta",
        "&&",
        "cp",
        "biscot/scaffolds.agp",
        "/work/biscot/scaffolds.agp",
    ]

    assert node_class.render_command(
        {
            "cmap_ref": "ref.cmap",
            "cmap_1": "enzyme A.cmap",
            "xmap_1": "enzyme A.xmap",
            "secondary_map_cmap_2": "enzyme B.cmap",
            "secondary_map_xmap_2": "enzyme B.xmap",
            "xmap_2enz": "both enzymes.xmap",
            "only_confirmed_pos": True,
            "key": "bionano.tsv",
            "contigs": "contigs.fa",
            "output": "/work/biscot",
        }
    ) == [
        "biscot",
        "--cmap-ref",
        "ref.cmap",
        "--cmap-1",
        "enzyme A.cmap",
        "--xmap-1",
        "enzyme A.xmap",
        "--key",
        "bionano.tsv",
        "--contigs",
        "contigs.fa",
        "--cmap-2",
        "enzyme B.cmap",
        "--xmap-2",
        "enzyme B.xmap",
        "--xmap-2enz",
        "both enzymes.xmap",
        "--only-confirmed-pos",
        "&&",
        "cp",
        "biscot/scaffolds.fasta",
        "/work/biscot/scaffolds.fasta",
        "&&",
        "cp",
        "biscot/scaffolds.agp",
        "/work/biscot/scaffolds.agp",
    ]

    assert node_class.PLAN_OUTPUTS({"log_file": True}, tmp_path) == [
        tmp_path / "biscot" / "biscot.log",
        tmp_path / "biscot" / "scaffolds.fasta",
        tmp_path / "biscot" / "scaffolds.agp",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biscot" / "scaffolds.fasta",
        tmp_path / "biscot" / "scaffolds.agp",
    ]
    assert node_class.VALIDATE_INPUTS({"cmap_1": "query.cmap", "xmap_1": "query.xmap", "key": "key.tsv", "contigs": "contigs.fa"}) == (
        "cmap_ref is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {
            "cmap_ref": "ref.cmap",
            "cmap_1": "query.cmap",
            "xmap_1": "query.xmap",
            "secondary_map_cmap_2": "second.cmap",
            "key": "key.tsv",
            "contigs": "contigs.fa",
        }
    ) == "secondary_map_xmap_2 is required when secondary_map_cmap_2 is provided"
    assert node_class.VALIDATE_INPUTS(
        {"cmap_ref": "ref.cmap", "cmap_1": "query.cmap", "xmap_1": "query.xmap", "key": "key.tsv", "contigs": "contigs.fa"}
    ) is True


def test_compleasm_renders_completeness_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("compleasm")
    info = shared_builtin_registry().object_info()["compleasm"]

    assert info["output"] == ["TSV", "TSV", "GFF", "FASTA", "TXT"]
    assert info["output_name"] == ["full_table_busco", "full_table", "miniprot", "translated_protein", "summary"]
    assert info["input"]["optional"]["outputs"][1]["options"] == [
        "full_table_busco",
        "full_table",
        "miniprot",
        "translated_protein",
        "summary",
    ]
    assert "10.1093/bioinformatics/btad595" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input": "genome assembly.fa",
            "busco_database_path": "/db/busco",
            "lineage_dataset": "entomoplasmatales_odb10",
            "mode": "lite",
            "specified_contigs": "chr1 chr2",
            "outputs": ["summary", "full_table", "miniprot"],
            "threads": 5,
            "output": "/work/compleasm",
        }
    ) == [
        "mkdir",
        "-p",
        "/work/compleasm/galaxy_db",
        "&&",
        "ln",
        "-s",
        "/db/busco/lineages/entomoplasmatales_odb10",
        "/work/compleasm/galaxy_db/entomoplasmatales_odb10",
        "&&",
        "touch",
        "/work/compleasm/galaxy_db/entomoplasmatales_odb10.done",
        "&&",
        "compleasm",
        "run",
        "-a",
        "genome assembly.fa",
        "-o",
        "/work/compleasm/galaxy_output",
        "--mode",
        "lite",
        "-L",
        "/work/compleasm/galaxy_db",
        "-l",
        "entomoplasmatales_odb10",
        "-t",
        "5",
        "--specified_contigs",
        "chr1 chr2",
        "&&",
        "cp",
        "/work/compleasm/galaxy_output/entomoplasmatales_odb10/full_table.tsv",
        "/work/compleasm/full_table.tsv",
        "&&",
        "cp",
        "/work/compleasm/galaxy_output/entomoplasmatales_odb10/miniprot_output.gff",
        "/work/compleasm/miniprot.gff",
        "&&",
        "cp",
        "/work/compleasm/galaxy_output/summary.txt",
        "/work/compleasm/summary.txt",
    ]

    assert node_class.PLAN_OUTPUTS({"outputs": ["summary", "full_table", "miniprot"]}, tmp_path) == [
        tmp_path / "compleasm" / "full_table.tsv",
        tmp_path / "compleasm" / "miniprot.gff",
        tmp_path / "compleasm" / "summary.txt",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "compleasm" / "full_table_busco.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({"busco_database_path": "/db/busco", "lineage_dataset": "lineage_odb10"}) == (
        "input genome FASTA is required"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genome.fa", "lineage_dataset": "lineage_odb10"}) == (
        "BUSCO database path is required"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genome.fa", "busco_database_path": "/db/busco"}) == (
        "lineage_dataset is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "genome.fa", "busco_database_path": "/db/busco", "lineage_dataset": "lineage_odb10", "outputs": ["bad"]}
    ) == "unknown compleasm output: bad"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "genome.fa",
            "busco_database_path": "/db/busco",
            "lineage_dataset": "lineage_odb10",
            "specified_contigs": "chr1;rm",
        }
    ) == "specified_contigs may contain only letters, numbers, underscores, and spaces"
    assert node_class.VALIDATE_INPUTS({"input": "genome.fa", "busco_database_path": "/db/busco", "lineage_dataset": "lineage_odb10"}) is True


def test_miniasm_says_which_default_of_int_thres_is_the_wrappers() -> None:
    description = shared_builtin_registry().object_info()["miniasm"]["input"]["optional"]["int_thres"][1]["description"]

    assert "Galaxy wrapper" in description
    assert "0.8" in description


def test_bellerophon_points_to_its_source_and_the_paper_of_its_doi() -> None:
    info = shared_builtin_registry().object_info()["bellerophon"]

    assert info["documentation_url"] == "https://github.com/davebx/bellerophon"
    assert info["citation_text"].startswith("Towards complete and error-free genome assemblies")


def test_biscot_refuses_only_confirmed_positions_without_the_two_enzyme_map() -> None:
    node_class = _node_class("biscot")
    inputs = {
        "cmap_ref": "ref.cmap",
        "cmap_1": "query.cmap",
        "xmap_1": "query.xmap",
        "key": "key.tsv",
        "contigs": "contigs.fa",
        "only_confirmed_pos": True,
    }

    assert "xmap_2enz" in node_class.VALIDATE_INPUTS(inputs)
    assert node_class.VALIDATE_INPUTS({**inputs, "xmap_2enz": "two.xmap"}) is True


def test_berokka_keeps_a_fuzz_of_zero_and_changes_its_cache_version() -> None:
    node_class = _node_class("berokka")

    assert "--fuzz 0 " in node_class.render_command({"input_file": "a.fa", "fuzz": 0, "output": "/work/berokka"}) + " "
    assert "--fuzz 5 " in node_class.render_command({"input_file": "a.fa", "output": "/work/berokka"}) + " "
    assert node_class.CACHE_VERSION == "0.2.3-fuzz0"


def test_busco_refuses_what_busco_refuses() -> None:
    node_class = _node_class("busco")

    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "mode": "genome", "threads": 4, "limit": 20}) is True
    assert "between 1 and 20" in node_class.VALIDATE_INPUTS({"input": "a.fa", "mode": "genome", "threads": 4, "limit": 21})
    assert "download_path" in node_class.VALIDATE_INPUTS({"input": "a.fa", "mode": "genome", "threads": 4, "offline": True})
    assert node_class.VALIDATE_INPUTS({"input": "a.fa", "mode": "genome", "threads": 4, "offline": True, "download_path": "/db"}) is True
    assert "--offline" not in node_class.render_command({"input": "a.fa", "mode": "genome", "output": "/work/busco"})[2]


def test_shovill_leaves_its_output_folder_to_shovill(tmp_path: Path) -> None:
    node_class = _node_class("shovill")

    planned = node_class.PLAN_OUTPUTS({"assembler": "spades"}, tmp_path)

    assert planned[0].parent == tmp_path / "shovill" / "out"
    assert not (tmp_path / "shovill" / "out").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", ["abyss_pe", "abyss-pe"])
async def test_abyss_pe_runs_where_its_files_are_expected(node_id: str, tmp_path: Path) -> None:
    folders: list[Path] = []

    class Context:
        node_dir = tmp_path

        async def run_command(self, _command: str, **options: object) -> dict[str, object]:
            folder = Path(str(options["cwd"]))
            folders.append(folder)
            for name in ("abyss-unitigs.fa", "abyss-indel.fa", "abyss-stats.tab"):
                (folder / name).write_text("", encoding="utf-8")
            return {"returncode": 0}

    await _node_class(node_id)().run(
        libraries=[{"type": "se", "reads": ["/data/reads.fastq"]}], k=41, context=Context()
    )

    assert folders == [tmp_path / node_id]
