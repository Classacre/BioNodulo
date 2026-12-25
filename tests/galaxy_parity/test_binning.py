from __future__ import annotations

import asyncio
import shlex
from pathlib import Path

from bionodulo.nodes.builtin._alignment_taxonomy_taxonomy_adapter import _CAT_TABPAD_CODE
from tests.galaxy_parity._helpers import _galaxy_helper, _node_class
from tests.support.builtin_registry import shared_builtin_registry

# The padding the node runs itself, as the shell text holds it.
PAD = "python -I -c " + shlex.quote(_CAT_TABPAD_CODE)


def test_cat_prepare_contigs_bins_add_names_and_summarise_expose_galaxy_metadata_and_dois() -> None:
    object_info = shared_builtin_registry().object_info()

    prepare = object_info["cat_prepare"]
    assert prepare["display_name"] == "CAT prepare"
    assert prepare["category"] == "taxonomy"
    assert prepare["description"] == "Prepare CAT reference data for classifying metagenomic contigs or genome assemblies."
    assert prepare["input"]["required"] == {}
    assert prepare["input"]["optional"]["database_folder"][1]["default"] == "CAT_database"
    assert prepare["input"]["optional"]["taxonomy_folder"][1]["default"] == "taxonomy"
    assert prepare["output"] == ["TXT"]
    assert prepare["output_name"] == ["cat_db"]
    assert prepare["required_executables"] == ["CAT"]
    assert prepare["required_conda_packages"] == ["cat"]
    assert prepare["documentation_url"] == "https://github.com/dutilh/CAT"
    assert prepare["citation_dois"] == [
        "10.1101/072868",
        "10.1186/s13059-019-1817-x",
        "10.1038/nmeth.3176",
        "10.1186/1471-2105-11-119",
    ]
    assert prepare["citation_urls"] == [
        "https://doi.org/10.1101/072868",
        "https://doi.org/10.1186/s13059-019-1817-x",
        "https://doi.org/10.1038/nmeth.3176",
        "https://doi.org/10.1186/1471-2105-11-119",
    ]
    assert "CAT prepare" in prepare["search_aliases"]

    contigs = object_info["cat_contigs"]
    assert contigs["display_name"] == "CAT contigs"
    assert contigs["category"] == "taxonomy"
    assert contigs["description"] == "Classify metagenomic contigs with CAT taxonomic assignments."
    assert contigs["input"]["required"]["contigs_fasta"][0] == "FASTA"
    assert contigs["input"]["optional"]["database_folder"][0] == "DIRECTORY"
    assert contigs["input"]["optional"]["taxonomy_folder"][0] == "DIRECTORY"
    assert contigs["input"]["optional"]["range"][1]["default"] == 10
    assert contigs["input"]["optional"]["fraction"][1]["default"] == 0.5
    assert contigs["input"]["optional"]["use_previous"][1]["options"] == ["no", "yes"]
    assert contigs["input"]["optional"]["set_diamond_opts"][1]["default"] == "no"
    assert contigs["input"]["optional"]["add_names"][1]["options"] == ["no", "orf2lca", "classification", "both"]
    assert contigs["input"]["optional"]["summarise"][1]["options"] == ["no", "classification"]
    assert contigs["input"]["optional"]["select_outputs"][1]["default"] == [
        "log",
        "predicted_proteins_faa",
        "orf2lca",
        "contig2classification",
    ]
    assert contigs["output"] == [
        "TXT",
        "FASTA",
        "GFF",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
    ]
    assert contigs["output_name"] == [
        "log",
        "predicted_proteins_faa",
        "predicted_proteins_gff",
        "alignment_diamond",
        "orf2lca",
        "contig2classification",
        "orf2lca_names",
        "classification_names",
        "classification_summary",
    ]
    assert contigs["required_executables"] == ["CAT", "python"]
    assert contigs["required_conda_packages"] == ["cat"]
    assert contigs["documentation_url"] == "https://github.com/dutilh/CAT"
    assert contigs["citation_dois"] == prepare["citation_dois"]
    assert contigs["citation_urls"] == prepare["citation_urls"]
    assert "CAT contigs" in contigs["search_aliases"]

    bins = object_info["cat_bins"]
    assert bins["display_name"] == "CAT bins"
    assert bins["category"] == "taxonomy"
    assert bins["description"] == "Classify metagenome-assembled genome bins with BAT taxonomic assignments."
    assert bins["input"]["required"]["mags"][0] == "FASTA"
    assert bins["input"]["required"]["mags"][1]["multiple"] is True
    assert bins["input"]["optional"]["database_folder"][0] == "DIRECTORY"
    assert bins["input"]["optional"]["taxonomy_folder"][0] == "DIRECTORY"
    assert bins["input"]["optional"]["range"][1]["default"] == 5
    assert bins["input"]["optional"]["fraction"][1]["default"] == 0.3
    assert bins["input"]["optional"]["use_previous"][1]["options"] == ["no", "yes"]
    assert bins["input"]["optional"]["set_diamond_opts"][1]["default"] == "no"
    assert bins["input"]["optional"]["add_names"][1]["options"] == ["no", "orf2lca", "classification", "both"]
    assert bins["input"]["optional"]["summarise"][1]["options"] == ["no", "classification"]
    assert bins["input"]["optional"]["select_outputs"][1]["default"] == [
        "log",
        "predicted_proteins_faa",
        "orf2lca",
        "bin2classification",
    ]
    assert bins["output"] == [
        "TXT",
        "FASTA",
        "GFF",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
        "TSV",
    ]
    assert bins["output_name"] == [
        "log",
        "predicted_proteins_faa",
        "predicted_proteins_gff",
        "alignment_diamond",
        "orf2lca",
        "bin2classification",
        "orf2lca_names",
        "classification_names",
        "classification_summary",
    ]
    assert bins["required_executables"] == ["CAT", "python"]
    assert bins["required_conda_packages"] == ["cat"]
    assert bins["documentation_url"] == "https://github.com/dutilh/CAT"
    assert bins["citation_dois"] == prepare["citation_dois"]
    assert bins["citation_urls"] == prepare["citation_urls"]
    assert "CAT bins" in bins["search_aliases"]
    assert "Bin Annotation Tool" in bins["search_aliases"]

    add_names = object_info["cat_add_names"]
    assert add_names["display_name"] == "CAT add_names"
    assert add_names["category"] == "taxonomy"
    assert add_names["description"] == "Annotate CAT or BAT classification tables with taxonomic names."
    assert add_names["input"]["required"]["input"][0] == "TSV"
    assert add_names["input"]["required"]["taxonomy_folder"][0] == "DIRECTORY"
    assert add_names["input"]["optional"]["only_official"][1]["default"] is True
    assert add_names["input"]["optional"]["exclude_scores"][1]["default"] is False
    assert add_names["input"]["optional"]["tabpad_path"][1]["default"] == "tabpad.py"
    assert add_names["output"] == ["TSV"]
    assert add_names["output_name"] == ["output"]
    assert add_names["required_executables"] == ["CAT", "python"]
    assert add_names["required_conda_packages"] == ["cat"]
    assert add_names["documentation_url"] == "https://github.com/dutilh/CAT"
    assert add_names["citation_dois"] == [
        "10.1101/072868",
        "10.1186/s13059-019-1817-x",
        "10.1038/nmeth.3176",
        "10.1186/1471-2105-11-119",
    ]
    assert add_names["citation_urls"] == [
        "https://doi.org/10.1101/072868",
        "https://doi.org/10.1186/s13059-019-1817-x",
        "https://doi.org/10.1038/nmeth.3176",
        "https://doi.org/10.1186/1471-2105-11-119",
    ]
    assert "CAT and BAT" in add_names["citation_text"]
    assert "official taxonomic ranks" in add_names["search_aliases"]

    summarise = object_info["cat_summarise"]
    assert summarise["display_name"] == "CAT summarise"
    assert summarise["category"] == "taxonomy"
    assert summarise["description"] == "Summarise CAT or BAT assignments by official taxonomic name."
    assert summarise["input"]["required"]["input"][0] == "TSV"
    assert summarise["input"]["optional"]["contigs_fasta"][0] == "FASTA"
    assert summarise["input"]["optional"]["contigs_fasta"][1]["default"] == ""
    assert summarise["input"]["optional"]["tabpad_path"][1]["default"] == "tabpad.py"
    assert summarise["output"] == ["TSV"]
    assert summarise["output_name"] == ["output"]
    assert summarise["required_executables"] == ["CAT", "python"]
    assert summarise["required_conda_packages"] == ["cat"]
    assert summarise["documentation_url"] == "https://github.com/dutilh/CAT"
    assert summarise["citation_dois"] == add_names["citation_dois"]
    assert summarise["citation_urls"] == add_names["citation_urls"]
    assert "number of assignments" in summarise["search_aliases"]


