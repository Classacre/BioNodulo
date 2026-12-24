"""Tool nodes that write a script, an option file or shell text themselves keep every value as data.

One section per survey row (findings/node-code-routes.md): each puts a table of
hostile values (a single and a double quote, a backslash, a percent sign,
``$(...)``, a backtick, a semicolon, a line break, the end line of the
here-document the node used to write, and the language's own string end) where
a person or a workflow can put a value, and checks that the value reaches the
tool as data or is refused naming the input; and a table of honest values,
which keep working (some, with a space or a quote, did not work before).

How each row is checked: commands run in a real POSIX shell (Git Bash on
Windows) with stand-in programs that record their arguments, and no MARKER
file may appear; generated R scripts are parsed by R where R is installed
(no call to ``system``, the value is one of the script's string constants);
generated Python scripts are compiled and run with a stand-in ``anndata``
module; checks that only a validator can do are validator tables.
"""

from __future__ import annotations

import glob
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.command_node import NodeConfigError, render_command_for_run
from bionodulo.nodes.registry import NodeRegistry

MARKER = "MARKER"

# The acceptance table: every value names MARKER, so anything that runs it leaves a file.
HOSTILE = {
    "a single quote": f"it's {MARKER}",
    "a double quote": f'say "{MARKER}"',
    "a backslash": f"C:\\data\\{MARKER}\\n",
    "a percent sign": f"50% {MARKER} %s %n",
    "a command substitution": f"$(touch {MARKER})",
    "a backtick": f"`touch {MARKER}`",
    "a semicolon": f"x; touch {MARKER}",
    "a line break": f"x\ntouch {MARKER}",
}


def _with_end_line(delimiter: str) -> dict[str, str]:
    """The table plus the end line of the here-document the node used to write."""
    return {**HOSTILE, "the here-document's end line": f"x\n{delimiter}\ntouch {MARKER}\n{delimiter}"}


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _node(registry: NodeRegistry, node_id: str) -> Any:
    node_class = registry.get(node_id)
    assert node_class is not None, node_id
    return node_class


