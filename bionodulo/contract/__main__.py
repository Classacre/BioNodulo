"""``python -m bionodulo.contract export --out <dir>``: write the contract's generated files.

Writes ``schema.json``, ``index.ts`` and ``fixtures/<Model>.json`` into the
directory and removes fixtures of models that no longer exist. Other files in
the directory (its README) are left alone.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from bionodulo.contract._export import build


def export(out: Path) -> list[Path]:
    """Write the generated files under ``out``; return the paths written."""
    files = build()
    written: list[Path] = []
    for relative, text in sorted(files.items()):
        path = out / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        written.append(path)
    fixture_dir = out / "fixtures"
    for stale in sorted(fixture_dir.glob("*.json")):
        if f"fixtures/{stale.name}" not in files:
            stale.unlink()
    return written


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m bionodulo.contract", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    export_parser = commands.add_parser("export", help="write schema.json, index.ts and fixtures/")
    export_parser.add_argument("--out", type=Path, required=True, help="the directory to write (contract/ at the repo root)")
    args = parser.parse_args(argv)
    written = export(args.out)
    print(f"wrote {len(written)} files to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
