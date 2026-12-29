from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_kraken_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["kraken"]

    assert info["display_name"] == "Kraken"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Assign taxonomic labels to sequencing reads with Kraken."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Kraken",
        "taxonomic classification",
        "metagenomics",
        "k-mer exact alignment",
        "classified reads",
        "unclassified reads",
        "quick mode",
    ]
    assert info["version"] == "1.1.1"
    assert info["output"] == ["KRAKEN_OUTPUT", "FASTQ", "FASTQ"]
    assert info["output_name"] == ["classification", "classified_reads", "unclassified_reads"]
    assert info["required_executables"] == ["kraken"]
    assert info["required_conda_packages"] == ["kraken"]
    assert info["documentation_url"] == "http://ccb.jhu.edu/software/kraken/"
    assert info["citation_dois"] == ["10.1186/gb-2014-15-3-r46"]
    assert info["citation_text"] == "Kraken: ultrafast metagenomic sequence classification using exact alignments."

    assert info["input"]["required"]["input_type"][1]["options"] == ["single", "paired", "paired_collection"]
    assert info["input"]["required"]["db"][0] == "DIRECTORY"
    assert info["input"]["required"]["input_sequences"][0] == "FASTQ"
    assert info["input"]["optional"]["input_format"][1]["options"] == ["auto", "fastq", "fasta"]
    assert info["input"]["optional"]["split_reads"][1]["default"] is False
    assert info["input"]["optional"]["only_classified_output"][1]["default"] is False
    assert info["input"]["optional"]["quick"][1]["default"] == "no"
    assert info["input"]["optional"]["min_hits"][1]["displayOptions"] == {"show": {"quick": ["yes"]}}


def test_kraken_renders_single_fasta_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kraken")

    assert node_class.render_command(
        {
            "input_type": "single",
            "input_sequences": "reads.fa",
            "input_format": "fasta",
            "db": "/db/kraken",
            "threads": 4,
            "only_classified_output": True,
            "output": "/work/kraken",
        }
    ) == (
        "kraken --threads 4 --db /db/kraken --only-classified-output --fasta-input reads.fa "
        "> /work/kraken/classification.kraken"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kraken" / "classification.kraken",
    ]


def test_kraken_renders_paired_quick_split_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kraken")

    assert node_class.render_command(
        {
            "input_type": "paired",
            "forward_input": "sample R1.fastq",
            "reverse_input": "sample R2.fastq",
            "input_format": "fastq",
            "db": "/db/kraken legacy",
            "threads": 8,
            "quick": "yes",
            "min_hits": 3,
            "check_names": True,
            "split_reads": True,
            "output": "/work/kraken",
        }
    ) == (
        "kraken --threads 8 --db '/db/kraken legacy' --quick --min-hits 3 --fastq-input "
        "'sample R1.fastq' 'sample R2.fastq' --paired --check-names "
        "--classified-out /work/kraken/classified_reads.fasta "
        "--unclassified-out /work/kraken/unclassified_reads.fasta "
        "> /work/kraken/classification.kraken"
    )

    assert node_class.PLAN_OUTPUTS({"split_reads": True, "input_format": "fastq"}, tmp_path) == [
        tmp_path / "kraken" / "classification.kraken",
        tmp_path / "kraken" / "classified_reads.fasta",
        tmp_path / "kraken" / "unclassified_reads.fasta",
    ]


