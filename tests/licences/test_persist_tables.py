"""The PERSIST tables are fetched, not shipped.

Their repository names no license (see THIRD_PARTY_NOTICES.md, "What the app
fetches"), so the app may not pass them on. The construct panel and the sample
sheet come from the authors' repository when a run needs them, like every other
example dataset.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from bionodulo.manager.example_data import EXAMPLE_DATA_MANIFEST

ROOT = Path(__file__).resolve().parents[2]
TABLES = ("constructs.tsv", "samples.csv")
COMMIT = "232f4f67c726abc1dbf6cc10cef00c784c0f8d22"


def _tracked() -> set[str]:
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "data"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return {name for name in listing.split("\0") if name}


def test_neither_table_is_in_the_repository() -> None:
    assert {f"data/{name}" for name in TABLES} & _tracked() == set()


def test_neither_table_is_in_an_installer() -> None:
    shipped = (ROOT / "desktop" / "scripts" / "backend-files.mjs").read_text(encoding="utf-8")
    [listed] = re.findall(r"const BUNDLED_DATA_FILES = \[(.*?)\];", shipped, re.DOTALL)

    assert [name for name in TABLES if name in listed] == []


def test_a_run_fetches_both_from_the_commit_the_manifest_records() -> None:
    entries = {entry.filename: entry for entry in EXAMPLE_DATA_MANIFEST if entry.category == "mrna_design"}

    assert sorted(entries) == sorted(TABLES)
    for name, entry in entries.items():
        assert entry.url == f"https://raw.githubusercontent.com/barnalab/persist/{COMMIT}/analysis/{name}"

    # The sha256 of each file stays on record, so a fetched copy can be compared
    # with the one the templates were built against.
    provenance = (ROOT / "templates" / "data" / "accession_manifest.tsv").read_text(encoding="utf-8")
    for name in TABLES:
        assert f"https://raw.githubusercontent.com/barnalab/persist/{COMMIT}/analysis/{name}" in provenance


def test_the_page_says_the_app_fetches_them() -> None:
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    fetches = notices.split("## What the app fetches")[1]

    assert "barnalab/persist" in fetches
    # Nothing that is shipped may claim them any more.
    assert "`data/constructs.tsv`" not in notices
    assert "`data/samples.csv`" not in notices
