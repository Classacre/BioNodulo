"""HUMAnN 3.9 finds the abundance of a species by its place in the line, and so takes another column in some profiles.

It then leaves out species that are in the sample and ends well. Which of the
profiles here it reads right was worked out with its own ``get_abundance``:
https://github.com/biobakery/humann/blob/9c6dfef873837c0ed281e1093718769d1aea98c9/humann/search/prescreen.py
Their columns are those that MetaPhlAn 3.0.7, 4.1.1 and 4.2.4 write
(``report_results`` and the end of ``metaphlan`` in metaphlan/metaphlan.py).
"""

from __future__ import annotations

import gzip
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.builtin.humann_family import humann as step_module
from bionodulo.nodes.packed_files import Reading, reading_for
from tests.support.builtin_registry import builtin_node_class
from tests.support.step_keys import step_key, without_own_is_changed

PUBLISHED = Path(__file__).parent / "fixtures" / "humann_demo_profile.tsv"

V3, V4 = "#mpa_v30_CHOCOPhlAn_201901\n", "#mpa_vJun23_CHOCOPhlAnSGB_202403\n"
NAMES = "#clade_name\tNCBI_tax_id\trelative_abundance\tadditional_species\n"
NAMES_STATS = "#clade_name\tclade_taxid\trelative_abundance\tcoverage\testimated_number_of_reads_from_the_clade\n"
NAMES_THREE = "#clade_name\tNCBI_tax_id\trelative_abundance\n"
DOREI, VULGATUS = (f"k__Bacteria|p__Bacteroidetes|g__Bacteroides|s__Bacteroides_{name}" for name in ("dorei", "vulgatus"))
GENUS = "k__Bacteria|p__Bacteroidetes|g__Bacteroides"


def rows(*lines: tuple[object, ...]) -> str:
    return "".join("\t".join(map(str, line)) + "\n" for line in lines)


REL_AB_3 = V3 + NAMES + rows(
    (GENUS, "2|976|816", 100.0, ""),
    (DOREI, "2|976|816|357276", 65.2, f"{GENUS}|s__Bacteroides_sp"),
    (VULGATUS, "2|976|816|821", 34.8, ""),
)
REL_AB_4 = V4 + "#metaphlan reads.fq -t rel_ab\n#1000 reads processed\n#SampleID\tMetaphlan_Analysis\n" + NAMES + rows(
    ("UNCLASSIFIED", -1, 12.5, ""),
    (GENUS, "2|976|816", 87.5, ""),
    (DOREI, "2|976|816|357276", 65.2, ""),
    (f"{DOREI}|t__SGB1815", "2|976|816|357276|", 65.2, ""),
)
STATS = rows(
    ("UNCLASSIFIED", -1, 12.5, "-", 125),
    (GENUS, "2|976|816", 87.5, 0.7, 875),
    (DOREI, "2|976|816|357276", 65.2, 0.7, 652),
    (VULGATUS, "2|976|816|821", 22.3, 0.2, 223),
)
THREE = rows((GENUS, "2|976|816", 100.0), (DOREI, "2|976|816|357276", 65.2), (VULGATUS, "2|976|816|821", 34.8))
TWO = rows((GENUS, 100.0), (DOREI, 65.2), (VULGATUS, 34.8))
# As in the profile the metagenomics example had: one word for every tax id, and names with spaces between them.
OLD_EXAMPLE = (
    "#v30_CHOCOPhlAn_201901\n#SampleID       Metaphlan2_Analysis\n"
    "#clade_name     NCBI_tax_id     relative_abundance\nUNKNOWN -1      51.49048\n"
) + rows((GENUS, 1, 100.0), (DOREI, 1, 65.22463), (VULGATUS, 1, 34.77537))
MERGED = V4 + rows(("clade_name", "one", "two"), (GENUS, 100, 100.0), (DOREI, 0, 65.2), (VULGATUS, 100, 34.8))
MARKERS = V4 + rows(("", "a", "b", "c"), (DOREI, 3.0, 65.2, 0.0), ("", "d", "e"), (VULGATUS, 0.0, 4.1))

