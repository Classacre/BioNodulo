"""Host prerequisites name only what this operating system needs.

The Python Code node's sandbox (bubblewrap with user namespaces) is never a
missing requirement: on Linux the workflow environment brings it, and on Windows
and macOS the step does not run. The setuid helpers that map user ids are none
either, because the sandbox maps only its own id. Naming them put a warning in
front of everybody who opened the app for the first time on Windows.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.manager import diagnostics


def _diagnose(
    monkeypatch: pytest.MonkeyPatch,
    host_platform: str,
    on_path: dict[str, str | None],
) -> dict[str, Any]:
    monkeypatch.setattr(diagnostics, "sys", SimpleNamespace(platform=host_platform))
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: Path("/opt/pixi"))
    monkeypatch.setattr(pixi, "warn_if_unpinned", lambda _path: pixi.PIXI_VERSION)
    monkeypatch.setattr(diagnostics.shutil, "which", lambda executable: on_path.get(executable))
    return diagnostics.host_diagnostics(refresh=True)


@pytest.mark.parametrize("host_platform", ["win32", "darwin"])
def test_the_sandbox_is_not_required_where_it_cannot_run(
    monkeypatch: pytest.MonkeyPatch, host_platform: str,
) -> None:
    payload = _diagnose(monkeypatch, host_platform, {"python3": "/usr/bin/python3"})

    assert payload["ready"] is True
    assert payload["missing_required"] == []
    check = payload["checks"]["bwrap"]
    assert check["available"] is False
    assert check["required"] is False
    assert "only on Linux" in check["description"]


def test_a_fresh_linux_lacks_nothing_for_the_sandbox(monkeypatch: pytest.MonkeyPatch) -> None:
    """The Linux the desktop app sets up on Windows has neither bwrap nor the uidmap package."""
    payload = _diagnose(monkeypatch, "linux", {"python3": "/usr/bin/python3"})

    assert payload["ready"] is True
    assert payload["missing_required"] == []
    assert not {"newuidmap", "newgidmap"} & payload["checks"].keys()
    assert payload["checks"]["bwrap"]["required"] is False
    assert "workflow environment" in payload["checks"]["bwrap"]["description"]


def test_a_pixi_of_another_version_is_named_in_its_check(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _diagnose(monkeypatch, "darwin", {"python3": "/usr/bin/python3"})
    assert payload["checks"]["pixi"]["description"] == "Pixi package manager"

    monkeypatch.setattr(pixi, "warn_if_unpinned", lambda _path: "0.84.2")
    payload = diagnostics.host_diagnostics(refresh=True)

    assert payload["checks"]["pixi"]["available"] is True
    assert "0.84.2" in payload["checks"]["pixi"]["description"]
    assert pixi.PIXI_VERSION in payload["checks"]["pixi"]["description"]
    assert payload["ready"] is True


def test_a_computer_without_pixi_lacks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first installation of a workflow's tools fetches it."""
    _diagnose(monkeypatch, "linux", {"python3": "/usr/bin/python3"})
    monkeypatch.setattr(pixi, "get_pixi_path", lambda: None)
    payload = diagnostics.host_diagnostics(refresh=True)

    assert payload["checks"]["pixi"]["available"] is False
    assert payload["checks"]["pixi"]["auto_installable"] is True
    assert payload["ready"] is True


def test_diagnosis_imports_no_node_module(monkeypatch: pytest.MonkeyPatch) -> None:
    """Node modules are imported through the registry only, never from this worker thread."""
    import builtins
    import sys

    imported: list[str] = []
    real_import = builtins.__import__

    def watching_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("bionodulo.nodes"):
            imported.append(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", watching_import)
    _diagnose(monkeypatch, sys.platform, {"python3": "/usr/bin/python3"})

    assert imported == []
