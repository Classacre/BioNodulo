"""Python files are stored with Unix line ends, so a small change stays small.

Git is asked what the index holds, not what the working tree holds: a checkout
on Windows may hand the editor CRLF, but what is committed decides whether the
next change to a file reads as one line or as the whole file.

The tool node tree is exempt: the roughly 1,800 generated modules under
bionodulo/nodes/builtin (and the tests beside them under tests/nodes) were
committed with CRLF long ago, and renormalising them is a change of its own
that would collide with any work in flight on those nodes.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EXEMPT = ("bionodulo/nodes/builtin/", "tests/nodes/")


def test_no_python_file_outside_the_tool_nodes_is_stored_with_windows_line_ends() -> None:
    listing = subprocess.run(
        ["git", "ls-files", "--eol", "--", "*.py"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout.splitlines()

    assert listing, "git listed no Python file at all"
    windows = [
        line.split("\t")[-1]
        for line in listing
        if line.startswith(("i/crlf", "i/mixed")) and not line.split("\t")[-1].startswith(EXEMPT)
    ]

    assert not windows, f"Python files stored with CRLF: {windows}"
