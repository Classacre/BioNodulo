"""Consensus of existing Newick trees with a manifest."""

from __future__ import annotations

import json
import re
from io import StringIO
from pathlib import Path
from typing import Any, NamedTuple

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

ROOTED_ELSEWHERE = (
    "Rooted elsewhere than the other trees: {trees}. In trees with a root a grouping is what stands below a node, so "
    "one that these trees hold from its other side is not counted for them: its support is lower than the number of "
    "trees that hold it, or it is left out. If the roots say nothing, write the trees without one, with three "
    "branches at the base"
)
ROOT_LEFT_OUT = (
    "Compared without their roots: {trees}. Another tree has none (it has three branches at its base), so all of "
    "them are compared as trees without a root"
)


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


def _branches_of(tree: Any) -> dict[frozenset[str], float | None]:
    """Every branch of a tree with its length, by the leaves that are below it."""
    branches = _clades_of(tree)
    branches.update({frozenset({leaf.name or ""}): leaf.branch_length for leaf in tree.get_terminals()})
    branches.pop(frozenset(_leaf_names(tree)), None)
    return branches


def _base_of(tree: Any) -> list[Any]:
    """The parts a tree begins with, at the first place where it branches."""
    parts = list(tree.root.clades)
    while len(parts) == 1 and parts[0].clades:
        parts = list(parts[0].clades)
    return parts


def _is_rooted(tree: Any) -> bool:
    """Whether a Newick tree has a root, or only had to begin somewhere.

    Newick writes every tree from a base. A program that knows no root gives it
    three branches there (PHYLIP: "An unrooted tree should have its bottommost
    fork have a three-way split"; is.rooted of ape reads it the same way), and
    [&R] or [&U] in front of the tree says it outright.
    """
    said = re.match(r"&([RU])\b", str(tree.root.comment or "").strip(), re.IGNORECASE)
    return said.group(1).upper() == "R" if said else len(_base_of(tree)) <= 2


def _without_a_root(trees: list[Any], first: Any) -> list[dict[frozenset[str], float | None]]:
    """The branches of *trees*, the same one under the same leaves wherever a tree begins.

    Without a root a branch only splits the leaves in two. Of the two sides the
    one is taken that is below the branch when the tree begins where *first*
    does: beside a leaf at its base, as programs write it that begin at an
    outgroup or at the first name, else between three of its parts. A root cuts
    a branch in two, so the lengths of its pieces are added up.
    """
    everything = frozenset(_leaf_names(first))
    parts = _base_of(first)
    while len(parts) == 2 and any(part.clades for part in parts):
        inner = next(part for part in parts if part.clades)
        parts = [*(part for part in parts if part is not inner), *inner.clades]
    beside = min((part.name or "" for part in parts if not part.clades), default=None)
    between = [min(_leaf_names(part)) for part in parts[:3]]

    def below(side: frozenset[str]) -> frozenset[str]:
        if len(side) == 1 or len(side) == len(everything) - 1:
            return min(side, everything - side, key=len)
        above = beside in side if beside is not None else sum(leaf in side for leaf in between) > 1
        return everything - side if above else side

    found = []
    for tree in trees:
        branches: dict[frozenset[str], float | None] = {}
        for side, length in _branches_of(tree).items():
            known = branches.get(below(side))
            branches[below(side)] = length if known is None else known if length is None else known + length
        found.append(branches)
    return found


def _rooted_elsewhere(branches: list[dict[frozenset[str], float | None]], everything: frozenset[str]) -> list[int]:
    """The rooted trees that hold a split of at least half of the trees from the side that fewer trees do."""

    def stands_below(side: frozenset[str], held: dict[frozenset[str], float | None]) -> bool:
        # A leaf is below its branch in every tree, but the rest of the leaves only where the root is beside it.
        return side in held if len(side) > 1 else everything - side not in held

    elsewhere: set[int] = set()
    sides = {side for held in branches for side in held if len(side) > 1}
    for side in {min(side, everything - side, key=sorted) for side in sides}:
        holders = [
            {index for index, held in enumerate(branches) if stands_below(one, held)}
            for one in (side, everything - side)
        ]
        usual, other = sorted(holders, key=lambda held: (-len(held), min(held, default=len(branches))))
        if len(usual | other) >= MAJORITY_CUTOFF * len(branches):
            elsewhere |= other - usual
    return sorted(elsewhere)


class Consensus(NamedTuple):
    """A consensus tree and how the trees were compared.

    *root_left_out* are the positions of the trees whose root does not count,
    and *rooted_elsewhere* those of the trees whose root keeps a grouping they
    share with the others from being counted. *as_rooted* is what the trees
    give when every one is taken as it is written.
    """

    newick: str
    compared_as: str
    root_left_out: list[int]
    rooted_elsewhere: list[int]
    as_rooted: str


