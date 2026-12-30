from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.execution.subprocess_runner import CommandExecutionError
from bionodulo.nodes.builtin import python_code
from bionodulo.nodes.builtin.python_code_family import python_code as python_code_step
from tests.support.builtin_registry import builtin_node_class


def _context(tmp_path: Path, name: str) -> SimpleNamespace:
    node_dir = tmp_path / name
    node_dir.mkdir()
    return SimpleNamespace(node_dir=node_dir)


def _require_bwrap() -> None:
    if shutil.which("bwrap") is None:
        pytest.skip("bubblewrap is required for Python Code node sandbox tests")


async def _failure(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, stderr: str, limit: str | None) -> str:
    """What the step says when its sandbox ends with *stderr* on a Linux whose limit on user namespaces is *limit*."""
    node = builtin_node_class("python_code")()

    async def fail_sandbox(_context, _command, out_dir: Path, _timeout_seconds: int) -> dict[str, object]:
        stderr_path = out_dir / "stderr.log"
        stderr_path.write_text(f"{stderr}\n", encoding="utf-8")
        raise CommandExecutionError("bwrap", 1, out_dir / "stdout.log", stderr_path)

    setting = tmp_path / "apparmor_restrict_unprivileged_userns"
    if limit is not None:
        setting.write_text(f"{limit}\n", encoding="ascii")
    monkeypatch.setattr(python_code_step, "_NAMESPACE_LIMIT", setting)
    monkeypatch.setattr(node, "_run_sandbox_command", fail_sandbox)
    with pytest.raises(RuntimeError) as exc_info:
        await node.run(
            code='output = inputs["colum"]', inputs_json="{}", timeout_seconds=5, context=_context(tmp_path, "failed"),
        )
    return str(exc_info.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("limit", ["1", "0", None])
async def test_a_mistake_in_the_code_is_not_blamed_on_the_computer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, limit: str | None,
) -> None:
    """It named two missing programs, newuidmap and newgidmap, that the sandbox never calls."""
    assert await _failure(monkeypatch, tmp_path, "KeyError: 'colum'", limit) == "Python Code failed: KeyError: 'colum'"


