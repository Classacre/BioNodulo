"""The node generator writes the checks that keep a generated tool node's writes inside its step folder.

``scripts/generate_subcommand_nodes.py`` writes the generic seqkit, csvtk,
unikmer, seqfu and taxonkit nodes (and, through ``build_node``, the vcflib
nodes) from each tool's own ``--help`` page, and overwrites every file that
carries its marker. ``scripts/generate_emboss_nodes.py`` writes the EMBOSS nodes
from the suite's own ACD parameter definitions and the corrections in
``scripts/emboss_corrections``. The pages and definitions they were run on are
kept in ``reports/node-expansion/generator-inputs.zip``. Generating every family
again from them must give exactly the files in the repository, checks included;
the help line of a flag decides which check its value gets, and the ACD decides
what an EMBOSS node offers.
"""

from __future__ import annotations

import ast
import re
import runpy
import shutil
import sys
import zipfile
from pathlib import Path
from typing import Any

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
        folder = root / "emboss_family"
        shutil.copytree(BUILTIN / "emboss_family", folder, ignore=shutil.ignore_patterns("__pycache__"))
        _run_script("generate_emboss_nodes.py", [
            "--acd-dir", f"{captures}/emboss-acd", "--nodes-dir", str(folder),
            "--manifest", str(root / "emboss-generated.json"),
            "--snapshot", str(root / "inputs" / "registry.jsonl"),
        ], monkeypatch)
    return root


FAMILIES = [*SUBCOMMAND_FAMILIES, "vcflib", "emboss"]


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


# --- How an ACD declaration is read, and how a correction for one EMBOSS node is entered ----------


def _emboss() -> object:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import generate_emboss_nodes
    finally:
        sys.path.remove(str(SCRIPTS))
    return generate_emboss_nodes


@pytest.mark.parametrize(("attributes", "values", "options"), [
    # The separators are the file's own; ";" and ":" only where it is silent.
    ({"delimiter": ",", "codedelimiter": ":"},
     "D:Dual - graphic showing individual bases,Q:Quad - AT vs GC graphic,none:none", ["D", "Q", "none"]),
    ({}, "Straight;Up;Down;No", ["Straight", "Up", "Down", "No"]),
    ({"delimiter": ","}, "b:blosum, p:pam, g:gonnet, i:id, o:own", ["b", "p", "g", "i", "o"]),
    ({"delimiter": ","}, "None, AAINDEX, CVS, CODONS", ["None", "AAINDEX", "CVS", "CODONS"]),
])
def test_a_choice_is_read_with_the_separators_the_acd_names(
    attributes: dict[str, str], values: str, options: list[str]
) -> None:
    parameter = {"_kind": "list", "values": values, **attributes}

    assert _emboss().frontend_type("list", parameter) == ("STRING", {"options": options})  # type: ignore[attr-defined]


def test_a_choice_is_named_in_the_words_of_the_acd_or_of_the_correction() -> None:
    parameter = {"_kind": "list", "delimiter": ",", "values": "1:1, 6:All six frames., B:PBM, none:None"}

    names = _emboss().option_labels(  # type: ignore[attr-defined]
        parameter, ["1", "6", "none"], {"1": "Forward, frame 1"})

    assert names == {"1": "Forward, frame 1", "6": "All six frames"}


def test_a_choice_of_several_values_is_a_text_and_names_its_codes() -> None:
    generator = _emboss()
    parameter = {"_kind": "list", "delimiter": ",", "maximum": "6", "information": "Frame(s) to translate",
                 "values": "1:1, F:Forward three frames, 6:All six frames"}

    assert generator.frontend_type("list", parameter) == ("STRING", {})  # type: ignore[attr-defined]
    assert generator.value_sentence(parameter, 200) == (  # type: ignore[attr-defined]
        "Values: 1, F = Forward three frames, 6 = All six frames; up to 6, comma separated")


