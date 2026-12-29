"""The type-checking baseline requires a completed mypy scan."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from scripts import mypy_ratchet


@pytest.mark.parametrize(
    ("status", "output"),
    [
        (1, "torch.pyi: error: Cannot decode file\nFound 1 error in 1 file (errors prevented further checking)\n"),
        (1, "Found 1 error in 1 file (checked 1 source file)\nerrors prevented further checking\n"),
        (2, "usage: mypy [options]\n"),
        (0, "Found 1 error in 1 file (checked 1555 source files)\n"),
    ],
)
def test_incomplete_mypy_scan_never_lowers_baseline(monkeypatch, status: int, output: str) -> None:
    monkeypatch.setattr(
        mypy_ratchet.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=status, stdout=output, stderr=""),
    )
    with pytest.raises(SystemExit, match="did not complete a full scan"):
        mypy_ratchet.run_mypy()


@pytest.mark.parametrize(
    ("status", "output", "expected"),
    [
        (1, "Found 530 errors in 182 files (checked 1555 source files)\n", 530),
        (0, "Success: no issues found in 1555 source files\n", 0),
    ],
)
def test_completed_mypy_scan_is_counted(monkeypatch, status: int, output: str, expected: int) -> None:
    monkeypatch.setattr(
        mypy_ratchet.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=status, stdout=output, stderr=""),
    )
    assert mypy_ratchet.run_mypy()[0] == expected


def test_mypy_runs_where_ci_runs_it() -> None:
    """CI's count is the one that gates: same language level, package installed."""
    ci = mypy_ratchet.REPO_ROOT / ".github" / "workflows" / "ci.yml"
    steps = yaml.safe_load(ci.read_text(encoding="utf-8"))["jobs"]["python-quality"]["steps"]
    python = next(
        step["with"]["python-version"] for step in steps if step.get("uses", "").startswith("actions/setup-python")
    )
    commands = "\n".join(step.get("run", "") for step in steps)

    assert mypy_ratchet.MYPY_ARGS[-2:] == ["--python-version", python]
    assert 'pip install -e ".[dev]"' in commands
    assert "python scripts/mypy_ratchet.py" in commands


def test_the_baseline_is_written_with_lf(monkeypatch, tmp_path: Path) -> None:
    baseline = tmp_path / ".mypy-baseline"
    monkeypatch.setattr(mypy_ratchet, "BASELINE_PATH", baseline)

    mypy_ratchet.write_baseline(12)

    assert b"\r" not in baseline.read_bytes()
    assert mypy_ratchet.read_baseline() == 12
