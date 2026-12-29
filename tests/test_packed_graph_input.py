"""A packed graph is never read as an empty one.

Most programs that read a GFA file pass over every line they do not know, so
the bytes of a packed file are an empty graph to them, and some end well with
it. Every step that takes such a graph is run here in bash, on one graph under
several names, plain and packed. The stand-ins count the segments they find the
way each real program reads, as its source at the pinned version says.
"""

from __future__ import annotations

import gzip
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution.engine.node_runner import normalize_result
from bionodulo.execution.posix_shell import PosixShellUnavailableError, posix_shell_program
from bionodulo.nodes.command_node import render_command_for_run
from bionodulo.nodes.graph_files import holds_gfa
from tests.support.builtin_registry import builtin_node_class, shared_builtin_registry
from tests.support.made_up_inputs import as_the_engine_gives_them, declared_inputs


def _bash() -> str | None:
    try:
        return posix_shell_program()
    except PosixShellUnavailableError:
        return None


BASH = _bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="needs a POSIX bash")

GRAPH = "H\tVN:Z:1.0\nS\t1\tACGT\nS\t2\tGG\nS\t3\tTTTA\nL\t1\t+\t2\t+\t0M\nP\tp1\t1+,2+\t*\n"
FASTG = ">NODE_1_length_4_cov_9:NODE_2_length_2_cov_9;\nACGT\n>NODE_2_length_2_cov_9;\nGG\n"
ASQG = "HT\tVN:i:1\nVT\t0\tACGT\nVT\t1\tGG\n"

# Every step with a graph as an input: that input, what else it needs, and an output that shows what the tool read.
STEPS: dict[str, tuple[str, dict[str, Any], str]] = {
    "odgi_build": ("gfa_graph", {}, "stats"),
    "odgi_stats": ("gfa_graph", {}, "stats_json"),
    "odgi_viz": ("gfa_graph", {}, "viz_image"),
    "odgi_visualize": ("gfa_graph", {}, "graph_2d"),
    "vg_index": ("graph_gfa", {}, "xg_index"),
    "pangenome_sv": ("graph_gfa", {"ref_path": "p1"}, "sv_vcf"),
    "pangenome_stats": ("graph", {}, "rarefaction"),
    "minigraph": ("graph_gfa", {"mode": "align", "query_fasta": "query.fasta"}, "alignment_gaf"),
    "gfa_to_fa": ("in_gfa", {}, "out_fa"),
    "bandage_info": ("input_file", {}, "outfile"),
    "bandage_image": ("input_file", {}, "outfile"),
}
BOTH_ODGI_KINDS = ("odgi_stats", "odgi_viz")

STAND_INS = {
    # odgi 0.9.2: gfa_to_handle reads the lines as they are; handle_gfa_odgi_input (utils.cpp) takes a file for GFA when
    # its name ends in gfa and for its own format otherwise. An empty graph stops stats, viz, sort and layout, not build.
    "odgi": """command=$1; shift
while [ $# -gt 0 ]; do
  case "$command $1" in
    "build -g"|*" -i") in=$2; shift ;;
    "draw -p"|*" -o") out=$2; shift ;;
  esac
  shift
done
load() {
  case "$1" in
    *gfa) segments=$(grep -c '^S' "$1") ;;
    *) segments=$(grep -a '^odgi ' "$1" | cut -d ' ' -f 2) ;;
  esac
  [ "${segments:-0}" -gt 0 ] || exit 134
}
case "$command" in
  build) echo "odgi $(grep -c '^S' "$in")" > "$out" ;;
  stats) load "$in"; printf '#length\\tnodes\\tedges\\tpaths\\tsteps\\n0\\t%s\\t0\\t0\\t0\\n' "$segments" ;;
  *) load "$in"; echo "odgi $segments" > "$out" ;;
esac""",
    # vg 1.63.1: GFAParser::parse (gfa_to_handle.cpp) warns about a line it does not know and goes on.
    "vg": """command=$1; shift
for last; do :; done
while [ $# -gt 0 ]; do
  case "$1" in --gfa) in=$2 ;; --prefix) prefix=$2 ;; esac
  shift
done
case "$command" in
  autoindex) for end in giraffe.gbz shortread.withzip.min shortread.zipcodes dist; do grep -c '^S' "$in" > "$prefix.$end"; done ;;
  convert) case "$last" in *.gbz) cat "$last" ;; *) grep -c '^S' "$last" ;; esac ;;
  deconstruct) cat "$last" ;;
esac
exit 0""",
    "bcftools": "cat",
    "bgzip": "cat",
    "tabix": 'for last; do :; done; touch "$last.tbi"',
    # Panacus 0.3.3: bufreader_from_compressed_gfa (io.rs) unpacks what is called .gz, and the loops that read it
    # (graph.rs: read_until(..).unwrap_or(0) > 0) take an error for the end.
    "panacus": """case "$2" in *.gz) n=$(gzip -dc "$2" 2> /dev/null | grep -c '^S') ;; *) n=$(grep -c '^S' "$2") ;; esac
printf 'panacus\\thist\\tgrowth\\ncount\\tnode\\tnode\\ncoverage\\t\\t1\\nquorum\\t\\t0\\n0\\t0\\t0\\n1\\t%s\\t%s\\n' "$n" "$n\"""",
    # minigraph 0.21: gfa_read (gfa-io.c) opens the file with gzopen, which unpacks gzip and reads anything else as it is.
    "minigraph": "for query; do graph=$file; file=$query; done; gzip -dcf \"$graph\" | grep -c '^S'",
    # BandageNG 2022.09: AssemblyGraphBuilder::get goes by the name for GFA, which it reads with gzopen, and by the
    # first line of the file as it is for the other kinds.
    "Bandage": """case "$2" in
  *.gfa|*.gfa.gz) n=$(gzip -dcf "$2" | grep -c '^S') ;;
  *) case "$(head -c 3 "$2")" in ">"*) n=$(grep -c '^>' "$2") ;; HT*) n=$(grep -c '^VT' "$2") ;; *) exit 1 ;; esac ;;
esac
if [ "$1" = info ]; then echo "Node count:   $n"; else echo "drawn $n" > "$3"; fi""",
    "python": f'exec {shlex.quote(Path(sys.executable).as_posix())} "$@"',
}