READ_RIGHT: dict[str, str] = {
    "MetaPhlAn 3, rel_ab": REL_AB_3,
    "MetaPhlAn 4, rel_ab": REL_AB_4,
    "no names of the columns": REL_AB_3.replace(NAMES, ""),
    "no line end behind the last line": REL_AB_3.rstrip("\n"),
    "tax id left out": V3 + "#clade_name\trelative_abundance\tadditional_species\n" + rows((DOREI, 65.2, "")),
    "tax id left out, names not": V3 + NAMES + rows((DOREI, 65.2, "")),
    "ends with the abundance, one species, no line end": V3 + NAMES_THREE + f"{DOREI}\t357276\t65.2",
    # A joined table has no one abundance. HUMAnN takes one of the samples, which is not for the step to judge.
    "two samples": MERGED,
    "two samples, no names": V4 + rows((DOREI, 0, 65.2), (VULGATUS, 50.5, 34.8)),
    "two samples, the first name empty": V4 + rows(("", "one", "two"), (GENUS, 100, 100.0), (DOREI, 70.5, 65.2)),
    "three samples with tax ids": V3 + rows(("clade_name", "NCBI_tax_id", 1, 2, 3), (DOREI, "2|9", 65.2, 3.1, 0)),
}
MISREAD: dict[str, str] = {
    "MetaPhlAn 3, read statistics": V3 + NAMES_STATS + STATS,
    "MetaPhlAn 4, read statistics": V4 + NAMES_STATS + STATS,
    "read statistics, no names": V4 + STATS,
    "read statistics, no line end": V4 + NAMES_STATS + f"{DOREI}\t357276\t65.2\t0.7\t652",
    "clade, tax id, abundance": V3 + NAMES_THREE + THREE,
    "clade, tax id, abundance, no names": V3 + THREE,
    "one number for a tax id, no names": V3 + rows((DOREI, 1, 65.2), (VULGATUS, 1, 34.8)),
    "the example before": OLD_EXAMPLE,
    "an editor cut the empty last column": REL_AB_4.replace("\t\n", "\n"),
    "only some lines lost it": REL_AB_3[:-2] + "\n",
    "one sample of a joined table, with tax ids": V3 + rows(("clade_name", "NCBI_tax_id", "one"), (DOREI, 9, 65.2)),
    "clade and abundance": V3 + TWO,
    "clade profiles": MARKERS,
}
LEFT_TO_HUMANN = {
    "nothing in it": b"",
    "no species": (V4 + NAMES + rows((GENUS, 2, 100.0, ""))).encode(),
    "packed": gzip.compress((V3 + NAMES_STATS + STATS).encode()),
    "not text": (V3 + NAMES_STATS + STATS).encode("utf-16"),
    "spaces between the columns": f"{V3}{DOREI} 1 65.2\n".encode(),
    "a word where the abundance belongs": (V3 + NAMES + rows((DOREI, 2, "high", ""))).encode(),
}


@pytest.fixture
def inputs(tmp_path: Path) -> dict[str, Any]:
    for folder, member in (("chocophlan", "g__A.s__b.centroids.v201901_v31.ffn"), ("uniref", "uniref90_201901b.dmnd")):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / member).write_text("x", encoding="utf-8")
    (tmp_path / "reads.fq").write_text("@r\nACGT\n+\nIIII\n", encoding="utf-8")
    return {
        "input": str(tmp_path / "reads.fq"),
        "taxonomic_profile": str(tmp_path / "sample one.tsv"),
        "nucleotide_database": str(tmp_path / "chocophlan"),
        "protein_database": str(tmp_path / "uniref"),
    }


def give(inputs: dict[str, Any], profile: str | bytes) -> dict[str, Any]:
    content = profile if isinstance(profile, bytes) else profile.encode("utf-8")
    Path(inputs["taxonomic_profile"]).write_bytes(content)
    return inputs


def refusal(inputs: dict[str, Any], profile: str | bytes) -> str | None:
    try:
        builtin_node_class("humann").CHECK_FILES(give(inputs, profile))
    except ValueError as exc:
        return str(exc)
    return None


# The look into the profile.


@pytest.mark.parametrize("line_end", ["\n", "\r\n"], ids=["unix", "windows"])
@pytest.mark.parametrize("name", READ_RIGHT)
def test_a_profile_that_humann_reads_right_is_let_through(inputs: dict[str, Any], name: str, line_end: str) -> None:
    assert refusal(inputs, READ_RIGHT[name].replace("\n", line_end)) is None


@pytest.mark.parametrize("line_end", ["\n", "\r\n"], ids=["unix", "windows"])
@pytest.mark.parametrize("name", MISREAD)
def test_a_profile_that_humann_misreads_is_refused(inputs: dict[str, Any], name: str, line_end: str) -> None:
    said = refusal(inputs, MISREAD[name].replace("\n", line_end))
    assert said is not None
    assert "sample one.tsv" in said
    assert "analysis type rel_ab" in said


@pytest.mark.parametrize("name", LEFT_TO_HUMANN)
def test_a_file_that_says_nothing_about_its_columns_is_let_through(inputs: dict[str, Any], name: str) -> None:
    assert refusal(inputs, LEFT_TO_HUMANN[name]) is None


def test_the_profile_of_the_shipped_example_is_let_through(inputs: dict[str, Any]) -> None:
    assert refusal(inputs, PUBLISHED.read_bytes()) is None


def test_a_profile_that_is_not_there_is_left_to_humann(inputs: dict[str, Any]) -> None:
    node = builtin_node_class("humann")
    node.CHECK_FILES(inputs)
    assert node.IS_CHANGED(inputs) is None


