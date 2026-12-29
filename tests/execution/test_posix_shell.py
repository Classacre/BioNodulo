"""Which shell the shell command of a tool step runs in, what of the command arrives there, and the PATH it sees.

``find_posix_shell`` is driven with made-up folders, so its rules are tested
on every platform. The tests that start Git Bash itself run on Windows only.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.pixi import get_pixi_path
from bionodulo.execution import posix_shell
from bionodulo.execution.engine import context as context_module
from bionodulo.execution.engine.context import ExecutionContext
from bionodulo.execution.errors import NodeExitCodeError
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.posix_shell import (
    PosixShellText,
    PosixShellUnavailableError,
    find_posix_shell,
    posix_shell_arguments,
    posix_shell_program,
    posix_shell_script,
)
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import as_the_engine_gives_them, choices, made_up_inputs

# The names Git for Windows has given the folder of its programs, by release and processor.
GIT_PROGRAM_FOLDERS = ("mingw64", "ucrt64", "clangarm64", "mingw32")

windows_only = pytest.mark.skipif(os.name != "nt", reason="Git Bash is a Windows program")


@pytest.fixture(autouse=True)
def _forget_the_shell() -> Iterator[None]:
    posix_shell_program.cache_clear()
    posix_shell._missed = None
    yield
    posix_shell_program.cache_clear()
    posix_shell._missed = None


def _file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"")
    return path


class Machine:
    """A Windows-like folder tree: the System32 and WindowsApps launchers, and a Git install."""

    def __init__(self, root: Path) -> None:
        self.system_root = root / "Windows"
        self.system32 = self.system_root / "System32"
        self.windows_apps = root / "Users" / "someone" / "AppData" / "Local" / "Microsoft" / "WindowsApps"
        self.git = root / "Program Files" / "Git"
        _file(self.system32 / "bash.exe")
        _file(self.windows_apps / "bash.exe")
        self.environ = {"SystemRoot": str(self.system_root)}

    def install_git(self, *, launcher: bool = True, programs: str = "mingw64") -> None:
        _file(self.git / "cmd" / "git.exe")
        _file(self.git / programs / "bin" / "git.exe")
        _file(self.git / "usr" / "bin" / "bash.exe")
        if launcher:
            _file(self.git / "bin" / "bash.exe")

    def find(self, *entries: Path | str) -> str | None:
        return find_posix_shell([str(entry) for entry in entries], self.environ)


@pytest.fixture
def machine(tmp_path: Path) -> Machine:
    return Machine(tmp_path)


def test_the_system32_and_windowsapps_launchers_are_never_chosen(machine: Machine) -> None:
    assert machine.find(machine.system32, machine.windows_apps, machine.system_root) is None


def test_gits_bash_is_found_from_git_in_its_cmd_folder_behind_the_system32_launcher(machine: Machine) -> None:
    machine.install_git()

    found = machine.find(machine.system32, machine.system_root, machine.git / "cmd")

    assert found == str(machine.git / "bin" / "bash.exe")


@pytest.mark.parametrize("programs", GIT_PROGRAM_FOLDERS)
def test_gits_bash_is_found_from_git_in_its_program_folder(machine: Machine, programs: str) -> None:
    machine.install_git(programs=programs)

    assert machine.find(machine.system32, machine.git / programs / "bin") == str(machine.git / "bin" / "bash.exe")


@pytest.mark.parametrize("programs", GIT_PROGRAM_FOLDERS)
def test_git_for_windows_comes_before_the_bare_shell_of_an_msys2_with_its_own_git(
    machine: Machine, tmp_path: Path, programs: str
) -> None:
    msys2 = tmp_path / "msys64"
    _file(msys2 / programs / "bin" / "git.exe")
    _file(msys2 / "usr" / "bin" / "bash.exe")
    machine.install_git()
    machine.environ["ProgramFiles"] = str(machine.git.parent)

    assert machine.find(machine.system32, msys2 / programs / "bin") == str(machine.git / "bin" / "bash.exe")


def test_gits_usr_bin_bash_is_taken_only_when_its_launcher_is_missing(machine: Machine) -> None:
    machine.install_git(launcher=False)

    assert machine.find(machine.system32, machine.git / "cmd") == str(machine.git / "usr" / "bin" / "bash.exe")


def test_gits_usr_bin_on_path_gives_way_to_the_launcher_beside_it(machine: Machine) -> None:
    machine.install_git()

    found = machine.find(machine.system32, machine.git / "cmd", machine.git / "usr" / "bin")

    assert found == str(machine.git / "bin" / "bash.exe")


def test_gits_usr_bin_on_path_with_a_trailing_separator_gives_way_to_the_launcher(machine: Machine) -> None:
    machine.install_git()

    assert machine.find(f"{machine.git / 'usr' / 'bin'}{os.sep}") == str(machine.git / "bin" / "bash.exe")


# Folders other programs put their bash in, and whether a git.exe of their own lies beside it.
OTHER_SHELLS = [
    pytest.param(("msys64", "usr", "bin"), False, id="msys2"),
    pytest.param(("msys64", "usr", "bin"), True, id="msys2-with-git"),
    pytest.param(("cygwin64", "bin"), True, id="cygwin-with-git"),
    pytest.param(("envs", "tools", "Library", "usr", "bin"), False, id="conda"),
]


@pytest.mark.parametrize(("parts", "own_git"), OTHER_SHELLS)
@pytest.mark.parametrize("on_path", [True, False], ids=["git-on-path", "git-only-installed"])
def test_gits_bash_comes_before_another_programs_bash_in_front_of_it(
    machine: Machine, tmp_path: Path, parts: tuple[str, ...], own_git: bool, on_path: bool
) -> None:
    other = tmp_path.joinpath(*parts)
    _file(other / "bash.exe")
    if own_git:
        _file(other / "git.exe")
    machine.install_git()
    entries = [machine.system32, other]
    if on_path:
        entries.append(machine.git / "cmd")
    else:
        machine.environ["ProgramFiles"] = str(machine.git.parent)

    assert machine.find(*entries) == str(machine.git / "bin" / "bash.exe")


@pytest.mark.parametrize(("parts", "own_git"), OTHER_SHELLS)
def test_without_git_for_windows_another_programs_bash_is_chosen(
    machine: Machine, tmp_path: Path, parts: tuple[str, ...], own_git: bool
) -> None:
    other = tmp_path.joinpath(*parts)
    _file(other / "bash.exe")
    if own_git:
        _file(other / "git.exe")

    assert machine.find(machine.system32, f"{other}{os.sep}") == str(other / "bash.exe")


def test_without_git_for_windows_the_bash_of_an_msys2_is_found_from_its_git(machine: Machine, tmp_path: Path) -> None:
    msys2 = tmp_path / "msys64"
    _file(msys2 / "mingw64" / "bin" / "git.exe")
    _file(msys2 / "usr" / "bin" / "bash.exe")

    assert machine.find(machine.system32, msys2 / "mingw64" / "bin") == str(msys2 / "usr" / "bin" / "bash.exe")


def test_the_folders_behind_the_git_that_answers_are_not_looked_at(
    machine: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    machine.install_git()
    # A network folder that does not answer holds every look at it up for many seconds.
    dead = tmp_path / "unreachable"
    looked_at: list[str] = []
    real_isfile = os.path.isfile

    def isfile(path: str) -> bool:
        looked_at.append(path)
        return real_isfile(path)

    monkeypatch.setattr(posix_shell.os.path, "isfile", isfile)

    assert machine.find(machine.system32, machine.git / "cmd", dead) == str(machine.git / "bin" / "bash.exe")
    assert looked_at and not [path for path in looked_at if path.startswith(str(dead))]


def test_gits_bin_folder_on_path_is_chosen(machine: Machine) -> None:
    machine.install_git()

    assert machine.find(machine.system32, machine.git / "bin") == str(machine.git / "bin" / "bash.exe")


def test_a_relative_or_empty_path_entry_is_never_used(machine: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _file(tmp_path / "step" / "bash.exe")
    monkeypatch.chdir(tmp_path / "step")

    assert machine.find("", ".", "step", machine.system32) is None


@pytest.mark.parametrize(
    ("variable", "parts"),
    [
        ("ProgramFiles", ("Git",)),
        ("ProgramW6432", ("Git",)),
        ("LOCALAPPDATA", ("Programs", "Git")),
    ],
)
def test_git_is_found_in_its_usual_install_folders_when_it_is_not_on_path(
    machine: Machine, tmp_path: Path, variable: str, parts: tuple[str, ...]
) -> None:
    base = tmp_path / variable
    _file(base.joinpath(*parts, "bin", "bash.exe"))
    machine.environ[variable] = str(base)

    assert machine.find(machine.system32, machine.system_root) == str(base.joinpath(*parts, "bin", "bash.exe"))


def test_without_any_of_these_no_shell_is_found(machine: Machine, tmp_path: Path) -> None:
    machine.environ["ProgramFiles"] = str(tmp_path / "nothing here")

    assert machine.find(machine.system32, machine.windows_apps) is None


def test_without_a_shell_the_step_fails_with_a_message_naming_git_for_windows(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(posix_shell.os, "name", "nt")
    monkeypatch.setattr(posix_shell, "find_posix_shell", lambda entries, environ: None)

    with pytest.raises(PosixShellUnavailableError) as raised:
        posix_shell_program()

    message = str(raised.value)
    assert "Git Bash (Git for Windows)" in message
    assert "System32 starts WSL" in message


class _Searches:
    """Stands in for the search: counts them, lets each take ``seconds`` on a clock of its own, and finds ``answer``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.count = 0
        self.now = 1_000.0
        self.seconds = 0.0
        self.answer: str | None = None
        monkeypatch.setattr(posix_shell.os, "name", "nt")
        monkeypatch.setattr(posix_shell, "_clock", lambda: self.now)
        monkeypatch.setattr(posix_shell, "find_posix_shell", self._search)

    def _search(self, entries: object, environ: object) -> str | None:
        self.count += 1
        self.now += self.seconds
        return self.answer


