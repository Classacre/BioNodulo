"""What the tool-node series still made harder for honest use, one section each.

- Python started by a node loads nothing from the step folder on every version, and no longer in isolated mode: it
  prints its output line by line and finds packages from PYTHONPATH and the user's site-packages again.
- A HyPhy node on a machine without HyPhy names the missing program.
- vcfanno reads the staged annotation files, never a file of the same name in the step folder.
- hyphy_relax starts its list of alignments fresh.
- anndata_manipulate writes its script and values into a folder made for them, never through a link in the step
  folder; the folders made for scripts do not pile up.
- An MLST label may hold what a file name may hold; it reaches mlst as one word.
- An R name may hold letters of any alphabet, as R reads them in a UTF-8 locale.
- Two materialisations of one example-data folder at once: the second leaves the first one's download alone.
- tests/test_node_series_leftovers.py starts no interpreter while the tests are collected.
"""

from __future__ import annotations

import gzip
import json
import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.paths import (
    PYTHON_WITHOUT_WORKING_FOLDER,
    new_script_folder,
    python_code_start,
    python_module_start,
)
from bionodulo.core.r_formula import model_formula_problem, r_name_problem, r_string_literal
from bionodulo.execution.subprocess_runner import _tool_environment
from bionodulo.manager import example_data
from bionodulo.nodes.builtin.hyphy_family.absrel import hyphy_library
from bionodulo.nodes.builtin.input_family.adapter import _clear_strays
from bionodulo.nodes.command_node import render_command_for_run
from bionodulo.nodes.registry import NodeRegistry
from tests.test_node_series_leftovers import _older_python
from tests.test_node_working_folder_code import (
    BASH,
    _hyphy_install,
    _in_a_shell,
    _markers,
    _msys,
    _plant_module,
    _posix,
    _stand_in_bin,
)

PY = sys.executable
needs_bash = pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")


@pytest.fixture(scope="module")
def nodes() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _node(nodes: NodeRegistry, node_id: str) -> Any:
    node_class = nodes.get(node_id)
    assert node_class is not None, node_id
    return node_class


@pytest.fixture(params=["this-python", "python-before-3.11"])
def interpreter(request: pytest.FixtureRequest) -> str:
    if request.param == "this-python":
        return PY
    found = _older_python()
    if found is None:
        pytest.skip("no Python older than 3.11 is installed")
    return found


# --- Python started by a node ----------------------------------------------------------------------------------------

PROBE = (
    "import json, site, sys\n"
    "import probe_from_pythonpath\n"
    "print(json.dumps({'path': sys.path, 'write_through': sys.stdout.write_through,\n"
    "                  'user_site': site.ENABLE_USER_SITE, 'probe': probe_from_pythonpath.WHERE}))\n"
)


def _python_world(root: Path) -> tuple[Path, dict[str, str]]:
    """A step folder with planted modules (start-up hooks included), and an environment with PYTHONPATH set."""
    work = root / "work"
    for module in ("json", "site", "sitecustomize", "usercustomize", "probe_from_pythonpath", "runpy"):
        _plant_module(work, module, root / f"MARKER-{module}")
    library = root / "pythonpath"
    library.mkdir()
    (library / "probe_from_pythonpath.py").write_text("WHERE = 'PYTHONPATH'\n", encoding="utf-8")
    environment = _tool_environment({"PYTHONPATH": str(library), "PYTHONUSERBASE": str(root / "user base")})
    for name in ("PYTHONSAFEPATH", "PYTHONUNBUFFERED"):
        environment.pop(name, None)
    return work, environment


def _run(arguments: list[str], cwd: Path, environment: dict[str, str], stdin: str | None = None) -> dict[str, Any]:
    ran = subprocess.run(arguments, cwd=cwd, env=environment, input=stdin, capture_output=True, text=True, timeout=120)
    assert ran.returncode == 0, ran.stderr
    return json.loads(ran.stdout)


