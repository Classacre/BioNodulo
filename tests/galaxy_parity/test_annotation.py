from __future__ import annotations

import shlex
from pathlib import Path

import pytest

from bionodulo.core.paths import PYTHON_WITHOUT_WORKING_FOLDER
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_annotatemyids_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["annotatemyids"]

    assert node_info["display_name"] == "annotateMyIDs"
    assert node_info["category"] == "annotation"
    assert node_info["description"] == "Annotate a generic set of gene identifiers using Bioconductor organism annotation databases."
    assert node_info["output"] == ["TSV", "TXT"]
    assert node_info["output_name"] == ["out_tab", "out_rscript"]
    assert node_info["required_executables"] == ["Rscript"]
    assert node_info["required_conda_packages"] == [
        "bioconductor-org.hs.eg.db",
        "bioconductor-org.mm.eg.db",
        "bioconductor-org.dm.eg.db",
        "bioconductor-org.dr.eg.db",
        "bioconductor-org.rn.eg.db",
        "bioconductor-org.at.tair.db",
        "bioconductor-org.gg.eg.db",
        "bioconductor-org.bt.eg.db",
    ]
    assert node_info["documentation_url"] == "https://github.com/markdunning/galaxy-annotateMyIDs"
    assert node_info["citation_dois"] == ["10.18129/B9.bioc.AnnotationDbi"]
    assert node_info["citation_urls"] == [
        "https://doi.org/10.18129/B9.bioc.AnnotationDbi",
        "https://github.com/markdunning/galaxy-annotateMyIDs",
    ]
    assert "AnnotationDbi" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "AnnotationDbi" in node_info["search_aliases"]
    assert node_info["version"] == "3.18.0+galaxy0"
    assert node_info["input"]["required"]["id_file"][0] == "TSV"
    assert node_info["input"]["optional"]["organism"][1]["options"] == ["Hs", "Mm", "Rn", "Dm", "Dr", "At", "Gg", "Bt"]
    assert node_info["input"]["optional"]["id_type"][1]["options"] == [
        "ENSEMBL",
        "ENSEMBLPROT",
        "ENSEMBLTRANS",
        "ENTREZID",
        "FLYBASE",
        "GO",
        "PATH",
        "MGI",
        "REFSEQ",
        "SYMBOL",
        "ZFIN",
        "TAIR",
    ]
    assert node_info["input"]["optional"]["output_cols"][1]["multiple"] is True
    assert node_info["input"]["optional"]["output_cols"][1]["default"] == [
        "ENSEMBL",
        "ENTREZID",
        "SYMBOL",
        "GENENAME",
    ]


def test_annotatemyids_renders_default_rscript_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("annotatemyids")

    command = node_class.render_command(
        {
            "id_file": "genelist.txt",
            "id_type": "SYMBOL",
            "organism": "Hs",
            "output": "/work/annotatemyids",
        }
    )
    assert command == (
        "mkdir -p /work/annotatemyids && cat > /work/annotatemyids/annotatemyids.R <<'RSCRIPT'\n"
        "options( show.error.messages=F, error = function () { cat( geterrmessage(), file=stderr() ); q( \"no\", 1, F ) } )\n"
        "\n"
        "loc <- Sys.setlocale(\"LC_MESSAGES\", \"en_US.UTF-8\")\n"
        "\n"
        "id_type <- \"SYMBOL\"\n"
        "organism <- \"Hs\"\n"
        "output_cols <- \"ENSEMBL,ENTREZID,SYMBOL,GENENAME\"\n"
        "file_has_header <- FALSE\n"
        "remove_dups <- FALSE\n"
        "\n"
        "input <- read.table('genelist.txt', header=file_has_header, sep=\"\\t\", quote=\"\")\n"
        "ids <- as.character(input[, 1])\n"
        "\n"
        "if(organism == \"Hs\"){\n"
        "    suppressPackageStartupMessages(library(org.Hs.eg.db))\n"
        "    db <- org.Hs.eg.db\n"
        "} else if (organism == \"Mm\"){\n"
        "    suppressPackageStartupMessages(library(org.Mm.eg.db))\n"
        "    db <- org.Mm.eg.db\n"
        "} else if (organism == \"Dm\"){\n"
        "    suppressPackageStartupMessages(library(org.Dm.eg.db))\n"
        "    db <- org.Dm.eg.db\n"
        "} else if (organism == \"Dr\"){\n"
        "    suppressPackageStartupMessages(library(org.Dr.eg.db))\n"
        "    db <- org.Dr.eg.db\n"
        "} else if (organism == \"Rn\"){\n"
        "    suppressPackageStartupMessages(library(org.Rn.eg.db))\n"
        "    db <- org.Rn.eg.db\n"
        "} else if (organism == \"At\"){\n"
        "    suppressPackageStartupMessages(library(org.At.tair.db))\n"
        "    db <- org.At.tair.db\n"
        "} else if (organism == \"Gg\"){\n"
        "    suppressPackageStartupMessages(library(org.Gg.eg.db))\n"
        "    db <- org.Gg.eg.db\n"
        "} else if (organism == \"Bt\"){\n"
        "    suppressPackageStartupMessages(library(org.Bt.eg.db))\n"
        "    db <- org.Bt.eg.db\n"
        "} else {\n"
        "    cat(paste(\"Organism type not supported\", organism))\n"
        "}\n"
        "\n"
        "cols <- unlist(strsplit(output_cols, \",\"))\n"
        "result <- select(db, keys=ids, keytype=id_type, columns=cols)\n"
        "\n"
        "if(remove_dups) {\n"
        "    result <- result[!duplicated(result$SYMBOL),]\n"
        "}\n"
        "\n"
        "write.table(result, file='/work/annotatemyids/out_tab.tsv', sep=\"\\t\", row.names=FALSE, quote=FALSE)\n"
        "RSCRIPT\n"
        "Rscript /work/annotatemyids/annotatemyids.R"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "annotatemyids" / "out_tab.tsv"]

    assert node_class.VALIDATE_INPUTS({}) == "id_file is required"
    assert node_class.VALIDATE_INPUTS({"id_file": "ids.tsv", "organism": "bad"}) == (
        "organism must be one of: Hs, Mm, Rn, Dm, Dr, At, Gg, Bt"
    )
    assert node_class.VALIDATE_INPUTS({"id_file": "ids.tsv", "id_type": "BAD"}) == (
        "id_type must be one of: ENSEMBL, ENSEMBLPROT, ENSEMBLTRANS, ENTREZID, FLYBASE, GO, PATH, MGI, REFSEQ, SYMBOL, ZFIN, TAIR"
    )


def test_annotatemyids_renders_custom_columns_duplicate_filter_and_rscript_output(tmp_path: Path) -> None:
    node_class = _node_class("annotatemyids")

    command = node_class.render_command(
        {
            "id_file": "ensembl ids.tab",
            "id_type": "ENSEMBL",
            "organism": "Gg",
            "output_cols": ["ENSEMBL", "GO", "ONTOLOGY", "EVIDENCE"],
            "file_has_header": True,
            "remove_dups": True,
            "rscriptOpt": True,
            "output": "/work/annotatemyids",
        }
    )
    assert "organism <- \"Gg\"" in command
    assert "output_cols <- \"ENSEMBL,GO,ONTOLOGY,EVIDENCE\"" in command
    assert "file_has_header <- TRUE" in command
    assert "remove_dups <- TRUE" in command
    assert "input <- read.table('ensembl ids.tab', header=file_has_header, sep=\"\\t\", quote=\"\")" in command
    assert "suppressPackageStartupMessages(library(org.Gg.eg.db))" in command
    assert "result <- result[!duplicated(result$ENSEMBL),]" in command
    assert command.endswith(
        "RSCRIPT\n"
        "cp /work/annotatemyids/annotatemyids.R /work/annotatemyids/out_rscript.txt && "
        "Rscript /work/annotatemyids/annotatemyids.R"
    )
    assert node_class.PLAN_OUTPUTS({"rscriptOpt": True}, tmp_path) == [
        tmp_path / "annotatemyids" / "out_tab.tsv",
        tmp_path / "annotatemyids" / "out_rscript.txt",
    ]

    assert node_class.VALIDATE_INPUTS({"id_file": "ids.tsv", "output_cols": []}) == "output_cols is required"
    assert node_class.VALIDATE_INPUTS(
        {"id_file": "ids.tsv", "output_cols": ["ENSEMBL", "BAD"]}
    ) == "output_cols entries must be one of: ALIAS, ENSEMBL, ENTREZID, EVIDENCE, SYMBOL, GENENAME, REFSEQ, GO, ONTOLOGY, PATH, TAIR"
    assert node_class.VALIDATE_INPUTS(
        {"id_file": "ids.tsv", "organism": "At", "id_type": "SYMBOL", "output_cols": ["TAIR", "SYMBOL"]}
    ) is True


def test_argnorm_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["argnorm"]

    assert node_info["display_name"] == "argNorm"
    assert node_info["category"] == "annotation"
    assert node_info["description"] == (
        "Normalize antibiotic resistance gene annotations by mapping them to the Antibiotic Resistance Ontology."
    )
    assert node_info["output"] == ["TSV"]
    assert node_info["output_name"] == ["output"]
    assert node_info["required_executables"] == ["argnorm"]
    assert node_info["required_conda_packages"] == ["argnorm"]
    assert node_info["documentation_url"] == "https://github.com/BigDataBiology/argNorm"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btaf173"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btaf173"]
    assert "antibiotic resistance gene annotation" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "ARO" in node_info["search_aliases"]
    assert node_info["input"]["required"]["input"][0] == "TSV"
    assert node_info["input"]["optional"]["tool"][1]["default"] == "deeparg"
    assert node_info["input"]["optional"]["tool"][1]["options"] == [
        "deeparg",
        "argsoap",
        "abricate",
        "resfinder",
        "amrfinderplus",
        "groot",
        "hamronization",
    ]
    assert node_info["input"]["optional"]["abricate_db"][1]["options"] == [
        "ncbi",
        "resfinder",
        "deeparg",
        "megares",
        "argannot",
    ]
    assert node_info["input"]["optional"]["hamronized"][1]["default"] is False


def test_argnorm_renders_default_deeparg_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("argnorm")

    assert node_class.render_command(
        {
            "input": "deeparg.tsv",
            "output": "/work/argnorm",
        }
    ) == "argnorm deeparg -i deeparg.tsv -o /work/argnorm/argnorm.tsv"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "argnorm" / "argnorm.tsv"]


def test_argnorm_renders_database_and_hamronization_options() -> None:
    node_class = _node_class("argnorm")

    assert node_class.render_command(
        {
            "tool": "abricate",
            "abricate_db": "megares",
            "input": "abricate results.tsv",
            "output": "/work/argnorm",
        }
    ) == "argnorm abricate --db megares -i 'abricate results.tsv' -o /work/argnorm/argnorm.tsv"
    assert node_class.render_command(
        {
            "tool": "groot",
            "groot_db": "groot-card",
            "input": "groot.tsv",
            "output": "/work/argnorm",
        }
    ) == "argnorm groot --db groot-card -i groot.tsv -o /work/argnorm/argnorm.tsv"
    assert node_class.render_command(
        {
            "tool": "hamronization",
            "hamronized": True,
            "input": "hamronized.tsv",
            "output": "/work/argnorm",
        }
    ) == (
        "argnorm hamronization -i hamronized.tsv -o /work/argnorm/argnorm.tsv "
        "--hamronization_skip_unsupported_tool"
    )


