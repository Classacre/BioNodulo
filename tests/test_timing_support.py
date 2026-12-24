"""The growth check of the timing tests tells a linear operation from a quadratic one."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.support.timing import assert_scales_linearly


def _words(size: int) -> str:
    return "curl " * (size // 5)


def test_a_linear_operation_passes_and_its_result_is_returned() -> None:
    linear = re.compile(r"curl")

    masked = assert_scales_linearly(lambda text: linear.sub("***", text), _words, large=200_000)

    assert masked == "*** " * 40_000


def test_a_pattern_that_reads_the_rest_of_the_text_from_every_match_fails() -> None:
    # What the masking tests guard against: every "curl" looks for something
    # that is not there to the end of the text.
    quadratic = re.compile(r"curl.*?--never-there")

    with pytest.raises(AssertionError, match="linear growth allows 24 times"):
        assert_scales_linearly(quadratic.search, _words, large=40_000)


def test_a_hang_is_reported_on_the_terminal_of_a_serial_run(tmp_path: Path) -> None:
    # Pytest holds back what a test writes to stderr, and a process ended for a
    # hang never hands it over: the traceback has to go around that capture.
    hang = tmp_path / "test_hang.py"
    hang.write_text(
        "import time\n"
        "from tests.support import timing\n\n\n"
        "def test_an_operation_that_never_returns():\n"
        "    timing._HANG_SECONDS = 1\n"
        "    timing.assert_scales_linearly(lambda _: time.sleep(60), str, large=8)\n",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]

    run = subprocess.run(
        [sys.executable, "-m", "pytest", str(hang), "-p", "tests.conftest", "-p", "no:cacheprovider", "-q"],
        cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(root)}, capture_output=True, text=True, timeout=120,
    )

    assert run.returncode != 0
    assert "Timeout" in run.stderr, run.stdout + run.stderr
    assert "test_an_operation_that_never_returns" in run.stderr
