from __future__ import annotations

from pathlib import Path

from tests.galaxy_parity._helpers import _node_class
from tests.support.builtin_registry import shared_builtin_registry


def test_humann_join_tables_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_join_tables"]

    assert info["display_name"] == "HUMAnN Join Tables"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Join gene, pathway, or taxonomy HUMAnN/MetaPhlAn tables into one table."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_join_tables",
        "Join merge",
        "gene table",
        "pathway table",
        "taxonomy table",
        "MetaPhlAn table",
        "multi-sample table",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["humann_join_tables"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_urls"] == [
        "https://doi.org/10.7554/eLife.65088",
        "https://doi.org/10.1371/journal.pcbi.1002358",
    ]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["inputs"][0] == "TSV"
    assert info["input"]["required"]["inputs"][1]["multiple"] is True
    assert info["input"]["required"]["inputs"][1]["description"] == (
        "Gene, pathway, or taxonomy tables to join"
    )
    assert info["input"]["optional"]["element_identifiers"][0] == "STRING"
    assert info["input"]["optional"]["element_identifiers"][1]["multiple"] is True
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_join_tables_renders_join_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("humann_join_tables")

    assert node_class.render_command(
        {
            "inputs": ["demo pathabundance.tsv", "demo/pathcoverage.tsv", "demo/metaphlan.tsv"],
            "element_identifiers": ["humann Abundance", "humann/Coverage", "MetaPhlAn taxonomy"],
            "output": "/work/humann_join_tables",
        }
    ) == (
        "mkdir tmp_dir && "
        "ln -s 'demo pathabundance.tsv' tmp_dir/humann_Abundance.tsv && "
        "ln -s demo/pathcoverage.tsv tmp_dir/humann_Coverage.tsv && "
        "ln -s demo/metaphlan.tsv tmp_dir/MetaPhlAn_taxonomy.tsv && "
        "humann_join_tables -i tmp_dir -o /work/humann_join_tables/joined_tables.tsv"
    )

    assert node_class.render_command(
        {
            "inputs": ["sample1.tsv", "sample 2.tsv", "sample3.tsv"],
            "output": "/work/humann_join_tables",
        }
    ) == (
        "mkdir tmp_dir && "
        "ln -s sample1.tsv tmp_dir/sample1.tsv && "
        "ln -s 'sample 2.tsv' tmp_dir/sample_2.tsv && "
        "ln -s sample3.tsv tmp_dir/sample3.tsv && "
        "humann_join_tables -i tmp_dir -o /work/humann_join_tables/joined_tables.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_join_tables" / "joined_tables.tsv",
    ]


def test_humann_join_tables_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_join_tables")

    assert node_class.VALIDATE_INPUTS({}) == "At least one HUMAnN or MetaPhlAn table is required"
    assert node_class.VALIDATE_INPUTS({"inputs": []}) == "At least one HUMAnN or MetaPhlAn table is required"
    assert node_class.VALIDATE_INPUTS({"inputs": ["pathabundance.tsv"]}) is True


