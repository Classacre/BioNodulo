"""A step whose program takes a packed file for text asks for an unpacked one before the program starts.

About 80 programs were given the same files plain, packed with gzip and packed with bgzip. These ended with exit code 0 and an
empty, shorter or different result: gffcompare 0.12.10, EVidenceModeler 2.1.0, cuteSV 2.1.1, delly 1.2.6, StringTie 3.0.3,
bamleftalign 1.3.10, faSplit 482, the three simulators of ART 2016.06.05, mash 2.3, MAFFT 7.525 and Cas-OFFinder 2.4.1.
"""

from __future__ import annotations

import asyncio
import bz2
import gzip
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.plan import node_environment_identity
from bionodulo.nodes.packed_files import made_by_bgzip
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.step_keys import step_key, without_own_is_changed

TEXT = b"chr1\t10\t20\n" * 50
END_OF_BGZIP = bytes.fromhex("1f8b08040000000000ff0600424302001b0003000000000000000000")


def _bgzip(content: bytes) -> bytes:
    """One block as bgzip writes it (SAM/BAM specification, 4.1), and the empty one behind it."""
    packed = gzip.compress(content, mtime=0)
    deflated = packed[10:]
    size = 18 + len(deflated)
    return packed[:3] + b"\x04" + packed[4:10] + b"\x06\x00BC\x02\x00" + (size - 1).to_bytes(2, "little") + deflated + END_OF_BGZIP


PACK: dict[str, Callable[[bytes], bytes]] = {"gzip": gzip.compress, "bgzip": _bgzip}

REFERENCE = {"annotation_selector": "yes"}
CACHED_REFERENCE = {**REFERENCE, "ref_source": "cached"}
GENOME = {"seq_selector": "yes"}
CACHED_GENOME = {**GENOME, "seq_source": "cached"}
# Step, input, the program that is named, and the settings with which the program reads the input.
NO_PACKED_FILE: list[tuple[str, str, str, dict[str, Any]]] = [
    ("gffcompare", "gffinputs", "gffcompare", {}),
    ("gffcompare", "reference_annotation", "gffcompare", REFERENCE),
    ("gffcompare", "reference_index_path", "gffcompare", CACHED_REFERENCE),
    ("gffcompare", "reference_index", "gffcompare", CACHED_REFERENCE),
    ("gffcompare", "ref_genome", "gffcompare", GENOME),
    ("gffcompare", "seq_index_path", "gffcompare", CACHED_GENOME),
    ("gffcompare", "seq_index", "gffcompare", CACHED_GENOME),
    ("gffread", "input", "gffread", {}),
    ("gffread", "chr_replace", "gffread", {}),
    ("gffread", "genome_fasta", "gffread", {"reference_genome_source": "history"}),
    ("gffread", "fasta_index_path", "gffread", {"reference_genome_source": "cached"}),
    ("gffread", "fasta_index", "gffread", {"reference_genome_source": "cached"}),
    *(
        ("evidencemodeler", name, "EVidenceModeler", {})
        for name in (
            "input_genome", "input_predictions", "input_weights", "input_proteins", "input_transcript", "input_repeat",
            "input_terminalexon",
        )
    ),
    ("delly", "exclude_regions", "delly", {}),
    ("delly", "exclude_regions", "delly", {"mode": "lr"}),
    ("delly_call", "exclude_regions", "delly", {}),
    ("bamleftalign", "reference", "bamleftalign", {}),
    ("fasplit", "input", "faSplit", {}),
    ("fasplit", "input", "faSplit", {"split_type": "sequence"}),
    ("fasplit", "input", "faSplit", {"split_type": "base"}),
    ("art_illumina", "input_seq_file", "art_illumina", {}),
    ("art_454", "input_seq_file", "art_454", {}),
    ("art_solid", "input_seq_file", "art_SOLiD", {}),
    ("mafft", "input", "mafft", {}),
    ("cas_offinder", "genome_fasta", "cas-offinder", {}),
]
# Of these the program reads what bgzip packed.
ONLY_BGZIP = [("cutesv", "reference", "cuteSV"), ("stringtie", "cram_reference", "stringtie")]