class RunsInBash:
    """Runs the real command of a step in bash, with the stand-ins for its tools first on the path."""

    def __init__(self, folder: Path) -> None:
        self.node_dir, self.tools = folder / "step", folder / "tools"
        self.tools.mkdir(parents=True)
        for name, script in STAND_INS.items():
            (self.tools / name).write_text(f"#!/bin/bash\n{script}\n", encoding="utf-8", newline="\n")
            (self.tools / name).chmod(0o755)

    async def run_command(self, cmd: str | list[str], *, cwd: Any, **_kwargs: Any) -> dict[str, Any]:
        assert BASH is not None
        line = f'PATH="$(cd {self.tools.as_posix()!r} && pwd):$PATH"; {cmd if isinstance(cmd, str) else shlex.join(cmd)}'
        done = subprocess.run([BASH, "-c", line], cwd=cwd, capture_output=True, text=True, timeout=120, check=False)
        return {"returncode": done.returncode, "stdout": done.stdout, "stderr": done.stderr}


def _inputs(node_id: str, graph: Path) -> dict[str, Any]:
    name, more, _output = STEPS[node_id]
    return as_the_engine_gives_them(builtin_node_class(node_id), {name: str(graph), **more})


async def _read_by(node_id: str, graph: Path, folder: Path) -> str:
    """The text of the output that shows what the tool of the step found in *graph*."""
    node_class = builtin_node_class(node_id)
    raw = await node_class().run(context=RunsInBash(folder), **_inputs(node_id, graph))
    return Path(normalize_result(raw, node_class)["outputs"][STEPS[node_id][2]]).read_text(encoding="utf-8")


def _file(folder: Path, name: str, content: bytes) -> Path:
    # A folder and a name the shell must not take apart.
    path = folder / "R&D (graphs)" / name
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(content)
    return path


def test_no_step_with_a_graph_input_is_missing_here() -> None:
    """A new one has to say how its program reads a packed file."""
    found = {
        node_id
        for node_id, node_class in shared_builtin_registry().all().items()
        for _section, name, kind, options in declared_inputs(node_class)
        if "GFA" in str(kind) or (kind == "FILE" and re.search("gfa", f"{name} {options.get('description', '')}", re.IGNORECASE))
    }
    assert found == STEPS.keys()


@needs_bash
@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", STEPS)
async def test_a_packed_graph_is_read_like_the_graph_in_it(tmp_path: Path, node_id: str) -> None:
    plain = await _read_by(node_id, _file(tmp_path, "graph.gfa", GRAPH.encode()), tmp_path / "plain")
    assert re.search(r"3|TTTA", plain), plain

    packed = gzip.compress(GRAPH.encode())
    for number, name in enumerate(["graph.gfa.gz", "hidden.gfa", "download"]):
        assert await _read_by(node_id, _file(tmp_path, name, packed), tmp_path / str(number)) == plain, name


@needs_bash
@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", BOTH_ODGI_KINDS)
@pytest.mark.parametrize("name", ["graph.og", "graph.og.gz", "graph.gfa.gz"])
async def test_a_packed_odgi_graph_stays_one(tmp_path: Path, node_id: str, name: str) -> None:
    """Under a name that ends in gfa odgi would read its own format as text."""
    native = b"\x76\x80\xbd\xba\nodgi 3\n"
    graph = _file(tmp_path, name, native if name == "graph.og" else gzip.compress(native))

    assert "3" in await _read_by(node_id, graph, tmp_path / "run")


