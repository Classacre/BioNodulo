"""The shipped all-record catalog must retain its exhaustive generation receipt."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

import pytest

from bionodulo.nodes.generation.biotools_build import verify_catalog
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


def test_a_warm_search_of_the_shipped_catalog_is_quick() -> None:
    reader = RegistryCatalog(DEFAULT_CATALOG)
    reader.search("warm up")

    for query in ("bwa", "alignment", "sequence", "a", "no such tool anywhere"):
        best = float("inf")
        for _ in range(15):
            started = time.perf_counter()
            reader.search(query)
            best = min(best, time.perf_counter() - started)
        # Reading the whole table for one query takes four times this.
        assert best < 0.05, f"{query!r} took {best * 1000:.0f} ms at best"