def _file(folder: Path, name: str, content: bytes) -> str:
    (folder / name).write_bytes(content)
    return str(folder / name)


def _check(step: str, inputs: dict[str, Any]) -> None:
    builtin_node_class(step).CHECK_FILES(inputs)


def _settings_of(step: str, folder: Path) -> dict[str, Any]:
    return {"bam": _file(folder, "reads.cram", b"CRAM\x03\x00")} if step == "stringtie" else {}


@pytest.mark.parametrize("packing", PACK)
@pytest.mark.parametrize(("step", "name", "program", "settings"), NO_PACKED_FILE)
def test_a_packed_file_that_the_program_takes_for_text_is_refused(
    step: str, name: str, program: str, settings: dict[str, Any], packing: str, tmp_path: Path
) -> None:
    _check(step, {**settings, name: _file(tmp_path, "plain.txt", TEXT)})
    packed = _file(tmp_path, "packed.gz", PACK[packing](TEXT))
    with pytest.raises(ValueError, match=f"^packed.gz is packed with gzip, which {program} does not read. Unpack it first$"):
        _check(step, {**settings, name: packed})


@pytest.mark.parametrize(("step", "name", "program"), ONLY_BGZIP)
def test_only_what_bgzip_packed_is_taken_where_the_program_reads_that(
    step: str, name: str, program: str, tmp_path: Path
) -> None:
    settings = _settings_of(step, tmp_path)
    for content in (TEXT, _bgzip(TEXT)):
        _check(step, {**settings, name: _file(tmp_path, "genome", content)})
    with pytest.raises(ValueError, match=f"^genome.fa.gz is packed with gzip, and {program} reads only what bgzip packed. "):
        _check(step, {**settings, name: _file(tmp_path, "genome.fa.gz", gzip.compress(TEXT))})
    with pytest.raises(ValueError, match=f"^genome.fa.bz2 is packed with bzip2, which {program} does not read. "):
        _check(step, {**settings, name: _file(tmp_path, "genome.fa.bz2", bz2.compress(TEXT))})


def test_the_first_bytes_tell_bgzip_from_gzip(tmp_path: Path) -> None:
    assert gzip.decompress(_bgzip(TEXT)) == TEXT
    assert made_by_bgzip(Path(_file(tmp_path, "blocks", _bgzip(TEXT))))
    for content in (TEXT, b"", b"\x1f\x8b", gzip.compress(TEXT)):
        assert not made_by_bgzip(Path(_file(tmp_path, "other", content)))


@pytest.mark.parametrize(
    ("step", "settings", "unused"),
    [
        ("gffcompare", {}, ["reference_annotation", "reference_index_path", "ref_genome", "seq_index_path"]),
        ("gffcompare", {**REFERENCE, **GENOME}, ["reference_index_path", "seq_index_path"]),
        ("gffcompare", {**CACHED_REFERENCE, **CACHED_GENOME}, ["reference_annotation", "ref_genome"]),
        ("gffread", {}, ["genome_fasta", "fasta_index_path"]),
        ("gffread", {"reference_genome_source": "cached"}, ["genome_fasta"]),
        *(("fasplit", {"split_type": kind}, ["input"]) for kind in ("byname", "size", "about", "gap")),
    ],
)
def test_a_file_that_these_settings_do_not_use_or_that_the_program_unpacks_is_not_refused(
    step: str, settings: dict[str, Any], unused: list[str], tmp_path: Path
) -> None:
    packed = _file(tmp_path, "packed.gz", gzip.compress(TEXT))
    _check(step, {**settings, **dict.fromkeys(unused, packed)})


def test_stringtie_needs_the_genome_for_a_cram_file_only(tmp_path: Path) -> None:
    genome = _file(tmp_path, "genome.fa.gz", gzip.compress(TEXT))
    _check("stringtie", {"bam": _file(tmp_path, "reads.bam", gzip.compress(b"BAM\x01")), "cram_reference": genome})


