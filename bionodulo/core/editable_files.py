"""The text files a person can edit in the app: known by the ending of their name, up to a size."""

from __future__ import annotations

import os

EDITABLE_ENDINGS = frozenset({
    "csv", "tsv", "tab", "txt", "md", "markdown", "json", "jsonl", "ndjson", "geojson", "yaml", "yml",
    "bed", "gff", "gff3", "gtf", "vcf", "fa", "fasta", "fna", "faa", "log", "r", "py",
})
MAX_EDITED_BYTES = 5 * 1024 * 1024


def has_editable_ending(name: str) -> bool:
    return os.path.splitext(name)[1].lower().removeprefix(".") in EDITABLE_ENDINGS
