#!/usr/bin/env python3
"""Rewrite what beacon2-search printed as a JSON array of records.

beacon2-search prints each record as Python text (pprint), or one sentence
when nothing matched, so the file it fills cannot be read as JSON.
"""

from __future__ import annotations

import ast
import datetime
import json
import math
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any


def _value(node: ast.expr) -> Any:
    if isinstance(node, ast.Dict):
        return {_value(key): _value(value) for key, value in zip(node.keys, node.values)}
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_value(item) for item in node.elts]
    if isinstance(node, ast.Constant):
        value = node.value
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value.hex() if isinstance(value, bytes) else value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        value = _value(node.operand)
        return None if value is None else -value
    if isinstance(node, ast.Name) and node.id in ("nan", "inf"):
        return None
    if isinstance(node, ast.Call):
        # MongoDB's own types: ObjectId('...'), Int64(5), datetime.datetime(...)
        name = ast.unparse(node.func)
        if name == "datetime.datetime":
            return datetime.datetime(*[_value(part) for part in node.args]).isoformat()
        if len(node.args) == 1 and not node.keywords:
            return _value(node.args[0])
    return ast.unparse(node)


def records(printed: Iterable[str]) -> Iterator[Any]:
    """Read one record at a time: a query can print far more than fits in memory once parsed."""
    lines: list[str] = []
    for number, line in enumerate(printed):
        # The sequence query first prints the query it built, on one line.
        if number == 0 and line.startswith("Constructed query:"):
            continue
        if not lines and line.startswith("No records found"):
            return
        # pprint indents every line of a record but the first.
        if line.startswith("{") and lines:
            yield _record(lines)
            lines = []
        if lines or line.strip():
            lines.append(line)
    if not lines:
        raise SystemExit("beacon2-search printed neither records nor its 'No records found' line; see its messages")
    yield _record(lines)


def _record(lines: list[str]) -> Any:
    return _value(ast.parse("".join(lines).strip(), mode="eval").body)


def main() -> int:
    path = Path(sys.argv[1])
    rewritten = path.with_name(path.name + ".part")
    try:
        with path.open(encoding="utf-8") as printed, rewritten.open("w", encoding="utf-8", newline="\n") as handle:
            start = "[\n  "
            for record in records(printed):
                handle.write(start + json.dumps(record, indent=2, ensure_ascii=False).replace("\n", "\n  "))
                start = ",\n  "
            handle.write("[]\n" if start.startswith("[") else "\n]\n")
        rewritten.replace(path)
    finally:
        rewritten.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
