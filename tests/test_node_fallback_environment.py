"""A tool a node starts itself, without an engine context, gets none of the app's secrets."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.builtin.ncbi_family.adapter import run_command
from tests.support.builtin_registry import builtin_node_class

SECRET_NAMES = ("AWS_SECRET_ACCESS_KEY", "OPENAI_API_KEY", "NCBI_API_KEY", "BIONODULO_RUN_TOKEN")
PLAIN_NAME = "BIONODULO_TEST_PLAIN_SETTING"


class _Finished:
    returncode = 0

    async def communicate(self) -> tuple[bytes, bytes]:
        return b"", b""


@pytest.fixture
def started_with(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """The environment of every program started; one started without ``env`` inherits the app's."""
    for name in SECRET_NAMES:
        monkeypatch.setenv(name, "made-up")
    monkeypatch.setenv(PLAIN_NAME, "plain")
    environments: list[dict[str, str]] = []

    async def start(*command: str, env: dict[str, str] | None = None, **_: Any) -> _Finished:
        environments.append(dict(os.environ if env is None else env))
        if "-out" in command:
            Path(command[command.index("-out") + 1]).write_text("<BlastOutput/>", encoding="utf-8")
        return _Finished()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    return environments


def _assert_no_secrets(environments: list[dict[str, str]]) -> None:
    assert len(environments) == 1
    given = {name.upper(): value for name, value in environments[0].items()}
    assert not [name for name in SECRET_NAMES if name in given]
    assert given["PATH"] == os.environ["PATH"]
    assert given[PLAIN_NAME] == "plain"


def test_blast_without_a_context_gets_no_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, started_with: list[dict[str, str]]
) -> None:
    monkeypatch.chdir(tmp_path)
    query, subject = tmp_path / "query.fa", tmp_path / "subject.fa"
    query.write_text(">q\nACGT\n", encoding="utf-8")
    subject.write_text(">s\nACGTACGT\n", encoding="utf-8")

    asyncio.run(builtin_node_class("bp_blast")().run(query=str(query), subject=str(subject), program="blastn"))

    _assert_no_secrets(started_with)


def test_an_ncbi_tool_without_a_context_gets_no_secret(
    tmp_path: Path, started_with: list[dict[str, str]]
) -> None:
    asyncio.run(run_command(["prefetch", "--version"], tmp_path, None))

    _assert_no_secrets(started_with)