def test_cat_prepare_renders_database_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("cat_prepare")

    assert node_class.render_command(
        {
            "database_folder": "CAT_database",
            "taxonomy_folder": "taxonomy",
            "output": "/work/cat_prepare",
        }
    ) == (
        "mkdir -p /work/cat_prepare/CAT_database /work/cat_prepare/taxonomy && "
        "echo CAT_DB $(date '+%Y-%m-%d') CAT_database taxonomy > /work/cat_prepare/cat_db.txt && "
        "CAT prepare --fresh --database_folder /work/cat_prepare/CAT_database "
        "--taxonomy_folder /work/cat_prepare/taxonomy"
    )
    assert node_class.render_command(
        {
            "database_folder": "CAT db",
            "taxonomy_folder": "ncbi taxonomy",
            "output": "/work/cat_prepare",
        }
    ) == (
        "mkdir -p '/work/cat_prepare/CAT db' '/work/cat_prepare/ncbi taxonomy' && "
        "echo CAT_DB $(date '+%Y-%m-%d') 'CAT db' 'ncbi taxonomy' > /work/cat_prepare/cat_db.txt && "
        "CAT prepare --fresh --database_folder '/work/cat_prepare/CAT db' "
        "--taxonomy_folder '/work/cat_prepare/ncbi taxonomy'"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cat_prepare" / "cat_db.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) is True
    assert node_class.VALIDATE_INPUTS({"database_folder": ""}) == "database_folder is required"
    assert node_class.VALIDATE_INPUTS({"taxonomy_folder": ""}) == "taxonomy_folder is required"


def test_cat_contigs_renders_default_cached_database_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("cat_contigs")

    assert node_class.render_command(
        {
            "contigs_fasta": "contigs.fasta",
            "database_folder": "/data/CAT db",
            "taxonomy_folder": "/data/taxonomy",
            "output": "/work/cat_contigs",
        }
    ) == (
        "CAT contigs -c contigs.fasta --database_folder '/data/CAT db' --taxonomy_folder /data/taxonomy "
        "--out_prefix cat_output --range 10 --fraction 0.5 && "
        f"{PAD} cat_output.ORF2LCA.txt cat_output.contig2classification.txt && "
        "cp cat_output.log /work/cat_contigs/log.txt && "
        "cp cat_output.predicted_proteins.faa /work/cat_contigs/predicted_proteins.faa && "
        "cp cat_output.ORF2LCA.tsv /work/cat_contigs/ORF2LCA.tsv && "
        "cp cat_output.contig2classification.tsv /work/cat_contigs/contig2classification.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cat_contigs" / "log.txt",
        tmp_path / "cat_contigs" / "predicted_proteins.faa",
        tmp_path / "cat_contigs" / "ORF2LCA.tsv",
        tmp_path / "cat_contigs" / "contig2classification.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "contigs_fasta is required"
    assert node_class.VALIDATE_INPUTS({"contigs_fasta": "contigs.fasta"}) == "database_folder is required"
    assert node_class.VALIDATE_INPUTS({"contigs_fasta": "contigs.fasta", "database_folder": "/db"}) == (
        "taxonomy_folder is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"contigs_fasta": "contigs.fasta", "database_folder": "/db", "taxonomy_folder": "/tax"}
    ) is True


def test_cat_contigs_renders_history_database_previous_inputs_diamond_names_and_summary(tmp_path: Path) -> None:
    tabpad = _galaxy_helper(tmp_path, "tab pad.py") / "tab pad.py"
    node_class = _node_class("cat_contigs")

    assert node_class.render_command(
        {
            "contigs_fasta": "assembly contigs.fa",
            "db_src": "history",
            "cat_db": "/history/cat_db.txt",
            "cat_db_extra_files_path": "/history/cat data",
            "use_previous": "yes",
            "proteins_fasta": "proteins.faa",
            "diamond_alignment": "alignment.diamond",
            "range": 7,
            "fraction": 0.4,
            "set_diamond_opts": "yes",
            "sensitive": True,
            "block_size": 3.5,
            "index_chunks": 2,
            "top": 25,
            "add_names": "both",
            "only_official": True,
            "exclude_scores": True,
            "summarise": "classification",
            "select_outputs": [
                "log",
                "predicted_proteins_gff",
                "alignment_diamond",
                "orf2lca_names",
                "classification_summary",
            ],
            "tabpad_path": str(tabpad),
            "output": "/work/cat_contigs",
        }
    ) == (
        "CAT contigs -c 'assembly contigs.fa' --database_folder '/history/cat data/CAT_database' "
        "--taxonomy_folder '/history/cat data/taxonomy' --proteins_fasta proteins.faa "
        "--diamond_alignment alignment.diamond --out_prefix cat_output --range 7 --fraction 0.4 --sensitive "
        "--block_size 3.5 --index_chunks 2 --I_know_what_Im_doing --top 25 && "
        f"{shlex.quote(str(tabpad))} cat_output.ORF2LCA.txt cat_output.contig2classification.txt && "
        "CAT add_names --only_official --exclude_scores --taxonomy_folder '/history/cat data/taxonomy' "
        "-i cat_output.contig2classification.tsv -o classification_names.txt && "
        f"{shlex.quote(str(tabpad))} -i classification_names.txt -o /work/cat_contigs/classification_names.tsv && "
        "CAT add_names --only_official --exclude_scores --taxonomy_folder '/history/cat data/taxonomy' "
        "-i cat_output.ORF2LCA.tsv -o orf2lca_names.txt && "
        f"{shlex.quote(str(tabpad))} -i orf2lca_names.txt -o /work/cat_contigs/ORF2LCA.names.tsv && "
        "CAT summarise -c 'assembly contigs.fa' -i /work/cat_contigs/classification_names.tsv "
        "-o classification_summary.txt && "
        f"{shlex.quote(str(tabpad))} -i classification_summary.txt -o /work/cat_contigs/classification_summary.tsv && "
        "cp cat_output.log /work/cat_contigs/log.txt"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "use_previous": "yes",
            "add_names": "both",
            "summarise": "classification",
            "select_outputs": [
                "log",
                "predicted_proteins_gff",
                "alignment_diamond",
                "orf2lca_names",
                "classification_summary",
            ],
        },
        tmp_path,
    ) == [
        tmp_path / "cat_contigs" / "log.txt",
        tmp_path / "cat_contigs" / "ORF2LCA.names.tsv",
        tmp_path / "cat_contigs" / "classification_names.tsv",
        tmp_path / "cat_contigs" / "classification_summary.tsv",
    ]


def test_cat_contigs_validates_modes_ranges_and_previous_inputs() -> None:
    node_class = _node_class("cat_contigs")
    base = {"contigs_fasta": "contigs.fasta", "database_folder": "/db", "taxonomy_folder": "/tax"}

    assert node_class.VALIDATE_INPUTS({**base, "db_src": "bad"}) == "db_src must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS(
        {"contigs_fasta": "contigs.fasta", "db_src": "history", "cat_db_extra_files_path": ""}
    ) == "cat_db_extra_files_path is required when db_src is history and no cat_db is connected"
    assert node_class.VALIDATE_INPUTS({**base, "use_previous": "maybe"}) == "use_previous must be one of: no, yes"
    assert node_class.VALIDATE_INPUTS({**base, "use_previous": "yes", "proteins_fasta": "proteins.faa"}) == (
        "diamond_alignment is required when use_previous is yes"
    )
    assert node_class.VALIDATE_INPUTS({**base, "range": 50}) == "range must be between 0 and 49"
    assert node_class.VALIDATE_INPUTS({**base, "fraction": 1}) == "fraction must be between 0 and 0.99"
    assert node_class.VALIDATE_INPUTS({**base, "set_diamond_opts": "bad"}) == (
        "set_diamond_opts must be one of: no, yes"
    )
    assert node_class.VALIDATE_INPUTS({**base, "set_diamond_opts": "yes", "block_size": 0.5}) == (
        "block_size must be between 1 and 10"
    )
    assert node_class.VALIDATE_INPUTS({**base, "set_diamond_opts": "yes", "top": 0}) == "top must be between 1 and 50"
    assert node_class.VALIDATE_INPUTS({**base, "add_names": "bad"}) == (
        "add_names must be one of: no, orf2lca, classification, both"
    )
    assert node_class.VALIDATE_INPUTS({**base, "summarise": "bad"}) == "summarise must be one of: no, classification"
    assert node_class.VALIDATE_INPUTS({**base, "select_outputs": ["unknown"]}) == "at least one selected output is required"


