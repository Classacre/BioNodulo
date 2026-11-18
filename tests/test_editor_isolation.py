"""Shared editor processes must never expose per-user filesystem/runtime state."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def editor_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "editor-test-secret")
    monkeypatch.setenv("BIONODULO_HOSTED_AI", "1")
    from server import create_app

    with TestClient(create_app(), headers={"X-Bionodulo-Session": "editor-test-secret"}) as client:
        yield client


def test_shared_editor_blocks_stateful_routes_and_proxy_prefixes(editor_client: TestClient, tmp_path: Path) -> None:
    for method, path in [
        ("GET", "/settings"),
        ("POST", "/settings"),
        ("POST", "/settings/bionodulo.llm.baseUrl"),
        ("GET", "/workspace/file?path=bionodulo.settings.json"),
        ("GET", "/workspace/download?path=bionodulo.settings.json"),
        ("GET", "/workspace/files"),
        ("POST", "/workspace/cloud-directory-archive"),
        ("POST", "/workspace/cloud-upload-directory"),
        ("POST", "/getting-started/download"),
        ("POST", "/collab/tunnel"),
        ("POST", "/collab/rooms"),
        ("POST", "/workflow_triggers/evaluate"),
        ("GET", "/desktop/session"),
        ("POST", "/runs"),
        ("POST", "/object_info"),
        ("POST", "/registry/nodes"),
        ("DELETE", "/registry/nodes"),
        ("GET", "/registry/nodes/private"),
    ]:
        for prefix in ("/api", "/proxy/8000/api"):
            response = editor_client.request(method, prefix + path, json={})
            assert response.status_code == 403, (method, prefix + path, response.status_code)
    assert not (tmp_path / "bionodulo.settings.json").exists()


def test_shared_editor_refuses_routes_it_never_used(editor_client: TestClient) -> None:
    # The hosted editor never called these; the anonymous host details and the
    # local file download in particular must not be reachable through it.
    for method, path in [
        ("GET", "/api/host_status"),
        ("GET", "/api/workspace/download?path=templates/data/smoke/paired_R1.fastq"),
        ("HEAD", "/api/workspace/download?path=templates/data/smoke/paired_R1.fastq"),
        ("GET", "/api/i18n"),
        ("GET", "/api/docs/getting-started"),
        ("GET", "/api/examples/workflows/example.json"),
        ("POST", "/api/workflow/extract"),
        ("POST", "/api/ai/chat"),
    ]:
        assert editor_client.request(method, path).status_code == 403, (method, path)


def test_editor_allowlist_names_only_registered_routes(editor_client: TestClient) -> None:
    from starlette.routing import Match

    from bionodulo.api.editor_policy import EDITOR_GET_PATHS, EDITOR_GET_PREFIXES, EDITOR_POST_PATHS

    # The editor's catch-all answers every path once it is built; it serves no API.
    routes = [route for route in editor_client.app.router.routes if getattr(route, "path", "") != "/{path:path}"]

    def served(method: str, path: str) -> bool:
        scope = {"type": "http", "method": method, "path": path, "root_path": ""}
        return any(route.matches(scope)[0] is Match.FULL for route in routes)

    # "/" and "/assets" are the built editor itself, served only when web/dist exists.
    shell = {"/", "/assets"}
    for path in sorted((EDITOR_GET_PATHS | set(EDITOR_GET_PREFIXES)) - shell):
        assert served("GET", path), path
    for path in sorted(EDITOR_POST_PATHS):
        assert served("POST", path), path


def test_shared_editor_keeps_stateless_editing_available(editor_client: TestClient) -> None:
    assert editor_client.get("/api/config").json()["editorMode"] is True
    assert editor_client.get("/api/object_info").status_code == 200
    assert editor_client.get("/api/workflow_templates").status_code == 200
    assert editor_client.post("/api/workflow/validate", json={"workflow": {"nodes": [], "edges": []}}).status_code == 200


def test_shared_editor_serves_packaged_registry_search_and_generated_metadata(editor_client: TestClient) -> None:
    first = editor_client.get("/api/registry/nodes", params={"limit": 1})
    assert first.status_code == 200
    page = first.json()
    assert page["total"] == page["snapshot"]["records"] > 1
    entry = page["entries"][0]
    search = editor_client.get("/proxy/8000/api/registry/nodes", params={"q": entry["accession"], "limit": 1})
    assert search.status_code == 200
    assert search.json()["entries"][0]["node_id"] == entry["node_id"]
    info = editor_client.get(f"/api/object_info/{entry['node_id']}")
    assert info.status_code == 200
    assert info.json()["registry_origin"]["source_snapshot_sha256"] == page["snapshot"]["sha256"]
    assert info.json()["registry_origin"]["execution_status"] == "definition_only"
    assert editor_client.get("/api/registry/nodes", headers={"X-Bionodulo-Session": ""}).status_code == 401
    assert editor_client.get("/api/registry/nodes?limit=101").status_code == 422


def test_shared_editor_does_not_load_old_shared_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    monkeypatch.setenv("BIONODULO_PROXY_SECRET", "editor-test-secret")
    path = tmp_path / "bionodulo.settings.json"
    previous = json.dumps({"bionodulo.llm.apiKey": "old-tenant-test-key", "bionodulo.llm.baseUrl": "https://other.example"})
    path.write_text(previous, encoding="utf-8")
    app = create_app()
    assert app.state.settings_manager.get("bionodulo.llm.apiKey") == ""
    assert app.state.settings_manager.get("bionodulo.llm.baseUrl") == ""
    assert path.read_text(encoding="utf-8") == previous


def test_shared_chat_uses_only_the_proxy_verified_identity(
    editor_client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bionodulo.api import ai_routes
    from bionodulo.ai.hosted import HOSTED_MODEL, HOSTED_PROVIDER, hosted_api_base

    calls = []

    async def fake_chat(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(steps=[], reply="ok", proposed_workflow=None, proposed_description=None)

    monkeypatch.setattr(ai_routes, "chat_with_tools", fake_chat)
    endpoint = "/api/ai/chat/stream"
    body = {"message": "hello", "provider": "custom", "model": "untrusted-model"}
    assert editor_client.post(endpoint, json=body).status_code == 401
    assert editor_client.post(endpoint, json=body, headers={"Authorization": "Bearer direct-token"}).status_code == 401
    response = editor_client.post(endpoint, json=body, headers={"X-Bionodulo-Authorization": "Bearer verified-test-token"})
    assert response.status_code == 200
    assert len(calls) == 1
    assert calls[0]["api_key"] == "verified-test-token"
    assert calls[0]["provider"] == HOSTED_PROVIDER
    assert calls[0]["model"] == HOSTED_MODEL
    assert calls[0]["api_base"] == hosted_api_base()


def test_stream_emits_live_steps_and_terminal_error(editor_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.api import ai_routes
    from bionodulo.ai.assistant import ChatStep

    async def fake_chat(**kwargs):
        kwargs["on_step"](ChatStep(type="tool_call", name="get_workflow_summary", id="call_1", status="running"))
        kwargs["on_step"](ChatStep(type="tool_result", name="get_workflow_summary", id="call_1", status="completed", duration_ms=2))
        raise RuntimeError("upstream failed")

    monkeypatch.setattr(ai_routes, "chat_with_tools", fake_chat)
    response = editor_client.post(
        "/api/ai/chat/stream", json={"message": "inspect"},
        headers={"X-Bionodulo-Authorization": "Bearer verified-test-token"},
    )
    assert response.status_code == 200
    events = [json.loads(line.removeprefix("data: ")) for line in response.text.splitlines()
              if line.startswith("data: {")]
    assert [event["type"] for event in events] == ["tool_call", "tool_result", "error"]
    assert events[0]["id"] == events[1]["id"] == "call_1"
    assert events[-1]["status"] == "error" and events[-1]["content"]
    assert response.text.endswith("data: [DONE]\n\n")


@pytest.mark.asyncio
async def test_shared_editor_blocks_assistant_file_execution_and_settings_tools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from bionodulo.ai.tools import ToolContext, aexecute_tool, execute_tool, get_tool

    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")

    def forbidden(*args, **kwargs):
        raise AssertionError("Stateful tool implementation must not be reached")

    for name in (
        "write_custom_node", "download_dataset", "read_workspace_file", "import_skills", "run_feynman",
        "save_as_template", "get_settings", "read_run_logs", "run_workflow", "update_setting", "get_run_events",
    ):
        tool = get_tool(name)
        assert tool is not None
        monkeypatch.setattr(tool, "execute", forbidden)
        for result in (execute_tool(name, {}, ToolContext()), await aexecute_tool(name, {}, ToolContext())):
            assert result["status"] == "error"
            assert "disabled in shared editor mode" in result["error"]


def test_shared_editor_keeps_request_scoped_graph_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.ai.tools import ToolContext, execute_tool

    monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
    first = ToolContext(workflow={"name": "First", "nodes": [], "edges": []})
    second = ToolContext(workflow={"name": "Second", "nodes": [], "edges": []})
    result = execute_tool("set_workflow_name", {"name": "Edited"}, first)
    assert result["status"] == "ok"
    assert second.workflow["name"] == "Second"


def test_shared_editor_skills_cannot_read_other_tenants_packs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    from bionodulo.ai import skills

    skills.invalidate_cache()
    monkeypatch.setattr(skills, "BUNDLED_SKILLS_DIR", tmp_path / "bundled")
    monkeypatch.setattr(skills, "USER_SKILLS_DIR", tmp_path / "user")
    for folder in (tmp_path / "bundled", tmp_path / "user", tmp_path / "workspace" / "skills"):
        folder.mkdir(parents=True)
        name = "private" if folder.name == "skills" else folder.name
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Test\n---\nTest body.", encoding="utf-8")
    try:
        monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
        assert skills.list_skills(tmp_path / "workspace")["count"] == 3
        monkeypatch.setenv("BIONODULO_EDITOR_MODE", "1")
        result = skills.list_skills(tmp_path / "workspace")
        assert [skill["name"] for skill in result["skills"]] == ["bundled"]
        assert skills.get_skill_body("private", tmp_path / "workspace") is None
    finally:
        skills.invalidate_cache()