def test_a_miss_counts_for_30_seconds_from_the_end_of_the_search_and_a_find_for_good(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    searches = _Searches(monkeypatch)
    searches.seconds = 21.0

    with pytest.raises(PosixShellUnavailableError):
        posix_shell_program()
    searches.answer = r"C:\Git\bin\bash.exe"
    searches.now += 29.0
    with pytest.raises(PosixShellUnavailableError):
        posix_shell_program()
    assert searches.count == 1

    searches.now += 1.0
    assert posix_shell_program() == r"C:\Git\bin\bash.exe"
    searches.answer = r"C:\Elsewhere\bash.exe"
    searches.now += 1_000.0
    assert posix_shell_program() == r"C:\Git\bin\bash.exe"
    assert searches.count == 2


def test_a_changed_path_is_searched_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    searches = _Searches(monkeypatch)
    monkeypatch.setenv("PATH", "before")
    with pytest.raises(PosixShellUnavailableError):
        posix_shell_program()

    searches.answer = r"C:\Git\bin\bash.exe"
    monkeypatch.setenv("PATH", "after")

    assert posix_shell_program() == r"C:\Git\bin\bash.exe"


def _step(tmp_path: Path, env_prefix: list[str]) -> ExecutionContext:
    step = tmp_path / "step"
    step.mkdir(exist_ok=True)
    return ExecutionContext(
        run_id="run", node_id="tool", node_type="tool", node_dir=step, workspace_dir=tmp_path, params={},
        api_secrets={}, emit=lambda event, data: None, cancel_event=asyncio.Event(), env_prefix=env_prefix,
    )


@pytest.fixture
def _no_shell_anywhere(monkeypatch: pytest.MonkeyPatch) -> None:
    def missing() -> str:
        raise PosixShellUnavailableError()

    monkeypatch.setattr(context_module, "posix_shell_program", missing)


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_shell_anywhere")
async def test_without_a_shell_a_shell_command_inside_an_environment_fails_before_it_starts(tmp_path: Path) -> None:
    started = tmp_path / "started"
    prefix = [sys.executable, "-c", f"open({str(started)!r}, 'w').close()", "--"]

    with pytest.raises(PosixShellUnavailableError, match="Git for Windows"):
        await _step(tmp_path, prefix).run_command("echo hello")

    assert not started.exists()


@pytest.mark.asyncio
@pytest.mark.usefixtures("_no_shell_anywhere")
async def test_without_a_shell_a_list_command_and_a_step_without_an_environment_still_run(tmp_path: Path) -> None:
    listed = await _step(tmp_path, [sys.executable]).run_command(["-c", "print('listed')"])
    plain = await _step(tmp_path, []).run_command("echo plain")

    assert listed["stdout"].strip() == "listed"
    assert plain["stdout"].strip() == "plain"


@pytest.mark.asyncio
async def test_the_shell_is_looked_for_off_the_event_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    searched_on: list[int] = []

    def program() -> str:
        searched_on.append(threading.get_ident())
        return "the-shell"

    monkeypatch.setattr(context_module, "posix_shell_program", program)
    show_arguments = [sys.executable, "-c", "import sys; print(sys.argv[1:3])"]

    result = await _step(tmp_path, show_arguments).run_command("echo hello")

    assert result["stdout"].strip() == "['the-shell', '-c']"
    assert len(searched_on) == 1 and searched_on[0] != threading.get_ident()


@pytest.mark.skipif(os.name == "nt", reason="the behaviour off Windows")
def test_off_windows_the_shell_is_bash_and_the_command_is_unchanged() -> None:
    command = "printf '%s\\n' \"a b\" | tr a-z A-Z; exit 3"

    assert posix_shell_program() == "bash"
    assert posix_shell_script(command) == command
    assert posix_shell_arguments(command) == ["-c", command]
    assert posix_shell_arguments(long := "echo " + "'a\\\\b' " * 2_000) == ["-c", long]


# --- Git Bash itself, on Windows -------------------------------------------------


def _git_bash() -> str:
    try:
        return posix_shell_program()
    except PosixShellUnavailableError:
        pytest.skip("Git Bash (Git for Windows) is not installed")


def _shell_path(bash: str, script: str, path: list[str], conda_prefix: str | None) -> list[str]:
    environ = {key: value for key, value in os.environ.items() if key.upper() not in {"PATH", "MSYSTEM", "CONDA_PREFIX"}}
    environ["PATH"] = os.pathsep.join(path)
    if conda_prefix is not None:
        environ["CONDA_PREFIX"] = conda_prefix
    result = subprocess.run([bash, "-c", script], env=environ, capture_output=True, text=True, check=True)
    return result.stdout.rstrip("\n").split(":")


def _posix(bash: str, folder: Path) -> str:
    environ = {key: value for key, value in os.environ.items() if key.upper() != "MSYSTEM"}
    result = subprocess.run(
        [bash, "-c", 'cygpath -u "$1"', "_", str(folder)], env=environ, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


@windows_only
def test_the_environments_folders_come_before_gits_inside_git_bash(tmp_path: Path) -> None:
    bash = _git_bash()
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    environment = tmp_path / "an env" / ".pixi" / "envs" / "default"
    neighbour = tmp_path / "an env" / ".pixi" / "envs" / "default2"
    for folder in (environment / "Library" / "bin", neighbour):
        folder.mkdir(parents=True)
    path = [
        os.path.join(system_root, "System32"),
        system_root,
        str(neighbour),
        str(environment),
        str(environment / "Library" / "bin").upper(),
    ]

    plain = _shell_path(bash, 'echo "$PATH"', path, str(environment))
    moved = _shell_path(bash, posix_shell_script('echo "$PATH"'), path, str(environment))

    inside = _posix(bash, environment)
    assert plain[0] in {f"/{programs}/bin" for programs in GIT_PROGRAM_FOLDERS}
    assert plain[1] == "/usr/bin"
    assert [entry.lower() for entry in moved[:2]] == [inside.lower(), f"{inside}/Library/bin".lower()]
    assert moved[2:] == [entry for entry in plain if entry not in moved[:2]]
    assert _posix(bash, neighbour) in moved[2:]


@windows_only
def test_without_an_activated_environment_the_path_is_unchanged(tmp_path: Path) -> None:
    bash = _git_bash()
    system_root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    path = [os.path.join(system_root, "System32"), system_root, str(tmp_path)]

    plain = _shell_path(bash, 'echo "$PATH"', path, None)

    assert _shell_path(bash, posix_shell_script('echo "$PATH"'), path, None) == plain


@windows_only
def test_the_line_in_front_changes_neither_the_exit_status_nor_exit(tmp_path: Path) -> None:
    bash = _git_bash()
    environ = dict(os.environ, CONDA_PREFIX=str(tmp_path))

    failed = subprocess.run([bash, "-c", posix_shell_script("false")], env=environ, capture_output=True)
    exited = subprocess.run(
        [bash, "-c", posix_shell_script("exit 7\necho after")], env=environ, capture_output=True, text=True
    )
    left = subprocess.run(
        [bash, "-c", posix_shell_script('set | grep -c "^__bionodulo_" || true')],
        env=environ, capture_output=True, text=True,
    )

    assert failed.returncode == 1
    assert (exited.returncode, exited.stdout) == (7, "")
    assert left.stdout.strip() == "0"


# --- the command of a step without an environment ----------------------------------

SHOW_ARGUMENTS = "import json, sys; print(json.dumps(sys.argv[1:]))"


class ShowsItsArguments(CommandNode):
    """A step whose shell command starts a program that prints its arguments, with one more command behind it."""

    NODE_ID = "posix_shell_shows_its_arguments"
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("shown",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"words": ("STRING", {})}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        program = f"'{sys.executable}' '{Path(str(inputs['output'])) / 'show arguments.py'}'"
        return f"{program} {inputs['words']} | sed 's/^/got /' > '{Path(str(inputs['output'])) / 'shown.txt'}'"

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir) / cls.NODE_ID / "shown.txt"]


