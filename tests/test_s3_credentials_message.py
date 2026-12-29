"""An S3 step that finds no AWS credentials says what to do."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.credentials import redact_error_text
from bionodulo.execution.errors import NodeError
from bionodulo.execution.subprocess_runner import CommandExecutionError
from bionodulo.nodes.builtin.cloud_storage_family.adapter import NO_CREDENTIALS_MESSAGE
from tests.support.builtin_registry import builtin_node_class

# What AWS CLI 2.36.21 prints, with its exit code.
NO_CREDENTIALS = [
    ("upload failed: ./x to s3://b/x Unable to locate credentials\n", 1),
    ("fatal error: Unable to locate credentials\n", 1),
    ("\naws: [ERROR]: The config profile (lab) could not be found\n", 255),
]
ACCESS_DENIED = "fatal error: An error occurred (403) when calling the HeadObject operation: Access Denied\n"


@pytest.fixture(autouse=True)
def _aws_is_installed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name, *_, **__: f"/fixture/bin/{name}")


def _failing_context(tmp_path: Path, stderr: str, returncode: int) -> SimpleNamespace:
    """A context whose command fails as the engine's does: with an exception, not with a returned exit code."""

    async def run_command(command: list[str], **_: Any) -> dict[str, Any]:
        for word in command:
            if word.endswith(".bionodulo-part"):
                Path(word).write_text("half", encoding="utf-8")
        raise CommandExecutionError("aws s3 cp", returncode, tmp_path / "out", tmp_path / "err", stderr_tail=stderr)

    return SimpleNamespace(node_dir=tmp_path / "step", run_command=run_command)


def _run(node_type: str, tmp_path: Path, context: SimpleNamespace, **inputs: Any) -> Any:
    if node_type == "s3_upload":
        source = tmp_path / "x.txt"
        source.write_text("upload me", encoding="utf-8")
        inputs["local_path"] = str(source)
    else:
        inputs["local_path"] = "x.txt"
    return asyncio.run(builtin_node_class(node_type)().run(bucket="bucket", key="x", context=context, **inputs))


@pytest.mark.parametrize("node_type", ["s3_upload", "s3_download"])
@pytest.mark.parametrize(("stderr", "returncode"), NO_CREDENTIALS)
def test_a_step_without_credentials_says_what_to_do(
    tmp_path: Path, node_type: str, stderr: str, returncode: int
) -> None:
    with pytest.raises(NodeError) as caught:
        _run(node_type, tmp_path, _failing_context(tmp_path, stderr, returncode))

    assert str(caught.value) == NO_CREDENTIALS_MESSAGE
    assert isinstance(caught.value.__cause__, CommandExecutionError)
    assert caught.value.__cause__.stderr_tail == stderr
    assert not list(tmp_path.rglob("*.bionodulo-part"))


@pytest.mark.parametrize("node_type", ["s3_upload", "s3_download"])
def test_another_aws_error_is_passed_on_unchanged(tmp_path: Path, node_type: str) -> None:
    with pytest.raises(CommandExecutionError) as caught:
        _run(node_type, tmp_path, _failing_context(tmp_path, ACCESS_DENIED, 1))

    assert caught.value.stderr_tail == ACCESS_DENIED
    assert not list(tmp_path.rglob("*.bionodulo-part"))


def test_an_anonymous_download_sends_an_unsigned_request(tmp_path: Path) -> None:
    commands: list[list[str]] = []

    async def run_command(command: list[str], **_: Any) -> dict[str, Any]:
        commands.append(command)
        Path(command[4]).write_text("public", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    context = SimpleNamespace(node_dir=tmp_path / "step", run_command=run_command)
    result = _run("s3_download", tmp_path, context, anonymous=True)

    assert "--no-sign-request" in commands[0]
    assert Path(result["outputs"]["local_path"]).read_text(encoding="utf-8") == "public"


def test_the_sentence_reaches_the_person_whole() -> None:
    # The editor cuts a message at 300 characters, and the engine puts
    # "Execution failed for <step>: " in front.
    assert len(NO_CREDENTIALS_MESSAGE) <= 270
    assert redact_error_text(NO_CREDENTIALS_MESSAGE) == NO_CREDENTIALS_MESSAGE
