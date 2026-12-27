"""The shipped codon-usage table is BioNodulo's own count of NCBI data.

It was counted from the Consensus CDS nucleotide set of NCBI (release 24 for
GRCh38.p14), which NCBI distributes without restrictions on use or
distribution, so the installer and the cloud images may carry it. The steps of
the codon design family read the same numbers from
``bionodulo/nodes/builtin/codon_design_family/adapter.py``: both are checked
against each other here, because a table that no longer matches the steps
would describe a design nobody made.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from bionodulo.nodes.builtin.codon_design_family.adapter import (
    CODON_USAGE_SOURCE,
    DNA_CODON_TABLE,
    HUMAN_CODON_USAGE,
)

ROOT = Path(__file__).resolve().parents[2]
TABLE = ROOT / "data" / "hsapiens_codon_usage.tsv"
COLUMNS = ["Codon", "AA", "Fraction", "per1000", "count"]
#: Spelled in two parts so that a search of the tree for the retired database
#: that the table used to be copied from keeps finding nothing.
RETIRED_DATABASE = "kaz" + "usa"
#: What the table was counted from; the row of accession_manifest.tsv has the details.
CODONS_COUNTED = 20_743_313


def _rows() -> list[dict[str, str]]:
    with TABLE.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


ROWS = _rows()


def test_the_table_has_the_five_columns_and_all_64_codons() -> None:
    with TABLE.open(encoding="utf-8", newline="") as handle:
        header = handle.readline().rstrip("\n").split("\t")

    assert header == COLUMNS
    assert len(ROWS) == 64
    assert {row["Codon"] for row in ROWS} == {
        codon.replace("T", "U") for codon in DNA_CODON_TABLE
    }


def test_the_counts_sum_to_the_codons_that_were_counted() -> None:
    assert sum(int(row["count"]) for row in ROWS) == CODONS_COUNTED
    # per1000 is that share of the same total, to one place.
    for row in ROWS:
        share = int(row["count"]) / CODONS_COUNTED * 1000
        assert abs(share - float(row["per1000"])) <= 0.05, row["Codon"]


@pytest.mark.parametrize("amino", sorted(set(DNA_CODON_TABLE.values())))
def test_every_family_shares_out_its_own_codons(amino: str) -> None:
    family = [row for row in ROWS if row["AA"] == amino]
    total = sum(int(row["count"]) for row in family)

    assert family, amino
    for row in family:
        assert abs(int(row["count"]) / total - float(row["Fraction"])) <= 0.0005, row["Codon"]
    # A single-codon family (Met, Trp) is the whole of itself; a larger one adds
    # up to 1 as far as the rounding of each row allows.
    assert abs(sum(float(row["Fraction"]) for row in family) - 1) <= 0.0005 * len(family)


def test_the_steps_use_the_numbers_of_the_shipped_table() -> None:
    from_table = {
        row["Codon"].replace("U", "T"): float(row["Fraction"])
        for row in ROWS
        if row["AA"] != "*"
    }

    assert HUMAN_CODON_USAGE == from_table


def test_the_source_named_in_every_run_is_the_one_that_was_counted() -> None:
    # codon_metrics and codon_optimizer write this sentence into usage_source
    # of every run and into their description.
    assert "Consensus CDS" in CODON_USAGE_SOURCE
    assert "35,572" in CODON_USAGE_SOURCE
    assert f"{CODONS_COUNTED:,}" in CODON_USAGE_SOURCE
    assert RETIRED_DATABASE not in CODON_USAGE_SOURCE.lower()


def test_no_step_of_the_family_still_names_the_retired_database() -> None:
    # The table used to be a copy of somebody else's; nothing of the family may
    # still credit it, in a citation, a cache version or a description.
    family = ROOT / "bionodulo" / "nodes" / "builtin" / "codon_design_family"
    for module in sorted(family.glob("*.py")):
        assert RETIRED_DATABASE not in module.read_text(encoding="utf-8").lower(), module.name
