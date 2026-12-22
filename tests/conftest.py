"""Test-suite-wide guarantees.

Keep the suite hermetic: no test may reach out for a vendor binary. Dorado's
tarball is ~4 GB, so a single unguarded node execution turns a 90-second suite
into a stalled download. `tests/test_external_binary.py` unsets this variable
for the cases that deliberately exercise provisioning.

Windows compatibility: tests that need something only POSIX has (symlink
privilege, O_NOFOLLOW/dir_fd, process groups, a POSIX shell layout) are skipped
on Windows. The one list of them is tests/windows_skip_inventory.py; the
collection hook below applies it by node id. Each listed test also carries the
``posix_only`` marker on every platform, so ``pytest -m posix_only`` shows the
set. A Windows run of the whole suite fails when an entry no longer names a
collected test, so a renamed or deleted test cannot leave a dead entry behind.
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from tests.support.skip_matching import skip_reason, stale_entries
from tests.windows_skip_inventory import WINDOWS_SKIP_TESTS

_REPO_ROOT = Path(__file__).resolve().parents[1]
# Looked up in sys.modules so that a run which never touches the registry does not import it.
_SHARED_REGISTRY_MODULE = "tests.support.builtin_registry"


@pytest.fixture(autouse=True)
def _no_vendor_binary_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BIONODULO_EXTERNAL_BINARY_OFFLINE", "1")


class PassingExecutor:
    """An executor stand-in: every workflow passes the checks, previews empty and completes."""

    def __init__(self, workspace_dir: Path) -> None:
        self.workspace_dir = workspace_dir
        self.calls: list[dict[str, Any]] = []

    def check_semantics(self, workflow: dict[str, Any], options: dict[str, Any] | None = None) -> Any:
        return SimpleNamespace(ok=True, to_dict=dict)

    async def dry_run(self, **kwargs: Any) -> dict[str, Any]:
        return {"status": "dry_run", "run_id": kwargs["run_id"], "nodes": []}

    async def execute(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        return {"status": "completed"}


@pytest.fixture
def fake_run_queue(tmp_path_factory: pytest.TempPathFactory) -> Any:
    """Factory for a real RunQueue that records submissions instead of running them.

    ``fake_run_queue()`` uses a PassingExecutor; ``fake_run_queue(executor=...)``
    another stand-in. Every other method is the RunQueue's own, so routes see
    the complete queue API.
    """
    from bionodulo.execution.queue import RunQueue

    class FakeRunQueue(RunQueue):
        def __init__(self, executor: Any = None, **kwargs: Any) -> None:
            super().__init__(executor=executor or PassingExecutor(tmp_path_factory.mktemp("fake-queue")), **kwargs)
            self.submit_calls: list[dict[str, Any]] = []

        async def submit(self, workflow: dict[str, Any], run_id: str | None = None, **kwargs: Any) -> str:
            self.submit_calls.append({"workflow": workflow, "run_id": run_id, **kwargs})
            return run_id or "run"

    return FakeRunQueue


@pytest.fixture(autouse=True)
def _isolated_state_dir(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """Keep machine-local state (the collab JWT secret) out of the real ~/.bionodulo."""
    monkeypatch.setenv("BIONODULO_STATE_DIR", str(tmp_path_factory.getbasetemp() / "bionodulo-state"))


@pytest.fixture
def private_catalog_cache(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Expand packed bio.tools catalogs under this test's folder.

    For a test that packs a catalog of its own: its expansion would otherwise
    stay in the app's cache in the system temp directory, which the suite
    shares on purpose so that the packaged catalog is expanded only once.
    """
    monkeypatch.setenv("BIONODULO_CACHE_DIR", str(tmp_path / "catalog-cache"))


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    """Start every test with full rate-limit budgets.

    The limits count per client address for the whole process, and tests that
    mint many collaboration tokens would otherwise spend the budget of the
    tests that run after them.
    """
    rate_limits = sys.modules.get("bionodulo.api.rate_limits")
    if rate_limits is not None:
        rate_limits.limiter.reset()


@pytest.fixture
def builtin_registry() -> Any:
    """The process-wide registry with every builtin node loaded, built once.

    Read it, never change it: a test that registers, unregisters or counts
    nodes builds its own with ``NodeRegistry.create_isolated()``.
    """
    from tests.support.builtin_registry import shared_builtin_registry

    return shared_builtin_registry()


@pytest.fixture(autouse=True)
def _shared_registry_is_untouched() -> Iterator[None]:
    yield
    shared = sys.modules.get(_SHARED_REGISTRY_MODULE)
    changed = shared.changes_to_shared_registry() if shared is not None else None
    if changed:
        pytest.fail(
            f"this test changed the shared builtin registry ({changed}); use NodeRegistry.create_isolated() "
            "for a test that registers, unregisters or clears nodes",
            pytrace=False,
        )


def _collected_whole_suite(config: pytest.Config) -> bool:
    """Whether this run collected every test under tests/, with nothing selected out."""
    options = config.option
    selected_out = (options.keyword, options.markexpr, options.deselect, options.ignore, options.ignore_glob)
    if any(selected_out) or getattr(options, "lf", False):
        return False
    starts = {_REPO_ROOT, _REPO_ROOT / "tests"}
    return all(Path(str(arg).split("::", 1)[0]).resolve() in starts for arg in config.args)


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Mark the POSIX-only tests, and skip them on Windows.

    It runs before ``-m`` deselects, so that ``-m posix_only`` finds them.
    """
    on_windows = sys.platform == "win32"
    for item in items:
        reason = skip_reason(item.nodeid, WINDOWS_SKIP_TESTS)
        if reason is None:
            continue
        item.add_marker(pytest.mark.posix_only)
        if on_windows:
            item.add_marker(pytest.mark.skip(reason=reason))

    if on_windows and _collected_whole_suite(config):
        stale = stale_entries(WINDOWS_SKIP_TESTS, (item.nodeid for item in items))
        if stale:
            raise pytest.UsageError(
                "tests/windows_skip_inventory.py names tests that no longer exist; remove or rename:\n  "
                + "\n  ".join(stale)
            )
