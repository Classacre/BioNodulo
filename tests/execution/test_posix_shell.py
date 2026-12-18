"""Which shell a shell step inside a tool environment runs in, and the PATH it sees.

``find_posix_shell`` is driven with made-up folders, so its rules are tested
on every platform. The tests that start Git Bash itself run on Windows only.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from bionodulo.execution import posix_shell
from bionodulo.execution.posix_shell import (
    PosixShellUnavailableError,
    find_posix_shell,
    posix_shell_program,
    posix_shell_script,
)

windows_only = pytest.mark.skipif(os.name != "nt", reason="Git Bash is a Windows program")


@pytest.fixture(autouse=True)
def _forget_the_shell() -> Iterator[None]:
    posix_shell_program.cache_clear()
    yield
    posix_shell_program.cache_clear()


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

    def install_git(self, *, launcher: bool = True) -> None:
        _file(self.git / "cmd" / "git.exe")
        _file(self.git / "mingw64" / "bin" / "git.exe")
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


def test_gits_bash_is_found_from_git_in_its_mingw64_folder(machine: Machine) -> None:
    machine.install_git()

    assert machine.find(machine.system32, machine.git / "mingw64" / "bin") == str(machine.git / "bin" / "bash.exe")


def test_gits_usr_bin_bash_is_taken_only_when_its_launcher_is_missing(machine: Machine) -> None:
    machine.install_git(launcher=False)

    assert machine.find(machine.system32, machine.git / "cmd") == str(machine.git / "usr" / "bin" / "bash.exe")


def test_gits_usr_bin_on_path_gives_way_to_the_launcher_beside_it(machine: Machine) -> None:
    machine.install_git()

    found = machine.find(machine.system32, machine.git / "cmd", machine.git / "usr" / "bin")

    assert found == str(machine.git / "bin" / "bash.exe")


def test_a_bash_in_another_path_folder_is_chosen(machine: Machine, tmp_path: Path) -> None:
    msys2 = tmp_path / "msys64" / "usr" / "bin"
    _file(msys2 / "bash.exe")
    machine.install_git()

    assert machine.find(machine.system32, msys2, machine.git / "cmd") == str(msys2 / "bash.exe")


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


def test_a_miss_is_not_remembered_and_a_find_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(posix_shell.os, "name", "nt")
    answers = iter([None, r"C:\Git\bin\bash.exe", r"C:\Elsewhere\bash.exe"])
    monkeypatch.setattr(posix_shell, "find_posix_shell", lambda entries, environ: next(answers))

    with pytest.raises(PosixShellUnavailableError):
        posix_shell_program()
    assert posix_shell_program() == r"C:\Git\bin\bash.exe"
    assert posix_shell_program() == r"C:\Git\bin\bash.exe"


@pytest.mark.skipif(os.name == "nt", reason="the behaviour off Windows")
def test_off_windows_the_shell_is_bash_and_the_command_is_unchanged() -> None:
    command = "printf '%s\\n' \"a b\" | tr a-z A-Z; exit 3"

    assert posix_shell_program() == "bash"
    assert posix_shell_script(command) == command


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
    assert plain[:2] == ["/mingw64/bin", "/usr/bin"]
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