def _majority_consensus(paths: list[Path]) -> Consensus:
    """The majority-rule consensus of the trees, which does not depend on where a tree without a root begins.

    Trees that all have a root are compared by their clades, because what
    stands together below a node is what a root says. As soon as one tree has
    none, all are compared by the splits of their branches, as Consense and ape
    do: where such a tree begins is the choice of the program that wrote it.
    """
    from Bio import Phylo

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
    branches = [_branches_of(tree) for tree in trees]
    as_rooted = _newick_of(branches, everything, rooted=True)
    rooted = [index for index, tree in enumerate(trees) if _is_rooted(tree)]
    if len(rooted) == len(trees):
        return Consensus(as_rooted, "rooted trees", [], _rooted_elsewhere(branches, everything), as_rooted)
    first = next(tree for index, tree in enumerate(trees) if index not in rooted)
    splits = _newick_of(_without_a_root(trees, first), everything, rooted=False)
    return Consensus(splits, "unrooted trees", rooted, [], as_rooted)


def _newick_of(branches: list[dict[frozenset[str], float | None]], everything: frozenset[str], *, rooted: bool) -> str:
    """The tree of the groupings that at least half of the trees hold, whose *branches* are given."""
    from Bio import Phylo
    from Bio.Phylo import BaseTree

    counts: dict[frozenset[str], list[float | None]] = {}
    for held in branches:
        for names, length in held.items():
            if len(names) > 1:
                counts.setdefault(names, []).append(length)

    def rank(names: frozenset[str]) -> tuple[int, int, tuple[str, ...]]:
        """Most supported first, then the widest, then by name.

        So the choice between two groupings that cannot both stand does not
        depend on the files' leaf order, nor on where a tree without a root
        begins: there the smaller side of a split stands for it.
        """
        shown = names if rooted else min(names, everything - names, key=lambda side: (len(side), sorted(side)))
        return len(counts[names]), len(shown), tuple(sorted(shown))

    kept: list[frozenset[str]] = []
    for names in sorted(counts, key=rank, reverse=True):
        if len(counts[names]) < MAJORITY_CUTOFF * len(branches):
            break
        if all(names <= taken or taken <= names or not (names & taken) for taken in kept):
            kept.append(names)

    inside = sorted(kept, key=len, reverse=True)
    children: dict[frozenset[str], list[frozenset[str]]] = {everything: []}
    children.update({names: [] for names in inside})
    for names in inside:
        holder = min((other for other in children if names < other), key=len)
        children[holder].append(names)

    leaf_lengths = {
        name: _mean_length([held.get(frozenset({name})) for held in branches], len(branches)) for name in everything
    }

    def build(names: frozenset[str]) -> Any:
        clade = BaseTree.Clade()
        inner = sorted(children[names], key=lambda part: (-len(part), tuple(sorted(part))))
        clade.clades.extend(build(part) for part in inner)
        covered = frozenset().union(*inner) if inner else frozenset()
        clade.clades.extend(
            BaseTree.Clade(name=name, branch_length=leaf_lengths[name]) for name in sorted(names - covered)
        )
        if names != everything:
            clade.confidence = 100.0 * len(counts[names]) / len(branches)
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
        "the percentage of trees that hold them; all trees need the same taxa and no repeated leaf name). "
        "A tree with three branches at its base has no root: as soon as one is among them, the trees are compared "
        "without their roots. first returns the first tree. support_count in the manifest counts trees identical "
        "to this one, not clade support."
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

    @classmethod
    def IS_CHANGED(cls, inputs: dict[str, Any]) -> Any:
        """Something to tell a key by only where the root of a tree counted before and does not now."""
        if str(inputs.get("consensus_method") or "majority") != "majority":
            return None
        try:
            consensus = _majority_consensus([Path(path) for path in _split_text_list(inputs.get("tree_files"))])
        except Exception:  # noqa: BLE001 - the step stops over the same trees and says why
            return None
        return None if consensus.newick == consensus.as_rooted else "compared without roots"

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
        comparison: dict[str, Any] = {}
        if consensus_method == "first":
            selected_newick = entries[0]["newick"]
            selected_index = 0
        else:
            consensus = _majority_consensus(tree_files)
            selected_newick = consensus.newick
            selected_index = None
            left_out, elsewhere = (
                [str(tree_files[index]) for index in positions]
                for positions in (consensus.root_left_out, consensus.rooted_elsewhere)
            )
            comparison = {
                "compared_as": consensus.compared_as, "root_left_out": left_out, "rooted_elsewhere": elsewhere,
            }
            if context is not None:
                context.log("info", f"Compared as {consensus.compared_as}")
                for said, named in ((ROOT_LEFT_OUT, left_out), (ROOTED_ELSEWHERE, elsewhere)):
                    if named:
                        more = f" and {len(named) - 8} more" if len(named) > 8 else ""
                        context.log("warn", said.format(trees=", ".join(Path(path).name for path in named[:8]) + more))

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
                    **comparison,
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