# What the step writes, and what its program gets: the same on every system.
WORDS = [
    pytest.param("'s/\"//g' tail", ['s/"//g', "tail"], id="double-quote"),
    pytest.param("'$HOME' \"$(printf '%s' in)\"", ["$HOME", "in"], id="dollar"),
    pytest.param("'a^b' a^b", ["a^b", "a^b"], id="caret"),
    pytest.param("'%PATH%' %OS% '%d'", ["%PATH%", "%OS%", "%d"], id="percent"),
    pytest.param("'one\ntwo' \\\nthree", ["one\ntwo", "three"], id="line-break"),
    pytest.param("'x\\\\y' 'C:\\a b\\c' 'end\\'", ["x\\\\y", "C:\\a b\\c", "end\\"], id="backslash"),
    pytest.param("'a|b' '>c' 'd&e' 'f;g'", ["a|b", ">c", "d&e", "f;g"], id="operators-as-text"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("words", "arguments"), WORDS)
async def test_the_program_of_a_step_gets_the_arguments_the_step_wrote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, words: str, arguments: list[str]
) -> None:
    if os.name == "nt":
        _git_bash()
        # Git's programs change an argument that looks like a path of theirs for a program of Windows ("//" here).
        # Python is one, the sed and awk a step means are Git's own.
        monkeypatch.setenv("MSYS2_ARG_CONV_EXCL", "*")
    step = _step(tmp_path, [])
    folder = step.node_dir / ShowsItsArguments.NODE_ID
    folder.mkdir()
    (folder / "show arguments.py").write_text(SHOW_ARGUMENTS, encoding="utf-8")

    outputs = await ShowsItsArguments().run(words=words, context=step, output_dir=str(step.node_dir))

    shown = Path(outputs[0]).read_text(encoding="utf-8")
    assert shown.startswith("got ")
    assert json.loads(shown.removeprefix("got ")) == arguments


