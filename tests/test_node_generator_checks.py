"""The node generator writes the checks that keep a generated tool node's writes inside its step folder.

``scripts/generate_subcommand_nodes.py`` writes the generic seqkit, csvtk,
unikmer, seqfu and taxonkit nodes (and, through ``build_node``, the vcflib
nodes) from each tool's own ``--help`` page, and overwrites every file that
carries its marker. The help pages it was run on are kept in
``reports/node-expansion/generator-inputs.zip``. Generating every family again
from them must give exactly the files in the repository, checks included, and
the help line of a flag decides which check its value gets.
"""

from __future__ import annotations

import runpy
import shutil
import sys
import zipfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "scripts"
BUILTIN = REPO / "bionodulo" / "nodes" / "builtin"
INPUTS = REPO / "reports" / "node-expansion" / "generator-inputs.zip"
MANIFESTS = REPO / "reports" / "node-expansion"

# The invocations of reports/node-expansion/GENERATION.md, with the capture folders as {inputs}.
SUBCOMMAND_FAMILIES = {
    "csvtk": [
        "--commit", "v0.31.0", "--required-dir", "{inputs}/csvtk-required", "--skip-subcommands", "version",
    ],
    "seqfu": [
        "--commit", "seqfu 1.28.0", "--required-dir", "{inputs}/seqfu-required", "--base-class", "SeqfuBase",
        "--input-port", "input", "--input-description", "Input sequence file", "--output-mode", "auto",
        "--documentation-url", "https://telatin.github.io/seqfu2/", "--tabular", "false",
        "--skip-subcommands", "deinterleave,interleave,less,msa,view",
    ],
    "seqkit": [
        "--commit", "v2.13.0", "--required-dir", "{inputs}/seqkit-required", "--base-class", "SeqkitBase",
        "--input-port", "sequence", "--input-description", "Input FASTA/FASTQ file", "--output-mode", "flag",
        "--output-flag=-o", "--documentation-url", "https://bioinf.shenwei.me/seqkit/", "--tabular", "false",
        "--skip-subcommands", "version",
    ],
    "taxonkit": [
        "--commit", "v0.20.0", "--base-class", "TaxonkitBase", "--input-port", "input", "--input-description",
        "Input file: TaxId list, taxdump files, or profile, depending on the subcommand", "--output-mode", "flag",
        "--output-flag=--out-file", "--documentation-url", "https://bioinf.shenwei.me/taxonkit/", "--tabular",
        "false", "--promote-global", "data-dir", "--skip-subcommands", "version",
    ],
    "unikmer": [
        "--commit", "0.20.0", "--required-dir", "{inputs}/unikmer-required", "--base-class", "UnikmerBase",
        "--input-port", "input", "--input-description", "Input k-mer file (.unik) or FASTA/Q file", "--output-mode",
        "auto", "--documentation-url", "https://bioinf.shenwei.me/unikmer/", "--tabular", "false",
        "--skip-subcommands", "version",
    ],
}


