"""Complete-registry acquisition must never silently publish a partial crawl."""
import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from scripts import sync_biotools_registry as registry
from scripts import audit_biotools_coverage as coverage
from scripts import diff_registry_snapshots


def records(start, stop):
    return [{"biotoolsID": f"tool{i:03d}", "name": f"Tool {i}",
             "description": "Sequence alignment metadata"} for i in range(start, stop)]


def test_sync_all_pages_and_search_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(registry.time, "sleep", lambda _: None)
    pages = {1: {"count": 101, "list": records(0, 100)},
             2: {"count": 101, "list": records(100, 101)}}
    calls = []

    def fetch(page):
        calls.append(page)
        return pages[page]

    monkeypatch.setattr(registry, "fetch_page", fetch)
    manifest = registry.sync(tmp_path)
    assert calls == [1, 2, 1]
    assert manifest["records"] == manifest["unique_casefold_ids"] == 101
    assert manifest["complete"] is True
    contents = (tmp_path / "registry.jsonl").read_bytes()
    assert manifest["sha256"] == hashlib.sha256(contents).hexdigest()
    assert len(contents.splitlines()) == 101
    matches = registry.search(tmp_path / "registry.sqlite", "alignment", 200)
    assert len(matches) == 101
    assert all(match["execution_status"] == "metadata_only" for match in matches)
    assert registry.search(tmp_path / "registry.sqlite", "") == []


@pytest.mark.parametrize("failure", ["duplicate", "missing", "count_changed"])
def test_failed_crawl_preserves_previous_published_snapshot(tmp_path, monkeypatch, failure):
    monkeypatch.setattr(registry.time, "sleep", lambda _: None)
    previous = b"previous verified snapshot\n"
    (tmp_path / "registry.jsonl").write_bytes(previous)
    (tmp_path / "manifest.json").write_text('{"complete":true}')
    second = {"count": 101, "list": records(100, 101)}
    if failure == "duplicate":
        second["list"][0]["biotoolsID"] = "TOOL000"
    elif failure == "missing":
        second["list"] = []
    else:
        second["count"] = 102
    monkeypatch.setattr(registry, "fetch_page", lambda page:
                        {"count": 101, "list": records(0, 100)} if page == 1 else second)
    with pytest.raises((ValueError, sqlite3.IntegrityError)):
        registry.sync(tmp_path)
    assert (tmp_path / "registry.jsonl").read_bytes() == previous
    assert json.loads((tmp_path / "manifest.json").read_text()) == {"complete": True}


def test_summary_reads_canonical_edam_operation_data_and_documentation():
    result = coverage.summarize({
        "biotoolsID": "aligner", "documentation": [{"url": "https://example.org/manual", "type": ["Manual"]}],
        "function": [{"operation": [{"uri": "http://edamontology.org/operation_0292"}],
                      "input": [{"data": {"uri": "http://edamontology.org/data_2044"},
                                 "format": [{"uri": "http://edamontology.org/format_1930"}]}]}],
    })
    assert result["functions"][0]["operations"] == ["http://edamontology.org/operation_0292"]
    assert result["functions"][0]["inputs"][0]["data"] == ["http://edamontology.org/data_2044"]
    assert result["functions"][0]["inputs"][0]["formats"] == ["http://edamontology.org/format_1930"]
    assert result["functions"][0]["outputs"] == []
    assert result["documentation"] == "https://example.org/manual"


def _repository(tmp_path, index: dict, links: dict) -> Path:
    root = tmp_path / "repo"
    nodes = root / "bionodulo/nodes"
    (nodes / "generated").mkdir(parents=True)
    (nodes / "node_index.json").write_text(json.dumps(index))
    (nodes / "node_metadata.json").write_text(json.dumps({key: {} for key in index}))
    (nodes / "generated/biotools_links.json").write_text(json.dumps({
        "links": {node: {"found": True, "biotoolsID": accession} for node, accession in links.items()},
    }))
    return root