def test_the_start_takes_only_the_working_folder_off_the_module_path(tmp_path: Path, interpreter: str) -> None:
    work, environment = _python_world(tmp_path)
    clean = tmp_path / "clean"
    clean.mkdir()

    ours = _run([interpreter, *python_code_start(PROBE)[1:]], work, environment)
    plain = _run([interpreter, "-c", PROBE], clean, environment)

    assert _markers(tmp_path) == []
    assert ours["probe"] == "PYTHONPATH"
    # Everything a plain start puts on the module path (PYTHONPATH, the user's site-packages) but the working folder.
    assert plain["path"][0] == ""
    assert ours["path"] == plain["path"][1:]
    assert ours["user_site"] == plain["user_site"]
    # Line by line to the pipe, as with PYTHONUNBUFFERED, which the desktop and the worker image set.
    assert ours["write_through"] is True and plain["write_through"] is False


def test_isolated_mode_lost_pythonpath_and_line_output(tmp_path: Path, interpreter: str) -> None:
    """The control: what "python -I" dropped."""
    work, environment = _python_world(tmp_path)
    ran = subprocess.run([interpreter, "-I", "-c", PROBE], cwd=work, env={**environment, "PYTHONUNBUFFERED": "1"},
                         capture_output=True, text=True, timeout=120)
    assert ran.returncode != 0 and "probe_from_pythonpath" in ran.stderr


def test_a_package_in_the_users_site_folder_is_found_again(tmp_path: Path, interpreter: str) -> None:
    work, environment = _python_world(tmp_path)
    user_site = subprocess.run([interpreter, "-c", "import site; print(site.getusersitepackages())"], env=environment,
                               capture_output=True, text=True, timeout=120, check=True).stdout.strip()
    enabled = subprocess.run([interpreter, "-c", "import site; print(site.ENABLE_USER_SITE)"], env=environment,
                             capture_output=True, text=True, timeout=120, check=True).stdout.strip()
    if enabled != "True":
        pytest.skip("this interpreter is a virtual environment, which never reads the user's site-packages")
    Path(user_site).mkdir(parents=True)
    (Path(user_site) / "installed_with_pip_user.py").write_text("print('found')\n", encoding="utf-8")
    code = "import installed_with_pip_user\n"

    ran = subprocess.run([interpreter, *python_code_start(code)[1:]], cwd=work, env=environment, capture_output=True,
                         text=True, timeout=120)
    isolated = subprocess.run([interpreter, "-I", "-c", code], cwd=work, env=environment, capture_output=True,
                              text=True, timeout=120)

    assert ran.stdout.strip() == "found", ran.stderr
    assert isolated.returncode != 0
    assert _markers(tmp_path) == []


def test_code_on_standard_input_takes_the_working_folder_off_the_module_path(tmp_path: Path, interpreter: str) -> None:
    work, environment = _python_world(tmp_path)
    clean = tmp_path / "clean"
    clean.mkdir()

    ours = _run([interpreter, "-u", "-", "an argument"], work, environment, stdin=PYTHON_WITHOUT_WORKING_FOLDER + PROBE)
    plain = _run([interpreter, "-", "an argument"], clean, environment, stdin=PROBE)

    assert _markers(tmp_path) == []
    assert ours["path"] == plain["path"][1:] and ours["write_through"] is True


STAND_IN_MODULE = (
    "import json, sys\n"
    "print(json.dumps({'name': __name__, 'arguments': sys.argv[1:], 'where': __file__}))\n"
)


def test_a_module_start_runs_the_installed_module_as_python_m_does(tmp_path: Path, interpreter: str) -> None:
    work, environment = _python_world(tmp_path)
    package = tmp_path / "pythonpath" / "amas"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "AMAS.py").write_text(STAND_IN_MODULE, encoding="utf-8")
    _plant_module(work / "amas", "__init__", tmp_path / "MARKER-amas")
    _plant_module(work / "amas", "AMAS", tmp_path / "MARKER-AMAS")

    ours = _run([interpreter, *python_module_start("amas.AMAS")[1:], "summary", "--in-files", "a b.fas"], work,
                environment)
    plain = _run([interpreter, "-m", "amas.AMAS", "summary", "--in-files", "a b.fas"], tmp_path / "pythonpath",
                 environment)

    assert _markers(tmp_path) == []
    assert ours["name"] == plain["name"] == "__main__"
    assert ours["arguments"] == plain["arguments"] == ["summary", "--in-files", "a b.fas"]
    assert Path(ours["where"]).resolve() == (package / "AMAS.py").resolve()