def test_the_refusal_says_what_is_wrong_and_what_to_do(inputs: dict[str, Any]) -> None:
    stats = refusal(inputs, MISREAD["MetaPhlAn 4, read statistics"])
    assert stats is not None and "read statistics" in stats and "coverage" in stats
    # The analysis type alone does not help here: these options leave the last column out of a rel_ab profile.
    for name in ("clade, tax id, abundance", "clade and abundance"):
        ends = refusal(inputs, MISREAD[name])
        assert ends is not None and "end with the abundance" in ends
        assert "--use_group_representative" in ends and "--legacy-output" in ends
    markers = refusal(inputs, MISREAD["clade profiles"])
    assert markers is not None and "markers" in markers


def test_only_the_start_of_the_profile_is_read(inputs: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    good = V3 + NAMES + rows((DOREI, 357276, 65.2, ""))
    # The line that the end of the look cuts through looks like one that ends with the abundance.
    cut = f"{VULGATUS}\t821\t34.8"
    monkeypatch.setattr(step_module, "_PROFILE_START", len(good) + len(cut))
    assert refusal(inputs, good + cut + "\t\n") is None
    assert refusal(inputs, good + cut + "\n") is None
    monkeypatch.setattr(step_module, "_PROFILE_START", len(good) + len(cut) + 1)
    assert refusal(inputs, good + cut + "\n") is not None


# The whole step.


class Tool:
    """Stands in for HUMAnN: writes its three tables and *log*."""

    def __init__(self, folder: Path, log: str) -> None:
        self.node_dir = folder
        self.log = log
        self.commands: list[list[str]] = []

    async def run_command(self, command: list[str], **_: Any) -> dict[str, Any]:
        self.commands.append(command)
        output = Path(command[command.index("--output") + 1])
        output.mkdir(parents=True, exist_ok=True)
        for name in ("genefamilies", "pathabundance", "pathcoverage"):
            (output / f"humann_{name}.tsv").write_text("x\n", encoding="utf-8")
        Path(command[command.index("--o-log") + 1]).write_text(self.log, encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


async def run(tool: Tool, inputs: dict[str, Any]) -> list[tuple[str, str]]:
    said: list[tuple[str, str]] = []
    with reading_for(Reading(log=lambda level, message: said.append((level, message)))):
        await builtin_node_class("humann")().run(context=tool, **inputs)
    return said


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["MetaPhlAn 4, read statistics", "the example before"])
async def test_humann_does_not_start_on_a_profile_it_misreads(tmp_path: Path, inputs: dict[str, Any], name: str) -> None:
    tool = Tool(tmp_path, "")
    with pytest.raises(ValueError, match="analysis type rel_ab"):
        await run(tool, give(inputs, MISREAD[name]))
    assert tool.commands == []


# Lines of real logs of HUMAnN 3.9, with shorter paths.
_START = "12/27/2026 08:20:26 PM - humann.search.prescreen - "
_EMPTY = (
    "Because of this the custom ChocoPhlAn database is empty.\n"
    "This will result in zero species-specific gene families and pathways.\n\n\n"
)
NONE_SELECTED = (
    f"{_START}INFO: Total species selected from prescreen: 0\n{_START}DEBUG: \n\n"
    f"No species were selected from the prescreen.\n{_EMPTY}"
)
NONE_FOUND = (
    f"{_START}INFO: Total species selected from prescreen: 1\n{_START}DEBUG: \n\n"
    f"None of the species selected from the prescreen were found in the ChocoPhlAn database.\n{_EMPTY}"
)
SEARCHED = (
    f"{_START}INFO: Total species selected from prescreen: 1\n"
    f"{_START}DEBUG: Adding file to database: g__Bacteroides.s__Bacteroides_dorei.centroids.v201901_v31.ffn.gz\n"
    f"{_START}INFO: Creating custom ChocoPhlAn database ........\n"
)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("log", "why"),
    [(NONE_SELECTED, "threshold of 50"), (NONE_FOUND, "nucleotide database")],
    ids=["none selected", "none in the database"],
)
async def test_the_log_of_the_step_says_when_no_species_was_used(
    tmp_path: Path, inputs: dict[str, Any], log: str, why: str
) -> None:
    said = await run(Tool(tmp_path, log), {**give(inputs, REL_AB_4), "prescreen_threshold": 50.0})
    assert len(said) == 1
    level, sentence = said[0]
    assert level == "warn"
    assert why in sentence and "protein search alone" in sentence


@pytest.mark.asyncio
async def test_the_log_of_the_step_says_nothing_when_species_were_used(tmp_path: Path, inputs: dict[str, Any]) -> None:
    assert await run(Tool(tmp_path, SEARCHED), give(inputs, REL_AB_4)) == []


# Stored results.


def test_a_result_from_a_misread_profile_is_not_used_again_and_every_other_one_is(
    tmp_path: Path, inputs: dict[str, Any]
) -> None:
    served = builtin_node_class("humann")
    before = without_own_is_changed(served)
    for profile, stays in ((REL_AB_3, True), (REL_AB_4, True), (V4 + NAMES_STATS + STATS, False), (OLD_EXAMPLE, False)):
        give(inputs, profile)
        now, then = step_key(tmp_path, served, **inputs), step_key(tmp_path, before, **inputs)
        assert now and then
        assert (now == then) is stays
