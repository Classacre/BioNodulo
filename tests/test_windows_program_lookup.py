"""A step never starts a program that lies in its own folder.

A step works in its own folder, which holds staged inputs and what earlier
steps wrote. On Windows the engine runs a shell command through cmd.exe, and
cmd.exe looks for a program named without a path in its working folder
before PATH, with every PATHEXT ending: a ``python.bat``, ``sort.cmd`` or
``whoami.exe`` there would start in place of the real program. The engine
sets ``NoDefaultCurrentDirectoryInExePath`` for every tool process, which
makes Windows look on PATH only. Linux and macOS never look in the working
folder: bash finds a bare name on PATH, so all the engine must do there is
put neither ``.`` nor an empty entry on a tool's PATH.

Every test runs real processes in a temporary step folder. The variable is
removed from the test's own environment first: some terminals set it, a
person's computer usually does not.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.environments.pixi import get_pixi_path
from bionodulo.execution import external_binary
from bionodulo.execution.executor import ExecutionContext, WorkflowExecutor
from bionodulo.execution.subprocess_runner import CommandExecutionError, _tool_environment, run_subprocess
from bionodulo.nodes.builtin.utility_preview_family.generic_command import GenericCommandNode
from bionodulo.nodes.command_node import CommandNode
from bionodulo.nodes.registry import NodeRegistry

SWITCH = "NoDefaultCurrentDirectoryInExePath"
RUN_ID = "run"

windows_only = pytest.mark.skipif(os.name != "nt", reason="only cmd.exe looks for a program in the working folder")


@pytest.fixture(autouse=True)
def _a_persons_computer(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in [key for key in os.environ if key.upper() == SWITCH.upper()]:
        monkeypatch.delenv(key)
    # A python on PATH that is not the planted one, whatever PATH the suite runs with.
    monkeypatch.setenv("PATH", os.pathsep.join([str(Path(sys.executable).parent), os.environ.get("PATH", "")]))


def _system_program(name: str) -> Path:
    return Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / f"{name}.exe"


def _host_name() -> str:
    return subprocess.run([str(_system_program("hostname"))], capture_output=True, text=True, check=True).stdout.strip()


def _plant(folder: Path) -> None:
    """What an earlier step or a staged input can leave in a step folder: a batch file, a command script and a program."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("python.bat", "sort.cmd"):
        (folder / name).write_bytes(b'@echo off\r\necho planted> "%~dp0' + f"MARKER-{name}".encode() + b'"\r\n')
    # A harmless program under the name of another: it prints the host name.
    shutil.copyfile(_system_program("hostname"), folder / "whoami.exe")


def _markers(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("MARKER-*"))


# --- a shell command: cmd.exe --------------------------------------------------


@windows_only
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "real"),
    [("python --version", "Python 3"), ("echo b| sort", "b"), ("whoami", None)],
    ids=["python.bat", "sort.cmd", "whoami.exe"],
)
async def test_a_shell_command_does_not_start_a_program_from_the_step_folder(
    tmp_path: Path, command: str, real: str | None
) -> None:
    step = tmp_path / "step"
    _plant(step)

    result = await run_subprocess(command, cwd=step)

    assert _markers(step) == []
    if real is not None:
        assert result["stdout"].strip().startswith(real)
    else:
        assert result["stdout"].strip() != _host_name()


@windows_only
@pytest.mark.asyncio
async def test_a_program_the_step_starts_by_its_path_still_runs(tmp_path: Path) -> None:
    step = tmp_path / "step"
    step.mkdir()
    (step / "run.bat").write_bytes(b"@echo off\r\necho ran by its path\r\n")

    by_path = await run_subprocess(r".\run.bat", cwd=step)
    with pytest.raises(CommandExecutionError):
        await run_subprocess("run", cwd=step)

    assert by_path["stdout"].strip() == "ran by its path"


# --- a program started without a shell: CreateProcess -------------------------