@pytest.mark.asyncio
async def test_taxonomy_to_krona_makes_its_table_on_every_system(tmp_path: Path) -> None:
    """Its command removes double quotes with sed, which cmd.exe took for the start of a quoted text."""
    if os.name == "nt":
        _git_bash()
    workspace = tmp_path / "a workspace"
    workspace.mkdir()
    table = workspace / "cons.taxonomy"
    table.write_text(
        'OTU\tSize\tTaxonomy\nOtu1\t12\t"Bacteria"(100);Firmicutes(98);\nOtu2\t3\tArchaea(100);\n',
        encoding="utf-8", newline="\n",
    )
    workflow = {
        "nodes": [{
            "id": "krona", "type": "mothur_taxonomy_to_krona", "position": [0, 0],
            "params": {"inputfile": str(table), "stripconfidences": True},
        }],
        "edges": [],
    }
    executor = WorkflowExecutor(
        workspace_dir=workspace, cache_dir=tmp_path / "cache", registry=shared_builtin_registry()
    )

    result = await executor.execute("run", workflow, emit=lambda event, data: None)

    assert result["status"] == "completed", result
    made = Path(result["outputs"]["krona"]["outputfile"]).read_text(encoding="utf-8")
    assert made == "12\tBacteria\tFirmicutes\n3\tArchaea\n"