def test_a_toggle_is_the_two_values_the_tool_takes() -> None:
    generator = _emboss()

    assert generator.classify({"_kind": "toggle", "_section": "output"}) == "toggle"  # type: ignore[attr-defined]
    assert generator.frontend_type("toggle", {"_kind": "toggle"}) == (  # type: ignore[attr-defined]
        "STRING", {"options": ["Y", "N"]})


@pytest.mark.parametrize(("kind", "written", "expected"), [
    ("integer", {"minimum": "0", "maximum": "1000"}, ("INT", {"min": 0, "max": 1000})),
    ("float", {"minimum": "0.0", "maximum": "100.0"}, ("FLOAT", {"min": 0.0, "max": 100.0})),
    ("float", {"minimum": "1.", "maximum": ".99"}, ("FLOAT", {"min": 1.0, "max": 0.99})),
    ("float", {"minimum": "-55.0", "maximum": "+55.0"}, ("FLOAT", {"min": -55.0, "max": 55.0})),
    ("float", {"maximum": "9999.99"}, ("FLOAT", {"max": 9999.99})),
    # EMBOSS works these out from other settings when the program starts.
    ("float", {"minimum": "$(mintm)", "maximum": "@($(acdprotein)? 4 : 6)"}, ("FLOAT", {})),
    ("float", {}, ("FLOAT", {})),
])
def test_the_limits_of_a_number_are_those_the_acd_states(
    kind: str, written: dict[str, str], expected: tuple[str, dict[str, float]]
) -> None:
    declared, limits = _emboss().frontend_type(kind, {"_kind": kind, **written})  # type: ignore[attr-defined]

    assert (declared, limits) == expected
    assert all(type(value) is (int if kind == "integer" else float) for value in limits.values())


def _with_number(kind: str, default: str) -> str:
    """The node the generator writes for a program with one *kind* setting from 0 to 100."""
    generator = _emboss()
    program = generator.parse_acd("\n".join([  # type: ignore[attr-defined]
        "application: bender [", '  documentation: "Plot bending"', "]",
        "section: input [", '  type: "page"', "]",
        "  seqall: sequence [", '    parameter: "Y"', "  ]",
        f"  {kind}: bend [", '    minimum: "0"', '    maximum: "100"', f'    default: "{default}"', "  ]",
        "endsection: input"]))
    body, _info = generator.generate("bender", program, set(), set(), "0" * 64, "emboss 6.6.0")  # type: ignore[attr-defined]
    return body


@pytest.mark.parametrize("kind", ["integer", "float"])
@pytest.mark.parametrize("default", ["-1", "101"])
def test_a_default_outside_its_limits_stops_the_generator(kind: str, default: str) -> None:
    with pytest.raises(SystemExit, match="emboss_bender: the default .* of bend lies outside its limits"):
        _with_number(kind, default)


def test_a_step_that_gained_decimal_limits_does_not_replay_an_older_result() -> None:
    """EMBOSS went on with the limit, so what was stored for a value outside it belongs to another setting."""
    assert "CACHE_VERSION = '6.6.0-limits'" in _with_number("float", "5.0")
    assert "CACHE_VERSION" not in _with_number("integer", "5")


def test_every_limit_an_acd_states_as_a_number_stands_on_its_node() -> None:
    generator, checked = _emboss(), 0
    with zipfile.ZipFile(INPUTS) as archive:
        captures = {Path(name).stem: name for name in archive.namelist() if name.endswith(".acd")}
        for program, name in sorted(captures.items()):
            if not (BUILTIN / "emboss_family" / f"emboss_{program}.py").is_file():
                continue
            node = _node(f"emboss_{program}")
            declared = {key: spec for group in ("required", "optional") for key, spec in node.INPUT_TYPES()[group].items()}  # type: ignore[attr-defined]
            node_names = {option: key for key, option in getattr(node, "OPTION_NAMES", {}).items()}
            for param in generator.parse_acd(archive.read(name).decode("latin-1"))["params"]:  # type: ignore[attr-defined]
                if generator.classify(param) not in ("integer", "float"):  # type: ignore[attr-defined]
                    continue
                for limit, key in (("minimum", "min"), ("maximum", "max")):
                    if re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", param.get(limit) or ""):
                        setting = declared[node_names.get(param["name"], param["name"])]
                        assert setting[1].get(key) == float(param[limit]), (program, param["name"], limit)
                        checked += 1
    assert checked > 250


