"""The shipped miRNA seed table must be the real seed of each named miRNA.

A wrong seed does not fail a run: the scanner happily counts matches of seven
bases that belong to no miRNA, so a design scores quietly against the wrong
site. The mature sequences below are the guard; they are quoted from miRBase
(mature.fa, Homo sapiens entries) so the table can be checked without a
network.
"""
from __future__ import annotations

from pathlib import Path

from bionodulo.nodes.builtin.codon_design_family.mirna_seed_scanner import (
    SEED_LENGTH,
    parse_seed_file,
)

SEED_TABLE = Path(__file__).resolve().parents[1] / "templates" / "data" / "mirna_seeds_hsa_top20.tsv"

# miRBase mature sequences. The seed TargetScan uses is bases 2 to 8.
# hsa-miR-1-3p is MIMAT0000416, which the newest miRBase release lists under
# the name hsa-miR-1-2-3p with this same sequence.
MATURE_SEQUENCES = {
    "hsa-let-7a-5p": "UGAGGUAGUAGGUUGUAUAGUUU",
    "hsa-miR-1-3p": "UGGAAUGUAAAGAAGUAUGUAU",
    "hsa-miR-10b-5p": "UACCCUGUAGAACCGAAUUUGUG",
    "hsa-miR-15a-5p": "UAGCAGCACAUAAUGGUUUGUG",
    "hsa-miR-21-5p": "UAGCUUAUCAGACUGAUGUUGACU",
    "hsa-miR-29a-3p": "UAGCACCAUCUGAAAUCGGUUA",
    "hsa-miR-34a-5p": "UGGCAGUGUCUUAGCUGGUUGU",
    "hsa-miR-100-5p": "AACCCGUAGAUCCGAACUUGUG",
    "hsa-miR-122-5p": "UGGAGUGUGACAAUGGUGUUUG",
    "hsa-miR-124-3p": "UAAGGCACGCGGUGAAUGCCAA",
    "hsa-miR-125a-5p": "UCCCUGAGACCCUUUAACCUGUGA",
    "hsa-miR-126-3p": "UCGUACCGUGAGUAAUAAUGCG",
    "hsa-miR-143-3p": "UGAGAUGAAGCACUGUAGCUC",
    "hsa-miR-145-5p": "GUCCAGUUUUCCCAGGAAUCCCU",
    "hsa-miR-146a-5p": "UGAGAACUGAAUUCCAUGGGUU",
    "hsa-miR-155-5p": "UUAAUGCUAAUCGUGAUAGGGGUU",
    "hsa-miR-181a-5p": "AACAUUCAACGCUGUCGGUGAGU",
    "hsa-miR-200a-3p": "UAACACUGUCUGGUAACGAUGU",
    "hsa-miR-205-5p": "UCCUUCAUUCCACCGGAGUCUGU",
    "hsa-miR-221-3p": "AGCUACAUUGUCUGCUGGGUUUC",
}


def _rows() -> list[dict[str, object]]:
    return parse_seed_file(SEED_TABLE)


def test_table_holds_the_twenty_named_mirnas() -> None:
    names = [str(row["mirna_id"]) for row in _rows()]
    assert names == sorted(set(names), key=names.index), "a miRNA is listed twice"
    assert set(names) == set(MATURE_SEQUENCES), "the table and the mature sequences name different miRNAs"


def test_each_seed_is_bases_two_to_eight_of_the_mature_sequence() -> None:
    wrong = {
        str(row["mirna_id"]): (str(row["seed"]), MATURE_SEQUENCES[str(row["mirna_id"])][1 : 1 + SEED_LENGTH])
        for row in _rows()
        if str(row["seed"]) != MATURE_SEQUENCES[str(row["mirna_id"])][1 : 1 + SEED_LENGTH]
    }
    assert not wrong, f"seed does not match miRBase (name: shipped, expected): {wrong}"


def test_mature_sequences_are_rna_and_long_enough() -> None:
    for name, mature in MATURE_SEQUENCES.items():
        assert set(mature) <= set("ACGU"), f"{name} is not RNA: {mature}"
        assert len(mature) > SEED_LENGTH + 1, f"{name} is too short to have a seed: {mature}"
