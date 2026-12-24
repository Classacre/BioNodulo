"""The ChIP-Seq pipeline: a treatment and a control sample through to peaks, their annotation and a signal plot."""

from __future__ import annotations

import re

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of

NAME = "chip_seq_pipeline"

NODES = {
    "control_001": "input_fastq",
    "peak_annotation_bed_001": "input_file",
    "sort_peaks_bed_001": "bedtools_sortbed",
    "sort_peak_annotations_bed_001": "bedtools_sortbed",
    "fastp_001": "fastp",
    "gate_trimmed_reads_001": "gate",
    "fastp_control_001": "fastp",
    "gate_control_reads_001": "gate",
    "bt2_control_001": "bowtie2_align",
    "view_control_001": "samtools_view",
    "sort_control_001": "samtools_sort",
    "index_001": "samtools_index",
    "coverage_001": "deeptools_bamcoverage",
    "peak_annotation_001": "bedtools_closest",
    "chip_signal_plot_001": "coverage_plot",
    "render_macs2_tab_0": "table_preview",
    "render_peak_annotation_tab_1": "table_preview",
    "genome_001": "input_fasta",
    "bt2build_001": "bowtie2_build",
}
WIRING = [
    "treat_001.reads -> fastp_001.reads",
    "fastp_001.trimmed_reads -> gate_trimmed_reads_001.value",
    "gate_trimmed_reads_001.output -> bt2_001.reads",
    "bt2_001.alignment -> view_001.alignment",
    "sort_001.sorted_bam -> macs2_001.treatment",
    "sort_001.sorted_bam -> index_001.bam",
    "index_001.indexed_bam -> coverage_001.bam",
    "index_001.bai -> coverage_001.bam_index",
    "gate_trimmed_reads_001.output -> qc_001.reads",
    "view_001.bam -> sort_001.alignment",
    "macs2_001.peaks -> sort_peaks_bed_001.input",
    "peak_annotation_bed_001.file -> sort_peak_annotations_bed_001.input",
    "sort_peaks_bed_001.sorted_intervals -> peak_annotation_001.variants",
    "sort_peak_annotations_bed_001.sorted_intervals -> peak_annotation_001.annotations",
    "control_001.reads -> fastp_control_001.reads",
    "fastp_control_001.trimmed_reads -> gate_control_reads_001.value",
    "gate_control_reads_001.output -> bt2_control_001.reads",
    "bt2_control_001.alignment -> view_control_001.alignment",
    "view_control_001.bam -> sort_control_001.alignment",
    "sort_control_001.sorted_bam -> macs2_001.control",
    "coverage_001.coverage_bw -> chip_signal_plot_001.alignment",
    "macs2_001.peaks -> render_macs2_tab_0.file",
    "peak_annotation_001.closest -> render_peak_annotation_tab_1.file",
    "genome_001.reference -> bt2build_001.reference",
    "bt2build_001.index -> bt2_001.index",
    "bt2build_001.index -> bt2_control_001.index",
]
OUTPUTS = {
    "trimmed_reads": "fastp_001",
    "trimmed_reads_quality_gate": "gate_trimmed_reads_001",
    "validated_reads": "treat_001",
    "control_alignment": "sort_control_001",
    "validated_control_reads": "control_001",
    "coverage_track": "coverage_001",
    "validated_peaks": "macs2_001",
    "validated_peak_annotation_bed": "peak_annotation_bed_001",
    "peak_annotation": "peak_annotation_001",
    "validated_multiqc_report": "mqc_001",
    "chip_signal_plot": "chip_signal_plot_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "treat_001.reads": ("fastq", 1),
    "control_001.reads": ("fastq", None),
    "macs2_001.peaks": ("text", None),
    "peak_annotation_bed_001.file": ("text", None),
    "mqc_001.report": ("text", None),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_the_control_is_another_sample_of_the_pinned_dataset_the_reference_comes_from() -> None:
    workflow = load_template(NAME)
    treatment = param_of(workflow, "treat_001", "reads")
    control = param_of(workflow, "control_001", "reads")
    sources = [
        *treatment,
        *control,
        param_of(workflow, "genome_001", "reference"),
        param_of(workflow, "peak_annotation_bed_001", "file"),
    ]

    assert len(treatment) == len(control) == 2
    assert set(treatment).isdisjoint(control)
    commits = {re.search(r"/nf-core/test-datasets/([0-9a-f]{40})/", source).group(1) for source in sources}
    assert len(commits) == 1


def test_macs2_is_given_the_size_of_the_staged_reference_and_reads_the_pairs() -> None:
    workflow = load_template(NAME)

    # 17 contigs, 12,157,105 bp. An understated size makes MACS2's background
    # model reject every peak.
    assert param_of(workflow, "macs2_001", "genome_size") == "12157105"
    assert param_of(workflow, "macs2_001", "format") == "BAMPE"
