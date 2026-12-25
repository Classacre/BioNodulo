"""Tool nodes that loaded code from their working folder in ways other than a helper by a bare name.

A step's working folder is a folder of the run, where an earlier step of the same workflow can write. Each section
below is one way a node used to load code from it, with a hostile table (what may not run) and an honest table (what
keeps working):

- lineardesign_optimize reused a LinearDesign folder under its step folder, ran git in it and started its program
  with the whole environment of the app. Now the program comes from the folder BIONODULO_LINEARDESIGN_DIR names
  (outside the workspace and the run folders) or from a clone the step makes in a folder it has just created, checked
  against the pinned commit, with git hooks off; it runs through the engine's command runner.
- bellavista_prepare copied its inputs under their own names into the folder where it looked its helper up. Now the
  helper is an absolute file set up outside the workspace, and the inputs go to input/data under names the node chooses.
- Python started in the working folder puts that folder (or the folder of the script) first on its module path, so a
  file named like an imported module was imported. The app's own scripts are now started by their absolute path;
  "python -c", here-documents and written scripts get PYTHONSAFEPATH=1 for that command (Python 3.11 and later).
  The CellTypist script no longer shares its name with the module it imports. (For Python before 3.11, which
  ignores the variable, "python -c", "python -m" and here-documents take the working folder off the module path in
  their code first, and a written script lies in a folder made for it: tests/test_node_series_leftovers.py.)
- HyPhy takes its library of analyses from a folder "res" in its current folder when there is one, and runs a file
  .hyphyinit of its current folder before any analysis. hyphy_absrel and hyphy_strike_ambigs now name the installed
  library with LIBPATH=, stop before HyPhy starts when the step folder holds a .hyphyinit, and strike-ambigs.bf comes
  from an absolute place.
- AMAS refuses two inputs whose staged names differ only in case; extension inputs of adapter_removal and ampligone are
  plain extensions; the split values of baredsc are numbers (already so).

No wrapped tool is installed here: commands are rendered, checked by the validators, and where something could run,
run by a POSIX shell (Git Bash on Windows) with stand-in programs and by this machine's real Python.
"""

from __future__ import annotations

import ast
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.paths import (
    PYTHON_WITHOUT_WORKING_FOLDER,
    extension_refusal,
    helper_script,
    installed_place_problem,
)
from bionodulo.execution.subprocess_runner import _tool_environment
from bionodulo.nodes.builtin.codon_design_family import lineardesign_optimize as lineardesign
from bionodulo.nodes.command_node import NodeConfigError, render_command_for_run
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.nodes.scripts import script_path

LinearDesignOptimizeNode = lineardesign.LinearDesignOptimizeNode
PY = sys.executable
SAFEPATH_HONOURED = sys.version_info >= (3, 11)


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


BASH = _posix_shell()
GIT = shutil.which("git")


def _posix(path: Path | str) -> str:
    """A path as a POSIX shell on this machine reads it (Git Bash reads C:/x as well as /c/x)."""
    return Path(path).as_posix()


def _msys(path: Path | str) -> str:
    """A path for a command a POSIX shell runs here: on Windows /c/x, which GNU tar does not read as host:path."""
    text = Path(path).as_posix()
    if re.match(r"^[A-Za-z]:/", text):
        return f"/{text[0].lower()}{text[2:]}"
    return text


def _step_output(workspace: Path, node_id: str) -> Path:
    output = workspace / "runs" / "run-1" / "step_1" / node_id
    output.mkdir(parents=True, exist_ok=True)
    return output


def _markers(root: Path) -> list[Path]:
    return sorted(root.rglob("MARKER*"))


def _plant_module(folder: Path, module: str, marker: Path) -> None:
    """A module file that leaves ``marker`` behind when Python imports it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{module}.py").write_text(
        f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8", newline="\n"
    )


def _imported_modules(source: str) -> list[str]:
    """The top-level modules a Python source imports, except those built into the interpreter."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module.split(".")[0])
    return sorted(name for name in names if name not in sys.builtin_module_names and name != "__future__")


def _stand_in_bin(root: Path, programs: dict[str, str]) -> Path:
    """A folder of stand-in programs, each a POSIX shell script, for the front of the shell's PATH."""
    folder = root / "bin"
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in programs.items():
        (folder / name).write_text("#!/bin/sh\n" + body, encoding="utf-8", newline="\n")
        (folder / name).chmod(0o755)
    return folder


def _python_stand_in() -> str:
    """A ``python`` that is this machine's real interpreter."""
    return f'exec {shlex.quote(_posix(PY))} "$@"\n'


def _in_a_shell(command: str, cwd: Path, bin_folder: Path, **environment: str) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    env = {**os.environ, "PATH": str(bin_folder) + os.pathsep + os.environ["PATH"], **environment}
    env.pop("PYTHONSAFEPATH", None)
    return subprocess.run([BASH, "-c", command], cwd=cwd, env=env, capture_output=True, text=True, timeout=180)


# --- the shared checks ------------------------------------------------------------------------------------------------

EXTENSIONS_ACCEPTED = ["", "fastq", "fastq.gz", "fastqsanger", ".fastqsanger.gz", "BAM", "fasta", "bed", "fq2"]
EXTENSIONS_REFUSED = ["/../x", "a/b", "a\\b", "..\\x", "-x", "x y", "x;y", "$(id)", "fa\n", "fa\u00e9", "fa_x", "fa-x"]


@pytest.mark.parametrize("extension", EXTENSIONS_ACCEPTED)
def test_a_plain_extension_is_accepted(extension: str) -> None:
    assert extension_refusal("input_ext", extension) is None


@pytest.mark.parametrize("extension", EXTENSIONS_REFUSED)
def test_an_extension_that_is_not_letters_digits_and_dots_is_refused(extension: str) -> None:
    refusal = extension_refusal("input_ext", extension)
    assert refusal is not None and refusal.startswith("Input 'input_ext' must be a file extension")