def test_argnorm_validates_tool_and_conditional_database_options() -> None:
    node_class = _node_class("argnorm")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "results.tsv", "tool": "bad"}) == (
        "tool must be one of: deeparg, argsoap, abricate, resfinder, amrfinderplus, groot, hamronization"
    )
    assert node_class.VALIDATE_INPUTS({"input": "results.tsv", "tool": "abricate", "abricate_db": "bad"}) == (
        "argNorm cannot normalize ABRicate results for the database 'bad'; "
        "abricate_db must be one of: ncbi, resfinder, deeparg, megares, argannot"
    )
    assert node_class.VALIDATE_INPUTS({"input": "results.tsv", "tool": "groot", "groot_db": "bad"}) == (
        "groot_db must be one of: groot-resfinder, groot-argannot, groot-card, groot-db, groot-core-db"
    )
    assert node_class.VALIDATE_INPUTS({"input": "results.tsv", "tool": "hamronization", "hamronized": True}) is True


def test_bp_genbank2gff3_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    node_info = shared_builtin_registry().object_info()["bp_genbank2gff3"]

    assert node_info["display_name"] == "Genbank to GFF3"
    assert node_info["category"] == "annotation"
    assert node_info["description"] == "Convert GenBank flat files to GFF3 with BioPerl."
    assert node_info["output"] == ["GFF3"]
    assert node_info["output_name"] == ["gff3"]
    assert node_info["required_executables"] == ["bp_genbank2gff3"]
    assert node_info["required_conda_packages"] == ["perl-bioperl"]
    assert node_info["documentation_url"] == "https://bioperl.org/"
    assert node_info["citation_dois"] == ["10.1101/gr.361602"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1101/gr.361602"]
    assert "BioPerl GenBank-to-GFF3 converter" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "BioPerl" in node_info["search_aliases"]
    assert node_info["input"]["required"]["genbank"][0] == "FILE"
    assert node_info["input"]["optional"]["infer_subfeatures"][1]["default"] is True
    assert node_info["input"]["optional"]["sofile"][1]["default"] == "__none__"
    assert node_info["input"]["optional"]["sofile"][1]["options"] == ["__none__", "url", "file"]
    assert node_info["input"]["optional"]["so_url"][1]["default"] == ""
    assert node_info["input"]["optional"]["ethresh"][1]["default"] == "1"
    assert node_info["input"]["optional"]["ethresh"][1]["options"] == ["0", "1", "2", "3"]
    assert node_info["input"]["optional"]["model"][1]["default"] == "--CDS"
    assert node_info["input"]["optional"]["model"][1]["options"] == ["--CDS", "--noCDS"]
    assert node_info["input"]["optional"]["typesource"][1]["default"] == "contig"


def test_bp_genbank2gff3_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bp_genbank2gff3")

    assert node_class.render_command(
        {
            "genbank": "seq.gb",
            "output": "/work/bp_genbank2gff3",
        }
    ) == "bp_genbank2gff3 --outdir - --ethresh 1 --CDS --typesource contig seq.gb > /work/bp_genbank2gff3/gff3.gff3"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "bp_genbank2gff3" / "gff3.gff3"]


def test_bp_genbank2gff3_renders_sequence_ontology_and_alternate_model_options() -> None:
    node_class = _node_class("bp_genbank2gff3")

    assert node_class.render_command(
        {
            "genbank": "sequence record.gb",
            "infer_subfeatures": False,
            "sofile": "url",
            "so_url": "ontology/so.obo",
            "ethresh": "3",
            "model": "--noCDS",
            "typesource": "chromosome",
            "output": "/work/bp_genbank2gff3",
        }
    ) == (
        "bp_genbank2gff3 --noinfer --sofile ontology/so.obo "
        "--outdir - --ethresh 3 --noCDS --typesource chromosome 'sequence record.gb' "
        "> /work/bp_genbank2gff3/gff3.gff3"
    )
    assert node_class.render_command(
        {
            "genbank": "seq.gb",
            "sofile": "file",
            "so_file": "so.obo",
            "output": "/work/bp_genbank2gff3",
        }
    ) == (
        "bp_genbank2gff3 --sofile so.obo --outdir - --ethresh 1 --CDS "
        "--typesource contig seq.gb > /work/bp_genbank2gff3/gff3.gff3"
    )


def test_bp_genbank2gff3_validates_required_inputs_and_select_options() -> None:
    node_class = _node_class("bp_genbank2gff3")

    assert node_class.VALIDATE_INPUTS({}) == "genbank is required"
    assert node_class.VALIDATE_INPUTS({"genbank": "seq.gb", "sofile": "bad"}) == (
        "sofile must be one of: __none__, url, file"
    )
    assert node_class.VALIDATE_INPUTS({"genbank": "seq.gb", "sofile": "url"}) == (
        "so_url is required when sofile is url"
    )
    assert node_class.VALIDATE_INPUTS({"genbank": "seq.gb", "ethresh": "bad"}) == (
        "ethresh must be one of: 0, 1, 2, 3"
    )
    assert node_class.VALIDATE_INPUTS({"genbank": "seq.gb", "model": "bad"}) == "model must be one of: --CDS, --noCDS"
    assert node_class.VALIDATE_INPUTS({"genbank": "seq.gb", "typesource": ""}) == "typesource is required"
    assert node_class.VALIDATE_INPUTS({"genbank": "seq.gb"}) is True


def test_plasmidfinder_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["plasmidfinder"]

    assert info["display_name"] == "PlasmidFinder"
    assert info["category"] == "annotation"
    assert info["description"] == "Identify plasmid replicons in bacterial assemblies or reads with PlasmidFinder."
    assert info["input"]["required"]["input_file"][0] == "FILE"
    assert info["input"]["required"]["database"][0] == "DIRECTORY"
    assert info["input"]["optional"]["input_format"][1]["default"] == "fasta"
    assert info["input"]["optional"]["input_format"][1]["options"] == ["fasta", "fastq"]
    assert info["input"]["optional"]["min_cov"][1]["default"] == 0.6
    assert info["input"]["optional"]["min_cov"][1]["min"] == 0
    assert info["input"]["optional"]["min_cov"][1]["max"] == 1
    assert info["input"]["optional"]["threshold"][1]["default"] == 0.95
    assert info["input"]["optional"]["threshold"][1]["min"] == 0
    assert info["input"]["optional"]["threshold"][1]["max"] == 1
    assert info["input"]["optional"]["output_selection"][1]["default"] == [
        "hit_fasta",
        "plasmid_fasta",
        "result_tsv",
        "result_txt",
    ]
    assert info["input"]["optional"]["output_selection"][1]["options"] == [
        "data_json",
        "hit_fasta",
        "plasmid_fasta",
        "result_tsv",
        "result_txt",
        "logfile",
    ]
    assert info["output"] == ["JSON", "FASTA", "FASTA", "TSV", "TXT", "TXT"]
    assert info["output_name"] == [
        "json_file",
        "hit_file",
        "plasmid_file",
        "result_file",
        "raw_file",
        "log_file",
    ]
    assert info["required_executables"] == ["plasmidfinder.py"]
    assert info["required_conda_packages"] == ["plasmidfinder"]
    assert info["documentation_url"] == "https://bitbucket.org/genomicepidemiology/plasmidfinder"
    assert info["citation_dois"] == ["10.1007/978-1-4939-9877-7_20"]
    assert info["citation_urls"] == ["https://doi.org/10.1007/978-1-4939-9877-7_20"]
    assert "PlasmidFinder and In Silico pMLST" in info["citation_text"]
    assert "plasmid replicon" in info["search_aliases"]


def test_plasmidfinder_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("plasmidfinder")

    assert node_class.render_command(
        {
            "input_file": "assembly contigs.fasta",
            "database": "/db/plasmidfinder/latest",
            "input_format": "fasta",
            "min_cov": 0.2,
            "threshold": 0.6,
            "output": "/work/plasmidfinder",
        }
    ) == (
        "mkdir -p /work/plasmidfinder/output_dir /work/plasmidfinder/temp_dir && "
        "plasmidfinder.py -i 'assembly contigs.fasta' -p /db/plasmidfinder/latest -l 0.2 -t 0.6 "
        "-mp blastn -x -o /work/plasmidfinder/output_dir -tmp /work/plasmidfinder/temp_dir "
        "| tee /work/plasmidfinder/log.txt"
    )

    assert node_class.render_command(
        {
            "input_file": "reads.fastq.gz",
            "database": "/db/plasmidfinder/2022-12-20",
            "input_format": "fastq",
            "output": "/work/plasmidfinder",
        }
    ) == (
        "mkdir -p /work/plasmidfinder/output_dir /work/plasmidfinder/temp_dir && "
        "plasmidfinder.py -i reads.fastq.gz -p /db/plasmidfinder/2022-12-20 -l 0.6 -t 0.95 "
        "-mp kma -x -o /work/plasmidfinder/output_dir -tmp /work/plasmidfinder/temp_dir "
        "| tee /work/plasmidfinder/log.txt"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "plasmidfinder" / "output_dir" / "Hit_in_genome_seq.fsa",
        tmp_path / "plasmidfinder" / "output_dir" / "Plasmid_seqs.fsa",
        tmp_path / "plasmidfinder" / "output_dir" / "results_tab.tsv",
        tmp_path / "plasmidfinder" / "output_dir" / "results.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"output_selection": ["data_json", "result_tsv", "logfile"]}, tmp_path) == [
        tmp_path / "plasmidfinder" / "output_dir" / "data.json",
        tmp_path / "plasmidfinder" / "output_dir" / "results_tab.tsv",
        tmp_path / "plasmidfinder" / "log.txt",
    ]
    assert node_class.VALIDATE_INPUTS({"input_file": "", "database": "/db/plasmidfinder"}) == (
        "input_file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "assembly.fa", "database": ""}) == "database is required"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "assembly.fa", "database": "/db/plasmidfinder", "input_format": "bad"}
    ) == "input_format must be one of: fasta, fastq"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "assembly.fa", "database": "/db/plasmidfinder", "min_cov": -0.1}
    ) == "min_cov must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "assembly.fa", "database": "/db/plasmidfinder", "threshold": 1.1}
    ) == "threshold must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "assembly.fa", "database": "/db/plasmidfinder", "threshold": "high"}
    ) == "threshold must be a number"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_file": "assembly.fa",
            "database": "/db/plasmidfinder",
            "output_selection": ["result_tsv", "unknown"],
        }
    ) == (
        "output_selection values must be one of: data_json, hit_fasta, plasmid_fasta, result_tsv, result_txt, "
        "logfile"
    )
    assert node_class.VALIDATE_INPUTS({"input_file": "assembly.fa", "database": "/db/plasmidfinder"}) is True


def test_staramr_search_exposes_galaxy_metadata_inputs_outputs_and_doi() -> None:
    info = shared_builtin_registry().object_info()["staramr_search"]

    assert info["display_name"] == "staramr"
    assert info["category"] == "annotation"
    assert info["description"] == (
        "Scan bacterial genome assemblies against ResFinder, PointFinder, and PlasmidFinder databases with starAMR."
    )
    assert info["input"]["required"]["genomes"][0] == "FASTA_LIST"
    assert info["input"]["required"]["genomes"][1]["multiple"] is True
    assert info["input"]["required"]["database"][0] == "DIRECTORY"
    assert info["input"]["optional"]["pointfinder_organism"][1]["default"] == "disabled"
    assert info["input"]["optional"]["pointfinder_organism"][1]["options"] == [
        "disabled",
        "campylobacter",
        "enterococcus_faecalis",
        "enterococcus_faecium",
        "escherichia_coli",
        "helicobacter_pylori",
        "salmonella",
        "klebsiella",
        "mycobacterium_tuberculosis",
        "neisseria_gonorrhoeae",
        "plasmodium_falciparum",
        "staphylococcus_aureus",
    ]
    assert info["input"]["optional"]["pid_threshold"][1]["default"] == 98.0
    assert info["input"]["optional"]["pid_threshold"][1]["min"] == 0
    assert info["input"]["optional"]["pid_threshold"][1]["max"] == 100
    assert info["input"]["optional"]["plasmidfinder_type"][1]["options"] == [
        "include_all",
        "gram_positive",
        "enterobacteriales",
    ]
    assert info["input"]["optional"]["output_selection"][1]["default"] == [
        "mlst_table",
        "summary_table",
        "detailed_summary_table",
        "resfinder_table",
        "plasmidfinder_table",
        "pointfinder_table",
        "settings_output",
        "excel_output",
    ]
    assert info["output"] == ["TSV", "TSV", "TSV", "TSV", "TSV", "TSV", "TXT", "XLSX", "DIRECTORY"]
    assert info["output_name"] == [
        "mlst",
        "summary",
        "detailed_summary",
        "resfinder",
        "plasmidfinder",
        "pointfinder",
        "settings",
        "excel",
        "blast_hits",
    ]
    assert info["required_executables"] == ["staramr"]
    assert info["required_conda_packages"] == ["staramr", "mlst"]
    assert info["documentation_url"] == "https://github.com/phac-nml/staramr"
    assert info["citation_dois"] == ["10.3390/microorganisms10020292"]
    assert info["citation_urls"] == ["https://doi.org/10.3390/microorganisms10020292"]
    assert "Correlation between Phenotypic and In Silico Detection" in info["citation_text"]
    assert "ResFinder" in info["search_aliases"]