def test_every_file_of_a_list_is_looked_at(tmp_path: Path) -> None:
    plain, packed = _file(tmp_path, "a.gtf", TEXT), _file(tmp_path, "b.gtf.gz", gzip.compress(TEXT))
    with pytest.raises(ValueError, match="^b.gtf.gz is packed with gzip, which gffcompare does not read"):
        _check("gffcompare", {"gffinputs": [plain, packed]})


def test_a_packed_chromosome_in_a_folder_is_not_left_out_of_the_search(tmp_path: Path) -> None:
    """Cas-OFFinder says "Skipping non-acceptable file" and goes on with the others."""
    _file(tmp_path, "chr1.fa", TEXT)
    # The one beside its unpacked copy and the one that holds no sequence are rightly skipped.
    _file(tmp_path, "chr1.fa.gz", gzip.compress(TEXT))
    _file(tmp_path, "genes.gtf.gz", gzip.compress(TEXT))
    _check("cas_offinder", {"genome_fasta": str(tmp_path)})
    _file(tmp_path, "chr2.fa.gz", gzip.compress(TEXT))
    with pytest.raises(ValueError, match="^chr2.fa.gz is packed with gzip, which cas-offinder does not read. Unpack it first$"):
        _check("cas_offinder", {"genome_fasta": str(tmp_path)})


@pytest.mark.parametrize(
    ("plain", "packed"), [("hg38.2bit", "hg38.fa.gz"), ("chr1.fasta", "chr1.fa.gz"), ("chr1.fa", "chr1.fasta"), ("chr1.FA", "chr1.fa.gz")]
)
def test_a_packed_copy_of_a_sequence_that_is_searched_is_not_refused(plain: str, packed: str, tmp_path: Path) -> None:
    """Unpacking it would put the same sequence in the folder twice."""
    _file(tmp_path, plain, TEXT)
    _file(tmp_path, packed, gzip.compress(TEXT))
    _check("cas_offinder", {"genome_fasta": str(tmp_path)})


@pytest.mark.parametrize(
    ("other", "packed"),
    [
        ("chr1.fa", "chr2.fa"),  # Its name does not say that it is packed.
        ("chr2.fa.fai", "chr2.fa.gz"),  # An index is no copy of the sequence.
        ("chr2.txt", "chr2.fa.gz"),
    ],
)
def test_a_packed_sequence_without_a_copy_that_is_searched_is_refused(other: str, packed: str, tmp_path: Path) -> None:
    _file(tmp_path, other, TEXT)
    _file(tmp_path, packed, gzip.compress(TEXT))
    with pytest.raises(ValueError, match=f"^{packed} is packed with gzip, which cas-offinder does not read. Unpack it first$"):
        _check("cas_offinder", {"genome_fasta": str(tmp_path)})


@pytest.mark.parametrize("layout", ["paired", "forward and reverse", "list"])
def test_mash_is_not_given_a_packed_file_joined_to_a_plain_one(layout: str, tmp_path: Path) -> None:
    def check(first: str, second: str) -> None:
        reads: dict[str, Any] = {"reads_input_selector": "paired_collection", "reads": [first, second]}
        if layout == "paired":
            reads = {"reads_input_selector": "paired", "reads_1": first, "reads_2": second}
        elif layout == "forward and reverse":
            reads["reads"] = {"forward": first, "reverse": second}
        _check("mash_sketch", reads)

    plain, other = _file(tmp_path, "1.fq", TEXT), _file(tmp_path, "2.fq", TEXT)
    packed, blocks = _file(tmp_path, "1.fq.gz", gzip.compress(TEXT)), _file(tmp_path, "2.fq.gz", _bgzip(TEXT))
    check(plain, other)
    check(packed, blocks)
    with pytest.raises(ValueError, match="^1.fq.gz is packed with gzip and 2.fq is not packed. .* mash then reads the first"):
        check(packed, other)
    with pytest.raises(ValueError, match="^1.fq is not packed and 2.fq.gz is packed with gzip. "):
        check(plain, blocks)
    with pytest.raises(ValueError, match="^1.fq.gz is packed with gzip and 2.fq.bz2 is packed with bzip2. "):
        check(packed, _file(tmp_path, "2.fq.bz2", bz2.compress(TEXT)))


