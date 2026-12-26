"""A packed table that breaks off stops the step that reads it, instead of passing for a shorter one.

What the programs do with such a file was seen with taxonkit 0.20.0, bedtools 2.31.1, vcflib 1.0.15, samtools 1.23.1,
seqkit 2.13.0 and seqtk 1.4: they take the place where it breaks off for its end and leave with exit code 0.
"""

from __future__ import annotations

import asyncio
import bz2
import gzip
import lzma
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes import table_columns
from bionodulo.nodes.table_columns import UnpacksTablesNode
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.step_keys import step_key

TABLE = "".join(f"30\t1|{number}\t{number * 7919 % 1000}\ta\tb\tc\n" for number in range(3000)).encode()
PACK: dict[str, Callable[[bytes], bytes]] = {"gz": gzip.compress, "bz2": bz2.compress, "xz": lzma.compress}
END_OF_BGZIP = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")

TAXONKIT = sorted(
    node_id for node_id, node in shared_builtin_registry().all().items() if ".taxonkit_family." in node.__module__
)
# Steps of other programs for which such a file was seen to end green, or which hand it to the same reader.
OTHERS: dict[str, tuple[str, ...]] = {
    "bedtools_intersectbed": ("inputA", "inputB"),
    "bedtools_groupbybed": ("inputA",),
    "bedtools_map": ("inputA", "inputB"),
    "bedtools_mergebed": ("input",),
    "bedtools_expandbed": ("input",),
    "bedtools_unionbedgraph": ("inputs",),
    "bedtools_shufflebed": ("inputA", "exclude", "include"),
    "samtools_bam_to_cram": ("regions_bed_file",),
    "samtools_bedcov": ("input_bed",),
    "samtools_cram_to_bam": ("regions_bed_file",),
    "samtools_depth": ("input_bed",),
    "samtools_mpileup": ("positions_bed",),
    "samtools_slice_bam": ("input_interval",),
    "seqkit_faidx": ("region_file",),
    "seqkit_grep": ("pattern_file",),
    "seqkit_mutate": ("pattern_file",),
    "seqkit_replace": ("f_pattern_file", "kv_file"),
    "seqkit_subseq": ("bed", "gtf"),
    "seqtk_comp": ("in_bed",),
    "seqtk_mutfa": ("in_snp",),
    "seqtk_seq": ("M",),
    "seqtk_subseq": ("regions",),
    "vcflib_vcf2tsv": ("input",),
    "vcflib_vcfecho": ("input",),
    "vcflib_vcfintersect": ("intersect_vcf", "union_vcf"),
    "vcflib_vcfroc": ("truth_vcf",),
}
LISTS = {"bedtools_unionbedgraph": "inputs", "bedtools_intersectbed": "inputB"}
CASES = [(step, name) for step, names in OTHERS.items() for name in names]


def _table_input(step: str) -> str:
    return "input_file" if step == "taxonkit_profile2cami" else "input"


def _inputs(step: str, name: str, path: Path) -> dict[str, Any]:
    needed = {"name_field": 1} if step == "taxonkit_name2taxid" else {}
    return {**needed, name: [str(path)] if LISTS.get(step) == name else str(path)}


def _file(folder: Path, name: str, content: bytes) -> Path:
    (folder / name).write_bytes(content)
    return folder / name


def _check(step: str, inputs: dict[str, Any]) -> None:
    builtin_node_class(step).CHECK_FILES(inputs)


@pytest.mark.parametrize("ending", PACK)
@pytest.mark.parametrize("step", TAXONKIT)
def test_every_taxonkit_step_stops_at_a_table_that_breaks_off(step: str, ending: str, tmp_path: Path) -> None:
    packed = PACK[ending](TABLE)
    _check(step, _inputs(step, _table_input(step), _file(tmp_path, f"whole.{ending}", packed)))
    for part in (0.3, 0.9):
        broken = _file(tmp_path, f"broken.{ending}", packed[: int(len(packed) * part)])
        with pytest.raises(ValueError, match=f"broken.{ending} could not be read to its end: .* is not complete, or damaged"):
            _check(step, _inputs(step, _table_input(step), broken))


@pytest.mark.parametrize("step", TAXONKIT)
def test_no_taxonkit_step_takes_a_packing_that_cannot_be_checked(step: str, tmp_path: Path) -> None:
    packed = _file(tmp_path, "table.zst", b"\x28\xb5\x2f\xfd\x04\x58")
    with pytest.raises(ValueError, match="table.zst is packed with zstd.* Unpack it first, or pack it with gzip"):
        _check(step, _inputs(step, _table_input(step), packed))


@pytest.mark.parametrize("step", ["seqkit_grep", "seqtk_subseq", "bedtools_mergebed"])
def test_other_steps_refuse_a_packing_too_that_nobody_can_check_or_read(step: str, tmp_path: Path) -> None:
    """seqkit unpacks zstd and does not notice the end either; seqtk takes the packed bytes for names and finds none."""
    name = OTHERS[step][0]
    with pytest.raises(ValueError, match="table.zst is packed with zstd.* Unpack it first"):
        _check(step, _inputs(step, name, _file(tmp_path, "table.zst", b"\x28\xb5\x2f\xfd\x04\x58")))
    if step != "seqkit_grep":
        with pytest.raises(ValueError, match="table.xz is packed with xz, which .* does not read. Unpack it first"):
            _check(step, _inputs(step, name, _file(tmp_path, "table.xz", lzma.compress(TABLE))))