def test_cat_bins_renders_single_cached_database_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("cat_bins")

    assert node_class.render_command(
        {
            "mags": ["genome 2.fna"],
            "element_identifiers": ["genome 2.fna"],
            "database_folder": "/data/CAT db",
            "taxonomy_folder": "/data/taxonomy",
            "output": "/work/cat_bins",
        }
    ) == (
        "ln -s 'genome 2.fna' 'genome 2_fna' && "
        "CAT bin -b 'genome 2_fna' --database_folder '/data/CAT db' --taxonomy_folder /data/taxonomy "
        "--out_prefix cat_output --range 5 --fraction 0.3 && "
        f"{PAD} cat_output.ORF2LCA.txt cat_output.bin2classification.txt && "
        "cp cat_output.log /work/cat_bins/log.txt && "
        "cp cat_output.predicted_proteins.faa /work/cat_bins/predicted_proteins.faa && "
        "cp cat_output.ORF2LCA.tsv /work/cat_bins/ORF2LCA.tsv && "
        "cp cat_output.bin2classification.tsv /work/cat_bins/bin2classification.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cat_bins" / "log.txt",
        tmp_path / "cat_bins" / "predicted_proteins.faa",
        tmp_path / "cat_bins" / "ORF2LCA.tsv",
        tmp_path / "cat_bins" / "bin2classification.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least one mags value is required"
    assert node_class.VALIDATE_INPUTS({"mags": ["genome.fna"]}) == "database_folder is required"
    assert node_class.VALIDATE_INPUTS({"mags": ["genome.fna"], "database_folder": "/db"}) == (
        "taxonomy_folder is required"
    )
    assert node_class.VALIDATE_INPUTS({"mags": ["genome.fna"], "database_folder": "/db", "taxonomy_folder": "/tax"}) is True


def test_cat_bins_renders_multi_history_database_previous_inputs_names_and_summary(tmp_path: Path) -> None:
    tabpad = _galaxy_helper(tmp_path, "tab pad.py") / "tab pad.py"
    node_class = _node_class("cat_bins")

    assert node_class.render_command(
        {
            "mags": ["bin A.fa", "binB.fa"],
            "element_identifiers": ["bin/A", "bin B"],
            "db_src": "history",
            "cat_db": "/history/cat_db.txt",
            "cat_db_extra_files_path": "/history/cat data",
            "use_previous": "yes",
            "proteins_fasta": "proteins.faa",
            "diamond_alignment": "alignment.diamond",
            "range": 4,
            "fraction": 0.2,
            "set_diamond_opts": "yes",
            "sensitive": True,
            "block_size": 1.5,
            "index_chunks": 3,
            "top": 6,
            "add_names": "both",
            "only_official": True,
            "exclude_scores": False,
            "summarise": "classification",
            "select_outputs": [
                "log",
                "predicted_proteins_gff",
                "alignment_diamond",
                "bin2classification",
                "orf2lca_names",
                "classification_summary",
            ],
            "tabpad_path": str(tabpad),
            "output": "/work/cat_bins",
        }
    ) == (
        "mkdir -p inputs && "
        "ln -s 'bin A.fa' inputs/bin_A.FASTA && "
        "ln -s binB.fa 'inputs/bin B.FASTA' && "
        "CAT bins -s .FASTA -b inputs --database_folder '/history/cat data/CAT_database' "
        "--taxonomy_folder '/history/cat data/taxonomy' --proteins_fasta proteins.faa "
        "--diamond_alignment alignment.diamond --out_prefix cat_output --range 4 --fraction 0.2 --sensitive "
        "--block_size 1.5 --index_chunks 3 --I_know_what_Im_doing --top 6 && "
        f"{shlex.quote(str(tabpad))} *.ORF2LCA.txt *.bin2classification.txt && "
        '(for i in *.concatenated.*; do ln -s "$i" "${i/concatenated./}"; done) && '
        "CAT add_names --only_official --taxonomy_folder '/history/cat data/taxonomy' "
        "-i cat_output.bin2classification.tsv -o classification_names.txt && "
        f"{shlex.quote(str(tabpad))} -i classification_names.txt -o /work/cat_bins/classification_names.tsv && "
        "CAT add_names --only_official --taxonomy_folder '/history/cat data/taxonomy' "
        "-i cat_output.ORF2LCA.tsv -o orf2lca_names.txt && "
        f"{shlex.quote(str(tabpad))} -i orf2lca_names.txt -o /work/cat_bins/ORF2LCA.names.tsv && "
        "CAT summarise -i /work/cat_bins/classification_names.tsv -o classification_summary.txt && "
        f"{shlex.quote(str(tabpad))} -i classification_summary.txt -o /work/cat_bins/classification_summary.tsv && "
        "cp cat_output.log /work/cat_bins/log.txt && "
        "cp cat_output.bin2classification.tsv /work/cat_bins/bin2classification.tsv"
    )
    assert node_class.PLAN_OUTPUTS(
        {
            "use_previous": "yes",
            "add_names": "both",
            "summarise": "classification",
            "select_outputs": [
                "log",
                "predicted_proteins_gff",
                "alignment_diamond",
                "bin2classification",
                "orf2lca_names",
                "classification_summary",
            ],
        },
        tmp_path,
    ) == [
        tmp_path / "cat_bins" / "log.txt",
        tmp_path / "cat_bins" / "bin2classification.tsv",
        tmp_path / "cat_bins" / "ORF2LCA.names.tsv",
        tmp_path / "cat_bins" / "classification_names.tsv",
        tmp_path / "cat_bins" / "classification_summary.tsv",
    ]


def test_cat_bins_validates_modes_ranges_and_previous_inputs() -> None:
    node_class = _node_class("cat_bins")
    base = {"mags": ["genome.fna"], "database_folder": "/db", "taxonomy_folder": "/tax"}

    assert node_class.VALIDATE_INPUTS({**base, "db_src": "bad"}) == "db_src must be one of: cached, history"
    assert node_class.VALIDATE_INPUTS({"mags": ["genome.fna"], "db_src": "history", "cat_db_extra_files_path": ""}) == (
        "cat_db_extra_files_path is required when db_src is history and no cat_db is connected"
    )
    assert node_class.VALIDATE_INPUTS({**base, "use_previous": "maybe"}) == "use_previous must be one of: no, yes"
    assert node_class.VALIDATE_INPUTS({**base, "use_previous": "yes", "diamond_alignment": "alignment.diamond"}) == (
        "proteins_fasta is required when use_previous is yes"
    )
    assert node_class.VALIDATE_INPUTS({**base, "range": 50}) == "range must be between 0 and 49"
    assert node_class.VALIDATE_INPUTS({**base, "fraction": 1}) == "fraction must be between 0 and 0.99"
    assert node_class.VALIDATE_INPUTS({**base, "set_diamond_opts": "bad"}) == (
        "set_diamond_opts must be one of: no, yes"
    )
    assert node_class.VALIDATE_INPUTS({**base, "set_diamond_opts": "yes", "index_chunks": 0}) == (
        "index_chunks must be between 1 and 10"
    )
    assert node_class.VALIDATE_INPUTS({**base, "add_names": "bad"}) == (
        "add_names must be one of: no, orf2lca, classification, both"
    )
    assert node_class.VALIDATE_INPUTS({**base, "summarise": "bad"}) == "summarise must be one of: no, classification"
    assert node_class.VALIDATE_INPUTS({**base, "select_outputs": ["unknown"]}) == "at least one selected output is required"


def test_cat_add_names_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    tabpad = _galaxy_helper(tmp_path, "tab pad.py") / "tab pad.py"
    node_class = _node_class("cat_add_names")

    assert node_class.render_command(
        {
            "input": "test_contig.contig2classification.txt",
            "taxonomy_folder": "/data/CAT taxonomy",
            "only_official": True,
            "exclude_scores": True,
            "output": "/work/cat_add_names",
        }
    ) == (
        "CAT add_names -i test_contig.contig2classification.txt "
        "--taxonomy_folder '/data/CAT taxonomy' --only_official --exclude_scores "
        "-o /work/cat_add_names/output_names.txt && "
        f"{PAD} -i /work/cat_add_names/output_names.txt -o /work/cat_add_names/output.tsv"
    )

    assert node_class.render_command(
        {
            "input": "ORF2LCA names.txt",
            "taxonomy_folder": "/data/taxonomy",
            "only_official": False,
            "exclude_scores": False,
            "tabpad_path": str(tabpad),
            "output": "/work/cat_add_names",
        }
    ) == (
        "CAT add_names -i 'ORF2LCA names.txt' --taxonomy_folder /data/taxonomy "
        "-o /work/cat_add_names/output_names.txt && "
        f"{shlex.quote(str(tabpad))} -i /work/cat_add_names/output_names.txt -o /work/cat_add_names/output.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cat_add_names" / "output.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "classification.txt"}) == "taxonomy_folder is required"
    assert node_class.VALIDATE_INPUTS({"input": "classification.txt", "taxonomy_folder": "taxonomy"}) is True


def test_cat_summarise_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    tabpad = _galaxy_helper(tmp_path, "tab pad.py") / "tab pad.py"
    node_class = _node_class("cat_summarise")

    assert node_class.render_command(
        {
            "input": "test_contig.contig2classification.names.txt",
            "contigs_fasta": "contigs.fasta",
            "output": "/work/cat_summarise",
        }
    ) == (
        "CAT summarise -c contigs.fasta -i test_contig.contig2classification.names.txt "
        "-o /work/cat_summarise/output_names_summary.txt && "
        f"{PAD} -i /work/cat_summarise/output_names_summary.txt -o /work/cat_summarise/output.tsv"
    )

    assert node_class.render_command(
        {
            "input": "bin classification.names.txt",
            "contigs_fasta": "",
            "tabpad_path": str(tabpad),
            "output": "/work/cat_summarise",
        }
    ) == (
        "CAT summarise -i 'bin classification.names.txt' "
        "-o /work/cat_summarise/output_names_summary.txt && "
        f"{shlex.quote(str(tabpad))} -i /work/cat_summarise/output_names_summary.txt "
        "-o /work/cat_summarise/output.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cat_summarise" / "output.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "input is required"
    assert node_class.VALIDATE_INPUTS({"input": "classification.names.txt"}) is True


def test_comebin_renders_binning_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("comebin")
    info = shared_builtin_registry().object_info()["comebin"]

    assert info["output"] == ["DIRECTORY"]
    assert info["output_name"] == ["bins"]
    assert info["input"]["required"]["assembly_file"][0] == "FASTA"
    assert info["input"]["required"]["bam_files"][1]["multiple"] is True
    assert "10.1038/s41467-023-44290-z" in info["citation_dois"]
    assert node_class.render_command(
        {
            "assembly_file": "assembly file.fa",
            "assembly_identifier": "Sample Assembly 1",
            "bam_files": ["sample A.bam", "sample/B.bam"],
            "bam_identifiers": ["sample A", "sample/B"],
            "learning": 8,
            "loss": 0.07,
            "emb_comebin": 1024,
            "emb_cov": 512,
            "batch": 256,
            "threads": 10,
            "output": "/work/comebin",
        }
    ) == (
        "mkdir -p /work/comebin outputs bam_files && ln -s 'assembly file.fa' Sample_Assembly_1.fasta && "
        "ln -s 'sample A.bam' ./bam_files/sample_A.bam && ln -s sample/B.bam ./bam_files/sample_B.bam && "
        "run_comebin.sh -a Sample_Assembly_1.fasta -o outputs -p bam_files -t ${GALAXY_SLOTS:-10} "
        "-l 0.07 -n 8 -e 1024 -c 512 -b 256 && cp -r outputs/comebin_res/comebin_res_bins/. /work/comebin/bins"
    )
    assert node_class.render_command(
        {
            "assembly_file": "assembly.fa",
            "bam_files": "sample.bam",
            "output": "/work/comebin",
        }
    ) == (
        "mkdir -p /work/comebin outputs bam_files && ln -s assembly.fa assembly.fa.fasta && "
        "ln -s sample.bam ./bam_files/sample.bam && run_comebin.sh -a assembly.fa.fasta -o outputs -p bam_files "
        "-t ${GALAXY_SLOTS:-12} -l 0.15 -n 6 -e 2048 -c 2048 -b 1024 && "
        "cp -r outputs/comebin_res/comebin_res_bins/. /work/comebin/bins"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "comebin" / "bins",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "assembly_file is required"
    assert node_class.VALIDATE_INPUTS({"assembly_file": "assembly.fa"}) == "at least one BAM file is required"
    assert node_class.VALIDATE_INPUTS({"assembly_file": "assembly.fa", "bam_files": ["sample.bam"], "learning": 0}) == (
        "learning must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS({"assembly_file": "assembly.fa", "bam_files": ["sample.bam"], "loss": 0}) == (
        "loss must be > 0"
    )
    assert node_class.VALIDATE_INPUTS({"assembly_file": "assembly.fa", "bam_files": ["sample.bam"]}) is True


def test_comebin_bam_renders_coverage_bam_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("comebin_bam")
    info = shared_builtin_registry().object_info()["comebin_bam"]

    assert info["output"] == ["BAM"]
    assert info["output_name"] == ["bam_file"]
    assert info["input"]["required"]["assembly"][0] == "FASTA"
    assert info["input"]["required"]["read_type"][1]["options"] == ["normal", "single"]
    assert "10.1038/s41467-023-44290-z" in info["citation_dois"]
    assert node_class.render_command(
        {
            "assembly": "assembly.fa.gz",
            "read_type": "normal",
            "input_type": "paired",
            "paired_reads": {"forward": "reads R1.fastq.gz", "reverse": "reads R2.fastq.gz"},
            "length": 1500,
            "threads": 4,
            "output": "/work/comebin_bam",
        }
    ) == (
        "mkdir -p outputs /work/comebin_bam && gunzip -c assembly.fa.gz > assembly.fasta && "
        "gunzip -c 'reads R1.fastq.gz' > read_1.fastq && gunzip -c 'reads R2.fastq.gz' > read_2.fastq && gen_cov_file.sh -a assembly.fasta -o outputs "
        "-t ${GALAXY_SLOTS:-4} -l 1500 read_1.fastq read_2.fastq && "
        "mv outputs/work_files/read.bam /work/comebin_bam/bam_file.bam"
    )
    assert node_class.render_command(
        {
            "assembly": "assembly.fa",
            "read_type": "normal",
            "input_type": "single",
            "forward": "R1.fastq",
            "reverse": "R2.fastq",
            "output": "/work/comebin_bam",
        }
    ) == (
        "mkdir -p outputs /work/comebin_bam && ln -s assembly.fa assembly.fasta && "
        "ln -s R1.fastq read_1.fastq && ln -s R2.fastq read_2.fastq && "
        "gen_cov_file.sh -a assembly.fasta -o outputs -t ${GALAXY_SLOTS:-1} -l 1000 read_1.fastq read_2.fastq && "
        "mv outputs/work_files/read.bam /work/comebin_bam/bam_file.bam"
    )
    assert node_class.render_command(
        {
            "assembly": "assembly.fa",
            "read_type": "single",
            "single_reads": "single.fastq.gz",
            "output": "/work/comebin_bam",
        }
    ) == (
        "mkdir -p outputs /work/comebin_bam && ln -s assembly.fa assembly.fasta && "
        "gunzip -c single.fastq.gz > read.fastq && "
        "gen_cov_file.sh -a assembly.fasta -o outputs -t ${GALAXY_SLOTS:-1} -l 1000 --single-end read.fastq && "
        "mv outputs/work_files/read.bam /work/comebin_bam/bam_file.bam"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "comebin_bam" / "bam_file.bam",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "assembly is required"
    assert node_class.VALIDATE_INPUTS({"assembly": "assembly.fa", "read_type": "normal", "input_type": "single", "forward": "R1.fastq"}) == (
        "forward and reverse reads are required"
    )
    assert node_class.VALIDATE_INPUTS({"assembly": "assembly.fa", "read_type": "single"}) == "single_reads is required"
    assert node_class.VALIDATE_INPUTS({"assembly": "assembly.fa", "read_type": "single", "single_reads": "reads.fastq", "length": 0}) == (
        "length must be >= 1"
    )
    assert node_class.VALIDATE_INPUTS(
        {"assembly": "assembly.fa", "read_type": "normal", "input_type": "single", "forward": "R1.fastq", "reverse": "R2.fastq"}
    ) is True


def test_drep_compare_renders_genome_comparison_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("drep_compare")
    info = shared_builtin_registry().object_info()["drep_compare"]

    assert info["output"] == ["TXT", "TXT", "PDF", "PDF", "PDF", "PDF", "CSV", "CSV", "CSV", "CSV"]
    assert info["output_name"] == [
        "log",
        "warnings",
        "primary_clustering_dendrogram",
        "secondary_clustering_dendrograms",
        "secondary_clustering_mds",
        "clustering_scatterplots",
        "bdb",
        "cdb",
        "mdb",
        "ndb",
    ]
    assert info["input"]["required"]["genomes"][0] == "FASTA_LIST"
    assert info["input"]["required"]["genomes"][1]["multiple"] is True
    assert info["input"]["required"]["genomes"][1]["min"] == 2
    assert info["input"]["optional"]["comparison_steps"][1]["options"] == ["default", "SkipMash", "SkipSecondary"]
    assert "10.1038/ismej.2017.126" in info["citation_dois"]
    assert node_class.render_command(
        {
            "genomes": ["Genome A.fa", "sample/B.fna"],
            "genome_identifiers": ["Genome A", "sample/B"],
            "threads": 6,
            "output": "/work/drep_compare",
        }
    ) == (
        "mkdir -p /work/drep_compare && ln -s 'Genome A.fa' Genome_A.fasta && ln -s sample/B.fna sample_B.fasta && "
        "dRep compare outdir -g Genome_A.fasta sample_B.fasta --MASH_sketch 1000 --P_ani 0.9 "
        "--primary_chunksize 5000 --S_algorithm ANImf --n_PRESET normal --coverage_method larger --S_ani 0.99 "
        "--cov_thresh 0.1 --clusterAlg average --warn_dist 0.25 --warn_sim 0.98 --warn_aln 0.25 "
        "--processors ${GALAXY_SLOTS:-6} && cp outdir/log/logger.log /work/drep_compare/log.txt && "
        "cp outdir/log/warnings.txt /work/drep_compare/warnings.txt && "
        "cp outdir/figures/Primary_clustering_dendrogram.pdf /work/drep_compare/Primary_clustering_dendrogram.pdf && "
        "cp outdir/figures/Clustering_scatterplots.pdf /work/drep_compare/Clustering_scatterplots.pdf"
    )
    assert node_class.render_command(
        {
            "genomes": ["001", "002", "003"],
            "comparison_steps": "SkipMash",
            "S_algorithm": "fastANI",
            "greedy_secondary_clustering": True,
            "clusterAlg": "single",
            "warn_dist": 0.2,
            "warn_sim": 0.97,
            "warn_aln": 0.3,
            "select_outputs": ["log", "Cdb", "Ndb"],
            "output": "/work/drep_compare",
        }
    ) == (
        "mkdir -p /work/drep_compare && ln -s 001 001.fasta && ln -s 002 002.fasta && ln -s 003 003.fasta && "
        "dRep compare outdir -g 001.fasta 002.fasta 003.fasta --SkipMash --S_algorithm fastANI "
        "--greedy_secondary_clustering --S_ani 0.99 --cov_thresh 0.1 --clusterAlg single "
        "--warn_dist 0.2 --warn_sim 0.97 --warn_aln 0.3 --processors ${GALAXY_SLOTS:-1} && "
        "cp outdir/log/logger.log /work/drep_compare/log.txt && "
        "cp outdir/data_tables/Cdb.csv /work/drep_compare/Cdb.csv && cp outdir/data_tables/Ndb.csv /work/drep_compare/Ndb.csv"
    )
    assert node_class.render_command(
        {
            "genomes": ["a.fa", "b.fa"],
            "comparison_steps": "SkipSecondary",
            "MASH_sketch": 2000,
            "P_ani": 0.85,
            "multiround_primary_clustering": True,
            "primary_chunksize": 200,
            "select_outputs": ["log", "Mdb"],
            "output": "/work/drep_compare",
        }
    ) == (
        "mkdir -p /work/drep_compare && ln -s a.fa a.fa && ln -s b.fa b.fa && "
        "dRep compare outdir -g a.fa b.fa --MASH_sketch 2000 --P_ani 0.85 "
        "--multiround_primary_clustering --primary_chunksize 200 --SkipSecondary --clusterAlg average "
        "--warn_dist 0.25 --warn_sim 0.98 --warn_aln 0.25 --processors ${GALAXY_SLOTS:-1} && "
        "cp outdir/log/logger.log /work/drep_compare/log.txt && cp outdir/data_tables/Mdb.csv /work/drep_compare/Mdb.csv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "drep_compare" / "log.txt",
        tmp_path / "drep_compare" / "warnings.txt",
        tmp_path / "drep_compare" / "Primary_clustering_dendrogram.pdf",
        tmp_path / "drep_compare" / "Clustering_scatterplots.pdf",
    ]
    assert node_class.PLAN_OUTPUTS({"select_outputs": ["log", "Cdb", "Ndb"]}, tmp_path) == [
        tmp_path / "drep_compare" / "log.txt",
        tmp_path / "drep_compare" / "Cdb.csv",
        tmp_path / "drep_compare" / "Ndb.csv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least two genome FASTA files are required"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "comparison_steps": "bad"}) == (
        "comparison_steps must be one of: default, SkipMash, SkipSecondary"
    )
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "S_algorithm": "bad"}) == (
        "S_algorithm must be one of: fastANI, ANImf, ANIn, skani"
    )
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "P_ani": 1.2}) == "P_ani must be between 0 and 1"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "MASH_sketch": -1}) == "MASH_sketch must be >= 0"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"]}) is True