def _snapshot(folder: Path, records: list[dict]) -> Path:
    folder.mkdir()
    content = "".join(json.dumps(record) + "\n" for record in records).encode()
    (folder / "registry.jsonl").write_bytes(content)
    (folder / "manifest.json").write_text(json.dumps({
        "complete": True, "records": len(records), "sha256": hashlib.sha256(content).hexdigest(),
        "source": registry.API, "license": "CC-BY-4.0", "completed_at": "2026-09-19",
        "started_at": "2026-09-19", "pages": 1,
    }))
    return folder


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_ledger_covers_every_record_without_promoting_name_candidates(tmp_path):
    root = _repository(tmp_path, {"wrapped": "builtin.demo.node", "candidate": "builtin.other.node"},
                       {"wrapped": "linked"})
    snapshot = _snapshot(tmp_path / "snapshot",
                         [{"biotoolsID": id, "name": id} for id in ["linked", "candidate", "unmapped"]])
    output = tmp_path / "output"
    summary = coverage.audit(snapshot, output, root=root)
    assert summary["ledger_rows"] == summary["registry_records_compared"] == 3
    assert summary["counts"]["with_declared_node_links"] == 1
    assert summary["counts"]["metadata_only_no_declared_node"] == 2
    ledger = _lines(output / "biotools-gap-ledger.jsonl")
    assert ledger[1]["candidate_node_ids_requires_review"] == ["candidate"]
    assert ledger[1]["catalog_status"] == "metadata_only"
    assert summary["registry_entries_execution_validated_this_catalog_audit"] == 0
    discovery = json.loads((output / "biotools-discovery.json").read_text())
    assert len(discovery["tools"]) == 3
    assert discovery["tools"][1]["nodes"] == []
    assert [row["biotools_id"] for row in _lines(output / "ledger.jsonl")] == ["linked", "candidate", "unmapped"]
    repeated = coverage.audit(snapshot, tmp_path / "repeated", root=root)
    assert repeated["evidence_files"] == summary["evidence_files"]
    assert (tmp_path / "repeated" / "ledger.jsonl").read_bytes() == (output / "ledger.jsonl").read_bytes()


def test_expansion_ledger_selects_a_cohort_and_lays_curated_outcomes_over_it(tmp_path):
    root = _repository(tmp_path, {"samtools_view": "bionodulo.nodes.builtin.samtools_family.view"}, {})
    command_line = {"toolType": ["Command-line tool"]}
    snapshot = _snapshot(tmp_path / "snapshot", [
        {"biotoolsID": "portal", "toolType": ["Database portal"]},
        {"biotoolsID": "rich", **command_line, "documentation": [{"url": "u"}], "license": "MIT",
         "function": [{"operation": [{"uri": "op"}], "input": [{"data": {"uri": "d"}, "format": [{"uri": "f"}]}]}]},
        {"biotoolsID": "samtools", **command_line},
        {"biotoolsID": "plain", **command_line},
        {"biotoolsID": "unannotated"},
        {"biotoolsID": "admitted", **command_line},
    ])
    outcomes = tmp_path / "outcomes.json"
    outcomes.write_text(json.dumps({
        "host_constraint": "no linux",
        "cohort_default_outcome": {"state": "blocked", "blocker_code": "unsupported_platform"},
        "records": {"Admitted": {"state": "executable_admitted", "note": "ran"}},
    }))

    coverage.audit(snapshot, tmp_path / "output", root=root, cohort_size=1, outcomes_path=outcomes)

    rows = {row["biotools_id"]: row for row in _lines(tmp_path / "output" / "ledger.jsonl")}
    assert {name: row["state"] for name, row in rows.items()} == {
        "portal": "blocked", "rich": "blocked", "samtools": "reference_only", "plain": "reference_only",
        "unannotated": "reference_only", "admitted": "executable_admitted",
    }
    assert rows["portal"]["blockers"][0]["code"] == "no_machine_invocation"
    # The best-scoring uncovered record is the cohort, and takes the cohort's default outcome.
    assert rows["rich"]["blockers"][0]["code"] == "unsupported_platform"
    assert rows["rich"]["reconciliation"]["status"] == "new_operation"
    assert rows["rich"]["owner"] == "unassigned-cohort"
    assert rows["samtools"]["reconciliation"]["existing_node_ids"] == ["samtools_view"]
    assert rows["samtools"]["reconciliation"]["family"] == "samtools"
    assert rows["admitted"]["blockers"] == [] and rows["admitted"]["evidence"]["admission_note"] == "ran"
    summary = json.loads((tmp_path / "output" / "ledger-summary.json").read_text())
    assert summary["cohort"]["selected"] == ["rich"]
    assert summary["cohort"]["pool_machine_invocable_without_existing_node"] == 3
    assert summary["executable_admitted_records"] == ["admitted"]
    assert summary["host_constraint"] == "no linux" and summary["coverage_complete"] is True
    function, = _lines(tmp_path / "output" / "ledger-functions.jsonl")
    assert function["function_key"] == "rich:0:unbound:unbound"
    assert function["edam_input_data"] == ["d"] and function["edam_input_formats"] == ["f"]
    assert function["verification"]["oracle_result"] == "not_run"
    assert [row["biotools_id"] for row in _lines(tmp_path / "output" / "expansion-cohort.jsonl")] == ["rich"]


