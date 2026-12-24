"""The preview of a run shows no secret with an apostrophe, whichever way the shell quoting wrote it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.dry_run import redact_command
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode, render_command_for_run

SECRETS = ["ab'cdefgh12", "a'b", "ab\"c'd$e f", "it's 'two'"]


class ShellTool(CommandNode):
    """Hands its key to a tool in each way a node does."""

    NODE_ID = "quoted_secret_shell_tool"
    SHELL = True
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("out",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"api_key": ("STRING", {})}, "optional": {"sample": ("STRING", {"default": "left right"})}}

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        key = inputs["api_key"]
        return [
            "tool", key, "--name", inputs.get("sample", "left right"), f"--k={key}", "--password", key,
            f"https://host/data?t={key}", ">", "out.txt",
        ]


class ListTool(ShellTool):
    NODE_ID = "quoted_secret_list_tool"
    SHELL = False


class Registry:
    def get(self, node_type: str) -> type | None:
        return {tool.NODE_ID: tool for tool in (ShellTool, ListTool)}.get(node_type)


def _pieces(secret: str) -> list[str]:
    return [secret, *(secret[start:start + 3] for start in range(len(secret) - 2))]


def _shown(tool: type[ShellTool], secret: str) -> Any:
    params = {"api_key": secret, "sample": "left right"}
    command, _log = render_command_for_run(tool, dict(params))
    return redact_command(command, params)


@pytest.mark.parametrize("secret", SECRETS)
def test_a_shell_command_shows_no_piece_of_the_secret_and_reads_as_before(secret: str) -> None:
    shown = _shown(ShellTool, secret)

    assert isinstance(shown, str)
    assert not [piece for piece in _pieces(secret) if piece in shown]
    # The quotes around a value stay where the shell needed them.
    words = shown.replace("'***'", "***").replace("'--k=***'", "--k=***")
    assert words.startswith("tool *** --name 'left right' --k=*** --password *** ")
    assert "https://host/data?t=***" in words
    assert words.endswith("> out.txt")


@pytest.mark.parametrize("secret", SECRETS)
def test_an_argument_list_shows_no_piece_of_the_secret(secret: str) -> None:
    assert _shown(ListTool, secret) == [
        "tool", "***", "--name", "left right", "--k=***", "--password", "***", "https://host/data?t=***", ">", "out.txt",
    ]


def test_a_secret_without_an_apostrophe_gives_the_text_it_always_gave() -> None:
    assert _shown(ShellTool, "plain secret 99") == (
        "tool '***' --name 'left right' '--k=***' --password '***' 'https://host/data?t=***' > out.txt"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [ShellTool, ListTool])
@pytest.mark.parametrize("secret", SECRETS)
async def test_a_whole_dry_run_holds_no_piece_of_the_secret(tmp_path: Path, tool: type[ShellTool], secret: str) -> None:
    executor = WorkflowExecutor(workspace_dir=tmp_path, registry=Registry())
    workflow = {"nodes": [{"id": "n", "type": tool.NODE_ID, "params": {"api_key": secret}}], "edges": []}

    plan = await executor.dry_run("plan", workflow)

    assert plan["status"] == "dry_run", plan
    command = plan["nodes"][0]["command"]
    text = json.dumps({**plan["nodes"][0], "command": command if isinstance(command, str) else " ".join(command)})
    assert "***" in text
    # As the plan holds it and as JSON writes it.
    pieces = {form for piece in _pieces(secret) for form in (piece, json.dumps(piece)[1:-1])}
    assert not [piece for piece in pieces if piece in text]