def test_drep_dereplicate_renders_dereplication_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("drep_dereplicate")
    info = shared_builtin_registry().object_info()["drep_dereplicate"]

    assert info["output"] == ["DIRECTORY", "TXT", "TXT", "PDF", "PDF", "PDF", "PDF", "CSV", "CSV", "CSV", "CSV", "PDF", "PDF", "CSV", "TSV"]
    assert info["output_name"] == [
        "dereplicated_genomes",
        "log",
        "warnings",
        "primary_clustering_dendrogram",
        "secondary_clustering_dendrograms",
        "secondary_clustering_mds",
        "clustering_scatterplots",
        "bdb",
        "cdb",
        "mdb",
        "ndb",
        "cluster_scoring",
        "winning_genomes",
        "widb",
        "chdb",
    ]
    assert info["input"]["required"]["genomes"][0] == "FASTA_LIST"
    assert info["input"]["required"]["genomes"][1]["multiple"] is True
    assert info["input"]["optional"]["quality_source"][1]["options"] == ["checkm", "genomeInfo", "ignoreGenomeQuality"]
    assert "10.1038/ismej.2017.126" in info["citation_dois"]
    assert node_class.render_command(
        {
            "genomes": ["Genome A.fa", "sample/B.fna"],
            "genome_identifiers": ["Genome A", "sample/B"],
            "quality_source": "checkm",
            "checkM_method": "taxonomy_wf",
            "set_recursion": 2000,
            "length": 60000,
            "completeness": 80,
            "contamination": 10,
            "threads": 8,
            "output": "/work/drep_dereplicate",
        }
    ) == (
        "mkdir -p /work/drep_dereplicate && ln -s 'Genome A.fa' Genome_A.fasta && ln -s sample/B.fna sample_B.fasta && "
        "dRep dereplicate outdir -g Genome_A.fasta sample_B.fasta --length 60000 --completeness 80 --contamination 10 "
        "--checkM_method taxonomy_wf --set_recursion 2000 --checkm_group_size 2000 --MASH_sketch 1000 --P_ani 0.9 "
        "--primary_chunksize 5000 --S_algorithm ANImf --n_PRESET normal --coverage_method larger --S_ani 0.99 --cov_thresh 0.1 "
        "--clusterAlg average --completeness_weight 1 --contamination_weight 5 --strain_heterogeneity_weight 1 --N50_weight 0.5 "
        "--size_weight 0 --centrality_weight 1 --gen_warnings --warn_dist 0.25 --warn_sim 0.98 --warn_aln 0.25 --processors ${GALAXY_SLOTS:-8} "
        "|| (rc=$?; ls -ltr `find outdir -type f`; cat outdir/data/checkM/checkM_outdir/checkm.log; "
        "cat outdir/log/logger.log; exit $rc) && cp -r outdir/dereplicated_genomes/. /work/drep_dereplicate/dereplicated_genomes && "
        "cp outdir/log/logger.log /work/drep_dereplicate/log.txt && cp outdir/log/warnings.txt /work/drep_dereplicate/warnings.txt && "
        "cp outdir/figures/Primary_clustering_dendrogram.pdf /work/drep_dereplicate/Primary_clustering_dendrogram.pdf && "
        "cp outdir/figures/Clustering_scatterplots.pdf /work/drep_dereplicate/Clustering_scatterplots.pdf && "
        "cp outdir/figures/Cluster_scoring.pdf /work/drep_dereplicate/Cluster_scoring.pdf && "
        "cp outdir/figures/Winning_genomes.pdf /work/drep_dereplicate/Winning_genomes.pdf && "
        "cp outdir/data_tables/Widb.csv /work/drep_dereplicate/Widb.csv"
    )
    assert node_class.render_command(
        {
            "genomes": ["001", "002"],
            "quality_source": "genomeInfo",
            "genomeInfo": "quality info.csv",
            "extra_weight_table": "weights.tsv",
            "completeness_weight": 1.5,
            "contamination_weight": 4,
            "strain_heterogeneity_weight": 0.8,
            "N50_weight": 0.25,
            "size_weight": 0.1,
            "centrality_weight": 2,
            "select_outputs": ["log", "Chdb"],
            "output": "/work/drep_dereplicate",
        }
    ) == (
        "mkdir -p /work/drep_dereplicate && ln -s 001 001.fasta && ln -s 002 002.fasta && "
        "dRep dereplicate outdir -g 001.fasta 002.fasta --length 50000 --completeness 75 --contamination 25 "
        "--genomeInfo 'quality info.csv' --MASH_sketch 1000 --P_ani 0.9 --primary_chunksize 5000 --S_algorithm ANImf "
        "--n_PRESET normal --coverage_method larger --S_ani 0.99 --cov_thresh 0.1 --clusterAlg average "
        "--completeness_weight 1.5 --contamination_weight 4 --strain_heterogeneity_weight 0.8 --N50_weight 0.25 "
        "--size_weight 0.1 --centrality_weight 2 --extra_weight_table weights.tsv --warn_dist 0.25 --warn_sim 0.98 "
        "--warn_aln 0.25 --processors ${GALAXY_SLOTS:-1} || (rc=$?; ls -ltr `find outdir -type f`; "
        "cat outdir/data/checkM/checkM_outdir/checkm.log; cat outdir/log/logger.log; exit $rc) && "
        "cp -r outdir/dereplicated_genomes/. /work/drep_dereplicate/dereplicated_genomes && "
        "cp outdir/log/logger.log /work/drep_dereplicate/log.txt && "
        "cp outdir/data/checkM/checkM_outdir/Chdb.tsv /work/drep_dereplicate/Chdb.tsv"
    )
    assert node_class.render_command(
        {
            "genomes": ["a.fa", "b.fa"],
            "quality_source": "ignoreGenomeQuality",
            "select_outputs": ["log"],
            "output": "/work/drep_dereplicate",
        }
    ).startswith(
        "mkdir -p /work/drep_dereplicate && ln -s a.fa a.fa && ln -s b.fa b.fa && "
        "dRep dereplicate outdir -g a.fa b.fa --length 50000 --completeness 75 --contamination 25 "
        "--ignoreGenomeQuality"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "drep_dereplicate" / "dereplicated_genomes",
        tmp_path / "drep_dereplicate" / "log.txt",
        tmp_path / "drep_dereplicate" / "warnings.txt",
        tmp_path / "drep_dereplicate" / "Primary_clustering_dendrogram.pdf",
        tmp_path / "drep_dereplicate" / "Clustering_scatterplots.pdf",
        tmp_path / "drep_dereplicate" / "Cluster_scoring.pdf",
        tmp_path / "drep_dereplicate" / "Winning_genomes.pdf",
        tmp_path / "drep_dereplicate" / "Widb.csv",
    ]
    assert node_class.PLAN_OUTPUTS({"select_outputs": ["log", "Chdb"]}, tmp_path) == [
        tmp_path / "drep_dereplicate" / "dereplicated_genomes",
        tmp_path / "drep_dereplicate" / "log.txt",
        tmp_path / "drep_dereplicate" / "Chdb.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least two genome FASTA files are required"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "quality_source": "bad"}) == (
        "quality_source must be one of: checkm, genomeInfo, ignoreGenomeQuality"
    )
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "quality_source": "genomeInfo"}) == "genomeInfo is required"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "completeness": 101}) == "completeness must be between 0 and 100"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "checkm_group_size": 0}) == "checkm_group_size must be >= 1"
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"], "strain_heterogeneity_weight": 2}) == (
        "strain_heterogeneity_weight must be between 0 and 1"
    )
    assert node_class.VALIDATE_INPUTS({"genomes": ["a.fa", "b.fa"]}) is True


