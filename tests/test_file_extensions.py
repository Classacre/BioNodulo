"""Output file names depend on the extension each port type maps to."""

from __future__ import annotations

from typing import Any

import pytest

from bionodulo.nodes.types import file_extension_for

EXPECTED_EXTENSIONS = {
    "FASTQ": ".fastq.gz",
    "FASTQ_LIST": ".fastq.gz",
    "FASTA": ".fasta",
    "FASTA_INDEX": ".fai",
    "SEQUENCE_DICTIONARY": ".dict",
    "SAM": ".sam",
    "BAM": ".bam",
    "BAI": ".bam.bai",
    "CRAM": ".cram",
    "BWA_MEM2_INDEX": ".bwa_mem2_index",
    "BOWTIE2_INDEX": ".bowtie2_index",
    "VCF": ".vcf",
    "VCF_GZ": ".vcf.gz",
    "BCF": ".bcf",
    "VCF_INDEX": ".csi",
    "GFF": ".gff3",
    "GTF": ".gtf",
    "GFF_GTF": ".gff3",
    "BED": ".bed",
    "ASSEMBLY": ".fasta",
    "CONTIGS": ".fasta",
    "SCAFFOLDS": ".fasta",
    "HAL": ".hal",
    "MAF": ".maf",
    "VG": ".vg",
    "TAR": ".tar",
    "GFA": ".gfa",
    "ODGI": ".odgi",
    "GBZ": ".gbz",
    "COUNTS": ".counts.tsv",
    "TPM_MATRIX": ".tpm.tsv",
    "ABUNDANCE": ".abundance.tsv",
    "HTML_REPORT": ".html",
    "PDF_REPORT": ".pdf",
    "STATS_FILE": ".stats.txt",
    "TRANSCRIPTS": ".transcripts.fasta",
    "GENE_EXPRESSION": ".expression.tsv",
    "TX_EXPRESSION": ".tx_expression.tsv",
    "KRAKEN_REPORT": ".kreport",
    "KRAKEN_OUTPUT": ".kraken",
    "METAPHLAN_PROFILE": ".metaphlan.tsv",
    "ALIGNMENT": ".aln.fasta",
    "PHYLOGENY_TREE": ".nwk",
    "PEAKS": ".peaks.bed",
    "BIGWIG": ".bw",
    "NARROW_PEAK": ".narrowPeak",
    "BROAD_PEAK": ".broadPeak",
    "SAMPLE_SHEET": ".csv",
    "H5AD": ".h5ad",
    "LOOM": ".loom",
    "SEURAT_OBJ": ".rds",
    "IMAGE": ".png",
    "JSON": ".json",
    "YAML": ".yaml",
    "CSV": ".csv",
    "TSV": ".tsv",
    "EMBEDDING": ".npy",
}

UNMAPPED_TYPES = (
    "STRING",
    "INT",
    "FLOAT",
    "BOOLEAN",
    "FILE",
    "DIRECTORY",
    "ANY",
    "INDEX_DIR",
    "QC_REPORT_DIR",
    "MULTIQC_REPORT",
    "HUMANN_OUTPUT",
    "BINS",
    "CELL_RANGER_OUT",
    "PAML_RESULTS",
)


@pytest.mark.parametrize(("type_name", "extension"), sorted(EXPECTED_EXTENSIONS.items()))
def test_file_extension_for_mapped_types(type_name: str, extension: str) -> None:
    assert file_extension_for(type_name) == extension


@pytest.mark.parametrize("type_name", UNMAPPED_TYPES)
def test_file_extension_for_types_without_a_file_format(type_name: str) -> None:
    assert file_extension_for(type_name) == ".out"


def test_file_extension_for_is_case_insensitive() -> None:
    assert file_extension_for("fastq") == ".fastq.gz"
    assert file_extension_for("narrow_peak") == ".narrowPeak"
    assert file_extension_for("vcf_gz") == ".vcf.gz"


@pytest.mark.parametrize("value", ["", "NOT_A_TYPE", "FASTQ ", None, 3])
def test_file_extension_for_unknown_values_fall_back(value: Any) -> None:
    assert file_extension_for(value) == ".out"
