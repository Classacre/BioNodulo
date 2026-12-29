"""The shipped all-record catalog must retain its exhaustive generation receipt."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

import pytest

from bionodulo.nodes.generation.biotools_build import verify_catalog
from bionodulo.nodes import registry_catalog
from bionodulo.nodes.registry_catalog import DEFAULT_CATALOG, RegistryCatalog


@pytest.mark.slow
def test_packaged_registry_catalog_matches_verified_generation_receipt():
    receipt_path = Path(__file__).resolve().parents[2] / "reports" / "registry-toolbox" / "coverage.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert hashlib.sha256(DEFAULT_CATALOG.read_bytes()).hexdigest() == receipt["catalog_file_sha256"]
    actual = verify_catalog(RegistryCatalog(DEFAULT_CATALOG))
    assert actual["verified_definitions"] == receipt["source_records_verified"] == receipt["metadata_round_trips"]
    assert actual["definition_digest"] == receipt["definition_digest"]
    assert actual["sha256"] == receipt["sha256"]
    assert actual["executable_definitions"] == 0
    assert receipt["source_accessions_missing"] == receipt["source_accessions_duplicated"] == 0


def _search_in_sql(db: sqlite3.Connection, query: str) -> tuple[int, list[str]]:
    """What the catalog table itself answers: substring match, exact accession and name first."""
    pattern = "%" + query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    count = db.execute("SELECT count(*) FROM definitions WHERE search_text LIKE ? ESCAPE '\\'", (pattern,)).fetchone()[0]
    rows = db.execute(
        """SELECT definition FROM definitions WHERE search_text LIKE ? ESCAPE '\\'
           ORDER BY CASE WHEN accession = ? THEN 0 WHEN name = ? THEN 1 ELSE 2 END, name, node_id LIMIT 30 OFFSET 5""",
        (pattern, query, query),
    ).fetchall()
    return count, [RegistryCatalog.decode(blob)["accession"] for (blob,) in rows]


@pytest.mark.parametrize("query", ["bwa", "samtools", "genome assembly", "a_b", "100%", "no such tool anywhere"])
def test_search_of_the_shipped_catalog_answers_what_its_table_would(query: str) -> None:
    reader = RegistryCatalog(DEFAULT_CATALOG)

    result = reader.search(query, offset=5, limit=30)

    count, accessions = reader.read(lambda db: _search_in_sql(db, query))
    assert result["matched_count"] == count
    assert [entry["accession"] for entry in result["entries"]] == accessions


def _quickest_search(reader: RegistryCatalog, query: str, rounds: int, *, cold: bool = False) -> float:
    """The shortest of `rounds` searches, each with the held columns dropped first if `cold`."""
    best = float("inf")
    for _ in range(rounds):
        if cold:
            registry_catalog._SEARCH_ROWS = None
        started = time.perf_counter()
        reader.search(query)
        best = min(best, time.perf_counter() - started)
    return best


def test_a_warm_search_of_the_shipped_catalog_reads_the_table_only_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """A search answers from the columns the first one read, not from the whole table again.

    The two halves are compared with each other rather than with a number of
    milliseconds: a computer busy with other work slows both of them together,
    while losing the held columns shows up as the difference collapsing. It is
    about eightfold here, so a threefold difference is asked for.
    """
    monkeypatch.setattr(registry_catalog, "_SEARCH_ROWS", None)
    reader = RegistryCatalog(DEFAULT_CATALOG)
    reader.search("warm up")

    for query in ("bwa", "alignment", "sequence", "a", "no such tool anywhere"):
        warm = _quickest_search(reader, query, 15)
        cold = _quickest_search(reader, query, 5, cold=True)
        assert warm * 3 < cold, (
            f"{query!r} took {warm * 1000:.0f} ms warm against {cold * 1000:.0f} ms having to read the table"
        )