def test_a_choice_in_the_output_section_is_not_a_file() -> None:
    """cirdna and lindna declare a choice there; it was written as a file the program refuses."""

    assert _emboss().classify({"_kind": "selection", "_section": "output"}) == "list"  # type: ignore[attr-defined]


@pytest.mark.parametrize(("entry", "says"), [
    ({"inputs": {"nothing_like_it": {"note": "x"}}}, "has no input"),
    ({"outputs": {"nothing_like_it": {"file": "x.out"}}}, "has no output"),
])
def test_a_correction_for_something_the_program_has_not_stops_the_generator(
    entry: dict[str, object], says: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    generator = _emboss()
    monkeypatch.setitem(generator.CORRECTIONS, "emboss_banana", entry)  # type: ignore[attr-defined]
    program = generator.parse_acd("\n".join([  # type: ignore[attr-defined]
        "application: banana [", '  documentation: "Plot bending"', "]",
        "section: input [", '  type: "page"', "]",
        "  sequence: sequence [", '    parameter: "Y"', "  ]",
        "endsection: input",
        "section: output [", '  type: "page"', "]",
        "  outfile: outfile [", '    knowntype: "banana output"', "  ]",
        "endsection: output"]))

    with pytest.raises(SystemExit) as refusal:
        generator.generate("banana", program, set(), set(), "0" * 64, "emboss 6.6.0")  # type: ignore[attr-defined]

    assert says in str(refusal.value)


def test_an_unknown_entry_in_a_correction_stops_the_table() -> None:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import emboss_corrections
    finally:
        sys.path.remove(str(SCRIPTS))

    with pytest.raises(SystemExit) as refusal:
        emboss_corrections._check_entry("emboss_cai", {"inpputs": {}})  # type: ignore[attr-defined]

    assert "unknown entries ['inpputs']" in str(refusal.value)


def _node(node_id: str) -> object:
    import importlib

    module = importlib.import_module(f"bionodulo.nodes.builtin.emboss_family.{node_id}")
    return next(value for value in vars(module).values()
                if isinstance(value, type) and value.__module__ == module.__name__)


def test_a_correction_for_a_node_the_generator_does_not_write_stops_it(
    regenerated: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A node id is typed by hand in four files; a typo must not pass unnoticed."""
    generator = _emboss()
    monkeypatch.setitem(generator.CORRECTIONS, "emboss_showsq", {"description": "x"})  # type: ignore[attr-defined]
    folder = tmp_path / "emboss_family"
    shutil.copytree(BUILTIN / "emboss_family", folder, ignore=shutil.ignore_patterns("__pycache__"))
    captures = (regenerated / "inputs" / "artifacts").as_posix()
    monkeypatch.setattr(sys, "argv", ["generate_emboss_nodes.py",
                                      "--acd-dir", f"{captures}/emboss-acd", "--nodes-dir", str(folder),
                                      "--manifest", str(tmp_path / "manifest.json"),
                                      "--snapshot", str(regenerated / "inputs" / "registry.jsonl")])

    with pytest.raises(SystemExit) as refusal:
        generator.main()  # type: ignore[attr-defined]

    assert "emboss_showsq" in str(refusal.value)


def test_a_list_of_several_values_holds_each_value_against_the_acd() -> None:
    """A field that takes a comma-separated list has no choices to show, so it checks them itself."""
    showseq = _node("emboss_showseq")

    assert showseq.VALUE_LISTS["things"][:2] == ("S", "B")  # type: ignore[attr-defined]
    assert showseq.VALIDATE_INPUTS({"sequence": "x.fa", "things": "S,Z"}) == (  # type: ignore[attr-defined]
        "things: 'Z' is not one of: S, B, 1, 2, 3, -1, -2, -3, T, N, C, F, R, -R, A")


@pytest.mark.parametrize(("node_id", "name", "ends_with"), [
    ("emboss_showseq", "things", "T = Ticks line, ...; up to 100, comma separated"),
    ("emboss_taxgetrank", "rank", "no rank = None, ...; up to 28, comma separated"),
])
def test_a_long_list_of_values_breaks_off_after_a_whole_value(
    node_id: str, name: str, ends_with: str
) -> None:
    """A description holds 300 characters; cut there, these two ended "comma separat" and "up to 28, c"."""
    specification = _node(node_id).INPUT_TYPES()  # type: ignore[attr-defined]
    group = specification["required"] if name in specification["required"] else specification["optional"]
    description = group[name][1]["description"]

    assert len(description) <= 300
    assert description.endswith(ends_with)


@pytest.mark.parametrize(("node_id", "folders"), [
    # The pages of these six are copied into graph_pages after the run; the
    # program writes graph.1.png beside them and never into that folder, so
    # making it first handed the next node an empty folder.
    ("emboss_abiview", ()),
    ("emboss_banana", ()),
    ("emboss_charge", ()),
    ("emboss_cpgplot", ()),
    ("emboss_dan", ()),
    ("emboss_density", ()),
    # These the program is pointed into: -goutfile pages/graph, and the data
    # folder the extracting programs write their files in.
    ("emboss_pepinfo", ("pages",)),
    ("emboss_prettyplot", ("pages",)),
    ("emboss_aaindexextract", ("AAINDEX",)),
    ("emboss_cutgextract", ("CODONS",)),
])
def test_only_a_folder_the_program_writes_into_is_made_before_the_run(
    node_id: str, folders: tuple[str, ...]
) -> None:
    node = _node(node_id)

    assert getattr(node, "OUTPUT_FOLDERS", ()) == folders
    assert ("PREPARE_EXECUTION" in vars(node)) is bool(folders)


def test_a_folder_made_before_the_run_has_to_say_it_is_a_folder() -> None:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import emboss_corrections
    finally:
        sys.path.remove(str(SCRIPTS))
    entry = {"more_outputs": [{"name": "pages", "file": "pages", "made_before_run": True}]}

    with pytest.raises(SystemExit) as refusal:
        emboss_corrections._check_entry("emboss_pepinfo", entry)  # type: ignore[attr-defined]

    assert "needs type 'DIRECTORY'" in str(refusal.value)


def test_a_correction_that_names_the_values_makes_the_input_one_choice_again() -> None:
    """eprimer32 and pepdigest write the range of their values as a number of selections."""
    scorrection = _node("emboss_eprimer32").INPUT_TYPES()["optional"]["scorrection"][1]  # type: ignore[attr-defined]
    termini = _node("emboss_pepdigest").INPUT_TYPES()["optional"]["termini"][1]  # type: ignore[attr-defined]

    assert scorrection["options"] == ["0", "1", "2"]
    assert termini["options"] == ["1", "2", "3", "4"]
    for metadata in (scorrection, termini):
        assert "comma separated" not in metadata["description"]


def test_the_pattern_field_of_dreg_and_preg_asks_for_a_file() -> None:
    """The value is passed with an at sign in front, which only a file name survives."""
    for node_id in ("emboss_dreg", "emboss_preg"):
        description = _node(node_id).INPUT_TYPES()["required"]["pattern"][1]["description"]  # type: ignore[attr-defined]

        assert description.startswith("File holding the regular expression")


# A program whose own parameter carries a name the engine hands the node: the
# input is renamed and keeps the program's qualifier.
EMBOSS_FAMILY = BUILTIN / "emboss_family"
EMBOSS_MARKER = "Generated from the suite's own ACD definition"
# sirna's shape: a sequence, a report, and the boolean the engine's own argument
# is named after, declared in the output section as the real ACD declares it.
SIRNA_LIKE = "\n".join([
    "application: sirnalike [", '  documentation: "Find siRNA duplexes in mRNA"', "]",
    "section: input [", '  type: "page"', "]",
    "  seqall: sequence [", '    parameter: "Y"', "  ]",
    "endsection: input",
    "section: output [", '  type: "page"', "]",
    "  report: outfile [", '    parameter: "Y"', "  ]",
    "  boolean: context [", '    default: "N"', '    information: "Show the two bases"', "  ]",
    "endsection: output"])


def test_no_generated_emboss_node_declares_a_name_the_engine_hands_it() -> None:
    """The executor calls run(context=ctx, **values): such an input ends every run in a TypeError."""
    from bionodulo.execution.engine.node_policy import RUN_PLUMBING

    clashing = {}
    for path in sorted(EMBOSS_FAMILY.glob("emboss_*.py")):
        if EMBOSS_MARKER not in _text(path):
            continue
        declared = {name for section in _node(path.stem).INPUT_TYPES().values()  # type: ignore[attr-defined]
                    for name in section}
        if declared & RUN_PLUMBING:
            clashing[path.stem] = sorted(declared & RUN_PLUMBING)

    assert clashing == {}


def test_a_renamed_setting_keeps_the_programs_own_qualifier() -> None:
    """sirna: the node calls the switch show_context, the command still says -context."""
    sirna = _node("emboss_sirna")
    optional = sirna.INPUT_TYPES()["optional"]  # type: ignore[attr-defined]

    assert "context" not in optional and "show_context" in optional
    assert sirna.OPTION_NAMES == {"show_context": "context"}  # type: ignore[attr-defined]
    # No run of this node ever produced a result, so the cache must not replay one.
    assert sirna.CACHE_VERSION == "6.6.0-context"  # type: ignore[attr-defined]
    command = sirna.render_command({"sequence": "mrna.fa", "show_context": True, "output": "out"})  # type: ignore[attr-defined]

    assert command[-3:] == ["-context", "Y", "-auto"]


@pytest.mark.parametrize(("entry", "says"), [
    ({}, "declares ['context']"),
    ({"inputs": {"context": {"rename": "output_dir"}}}, "hands the node itself"),
    ({"inputs": {"context": {"rename": "sequence"}}}, "already has an input"),
    ({"inputs": {"sequence": {"rename": "mrna"}}}, "is not a setting"),
])
def test_an_input_named_after_the_engines_own_argument_stops_the_generator(
    entry: dict[str, object], says: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a rename the generator refuses the node, and a rename that solves nothing too."""
    generator = _emboss()
    monkeypatch.setitem(generator.CORRECTIONS, "emboss_sirnalike", entry)  # type: ignore[attr-defined]
    program = generator.parse_acd(SIRNA_LIKE)  # type: ignore[attr-defined]

    with pytest.raises(SystemExit) as refusal:
        generator.generate("sirnalike", program, set(), set(), "0" * 64, "emboss 6.6.0")  # type: ignore[attr-defined]

    assert says in str(refusal.value)


@pytest.mark.parametrize(("entry", "says"), [
    ({"inputs": {"context": {"rename": "show context"}}}, "a name a workflow can store"),
    ({"inputs": {"context": {"rename": "show_context", "no_effect": "nothing reads it"}}}, "not for no_effect"),
    (
        {"inputs": {"context": {"rename": "show_context"}}, "check": ('if inputs.get("context"):',)},
        "would still name the old name",
    ),
    (
        {"inputs": {"context": {"rename": "show_context"}}, "command": ('command.append("-auto")',)},
        "would still name the old name",
    ),
    ({"inputs": {"features": {"reads_a_file": True, "no_effect": "nothing reads it"}}}, "not for no_effect"),
])
def test_a_rename_is_only_for_a_setting_the_program_takes(
    entry: dict[str, object], says: str
) -> None:
    sys.path.insert(0, str(SCRIPTS))
    try:
        import emboss_corrections
    finally:
        sys.path.remove(str(SCRIPTS))

    with pytest.raises(SystemExit) as refusal:
        emboss_corrections._check_entry("emboss_sirna", entry)  # type: ignore[attr-defined]

    assert says in str(refusal.value)


def test_a_correction_reaches_the_node_it_names() -> None:
    """The three worked examples: a text, a limit and an input the tool does not need."""
    cai = _node("emboss_cai").INPUT_TYPES()["optional"]["cfile"][1]  # type: ignore[attr-defined]
    compseq = _node("emboss_compseq").INPUT_TYPES()["optional"]["word"][1]  # type: ignore[attr-defined]
    inforesidue = _node("emboss_inforesidue")  # type: ignore[attr-defined]

    assert "yeast" in cai["description"]
    assert compseq["max"] == 6 and "protein" in compseq["description"]
    assert inforesidue.REQUIRED_PATH_INPUTS == ()  # type: ignore[attr-defined]
    assert "aadata" in inforesidue.INPUT_TYPES()["optional"]  # type: ignore[attr-defined]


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


def test_a_flag_named_like_an_argument_of_the_engine_gets_another_name() -> None:
    """The executor calls run(context=ctx, **values): an input called context would end every run."""
    from bionodulo.execution.engine.node_policy import RUN_PLUMBING

    generator = _generator()
    options = {"base_class": "ToolBase", "input_port": "input", "tabular": False, "output_mode": "none"}
    flags = "".join(f"      --{name.replace('_', '-')} int  a number\n" for name in sorted(RUN_PLUMBING))
    page = generator.parse_help(f"find things\n\nUsage:\n  tool grep [flags]\n\nFlags:\n{flags}")  # type: ignore[attr-defined]

    body, info = generator.build_node("tool", "grep", page, "0" * 64, "v1", options=options)  # type: ignore[attr-defined]

    class ToolBase:
        pass

    names: dict[str, Any] = {"Any": Any, "ToolBase": ToolBase, "__name__": "tool_grep"}
    source = body.replace("from .adapter import ToolBase\n", "").replace("from __future__ import annotations\n", "")
    exec(compile(source, "tool_grep.py", "exec"), names)
    node = names["ToolGrepNode"]
    declared = {name for section in node.INPUT_TYPES().values() for name in section}

    assert declared & RUN_PLUMBING == set()
    assert info["flags_renamed"] == {name.replace("_", "-"): f"{name}_flag" for name in RUN_PLUMBING}
    # The tool still gets its own option.
    assert node.render_command({"input": "a.txt", "context_flag": 3}) == ["tool", "grep", "--context", "3", "a.txt"]


def test_a_correction_of_a_renamed_flag_reaches_the_input_under_its_new_name(monkeypatch: pytest.MonkeyPatch) -> None:
    generator = _generator()
    monkeypatch.setitem(generator.CORRECTIONS, "tool_grep", {"inputs": {"context": {"whole": True}}})  # type: ignore[attr-defined]
    page = generator.parse_help(  # type: ignore[attr-defined]
        "find things\n\nUsage:\n  tool grep [flags]\n\nFlags:\n      --context float  lines around a hit\n")

    body, _info = generator.build_node(  # type: ignore[attr-defined]
        "tool", "grep", page, "0" * 64, "v1",
        options={"base_class": "ToolBase", "input_port": "input", "tabular": False, "output_mode": "none"})

    assert "    WHOLE_NUMBERS = ('context_flag',)\n" in body
    assert "'context'" not in body


@pytest.mark.parametrize("correction", [
    {"inputs": {"context": {"type": "INT", "description": "lines around a hit"}}},
    {"arguments": ("input", "output_dir"), "inputs": {"output_dir": {"type": "STRING", "description": "a folder"}}},
])
def test_an_added_input_named_like_an_argument_of_the_engine_stops_the_generator(
    correction: dict[str, object], monkeypatch: pytest.MonkeyPatch
) -> None:
    generator = _generator()
    monkeypatch.setitem(generator.CORRECTIONS, "tool_grep", correction)  # type: ignore[attr-defined]
    page = generator.parse_help(  # type: ignore[attr-defined]
        "find things\n\nUsage:\n  tool grep [flags]\n\nFlags:\n      --name string  sample name\n")

    with pytest.raises(ValueError, match="is a name the engine hands the node itself"):
        generator.build_node(  # type: ignore[attr-defined]
            "tool", "grep", page, "0" * 64, "v1",
            options={"base_class": "ToolBase", "input_port": "input", "tabular": False, "output_mode": "none"})


def test_the_emboss_generator_knows_every_name_the_engine_hands_a_node() -> None:
    from bionodulo.execution.engine.node_policy import RUN_PLUMBING

    assert set(_emboss().ENGINE_OWN_ARGUMENTS) == RUN_PLUMBING  # type: ignore[attr-defined]


def _described(entry: dict[str, object], monkeypatch: pytest.MonkeyPatch, information: str = "Codes to show") -> str:
    """The text the generator writes for a list of forty named codes, with this correction."""
    generator = _emboss()
    monkeypatch.setitem(generator.CORRECTIONS, "emboss_lister", entry)  # type: ignore[attr-defined]
    values = ";".join(f"{number}:Genetic code number {number}" for number in range(40))
    program = generator.parse_acd("\n".join([  # type: ignore[attr-defined]
        "application: lister [", '  documentation: "List things"', "]",
        "section: input [", '  type: "page"', "]",
        "  seqall: sequence [", '    parameter: "Y"', "  ]",
        "  list: table [", f'    information: "{information}"', '    default: "0"', f'    values: "{values}"', "  ]",
        "endsection: input"]))
    body, _info = generator.generate("lister", program, set(), set(), "0" * 64, "emboss 6.6.0")  # type: ignore[attr-defined]
    line = next(line for line in body.splitlines() if line.strip().startswith('"table":'))
    return ast.literal_eval(line.strip().rstrip(",").split(": ", 1)[1])[1]["description"]


REMARK = "The table of the sequence itself wins over this one " + "whenever the entry names it, " * 3 + "so look there first"


@pytest.mark.parametrize("entry", [
    {"note": REMARK},
    {"no_effect": REMARK},
    {"note": REMARK, "no_effect": "the program reads it and drops it"},
])
def test_what_a_correction_adds_leaves_the_values_whole(entry: dict[str, object], monkeypatch: pytest.MonkeyPatch) -> None:
    """The values were fitted to the room first and the remark, added after them, was cut mid-word."""
    description = _described({"inputs": {"table": entry}}, monkeypatch)

    assert len(description) <= 300
    assert description.startswith("Codes to show. Values: 0 = Genetic code number 0, ")
    assert description.endswith(str(entry.get("no_effect") or entry["note"]))
    values, remark = description.split(" ...", 1)
    assert re.fullmatch(r"Codes to show\. Values:( \d+ = Genetic code number \d+,)+", values)
    assert remark.startswith((" The table", " Has no effect: "))


def test_a_list_without_room_for_one_value_names_none(monkeypatch: pytest.MonkeyPatch) -> None:
    text = "Codes to show " + "in the report " * 18
    assert _described({}, monkeypatch, information=text.strip()) == text.strip()


@pytest.mark.parametrize("entry", [
    {"inputs": {"table": {"note": "word " * 60}}},
    {"inputs": {"table": {"description": "word " * 61}}},
    {"inputs": {"extra": {"type": "FILE", "description": "word " * 61}}},
    {"description": "word " * 61},
])
def test_a_text_that_does_not_fit_stops_the_generator(entry: dict[str, object], monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit) as refusal:
        _described(entry, monkeypatch)

    assert "where 300 fit" in str(refusal.value)