def test_staramr_search_renders_default_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("staramr_search")

    assert node_class.render_command(
        {
            "genomes": ["SRR1952908.fasta", "sample 2.fasta"],
            "genome_labels": ["SRR1952908", "sample 2"],
            "database": "/db/staramr/default",
            "output": "/work/staramr_search",
        }
    ) == (
        "mkdir -p /work/staramr_search && "
        "ln -sf SRR1952908.fasta SRR1952908.fasta && "
        "ln -sf 'sample 2.fasta' sample_2.fasta && "
        "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' && "
        "staramr search -d /db/staramr/default --nprocs ${GALAXY_SLOTS:-1} "
        "--genome-size-lower-bound 4000000 --genome-size-upper-bound 6000000 --minimum-N50-value 10000 "
        "--minimum-contig-length 300 --unacceptable-number-contigs 1000 --pid-threshold 98 "
        "--percent-length-overlap-resfinder 60 --percent-length-overlap-plasmidfinder 60 "
        "--percent-length-overlap-pointfinder 95 --output-summary /work/staramr_search/summary.tsv "
        "--output-detailed-summary /work/staramr_search/detailed_summary.tsv "
        "--output-resfinder /work/staramr_search/resfinder.tsv "
        "--output-plasmidfinder /work/staramr_search/plasmidfinder.tsv "
        "--output-settings /work/staramr_search/settings.txt --output-excel /work/staramr_search/results.xlsx "
        "--output-mlst /work/staramr_search/mlst.tsv --output-hits-dir /work/staramr_search/staramr_hits "
        "SRR1952908.fasta sample_2.fasta"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "staramr_search" / "mlst.tsv",
        tmp_path / "staramr_search" / "summary.tsv",
        tmp_path / "staramr_search" / "detailed_summary.tsv",
        tmp_path / "staramr_search" / "resfinder.tsv",
        tmp_path / "staramr_search" / "plasmidfinder.tsv",
        tmp_path / "staramr_search" / "settings.txt",
        tmp_path / "staramr_search" / "results.xlsx",
        tmp_path / "staramr_search" / "staramr_hits",
    ]


def test_staramr_search_renders_pointfinder_options_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("staramr_search")

    assert node_class.render_command(
        {
            "genomes": ["assembly.fa"],
            "database": "/db/staramr/custom",
            "pointfinder_organism": "salmonella",
            "pid_threshold": 99.5,
            "percent_length_overlap_resfinder": 80,
            "percent_length_overlap_plasmidfinder": 70,
            "percent_length_overlap_pointfinder": 96.5,
            "genome_size_lower_bound": 3000000,
            "genome_size_upper_bound": 7000000,
            "minimum_N50_value": 20000,
            "minimum_contig_length": 500,
            "unacceptable_number_contigs": 800,
            "mlst_scheme": "senterica_achtman_2",
            "report_all_blast": True,
            "exclude_negatives": True,
            "exclude_resistance_phenotypes": True,
            "exclude_genes_condition": "custom",
            "exclude_genes_file": "excluded genes.tsv",
            "complex_mutations_file": "complex.tsv",
            "plasmidfinder_type": "gram_positive",
            "output": "/work/staramr_search",
        }
    ) == (
        "mkdir -p /work/staramr_search && "
        "ln -sf assembly.fa assembly.fasta && "
        "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0='*' && "
        "staramr search -d /db/staramr/custom --nprocs ${GALAXY_SLOTS:-1} "
        "--genome-size-lower-bound 3000000 --genome-size-upper-bound 7000000 --minimum-N50-value 20000 "
        "--minimum-contig-length 500 --unacceptable-number-contigs 800 --pid-threshold 99.5 "
        "--percent-length-overlap-resfinder 80 --percent-length-overlap-plasmidfinder 70 "
        "--percent-length-overlap-pointfinder 96.5 --mlst-scheme senterica_achtman_2 --report-all-blast "
        "--exclude-negatives --exclude-resistance-phenotypes --exclude-genes-file 'excluded genes.tsv' "
        "--complex-mutations-file complex.tsv --plasmidfinder-database-type gram_positive "
        "--output-summary /work/staramr_search/summary.tsv "
        "--output-detailed-summary /work/staramr_search/detailed_summary.tsv "
        "--output-resfinder /work/staramr_search/resfinder.tsv "
        "--output-plasmidfinder /work/staramr_search/plasmidfinder.tsv "
        "--output-settings /work/staramr_search/settings.txt --output-excel /work/staramr_search/results.xlsx "
        "--output-mlst /work/staramr_search/mlst.tsv --output-hits-dir /work/staramr_search/staramr_hits "
        "--output-pointfinder /work/staramr_search/pointfinder.tsv --pointfinder-organism salmonella assembly.fasta"
    )

    assert node_class.PLAN_OUTPUTS(
        {"pointfinder_organism": "salmonella", "output_selection": ["summary_table", "pointfinder_table"]},
        tmp_path,
    ) == [
        tmp_path / "staramr_search" / "summary.tsv",
        tmp_path / "staramr_search" / "pointfinder.tsv",
        tmp_path / "staramr_search" / "staramr_hits",
    ]
    assert node_class.VALIDATE_INPUTS({"genomes": [], "database": "/db/staramr"}) == (
        "at least one genome FASTA is required"
    )
    assert node_class.VALIDATE_INPUTS({"genomes": ["assembly.fa"], "database": ""}) == "database is required"
    assert node_class.VALIDATE_INPUTS(
        {"genomes": ["assembly.fa"], "database": "/db/staramr", "pointfinder_organism": "bad"}
    ) == (
        "pointfinder_organism must be one of: disabled, campylobacter, enterococcus_faecalis, "
        "enterococcus_faecium, escherichia_coli, helicobacter_pylori, salmonella, klebsiella, "
        "mycobacterium_tuberculosis, neisseria_gonorrhoeae, plasmodium_falciparum, staphylococcus_aureus"
    )
    assert node_class.VALIDATE_INPUTS(
        {"genomes": ["assembly.fa"], "database": "/db/staramr", "pid_threshold": 101}
    ) == "pid_threshold must be between 0 and 100"
    assert node_class.VALIDATE_INPUTS(
        {"genomes": ["assembly.fa"], "database": "/db/staramr", "minimum_contig_length": -1}
    ) == "minimum_contig_length must be at least 0"
    assert node_class.VALIDATE_INPUTS(
        {"genomes": ["assembly.fa"], "database": "/db/staramr", "exclude_genes_condition": "custom"}
    ) == "exclude_genes_file is required when exclude_genes_condition is custom"
    assert node_class.VALIDATE_INPUTS(
        {"genomes": ["assembly.fa"], "database": "/db/staramr", "output_selection": ["summary_table", "bad"]}
    ) == (
        "output_selection values must be one of: mlst_table, summary_table, detailed_summary_table, "
        "resfinder_table, plasmidfinder_table, pointfinder_table, settings_output, excel_output"
    )
    assert node_class.VALIDATE_INPUTS({"genomes": ["assembly.fa"], "database": "/db/staramr"}) is True


def test_blastxml_to_gapped_gff3_exposes_galaxy_metadata_without_citation_doi() -> None:
    info = shared_builtin_registry().object_info()["blastxml_to_gapped_gff3"]

    assert info["display_name"] == "BlastXML to gapped GFF3"
    assert info["category"] == "annotation"
    assert info["description"] == "Convert BLAST XML alignments into GFF3 features with Gap attributes."
    assert info["input"]["required"]["blastxml"][0] == "FILE"
    assert info["input"]["optional"]["min_gap"][1]["default"] == 3
    assert info["input"]["optional"]["min_gap"][1]["min"] == 0
    assert info["input"]["optional"]["trim"][1]["default"] == "--trim_end"
    assert info["input"]["optional"]["trim"][1]["options"] == ["", "--trim", "--trim_end"]
    assert info["input"]["optional"]["script_path"][1]["default"] == "blastxml_to_gapped_gff3.py"
    assert info["output"] == ["GFF3"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["python"]
    assert info["required_conda_packages"] == ["bcbiogff"]
    assert info["documentation_url"] == "https://github.com/galaxyproject/tools-iuc/tree/main/tools/blastxml_to_gapped_gff3"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == [
        "https://github.com/galaxyproject/tools-iuc/tree/main/tools/blastxml_to_gapped_gff3"
    ]
    assert "match_part" in info["citation_text"]
    assert "Gap" in info["search_aliases"]


def test_blastxml_to_gapped_gff3_renders_default_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("blastxml_to_gapped_gff3")
    inputs = {
        "blastxml": "input.xml",
        "output": "/work/blastxml_to_gapped_gff3",
    }

    with pytest.raises(ValueError, match="needs the helper script blastxml_to_gapped_gff3.py"):
        node_class.render_command(inputs)
    helper = _galaxy_helper(tmp_path, "blastxml_to_gapped_gff3.py") / "blastxml_to_gapped_gff3.py"
    assert node_class.render_command({**inputs, "script_path": str(helper)}) == (
        f"python {shlex.quote(str(helper))} input.xml --min_gap 3 --trim_end "
        "> /work/blastxml_to_gapped_gff3/output.gff3"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "blastxml_to_gapped_gff3" / "output.gff3",
    ]


def test_blastxml_to_gapped_gff3_renders_custom_trim_and_quoted_paths(tmp_path: Path) -> None:
    node_class = _node_class("blastxml_to_gapped_gff3")
    helper = _galaxy_helper(tmp_path, "blastxml_to_gapped_gff3.py") / "blastxml_to_gapped_gff3.py"

    assert node_class.render_command(
        {
            "blastxml": "blast results.xml",
            "min_gap": 7,
            "trim": "--trim",
            "script_path": str(helper),
            "output": "/work/blastxml_to_gapped_gff3",
        }
    ) == (
        f"python {shlex.quote(str(helper))} 'blast results.xml' "
        "--min_gap 7 --trim > /work/blastxml_to_gapped_gff3/output.gff3"
    )


def test_blastxml_to_gapped_gff3_omits_trim_when_none_selected(tmp_path: Path) -> None:
    node_class = _node_class("blastxml_to_gapped_gff3")
    helper = _galaxy_helper(tmp_path, "blastxml_to_gapped_gff3.py") / "blastxml_to_gapped_gff3.py"

    assert node_class.render_command(
        {
            "blastxml": "input.xml",
            "trim": "",
            "script_path": str(helper),
            "output": "/work/blastxml_to_gapped_gff3",
        }
    ) == f"python {shlex.quote(str(helper))} input.xml --min_gap 3 > /work/blastxml_to_gapped_gff3/output.gff3"


def test_blastxml_to_gapped_gff3_validates_required_inputs_and_options() -> None:
    node_class = _node_class("blastxml_to_gapped_gff3")

    assert node_class.VALIDATE_INPUTS({}) == "blastxml is required"
    assert node_class.VALIDATE_INPUTS({"blastxml": "input.xml", "min_gap": "bad"}) == "min_gap must be an integer"
    assert node_class.VALIDATE_INPUTS({"blastxml": "input.xml", "min_gap": -1}) == "min_gap must be >= 0"
    assert node_class.VALIDATE_INPUTS({"blastxml": "input.xml", "trim": "--both"}) == (
        "trim must be one of: , --trim, --trim_end"
    )
    assert node_class.VALIDATE_INPUTS({"blastxml": "input.xml"}) is True


def test_amrfinderplus_exposes_galaxy_aligned_outputs() -> None:
    info = shared_builtin_registry().object_info()["amrfinderplus"]

    assert info["output"] == ["TSV", "TSV", "FASTA", "FASTA", "FASTA"]
    assert info["output_name"] == [
        "amrfinderplus_report",
        "mutation_all_report",
        "protein_output",
        "nucleotide_output",
        "nucleotide_flank5_output",
    ]


def test_amrfinderplus_renders_nucleotide_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("amrfinderplus")

    assert node_class.render_command(
        {
            "database": "/db/amrfinderplus/latest",
            "input_select": "nucleotide",
            "nucleotide_input": "enterococcus_faecalis.fna",
            "nucleotide_flank5_size": 150,
            "organism_select": "add_organism",
            "organism": "Enterococcus_faecalis",
            "plus": True,
            "report_common": True,
            "ident_min": 0.1,
            "coverage_min": 0.1,
            "translation_table": "11",
            "report_all_equal": True,
            "print_node": True,
            "name": "sample_1",
            "threads": 8,
            "output": "/work/amrfinderplus",
        }
    ) == [
        "amrfinder",
        "--threads",
        "8",
        "--database",
        "/db/amrfinderplus/latest",
        "--nucleotide",
        "enterococcus_faecalis.fna",
        "--nucleotide_flank5_size",
        "150",
        "--nucleotide_flank5_output",
        "/work/amrfinderplus/amrfinderplus_flanking_sequence_output.fasta",
        "--nucleotide_output",
        "/work/amrfinderplus/amrfinderplus_nucleotide_output.fasta",
        "--organism",
        "Enterococcus_faecalis",
        "--report_common",
        "--ident_min",
        "0.1",
        "--coverage_min",
        "0.1",
        "--translation_table",
        "11",
        "--name",
        "sample_1",
        "--plus",
        "--report_all_equal",
        "--print_node",
        "--output",
        "/work/amrfinderplus/amrfinderplus_report.tsv",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"input_select": "nucleotide", "nucleotide_flank5_size": 150},
        tmp_path,
    ) == [
        tmp_path / "amrfinderplus" / "amrfinderplus_report.tsv",
        tmp_path / "amrfinderplus" / "amrfinderplus_nucleotide_output.fasta",
        tmp_path / "amrfinderplus" / "amrfinderplus_flanking_sequence_output.fasta",
    ]