@pytest.mark.skipif(sys.version_info < (3, 11), reason="PYTHONSAFEPATH needs Python 3.11 or later")
def test_with_pythonsafepath_the_code_removes_nothing(tmp_path: Path) -> None:
    work, environment = _python_world(tmp_path)
    safe = {**environment, "PYTHONSAFEPATH": "1"}

    ours = _run([PY, *python_code_start(PROBE)[1:]], work, safe)
    plain = _run([PY, "-c", PROBE], work, safe)

    assert ours["path"] == plain["path"]
    assert _markers(tmp_path) == []


# --- HyPhy without HyPhy ---------------------------------------------------------------------------------------------


@needs_bash
@pytest.mark.parametrize("program", ["hyphy", "HYPHYMPI"])
def test_a_hyphy_node_without_hyphy_names_the_missing_program(tmp_path: Path, program: str) -> None:
    if shutil.which(program):
        pytest.skip(f"{program} is installed here")
    ran = _in_a_shell(f"{hyphy_library(program)} && echo started", tmp_path, _stand_in_bin(tmp_path, {}),
                      HYPHY_PATH="")

    assert ran.returncode == 127
    assert ran.stdout == ""
    assert f"HyPhy's program {program} was not found on PATH" in ran.stderr
    assert "HYPHY_PATH" not in ran.stderr


@needs_bash
def test_with_hyphy_installed_the_library_lookup_is_unchanged(tmp_path: Path) -> None:
    bin_folder = _hyphy_install(tmp_path)
    ran = _in_a_shell(f'{hyphy_library()} && echo "$hyphy_library"', tmp_path, bin_folder, HYPHY_PATH="")

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip().endswith("/hyphy/bin/../share/hyphy")


# --- vcfanno ---------------------------------------------------------------------------------------------------------

# vcfanno takes an annotation file found under its configured name in its working folder before it puts -base-path
# in front; this stand-in does the same and prints the file it read.
STAND_IN_VCFANNO = """while [ $# -gt 0 ]; do
  case "$1" in
    -p) shift 2 ;;
    -base-path) base="$2"; shift 2 ;;
    *) break ;;
  esac
done
if [ -e genes.vcf.gz ]; then cat genes.vcf.gz; else cat "$base/genes.vcf.gz"; fi
"""
STAND_IN_BCFTOOLS = """case "$1" in
  view) cat > "$4" ;;
  *) exit 0 ;;
esac
"""


@needs_bash
def test_vcfanno_reads_the_staged_annotation_never_a_file_of_that_name_in_the_step_folder(
    nodes: NodeRegistry, tmp_path: Path,
) -> None:
    node = _node(nodes, "annotate_vcf")
    sources = tmp_path / "upstream"
    sources.mkdir()
    (sources / "genes.vcf.gz").write_text("the staged annotation\n", encoding="utf-8")
    (sources / "genes.vcf.gz.tbi").write_text("index\n", encoding="utf-8")
    (sources / "variants.vcf.gz").write_text("variants\n", encoding="utf-8")
    config = sources / "annotation.toml"
    config.write_text('[[annotation]]\nfile="genes.vcf.gz"\nfields=["GENE"]\nops=["self"]\n', encoding="utf-8")
    inputs: dict[str, Any] = {
        "vcf": _posix(sources / "variants.vcf.gz"), "mode": "vcfanno", "vcfanno_config": str(config),
        "annotation_files": [str(sources / "genes.vcf.gz")], "annotation_indexes": [str(sources / "genes.vcf.gz.tbi")],
        "threads": 1, "output": _posix(tmp_path / "run" / "annotate_vcf"),
    }
    outputs = node.PLAN_OUTPUTS(inputs, tmp_path / "run")
    node.PREPARE_EXECUTION(inputs, outputs)
    step = outputs[0].parent
    # What another step could have left in the working folder under the configured name.
    (step / "genes.vcf.gz").write_text("a file left in the step folder\n", encoding="utf-8")
    command, _shown = render_command_for_run(node, inputs)
    bin_folder = _stand_in_bin(tmp_path, {"vcfanno": STAND_IN_VCFANNO, "bcftools": STAND_IN_BCFTOOLS})

    ran = _in_a_shell(command, step, bin_folder)

    assert ran.returncode == 0, ran.stderr
    assert outputs[0].read_text(encoding="utf-8") == "the staged annotation\n"
    # The control: started in the step folder, vcfanno reads the file left there.
    in_the_step_folder = command.replace(f"cd {shlex.quote(str(step / 'annotation_sources'))} && ", "")
    assert in_the_step_folder != command
    _in_a_shell(in_the_step_folder, step, bin_folder)
    assert outputs[0].read_text(encoding="utf-8") == "a file left in the step folder\n"