def test_mash_reads_a_single_packed_file(tmp_path: Path) -> None:
    packed = _file(tmp_path, "1.fq.gz", gzip.compress(TEXT))
    plain = _file(tmp_path, "2.fq", TEXT)
    _check("mash_sketch", {"reads": packed})
    # Read files that an assembly leaves unused.
    _check("mash_sketch", {
        "reads_assembly_selector": "assembly", "assembly": packed, "reads_input_selector": "paired", "reads_1": packed,
        "reads_2": plain,
    })  # fmt: skip


def test_the_program_is_not_started(tmp_path: Path) -> None:
    class Context:
        node_dir = tmp_path

        async def run_command(self, *_args: object, **_kwargs: object) -> dict[str, Any]:
            raise AssertionError("the program was started")

    def run(annotation: str) -> None:
        step = builtin_node_class("gffcompare")()
        asyncio.run(step.run(context=Context(), output_dir=str(tmp_path / "out"), gffinputs=[annotation]))

    with pytest.raises(AssertionError, match="the program was started"):
        run(_file(tmp_path, "genes.gtf", TEXT))
    with pytest.raises(ValueError, match="genes.gtf.gz is packed with gzip, which gffcompare does not read"):
        run(_file(tmp_path, "genes.gtf.gz", gzip.compress(TEXT)))


def _is_offered(step: str, name: str) -> bool:
    declared = builtin_node_class(step).INPUT_TYPES()
    return name in declared["required"] or name in declared["optional"]


KEYS = [(step, name, settings) for step, name, _program, settings in NO_PACKED_FILE if _is_offered(step, name)]


@pytest.mark.parametrize(("step", "name", "settings"), [*KEYS, *((step, name, {}) for step, name, _program in ONLY_BGZIP)])
def test_only_a_result_that_came_from_a_refused_file_does_not_come_back(
    step: str, name: str, settings: dict[str, Any], tmp_path: Path
) -> None:
    node = builtin_node_class(step)
    before = without_own_is_changed(node)
    settings = {**settings, **_settings_of(step, tmp_path)}

    def same(content: bytes) -> bool:
        given = {**settings, name: _file(tmp_path, "file", content)}
        key = step_key(tmp_path, node, **given)
        assert key is not None
        return key == step_key(tmp_path, before, **given)

    assert same(TEXT)
    assert not same(gzip.compress(TEXT))
    assert same(_bgzip(TEXT)) is (step in ("cutesv", "stringtie"))


def test_only_a_sketch_of_a_mixture_does_not_come_back(tmp_path: Path) -> None:
    node = builtin_node_class("mash_sketch")
    before = without_own_is_changed(node)
    plain, packed = _file(tmp_path, "1.fq", TEXT), _file(tmp_path, "2.fq.gz", gzip.compress(TEXT))
    for first, second, comes_back in ((plain, plain, True), (packed, packed, True), (plain, packed, False)):
        reads = {"reads_input_selector": "paired", "reads_1": first, "reads_2": second}
        assert (step_key(tmp_path, node, **reads) == step_key(tmp_path, before, **reads)) is comes_back


def _versions_in_the_environment_of(step: str) -> dict[str, Any]:
    identity = node_environment_identity({"type": step}, shared_builtin_registry())
    assert identity is not None and identity["name"] == step
    return identity["packages"]


def test_gtftobed12_gets_programs_that_start() -> None:
    """Those of release 357 ask the system for libssl.so.1.0.0, but their packages bring OpenSSL 1.1, which has another name."""
    assert _versions_in_the_environment_of("gtftobed12") == {"ucsc-gtftogenepred": "==482", "ucsc-genepredtobed": "==482"}


def test_cialign_gets_a_numpy_that_has_what_it_calls() -> None:
    """CIAlign 1.1.4 calls np.in1d. The solver took NumPy 2.5.5, which has none, and every run ended with an error."""
    assert _versions_in_the_environment_of("cialign")["numpy"] == "<2.4"