def test_amrfinderplus_renders_combined_mode_with_mutation_and_version_columns(tmp_path: Path) -> None:
    node_class = _node_class("amrfinderplus")

    assert node_class.render_command(
        {
            "database": "/db/amrfinderplus/V4.2-2026-05-15.1",
            "database_name": "V4.2-2026-05-15.1",
            "input_select": "nucl_prot",
            "nucleotide_input": "e_faecalis_rast.fna",
            "protein_input": "e_faecalis_rast.faa",
            "gff_annotation": "e_faecalis_rast.gff",
            "annotation_format": "rast",
            "organism_select": "add_organism",
            "organism": "Enterococcus_faecalis",
            "mutation_all": True,
            "ident_min": 0.1,
            "coverage_min": 0.1,
            "plus": True,
            "print_node": True,
            "name": "test_5",
            "add_version_columns": True,
            "threads": 4,
            "output": "/work/amrfinderplus",
        }
    ) == [
        "amrfinder",
        "--threads",
        "4",
        "--database",
        "/db/amrfinderplus/V4.2-2026-05-15.1",
        "--nucleotide",
        "e_faecalis_rast.fna",
        "--protein",
        "e_faecalis_rast.faa",
        "--gff",
        "e_faecalis_rast.gff",
        "--annotation_format",
        "rast",
        "--nucleotide_output",
        "/work/amrfinderplus/amrfinderplus_nucleotide_output.fasta",
        "--protein_output",
        "/work/amrfinderplus/amrfinderplus_protein_output.fasta",
        "--organism",
        "Enterococcus_faecalis",
        "--mutation_all",
        "/work/amrfinderplus/mutation_all_report.tsv",
        "--ident_min",
        "0.1",
        "--coverage_min",
        "0.1",
        "--name",
        "test_5",
        "--plus",
        "--print_node",
        "--output",
        "/work/amrfinderplus/amrfinderplus_report.tsv",
        "&&",
        "PYTHONSAFEPATH=1",
        "python",
        "-u",
        "-c",
        PYTHON_WITHOUT_WORKING_FOLDER + (
            "import sys\n"
            "from pathlib import Path\n"
            "tool_version, database, database_name, *reports = sys.argv[1:]\n"
            "version_file = Path(database) / 'version.txt'\n"
            "database_version = version_file.read_text().strip() if version_file.is_file() else database_name\n"
            "for report in map(Path, reports):\n"
            "    if not report.is_file() or report.stat().st_size == 0:\n"
            "        continue\n"
            "    lines = report.read_text().splitlines()\n"
            "    if not lines:\n"
            "        continue\n"
            "    updated = [lines[0] + '\\tDatabase version\\tTool version']\n"
            "    updated.extend(line + '\\t' + database_version + '\\t' + tool_version for line in lines[1:])\n"
            "    report.write_text('\\n'.join(updated) + '\\n')\n"
        ),
        "4.2.7",
        "/db/amrfinderplus/V4.2-2026-05-15.1",
        "V4.2-2026-05-15.1",
        "/work/amrfinderplus/amrfinderplus_report.tsv",
        "/work/amrfinderplus/mutation_all_report.tsv",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"input_select": "nucl_prot", "organism_select": "add_organism", "mutation_all": True},
        tmp_path,
    ) == [
        tmp_path / "amrfinderplus" / "amrfinderplus_report.tsv",
        tmp_path / "amrfinderplus" / "mutation_all_report.tsv",
        tmp_path / "amrfinderplus" / "amrfinderplus_protein_output.fasta",
        tmp_path / "amrfinderplus" / "amrfinderplus_nucleotide_output.fasta",
    ]


def test_barrnap_exposes_galaxy_metadata_inputs_and_citation_url() -> None:
    node_info = shared_builtin_registry().object_info()["barrnap"]

    assert node_info["display_name"] == "barrnap"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Locate 5S, 16S, and 23S")
    assert node_info["output"] == ["GFF", "FASTA"]
    assert node_info["output_name"] == ["rrna_gff", "rrna_sequences"]
    assert node_info["required_executables"] == ["barrnap"]
    assert node_info["required_conda_packages"] == ["barrnap"]
    assert node_info["documentation_url"] == "https://github.com/tseemann/barrnap"
    assert node_info["citation_dois"] == []
    assert node_info["citation_urls"] == ["https://github.com/tseemann/barrnap"]
    assert "rapid ribosomal RNA prediction" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "rRNA prediction" in node_info["search_aliases"]
    assert node_info["input"]["required"]["fasta_file"][0] == "FASTA"
    assert node_info["input"]["optional"]["kingdom"][1]["options"] == ["bac", "euk", "mito", "arc"]


def test_barrnap_renders_default_gff_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("barrnap")

    assert node_class.render_command(
        {
            "fasta_file": "contigs.fa",
            "kingdom": "bac",
            "output": "/work/barrnap",
        }
    ) == (
        "ln -s contigs.fa /work/barrnap/query.fa && "
        "barrnap --quiet --threads ${GALAXY_SLOTS:-1} --reject 0.5 "
        "--lencutoff 0.8 --evalue 1e-06 --kingdom bac /work/barrnap/query.fa "
        "> /work/barrnap/rrna.gff3"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [tmp_path / "barrnap" / "rrna.gff3"]


def test_barrnap_renders_incseq_and_optional_fasta_output(tmp_path: Path) -> None:
    node_class = _node_class("barrnap")

    assert node_class.render_command(
        {
            "fasta_file": "assembly with spaces.fasta",
            "kingdom": "euk",
            "reject": 0.6,
            "lencutoff": 0.9,
            "evalue": "1e-08",
            "incseq": True,
            "outseq": True,
            "output": "/work/barrnap",
        }
    ) == (
        "ln -s 'assembly with spaces.fasta' /work/barrnap/query.fa && "
        "barrnap --quiet --threads ${GALAXY_SLOTS:-1} --reject 0.6 "
        "--lencutoff 0.9 --evalue 1e-08 --incseq --outseq "
        "/work/barrnap/rrna_sequences.fasta --kingdom euk /work/barrnap/query.fa "
        "> /work/barrnap/rrna.gff3"
    )
    assert node_class.PLAN_OUTPUTS({"outseq": True}, tmp_path) == [
        tmp_path / "barrnap" / "rrna.gff3",
        tmp_path / "barrnap" / "rrna_sequences.fasta",
    ]


def test_barrnap_validates_inputs_and_numeric_thresholds() -> None:
    node_class = _node_class("barrnap")

    assert node_class.VALIDATE_INPUTS({}) == "fasta_file is required"
    assert node_class.VALIDATE_INPUTS({"fasta_file": "contigs.fa", "kingdom": "bad"}) == (
        "kingdom must be one of: bac, euk, mito, arc"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_file": "contigs.fa", "reject": -0.1}) == "reject must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"fasta_file": "contigs.fa", "lencutoff": 1.5}) == (
        "lencutoff must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"fasta_file": "contigs.fa", "evalue": "nope"}) == "evalue must be a number"
    assert node_class.VALIDATE_INPUTS({"fasta_file": "contigs.fa"}) is True


def test_fraggenescan_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["fraggenescan"]

    assert node_info["display_name"] == "FragGeneScan"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Find complete and fragmented genes")
    assert node_info["output"] == ["TSV", "FASTA", "FASTA", "GFF"]
    assert node_info["output_name"] == ["coordinates", "nucleotide_sequences", "protein_sequences", "gff"]
    assert node_info["required_executables"] == ["run_FragGeneScan.pl"]
    assert node_info["required_conda_packages"] == ["fraggenescan"]
    assert node_info["documentation_url"] == "https://sourceforge.net/projects/fraggenescan/"
    assert node_info["citation_dois"] == ["10.1093/nar/gkq747"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/nar/gkq747"]
    assert "FragGeneScan" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "fragmented genes" in node_info["search_aliases"]


def test_fraggenescan_renders_prediction_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("fraggenescan")

    assert node_class.render_command(
        {
            "genome": "short reads.fasta",
            "complete": False,
            "train": "illumina_10",
            "threads": 6,
            "output": "/work/fraggenescan",
        }
    ) == [
        "run_FragGeneScan.pl",
        "-genome",
        "short reads.fasta",
        "-out",
        "/work/fraggenescan/output_file_name",
        "-complete",
        "0",
        "-train",
        "illumina_10",
        "-thread=6",
    ]
    assert node_class.render_command(
        {
            "genome": "complete-genome.fna",
            "complete": True,
            "train": "complete",
            "output": "/work/fraggenescan",
        }
    )[-3:] == ["-train", "complete", "-thread=4"]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "fraggenescan" / "output_file_name.out",
        tmp_path / "fraggenescan" / "output_file_name.ffn",
        tmp_path / "fraggenescan" / "output_file_name.faa",
        tmp_path / "fraggenescan" / "output_file_name.gff",
    ]
    assert node_class.VALIDATE_INPUTS({"genome": ""}) == "input FASTA is required"
    assert node_class.VALIDATE_INPUTS({"genome": "reads.fa", "threads": 0}) == "threads must be >= 1"
    assert node_class.VALIDATE_INPUTS({"genome": "reads.fa", "threads": 1}) is True


def test_prodigal_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["prodigal"]

    assert node_info["display_name"] == "Prodigal Gene Predictor"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Predict protein-coding genes")
    assert node_info["output"] == ["FILE", "FASTA", "FASTA", "TSV"]
    assert node_info["output_name"] == ["coordinates", "protein_translations", "nucleotide_sequences", "start_sites"]
    assert node_info["required_executables"] == ["prodigal"]
    assert node_info["required_conda_packages"] == ["prodigal"]
    assert node_info["documentation_url"] == "https://github.com/hyattpd/Prodigal"
    assert node_info["citation_dois"] == ["10.1186/1471-2105-11-119"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1186/1471-2105-11-119"]
    assert "prokaryotic gene recognition" in node_info["citation_text"].lower()
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "translation initiation sites" in node_info["search_aliases"]


def test_prodigal_renders_gene_prediction_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("prodigal")

    assert node_class.render_command(
        {
            "input_fa": "contigs.fa",
            "input_train": "trained model.trn",
            "out_format": "gff",
            "procedure": "meta",
            "trans_table": "4",
            "closed": True,
            "force_nonsd": True,
            "masked_seq": True,
            "output": "/work/prodigal",
        }
    ) == [
        "prodigal",
        "-i",
        "contigs.fa",
        "-t",
        "trained model.trn",
        "-o",
        "/work/prodigal/output.gff3",
        "-f",
        "gff",
        "-p",
        "meta",
        "-g",
        "4",
        "-a",
        "/work/prodigal/output.faa",
        "-d",
        "/work/prodigal/output.fnn",
        "-s",
        "/work/prodigal/output.start",
        "-c",
        "-n",
        "-m",
    ]
    assert node_class.render_command(
        {
            "input_fa": "input.fna",
            "output": "/work/prodigal",
        }
    ) == [
        "prodigal",
        "-i",
        "input.fna",
        "-o",
        "/work/prodigal/output.gbk",
        "-f",
        "gbk",
        "-p",
        "single",
        "-g",
        "11",
        "-a",
        "/work/prodigal/output.faa",
        "-d",
        "/work/prodigal/output.fnn",
        "-s",
        "/work/prodigal/output.start",
    ]
    assert node_class.PLAN_OUTPUTS({"out_format": "gff"}, tmp_path) == [
        tmp_path / "prodigal" / "output.gff3",
        tmp_path / "prodigal" / "output.faa",
        tmp_path / "prodigal" / "output.fnn",
        tmp_path / "prodigal" / "output.start",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path)[0] == tmp_path / "prodigal" / "output.gbk"
    assert node_class.VALIDATE_INPUTS({"input_fa": ""}) == "input FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_fa": "contigs.fa", "out_format": "bad"}) == (
        "out_format must be one of: gbk, gff, sco"
    )
    assert node_class.VALIDATE_INPUTS({"input_fa": "contigs.fa", "trans_table": "26"}) == (
        "trans_table must be an integer from 1 to 25"
    )
    assert node_class.VALIDATE_INPUTS({"input_fa": "contigs.fa", "procedure": "single", "trans_table": "11"}) is True


