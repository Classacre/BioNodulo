"""Consensus of existing Newick trees with a manifest."""

from __future__ import annotations

import json
from io import StringIO
from pathlib import Path
from typing import Any

from bionodulo.nodes.base import BaseNode

from .evidence import source_pinned
from .legacy import _phylogeny_node_output_dir, _split_text_list


def _canonical_newick(path: Path) -> str:
    from Bio import Phylo

    tree = Phylo.read(str(path), "newick")
    handle = StringIO()
    Phylo.write(tree, handle, "newick")
    return handle.getvalue().strip()


MAJORITY_CUTOFF = 0.5


def _leaf_names(tree: Any) -> list[str]:
    return [leaf.name or "" for leaf in tree.get_terminals()]


def _clades_of(tree: Any) -> dict[frozenset[str], float | None]:
    """The leaf-name set of every branching clade of one tree, with its branch length.

    A clade is named by the leaves below it, so the same clade is found whatever
    order the file lists its leaves or its children in. Clades of one leaf and the
    repeat of a leaf set (a clade with a single child) add no branching and are left
    out, so no clade is counted twice for one tree.
    """
    found: dict[frozenset[str], float | None] = {}
    for clade in tree.find_clades(terminal=False):
        names = frozenset(leaf.name or "" for leaf in clade.get_terminals())
        if len(names) < 2 or names in found:
            continue
        found[names] = clade.branch_length
    return found


def _mean_length(lengths: list[float | None], over: int) -> float:
    """The average branch length over the trees that hold the clade, a missing one counting zero."""
    return sum(length for length in lengths if length is not None) / over


def _majority_consensus_newick(paths: list[Path]) -> str:
    from Bio import Phylo
    from Bio.Phylo import BaseTree

    trees = [Phylo.read(str(path), "newick") for path in paths]
    for path, tree in zip(paths, trees):
        leaves = _leaf_names(tree)
        if len(set(leaves)) != len(leaves):
            repeated = sorted({leaf for leaf in leaves if leaves.count(leaf) > 1})
            raise ValueError(
                f"{path} names the same leaf more than once ({', '.join(repeated)}), "
                "so its clades cannot be compared with the other trees"
            )
    taxa = [sorted(_leaf_names(tree)) for tree in trees]
    if any(listed != taxa[0] for listed in taxa[1:]):
        raise ValueError("The trees do not all have the same taxa, so a majority-rule consensus cannot be built")

    everything = frozenset(taxa[0])
    counts: dict[frozenset[str], list[float | None]] = {}
    for tree in trees:
        for names, length in _clades_of(tree).items():
            counts.setdefault(names, []).append(length)

    # Most supported first, then the widest, then by name, so that the choice between
    # two clades that cannot both stand does not depend on the files' leaf order.
    candidates = sorted(
        (names for names in counts if names != everything),
        key=lambda names: (len(counts[names]), len(names), tuple(sorted(names))),
        reverse=True,
    )
    kept: list[frozenset[str]] = []
    for names in candidates:
        if len(counts[names]) < MAJORITY_CUTOFF * len(trees):
            break
        if all(names <= taken or taken <= names or not (names & taken) for taken in kept):
            kept.append(names)

    inside = sorted(kept, key=len, reverse=True)
    children: dict[frozenset[str], list[frozenset[str]]] = {everything: []}
    children.update({names: [] for names in inside})
    for names in inside:
        holder = min((other for other in children if names < other), key=len)
        children[holder].append(names)

    gathered: dict[str, list[float | None]] = {name: [] for name in everything}
    for tree in trees:
        for leaf in tree.get_terminals():
            gathered[leaf.name or ""].append(leaf.branch_length)
    leaf_lengths = {name: _mean_length(lengths, len(trees)) for name, lengths in gathered.items()}

    def build(names: frozenset[str]) -> Any:
        clade = BaseTree.Clade()
        inner = sorted(children[names], key=lambda part: (-len(part), tuple(sorted(part))))
        clade.clades.extend(build(part) for part in inner)
        covered = frozenset().union(*inner) if inner else frozenset()
        clade.clades.extend(
            BaseTree.Clade(name=name, branch_length=leaf_lengths[name]) for name in sorted(names - covered)
        )
        if names != everything:
            clade.confidence = 100.0 * len(counts[names]) / len(trees)
            clade.branch_length = _mean_length(counts[names], len(counts[names]))
        return clade

    handle = StringIO()
    Phylo.write(BaseTree.Tree(root=build(everything)), handle, "newick")
    return handle.getvalue().strip()