def _echoes(text: str) -> str:
    """A command that prints *text*, so that every character of it takes the way of a command."""
    return f"cat <<'__END_OF_TEXT__'\n{text}\n__END_OF_TEXT__"


def _longest_command(node_type: str, folder: Path) -> str:
    """The longest shell command the step makes in any of its choices."""
    node_class = shared_builtin_registry().get(node_type)
    made = []
    for _label, inputs in choices(node_class, made_up_inputs(node_class, folder), folder):
        given = as_the_engine_gives_them(node_class, inputs)
        given["output"] = given["output_dir"] = str(folder / "out")
        command, _shown = render_command_for_run(node_class, given)
        assert isinstance(command, str)
        made.append(command)
    return max(made, key=len)


TRANSPORTED = {
    "two backslashes": r"awk '{gsub(/\\/, \"/\")}' \\server\share a\\\b",
    "backslashes before a quote": r"""printf "a\"b" 'c\\"d' \\\"e" """,
    "no blank in a part": "x" * 5_000 + '\\\\"' + "y" * 5_000,
    "backslashes where a part ends": "".join(f"{number:04d}" + "\\" * 7 for number in range(1_200)),
    "long and not in English": "é漢😀 " * 3_000,
}


@windows_only
@pytest.mark.asyncio
@pytest.mark.parametrize("name", TRANSPORTED)
async def test_git_bash_gets_every_character_of_a_command(tmp_path: Path, name: str) -> None:
    """Git's programs read two backslashes as one and cut an argument off behind 8,190 characters."""
    _git_bash()

    result = await _step(tmp_path, []).run_command(PosixShellText(_echoes(TRANSPORTED[name])))

    assert result["stdout"] == f"{TRANSPORTED[name]}\n"