def test_gamma_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["gamma"]

    assert node_info["display_name"] == "GAMMA"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Find and annotate gene matches")
    assert node_info["output"] == ["TSV", "GFF", "FASTA"]
    assert node_info["output_name"] == ["gamma_out", "gamma_gff", "gamma_fasta"]
    assert node_info["required_executables"] == ["GAMMA.py"]
    assert node_info["required_conda_packages"] == ["gamma"]
    assert node_info["documentation_url"] == "https://github.com/rastanton/GAMMA"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btab607"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btab607"]
    assert "rapid identification, classification and annotation" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "Gene Allele Mutation Microbial Assessment" in node_info["search_aliases"]


def test_gamma_renders_gene_match_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("gamma")

    assert node_class.render_command(
        {
            "input_fasta": "assembly contigs.fa",
            "input_db": "resfinder genes.fasta",
            "all": True,
            "identity": 95,
            "extended": True,
            "fasta": True,
            "gff": True,
            "headless": True,
            "output": "/work/gamma",
        }
    ) == (
        "GAMMA.py 'assembly contigs.fa' 'resfinder genes.fasta' /work/gamma/gamma_out "
        "-a -i 95 -e -f -g -l"
    )
    assert node_class.render_command(
        {
            "input_fasta": "assembly.fa",
            "input_db": "genes.fa",
            "output": "/work/gamma",
        }
    ) == "GAMMA.py assembly.fa genes.fa /work/gamma/gamma_out -i 90"
    assert node_class.PLAN_OUTPUTS({"gff": True, "fasta": True}, tmp_path) == [
        tmp_path / "gamma" / "gamma_out.gamma",
        tmp_path / "gamma" / "gamma_out.gff",
        tmp_path / "gamma" / "gamma_out.fasta",
    ]
    assert node_class.PLAN_OUTPUTS({"gff": False, "fasta": False}, tmp_path) == [
        tmp_path / "gamma" / "gamma_out.gamma",
    ]
    assert node_class.VALIDATE_INPUTS({"input_fasta": "", "input_db": "genes.fa"}) == "input FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": ""}) == "gene database FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": "genes.fa", "identity": -1}) == (
        "identity must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": "genes.fa", "identity": 101}) == (
        "identity must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": "genes.fa", "identity": 90}) is True


def test_gamma_s_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["gamma_s"]

    assert node_info["display_name"] == "GAMMA-S"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Find gene matches")
    assert node_info["output"] == ["TSV"]
    assert node_info["output_name"] == ["gamma_s_out"]
    assert node_info["required_executables"] == ["GAMMA-S.py"]
    assert node_info["required_conda_packages"] == ["gamma"]
    assert node_info["documentation_url"] == "https://github.com/rastanton/GAMMA"
    assert node_info["citation_dois"] == ["10.1093/bioinformatics/btab607"]
    assert node_info["citation_urls"] == ["https://doi.org/10.1093/bioinformatics/btab607"]
    assert "rapid identification, classification and annotation" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "GAMMA-S" in node_info["search_aliases"]


def test_gamma_s_renders_sequence_match_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("gamma_s")

    assert node_class.render_command(
        {
            "input_fasta": "query proteins.fa",
            "input_db": "db proteins.fa",
            "all": True,
            "identity": 85,
            "extended": True,
            "protein": True,
            "minimum": 40,
            "output": "/work/gamma_s",
        }
    ) == (
        "GAMMA-S.py 'query proteins.fa' 'db proteins.fa' /work/gamma_s/gamma-s_out "
        "-a -i 85 -e -p -m 40"
    )
    assert node_class.render_command(
        {
            "input_fasta": "assembly.fa",
            "input_db": "genes.fa",
            "output": "/work/gamma_s",
        }
    ) == "GAMMA-S.py assembly.fa genes.fa /work/gamma_s/gamma-s_out -i 90 -m 20"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "gamma_s" / "gamma-s_out.gamma",
    ]
    assert node_class.VALIDATE_INPUTS({"input_fasta": "", "input_db": "genes.fa"}) == "input FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": ""}) == "gene database FASTA is required"
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": "genes.fa", "identity": -1}) == (
        "identity must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": "genes.fa", "minimum": 101}) == (
        "minimum must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"input_fasta": "assembly.fa", "input_db": "genes.fa", "identity": 90, "minimum": 20}) is True


def test_abritamr_exposes_galaxy_metadata_and_citation() -> None:
    node_info = shared_builtin_registry().object_info()["abritamr"]

    assert node_info["display_name"] == "abriTAMR"
    assert node_info["category"] == "annotation"
    assert node_info["description"].startswith("Detect and collate antimicrobial resistance")
    assert node_info["output"] == ["TSV", "TSV", "TSV", "TSV", "STATS_FILE"]
    assert node_info["output_name"] == [
        "abriTAMR_output",
        "matches_summary",
        "partials_summary",
        "virulence_summary",
        "log",
    ]
    assert node_info["required_executables"] == ["abritamr"]
    assert node_info["required_conda_packages"] == ["abritamr"]
    assert node_info["documentation_url"] == "https://github.com/MDU-PHL/abritamr"
    assert node_info["citation_dois"] == ["10.5281/zenodo.7370627"]
    assert node_info["citation_urls"] == ["https://doi.org/10.5281/zenodo.7370627"]
    assert "MDU-PHL/abritamr" in node_info["citation_text"]
    assert "BioNodulo builtin" in node_info["search_aliases"]
    assert "AMR gene detection" in node_info["search_aliases"]


def test_abritamr_renders_manifest_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("abritamr")

    assert node_class.render_command(
        {
            "contig": ["sample A.fasta", "sample_B.fasta"],
            "contig_labels": ["sample A", "sample_B"],
            "species": "Salmonella",
            "identity": 0.9,
            "jobs": 6,
            "output": "/work/abritamr",
        }
    ) == (
        "printf '%s\\t%s\\n' 'sample A' 'sample A.fasta' sample_B sample_B.fasta > /work/abritamr/input.tsv && "
        "abritamr run --contigs /work/abritamr/input.tsv --species Salmonella --identity 0.9 "
        "--jobs ${GALAXY_SLOTS:-6}"
    )
    assert node_class.render_command(
        {
            "contig": "sample.fasta",
            "output": "/work/abritamr",
        }
    ) == (
        "printf '%s\\t%s\\n' sample.fasta sample.fasta > /work/abritamr/input.tsv && "
        "abritamr run --contigs /work/abritamr/input.tsv --jobs ${GALAXY_SLOTS:-4}"
    )
    assert node_class.PLAN_OUTPUTS({"log_file": True}, tmp_path) == [
        tmp_path / "abritamr" / "abritamr.txt",
        tmp_path / "abritamr" / "summary_matches.txt",
        tmp_path / "abritamr" / "summary_partials.txt",
        tmp_path / "abritamr" / "summary_virulence.txt",
        tmp_path / "abritamr" / "abritamr.log",
    ]
    assert node_class.PLAN_OUTPUTS({"log_file": False}, tmp_path) == [
        tmp_path / "abritamr" / "abritamr.txt",
        tmp_path / "abritamr" / "summary_matches.txt",
        tmp_path / "abritamr" / "summary_partials.txt",
        tmp_path / "abritamr" / "summary_virulence.txt",
    ]
    # abriTAMR writes its summaries, the combined table and abritamr.log into the folder it runs in, which
    # is the folder PLAN_OUTPUTS names; 'run' has no output-folder option in batch mode.
    assert node_class.RUN_IN_NODE_OUTPUT_DIR is True
    assert node_class.VALIDATE_INPUTS({"contig": []}) == "at least one contig FASTA is required"
    assert node_class.VALIDATE_INPUTS({"contig": ["sample.fa"], "identity": -0.1}) == "identity must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"contig": ["sample.fa"], "jobs": 0}) == "jobs must be >= 1"
    assert node_class.VALIDATE_INPUTS({"contig": ["sample.fa"], "identity": 0.9, "jobs": 1}) is True
    assert node_class.VALIDATE_INPUTS(
        {"contig": ["a/s.fa", "b/s.fa"], "contig_labels": ["s", "s"], "identity": 0.9}
    ) == (
        "contig_labels repeats 's': abriTAMR writes one folder per label, so rows that share one "
        "report the same isolate"
    )
    assert node_class.VALIDATE_INPUTS({"contig": ["a/s.fa", "b/s.fa"], "contig_labels": ["s"], "identity": 0.9}) == (
        "contig_labels holds 1 label(s) for 2 contig file(s): give one label per file or none at all"
    )
    # Two inputs with one file name get one row each, because each label becomes a folder of its own.
    assert node_class.render_command({"contig": ["a/s.fa", "b/s.fa"], "output": "/work/abritamr"}).startswith(
        "printf '%s\\t%s\\n' s.fa a/s.fa s.fa-2 b/s.fa > /work/abritamr/input.tsv && "
    )


def test_evidencemodeler_renders_gene_structure_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("evidencemodeler")
    info = shared_builtin_registry().object_info()["evidencemodeler"]

    assert info["output"] == ["GFF3", "FASTA"]
    assert info["output_name"] == ["evm_gff", "evm_pep"]
    assert info["input"]["required"]["input_genome"][0] == "FASTA"
    assert "10.1186/gb-2008-9-1-r7" in info["citation_dois"]
    assert "10.1080/21501203.2011.606851" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_genome": "genome.fasta",
            "input_predictions": "gene_predictions.gff3",
            "input_weights": "weights.txt",
            "input_proteins": "protein_alignments.gff3",
            "input_transcript": "transcript_alignments.gff3",
            "input_repeat": "repeats.gff3",
            "input_terminalexon": "terminal_exons.gff3",
            "segmentsize": 120000,
            "overlapsize": 15000,
            "stop_codon": ["TAA", "TGA"],
            "min_intron_length": 25,
            "search_long_introns": 1,
            "re_search_intergenic": 1,
            "terminal_intergenic_re_search": 0,
            "output": "/work/evidencemodeler",
        }
    ) == (
        "ln -s genome.fasta input_genome.fasta && ln -s gene_predictions.gff3 input_predictions.gff && "
        "ln -s weights.txt input_weights.txt && ln -s protein_alignments.gff3 input_proteins.gff && "
        "ln -s transcript_alignments.gff3 input_transcript.gff && EVidenceModeler --sample_id galaxy "
        "--genome ./input_genome.fasta --gene_predictions ./input_predictions.gff --weights ./input_weights.txt "
        "--protein_alignments ./input_proteins.gff --segmentSize 120000 --overlapSize 15000 "
        "--transcript_alignments ./input_transcript.gff --repeats repeats.gff3 --terminalExons terminal_exons.gff3 "
        "--stop_codons TAA,TGA --min_intron_length 25 --search_long_introns 1 --re_search_intergenic 1 "
        "--terminal_intergenic_re_search 0 && cp galaxy.EVM.gff3 /work/evidencemodeler/galaxy.EVM.gff3 "
        "&& cp galaxy.EVM.pep /work/evidencemodeler/galaxy.EVM.pep"
    )
    assert node_class.render_command(
        {
            "input_genome": "genome.fasta",
            "input_predictions": "gene_predictions.gff3",
            "input_weights": "weights.txt",
            "input_proteins": "protein_alignments.gff3",
            "output": "/work/evidencemodeler",
        }
    ) == (
        "ln -s genome.fasta input_genome.fasta && ln -s gene_predictions.gff3 input_predictions.gff && "
        "ln -s weights.txt input_weights.txt && ln -s protein_alignments.gff3 input_proteins.gff && "
        "EVidenceModeler --sample_id galaxy --genome ./input_genome.fasta --gene_predictions ./input_predictions.gff "
        "--weights ./input_weights.txt --protein_alignments ./input_proteins.gff --segmentSize 100000 --overlapSize 10000 "
        "--stop_codons TAA,TGA,TAG --min_intron_length 20 --search_long_introns 0 --re_search_intergenic 0 "
        "--terminal_intergenic_re_search 10000 && cp galaxy.EVM.gff3 /work/evidencemodeler/galaxy.EVM.gff3 "
        "&& cp galaxy.EVM.pep /work/evidencemodeler/galaxy.EVM.pep"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "evidencemodeler" / "galaxy.EVM.gff3",
        tmp_path / "evidencemodeler" / "galaxy.EVM.pep",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input_genome is required"
    assert node_class.VALIDATE_INPUTS({"input_genome": "genome.fasta"}) == "input_predictions is required"
    assert node_class.VALIDATE_INPUTS(
        {"input_genome": "genome.fasta", "input_predictions": "pred.gff3", "input_weights": "weights.txt"}
    ) == "input_proteins is required"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_genome": "genome.fasta",
            "input_predictions": "pred.gff3",
            "input_weights": "weights.txt",
            "input_proteins": "protein.gff3",
            "segmentsize": 0,
        }
    ) == "segmentsize must be >= 1"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_genome": "genome.fasta",
            "input_predictions": "pred.gff3",
            "input_weights": "weights.txt",
            "input_proteins": "protein.gff3",
            "stop_codon": ["TAA", "BAD"],
        }
    ) == "stop_codon values must be one or more of: TAA, TGA, TAG"
    assert node_class.VALIDATE_INPUTS(
        {
            "input_genome": "genome.fasta",
            "input_predictions": "pred.gff3",
            "input_weights": "weights.txt",
            "input_proteins": "protein.gff3",
        }
    ) is True


