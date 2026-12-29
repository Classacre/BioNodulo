from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_biom_summarize_table_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["biom_summarize_table"]

    assert info["display_name"] == "BIOM summarize table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Summarize sample or observation data in a BIOM table."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "BIOM",
        "biom-format",
        "biom_summarize_table",
        "biom summarize-table",
        "summarize sample data",
        "summarize observation data",
        "microbiome table summary",
    ]
    assert info["output"] == ["TXT"]
    assert info["output_name"] == ["output_fp"]
    assert info["required_executables"] == ["biom"]
    assert info["required_conda_packages"] == ["biom-format"]
    assert info["documentation_url"] == "https://biom-format.org/documentation/summarizing_biom_tables.html"
    assert info["citation_dois"] == ["10.1186/2047-217X-1-7"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/2047-217X-1-7"]
    assert info["citation_text"] == "The Biological Observation Matrix (BIOM) format."
    assert info["version"] == "2.1.17+galaxy0"
    assert info["input"]["required"]["input_fp"][0] == "FILE"
    assert info["input"]["optional"]["qualitative"][1]["default"] is True
    assert info["input"]["optional"]["observations"][1]["default"] is True


def test_biom_summarize_table_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biom_summarize_table")

    assert node_class.render_command(
        {
            "input_fp": "input abundance.biom",
            "output": "/work/biom_summarize_table",
        }
    ) == (
        "biom summarize-table --input-fp 'input abundance.biom' "
        "--output-fp /work/biom_summarize_table/output.txt --qualitative --observations"
    )
    assert node_class.render_command(
        {
            "input_fp": "input_abundance_1.biom1",
            "qualitative": False,
            "observations": False,
            "output": "/work/biom_summarize_table",
        }
    ) == "biom summarize-table --input-fp input_abundance_1.biom1 --output-fp /work/biom_summarize_table/output.txt"
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biom_summarize_table" / "output.txt",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_fp is required"
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom"}) is True


def test_biom_normalize_table_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["biom_normalize_table"]

    assert info["display_name"] == "BIOM normalize table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Normalize a BIOM table."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "BIOM",
        "biom-format",
        "biom_normalize_table",
        "biom normalize-table",
        "relative abundance",
        "presence absence",
        "normalize microbiome table",
    ]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_fp"]
    assert info["required_executables"] == ["biom"]
    assert info["required_conda_packages"] == ["biom-format"]
    assert info["documentation_url"] == "https://github.com/biocore/biom-format/blob/2.1.17/biom/cli/table_normalizer.py"
    assert info["citation_dois"] == ["10.1186/2047-217X-1-7"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/2047-217X-1-7"]
    assert info["citation_text"] == "The Biological Observation Matrix (BIOM) format."
    assert info["version"] == "2.1.17+galaxy0"
    assert info["input"]["required"]["input_fp"][0] == "FILE"
    assert info["input"]["optional"]["relative_abund"][1]["default"] is True
    assert info["input"]["optional"]["presence_absence"][1]["default"] is False
    assert info["input"]["optional"]["axis"][1]["default"] == "sample"
    assert info["input"]["optional"]["axis"][1]["options"] == ["sample", "observation"]


def test_biom_normalize_table_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biom_normalize_table")

    assert node_class.render_command(
        {
            "input_fp": "input abundance.biom",
            "output": "/work/biom_normalize_table",
        }
    ) == (
        "biom normalize-table --input-fp 'input abundance.biom' "
        "--output-fp /work/biom_normalize_table/output.biom --relative-abund --axis sample"
    )
    assert node_class.render_command(
        {
            "input_fp": "input_abundance_1.biom1",
            "relative_abund": False,
            "presence_absence": True,
            "axis": "observation",
            "output": "/work/biom_normalize_table",
        }
    ) == (
        "biom normalize-table --input-fp input_abundance_1.biom1 "
        "--output-fp /work/biom_normalize_table/output.biom --presence-absence --axis observation"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biom_normalize_table" / "output.biom",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_fp is required"
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom", "axis": "bad"}) == (
        "axis must be one of: sample, observation"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_fp": "table.biom", "relative_abund": False, "presence_absence": False}
    ) == "At least one normalization mode must be enabled"
    assert "cannot both be on" in node_class.VALIDATE_INPUTS(
        {"input_fp": "table.biom", "relative_abund": True, "presence_absence": True}
    )
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom", "axis": "sample"}) is True


def test_biom_subset_table_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["biom_subset_table"]

    assert info["display_name"] == "BIOM subset table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Subset a BIOM table by sample or observation IDs."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "BIOM",
        "biom-format",
        "biom_subset_table",
        "biom subset-table",
        "sample IDs",
        "observation IDs",
        "subset microbiome table",
    ]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_fp"]
    assert info["required_executables"] == ["biom"]
    assert info["required_conda_packages"] == ["biom-format"]
    assert info["documentation_url"] == "https://github.com/biocore/biom-format/blob/2.1.17/biom/cli/table_subsetter.py"
    assert info["citation_dois"] == ["10.1186/2047-217X-1-7"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/2047-217X-1-7"]
    assert info["citation_text"] == "The Biological Observation Matrix (BIOM) format."
    assert info["version"] == "2.1.17+galaxy0"
    assert info["input"]["required"]["input_json_fp"][0] == "FILE"
    assert info["input"]["required"]["ids"][0] == "FILE"
    assert info["input"]["optional"]["axis"][1]["default"] == "sample"
    assert info["input"]["optional"]["axis"][1]["options"] == ["sample", "observation"]


def test_biom_subset_table_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biom_subset_table")

    assert node_class.render_command(
        {
            "input_json_fp": "input abundance.biom",
            "ids": "sample ids.txt",
            "output": "/work/biom_subset_table",
        }
    ) == (
        "biom subset-table --input-json-fp 'input abundance.biom' "
        "--output-fp /work/biom_subset_table/output.biom --axis sample --ids 'sample ids.txt'"
    )
    assert node_class.render_command(
        {
            "input_json_fp": "input_abundance_1.biom1",
            "axis": "observation",
            "ids": "observation_subsetting",
            "output": "/work/biom_subset_table",
        }
    ) == (
        "biom subset-table --input-json-fp input_abundance_1.biom1 "
        "--output-fp /work/biom_subset_table/output.biom --axis observation --ids observation_subsetting"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biom_subset_table" / "output.biom",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_json_fp is required"
    assert node_class.VALIDATE_INPUTS({"input_json_fp": "table.biom"}) == "ids is required"
    assert node_class.VALIDATE_INPUTS({"input_json_fp": "table.biom", "ids": "ids.txt", "axis": "bad"}) == (
        "axis must be one of: sample, observation"
    )
    assert node_class.VALIDATE_INPUTS({"input_json_fp": "table.biom", "ids": "ids.txt"}) is True


def test_biom_from_uc_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["biom_from_uc"]

    assert info["display_name"] == "BIOM from UC"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Create a BIOM table from a vsearch, uclust, or usearch UC file."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "BIOM",
        "biom-format",
        "biom_from_uc",
        "biom from-uc",
        "UC file",
        "vsearch",
        "uclust",
        "usearch",
    ]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_fp"]
    assert info["required_executables"] == ["biom"]
    assert info["required_conda_packages"] == ["biom-format"]
    assert info["documentation_url"] == "https://github.com/biocore/biom-format/blob/2.1.17/biom/cli/uc_processor.py"
    assert info["citation_dois"] == ["10.1186/2047-217X-1-7"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/2047-217X-1-7"]
    assert info["citation_text"] == "The Biological Observation Matrix (BIOM) format."
    assert info["version"] == "2.1.17+galaxy0"
    assert info["input"]["required"]["input_fp"][0] == "FILE"
    assert info["input"]["optional"]["rep_set_fp"][0] == "FASTA"
    assert info["input"]["optional"]["rep_set_fp"][1]["default"] == ""


def test_biom_from_uc_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biom_from_uc")

    assert node_class.render_command(
        {
            "input_fp": "uc table.uc",
            "output": "/work/biom_from_uc",
        }
    ) == "biom from-uc --input-fp 'uc table.uc' --output-fp /work/biom_from_uc/output.biom"
    assert node_class.render_command(
        {
            "input_fp": "uc_table.uc",
            "rep_set_fp": "representative sequences.fasta",
            "output": "/work/biom_from_uc",
        }
    ) == (
        "biom from-uc --input-fp uc_table.uc --output-fp /work/biom_from_uc/output.biom "
        "--rep-set-fp 'representative sequences.fasta'"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biom_from_uc" / "output.biom",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_fp is required"
    assert node_class.VALIDATE_INPUTS({"input_fp": "uc_table.uc"}) is True


def test_biom_add_metadata_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["biom_add_metadata"]

    assert info["display_name"] == "BIOM add metadata"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Add sample and/or observation metadata to a BIOM table."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "BIOM",
        "biom-format",
        "biom_add_metadata",
        "biom add-metadata",
        "sample metadata",
        "observation metadata",
        "taxonomy metadata",
    ]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_fp"]
    assert info["required_executables"] == ["biom"]
    assert info["required_conda_packages"] == ["biom-format"]
    assert info["documentation_url"] == "https://biom-format.org/documentation/adding_metadata.html"
    assert info["citation_dois"] == ["10.1186/2047-217X-1-7"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/2047-217X-1-7"]
    assert info["citation_text"] == "The Biological Observation Matrix (BIOM) format."
    assert info["version"] == "2.1.17+galaxy0"
    assert info["input"]["required"]["input_fp"][0] == "FILE"
    assert info["input"]["optional"]["sample_metadata_fp"][0] == "TSV"
    assert info["input"]["optional"]["observation_metadata_fp"][0] == "TSV"
    assert info["input"]["optional"]["sc_separated"][1]["default"] == ""
    assert info["input"]["optional"]["output_as_json"][1]["default"] is True


def test_biom_add_metadata_renders_command_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biom_add_metadata")

    assert node_class.render_command(
        {
            "input_fp": "input abundance.biom",
            "observation_metadata_fp": "input taxonomy.tsv",
            "sc_separated": "taxonomy",
            "output": "/work/biom_add_metadata",
        }
    ) == (
        "biom add-metadata --input-fp 'input abundance.biom' "
        "--output-fp /work/biom_add_metadata/output.biom "
        "--observation-metadata-fp 'input taxonomy.tsv' --sc-separated taxonomy --output-as-json"
    )
    assert node_class.render_command(
        {
            "input_fp": "table.biom",
            "sample_metadata_fp": "sample metadata.tsv",
            "observation_metadata_fp": "observation metadata.tsv",
            "sc_separated": "taxonomy",
            "sc_pipe_separated": "functional_categories",
            "int_fields": "DaysSinceStart",
            "float_fields": "pH",
            "sample_header": "SampleID,BarcodeSequence",
            "observation_header": "OTUID,taxonomy",
            "output_as_json": False,
            "output": "/work/biom_add_metadata",
        }
    ) == (
        "biom add-metadata --input-fp table.biom --output-fp /work/biom_add_metadata/output.h5 "
        "--sample-metadata-fp 'sample metadata.tsv' --observation-metadata-fp 'observation metadata.tsv' "
        "--sc-separated taxonomy --sc-pipe-separated functional_categories --int-fields DaysSinceStart "
        "--float-fields pH --sample-header SampleID,BarcodeSequence --observation-header OTUID,taxonomy"
    )
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "biom_add_metadata" / "output.biom",
    ]
    assert node_class.PLAN_OUTPUTS({"output_as_json": False}, tmp_path) == [
        tmp_path / "biom_add_metadata" / "output.h5",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_fp is required"
    assert "sample_metadata_fp" in node_class.VALIDATE_INPUTS({"input_fp": "table.biom"})
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom", "sample_metadata_fp": "samples.tsv"}) is True


def test_biom_convert_exposes_galaxy_metadata_and_doi() -> None:
    info = shared_builtin_registry().object_info()["biom_convert"]

    assert info["display_name"] == "BIOM convert"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Convert between BIOM table formats and tabular text."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "BIOM",
        "biom-format",
        "biom_convert",
        "biom convert",
        "BIOM1",
        "BIOM2",
        "HDF5",
        "TSV-formatted table",
    ]
    assert info["output"] == ["FILE"]
    assert info["output_name"] == ["output_fp"]
    assert info["required_executables"] == ["biom"]
    assert info["required_conda_packages"] == ["biom-format"]
    assert info["documentation_url"] == "https://biom-format.org/documentation/biom_conversion.html"
    assert info["citation_dois"] == ["10.1186/2047-217X-1-7"]
    assert info["citation_urls"] == ["https://doi.org/10.1186/2047-217X-1-7"]
    assert info["citation_text"] == "The Biological Observation Matrix (BIOM) format."
    assert info["version"] == "2.1.17+galaxy0"
    assert info["input"]["required"]["input_fp"][0] == "FILE"
    assert info["input"]["optional"]["input_type"][1]["default"] == "tsv"
    assert info["input"]["optional"]["input_type"][1]["options"] == ["tsv", "biom"]
    assert info["input"]["optional"]["process_obs_metadata"][1]["options"] == ["", "taxonomy", "naive", "sc_separated"]
    assert info["input"]["optional"]["output_type"][1]["default"] == "biom"
    assert info["input"]["optional"]["output_type"][1]["options"] == ["tsv", "biom"]
    assert info["input"]["optional"]["biom_type"][1]["default"] == "json"
    assert info["input"]["optional"]["biom_type"][1]["options"] == ["json", "hdf5"]
    assert info["input"]["optional"]["table_type"][1]["options"] == [
        "OTU table",
        "Pathway table",
        "Function table",
        "Ortholog table",
        "Gene table",
        "Metabolite table",
        "Taxon table",
        "Table",
        "keep",
    ]


def test_biom_convert_renders_commands_outputs_and_validates(tmp_path: Path) -> None:
    node_class = _node_class("biom_convert")

    assert node_class.render_command(
        {
            "input_fp": "input abundance taxonomy.tsv",
            "input_type": "tsv",
            "process_obs_metadata": "taxonomy",
            "output_type": "biom",
            "table_type": "OTU table",
            "biom_type": "json",
            "observation_metadata_fp": "observation metadata.tsv",
            "output": "/work/biom_convert",
        }
    ) == (
        "sed '1s/^\\([^#].*\\)/#\\1/' 'input abundance taxonomy.tsv' > input && "
        "biom convert --input-fp input --output-fp /work/biom_convert/output.biom "
        "--process-obs-metadata taxonomy --table-type 'OTU table' --to-json "
        "--observation-metadata-fp 'observation metadata.tsv'"
    )
    assert node_class.render_command(
        {
            "input_fp": "input_abundance_1.biom1",
            "input_type": "biom",
            "output_type": "tsv",
            "header_key": "taxonomy",
            "output_metadata_id": "Consensus Lineage",
            "tsv_metadata_formatter": "sc_separated",
            "output": "/work/biom_convert",
        }
    ) == (
        "ln -s input_abundance_1.biom1 input && "
        "biom convert --input-fp input --output-fp /work/biom_convert/output.tsv "
        "--to-tsv --header-key taxonomy --output-metadata-id 'Consensus Lineage' "
        "--tsv-metadata-formatter sc_separated"
    )
    assert node_class.render_command(
        {
            "input_fp": "input_abundance_1.biom1",
            "input_type": "biom",
            "output_type": "biom",
            "table_type": "Function table",
            "biom_type": "hdf5",
            "collapsed_samples": True,
            "collapsed_observations": True,
            "sample_metadata_fp": "sample metadata.tsv",
            "output": "/work/biom_convert",
        }
    ) == (
        "ln -s input_abundance_1.biom1 input && "
        "biom convert --input-fp input --output-fp /work/biom_convert/output.h5 "
        "--table-type 'Function table' --to-hdf5 --collapsed-samples --collapsed-observations "
        "--sample-metadata-fp 'sample metadata.tsv'"
    )
    assert "observation_metadata_fp" in node_class.VALIDATE_INPUTS(
        {"input_fp": "table.biom", "input_type": "biom", "observation_metadata_fp": "observation metadata.tsv"}
    )
    assert node_class.PLAN_OUTPUTS({"output_type": "tsv"}, tmp_path) == [
        tmp_path / "biom_convert" / "output.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"output_type": "biom", "biom_type": "json"}, tmp_path) == [
        tmp_path / "biom_convert" / "output.biom",
    ]
    assert node_class.PLAN_OUTPUTS({"output_type": "biom", "biom_type": "hdf5"}, tmp_path) == [
        tmp_path / "biom_convert" / "output.h5",
    ]

    assert node_class.VALIDATE_INPUTS({}) == "input_fp is required"
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.tsv", "input_type": "bad"}) == (
        "input_type must be one of: tsv, biom"
    )
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.tsv", "process_obs_metadata": "bad"}) == (
        "process_obs_metadata must be one of: , taxonomy, naive, sc_separated"
    )
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom", "output_type": "bad"}) == (
        "output_type must be one of: tsv, biom"
    )
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom", "output_type": "biom", "biom_type": "bad"}) == (
        "biom_type must be one of: json, hdf5"
    )
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom", "output_type": "biom", "table_type": "bad"}) == (
        "table_type must be one of: OTU table, Pathway table, Function table, Ortholog table, Gene table, "
        "Metabolite table, Taxon table, Table, keep"
    )
    assert node_class.VALIDATE_INPUTS({"input_fp": "table.biom"}) is True


def test_biom_subset_table_reads_an_hdf5_table_as_hdf5(tmp_path: Path) -> None:
    node_class = _node_class("biom_subset_table")
    table = tmp_path / "table.biom"
    table.write_bytes(b"\x89HDF\r\n\x1a\n" + bytes(32))

    command = node_class.render_command({"input_json_fp": str(table), "ids": "ids.txt", "output": "/work/subset"})

    assert "--input-hdf5-fp" in command
    assert "--input-json-fp" not in command
