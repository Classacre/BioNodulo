#!/usr/bin/env python3
"""Generate the builtin-node index (§44).

Loads ``bionodulo.nodes.builtin`` once into an isolated registry and writes
``node_index.json`` mapping every builtin node_id → the module that defines it,
plus ``node_metadata.json`` (the editor palette payload). The registry uses the
index to LAZILY import only the module holding a requested node (worker path),
instead of eagerly importing all ~1k (soon 10k+) modules on every run.

It also writes ``node_deferred_imports.json``: for each family (the package or
module directly under ``bionodulo/nodes/builtin``), the builtin modules its
code imports inside functions. The registry imports those along with the
family, so node code running in a worker thread never imports a builtin module
for the first time; the families those modules belong to are handled the same
way when they are imported.

This is a BUILD-TIME step: run it whenever builtin nodes change, then
``scripts/compile_catalog.py`` to refresh the catalog lock. A test
(``tests/test_node_index.py``) asserts the committed index matches a live load,
so it cannot silently drift.

Usage:  python scripts/gen_node_index.py         # writes node_index.json, node_metadata.json, node_deferred_imports.json
        python scripts/gen_node_index.py --check  # exit 1 if stale (CI)
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import sys
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Iterable, Iterator

# Ensure the repo root is importable when run directly.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from bionodulo.nodes.base import BaseNode  # noqa: E402
from bionodulo.nodes.node_info import node_info  # noqa: E402
from bionodulo.nodes.registry import NodeRegistry, _family, _node_classes_in  # noqa: E402

INDEX_PATH = _REPO_ROOT / "bionodulo" / "nodes" / "node_index.json"
METADATA_PATH = _REPO_ROOT / "bionodulo" / "nodes" / "node_metadata.json"
DEFERRED_IMPORTS_PATH = _REPO_ROOT / "bionodulo" / "nodes" / "node_deferred_imports.json"
BUILTIN_DIR = _REPO_ROOT / "bionodulo" / "nodes" / "builtin"
BUILTIN_PACKAGE = "bionodulo.nodes.builtin"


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
    just to render the node list (§44). Each entry comes straight from the
    loaded class, so the manifest describes exactly the nodes that exist.
    """
    node_classes = _builtin_registry().all()
    return {node_id: node_info(node_classes[node_id]) for node_id in sorted(node_classes)}


def render_metadata(metadata: dict[str, object]) -> str:
    """Return the text of node_metadata.json for ``metadata``.

    Only the node ids are sorted. Inside an entry every key keeps the order
    the node declares it in: the editor lays out a node's widgets and ports in
    the order of its inputs, and the app serves these entries as they are.
    """
    # Compact (no indent) — this file gets large (2MB@1k, 20MB@10k); it's machine-read.
    return json.dumps(metadata, separators=(",", ":")) + "\n"


def builtin_module_files(builtin_dir: Path = BUILTIN_DIR) -> dict[str, Path]:
    """Return ``{module name: file}`` for every module a walk of the builtin package imports."""
    modules: dict[str, Path] = {}
    pending = [(builtin_dir, BUILTIN_PACKAGE)]
    while pending:
        directory, package = pending.pop()
        if not (directory / "__init__.py").is_file():
            continue
        for path in sorted(directory.iterdir()):
            if path.name.startswith((".", "__pycache__")):
                continue
            if path.is_dir():
                pending.append((path, f"{package}.{path.name}"))
            elif path.suffix == ".py":
                modules[package if path.name == "__init__.py" else f"{package}.{path.stem}"] = path
    return modules


def _function_level_imports(node: ast.AST, in_function: bool = False) -> Iterator[ast.Import | ast.ImportFrom]:
    """Yield the import statements that run only when a function body runs."""
    for child in ast.iter_child_nodes(node):
        if in_function and isinstance(child, (ast.Import, ast.ImportFrom)):
            yield child
        nested = in_function or isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
        yield from _function_level_imports(child, nested)


def _imported_modules(
    statement: ast.Import | ast.ImportFrom, importer: str, importer_is_package: bool, known: set[str]
) -> set[str]:
    """The modules an import statement makes Python import (submodules named in a ``from`` included)."""
    if isinstance(statement, ast.Import):
        return {alias.name for alias in statement.names}
    if statement.level:
        parts = importer.split(".") if importer_is_package else importer.split(".")[:-1]
        parts = parts[: len(parts) - statement.level + 1]
        base = ".".join([*parts, statement.module] if statement.module else parts)
    else:
        base = statement.module or ""
    return {f"{base}.{alias.name}" if f"{base}.{alias.name}" in known else base for alias in statement.names}


def build_deferred_imports(builtin_dir: Path = BUILTIN_DIR) -> dict[str, list[str]]:
    """Return ``{family: [builtin modules its code imports inside functions]}``.

    A family is the package or module directly under ``bionodulo.nodes.builtin``.
    Read from the source, so nothing is imported. Modules a family imports at
    the top of a file are left out: they are imported with the family anyway.
    """
    modules = builtin_module_files(builtin_dir)
    known = {name for name in modules if name.startswith(BUILTIN_PACKAGE + ".")}
    deferred: dict[str, set[str]] = {}
    for importer in sorted(known):
        path = modules[importer]
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for statement in _function_level_imports(tree):
            for target in _imported_modules(statement, importer, path.name == "__init__.py", known):
                if target in known and target != importer:
                    deferred.setdefault(_family(importer), set()).add(target)
    return {family: sorted(targets) for family, targets in sorted(deferred.items())}


def render_deferred_imports(deferred: dict[str, list[str]]) -> str:
    """Return the text of node_deferred_imports.json for ``deferred``."""
    return json.dumps(deferred, indent=2, sort_keys=True) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 if outputs are stale")
    args = ap.parse_args()

    index = build_index()
    index_payload = json.dumps(index, indent=2, sort_keys=True) + "\n"
    metadata_payload = render_metadata(build_metadata())
    deferred_payload = render_deferred_imports(build_deferred_imports())

    if args.check:
        stale = []
        if (INDEX_PATH.read_text() if INDEX_PATH.exists() else "") != index_payload:
            stale.append("node_index.json")
        if (METADATA_PATH.read_text() if METADATA_PATH.exists() else "") != metadata_payload:
            stale.append("node_metadata.json")
        if (DEFERRED_IMPORTS_PATH.read_text() if DEFERRED_IMPORTS_PATH.exists() else "") != deferred_payload:
            stale.append(DEFERRED_IMPORTS_PATH.name)
        if stale:
            print(
                f"STALE: {', '.join(stale)}. Run: python scripts/gen_node_index.py",
                file=sys.stderr,
            )
            return 1
        print(f"node index + metadata + deferred imports are up to date ({len(index)} nodes).")
        return 0

    # Write LF on every host so a regeneration on Windows leaves no diff.
    INDEX_PATH.write_text(index_payload, encoding="utf-8", newline="\n")
    METADATA_PATH.write_text(metadata_payload, encoding="utf-8", newline="\n")
    DEFERRED_IMPORTS_PATH.write_text(deferred_payload, encoding="utf-8", newline="\n")
    print(
        f"Wrote {INDEX_PATH.name} ({len(index)} nodes) + {METADATA_PATH.name} ({len(metadata_payload) // 1024} KB)"
        f" + {DEFERRED_IMPORTS_PATH.name}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