@windows_only
@pytest.mark.asyncio
async def test_a_program_started_without_a_shell_is_not_taken_from_the_step_folder(tmp_path: Path) -> None:
    """CreateProcess searches the folder of the server and its own, never the child's new working folder."""
    step = tmp_path / "step"
    _plant(step)

    who = await run_subprocess(["whoami"], cwd=step)
    python = await run_subprocess(["python", "--version"], cwd=step)

    assert who["stdout"].strip() != _host_name()
    assert python["stdout"].strip().startswith("Python 3")
    assert _markers(step) == []


# --- through the executor: a tool node's command and the Shell Command node ----


class SortTool(CommandNode):
    """A tool node whose rendered command is a shell command naming its program without a path."""

    NODE_ID = "program_lookup_sort_tool"
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("sorted",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {}, "optional": {"label": ("STRING", {"default": "x"})}, "hidden": {}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> str:
        return f'echo b| sort > "{Path(str(inputs["output"])) / "sorted.txt"}"'

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir) / cls.NODE_ID / "sorted.txt"]


async def _execute(workspace: Path, workflow: dict[str, Any], *classes: type) -> dict[str, Any]:
    registry = NodeRegistry.create_isolated()
    for node_class in classes:
        registry.register(node_class)
    executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace.parent / "cache", registry=registry)
    return await executor.execute(RUN_ID, workflow, force=True, emit=lambda event, data: None)


