"""The protein structure workflow: UniProt, AlphaFold and PDB records of one protein, each shown."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "protein_structure_database_workflow"

NODES = {
    "uniprot_search_001": "uniprot_search",
    "uniprot_retrieve_001": "uniprot_retrieve",
    "alphafold_db_001": "alphafold_db",
    "pdb_download_001": "pdb_download",
    "render_uniprot_search_tab_0": "table_preview",
    "render_uniprot_seq_0": "text_preview",
    "render_alphafold_meta_0": "text_preview",
    "render_pdb_meta_0": "text_preview",
}
WIRING = [
    "uniprot_search_001.results_table -> render_uniprot_search_tab_0.file",
    "uniprot_retrieve_001.sequence -> render_uniprot_seq_0.file",
    "alphafold_db_001.structure_metadata -> render_alphafold_meta_0.file",
    "pdb_download_001.pdb_metadata -> render_pdb_meta_0.file",
]
OUTPUTS = {
    "uniprot_search_results": "uniprot_search_001",
    "uniprot_sequence": "uniprot_retrieve_001",
    "alphafold_structure": "alphafold_db_001",
    "alphafold_pae": "alphafold_db_001",
    "pdb_structure": "pdb_download_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "uniprot_search_001.results_table": ("tsv", None),
    "uniprot_retrieve_001.sequence": ("fasta", None),
    "alphafold_db_001.structure_mmcif": ("auto", None),
    "alphafold_db_001.structure_metadata": ("json", None),
    "alphafold_db_001.pae_json": ("json", None),
    "alphafold_db_001.artifacts_directory": ("directory", None),
    "pdb_download_001.structure_file": ("auto", None),
    "pdb_download_001.pdb_metadata": ("json", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_alphafold_is_asked_about_the_protein_uniprot_retrieves_and_everything_checked() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "alphafold_db_001", "uniprot_ids") == param_of(
        workflow, "uniprot_retrieve_001", "uniprot_ids"
    )
    # Outputs the template checks or shows exist only when they are asked for.
    assert param_of(workflow, "uniprot_retrieve_001", "include_fasta") is True
    assert param_of(workflow, "alphafold_db_001", "structure_format") == "mmcif"
    assert param_of(workflow, "alphafold_db_001", "download_pae") is True
    assert param_of(workflow, "pdb_download_001", "fetch_metadata") is True