def _text(path: Path) -> str:
    """A file's text with LF endings, so a checkout that turns them into CRLF compares equal."""
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def _run_script(script: str, arguments: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", [script, *arguments])
    monkeypatch.syspath_prepend(str(SCRIPTS))
    runpy.run_path(str(SCRIPTS / script), run_name="__main__")


@pytest.fixture(scope="module")
def regenerated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Every family generated again into a copy of its folder; the copies live under the returned folder."""
    root = tmp_path_factory.mktemp("regenerated")
    with zipfile.ZipFile(INPUTS) as archive:
        archive.extractall(root / "inputs")
    captures = (root / "inputs" / "artifacts").as_posix()
    with pytest.MonkeyPatch.context() as monkeypatch:
        for family, options in SUBCOMMAND_FAMILIES.items():
            folder = root / f"{family}_family"
            shutil.copytree(BUILTIN / f"{family}_family", folder, ignore=shutil.ignore_patterns("__pycache__"))
            _run_script("generate_subcommand_nodes.py", [
                "--help-dir", f"{captures}/{family}-help", "--binary", family, "--family", str(folder),
                "--manifest", str(root / f"{family}-generated.json"),
                *(option.format(inputs=captures) for option in options),
            ], monkeypatch)
        folder = root / "vcflib_family"
        shutil.copytree(BUILTIN / "vcflib_family", folder, ignore=shutil.ignore_patterns("__pycache__"))
        _run_script("generate_vcflib_nodes.py", [
            "--help-dir", f"{captures}/vcflib-help", "--family", str(folder),
            "--manifest", str(root / "vcflib-generated.json"), "--arg-probe-dir", f"{captures}/vcflib-argprobe",
            "--skip", "vcfplotaltdiscrepancy.sh,vcfplottstv.sh,vcfprintaltdiscrepancy.sh",
        ], monkeypatch)
    return root


FAMILIES = [*SUBCOMMAND_FAMILIES, "vcflib"]


@pytest.mark.parametrize("family", FAMILIES)
def test_generating_a_family_again_gives_the_files_in_the_repository(regenerated: Path, family: str) -> None:
    generated = sorted(path.name for path in (regenerated / f"{family}_family").glob("*.py"))
    on_disk = sorted(path.name for path in (BUILTIN / f"{family}_family").glob("*.py"))
    assert generated == on_disk

    differing = [name for name in generated if _text(regenerated / f"{family}_family" / name)
                 != _text(BUILTIN / f"{family}_family" / name)]

    assert differing == [], f"generate {family} again and these files change: {differing}"


@pytest.mark.parametrize("family", FAMILIES)
def test_generating_a_family_again_gives_its_recorded_manifest(regenerated: Path, family: str) -> None:
    assert _text(regenerated / f"{family}-generated.json") == _text(MANIFESTS / f"{family}-generated.json")


# The nodes whose help pages name something the tool writes, and the check each input gets.
CHECKED = {
    "csvtk_split": {"file_name_refusal": ["out_prefix"]},
    "csvtk_watch": {"step_path_refusal": ["image"]},
    "seqfu_cat": {"step_path_refusal": ["report"]},
    "seqfu_derep": {"step_path_refusal": ["json"]},
    "seqfu_trim": {"step_path_refusal": ["stats_json"], "suffix": ["r1_suffix", "r2_suffix"]},
    "seqkit_bam": {"step_path_refusal": ["count", "img"]},
    "seqkit_fish": {"step_path_refusal": ["out_bam"]},
    "seqkit_rename": {"step_path_refusal": ["out_dir"]},
    "seqkit_rmdup": {"step_path_refusal": ["dup_num_file", "dup_seqs_file"]},
    "seqkit_shuffle": {"scratch_place_refusal": ["tmp_dir"]},
    "seqkit_split": {"file_name_refusal": ["by_id_prefix", "by_part_prefix", "by_region_prefix", "by_size_prefix",
                                           "out_prefix"], "extension_refusal": ["extension"]},
    "seqkit_watch": {"step_path_refusal": ["img"]},
    "taxonkit_create_taxdump": {"step_path_refusal": ["out_dir"]},
    "unikmer_grep": {"suffix": ["out_suffix"]},
    "unikmer_merge": {"scratch_place_refusal": ["tmp_dir"]},
    "unikmer_sort": {"scratch_place_refusal": ["tmp_dir"]},
    "unikmer_tsplit": {"file_name_refusal": ["out_prefix"]},
}


def _generated_files() -> dict[str, Path]:
    from_marker = "Generated from the tool's own --help output"
    return {path.stem: path for family in SUBCOMMAND_FAMILIES for path in (BUILTIN / f"{family}_family").glob("*.py")
            if from_marker in _text(path)}


def test_exactly_the_generated_nodes_that_name_a_written_place_carry_a_check() -> None:
    # Many nodes check their inputs for other reasons; these are the marks of the checks of a written place.
    marks = ("from bionodulo.core.paths import", "is the end of an output file name")
    with_checks = sorted(name for name, path in _generated_files().items() if any(mark in _text(path) for mark in marks))

    assert with_checks == sorted(CHECKED)


@pytest.mark.parametrize("node_id", sorted(CHECKED))
def test_a_generated_node_checks_each_input_that_names_a_written_place(node_id: str) -> None:
    source = _text(_generated_files()[node_id])

    for check, names in CHECKED[node_id].items():
        loop = f"        for name in {tuple(names)!r}:\n"
        assert loop in source, f"{node_id} does not check {names}"
        if check != "suffix":
            assert "from bionodulo.core.paths import" in source and check in source


# --- How a help line is read -------------------------------------------------------------------------


def _generator() -> object:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import generate_subcommand_nodes
    finally:
        sys.path.remove(str(SCRIPTS))
    return generate_subcommand_nodes


@pytest.mark.parametrize(("long", "description", "declared", "kind"), [
    ("out-bam", "save aligmnets to this BAM file (memory intensive)", "STRING", "place"),
    ("report", "Save a report to FILE (original name, new name)", "STRING", "place"),
    ("stats-json", "Write detailed stats to JSON file", "STRING", "place"),
    ("dup-seqs-file", "file to save duplicated seqs", "STRING", "place"),
    ("out-dir", "output directory", "STRING", "place"),
    ("by-id-prefix", "file prefix for --by-id", "STRING", "name"),
    ("out-prefix", "out file prefix", "STRING", "name"),
    ("extension", 'set output file extension, e.g., ".gz", ".xz", or ".zst"', "STRING", "extension"),
    ("r1-suffix", "R1 output suffix", "STRING", "suffix"),
    ("tmp-dir", "directory for intermediate files", "STRING", "scratch"),
    ("tmp-dir", "tmp directory for saving temporary FASTA and .fai file when using 2-pass mode", "STRING", "scratch"),
    # Not written places: inputs, names inside a file, numbers and switches.
    ("pattern-file", "pattern files (one pattern per line)", "STRING", None),
    ("data-dir", "directory containing nodes.dmp and names.dmp", "STRING", None),
    ("old-taxdump-dir", "taxdump directory of the previous version, for generating merged.dmp", "STRING", None),
    ("prefix", "Rename sequences with prefix + incremental number", "STRING", None),
    ("suffix", "suffix added to the sequence ID", "STRING", None),
    ("buf-groups", "buffering N groups before writing to file", "INT", None),
    ("immediate-output", "print output immediately, do not use write buffer", "BOOLEAN", None),
])
def test_a_help_line_decides_what_a_flag_names(long: str, description: str, declared: str, kind: str | None) -> None:
    flag = {"long": long, "description": description}

    assert _generator().written_name_kind(flag, declared) == kind  # type: ignore[attr-defined]


def test_a_generated_node_refuses_what_its_help_names_as_written(tmp_path: Path) -> None:
    generator = _generator()
    help_page = (
        "make things\n\nUsage:\n  tool make [flags]\n\nFlags:\n"
        "      --report string       save a report to this file\n"
        "      --out-prefix string  output file prefix\n"
        "      --tmp-dir string     directory for intermediate files\n"
        "      --force              overwrite tmp dir\n"
        "      --name string        sample name\n"
    )
    body, _info = generator.build_node(  # type: ignore[attr-defined]
        "tool", "make", generator.parse_help(help_page), "0" * 64, "v1", "tool_family",  # type: ignore[attr-defined]
        options={"base_class": "ToolBase", "input_port": "input", "tabular": False, "output_mode": "none"},
    )
    compile(body, "tool_make.py", "exec")

    assert "from bionodulo.core.paths import file_name_refusal, is_absolute_name, scratch_place_refusal, " \
           "step_path_refusal\n" in body
    assert "        for name in ('report',):\n" in body
    assert "        for name in ('out_prefix',):\n" in body
    assert "        for name in ('tmp_dir',):\n" in body
    assert "            if bool(inputs.get('force')):\n" in body
    assert "'name'" not in body.split("def VALIDATE_INPUTS")[1].split("def render_command")[0]


# --- What a help page says about defaults and descriptions, and the corrections of single nodes -------


def _flags(lines: str) -> dict[str, dict[str, object]]:
    page = f"make things\n\nUsage:\n  tool make [flags]\n\nFlags:\n{lines}"
    return {flag["long"]: flag for flag in _generator().parse_help(page)["flags"]}  # type: ignore[attr-defined]


def test_a_default_is_read_as_the_tool_holds_it() -> None:
    flags = _flags(
        '  -G, --gap string         gap letters (default "- \\t.")\n'
        '      --ranks strings      ranks (default [species,no rank])\n'
        '      --pattern string     a pattern whose default stands on the\n'
        '                           next line (default "^c_\\\\d+$")\n'
        '      --size INT           size of the pool\n'
        '                           per thread [default: 250]\n'
        '      --in-flight INT Most batches [default: 0]\n'
        '      --odd FILE/BASE      not read, and no part of the text before\n'
    )

    assert flags["gap"]["default"] == "- \t."
    assert flags["ranks"]["default"] == "species,no rank"
    assert flags["pattern"]["default"] == "^c_\\d+$"
    assert flags["pattern"]["description"] == "a pattern whose default stands on the next line"
    assert (flags["size"]["default"], flags["size"]["description"]) == ("250", "size of the pool per thread")
    assert (flags["in-flight"]["default"], flags["in-flight"]["description"]) == ("0", "Most batches")
    assert "odd" not in flags


def test_a_description_ends_where_its_sentence_ends() -> None:
    generator = _generator()

    assert generator.summary(["Select sequences, optionally", "one every SKIP.", "Reads stdin."]) == (  # type: ignore[attr-defined]
        "Select sequences, optionally one every SKIP. Reads stdin.")
    assert generator.summary(["Creates segments for regions with high scores", "Output : 8 columns :"]) == (  # type: ignore[attr-defined]
        "Creates segments for regions with high scores")


def test_every_correction_belongs_to_a_generated_node() -> None:
    from scripts.node_corrections import CORRECTIONS

    generated = {path.stem for family in FAMILIES for path in (BUILTIN / f"{family}_family").glob("*.py")
                 if "Generated from the tool's own --help output" in _text(path)}

    assert set(CORRECTIONS) <= generated


@pytest.mark.parametrize(("correction", "message"), [
    ({"inputs": {"nmae": {"required": True}}}, "nmae is not on the help page"),
    ({"inputs": {"name": {"type": "FILE"}}}, "the type of an existing input is kept"),
])
def test_a_correction_that_fits_nothing_stops_the_generator(
    monkeypatch: pytest.MonkeyPatch, correction: dict[str, object], message: str,
) -> None:
    generator = _generator()
    monkeypatch.setitem(generator.CORRECTIONS, "tool_make", correction)  # type: ignore[attr-defined]
    page = generator.parse_help(  # type: ignore[attr-defined]
        "make things\n\nUsage:\n  tool make [flags]\n\nFlags:\n      --name string  sample name\n")

    with pytest.raises(ValueError, match=message):
        generator.build_node(  # type: ignore[attr-defined]
            "tool", "make", page, "0" * 64, "v1",
            options={"base_class": "ToolBase", "input_port": "input", "tabular": False, "output_mode": "none"})
