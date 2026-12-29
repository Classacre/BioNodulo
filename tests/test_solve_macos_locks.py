"""The macOS solver only changes a committed lock bundle when it is asked to write, and reports on the library."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.environments.plan import WorkflowEnvironmentPlan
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


def test_the_library_report_names_what_a_mac_lacks(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    """Four steps and three templates; no Mac has manta, an Intel Mac has no answer for bwa, and one step needs Linux."""
    nodes = {
        name: SimpleNamespace(DEPRECATED=name == "old", REQUIRED_CONDA_PACKAGES=[name] if name != "text" else [])
        for name in ("bwa", "manta", "old", "samtools", "text")
    }
    # With a tool that Macs have: what decides is the step.
    nodes["code"] = SimpleNamespace(DEPRECATED=False, REQUIRED_CONDA_PACKAGES=["samtools"], LINUX_ONLY="it has to")
    registry = SimpleNamespace(load_builtin_nodes=lambda: None, all=lambda: nodes, get=nodes.get)
    monkeypatch.setattr(solver, "NodeRegistry", SimpleNamespace(create_isolated=lambda: registry))
    monkeypatch.setattr(solver, "_pixi", lambda: "pixi")
    monkeypatch.setattr(solver, "TEMPLATES", tmp_path)
    steps = [{"id": name, "type": name} for name in ("samtools", "manta")]
    (tmp_path / "variants.json").write_text(json.dumps({"nodes": steps}), encoding="utf-8")
    (tmp_path / "words.json").write_text(json.dumps({"nodes": [{"id": "text", "type": "text"}]}), encoding="utf-8")

    mixed = [{"id": name, "type": name} for name in ("samtools", "code")]
    (tmp_path / "mixed.json").write_text(json.dumps({"nodes": mixed}), encoding="utf-8")

    def solves(pixi: str, manifest: Path) -> bool:
        text = manifest.read_text(encoding="utf-8")
        return "manta" not in text and not ("bwa" in text and "osx-64" in text)

    async def refused(plan: WorkflowEnvironmentPlan, platform: str) -> tuple[tuple[str, ...], ...]:
        return (("manta 1.6.0",),) if "manta" in plan.all_packages else ()

    monkeypatch.setattr(solver, "_solves", solves)
    monkeypatch.setattr(solver, "tools_refused_for", refused)

    assert solver.main(["--library"]) == 0

    assert capsys.readouterr().out.splitlines() == [
        "", "osx-64, templates", "  mixed: yes, but code: runs on Linux only", "  variants: no (manta 1.6.0)", "  words: yes",
        "osx-64, steps: 1 of 4 get their tools; the others lack", "  manta 1.6.0: manta", "  no answer: bwa",
        "  runs on Linux only: code",
        "", "osx-arm64, templates", "  mixed: yes, but code: runs on Linux only", "  variants: no (manta 1.6.0)", "  words: yes",
        "osx-arm64, steps: 2 of 4 get their tools; the others lack", "  manta 1.6.0: manta",
        "  runs on Linux only: code",
    ]