def test_there_are_ten_taxonkit_steps() -> None:
    """The list above comes from the registry, and must not be empty by mistake."""
    assert len(TAXONKIT) == 10


def test_the_list_of_taxids_of_cami_filter_is_read_too(tmp_path: Path) -> None:
    broken = _file(tmp_path, "ids.gz", gzip.compress(TABLE)[:-9])
    whole = _file(tmp_path, "more.gz", gzip.compress(TABLE))
    for given in (str(broken), f"{whole},{broken}"):
        with pytest.raises(ValueError, match="ids.gz could not be read to its end"):
            _check("taxonkit_cami_filter", {"taxids_file": given})


@pytest.mark.parametrize(("step", "name"), CASES)
def test_other_steps_whose_program_goes_on_without_a_word(step: str, name: str, tmp_path: Path) -> None:
    packed = gzip.compress(TABLE)
    columns = {"group": "1", "columns": "1"}
    _check(step, {**columns, **_inputs(step, name, _file(tmp_path, "whole.gz", packed))})
    with pytest.raises(ValueError, match="broken.gz could not be read to its end"):
        _check(step, {**columns, **_inputs(step, name, _file(tmp_path, "broken.gz", packed[:-9]))})


def test_all_steps_of_bedtools_and_vcflib_take_part() -> None:
    """The families name the types of their inputs, so a new step of theirs needs no word of its own for those.

    An input that is declared as STRING and holds the path of a table has to be named in PACKED_TABLES of the step.
    """
    for step, node in shared_builtin_registry().all().items():
        if step.startswith(("bedtools_", "vcflib_")) and node.__module__.split(".")[-2] in ("bedtools_family", "vcflib_family"):
            assert issubclass(node, UnpacksTablesNode) and "FILE" in node.PACKED_TABLE_TYPES, step


def test_the_program_is_not_started(tmp_path: Path) -> None:
    class Context:
        node_dir = tmp_path

        async def run_command(self, *_args: object, **_kwargs: object) -> dict[str, Any]:
            raise AssertionError("the program was started")

    broken = _file(tmp_path, "broken.gz", gzip.compress(TABLE)[:-9])
    with pytest.raises(ValueError, match="broken.gz could not be read to its end"):
        asyncio.run(builtin_node_class("taxonkit_lineage")().run(context=Context(), output_dir=str(tmp_path), input=str(broken)))


def test_a_table_that_need_not_be_read_is_not_read(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def opened(*_args: object) -> None:
        raise AssertionError("the table was read")

    monkeypatch.setattr(table_columns, "open_table", opened)
    plain = _file(tmp_path, "plain.tsv", TABLE)
    # bgzip ends every file with the same empty block, so its end says that the file is whole.
    bgzip = _file(tmp_path, "blocks.gz", gzip.compress(TABLE) + END_OF_BGZIP)
    for path in (plain, bgzip):
        _check("taxonkit_lineage", {"input": str(path)})
    with pytest.raises(AssertionError, match="the table was read"):
        _check("taxonkit_lineage", {"input": str(_file(tmp_path, "other.gz", gzip.compress(TABLE)))})


def test_a_table_that_is_not_there_is_left_to_the_program(tmp_path: Path) -> None:
    for path in (tmp_path / "missing.gz", tmp_path, ""):
        _check("taxonkit_reformat", {"input": str(path)})


def test_a_table_that_the_computer_cannot_read_is_not_called_broken(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Gone:
        def __enter__(self) -> Gone:
            return self

        def __exit__(self, *_exc: object) -> None:
            pass

        def read(self, _size: int) -> bytes:
            raise OSError(5, "Input/output error")

    monkeypatch.setattr(table_columns, "open_table", lambda *_args: Gone())
    with pytest.raises(ValueError, match="could not be read to its end: .*Input/output error$"):
        _check("taxonkit_lineage", {"input": str(_file(tmp_path, "t.gz", gzip.compress(TABLE)))})


@pytest.mark.parametrize(("step", "name"), [("taxonkit_lineage", "input"), ("bedtools_mergebed", "input"), ("seqtk_comp", "in_bed")])
def test_only_results_from_packed_tables_are_made_again(step: str, name: str, tmp_path: Path) -> None:
    node = builtin_node_class(step)
    plain, packed = _file(tmp_path, "t.tsv", TABLE), _file(tmp_path, "t.gz", gzip.compress(TABLE))

    class NoWord(node):  # type: ignore[misc, valid-type]
        """The step as it was: it added nothing to the key of any result."""

        IS_CHANGED = classmethod(lambda _cls, _inputs: None)

    assert step_key(tmp_path, node, **{name: str(plain)}) == step_key(tmp_path, NoWord, **{name: str(plain)}) is not None
    assert step_key(tmp_path, node, **{name: str(packed)}) != step_key(tmp_path, NoWord, **{name: str(packed)})
