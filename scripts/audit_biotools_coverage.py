#!/usr/bin/env python
"""Account for every record of a verified bio.tools snapshot against the local nodes.

One run writes three views into ``--output-dir``:

* coverage: ``biotools-coverage.json``, ``node-inventory.json``,
  ``biotools-gap-ledger.jsonl``, ``biotools-discovery.json`` and
  ``biotools-links-refreshed.json``;
* builtin expansion: ``ledger.jsonl`` (one row per accession),
  ``ledger-functions.jsonl``, ``expansion-cohort.jsonl`` and
  ``ledger-summary.json``;
* worklist: ``gap-candidates.jsonl``, the records with a local interface that no
  node declares or is named after, best first.

Declared links and exact-name candidates are deliberately separate. Neither
means a binary is installed or an analysis has been scientifically validated,
and nothing here infers executable coverage from metadata. Unknown facts stay
``null`` or ``[]``; gaps are never filled with plausible values.

Each ledger row is in exactly one state:

``reference_only``
    Kept as discovery metadata: no local interface is annotated, a builtin
    already covers the record, or it is in the unprocessed tail.
``candidate``
    Selected into the prioritized cohort. Unfinished: carries an owner and a
    next step.
``executable_admitted``
    A tested operation was admitted from this record, with a real queued run
    and an independent oracle. Only the curated outcome file sets this.
``blocked``
    A specific, machine-readable blocker prevents admission.

Usage:
    python -m scripts.audit_biotools_coverage \
        --snapshot-dir reports/biotools_registry/current \
        --output-dir reports/biotools_registry/current/coverage \
        --outcomes reports/biotools_registry/expansion-outcomes.json
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import time

from bionodulo.nodes._fsutil import sha256_file
from bionodulo.nodes.generation.registry_snapshot import (
    CONTAINER_TYPES,
    DESCRIPTOR_TYPES,
    EXECUTABLE_TYPES,
    PACKAGE_TYPES,
    declared_links,
    family_of,
    link_types,
    load_verified_snapshot,
    record_annotations,
    score_record,
)

ROOT = Path(__file__).resolve().parent.parent

# Node types whose bio.tools id cannot be read from the family or node id.
EXPLICIT_IDS: dict[str, str] = {
    "featurecounts": "featurecounts",
    "samtools_view": "samtools",
    "samtools_sort": "samtools",
    "samtools_index": "samtools",
    "samtools_flagstat": "samtools",
    "samtools_bam_to_cram": "samtools",
    "samtools_cram_to_bam": "samtools",
    "sam_to_bam": "samtools",
    "bam_to_sam": "samtools",
    "hisat2_align": "hisat2",
    "hisat2_build": "hisat2",
    "bwa_mem": "bwa",
    "bwa_mem2": "bwa-mem2",
    "fastqc": "fastqc",
    "multiqc": "multiqc",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def normalized(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (value or "").casefold())


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def write_lines(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _edam_uris(terms: list | dict | None) -> list[str]:
    if not terms:
        return []
    if isinstance(terms, dict):
        terms = [terms]
    uris: set[str] = set()
    for term in terms:
        if isinstance(term, str):
            if term.startswith("http"):
                uris.add(term)
        elif isinstance(term, dict):
            uri = term.get("uri") or term.get("term")
            if uri:
                uris.add(uri)
    return sorted(uris)


def summarize(record: dict) -> dict:
    """The parts of a registry record that ``biotools_links.json`` keeps for a node."""
    functions = []
    for function in record.get("function", []) or []:
        ports = {
            side: [{"data": _edam_uris(item.get("data")), "formats": _edam_uris(item.get("format"))}
                   for item in function.get(side[:-1], []) or []]
            for side in ("inputs", "outputs")
        }
        functions.append({"operations": _edam_uris(function.get("operation") or function.get("function")), **ports})
    return {
        "biotoolsID": record.get("biotoolsID"),
        "biotoolsCURIE": record.get("biotoolsCURIE"),
        "name": record.get("name"),
        "toolType": record.get("toolType", []),
        "topic": _edam_uris(record.get("topic")),
        "description": (record.get("description") or "")[:300],
        "homepage": record.get("homepage"),
        "documentation": next(
            (link.get("url") for link in record.get("documentation", []) or []
             if isinstance(link, dict) and link.get("url")),
            None,
        ),
        "license": record.get("license"),
        "version": record.get("version", [])[-6:],
        "functions": functions,
    }


def _node_inventory(node_index: dict, metadata: dict, declared: dict) -> tuple[list[dict], dict[str, set[str]]]:
    """One row per indexed node, and the nodes each tool name, family or package may refer to."""
    candidate_terms: dict[str, set[str]] = defaultdict(set)
    inventory = []
    for node, module in sorted(node_index.items()):
        meta = metadata.get(node, {})
        family = family_of(module)
        terms = {node.lower(), family.lower()}
        terms.update(str(term).lower() for term in meta.get("required_executables", []))
        terms.update(str(term).lower().split("=")[0] for term in meta.get("required_conda_packages", []))
        for term in terms:
            candidate_terms[term].add(node)
        commands = meta.get("required_executables", [])
        inventory.append({
            "node_id": node, "module": module, "family": family,
            "metadata_present": node in metadata, "declared_biotools_id": declared.get(node),
            "visual_only": bool(meta.get("visual_only")),
            "requires_external_tools": bool(meta.get("requires_external_tools")),
            "required_executables": commands,
            "executables_on_audit_host_PATH": {name: bool(shutil.which(name)) for name in commands},
            "scientific_validation": "not_established_by_catalog_audit",
        })
    return inventory, candidate_terms


def _check_imports(node_index: dict, output_dir: Path) -> dict:
    from bionodulo.nodes.registry import NodeRegistry

    registry = NodeRegistry.create_isolated()
    started = time.monotonic()
    rows = []
    for node_id in sorted(node_index):
        try:
            cls = registry.get(node_id)
            rows.append({"node_id": node_id, "imported": cls is not None,
                         "class": f"{cls.__module__}.{cls.__name__}" if cls else None,
                         "execution_tested": False})
        except Exception as exc:  # noqa: BLE001 - reported per node
            rows.append({"node_id": node_id, "imported": False, "error": str(exc), "execution_tested": False})
    importability = {"indexed": len(node_index), "imported": sum(row["imported"] for row in rows),
                     "failed": sum(not row["imported"] for row in rows),
                     "elapsed_seconds": round(time.monotonic() - started, 2),
                     "scope": "Importability only; no tool binary or node run method executed"}
    write_json(output_dir / "node-importability.json", {**importability, "rows": rows})
    return importability


def _function_rows(record: dict, accession: str) -> list[dict]:
    """One work row per annotated function, with everything still to be established."""
    rows = []
    for index, function in enumerate(record.get("function") or []):
        if not isinstance(function, dict):
            continue
        ports = {side: [item for item in function.get(side) or [] if isinstance(item, dict)]
                 for side in ("input", "output")}
        row = {
            "schema_version": 1,
            "biotools_id": accession,
            "function_key": f"{accession}:{index}:unbound:unbound",
            "function_name": function.get("name") or None,
            "edam_operations": [str(item["uri"]) for item in function.get("operation") or []
                                if isinstance(item, dict) and item.get("uri")],
            "interface": None,
            "upstream_version": None,
            "descriptor": {"url": None, "revision_or_digest": None, "identity_link_evidence_url": None,
                           "supported_profile": None, "unsupported_semantics": []},
            "proposed_node_id": None,
            "verification": {"focused_test_command": None, "focused_test_result": "not_run",
                             "queued_run_id": None, "run_receipt_path": None, "oracle_result": "not_run"},
            "citations": [],
            "decision": "candidate",
            "blocker_code": None,
            "blocker_detail": None,
            "reviewed_by": None,
            "reviewed_at": None,
        }
        for side, items in ports.items():
            # Ports nest the data type under data.uri and list their formats.
            row[f"edam_{side}_data"] = [str(item["data"]["uri"]) for item in items
                                        if isinstance(item.get("data"), dict) and item["data"].get("uri")]
            row[f"edam_{side}_formats"] = [str(fmt["uri"]) for item in items for fmt in item.get("format") or []
                                           if isinstance(fmt, dict) and fmt.get("uri")]
        rows.append(row)
    return rows


def _ledger_row(record: dict, manifest: dict, existing_nodes: list[str], node_index: dict,
                node_names: list[tuple[str, str]]) -> dict:
    """The mechanical ledger row of one accession, before cohort selection and curation."""
    accession = record["biotoolsID"]
    raw = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    types_list = [str(item) for item in record.get("toolType") or [] if item]
    types = set(types_list)
    labels = link_types(record)
    invocable = bool(types & EXECUTABLE_TYPES)
    functions = record.get("function") or []
    score, reasons = score_record(record)
    family = None
    evidence: list[str] = []
    state = "reference_only"
    blockers: list[dict] = []
    if existing_nodes:
        reconciliation = "existing_exact"
        family = family_of(node_index.get(existing_nodes[0], "")) or None
        evidence = [f"declared link: {node} -> https://bio.tools/{accession}" for node in existing_nodes]
        next_action = ("Covered by an existing builtin. Its run evidence is not part of this "
                       "ledger, so no executable admission is claimed here.")
    elif not types_list:
        reconciliation = "unreviewed"
        next_action = ("Interface unannotated in bio.tools. Inspect homepage/repository for a machine "
                       "interface before selecting; missing annotation is not evidence of no capability.")
    else:
        reconciliation = "no_existing_node"
        if invocable:
            next_action = ("Machine-invocable and in the unprocessed tail. Selected for a later cohort once "
                           "the current batch's admission rate is measured.")
        else:
            state = "blocked"
            blockers.append({"code": "no_machine_invocation",
                             "detail": "Declared tool types have no local machine invocation: "
                                       + ", ".join(sorted(types))})
            next_action = ("Keep visible as reference metadata. Revisit only if the record later declares "
                           "a command-line, library, or descriptor interface.")

    # A name-based family match is a search hint, never identity: it only helps
    # a reviewer, and display-name similarity must not decide record identity.
    key = normalized(accession)
    family_hints = sorted({family_of(module) for name, module in node_names
                           if len(key) >= 4 and name.startswith(key)})
    return {
        "schema_version": 1,
        "biotools_id": accession,
        "record_url": f"https://bio.tools/{accession}",
        "snapshot": {
            "retrieved_at_utc": manifest["completed_at"],
            "source_page_url": manifest["source"],
            "raw_sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "reported_count": manifest["records"],
        },
        "registry_identity": {
            "name": record.get("name") or None,
            "tool_types": types_list,
            "homepage": record.get("homepage") or None,
            "version_labels": [str(value) for value in record.get("version") or []],
            "functions": [
                {"index": index, "name": function.get("name") or None,
                 "operations": [item.get("uri") for item in function.get("operation") or []
                                if isinstance(item, dict)]}
                for index, function in enumerate(functions) if isinstance(function, dict)
            ],
            "publication_identifiers": [
                {"doi": item.get("doi"), "pmid": item.get("pmid"), "pmcid": item.get("pmcid"),
                 "type": (item.get("type") or {}).get("term") if isinstance(item.get("type"), dict) else None}
                for item in record.get("publication") or [] if isinstance(item, dict)
            ],
            "download_urls": [
                {"type": item.get("type"), "url": item.get("url")}
                for item in record.get("download") or [] if isinstance(item, dict) and item.get("url")
            ],
        },
        "reconciliation": {
            "status": reconciliation,
            "existing_node_ids": existing_nodes,
            "family": family,
            "identity_evidence": evidence,
            "aliases_or_duplicates": [],
            "family_hint": family_hints or None,
            "reviewer": None,
        },
        "candidate_operations": [],
        "state": state,
        "blockers": blockers,
        "next_action": next_action,
        "owner": None,
        "updated_at_utc": manifest["completed_at"],
        "evidence": {
            "interface_classes": types_list,
            "machine_invocable": invocable,
            "interface_annotated": bool(types_list),
            "descriptor_candidates": sorted(labels & DESCRIPTOR_TYPES),
            "container_candidates": sorted(labels & CONTAINER_TYPES),
            "package_candidates": sorted(labels & PACKAGE_TYPES),
            "annotations": record_annotations(record),
            "priority_score": score,
            "priority_reasons": reasons,
            "license": record.get("license") or None,
            "operating_systems": [str(item) for item in record.get("operatingSystem") or []],
            "languages": [str(item) for item in record.get("language") or []],
            "accessibility": record.get("accessibility") or None,
            "admission_note": "metadata_only; not installed, not executed, not scientifically validated",
        },
    }


def _apply_outcome(row: dict, override: dict) -> None:
    """Lay a curated outcome, what was actually attempted and measured, over a mechanical row."""
    if override.get("state"):
        row["state"] = override["state"]
    if override.get("reconciliation_status"):
        row["reconciliation"]["status"] = override["reconciliation_status"]
    if "owner" in override:
        row["owner"] = override["owner"]
    if override.get("next_action"):
        row["next_action"] = override["next_action"]
    if override.get("blocker_code"):
        row["blockers"] = [{"code": override["blocker_code"], "detail": override.get("blocker_detail", "")}]
    elif override.get("state") and override["state"] != "blocked":
        # A record that is no longer blocked must not keep a stale blocker, or
        # the blocker histogram would count it while the state table would not.
        row["blockers"] = []
    for field in ("verified_operations", "operation_provenance", "evidence", "note"):
        if override.get(field) is not None:
            row["evidence"][field] = override[field]
    if override.get("note"):
        row["evidence"]["admission_note"] = override["note"]


def write_expansion_ledger(snapshot_dir: Path, output_dir: Path, *, node_index: dict, metadata: dict,
                           declared_by_tool: dict[str, list[str]], cohort_size: int,
                           outcomes_path: Path | None = None) -> dict:
    """Write the one-row-per-accession expansion ledger and return its summary."""
    manifest, records = load_verified_snapshot(snapshot_dir)
    outcomes = read_json(outcomes_path) if outcomes_path else {}
    curated = {key.lower(): value for key, value in (outcomes.get("records") or {}).items()}
    cohort_default = outcomes.get("cohort_default_outcome") or {}
    node_names = [(normalized(node), module) for node, module in node_index.items()]

    rows: list[dict] = []
    function_rows: list[dict] = []
    cohort: list[dict] = []
    interface_counts: Counter = Counter()
    type_counts: Counter = Counter()
    annotation_counts: Counter = Counter()
    for record in records:
        accession = record["biotoolsID"]
        existing_nodes = sorted(declared_by_tool.get(accession.lower(), []))
        row = _ledger_row(record, manifest, existing_nodes, node_index, node_names)
        rows.append(row)
        function_rows.extend(_function_rows(record, accession))
        evidence = row["evidence"]
        types_list = row["registry_identity"]["tool_types"]
        annotation_counts.update({key: int(value) for key, value in evidence["annotations"].items()})
        type_counts.update(types_list or ["Unspecified"])
        if not types_list:
            interface_counts["unannotated"] += 1
        else:
            interface_counts["machine_invocable" if evidence["machine_invocable"] else "non_executable_only"] += 1
        if evidence["machine_invocable"] and not existing_nodes:
            cohort.append({
                "biotools_id": accession,
                "name": row["registry_identity"]["name"],
                "types": types_list,
                "score": evidence["priority_score"],
                "reasons": evidence["priority_reasons"],
                "descriptor_candidates": evidence["descriptor_candidates"],
                "container_candidates": evidence["container_candidates"],
                "package_candidates": evidence["package_candidates"],
                "has_edam_operation": evidence["annotations"]["edam_operation"],
                "publications": len(record.get("publication") or []),
                "state": "reference_only",
            })

    cohort.sort(key=lambda item: (-item["score"], item["biotools_id"].casefold()))
    selected = cohort[:cohort_size]
    selected_ids = {item["biotools_id"].lower() for item in selected}
    for row in rows:
        key = row["biotools_id"].lower()
        if key in selected_ids:
            row["state"] = "candidate"
            row["owner"] = "unassigned-cohort"
            row["next_action"] = (
                "Assemble a source dossier: official invocation documentation, exact source "
                "release/commit or wrapper digest, expected arguments, inputs/outputs, error modes, "
                "license/access terms, package or container identity, reference-data dependency, "
                "and a real fixture. Then attempt install, focused test, queued run, and an "
                "independent oracle."
            )
            if row["reconciliation"]["status"] == "no_existing_node":
                row["reconciliation"]["status"] = "new_operation"
        override = curated.get(key)
        if override is None and key in selected_ids and cohort_default:
            override = cohort_default
            row["evidence"]["cohort_selected"] = True
        if override is not None:
            _apply_outcome(row, override)

    write_lines(output_dir / "ledger.jsonl", rows)
    write_lines(output_dir / "ledger-functions.jsonl", function_rows)
    write_lines(output_dir / "expansion-cohort.jsonl", selected)
    admitted = sorted(row["biotools_id"] for row in rows if row["state"] == "executable_admitted")
    summary = {
        "snapshot_sha256": manifest["sha256"],
        "snapshot_records": manifest["records"],
        "snapshot_started_at": manifest.get("started_at"),
        "snapshot_completed_at": manifest["completed_at"],
        "ledger_parent_rows": len(rows),
        "ledger_function_rows": len(function_rows),
        "coverage_complete": len(rows) == manifest["records"],
        "states": dict(Counter(row["state"] for row in rows)),
        "blocker_codes": dict(Counter(blocker["code"] for row in rows for blocker in row["blockers"])),
        "interface_classes": dict(interface_counts),
        "registry_tool_types_nonexclusive": dict(type_counts.most_common()),
        "annotation_coverage": dict(annotation_counts),
        "reconciliation": dict(Counter(row["reconciliation"]["status"] for row in rows)),
        "indexed_builtins": len(node_index),
        "visible_node_metadata": len(metadata),
        "declared_link_nodes": len(declared_by_tool),
        "cohort": {
            "method": (
                "Deterministic score over metadata signals: command-line type, machine-readable "
                "descriptor, container, package distribution, EDAM operation annotation, "
                "documentation URL, license, publication count as a research-use proxy, declared "
                "Linux support, version label. Selection targets attempted admission only."
            ),
            "size": len(selected),
            "pool_machine_invocable_without_existing_node": len(cohort),
            "score_range": [selected[-1]["score"], selected[0]["score"]] if selected else None,
            "score_histogram_pool": dict(sorted(Counter(item["score"] for item in cohort).items())),
            "tie_at_cutoff": sum(1 for item in cohort if selected and item["score"] == selected[-1]["score"]),
            "selected": [item["biotools_id"] for item in selected],
        },
        "executable_admitted_records": admitted,
        "executable_admitted_count": len(admitted),
        "host_constraint": outcomes.get("host_constraint"),
        "curated_outcomes_applied": sorted(curated),
        "not_established": [
            "registry_entries_installed", "registry_entries_executed",
            "registry_entries_scientifically_validated",
        ],
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    write_json(output_dir / "ledger-summary.json", summary)
    return summary


def audit(snapshot_dir: Path, output_dir: Path, *, root: Path = ROOT, check_imports: bool = False,
          cohort_size: int = 40, outcomes_path: Path | None = None) -> dict:
    """Write every view of the snapshot and return the coverage summary."""
    manifest, records = load_verified_snapshot(snapshot_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    index_path = root / "bionodulo/nodes/node_index.json"
    metadata_path = root / "bionodulo/nodes/node_metadata.json"
    metadata = read_json(metadata_path)
    node_index = read_json(index_path)
    declared = declared_links(root, EXPLICIT_IDS)
    declared_by_tool: dict[str, list[str]] = defaultdict(list)
    for node, accession in declared.items():
        if node in node_index:
            declared_by_tool[accession].append(node)
    inventory, candidate_terms = _node_inventory(node_index, metadata, declared)
    # Every way a node is known by, so the worklist leaves out what a node is
    # probably about even when nobody has declared the link.
    identities = {normalized(term) for term in candidate_terms}
    identities.update(normalized(module.rsplit(".", 1)[-1]) for module in node_index.values())
    identities.update(normalized(str(metadata.get(node, {}).get("display_name", ""))) for node in node_index)
    identities.discard("")
    importability = _check_imports(node_index, output_dir) if check_imports else None

    counters: Counter = Counter()
    types: Counter = Counter()
    names: dict[str, list[str]] = defaultdict(list)
    registry_ids: set[str] = set()
    linked_nodes: set[str] = set()
    candidate_nodes: set[str] = set()
    refreshed_links = {}
    worklist: list[dict] = []
    discovery_path = output_dir / "biotools-discovery.json"
    ledger_path = output_dir / "biotools-gap-ledger.jsonl"
    with ledger_path.open("w", encoding="utf-8", newline="\n") as ledger, \
            discovery_path.open("w", encoding="utf-8", newline="\n") as discovery:
        header = {"schema_version": "1.0", "records": manifest["records"],
                  "snapshot_sha256": manifest["sha256"], "updated_at": manifest["completed_at"],
                  "source": manifest["source"], "license": manifest["license"]}
        discovery.write(json.dumps(header, separators=(",", ":"))[:-1] + ',"tools":[')
        for record in records:
            accession = record["biotoolsID"]
            key = accession.lower()
            registry_ids.add(key)
            name = record.get("name") or accession
            names[name.casefold()].append(accession)
            node_ids = sorted(declared_by_tool.get(key, []))
            candidates = sorted(candidate_terms.get(key, set()) - set(node_ids))
            linked_nodes.update(node_ids)
            candidate_nodes.update(candidates)
            for node in node_ids:
                refreshed_links[node] = {"biotools_id": accession, "queried": True,
                                         "found": True, **summarize(record)}
            present = record_annotations(record)
            annotated = {field: present[field] for field in (
                "edam_operation", "input_format", "output_format", "documentation", "version")}
            counters.update({field: int(value) for field, value in annotated.items()})
            counters["with_declared_node_links"] += bool(node_ids)
            counters["with_candidate_node_links"] += bool(candidates)
            counters["metadata_only_no_declared_node"] += not bool(node_ids)
            types.update(record.get("toolType") or ["Unspecified"])
            item = {"biotools_id": accession, "name": name, "declared_node_ids": node_ids,
                    "candidate_node_ids_requires_review": candidates, "metadata": annotated,
                    "catalog_status": "declared_node_link" if node_ids else "metadata_only",
                    "installation_status": "not_tested_for_registry_entry",
                    "execution_status": "not_tested_for_registry_entry",
                    "scientific_validation": "not_tested_for_registry_entry"}
            ledger.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")
            summary = {"id": accession, "name": name,
                       "description": re.sub(r"\s+", " ", record.get("description") or "").strip()[:360],
                       "types": record.get("toolType") or [], "nodes": node_ids,
                       "topics": [term.get("term", "") for term in record.get("topic") or []]}
            if len(registry_ids) > 1:
                discovery.write(",")
            discovery.write(json.dumps(summary, ensure_ascii=False, separators=(",", ":")))
            if not node_ids and set(summary["types"]) & EXECUTABLE_TYPES \
                    and not identities & {normalized(accession), normalized(name)}:
                score, reasons = score_record(record)
                worklist.append({"biotools_id": accession, "name": name, "score": score, "reasons": reasons,
                                 "tool_types": summary["types"], "homepage": record.get("homepage"),
                                 "license": record.get("license"), "description": summary["description"]})
        discovery.write("]}\n")
    worklist.sort(key=lambda item: (-item["score"], item["biotools_id"].casefold()))
    write_lines(output_dir / "gap-candidates.jsonl", worklist)
    unresolved = {node: accession for node, accession in declared.items()
                  if node in node_index and accession not in registry_ids}
    aliases: dict[str, list[str]] = defaultdict(list)
    for node in node_index:
        aliases[normalized(node)].append(node)
    summary = {
        "schema_version": "1.0", "registry_manifest": manifest,
        "registry_records_compared": len(registry_ids), "ledger_rows": len(registry_ids),
        "indexed_nodes": len(node_index), "visible_node_metadata": len(metadata),
        "index_without_metadata": sorted(set(node_index) - set(metadata)),
        "metadata_without_index": sorted(set(metadata) - set(node_index)),
        "declared_linked_nodes": len(linked_nodes), "declared_linked_node_ids": sorted(linked_nodes),
        "nodes_without_declared_registry_link": sorted(set(node_index) - linked_nodes),
        "candidate_linked_nodes_needing_review": len(candidate_nodes - linked_nodes),
        "unresolved_declared_links": unresolved, "counts": dict(counters),
        "registry_tool_types_nonexclusive": dict(types.most_common()),
        "duplicate_registry_names_distinct_accessions": {n: ids for n, ids in names.items() if len(ids) > 1},
        "normalized_node_id_collision_candidates": {n: ids for n, ids in aliases.items() if len(ids) > 1},
        "importability_verified_this_audit": importability,
        "host_PATH_node_dependency_checks": {
            "nodes_declaring_executables": sum(bool(row["required_executables"]) for row in inventory),
            "nodes_with_all_declared_executables_on_PATH": sum(
                bool(row["required_executables"]) and all(row["executables_on_audit_host_PATH"].values())
                for row in inventory),
            "scope": "Audit host PATH only; excludes WSL/Conda/container/cloud environments and does not "
                     "establish execution success",
        },
        "registry_entries_execution_validated_this_catalog_audit": 0,
        "registry_entries_scientifically_validated_this_catalog_audit": 0,
        "evidence_files": {
            "node_index_sha256": sha256_file(index_path).removeprefix("sha256:"),
            "node_metadata_sha256": sha256_file(metadata_path).removeprefix("sha256:"),
            "ledger_sha256": sha256_file(ledger_path).removeprefix("sha256:"),
            "discovery_sha256": sha256_file(discovery_path).removeprefix("sha256:"),
        },
    }
    write_json(output_dir / "biotools-coverage.json", summary)
    write_json(output_dir / "node-inventory.json", inventory)
    write_json(output_dir / "biotools-links-refreshed.json", {
        "schema_version": "0.1", "source": manifest["source"], "snapshot_sha256": manifest["sha256"],
        "found": len(refreshed_links), "linked_node_types": len(refreshed_links), "links": refreshed_links})
    expansion = write_expansion_ledger(
        snapshot_dir, output_dir, node_index=node_index, metadata=metadata, declared_by_tool=declared_by_tool,
        cohort_size=cohort_size, outcomes_path=outcomes_path,
    )
    print(json.dumps({"registry_records": len(registry_ids), "indexed_nodes": len(node_index),
                      "declared_linked_nodes": len(linked_nodes), "counts": dict(counters),
                      "ledger_states": expansion["states"], "gap_candidates": len(worklist)}, indent=2))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--snapshot-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--check-imports", action="store_true",
                        help="Import every indexed class without executing its tool")
    parser.add_argument("--cohort-size", type=int, default=40,
                        help="Records to select for attempted admission")
    parser.add_argument("--outcomes", type=Path, default=None,
                        help="Curated outcome file layered over the mechanical ledger states")
    args = parser.parse_args()
    if args.outcomes and not args.outcomes.is_file():
        parser.error(f"--outcomes file not found: {args.outcomes}")
    audit(args.snapshot_dir, args.output_dir, check_imports=args.check_imports,
          cohort_size=args.cohort_size, outcomes_path=args.outcomes)


if __name__ == "__main__":
    main()
