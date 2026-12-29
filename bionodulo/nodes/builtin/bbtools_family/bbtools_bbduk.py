"""Focused owner for ``bbtools_bbduk``."""

from .adapter import BBToolsBBDukNode as _NodeContract


class BBToolsBBDukNode(_NodeContract):
    NODE_ID = "bbtools_bbduk"
    OUTPUT_NAME_BY_BASENAME = {
        "forward_unmatched.fastq": "forward_unmatched",
        "reverse_unmatched.fastq": "reverse_unmatched",
        "forward_matched.fastq": "forward_matched",
        "reverse_matched.fastq": "reverse_matched",
        "singletons.fastq": "singletons",
        "stats.tsv": "stats",
        "refstats.tsv": "refstats",
        "rpkm.tsv": "rpkm",
        "kmer_dump.fasta": "dump",
        "base_composition_histogram.tsv": "base_composition_histogram",
        "quality_histogram.tsv": "quality_histogram",
        "quality_count_histogram.tsv": "quality_count_histogram",
        "average_quality_histogram.tsv": "average_quality_histogram",
        "boxplot_quality_histogram.tsv": "boxplot_quality_histogram",
        "read_length_histogram.tsv": "read_length_histogram",
        "polymer_length_histogram.tsv": "polymer_length_histogram",
        "gc_histogram.tsv": "gc_histogram",
        "entropy_histogram.tsv": "entropy_histogram",
        "bbduk.log": "log",
    }
    CACHE_VERSION = "39.08+galaxy4-outputs-by-name-reference-refused"