def test_kraken_renders_paired_collection_and_validates_wrapper_inputs() -> None:
    node_class = _node_class("kraken")

    assert node_class.render_command(
        {
            "input_type": "paired_collection",
            "input_pair": {"forward": "lane1_R1.fq", "reverse": "lane1_R2.fq"},
            "db": "/db/minikraken",
            "check_names": False,
            "output": "/work/kraken",
        }
    ) == (
        "kraken --threads 1 --db /db/minikraken --fastq-input lane1_R1.fq lane1_R2.fq --paired "
        "> /work/kraken/classification.kraken"
    )

    assert node_class.VALIDATE_INPUTS({"input_sequences": "reads.fq"}) == "Kraken database is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input_type": "single"}) == "Single-end input sequences are required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input_type": "paired", "forward_input": "R1.fq"}) == (
        "Forward and reverse reads are required for paired input"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input_type": "paired_collection", "input_pair": []}) == (
        "Paired collection input is required"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input_sequences": "reads.fq", "quick": "yes", "min_hits": 0}) == (
        "Quick mode min_hits must be at least 1"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input_sequences": "reads.fq"}) is True


def test_kraken_report_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["kraken_report"]

    assert info["display_name"] == "Kraken Report"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Generate a tabular sample report from classic Kraken classification output."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Kraken Report",
        "kraken-report",
        "sample report",
        "taxonomy summary",
        "classification report",
        "NCBI taxonomy ID",
    ]
    assert info["version"] == "1.3.1"
    assert info["output"] == ["KRAKEN_REPORT"]
    assert info["output_name"] == ["report"]
    assert info["required_executables"] == ["kraken-report"]
    assert info["required_conda_packages"] == ["kraken"]
    assert info["documentation_url"] == "http://ccb.jhu.edu/software/kraken/"
    assert info["citation_dois"] == ["10.1186/gb-2014-15-3-r46"]
    assert info["citation_text"] == "Kraken: ultrafast metagenomic sequence classification using exact alignments."

    assert info["input"]["required"]["kraken_output"][0] == "KRAKEN_OUTPUT"
    assert info["input"]["required"]["kraken_output"][1]["description"] == "Taxonomy classification produced by Kraken"
    assert info["input"]["required"]["db"][0] == "DIRECTORY"
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_kraken_report_renders_report_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kraken_report")

    assert node_class.render_command(
        {
            "kraken_output": "sample classification.kraken",
            "db": "/db/mini kraken",
            "output": "/work/kraken_report",
        }
    ) == (
        "kraken-report --db '/db/mini kraken' 'sample classification.kraken' "
        "> /work/kraken_report/kraken_report.tsv"
    )

    assert node_class.render_command(
        {
            "kraken_output": "classification.kraken",
            "db": "/db/kraken",
            "output": "/work/kraken_report",
        }
    ) == "kraken-report --db /db/kraken classification.kraken > /work/kraken_report/kraken_report.tsv"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kraken_report" / "kraken_report.tsv",
    ]


def test_kraken_report_validates_wrapper_inputs() -> None:
    node_class = _node_class("kraken_report")

    assert node_class.VALIDATE_INPUTS({"kraken_output": "classification.kraken"}) == "Kraken database is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken"}) == "Kraken classification output is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "kraken_output": "classification.kraken"}) is True


def test_kraken_filter_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["kraken_filter"]

    assert info["display_name"] == "Kraken Filter"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Filter classic Kraken classification output by confidence score."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Kraken Filter",
        "kraken-filter",
        "confidence threshold",
        "classification filter",
        "taxonomy confidence",
        "unclassified",
    ]
    assert info["version"] == "1.3.1"
    assert info["output"] == ["KRAKEN_OUTPUT"]
    assert info["output_name"] == ["filtered_output"]
    assert info["required_executables"] == ["kraken-filter"]
    assert info["required_conda_packages"] == ["kraken"]
    assert info["documentation_url"] == "http://ccb.jhu.edu/software/kraken/"
    assert info["citation_dois"] == ["10.1186/gb-2014-15-3-r46"]
    assert info["citation_text"] == "Kraken: ultrafast metagenomic sequence classification using exact alignments."

    assert info["input"]["required"]["input"][0] == "KRAKEN_OUTPUT"
    assert info["input"]["required"]["input"][1]["description"] == "Taxonomy classification produced by Kraken"
    assert info["input"]["required"]["db"][0] == "DIRECTORY"
    assert info["input"]["optional"]["threshold"][0] == "FLOAT"
    assert info["input"]["optional"]["threshold"][1]["default"] == 0
    assert info["input"]["optional"]["threshold"][1]["min"] == 0
    assert info["input"]["optional"]["threshold"][1]["max"] == 1


