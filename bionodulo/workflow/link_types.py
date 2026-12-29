"""Whether the declared types of a link disagree for certain.

The types of the library are names, and many say little: a table preview takes
a ``FILE``, a report is a ``TXT``. So the check speaks only where both ends
name a kind of data it knows. Of the kinds in one group a tool often takes any
(reads or sequences in FASTA, places in BED, GFF, VCF or a plain table), so
they count as one. What stands in no group is not judged: a wrong warning is
worse than a missing one.
"""

from __future__ import annotations

from typing import Any

from bionodulo.workflow.graph import WorkflowGraph
from bionodulo.workflow.ui_nodes import port_types
from bionodulo.workflow.validation import SUBGRAPH_NODE_TYPE

_GROUPS: dict[str, frozenset[str]] = {
    "sequences": frozenset({"FASTQ", "FASTA", "ASSEMBLY", "CONTIGS"}),
    "alignments": frozenset({"BAM", "SAM", "CRAM"}),
    "places and tables": frozenset({
        "BED", "BEDGRAPH", "NARROW_PEAK", "BIGWIG", "GFF", "GFF3", "GTF", "GTF22", "GFF_GTF", "VCF", "VCF_GZ", "BCF",
        "TSV", "CSV", "TABLE", "TABULAR", "XLSX", "COUNTS", "ABUNDANCE",
    }),
    "indexes": frozenset({"BAI", "VCF_INDEX", "FASTA_INDEX"}),
    "cells": frozenset({"H5AD", "LOOM"}),
    "trees": frozenset({"PHYLOGENY_TREE", "NEWICK", "PHYLOXML"}),
    "graphs": frozenset({"GFA", "GBZ", "ODGI", "VG"}),
    "pages and pictures": frozenset({"IMAGE", "SVG", "HTML", "HTML_REPORT", "MULTIQC_REPORT", "PDF", "PDF_REPORT"}),
    "numbers and switches": frozenset({"INT", "FLOAT", "BOOLEAN"}),
}
_GROUP_OF = {name: group for group, names in _GROUPS.items() for name in names}
# FastQC reads the reads of a BAM file, and bedtools its places, where they ask for FASTQ or BED.
_ALSO_READ_AS = {"alignments": frozenset({"sequences", "places and tables"})}
# A path to these can be anything, but it is no number.
_SOME_FILE = frozenset({"FILE", "DIRECTORY", "TXT", "LOG", "STATS_FILE"})


def _bare(name: str) -> str:
    return name.removesuffix("_LIST")


def types_disagree(brings: frozenset[str], takes: frozenset[str]) -> bool:
    """Whether a value of the types *brings* cannot be what an input of the types *takes* reads."""
    sent = {_bare(name) for name in brings}
    read = {_bare(name) for name in takes}
    # The canvas lets a link through without a word when both are of one family (web/src/utils/typeCompat.ts).
    if not sent or not read or {name.split("_")[0] for name in sent} & {name.split("_")[0] for name in read}:
        return False
    groups = {_GROUP_OF.get(name) for name in read}
    if None in groups:
        return False
    known = _GROUP_OF.keys() | _SOME_FILE if groups == {"numbers and switches"} else _GROUP_OF.keys()
    if not sent <= known:
        return False
    sent_groups = {_GROUP_OF.get(name) for name in sent}
    return not any(group in groups or groups & _ALSO_READ_AS.get(group or "", frozenset()) for group in sent_groups)


def output_types(graph: WorkflowGraph, node_id: str, port: str) -> frozenset[str]:
    """The types of an output, read behind the port of a subgraph; empty when it does not say."""
    node = graph.nodes.get(node_id, {})
    if graph.node_type(node_id) == SUBGRAPH_NODE_TYPE:
        inner = _behind(graph, node, "output_ports", port)
        return output_types(*inner) if inner else frozenset()
    node_class = graph.node_class(node_id)
    names = list(getattr(node_class, "RETURN_NAMES", ()) or ())
    types = list(getattr(node_class, "RETURN_TYPES", ()) or ())
    return port_types(types[names.index(port)]) if port in names and names.index(port) < len(types) else frozenset()


def input_types_of(graph: WorkflowGraph, node_id: str, port: str) -> frozenset[str]:
    """The types an input takes, read behind the port of a subgraph; empty when it does not say."""
    node = graph.nodes.get(node_id, {})
    if graph.node_type(node_id) == SUBGRAPH_NODE_TYPE:
        inner = _behind(graph, node, "input_ports", port)
        return input_types_of(*inner) if inner else frozenset()
    declared = graph.input_types(node_id) or {}
    for section in ("required", "optional"):
        entries = declared.get(section)
        if isinstance(entries, dict) and port in entries:
            spec = entries[port]
            return port_types(spec[0] if isinstance(spec, (list, tuple)) and spec else spec)
    return frozenset()


def _behind(graph: WorkflowGraph, node: dict[str, Any], side: str, port: str) -> tuple[WorkflowGraph, str, str] | None:
    """The step and port inside the subgraph *node* that its own *port* stands for."""
    params = node.get("params")
    params = params if isinstance(params, dict) else {}
    ports, workflow = params.get(side), params.get("workflow")
    if not isinstance(workflow, dict):
        return None
    for entry in ports if isinstance(ports, list) else []:
        if isinstance(entry, dict) and str(entry.get("name", "") or "") == port:
            step = str(entry.get("innerNodeId", entry.get("inner_node_id", "")) or "")
            slot = str(entry.get("innerSlot", entry.get("inner_slot", "")) or "")
            return WorkflowGraph.read(workflow, graph.registry), step, slot
    return None