# --- hyphy_relax ---------------------------------------------------------------------------------------------------


@needs_bash
def test_hyphy_relax_starts_its_list_of_alignments_fresh(nodes: NodeRegistry, tmp_path: Path) -> None:
    node = _node(nodes, "hyphy_relax")
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    for name in ("first.fa", "second.nex"):
        (upstream / name).write_text(">a\nATG\n", encoding="utf-8")
    inputs = {
        "input_type": "multiple",
        "input_data_and_tree": [
            {"input_file": _msys(upstream / "first.fa"), "input_ext": "fasta", "input_nhx": ""},
            {"input_file": _msys(upstream / "second.nex"), "input_ext": "nex", "input_nhx": ""},
        ],
        "output": "out",
    }
    command, _shown = render_command_for_run(node, inputs)
    step = tmp_path / "step"
    (step / "out").mkdir(parents=True)
    (step / "filelist.txt").write_text("left_there.fasta\n", encoding="utf-8")

    ran = _in_a_shell(command, step, _hyphy_install(tmp_path), HYPHY_LOG=str(tmp_path / "hyphy.log"), HYPHY_PATH="")

    assert ran.returncode == 0, ran.stderr
    assert (step / "filelist.txt").read_text(encoding="utf-8").split() == ["input_0.fasta", "input_1.nex"]


# --- scripts a node writes ---------------------------------------------------------------------------------------


def _link(link: Path, target: Path) -> None:
    """A link to a folder: a symbolic link, or on Windows (no privilege needed) a junction."""
    if os.name == "nt":
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("kind", ["symbolic", "hard"])
def test_anndata_manipulate_never_writes_through_a_link_in_the_step_folder(
    nodes: NodeRegistry, tmp_path: Path, kind: str,
) -> None:
    node = _node(nodes, "anndata_manipulate")
    step = tmp_path / "step"
    step.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("a file of the person's\n", encoding="utf-8")
    try:
        if kind == "symbolic":
            (step / "anndata_manipulate.py").symlink_to(outside)
        else:
            os.link(outside, step / "anndata_manipulate.py")
    except OSError:
        pytest.skip(f"no {kind} links here")
    (step / "anndata_manipulate.json").write_text("left there\n", encoding="utf-8")
    inputs = {"input": "data.h5ad", "output": str(step)}

    node.PREPARE_EXECUTION(inputs, [])

    assert outside.read_text(encoding="utf-8") == "a file of the person's\n"
    assert (step / "anndata_manipulate.json").read_text(encoding="utf-8") == "left there\n"
    folder = step / inputs["_script_folder"]
    assert sorted(path.name for path in folder.iterdir()) == ["anndata_manipulate.json", "anndata_manipulate.py"]


def test_a_new_script_folder_removes_only_what_earlier_runs_made_for_that_script(tmp_path: Path) -> None:
    step = tmp_path / "step"
    step.mkdir()
    earlier = new_script_folder(step, "esmfold_predict.py")
    (earlier / "esmfold_predict.py").write_text("print('earlier run')\n", encoding="utf-8")
    holds_more = step / "esmfold_predict-results"
    holds_more.mkdir()
    (holds_more / "esmfold_predict.py").write_text("x\n", encoding="utf-8")
    (holds_more / "notes.txt").write_text("the person's notes\n", encoding="utf-8")
    holds_a_folder = step / "esmfold_predict-folder"
    (holds_a_folder / "esmfold_predict.py").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "esmfold_predict.py").write_text("a file of the person's\n", encoding="utf-8")
    try:
        _link(step / "esmfold_predict-linked", outside)
    except OSError:
        pytest.skip("no links here")

    made = new_script_folder(step, "esmfold_predict.py")

    assert made.parent == step and list(made.iterdir()) == []
    assert not earlier.exists()
    assert (holds_more / "notes.txt").is_file() and (holds_more / "esmfold_predict.py").is_file()
    assert (holds_a_folder / "esmfold_predict.py").is_dir()
    assert (outside / "esmfold_predict.py").read_text(encoding="utf-8") == "a file of the person's\n"
    assert (step / "esmfold_predict-linked").exists()


