"""SeqKit nodes whose command does more than call the tool once, run with a stand-in for seqkit."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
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


# As the tool does: it reads through the index beside the file, makes one where there is none, and trusts an old one.
INDEXED = r"""
seqkit() {
    local file=${@: -1} out=
    case " $* " in *" --update-faidx "*) rm -f "$file.seqkit.fai" ;; esac
    [ -e "$file.seqkit.fai" ] || cp "$file" "$file.seqkit.fai"
    while [ $# -gt 1 ]; do [ "$1" != -o ] || out=$2; shift; done
    if [ -n "$out" ]; then cat "$file.seqkit.fai" > "$out"; else cat "$file.seqkit.fai"; fi
}
export -f seqkit
"""


def _run(
    node: Any, folder: Path, inputs: dict[str, Any], tool: str = SEQKIT, **env: str
) -> subprocess.CompletedProcess[str]:
    if BASH is None:
        pytest.skip("needs bash")
    step = folder / node.NODE_ID
    step.mkdir(exist_ok=True)
    command, _shown = render_command_for_run(node, {**inputs, "output": node.NODE_ID, "output_dir": node.NODE_ID})
    if isinstance(command, str):
        command = ["bash", "-c", command]
    return subprocess.run(
        [BASH, "-c", f'{tool}\n"$@"', "run", *command],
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
    (tmp_path / "mine").mkdir()
    (tmp_path / "mine" / "in.fa").write_text(">c\nACGTACGTACGT\n", encoding="utf-8", newline="\n")
    done = _run(
        SeqkitSubseqNode, tmp_path, {"sequence": "mine/in.fa", kind: f"in.{kind}", "only_flank": True, side: 5}
    )
    assert done.returncode == 0, done.stderr
    given = done.stdout.splitlines()
    assert given[0] == "#"
    names = given[1:] if kind == "gtf" else [line if line.count("\t") == 2 else line.split("\t")[3] for line in given[1:]]
    if kind == "gtf":
        names = [line.split("\t")[-1] for line in names]
    assert names == kept


@pytest.mark.parametrize(
    ("node_id", "name", "settings"),
    [
        ("seqkit_subseq", "ref.fa", {"bed": "r.bed"}),
        ("seqkit_subseq", "ref.fa", {"gtf": "r.gtf"}),
        ("seqkit_subseq", "ref.fa", {"region": "1:6", "chr": "chr2"}),
        ("seqkit_faidx", "ref.fa", {"region_file": "r.txt"}),
        ("seqkit_split", "ref.fa", {"by_id": True, "two_pass": True}),
        ("seqkit_shuffle", "ref.fa", {"two_pass": True}),
        # The result of an earlier step of the same kind has the name this step gives its own result.
        ("seqkit_subseq", "seqkit_subseq.out", {"bed": "r.bed"}),
        ("seqkit_faidx", "seqkit_faidx.out", {"region_file": "r.txt"}),
    ],
)
def test_a_changed_file_is_read_as_it_is_now(
    node_id: str, name: str, settings: dict[str, Any], builtin_registry: Any, tmp_path: Path
) -> None:
    node = builtin_registry.get(node_id)
    mine = tmp_path / "mine"
    mine.mkdir()
    for text in (">chr1\nAA\n>chr2\nCCCCCC\n", ">chr1\nAAGGGG\n>chr2\nCCCCCC\n"):
        (mine / name).write_text(text, encoding="utf-8", newline="\n")
        done = _run(node, tmp_path, {"sequence": f"mine/{name}", **settings}, INDEXED)
        assert done.returncode == 0, done.stderr
        results = [tmp_path / node_id / result for result in node.OUTPUT_FILENAMES]
        assert (results[0].read_text(encoding="utf-8") if results else done.stdout) == text
        # Nothing is left beside the file of the person, and it is not written to.
        assert [path.name for path in mine.iterdir()] == [name]
        assert (mine / name).read_text(encoding="utf-8") == text


def test_restart_says_which_of_two_starts_it_uses(builtin_registry: Any) -> None:
    inputs = builtin_registry.get("seqkit_restart").INPUT_TYPES()
    assert "new_start is then not used" in inputs["optional"]["start_with"][1]["description"]


@pytest.mark.parametrize("name", ["ref.fa", "mine/ref.fa"])
def test_a_file_that_is_not_there_is_named_as_it_was_given(name: str, tmp_path: Path) -> None:
    done = _run(SeqkitSubseqNode, tmp_path, {"sequence": name, "bed": "r.bed"}, INDEXED)
    assert done.returncode != 0
    assert f"{name}: No such file" in done.stderr
    assert not (tmp_path / "ref.fa").is_symlink()


@pytest.mark.parametrize(
    ("said", "reason"),
    [
        ("\x1b[31m[ERRO]\x1b[0m k (1000) is too big for sequence of 600 bp: a.fa\n", "k (1000) is too big for sequence of 600 bp: a.fa"),
        ("[INFO] reading\n[WARN] skip file with more than 1 sequences: a.fa\n", "skip file with more than 1 sequences: a.fa"),
        ("", "its log gives no reason"),
    ],
)
def test_sum_without_a_digest_fails_with_the_reason_of_the_tool(
    said: str, reason: str, builtin_registry: Any, tmp_path: Path
) -> None:
    digest = ""

    async def run_command(command: list[str], **_: Any) -> dict[str, Any]:
        Path(command[command.index("-o") + 1]).write_text(digest, encoding="utf-8")
        (tmp_path / "stderr.log").write_text(said, encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": said}

    def run() -> Any:
        context = SimpleNamespace(node_dir=tmp_path, run_command=run_command)
        return asyncio.run(builtin_registry.get("seqkit_sum")().run(context=context, sequence="a.fa", circular=True))

    with pytest.raises(RuntimeError) as failure:
        run()
    assert str(failure.value) == f"seqkit sum wrote no digest: {reason}"

    digest = "seqkit.v0.1_DCD_k21_cbe7\ta.fa\n"
    assert Path(run()[0]).read_text(encoding="utf-8") == digest