@pytest.mark.asyncio
async def test_a_linux_that_blocks_the_sandbox_is_named_as_the_reason(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    refused = "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted"

    message = await _failure(monkeypatch, tmp_path, refused, "1")

    assert "this Linux blocks the sandbox" in message and "Run the workflow on the cloud" in message
    assert refused in message


@pytest.mark.asyncio
async def test_a_sandbox_that_fails_for_another_reason_says_only_that(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    refused = "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted"
    assert await _failure(monkeypatch, tmp_path, refused, None) == f"Python Code failed: {refused}"


@pytest.mark.asyncio
async def test_python_code_uses_the_workflow_python_to_launch_its_sandbox(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    node = builtin_node_class("python_code")()
    context = _context(tmp_path, "workflow-env")
    context.env_prefix = tmp_path / "pixi-env"
    captured: dict[str, object] = {}

    async def capture_command(
        _context: SimpleNamespace,
        command: list[str],
        out_dir: Path,
        timeout_seconds: int,
    ) -> dict[str, object]:
        captured.update(command=command, out_dir=out_dir, timeout=timeout_seconds)
        (out_dir / "result.json").write_text('{"ok": true}\n', encoding="utf-8")
        return {"stdout": ""}

    monkeypatch.setattr(node, "_run_sandbox_command", capture_command)
    _result_json, result, _stdout = await node.run(
        code='output = {"ok": True}',
        inputs_json="{}",
        timeout_seconds=5,
        context=context,
    )

    command = captured["command"]
    assert isinstance(command, list)
    assert command[0] == "python"
    assert Path(command[1]).name == "sandbox_launcher.py"
    assert command[2] == str(captured["out_dir"])
    assert "bwrap" not in command
    assert result == {"ok": True}


class Launcher:
    """The sandbox launcher's own code on a made-up Python installation, up to the start of bwrap."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.python_root = (tmp_path / "a python").resolve()
        executable = self.python_root / "bin" / "python3"
        executable.parent.mkdir(parents=True)
        executable.touch()
        self.work_dir = tmp_path / "step"
        self.work_dir.mkdir()
        self.code: dict[str, object] = {"__name__": "sandbox_launcher"}
        exec(compile(python_code.LAUNCHER_SOURCE, "sandbox_launcher.py", "exec"), self.code)
        self.started: list[list[str]] = []
        monkeypatch.setattr(sys, "base_prefix", str(self.python_root))
        monkeypatch.setattr(sys, "_base_executable", str(executable), raising=False)
        monkeypatch.setattr(sys, "argv", ["sandbox_launcher.py", str(self.work_dir)])
        monkeypatch.setattr(shutil, "which", lambda _executable: "/usr/bin/bwrap")
        monkeypatch.setattr("os.execv", lambda _program, command: self.started.append(command))

    def command(self, library: Path | None) -> list[str]:
        self.code["_loaded_libpython"] = lambda: library
        self.code["main"]()  # type: ignore[operator]
        return self.started.pop()


@pytest.fixture
def launcher(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Launcher:
    return Launcher(tmp_path, monkeypatch)


@pytest.mark.parametrize("folder", ["lib", "lib64"])
def test_the_sandbox_names_the_folder_of_a_shared_python_library_and_changes_nothing_else(
    launcher: Launcher, folder: str
) -> None:
    built_in = launcher.command(None)
    shared = launcher.command(launcher.python_root / folder / "libpython3.12.so.1.0")

    added = ["--setenv", "LD_LIBRARY_PATH", f"/python/{folder}"]
    at = shared.index("LD_LIBRARY_PATH") - 1
    assert shared[at : at + 3] == added
    assert shared[:at] + shared[at + 3 :] == built_in
    assert at > shared.index("--clearenv")
    assert "LD_LIBRARY_PATH" not in built_in


def test_a_python_library_the_sandbox_does_not_show_is_named_in_one_sentence(
    launcher: Launcher, tmp_path: Path
) -> None:
    library = tmp_path / "elsewhere" / "libpython3.12.so.1.0"

    with pytest.raises(RuntimeError) as raised:
        launcher.command(library)

    assert launcher.started == []
    assert str(library) in str(raised.value)
    assert "\n" not in str(raised.value)


def test_a_python_library_in_a_system_folder_the_sandbox_shows_needs_nothing(
    launcher: Launcher, tmp_path: Path
) -> None:
    setting = launcher.code["_library_setting"]
    system = (tmp_path / "usr" / "lib").resolve()
    library = system / "x86_64-linux-gnu" / "libpython3.12.so.1.0"

    assert setting(library, launcher.python_root, [system]) == []  # type: ignore[operator]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="asks the Linux loader")
def test_the_launcher_sees_whether_this_python_runs_from_a_shared_library(launcher: Launcher) -> None:
    name = f"libpython{sys.version_info.major}.{sys.version_info.minor}"
    needs = subprocess.run(["ldd", sys.executable], capture_output=True, text=True, check=True).stdout

    library = launcher.code["_loaded_libpython"]()  # type: ignore[operator]

    assert (library is not None) == (name in needs)
    assert library is None or (library.is_file() and library.name.startswith(name))


@pytest.mark.asyncio
async def test_python_code_node_executes_json_inputs_in_bwrap(tmp_path: Path) -> None:
    _require_bwrap()
    node = builtin_node_class("python_code")()

    result_json, result, stdout = await node.run(
        code="""
total = sum(sample["count"] for sample in inputs["samples"])
output = {"sample_count": len(inputs["samples"]), "total": total}
""".strip(),
        inputs_json=json.dumps({"samples": [{"count": 4}, {"count": 7}]}),
        timeout_seconds=5,
        context=_context(tmp_path, "code"),
    )

    assert Path(result_json).exists()
    assert json.loads(Path(result_json).read_text(encoding="utf-8")) == {
        "sample_count": 2,
        "total": 11,
    }
    assert result == {"sample_count": 2, "total": 11}
    assert stdout == ""


@pytest.mark.asyncio
async def test_python_code_node_allows_numpy_but_blocks_network_by_namespace(tmp_path: Path) -> None:
    _require_bwrap()
    node = builtin_node_class("python_code")()

    _result_json, result, _stdout = await node.run(
        code="""
import numpy as np

try:
    import socket
except ImportError as exc:
    socket_error = type(exc).__name__
else:
    socket_error = "allowed"

output = {"mean": float(np.mean(inputs["values"])), "socket_import": socket_error}
""".strip(),
        inputs_json=json.dumps({"values": [2, 4, 6]}),
        timeout_seconds=5,
        context=_context(tmp_path, "numpy"),
    )

    assert result == {"mean": 4.0, "socket_import": "ImportError"}


@pytest.mark.asyncio
async def test_python_code_node_blocks_host_file_reads(tmp_path: Path) -> None:
    _require_bwrap()
    secret = tmp_path / "host-secret.txt"
    secret.write_text("top-secret", encoding="utf-8")
    node = builtin_node_class("python_code")()

    result_json, result, _stdout = await node.run(
        code=f"""
try:
    output = {{"content": open({str(secret)!r}).read()}}
except Exception as exc:
    output = {{"blocked": type(exc).__name__, "message": str(exc)}}
""".strip(),
        inputs_json="{}",
        timeout_seconds=5,
        context=_context(tmp_path, "blocked"),
    )

    assert result["blocked"] in {"FileNotFoundError", "PermissionError"}
    assert "top-secret" not in Path(result_json).read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_python_code_node_times_out_long_running_code(tmp_path: Path) -> None:
    _require_bwrap()
    node = builtin_node_class("python_code")()

    with pytest.raises(TimeoutError, match="timed out after 1 second"):
        await node.run(
            code="while True:\n    pass",
            inputs_json="{}",
            timeout_seconds=1,
            context=_context(tmp_path, "timeout"),
        )
