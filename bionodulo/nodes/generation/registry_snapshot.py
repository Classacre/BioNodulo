"""What the bio.tools research commands share: the verified snapshot, the links
that nodes declare, node families and one usefulness score.

Only the operator scripts import this; the app never does.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from bionodulo.nodes._fsutil import sha256_file
from bionodulo.nodes.generation.discovery import _verified_records


# bio.tools tool types that imply something can be run on the machine.
EXECUTABLE_TYPES = frozenset({"Command-line tool", "Suite", "Script", "Workflow", "Library"})
# Download and link types that carry a machine-readable or reproducible artifact,
# as the registry spells them (compared case-folded). A candidate signal only.
DESCRIPTOR_TYPES = frozenset({
    "tool wrapper (cwl)", "tool wrapper (galaxy)", "tool wrapper (other)",
    "api specification", "command-line specification", "galaxy service",
})
CONTAINER_TYPES = frozenset({"container file", "vm image"})
PACKAGE_TYPES = frozenset({"source code", "software package", "binaries", "downloads page"})


def read_manifest(snapshot_dir: Path) -> dict[str, Any]:
    """The manifest of a complete snapshot whose registry.jsonl still has the recorded digest."""
    manifest = json.loads((snapshot_dir / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or manifest.get("complete") is not True:
        raise ValueError(f"{snapshot_dir} is not a complete verified snapshot")
    if sha256_file(snapshot_dir / "registry.jsonl") != f"sha256:{manifest.get('sha256')}":
        raise ValueError(f"{snapshot_dir}: registry.jsonl does not match the digest in its manifest")
    return manifest


def load_verified_snapshot(snapshot_dir: Path) -> tuple[dict[str, Any], Iterator[dict[str, Any]]]:
    """The manifest of a snapshot folder and its records, streamed.

    The digest is checked before the first record is handed out, so a caller
    writes nothing from a corrupt file. Record size, unique ids and the record
    count are checked while the records are read.
    """
    manifest = read_manifest(snapshot_dir)
    return manifest, _verified_records(snapshot_dir / "registry.jsonl", manifest)


def declared_links(root: Path, explicit: Mapping[str, str]) -> dict[str, str]:
    """Node id to lower-cased accession: the checked-in links, then the ids given by hand."""
    links = json.loads((root / "bionodulo/nodes/generated/biotools_links.json").read_text(encoding="utf-8"))["links"]
    declared = {node: str(entry["biotoolsID"]).lower() for node, entry in links.items()
                if entry.get("found") and entry.get("biotoolsID")}
    declared.update({node: accession.lower() for node, accession in explicit.items()})
    return declared


def family_of(module: str) -> str:
    """``bionodulo.nodes.builtin.samtools_family.sort`` belongs to ``samtools``."""
    return module.split("builtin.")[-1].split(".")[0].removesuffix("_family")


def link_types(record: Mapping[str, Any]) -> set[str]:
    """Case-folded download and link type labels.

    ``download[].type`` is a string but ``link[].type`` is a list; both are flattened.
    """
    labels: set[str] = set()
    for entry in (record.get("download") or []) + (record.get("link") or []):
        if not isinstance(entry, dict):
            continue
        raw = entry.get("type")
        for value in raw if isinstance(raw, list) else [raw]:
            if isinstance(value, str) and value.strip():
                labels.add(value.strip().casefold())
    return labels


def record_annotations(record: Mapping[str, Any]) -> dict[str, bool]:
    """Which kinds of metadata a registry record carries."""
    functions = [item for item in record.get("function") or [] if isinstance(item, dict)]

    def has_format(side: str) -> bool:
        return any(port.get("format") for function in functions
                   for port in function.get(side) or [] if isinstance(port, dict))

    return {
        "edam_operation": any(function.get("operation") for function in functions),
        "edam_topic": bool(record.get("topic")),
        "input_format": has_format("input"),
        "output_format": has_format("output"),
        "documentation": bool(record.get("documentation")),
        "version": bool(record.get("version")),
        "license": bool(record.get("license")),
        "homepage": bool(record.get("homepage")),
    }


def score_record(record: Mapping[str, Any]) -> tuple[int, list[str]]:
    """How promising a record is for attempting a node, with the reasons.

    Signals only: a high score says nothing about whether the tool installs or
    gives correct results. The signals are graded because a sum of yes/no
    answers leaves hundreds of records tied, which would make the order an
    alphabetical accident. Publication count is a rough proxy for research use
    and is capped for that reason.
    """
    types = {str(item) for item in record.get("toolType") or [] if item}
    labels = link_types(record)
    present = record_annotations(record)
    functions = [item for item in record.get("function") or [] if isinstance(item, dict)]
    publications = len(record.get("publication") or [])
    topics = len(record.get("topic") or [])
    operations = sum(len(function.get("operation") or []) for function in functions)
    signals = [
        (3 if "Command-line tool" in types else 0, "command-line tool"),
        (3 if labels & DESCRIPTOR_TYPES else 0, "machine-readable descriptor"),
        (2 if "tool wrapper (cwl)" in labels else 0, "CWL descriptor specifically"),
        (2 if labels & CONTAINER_TYPES else 0, "container image"),
        (2 if labels & PACKAGE_TYPES else 0, "package or binary distribution"),
        (1 if "command-line specification" in labels else 0, "explicit command-line specification"),
        (2 if present["edam_operation"] else 0, "EDAM operation annotated"),
        (1 if present["input_format"] else 0, "input format annotated"),
        (1 if present["output_format"] else 0, "output format annotated"),
        (1 if present["documentation"] else 0, "documentation URL"),
        (1 if present["license"] else 0, "license declared"),
        (min(publications, 5), "publication proxy for research use (capped at 5)"),
        (min(topics, 2), "EDAM topic annotation"),
        (min(operations, 3), "EDAM operation count"),
        (1 if "Linux" in (record.get("operatingSystem") or []) else 0, "declares Linux support"),
        (1 if present["version"] else 0, "version label present"),
    ]
    return sum(points for points, _ in signals), [f"+{points} {reason}" for points, reason in signals if points]


__all__ = [
    "CONTAINER_TYPES", "DESCRIPTOR_TYPES", "EXECUTABLE_TYPES", "PACKAGE_TYPES", "declared_links", "family_of",
    "link_types", "load_verified_snapshot", "read_manifest", "record_annotations", "score_record",
]