@needs_bash
@pytest.mark.asyncio
async def test_panacus_gets_a_plain_graph_under_a_name_it_does_not_unpack(tmp_path: Path) -> None:
    """A browser can unpack a download and keep its name; Panacus then finds no line, without an error."""
    graph = _file(tmp_path, "graph.gfa.gz", GRAPH.encode())

    assert await _read_by("pangenome_stats", graph, tmp_path / "run") == await _read_by(
        "pangenome_stats", _file(tmp_path, "graph.gfa", GRAPH.encode()), tmp_path / "plain"
    )


@needs_bash
@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", sorted(STEPS.keys() - {"minigraph", "bandage_info", "bandage_image"}))
async def test_a_packed_graph_that_breaks_off_fails_the_step(tmp_path: Path, node_id: str) -> None:
    packed = gzip.compress("".join(f"S\t{n}\t{os.urandom(20).hex()}\n" for n in range(500)).encode())

    with pytest.raises(RuntimeError, match="gzip"):
        await _read_by(node_id, _file(tmp_path, "graph.gfa.gz", packed[: len(packed) // 2]), tmp_path / "run")


@needs_bash
@pytest.mark.asyncio
@pytest.mark.parametrize("node_id", ["bandage_info", "bandage_image"])
@pytest.mark.parametrize(
    ("text", "name"), [(FASTG, "graph.fastg"), (ASQG, "graph.asqg"), (FASTG, "graph.gfa")], ids=["fastg", "asqg", "called gfa"]
)
@pytest.mark.parametrize("pack", [bytes, gzip.compress], ids=["plain", "packed"])
async def test_bandage_reads_the_other_kinds_of_graph_it_offers(
    tmp_path: Path, node_id: str, text: str, name: str, pack: Any
) -> None:
    """Under the name input.gfa, which every graph used to get, Bandage finds none of their nodes."""
    assert "2" in await _read_by(node_id, _file(tmp_path, name, pack(text.encode())), tmp_path / "run")


@pytest.mark.parametrize("node_id", STEPS)
@pytest.mark.parametrize(
    ("start", "packing"),
    [(b"BZh91AY", "bzip2"), (b"\xfd7zXZ\x00", "xz"), (b"\x28\xb5\x2f\xfd", "zstd"), (b"PK\x03\x04", "zip")],
    ids=["bzip2", "xz", "zstd", "zip"],
)
def test_another_packing_is_refused_with_a_sentence(tmp_path: Path, node_id: str, start: bytes, packing: str) -> None:
    graph = _file(tmp_path, "graph.gfa", start + b"\x00" * 40)
    inputs = _inputs(node_id, graph) | {"output": str(tmp_path / "step")}

    with pytest.raises(ValueError, match=f"graph.gfa is packed with {packing}, which this step cannot unpack: unpack it first"):
        render_command_for_run(builtin_node_class(node_id), inputs)


@pytest.mark.parametrize("node_id", STEPS)
def test_the_command_of_a_plain_graph_unpacks_nothing(tmp_path: Path, node_id: str) -> None:
    """The same command as for a file that is not there yet, as in a dry run."""
    node_class = builtin_node_class(node_id)
    graph = tmp_path / "graph.gfa"
    before = render_command_for_run(node_class, _inputs(node_id, graph) | {"output": "/work/step"})[0]
    graph.write_text(GRAPH, encoding="utf-8", newline="\n")

    command = render_command_for_run(node_class, _inputs(node_id, graph) | {"output": "/work/step"})[0]

    assert command == before
    assert "gzip -dc" not in str(command) and "unpacked" not in str(command)


@pytest.mark.parametrize(
    ("text", "is_gfa"),
    [
        (GRAPH, True), ("# made by hand\nS\t1\tA\n", True), ("\n\nS\t1\tA\n", True), ("\ufeffH\tVN:Z:1.0\n", True),
        ("H\n", True), ("*\tx\n", True), ("", True),
        (FASTG, False), (ASQG, False), (">contig\nACGT\n", False), ("31 1000 21 1\n", False),
    ],
)
def test_what_counts_as_gfa(tmp_path: Path, text: str, is_gfa: bool) -> None:
    graph = tmp_path / "graph"
    graph.write_bytes(text.encode())
    assert holds_gfa(graph) is is_gfa
    graph.write_bytes(gzip.compress(text.encode()))
    assert holds_gfa(graph) is is_gfa


def test_a_file_that_cannot_be_read_counts_as_gfa(tmp_path: Path) -> None:
    broken = tmp_path / "broken.gfa.gz"
    broken.write_bytes(b"\x1f\x8b\x08\x00 no gzip")
    assert holds_gfa(broken) and holds_gfa(tmp_path) and holds_gfa(tmp_path / "missing.gfa") and holds_gfa("a\0b")


@needs_bash
@pytest.mark.asyncio
async def test_gfa_2_gives_its_sequences_and_not_their_lengths(tmp_path: Path) -> None:
    graph = _file(tmp_path, "graph.gfa", b"H\tVN:Z:2.0\nS\ts1\t4\tACGT\tRC:i:2\nS\ts2\t2\t*\n")

    assert await _read_by("gfa_to_fa", graph, tmp_path / "run") == ">s1\nACGT\n>s2\n*\n"
