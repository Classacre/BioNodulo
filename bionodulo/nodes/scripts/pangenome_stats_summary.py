"""Summarize Panacus histgrowth tables for BioNodulo pangenome stats nodes."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import TextIO

# Shares are products of floats: 0.55 of 20 paths is 11.000000000000002.
_ROUNDING = 1e-9


def _read_table(handle: TextIO) -> tuple[list[str], list[list[str]], list[list[str]]]:
    """The comment lines, the four header rows and the value rows of a Panacus table."""
    lines = [line.rstrip("\r\n") for line in handle]
    comments = [line for line in lines if line.startswith("#")]
    rows = [line.split("\t") for line in lines if line and not line.startswith("#")]
    headers, values = rows[:4], rows[4:]
    if [row[0] for row in headers] != ["panacus", "count", "coverage", "quorum"]:
        raise ValueError("not a Panacus histgrowth table: the rows panacus, count, coverage and quorum are missing")
    if not values or any(len(row) != len(headers[0]) for row in [*headers, *values]):
        raise ValueError("the Panacus histgrowth table is cut short")
    return comments, headers, values


def _classes(histogram: list[int], core_threshold: float, shell_threshold: float) -> dict[str, int]:
    """``histogram[i]`` counts what lies on exactly ``i`` of the paths or groups."""
    paths = len(histogram) - 1
    core = shell = cloud = 0
    for found_in, amount in enumerate(histogram):
        if found_in == 0:
            continue
        if found_in >= core_threshold * paths - _ROUNDING:
            core += amount
        elif found_in >= shell_threshold * paths - _ROUNDING:
            shell += amount
        else:
            cloud += amount
    return {
        "core_features": core,
        "shell_features": shell,
        "cloud_features": cloud,
        "features_on_no_path": histogram[0],
    }


def summarize_table(handle: TextIO, core_threshold: float, shell_threshold: float) -> dict[str, object]:
    """Core, shell and cloud per counted quantity, and where each growth curve ends."""
    _comments, (kinds, counts, coverages, quorums), values = _read_table(handle)
    by_count: dict[str, dict[str, int]] = {}
    growth: list[dict[str, object]] = []
    for column in range(1, len(kinds)):
        if kinds[column] == "hist":
            histogram = [int(float(row[column])) for row in values]
            by_count[counts[column]] = _classes(histogram, core_threshold, shell_threshold)
        elif kinds[column] == "growth" and len(values) > 1:
            growth.append({
                "count": counts[column],
                "coverage": coverages[column],
                "quorum": quorums[column],
                "one_path": int(float(values[1][column])),
                "all_paths": int(float(values[-1][column])),
            })
    if not by_count:
        raise ValueError("the Panacus table has no coverage histogram; run histgrowth with --hist")

    summary: dict[str, object] = {
        "paths": len(values) - 1,
        "core_threshold": core_threshold,
        "shell_threshold": shell_threshold,
        "by_count": by_count,
        "growth": growth,
    }
    if len(by_count) == 1:
        summary.update(next(iter(by_count.values())))
    return summary


def growth_table(handle: TextIO) -> str:
    """The same table without the columns of the histogram."""
    comments, headers, values = _read_table(handle)
    kept = [column for column, kind in enumerate(headers[0]) if kind != "hist"]
    rows = ["\t".join(row[column] for column in kept) for row in [*headers, *values]]
    return "\n".join([*comments, *rows]) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--core-threshold", required=True, type=float)
    parser.add_argument("--shell-threshold", required=True, type=float)
    parser.add_argument("--growth-table", type=Path, help="also write the table without its histogram here")
    args = parser.parse_args()

    with args.input.open("r", encoding="utf-8", newline="") as handle:
        summary = summarize_table(handle, args.core_threshold, args.shell_threshold)
    if args.growth_table is not None:
        with args.input.open("r", encoding="utf-8", newline="") as handle:
            args.growth_table.write_text(growth_table(handle), encoding="utf-8", newline="\n")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