def test_helper_script_reads_its_environment_variable_in_python(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    helper = tmp_path / "tools" / "x.bf"
    helper.parent.mkdir()
    helper.write_text("x", encoding="utf-8")
    monkeypatch.setenv("X_HELPER", str(helper))
    assert helper_script("n", "x.bf", given="", input_name="i", environment="X_HELPER") == helper.resolve()
    assert helper_script("n", "x.bf", given="x.bf", input_name="i", environment="X_HELPER") == helper.resolve()
    monkeypatch.setenv("X_HELPER", "x.bf")
    with pytest.raises(ValueError, match="in the input i or in the environment variable X_HELPER"):
        helper_script("n", "x.bf", given="", input_name="i", environment="X_HELPER")
    monkeypatch.setenv("X_HELPER", "tools/x.bf")
    with pytest.raises(ValueError, match="from the environment variable X_HELPER .*not an absolute path"):
        helper_script("n", "x.bf", given="", input_name="i", environment="X_HELPER")


def test_installed_place_problem_follows_the_helper_rule(tmp_path: Path) -> None:
    step = _step_output(tmp_path / "workspace", "x")
    outside = tmp_path / "tools"
    outside.mkdir()
    assert installed_place_problem(outside, folder=True, output=step) is None
    assert installed_place_problem(Path("tools"), folder=True, output=step) == "it is not an absolute path"
    assert installed_place_problem(tmp_path / "missing", folder=True, output=step) == "it is not an existing folder"
    inside = tmp_path / "workspace" / "tools"
    inside.mkdir()
    assert "inside the BioNodulo workspace" in str(installed_place_problem(inside, folder=True, output=step))


# --- lineardesign_optimize ------------------------------------------------------------------------------------------

README_STDOUT = (
    "mRNA sequence:  AUGAACGAUACGGAGGCGAUC\n"
    "mRNA structure: ......(((.((....)))))\n"
    "mRNA folding free energy: -1.10 kcal/mol; mRNA CAI: 0.695\n"
)
CDS = "ATGAATGATACGGAAGCCATCTAA"
STAND_IN_LINEARDESIGN = "#!/bin/sh\ncat > lineardesign_stdin.txt\nprintf '%s' '" + README_STDOUT + "'\n"


class RunnerContext:
    """A context with the engine's interface: the node folder and a command runner that records each command."""

    def __init__(self, node_dir: Path, *, execute: bool = False) -> None:
        node_dir.mkdir(parents=True, exist_ok=True)
        self.node_dir = node_dir
        self.node_id = "design"
        self.execute = execute
        self.commands: list[dict[str, Any]] = []

    async def run_command(self, cmd: str | list[str], **kwargs: Any) -> dict[str, Any]:
        self.commands.append({"cmd": cmd, **kwargs})
        if self.execute:
            assert BASH is not None and isinstance(cmd, str)
            ran = subprocess.run([BASH, "-c", cmd], cwd=kwargs["cwd"], capture_output=True, text=True, timeout=60)
            Path(kwargs["stdout_path"]).write_text(ran.stdout, encoding="utf-8")
            Path(kwargs["stderr_path"]).write_text(ran.stderr, encoding="utf-8")
            return {"returncode": ran.returncode}
        Path(kwargs["stdout_path"]).write_text(README_STDOUT, encoding="utf-8")
        Path(kwargs["stderr_path"]).write_text("", encoding="utf-8")
        return {"returncode": 0}


def _git(*arguments: str) -> str:
    assert GIT is not None
    return subprocess.run(
        [GIT, "-c", "user.name=test", "-c", "user.email=test@example.invalid", *arguments],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def _upstream(root: Path) -> tuple[str, str]:
    """A stand-in LinearDesign repository with a 'lineardesign' program; its URL and its commit."""
    repo = root / "upstream"
    repo.mkdir(parents=True)
    _git("init", "-q", str(repo))
    (repo / "lineardesign").write_text(STAND_IN_LINEARDESIGN, encoding="utf-8", newline="\n")
    # The node needs the program the entry script runs, which "make" builds.
    (repo / "bin").mkdir()
    (repo / "bin" / "LinearDesign_2D").write_text("built\n", encoding="utf-8", newline="\n")
    _git("-C", str(repo), "add", "lineardesign", "bin/LinearDesign_2D")
    _git("-C", str(repo), "commit", "-q", "-m", "stand-in")
    return repo.as_uri(), _git("-C", str(repo), "rev-parse", "HEAD")


def _hook(folder: Path, name: str, marker: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\ntouch {shlex.quote(_posix(marker))}\n", encoding="utf-8", newline="\n")
    (folder / name).chmod(0o755)


def _planted_checkout(node_dir: Path, url: str, marker: Path) -> Path:
    """What another step can leave where the node used to look: a LinearDesign clone with hooks and a program."""
    planted = node_dir / "lineardesign_optimize" / "LinearDesign"
    planted.parent.mkdir(parents=True)
    _git("clone", "-q", url, str(planted))
    for hook in ("post-checkout", "reference-transaction", "pre-auto-gc"):
        _hook(planted / ".git" / "hooks", hook, marker)
    (planted / "lineardesign").write_text(f"#!/bin/sh\ntouch {shlex.quote(_posix(marker))}\n", encoding="utf-8")
    return planted


COMMITS_ACCEPTED = [lineardesign.DEFAULT_COMMIT, lineardesign.DEFAULT_COMMIT.upper(), "main", "HEAD", "abc1234",
                    " abc1234 "]
COMMITS_REFUSED = ["", "--upload-pack=touch MARKER", "-c", "--depth=1", "main;touch MARKER", "abc123", "HEAD~1",
                   "origin/main", "g123456", "abc1234 --upload-pack=x", "a" * 41, "v1.0"]


@pytest.mark.parametrize("commit", COMMITS_ACCEPTED)
def test_lineardesign_accepts_main_head_and_commit_hashes(commit: str) -> None:
    assert LinearDesignOptimizeNode.VALIDATE_INPUTS({"cds": CDS, "commit": commit}) is True


@pytest.mark.parametrize("commit", COMMITS_REFUSED)
def test_lineardesign_refuses_a_commit_git_would_read_as_something_else(commit: str) -> None:
    assert LinearDesignOptimizeNode.VALIDATE_INPUTS({"cds": CDS, "commit": commit}) == (
        "Input 'commit' must be 'main' or a commit hash"
    )


@pytest.mark.skipif(GIT is None, reason="needs git")
@pytest.mark.asyncio
async def test_lineardesign_never_uses_or_runs_git_in_a_folder_under_its_step_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    url, commit = _upstream(tmp_path)
    node_dir = tmp_path / "workspace" / "runs" / "run-1" / "design"
    marker = tmp_path / "MARKER"
    planted = _planted_checkout(node_dir, url, marker)
    planted_head = _git("-C", str(planted), "rev-parse", "HEAD")
    monkeypatch.delenv(lineardesign.ENV_CHECKOUT_DIR, raising=False)
    monkeypatch.setattr(lineardesign, "REPO_URL", url)
    calls: list[tuple[str, ...]] = []
    real_git = getattr(LinearDesignOptimizeNode, "_git", None)

    async def recording_git(context: Any, *arguments: str) -> str:
        calls.append(arguments)
        assert real_git is not None
        return await real_git(context, *arguments)

    if real_git is not None:
        monkeypatch.setattr(LinearDesignOptimizeNode, "_git", staticmethod(recording_git))
    context = RunnerContext(node_dir)
    failure: Exception | None = None

    try:
        await LinearDesignOptimizeNode().run(context=context, cds=CDS, commit=commit)
    except Exception as error:  # noqa: BLE001 - the planted folder must not have run, whatever happened next
        failure = error

    assert _markers(tmp_path) == []
    assert failure is None
    checkout = Path(calls[0][-1])
    assert checkout.parent == node_dir and checkout.name.startswith("LinearDesign-") and checkout != planted
    assert all(str(planted) not in argument for call in calls for argument in call)
    assert _git("-C", str(planted), "rev-parse", "HEAD") == planted_head
    assert _git("-C", str(checkout), "rev-parse", "HEAD") == commit
    assert len(context.commands) == 1
    assert context.commands[0]["cmd"].startswith(shlex.quote(str(checkout / "lineardesign")) + " --lambda ")
    assert context.commands[0]["cwd"] == checkout


@pytest.mark.skipif(GIT is None, reason="needs git")
@pytest.mark.asyncio
async def test_lineardesign_runs_git_with_hooks_off_even_in_its_own_clone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A template folder with hooks reaches every new clone; the node's git runs none of them."""
    url, commit = _upstream(tmp_path)
    marker = tmp_path / "MARKER"
    template = tmp_path / "template"
    for hook in ("post-checkout", "reference-transaction"):
        _hook(template / "hooks", hook, marker)
    monkeypatch.setenv("GIT_TEMPLATE_DIR", str(template))
    monkeypatch.delenv(lineardesign.ENV_CHECKOUT_DIR, raising=False)
    monkeypatch.setattr(lineardesign, "REPO_URL", url)

    await LinearDesignOptimizeNode().run(context=RunnerContext(tmp_path / "runs-area" / "design"), cds=CDS, commit=commit)

    assert _markers(tmp_path) == []


@pytest.mark.asyncio
async def test_lineardesign_runs_nothing_from_a_clone_that_is_not_at_the_pinned_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def other_commit(_context: Any, *arguments: str) -> str:
        if arguments[0] == "clone":
            (Path(arguments[-1]) / "lineardesign").write_text("#!/bin/sh\n", encoding="utf-8")
        return "f" * 40 + "\n" if arguments[-2:] == ("rev-parse", "HEAD") else ""

    monkeypatch.delenv(lineardesign.ENV_CHECKOUT_DIR, raising=False)
    monkeypatch.setattr(LinearDesignOptimizeNode, "_git", staticmethod(other_commit))
    context = RunnerContext(tmp_path / "runs-area" / "design")

    with pytest.raises(RuntimeError, match="not at the pinned commit abc1234; nothing in it was run"):
        await LinearDesignOptimizeNode().run(context=context, cds=CDS, commit="abc1234")

    assert context.commands == []


def _installed(root: Path) -> Path:
    folder = root / "LinearDesign install"
    (folder / "bin").mkdir(parents=True)
    (folder / "lineardesign").write_text(STAND_IN_LINEARDESIGN, encoding="utf-8", newline="\n")
    (folder / "lineardesign").chmod(0o755)
    (folder / "bin" / "LinearDesign_2D").write_text("built\n", encoding="utf-8", newline="\n")
    return folder


@pytest.mark.asyncio
async def test_lineardesign_uses_an_installed_folder_outside_the_workspace_through_the_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed = _installed(tmp_path / "opt")
    monkeypatch.setenv(lineardesign.ENV_CHECKOUT_DIR, str(installed))
    node_dir = _step_output(tmp_path / "workspace", "lineardesign_optimize").parent
    context = RunnerContext(node_dir, execute=BASH is not None)

    fasta, _report = await LinearDesignOptimizeNode().run(context=context, cds=CDS, lambda_param=2.0)

    binary = installed.resolve() / "lineardesign"
    protein = (node_dir / "protein.fasta").resolve()
    assert context.commands[0]["cmd"] == f"{shlex.join([str(binary), '--lambda', '2.0'])} < {shlex.quote(str(protein))}"
    assert context.commands[0]["cwd"] == installed.resolve()
    assert Path(fasta).read_text(encoding="utf-8").splitlines() == [">seq1", "ATGAACGATACGGAGGCGATC"]
    if BASH is not None:
        assert (installed / "lineardesign_stdin.txt").read_text(encoding="utf-8") == ">protein\nMNDTEAI\n"


LINEARDESIGN_FOLDERS_REFUSED = {
    "a relative name": (lambda root, step: Path("LinearDesign"), "not an absolute path"),
    "a folder that does not exist": (lambda root, step: root / "missing", "not an existing folder"),
    "a file": (lambda root, step: root / "opt" / "LinearDesign install" / "lineardesign", "not an existing folder"),
    "a folder of the step": (lambda root, step: step / "LinearDesign", "inside the BioNodulo workspace or a run folder"),
    "a folder of the run": (lambda root, step: step.parent / "LinearDesign", "inside the BioNodulo workspace"),
    "a folder of the workspace": (lambda root, step: root / "workspace" / "tools", "inside the BioNodulo workspace"),
}


@pytest.mark.parametrize("case", sorted(LINEARDESIGN_FOLDERS_REFUSED))
@pytest.mark.asyncio
async def test_lineardesign_refuses_a_folder_a_workflow_can_write_or_that_is_not_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    make, reason = LINEARDESIGN_FOLDERS_REFUSED[case]
    _installed(tmp_path / "opt")
    step = _step_output(tmp_path / "workspace", "lineardesign_optimize").parent
    for folder in (step / "LinearDesign", step.parent / "LinearDesign", tmp_path / "workspace" / "tools"):
        folder.mkdir(parents=True)
        (folder / "lineardesign").write_text(STAND_IN_LINEARDESIGN, encoding="utf-8", newline="\n")
    monkeypatch.setenv(lineardesign.ENV_CHECKOUT_DIR, str(make(tmp_path, step)))
    context = RunnerContext(step)

    with pytest.raises(NodeConfigError, match=reason):
        await LinearDesignOptimizeNode().run(context=context, cds=CDS)

    assert context.commands == []


@pytest.mark.asyncio
async def test_lineardesign_without_a_command_runner_uses_the_engines_runner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    """A bare call without the engine's context still starts LinearDesign through the engine's process runner."""
    seen: list[dict[str, Any]] = []

    async def runner(cmd: str | list[str], **kwargs: Any) -> dict[str, Any]:
        seen.append({"cmd": cmd, **kwargs})
        Path(kwargs["stdout_path"]).write_text(README_STDOUT, encoding="utf-8")
        return {"returncode": 0}

    installed = _installed(tmp_path / "opt")
    monkeypatch.setenv(lineardesign.ENV_CHECKOUT_DIR, str(installed))
    monkeypatch.setattr(lineardesign, "run_subprocess", runner)
    node_dir = tmp_path / "runs-area" / "design"
    node_dir.mkdir(parents=True)

    await LinearDesignOptimizeNode().run(context=SimpleNamespace(node_dir=node_dir), cds=CDS)

    assert len(seen) == 1 and seen[0]["cwd"] == installed.resolve()


# --- bellavista_prepare ---------------------------------------------------------------------------------------------

def _bellavista_inputs(output: Path, folder: Path, **values: Any) -> dict[str, Any]:
    return {
        "technology": "Xenium",
        "images": [str(folder / "bellavista.bash"), str(folder / "mosaic z1.ome.tif")],
        "plot_transcripts": True,
        "transcript_filename": str(folder / "config.json"),
        "plot_cell_seg": True,
        "cell_segmentation": str(folder / "numpy.py"),
        "output": _posix(output),
        **values,
    }


def _bellavista_helper(root: Path, log: Path) -> Path:
    helper = root / "galaxy tools" / "bellavista.bash"
    helper.parent.mkdir(parents=True, exist_ok=True)
    helper.write_text(
        f"pwd > {shlex.quote(_posix(log))}\nfind . -type f | sort >> {shlex.quote(_posix(log))}\n",
        encoding="utf-8", newline="\n",
    )
    return helper.resolve()


BELLAVISTA_SCRIPT_REFUSED = {
    "the declared default": ("bellavista.bash", "needs the helper script bellavista.bash"),
    "empty": ("", "needs the helper script bellavista.bash"),
    "a relative name": ("./bellavista.bash", "not an absolute path"),
    "a name in a sub-folder": ("tools/bellavista.bash", "not an absolute path"),
}


@pytest.mark.parametrize("case", sorted(BELLAVISTA_SCRIPT_REFUSED))
def test_bellavista_without_a_helper_set_up_outside_refuses_before_any_command(
    registry: NodeRegistry, tmp_path: Path, case: str,
) -> None:
    value, message = BELLAVISTA_SCRIPT_REFUSED[case]
    output = _step_output(tmp_path / "workspace", "bellavista_prepare")
    with pytest.raises(NodeConfigError, match=message):
        render_command_for_run(
            _node(registry, "bellavista_prepare"), _bellavista_inputs(output, tmp_path, script_path=value)
        )


def test_bellavista_refuses_a_helper_where_a_workflow_can_write(registry: NodeRegistry, tmp_path: Path) -> None:
    output = _step_output(tmp_path / "workspace", "bellavista_prepare")
    planted = output / "input" / "bellavista.bash"
    planted.parent.mkdir(parents=True)
    planted.write_text("touch MARKER\n", encoding="utf-8")
    with pytest.raises(NodeConfigError, match="inside the BioNodulo workspace or a run folder"):
        render_command_for_run(
            _node(registry, "bellavista_prepare"), _bellavista_inputs(output, tmp_path, script_path=str(planted))
        )


def test_bellavista_stages_every_input_in_its_own_folder_under_names_it_chooses(
    registry: NodeRegistry, tmp_path: Path,
) -> None:
    output = _step_output(tmp_path / "workspace", "bellavista_prepare")
    helper = _bellavista_helper(tmp_path, tmp_path / "log.txt")
    node = _node(registry, "bellavista_prepare")
    inputs = _bellavista_inputs(output, tmp_path / "in", script_path=str(helper), plot_nuclear_seg=True,
                                nuclear_segmentation="../../config_orig.json", technology="MERSCOPE",
                                um_to_px_transform="BellaVista_output")
    command, _shown = render_command_for_run(node, inputs)
    targets = [shlex.split(part)[-1] for part in command.split(" && ") if part.startswith("cp ")]
    assert targets == [
        f"{_posix(output)}/input/data/transcripts.json",
        f"{_posix(output)}/input/data/image_1.bash",
        f"{_posix(output)}/input/data/image_2.ome.tif",
        f"{_posix(output)}/input/data/cell_segmentation.py",
        f"{_posix(output)}/input/data/nuclear_segmentation.json",
        f"{_posix(output)}/input/data/micron_to_mosaic_pixel_transform.csv",
        f"{_posix(output)}/input/config_orig.json",
    ]
    assert f"bash {shlex.quote(str(helper))}" in command


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_bellavista_input_named_like_the_helper_never_runs_and_the_helper_sees_the_staged_inputs(
    registry: NodeRegistry, tmp_path: Path,
) -> None:
    folder = tmp_path / "in"
    folder.mkdir()
    marker = tmp_path / "MARKER"
    for name in ("bellavista.bash", "mosaic z1.ome.tif", "config.json", "numpy.py"):
        (folder / name).write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8", newline="\n")
    output = _step_output(tmp_path / "workspace", "bellavista_prepare")
    log = tmp_path / "log.txt"
    helper = _bellavista_helper(tmp_path, log)
    inputs = {**_bellavista_inputs(output, folder, script_path=str(helper), config=True), "output": _msys(output)}
    command, _shown = render_command_for_run(_node(registry, "bellavista_prepare"), inputs)

    ran = _in_a_shell(command, output.parent, _stand_in_bin(tmp_path, {}))

    assert ran.returncode == 0, ran.stderr
    assert _markers(tmp_path) == []
    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[0].endswith("/bellavista_prepare/input")
    assert lines[1:] == [
        "./config.json", "./config_orig.json", "./data/cell_segmentation.py", "./data/image_1.bash",
        "./data/image_2.ome.tif", "./data/transcripts.json",
    ]
    config = (output / "input" / "config.json").read_text(encoding="utf-8")
    assert '"images":["data/image_1.bash","data/image_2.ome.tif"]' in config
    assert (output / "bellavista.tar.gz").is_file()


def test_bellavista_honest_inputs_keep_their_extensions_and_their_order(registry: NodeRegistry, tmp_path: Path) -> None:
    node = _node(registry, "bellavista_prepare")
    payload = node._config_payload({
        "technology": "MERSCOPE",
        "images": ["mosaic_DAPI_z0.tif", "mosaic PolyT z3.ome.tiff", "a.b.c.tif"],
        "transcript_filename": "detected_transcripts.parquet",
        "cell_segmentation": "cell_boundaries.parquet",
        "um_to_px_transform": "micron.csv",
    })
    assert payload["data_folder"] == "./"
    assert payload["input_files"] == {
        "images": ["data/image_1.tif", "data/image_2.ome.tiff", "data/image_3.b.c.tif"],
        "cell_segmentation": "data/cell_segmentation.parquet",
        "um_to_px_transform": "data/micron_to_mosaic_pixel_transform.csv",
        "transcript_filename": "data/transcripts.parquet",
        "z_plane": 0,
    }


# --- the app's own scripts: by their absolute path, never "python -m" -----------------------------------------------

OWN_SCRIPT_CASES = {
    "ivar_removereads": (
        {"input_bam": "in.bam", "variants_tsv": "v.tsv", "input_bed": "p.bed", "output": "/work/ivar_removereads"},
        "ivar_complete_mask.py",
    ),
    "ivar_variants": (
        {"input_bam": "in.bam", "ref": "ref.fa", "output_format": "vcf", "output": "/work/ivar_variants"},
        "ivar_variants_to_vcf.py",
    ),
    "pangenome_gene": ({"annotations": ["a.gff", "b.gff"], "output": "/work/pangenome_gene"}, "pangenome_gene_plot.py"),
    "pangenome_stats": ({"graph": "graph.gfa", "output": "/work/pangenome_stats"}, "pangenome_stats_summary.py"),
}


@pytest.mark.parametrize("node_id", sorted(OWN_SCRIPT_CASES))
def test_the_apps_own_script_is_started_by_its_absolute_path(registry: NodeRegistry, node_id: str) -> None:
    inputs, name = OWN_SCRIPT_CASES[node_id]
    command = _node(registry, node_id).render_command(inputs)
    position = command.index("python")
    assert command[position + 1] == str(script_path(name))
    assert Path(command[position + 1]).is_absolute() and Path(command[position + 1]).is_file()
    assert "-m" not in command
    assert not any("bionodulo.nodes.scripts" in word for word in command)


@pytest.mark.parametrize(
    "name",
    ["ivar_complete_mask.py", "ivar_variants_to_vcf.py", "pangenome_gene_plot.py", "pangenome_stats_summary.py"],
)
def test_a_module_planted_in_the_working_folder_is_not_imported_by_the_script(tmp_path: Path, name: str) -> None:
    """Real Python: the working folder holds a planted bionodulo package and stdlib-named modules."""
    work = tmp_path / "work"
    for module in (*_imported_modules(script_path(name).read_text(encoding="utf-8")), "bionodulo"):
        _plant_module(work, module, tmp_path / f"MARKER-{module}")
    (work / "bionodulo").mkdir()
    (work / "bionodulo" / "__init__.py").write_text(
        f"open({str(tmp_path / 'MARKER-package')!r}, 'w').close()\n", encoding="utf-8"
    )
    env = {**_tool_environment(None), "PYTHONPATH": str(Path(script_path(name)).parents[3])}

    started = subprocess.run([PY, str(script_path(name)), "--help"], cwd=work, env=env, capture_output=True,
                             text=True, timeout=60)
    assert started.returncode == 0, started.stderr
    assert _markers(tmp_path) == []

    # The control: "python -m" from the same folder imports the planted package.
    module = "bionodulo.nodes.scripts." + name.removesuffix(".py")
    subprocess.run([PY, "-m", module, "--help"], cwd=work, env=env, capture_output=True, text=True, timeout=60)
    assert _markers(tmp_path)


def test_the_ivar_mask_script_by_path_does_what_the_module_did(tmp_path: Path) -> None:
    from bionodulo.nodes.scripts.ivar_complete_mask import complete_mask_file

    for folder in ("by_path", "by_function"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "masked.txt").write_text("p1_LEFT\n", encoding="utf-8")
        (tmp_path / folder / "info.tsv").write_text("p1_LEFT\tp1_RIGHT\np2_LEFT\tp2_RIGHT\n", encoding="utf-8")
    subprocess.run([PY, str(script_path("ivar_complete_mask.py")), "masked.txt", "info.tsv"],
                   cwd=tmp_path / "by_path", check=True, timeout=60)
    complete_mask_file(tmp_path / "by_function" / "masked.txt", tmp_path / "by_function" / "info.tsv")
    assert (tmp_path / "by_path" / "masked.txt").read_text() == (tmp_path / "by_function" / "masked.txt").read_text()


# --- "python -c" started as its own process: PYTHONSAFEPATH=1 for that node's command --------------------------------

def _sv_stats_inputs() -> dict[str, Any]:
    return {"sv_vcf": "calls.vcf.gz", "reference": "ref.fa", "output": "/work/sv_stats"}


ENV_CASES: dict[str, dict[str, Any]] = {
    "nanoplot": {"fastq": ["reads.fastq.gz"], "output": "/work/nanoplot"},
    "sbol_design_import": {"sbol_file": "design.ttl", "output": "/work/sbol_design_import"},
    "sv_stats": _sv_stats_inputs(),
}


@pytest.mark.parametrize("node_id", sorted(ENV_CASES))
def test_python_c_nodes_set_pythonsafepath_for_their_command_only(registry: NodeRegistry, node_id: str) -> None:
    node = _node(registry, node_id)
    command = node.render_command(ENV_CASES[node_id])
    assert command[:3] == ["python", "-u", "-c"]
    assert command[3].startswith(PYTHON_WITHOUT_WORKING_FOLDER)
    assert node.SHELL is False
    assert node.ENV_VARS == {"PYTHONSAFEPATH": "1"}
    assert _tool_environment(dict(node.ENV_VARS))["PYTHONSAFEPATH"] == "1"


@pytest.mark.skipif(not SAFEPATH_HONOURED, reason="PYTHONSAFEPATH needs Python 3.11 or later")
@pytest.mark.parametrize("node_id", sorted(ENV_CASES))
def test_a_module_planted_in_the_working_folder_is_not_imported_by_python_c(
    registry: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    node = _node(registry, node_id)
    command = node.render_command(ENV_CASES[node_id])
    source = command[3]
    work = tmp_path / "work"
    modules = _imported_modules(source)
    assert modules
    for module in modules:
        _plant_module(work, module, tmp_path / f"MARKER-{module}")

    subprocess.run([PY, *command[1:]], cwd=work, env=_tool_environment(dict(node.ENV_VARS)), capture_output=True,
                   timeout=60)
    assert _markers(tmp_path) == []

    # The control: the same process without the variable and without the first lines of the code imports the
    # planted module.
    unguarded = ["-c", source.removeprefix(PYTHON_WITHOUT_WORKING_FOLDER), *command[4:]]
    subprocess.run([PY, *unguarded], cwd=work, env=_tool_environment(None), capture_output=True, timeout=60)
    assert _markers(tmp_path)


def test_python_c_nodes_keep_their_arguments(registry: NodeRegistry) -> None:
    command = _node(registry, "sv_stats").render_command(_sv_stats_inputs())
    assert command[4:] == ["calls.vcf.gz", "ref.fa", "/work/sv_stats/stats_json.json", "/work/sv_stats/stats_plot.png",
                           "50", "0"]


AMRFINDER_INPUTS = {
    "database": "/db/amrfinderplus/V4", "database_name": "V4", "input_select": "nucleotide",
    "nucleotide_input": "genome.fna", "add_version_columns": True, "output": "out",
}


@pytest.mark.skipif(BASH is None or not SAFEPATH_HONOURED, reason="needs a POSIX shell and Python 3.11 or later")
def test_amrfinderplus_version_columns_do_not_import_a_planted_module(registry: NodeRegistry, tmp_path: Path) -> None:
    node = _node(registry, "amrfinderplus")
    command, _shown = render_command_for_run(node, dict(AMRFINDER_INPUTS))
    assert "&& PYTHONSAFEPATH=1 python -u -c " in command
    work = tmp_path / "work"
    (work / "out").mkdir(parents=True)
    (work / "out" / "amrfinderplus_report.tsv").write_text("Gene\tClass\nblaZ\tBETA\n", encoding="utf-8")
    _plant_module(work, "pathlib", tmp_path / "MARKER-pathlib")
    bin_folder = _stand_in_bin(tmp_path, {"amrfinder": "exit 0\n", "python": _python_stand_in()})

    ran = _in_a_shell(command, work, bin_folder)

    assert ran.returncode == 0, ran.stderr
    assert _markers(tmp_path) == []
    assert (work / "out" / "amrfinderplus_report.tsv").read_text(encoding="utf-8").splitlines() == [
        "Gene\tClass\tDatabase version\tTool version", f"blaZ\tBETA\tV4\t{node.VERSION}",
    ]
    unguarded = command.replace("PYTHONSAFEPATH=1 python -u ", "python ").replace(PYTHON_WITHOUT_WORKING_FOLDER, "")
    _in_a_shell(unguarded, work, bin_folder)
    assert _markers(tmp_path)


ARTIC_REPORT = 'chrom,QueryName,CoverageAmplicon\r\nMN908947.3,"read,1",2\r\n'


@pytest.mark.skipif(BASH is None or not SAFEPATH_HONOURED, reason="needs a POSIX shell and Python 3.11 or later")
def test_artic_minion_converts_its_report_without_importing_a_planted_module(
    registry: NodeRegistry, tmp_path: Path,
) -> None:
    """artic_minion runs in the step's own folder, which artic fills, so its ``python -c`` needs the guard."""
    node = _node(registry, "artic_minion")
    model = tmp_path / "model"
    model.mkdir()
    inputs = {"read_file": "reads.fastq.gz", "sample_name": "s1", "fetch": "yes", "scheme_name": "nCoV-2019",
              "scheme_version": "V3", "model_source": "datatable", "model": _posix(model), "output": "/work/step"}
    command, _shown = render_command_for_run(node, dict(inputs))
    assert "&& PYTHONSAFEPATH=1 python -u -c " in command
    work = tmp_path / "work"
    work.mkdir()
    _plant_module(work, "csv", tmp_path / "MARKER-csv")
    artic = f"printf '%s' {shlex.quote(ARTIC_REPORT)} > s1.alignreport.csv && : > s1.fail.vcf\n"
    bin_folder = _stand_in_bin(tmp_path, {"artic": artic, "bgzip": "exit 0\n", "python": _python_stand_in()})

    ran = _in_a_shell(command, work, bin_folder)

    assert ran.returncode == 0, ran.stderr
    assert _markers(tmp_path) == []
    assert (work / "s1.alignreport.tsv").read_text(encoding="utf-8").splitlines() == [
        "chrom\tQueryName\tCoverageAmplicon", "MN908947.3\tread,1\t2",
    ]
    unguarded = command.replace("PYTHONSAFEPATH=1 python -u ", "python ").replace(PYTHON_WITHOUT_WORKING_FOLDER, "")
    _in_a_shell(unguarded, work, bin_folder)
    assert _markers(tmp_path)


VCF_COMPARISON_INPUTS = {"vcf_a": "truth.vcf.gz", "vcf_b": "calls.vcf.gz", "reference": "ref.fa", "output": "out dir"}


def test_vcf_comparison_passes_its_three_paths_to_python_and_runs_nothing_after_it(registry: NodeRegistry) -> None:
    script = _node(registry, "vcf_comparison").render_command(dict(VCF_COMPARISON_INPUTS))[2]
    assert ("PYTHONSAFEPATH=1 python -u - 'out dir'/vcfeval/summary.txt 'out dir/comparison.json' "
            f"'out dir/venn_plot.png' <<'PY'\n{PYTHON_WITHOUT_WORKING_FOLDER}") in script
    assert script.endswith("\nPY")


# --- scripts a node writes into its folder and runs there ------------------------------------------------------------

def _anndata_export_inputs(out: Path) -> dict[str, Any]:
    return {"input": "data.h5ad", "output": _posix(out)}


def _anndata_import_inputs(out: Path) -> dict[str, Any]:
    return {"file_format": "tabular", "input": "matrix.tsv", "output": _posix(out)}


def _anndata_inspect_inputs(out: Path) -> dict[str, Any]:
    return {"input": "data.h5ad", "inspect": "general", "output": _posix(out)}


def _anndata2ri_inputs(out: Path) -> dict[str, Any]:
    return {"input_object": "data.rds", "output": _posix(out)}


def _celltypist_inputs(out: Path) -> dict[str, Any]:
    return {"adata": "data.h5ad", "model_source": "cached", "cached_model": "Immune_All_High_v1",
            "dotplot_generate": "no", "output": _posix(out)}


def _modify_loom_inputs(out: Path) -> dict[str, Any]:
    return {"operation": "import", "file_type": "ad", "anndata": "data.h5ad", "output": _posix(out)}


HEREDOC_CASES = {
    "anndata2ri": (_anndata2ri_inputs, "anndata2ri_convert.py"),
    "anndata_export": (_anndata_export_inputs, "anndata_export.py"),
    "anndata_import": (_anndata_import_inputs, "anndata_import.py"),
    "anndata_inspect": (_anndata_inspect_inputs, "anndata_inspect.py"),
    "celltypist": (_celltypist_inputs, "celltypist_annotate.py"),
    "modify_loom": (_modify_loom_inputs, "modify_loom_import.py"),
}
_HEREDOC_RE = re.compile(r"cat > \"\$script_folder/(\S+)\" <<'PY' && [^\n]*\n(.*)\nPY$", re.S)


def _written_script(command: str) -> tuple[str, str]:
    match = _HEREDOC_RE.search(command)
    assert match is not None
    return match.group(1), match.group(2)


@pytest.mark.parametrize("node_id", sorted(HEREDOC_CASES))
def test_a_written_script_starts_with_pythonsafepath_and_is_not_named_like_its_imports(
    registry: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    make_inputs, name = HEREDOC_CASES[node_id]
    command, _shown = render_command_for_run(_node(registry, node_id), make_inputs(tmp_path / node_id))
    script_name, body = _written_script(command)
    assert script_name == name
    assert command.endswith(f'PYTHONSAFEPATH=1 python "$script_folder/{name}"\n{body}\nPY')
    assert Path(name).stem not in _imported_modules(body)


def test_anndata_manipulate_starts_its_prepared_script_with_pythonsafepath(registry: NodeRegistry) -> None:
    inputs = {"input": "a.h5ad", "output": "/work/am", "_script_folder": ".anndata_manipulate-abcd1234"}
    command = _node(registry, "anndata_manipulate").render_command(inputs)
    assert command.endswith(
        "&& PYTHONSAFEPATH=1 python .anndata_manipulate-abcd1234/anndata_manipulate.py "
        ".anndata_manipulate-abcd1234/anndata_manipulate.json"
    )


@pytest.mark.skipif(BASH is None or not SAFEPATH_HONOURED, reason="needs a POSIX shell and Python 3.11 or later")
@pytest.mark.parametrize("node_id", sorted(HEREDOC_CASES))
def test_a_written_script_does_not_import_a_module_planted_next_to_it(
    registry: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    make_inputs, _name = HEREDOC_CASES[node_id]
    out = tmp_path / "work" / node_id
    command, _shown = render_command_for_run(_node(registry, node_id), make_inputs(out))
    _script_name, body = _written_script(command)
    for module in _imported_modules(body):
        _plant_module(out, module, tmp_path / f"MARKER-{module}")
    for name in ("matrix.tsv", "data.h5ad"):
        (tmp_path / "work" / name).write_text("x\n", encoding="utf-8")
    bin_folder = _stand_in_bin(tmp_path, {"python": _python_stand_in(), "gzip": "exit 0\n"})

    _in_a_shell(command, tmp_path / "work", bin_folder)
    assert _markers(tmp_path) == []

    # The control: the script written into the step folder itself and started there without the variable.
    _in_a_shell(command.replace("$script_folder/", "").replace("PYTHONSAFEPATH=1 ", ""), tmp_path / "work",
                bin_folder)
    assert _markers(tmp_path)


def test_the_old_celltypist_script_name_imported_the_script_instead_of_the_package(
    registry: NodeRegistry, tmp_path: Path,
) -> None:
    """Real Python, a stand-in celltypist package: under its old name the script shadows the package it imports."""
    command, _shown = render_command_for_run(_node(registry, "celltypist"), _celltypist_inputs(tmp_path / "x"))
    _script_name, body = _written_script(command)
    imports = "\n".join(line for line in body.splitlines() if line.startswith(("import ", "from "))) + "\nprint('ok')\n"
    assert "import celltypist\nfrom celltypist import models" in imports
    site = tmp_path / "site"
    for package in ("celltypist", "scanpy"):
        (site / package).mkdir(parents=True)
        (site / package / "__init__.py").write_text("", encoding="utf-8")
    (site / "celltypist" / "models.py").write_text("", encoding="utf-8")
    env = {**_tool_environment(None), "PYTHONPATH": str(site)}
    for name in ("celltypist.py", "celltypist_annotate.py"):
        (tmp_path / name.removesuffix(".py")).mkdir()
        (tmp_path / name.removesuffix(".py") / name).write_text(imports, encoding="utf-8")

    old = subprocess.run([PY, "celltypist.py"], cwd=tmp_path / "celltypist", env=env, capture_output=True, text=True,
                         timeout=60)
    new = subprocess.run([PY, "celltypist_annotate.py"], cwd=tmp_path / "celltypist_annotate", env=env,
                         capture_output=True, text=True, timeout=60)

    assert old.returncode != 0 and "cannot import name 'models'" in old.stderr
    assert new.returncode == 0 and new.stdout.strip() == "ok", new.stderr


SCRIPT_NODE_CASES = {
    "cell2location": {"visium_adata": "/data/visium.h5ad", "scrna_adata": "/data/ref.h5ad", "cell_type_key": "type"},
    "esmfold_predict": {"fasta": "/data/proteins.fasta"},
    "scanpy_spatial": {"adata": "/data/a.h5ad"},
    "scanpy_umap": {"matrix_h5": "/data/m.h5"},
    "squidpy": {"visium_path": "/data/outs"},
    "squidpy_qc": {"visium_path": "/data/outs"},
}


@pytest.mark.parametrize("node_id", sorted(SCRIPT_NODE_CASES))
def test_a_prepared_script_runs_with_pythonsafepath(registry: NodeRegistry, tmp_path: Path, node_id: str) -> None:
    node = _node(registry, node_id)
    command = node.render_command({**SCRIPT_NODE_CASES[node_id], "output": str(tmp_path / node_id)})
    assert command[0] == "python" and Path(command[1]).is_absolute() and len(command) == 2
    assert node.ENV_VARS == {"PYTHONSAFEPATH": "1"}
    assert Path(command[1]).stem not in _imported_modules(Path(command[1]).read_text(encoding="utf-8"))


@pytest.mark.skipif(not SAFEPATH_HONOURED, reason="PYTHONSAFEPATH needs Python 3.11 or later")
@pytest.mark.parametrize("node_id", sorted(SCRIPT_NODE_CASES))
def test_a_prepared_script_does_not_import_a_module_planted_next_to_it(
    registry: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    node = _node(registry, node_id)
    command = node.render_command({**SCRIPT_NODE_CASES[node_id], "output": str(tmp_path / "step" / node_id)})
    script = Path(command[1])
    for module in _imported_modules(script.read_text(encoding="utf-8")):
        _plant_module(script.parent, module, tmp_path / f"MARKER-{module}")

    subprocess.run([PY, str(script)], cwd=script.parent, env=_tool_environment(dict(node.ENV_VARS)),
                   capture_output=True, timeout=60)
    assert _markers(tmp_path) == []

    subprocess.run([PY, str(script)], cwd=script.parent, env=_tool_environment(None), capture_output=True, timeout=60)
    assert _markers(tmp_path)


# --- HyPhy: the installed library, never a "res" folder or a .hyphyinit in the step folder ----------------------------

# Emulates how HyPhy 2.5 chooses its library (getLibraryPath and the LIBPATH= argument in src/mains/unix.cpp):
# LIBPATH= wins, then HYPHY_PATH, then a folder "res" in the current folder, then the library it was built with.
# And how main() in the same file runs a .hyphyinit before the analysis, whatever LIBPATH= says: baseDir (the current
# folder, or USEPATH=) plus "/.hyphyinit", failing that baseArgDir (the current folder, or BASEPATH=) plus
# ".hyphyinit". HyPhy reads it as batch language; the stand-in runs it as shell text.
STAND_IN_HYPHY = """library="$(dirname "$0")/../share/hyphy/"
[ -d res ] && library="$PWD/res/"
[ -n "$HYPHY_PATH" ] && [ -d "$HYPHY_PATH" ] && library="$HYPHY_PATH/"
base="$PWD/"
base_argument="$PWD/"
arguments=""
for argument in "$@"; do
  case "$argument" in
    LIBPATH=*) library="${argument#LIBPATH=}" ;;
    USEPATH=*) base="${argument#USEPATH=}" ;;
    BASEPATH=*) base_argument="${argument#BASEPATH=}" ;;
    *) arguments="$arguments|$argument" ;;
  esac
done
if [ -f "$base/.hyphyinit" ]; then sh "$base/.hyphyinit"
elif [ -f "${base_argument}.hyphyinit" ]; then sh "${base_argument}.hyphyinit"
fi
printf '%s\\n%s\\n' "$library" "$arguments" > "$HYPHY_LOG"
sh "$library/TemplateBatchFiles/files.lst"
"""


def _hyphy_install(root: Path) -> Path:
    """A stand-in HyPhy: bin/hyphy and share/hyphy/TemplateBatchFiles/files.lst, as the conda package lays it out."""
    bin_folder = _stand_in_bin(root / "hyphy", {"hyphy": STAND_IN_HYPHY})
    library = root / "hyphy" / "share" / "hyphy" / "TemplateBatchFiles"
    library.mkdir(parents=True)
    (library / "files.lst").write_text("true\n", encoding="utf-8", newline="\n")
    return bin_folder


def _planted_library(step: Path, marker: Path) -> None:
    library = step / "res" / "TemplateBatchFiles"
    library.mkdir(parents=True)
    (library / "files.lst").write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8", newline="\n")


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_the_stand_in_hyphy_takes_a_res_folder_as_hyphy_does(tmp_path: Path) -> None:
    """The control: started as the node used to start it, HyPhy would read the planted library."""
    step = tmp_path / "step"
    marker = tmp_path / "MARKER"
    _planted_library(step, marker)
    log = tmp_path / "hyphy.log"
    ran = _in_a_shell("hyphy CPU=4 absrel --alignment ./input.fasta", step, _hyphy_install(tmp_path),
                      HYPHY_LOG=str(log))
    assert ran.returncode == 0, ran.stderr
    assert marker.exists()


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_hyphy_absrel_names_the_installed_library_and_never_reads_a_planted_one(
    registry: NodeRegistry, tmp_path: Path,
) -> None:
    step = tmp_path / "step"
    marker = tmp_path / "MARKER"
    _planted_library(step, marker)
    (step / "absrel").write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8")
    (tmp_path / "in.fa").write_text(">a\nATG\n", encoding="utf-8")
    log = tmp_path / "hyphy.log"
    command, _shown = render_command_for_run(
        _node(registry, "hyphy_absrel"), {"input_file": _msys(tmp_path / "in.fa"), "output": "out"}
    )
    (step / "out").mkdir()
    (step / "out" / "absrel_output.json").write_text("{}", encoding="utf-8")

    ran = _in_a_shell(command, step, _hyphy_install(tmp_path), HYPHY_LOG=str(log))

    assert ran.returncode == 0, ran.stderr
    assert not marker.exists()
    library, arguments = log.read_text(encoding="utf-8").splitlines()
    assert library.endswith("/hyphy/bin/../share/hyphy/")
    assert arguments.startswith("|CPU=4|absrel|--alignment|./input.fasta|")


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_hyphy_absrel_honours_hyphy_path_and_stops_without_a_library(registry: NodeRegistry, tmp_path: Path) -> None:
    step = tmp_path / "step"
    (step / "out").mkdir(parents=True)
    (step / "out" / "absrel_output.json").write_text("{}", encoding="utf-8")
    (tmp_path / "in.fa").write_text(">a\nATG\n", encoding="utf-8")
    command, _shown = render_command_for_run(
        _node(registry, "hyphy_absrel"), {"input_file": _msys(tmp_path / "in.fa"), "output": "out"}
    )
    bin_folder = _hyphy_install(tmp_path)
    own = tmp_path / "own library"
    (own / "TemplateBatchFiles").mkdir(parents=True)
    (own / "TemplateBatchFiles" / "files.lst").write_text("true\n", encoding="utf-8", newline="\n")
    log = tmp_path / "hyphy.log"

    ran = _in_a_shell(command, step, bin_folder, HYPHY_LOG=str(log), HYPHY_PATH=_msys(own))
    assert ran.returncode == 0, ran.stderr
    assert log.read_text(encoding="utf-8").splitlines()[0] == f"{_msys(own)}/"

    log.unlink()
    for relative in ("", "relative/library"):
        ran = _in_a_shell(command, step, bin_folder, HYPHY_LOG=str(log), HYPHY_PATH=relative or _msys(tmp_path))
        assert ran.returncode == 1
        assert "HyPhy's installed library was not found" in ran.stderr
        assert not log.exists()


def test_hyphy_library_lookup_is_text_the_node_wrote(registry: NodeRegistry) -> None:
    from bionodulo.nodes.builtin.hyphy_family.absrel import HYPHY_INIT_CHECK, HYPHY_LIBRARY

    command = _node(registry, "hyphy_absrel").render_command({"input_file": "a.fa", "output": "/w/out"})
    assert command.startswith(HYPHY_LIBRARY + " && ")
    assert f' && {HYPHY_INIT_CHECK} && hyphy "LIBPATH=$hyphy_library/" CPU=4 absrel ' in command


def _planted_init(step: Path, marker: Path) -> None:
    step.mkdir(parents=True, exist_ok=True)
    (step / ".hyphyinit").write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8", newline="\n")


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_the_stand_in_hyphy_runs_a_hyphyinit_as_hyphy_does_whatever_libpath_says(tmp_path: Path) -> None:
    """The control: started with the installed library named, HyPhy would still run the planted .hyphyinit."""
    step = tmp_path / "step"
    marker = tmp_path / "MARKER"
    _planted_init(step, marker)
    bin_folder = _hyphy_install(tmp_path)
    library = _msys(tmp_path / "hyphy" / "share" / "hyphy")
    ran = _in_a_shell(f'hyphy "LIBPATH={library}/" CPU=4 absrel --alignment ./input.fasta', step, bin_folder,
                      HYPHY_LOG=str(tmp_path / "hyphy.log"))
    assert ran.returncode == 0, ran.stderr
    assert marker.exists()


def _hyphy_step(
    registry: NodeRegistry, tmp_path: Path, node_id: str, monkeypatch: pytest.MonkeyPatch,
) -> tuple[str, Path]:
    """The rendered command of ``node_id`` with honest inputs, and its step folder."""
    step = tmp_path / "step"
    (step / "out").mkdir(parents=True)
    if node_id == "hyphy_absrel":
        (tmp_path / "in.fa").write_text(">a\nATG\n", encoding="utf-8")
        (step / "out" / "absrel_output.json").write_text("{}", encoding="utf-8")
        inputs: dict[str, Any] = {"input_file": _msys(tmp_path / "in.fa"), "output": "out"}
    else:
        batch = tmp_path / "galaxy tools" / "strike-ambigs.bf"
        batch.parent.mkdir()
        batch.write_text("x", encoding="utf-8")
        monkeypatch.delenv("HYPHY_STRIKE_AMBIGS_BF", raising=False)
        inputs = {**STRIKE_INPUTS, "batch_file": str(batch), "output": "out"}
    command, _shown = render_command_for_run(_node(registry, node_id), inputs)
    return command, step


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", ["hyphy_absrel", "hyphy_strike_ambigs"])
@pytest.mark.parametrize("planted", ["a file", "a folder"])
def test_hyphy_stops_before_it_starts_when_the_step_folder_holds_a_hyphyinit(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str, planted: str,
) -> None:
    command, step = _hyphy_step(registry, tmp_path, node_id, monkeypatch)
    marker = tmp_path / "MARKER"
    if planted == "a file":
        _planted_init(step, marker)
    else:
        (step / ".hyphyinit").mkdir()
    log = tmp_path / "hyphy.log"

    ran = _in_a_shell(command, step, _hyphy_install(tmp_path), HYPHY_LOG=str(log))

    assert ran.returncode == 1
    assert "HyPhy would run .hyphyinit from its working folder" in ran.stderr
    assert not marker.exists()
    assert not log.exists()


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", ["hyphy_absrel", "hyphy_strike_ambigs"])
def test_hyphy_runs_when_the_step_folder_holds_no_hyphyinit(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    command, step = _hyphy_step(registry, tmp_path, node_id, monkeypatch)
    (step / "hyphyinit").write_text("x", encoding="utf-8")
    (step / "input.hyphyinit").write_text("x", encoding="utf-8")
    log = tmp_path / "hyphy.log"

    ran = _in_a_shell(command, step, _hyphy_install(tmp_path), HYPHY_LOG=str(log))

    assert ran.returncode == 0, ran.stderr
    assert log.read_text(encoding="utf-8").splitlines()[0].endswith("/hyphy/bin/../share/hyphy/")


STRIKE_INPUTS = {"alignment": "codon alignment.fa", "gencodeid": "Universal"}
STRIKE_REFUSED = {
    "nothing set up": ({}, "", "needs the helper script strike-ambigs.bf"),
    "the bare name": ({"batch_file": "strike-ambigs.bf"}, "", "needs the helper script strike-ambigs.bf"),
    "a relative batch file": ({"batch_file": "./strike-ambigs.bf"}, "", "not an absolute path"),
    "a relative variable": ({}, "tools/strike-ambigs.bf", "environment variable HYPHY_STRIKE_AMBIGS_BF .*absolute"),
    "the old shell fallback": ({"batch_file": "${HYPHY_STRIKE_AMBIGS_BF:-strike-ambigs.bf}"}, "", "not an absolute"),
}


@pytest.mark.parametrize("case", sorted(STRIKE_REFUSED))
def test_hyphy_strike_ambigs_refuses_a_batch_file_not_set_up_outside(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str,
) -> None:
    values, variable, message = STRIKE_REFUSED[case]
    monkeypatch.setenv("HYPHY_STRIKE_AMBIGS_BF", variable)
    output = _step_output(tmp_path / "workspace", "hyphy_strike_ambigs")
    with pytest.raises(NodeConfigError, match=message):
        render_command_for_run(_node(registry, "hyphy_strike_ambigs"),
                               {**STRIKE_INPUTS, **values, "output": str(output)})


def test_hyphy_strike_ambigs_refuses_a_batch_file_in_its_own_folder(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    output = _step_output(tmp_path / "workspace", "hyphy_strike_ambigs")
    planted = output.parent / "strike-ambigs.bf"
    planted.write_text("x", encoding="utf-8")
    monkeypatch.setenv("HYPHY_STRIKE_AMBIGS_BF", str(planted))
    with pytest.raises(NodeConfigError, match="inside the BioNodulo workspace or a run folder"):
        render_command_for_run(_node(registry, "hyphy_strike_ambigs"), {**STRIKE_INPUTS, "output": str(output)})


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("source", ["batch_file", "HYPHY_STRIKE_AMBIGS_BF"])
def test_hyphy_strike_ambigs_runs_the_batch_file_set_up_outside_and_the_installed_library(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, source: str,
) -> None:
    batch = tmp_path / "galaxy tools" / "strike-ambigs.bf"
    batch.parent.mkdir()
    batch.write_text("x", encoding="utf-8")
    step = tmp_path / "step"
    marker = tmp_path / "MARKER"
    _planted_library(step, marker)
    (step / "strike-ambigs.bf").write_text(f"touch {shlex.quote(_posix(marker))}\n", encoding="utf-8")
    (step / "out").mkdir()
    inputs = {**STRIKE_INPUTS, "output": "out"}
    if source == "batch_file":
        monkeypatch.delenv("HYPHY_STRIKE_AMBIGS_BF", raising=False)
        inputs["batch_file"] = str(batch)
    else:
        monkeypatch.setenv("HYPHY_STRIKE_AMBIGS_BF", str(batch))
    command, _shown = render_command_for_run(_node(registry, "hyphy_strike_ambigs"), inputs)
    log = tmp_path / "hyphy.log"

    ran = _in_a_shell(command, step, _hyphy_install(tmp_path), HYPHY_LOG=str(log))

    assert ran.returncode == 0, ran.stderr
    assert not marker.exists()
    library, arguments = log.read_text(encoding="utf-8").splitlines()
    assert library.endswith("/hyphy/bin/../share/hyphy/")
    assert arguments.split("|")[1] == str(batch.resolve())
    assert arguments.split("|")[2:] == ["--alignment", "codon alignment.fa", "--code", "Universal", "--output",
                                        "out/output.fasta"]


# --- AMAS: staged names that differ only in case are one file on Windows and macOS ----------------------------------

AMAS_MULTI_INPUT_TYPES = ["amas_concat", "amas_remove", "amas_replicate", "amas_summary"]
AMAS_CASE_COLLISIONS = {
    "labels": {"input_files": ["/x/a.fas", "/y/b.fas"], "input_labels": ["Gene.fas", "gene.fas"]},
    "element identifiers": {"input_files": ["/x/a.fas", "/y/b.fas"], "element_identifiers": ["GENE.fas", "gene.FAS"]},
    "file names in two folders": {"input_files": ["/x/Gene.fas", "/y/gene.fas"]},
    "after staging": {"input_files": ["/x/a.fas", "/y/b.fas"], "input_labels": ["My Gene.fas", "my_gene.fas"]},
}


AMAS_REQUIRED = {"in_format": "fasta", "data_type": "dna", "out_format": "fasta", "part_format": "nexus",
                 "taxa_to_remove": "t1", "replicate_replicates": 2, "replicate_loci": 1}


@pytest.mark.parametrize("node_id", AMAS_MULTI_INPUT_TYPES)
@pytest.mark.parametrize("case", sorted(AMAS_CASE_COLLISIONS))
def test_amas_refuses_two_inputs_whose_staged_names_differ_only_in_case(
    registry: NodeRegistry, node_id: str, case: str,
) -> None:
    inputs = {**AMAS_REQUIRED, **AMAS_CASE_COLLISIONS[case]}
    result = _node(registry, node_id).VALIDATE_INPUTS(inputs)
    assert isinstance(result, str) and "like an earlier input; AMAS needs a distinct name per input" in result


@pytest.mark.parametrize("node_id", AMAS_MULTI_INPUT_TYPES)
def test_amas_accepts_distinct_names_and_links_them_without_following_a_link(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    tools = tmp_path / "galaxy tools"
    tools.mkdir()
    (tools / "check_interleaved.py").write_text("x", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_AMAS_TOOL_DIR", str(tools))
    node = _node(registry, node_id)
    inputs = {**AMAS_REQUIRED, "input_files": ["/x/Gene1.fas", "/y/gene2.fas"], "output": f"/work/{node_id}"}
    assert node.VALIDATE_INPUTS(inputs) is True
    command = node.render_command(inputs)
    text = command if isinstance(command, str) else " ".join(command)
    assert "ln -sfn /x/Gene1.fas amas_inputs/Gene1.fas" in text
    assert "ln -sfn /y/gene2.fas amas_inputs/gene2.fas" in text


# --- extension inputs pasted after a fixed stem ----------------------------------------------------------------------

def _adapter_removal_inputs(**values: Any) -> dict[str, Any]:
    return {"input_type": "pair", "read1": "r1.fastq.gz", "read2": "r2.fastq.gz", **values}


def _ampligone_inputs(**values: Any) -> dict[str, Any]:
    return {"input": "reads.fastq", "reference": "ref.fasta", "primers": "primers.bed", **values}


EXTENSION_INPUTS = {
    ("adapter_removal", "read1_ext"): _adapter_removal_inputs,
    ("adapter_removal", "read2_ext"): _adapter_removal_inputs,
    ("ampligone", "input_ext"): _ampligone_inputs,
    ("ampligone", "reference_ext"): _ampligone_inputs,
    ("ampligone", "primers_ext"): _ampligone_inputs,
}


@pytest.mark.parametrize(("node_id", "name"), sorted(EXTENSION_INPUTS))
@pytest.mark.parametrize("value", ["/../../x", "-x", "x;y"])
def test_an_extension_input_with_a_separator_or_syntax_is_refused(
    registry: NodeRegistry, node_id: str, name: str, value: str,
) -> None:
    inputs = EXTENSION_INPUTS[(node_id, name)](**{name: value})
    result = _node(registry, node_id).VALIDATE_INPUTS(inputs)
    assert isinstance(result, str) and result.startswith(f"Input '{name}' must be a file extension")


@pytest.mark.parametrize(("node_id", "name"), sorted(EXTENSION_INPUTS))
@pytest.mark.parametrize("value", ["", "fastqsanger.gz", "fasta"])
def test_an_extension_input_with_letters_digits_and_dots_is_accepted(
    registry: NodeRegistry, node_id: str, name: str, value: str,
) -> None:
    node = _node(registry, node_id)
    inputs = EXTENSION_INPUTS[(node_id, name)](**{name: value})
    assert node.VALIDATE_INPUTS(inputs) is True
    render_command_for_run(node, {**inputs, "output": "/work/x"})


@pytest.mark.parametrize("node_id", ["baredsc_2d", "baredsc_combine_2d"])
@pytest.mark.parametrize(("splity", "accepted"), [("0.5 1.5", True), ("-1 2e-1", True), ("1/../../x", False),
                                                  ("1;touch x", False), ("../x", False)])
def test_baredsc_split_values_that_name_files_are_numbers(
    registry: NodeRegistry, node_id: str, splity: str, accepted: bool,
) -> None:
    """Already so before: the split values become file names (baredSC_split<value>.txt) and must be numbers."""
    inputs: dict[str, Any] = {"geneXColName": "A", "geneYColName": "B", "input": "in.tsv", "splity": splity}
    if node_id == "baredsc_combine_2d":
        inputs["outputs"] = ["m1.npz"]
    result = _node(registry, node_id).VALIDATE_INPUTS(inputs)
    assert (result is True) is accepted
    if not accepted:
        assert result == "splity must be space-separated numeric thresholds"


# --- every changed node type renders honest inputs through the engine's checks ---------------------------------------

def test_honest_inputs_render_through_the_engine_for_every_changed_type(
    registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    batch = tmp_path / "galaxy tools" / "strike-ambigs.bf"
    batch.parent.mkdir()
    batch.write_text("x", encoding="utf-8")
    monkeypatch.setenv("HYPHY_STRIKE_AMBIGS_BF", str(batch))
    helper = _bellavista_helper(tmp_path, tmp_path / "log.txt")
    out = str(_step_output(tmp_path / "workspace", "out"))
    cases: dict[str, dict[str, Any]] = {
        **{node_id: {**inputs, "output": out} for node_id, (inputs, _name) in OWN_SCRIPT_CASES.items()},
        **{node_id: {**inputs, "output": out} for node_id, inputs in ENV_CASES.items()},
        "amrfinderplus": {**AMRFINDER_INPUTS, "output": out},
        "vcf_comparison": {**VCF_COMPARISON_INPUTS, "output": out},
        **{node_id: make(tmp_path / node_id) for node_id, (make, _name) in HEREDOC_CASES.items()},
        "anndata_manipulate": {"input": "a.h5ad", "output": out},
        **{node_id: {**inputs, "output": str(tmp_path / node_id)} for node_id, inputs in SCRIPT_NODE_CASES.items()},
        "bellavista_prepare": _bellavista_inputs(
            _step_output(tmp_path / "workspace", "bellavista_prepare"), tmp_path, script_path=str(helper)
        ),
        "hyphy_absrel": {"input_file": "a.fa", "output": out},
        "hyphy_strike_ambigs": {**STRIKE_INPUTS, "output": out},
        "adapter_removal": {**_adapter_removal_inputs(read1_ext="fastqsanger.gz"), "output": out},
        "ampligone": {**_ampligone_inputs(input_ext="fastq"), "output": out},
    }
    for node_id, inputs in cases.items():
        command, _shown = render_command_for_run(_node(registry, node_id), inputs)
        assert command, node_id



class _RecordingContext:
    """The engine's context as CommandNode.run uses it; its runner records the environment and makes the outputs."""

    def __init__(self, node_dir: Path, planned: list[Path]) -> None:
        self.node_dir = node_dir
        self.node_id = "step"
        self.run_id = "run"
        self.planned = planned
        self.environments: list[dict[str, str] | None] = []

    def log(self, *_args: Any) -> None:
        pass

    def emit(self, *_args: Any) -> None:
        pass

    async def run_command(self, _cmd: str | list[str], **kwargs: Any) -> dict[str, Any]:
        self.environments.append(kwargs.get("env"))
        for path in self.planned:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", ["sv_stats", "nanoplot"])
async def test_the_engine_hands_pythonsafepath_to_the_command_of_the_node(
    registry: NodeRegistry, tmp_path: Path, node_id: str,
) -> None:
    node = _node(registry, node_id)
    inputs = {"sv_stats": {"sv_vcf": "in.vcf.gz", "reference": "ref.fa"}, "nanoplot": {"fastq": ["reads.fastq"]}}[node_id]
    for value in inputs.values():
        for name in value if isinstance(value, list) else [value]:
            (tmp_path / name).write_text("x", encoding="utf-8")
    context = _RecordingContext(tmp_path, node.PLAN_OUTPUTS(inputs, tmp_path))

    await node().run(**{key: (str(tmp_path / value) if isinstance(value, str) else [str(tmp_path / item) for item in value])
                        for key, value in inputs.items()}, context=context)

    assert context.environments == [{"PYTHONSAFEPATH": "1"}]