def test_fargene_renders_arg_prediction_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("fargene")
    info = shared_builtin_registry().object_info()["fargene"]

    assert info["output"] == ["TXT", "TGZ", "TXT", "DIRECTORY", "DIRECTORY"]
    assert info["output_name"] == ["summary", "retrieved_fragments", "fargene_log", "hmmsearchresults", "predicted_genes"]
    assert info["input"]["required"]["input_type"][1]["options"] == ["paired", "collection", "sequence"]
    assert info["input"]["required"]["models"][1]["options"] == [
        "class_a", "class_b_1_2", "class_b_3", "class_c", "class_d_1", "class_d_2", "qnr",
        "b1", "tet_efflux", "tet_rpg", "tet_enzyme",
    ]
    assert "10.1186/s40168-019-0670-1" in info["citation_dois"]
    assert node_class.render_command(
        {
            "input_type": "paired",
            "R1": "reads R1.fastq.gz",
            "R2": "reads R2.fastq.gz",
            "R1_identifier": "reads R1",
            "R2_identifier": "reads R2",
            "models": "class_b_1_2",
            "meta_score": 0.4,
            "score": 12,
            "protein": True,
            "min_orf_length": 120,
            "retrieve_whole": True,
            "no_quality_filtering": True,
            "threads": 8,
            "output": "/work/fargene",
        }
    ) == (
        "mkdir -p /work/fargene && gzip -dc 'reads R1.fastq.gz' > reads_R1.fastq && "
        "gzip -dc 'reads R2.fastq.gz' > reads_R2.fastq && "
        "fargene --infiles reads_R1.fastq reads_R2.fastq --meta --hmm-model class_b_1_2 "
        "--output fargene_output --tmp-dir tmp -p ${GALAXY_SLOTS:-8} --meta-score 0.4 --score 12 --protein "
        "--min-orf-length 120 --retrieve-whole --no-quality-filtering && tar -czf retrievedFragments.tar.gz "
        "fargene_output/retrievedFragments 2>&1 && cp fargene_output/results_summary.txt /work/fargene/results_summary.txt && "
        "cp retrievedFragments.tar.gz /work/fargene/retrievedFragments.tar.gz && cp fargene_analysis.log /work/fargene/fargene_analysis.log && "
        "cp -r fargene_output/hmmsearchresults/. /work/fargene/hmmsearchresults && cp -r fargene_output/predictedGenes/. /work/fargene/predictedGenes"
    )
    assert node_class.render_command(
        {
            "input_type": "collection",
            "input_collection": [
                {"forward": "pair1_R1.fastq", "reverse": "pair1_R2.fastq", "identifier": "Pair 1"},
                {"forward": "pair2_R1.fastq", "reverse": "pair2_R2.fastq", "identifier": "Pair 2"},
            ],
            "models": "qnr",
            "output": "/work/fargene",
        }
    ).startswith(
        "mkdir -p /work/fargene && ln -fs pair1_R1.fastq Pair_1_1.fastq && ln -fs pair1_R2.fastq Pair_1_2.fastq && "
        "ln -fs pair2_R1.fastq Pair_2_1.fastq && ln -fs pair2_R2.fastq Pair_2_2.fastq && "
        "fargene --infiles Pair_1_1.fastq Pair_1_2.fastq Pair_2_1.fastq Pair_2_2.fastq --meta --hmm-model qnr"
    )
    assert node_class.render_command(
        {
            "input_type": "sequence",
            "input_sequence": ["klebsiella plasmid.fasta", "contigs.fa"],
            "sequence_identifiers": ["klebsiella plasmid", "contigs.fa"],
            "models": "class_a",
            "no_orf_predict": True,
            "orf_finder": True,
            "store_peptides": True,
            "output": "/work/fargene",
        }
    ) == (
        "mkdir -p /work/fargene && ln -fs 'klebsiella plasmid.fasta' klebsiella_plasmid.fasta && "
        "ln -fs contigs.fa contigs.fa.fasta && fargene --infiles klebsiella_plasmid.fasta contigs.fa.fasta "
        "--hmm-model class_a --output fargene_output "
        "--tmp-dir tmp -p ${GALAXY_SLOTS:-4} --no-orf-predict --orf-finder --store-peptides 2>&1 && "
        "cp fargene_output/results_summary.txt /work/fargene/results_summary.txt && "
        "cp fargene_analysis.log /work/fargene/fargene_analysis.log && "
        "cp -r fargene_output/hmmsearchresults/. /work/fargene/hmmsearchresults && "
        "cp -r fargene_output/predictedGenes/. /work/fargene/predictedGenes"
    )
    assert node_class.PLAN_OUTPUTS({"input_type": "paired"}, tmp_path) == [
        tmp_path / "fargene" / "results_summary.txt",
        tmp_path / "fargene" / "retrievedFragments.tar.gz",
        tmp_path / "fargene" / "fargene_analysis.log",
        tmp_path / "fargene" / "hmmsearchresults",
        tmp_path / "fargene" / "predictedGenes",
    ]
    assert node_class.PLAN_OUTPUTS({"input_type": "sequence"}, tmp_path) == [
        tmp_path / "fargene" / "results_summary.txt",
        tmp_path / "fargene" / "fargene_analysis.log",
        tmp_path / "fargene" / "hmmsearchresults",
        tmp_path / "fargene" / "predictedGenes",
    ]
    assert not (tmp_path / "fargene" / "hmmsearchresults").exists()
    assert not (tmp_path / "fargene" / "predictedGenes").exists()
    assert node_class.VALIDATE_INPUTS({}) == "input_type must be one of: paired, collection, sequence"
    assert node_class.VALIDATE_INPUTS({"input_type": "paired", "R1": "r1.fastq"}) == "R1 and R2 are required for paired input"
    assert node_class.VALIDATE_INPUTS({"input_type": "collection"}) == "input_collection is required for collection input"
    assert node_class.VALIDATE_INPUTS({"input_type": "sequence"}) == "input_sequence is required for sequence input"
    assert node_class.VALIDATE_INPUTS({"input_type": "sequence", "input_sequence": ["a.fa"], "models": "bad"}) == (
        "models must be one of: class_a, class_b_1_2, class_b_3, class_c, class_d_1, class_d_2, qnr, "
        "b1, tet_efflux, tet_rpg, tet_enzyme"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "sequence", "input_sequence": ["a.fa"], "models": "class_a", "score": -1}) == (
        "score must be >= 0"
    )
    assert node_class.VALIDATE_INPUTS({"input_type": "sequence", "input_sequence": ["a.fa"], "models": "class_a"}) is True


