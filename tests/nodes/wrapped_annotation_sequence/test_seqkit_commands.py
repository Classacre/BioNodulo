"""SeqKit nodes whose command does more than call the tool once, run with a stand-in for seqkit."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.builtin.seqkit_family.seqkit_restart import SeqkitRestartNode
from bionodulo.nodes.builtin.seqkit_family.seqkit_subseq import SeqkitSubseqNode
from bionodulo.nodes.command_node import render_command_for_run


def _posix_shell() -> str | None:
    """A bash that reads POSIX quoting: /bin/bash, or Git for Windows' bash (never the WSL launcher)."""
    if os.name != "nt":
        return shutil.which("bash")
    git = shutil.which("git")
    candidates = [folder / "bin" / "bash.exe" for folder in Path(git).resolve().parents[1:3]] if git else []
    return next((str(candidate) for candidate in candidates if candidate.is_file()), None)


BASH = _posix_shell()

# split2 writes one file per record; restart shows its options and its records; subseq returns the features it is given.
SEQKIT = r"""
seqkit() {
    case $1 in
    split2)
        while [ "$1" != --out-dir ]; do shift; done
        awk -v folder="$2" '/^>/ {n++} {print > sprintf("%s/r%03d.fasta", folder, n)}' ;;
    restart)
        [ "${BAD:-}" != yes ] || return 3
        echo "${*:2:$#-2}"; cat "${@: -1}" ;;
    subseq)
        while [ "$1" != --gtf ] && [ "$1" != --bed ]; do shift; done
        cat "$2" ;;
    esac
}
# The awk of Git for Windows drops carriage returns unless it is told not to; elsewhere this changes nothing.
awk() { command awk -v BINMODE=3 "$@"; }
export -f seqkit awk
"""


def _run(node: Any, folder: Path, inputs: dict[str, Any], **env: str) -> subprocess.CompletedProcess[str]:
    if BASH is None:
        pytest.skip("needs bash")
    step = folder / node.NODE_ID
    step.mkdir(exist_ok=True)
    command, _shown = render_command_for_run(node, {**inputs, "output": node.NODE_ID, "output_dir": node.NODE_ID})
    if isinstance(command, str):
        command = ["bash", "-c", command]
    return subprocess.run(
        [BASH, "-c", f'{SEQKIT}\n"$@"', "run", *command],
        cwd=folder, env={**os.environ, **env}, capture_output=True, text=True, timeout=60, check=False,
    )


def test_restart_looks_for_the_start_in_each_record_by_itself(tmp_path: Path) -> None:
    (tmp_path / "in.fa").write_text(">a\nAC\nGT\n>b\nGG\n>c\nTT\n", encoding="utf-8", newline="\n")
    done = _run(SeqkitRestartNode, tmp_path, {"sequence": "in.fa", "new_start": 1, "start_with": "G G", "ignore_case": True})
    assert done.returncode == 0, done.stderr
    options = "--ignore-case --start-with G G --new-start 1"
    assert (tmp_path / "seqkit_restart" / "seqkit_restart.out").read_text(encoding="utf-8") == (
        f"{options}\n>a\nAC\nGT\n{options}\n>b\nGG\n{options}\n>c\nTT\n"
    )
    assert not list(tmp_path.glob("records.*"))


def test_restart_fails_when_one_record_fails(tmp_path: Path) -> None:
    (tmp_path / "in.fa").write_text(">a\nAC\n", encoding="utf-8", newline="\n")
    done = _run(SeqkitRestartNode, tmp_path, {"sequence": "in.fa", "new_start": 1, "start_with": "A"}, BAD="yes")
    assert done.returncode == 3


GTF = "#head\nc\ts\tCDS\t1\t9\t.\t+\t0\tx\nc\ts\tCDS\t1\t9\t.\t-\t0\ty\nc\ts\tCDS\t5\t9\t.\t+\t0\tz\n"
BED = "c\t0\t9\tx\t0\t+\nc\t0\t9\ty\t0\t-\nc\t4\t9\tz\t0\t+\nc\t0\t9\n"


@pytest.mark.parametrize("line_end", ["\n", "\r\n"])
@pytest.mark.parametrize(
    ("kind", "text", "side", "kept"),
    [
        ("gtf", GTF, "up_stream", ["#head", "y", "z"]),
        ("gtf", GTF, "down_stream", ["#head", "x", "z"]),
        ("bed", BED, "up_stream", ["y", "z"]),
        ("bed", BED, "down_stream", ["x", "z", "c\t0\t9"]),
    ],
)
def test_a_flank_is_not_asked_for_where_the_sequence_begins(
    kind: str, text: str, side: str, kept: list[str], line_end: str, tmp_path: Path
) -> None:
    (tmp_path / f"in.{kind}").write_text(text, encoding="utf-8", newline=line_end)
    done = _run(SeqkitSubseqNode, tmp_path, {"sequence": "in.fa", kind: f"in.{kind}", "only_flank": True, side: 5})
    assert done.returncode == 0, done.stderr
    given = done.stdout.splitlines()
    assert given[0] == "#"
    names = given[1:] if kind == "gtf" else [line if line.count("\t") == 2 else line.split("\t")[3] for line in given[1:]]
    if kind == "gtf":
        names = [line.split("\t")[-1] for line in names]
    assert names == kept
