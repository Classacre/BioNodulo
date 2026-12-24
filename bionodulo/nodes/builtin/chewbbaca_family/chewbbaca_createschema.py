"""Focused owner for ``chewbbaca_createschema``."""

from .adapter import _ChewBBACACreateSchemaContract


class ChewBBACACreateSchemaNode(_ChewBBACACreateSchemaContract):
    NODE_ID = "chewbbaca_createschema"
    OUTPUT_NAME_BY_BASENAME = {
        "schema_seed.zip": "schema",
        "invalid_cds.txt": "txt_file",
        "cds_coordinates.tsv": "tsv_file",
    }
    CACHE_VERSION = "outputs-by-name"
    UPSTREAM_SYMBOL = "ChewBBACACreateSchemaNode"
