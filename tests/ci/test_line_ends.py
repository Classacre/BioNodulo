"""Python files are stored with Unix line ends, so a small change stays small.

Git is asked what the index holds, not what the working tree holds: a checkout
on Windows may hand the editor CRLF, but what is committed decides whether the
next change to a file reads as one line or as the whole file.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_no_python_file_is_stored_with_windows_line_ends() -> None:
    listing = subprocess.run(
        ["git", "ls-files", "--eol", "--", "*.py"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.splitlines()

    assert listing, "git listed no Python file at all"
    windows = [line.split("\t")[-1] for line in listing if line.startswith(("i/crlf", "i/mixed"))]

    assert not windows, f"Python files stored with CRLF: {windows}"
