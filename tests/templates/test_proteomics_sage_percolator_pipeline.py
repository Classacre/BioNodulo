"""The proteomics pipeline: a Sage database search whose matches Percolator scores."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "proteomics_sage_percolator_pipeline"

NODES = {
    "spectra_001": "input_file",
    "fasta_001": "input_fasta",
    "sage_search_001": "sage_search",
    "percolator_001": "percolator",
    "render_percolator_tab_0": "table_preview",
    "render_percolator_tab_1": "table_preview",
    "render_sage_search_tab_2": "table_preview",
}
WIRING = [
    "spectra_001.file -> sage_search_001.spectra_files",
    "fasta_001.reference -> sage_search_001.fasta_db",
    "sage_search_001.pin_file -> percolator_001.pin_file",
    "fasta_001.reference -> percolator_001.fasta_db",
    "percolator_001.percolator_psms -> render_percolator_tab_0.file",
    "percolator_001.percolator_proteins -> render_percolator_tab_1.file",
    "sage_search_001.results_tsv -> render_sage_search_tab_2.file",
]
OUTPUTS = {
    "validated_spectra": "spectra_001",
    "validated_fasta": "fasta_001",
    "sage_results": "sage_search_001",
    "sage_pin": "sage_search_001",
    "validated_sage_pin": "sage_search_001",
    "percolator_psms": "percolator_001",
    "percolator_proteins": "percolator_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "sage_search_001.pin_file": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_sage_reverses_its_own_decoys_for_the_target_only_database() -> None:
    workflow = load_template(NAME)

    # The BSA-matched database holds no decoys, so Sage makes them with its rev_ prefix.
    assert param_of(workflow, "sage_search_001", "decoy_tag") == "rev_"
    assert param_of(workflow, "sage_search_001", "generate_decoys") is True


def test_percolator_reads_the_pin_that_sage_writes_at_one_percent_fdr() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "percolator_001", "pin_dialect") == "sage_0_14_7_full_digest"
    assert param_of(workflow, "percolator_001", "search_input") == "concatenated"
    assert param_of(workflow, "percolator_001", "protein_enzyme") == "trypsin"
    assert param_of(workflow, "percolator_001", "test_fdr") == 0.01
    assert param_of(workflow, "percolator_001", "train_fdr") == 0.01


def test_sage_requests_the_pin_with_a_cli_flag_not_a_config_key() -> None:
    """Sage ignores `write_pin` in the config; only --write-pin works.

    Its config struct declares write_pin as #[serde(skip_serializing)] and fills
    it from command-line args, so the JSON key is parsed and discarded with no
    warning and no .pin on disk. Verified against Sage 0.14.6: identical config,
    no PIN via the key, PIN via the flag. Percolator then fails on the missing
    input, several steps away from the actual cause.
    """
    from bionodulo.nodes.builtin.proteomics_family.sage_search import SageSearchNode

    command = SageSearchNode.render_command(
        {
            "spectra_files": ["/data/sample.mzML"],
            "fasta_db": "/data/db.fasta",
            "output": "/run/sage",
            "batch_size": 1,
            "precursor_tol_ppm": 20.0,
            "fragment_tol_da": 0.05,
        }
    )
    assert "--write-pin" in command
    assert command[-1].endswith("sage_config.json")
