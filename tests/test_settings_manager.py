from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from bionodulo.api.settings_routes import settings_router
from bionodulo.core.config import SettingsManager


def test_single_setting_is_visible_to_bulk_reads_and_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    manager = SettingsManager(path)
    app = FastAPI()
    app.state.settings_manager = manager
    app.include_router(settings_router, prefix="/api")

    with TestClient(app) as client:
        assert client.post("/api/settings/bionodulo.llm.provider", json={"value": "custom"}).status_code == 200
        assert client.get("/api/settings").json()["bionodulo.llm.provider"] == "custom"
        assert client.get("/api/settings/bionodulo.llm.provider").json() == {"bionodulo.llm.provider": "custom"}
        assert client.post("/api/settings", json={"settings": {"bionodulo.llm.provider": "litellm"}}).status_code == 200
        assert client.get("/api/settings/bionodulo.llm.provider").json() == {"bionodulo.llm.provider": "litellm"}

    reloaded = SettingsManager(path)
    assert reloaded.get("bionodulo.llm.provider") == "litellm"
    assert reloaded.get_all()["bionodulo.llm.provider"] == "litellm"


def test_bulk_read_masks_a_stored_secret_and_reports_an_empty_one_as_empty(tmp_path: Path) -> None:
    manager = SettingsManager(tmp_path / "settings.json")
    app = FastAPI()
    app.state.settings_manager = manager
    app.include_router(settings_router, prefix="/api")

    with TestClient(app) as client:
        assert client.get("/api/settings").json()["bionodulo.llm.apiKey"] == ""
        assert client.post("/api/settings", json={"settings": {"bionodulo.llm.apiKey": "sk-test-value"}}).status_code == 200
        payload = client.get("/api/settings").json()
        assert payload["bionodulo.llm.apiKey"] == "***"
        assert "sk-test-value" not in json.dumps(payload)
        assert client.post("/api/settings", json={"settings": {"bionodulo.llm.apiKey": ""}}).status_code == 200
        assert client.get("/api/settings").json()["bionodulo.llm.apiKey"] == ""

    assert manager.get("bionodulo.llm.apiKey") == ""


def test_legacy_nested_application_settings_are_migrated(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps({
        "bionodulo.llm.provider": "openai",
        "bionodulo": {"llm": {"provider": "custom", "baseUrl": "http://localhost:4000/v1"}},
    }), encoding="utf-8")

    manager = SettingsManager(path)
    assert manager.get("bionodulo.llm.provider") == "custom"
    assert manager.get("bionodulo.llm.baseUrl") == "http://localhost:4000/v1"
    assert manager.get_all()["bionodulo.llm.provider"] == "custom"
    assert "bionodulo" not in manager.get_all()
    manager.set_many({"bionodulo.llm.provider": "litellm"})
    assert SettingsManager(path).get("bionodulo.llm.provider") == "litellm"


def test_nested_bulk_application_settings_are_normalized(tmp_path: Path) -> None:
    manager = SettingsManager(tmp_path / "settings.json")
    manager.set_many({"bionodulo": {"llm": {"provider": "custom"}}})
    assert manager.get_all()["bionodulo.llm.provider"] == "custom"
    manager.set("bionodulo.llm.provider", "litellm")
    assert manager.get("bionodulo.llm.provider") == "litellm"


def test_reset_and_partial_files_use_defaults(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text('{"locale": "fr"}', encoding="utf-8")
    manager = SettingsManager(path)
    assert manager.get("bionodulo.llm.provider") == "openai"
    manager.set("bionodulo.llm.provider", "custom")
    manager.reset("bionodulo.llm.provider")
    assert manager.get("bionodulo.llm.provider") == "openai"
    assert manager.get_all()["bionodulo.llm.provider"] == "openai"
    assert manager.get("locale") == "fr"


def test_setting_ids_are_stored_literally(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    manager = SettingsManager(path)
    manager.set("bionodulo.queueHistorySize", 50)
    manager.set("editor.fontSize", 18)

    assert json.loads(path.read_text(encoding="utf-8")) == {"bionodulo.queueHistorySize": 50, "editor.fontSize": 18}
    assert SettingsManager(path).get("editor.fontSize") == 18


def test_defaults_are_only_the_settings_the_backend_reads(tmp_path: Path) -> None:
    defaults = SettingsManager(tmp_path / "settings.json").get_all()

    assert all(key.startswith(("bionodulo.llm.", "bionodulo.hpc.", "bionodulo.collab.")) for key in defaults)
    assert defaults["bionodulo.collab.enabled"] is False
    for retired in ("theme", "bionodulo.theme", "bionodulo.canvas.inlinePreviews",
                    "bionodulo.canvas.autoArrangePreviews", "bionodulo.collab.presence", "editor_settings"):
        assert retired not in defaults


def test_saving_does_not_copy_defaults_into_the_file(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    SettingsManager(path).set("bionodulo.llm.model", "local-model")

    assert json.loads(path.read_text(encoding="utf-8")) == {"bionodulo.llm.model": "local-model"}


def test_a_failed_save_keeps_the_previous_file(tmp_path: Path, monkeypatch) -> None:
    import os

    path = tmp_path / "settings.json"
    manager = SettingsManager(path)
    manager.set("bionodulo.llm.apiKey", "kept-key")
    before = path.read_bytes()

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", fail_replace)
    try:
        manager.set("bionodulo.llm.apiKey", "new-key")
    except OSError:
        pass
    else:
        raise AssertionError("the failed write must surface")

    assert path.read_bytes() == before
    assert [entry.name for entry in tmp_path.iterdir()] == ["settings.json"]
    assert SettingsManager(path).get("bionodulo.llm.apiKey") == "kept-key"


def test_editor_mode_settings_never_touch_the_disk(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    manager = SettingsManager(path, persistent=False)
    manager.set("bionodulo.llm.provider", "custom")

    assert manager.get("bionodulo.llm.provider") == "custom"
    assert not path.exists()


def test_assistant_settings_inspection_never_sends_provider_keys_to_the_model(tmp_path: Path) -> None:
    from bionodulo.ai.tools import ToolContext, execute_tool

    manager = SettingsManager(tmp_path / "settings.json")
    manager.set_many({"bionodulo.llm.apiKey": "private-test-key", "bionodulo.llm.provider": "custom"})
    result = execute_tool("get_settings", {}, ToolContext(settings_manager=manager))

    assert result["status"] == "ok"
    assert result["result"]["settings"]["bionodulo.llm.apiKey"] == "***"
    assert result["result"]["settings"]["bionodulo.llm.provider"] == "custom"
    assert "private-test-key" not in json.dumps(result)
    assert manager.get("bionodulo.llm.apiKey") == "private-test-key"