def test_drep_outputs_are_named_after_the_selected_files(tmp_path: Path) -> None:
    for node_id in ("drep_compare", "drep_dereplicate"):
        node_class = _node_class(node_id)
        every = {"select_outputs": list(node_class.OUTPUTS)}
        mapped = node_class.MAP_PLANNED_OUTPUTS(node_class.PLAN_OUTPUTS(every, tmp_path))
        assert set(mapped) == set(node_class.RETURN_NAMES)

        mapped = node_class.MAP_PLANNED_OUTPUTS(node_class.PLAN_OUTPUTS({}, tmp_path))
        assert mapped["clustering_scatterplots"].name == "Clustering_scatterplots.pdf"
        assert "secondary_clustering_dendrograms" not in mapped


def test_drep_tables_are_described_with_the_names_drep_sees() -> None:
    node_class = _node_class("drep_dereplicate")
    assert node_class._genome_names({"genome_identifiers": ["s1", "s2.fna"]}, ["a.fa", "b.fa"]) == ["s1.fasta", "s2.fna"]
    assert node_class._genome_names({}, ["in/bin 1.fa", "in/s+a(2).fna"]) == ["bin_1.fa", "s_a_2_.fna"]
    for name in ("genomeInfo", "extra_weight_table"):
        text = node_class.INPUT_TYPES()["optional"][name][1]["description"]
        assert ".fasta is added to a name that does not end in .fasta, .fa or .fna" in text
        assert "every character other than a letter, a digit, _, - or . becomes _" in text


