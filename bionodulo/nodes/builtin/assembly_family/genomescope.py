"""Focused owner for ``genomescope``."""

from .assembly_qc_adapter import GenomeScopeNode as _NodeContract


class GenomeScopeNode(_NodeContract):
    NODE_ID = "genomescope"
    OUTPUT_NAME_BY_BASENAME = {
        "linear_plot.png": "linear_plot",
        "log_plot.png": "log_plot",
        "transformed_linear_plot.png": "transformed_linear_plot",
        "transformed_log_plot.png": "transformed_log_plot",
        "model.txt": "model",
        "summary.txt": "summary",
        "progress.txt": "progress",
        "SIMULATED_testing.tsv": "model_params",
    }
    CACHE_VERSION = "outputs-by-name"
