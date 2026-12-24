"""The macOS solver only changes a committed lock bundle when it is asked to write."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import solve_macos_locks as solver


@pytest.fixture
def bundles(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """One lock bundle, and a pixi that solves every platform but osx-arm64, rewriting the lock."""
    locks = tmp_path / "locks"
    (locks / "abc").mkdir(parents=True)
    (locks / "abc" / "pixi.toml").write_bytes(b'[workspace]\nplatforms = ["linux-64"]\n')
    (locks / "abc" / "pixi.lock").write_bytes(b"committed lock\n")

    def solves(pixi: str, manifest: Path) -> bool:
        (manifest.parent / "pixi.lock").write_bytes(b"solved " + manifest.read_bytes())
        return "osx-arm64" not in manifest.read_text(encoding="utf-8")

    monkeypatch.setattr(solver, "LOCKS", locks)
    monkeypatch.setattr(solver, "TABLE", tmp_path / "platform_support.py")
    monkeypatch.setattr(solver, "_pixi", lambda: "pixi")
    monkeypatch.setattr(solver, "_solves", solves)
    return locks


def _contents(bundle: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in bundle.iterdir()}


@pytest.mark.parametrize("arguments", [[], ["--check"]])
def test_a_report_leaves_the_bundle_alone(bundles: Path, arguments: list[str]) -> None:
    before = _contents(bundles / "abc")
    solver.TABLE.write_text("old table\n", encoding="utf-8")

    assert solver.main(arguments) == (1 if arguments else 0)

    assert _contents(bundles / "abc") == before
    assert solver.TABLE.read_text(encoding="utf-8") == "old table\n"


def test_an_interrupted_solve_leaves_the_bundle_alone(bundles: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = _contents(bundles / "abc")

    def interrupted(pixi: str, manifest: Path) -> bool:
        (manifest.parent / "pixi.lock").write_bytes(b"half written")
        raise KeyboardInterrupt

    monkeypatch.setattr(solver, "_solves", interrupted)

    with pytest.raises(KeyboardInterrupt):
        solver.main(["--write"])

    assert _contents(bundles / "abc") == before


def test_write_replaces_the_bundle_and_the_table_and_then_checks_clean(bundles: Path) -> None:
    assert solver.main(["--write"]) == 0

    manifest = b'[workspace]\nplatforms = ["linux-64", "osx-64"]\n'
    assert _contents(bundles / "abc") == {"pixi.toml": manifest, "pixi.lock": b"solved " + manifest}
    assert b'"abc": ("linux-64", "osx-64",),\n' in solver.TABLE.read_bytes()
    assert b"\r" not in solver.TABLE.read_bytes()
    assert solver.main(["--check"]) == 0
