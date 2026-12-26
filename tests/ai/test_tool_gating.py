"""Tools that plant code or run external programs stay off until the user allows them.

Retrieved paper text can steer the model, so the assistant may write custom
node modules, import skill folders or run the Feynman CLI only when the user
switched on ``bionodulo.ai.allowCodeTools``. Each of those tools also keeps
its own guard rails when allowed: run_feynman, for one, never reaches a shell.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.ai import assistant, skills
from bionodulo.ai.tools import (
    ALL_TOOLS,
    ALLOW_CODE_TOOLS_SETTING,
    ToolContext,
    aexecute_tool,
    execute_tool,
    tool_available,
)
from bionodulo.core.config import SettingsManager
from bionodulo.manager.resolver import resolve_workflow
from bionodulo.nodes.registry import NodeRegistry

CODE_TOOLS = {"write_custom_node", "import_skills", "run_feynman"}


def _manager(tmp_path: Path, allowed: bool | None) -> SettingsManager:
    manager = SettingsManager(tmp_path / "settings.json", persistent=False)
    if allowed is not None:
        manager.set(ALLOW_CODE_TOOLS_SETTING, allowed)
    return manager


def _ctx(workspace: Path, allowed: bool | None = True) -> ToolContext:
    return ToolContext(
        workflow={},
        settings=SimpleNamespace(project_root=str(workspace), custom_nodes_dir="custom_nodes"),
        settings_manager=_manager(workspace, allowed),
    )


@pytest.fixture(autouse=True)
def _clean_skill_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    monkeypatch.setattr(skills, "BUNDLED_SKILLS_DIR", tmp_path / "no-bundled")
    monkeypatch.setattr(skills, "USER_SKILLS_DIR", tmp_path / "no-user")
    skills.invalidate_cache()
    yield
    skills.invalidate_cache()


def test_code_tools_are_marked_and_nothing_else_is() -> None:
    assert {tool.name for tool in ALL_TOOLS if tool.requires_opt_in} == CODE_TOOLS


def test_the_setting_defaults_to_off(tmp_path: Path) -> None:
    assert SettingsManager(tmp_path / "s.json", persistent=False).get(ALLOW_CODE_TOOLS_SETTING) is False


@pytest.mark.parametrize("allowed", [None, False])
def test_code_tools_are_unavailable_by_default(tmp_path: Path, allowed: bool | None) -> None:
    ctx = _ctx(tmp_path, allowed)
    for name in CODE_TOOLS:
        assert tool_available(name, ctx) is False
    # Without any settings manager the answer is the same.
    assert tool_available("write_custom_node", ToolContext(workflow={})) is False
    # Other action tools stay available.
    for name in ("run_workflow", "retry_run", "download_dataset", "save_as_template"):
        assert tool_available(name, ctx) is True


@pytest.mark.asyncio
async def test_code_tools_refuse_to_run_when_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.ai.tools import get_tool

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("A code tool must not run while the setting is off")

    ctx = _ctx(tmp_path, allowed=False)
    for name in CODE_TOOLS:
        tool = get_tool(name)
        assert tool is not None
        monkeypatch.setattr(tool, "execute", forbidden)
        for result in (execute_tool(name, {}, ctx), await aexecute_tool(name, {}, ctx)):
            assert result["status"] == "error"
            assert ALLOW_CODE_TOOLS_SETTING in result["error"]


def test_shared_editor_keeps_code_tools_off_even_when_allowed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    ctx = _ctx(tmp_path, allowed=True)
    for name in CODE_TOOLS:
        assert tool_available(name, ctx) is False
        assert "shared editor mode" in execute_tool(name, {}, ctx)["error"]


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [False, True])
async def test_advertised_tool_list_follows_the_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, allowed: bool,
) -> None:
    advertised: list[set[str]] = []

    async def fake_acompletion(**kwargs: Any) -> SimpleNamespace:
        advertised.append({schema["function"]["name"] for schema in kwargs["tools"]})
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=[]))])

    monkeypatch.setitem(sys.modules, "litellm", SimpleNamespace(acompletion=fake_acompletion))
    response = await assistant.chat_with_tools(
        "hello", workflow=None, history=[], api_key="sk-test",
        settings=SimpleNamespace(project_root=str(tmp_path)), settings_manager=_manager(tmp_path, allowed),
    )

    assert response.reply == "ok"
    assert (CODE_TOOLS <= advertised[0]) is allowed
    assert not (CODE_TOOLS & advertised[0]) or allowed
    assert {"run_workflow", "download_dataset", "save_as_template", "retry_run"} <= advertised[0]


# --- write_custom_node -----------------------------------------------------------------


def test_write_custom_node_writes_a_new_module_when_allowed(tmp_path: Path) -> None:
    result = execute_tool(
        "write_custom_node",
        {"name": "my_unique_tool_node", "code": "# a custom node\n"},
        _ctx(tmp_path),
    )

    assert result["status"] == "ok", result
    folder = tmp_path / "custom_nodes"
    assert (folder / "my_unique_tool_node.py").read_text(encoding="utf-8") == "# a custom node\n"
    # Custom nodes are imported only when the backend starts.
    assert "restart" in result["result"]["note"].lower()


def test_the_requirements_of_a_written_node_are_the_file_the_app_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    code = (
        "from bionodulo.nodes.base import BaseNode\n\n\n"
        "class Mine(BaseNode):\n"
        "    NODE_ID = 'cp_written_node'\n"
        "    DISPLAY_NAME = 'Mine'\n\n"
        "    async def run(self, **kwargs):\n"
        "        return {'outputs': {}}\n"
    )
    result = execute_tool(
        "write_custom_node",
        {"name": "cp_written_node", "code": code, "requirements": ["pydantic>=2", "cp-no-such-package"]},
        _ctx(tmp_path),
    )

    assert result["status"] == "ok", result
    folder = tmp_path / "custom_nodes" / "cp_written_node"
    assert result["result"]["written"] == [str(folder / "__init__.py"), str(folder / "requirements.txt")]
    assert str(folder / "requirements.txt") in result["result"]["note"].split("before the restart")[1]
    registry = NodeRegistry.create_isolated()
    try:
        assert registry.load_custom_nodes(tmp_path / "custom_nodes") == 1
        workflow = {"nodes": [{"id": "a", "type": "cp_written_node"}], "edges": []}
        report = resolve_workflow(workflow, registry, tmp_path)
    finally:
        sys.modules.pop("cp_written_node", None)
    assert [package.name for package in report.missing_packages] == ["cp-no-such-package"]
    again = execute_tool("write_custom_node", {"name": "cp_written_node", "code": "X = 1\n"}, _ctx(tmp_path))
    assert "already exists" in str(again)


@pytest.mark.parametrize("line", ["samtools=1.20", "bioconda::samtools", "two words"])
def test_a_requirement_pip_cannot_read_is_refused(tmp_path: Path, line: str) -> None:
    result = execute_tool(
        "write_custom_node", {"name": "my_unique_tool_node", "code": "X = 1\n", "requirements": [line]}, _ctx(tmp_path)
    )
    assert result["status"] == "error"
    assert "REQUIRED_CONDA_PACKAGES" in str(result)
    assert not (tmp_path / "custom_nodes").exists()


@pytest.mark.parametrize(
    ("name", "reason"),
    [("json", "standard-library"), ("asyncio", "standard-library"), ("pytest", "importable"),
     ("bionodulo", "importable")],
)
def test_write_custom_node_refuses_names_that_shadow_modules(tmp_path: Path, name: str, reason: str) -> None:
    result = execute_tool("write_custom_node", {"name": name, "code": "x = 1\n"}, _ctx(tmp_path))

    assert result["status"] == "error"
    assert reason in result["error"]
    assert not (tmp_path / "custom_nodes" / f"{name}.py").exists()


def test_write_custom_node_never_replaces_an_existing_node(tmp_path: Path) -> None:
    folder = tmp_path / "custom_nodes"
    folder.mkdir()
    (folder / "my_existing_node.py").write_text("ORIGINAL = True\n", encoding="utf-8")

    result = execute_tool("write_custom_node", {"name": "my_existing_node", "code": "x = 1\n"}, _ctx(tmp_path))

    assert result["status"] == "error"
    assert "already exists" in result["error"]
    assert (folder / "my_existing_node.py").read_text(encoding="utf-8") == "ORIGINAL = True\n"


# --- import_skills ---------------------------------------------------------------------


def _write_skill(root: Path, name: str, description: str = "A skill", body: str = "Do the thing.") -> Path:
    folder = root / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {description}\n---\n\n{body}\n",
                                     encoding="utf-8", newline="\n")
    return folder


def test_import_skills_refuses_a_source_outside_the_workspace(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    outside = _write_skill(tmp_path / "elsewhere", "stray")

    for path in (str(outside), str(outside / "SKILL.md"), "../elsewhere/stray"):
        result = execute_tool("import_skills", {"path": path}, _ctx(workspace))
        assert result["status"] == "error", path
        assert "inside the workspace" in result["error"]
    assert not (workspace / "skills" / "stray").exists()


def test_import_skills_accepts_a_workspace_relative_source(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    _write_skill(workspace / "downloads", "fresh")

    result = execute_tool("import_skills", {"path": "downloads/fresh"}, _ctx(workspace))

    assert result["status"] == "ok", result
    assert result["result"]["imported"] == ["fresh"]
    assert (workspace / "skills" / "fresh" / "SKILL.md").is_file()


def test_import_skills_replaces_an_existing_skill_only_with_overwrite(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    _write_skill(workspace / "skills", "review", body="Installed body.")
    _write_skill(workspace / "incoming", "review", body="Incoming body.")
    ctx = _ctx(workspace)

    refused = execute_tool("import_skills", {"path": str(workspace / "incoming")}, ctx)
    assert refused["status"] == "error"
    assert "overwrite" in refused["result"]["errors"][0]["error"]
    assert "Installed body." in (workspace / "skills" / "review" / "SKILL.md").read_text(encoding="utf-8")

    replaced = execute_tool("import_skills", {"path": str(workspace / "incoming"), "overwrite": True}, ctx)
    assert replaced["status"] == "ok", replaced
    assert "Incoming body." in (workspace / "skills" / "review" / "SKILL.md").read_text(encoding="utf-8")


def test_import_skills_never_copies_a_skill_onto_itself(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    installed = _write_skill(workspace / "skills", "review", body="Keep me.")

    result = execute_tool("import_skills", {"path": str(installed), "overwrite": True}, _ctx(workspace))

    assert result["status"] == "error"
    assert "onto itself" in result["result"]["errors"][0]["error"]
    assert "Keep me." in (installed / "SKILL.md").read_text(encoding="utf-8")


# --- run_feynman ---------------------------------------------------------------------------

# What npm's cmd-shim writes for a package binary on Windows.
_NPM_SHIM = "\r\n".join([
    "@ECHO off",
    "GOTO start",
    ":find_dp0",
    "SET dp0=%~dp0",
    "EXIT /b",
    ":start",
    "SETLOCAL",
    "CALL :find_dp0",
    "",
    r'IF EXIST "%dp0%\node.exe" (',
    r'  SET "_prog=%dp0%\node.exe"',
    ") ELSE (",
    '  SET "_prog=node"',
    "  SET PATHEXT=%PATHEXT:;.JS;=;%",
    ")",
    "",
    r'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  '
    r'"%dp0%\node_modules\@scope\feynman\bin\feynman.js" %*',
    "",
])


def _injection(marker: Path) -> str:
    return f'x" & echo PWNED> {marker} & "'


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "args",
    [
        [],
        ["-c", "print(1)"],
        ["ALPHA", "search", "x"],
        ["alpha", "search", "--exec", "x"],
        ["alpha", "search", "--mode=semantic", "x"],
        ["alpha", "search", "--mode", "--exec"],
        ["alpha", "search", "--mode"],
        ["alpha", "search", "-rf"],
        ["alpha", "search", "line\nbreak"],
        ["alpha", "search", "x" * 2001],
        ["alpha"] * 33,
        "alpha search x",
    ],
)
async def test_run_feynman_refuses_arguments_before_starting_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: Any,
) -> None:
    async def forbidden(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("No process may start for refused arguments")

    monkeypatch.setattr(skills, "_feynman_command", lambda: (["feynman"], None))
    monkeypatch.setattr(skills.asyncio, "create_subprocess_exec", forbidden)

    result = await aexecute_tool("run_feynman", {"args": args}, _ctx(tmp_path))

    assert result["status"] == "error"
    assert result["result"]["available"] is True


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt", reason="only Windows starts a .cmd file through cmd.exe")
async def test_run_feynman_never_starts_a_command_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "feynman.cmd").write_bytes(b"@echo off\r\necho ARGS=%*\r\n")
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    marker = tmp_path / "marker.txt"

    result = await aexecute_tool("run_feynman", {"args": ["alpha", "search", _injection(marker)]}, _ctx(tmp_path))

    assert result["status"] == "error"
    assert "cmd.exe" in result["error"]
    assert not marker.exists()


@pytest.mark.asyncio
@pytest.mark.skipif(os.name != "nt" or shutil.which("node") is None,
                    reason="needs Windows, where npm installs a .cmd shim, and node")
async def test_run_feynman_starts_the_node_script_behind_an_npm_shim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    script = bin_dir / "node_modules" / "@scope" / "feynman" / "bin" / "feynman.js"
    script.parent.mkdir(parents=True)
    script.write_text("console.log(JSON.stringify(process.argv.slice(2)));\n", encoding="utf-8", newline="\n")
    (bin_dir / "feynman.cmd").write_bytes(_NPM_SHIM.encode("ascii"))
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ.get("PATH", ""))
    marker = tmp_path / "marker.txt"
    payload = _injection(marker)

    result = await aexecute_tool(
        "run_feynman", {"args": ["alpha", "search", "--mode", "semantic", payload]}, _ctx(tmp_path))

    assert result["status"] == "ok", result
    # The text reached the CLI as one argument, exactly; cmd.exe never read it.
    assert json.loads(result["result"]["stdout"]) == ["alpha", "search", "--mode", "semantic", payload]
    assert not marker.exists()