def test_drep_compare_returns_its_files_by_name(tmp_path: Path) -> None:
    node_class = _node_class("drep_compare")

    class Context:
        async def run_command(self, _command: str, **_kwargs: object) -> dict[str, object]:
            for path in node_class.PLAN_OUTPUTS({}, tmp_path):
                path.write_text("", encoding="utf-8")
            return {"returncode": 0, "stdout": "", "stderr": ""}

    result = asyncio.run(
        node_class().run(genomes=["a.fa", "b.fa"], context=Context(), output_dir=str(tmp_path))
    )

    assert {name: Path(path).name for name, path in result["outputs"].items()} == {
        "log": "log.txt",
        "warnings": "warnings.txt",
        "primary_clustering_dendrogram": "Primary_clustering_dendrogram.pdf",
        "clustering_scatterplots": "Clustering_scatterplots.pdf",
    }


def test_cami_amber_renders_evaluation_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cami_amber")
    info = shared_builtin_registry().object_info()["cami_amber"]

    assert info["output"] == ["HTML_REPORT", "TSV", "TSV", "TSV"]
    assert info["output_name"] == ["html", "result", "metrics_genome", "metrics_bin"]
    assert info["input"]["required"]["gold_standard_file"][0] == "TSV"
    assert info["input"]["required"]["binning_files"][1]["multiple"] is True
    assert info["input"]["optional"]["ncbi_mode"][1]["options"] == ["none", "manual", "data"]
    assert "10.1093/gigascience/giy069" in info["citation_dois"]
    assert node_class.render_command(
        {
            "gold_standard_file": "gsa mapping.tsv",
            "binning_files": ["elated.tsv", "goofy.tsv", "naughty.tsv"],
            "labels": ["test1", "test2", "test3"],
            "filter": 1,
            "min_length": 200,
            "desc": "TEST FOR GALAXY",
            "min_completeness": [50, 70, 90],
            "max_contamination": [2],
            "remove_genomes": "unique_common.tsv",
            "remove_keyword": "circular element",
            "genome_coverage": "coverage.tsv",
            "ncbi_mode": "manual",
            "ncbi_files": ["nodes.dmp", "merged.dmp", "names.dmp"],
            "ncbi_identifiers": ["nodes.dmp", "merged.dmp", "names.dmp"],
            "output": "/work/cami_amber",
        }
    ) == (
        "mkdir -p output inputs /work/cami_amber ncbi && ln -s nodes.dmp ./ncbi/nodes.dmp && "
        "ln -s merged.dmp ./ncbi/merged.dmp && ln -s names.dmp ./ncbi/names.dmp && "
        "ln -s elated.tsv ./inputs/0.tsv && ln -s goofy.tsv ./inputs/1.tsv && ln -s naughty.tsv ./inputs/2.tsv && "
        "amber.py -g 'gsa mapping.tsv' -l test1,test2,test3 -p 1 -n 200 -d 'TEST FOR GALAXY' "
        "--min_completeness 50,70,90 --max_contamination 2 -r unique_common.tsv -k 'circular element' "
        "--genome_coverage coverage.tsv --ncbi_dir ncbi -o output inputs/0.tsv inputs/1.tsv inputs/2.tsv && "
        "cp output/heatmap_bar.png /work/cami_amber/heatmap_bar.png && cp output/index.html /work/cami_amber/index.html && "
        "cp output/results.tsv /work/cami_amber/results.tsv && "
        "if [ -f output/genome_metrics_cami1.tsv ]; then "
        "cp output/genome_metrics_cami1.tsv /work/cami_amber/genome_metrics_cami1.tsv; fi && "
        "cp output/bin_metrics.tsv /work/cami_amber/bin_metrics.tsv"
    )
    assert node_class.render_command(
        {
            "gold_standard_file": "gold.tsv",
            "binning_files": ["bin1.tsv", "bin2.tsv"],
            "ncbi_mode": "data",
            "ncbi_dir": "/ref/ncbi-taxonomy",
            "output": "/work/cami_amber",
        }
    ) == (
        "mkdir -p output inputs /work/cami_amber && ln -s bin1.tsv ./inputs/0.tsv && ln -s bin2.tsv ./inputs/1.tsv && "
        "amber.py -g gold.tsv -p 0 --ncbi_dir /ref/ncbi-taxonomy -o output inputs/0.tsv inputs/1.tsv && "
        "cp output/heatmap_bar.png /work/cami_amber/heatmap_bar.png && cp output/index.html /work/cami_amber/index.html && "
        "cp output/results.tsv /work/cami_amber/results.tsv && "
        "if [ -f output/genome_metrics_cami1.tsv ]; then "
        "cp output/genome_metrics_cami1.tsv /work/cami_amber/genome_metrics_cami1.tsv; fi && "
        "cp output/bin_metrics.tsv /work/cami_amber/bin_metrics.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cami_amber" / "index.html",
        tmp_path / "cami_amber" / "results.tsv",
        tmp_path / "cami_amber" / "genome_metrics_cami1.tsv",
        tmp_path / "cami_amber" / "bin_metrics.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "gold_standard_file is required"
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv"}) == "at least one binning file is required"
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "binning_files": ["bin.tsv"], "labels": ["a", "b"]}) == (
        "labels count must match binning_files count"
    )
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "binning_files": ["bin.tsv"], "filter": -1}) == "filter must be >= 0"
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "binning_files": ["bin.tsv"], "min_completeness": [50, 101]}) == (
        "min_completeness values must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "binning_files": ["bin.tsv"], "ncbi_mode": "manual"}) == (
        "ncbi_files are required when ncbi_mode is manual"
    )
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "binning_files": ["bin.tsv"], "ncbi_mode": "data"}) == (
        "ncbi_dir is required when ncbi_mode is data"
    )
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "binning_files": ["bin.tsv"]}) is True