@windows_only
@pytest.mark.asyncio
async def test_a_tool_nodes_command_does_not_start_a_program_from_the_step_folder(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    step = workspace / "runs" / RUN_ID / "tool"
    _plant(step)
    workflow = {"nodes": [{"id": "tool", "type": SortTool.NODE_ID, "position": [0, 0], "params": {}}], "edges": []}

    result = await _execute(workspace, workflow, SortTool)

    assert result["status"] == "completed", result
    assert Path(result["outputs"]["tool"]["sorted"]).read_text().strip() == "b"
    assert _markers(step) == []


@windows_only
@pytest.mark.asyncio
async def test_the_shell_command_node_does_not_start_a_program_from_the_step_folder(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    step = workspace / "runs" / RUN_ID / "shell"
    _plant(step)
    workflow = {
        "nodes": [{
            "id": "shell", "type": GenericCommandNode.NODE_ID, "position": [0, 0],
            "params": {"command": "echo b| sort && python --version && whoami"},
        }],
        "edges": [],
    }

    result = await _execute(workspace, workflow, GenericCommandNode)

    assert result["status"] == "completed", result
    sorted_line, python_line, who_line = Path(result["outputs"]["shell"]["output"]).read_text().splitlines()
    assert sorted_line.strip() == "b"
    assert python_line.startswith("Python 3")
    assert who_line.strip() != _host_name()
    assert _markers(step) == []


# --- through "pixi run", the way a step starts inside its environment ----------


@windows_only
@pytest.mark.asyncio
async def test_a_command_inside_a_pixi_environment_does_not_start_a_program_from_the_step_folder(
    tmp_path: Path,
) -> None:
    pixi = get_pixi_path()
    if pixi is None:
        pytest.skip("pixi is not installed")
    manifest = tmp_path / "env" / "pixi.toml"
    manifest.parent.mkdir()
    manifest.write_text(
        '[workspace]\nname = "program-lookup"\nchannels = []\nplatforms = ["win-64"]\n', encoding="utf-8"
    )
    step = tmp_path / "step"
    _plant(step)
    context = ExecutionContext(
        run_id=RUN_ID, node_id="tool", node_type="tool", node_dir=step, workspace_dir=tmp_path, params={},
        api_secrets={}, emit=lambda event, data: None, cancel_event=asyncio.Event(),
        env_prefix=[str(pixi), "run", "--manifest-path", str(manifest), "--"],
    )

    who = await context.run_command(["whoami"])
    python = await context.run_command(["python", "--version"])

    assert who["stdout"].strip() != _host_name()
    assert python["stdout"].strip().startswith("Python 3")
    assert _markers(step) == []


# --- the switch ----------------------------------------------------------------


async def _child_environment(folder: Path, env: dict[str, str] | None = None) -> dict[str, str]:
    folder.mkdir(parents=True, exist_ok=True)
    script = "import json, os; print(json.dumps(dict(os.environ)))"
    result = await run_subprocess([sys.executable, "-c", script], cwd=folder, env=env)
    return json.loads(result["stdout"])


def _spellings(environment: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in environment.items() if key.upper() == SWITCH.upper()}


@windows_only
@pytest.mark.asyncio
async def test_every_tool_process_gets_the_switch(tmp_path: Path) -> None:
    assert _spellings(await _child_environment(tmp_path / "step")) == {SWITCH.upper(): "1"}
    assert _spellings(_tool_environment(None)) == {SWITCH: "1"}


@windows_only
@pytest.mark.parametrize("spelling", [SWITCH, SWITCH.lower(), SWITCH.upper()])
def test_a_setting_of_the_persons_own_or_the_nodes_is_kept_in_its_one_spelling(
    spelling: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(spelling, "set by the person")
    assert list(_spellings(_tool_environment(None)).values()) == ["set by the person"]
    monkeypatch.delenv(spelling)

    assert _spellings(_tool_environment({spelling: "set by the node"})) == {spelling: "set by the node"}


def test_the_switch_is_set_on_windows_only() -> None:
    """Off Windows nothing changes: bash never looks in the working folder unless PATH says so."""
    assert bool(_spellings(_tool_environment(None))) is (os.name == "nt")


# --- PATH: no entry that names the working folder ------------------------------


class _VendorTool:
    REQUIRED_EXECUTABLES = ["vendortool"]
    ENVIRONMENT = {
        "provisioning": "external_worker_binary",
        "source": "https://vendor.example/vendortool-1.0.0.tar.gz",
        "version": "1.0.0",
        "platform": "linux-64",
    }


def _install_vendor_tool(folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    program = folder / ("vendortool.exe" if os.name == "nt" else "vendortool")
    program.write_bytes(b"")
    program.chmod(0o755)
    return program


@pytest.fixture
def _no_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EXTERNAL_BINARY_DIR", str(tmp_path / "extbin"))
    monkeypatch.setenv("BIONODULO_EXTERNAL_BINARY_OFFLINE", "1")
    monkeypatch.delenv("REFERENCE_CACHE_BUCKET", raising=False)


def _working_folder_entries(path: str) -> list[str]:
    return [entry for entry in path.split(os.pathsep) if entry in ("", os.curdir) or not os.path.isabs(entry)]


@pytest.mark.asyncio
async def test_the_engine_puts_no_working_folder_entry_on_a_tools_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_download: None
) -> None:
    tools = tmp_path / "tools"
    _install_vendor_tool(tools)
    clean = [str(tools), str(Path(sys.executable).parent)]
    if os.name == "nt":
        clean.append(str(_system_program("cmd").parent))
    monkeypatch.setenv("PATH", os.pathsep.join(clean))

    plain = await _child_environment(tmp_path / "step")
    with_binary = await _child_environment(tmp_path / "step", external_binary.env_with_binary(_VendorTool))

    assert plain["PATH"].split(os.pathsep) == clean
    assert with_binary["PATH"].split(os.pathsep) == [str(tools), *clean]
    assert _working_folder_entries(with_binary["PATH"]) == []


@windows_only
@pytest.mark.parametrize("inherited", [None, "elsewhere"])
def test_a_tool_found_in_the_servers_folder_goes_on_path_by_its_full_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, _no_download: None, inherited: str | None
) -> None:
    """On Windows which() looks in the server's working folder first and answers with a relative name.

    Without any PATH it searches os.defpath, which begins with the working folder.
    """
    server = tmp_path / "server"
    _install_vendor_tool(server)
    monkeypatch.chdir(server)
    if inherited is None:
        monkeypatch.delenv("PATH")
    else:
        monkeypatch.setenv("PATH", str(tmp_path / inherited))

    environment = external_binary.env_with_binary(_VendorTool)

    assert environment is not None
    expected = [str(server)] + ([] if inherited is None else [str(tmp_path / inherited)])
    assert environment["PATH"].split(os.pathsep) == expected
    assert _working_folder_entries(environment["PATH"]) == []
