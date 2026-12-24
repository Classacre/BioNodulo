"""S3 Download on a computer without the AWS program says what to do when the bucket refuses.

There the node fetches the object without credentials, whatever "anonymous"
says. No test here goes to the network.
"""

from __future__ import annotations

import asyncio
import email.message
import shutil
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.core.credentials import redact_error_text
from bionodulo.execution.errors import NodeError
from bionodulo.nodes.builtin.cloud_storage_family.s3_download import REFUSED_MESSAGE
from tests.support.builtin_registry import builtin_node_class


@pytest.fixture(autouse=True)
def _no_aws_program(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda *_, **__: None)


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://bucket.s3.amazonaws.com/x", code, "refused", email.message.Message(), None)


def _download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: Exception | None, **inputs: Any) -> Any:
    """Runs the node with a fetch that writes a part and then ends as *answer* says (None: the whole object)."""
    fetched: list[str] = []

    def fetch(url: str, transfer_path: Path) -> None:
        fetched.append(url)
        transfer_path.write_text("object", encoding="utf-8")
        transfer_path.with_name(f"{transfer_path.name}.part000").write_text("half", encoding="utf-8")
        if answer is not None:
            raise answer
        transfer_path.with_name(f"{transfer_path.name}.part000").unlink()

    node_class = builtin_node_class("s3_download")
    monkeypatch.setattr(node_class, "_fetch_https_anonymous", staticmethod(fetch))
    context = SimpleNamespace(node_dir=tmp_path / "step")
    try:
        return asyncio.run(node_class().run(bucket="bucket", key="x", local_path="x.txt", context=context, **inputs))
    finally:
        assert fetched == ["https://bucket.s3.amazonaws.com/x"]


def _leftovers(tmp_path: Path) -> list[Path]:
    return [path for path in tmp_path.rglob("*") if "bionodulo-part" in path.name]


@pytest.mark.parametrize("code", [401, 403])
@pytest.mark.parametrize("off", [{}, {"anonymous": False}])
def test_a_refused_download_says_what_to_do(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, off: dict[str, Any]
) -> None:
    refused = _http_error(code)

    with pytest.raises(NodeError) as caught:
        _download(tmp_path, monkeypatch, refused, **off)

    assert str(caught.value) == REFUSED_MESSAGE
    assert caught.value.__cause__ is refused
    assert _leftovers(tmp_path) == []


@pytest.mark.parametrize("code", [401, 403])
def test_with_anonymous_on_the_bucket_s_answer_stands_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int
) -> None:
    with pytest.raises(RuntimeError, match=rf"S3 Download anonymous HTTPS failed .*HTTP Error {code}"):
        _download(tmp_path, monkeypatch, _http_error(code), anonymous=True)

    assert _leftovers(tmp_path) == []


@pytest.mark.parametrize("anonymous", [False, True])
@pytest.mark.parametrize("answer", [_http_error(404), _http_error(500), TimeoutError("timed out"), OSError("no route")])
def test_any_other_failure_is_told_as_before(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: Exception, anonymous: bool
) -> None:
    with pytest.raises(RuntimeError, match="S3 Download anonymous HTTPS failed") as caught:
        _download(tmp_path, monkeypatch, answer, anonymous=anonymous)

    # Before Python 3.13 a TimeoutError leaves the worker thread as a new object.
    cause = caught.value.__cause__
    assert type(cause) is type(answer)
    assert str(cause) == str(answer)
    assert _leftovers(tmp_path) == []


def test_a_public_object_is_still_fetched_with_anonymous_off(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    result = _download(tmp_path, monkeypatch, None)

    assert Path(result["outputs"]["local_path"]).read_text(encoding="utf-8") == "object"


def test_the_sentence_reaches_the_person_whole() -> None:
    # The editor cuts a message at 300 characters, and the engine puts
    # "Execution failed for <step>: " in front: a step id of 50 characters fits.
    assert len(REFUSED_MESSAGE) <= 220
    assert redact_error_text(REFUSED_MESSAGE) == REFUSED_MESSAGE
