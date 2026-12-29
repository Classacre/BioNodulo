"""Focused owner for ``chewbbaca_allelecallevaluator``."""

from .adapter import _ChewBBACAAlleleCallEvaluatorContract


class ChewBBACAAlleleCallEvaluatorNode(_ChewBBACAAlleleCallEvaluatorContract):
    NODE_ID = "chewbbaca_allelecallevaluator"
    OUTPUT_NAME_BY_BASENAME = {
        "output.html": "html_file",
        "cgMLST_MSA.fasta": "cgMLST_MSA",
        "cgMLST_profiles.tsv": "cgMLST_profiles",
        "distance_matrix_symmetric.tsv": "distance_matrix_symmetric",
        "masked_profiles.tsv": "masked_profiles",
        "presence_absence.tsv": "presence_absence",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "ChewBBACAAlleleCallEvaluatorNode"