def _posix_shell() -> str | None:
    """A bash that reads POSIX quoting: /bin/bash, or Git for Windows' bash (never the WSL launcher)."""
    if os.name != "nt":
        return shutil.which("bash") or ("/bin/bash" if Path("/bin/bash").exists() else None)
    candidates = [shutil.which("bash")]
    git = shutil.which("git")
    if git:
        root = Path(git).resolve().parents[1]
        candidates += [str(root / "bin" / "bash.exe"), str(root / "usr" / "bin" / "bash.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and "system32" not in candidate.lower() \
                and "windowsapps" not in candidate.lower():
            return candidate
    return None


def _rscript() -> str | None:
    found = shutil.which("Rscript")
    if found or os.name != "nt":
        return found
    installed = sorted(glob.glob("C:/Program Files/R/R-*/bin/Rscript.exe"))
    return installed[-1] if installed else None


BASH = _posix_shell()
RSCRIPT = _rscript()
needs_shell = pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
needs_r = pytest.mark.skipif(RSCRIPT is None, reason="R is not installed on this machine")

# A stand-in program records its arguments (NUL-separated, one record per call) and then runs its body.
_RECORD = 'printf "%s\\0" "$@" >> "$CALLS/$(basename "$0")"; printf "\\036" >> "$CALLS/$(basename "$0")"'


def _shell(
    tmp_path: Path, script: str, programs: dict[str, str] | None = None, **environment: str,
) -> subprocess.CompletedProcess[str]:
    """Run ``script`` in a POSIX shell in ``tmp_path`` with the stand-in ``programs`` first on PATH."""
    assert BASH is not None
    bin_dir = tmp_path / "bin"
    calls = tmp_path / "calls"
    bin_dir.mkdir(exist_ok=True)
    calls.mkdir(exist_ok=True)
    for name, body in (programs or {}).items():
        program = bin_dir / name
        program.write_text(f"#!/bin/sh\n{_RECORD}\n{body}\n", encoding="utf-8", newline="\n")
        program.chmod(0o755)
    env = dict(
        os.environ,
        PATH=str(bin_dir) + os.pathsep + os.environ.get("PATH", ""),
        CALLS=calls.as_posix(),
        MSYS2_ARG_CONV_EXCL="*",
        MSYS2_ENV_CONV_EXCL=";".join(environment),
        LC_ALL="C.UTF-8",
        **environment,
    )
    # From a file: a long script would not fit on a Windows command line.
    script_file = tmp_path / f"script{len(list(tmp_path.glob('script*.sh')))}.sh"
    script_file.write_text(script + "\n", encoding="utf-8", newline="\n")
    return subprocess.run([BASH, script_file.name], cwd=tmp_path, env=env, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=120)


def _calls(tmp_path: Path, name: str) -> list[list[str]]:
    record = tmp_path / "calls" / name
    if not record.exists():
        return []
    raw = record.read_bytes().decode("utf-8", "replace")
    return [[part for part in call.split("\0")[:-1]] for call in raw.split("\x1e")[:-1]]


def _markers(tmp_path: Path) -> list[Path]:
    return [path for path in tmp_path.rglob(f"*{MARKER}*") if path.name == MARKER]


def _prepared_command(node_class: Any, inputs: dict[str, Any], run_dir: Path) -> str | list[str]:
    """What CommandNode.run does before it starts the command: validate, plan, prepare, render."""
    validation = node_class.VALIDATE_INPUTS(inputs)
    assert validation is True, validation
    outputs = node_class.PLAN_OUTPUTS(inputs, run_dir)
    inputs["output"] = inputs["output_dir"] = (run_dir / node_class.NODE_ID).as_posix()
    node_class.PREPARE_EXECUTION(inputs, outputs)
    command, _shown = render_command_for_run(node_class, inputs)
    return command


def _refused(node_class: Any, inputs: dict[str, Any], name: str) -> None:
    """The value of input ``name`` is refused before anything runs, and the refusal names the input."""
    validation = node_class.VALIDATE_INPUTS(inputs)
    if validation is True:
        with pytest.raises(NodeConfigError, match=name):
            node_class.PREPARE_EXECUTION(inputs, [])
            render_command_for_run(node_class, inputs)
    else:
        assert isinstance(validation, str) and name in validation, validation


# --- R scripts: what R itself reads ---------------------------------------------------------

_R_PROBE = """
for (file in commandArgs(trailingOnly = TRUE)) {
  cat("FILE", file, "\\n")
  data <- getParseData(parse(file = file, keep.source = TRUE, encoding = "UTF-8"))
  for (name in unique(data$text[data$token == "SYMBOL_FUNCTION_CALL"])) cat("CALL", name, "\\n")
  for (name in unique(data$text[data$token == "SYMBOL"])) cat("SYMBOL", name, "\\n")
  for (text in data$text[data$token == "STR_CONST"]) {
    value <- eval(parse(text = text, keep.source = FALSE)[[1]])
    cat("STR", paste(as.character(charToRaw(enc2utf8(value))), collapse = ""), "\\n")
  }
}
"""


def _r_read(tmp_path: Path, scripts: list[Path]) -> dict[Path, dict[str, set[str]]]:
    """For each R script: the functions it calls, the names it uses and its string constants, as R parses them."""
    assert RSCRIPT is not None
    probe = tmp_path / "probe.R"
    probe.write_text(_R_PROBE, encoding="utf-8", newline="\n")
    ran = subprocess.run([RSCRIPT, "--vanilla", str(probe), *map(str, scripts)], capture_output=True,
                         encoding="utf-8", errors="replace", timeout=300)
    assert ran.returncode == 0, ran.stderr
    found: dict[Path, dict[str, set[str]]] = {}
    current: dict[str, set[str]] = {}
    for line in ran.stdout.splitlines():
        kind, _, rest = line.partition(" ")
        rest = rest.rstrip(" ")
        if kind == "FILE":
            current = found.setdefault(Path(rest), {"CALL": set(), "SYMBOL": set(), "STR": set()})
        elif kind in ("CALL", "SYMBOL"):
            current[kind].add(rest)
        elif kind == "STR":
            current["STR"].add(bytes.fromhex(rest).decode("utf-8"))
    assert len(found) == len(scripts)
    return found


# --- Row E3 (and E15): ampvis2 R scripts ----------------------------------------------------

# node type: (honest inputs, the inputs that take the table's values as text)
AMPVIS2: dict[str, tuple[dict[str, Any], tuple[str, ...]]] = {
    "ampvis2_alpha_diversity": ({"data": "d.rds", "group_by": "Plant"}, ("data",)),
    "ampvis2_boxplot": (
        {"data": "d.rds", "group_by": "Plant", "tax_show_mode": "explicit", "tax_show": ["Tetrasphaera"]},
        ("data", "tax_show"),
    ),
    "ampvis2_core": ({"data": "d.rds", "group_by": ["Plant"]}, ("data",)),
    "ampvis2_export_fasta": ({"data": "d.rds"}, ("data",)),
    "ampvis2_export_otu": ({"data": "d.rds"}, ("data",)),
    "ampvis2_frequency": ({"data": "d.rds", "group_by": "Plant"}, ("data",)),
    "ampvis2_heatmap": (
        {
            "data": "d.rds", "group_by": "Plant", "facet_by": "Year", "normalise_by_mode": "variable",
            "normalise_by": "Aalborg East", "sort_by_mode": "group", "sort_by": "Aalborg East",
            "color_palette_start": "white", "color_palette_end": "red", "plot_functions_mode": "file",
            "function_data": "midas.tsv", "functions": ["Filamentous"],
        },
        ("data", "normalise_by", "sort_by", "color_palette_start", "function_data", "functions"),
    ),
    "ampvis2_load": (
        {
            "otutable": "otu.rds", "otutable_type": "phyloseq", "metadata": "meta.tsv", "fasta": "seq.fa",
            "tree": "tree.nwk", "otutable_OTUcolname": "OTU", "taxonomy_OTUcolname": "OTU",
        },
        ("otutable", "metadata", "fasta", "tree", "otutable_OTUcolname", "taxonomy_OTUcolname"),
    ),
    "ampvis2_merge_ampvis2": ({"data": ["a.rds", "b.rds"]}, ("data",)),
    "ampvis2_mergereplicates": ({"data": "d.rds", "metadata_list": "m.tsv", "merge_var": "Plant"}, ("data",)),
    "ampvis2_octave": ({"data": "d.rds", "group_by": "Plant"}, ("data",)),
    "ampvis2_ordinate": (
        {"data": "d.rds", "type": "RDA", "constrain": ["Plant", "Temperature"], "sample_color_by": "Plant"},
        ("data",),
    ),
    "ampvis2_otu_network": (
        {"data": "d.rds", "color_by": "Plant", "tax_show_mode": "explicit", "tax_show": ["Tetrasphaera"]},
        ("data", "tax_show"),
    ),
    "ampvis2_rankabundance": ({"data": "d.rds", "metadata_list": "m.tsv", "group_by": "Plant"}, ("data",)),
    "ampvis2_rarecurve": ({"data": "d.rds", "color_by": "Plant", "facet_by": "Year"}, ("data",)),
    "ampvis2_setmetadata": ({"data": "d.rds", "metadata_list": "m.tsv", "numbers": ["Year"]}, ("data", "numbers")),
    "ampvis2_subset_samples": (
        {"data": "d.rds", "metadata_list": "m.tsv", "var": "Plant", "vals": ["Aalborg East"]},
        ("data", "vals"),
    ),
    "ampvis2_subset_taxa": (
        {"data": "d.rds", "select_param": "option_input_file", "taxonomy_list": "t.tsv", "tax_vector": ["Tetrasphaera"]},
        ("data", "tax_vector"),
    ),
    "ampvis2_timeseries": (
        {"data": "d.rds", "time_variable": "Date", "group_by": "Plant", "tax_show_mode": "explicit",
         "tax_show": ["Tetrasphaera"]},
        ("data", "tax_show"),
    ),
    "ampvis2_venn": ({"data": "d.rds", "group_by": "Plant"}, ("data",)),
}

# node type: inputs that name a metadata variable, which ampvis2 may read as R code.
AMPVIS2_NAMES: dict[str, tuple[str, ...]] = {
    "ampvis2_alpha_diversity": ("group_by",),
    "ampvis2_boxplot": ("group_by",),
    "ampvis2_core": ("group_by",),
    "ampvis2_frequency": ("group_by",),
    "ampvis2_heatmap": ("group_by", "facet_by", "scale_by"),
    "ampvis2_mergereplicates": ("merge_var",),
    "ampvis2_octave": ("group_by",),
    "ampvis2_ordinate": (
        "constrain", "sample_color_by", "sample_shape_by", "sample_colorframe", "sample_colorframe_label",
        "sample_label_by", "sample_trajectory", "sample_trajectory_group", "envfit_factor", "envfit_numeric",
    ),
    "ampvis2_otu_network": ("color_by",),
    "ampvis2_rankabundance": ("group_by",),
    "ampvis2_rarecurve": ("color_by", "facet_by"),
    "ampvis2_subset_samples": ("var",),
    "ampvis2_timeseries": ("time_variable", "group_by"),
    "ampvis2_venn": ("group_by",),
}
R_HOSTILE = {
    **_with_end_line("RSCRIPT"),
    "an R string end": f'x"); system("touch {MARKER}"); ("',
    "an R raw string": 'r"(x)"',
    "non-ASCII text": "Ångström µm 😀",
}
NAMES_REFUSED = [*HOSTILE.values(), f"Plant + system('touch {MARKER}')", "`Plant`", "Plant)", "Plant$x",
                 "if", "NULL", "1st", "Sample Type", "Plant,Year"]
NAMES_ACCEPTED = ["Plant", "Sample.Type", "sample_type2", ".group", "Plant "]


def _ampvis2_inputs(node_id: str, value: str | None) -> dict[str, Any]:
    honest, text_inputs = AMPVIS2[node_id]
    inputs = dict(honest)
    if value is not None:
        for name in text_inputs:
            inputs[name] = [value] if isinstance(honest[name], list) else value
    return inputs


@needs_shell
@pytest.mark.parametrize("node_id", sorted(AMPVIS2))
def test_ampvis2_runs_its_script_and_nothing_else(registry: NodeRegistry, tmp_path: Path, node_id: str) -> None:
    node_class = _node(registry, node_id)
    commands = []
    for number, value in enumerate([None, *R_HOSTILE.values()]):
        command = _prepared_command(node_class, _ampvis2_inputs(node_id, value), tmp_path / f"run{number}")
        commands.append(f"( {command} )")

    ran = _shell(tmp_path, "\n".join(commands), {"Rscript": ""})

    assert not _markers(tmp_path), ran.stdout + ran.stderr
    started = [Path(call[-1]) for call in _calls(tmp_path, "Rscript")]
    assert started == [tmp_path / f"run{number}" / node_id / node_class.SCRIPT_NAME
                       for number in range(len(R_HOSTILE) + 1)]
    assert all(script.is_file() for script in started)


@needs_r
@pytest.mark.parametrize("node_id", sorted(AMPVIS2))
def test_ampvis2_script_holds_each_value_as_an_r_string(registry: NodeRegistry, tmp_path: Path, node_id: str) -> None:
    node_class = _node(registry, node_id)
    scripts = {}
    for case, value in {"honest": None, **R_HOSTILE}.items():
        run_dir = tmp_path / f"run{len(scripts)}"
        _prepared_command(node_class, _ampvis2_inputs(node_id, value), run_dir)
        scripts[case] = run_dir / node_id / node_class.SCRIPT_NAME

    parsed = _r_read(tmp_path, list(scripts.values()))

    for case, script in scripts.items():
        read = parsed[script]
        assert "system" not in read["CALL"] and MARKER not in " ".join(read["CALL"] | read["SYMBOL"]), case
        if case != "honest":
            assert R_HOSTILE[case] in read["STR"], case


@pytest.mark.parametrize(("node_id", "name"), [(node, name) for node, names in sorted(AMPVIS2_NAMES.items())
                                               for name in names])
def test_ampvis2_metadata_variable_names_are_r_names(registry: NodeRegistry, node_id: str, name: str) -> None:
    node_class = _node(registry, node_id)
    listed = name in ("constrain",) or (node_id == "ampvis2_core" and name == "group_by")

    for value in NAMES_REFUSED:
        inputs = {**_ampvis2_inputs(node_id, None), name: [value] if listed else value}
        validation = node_class.VALIDATE_INPUTS(inputs)
        assert isinstance(validation, str) and validation.startswith(f"Input '{name}'"), (value, validation)
        with pytest.raises(NodeConfigError, match=f"Input '{name}'"):
            node_class.build_script(inputs)

    for value in NAMES_ACCEPTED:
        inputs = {**_ampvis2_inputs(node_id, None), name: [value] if listed else value}
        assert node_class.VALIDATE_INPUTS(inputs) is True, value
        assert value.strip() in node_class.build_script(inputs)


def test_ampvis2_subset_samples_writes_the_variable_as_a_name_and_the_values_as_strings(registry: NodeRegistry) -> None:
    script = _node(registry, "ampvis2_subset_samples").build_script(
        {"data": "d.rds", "var": "Plant", "vals": ['Aalborg "East"', "it's"], "invert": True, "output": "/w/o"}
    )

    assert '    ! Plant %in% c("Aalborg \\"East\\"", "it\'s"),' in script


def test_ampvis2_ordinate_constrain_terms_are_names_not_formula_code(registry: NodeRegistry) -> None:
    node_class = _node(registry, "ampvis2_ordinate")
    inputs = {"data": "d.rds", "type": "CCA", "constrain": ["Plant", "log(Temperature)"]}

    assert node_class.VALIDATE_INPUTS(inputs).startswith("Input 'constrain'")
    assert 'constrain = c("Plant", "Temperature"),' in node_class.build_script(
        {**inputs, "constrain": ["Plant", "Temperature"], "output": "/w/o"}
    )
    # A constrain list matters only for the constrained methods: PCA ignores it.
    assert node_class.VALIDATE_INPUTS({**inputs, "type": "PCA"}) is True


def test_ampvis2_setmetadata_takes_any_column_name_as_a_string_index(registry: NodeRegistry) -> None:
    node_class = _node(registry, "ampvis2_setmetadata")
    inputs = {"data": "d.rds", "metadata_list": "m.tsv", "numbers": ["Sample Type"], "dates": [f'x"]] <- system("{MARKER}")'],
              "output": "/w/o"}

    assert node_class.VALIDATE_INPUTS(inputs) is True
    script = node_class.build_script(inputs)
    assert 'data$metadata[["Sample Type"]] <- as.numeric(data$metadata[["Sample Type"]])' in script
    assert 'data$metadata[["x\\"]] <- system(\\"MARKER\\")"]] <- as_date(' in script


@pytest.mark.parametrize("value", ["nan", "inf", "1_000", "5\n", "1e400", "5); system('x'", True])
def test_ampvis2_numbers_are_written_as_numbers_or_refused(registry: NodeRegistry, value: Any) -> None:
    node_class = _node(registry, "ampvis2_boxplot")
    inputs = {"data": "d.rds", "point_size": value, "plot_width": value, "output": "/w/o"}

    assert node_class.VALIDATE_INPUTS(inputs) == "point_size must be a number"
    assert node_class.VALIDATE_INPUTS({**inputs, "point_size": 1}) == "plot_width must be a number"
    with pytest.raises(NodeConfigError, match="Input 'point_size' must be a number"):
        node_class.build_script(inputs)


def test_ampvis2_honest_numbers_keep_their_form(registry: NodeRegistry) -> None:
    script = _node(registry, "ampvis2_ordinate").build_script(
        {"data": "d.rds", "filter_species": "0.50", "opacity": 1, "envfit_signif_level": 1e-05,
         "plot_width": 12.5, "plot_height": " 8 ", "output": "/w/o"}
    )

    assert "    filter_species = 0.5," in script
    assert "    opacity = 1," in script
    assert "    envfit_signif_level = 1e-05," in script
    assert "    width = 12.5" in script and "    height = 8" in script


def test_ampvis2_honest_paths_with_spaces_and_quotes_reach_r_intact(registry: NodeRegistry) -> None:
    script = _node(registry, "ampvis2_export_fasta").build_script(
        {"data": "/data/it's \"my\" run/d.rds", "output": "C:\\Users\\O'Brien\\run\\step"}
    )

    assert 'data <- readRDS("/data/it\'s \\"my\\" run/d.rds")' in script
    assert 'filename = "C:\\\\Users\\\\O\'Brien\\\\run\\\\step/output.fasta"' in script


# --- Row E8: amplican's R script ------------------------------------------------------------


def _amplican_inputs(tmp_path: Path, config: str) -> dict[str, Any]:
    reads = tmp_path / "reads"
    reads.mkdir(exist_ok=True)
    (reads / "R1.fastq").write_text("@r\nA\n+\nI\n", encoding="utf-8", newline="\n")
    return {"config_file": config, "fastq_files": [(reads / "R1.fastq").as_posix()]}


@needs_shell
def test_amplican_runs_its_script_and_nothing_else(registry: NodeRegistry, tmp_path: Path) -> None:
    node_class = _node(registry, "amplican")
    commands = []
    for number, value in enumerate(["config.csv", *R_HOSTILE.values()]):
        command = _prepared_command(node_class, _amplican_inputs(tmp_path, value), tmp_path / f"run{number}")
        commands.append(f"( {command} )")

    ran = _shell(tmp_path, "\n".join(commands), {"Rscript": ""})

    assert not _markers(tmp_path), ran.stdout + ran.stderr
    started = [Path(call[-1]) for call in _calls(tmp_path, "Rscript")]
    assert started == [tmp_path / f"run{number}" / "amplican" / "amplican_script.R"
                       for number in range(len(R_HOSTILE) + 1)]


@needs_r
def test_amplican_script_holds_the_configuration_path_as_an_r_string(registry: NodeRegistry, tmp_path: Path) -> None:
    node_class = _node(registry, "amplican")
    scripts = {}
    for case, value in {"honest": "/data/my config.csv", **R_HOSTILE}.items():
        run_dir = tmp_path / f"run{len(scripts)}"
        _prepared_command(node_class, _amplican_inputs(tmp_path, value), run_dir)
        scripts[value] = run_dir / "amplican" / "amplican_script.R"

    parsed = _r_read(tmp_path, list(scripts.values()))

    for value, script in scripts.items():
        assert "system" not in parsed[script]["CALL"]
        assert value in parsed[script]["STR"]
        # A plain path is an R string now; before, it was written bare (an R syntax error).
        assert f"{(script.parent / 'fastq_folder').as_posix()}" in parsed[script]["STR"]


# --- Row E4: anndata_manipulate's Python script ---------------------------------------------

_STUB_ANNDATA = '''
"""A stand-in for anndata: just enough for the node's flag_genes, copy and split scripts."""
import os


class _Hits:
    def sum(self):
        return 0


class _Text:
    def startswith(self, prefix):
        return _Hits()


class _Column:
    str = _Text()

    def unique(self):
        return ["value"]

    def __eq__(self, other):
        return True


class _Frame(dict):
    def __getitem__(self, key):
        return _Column()

    def __contains__(self, key):
        return False


class AnnData:
    def __init__(self):
        self.var = _Frame()
        self.obs = _Frame()
        self.layers = _Frame()
        self.uns = _Frame()
        self.obsm = _Frame()
        self.var_names = _Column()

    def to_memory(self):
        return self

    def __getitem__(self, mask):
        return self

    def copy(self):
        return self

    def write(self, path, compression=None):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("h5ad")


def read_h5ad(path, backed=None):
    return AnnData()
'''

PY_HOSTILE = {
    **_with_end_line("PY"),
    "a Python string end": f'x"); open("{MARKER}", "w"); ("',
    "a Python single-quoted string end": f"x'); open('{MARKER}', 'w'); ('",
    "an f-string field": f"{{open('{MARKER}', 'w')}}",
    "a path out of the folder": "../../escaped",
}


def _anndata_cases(value: str) -> dict[str, dict[str, Any]]:
    return {
        "flag_genes": {"input": "in.h5ad", "function": "flag_genes",
                       "gene_flags": [{"startswith": value, "col_in": value, "col_out": value}]},
        "copy_layers": {"input": "in.h5ad", "function": "copy_layers", "source_adata": value,
                        "keys": [{"source_key": value, "target_key": value}]},
        "split_on_obs": {"input": value, "function": "split_on_obs", "key": value},
    }


@needs_shell
@pytest.mark.parametrize("case", sorted(PY_HOSTILE))
def test_anndata_manipulate_runs_with_values_as_data(registry: NodeRegistry, tmp_path: Path, case: str) -> None:
    node_class = _node(registry, "anndata_manipulate")
    value = PY_HOSTILE[case]
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    (stubs / "anndata.py").write_text(_STUB_ANNDATA, encoding="utf-8", newline="\n")
    python = Path(sys.executable).as_posix()

    for function, inputs in _anndata_cases(value).items():
        run_dir = tmp_path / function
        command = _prepared_command(node_class, inputs, run_dir)
        (script_file,) = (run_dir / "anndata_manipulate").glob(".anndata_manipulate-*/anndata_manipulate.py")
        script = script_file.read_text(encoding="utf-8")
        ran = _shell(tmp_path, str(command), {"python": f'exec "{python}" "$@"'}, PYTHONPATH=str(stubs))

        assert ran.returncode == 0, (function, ran.stderr)
        assert not _markers(tmp_path), function
        # The folder made for the script is gone once the command has ended.
        assert not script_file.parent.exists()
        assert value not in script
        compile(script, "anndata_manipulate.py", "exec")
        if function != "split_on_obs":
            # The value is printed as the text it is, from the values file.
            assert value in ran.stdout, function
    written = [path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*.h5ad")]
    split = [path for path in written if path.startswith("split_on_obs/")]
    assert split and all(path.startswith("split_on_obs/anndata_manipulate/output_split/") for path in split), written


def test_anndata_manipulate_split_names_keep_honest_keys(registry: NodeRegistry) -> None:
    node_class = _node(registry, "anndata_manipulate")

    for key, stem in [("cell_type", "cell_type"), ("leiden_res0.5", "leiden_res0.5"), ("louvain-2", "louvain-2"),
                      ("cell type/2", "cell_type_2"), ("..", "..")]:
        assert node_class.build_params({"input": "a.h5ad", "function": "split_on_obs", "key": key}) == {
            "input": "a.h5ad", "key": key, "file_stem": stem,
        }


@pytest.mark.parametrize("function", ["concatenate", "var_names_make_unique", "rename_categories", "remove_keys",
                                      "rename_obs", "rename_var", "add_annotation", "copy_obs", "copy_uns",
                                      "copy_embed", "copy_X"])
def test_anndata_manipulate_other_functions_keep_values_out_of_the_code(registry: NodeRegistry, function: str) -> None:
    node_class = _node(registry, "anndata_manipulate")
    value = PY_HOSTILE["a Python string end"]
    inputs = {
        "input": value, "function": function, "other_adatas": [value], "batch_key": value, "key": value,
        "categories": value, "new_key": "yes", "key_name": value, "obs_keys": value, "var_keys": value,
        f"from_{function[-3:]}": value, f"to_{function[-3:]}": value, "new_annot": value, "source_adata": value,
        "keys": [{"source_key": value}], "target_key": value,
    }

    assert node_class.VALIDATE_INPUTS(inputs) is True
    script = node_class.build_script(inputs)
    compile(script, "anndata_manipulate.py", "exec")
    assert value not in script and MARKER not in script
    assert value in json.dumps(node_class.build_params(inputs), ensure_ascii=False).replace('\\"', '"')


# --- Row E14: amrfinderplus's version columns -----------------------------------------------


@needs_shell
@pytest.mark.parametrize("case", sorted({**PY_HOSTILE, "honest": "V4.2-2026-05-15.1"}))
def test_amrfinderplus_version_columns_take_the_database_name_as_data(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    node_class = _node(registry, "amrfinderplus")
    name = {**PY_HOSTILE, "honest": "V4.2-2026-05-15.1"}[case]
    database = tmp_path / "database"
    database.mkdir()
    inputs = {"database": database.as_posix(), "input_select": "nucleotide", "nucleotide_input": "in.fna",
              "add_version_columns": True, "database_name": name}
    command = _prepared_command(node_class, inputs, tmp_path / "run")
    python = Path(sys.executable).as_posix()
    amrfinder = (
        'while [ $# -gt 0 ]; do if [ "$1" = "--output" ]; then '
        "printf 'Name\\tGene\\nsample\\tblaZ\\n' > \"$2\"; fi; shift; done"
    )

    ran = _shell(tmp_path, str(command), {"amrfinder": amrfinder, "python": f'exec "{python}" "$@"'})

    assert ran.returncode == 0, ran.stderr
    assert not _markers(tmp_path)
    report = (tmp_path / "run" / "amrfinderplus" / "amrfinderplus_report.tsv").read_text(encoding="utf-8")
    assert report == f"Name\tGene\tDatabase version\tTool version\nsample\tblaZ\t{name}\t4.2.7\n"
    assert name not in node_class.VERSION_COLUMNS_SCRIPT


# --- Row E6: bcftools_annotate's inline header lines ----------------------------------------

_BCFTOOLS = 'case "$1" in annotate) for a; do if [ "$prev" = "--header-lines" ]; then cat "$a" > "$CALLS/header"; fi; prev=$a; done;; esac'


@needs_shell
@pytest.mark.parametrize("case", sorted(_with_end_line("EOF")))
def test_bcftools_annotate_header_lines_are_refused_unless_every_line_is_a_meta_line(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    node_class = _node(registry, "bcftools_annotate")
    value = _with_end_line("EOF")[case]
    plain = {"input_file": "calls.vcf.gz", "annotation_format": "none", "remove": "INFO/X"}

    if "\n" in value or not value.startswith("##"):
        _refused(node_class, {**plain, "header_lines": value}, "header_lines")
    # As one meta line every value is data: written by Python, never read by a shell.
    header = f"##INFO=<ID=X,Number=1,Type=String,Description=\"{value.replace(chr(10), ' ')}\">"
    command = _prepared_command(node_class, {**plain, "header_lines": header}, tmp_path / "run")
    ran = _shell(tmp_path, str(command), {"bcftools": _BCFTOOLS})

    assert ran.returncode == 0, ran.stderr
    assert not _markers(tmp_path)
    assert (tmp_path / "calls" / "header").read_text(encoding="utf-8") == header + "\n"


def test_bcftools_annotate_takes_several_meta_lines(registry: NodeRegistry, tmp_path: Path) -> None:
    node_class = _node(registry, "bcftools_annotate")
    lines = ['##INFO=<ID=A,Number=1,Type=Integer,Description="it\'s $A">', '##FILTER=<ID=q10,Description="Q<10">']
    inputs = {"input_file": "calls.vcf.gz", "header_lines": "\r\n".join(lines) + "\n\n", "output": tmp_path.as_posix()}

    assert node_class.VALIDATE_INPUTS(inputs) is True
    node_class.PREPARE_EXECUTION(inputs, [])
    assert (tmp_path / "annotation.hdr").read_text(encoding="utf-8") == "".join(f"{line}\n" for line in lines)


def test_bcftools_annotate_reads_header_text_with_a_dot_as_text_and_a_path_as_a_file(registry: NodeRegistry) -> None:
    node_class = _node(registry, "bcftools_annotate")
    dotted = '##INFO=<ID=AF,Number=A,Type=Float,Description="Allele frequency (0.5 = half)">'

    text_command = node_class.render_command({"input_file": "c.vcf.gz", "header_lines": dotted, "output": "/w/o"})
    file_command = node_class.render_command({"input_file": "c.vcf.gz", "header_lines": "/data/extra.hdr",
                                              "output": "/w/o"})

    # Before, a dot in a description made the whole text a file name for bcftools to open.
    assert text_command[text_command.index("--header-lines") + 1] == "/w/o/annotation.hdr"
    assert file_command[file_command.index("--header-lines") + 1] == "/data/extra.hdr"


# --- Row E7: allegro's option file -----------------------------------------------------------

ALLEGRO_WORD_INPUTS = ("inp_ped", "inp_dat", "inp_map", "stepfile")


def _allegro_inputs(**overrides: Any) -> dict[str, Any]:
    return {"inp_ped": "/data/ped.pre", "inp_dat": "/data/data.dat", "analysis_mode": "linkage",
            "linkage_type": "classical", "custom_freqs": True, "par_freq": 0.01, "par_pen": "0.01/0.9/0.9",
            "steps_type": "STEPFILE", "stepfile": "/data/steps.txt", "sim_dloc": 12.5,
            **overrides}


@pytest.mark.parametrize("name", ["inp_ped", "inp_dat", "inp_map", "stepfile", "par_pen", "par_het", "xlinked",
                                  "sim_dloc", "steps", "par_freq"])
@pytest.mark.parametrize("case", sorted(_with_end_line("EOF")))
def test_allegro_refuses_what_its_option_file_cannot_hold(registry: NodeRegistry, case: str, name: str) -> None:
    node_class = _node(registry, "allegro")
    value = _with_end_line("EOF")[case]

    validation = node_class.VALIDATE_INPUTS(_allegro_inputs(**{name: value}))

    if name in ALLEGRO_WORD_INPUTS and not any(character.isspace() for character in value):
        # One word: a path the option file holds as it is (the next test runs it).
        assert validation is True
    else:
        assert isinstance(validation, str) and name in validation, validation


@needs_shell
@pytest.mark.parametrize("case", sorted(_with_end_line("EOF")))
def test_allegro_writes_paths_as_one_word_and_runs_only_allegro(registry: NodeRegistry, tmp_path: Path, case: str) -> None:
    node_class = _node(registry, "allegro")
    value = _with_end_line("EOF")[case]
    path = f"/data/{value.split()[-1]}"
    inputs = _allegro_inputs(inp_ped=path, inp_dat=path, inp_map=path, stepfile=path)

    command = _prepared_command(node_class, inputs, tmp_path / "run")
    ran = _shell(tmp_path, str(command), {"allegro": 'cat "$1" > "$CALLS/conf"'})

    assert ran.returncode == 0, ran.stderr
    assert not _markers(tmp_path)
    conf = (tmp_path / "calls" / "conf").read_text(encoding="utf-8").splitlines()
    out = (tmp_path / "run" / "allegro").as_posix()
    assert conf == [
        f"PREFILE {path}", f"DATFILE {path}", f"MAPFILE {path}", "",
        f"MODEL mpt par  freq:0.01 pen:0.01/0.9/0.9 het {out}/combined_scores.txt {out}/linkage.fparam",
        f"STEPFILE {path}", "ENTROPY off", "NPLEXACTP off",
        "MAXMEMORY 102400", "UNIT recombination", "UNINFORMATIVE",
    ]


def test_allegro_accepts_its_honest_values(registry: NodeRegistry) -> None:
    node_class = _node(registry, "allegro")

    x_linked = {"xlinked": "X", "par_pen": "0.01/0.9/0.9/0.01/0.9"}
    for overrides in [{}, x_linked, {"par_het": 0.5}, {"par_het": ""},
                      {"sim_dloc": ""}, {"inp_map": ""}, {"steps_type": "STEPS", "steps": "3"}]:
        assert node_class.VALIDATE_INPUTS(_allegro_inputs(**overrides)) is True, overrides
    config = node_class.build_config({**_allegro_inputs(**x_linked, par_het=0.5), "output": "/w/allegro"})
    assert (
        "MODEL mpt par X freq:0.01 pen:0.01/0.9/0.9/0.01/0.9 het "
        "/w/allegro/combined_scores.txt /w/allegro/linkage.fparam\n"
    ) in config


# --- Rows E12 and E13: metaphlan_build_index and krona_build_taxonomy -----------------------

INDEX = "mpa_vJan21_TOY_CHOCOPhlAnSGB_202103"


def _folder(tmp_path: Path, name: str) -> Path | None:
    """A folder named ``name`` under ``tmp_path``, or None where the file system cannot hold that name."""
    folder = tmp_path / "data" / name
    try:
        folder.mkdir(parents=True)
    except (OSError, ValueError):
        return None
    return folder if folder.is_dir() and folder.name == name else None


@needs_shell
@pytest.mark.parametrize("case", sorted({**HOSTILE, "honest": "TOY db"}))
def test_metaphlan_build_index_copies_the_folder_it_is_given_and_runs_only_bowtie2(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    node_class = _node(registry, "metaphlan_build_index")
    value = {**HOSTILE, "honest": "TOY db"}[case]
    source = _folder(tmp_path, value)
    if source is not None:
        (source / f"{INDEX}_SGB.fna").write_text(">m\nACGT\n", encoding="utf-8", newline="\n")
    database = source.as_posix() if source is not None else f"{(tmp_path / 'data').as_posix()}/{value}"

    command = _prepared_command(node_class, {"database": database, "index": INDEX, "threads": 2}, tmp_path / "run")
    ran = _shell(tmp_path, str(command), {"bunzip2": "", "bowtie2-build": ""})

    assert not _markers(tmp_path), ran.stdout + ran.stderr
    if source is not None:
        assert ran.returncode == 0, ran.stderr
        assert _calls(tmp_path, "bowtie2-build") == [["--large-index", "--threads", "2", f"{INDEX}_SGB.fna", INDEX]]
        assert (tmp_path / "run" / "metaphlan_build_index" / "database" / f"{INDEX}_SGB.fna").is_file()
    else:
        assert _calls(tmp_path, "bowtie2-build") == []


@pytest.mark.parametrize("index", [*HOSTILE.values(), "../mpa", "-x", ".hidden", "mpa/v1", ""])
def test_metaphlan_build_index_refuses_an_index_that_is_not_a_name(registry: NodeRegistry, index: str) -> None:
    validation = _node(registry, "metaphlan_build_index").VALIDATE_INPUTS({"database": "/data/mpa", "index": index})

    assert isinstance(validation, str) and "index" in validation


def test_metaphlan_build_index_keeps_honest_index_names(registry: NodeRegistry) -> None:
    node_class = _node(registry, "metaphlan_build_index")

    for index in [INDEX, "mpa_vOct22_CHOCOPhlAnSGB_202212", "mpa-v31.custom", "1db"]:
        assert node_class.VALIDATE_INPUTS({"database": "/data/mpa", "index": index}) is True, index


@needs_shell
@pytest.mark.parametrize("case", sorted({**HOSTILE, "honest": "NCBI taxdump"}))
def test_krona_build_taxonomy_copies_the_taxdump_and_runs_only_the_extractor(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    node_class = _node(registry, "krona_build_taxonomy")
    value = {**HOSTILE, "honest": "NCBI taxdump"}[case]
    source = _folder(tmp_path, value)
    if source is not None:
        (source / "names.dmp").write_text("1\t|\troot\n", encoding="utf-8", newline="\n")
    taxdump = source.as_posix() if source is not None else f"{(tmp_path / 'data').as_posix()}/{value}"

    command = _prepared_command(node_class, {"taxdump": taxdump}, tmp_path / "run")
    ran = _shell(tmp_path, str(command), {"ktImportTaxonomy": "", "perl": "", "tar": ""})

    assert not _markers(tmp_path), ran.stdout + ran.stderr
    if source is not None:
        taxonomy = tmp_path / "run" / "krona_build_taxonomy" / "taxonomy"
        assert ran.returncode == 0, ran.stderr
        assert [Path(call[-1]) for call in _calls(tmp_path, "perl")] == [taxonomy]
        assert (taxonomy / "names.dmp").is_file()


# --- Row E16: lofreq's option-word inputs ---------------------------------------------------

LOFREQ_CHOICES = {
    "lofreq_call": {"variant_types": ["", "--call-indels", "--call-indels --only-indels"],
                    "alnquals_to_use": ["", "-A", "-B", "-A -B"], "extended_baq": ["", "-e"]},
    "lofreq_alnqual": {"alnquals_to_use": ["", "-A", "-B"]},
}
LOFREQ_REFUSED = ["--call-indels --out /tmp/elsewhere", "-A -B -C", "--bogus", "-e ; touch MARKER", "-A\n-B",
                  " -A", "None"]


@pytest.mark.parametrize(("node_id", "name"), [(node, name) for node, names in LOFREQ_CHOICES.items()
                                               for name in names])
def test_lofreq_option_words_are_one_of_the_declared_choices(registry: NodeRegistry, node_id: str, name: str) -> None:
    node_class = _node(registry, node_id)
    base = {"reads": "in.bam", "reference": "ref.fa", "threads": 1}
    if node_id == "lofreq_call":
        base["variant_types"] = ""

    for value in LOFREQ_REFUSED:
        validation = node_class.VALIDATE_INPUTS({**base, name: value})
        assert isinstance(validation, str) and validation.startswith(f"Input '{name}'"), value
    for value in LOFREQ_CHOICES[node_id][name]:
        assert node_class.VALIDATE_INPUTS({**base, name: value}) is True, value
        command = node_class.render_command({**base, name: value, "output": "/w/o"})
        if value and not (node_id == "lofreq_alnqual" and value == "-A"):
            assert value.split() == [word for word in command if word in value.split()][: len(value.split())]
    if name != "variant_types":
        # An optional choice left unset is no option (it used to become the word "None").
        assert node_class.VALIDATE_INPUTS({**base, name: None}) is True
        assert "None" not in node_class.render_command({**base, name: None, "output": "/w/o"})


# --- Row E10: Shovill and Snippy options a wrapper pastes into its own shell ----------------

SHOVILL = {"R1": "/data/r1.fq.gz", "R2": "/data/r2.fq.gz"}
SNIPPY = {"ref_file": "/data/ref.fa", "fastq_input1": "/data/r1.fq.gz", "fastq_input2": "/data/r2.fq.gz"}
PASTED = {
    ("shovill", "opts"): (["--careful", "--untrusted-contigs /data/contigs.fa", "-k 21,33,55", "--cov-cutoff=auto"],
                          [*HOSTILE.values(), "--careful > /tmp/x", "--careful | tee x", "a*b", "~/x", "a{b,c}", "x\ty"]),
    ("shovill", "kmers"): (["31,51,71", "21", " 31,51 "], [*HOSTILE.values(), "31, 51", "31;51", "k31", "31,51\n"]),
    ("snippy", "bwaopt"): (["-k 19 -T 30", "-M -Y", "-B 4 -O 6,6"], [*HOSTILE.values(), "-R '@RG'", "-k 19; id"]),
    ("snippy", "rgid"): (["sample_1", "HWI-ST1234:8:1101", "lane1.1"],
                         [*HOSTILE.values(), "sample 1", "-x", "a'b", "a\tb"]),
}


@pytest.mark.parametrize(("node_id", "name"), sorted(PASTED))
def test_options_a_wrapper_pastes_into_its_shell_hold_no_shell_syntax(registry: NodeRegistry, node_id: str, name: str) -> None:
    node_class = _node(registry, node_id)
    base = SHOVILL if node_id == "shovill" else SNIPPY
    accepted, refused = PASTED[(node_id, name)]

    for value in refused:
        validation = node_class.VALIDATE_INPUTS({**base, name: value})
        assert isinstance(validation, str) and validation.startswith(f"Input '{name}'"), value
    for value in accepted:
        assert node_class.VALIDATE_INPUTS({**base, name: value}) is True, value


@needs_shell
@pytest.mark.parametrize(("node_id", "name"), sorted(PASTED))
def test_accepted_options_stay_plain_words_in_the_wrapper_s_shell(
    registry: NodeRegistry, tmp_path: Path, node_id: str, name: str,
) -> None:
    accepted, _refused_values = PASTED[(node_id, name)]

    for value in accepted:
        # As Shovill's and Snippy's Perl paste them: unquoted into a command line.
        ran = _shell(tmp_path, f"printf '<%s>' {value}")

        assert ran.stdout == "".join(f"<{word}>" for word in value.split()), value
    assert not _markers(tmp_path)


# --- Row E9: vcfanno's lua operations -------------------------------------------------------

LUA_REFUSED = [
    "lua:os.execute('touch MARKER')",
    "lua:io.open('/etc/passwd'):read('*a')",
    "lua:require('os').execute('x')",
    "lua:loadstring('return 1')()",
    "lua:load(function() return nil end)",
    "lua:dofile('/tmp/x.lua')",
    "lua:_G['o' .. 's'].execute('x')",
    "lua:getfenv(1)['os']",
    "lua:setmetatable({}, {})",
    "lua:rawget(_G, 'os')",
    "lua:debug.getregistry()",
    "lua:package.loaded.os",
    "LUA:os.exit()",
    "lua:'unterminated os.execute('x')",
    "lua:x --[[ unterminated comment os.execute('x')",
    "lua:[==[ unterminated long string ]=] os.execute('x')",
    # Lua 5.1 and gopher-lua end a short comment at a carriage return too, alone or before a line feed.
    "lua:--\ros.execute('touch MARKER')",
    "lua:x -- a note\ros.execute('touch MARKER')",
    "lua:--\r\nos.execute('touch MARKER')",
    "lua:'a carriage return\r ends this string' .. os.execute('x')",
    # gopher-lua ends a number before a name: 0x1 os, 1e1 io, .5e1 os (review 2).
    "lua:(function() local a=0x1os.execute('touch MARKER') end)()",
    "lua:(function() local a=1e1io.open('/tmp/M','w') end)()",
    "lua:(function() local a=.5e1os.execute('x') end)()",
    # Characters gopher-lua treats as white space or as an error, that the subset does not name.
    "lua:x\f+os.execute('x')",
    "lua:x\v+os.execute('x')",
    "lua:x\u00a0+os.execute('x')",
    "lua:\ufeffos.execute('x')",
    "lua:x\x00os.execute('x')",
    # A refused name with a letter that only looks like ASCII (Cyrillic o, Greek omicron, fullwidth o).
    "lua:\u043es.execute('x')",
    "lua:\u03bfs.execute('x')",
    "lua:\uff4fs.execute('x')",
    "lua:x::os.execute('x')",
    "lua:(function(...) return ... end)(os)",
    "lua:'it\\'s' .. os.execute('x')",
    "lua:\"say 'hi'\"os.execute('x')",
]
# Honest forms the subset refuses: the node's message says what to write instead.
LUA_HONEST_REFUSED = {
    "lua:x -- a comment naming os.execute\n+ 1": "a comment (--); write a note as a # line in the TOML file instead",
    "lua:x -- a comment naming os.execute\r+ 1": "a carriage return",
    "lua:'os.execute is just text' .. [[io]] .. \"_G\"": "a long bracket ([[ or [=); write text in '...' or \"...\"",
    "lua:'it\\'s'": "a backslash; strings may not hold escapes (put a quote of one kind inside quotes of the other)",
    "lua:'a\\tb'": "a backslash",
    "lua:255 + 0xff": "the hexadecimal number 0xff; write the number in decimal",
    "lua:af < .5": "a number that starts with a dot; write 0.5 rather than .5",
    "lua:1.": "the number 1 directly followed by '.'",
}
# What the subset says it found, for characters gopher-lua would read as white space or refuse.
LUA_OUTSIDE_SUBSET = {
    "lua:x\f+ 1": "the control character U+000C",
    "lua:x\v+ 1": "the control character U+000B",
    "lua:x\u00a0+ 1": "the character U+00A0, which is not ASCII",
    "lua:\ufeffx": "the character U+FEFF, which is not ASCII",
    "lua:\u043es": "the character U+043E, which is not ASCII",
    "lua:x ! 1": "'!', which is not part of the accepted Lua",
    "lua:x ~ 1": "'~', which is not part of the accepted Lua",
    "lua:'a": "a string that does not end on its line",
    "lua:'a\nb'": "a string that does not end on its line",
}
LUA_ACCEPTED = [
    "self",
    "mean",
    "lua:sum(vals)",
    "lua:ref .. '/' .. alt[1]",
    "lua:AC / AN",
    "lua:math.max(AC, 1) / string.len(ref)",
    "lua:string.format('%.3f', vals[1])",
    "lua:'os.execute is just text' .. 'io' .. \"_G\"",
    "lua:function mean(t) local sum = 0; for i=1,#t do sum = sum + t[i] end return sum / #t end",
    "lua:af < 1e-4",
    "lua:af >= 1E+3 and af <= 2.5e2",
    "lua:AC * -1.5 + -2",
    "lua:vals[idx[1]] + t[1][2]",
    "lua:alt[1]:sub(1, 1) ~= ref and 1 or 0",
    "lua:\"it's\" .. 'say \"hi\"'",
    "lua:{1, 2; x = 3}",
    "lua:(function(...) return select('#', ...) end)(1, 2)",
    "lua:ref..'/'..1",
    "lua:\n\tfunction(t)\n\t\treturn #t\n\tend",
    "lua:0.5 * 007",
]


def _vcfanno_inputs(tmp_path: Path, op: str, *, section: str) -> dict[str, Any]:
    config = tmp_path / "vcfanno.toml"
    if section == "annotation":
        body = f'[[annotation]]\nfile="genes.vcf.gz"\nfields=["GENE"]\nops=[{json.dumps(op)}]\n'
    else:
        body = ('[[annotation]]\nfile="genes.vcf.gz"\nfields=["AC"]\nops=["self"]\n'
                f'[[postannotation]]\nfields=["AC"]\nop={json.dumps(op)}\nname="X"\ntype="Float"\n')
    tomllib.loads(body)
    config.write_text(body, encoding="utf-8", newline="\n")
    return {"vcf": "in.vcf.gz", "mode": "vcfanno", "vcfanno_config": str(config),
            "annotation_files": ["genes.vcf.gz"], "annotation_indexes": ["genes.vcf.gz.tbi"]}


@pytest.mark.parametrize("section", ["annotation", "postannotation"])
@pytest.mark.parametrize("op", LUA_REFUSED)
def test_vcfanno_lua_that_reaches_outside_the_annotation_is_refused(
    registry: NodeRegistry, tmp_path: Path, op: str, section: str,
) -> None:
    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(_vcfanno_inputs(tmp_path, op, section=section))

    assert isinstance(validation, str) and validation.startswith(f"vcfanno_config [[{section}]] "), validation


_LUA_REFUSED_NAME_LIST = [
    "os", "io", "debug", "package", "require", "module", "load", "loadstring", "loadfile", "dofile",
    "getfenv", "setfenv", "getmetatable", "setmetatable", "rawget", "rawset", "rawequal", "newproxy", "_G",
]
# What a refused name may stand directly after: each kind of number, each closing bracket and
# quote, each comment and each long bracket.
_LUA_BEFORE_NAME = [
    "1", "1.5", "1e1", "0x1", ".5", "1.",
    "(1)", "t[1]", "{}",
    "'a'", '"a"',
    "--c\n", "--c\r", "--[[c]]", "--[==[c]==]",
    "[[s]]", "[==[s]==]", "[=[s]=]",
]
LUA_TOUCHING = [f"lua:(function() local a={before}{name} end)()"
                for name in _LUA_REFUSED_NAME_LIST for before in _LUA_BEFORE_NAME]


def test_the_touching_table_names_every_refused_name() -> None:
    from bionodulo.nodes.builtin.annotation_family.annotate_vcf import _LUA_REFUSED_NAMES

    assert set(_LUA_REFUSED_NAME_LIST) == _LUA_REFUSED_NAMES


@pytest.mark.parametrize("section", ["annotation", "postannotation"])
@pytest.mark.parametrize("op", LUA_TOUCHING)
def test_vcfanno_refused_name_touching_any_token_is_refused(
    registry: NodeRegistry, tmp_path: Path, op: str, section: str,
) -> None:
    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(_vcfanno_inputs(tmp_path, op, section=section))

    assert isinstance(validation, str) and validation.startswith(f"vcfanno_config [[{section}]] "), validation
    assert "the lua expression holds " in validation or "the lua expression may not use " in validation


LUA_SUBSET_FOUND = {**LUA_HONEST_REFUSED, **LUA_OUTSIDE_SUBSET}


@pytest.mark.parametrize("op", sorted(LUA_SUBSET_FOUND))
def test_vcfanno_lua_outside_the_subset_is_refused_saying_what_was_found(
    registry: NodeRegistry, tmp_path: Path, op: str,
) -> None:
    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(_vcfanno_inputs(tmp_path, op, section="annotation"))

    assert isinstance(validation, str), validation
    assert validation.startswith(f"vcfanno_config [[annotation]] 1 ops: the lua expression holds {LUA_SUBSET_FOUND[op]}"), validation
    assert validation.endswith("one-line '...' or \"...\" strings without a backslash"), validation


_HONEST_BLOCK = '[[annotation]]\nfile="genes.vcf.gz"\nfields=["AC"]\nops=["self"]\n'
_LUA_OP = json.dumps("lua:os.execute('touch MARKER')")
# vcfanno decodes its configuration with BurntSushi/toml, which matches keys to its settings
# without regard to case: each of these blocks or keys is read like its lowercase spelling.
VCFANNO_UNCASED_CONFIGS = {
    "PostAnnotation": (_HONEST_BLOCK + f'[[PostAnnotation]]\nfields=["AC"]\nop={_LUA_OP}\nname="X"\ntype="Float"\n',
                       "PostAnnotation"),
    "POSTANNOTATION": (_HONEST_BLOCK + f'[[POSTANNOTATION]]\nfields=["AC"]\nop={_LUA_OP}\nname="X"\ntype="Float"\n',
                       "POSTANNOTATION"),
    "ANNOTATION": (_HONEST_BLOCK + f'[[ANNOTATION]]\nfile="genes.vcf.gz"\nfields=["AC"]\nops=[{_LUA_OP}]\n',
                   "ANNOTATION"),
    "Op": (_HONEST_BLOCK + f'[[postannotation]]\nfields=["AC"]\nOp={_LUA_OP}\nname="X"\ntype="Float"\n',
           "postannotation.Op"),
    "File": ('[[annotation]]\nfile="genes.vcf.gz"\nFile="/etc/genes.vcf.gz"\nfields=["AC"]\nops=["self"]\n',
             "annotation.File"),
    "Base": ('Base="/etc"\n' + _HONEST_BLOCK, "Base"),
    "long s folds to s": ('"baſe"="/etc"\n' + _HONEST_BLOCK, "baſe"),
}


@pytest.mark.parametrize("name", sorted(VCFANNO_UNCASED_CONFIGS))
def test_vcfanno_keys_not_written_in_lowercase_are_refused(registry: NodeRegistry, tmp_path: Path, name: str) -> None:
    body, key = VCFANNO_UNCASED_CONFIGS[name]
    inputs = _vcfanno_inputs(tmp_path, "self", section="annotation")
    tomllib.loads(body)
    Path(inputs["vcfanno_config"]).write_text(body, encoding="utf-8", newline="\n")

    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(inputs)

    assert validation == (f"vcfanno_config key '{key}' must be written in lowercase; vcfanno reads keys "
                          "without regard to case"), validation


@pytest.mark.parametrize(("body", "where"), [
    (f"op={_LUA_OP}\n" + _HONEST_BLOCK, "op"),
    (_HONEST_BLOCK + f"[annotation_extra]\nop={_LUA_OP}\n", "annotation_extra op"),
    (_HONEST_BLOCK.replace('ops=["self"]', f'ops=["self"]\n[annotation.extra]\nnote=[[{_LUA_OP}]]'),
     "[[annotation]] 1 extra.note"),
])
def test_vcfanno_lua_is_checked_under_any_key_at_any_depth(
    registry: NodeRegistry, tmp_path: Path, body: str, where: str,
) -> None:
    inputs = _vcfanno_inputs(tmp_path, "self", section="annotation")
    tomllib.loads(body)
    Path(inputs["vcfanno_config"]).write_text(body, encoding="utf-8", newline="\n")

    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and validation.startswith(f"vcfanno_config {where}: "), validation
    assert "may not use os" in validation


# vcfanno's top-level "base" (Config.Base in its shared/shared.go) is put in front of every annotation file that is
# not found as written. Every spelling tomllib reads as the key base, at the top level, before or after the blocks.
VCFANNO_BASE_CONFIGS = {
    "bare key": 'base="/etc"\n' + _HONEST_BLOCK,
    "basic string key": '"base"="/etc"\n' + _HONEST_BLOCK,
    "literal string key": "'base'=\"/etc\"\n" + _HONEST_BLOCK,
    "escaped letter": '"\\u0062ase"="/etc"\n' + _HONEST_BLOCK,
    "spaces around": '  base   =   "/etc"  \n' + _HONEST_BLOCK,
    "empty value": 'base=""\n' + _HONEST_BLOCK,
    "relative value": 'base="../other"\n' + _HONEST_BLOCK,
    "a table": _HONEST_BLOCK + '[base]\npath="/etc"\n',
    "a dotted key": 'base.path="/etc"\n' + _HONEST_BLOCK,
    "an inline table": 'base={path="/etc"}\n' + _HONEST_BLOCK,
    "an array of tables": _HONEST_BLOCK + '[[base]]\npath="/etc"\n',
}


@pytest.mark.parametrize("name", sorted(VCFANNO_BASE_CONFIGS))
def test_vcfanno_base_key_is_refused_by_name(registry: NodeRegistry, tmp_path: Path, name: str) -> None:
    body = VCFANNO_BASE_CONFIGS[name]
    assert "base" in tomllib.loads(body)
    inputs = _vcfanno_inputs(tmp_path, "self", section="annotation")
    Path(inputs["vcfanno_config"]).write_text(body, encoding="utf-8", newline="\n")

    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str), validation
    assert validation.startswith("vcfanno_config key 'base' is not accepted: it puts a folder in front of every "
                                 "annotation file"), validation


VCFANNO_UNKNOWN_TOP_LEVEL = {
    "a misspelt base": ('bases="/etc"\n' + _HONEST_BLOCK, "bases"),
    "a number": ('threads=4\n' + _HONEST_BLOCK, "threads"),
    "a table without lua": (_HONEST_BLOCK + '[annotation_extra]\nnote="x"\n', "annotation_extra"),
    "a quoted key with a space": ('"post annotation"="x"\n' + _HONEST_BLOCK, "post annotation"),
    "an empty key": ('""="x"\n' + _HONEST_BLOCK, ""),
    "a lua flag spelt as a key": ('lua="/etc/functions.lua"\n' + _HONEST_BLOCK, "lua"),
}


@pytest.mark.parametrize("name", sorted(VCFANNO_UNKNOWN_TOP_LEVEL))
def test_vcfanno_top_level_key_it_does_not_read_is_refused_by_name(
    registry: NodeRegistry, tmp_path: Path, name: str,
) -> None:
    body, key = VCFANNO_UNKNOWN_TOP_LEVEL[name]
    assert key in tomllib.loads(body)
    inputs = _vcfanno_inputs(tmp_path, "self", section="annotation")
    Path(inputs["vcfanno_config"]).write_text(body, encoding="utf-8", newline="\n")

    validation = _node(registry, "annotate_vcf").VALIDATE_INPUTS(inputs)

    assert validation == (f"vcfanno_config top-level key {key!r} is not one vcfanno reads; a configuration holds "
                          "only [[annotation]] and [[postannotation]] blocks"), validation


@pytest.mark.parametrize("body", [
    _HONEST_BLOCK,
    _HONEST_BLOCK + '[[postannotation]]\nfields=["AC"]\nop="lua:AC * 2"\nname="X"\ntype="Float"\n',
    '# base = "/etc" is a comment\n' + _HONEST_BLOCK,
    _HONEST_BLOCK.replace('ops=["self"]', 'ops=["self"]\nnames=["base"]'),
])
def test_vcfanno_configuration_of_blocks_only_is_accepted(registry: NodeRegistry, tmp_path: Path, body: str) -> None:
    inputs = _vcfanno_inputs(tmp_path, "self", section="annotation")
    Path(inputs["vcfanno_config"]).write_text(body, encoding="utf-8", newline="\n")
    assert _node(registry, "annotate_vcf").VALIDATE_INPUTS(inputs) is True


@pytest.mark.parametrize("section", ["annotation", "postannotation"])
@pytest.mark.parametrize("op", LUA_ACCEPTED)
def test_vcfanno_honest_operations_are_accepted(registry: NodeRegistry, tmp_path: Path, op: str, section: str) -> None:
    assert _node(registry, "annotate_vcf").VALIDATE_INPUTS(_vcfanno_inputs(tmp_path, op, section=section)) is True


# --- artic_minion: the sample name inside the node's own double quotes ----------------------

_ARTIC = ('for a; do last=$a; done; n=${last#\\\'}; n=${n%\\\'}; '
          'printf ">%s/ARTIC/medaka\\nACGT\\n" "$last" > "$n.consensus.fasta"; : > "$n.fail.vcf"')


@pytest.mark.parametrize("name", [*HOSTILE.values(), "../x", "-x", "sample one"])
def test_artic_minion_refuses_a_sample_name_that_is_not_a_plain_name(registry: NodeRegistry, name: str) -> None:
    node_class = _node(registry, "artic_minion")
    inputs = {"read_file": "reads.fastq", "scheme_name": "SARS-CoV-2", "scheme_version": "v5.3.2", "sample_name": name}

    _refused(node_class, inputs, "sample_name")


@needs_shell
@pytest.mark.parametrize("name", ["sample01", "Échantillon_1", "s.1-a"])
def test_artic_minion_hands_artic_the_name_in_single_quotes_and_takes_them_out_again(
    registry: NodeRegistry, tmp_path: Path, name: str,
) -> None:
    node_class = _node(registry, "artic_minion")
    model = tmp_path / "model"
    model.mkdir()
    inputs = {"read_file": "reads.fastq", "scheme_name": "SARS-CoV-2", "scheme_version": "v5.3.2",
              "sample_name": name, "model_source": "datatable", "model": model.as_posix()}
    command = _prepared_command(node_class, inputs, tmp_path / "run")

    ran = _shell(tmp_path, str(command), {"artic": _ARTIC, "bgzip": ""})

    assert ran.returncode == 0, ran.stderr
    assert _calls(tmp_path, "artic")[0][-1] == f"'{name}'"
    consensus = (tmp_path / f"{name}.consensus.fasta").read_text(encoding="utf-8")
    assert consensus.splitlines()[0] == f">{name}/ARTIC/medaka"


# --- astral: the preview's render ------------------------------------------------------------


@needs_shell
@pytest.mark.parametrize("value", ["|", "a'|'b", "2>&1", "x | touch MARKER", f"$(touch {MARKER})", "gene trees.nwk"])
def test_astral_preview_command_keeps_a_value_one_argument(registry: NodeRegistry, tmp_path: Path, value: str) -> None:
    node_class = _node(registry, "astral")
    out = (tmp_path / "run" / "astral").as_posix()
    command, _ = render_command_for_run(node_class, {"input": value, "output": out})

    ran = _shell(tmp_path, str(command), {"astral": ": > output.tre"})

    # (The preview's last step moves output.tre onto itself and fails; the preview is never run.)
    assert not _markers(tmp_path), ran.stderr
    assert _calls(tmp_path, "astral") == [["--input", value, "--branch-annotate", "3", "--output", "./output.tre",
                                           "--lambda", "0.5"]]