def test_worklist_ranks_only_local_tools_that_no_node_declares_or_is_named_after(tmp_path):
    root = _repository(tmp_path, {"sam_to_bam": "bionodulo.nodes.builtin.samtools_family.sam_to_bam",
                                  "bwa_mem2": "bionodulo.nodes.builtin.alignment_family.bwa_mem2"}, {})
    snapshot = _snapshot(tmp_path / "snapshot", [
        {"biotoolsID": "new-low", "toolType": ["Script"]},
        {"biotoolsID": "new-high", "toolType": ["Command-line tool"], "homepage": "https://example.org"},
        # Declared through EXPLICIT_IDS, named like a node, and not runnable locally.
        {"biotoolsID": "samtools", "toolType": ["Command-line tool"]},
        {"biotoolsID": "other", "name": "BWA MEM2", "toolType": ["Command-line tool"]},
        {"biotoolsID": "website", "toolType": ["Web application"]},
    ])

    coverage.audit(snapshot, tmp_path / "output", root=root)

    worklist = _lines(tmp_path / "output" / "gap-candidates.jsonl")
    assert [item["biotools_id"] for item in worklist] == ["new-high", "new-low"]
    assert worklist[0]["score"] > worklist[1]["score"]
    assert worklist[0]["reasons"] == ["+3 command-line tool"]


def test_a_snapshot_that_differs_from_its_manifest_writes_nothing(tmp_path):
    root = _repository(tmp_path, {}, {})
    snapshot = _snapshot(tmp_path / "snapshot", [{"biotoolsID": "one"}])
    (snapshot / "registry.jsonl").write_bytes(b'{"biotoolsID": "two"}\n')

    with pytest.raises(ValueError, match="does not match the digest"):
        coverage.audit(snapshot, tmp_path / "output", root=root)
    with pytest.raises(ValueError, match="does not match the digest"):
        diff_registry_snapshots.diff(snapshot, snapshot)

    assert not (tmp_path / "output").exists()


def test_two_snapshots_are_compared_by_accession(tmp_path):
    base = _snapshot(tmp_path / "base", [{"biotoolsID": "a"}, {"biotoolsID": "b"}, {"biotoolsID": "c"}])
    target = _snapshot(tmp_path / "target", [{"biotoolsID": "b", "name": "B"}, {"biotoolsID": "c"},
                                             {"biotoolsID": "d"}])

    report = diff_registry_snapshots.diff(base, target)

    assert [row["biotools_id"] for row in report["additions"]] == ["d"]
    assert [row["biotools_id"] for row in report["removals"]] == ["a"]
    assert [row["biotools_id"] for row in report["changed"]] == ["b"]
    assert report["counts"]["unchanged"] == 1