def test_kraken_filter_renders_threshold_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kraken_filter")

    assert node_class.render_command(
        {
            "input": "sample classification.kraken",
            "db": "/db/mini kraken",
            "threshold": 0.25,
            "output": "/work/kraken_filter",
        }
    ) == (
        "kraken-filter --db '/db/mini kraken' --threshold 0.25 'sample classification.kraken' "
        "> /work/kraken_filter/filtered_output.kraken"
    )

    assert node_class.render_command(
        {
            "input": "classification.kraken",
            "db": "/db/kraken",
            "output": "/work/kraken_filter",
        }
    ) == "kraken-filter --db /db/kraken --threshold 0 classification.kraken > /work/kraken_filter/filtered_output.kraken"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kraken_filter" / "filtered_output.kraken",
    ]


def test_kraken_filter_validates_wrapper_inputs() -> None:
    node_class = _node_class("kraken_filter")

    assert node_class.VALIDATE_INPUTS({"input": "classification.kraken"}) == "Kraken database is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken"}) == "Kraken classification output is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input": "classification.kraken", "threshold": "bad"}) == (
        "Confidence threshold must be a number between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input": "classification.kraken", "threshold": -0.1}) == (
        "Confidence threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input": "classification.kraken", "threshold": 1.1}) == (
        "Confidence threshold must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input": "classification.kraken", "threshold": 0.5}) is True


def test_kraken_translate_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["kraken_translate"]

    assert info["display_name"] == "Kraken Translate"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Convert Kraken taxonomy IDs into taxonomic lineage names."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Kraken Translate",
        "kraken-translate",
        "taxonomy labels",
        "lineage names",
        "MPA format",
        "standard ranks",
    ]
    assert info["version"] == "1.3.1"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["translated"]
    assert info["required_executables"] == ["kraken-translate"]
    assert info["required_conda_packages"] == ["kraken"]
    assert info["documentation_url"] == "http://ccb.jhu.edu/software/kraken/"
    assert info["citation_dois"] == ["10.1186/gb-2014-15-3-r46"]
    assert info["citation_text"] == "Kraken: ultrafast metagenomic sequence classification using exact alignments."

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "Taxonomy classification produced by Kraken"
    assert info["input"]["required"]["db"][0] == "DIRECTORY"
    assert info["input"]["optional"]["mpa_format"][0] == "BOOLEAN"
    assert info["input"]["optional"]["mpa_format"][1]["default"] is False


def test_kraken_translate_renders_translation_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kraken_translate")

    assert node_class.render_command(
        {
            "input": "sample classification.kraken",
            "db": "/db/mini kraken",
            "mpa_format": True,
            "output": "/work/kraken_translate",
        }
    ) == (
        "kraken-translate --db '/db/mini kraken' --mpa-format 'sample classification.kraken' "
        "> /work/kraken_translate/translated.tsv"
    )

    assert node_class.render_command(
        {
            "input": "classification.kraken",
            "db": "/db/kraken",
            "output": "/work/kraken_translate",
        }
    ) == "kraken-translate --db /db/kraken classification.kraken > /work/kraken_translate/translated.tsv"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kraken_translate" / "translated.tsv",
    ]


def test_kraken_translate_validates_wrapper_inputs() -> None:
    node_class = _node_class("kraken_translate")

    assert node_class.VALIDATE_INPUTS({"input": "classification.kraken"}) == "Kraken database is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken"}) == "Kraken classification output is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "input": "classification.kraken"}) is True


