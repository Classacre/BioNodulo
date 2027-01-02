"""The phylogenetics pipeline: 16S sequences from NCBI, aligned, and a supported tree drawn."""

from __future__ import annotations

import re

from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST
from tests.support.templates import assert_graph, load_template, param_of

NAME = "phylogenetics_pipeline"

NODES = {
    "ncbi_efetch_001": "ncbi_efetch",
    "validate_fasta_001": "data_validator",
    "gate_fasta_001": "gate",
    "msa_view_001": "bp_msa_view",
    "image_preview_001": "image_preview",
    "tree_viewer_001": "phylo_tree_viewer",
}
WIRING = [
    "ncbi_efetch_001.records -> validate_fasta_001.input",
    "validate_fasta_001.passthrough -> mafft_001.input",
    "validate_fasta_001.passed -> gate_fasta_001.value",
    "msa_view_001.alignment_image -> image_preview_001.file",
    "iqtree_001.tree -> tree_viewer_001.tree_file",
]
OUTPUTS = {
    "tree_image": "tree_viewer_001",
    "fetched_fasta": "ncbi_efetch_001",
    "validated_fasta": "validate_fasta_001",
    "fasta_quality_gate": "gate_fasta_001",
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_the_note_names_the_sequences_that_are_fetched() -> None:
    """The organisms as NCBI names these records; the tree shows the accessions alone."""
    organisms = {
        "NR_024570.1": "Escherichia coli", "NR_027552.1": "Bacillus subtilis", "NR_118997.2": "Staphylococcus aureus",
        "NR_026078.1": "Pseudomonas aeruginosa", "NR_074910.1": "Salmonella enterica",
    }
    workflow = load_template(NAME)
    note = param_of(workflow, "note_phylogenetics_pipeline", "text")
    accessions = param_of(workflow, "ncbi_efetch_001", "accessions")
    assert accessions.split(",") == list(organisms)
    assert re.findall(r"- (NR_\S+) (.+)", note) == list(organisms.items())
    # The same records in the example data and in the other template that fetches them.
    (example,) = [entry.url for entry in EXAMPLE_DATA_MANIFEST if entry.category == "phylogenetics"]
    assert f"&id={accessions}&" in example
    assert param_of(load_template("biopython_analysis_pipeline"), "ncbi_efetch_001", "accessions") == accessions


def test_enough_sequences_are_fetched_for_a_supported_tree() -> None:
    workflow = load_template(NAME)
    fewest = param_of(workflow, "validate_fasta_001", "min_records")

    assert param_of(workflow, "ncbi_efetch_001", "database") == "nuccore"
    assert param_of(workflow, "ncbi_efetch_001", "rettype") == "fasta"
    assert param_of(workflow, "ncbi_efetch_001", "retmode") == "text"
    assert param_of(workflow, "validate_fasta_001", "expected_format") == "fasta"
    assert len(param_of(workflow, "ncbi_efetch_001", "accessions").split(",")) >= fewest >= 3
    # IQ-TREE's ultrafast bootstrap refuses fewer than 1000 replicates.
    assert param_of(workflow, "iqtree_001", "ufboot_replicates") >= 1000
    assert param_of(workflow, "iqtree_001", "alrt_replicates") >= 1000
