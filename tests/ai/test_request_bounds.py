"""Size bounds on AI chat requests and what the assistant may read from the workspace."""

from __future__ import annotations

import base64
import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from bionodulo.ai.assistant import MAX_INLINE_TEXT_CHARS, _build_anthropic_content, _build_openai_content
from bionodulo.ai.tools import ToolContext, execute_tool
from bionodulo.api.schemas import (
    AI_MAX_FILE_CONTENT_CHARS,
    AI_MAX_FILES,
    AI_MAX_HISTORY_ITEMS,
    AI_MAX_MESSAGE_CHARS,
    AIChatRequest,
)


def _file(content: str = "data:text/plain;base64,aGk=", name: str = "a.txt") -> dict[str, str]:
    return {"name": name, "mime_type": "text/plain", "content": content}


@pytest.fixture(scope="module")
def client(tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    from server import create_app

    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BIONODULO_ROOT", str(tmp_path_factory.mktemp("ai-bounds")))
        with TestClient(create_app()) as test_client:
            yield test_client


@pytest.mark.parametrize("route", ["/api/ai/chat", "/api/ai/chat/stream"])
@pytest.mark.parametrize(
    "body",
    [
        {"message": "x" * 300_000},
        {"message": "hi", "history": [{"role": "user", "content": "x" * (AI_MAX_MESSAGE_CHARS + 1)}]},
        {"message": "hi", "files": [_file() for _ in range(AI_MAX_FILES + 1)]},
        {"message": "hi", "files": [_file("A" * (AI_MAX_FILE_CONTENT_CHARS + 1))]},
        {"message": "hi", "files": [_file(name="n" * 256)]},
    ],
    ids=["message", "history-item", "file-count", "file-size", "file-name"],
)
def test_oversized_chat_requests_are_rejected_before_any_model_call(
    client: TestClient, route: str, body: dict[str, Any],
) -> None:
    assert client.post(route, json=body).status_code == 422


def test_a_full_five_megabyte_attachment_from_the_editor_fits() -> None:
    data_url = "data:application/pdf;base64," + base64.b64encode(b"\0" * (5 * 1024 * 1024)).decode("ascii")

    request = AIChatRequest(message="hi", files=[_file(data_url, "paper.pdf")] * AI_MAX_FILES)

    assert len(request.files) == AI_MAX_FILES


def test_long_editor_sessions_keep_only_the_most_recent_history() -> None:
    history = [{"role": "user", "content": f"turn {index}"} for index in range(AI_MAX_HISTORY_ITEMS + 50)]

    request = AIChatRequest(message="hi", history=history)

    assert len(request.history) == AI_MAX_HISTORY_ITEMS
    assert request.history[-1] == {"role": "user", "content": f"turn {AI_MAX_HISTORY_ITEMS + 49}"}
    with pytest.raises(ValidationError):
        AIChatRequest(message="x" * (AI_MAX_MESSAGE_CHARS + 1))


@pytest.mark.parametrize("builder", [_build_openai_content, _build_anthropic_content])
def test_large_text_attachments_are_truncated_with_a_visible_notice(builder: Any) -> None:
    text = "A" * (MAX_INLINE_TEXT_CHARS + 10)
    data_url = "data:text/plain;base64," + base64.b64encode(text.encode()).decode("ascii")

    blocks = builder("look", [_file(data_url, "big.txt")])

    inlined = blocks[-1]["text"]
    assert "A" * MAX_INLINE_TEXT_CHARS in inlined
    assert "A" * (MAX_INLINE_TEXT_CHARS + 1) not in inlined
    assert "[File truncated: only the first 200,000 characters are included]" in inlined


def _read(ctx: ToolContext, path: str) -> dict[str, Any]:
    return execute_tool("read_workspace_file", {"path": path, "max_bytes": 200_000}, ctx)


def test_read_workspace_file_refuses_settings_and_secret_files(tmp_path: Path) -> None:
    custom_settings = tmp_path / "profile" / "my-settings.json"
    custom_settings.parent.mkdir()
    custom_settings.write_text(json.dumps({"bionodulo.llm.apiKey": "sk-live"}), encoding="utf-8")
    for name in ("bionodulo.settings.json", "bionodulo.yaml", ".env", ".bionodulo_jwt_secret", "server.key"):
        (tmp_path / name).write_text("api_key: sk-live\n", encoding="utf-8")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path, settings_file=custom_settings))

    for path in ("profile/my-settings.json", "bionodulo.settings.json", "bionodulo.yaml", ".env",
                 ".bionodulo_jwt_secret", "server.key", "profile/../.env"):
        result = _read(ctx, path)
        assert result["status"] == "error", path
        assert "sk-live" not in json.dumps(result)


def test_read_workspace_file_masks_secret_values_in_json_and_yaml(tmp_path: Path) -> None:
    (tmp_path / "service.json").write_text(
        json.dumps({"endpoint": "https://example.org", "api_key": "sk-live", "nested": {"token": "t-live"}}),
        encoding="utf-8",
    )
    (tmp_path / "service.yaml").write_text("endpoint: https://example.org\npassword: hunter2\n", encoding="utf-8")
    plain = '{\n  "nodes": [],   "name": "kept as written"\n}\n'
    (tmp_path / "workflow.json").write_text(plain, encoding="utf-8")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    service_json = json.loads(_read(ctx, "service.json")["result"]["content"])
    service_yaml = yaml.safe_load(_read(ctx, "service.yaml")["result"]["content"])
    workflow = _read(ctx, "workflow.json")["result"]["content"]

    assert service_json == {"endpoint": "https://example.org", "api_key": "***", "nested": {"token": "***"}}
    assert service_yaml == {"endpoint": "https://example.org", "password": "***"}
    assert workflow == (tmp_path / "workflow.json").read_text(encoding="utf-8")