def test_kraken_mpa_report_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["kraken_mpa_report"]

    assert info["display_name"] == "Kraken MPA Report"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Summarize classic Kraken classifications across taxonomic ranks for multiple samples."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "Kraken MPA Report",
        "kraken-mpa-report",
        "multiple samples",
        "taxonomic ranks",
        "MetaPhlAn style",
        "show zeros",
        "header line",
    ]
    assert info["version"] == "1.3.1"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output_report"]
    assert info["required_executables"] == ["kraken-mpa-report"]
    assert info["required_conda_packages"] == ["kraken"]
    assert info["documentation_url"] == "http://ccb.jhu.edu/software/kraken/"
    assert info["citation_dois"] == ["10.1186/gb-2014-15-3-r46"]
    assert info["citation_text"] == "Kraken: ultrafast metagenomic sequence classification using exact alignments."

    assert info["input"]["required"]["classification"][0] == "TSV"
    assert info["input"]["required"]["classification"][1]["multiple"] is True
    assert info["input"]["required"]["classification"][1]["description"] == "One or more Kraken classification outputs"
    assert info["input"]["required"]["db"][0] == "DIRECTORY"
    assert info["input"]["optional"]["show_zeros"][0] == "BOOLEAN"
    assert info["input"]["optional"]["show_zeros"][1]["default"] is False
    assert info["input"]["optional"]["header_line"][0] == "BOOLEAN"
    assert info["input"]["optional"]["header_line"][1]["default"] is False


def test_kraken_mpa_report_renders_multi_sample_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("kraken_mpa_report")

    assert node_class.render_command(
        {
            "classification": ["alpha classification.tsv", "beta/classification.tsv", "beta/classification.tsv"],
            "element_identifiers": ["sample/one", "sample\tone", "sample/one"],
            "db": "/db/mini kraken",
            "show_zeros": True,
            "header_line": True,
            "output": "/work/kraken_mpa_report",
        }
    ) == (
        "ln -s 'alpha classification.tsv' sample-one && "
        "ln -s beta/classification.tsv sample-one_1 && "
        "ln -s beta/classification.tsv sample-one_2 && "
        "kraken-mpa-report --db '/db/mini kraken' sample-one sample-one_1 sample-one_2 "
        "--show-zeros --header-line > /work/kraken_mpa_report/output_report.tsv"
    )

    assert node_class.render_command(
        {
            "classification": ["sample1.kraken", "sample2.kraken"],
            "db": "/db/kraken",
            "output": "/work/kraken_mpa_report",
        }
    ) == (
        "kraken-mpa-report --db /db/kraken sample1.kraken sample2.kraken "
        "> /work/kraken_mpa_report/output_report.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "kraken_mpa_report" / "output_report.tsv",
    ]


def test_kraken_mpa_report_validates_wrapper_inputs() -> None:
    node_class = _node_class("kraken_mpa_report")

    assert node_class.VALIDATE_INPUTS({"classification": ["sample.kraken"]}) == "Kraken database is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken"}) == "At least one Kraken classification output is required"
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "classification": []}) == (
        "At least one Kraken classification output is required"
    )
    assert node_class.VALIDATE_INPUTS({"db": "/db/kraken", "classification": ["sample.kraken"]}) is True


