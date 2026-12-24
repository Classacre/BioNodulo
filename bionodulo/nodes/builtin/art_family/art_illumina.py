"""Focused owner for ``art_illumina``."""

from .adapter import ARTIlluminaNode as _NodeContract


class ARTIlluminaNode(_NodeContract):
    NODE_ID = "art_illumina"
    OUTPUT_NAME_BY_BASENAME = {
        "output.fq": "output_fq1_single",
        "output1.fq": "output_fq1_paired",
        "output2.fq": "output_fq2_paired",
        "output.sam": "output_sam",
        "output.aln": "output_aln1_single",
        "output1.aln": "output_aln1_paired",
        "output2.aln": "output_aln2_paired",
    }
    CACHE_VERSION = "outputs-by-name"
