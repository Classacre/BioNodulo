"""What the showorf-to-wossname nodes tell a person, held against the programs' own sources.

The faults here are not in the command but in the text beside an input, or in
what the program does with the data folder of its environment, so they cannot
be shown by a rendered command. The cases in
``tests/fixtures/node_docs/emboss-4.json`` cover the ones that can.
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any

import pytest


def node_class(node_id: str) -> Any:
    module_name = f"bionodulo.nodes.builtin.emboss_family.{node_id}"
    module = importlib.import_module(module_name)
    return next(
        value for value in vars(module).values()
        if isinstance(value, type)
        and value.__module__ == module_name
        and getattr(value, "NODE_ID", None) == node_id
    )


def described(node_id: str, name: str) -> str:
    spec = node_class(node_id).INPUT_TYPES()
    for section in ("required", "optional"):
        if name in spec.get(section, {}):
            return str(spec[section][name][1].get("description", ""))
    raise AssertionError(f"{node_id} has no input {name}")


TAXON_NODES = [
    "emboss_taxget",
    "emboss_taxgetdown",
    "emboss_taxgetrank",
    "emboss_taxgetspecies",
    "emboss_taxgetup",
]
# showseq reads REBASE/embossre.enz only when the display string holds R, which is
# format 7, format 8, and R or -R in things.
SHOWSEQ_ENZYME_INPUTS = [
    "enzymes", "flatreformat", "mincuts", "maxcuts", "sitelen", "single", "blunt",
    "sticky", "ambiguity", "plasmid", "methylation", "commercial", "limit", "mfile",
]


@pytest.mark.parametrize("node_id", TAXON_NODES)
def test_the_taxon_field_says_a_query_belongs_there(node_id: str) -> None:
    """The input is an EMBOSS taxonomy query, not just a file; it said 'Primary input file'."""
    text = described(node_id, "taxons")
    assert "taxon:9606" in text
    assert "@" in text
    assert text != "Primary input file"


@pytest.mark.parametrize("node_id", ["emboss_taxgetdown", "emboss_taxgetrank", "emboss_taxgetspecies", "emboss_taxgetup"])
def test_the_programs_that_walk_the_tree_say_a_plain_file_has_no_database(node_id: str) -> None:
    """Parents and children are looked up by database name, which a record read from a file has not."""
    assert "carries no database name" in described(node_id, "taxons")


@pytest.mark.parametrize("name", SHOWSEQ_ENZYME_INPUTS)
def test_showseq_says_which_displays_the_enzyme_settings_reach(name: str) -> None:
    """They act only on a display that holds the restriction map, and that needs REBASE data."""
    text = described("emboss_showseq", name)
    assert "format 7 or 8" in text
    assert "REBASE" in text


def test_silent_says_the_enzyme_table_has_to_be_there_first() -> None:
    """silent always opens REBASE/embossre.enz and stops without it; the node said nothing."""
    node = node_class("emboss_silent")
    assert "REBASE" in node.DESCRIPTION
    assert "rebaseextract" in described("emboss_silent", "enzymes")


def test_tfextract_says_where_the_tables_go_and_that_its_file_is_empty() -> None:
    """tfextract prints nothing: it writes the tf* tables into the data folder of the environment."""
    node = node_class("emboss_tfextract")
    assert "empty" in node.DESCRIPTION
    assert "data folder" in described("emboss_tfextract", "infile")


def test_tfscan_says_which_classes_need_prepared_tables() -> None:
    """Every class but C reads a tf* table that only tfextract writes."""
    assert "tfextract" in described("emboss_tfscan", "menu")
    assert "C" in described("emboss_tfscan", "custom")


def test_syco_says_what_its_codon_table_and_its_marks_are() -> None:
    """cfile said 'Input file'; uncommon copied the ACD, which has it the wrong way round."""
    assert "codon usage table" in described("emboss_syco", "cfile").lower()
    assert "uncommon" in described("emboss_syco", "uncommon").lower()
    assert "plot" in described("emboss_syco", "minimum").lower()


def test_tcode_says_one_page_is_drawn_per_sequence() -> None:
    """tcode displays the graph once per sequence; only the first page is a port."""
    assert "per sequence" in described("emboss_tcode", "plot")


def test_sirna_asks_for_one_record_per_file() -> None:
    """sirna closes its sequence output inside the per-sequence report, so a second record crashes it."""
    assert "one record" in described("emboss_sirna", "sequence")


def test_splitsource_asks_for_an_annotated_entry() -> None:
    """The source features come from a feature table, which a plain FASTA has not."""
    text = described("emboss_splitsource", "sequence")
    assert "GenBank" in text and "EMBL" in text


def test_splitsource_still_takes_an_annotated_entry(tmp_path: Path) -> None:
    node = node_class("emboss_splitsource")
    entry = tmp_path / "entry.embl"
    entry.write_text("ID   one; SV 1; linear; DNA; STD; UNC; 20 BP.\n", encoding="utf-8")
    inputs = {"sequence": entry.as_posix(), "output": str(tmp_path), "output_dir": str(tmp_path)}

    assert node.VALIDATE_INPUTS(dict(inputs)) is True
    command = node.render_command(dict(inputs))
    assert command[command.index("-sequence") + 1] == entry.as_posix()


def test_vectorstrip_says_which_of_its_two_ways_each_input_belongs_to() -> None:
    """With a vector file the linkers are ignored, and without one they are the only input."""
    assert "Needed when the vector sequences are in a file" in described("emboss_vectorstrip", "vectorsfile")
    assert "not in a file" in described("emboss_vectorstrip", "alinker")
    assert "not in a file" in described("emboss_vectorstrip", "blinker")


def test_vectorstrip_starts_with_a_vector_file_or_at_least_one_linker(tmp_path: Path) -> None:
    node = node_class("emboss_vectorstrip")
    sequence = tmp_path / "dna.fa"
    sequence.write_text(">one\nACGTACGTACGTACGTACGT\n", encoding="utf-8")
    vectors = tmp_path / "vectors.txt"
    vectors.write_text("one\nACGT\nTTGG\n", encoding="utf-8")
    base = {"sequence": sequence.as_posix(), "output": str(tmp_path), "output_dir": str(tmp_path)}

    with_file = {**base, "readfile": "Y", "vectorsfile": vectors.as_posix()}
    assert node.VALIDATE_INPUTS(dict(with_file)) is True
    with_linkers = {**base, "readfile": "N", "alinker": "ACGT", "blinker": "TTGG"}
    assert node.VALIDATE_INPUTS(dict(with_linkers)) is True
    command = node.render_command(dict(with_linkers))
    assert command[command.index("-alinker") + 1] == "ACGT"
    assert command[command.index("-blinker") + 1] == "TTGG"
    five_only = {**base, "readfile": "N", "alinker": "ACGT"}
    assert node.VALIDATE_INPUTS(dict(five_only)) is True
    command = node.render_command(dict(five_only))
    assert command[command.index("-alinker") + 1] == "ACGT"


def test_transeq_still_takes_every_genetic_code_it_lists(tmp_path: Path) -> None:
    """The check must refuse only the numbers the ACD list leaves out."""
    module = importlib.import_module("bionodulo.nodes.builtin.emboss_family.transeq")
    node = module.EmbossTranseqNode
    sequence = tmp_path / "dna.fa"
    sequence.write_text(">one\nATGGCCATTGTAATG\n", encoding="utf-8")
    assert module.TRANSEQ_TABLES == (0, 1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14, 15, 16, 21, 22, 23)

    for code in module.TRANSEQ_TABLES:
        inputs = {"sequence": sequence.as_posix(), "table": code, "output": str(tmp_path)}
        assert node.VALIDATE_INPUTS(dict(inputs)) is True, code
    command = node.render_command(
        {"sequence": sequence.as_posix(), "table": 11, "output": str(tmp_path)}
    )
    assert command[command.index("-table") + 1] == "11"