def test_krakentools_combine_kreports_renders_report_merge_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("krakentools_combine_kreports")
    info = shared_builtin_registry().object_info()["krakentools_combine_kreports"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["combined_report"]
    assert info["citation_dois"] == ["10.1038/s41596-022-00738-y"]
    assert info["citation_text"] == "Metagenome analysis using the Kraken software suite."
    assert info["input"]["required"]["reports"][0] == "TSV"
    assert info["input"]["required"]["reports"][1]["multiple"] is True
    assert info["input"]["optional"]["display_headers"][1]["default"] is True
    assert info["input"]["optional"]["only_combined"][1]["default"] is False

    assert node_class.render_command(
        {
            "reports": ["alpha report.tsv", "beta.report"],
            "element_identifiers": ["S1 report", "S2.report"],
            "display_headers": True,
            "only_combined": True,
            "output": "/work/krakentools_combine",
        }
    ) == (
        "ln -s 'alpha report.tsv' S1_report && "
        "ln -s beta.report S2.report && "
        "combine_kreports.py --reports S1_report S2.report "
        "--output /work/krakentools_combine/combined_kreport.tsv "
        "--display-headers --only-combined"
    )

    assert node_class.render_command(
        {
            "reports": ["alpha.report", "beta.report"],
            "display_headers": False,
            "only_combined": False,
            "output": "/work/krakentools_combine",
        }
    ) == (
        "combine_kreports.py --reports alpha.report beta.report "
        "--output /work/krakentools_combine/combined_kreport.tsv --no-headers"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "krakentools_combine_kreports" / "combined_kreport.tsv",
    ]


def test_krakentools_alpha_diversity_renders_metric_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("krakentools_alpha_diversity")
    info = shared_builtin_registry().object_info()["krakentools_alpha_diversity"]

    assert info["output"] == ["TEXT"]
    assert info["output_name"] == ["alpha_diversity"]
    assert info["citation_dois"] == ["10.1038/s41596-022-00738-y"]
    assert info["citation_text"] == "Metagenome analysis using the Kraken software suite."
    assert info["input"]["required"]["abundance_file"][0] == "TSV"
    assert info["input"]["optional"]["alpha"][1]["default"] == "Sh"
    assert info["input"]["optional"]["alpha"][1]["options"] == ["Sh", "BP", "Si", "ISi", "F"]

    assert node_class.render_command(
        {
            "abundance_file": "bracken abundance.tsv",
            "alpha": "ISi",
            "output": "/work/krakentools_alpha",
        }
    ) == (
        "alpha_diversity.py --filename 'bracken abundance.tsv' --alpha ISi "
        "> /work/krakentools_alpha/alpha_diversity.txt"
    )

    assert node_class.render_command(
        {
            "filename": "bracken.tabular",
            "output": "/work/krakentools_alpha",
        }
    ) == (
        "alpha_diversity.py --filename bracken.tabular --alpha Sh "
        "> /work/krakentools_alpha/alpha_diversity.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "krakentools_alpha_diversity" / "alpha_diversity.txt",
    ]


def test_krakentools_beta_diversity_renders_distance_matrix_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("krakentools_beta_diversity")
    info = shared_builtin_registry().object_info()["krakentools_beta_diversity"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["beta_diversity"]
    assert info["citation_dois"] == ["10.1038/s41596-022-00738-y"]
    assert info["citation_text"] == "Metagenome analysis using the Kraken software suite."
    assert info["input"]["required"]["taxonomy_files"][0] == "TSV"
    assert info["input"]["required"]["taxonomy_files"][1]["multiple"] is True
    assert info["input"]["optional"]["sample_type"][1]["default"] == "single"
    assert info["input"]["optional"]["sample_type"][1]["options"] == ["single", "bracken", "kreport", "krona"]
    assert info["input"]["optional"]["level"][1]["default"] == "all"
    assert info["input"]["optional"]["level"][1]["options"] == ["all", "S", "G", "F", "O"]

    assert node_class.render_command(
        {
            "taxonomy_files": ["beta kreport 1.tsv", "beta-kreport-2.tsv"],
            "element_identifiers": ["Sample 1", "Sample#2"],
            "sample_type": "kreport",
            "level": "G",
            "output": "/work/krakentools_beta",
        }
    ) == (
        "ln -s 'beta kreport 1.tsv' Sample_1 && "
        "ln -s beta-kreport-2.tsv Sample_2 && "
        "beta_diversity.py --inputs Sample_1 Sample_2 --type kreport --level G "
        "> /work/krakentools_beta/beta_diversity.tsv"
    )

    assert node_class.render_command(
        {
            "inputs": ["bracken1.tsv", "bracken2.tsv"],
            "sample_type": "bracken",
            "level": "S",
            "output": "/work/krakentools_beta",
        }
    ) == (
        "ln -s bracken1.tsv bracken1.tsv && "
        "ln -s bracken2.tsv bracken2.tsv && "
        "beta_diversity.py --inputs bracken1.tsv bracken2.tsv --type bracken "
        "> /work/krakentools_beta/beta_diversity.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "krakentools_beta_diversity" / "beta_diversity.tsv",
    ]


def test_krakentools_kreport2krona_renders_conversion_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("krakentools_kreport2krona")
    info = shared_builtin_registry().object_info()["krakentools_kreport2krona"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["krona_text"]
    assert info["citation_dois"] == ["10.1038/s41596-022-00738-y"]
    assert info["citation_text"] == "Metagenome analysis using the Kraken software suite."
    assert info["input"]["required"]["report"][0] == "TSV"
    assert info["input"]["optional"]["intermediate_ranks"][1]["default"] is False

    assert node_class.render_command(
        {
            "report": "sample report.tabular",
            "intermediate_ranks": True,
            "output": "/work/krakentools_krona",
        }
    ) == (
        "kreport2krona.py --report 'sample report.tabular' "
        "--output /work/krakentools_krona/krona_text.tsv --intermediate-ranks"
    )

    assert node_class.render_command(
        {
            "report": "sample.tabular",
            "output": "/work/krakentools_krona",
        }
    ) == "kreport2krona.py --report sample.tabular --output /work/krakentools_krona/krona_text.tsv"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "krakentools_kreport2krona" / "krona_text.tsv",
    ]


def test_taxonomy_krona_chart_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["taxonomy_krona_chart"]

    assert info["display_name"] == "Krona pie chart"
    assert info["category"] == "taxonomy"
    assert info["description"] == "Render taxonomic profiles as an interactive Krona HTML pie chart."
    assert info["output"] == ["HTML_REPORT"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["ktImportGalaxy", "ktImportText"]
    assert info["required_conda_packages"] == ["krona"]
    assert info["documentation_url"] == "https://github.com/marbl/Krona/wiki"
    assert info["citation_dois"] == ["10.1186/1471-2105-12-385", "10.1093/bioinformatics/btu135"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1186/1471-2105-12-385",
        "https://doi.org/10.1093/bioinformatics/btu135",
    ]
    assert "Interactive metagenomic visualization" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "ktImportText" in info["search_aliases"]
    assert info["version"] == "2.7.1+galaxy0"
    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["multiple"] is True
    assert info["input"]["optional"]["type_of_data_selector"][1]["options"] == ["taxonomy", "text"]
    assert info["input"]["optional"]["max_rank"][1]["options"][0] == "8"
    assert info["input"]["optional"]["root_name"][1]["default"] == "Root"
    assert info["input"]["optional"]["combine_inputs"][1]["default"] is False


def test_taxonomy_krona_chart_renders_taxonomy_and_text_commands_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("taxonomy_krona_chart")

    assert node_class.render_command(
        {
            "type_of_data_selector": "taxonomy",
            "input": ["taxonomy_data.tax", "tax2.tax"],
            "element_identifiers": ["taxonomy_data", "tax#2"],
            "max_rank": "18",
            "root_name": "Root",
            "combine_inputs": False,
            "output": "/work/taxonomy_krona_chart",
        }
    ) == (
        "mkdir -p /work/taxonomy_krona_chart && "
        "ktImportGalaxy -d 18 -n Root -o /work/taxonomy_krona_chart/krona.html "
        "taxonomy_data.tax,taxonomy_data tax2.tax,tax_2"
    )
    assert node_class.render_command(
        {
            "type_of_data_selector": "text",
            "input": ["pampa-small.tsv", "anguil-small.tsv"],
            "element_identifiers": ["pampa-small", "anguil small"],
            "root_name": "Samples Root",
            "combine_inputs": True,
            "output": "/work/taxonomy_krona_chart",
        }
    ) == (
        "mkdir -p /work/taxonomy_krona_chart && "
        "ktImportText -n 'Samples Root' -o /work/taxonomy_krona_chart/krona.html -c "
        "pampa-small.tsv,pampa-small anguil-small.tsv,anguil_small"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "taxonomy_krona_chart" / "krona.html",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "at least one input file is required"
    assert node_class.VALIDATE_INPUTS({"input": ["taxonomy_data.tax"], "type_of_data_selector": "bad"}) == (
        "type_of_data_selector must be one of: taxonomy, text"
    )
    assert node_class.VALIDATE_INPUTS({"input": ["taxonomy_data.tax"], "max_rank": "bad"}) == (
        "max_rank must be one of: 8, 0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21"
    )
    assert node_class.VALIDATE_INPUTS({"input": ["taxonomy_data.tax"]}) is True


def test_mothur_taxonomy_to_krona_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["mothur_taxonomy_to_krona"]

    assert info["display_name"] == "Taxonomy-to-Krona"
    assert info["category"] == "taxonomy"
    assert info["description"] == "Convert a mothur consensus taxonomy file to Krona text input format."
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["outputfile"]
    assert info["required_executables"] == ["cat", "tail", "cut", "sed"]
    assert info["required_conda_packages"] == []
    assert info["documentation_url"] == "https://github.com/marbl/Krona/wiki"
    assert info["citation_dois"] == ["10.1128/AEM.01541-09", "10.1186/1471-2105-12-385"]
    assert info["citation_urls"] == [
        "https://doi.org/10.1128/AEM.01541-09",
        "https://doi.org/10.1186/1471-2105-12-385",
    ]
    assert "Introducing mothur" in info["citation_text"]
    assert "Interactive metagenomic visualization" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "strip confidence values" in info["search_aliases"]
    assert info["version"] == "1.0"
    assert info["input"]["required"]["inputfile"][0] == "TSV"
    assert info["input"]["optional"]["stripconfidences"][1]["default"] is False


def test_mothur_taxonomy_to_krona_renders_shell_pipeline_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("mothur_taxonomy_to_krona")

    assert node_class.render_command(
        {
            "inputfile": "example cons.taxonomy",
            "stripconfidences": False,
            "output": "/work/mothur_taxonomy_to_krona",
        }
    ) == (
        "cat 'example cons.taxonomy' | tail -n +2 | cut -f2,3 | sed 's/;/\\t/g' | sed 's/\"//g' | "
        "sed 's/[ \\t]*$//' > /work/mothur_taxonomy_to_krona/krona_taxonomy.tsv"
    )
    assert node_class.render_command(
        {
            "inputfile": "example.constaxonomy",
            "stripconfidences": True,
            "output": "/work/mothur_taxonomy_to_krona",
        }
    ) == (
        "cat example.constaxonomy | tail -n +2 | cut -f2,3 | sed 's/;/\\t/g' | sed 's/\"//g' | "
        "sed 's/[ \\t]*$//' | sed -r 's/[(][0-9]+[)]//g' > "
        "/work/mothur_taxonomy_to_krona/krona_taxonomy.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "mothur_taxonomy_to_krona" / "krona_taxonomy.tsv",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "inputfile is required"
    assert node_class.VALIDATE_INPUTS({"inputfile": "example.constaxonomy"}) is True


def test_krakentools_kreport2mpa_renders_metaphlan_conversion_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("krakentools_kreport2mpa")
    info = shared_builtin_registry().object_info()["krakentools_kreport2mpa"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["metaphlan_profile"]
    assert info["citation_dois"] == ["10.1038/s41596-022-00738-y"]
    assert info["citation_text"] == "Metagenome analysis using the Kraken software suite."
    assert info["input"]["required"]["report"][0] == "TSV"
    assert info["input"]["optional"]["intermediate_ranks"][1]["default"] is False
    assert info["input"]["optional"]["percentages"][1]["default"] is False

    assert node_class.render_command(
        {
            "report": "sample report.tabular",
            "intermediate_ranks": True,
            "percentages": True,
            "output": "/work/krakentools_mpa",
        }
    ) == (
        "kreport2mpa.py --report 'sample report.tabular' "
        "--output /work/krakentools_mpa/metaphlan_profile.tsv "
        "--intermediate-ranks --percentages"
    )

    assert node_class.render_command(
        {
            "report": "sample.tabular",
            "output": "/work/krakentools_mpa",
        }
    ) == "kreport2mpa.py --report sample.tabular --output /work/krakentools_mpa/metaphlan_profile.tsv"

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "krakentools_kreport2mpa" / "metaphlan_profile.tsv",
    ]


def test_krakentools_extract_kraken_reads_renders_extraction_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("krakentools_extract_kraken_reads")
    info = shared_builtin_registry().object_info()["krakentools_extract_kraken_reads"]

    assert info["output"] == ["FASTA", "FASTA", "DIRECTORY"]
    assert info["output_name"] == ["forward_reads", "reverse_reads", "paired_reads"]
    assert info["citation_dois"] == ["10.1038/s41596-022-00738-y"]
    assert info["citation_text"] == "Metagenome analysis using the Kraken software suite."
    assert info["input"]["required"]["library_type"][1]["default"] == "single"
    assert info["input"]["required"]["library_type"][1]["options"] == ["single", "paired", "paired_collection"]
    assert info["input"]["required"]["taxid"][0] == "STRING"
    assert info["input"]["required"]["results"][0] == "TSV"
    assert info["input"]["optional"]["max_reads"][1]["default"] == 100000000
    assert info["input"]["optional"]["fastq_output"][1]["default"] is False
    assert info["input"]["optional"]["include_children"][1]["default"] is False

    assert node_class.render_command(
        {
            "library_type": "single",
            "input_1": "reads R1.fq",
            "results": "kraken results.tsv",
            "taxid": "10386 11176",
            "max_reads": 2,
            "exclude": True,
            "fastq_output": True,
            "include_parents": True,
            "report": "kraken report.tsv",
            "output": "/work/krakentools_extract",
        }
    ) == (
        "extract_kraken_reads.py -k 'kraken results.tsv' -s 'reads R1.fq' "
        "-o output_1.fastq --taxid 10386 11176 --max 2 --include-parents "
        "--exclude --fastq-output --report 'kraken report.tsv' && "
        "gzip -cvf output_1.fastq > /work/krakentools_extract/output_1.fastq.gz"
    )

    assert node_class.render_command(
        {
            "library_type": "paired",
            "input_1": "reads/R1.fastq.gz",
            "input_2": "reads/R2.fastq.gz",
            "input_1_ext": "fastq.gz",
            "results": "kraken2.results",
            "taxid": "11176",
            "include_children": True,
            "report": "kraken2.report",
            "output": "/work/krakentools_extract",
        }
    ) == (
        "ln -s reads/R1.fastq.gz input_1.gz && "
        "ln -s reads/R2.fastq.gz input_2.gz && "
        "extract_kraken_reads.py -k kraken2.results -s input_1.gz -o output_1.fasta "
        "--taxid 11176 --max 100000000 --include-children -s2 input_2.gz "
        "-o2 output_2.fasta --report kraken2.report && "
        "gzip -cvf output_1.fasta > /work/krakentools_extract/output_1.fasta.gz && "
        "gzip -cvf output_2.fasta > /work/krakentools_extract/output_2.fasta.gz && "
        "mkdir -p /work/krakentools_extract/paired_reads && "
        "cp /work/krakentools_extract/output_1.fasta.gz /work/krakentools_extract/paired_reads/forward.fasta.gz && "
        "cp /work/krakentools_extract/output_2.fasta.gz /work/krakentools_extract/paired_reads/reverse.fasta.gz"
    )

    assert node_class.PLAN_OUTPUTS({"fastq_output": True}, tmp_path) == [
        tmp_path / "krakentools_extract_kraken_reads" / "output_1.fastq.gz",
    ]
    assert node_class.PLAN_OUTPUTS({"library_type": "paired", "fastq_output": True}, tmp_path) == [
        tmp_path / "krakentools_extract_kraken_reads" / "output_1.fastq.gz",
        tmp_path / "krakentools_extract_kraken_reads" / "output_2.fastq.gz",
        tmp_path / "krakentools_extract_kraken_reads" / "paired_reads",
    ]
