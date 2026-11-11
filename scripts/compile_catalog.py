#!/usr/bin/env python3
"""Write or check the catalog lock, ``bionodulo/nodes/generated/catalog.lock.json``.

The lock pins ``catalog_digest``: the catalog identity that the release
workflow bakes into the cloud worker image and gives the website, which compare
it before a run. The digest is computed by ``bionodulo.nodes.catalog_digest``
from node_index.json, node_metadata.json and semantic_contracts.json, so run
this after ``scripts/gen_node_index.py`` whenever nodes change.

Usage::

    python scripts/compile_catalog.py           # write the lock (same as --write)
    python scripts/compile_catalog.py --check   # exit 1 if the lock is stale
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from bionodulo.nodes.catalog_digest import compute_catalog_digest  # noqa: E402

LOCK_PATH = REPO_ROOT / "bionodulo" / "nodes" / "generated" / "catalog.lock.json"
NODE_INDEX = REPO_ROOT / "bionodulo" / "nodes" / "node_index.json"

# The live catalog size. Tests compare registry and index sizes with it.
EXPECTED_NODE_COUNT = len(json.loads(NODE_INDEX.read_text(encoding="utf-8")))


def render_lock(root: Path = REPO_ROOT) -> str:
    """Return the lock file text for the app checkout at ``root``."""
    return json.dumps(compute_catalog_digest(root), indent=2, ensure_ascii=False) + "\n"


def lock_is_fresh(lock_path: Path, expected: str) -> bool:
    """Compare parsed JSON, so a CRLF checkout of a fresh lock is not stale."""
    try:
        committed = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(committed == json.loads(expected))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="write the lock (the default)")
    mode.add_argument("--check", action="store_true", help="exit 1 if the lock is stale")
    args = parser.parse_args(argv)

    try:
        expected = render_lock()
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    digest = json.loads(expected)["catalog_digest"]
    if args.check:
        if not lock_is_fresh(LOCK_PATH, expected):
            print(f"STALE: {LOCK_PATH.name}. Run: python scripts/compile_catalog.py", file=sys.stderr)
            return 1
        print(f"{LOCK_PATH.name} is up to date ({digest}).")
        return 0
    LOCK_PATH.write_text(expected, encoding="utf-8", newline="\n")
    print(f"Wrote {LOCK_PATH.name} ({digest}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
