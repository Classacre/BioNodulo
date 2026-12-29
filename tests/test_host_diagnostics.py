"""Host prerequisites name only what this operating system needs.

The Python Code node's sandbox (bubblewrap with user namespaces) exists for
Linux only, so on Windows and macOS its helpers are never missing
requirements; on Linux the uid and gid mapping helpers are, and bwrap is not,
because the workflow environment brings it.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.environments import pixi
from bionodulo.manager import diagnostics

SANDBOX_HELPERS = ("bwrap", "newuidmap", "newgidmap")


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
def test_no_sandbox_helper_is_required_where_the_sandbox_cannot_run(
    monkeypatch: pytest.MonkeyPatch, host_platform: str,
) -> None:
    payload = _diagnose(monkeypatch, host_platform, {"python3": "/usr/bin/python3"})

    assert payload["ready"] is True
    assert payload["missing_required"] == []
    for executable in SANDBOX_HELPERS:
        check = payload["checks"][executable]
        assert check["available"] is False
        assert check["required"] is False
        assert "only on Linux" in check["description"]


def test_linux_requires_the_id_mapping_helpers_but_not_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _diagnose(monkeypatch, "linux", {"python3": "/usr/bin/python3"})

    assert payload["ready"] is False
    assert payload["missing_required"] == ["newuidmap", "newgidmap"]
    assert payload["checks"]["bwrap"]["required"] is False
    assert "workflow environment" in payload["checks"]["bwrap"]["description"]
    assert payload["checks"]["newuidmap"]["required"] is True
    assert payload["checks"]["newgidmap"]["required"] is True


def test_linux_with_the_helpers_is_ready_without_a_host_bwrap(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _diagnose(monkeypatch, "linux", {
        "python3": "/usr/bin/python3",
        "newuidmap": "/usr/bin/newuidmap",
        "newgidmap": "/usr/bin/newgidmap",
    })

    assert payload["ready"] is True
    assert payload["checks"]["bwrap"]["available"] is False


def test_a_pixi_of_another_version_is_named_in_its_check(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _diagnose(monkeypatch, "darwin", {"python3": "/usr/bin/python3"})
    assert payload["checks"]["pixi"]["description"] == "Pixi package manager"

    monkeypatch.setattr(pixi, "warn_if_unpinned", lambda _path: "0.84.2")
    payload = diagnostics.host_diagnostics(refresh=True)

    assert payload["checks"]["pixi"]["available"] is True
    assert "0.84.2" in payload["checks"]["pixi"]["description"]
    assert pixi.PIXI_VERSION in payload["checks"]["pixi"]["description"]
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
