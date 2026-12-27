"""Stable owner for ``cutesv``."""

from bionodulo.nodes.table_columns import UnpacksTablesNode

from .legacy import _CuteSVContract


class CuteSVNode(UnpacksTablesNode, _CuteSVContract):
    NODE_ID = "cutesv"
    # cuteSV 2.1.1 finds no variant with another packed genome and writes a VCF of nothing but its header.
    ONLY_BGZIP = ("reference",)