# --- MLST labels ------------------------------------------------------------------------------------------------------


@needs_bash
def test_an_mlst_label_with_shell_characters_is_linked_under_that_name_and_runs_nothing(
    nodes: NodeRegistry, tmp_path: Path,
) -> None:
    node = _node(nodes, "mlst")
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    (upstream / "a.fna").write_text(">a\nACGT\n", encoding="utf-8")
    labels = ["E. coli (MG1655).fna", "S1+S2", "$(touch MARKER-label).fna"]
    inputs = {"input_files": [_msys(upstream / "a.fna")] * 3, "input_labels": labels, "output": "out"}
    assert node.VALIDATE_INPUTS(dict(inputs)) is True
    command, _shown = render_command_for_run(node, inputs)
    step = tmp_path / "step"
    (step / "out").mkdir(parents=True)
    stand_in = 'for name in "$@"; do case "$name" in -*|*SLOTS*) ;; *) printf "%s\\n" "$name" ;; esac; done\n'
    bin_folder = _stand_in_bin(tmp_path, {"mlst": stand_in})

    ran = _in_a_shell(command, step, bin_folder, GALAXY_SLOTS="1")

    assert ran.returncode == 0, ran.stderr
    assert _markers(tmp_path) == []
    assert sorted(path.name for path in step.iterdir() if path.is_file()) == sorted(labels)
    assert (step / "out" / "report.tsv").read_text(encoding="utf-8").splitlines()[-3:] == labels


# --- R names ----------------------------------------------------------------------------------------------------------

R_FORMULAS_ACCEPTED = ["~ Behandlung + Größe", "~ température", "~ химия:batch", "~ ｘ + condition"]
R_FORMULAS_REFUSED = ["~ x²", "~ a\u0301b", "~ .2x", "~ Größe(x)", "~ ٣x"]


@pytest.mark.parametrize("formula", R_FORMULAS_ACCEPTED)
def test_an_r_formula_may_name_columns_in_any_alphabet(formula: str) -> None:
    assert model_formula_problem(formula, input_name="design_formula", tilde=True) is None
    assert model_formula_problem(formula.removeprefix("~ "), input_name="formula", tilde=False) is None


@pytest.mark.parametrize("formula", R_FORMULAS_REFUSED)
def test_what_r_does_not_read_as_a_name_is_still_refused(formula: str) -> None:
    assert model_formula_problem(formula, input_name="design_formula", tilde=True) is not None


@pytest.mark.parametrize(("name", "accepted"), [("température", True), ("Größe", True), ("x.2", True), ("_x", False),
                                                (".2", False), ("x²", False), ("TRUE", False)])
def test_a_column_name_may_hold_letters_of_any_alphabet(name: str, accepted: bool) -> None:
    problem = r_name_problem(name, input_name="group")
    assert (problem is None) is accepted
    if not accepted:
        assert problem is not None and "letters (of any alphabet)" in problem


def _rscript() -> str | None:
    found = shutil.which("Rscript")
    if found or os.name != "nt":
        return found
    installed = sorted(Path(os.environ.get("ProgramFiles", r"C:\Program Files"), "R").glob("R-*/bin/Rscript.exe"))
    return str(installed[-1]) if installed else None


R_NAMES_READ = {
    "~ Behandlung + Größe": ["Behandlung", "Größe"],
    "~ température": ["température"],
    "~ химия:batch": ["химия", "batch"],
    "~ ｘ + condition": ["ｘ", "condition"],
    "~ x²": None,
    "~ a\u0301b": None,
}


def test_r_reads_the_accepted_formulas_with_those_names_and_refuses_the_others() -> None:
    rscript = _rscript()
    if rscript is None:
        pytest.skip("R is not installed")
    assert set(R_NAMES_READ) == {*R_FORMULAS_ACCEPTED, *R_FORMULAS_REFUSED[:2]}
    # The formula reaches the generated DESeq2 script as an R string literal and is read with as.formula; R compares
    # the names it reads itself, so no text in R's own encoding has to come back.
    arguments = []
    for formula, names in R_NAMES_READ.items():
        expected = "NULL" if names is None else f"c({', '.join(r_string_literal(name) for name in names)})"
        arguments += ["-e", (
            f"read <- tryCatch(all.vars(as.formula({r_string_literal(formula)})), error = function(e) NULL); "
            f"cat(if (identical(read, {expected})) 'as-expected' else 'differs', '\\n')"
        )]
    ran = subprocess.run([rscript, "--vanilla", *arguments], capture_output=True, text=True, timeout=120)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.split() == ["as-expected"] * len(R_NAMES_READ)