def test_cami_amber_add_renders_length_column_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cami_amber_add")
    info = shared_builtin_registry().object_info()["cami_amber_add"]

    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["file"]
    assert info["input"]["required"]["gold_standard_file"][0] == "TSV"
    assert info["input"]["required"]["fasta_file"][0] == "FILE"
    assert "10.1093/gigascience/giy069" in info["citation_dois"]
    assert node_class.render_command(
        {
            "gold_standard_file": "gold standard.tsv",
            "gold_standard_identifier": "Gold Standard 1.tsv",
            "fasta_file": "reads file.fa.gz",
            "fasta_identifier": "reads 1.fa.gz",
            "output": "/work/cami_amber_add",
        }
    ) == (
        "mkdir -p /work/cami_amber_add && ln -s 'gold standard.tsv' Gold_Standard_1.tsv && "
        "ln -s 'reads file.fa.gz' reads_1.fa.gz && add_length_column.py -g Gold_Standard_1.tsv -f reads_1.fa.gz "
        "> /work/cami_amber_add/gold_standard_file.tsv"
    )
    assert node_class.render_command(
        {
            "gold_standard_file": "gold.tsv",
            "fasta_file": "reads.fastq",
            "output": "/work/cami_amber_add",
        }
    ) == (
        "mkdir -p /work/cami_amber_add && ln -s gold.tsv gold.tsv && ln -s reads.fastq reads.fastq && "
        "add_length_column.py -g gold.tsv -f reads.fastq > /work/cami_amber_add/gold_standard_file.tsv"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "cami_amber_add" / "gold_standard_file.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "gold_standard_file is required"
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv"}) == "fasta_file is required"
    assert node_class.VALIDATE_INPUTS({"gold_standard_file": "gold.tsv", "fasta_file": "reads.fa.gz"}) is True


def test_cami_amber_convert_renders_biobox_conversion_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("cami_amber_convert")
    info = shared_builtin_registry().object_info()["cami_amber_convert"]

    assert info["output"] == ["TSV", "DIRECTORY"]
    assert info["output_name"] == ["binning_file", "binning_collection"]
    assert info["input"]["required"]["files"][0] == "FASTA"
    assert info["input"]["required"]["files"][1]["multiple"] is True
    assert info["input"]["required"]["work"][1]["options"] == ["single", "all"]
    assert "10.1093/gigascience/giy069" in info["citation_dois"]
    assert node_class.render_command(
        {
            "work": "single",
            "files": ["test add1.fasta", "test_add2.fasta"],
            "file_identifiers": ["test add1.fasta", "test_add2.fasta"],
            "output": "/work/cami_amber_convert",
        }
    ) == (
        "mkdir -p output /work/cami_amber_convert && ln -s 'test add1.fasta' test_add1.fasta && "
        "ln -s test_add2.fasta test_add2.fasta && convert_fasta_bins_to_biobox_format.py -o output/test_add1.tsv "
        "test_add1.fasta && convert_fasta_bins_to_biobox_format.py -o output/test_add2.tsv test_add2.fasta && "
        "cp -r output /work/cami_amber_convert/binning_collection"
    )
    assert node_class.render_command(
        {
            "work": "all",
            "files": ["test_add1.fasta", "test_add2.fasta"],
            "output": "/work/cami_amber_convert",
        }
    ) == (
        "mkdir -p output /work/cami_amber_convert && ln -s test_add1.fasta test_add1.fasta && "
        "ln -s test_add2.fasta test_add2.fasta && convert_fasta_bins_to_biobox_format.py -o output/binning.tsv "
        "test_add1.fasta test_add2.fasta && cp output/binning.tsv /work/cami_amber_convert/binning.tsv"
    )
    assert node_class.PLAN_OUTPUTS({"work": "all"}, tmp_path) == [
        tmp_path / "cami_amber_convert" / "binning.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"work": "single", "files": ["test_add1.fasta", "test_add2.fasta"]}, tmp_path) == [
        tmp_path / "cami_amber_convert" / "binning_collection",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "at least one FASTA file is required"
    assert node_class.VALIDATE_INPUTS({"files": ["a.fa"], "work": "bad"}) == "work must be one of: single, all"
    assert node_class.VALIDATE_INPUTS({"files": ["a.fa"], "work": "single", "file_identifiers": ["a", "b"]}) == (
        "file_identifiers count must match files count"
    )
    assert node_class.VALIDATE_INPUTS({"files": ["a.fa"], "work": "single"}) is True


def test_metabat2_renders_binning_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("metabat2")
    info = shared_builtin_registry().object_info()["metabat2"]

    assert info["output"] == ["DIRECTORY", "TSV", "DIRECTORY", "FASTA", "FASTA", "FASTA", "TXT"]
    assert info["output_name"] == ["bins", "bin_saveCls", "bin_onlyLabel", "lowDepth", "tooShort", "unbinned", "process_log"]
    assert info["input"]["required"]["inFile"][0] == "FASTA"
    assert info["input"]["optional"]["base_coverage_depth"][1]["options"] == ["no", "yes"]
    assert info["input"]["optional"]["extra_outputs"][1]["options"] == ["lowDepth", "tooShort", "unbinned", "log"]
    assert "10.7717/peerj.7359" in info["citation_dois"]
    assert node_class.render_command(
        {
            "inFile": "assembly.fa.gz",
            "base_coverage_depth": "yes",
            "abdFile": "depth.tsv",
            "seed": 345678,
            "extra_outputs": ["lowDepth", "tooShort", "unbinned", "log"],
            "threads": 12,
            "output": "/work/metabat2",
        }
    ) == (
        "mkdir -p bins /work/metabat2 && metabat2 --inFile assembly.fa.gz --outFile bins/bin --abdFile depth.tsv --minContig 2500 "
        "--minSmallContig 1000 --maxP 95 --minS 60 --maxEdges 200 --pTNF 0 --minRecruitingSize 10 --minCV 1.0 "
        "--minCVSum 1.0 --seed 345678 --minClsSize 200000 --numThreads ${GALAXY_SLOTS:-12} --unbinned "
        "> process_log.txt && mv process_log.txt /work/metabat2/process_log.txt && "
        "mkdir -p /work/metabat2/bins && "
        "for bin in bins/bin.[0-9]*.fa; do [ ! -e \"$bin\" ] || cp \"$bin\" /work/metabat2/bins/ || exit 1; done && "
        "cp bins/bin.lowDepth.fa /work/metabat2/bin.lowDepth.fa && cp bins/bin.tooShort.fa /work/metabat2/bin.tooShort.fa && "
        "cp bins/bin.unbinned.fa /work/metabat2/bin.unbinned.fa"
    )
    assert node_class.render_command(
        {
            "inFile": "assembly.fa",
            "base_coverage_depth": "yes",
            "abdFile": "depth matrix.tsv",
            "minCV": 0.1,
            "minCVSum": 0.2,
            "saveCls": True,
            "fullHeader": True,
            "output": "/work/metabat2",
        }
    ) == (
        "mkdir -p bins /work/metabat2 && metabat2 --inFile assembly.fa --outFile bins/bin --abdFile 'depth matrix.tsv' "
        "--minContig 2500 --minSmallContig 1000 --maxP 95 --minS 60 --maxEdges 200 --pTNF 0 --minRecruitingSize 10 "
        "--minCV 0.1 --minCVSum 0.2 --seed 0 --minClsSize 200000 --numThreads ${GALAXY_SLOTS:-4} --fullHeader "
        "--saveCls --noBinOut > process_log.txt && cp bins/bin.MemberMatrix.txt /work/metabat2/bin.MemberMatrix.txt"
    )
    only_label = node_class.render_command(
        {
            "inFile": "assembly.fa",
            "base_coverage_depth": "yes",
            "cvExt": "coverage.tsv",
            "onlyLabel": True,
            "noAdd": True,
            "output": "/work/metabat2",
        }
    )
    assert only_label.startswith(
        "mkdir -p bins /work/metabat2 && metabat2 --inFile assembly.fa --outFile bins/bin --abdFile coverage.tsv --cvExt "
        "--minContig 2500 --minSmallContig 1000 --maxP 95 --minS 60 --maxEdges 200 --pTNF 0 --noAdd"
    )
    # PLAN_OUTPUTS makes the node folder and nothing below it, so the copy makes the bin folder itself.
    assert only_label.endswith(
        "mkdir -p /work/metabat2/bin_onlyLabel && "
        "for bin in bins/bin.[0-9]*; do [ ! -e \"$bin\" ] || cp \"$bin\" /work/metabat2/bin_onlyLabel/ || exit 1; done"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "metabat2" / "bins",
    ]
    assert node_class.PLAN_OUTPUTS({"saveCls": True}, tmp_path) == [
        tmp_path / "metabat2" / "bin.MemberMatrix.txt",
    ]
    assert node_class.PLAN_OUTPUTS({"onlyLabel": True}, tmp_path) == [
        tmp_path / "metabat2" / "bin_onlyLabel",
    ]
    assert node_class.PLAN_OUTPUTS({"extra_outputs": ["lowDepth", "tooShort", "unbinned", "log"]}, tmp_path) == [
        tmp_path / "metabat2" / "bins",
        tmp_path / "metabat2" / "bin.lowDepth.fa",
        tmp_path / "metabat2" / "bin.tooShort.fa",
        tmp_path / "metabat2" / "bin.unbinned.fa",
        tmp_path / "metabat2" / "process_log.txt",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "inFile is required"
    assert node_class.VALIDATE_INPUTS({"inFile": "assembly.fa", "base_coverage_depth": "yes"}) == (
        "abdFile or cvExt is required when base_coverage_depth is yes"
    )
    assert node_class.VALIDATE_INPUTS({"inFile": "assembly.fa", "saveCls": True, "onlyLabel": True}) == (
        "saveCls and onlyLabel cannot both be enabled"
    )
    assert node_class.VALIDATE_INPUTS({"inFile": "assembly.fa", "minContig": 1000}) == "minContig must be >= 1500"
    assert node_class.VALIDATE_INPUTS({"inFile": "assembly.fa", "maxP": 101}) == "maxP must be between 1 and 99"
    assert node_class.VALIDATE_INPUTS({"inFile": "assembly.fa"}) is True


def test_metabat2_jgi_depths_renders_contig_depth_command_outputs_and_validation(tmp_path: Path) -> None:
    node_class = _node_class("metabat2_jgi_summarize_bam_contig_depths")
    info = shared_builtin_registry().object_info()["metabat2_jgi_summarize_bam_contig_depths"]

    assert info["output"] == ["TSV", "FASTA", "TSV", "TSV", "TSV", "DIRECTORY"]
    assert info["output_name"] == [
        "outputDepth", "outputPairedContigs", "outputGC", "outputReadStats", "outputKmers", "depthFiles",
    ]
    assert info["input"]["required"]["mode_type"][1]["options"] == ["individual", "co"]
    assert info["input"]["optional"]["use_reference"][1]["options"] == ["no", "yes"]
    assert "10.7717/peerj.7359" in info["citation_dois"]
    assert node_class.render_command(
        {
            "mode_type": "individual",
            "bam_indiv_input": "sample.bam",
            "percentIdentity": 95,
            "output_paired_contigs": True,
            "noIntraDepthVariance": True,
            "showDepth": True,
            "minMapQual": 20,
            "weightMapQual": 0.5,
            "includeEdgeBases": True,
            "maxEdgeBases": 100,
            "use_reference": "yes",
            "reference_source": "history",
            "referenceFasta": "reference.fa",
            "gcWindow": 250,
            "shredLength": 12000,
            "shredDepth": 8,
            "minContigLength": 1000,
            "minContigDepth": 0.2,
            "output": "/work/metabat2_depths",
        }
    ) == (
        "mkdir -p /work/metabat2_depths && mkdir -p /work/metabat2_depths/bam/1 && "
        "ln -s sample.bam /work/metabat2_depths/bam/1/sample.bam && "
        "jgi_summarize_bam_contig_depths --outputDepth /work/metabat2_depths/outputDepth.tsv "
        "--percentIdentity 95 --pairedContigs /work/metabat2_depths/outputPairedContigs.tsv --noIntraDepthVariance --showDepth "
        "--minMapQual 20 --weightMapQual 0.5 --includeEdgeBases --maxEdgeBases 100 --referenceFasta reference.fa "
        "--outputGC /work/metabat2_depths/outputGC.tsv --gcWindow 250 --outputReadStats /work/metabat2_depths/outputReadStats.tsv "
        "--outputKmers /work/metabat2_depths/outputKmers.tsv --shredLength 12000 --shredDepth 8 --minContigLength 1000 "
        "--minContigDepth 0.2 /work/metabat2_depths/bam/1/sample.bam && "
        # Planning makes the node's own folder and none below it, so the depth folder is made after the tool.
        "mkdir -p /work/metabat2_depths/per_base_depth && "
        "mv /work/metabat2_depths/bam/1/sample.bam.depth /work/metabat2_depths/per_base_depth/1_sample.bam.depth"
    )
    assert node_class.render_command(
        {
            "mode_type": "co",
            "bam_co_inputs": ["a.bam", "b.bam"],
            "use_reference": "yes",
            "reference_source": "cached",
            "referenceFasta": "/refs/ref.fa",
            "output": "/work/metabat2_depths",
        }
    ) == (
        "mkdir -p /work/metabat2_depths && jgi_summarize_bam_contig_depths --outputDepth /work/metabat2_depths/outputDepth.tsv "
        "--percentIdentity 97 --minMapQual 0 --weightMapQual 0.0 --maxEdgeBases 75 --referenceFasta /refs/ref.fa "
        "--outputGC /work/metabat2_depths/outputGC.tsv --gcWindow 100 --outputReadStats /work/metabat2_depths/outputReadStats.tsv "
        "--outputKmers /work/metabat2_depths/outputKmers.tsv --shredLength 16000 --shredDepth 5 --minContigLength 1 "
        "--minContigDepth 0.0 a.bam b.bam"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "metabat2_jgi_summarize_bam_contig_depths" / "outputDepth.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"output_paired_contigs": True, "use_reference": "yes"}, tmp_path) == [
        tmp_path / "metabat2_jgi_summarize_bam_contig_depths" / "outputDepth.tsv",
        tmp_path / "metabat2_jgi_summarize_bam_contig_depths" / "outputPairedContigs.tsv",
        tmp_path / "metabat2_jgi_summarize_bam_contig_depths" / "outputGC.tsv",
        tmp_path / "metabat2_jgi_summarize_bam_contig_depths" / "outputReadStats.tsv",
        tmp_path / "metabat2_jgi_summarize_bam_contig_depths" / "outputKmers.tsv",
    ]
    assert node_class.VALIDATE_INPUTS({}) == "mode_type must be one of: individual, co"
    assert node_class.VALIDATE_INPUTS({"mode_type": "individual"}) == "bam_indiv_input is required for individual mode"
    assert node_class.VALIDATE_INPUTS({"mode_type": "co"}) == "at least one BAM is required for co mode"
    assert node_class.VALIDATE_INPUTS({"mode_type": "individual", "bam_indiv_input": "a.bam", "use_reference": "yes"}) == (
        "referenceFasta is required when use_reference is yes"
    )
    assert node_class.VALIDATE_INPUTS({"mode_type": "individual", "bam_indiv_input": "a.bam", "percentIdentity": 101}) == (
        "percentIdentity must be between 0 and 100"
    )
    assert node_class.VALIDATE_INPUTS({"mode_type": "individual", "bam_indiv_input": "a.bam"}) is True


def test_cami_amber_does_not_require_genome_metrics_a_taxonomic_run_never_writes(tmp_path: Path) -> None:
    node_class = _node_class("cami_amber")
    planned = node_class.PLAN_OUTPUTS({}, tmp_path)

    required = node_class.REQUIRED_OUTPUT_PATHS({}, planned)

    assert [path.name for path in required] == ["index.html", "results.tsv", "bin_metrics.tsv"]
