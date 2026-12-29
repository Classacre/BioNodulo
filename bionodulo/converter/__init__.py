"""Workflow converters to and from CWL, Galaxy, Nextflow and Snakemake.

The names below load their converter module on first use: the CWL converter
imports the node registry, which a caller that only needs one format should
not pay for.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "export_references": "references",
    "export_to_cwl": "cwl_converter",
    "import_from_cwl": "cwl_converter",
    "export_to_galaxy": "galaxy_converter",
    "import_from_galaxy": "galaxy_converter",
    "export_to_nextflow": "nextflow_converter",
    "import_from_nextflow": "nextflow_converter",
    "export_to_snakemake": "snakemake_converter",
    "import_from_snakemake": "snakemake_converter",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