def test_humann_renorm_table_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_renorm_table"]

    assert info["display_name"] == "HUMAnN Renormalize Table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Renormalize HUMAnN gene or pathway tables to CPM or relative abundance units."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_renorm_table",
        "Renormalize",
        "copies per million",
        "relative abundance",
        "community total",
        "levelwise total",
        "UNMAPPED",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["humann_renorm_table"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "HUMAnN gene or pathway table"
    assert info["input"]["optional"]["units"][1]["default"] == "cpm"
    assert info["input"]["optional"]["units"][1]["options"] == ["cpm", "relab"]
    assert info["input"]["optional"]["mode"][1]["default"] == "community"
    assert info["input"]["optional"]["mode"][1]["options"] == ["community", "levelwise"]
    assert info["input"]["optional"]["special"][1]["default"] is True
    assert info["input"]["optional"]["update_snames"][1]["default"] is True
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_renorm_table_renders_normalization_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("humann_renorm_table")

    assert node_class.render_command(
        {
            "input": "demo pathabundance.tsv",
            "units": "cpm",
            "mode": "community",
            "special": False,
            "update_snames": False,
            "output": "/work/humann_renorm_table",
        }
    ) == (
        "humann_renorm_table --input 'demo pathabundance.tsv' "
        "-o /work/humann_renorm_table/renormalized_table.tsv "
        "--units cpm --mode community --special n"
    )

    assert node_class.render_command(
        {
            "input": "demo_pathabundance.tsv",
            "units": "relab",
            "mode": "levelwise",
            "special": True,
            "update_snames": True,
            "output": "/work/humann_renorm_table",
        }
    ) == (
        "humann_renorm_table --input demo_pathabundance.tsv "
        "-o /work/humann_renorm_table/renormalized_table.tsv "
        "--units relab --mode levelwise --special y --update-snames"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_renorm_table" / "renormalized_table.tsv",
    ]


def test_humann_renorm_table_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_renorm_table")

    assert node_class.VALIDATE_INPUTS({}) == "HUMAnN gene or pathway table is required"
    assert node_class.VALIDATE_INPUTS({"input": "pathabundance.tsv", "units": "rpm"}) == (
        "Unsupported HUMAnN normalization units: rpm"
    )
    assert node_class.VALIDATE_INPUTS({"input": "pathabundance.tsv", "mode": "samplewise"}) == (
        "Unsupported HUMAnN normalization mode: samplewise"
    )
    assert node_class.VALIDATE_INPUTS({"input": "pathabundance.tsv"}) is True


def test_humann_split_table_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_split_table"]

    assert info["display_name"] == "HUMAnN Split Table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Split a merged HUMAnN feature table into one table per sample."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_split_table",
        "Split",
        "merged table",
        "one file per sample",
        "taxonomy index",
        "PICRUSt",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["DIRECTORY"]
    assert info["output_name"] == ["split_tables"]
    assert info["required_executables"] == ["humann_split_table"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "Merged HUMAnN gene or pathway table"
    assert info["input"]["optional"]["taxonomy_index"][0] == "INT"
    assert info["input"]["optional"]["taxonomy_index"][1]["default"] == ""
    assert info["input"]["optional"]["taxonomy_level"][1]["options"] == [
        "Kingdom",
        "Phylum",
        "Class",
        "Order",
        "Family",
        "Genus",
        "Species",
    ]
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_split_table_renders_split_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("humann_split_table")

    assert node_class.render_command(
        {
            "input": "demo joined pathabundance pathcoverage.tsv",
            "output": "/work/humann_split_table",
        }
    ) == (
        "humann_split_table --input 'demo joined pathabundance pathcoverage.tsv' "
        "-o /work/humann_split_table/split_tables"
    )

    assert node_class.render_command(
        {
            "input": "picrust_metagenome.tsv",
            "taxonomy_index": 4,
            "taxonomy_level": "Genus",
            "output": "/work/humann_split_table",
        }
    ) == (
        "humann_split_table --input picrust_metagenome.tsv -o /work/humann_split_table/split_tables "
        "--taxonomy_index 4 --taxonomy_level Genus"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_split_table" / "split_tables",
    ]


def test_humann_split_table_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_split_table")

    assert node_class.VALIDATE_INPUTS({}) == "Merged HUMAnN table is required"
    assert node_class.VALIDATE_INPUTS({"input": "merged.tsv", "taxonomy_level": "Strain"}) == (
        "Unsupported HUMAnN taxonomy level: Strain"
    )
    assert node_class.VALIDATE_INPUTS({"input": "merged.tsv", "taxonomy_index": "gene"}) == (
        "Taxonomy index must be an integer"
    )
    assert node_class.VALIDATE_INPUTS({"input": "merged.tsv", "taxonomy_index": -1}) == (
        "Taxonomy index must be zero or greater"
    )
    assert node_class.VALIDATE_INPUTS({"input": "merged.tsv", "taxonomy_index": 0}) is True


def test_humann_split_stratified_table_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_split_stratified_table"]

    assert info["display_name"] == "HUMAnN Split Stratified Table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Split a stratified HUMAnN table into stratified and unstratified tables."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_split_stratified_table",
        "Split a HUMAnN table",
        "stratified table",
        "unstratified table",
        "gene families",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV", "TSV"]
    assert info["output_name"] == ["stratified", "unstratified"]
    assert info["required_executables"] == ["humann_split_stratified_table"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "Stratified HUMAnN table"
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_split_stratified_table_renders_split_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("humann_split_stratified_table")

    assert node_class.render_command(
        {
            "input": "demo genefamilies.tsv",
            "output": "/work/humann_split_stratified_table",
        }
    ) == (
        "humann_split_stratified_table --input 'demo genefamilies.tsv' "
        "--output /work/humann_split_stratified_table/split_stratified"
    )

    assert node_class.PLAN_OUTPUTS({"input": "demo_genefamilies.tsv"}, tmp_path) == [
        tmp_path
        / "humann_split_stratified_table"
        / "split_stratified"
        / "demo_genefamilies_stratified.tsv",
        tmp_path
        / "humann_split_stratified_table"
        / "split_stratified"
        / "demo_genefamilies_unstratified.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({"input": "demo_genefamilies.tsv.gz"}, tmp_path) == [
        tmp_path
        / "humann_split_stratified_table"
        / "split_stratified"
        / "demo_genefamilies_stratified.tsv",
        tmp_path
        / "humann_split_stratified_table"
        / "split_stratified"
        / "demo_genefamilies_unstratified.tsv",
    ]
    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_split_stratified_table" / "split_stratified" / "stratified.tsv",
        tmp_path / "humann_split_stratified_table" / "split_stratified" / "unstratified.tsv",
    ]


def test_humann_split_stratified_table_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_split_stratified_table")

    assert node_class.VALIDATE_INPUTS({}) == "Stratified HUMAnN table is required"
    assert node_class.VALIDATE_INPUTS({"input": "demo_genefamilies.tsv"}) is True


def test_humann_reduce_table_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_reduce_table"]

    assert info["display_name"] == "HUMAnN Reduce Table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Reduce a joined HUMAnN table by applying a row-wise summary function."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_reduce_table",
        "Reduce",
        "joined HUMAnN table",
        "row-wise summary",
        "max sum mean min",
        "sort by value",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["humann_reduce_table"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "Joined HUMAnN gene, pathway, or taxonomic table"
    assert info["input"]["optional"]["function"][0] == "STRING"
    assert info["input"]["optional"]["function"][1]["default"] == "max"
    assert info["input"]["optional"]["function"][1]["options"] == ["max", "sum", "mean", "min"]
    assert info["input"]["optional"]["sort_by"][0] == "STRING"
    assert info["input"]["optional"]["sort_by"][1]["default"] == "name"
    assert info["input"]["optional"]["sort_by"][1]["options"] == ["name", "value", "level"]
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_reduce_table_renders_reduce_command_and_outputs(tmp_path: Path) -> None:
    node_class = _node_class("humann_reduce_table")

    assert node_class.render_command(
        {
            "input": "demo joined pathabundance pathcoverage.tsv",
            "output": "/work/humann_reduce_table",
        }
    ) == (
        "humann_reduce_table --input 'demo joined pathabundance pathcoverage.tsv' "
        "-o /work/humann_reduce_table/reduced_table.tsv --function max --sort-by name"
    )

    assert node_class.render_command(
        {
            "input": "demo_joined_pathabundance_pathcoverage.tsv",
            "function": "mean",
            "sort_by": "value",
            "output": "/work/humann_reduce_table",
        }
    ) == (
        "humann_reduce_table --input demo_joined_pathabundance_pathcoverage.tsv "
        "-o /work/humann_reduce_table/reduced_table.tsv --function mean --sort-by value"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_reduce_table" / "reduced_table.tsv",
    ]


def test_humann_reduce_table_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_reduce_table")

    assert node_class.VALIDATE_INPUTS({}) == "Joined HUMAnN table is required"
    assert node_class.VALIDATE_INPUTS({"input": "joined.tsv", "function": "median"}) == (
        "Unsupported HUMAnN reduction function: median"
    )
    assert node_class.VALIDATE_INPUTS({"input": "joined.tsv", "sort_by": "sample"}) == (
        "Unsupported HUMAnN reduce sort option: sample"
    )
    assert node_class.VALIDATE_INPUTS({"input": "joined.tsv", "function": "sum", "sort_by": "level"}) is True


def test_humann_regroup_table_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_regroup_table"]

    assert info["display_name"] == "HUMAnN Regroup Table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Regroup HUMAnN gene-family features into functional categories."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_regroup_table",
        "Regroup",
        "gene families",
        "MetaCyc reactions",
        "UniRef90",
        "custom mapping",
        "UNGROUPED",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["humann_regroup_table"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "HUMAnN gene families table"
    assert info["input"]["optional"]["function"][1]["default"] == "sum"
    assert info["input"]["optional"]["function"][1]["options"] == ["sum", "mean"]
    assert info["input"]["optional"]["grouping_type"][1]["default"] == "standard"
    assert info["input"]["optional"]["grouping_type"][1]["options"] == ["standard", "large", "custom"]
    assert info["input"]["optional"]["groups"][1]["options"] == ["uniref90_rxn", "uniref50_rxn"]
    assert info["input"]["optional"]["grouping"][0] == "FILE"
    assert info["input"]["optional"]["custom"][0] == "TSV"
    assert info["input"]["optional"]["precision"][1]["default"] == 3
    assert info["input"]["optional"]["ungrouped"][1]["default"] is True
    assert info["input"]["optional"]["protected"][1]["default"] is True
    assert info["input"]["optional"]["reversed"][1]["default"] is False
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_regroup_table_renders_standard_large_and_custom_commands(tmp_path: Path) -> None:
    node_class = _node_class("humann_regroup_table")

    assert node_class.render_command(
        {
            "input": "demo genefamilies.tsv",
            "output": "/work/humann_regroup_table",
        }
    ) == (
        "humann_regroup_table --input 'demo genefamilies.tsv' "
        "--output /work/humann_regroup_table/regrouped_table.tsv --function sum "
        "--groups uniref90_rxn --precision 3 --ungrouped Y --protected Y"
    )

    assert node_class.render_command(
        {
            "input": "demo_genefamilies.tsv",
            "function": "mean",
            "grouping_type": "large",
            "grouping": "utility_mapping-full-map_go_uniref90-3.0.0-29042021",
            "reversed": True,
            "precision": 4,
            "ungrouped": False,
            "protected": False,
            "output": "/work/humann_regroup_table",
        }
    ) == (
        "humann_regroup_table --input demo_genefamilies.tsv "
        "--output /work/humann_regroup_table/regrouped_table.tsv --function mean "
        "--custom utility_mapping-full-map_go_uniref90-3.0.0-29042021 --reversed "
        "--precision 4 --ungrouped N --protected N"
    )

    assert node_class.render_command(
        {
            "input": "demo_genefamilies.tsv",
            "grouping_type": "custom",
            "custom": "map go uniref90.txt",
            "reversed": False,
            "output": "/work/humann_regroup_table",
        }
    ) == (
        "humann_regroup_table --input demo_genefamilies.tsv "
        "--output /work/humann_regroup_table/regrouped_table.tsv --function sum "
        "--custom 'map go uniref90.txt' --precision 3 --ungrouped Y --protected Y"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_regroup_table" / "regrouped_table.tsv",
    ]


def test_humann_regroup_table_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_regroup_table")

    assert node_class.VALIDATE_INPUTS({}) == "HUMAnN gene families table is required"
    assert node_class.VALIDATE_INPUTS({"input": "genefamilies.tsv", "function": "max"}) == (
        "Unsupported HUMAnN regroup function: max"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genefamilies.tsv", "grouping_type": "database"}) == (
        "Unsupported HUMAnN grouping type: database"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genefamilies.tsv", "groups": "uniref90_go"}) == (
        "Unsupported HUMAnN built-in grouping: uniref90_go"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genefamilies.tsv", "grouping_type": "large"}) == (
        "HUMAnN utility mapping file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genefamilies.tsv", "grouping_type": "custom"}) == (
        "Custom HUMAnN grouping file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input": "genefamilies.tsv", "precision": -1}) == (
        "Precision must be zero or greater"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "genefamilies.tsv", "grouping_type": "custom", "custom": "map.tsv", "precision": 0}
    ) is True


def test_humann_rename_table_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_rename_table"]

    assert info["display_name"] == "HUMAnN Rename Table"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Attach readable names to HUMAnN gene, pathway, or regrouped feature IDs."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_rename_table",
        "Rename features",
        "feature names",
        "MetaCyc reactions",
        "UniRef90 name",
        "custom mapping",
        "NO_NAME",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["humann_rename_table"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "HUMAnN gene, pathway, or regrouped feature table"
    assert info["input"]["optional"]["renaming_type"][1]["default"] == "standard"
    assert info["input"]["optional"]["renaming_type"][1]["options"] == ["standard", "advanced", "custom"]
    assert info["input"]["optional"]["names"][1]["default"] == "metacyc-rxn"
    assert info["input"]["optional"]["names"][1]["options"] == [
        "metacyc-rxn",
        "metacyc-pwy",
        "infogo1000",
        "kegg-module",
        "ec",
        "go",
        "pfam",
        "eggnog",
        "kegg-pathway",
        "kegg-orthology",
    ]
    assert info["input"]["optional"]["advanced_names"][0] == "FILE"
    assert info["input"]["optional"]["custom"][0] == "TSV"
    assert info["input"]["optional"]["simplify"][1]["default"] is False
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_rename_table_renders_standard_advanced_and_custom_commands(tmp_path: Path) -> None:
    node_class = _node_class("humann_rename_table")

    assert node_class.render_command(
        {
            "input": "regrouped gene families.tsv",
            "output": "/work/humann_rename_table",
        }
    ) == (
        "humann_rename_table --input 'regrouped gene families.tsv' "
        "-o /work/humann_rename_table/renamed_table.tsv --names metacyc-rxn"
    )

    assert node_class.render_command(
        {
            "input": "demo_genefamilies.tsv",
            "renaming_type": "advanced",
            "advanced_names": "utility_mapping-full-map_uniref90_name-3.0.0-29042021",
            "simplify": True,
            "output": "/work/humann_rename_table",
        }
    ) == (
        "humann_rename_table --input demo_genefamilies.tsv "
        "-o /work/humann_rename_table/renamed_table.tsv "
        "--custom utility_mapping-full-map_uniref90_name-3.0.0-29042021 --simplify"
    )

    assert node_class.render_command(
        {
            "input": "demo_genefamilies.tsv",
            "renaming_type": "custom",
            "custom": "map uniref90 name.txt",
            "output": "/work/humann_rename_table",
        }
    ) == (
        "humann_rename_table --input demo_genefamilies.tsv "
        "-o /work/humann_rename_table/renamed_table.tsv --custom 'map uniref90 name.txt'"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_rename_table" / "renamed_table.tsv",
    ]


def test_humann_rename_table_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_rename_table")

    assert node_class.VALIDATE_INPUTS({}) == "HUMAnN feature table is required"
    assert node_class.VALIDATE_INPUTS({"input": "features.tsv", "renaming_type": "database"}) == (
        "Unsupported HUMAnN renaming type: database"
    )
    assert node_class.VALIDATE_INPUTS({"input": "features.tsv", "names": "uniref90"}) == (
        "Unsupported HUMAnN built-in name map: uniref90"
    )
    assert node_class.VALIDATE_INPUTS({"input": "features.tsv", "renaming_type": "advanced"}) == (
        "HUMAnN utility name mapping file is required"
    )
    assert node_class.VALIDATE_INPUTS({"input": "features.tsv", "renaming_type": "custom"}) == (
        "Custom HUMAnN name mapping file is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input": "features.tsv", "renaming_type": "custom", "custom": "names.tsv"}
    ) is True


def test_humann_unpack_pathways_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_unpack_pathways"]

    assert info["display_name"] == "HUMAnN Unpack Pathways"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Add gene-family or EC abundance stratification to HUMAnN pathway abundance tables."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_unpack_pathways",
        "Unpack pathway abundances",
        "pathway abundance",
        "gene family abundance",
        "EC abundance",
        "reaction mapping",
        "remove taxonomy",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["TSV"]
    assert info["output_name"] == ["output"]
    assert info["required_executables"] == ["humann_unpack_pathways"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input_genes"][0] == "TSV"
    assert info["input"]["required"]["input_genes"][1]["description"] == "HUMAnN gene family or EC abundance table"
    assert info["input"]["required"]["input_pathways"][0] == "TSV"
    assert info["input"]["required"]["input_pathways"][1]["description"] == "HUMAnN pathway abundance table"
    assert info["input"]["optional"]["gene_mapping"][0] == "TSV"
    assert info["input"]["optional"]["gene_mapping"][1]["default"] == ""
    assert info["input"]["optional"]["pathway_mapping"][0] == "TSV"
    assert info["input"]["optional"]["pathway_mapping"][1]["default"] == ""
    assert info["input"]["optional"]["remove_taxonomy"][1]["default"] is False
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_unpack_pathways_renders_default_and_mapping_commands(tmp_path: Path) -> None:
    node_class = _node_class("humann_unpack_pathways")

    assert node_class.render_command(
        {
            "input_genes": "demo genefamilies.tsv",
            "input_pathways": "demo_pathabundance.tsv",
            "output": "/work/humann_unpack_pathways",
        }
    ) == (
        "humann_unpack_pathways --input-genes 'demo genefamilies.tsv' "
        "--input-pathways demo_pathabundance.tsv "
        "--output /work/humann_unpack_pathways/unpacked_pathways.tsv"
    )

    assert node_class.render_command(
        {
            "input_genes": "demo_genefamilies.tsv",
            "input_pathways": "demo_pathabundance.tsv",
            "gene_mapping": "gene to reaction.tsv",
            "pathway_mapping": "reaction to pathway.tsv",
            "remove_taxonomy": True,
            "output": "/work/humann_unpack_pathways",
        }
    ) == (
        "humann_unpack_pathways --input-genes demo_genefamilies.tsv "
        "--input-pathways demo_pathabundance.tsv --gene-mapping 'gene to reaction.tsv' "
        "--pathway-mapping 'reaction to pathway.tsv' --remove-taxonomy "
        "--output /work/humann_unpack_pathways/unpacked_pathways.tsv"
    )

    assert node_class.PLAN_OUTPUTS({}, tmp_path) == [
        tmp_path / "humann_unpack_pathways" / "unpacked_pathways.tsv",
    ]


def test_humann_unpack_pathways_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_unpack_pathways")

    assert node_class.VALIDATE_INPUTS({}) == "HUMAnN gene family or EC abundance table is required"
    assert node_class.VALIDATE_INPUTS({"input_genes": "genes.tsv"}) == (
        "HUMAnN pathway abundance table is required"
    )
    assert node_class.VALIDATE_INPUTS(
        {"input_genes": "genes.tsv", "input_pathways": "pathways.tsv"}
    ) is True


def test_humann_barplot_exposes_galaxy_aligned_inputs_outputs_and_citation() -> None:
    info = shared_builtin_registry().object_info()["humann_barplot"]

    assert info["display_name"] == "HUMAnN Barplot"
    assert info["category"] == "metagenomics"
    assert info["description"] == "Plot a single stratified HUMAnN feature across samples."
    assert info["search_aliases"] == [
        "BioNodulo builtin",
        "HUMAnN",
        "humann_barplot",
        "Barplot",
        "stratified HUMAnN features",
        "focal feature",
        "top taxa",
        "Bray-Curtis",
        "metadata sorting",
    ]
    assert info["version"] == "3.9"
    assert info["output"] == ["IMAGE"]
    assert info["output_name"] == ["barplot"]
    assert info["required_executables"] == ["humann_barplot"]
    assert info["required_conda_packages"] == ["humann"]
    assert info["documentation_url"] == "https://huttenhower.sph.harvard.edu/humann/"
    assert info["citation_dois"] == ["10.7554/eLife.65088", "10.1371/journal.pcbi.1002358"]
    assert info["citation_text"] == (
        "bioBakery 3: a platform for analyzing meta'omic datasets; "
        "HUMAnN: the HMP Unified Metabolic Analysis Network."
    )

    assert info["input"]["required"]["input"][0] == "TSV"
    assert info["input"]["required"]["input"][1]["description"] == "HUMAnN table with optional metadata"
    assert info["input"]["required"]["focal_feature"][0] == "STRING"
    assert info["input"]["required"]["focal_feature"][1]["description"] == "Feature ID of interest"
    assert info["input"]["optional"]["last_metadata"][1]["default"] == ""
    assert info["input"]["optional"]["top_taxa"][1]["default"] == 18
    assert info["input"]["optional"]["sort"][1]["default"] == ["none"]
    assert info["input"]["optional"]["sort"][1]["multiple"] is True
    assert info["input"]["optional"]["sort"][1]["options"] == [
        "none",
        "sum",
        "dominant",
        "braycurtis",
        "braycurtis_w",
        "metadata",
    ]
    assert info["input"]["optional"]["scaling"][1]["options"] == ["original", "logstack", "totalsum"]
    assert info["input"]["optional"]["no_grid"][1]["default"] is True
    assert info["input"]["optional"]["height"][1]["default"] == 6.0
    assert info["input"]["optional"]["width"][1]["default"] == 11.0
    assert info["input"]["optional"]["format"][1]["default"] == "pdf"
    assert info["input"]["optional"]["format"][1]["options"] == ["pdf", "png", "svg"]
    assert info["input"]["hidden"]["output"][0] == "STRING"


def test_humann_barplot_renders_default_and_configured_commands(tmp_path: Path) -> None:
    node_class = _node_class("humann_barplot")

    assert node_class.render_command(
        {
            "input": "hmp pathabund.tsv",
            "focal_feature": "ANAGLYCOLYSIS-PWY",
            "output": "/work/humann_barplot",
        }
    ) == (
        "humann_barplot --input 'hmp pathabund.tsv' --focal-feature ANAGLYCOLYSIS-PWY "
        "--top-taxa 18 --sort none --max-metalevels 7 --scaling original --no-grid "
        "--dimensions 11.0 6.0 --legend-cols 3 --legend-rows 10 --legend-height 1.0 "
        "--output /work/humann_barplot/output.pdf"
    )

    assert node_class.render_command(
        {
            "input": "hmp_pathabund.txt",
            "last_metadata": "STSite",
            "focal_feature": "ANAGLYCOLYSIS-PWY",
            "top_taxa": 12,
            "as_genera": True,
            "exclude_unclassified": True,
            "remove_zeros": True,
            "sort": ["brawcurtis", "metadata"],
            "taxa_colormap": "tab20",
            "focal_metadata": "STSite",
            "meta_colormap": "Set2",
            "max_metalevels": 5,
            "scaling": "logstack",
            "ymin": 0,
            "ymax": 100,
            "no_grid": False,
            "height": 8,
            "width": 4,
            "units": "CPM",
            "legend_cols": 2,
            "legend_rows": 8,
            "legend_height": 0.75,
            "format": "svg",
            "output": "/work/humann_barplot",
        }
    ) == (
        "humann_barplot --input hmp_pathabund.txt --last-metadata STSite "
        "--focal-feature ANAGLYCOLYSIS-PWY --top-taxa 12 --as-genera "
        "--exclude-unclassified --remove-zeros --sort braycurtis metadata "
        "--taxa-colormap tab20 --focal-metadata STSite --meta-colormap Set2 "
        "--max-metalevels 5 --scaling logstack --ylims 0 100 --dimensions 4 8 "
        "--units CPM --legend-cols 2 --legend-rows 8 --legend-height 0.75 "
        "--output /work/humann_barplot/output.svg"
    )

    assert node_class.PLAN_OUTPUTS({"format": "png"}, tmp_path) == [
        tmp_path / "humann_barplot" / "output.png",
    ]


def test_humann_barplot_validates_wrapper_inputs() -> None:
    node_class = _node_class("humann_barplot")

    assert node_class.VALIDATE_INPUTS({}) == "HUMAnN table is required"
    assert node_class.VALIDATE_INPUTS({"input": "pathabund.tsv"}) == "HUMAnN focal feature is required"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "sort": ["file"]}
    ) == "Unsupported HUMAnN barplot sort method: file"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "sort": ["braycurtis"]}
    ) == "HUMAnN Bray-Curtis sorting requires remove_zeros"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "scaling": "sqrt"}
    ) == "Unsupported HUMAnN barplot scaling: sqrt"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "format": "jpg"}
    ) == "Unsupported HUMAnN barplot output format: jpg"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "top_taxa": -1}
    ) == "Top taxa must be zero or greater"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "top_taxa": 1.5}
    ) == "Top taxa must be zero or greater"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "height": 0}
    ) == "Plot height must be greater than zero"
    assert node_class.VALIDATE_INPUTS(
        {"input": "pathabund.tsv", "focal_feature": "PWY", "ymin": 0}
    ) == "Both y-axis limits are required when setting y-axis limits"
    assert node_class.VALIDATE_INPUTS(
        {
            "input": "pathabund.tsv",
            "focal_feature": "PWY",
            "sort": ["braycurtis_w"],
            "remove_zeros": True,
        }
    ) is True
