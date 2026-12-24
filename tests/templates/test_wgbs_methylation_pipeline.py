"""The WGBS pipeline: bisulfite alignment with Bismark, methylation calls from two extractors."""

from __future__ import annotations

from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "wgbs_methylation_pipeline"

NODES = {
    "r1_001": "input_fastq",
    "r2_001": "input_fastq",
    "genome_001": "input_directory",
    "reference_001": "input_fasta",
    "bismark_align_001": "bismark_align",
    "gate_bismark_bam_001": "gate",
    "bismark_methylation_001": "bismark_methylation_extractor",
    "samtools_sort_methyldackel_001": "samtools_sort",
    "samtools_index_methyldackel_001": "samtools_index",
    "samtools_faidx_methyldackel_001": "samtools_faidx",
    "methyldackel_001": "methyldackel",
    "render_bismark_methylation_tab_0": "table_preview",
    "render_methyldackel_tab_1": "table_preview",
    "bismark_prep_001": "bismark_genome_preparation",
}
WIRING = [
    "r1_001.read1 -> bismark_align_001.r1",
    "r2_001.read1 -> bismark_align_001.r2",
    "bismark_prep_001.genome_folder -> bismark_align_001.genome_folder",
    "bismark_align_001.aligned_bam -> gate_bismark_bam_001.value",
    "gate_bismark_bam_001.output -> bismark_methylation_001.bam",
    "bismark_prep_001.genome_folder -> bismark_methylation_001.genome_folder",
    "gate_bismark_bam_001.output -> samtools_sort_methyldackel_001.alignment",
    "reference_001.reference -> samtools_faidx_methyldackel_001.reference",
    "samtools_sort_methyldackel_001.sorted_bam -> samtools_index_methyldackel_001.bam",
    "samtools_index_methyldackel_001.indexed_bam -> methyldackel_001.bam",
    "samtools_index_methyldackel_001.bai -> methyldackel_001.bam_index",
    "samtools_faidx_methyldackel_001.reference -> methyldackel_001.reference",
    "samtools_faidx_methyldackel_001.fai_index -> methyldackel_001.reference_index",
    "bismark_methylation_001.mbias_report -> render_bismark_methylation_tab_0.file",
    "methyldackel_001.methylation_bedgraph -> render_methyldackel_tab_1.file",
    "genome_001.directory -> bismark_prep_001.genome_folder",
]
OUTPUTS = {
    "validated_r1": "r1_001",
    "validated_r2": "r2_001",
    "validated_genome_folder": "genome_001",
    "validated_reference": "reference_001",
    "aligned_bam_quality_gate": "gate_bismark_bam_001",
    "aligned_bam": "bismark_align_001",
    "methyldackel_indexed_bam": "samtools_index_methyldackel_001",
    "methyldackel_indexed_reference": "samtools_faidx_methyldackel_001",
    "bismark_methylation": "bismark_methylation_001",
    "methyldackel_bedgraph": "methyldackel_001",
    "methyldackel_mbias": "methyldackel_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "r1_001.read1": ("fastq", 1),
    "r2_001.read1": ("fastq", 1),
    "genome_001.directory": ("directory", None),
    "reference_001.reference": ("fasta", 1),
    "bismark_methylation_001.methylation_output": ("directory", None),
    "methyldackel_001.methylation_bedgraph": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_reads_are_methylation_data_of_the_reference() -> None:
    workflow = load_template(NAME)

    # Bisulfite-converted reads matched to the reference they were built on. Other
    # reads and contig names made MethylDackel segfault: 'The sequence "chr" was not
    # found'.
    for node_id, mate in (("r1_001", "R1"), ("r2_001", "R2")):
        assert param_of(workflow, node_id, "reads") == [
            "https://raw.githubusercontent.com/nf-core/test-datasets/"
            f"e7e1fb8940fc14e2336101147a31ce8e0eda6264/testdata/Ecoli_10K_methylated_{mate}.fastq.gz"
        ]


def test_wgbs_fastq_edges_match_backend_and_editor_port_types(builtin_registry: NodeRegistry) -> None:
    provider = builtin_registry.get("input_fastq")
    bismark = builtin_registry.get("bismark_align")
    assert provider is not None
    assert bismark is not None
    source_type = provider.RETURN_TYPES[provider.RETURN_NAMES.index("read1")]
    assert source_type == bismark.INPUT_TYPES()["required"]["r1"][0] == "FASTQ"
    assert source_type == bismark.INPUT_TYPES()["optional"]["r2"][0] == "FASTQ"

    editor_info = builtin_registry.object_info()
    provider_info = editor_info["input_fastq"]
    editor_source_type = provider_info["output"][provider_info["output_name"].index("read1")]
    assert editor_source_type == editor_info["bismark_align"]["input"]["required"]["r1"][0] == "FASTQ"
    assert editor_source_type == editor_info["bismark_align"]["input"]["optional"]["r2"][0] == "FASTQ"
