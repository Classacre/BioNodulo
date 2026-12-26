"""Stable owner for ``taxonkit_name2taxid``."""

from typing import Any

from bionodulo.nodes.builtin.taxonomy_family.adapter import _TaxonKitName2TaxidContract
from bionodulo.nodes.table_columns import UnpacksTablesNode, require_columns

from .adapter import EVERY_LINE_IS_A_ROW, TAXONKIT_PACKINGS


class TaxonKitName2TaxidNode(UnpacksTablesNode, _TaxonKitName2TaxidContract):
    NODE_ID = "taxonkit_name2taxid"
    UPSTREAM_SYMBOL = "TaxonKitName2TaxidNode"
    CACHE_VERSION = "0.20.0-columns"
    PACKED_TABLES = ("input",)
    PACKINGS = TAXONKIT_PACKINGS

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        super().CHECK_FILES(inputs)
        require_columns(
            inputs["input"], {"name_field": inputs["name_field"]}, "taxonkit",
            reads=TAXONKIT_PACKINGS, besides=EVERY_LINE_IS_A_ROW,
        )