@source_pinned("phylogenetic_tree_builder")
class PhylogeneticTreeBuilderNode(BaseNode):
    """Build the majority-rule consensus of the given Newick trees, or take the first, and write a manifest."""

    NODE_ID = "phylogenetic_tree_builder"
    DISPLAY_NAME = "Phylo Tree Builder"
    CATEGORY = "phylogeny"
    DESCRIPTION = (
        "Build phylogenetic trees using multiple methods with consensus from existing Newick outputs. "
        "majority builds the majority-rule consensus (clades in at least half of the trees, written as "
        "the percentage of trees that hold them; all trees need the same taxa and no repeated leaf name); "
        "first returns the first tree. support_count in the manifest counts trees identical to this one, "
        "not clade support."
    )
    SEARCH_ALIASES = [
        "phylo tree builder",
        "consensus tree",
        "newick",
        "tree consensus",
        "phylogeny",
    ]
    RETURN_TYPES = ("NEWICK", "JSON")
    RETURN_NAMES = ("consensus_tree", "individual_trees")
    REQUIRES_EXTERNAL_TOOLS = False
    REQUIRED_CONDA_PACKAGES = ["biopython"]
    DOCUMENTATION_URL = "https://biopython.org/wiki/Phylo"
    VERSION = "1.0.0"
    CACHE_VERSION = "1.0.0-clade-consensus-by-name"

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "tree_files": (
                    "FILE",
                    {"description": "Newline- or comma-separated Newick tree files"},
                ),
            },
            "optional": {
                "methods": (
                    "STRING",
                    {"default": "", "description": "Names corresponding to tree_files"},
                ),
                "consensus_method": (
                    "STRING",
                    {"default": "majority", "options": ["majority", "first"]},
                ),
            },
            "hidden": {},
        }

    async def run(self, **kwargs: Any) -> tuple[str, str]:
        context = kwargs.pop("context", None)
        tree_files = [Path(path) for path in _split_text_list(kwargs.get("tree_files"))]
        if not tree_files:
            raise ValueError("At least one tree file is required")

        methods = _split_text_list(kwargs.get("methods"))
        consensus_method = str(kwargs.get("consensus_method", "majority") or "majority")
        if consensus_method not in {"majority", "first"}:
            raise ValueError(f"Unsupported consensus method: {consensus_method}")

        entries: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        for index, path in enumerate(tree_files):
            if not path.exists():
                raise ValueError(f"Tree file not found: {path}")
            newick = _canonical_newick(path)
            counts[newick] = counts.get(newick, 0) + 1
            entries.append(
                {
                    "method": methods[index] if index < len(methods) else f"tree_{index + 1}",
                    "path": str(path),
                    "newick": newick,
                }
            )

        selected_index: int | None
        if consensus_method == "first":
            selected_newick = entries[0]["newick"]
            selected_index = 0
        else:
            selected_newick = _majority_consensus_newick(tree_files)
            selected_index = None

        for entry in entries:
            entry["support_count"] = counts[entry["newick"]]
            entry["selected"] = selected_index is not None and entry["newick"] == selected_newick

        out_dir = _phylogeny_node_output_dir(self, context)
        consensus_path = out_dir / "consensus_tree.nwk"
        manifest_path = out_dir / "individual_trees.json"
        consensus_path.write_text(selected_newick + "\n", encoding="utf-8")
        manifest_path.write_text(
            json.dumps(
                {
                    "consensus_method": consensus_method,
                    "selected_tree_index": selected_index,
                    "tree_count": len(entries),
                    "trees": entries,
                },
                indent=2,
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        return str(consensus_path), str(manifest_path)

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        node_out = Path(output_dir) / cls.NODE_ID
        node_out.mkdir(parents=True, exist_ok=True)
        return [node_out / "consensus_tree.nwk", node_out / "individual_trees.json"]
