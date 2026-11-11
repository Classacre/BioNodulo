#!/usr/bin/env python3
"""Generate the builtin-node index (§44).

Loads ``bionodulo.nodes.builtin`` once into an isolated registry and writes
``node_index.json`` mapping every builtin node_id → the module that defines it,
plus ``node_metadata.json`` (the editor palette payload). The registry uses the
index to LAZILY import only the module holding a requested node (worker path),
instead of eagerly importing all ~1k (soon 10k+) modules on every run.

This is a BUILD-TIME step: run it whenever builtin nodes change, then
``scripts/compile_catalog.py`` to refresh the catalog lock. A test
(``tests/test_node_index.py``) asserts the committed index matches a live load,
so it cannot silently drift.

Usage:  python scripts/gen_node_index.py         # writes node_index.json + node_metadata.json
        python scripts/gen_node_index.py --check  # exit 1 if stale (CI)
"""

from __future__ import annotations

import argparse
import importlib
import json
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Iterable

# Ensure the repo root is importable when run directly.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from bionodulo.nodes.base import BaseNode  # noqa: E402
from bionodulo.nodes.registry import NodeRegistry, _node_classes_in  # noqa: E402

INDEX_PATH = _REPO_ROOT / "bionodulo" / "nodes" / "node_index.json"
METADATA_PATH = _REPO_ROOT / "bionodulo" / "nodes" / "node_metadata.json"


@dataclass(frozen=True)
class NodeOwner:
    """One concrete, own-module builtin node class."""

    node_id: str
    module: str
    class_name: str

    @property
    def qualified_class(self) -> str:
        return f"{self.module}.{self.class_name}"


@cache
def _builtin_registry() -> NodeRegistry:
    """Import every builtin module once, into a registry nothing else shares.

    The index, the ownership records and the metadata all come from this one
    load, so a build pays for a single walk of the builtin tree.
    """
    registry = NodeRegistry.create_isolated()
    try:
        # strict: a module failing to import would silently drop its nodes from
        # the generated manifests, and the palette would advertise a catalog
        # nobody proved. A partial catalog is a build failure, not a warning.
        registry.load_builtin_nodes(strict=True)
    except RuntimeError as error:
        raise SystemExit(f"{error}\n(index not generated)") from error
    return registry


def discover_node_owners() -> tuple[NodeOwner, ...]:
    """Return every unique own-module builtin ``BaseNode`` subclass.

    Owners are kept as individual records instead of being collapsed into an
    ID-keyed dictionary.  The registry keeps one class per ``NODE_ID`` (a later
    registration replaces an earlier one), so owners are read from the loaded
    modules themselves: that is what lets ``build_index`` detect two classes
    claiming the same ``NODE_ID``, even when both live in one module.
    """
    registry = _builtin_registry()
    owners: list[NodeOwner] = []
    seen_classes: set[type[BaseNode]] = set()
    for module_name in sorted(registry._loaded):
        for node_class in _node_classes_in(importlib.import_module(module_name), own_module_only=True):
            # A module may expose the same class under two names.  That is
            # one owner, unlike two distinct classes sharing a NODE_ID.
            if node_class in seen_classes:
                continue
            seen_classes.add(node_class)
            owners.append(NodeOwner(node_class.NODE_ID, node_class.__module__, node_class.__qualname__))
    return tuple(sorted(owners, key=lambda owner: (owner.node_id, owner.module, owner.class_name)))


def build_index(owners: Iterable[NodeOwner] | None = None) -> dict[str, str]:
    """Return ``{node_id: module_name}`` for every builtin node (sorted)."""
    discovered = tuple(owners) if owners is not None else discover_node_owners()
    owners_by_id: dict[str, list[NodeOwner]] = {}
    for owner in discovered:
        owners_by_id.setdefault(owner.node_id, []).append(owner)

    collisions = {node_id: node_owners for node_id, node_owners in owners_by_id.items() if len(node_owners) > 1}

    if collisions:
        details = []
        for node_id, node_owners in sorted(collisions.items()):
            qualified = " vs ".join(owner.qualified_class for owner in node_owners)
            details.append(f"{node_id}: {qualified}")
        raise SystemExit("Duplicate NODE_ID class owners (fix before indexing):\n  " + "\n  ".join(details))

    index = {owner.node_id: owner.module for owner in discovered}
    return dict(sorted(index.items()))


def build_metadata() -> dict[str, object]:
    """Return the full {node_id: object_info} metadata for all builtin nodes.

    This is the editor palette payload — metadata only, no executable classes.
    The app serves it statically so the editor doesn't import every node class
    just to render the node list (§44).
    """
    return _builtin_registry().object_info()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 if outputs are stale")
    args = ap.parse_args()

    index = build_index()
    index_payload = json.dumps(index, indent=2, sort_keys=True) + "\n"
    metadata = build_metadata()
    # Registry.object_info() seeds itself from the metadata manifest that is already
    # on disk and overlays the nodes it loaded, so a node whose module was deleted
    # survives in the manifest forever. Left alone, that made the manifest unable to
    # shrink: removing four vcflib modules still produced a 1378-key file for a
    # 1374-node index, and the catalog build then refused to run. The manifest must
    # describe exactly the nodes that exist, so drop anything not in the index.
    stale_keys = sorted(set(metadata) - set(index))
    if stale_keys:
        print(f"pruning {len(stale_keys)} removed node(s) from metadata: "
              f"{stale_keys[:8]}", file=sys.stderr)
        metadata = {key: value for key, value in metadata.items() if key in index}
    # Compact (no indent) — this file gets large (2MB@1k, 20MB@10k); it's machine-read.
    metadata_payload = json.dumps(metadata, sort_keys=True, separators=(",", ":")) + "\n"

    if args.check:
        stale = []
        if (INDEX_PATH.read_text() if INDEX_PATH.exists() else "") != index_payload:
            stale.append("node_index.json")
        if (METADATA_PATH.read_text() if METADATA_PATH.exists() else "") != metadata_payload:
            stale.append("node_metadata.json")
        if stale:
            print(
                f"STALE: {', '.join(stale)}. Run: python scripts/gen_node_index.py",
                file=sys.stderr,
            )
            return 1
        print(f"node index + metadata are up to date ({len(index)} nodes).")
        return 0

    INDEX_PATH.write_text(index_payload)
    # Write LF on every host so a regeneration on Windows leaves no diff.
    METADATA_PATH.write_text(metadata_payload, encoding="utf-8", newline="\n")
    print(f"Wrote {INDEX_PATH.name} ({len(index)} nodes) + {METADATA_PATH.name} ({len(metadata_payload) // 1024} KB).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
