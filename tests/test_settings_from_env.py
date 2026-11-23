"""Settings.from_env: config file, environment overrides, types and unknown keys."""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from bionodulo.core.config import ExecutionSettings, Settings
from bionodulo.core.workspace import default_workspace_root

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key in [key for key in os.environ if key.startswith("BIONODULO_")]:
        if key not in {"BIONODULO_STATE_DIR", "BIONODULO_EXTERNAL_BINARY_OFFLINE"}:
            monkeypatch.delenv(key)
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    return tmp_path


def _write_config(workspace: Path, text: str) -> None:
    (workspace / "bionodulo.yaml").write_text(text, encoding="utf-8")


def test_env_override_changes_one_key_and_keeps_the_rest_of_the_section(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_config(workspace, "execution:\n  max_workers: 8\n  on_interrupt: auto_resume\n")
    monkeypatch.setenv("BIONODULO_EXECUTION__TIMEOUT_SECONDS", "1")

    execution = Settings.from_env().execution

    assert execution.max_workers == 8
    assert execution.on_interrupt == "auto_resume"
    assert execution.timeout_seconds == 1


def test_integer_settings_read_one_as_one(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_EXECUTION__MAX_WORKERS", "1")

    max_workers = Settings.from_env().execution.max_workers

    assert max_workers == 1
    assert type(max_workers) is int


def test_on_interrupt_from_the_environment(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_EXECUTION__ON_INTERRUPT", "auto_resume")
    assert Settings.from_env().execution.on_interrupt == "auto_resume"

    monkeypatch.setenv("BIONODULO_EXECUTION__ON_INTERRUPT", "bogus")
    assert Settings.from_env().execution.on_interrupt == "manual"


def test_unknown_keys_are_logged_and_ignored(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _write_config(workspace, "hpc:\n  enabled: true\nruns_dir: elsewhere\nexecution:\n  stop_on_error: true\n")
    monkeypatch.setenv("BIONODULO_EXECUTION__BOGUS", "1")

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        settings = Settings.from_env()

    assert settings.execution == ExecutionSettings()
    assert settings.runs_dir == workspace.resolve() / "runs"
    warned = caplog.text
    for name in ("'hpc'", "'runs_dir'", "'execution.stop_on_error'", "'execution.bogus'"):
        assert name in warned


def test_values_of_the_wrong_type_are_ignored_without_quoting_them(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _write_config(workspace, "execution:\n  max_workers: lots\n  timeout_seconds: '90'\ncache_dir: [a, b]\n")
    monkeypatch.setenv("BIONODULO_API_SECRETS", "not-json-secret-value")

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        settings = Settings.from_env()

    assert settings.execution.max_workers == ExecutionSettings().max_workers
    assert settings.execution.timeout_seconds == 90
    assert settings.cache_dir == workspace.resolve() / "cache"
    assert settings.api_secrets == {}
    assert "'execution.max_workers'" in caplog.text
    assert "'cache_dir'" in caplog.text
    assert "not-json-secret-value" not in caplog.text


def test_a_bare_off_is_refused_and_a_quoted_off_is_kept(
    workspace: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _write_config(workspace, "execution:\n  env_isolation: off\n  content_hashing: off\n")

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        execution = Settings.from_env().execution

    assert execution.env_isolation == "auto"
    assert execution.content_hashing == "fast"
    assert "'execution.env_isolation'" in caplog.text
    assert "'execution.content_hashing'" in caplog.text
    assert "quote on/off" in caplog.text

    _write_config(workspace, 'execution:\n  env_isolation: "off"\n  content_hashing: "off"\n')

    execution = Settings.from_env().execution

    assert execution.env_isolation == "off"
    assert execution.content_hashing == "off"


def test_secret_values_stay_text(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write_config(workspace, "api_secrets:\n  from_file: abc\n  pin: 1234\n")
    monkeypatch.setenv("BIONODULO_API_SECRETS__NCBI_API_KEY", "000123")

    assert Settings.from_env().api_secrets == {"from_file": "abc", "pin": "1234", "ncbi_api_key": "000123"}


def test_whole_section_as_json_in_the_environment(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_API_SECRETS", '{"provider": "value"}')

    assert Settings.from_env().api_secrets == {"provider": "value"}


def test_execution_section_as_json_in_the_environment(workspace: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_EXECUTION", '{"max_workers": 2}')

    assert Settings.from_env().execution.max_workers == 2


@pytest.mark.parametrize("keyed_first", [True, False])
def test_a_json_section_merges_with_the_file_and_keyed_variables_refine_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, keyed_first: bool
) -> None:
    _write_config(workspace, "execution:\n  on_interrupt: auto_resume\n  timeout_seconds: 10\n")
    variables = [
        ("BIONODULO_EXECUTION__TIMEOUT_SECONDS", "20"),
        ("BIONODULO_EXECUTION", '{"max_workers": 2, "timeout_seconds": 30}'),
    ]
    # The environment lists variables in the order they were set.
    for name, value in variables if keyed_first else reversed(variables):
        monkeypatch.setenv(name, value)

    execution = Settings.from_env().execution

    assert execution.max_workers == 2
    assert execution.timeout_seconds == 20
    assert execution.on_interrupt == "auto_resume"


@pytest.mark.parametrize("keyed_first", [True, False])
def test_a_json_secrets_section_merges_with_the_file_and_keyed_variables_win(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, keyed_first: bool
) -> None:
    _write_config(workspace, "api_secrets:\n  from_file: abc\n  shared: file\n")
    variables = [
        ("BIONODULO_API_SECRETS__SHARED", "keyed"),
        ("BIONODULO_API_SECRETS", '{"from_env": "json", "shared": "json"}'),
    ]
    for name, value in variables if keyed_first else reversed(variables):
        monkeypatch.setenv(name, value)

    assert Settings.from_env().api_secrets == {"from_file": "abc", "from_env": "json", "shared": "keyed"}


@pytest.mark.parametrize("value", ['{"max_workers": 2', '["max-workers-secret"]', "max-workers-secret", ""])
def test_a_section_that_is_not_a_json_object_is_ignored_without_quoting_it(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, value: str
) -> None:
    _write_config(workspace, "execution:\n  timeout_seconds: 10\n")
    monkeypatch.setenv("BIONODULO_EXECUTION", value)

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        execution = Settings.from_env().execution

    assert execution.max_workers == ExecutionSettings().max_workers
    assert execution.timeout_seconds == 10
    assert "'execution'" in caplog.text
    assert "max-workers-secret" not in caplog.text
    assert '{"max_workers"' not in caplog.text


def test_process_variables_are_not_read_as_settings(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    for name, value in {
        "BIONODULO_HOST": "0.0.0.0", "BIONODULO_PORT": "8123", "BIONODULO_EDITOR_MODE": "1",
        "BIONODULO_PROXY_SECRET": "x", "BIONODULO_CORS_ORIGINS": "*",
    }.items():
        monkeypatch.setenv(name, value)

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        Settings.from_env()

    assert caplog.text == ""


def test_relative_paths_follow_the_configured_project_root(workspace: Path, tmp_path_factory) -> None:
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    nodes = tmp_path_factory.mktemp("nodes")
    _write_config(
        workspace,
        f"project_root: {elsewhere.as_posix()}\ncache_dir: c\ncustom_nodes_dir: {nodes.as_posix()}\n",
    )

    settings = Settings.from_env()

    assert settings.project_root == elsewhere.resolve()
    assert settings.cache_dir == elsewhere.resolve() / "c"
    assert settings.custom_nodes_dir == nodes
    assert settings.runs_dir == elsewhere.resolve() / "runs"
    assert settings.settings_file == elsewhere.resolve() / "bionodulo.settings.json"


def test_config_file_from_the_environment(workspace: Path, monkeypatch: pytest.MonkeyPatch, tmp_path_factory) -> None:
    config = tmp_path_factory.mktemp("conf") / "custom.yaml"
    config.write_text("execution:\n  content_hashing: strong\n", encoding="utf-8")
    _write_config(workspace, 'execution:\n  content_hashing: "off"\n')
    monkeypatch.setenv("BIONODULO_CONFIG", str(config))

    assert Settings.from_env().execution.content_hashing == "strong"


def test_a_config_file_that_is_not_a_mapping_is_ignored(workspace: Path, caplog: pytest.LogCaptureFixture) -> None:
    _write_config(workspace, "- just\n- a list\n")

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        settings = Settings.from_env()

    assert settings.execution == ExecutionSettings()
    assert "must hold a mapping" in caplog.text


def test_default_project_root_is_the_workspace_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BIONODULO_ROOT", raising=False)
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)

    assert Settings.from_env().project_root == default_workspace_root()
    assert Settings().project_root == default_workspace_root()


def test_the_shipped_example_loads_cleanly(workspace: Path, caplog: pytest.LogCaptureFixture) -> None:
    shutil.copy(REPO_ROOT / "bionodulo.yaml.example", workspace / "bionodulo.yaml")

    with caplog.at_level(logging.WARNING, logger="bionodulo.core.config"):
        settings = Settings.from_env()

    assert caplog.text == ""
    assert settings.project_root == workspace.resolve()
    assert settings.execution == ExecutionSettings()
    assert settings.api_secrets == {}


def test_the_app_starts_with_the_shipped_example(workspace: Path) -> None:
    import server

    shutil.copy(REPO_ROOT / "bionodulo.yaml.example", workspace / "bionodulo.yaml")

    with TestClient(server.create_app()) as client:
        assert client.get("/api/health").status_code == 200
