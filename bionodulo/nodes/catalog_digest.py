"""Content digest of the shipped node catalog.

``catalog_digest`` is the catalog identity that the cloud worker image and the
website compare before a run (it is pinned in
``bionodulo/nodes/generated/catalog.lock.json``). It covers the three manifests
that describe the catalog the app serves and runs: the node index (which module
defines each node), the node metadata (ports, parameters, requirements) and the
semantic contracts.

Each manifest is parsed and re-serialised canonically (sorted keys, compact
separators, UTF-8) before hashing, so only content can move the digest: a CRLF
checkout or a reformatted file hashes the same as the committed bytes.

Standard library only, so it also runs inside a worker image::

    python -m bionodulo.nodes.catalog_digest [app_root]
"""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

SCHEMA = "bionodulo.catalog-lock/v3"

INPUTS: dict[str, Path] = {
    "node_index": Path("bionodulo/nodes/node_index.json"),
    "node_metadata": Path("bionodulo/nodes/node_metadata.json"),
    "semantic_contracts": Path("bionodulo/nodes/generated/semantic_contracts.json"),
}

_DEFAULT_ROOT = Path(__file__).resolve().parents[2]


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha256(content: bytes) -> str:
    return "sha256:" + hashlib.sha256(content).hexdigest()


def compute_catalog_digest(app_root: Path) -> dict[str, Any]:
    """Return the catalog lock document for the app checkout at ``app_root``."""
    root = Path(app_root)
    documents = {name: json.loads((root / path).read_text(encoding="utf-8")) for name, path in INPUTS.items()}
    node_index = documents["node_index"]
    if not isinstance(node_index, dict):
        raise ValueError(f"{INPUTS['node_index']} must be a JSON object")
    return {
        "schema": SCHEMA,
        "catalog_digest": _sha256(_canonical(documents)),
        "node_count": len(node_index),
        "inputs": {name: _sha256(_canonical(document)) for name, document in documents.items()},
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 1 or (args and args[0] in {"-h", "--help"}):
        print("usage: python -m bionodulo.nodes.catalog_digest [app_root]", file=sys.stderr)
        return 2
    root = Path(args[0]) if args else _DEFAULT_ROOT
    try:
        lock = compute_catalog_digest(root)
    except (OSError, ValueError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(lock["catalog_digest"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
