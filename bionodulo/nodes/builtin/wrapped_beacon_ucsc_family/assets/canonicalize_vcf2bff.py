#!/usr/bin/env python3
"""Remove host-specific vcf2bff metadata and write the records as a deterministic JSON array."""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path
from typing import Any, TextIO


RUNTIME_KEYS = {
    "cwd",
    "filein",
    "fileout",
    "hostname",
    "ncpuhost",
    "projectDir",
    "user",
}


def _open_input(path: Path) -> TextIO:
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open(encoding="utf-8")


def canonicalize(record: dict[str, Any]) -> dict[str, Any]:
    runtime = record.get("_info", {}).get("vcf2bff")
    if isinstance(runtime, dict):
        for key in RUNTIME_KEYS:
            runtime.pop(key, None)
    return record


def main() -> int:
    source, destination = map(Path, sys.argv[1:3])
    with _open_input(source) as input_handle, destination.open("w", encoding="utf-8", newline="\n") as output_handle:
        # vcf2bff.pl writes "[", one record per line followed by a comma, and "]".
        separator = "[\n"
        for line in input_handle:
            text = line.strip().rstrip(",")
            if text in ("", "[", "]"):
                continue
            record = canonicalize(json.loads(text))
            output_handle.write(separator)
            output_handle.write(json.dumps(record, sort_keys=True, separators=(",", ":")))
            separator = ",\n"
        output_handle.write("[]\n" if separator == "[\n" else "\n]\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
