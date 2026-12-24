"""The LC-MS metabolomics pipeline: XCMS peak detection and retention correction, then CAMERA annotation."""

from __future__ import annotations

from tests.support.templates import assert_graph, assert_output_rules, load_template, param_of, sources_of

NAME = "metabolomics_lcms_pipeline"

NODES = {
    "mzml_001": "input_file",
    "mzml_002": "input_file",
    "xcms_peak_detection_001": "xcms_peak_detection",
    "xcms_retention_correction_001": "xcms_retention_correction",
    "camera_annotation_001": "camera_annotation",
}
WIRING = [
    "mzml_001.file -> xcms_peak_detection_001.mzml_files",
    "mzml_002.file -> xcms_peak_detection_001.mzml_files",
    "xcms_peak_detection_001.xcms_object -> xcms_retention_correction_001.xcms_object",
    "mzml_001.file -> xcms_retention_correction_001.raw_files",
    "mzml_002.file -> xcms_retention_correction_001.raw_files",
    "xcms_retention_correction_001.aligned_xcms_object -> camera_annotation_001.xcms_object",
    "mzml_001.file -> camera_annotation_001.raw_files",
    "mzml_002.file -> camera_annotation_001.raw_files",
]
OUTPUTS = {
    "validated_mzml_a": "mzml_001",
    "validated_mzml_b": "mzml_002",
    "detected_chrom_peaks": "xcms_peak_detection_001",
    "aligned_features": "xcms_retention_correction_001",
    "camera_peaklist": "camera_annotation_001",
}
# output: (expected format, fewest records)
OUTPUT_RULES = {
    "mzml_001.file": ("auto", None),
    "xcms_peak_detection_001.chrom_peaks": ("tsv", 1),
    "xcms_retention_correction_001.aligned_feature_table": ("tsv", 1),
    "camera_annotation_001.annotated_peaklist": ("tsv", 1),
}


def test_the_pipeline_is_wired_and_reports_its_outputs() -> None:
    assert_graph(load_template(NAME), nodes=NODES, wiring=WIRING, outputs=OUTPUTS)


def test_each_stage_checks_what_it_was_given_and_made() -> None:
    assert_output_rules(load_template(NAME), OUTPUT_RULES)


def test_retention_correction_has_a_sample_group_for_every_file() -> None:
    workflow = load_template(NAME)
    files = sources_of(workflow, "xcms_retention_correction_001.raw_files")

    assert len(param_of(workflow, "xcms_retention_correction_001", "sample_groups")) == len(files)