def test_bcftools_annotate_renders_tabular_annotation_command_and_output(tmp_path: Path) -> None:
    node_class = _node_class("bcftools_annotate")

    assert node_class.render_command(
        {
            "input_file": "calls.vcf",
            "annotation_format": "tab",
            "annotations": "regions.bed",
            "columns": "CHROM,FROM,TO,INFO/GENE",
            "header_file": "gene_header.hdr",
            "set_id": "+%CHROM\\_%POS\\_%REF\\_%FIRST_ALT",
            "mark_sites": "+HAS_GENE",
            "min_overlap": "0.5:0.5",
            "rename_chrs": "chr_map.tsv",
            "remove": "INFO/OLD",
            "rename_annots": "rename_annots.tsv",
            "collapse": "snps",
            "regions": "chr1:1-1000",
            "regions_overlap": "1",
            "samples": "S1,S2",
            "include": "QUAL>30",
            "output_type": "v",
            "threads": 8,
            "output": "/work/bcftools_annotate",
        }
    ) == [
        "bgzip",
        "-c",
        "regions.bed",
        ">",
        "/work/bcftools_annotate/annotations.bed.gz",
        "&&",
        "tabix",
        "-s",
        "1",
        "-b",
        "2",
        "-e",
        "3",
        "/work/bcftools_annotate/annotations.bed.gz",
        "&&",
        "bcftools",
        "annotate",
        "--columns",
        "CHROM,FROM,TO,INFO/GENE",
        "--annotations",
        "/work/bcftools_annotate/annotations.bed.gz",
        "--header-lines",
        "gene_header.hdr",
        "--set-id",
        "+%CHROM\\_%POS\\_%REF\\_%FIRST_ALT",
        "--mark-sites",
        "+HAS_GENE",
        "--min-overlap",
        "0.5:0.5",
        "--rename-chrs",
        "chr_map.tsv",
        "--remove",
        "INFO/OLD",
        "--rename-annots",
        "rename_annots.tsv",
        "--collapse",
        "snps",
        "--regions",
        "chr1:1-1000",
        "--regions-overlap",
        "1",
        "--samples",
        "S1,S2",
        "--include",
        "QUAL>30",
        "--output-type",
        "v",
        "--threads",
        "8",
        "calls.vcf",
        ">",
        "/work/bcftools_annotate/annotated.vcf",
    ]

    assert node_class.PLAN_OUTPUTS({"output_type": "v"}, tmp_path) == [
        tmp_path / "bcftools_annotate" / "annotated.vcf",
    ]


def test_bcftools_annotate_renders_vcf_annotation_and_removal_modes(tmp_path: Path) -> None:
    node_class = _node_class("bcftools_annotate")

    from bionodulo.nodes.command_node import _shell_join

    header_inputs = {
        "input_file": "calls.bcf",
        "annotation_format": "vcf",
        "annotations": "annots.vcf",
        "columns": "ID,QUAL,FILTER,INFO,FMT",
        "header_lines": '##INFO=<ID=SCORE,Number=1,Type=Float,Description="Score">',
        "output_type": "b",
        "output": "/work/bcftools_annotate",
    }
    assert _shell_join(node_class.render_command(header_inputs)) == (
        "bgzip -c annots.vcf > /work/bcftools_annotate/annotations.vcf.gz && "
        "bcftools index /work/bcftools_annotate/annotations.vcf.gz && "
        "bcftools annotate --columns ID,QUAL,FILTER,INFO,FMT --annotations "
        "/work/bcftools_annotate/annotations.vcf.gz --header-lines "
        "/work/bcftools_annotate/annotation.hdr --output-type b calls.bcf > "
        "/work/bcftools_annotate/annotated.bcf"
    )
    # The inline header text is written by PREPARE_EXECUTION, not by the shell.
    node_class.PREPARE_EXECUTION({**header_inputs, "output": str(tmp_path)}, [])
    assert (tmp_path / "annotation.hdr").read_text(encoding="utf-8") == (
        "##INFO=<ID=SCORE,Number=1,Type=Float,Description=\"Score\">\n"
    )

    assert node_class.render_command(
        {
            "input_file": "calls.vcf.gz",
            "annotation_format": "none",
            "remove": "FORMAT",
            "output": "/work/bcftools_annotate",
        }
    ) == [
        "bcftools",
        "annotate",
        "--remove",
        "FORMAT",
        "--output-type",
        "z",
        "calls.vcf.gz",
        ">",
        "/work/bcftools_annotate/annotated.vcf.gz",
    ]

    assert node_class.PLAN_OUTPUTS({"output_type": "b"}, tmp_path) == [
        tmp_path / "bcftools_annotate" / "annotated.bcf",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "bcftools_annotate" / "annotated.vcf.gz",
    ]
    assert node_class.VALIDATE_INPUTS({"input_file": ""}) == "input_file is required"
    assert node_class.VALIDATE_INPUTS({"input_file": "calls.vcf", "annotation_format": "tab"}) == (
        "annotations is required when annotation_format is tab"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "calls.vcf", "annotation_format": "tab", "annotations": "annots.tsv"}
    ) == "columns is required when annotation_format is tab"
    assert node_class.VALIDATE_INPUTS(
        {"input_file": "calls.vcf", "annotation_format": "none", "output_type": "bad"}
    ) == "output_type must be one of: b, u, z, v"
    assert node_class.VALIDATE_INPUTS({"input_file": "calls.vcf", "annotation_format": "bad"}) == (
        "annotation_format must be empty or one of: none, vcf, tab"
    )
    assert (
        node_class.VALIDATE_INPUTS(
            {
                "input_file": "calls.vcf",
                "annotation_format": "tab",
                "annotations": "annots.tsv",
                "columns": "CHROM,POS,INFO/TAG",
            }
        )
        is True
    )


def test_brew3r_r_exposes_galaxy_metadata_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["brew3r_r"]

    assert info["display_name"] == "BREW3R.r"
    assert info["category"] == "annotation"
    assert info["description"] == "Extend GTF annotations at 3' ends with another GTF while preventing new gene overlaps."
    assert info["output"] == ["GTF", "TSV"]
    assert info["output_name"] == ["output", "output_table"]
    assert info["required_executables"] == ["Rscript"]
    assert info["required_conda_packages"] == ["bioconductor-brew3r.r", "bioconductor-rtracklayer", "r-getopt"]
    assert info["documentation_url"] == "https://github.com/lldelisle/BREW3R.r"
    assert info["citation_dois"] == []
    assert info["citation_urls"] == ["https://github.com/lldelisle/BREW3R.r"]
    assert "BREW3R.r" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "extend GTF" in info["search_aliases"]
    assert info["version"] == "1.0.2+galaxy1"
    assert info["input"]["required"]["gtf_to_extend"][0] == "GTF"
    assert info["input"]["required"]["gtf_to_overlap"][0] == "GTF"
    assert info["input"]["optional"]["sup_output"][1]["default"] is False
    assert info["input"]["optional"]["no_add"][0] == "BOOLEAN"
    assert info["input"]["optional"]["exclude_pattern"][1]["default"] == ""
    assert info["input"]["optional"]["filter_unstranded"][0] == "BOOLEAN"
    assert info["input"]["optional"]["script_path"][1]["default"] == ""


def test_brew3r_r_renders_default_and_optional_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("brew3r_r")

    assert node_class.render_command(
        {
            "gtf_to_extend": "public annotation.gtf",
            "gtf_to_overlap": "stringtie assembly.gtf",
            "script_path": "/tools/brew3r_r/brew3r.r_script.R",
            "output": "/work/brew3r_r",
        }
    ) == (
        "Rscript /tools/brew3r_r/brew3r.r_script.R --gtf_to_extend 'public annotation.gtf' "
        "--gtf_to_overlap 'stringtie assembly.gtf' -o /work/brew3r_r/output.gtf"
    )

    command = node_class.render_command(
        {
            "gtf_to_extend": "input.gtf",
            "gtf_to_overlap": "second input.gtf",
            "sup_output": True,
            "no_add": True,
            "exclude_pattern": "^Gm$",
            "filter_unstranded": True,
            "output": "/work/brew3r_r",
        }
    )
    assert "brew3r.r_script.R" in command
    assert command.endswith(
        "--gtf_to_extend input.gtf --gtf_to_overlap 'second input.gtf' "
        "--sup_output /work/brew3r_r/output_table.tsv --no_add --exclude_pattern '^Gm$' "
        "--filter_unstranded -o /work/brew3r_r/output.gtf"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "brew3r_r" / "output.gtf",
    ]
    assert node_class.PLAN_OUTPUTS({"sup_output": True}, tmp_path) == [
        tmp_path / "brew3r_r" / "output.gtf",
        tmp_path / "brew3r_r" / "output_table.tsv",
    ]


def test_brew3r_r_validates_required_inputs_and_flags() -> None:
    node_class = _node_class("brew3r_r")

    assert node_class.VALIDATE_INPUTS({}) == "gtf_to_extend is required"
    assert node_class.VALIDATE_INPUTS({"gtf_to_extend": "input.gtf"}) == "gtf_to_overlap is required"
    assert node_class.VALIDATE_INPUTS(
        {"gtf_to_extend": "input.gtf", "gtf_to_overlap": "overlap.gtf", "exclude_pattern": "bad'pattern"}
    ) == "exclude_pattern must not contain quotes"
    assert node_class.VALIDATE_INPUTS(
        {"gtf_to_extend": "input.gtf", "gtf_to_overlap": "overlap.gtf", "sup_output": "yes"}
    ) == "sup_output must be a boolean"
    assert node_class.VALIDATE_INPUTS({"gtf_to_extend": "input.gtf", "gtf_to_overlap": "overlap.gtf"}) is True


def test_gffread_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["gffread"]

    assert info["display_name"] == "gffread"
    assert info["category"] == "annotation"
    assert info["description"] == "Filter, convert, cluster, and extract sequences from GFF3, GTF, or BED annotations."
    assert info["output"] == ["GFF3", "GTF", "BED", "FASTA", "FASTA", "FASTA", "TXT"]
    assert info["output_name"] == [
        "output_gff",
        "output_gtf",
        "output_bed",
        "output_exons",
        "output_cds",
        "output_pep",
        "output_dupinfo",
    ]
    assert info["required_executables"] == ["gffread"]
    assert info["required_conda_packages"] == ["gffread"]
    assert info["documentation_url"] == "https://github.com/gpertea/gffread"
    assert info["citation_dois"] == ["10.12688/f1000research.23297.2"]
    assert info["citation_urls"] == ["https://doi.org/10.12688/f1000research.23297.2"]
    assert "GFF Utilities: GffRead and GffCompare" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "GTF to GFF3" in info["search_aliases"]
    assert info["input"]["required"]["input"][0] == "GFF_GTF"
    assert info["input"]["optional"]["gff_fmt"][1]["options"] == ["none", "gff", "gtf", "bed"]
    assert info["input"]["optional"]["filtering"][1]["multiple"] is True
    assert info["input"]["optional"]["reference_genome_source"][1]["options"] == ["none", "cached", "history"]
    assert info["input"]["optional"]["fa_outputs"][1]["multiple"] is True
    assert info["input"]["optional"]["merge_sel"][1]["options"] == ["none", "merge", "cluster"]
    assert info["input"]["optional"]["merge_options"][1]["multiple"] is True
    assert info["input"]["optional"]["full_gff_attribute_preservation"][0] == "BOOLEAN"
    assert info["input"]["optional"]["decode_url"][0] == "BOOLEAN"
    assert info["input"]["optional"]["expose"][0] == "BOOLEAN"


