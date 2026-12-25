"""What the vcflib nodes check before they start a program of vcflib 1.0.15."""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.command_node import NodeConfigError
from scripts.node_corrections import CORRECTIONS

REFUSED = sorted(node_id for node_id, correction in CORRECTIONS.items() if "refused" in correction)


def _run(node: Any, folder: Path, **inputs: Any) -> list[Any]:
    """Run the node with a stand-in for its program; returns the commands it started."""
    started: list[Any] = []

    async def run_command(command: Any, **_: Any) -> dict[str, Any]:
        started.append(command)
        for path in node.PLAN_OUTPUTS(inputs, folder):
            path.write_text("made", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    asyncio.run(node().run(context=SimpleNamespace(node_dir=folder, run_command=run_command), **inputs))
    return started


def test_the_programs_that_lose_a_haplotype_are_refused() -> None:
    """Every program of vcflib 1.0.15 with a node that calls loadPhased of src/phase.cpp."""
    assert {"vcflib_haplrt", "vcflib_ihs", "vcflib_meltehh", "vcflib_sequencediversity", "vcflib_vcfld"} <= set(REFUSED)


@pytest.mark.parametrize("node_id", REFUSED)
def test_a_step_that_cannot_give_a_right_result_says_so_and_starts_nothing(
    node_id: str, builtin_registry: Any, tmp_path: Path
) -> None:
    node = builtin_registry.get(node_id)
    reason = CORRECTIONS[node_id]["refused"]

    assert node.DEPRECATED is True
    assert node.DEPRECATION_MESSAGE == reason
    assert "vcflib 1.0.15" in node.DESCRIPTION
    # Also with nothing filled in, so that nobody fills in the inputs first.
    assert node.VALIDATE_INPUTS({}) == reason
    with pytest.raises(ValueError) as refusal:
        _run(node, tmp_path, input="a.vcf", target="0,1", background="2,3", region="chr1", type="GT", position=1)
    assert reason in str(refusal.value)


@pytest.mark.parametrize(
    ("node_id", "words"),
    [
        ("vcflib_normalize_ihs", "BioNodulo has no step that makes them"),
        ("vcflib_segmentihs", "BioNodulo has no step that makes the scores"),
        ("vcflib_vcfwave", "Split records with several ALT alleles first"),
        ("vcf_decompose", "split records with several ALT alleles first"),
        ("vcflib_vcfallelicprimitives", "use vcfwave, which writes every substitution as a record of its own"),
        ("vcflib_wcfst", "fewer than five samples with a genotype is left out"),
    ],
)
def test_a_person_reads_what_the_program_cannot_do(node_id: str, words: str, builtin_registry: Any) -> None:
    assert words in builtin_registry.get(node_id).DESCRIPTION


REGION_STEPS = [
    ("vcflib_vcfregionreduce", ".vcf.gz"),
    ("vcflib_vcfregionreduce_and_cut", ".vcf.gz"),
    ("vcflib_vcfregionreduce_pipe", ".vcf.gz"),
    ("vcflib_vcfregionreduce_uncompressed", ".vcf"),
]


@pytest.fixture
def calls(tmp_path: Path) -> Path:
    folder = tmp_path / "calls"
    folder.mkdir()
    for ending in (".vcf", ".vcf.gz"):
        for region in ("chr1", "chr2"):
            (folder / f"{region}{ending}").write_text("records", encoding="utf-8")
    return folder


def _regions(tmp_path: Path, text: str) -> str:
    path = tmp_path / "regions.txt"
    path.write_bytes(text.encode("utf-8"))
    return str(path)


@pytest.mark.parametrize(("node_id", "ending"), REGION_STEPS)
@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("chr1\nchrM\nchr2\nchrX\nchrM\n", "'chrM', 'chrX'. "),
        # The header comes from the file of the whole first line.
        ("chr1 chr2\n", "'chr1 chr2'. "),
        ("\nchr1\n", "''. "),
        ("", "''. "),
        # bash keeps the carriage return of a Windows line end in the name.
        ("chr1\r\nchr2\r\n", "'chr1\\r', 'chr2\\r'. "),
    ],
)
def test_a_region_without_a_file_stops_the_step_before_the_script(
    node_id: str, ending: str, text: str, named: str, builtin_registry: Any, calls: Path, tmp_path: Path
) -> None:
    with pytest.raises(NodeConfigError) as refusal:
        _run(builtin_registry.get(node_id), tmp_path / "step", input=_regions(tmp_path, text), directory=str(calls))
    assert f"The folder calls has no file [region]{ending} for these names in the region file: {named}" in str(refusal.value)


@pytest.mark.parametrize(("node_id", "ending"), REGION_STEPS)
def test_the_script_runs_when_every_region_has_its_file(
    node_id: str, ending: str, builtin_registry: Any, calls: Path, tmp_path: Path
) -> None:
    for region in ("chr1", "chr2"):
        # The files of the other ending do not count.
        (calls / f"{region}{'.vcf' if ending == '.vcf.gz' else '.vcf.gz'}").unlink()
    regions = _regions(tmp_path, "chr1\nchr2")
    started = _run(builtin_registry.get(node_id), tmp_path / "step", input=regions, directory=str(calls))
    assert started == [[node_id.removeprefix("vcflib_"), regions, str(calls)]]
