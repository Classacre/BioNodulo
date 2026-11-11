from __future__ import annotations

import json
from pathlib import Path

import pytest


def test_effective_dump_redacts_api_secrets() -> None:
    from bionodulo.core.config import Settings

    settings = Settings(api_secrets={"openai_key": "sk-super-secret"})
    dump = settings.effective_dump()

    assert "sk-super-secret" not in json.dumps(dump)
    values = dump["api_secrets"]
    assert isinstance(values, dict)
    assert set(values.values()) == {"***"}


def test_effective_dump_redacts_nested_secret_like_values() -> None:
    from bionodulo.core.config import ExecutionSettings, Settings

    settings = Settings(
        api_secrets={"k": "v"},
        tool_paths={"samtools": "/usr/bin/samtools"},
        execution=ExecutionSettings(on_interrupt="auto_resume"),
    )
    dump = settings.effective_dump()

    assert dump["tool_paths"] == {"samtools": "/usr/bin/samtools"}
    assert dump["execution"]["on_interrupt"] == "auto_resume"
    assert json.dumps(dump).count("***") >= 1


def test_effective_dump_includes_env_override_nested_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo.core.config import Settings

    monkeypatch.setenv("BIONODULO_EXECUTION__ON_INTERRUPT", "auto_resume")
    settings = Settings.from_env()

    assert settings.execution.on_interrupt == "auto_resume"
    assert settings.effective_dump()["execution"]["on_interrupt"] == "auto_resume"

    monkeypatch.setenv("BIONODULO_EXECUTION__ON_INTERRUPT", "bogus")
    assert Settings.from_env().execution.on_interrupt == "manual"


def test_main_dump_effective_config_prints_json_without_server(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from bionodulo import cli

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv(
        "BIONODULO_API_SECRETS",
        json.dumps({"provider": "super-secret-value"}),
    )

    cli.dump_effective_config()

    printed = json.loads(capsys.readouterr().out)
    assert printed["execution"]["on_interrupt"] == "manual"
    assert "super-secret-value" not in json.dumps(printed)
    assert printed["api_secrets"] == {"provider": "***"}


def test_main_parses_dump_config_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    from bionodulo import cli

    calls: list[str] = []
    for name in ("BIONODULO_ROOT", "BIONODULO_HOST", "BIONODULO_PORT"):
        monkeypatch.setenv(name, "")  # restored after the CLI exports its own

    def _fake_dump() -> None:
        calls.append("dumped")

    monkeypatch.setattr(cli, "dump_effective_config", _fake_dump)
    monkeypatch.setattr(
        "sys.argv",
        ["main.py", "--dump-config", "--host", "0.0.0.0"],
    )

    cli.main()

    assert calls == ["dumped"]


def test_effective_config_route_masks_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    import server

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.setenv("BIONODULO_API_SECRETS__PROVIDER", "super-secret-value")
    monkeypatch.setenv("BIONODULO_EXECUTION__MAX_WORKERS", "2")

    with TestClient(server.create_app()) as client:
        body = client.get("/api/config/effective").json()

    assert body["api_secrets"] == {"provider": "***"}
    assert "super-secret-value" not in json.dumps(body)
    assert body["execution"]["max_workers"] == 2
    assert body["runs_dir"] == str(tmp_path.resolve() / "runs")
