"""Focused owner for ``flash``."""

from .read_merging_adapter import FLASHNode as _NodeContract


class FLASHNode(_NodeContract):
    NODE_ID = "flash"
    OUTPUT_NAME_BY_BASENAME = {
        "out.extendedFrags.fastq": "merged_reads",
        "out.extendedFrags.fastq.gz": "merged_reads",
        "out.notCombined_1.fastq": "unmerged_forward_reads",
        "out.notCombined_1.fastq.gz": "unmerged_forward_reads",
        "out.notCombined_2.fastq": "unmerged_reverse_reads",
        "out.notCombined_2.fastq.gz": "unmerged_reverse_reads",
        "out.hist": "histogram_table",
        "flash.log": "raw_log",
        "out.histogram": "histogram_text",
        "out.hist.innie": "innie_histogram_table",
        "out.hist.outie": "outie_histogram_table",
        "out.histogram.innie": "innie_histogram_text",
        "out.histogram.outie": "outie_histogram_text",
    }
    CACHE_VERSION = "outputs-by-name"
