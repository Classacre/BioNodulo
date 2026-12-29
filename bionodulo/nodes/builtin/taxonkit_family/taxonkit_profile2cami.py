"""Stable owner for ``taxonkit_profile2cami``."""

from typing import Any

from bionodulo.nodes.builtin.taxonomy_family.adapter import _TaxonKitProfile2CamiContract
from bionodulo.nodes.table_columns import UnpacksTablesNode, require_columns

from .adapter import TAXONKIT_PACKINGS


class TaxonKitProfile2CamiNode(UnpacksTablesNode, _TaxonKitProfile2CamiContract):
    NODE_ID = "taxonkit_profile2cami"
    UPSTREAM_SYMBOL = "TaxonKitProfile2CamiNode"
    CACHE_VERSION = "0.20.0-columns"
    PACKED_TABLES = ("input_file",)
    PACKINGS = TAXONKIT_PACKINGS

    @classmethod
    def CHECK_FILES(cls, inputs: dict[str, Any]) -> None:
        super().CHECK_FILES(inputs)
        # taxonkit leaves out a row that is too short, and so a comment at the end of the file.
        columns = {"taxid_field": inputs.get("taxid_field", 1), "abundance_field": inputs.get("abundance_field", 2)}
        require_columns(inputs["input_file"], columns, "taxonkit", not_rows=(b"#",), reads=TAXONKIT_PACKINGS)
