"""An executor built outside the server reads the same settings and imports nodes on demand."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from bionodulo.core.config import Settings
from bionodulo.execution import headless


class _Registry:
    """Records how the builder prepares the node registry."""

    index = True
    custom_error: Exception | None = None
    created: list[_Registry] = []

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        type(self).created.append(self)

    def has_index(self) -> bool:
        return self.index

    def load_builtin_nodes(self) -> int:
        self.calls.append(("builtins", None))
        return 0

    def load_custom_nodes(self, directory: Path) -> int:
        self.calls.append(("custom", directory))
        if self.custom_error is not None:
            raise self.custom_error
        return 0


@pytest.fixture
def registry_class(monkeypatch: pytest.MonkeyPatch) -> type[_Registry]:
    class Registry(_Registry):
        created: list[_Registry] = []

    monkeypatch.setattr(headless, "NodeRegistry", Registry)
    return Registry


def test_settings_come_from_the_workspace_and_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, registry_class: type[_Registry],
) -> None:
    (tmp_path / "bionodulo.yaml").write_text("execution:\n  env_isolation: always\n", encoding="utf-8")
    monkeypatch.setenv("BIONODULO_EXECUTION__CONTENT_HASHING", "strong")

    executor = headless.build_executor(tmp_path)
    try:
        assert executor.workspace_dir == tmp_path
        assert executor.settings.project_root == tmp_path.resolve()
        assert executor.settings.execution.env_isolation == "always"
        assert executor.settings.execution.content_hashing == "strong"
        assert executor.cache.cache_dir == executor.settings.cache_dir
    finally:
        executor.cache.close()


def test_nodes_are_imported_on_demand_and_custom_nodes_are_loaded(
    tmp_path: Path, registry_class: type[_Registry],
) -> None:
    executor = headless.build_executor(tmp_path)
    try:
        (registry,) = registry_class.created
        assert executor.registry is registry
        assert registry.calls == [("custom", executor.settings.custom_nodes_dir)]
    finally:
        executor.cache.close()


def test_every_builtin_is_imported_when_the_node_index_is_missing(
    tmp_path: Path, registry_class: type[_Registry],
) -> None:
    registry_class.index = False

    executor = headless.build_executor(tmp_path)
    try:
        (registry,) = registry_class.created
        assert [call for call, _ in registry.calls] == ["builtins", "custom"]
    finally:
        executor.cache.close()


def test_a_broken_custom_node_does_not_stop_the_run(
    tmp_path: Path, registry_class: type[_Registry], caplog: pytest.LogCaptureFixture,
) -> None:
    registry_class.custom_error = RuntimeError("bad custom node")

    with caplog.at_level("WARNING", logger=headless.__name__):
        executor = headless.build_executor(tmp_path)
    try:
        assert "bad custom node" in caplog.text
    finally:
        executor.cache.close()


def test_given_settings_registry_cache_and_store_are_used_as_they_are(
    tmp_path: Path, registry_class: type[_Registry],
) -> None:
    settings = Settings(project_root=tmp_path / "project")
    given = _Registry()
    store = object()

    executor = headless.build_executor(
        tmp_path, settings=settings, registry=given, cache_dir=tmp_path / "elsewhere", run_store=store,
    )
    try:
        assert executor.settings is settings
        assert executor.registry is given
        assert given.calls == []
        assert registry_class.created == []
        assert executor.cache.cache_dir == tmp_path / "elsewhere"
        assert executor.run_store is store
    finally:
        executor.cache.close()