# --- two materialisations of one example-data folder at once -----------------------------------------------------


class _SlowResponse:
    """An HTTP response that sends half of its body, waits until it may go on, then sends the rest."""

    def __init__(self, body: bytes, started: threading.Event, go_on: threading.Event) -> None:
        self._chunks = [body[: len(body) // 2], body[len(body) // 2:]]
        self._started = started
        self._go_on = go_on

    def read(self, _size: int = -1) -> bytes:
        if not self._chunks:
            return b""
        if len(self._chunks) == 1:
            self._started.set()
            assert self._go_on.wait(30)
        return self._chunks.pop(0)

    def __enter__(self) -> _SlowResponse:
        return self

    def __exit__(self, *_: Any) -> None:
        return None


def test_a_download_in_progress_in_the_same_folder_is_left_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    folder = tmp_path / "examples_data" / "epigenomics" / "bismark_genome"
    folder.mkdir(parents=True)
    ready = folder / "genome.fa"
    ready.write_text(">chr1\nACGT\n", encoding="utf-8")
    fetched = folder / "genome2.fa"
    started, go_on = threading.Event(), threading.Event()
    body = b">chr2\nACGTACGTACGT\n"
    monkeypatch.setattr(example_data.urllib.request, "urlopen",
                        lambda *_args, **_kwargs: _SlowResponse(body, started, go_on))
    failures: list[BaseException] = []

    def other_input_node() -> None:
        try:
            example_data._download_url("https://example.org/genome2.fa", fetched)
        except BaseException as error:  # noqa: BLE001 - handed to the test thread
            failures.append(error)

    worker = threading.Thread(target=other_input_node)
    worker.start()
    try:
        assert started.wait(30)
        in_progress = [path for path in folder.iterdir() if path.name.endswith(".part")]
        assert len(in_progress) == 1
        (folder / ".left_by_someone").write_text("x\n", encoding="utf-8")

        _clear_strays(folder, [ready, fetched])

        assert in_progress[0].is_file()
        assert not (folder / ".left_by_someone").exists()
    finally:
        go_on.set()
        worker.join(30)
    assert failures == []
    assert fetched.read_bytes() == body
    assert sorted(path.name for path in folder.iterdir()) == ["genome.fa", "genome2.fa"]


def test_a_download_file_left_by_a_stopped_download_is_removed_once_stale(tmp_path: Path) -> None:
    folder = tmp_path / "examples"
    folder.mkdir()
    entry = folder / "genome.fa"
    entry.write_text(">chr1\nACGT\n", encoding="utf-8")
    stale = folder / ".genome.fa.download-abc123.part"
    stale.write_bytes(gzip.compress(b"partial"))
    an_hour_ago = time.time() - 3600
    os.utime(stale, (an_hour_ago, an_hour_ago))
    fresh_of_another_name = folder / ".other.fa.download-def456.part"
    fresh_of_another_name.write_bytes(b"x")

    _clear_strays(folder, [entry])

    assert sorted(path.name for path in folder.iterdir()) == ["genome.fa"]


# --- collecting the earlier tests starts no interpreter -----------------------------------------------------------


def test_collecting_the_node_series_tests_starts_no_process(tmp_path: Path) -> None:
    probe = (
        "import subprocess, sys\n"
        "started = []\n"
        "real = subprocess.Popen.__init__\n"
        "def watching(self, *args, **kwargs):\n"
        "    started.append(args[0] if args else kwargs.get('args'))\n"
        "    real(self, *args, **kwargs)\n"
        "subprocess.Popen.__init__ = watching\n"
        "import tests.test_node_series_leftovers\n"
        "print(len(started))\n"
    )
    root = Path(__file__).resolve().parents[1]
    environment = {**os.environ, "PYTHONPATH": str(root)}
    ran = subprocess.run([PY, "-c", probe], cwd=root, env=environment, capture_output=True, text=True, timeout=300)

    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.strip() == "0"