@windows_only
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "node_type", ["anndata_inspect", "annotatemyids", "cat_prepare", "celltypist", "feature_counts", "ucsc_mafgene"]
)
async def test_git_bash_gets_the_commands_of_the_library_as_they_are_written(tmp_path: Path, node_type: str) -> None:
    _git_bash()
    command = _longest_command(node_type, tmp_path / "data")

    result = await _step(tmp_path, []).run_command(PosixShellText(_echoes(command)))

    assert result["stdout"] == f"{command}\n"


@windows_only
@pytest.mark.asyncio
async def test_a_long_command_arrives_whole_through_pixi_too(tmp_path: Path) -> None:
    _git_bash()
    pixi = get_pixi_path()
    if pixi is None:
        pytest.skip("pixi is not installed")
    manifest = tmp_path / "env" / "pixi.toml"
    manifest.parent.mkdir()
    manifest.write_text('[workspace]\nname = "whole"\nchannels = []\nplatforms = ["win-64"]\n', encoding="utf-8")
    text = TRANSPORTED["two backslashes"] + TRANSPORTED["backslashes where a part ends"]

    step = _step(tmp_path, [str(pixi), "run", "--manifest-path", str(manifest), "--"])
    result = await step.run_command(_echoes(text))

    assert result["stdout"] == f"{text}\n"


@windows_only
@pytest.mark.asyncio
async def test_a_long_command_leaves_nothing_of_its_way_behind(tmp_path: Path) -> None:
    _git_bash()
    command = "set -eu\necho \"$# $0\"\nset | grep -c '^__bionodulo_' || true\nfalse\necho after\n" + "# " * 4_000

    with pytest.raises(NodeExitCodeError) as raised:
        await _step(tmp_path, []).run_command(PosixShellText(command))

    assert raised.value.exit_code == 1
    assert (tmp_path / "step" / "stdout.log").read_text().split() == ["0", "bash", "0"]


@windows_only
@pytest.mark.asyncio
async def test_a_command_a_person_typed_still_goes_to_the_shell_of_windows(tmp_path: Path) -> None:
    """Shell Command without an environment: what was typed for cmd.exe, a path with bare backslashes too, works on."""
    (tmp_path / "typed.txt").write_text("typed", encoding="utf-8")
    workflow = {
        "nodes": [{
            "id": "shell", "type": "generic_command", "position": [0, 0],
            "params": {"command": f"echo %OS%&& type {tmp_path / 'typed.txt'}"},
        }],
        "edges": [],
    }
    executor = WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=shared_builtin_registry())

    result = await executor.execute("run", workflow, emit=lambda event, data: None)

    assert result["status"] == "completed", result
    assert Path(result["outputs"]["shell"]["output"]).read_text(encoding="utf-8").split() == ["Windows_NT", "typed"]


@windows_only
@pytest.mark.asyncio
async def test_without_git_bash_only_a_command_that_cmd_exe_reads_the_same_way_starts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(posix_shell, "find_posix_shell", lambda entries, environ: None)
    step = _step(tmp_path, [])

    plain = await step.run_command(PosixShellText('echo "a b" && echo c'))
    for needs_bash in ("echo 'a b' > made.txt", "X=1; echo > made.txt", "echo > made.txt $X", "echo > made.txt\necho b"):
        with pytest.raises(PosixShellUnavailableError, match="Install Git for Windows"):
            await step.run_command(PosixShellText(needs_bash))

    assert plain["stdout"].split("\n")[0].strip() == '"a b"'
    assert not (step.node_dir / "made.txt").exists()