def test_gffread_renders_conversion_filtering_fasta_and_merge_outputs(tmp_path: Path) -> None:
    node_class = _node_class("gffread")

    assert node_class.render_command({"input": "genes.gtf", "gff_fmt": "gff", "output": "/work/gffread"}) == (
        "gffread genes.gtf -o /work/gffread/output.gff"
    )
    assert node_class.render_command(
        {
            "input": "annotations with spaces.gtf",
            "gff_fmt": "gtf",
            "filtering": ["-C", "-O"],
            "region_filter": "filter",
            "range": "chr1:1000..2000",
            "discard_partial": True,
            "maxintron": 50000,
            "chr_replace": "chr map.tsv",
            "tname": "track1",
            "full_gff_attribute_preservation": True,
            "decode_url": True,
            "expose": True,
            "output": "/work/gffread",
        }
    ) == (
        "gffread 'annotations with spaces.gtf' -C -O -i 50000 -r chr1:1000..2000 -R "
        "-m 'chr map.tsv' -F -D -E -t track1 -T -o /work/gffread/output.gtf"
    )
    assert node_class.render_command(
        {
            "input": "features.bed",
            "gff_fmt": "bed",
            "input_format": "bed",
            "reference_genome_source": "history",
            "genome_fasta": "genome.fa",
            "ref_filtering": ["-V", "-H"],
            "fa_outputs": ["exons", "cds", "pep", "project_coords", "stop_star"],
            "merge_sel": "merge",
            "merge_options": ["force_exons", "merge_close_exons", "collapse_contained", "relaxed_containment", "dupinfo"],
            "output": "/work/gffread",
        }
    ) == (
        "ln -s genome.fa /work/gffread/genomeref.fa && gffread features.bed --in-bed "
        "-g /work/gffread/genomeref.fa -V -H --merge --force-exons -Z -K -Q "
        "-d /work/gffread/dupinfo.txt -w /work/gffread/exons.fa "
        "-x /work/gffread/cds.fa -y /work/gffread/pep.fa -W -S --bed -o /work/gffread/output.bed"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "gffread" / "output.gff",
    ]
    assert node_class.PLAN_OUTPUTS({"gff_fmt": "gtf"}, tmp_path) == [
        tmp_path / "gffread" / "output.gtf",
    ]
    assert node_class.PLAN_OUTPUTS(
        {
            "gff_fmt": "bed",
            "reference_genome_source": "history",
            "fa_outputs": ["exons", "cds", "pep"],
            "merge_sel": "merge",
            "merge_options": ["dupinfo"],
        },
        tmp_path,
    ) == [
        tmp_path / "gffread" / "output.bed",
        tmp_path / "gffread" / "exons.fa",
        tmp_path / "gffread" / "cds.fa",
        tmp_path / "gffread" / "pep.fa",
        tmp_path / "gffread" / "dupinfo.txt",
    ]


def test_gffread_validates_required_inputs_modes_ranges_and_reference_outputs() -> None:
    node_class = _node_class("gffread")

    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "gff_fmt": "bad"}) == (
        "gff_fmt must be one of: none, gff, gtf, bed"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "filtering": ["-C", "--bad"]}) == (
        "filtering values must be one of: -U, -C, -G, -O, --no-pseudo"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "region_filter": "filter"}) == (
        "range is required when region_filter is filter"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "region_filter": "filter", "range": "chr1:100-200"}) == (
        "range must use gffread coordinate syntax like chr1:100..200"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "maxintron": -1}) == (
        "maxintron must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "reference_genome_source": "history"}) == (
        "genome_fasta is required when reference_genome_source is history"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "fa_outputs": ["exons"]}) == (
        "reference_genome_source cannot be none when FASTA outputs are requested"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "merge_sel": "merge", "merge_options": ["bad"]}) == (
        "merge_options values must be one of: force_exons, merge_close_exons, collapse_contained, relaxed_containment, dupinfo"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf", "gff_fmt": "gff", "tname": "track name"}) is True
    assert node_class.VALIDATE_INPUTS({"input": "genes.gtf"}) is True
    assert node_class.VALIDATE_INPUTS(
        {"input": "genes.gtf", "reference_genome_source": "history", "genome_fasta": "genome.fa", "fa_outputs": ["pep"]}
    ) is True


def test_gffcompare_exposes_galaxy_metadata_inputs_outputs_and_citations() -> None:
    info = shared_builtin_registry().object_info()["gffcompare"]

    assert info["display_name"] == "GffCompare"
    assert info["category"] == "annotation"
    assert info["description"] == "Compare, classify, merge, and track GFF/GTF transcript annotations."
    assert info["output"] == ["GTF", "GTF", "TXT", "TSV", "TSV", "TSV", "TSV"]
    assert info["output_name"] == [
        "transcripts_annotated",
        "transcripts_combined",
        "transcripts_stats",
        "transcripts_loci",
        "transcripts_tracking",
        "tmap_output",
        "refmap_output",
    ]
    assert info["required_executables"] == ["gffcompare", "samtools"]
    assert info["required_conda_packages"] == ["gffcompare", "samtools"]
    assert info["documentation_url"] == "https://github.com/gpertea/gffcompare"
    assert info["citation_dois"] == ["10.12688/f1000research.23297.2"]
    assert info["citation_urls"] == ["https://doi.org/10.12688/f1000research.23297.2"]
    assert "GFF Utilities: GffRead and GffCompare" in info["citation_text"]
    assert "BioNodulo builtin" in info["search_aliases"]
    assert "transcript tracking" in info["search_aliases"]
    assert info["input"]["required"]["gffinputs"][0] == "GFF_GTF"
    assert info["input"]["required"]["gffinputs"][1]["multiple"] is True
    assert info["input"]["optional"]["annotation_selector"][1]["options"] == ["no", "yes"]
    assert info["input"]["optional"]["ref_source"][1]["options"] == ["history", "cached"]
    assert info["input"]["optional"]["seq_selector"][1]["options"] == ["no", "yes"]
    assert info["input"]["optional"]["seq_source"][1]["options"] == ["history", "cached"]
    assert info["input"]["optional"]["discard_single_exon"][1]["options"] == ["", "-M", "-N"]
    assert info["input"]["optional"]["duplication_selector"][1]["options"] == ["", "-D"]
    assert info["input"]["optional"]["strict_match"][0] == "BOOLEAN"
    assert info["input"]["optional"]["refmap_tmap"][1]["default"] is True
    assert info["input"]["optional"]["chr_stats"][0] == "BOOLEAN"
    assert info["input"]["optional"]["p"][1]["default"] == "TCONS"
    assert info["input"]["optional"]["A"][0] == "BOOLEAN"
    assert info["input"]["optional"]["C"][0] == "BOOLEAN"
    assert info["input"]["optional"]["X"][0] == "BOOLEAN"
    assert info["input"]["optional"]["K"][0] == "BOOLEAN"


def test_gffcompare_renders_multi_input_reference_and_sequence_commands_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("gffcompare")

    assert node_class.render_command(
        {
            "gffinputs": ["sample A.gtf", "sample-B.gff3"],
            "element_identifiers": ["sample A.gtf", "sample-B.gff3"],
            "output": "/work/gffcompare",
        }
    ) == (
        "mkdir -p /work/gffcompare && ln -s 'sample A.gtf' sample_A_gtf && "
        "ln -s sample-B.gff3 sample-B_gff3 && "
        "gffcompare -V -o /work/gffcompare/gffcmp -d 100 sample_A_gtf sample-B_gff3"
    )
    assert node_class.render_command(
        {
            "gffinputs": ["query one.gtf"],
            "annotation_selector": "yes",
            "ref_source": "history",
            "reference_annotation": "reference annotation.gtf",
            "strict_match": True,
            "e": 75,
            "R": True,
            "Q": True,
            "discard_single_exon": "-M",
            "duplication_selector": "-D",
            "S": True,
            "no_merge": True,
            "seq_selector": "yes",
            "seq_source": "history",
            "ref_genome": "genome.fa",
            "refmap_tmap": False,
            "max_dist_group": 250,
            "chr_stats": True,
            "p": "CMP1",
            "A": True,
            "C": True,
            "X": True,
            "K": True,
            "output": "/work/gffcompare",
        }
    ) == (
        "mkdir -p /work/gffcompare && ln -s 'query one.gtf' query_one_gtf && "
        "ln -s 'reference annotation.gtf' reference_annotation && "
        "ln -s genome.fa ref_seq.fa && samtools faidx ref_seq.fa && "
        "gffcompare -V -o /work/gffcompare/gffcmp -r reference_annotation -R -Q --strict-match -e 75 "
        "-M -D -S --no-merge -T -s ref_seq.fa -d 250 --chr-stats -p CMP1 -A -C -X -K query_one_gtf"
    )

    assert node_class.PLAN_OUTPUTS({"gffinputs": ["a.gtf", "b.gtf"]}, tmp_path) == [
        tmp_path / "gffcompare" / "gffcmp.combined.gtf",
        tmp_path / "gffcompare" / "gffcmp.stats",
        tmp_path / "gffcompare" / "gffcmp.loci",
        tmp_path / "gffcompare" / "gffcmp.tracking",
        tmp_path / "gffcompare" / "gffcmp.a_gtf.tmap",
        tmp_path / "gffcompare" / "gffcmp.b_gtf.tmap",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"gffinputs": ["query.gtf"], "annotation_selector": "yes", "reference_annotation": "ref.gtf"},
        tmp_path,
    ) == [
        tmp_path / "gffcompare" / "gffcmp.annotated.gtf",
        tmp_path / "gffcompare" / "gffcmp.stats",
        tmp_path / "gffcompare" / "gffcmp.loci",
        tmp_path / "gffcompare" / "gffcmp.tracking",
        tmp_path / "gffcompare" / "output.tmap",
        tmp_path / "gffcompare" / "output.refmap",
    ]
    assert node_class.PLAN_OUTPUTS(
        {"gffinputs": ["query.gtf"], "annotation_selector": "yes", "reference_annotation": "ref.gtf", "refmap_tmap": False},
        tmp_path,
    ) == [
        tmp_path / "gffcompare" / "gffcmp.annotated.gtf",
        tmp_path / "gffcompare" / "gffcmp.stats",
        tmp_path / "gffcompare" / "gffcmp.loci",
        tmp_path / "gffcompare" / "gffcmp.tracking",
    ]


def test_gffcompare_validates_required_inputs_reference_sequence_and_ranges() -> None:
    node_class = _node_class("gffcompare")

    assert node_class.VALIDATE_INPUTS({}) == "at least one gffinputs value is required"
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "annotation_selector": "maybe"}) == (
        "annotation_selector must be one of: no, yes"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "annotation_selector": "yes"}) == (
        "reference_annotation is required when ref_source is history"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "annotation_selector": "yes", "ref_source": "cached"}) == (
        "reference_index_path is required when ref_source is cached"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "seq_selector": "yes"}) == (
        "ref_genome is required when seq_source is history"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "seq_selector": "yes", "seq_source": "cached"}) == (
        "seq_index_path is required when seq_source is cached"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "discard_single_exon": "-Z"}) == (
        "discard_single_exon must be one of: , -M, -N"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "duplication_selector": "yes"}) == (
        "duplication_selector must be one of: , -D"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "e": -1}) == (
        "e must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "max_dist_group": -1}) == (
        "max_dist_group must be greater than or equal to 0"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"], "p": "bad prefix"}) == (
        "p must contain only letters, digits, underscores, and hyphens"
    )
    assert node_class.VALIDATE_INPUTS({"gffinputs": ["query.gtf"]}) is True
    assert node_class.VALIDATE_INPUTS(
        {
            "gffinputs": ["query.gtf"],
            "annotation_selector": "yes",
            "reference_annotation": "ref.gtf",
            "seq_selector": "yes",
            "ref_genome": "genome.fa",
            "duplication_selector": "-D",
            "S": True,
        }
    ) is True


def test_abritamr_succeeds_without_the_combined_table_when_nothing_is_found(tmp_path: Path) -> None:
    node_class = _node_class("abritamr")
    planned = node_class.PLAN_OUTPUTS({}, tmp_path)
    assert planned[0].name == "abritamr.txt"
    assert node_class.REQUIRED_OUTPUT_PATHS({}, planned) == planned[1:]
