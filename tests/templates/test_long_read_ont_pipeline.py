"""The ONT long-read pipeline: basecalling with explicit models, read filtering, QC and methylation pileup."""

from __future__ import annotations

from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import assert_graph, assert_output_rules, load_template, nodes_by_id, param_of

NAME = "long_read_ont_pipeline"

NODES = {
    "pod5_001": "input_directory",
    "reference_001": "input_fasta",
    "basecaller_model_001": "input_directory",
    "modified_model_001": "input_directory",
    "ref_sidecars_001": "samtools_faidx",
    "dorado_basecaller_001": "dorado_basecaller",
    "samtools_fastx_001": "samtools_fastx",
    "validate_selected_fastq_001": "data_validator",
    "chopper_001": "chopper_filter",
    "nanoplot_001": "nanoplot",
    "modkit_001": "modkit_pileup",
}
WIRING = [
    "reference_001.reference -> ref_sidecars_001.reference",
    "pod5_001.directory -> dorado_basecaller_001.pod5_dir",
    "basecaller_model_001.directory -> dorado_basecaller_001.model",
    "modified_model_001.directory -> dorado_basecaller_001.modified_bases_models",
    "ref_sidecars_001.reference -> dorado_basecaller_001.reference",
    "dorado_basecaller_001.basecalled_bam -> gate_basecalled_bam_001.value",
    "samtools_fastx_001.reads -> validate_selected_fastq_001.input",
    "validate_selected_fastq_001.validated_fastq -> chopper_001.reads",
    "chopper_001.filtered_reads -> gate_filtered_reads_001.value",
    "gate_filtered_reads_001.output -> nanoplot_001.fastq",
    "dorado_basecaller_001.basecalled_bam -> modkit_001.bam",
    "dorado_basecaller_001.basecalled_bam_index -> modkit_001.bam_index",
    "ref_sidecars_001.reference -> modkit_001.reference",
    "ref_sidecars_001.fai_index -> modkit_001.reference_index",
    "nanoplot_001.qc_stats -> render_nanoplot_tab_0.file",
    "gate_basecalled_bam_001.output -> samtools_fastx_001.input",
]
OUTPUTS = {
    "prepared_reference": "ref_sidecars_001",
    "reference_fai": "ref_sidecars_001",
    "sequence_dictionary": "ref_sidecars_001",
    "basecalled_bam_index": "dorado_basecaller_001",
    "basecalled_fastq": "samtools_fastx_001",
    "validated_basecalled_fastq": "validate_selected_fastq_001",
    "bedmethyl": "modkit_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "pod5_001.directory": ("directory", None),
    "basecaller_model_001.directory": ("directory", None),
    "modified_model_001.directory": ("directory", None),
    "reference_001.reference": ("fasta", None),
    "chopper_001.filtered_reads": ("fastq", 1),
    "nanoplot_001.qc_report": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_dorado_runs_on_cpu_with_the_wired_models_and_no_barcoding_kit() -> None:
    params = nodes_by_id(load_template(NAME))["dorado_basecaller_001"]["params"]

    # The models are the wired directories, not names typed on the node.
    assert "model" not in params
    assert "modified_bases" not in params
    assert params["device"] == "cpu"
    # The run is an unbarcoded ligation kit (SQK-LSK109). Naming a barcoding kit
    # told dorado to demultiplex barcodes the run cannot contain.
    assert "kit_name" not in params


def test_the_unbarcoded_reads_are_taken_as_fastq_and_checked() -> None:
    workflow = load_template(NAME)

    assert param_of(workflow, "samtools_fastx_001", "output_format") == "fastq"
    assert param_of(workflow, "samtools_fastx_001", "outputs") == ["other"]
    assert param_of(workflow, "validate_selected_fastq_001", "expected_format") == "fastq"
    assert param_of(workflow, "validate_selected_fastq_001", "min_records") >= 1


def test_the_reports_and_pileup_have_the_options_they_need() -> None:
    workflow = load_template(NAME)

    # The table preview reads NanoPlot's TSV statistics.
    assert param_of(workflow, "nanoplot_001", "tsv_stats") is True
    # modkit combines strands only at CpG sites.
    assert param_of(workflow, "modkit_001", "cpg") is True
    assert param_of(workflow, "modkit_001", "combine_strands") is True


def test_long_read_selected_fastq_path_uses_explicit_type_refinement(builtin_registry: NodeRegistry) -> None:
    demux = builtin_registry.get("dorado_demux")
    fastx = builtin_registry.get("samtools_fastx")
    validator = builtin_registry.get("data_validator")
    chopper = builtin_registry.get("chopper_filter")
    assert demux is not None and fastx is not None and validator is not None and chopper is not None
    assert demux.RETURN_TYPES[demux.RETURN_NAMES.index("selected_bam")] == "BAM"
    assert "BAM" in fastx.INPUT_TYPES()["required"]["input"][0]
    assert fastx.RETURN_TYPES[fastx.RETURN_NAMES.index("reads")] == "FILE"
    assert validator.INPUT_TYPES()["required"]["input"][0] == "ANY"
    assert validator.RETURN_TYPES[validator.RETURN_NAMES.index("validated_fastq")] == "FASTQ"
    assert chopper.INPUT_TYPES()["required"]["reads"][0] == "FASTQ"

    editor_info = builtin_registry.object_info()
    demux_info = editor_info["dorado_demux"]
    assert demux_info["output"][demux_info["output_name"].index("selected_bam")] == "BAM"
    fastx_input = editor_info["samtools_fastx"]["input"]["required"]["input"]
    assert fastx_input[0] == "SAM|BAM|CRAM"
    assert "options" not in fastx_input[1]
    assert editor_info["samtools_fastx"]["output"][0] == "FILE"
    assert editor_info["data_validator"]["input"]["required"]["input"][0] == "*"
    validated_fastq_index = editor_info["data_validator"]["output_name"].index("validated_fastq")
    assert editor_info["data_validator"]["output"][validated_fastq_index] == "FASTQ"
    assert editor_info["chopper_filter"]["input"]["required"]["reads"][0] == "FASTQ"
