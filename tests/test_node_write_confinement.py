"""Tool nodes write only inside their own step folder, and fetch only from addresses they may reach.

One section per row of the survey (findings/node-code-routes.md, writers):

- W9, W10, W11: output folders, files and prefixes the generic seqkit,
  taxonkit, csvtk, unikmer and seqfu nodes take from an input (also the
  reports and images their help pages name, which the node generator
  checks the same way).
- W12, W13, W14, W16, W22: sample names, labels and folder names that become
  file names (artic_minion, cat_prepare, pbsv, melt, smoove, mlst, amplican,
  compleasm).
- W15, W23, W24: scratch folders a person may point at a scratch disk
  (seqkit shuffle, unikmer sort and merge, sort-bed, Toil's job store of
  Minigraph-Cactus, vg autoindex).
- W2: S3 Download's destination, its extra aws arguments and the bucket that
  becomes a host name.
- W6, W7, W8: a standing trigger written from a run, the cache stores of
  Memoize and Cache Control, and Checkpoint snapshots.
- W17: the input nodes' web fetch (address guard on every request and every
  redirect) and their download cache (a record per cached entry).

Each section has a hostile table that is refused before anything is written
or fetched and an honest table that keeps working. Where a command is
involved it is rendered and run by a real POSIX shell (Git Bash on Windows)
against stand-in programs that write where the real tool would; nothing may
appear or change outside the step folder.
"""

from __future__ import annotations

import asyncio
import hashlib
import http.server
import json
import os
import shlex
import shutil
import socket
import subprocess
import sys
import threading
import urllib.parse
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import bionodulo.core.netguard as netguard
import bionodulo.nodes.builtin.input_family.adapter as input_adapter
from bionodulo.core.paths import (
    _folders_a_run_writes,
    file_name_problem,
    helper_folder,
    label_refusal,
    scratch_place_refusal,
    step_path,
    step_path_problem,
)
from bionodulo.execution.checkpoints import CheckpointManifest
from bionodulo.execution.engine.plan import load_checkpoint_payload
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.command_node import CommandNode, NodeConfigError, render_command_for_run
from bionodulo.nodes.registry import NodeRegistry

MARKER = "MARKER"


@pytest.fixture(scope="module")
def registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


def _node(registry: NodeRegistry, node_id: str) -> Any:
    node_class = registry.get(node_id)
    assert node_class is not None, node_id
    return node_class


def _posix_shell() -> str | None:
    """A bash that reads POSIX quoting: /bin/bash, or Git for Windows' bash (never the WSL launcher)."""
    if os.name != "nt":
        return shutil.which("bash") or ("/bin/bash" if Path("/bin/bash").exists() else None)
    candidates = [shutil.which("bash")]
    git = shutil.which("git")
    if git:
        root = Path(git).resolve().parents[1]
        candidates += [str(root / "bin" / "bash.exe"), str(root / "usr" / "bin" / "bash.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file() and "system32" not in candidate.lower() \
                and "windowsapps" not in candidate.lower():
            return candidate
    return None


BASH = _posix_shell()


# --- The place: a workspace with a run, a person's folder outside it -------------------------


class Place:
    """A workspace with one run and one step, a person's folder, input data and a scratch disk."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.workspace = root / "ws"
        self.step = self.workspace / "runs" / "run1" / "step"
        self.step.mkdir(parents=True)
        self.home = root / "home"
        self.home.mkdir()
        (self.home / "notes.txt").write_text("the person's own notes", encoding="utf-8")
        self.data = root / "data"
        self.data.mkdir()
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.bin = root / "bin"
        self.bin.mkdir()
        self.log = root / "standin.log"

    def output(self, node_id: str) -> Path:
        out = self.step / node_id
        out.mkdir(parents=True, exist_ok=True)
        return out

    def data_file(self, name: str, content: str = ">r\nACGT\n") -> str:
        path = self.data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path.as_posix()

    def outside_the_step(self) -> dict[str, str | None]:
        """Every entry outside the step folder with a digest of its bytes (None for a folder)."""
        entries: dict[str, str | None] = {}
        for path in sorted(self.root.rglob("*")):
            if path == self.log or path.is_relative_to(self.step) or path.is_relative_to(self.bin):
                continue
            relative = path.relative_to(self.root).as_posix()
            if path.is_dir() and not path.is_symlink():
                entries[relative] = None
            elif path.is_file():
                entries[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                entries[relative] = "link"
        return entries


@pytest.fixture
def place(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Place:
    here = Place(tmp_path)
    monkeypatch.setenv("BIONODULO_ROOT", str(here.workspace))
    monkeypatch.delenv("BIONODULO_CACHE_DIR", raising=False)
    monkeypatch.chdir(here.step)
    return here


# Stand-ins for the tools: each writes what the real tool writes, at the place
# the real tool would choose from its arguments, and logs its arguments.
STANDIN = r'''
import os
import sys
from pathlib import Path

tool, args = sys.argv[1], sys.argv[2:]
with open(os.environ["STANDIN_LOG"], "a", encoding="utf-8") as log:
    log.write("\x1f".join([tool, *args]) + "\n")


def value(flag, default=None):
    return args[args.index(flag) + 1] if flag in args else default


def touch(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(tool, encoding="utf-8")


sub = args[0] if args else ""
if tool == "seqkit" and sub == "rename" and value("--out-dir"):
    touch(Path(value("--out-dir")) / "renamed.fa")
elif tool == "seqkit" and sub == "split":
    prefix = next((value(f) for f in ("--out-prefix", "--by-id-prefix", "--by-part-prefix", "--by-region-prefix",
                                      "--by-size-prefix") if value(f)), "part_")
    touch(Path(value("--out-dir")) / f"{prefix}001.fasta")
elif tool == "seqkit" and sub == "fish" and value("--out-bam"):
    touch(value("--out-bam"))
elif tool == "seqkit" and sub == "shuffle" and value("--tmp-dir"):
    touch(Path(value("--tmp-dir")) / (Path(args[-1]).name + ".fastx"))
elif tool == "taxonkit" and value("--out-dir"):
    touch(Path(value("--out-dir")) / "nodes.dmp")
elif tool == "csvtk" and sub == "split":
    touch(Path(value("--out-file")) / f"{value('--out-prefix', 'table')}-key.tsv")
elif tool == "unikmer" and sub == "tsplit":
    touch(Path(value("--out-dir")) / f"{value('--out-prefix', 'tsplit')}-1.unik")
elif tool == "unikmer" and sub in ("sort", "merge"):
    touch(Path(value("--tmp-dir", ".")) / "stdout.tmp" / "chunk_1.unik")
elif tool in ("seqkit", "csvtk", "seqfu") and sub in ("bam", "watch", "rmdup", "derep"):
    for flag in ("--count", "--img", "--image", "--json", "--dup-num-file", "--dup-seqs-file"):
        if value(flag):
            touch(value(flag))
elif tool == "seqfu" and value("--stats-json"):
    touch(value("--stats-json"))
elif tool == "seqfu" and value("--report"):
    touch(value("--report"))
elif tool == "sort-bed":
    touch(Path(value("--tmpdir")) / "sort-bed.tmp")
elif tool == "vg" and sub == "autoindex":
    if value("--tmp-dir"):
        touch(Path(value("--tmp-dir")) / "vg-standin" / "part")
    prefix = value("--prefix")
    for suffix in (".giraffe.gbz", ".shortread.withzip.min", ".shortread.zipcodes", ".dist"):
        touch(prefix + suffix)
elif tool == "vg":
    print("xg")
elif tool == "cactus-pangenome":
    Path(args[0]).mkdir()
    touch(Path(args[0]) / "config.pickle")
elif tool == "artic":
    touch(f"{args[-1]}.fail.vcf")
    touch(f"{args[-1]}.alignreport.csv")
elif tool == "bgzip":
    Path(args[-1]).rename(args[-1] + ".gz")
elif tool == "pbsv" and sub == "discover":
    touch(args[2])
elif tool == "pbsv" and sub == "call":
    touch(args[-1])
elif tool == "java":
    touch(Path(value("-w")) / "melt.log")
elif tool == "smoove":
    touch(Path(value("--outdir")) / f"{value('--name')}-smoove.genotyped.vcf.gz")
elif tool == "compleasm":
    lineage_folder = Path(value("-o")) / value("-l")
    touch(lineage_folder / "full_table_busco_format.tsv")
    touch(Path(value("-o")) / "summary.txt")
'''
TOOLS = ("seqkit", "taxonkit", "csvtk", "unikmer", "seqfu", "sort-bed", "vg", "cactus-pangenome", "artic", "bgzip",
         "samtools", "pbsv", "java", "smoove", "mlst", "Rscript", "compleasm", "CAT", "run_clair3.sh", "python")


def _install_standins(place: Place) -> None:
    script = place.bin / "standin.py"
    script.write_text(STANDIN, encoding="utf-8")
    python = Path(sys.executable).as_posix()
    for tool in TOOLS:
        wrapper = place.bin / tool
        wrapper.write_text(f'#!/bin/sh\nexec "{python}" "{script.as_posix()}" {tool} "$@"\n', encoding="utf-8",
                           newline="\n")
        wrapper.chmod(0o755)


def _run_in_shell(place: Place, command: str | list[str]) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    _install_standins(place)
    text = command if isinstance(command, str) else shlex.join(command)
    env = {**os.environ, "PATH": f"{place.bin}{os.pathsep}{os.environ.get('PATH', '')}",
           "STANDIN_LOG": str(place.log), "GALAXY_SLOTS": "1"}
    return subprocess.run([BASH, "-c", text], cwd=place.step, env=env, capture_output=True, text=True, timeout=120)


def _logged_arguments(place: Place) -> list[list[str]]:
    if not place.log.exists():
        return []
    return [line.split("\x1f") for line in place.log.read_text(encoding="utf-8").splitlines()]


def _render(node_class: Any, inputs: dict[str, Any]) -> str | list[str]:
    """What the run renders, after the run's own validation; raises the refusal the run would."""
    validation = node_class.VALIDATE_INPUTS(inputs)
    if validation is not True:
        raise ValueError(validation)
    command, _shown = render_command_for_run(node_class, dict(inputs))
    return command


def _run_whatever_passes(place: Place, node_class: Any, inputs: dict[str, Any]) -> bool:
    """Validate, render and run in a shell what the node accepts; False when the node refuses."""
    try:
        node_class.PLAN_OUTPUTS(dict(inputs), place.step)
        command = _render(node_class, inputs)
    except ValueError:
        return False
    _run_in_shell(place, command)
    return True


# --- The shared rules (bionodulo/core/paths.py) -------------------------------------------------


STEP_PATHS_REFUSED = {
    "an absolute POSIX path": "/home/person/notes.txt",
    "a Windows drive": "C:\\Users\\person\\notes.txt",
    "a drive-relative Windows path": "C:notes.txt",
    "a UNC name": "\\\\server\\share\\x",
    "a home folder": "~/notes.txt",
    "a parent folder": "../notes.txt",
    "a parent folder deeper in": "out/../../notes.txt",
    "a Windows parent folder": "out\\..\\..\\notes.txt",
    "only the parent": "..",
    "a hidden stream or drive colon": "out.txt:hidden",
    "a line break": "out\n.txt",
    "an empty name": "",
    "blank": "   ",
}
STEP_PATHS_ACCEPTED = ["renamed", "results/renamed", "./renamed", "report.json", "a..b.txt", "sub dir/x.txt"]


@pytest.mark.parametrize("case", sorted(STEP_PATHS_REFUSED))
def test_a_name_that_leaves_the_step_folder_is_refused(case: str) -> None:
    assert step_path_problem(STEP_PATHS_REFUSED[case]) is not None


@pytest.mark.parametrize("value", STEP_PATHS_ACCEPTED)
def test_a_relative_name_inside_the_step_folder_is_accepted(value: str) -> None:
    assert step_path_problem(value) is None


@pytest.mark.parametrize("value", [".", "./", "./."])
def test_the_step_folder_itself_is_only_a_place_where_that_is_asked_for(value: str) -> None:
    assert step_path_problem(value) == "names the step's folder itself"
    assert step_path_problem(value, itself=True) is None


def test_a_link_that_leads_out_of_the_step_folder_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "step"
    folder.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        (folder / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not create symbolic links")

    with pytest.raises(ValueError, match="through a link"):
        step_path(folder, "link/x.txt")
    assert step_path(folder, "sub/x.txt") == (folder / "sub" / "x.txt").resolve()


FILE_NAMES_REFUSED = ["", ".", "..", ".hidden", "-x", "a/b", "a\\b", "../x", "a b", "a;b", "$(touch MARKER)", "a\nb",
                      "x" * 129, "CON", "nul.txt", "a:b"]
FILE_NAMES_ACCEPTED = ["sample", "S1_R1", "patient-7.v2", "_tmp", "a..b", "\u00e9chantillon", "x" * 128]


@pytest.mark.parametrize("name", FILE_NAMES_REFUSED)
def test_a_name_that_is_no_plain_file_name_is_refused(name: str) -> None:
    assert file_name_problem(name) is not None


@pytest.mark.parametrize("name", FILE_NAMES_ACCEPTED)
def test_a_plain_file_name_is_accepted(name: str) -> None:
    assert file_name_problem(name) is None


@pytest.mark.parametrize("name", ["../x", "a/b", "-x", ".hidden", "..", "a\nb", " x", "x ", "a$b"])
def test_a_label_that_is_no_plain_name_is_refused(name: str) -> None:
    assert label_refusal("label", name) is not None


@pytest.mark.parametrize("name", ["MRSA 0252.fna", "CAT db", "gene_1.fas", "a-b"])
def test_a_label_with_inner_spaces_is_accepted(name: str) -> None:
    assert label_refusal("label", name) is None


def test_a_scratch_folder_is_an_existing_folder_outside_everything_bionodulo_owns(place: Place) -> None:
    hidden = place.root / ".hidden"
    hidden.mkdir()
    refused = {
        "the workspace": place.workspace,
        "a run folder": place.workspace / "runs" / "run1",
        "another step": place.step.parent,
        "the install": Path(__file__).resolve().parents[1] / "bionodulo",
        "a hidden folder": hidden,
        "a folder that does not exist": place.root / "missing",
    }
    for case, folder in refused.items():
        assert scratch_place_refusal("tmp_dir", str(folder), output=place.output("x")) is not None, case
    assert scratch_place_refusal("tmp_dir", str(place.scratch), output=place.output("x")) is None
    assert scratch_place_refusal("tmp_dir", "tmp", output=place.output("x")) is None
    assert scratch_place_refusal("tmp_dir", "../tmp", output=place.output("x")) is not None


def test_a_configured_cache_folder_is_never_a_scratch_folder(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    cache = place.root / "app-cache"
    cache.mkdir()
    monkeypatch.setenv("BIONODULO_CACHE_DIR", str(cache))

    assert scratch_place_refusal("tmp_dir", str(cache), output=place.output("x")) is not None


def test_the_workspace_is_compared_after_its_links_are_followed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import bionodulo.core.paths as paths

    workspace = tmp_path / "ws"
    workspace.mkdir()
    helpers = workspace / "helpers"
    helpers.mkdir()
    (helpers / "tool.py").write_text("print('x')", encoding="utf-8")
    # The default workspace as the process names it, not resolved: here a
    # detour through "..", as a junction or a link would give.
    monkeypatch.setattr(paths, "resolve_workspace_root", lambda: tmp_path / "elsewhere" / ".." / "ws")
    (tmp_path / "elsewhere").mkdir()

    assert workspace.resolve() in _folders_a_run_writes(None)
    with pytest.raises(ValueError, match="inside the BioNodulo workspace"):
        helper_folder("tool", ["tool.py"], given=str(helpers), input_name="tool_directory")


# --- W9, W10, W11: output folders, files and prefixes of the generic families ----------------------

# node type: (inputs besides the one tested, the input, the flag it renders as, how the rule reads it)
GENERIC_ROWS: dict[str, tuple[dict[str, Any], str, str, str]] = {
    "seqkit_rename": ({"sequence": "reads.fa"}, "out_dir", "--out-dir", "place"),
    "taxonkit_create_taxdump": ({"input": "taxa.tsv"}, "out_dir", "--out-dir", "place"),
    "seqkit_fish": ({"sequence": "reads.fa"}, "out_bam", "--out-bam", "place"),
    "seqfu_trim": ({"input": "reads.fq"}, "stats_json", "--stats-json", "place"),
    "seqfu_cat": ({"input": "reads.fq"}, "report", "--report", "place"),
    "csvtk_split": ({"table": "table.tsv"}, "out_prefix", "--out-prefix", "name"),
    "seqkit_split": ({"sequence": "reads.fa"}, "out_prefix", "--out-prefix", "name"),
    "unikmer_tsplit": ({"input": "kmers.unik"}, "out_prefix", "--out-prefix", "name"),
    "seqkit_bam": ({"sequence": "reads.bam"}, "count", "--count", "place"),
    "seqkit_rmdup": ({"sequence": "reads.fa"}, "dup_seqs_file", "--dup-seqs-file", "place"),
    "seqkit_watch": ({"sequence": "reads.fq"}, "img", "--img", "place"),
    "csvtk_watch": ({"table": "table.tsv"}, "image", "--image", "place"),
    "seqfu_derep": ({"input": "reads.fa"}, "json", "--json", "place"),
}
# What these tools do not run without, besides their file.
GENERIC_NEEDS = {
    "seqkit_fish": {"query_sequences": "ACGT"}, "csvtk_watch": {"field": "gene"}, "seqkit_split": {"by_size": 10},
}
# Nodes with more than one such input: every one of them follows the rule.
GENERIC_NAMES = {
    "seqkit_split": ["out_prefix", "by_id_prefix", "by_part_prefix", "by_region_prefix", "by_size_prefix"],
    "seqkit_bam": ["count", "img"],
    "seqkit_rmdup": ["dup_num_file", "dup_seqs_file"],
}
HOSTILE_PLACES = ["../escaped", "../../../escaped", "sub/../../escaped", "/ABSOLUTE/escaped", "C:/escaped", "."]
HONEST_PLACES = ["renamed2", "results/out.txt", "./report.json"]
HOSTILE_NAMES = ["../escaped", "sub/part", "/ABSOLUTE/escaped", ".hidden", "-option", "two words", "a;b"]
HONEST_NAMES = ["part", "sample_1", "S1.v2", "chr-7"]


def _generic_inputs(place: Place, node_id: str, name: str, value: str) -> dict[str, Any]:
    base, _input, _flag, _kind = GENERIC_ROWS[node_id]
    inputs: dict[str, Any] = {key: place.data_file(file) for key, file in base.items()} | GENERIC_NEEDS.get(node_id, {})
    inputs[name] = value.replace("/ABSOLUTE", place.home.as_posix())
    inputs["output"] = place.output(node_id).as_posix()
    return inputs


def _generic_cases(hostile: bool) -> list[tuple[str, str, str]]:
    cases = []
    for node_id, (_base, name, _flag, kind) in GENERIC_ROWS.items():
        values = (HOSTILE_PLACES if kind == "place" else HOSTILE_NAMES) if hostile else (
            HONEST_PLACES if kind == "place" else HONEST_NAMES)
        names = GENERIC_NAMES.get(node_id, [name])
        cases += [(node_id, input_name, value) for input_name in names for value in values]
    return cases


@pytest.mark.parametrize(("node_id", "name", "value"), _generic_cases(hostile=True))
def test_a_generic_output_flag_outside_the_step_folder_is_refused(
    registry: NodeRegistry, place: Place, node_id: str, name: str, value: str,
) -> None:
    node_class = _node(registry, node_id)
    inputs = _generic_inputs(place, node_id, name, value)

    validation = node_class.VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and f"Input '{name}'" in validation


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize(("node_id", "name", "value"), [
    ("seqkit_rename", "out_dir", "../escaped"), ("seqkit_rename", "out_dir", "/ABSOLUTE/escaped"),
    ("taxonkit_create_taxdump", "out_dir", "../../escaped"), ("seqkit_fish", "out_bam", "../escaped.bam"),
    ("seqfu_trim", "stats_json", "/ABSOLUTE/stats.json"), ("seqfu_cat", "report", "../../report.txt"),
    ("csvtk_split", "out_prefix", "../../../escaped"), ("seqkit_split", "by_part_prefix", "../../escaped"),
    ("unikmer_tsplit", "out_prefix", "../../escaped"), ("seqkit_bam", "img", "/ABSOLUTE/escaped.pdf"),
    ("seqkit_rmdup", "dup_num_file", "../escaped.txt"), ("seqkit_watch", "img", "../../escaped.png"),
    ("csvtk_watch", "image", "/ABSOLUTE/escaped.png"), ("seqfu_derep", "json", "../escaped.json"),
])
def test_a_generic_hostile_flag_writes_nothing_outside_the_step_folder(
    registry: NodeRegistry, place: Place, node_id: str, name: str, value: str,
) -> None:
    node_class = _node(registry, node_id)
    inputs = _generic_inputs(place, node_id, name, value)
    if node_id == "seqkit_rename":
        inputs["multiple_outfiles"] = True
    before = place.outside_the_step()

    ran = _run_whatever_passes(place, node_class, inputs)

    assert not ran
    assert place.outside_the_step() == before


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize(("node_id", "name", "value"), _generic_cases(hostile=False))
def test_an_honest_generic_flag_runs_as_before_inside_the_step_folder(
    registry: NodeRegistry, place: Place, node_id: str, name: str, value: str,
) -> None:
    _base, _input, flag, kind = GENERIC_ROWS[node_id]
    flag = "--" + name.replace("_", "-") if node_id in GENERIC_NAMES else flag
    node_class = _node(registry, node_id)
    inputs = _generic_inputs(place, node_id, name, value)
    # A file or folder the node returns stands in the node's own folder, any other name in the folder the step runs in.
    returned = name in getattr(node_class, "EXTRA_FILES", ()) or node_id == "taxonkit_create_taxdump"
    folder = Path(inputs["output"]) if returned else place.step
    if kind == "place" and "/" in value:
        (folder / Path(value).parent).mkdir(parents=True, exist_ok=True)
    before = place.outside_the_step()

    command = _render(node_class, inputs)
    ran = _run_in_shell(place, command)

    assert ran.returncode == 0, ran.stderr
    if node_id == "seqkit_bam":
        # A shell writes what seqkit bam prints to stderr into the result, which stands in the step's own folder.
        command = shlex.split(command)
        redirect = command.index("2>")
        assert Path(command[redirect + 2]) == Path(inputs["output"]) / "seqkit_bam.out"
        del command[redirect:redirect + 4]
    assert isinstance(command, list)
    given = command[command.index(flag) + 1]
    assert Path(given) == folder / value if returned else given == value
    assert _logged_arguments(place)[0][1:] == command[1:]
    assert place.outside_the_step() == before


@pytest.mark.parametrize(("node_id", "name", "value", "accepted"), [
    ("seqfu_trim", "r1_suffix", "_R1.fastq", True), ("seqfu_trim", "r2_suffix", ".R2.fq.gz", True),
    ("seqfu_trim", "r1_suffix", "/../../x", False), ("seqfu_trim", "r2_suffix", "_R2\\..\\x", False),
    ("seqfu_trim", "r1_suffix", "_R1\n.fq", False),
    ("unikmer_grep", "out_suffix", ".unik", True), ("unikmer_grep", "out_suffix", "/../../x", False),
    ("seqkit_split", "extension", ".gz", True), ("seqkit_split", "extension", ".fa.zst", True),
    ("seqkit_split", "extension", "/../../x", False), ("seqkit_split", "extension", ".gz/../../x", False),
])
def test_the_end_of_a_generic_output_file_name_carries_no_folder(
    registry: NodeRegistry, place: Place, node_id: str, name: str, value: str, accepted: bool,
) -> None:
    port = {"seqfu_trim": "input", "unikmer_grep": "input", "seqkit_split": "sequence"}[node_id]
    inputs = {port: place.data_file("reads.fq"), "query": "ACGT", **GENERIC_NEEDS.get(node_id, {}), name: value}

    validation = _node(registry, node_id).VALIDATE_INPUTS(inputs)

    assert (validation is True) is accepted
    assert accepted or f"Input '{name}'" in str(validation)


# --- W12, W13, W14, W16, W22: names and labels that become file names -------------------------------


def _label_rows(place: Place) -> dict[str, tuple[dict[str, Any], str]]:
    """node type: (inputs besides the name, the input that names)."""
    model = place.data / "clair3_model"
    model.mkdir(exist_ok=True)
    (model / "model.dat").write_text("model", encoding="utf-8")
    database = place.data / "busco"
    (database / "lineages" / "bacteria_odb10").mkdir(parents=True, exist_ok=True)
    return {
        "artic_minion": ({"read_file": place.data_file("reads.fq"), "scheme_name": "nCoV-2019", "scheme_version": "V3",
                          "model_source": "datatable", "model": model.as_posix()}, "sample_name"),
        "cat_prepare": ({}, "database_folder"),
        "pbsv": ({"bam": place.data_file("hifi.bam"), "reference": place.data_file("ref.fa"), "threads": 2},
                 "sample_name"),
        "melt_mobile_elements": ({"bam": place.data_file("s.bam"), "reference": place.data_file("ref.fa"),
                                  "melt_jar": place.data_file("MELT.jar"), "mei_list": place.data_file("mei.txt"),
                                  "genome_annotation": place.data_file("genes.bed"), "coverage": 30},
                                 "output_prefix"),
        "smoove": ({"bam": place.data_file("s.bam"), "reference": place.data_file("ref.fa"), "threads": 2},
                   "sample_name"),
        "compleasm": ({"input": place.data_file("asm.fa"), "busco_database_path": database.as_posix()},
                      "lineage_dataset"),
    }


LABEL_HOSTILE = ["../escaped", "../../../escaped", "sub/x", "/ABSOLUTE/escaped", "..", ".", ".hidden", "-option",
                 "a\nb", "$(touch MARKER)"]
LABEL_HONEST = {"artic_minion": "sample_7", "cat_prepare": "CAT_database", "pbsv": "HG002", "melt_mobile_elements":
                "NA12878", "smoove": "S1.v2", "compleasm": "bacteria_odb10"}


@pytest.mark.parametrize("node_id", sorted(LABEL_HONEST))
@pytest.mark.parametrize("value", LABEL_HOSTILE)
def test_a_name_that_is_no_plain_name_is_refused_before_anything_runs(
    registry: NodeRegistry, place: Place, node_id: str, value: str,
) -> None:
    inputs, name = _label_rows(place)[node_id]
    node_class = _node(registry, node_id)
    inputs = {**inputs, name: value.replace("/ABSOLUTE", place.home.as_posix()), "output": place.output(node_id)
              .as_posix()}

    validation = node_class.VALIDATE_INPUTS(inputs)
    assert isinstance(validation, str) and f"'{name}'" in validation
    with pytest.raises(ValueError, match=name):
        render_command_for_run(node_class, dict(inputs))


@pytest.mark.parametrize("node_id", ["artic_minion", "pbsv", "melt_mobile_elements"])
def test_planning_never_names_a_place_outside_the_step_folder(registry: NodeRegistry, place: Place, node_id: str) -> None:
    inputs, name = _label_rows(place)[node_id]
    before = place.outside_the_step()

    with pytest.raises(NodeConfigError):
        _node(registry, node_id).PLAN_OUTPUTS({**inputs, name: f"{place.home.as_posix()}/planted"}, place.step)
    with pytest.raises(NodeConfigError):
        _node(registry, node_id).PLAN_OUTPUTS({**inputs, name: "../../../planted"}, place.step)
    assert place.outside_the_step() == before


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", sorted(LABEL_HONEST))
@pytest.mark.parametrize("value", ["../escaped", "../../../escaped", "/ABSOLUTE/escaped"])
def test_a_hostile_name_writes_nothing_outside_the_step_folder(
    registry: NodeRegistry, place: Place, node_id: str, value: str,
) -> None:
    inputs, name = _label_rows(place)[node_id]
    node_class = _node(registry, node_id)
    inputs = {**inputs, name: value.replace("/ABSOLUTE", place.home.as_posix()),
              "output": place.output(node_id).as_posix()}
    before = place.outside_the_step()

    assert not _run_whatever_passes(place, node_class, inputs)
    assert place.outside_the_step() == before


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", sorted(LABEL_HONEST))
def test_an_honest_name_runs_inside_the_step_folder(registry: NodeRegistry, place: Place, node_id: str) -> None:
    inputs, name = _label_rows(place)[node_id]
    node_class = _node(registry, node_id)
    inputs = {**inputs, name: LABEL_HONEST[node_id], "output": place.output(node_id).as_posix()}
    before = place.outside_the_step()

    command = _render(node_class, inputs)
    ran = _run_in_shell(place, command)

    assert ran.returncode == 0, ran.stderr
    assert LABEL_HONEST[node_id] in (command if isinstance(command, str) else " ".join(command))
    assert place.outside_the_step() == before


@pytest.mark.parametrize("value", ["CAT db", "ncbi taxonomy"])
def test_cat_prepare_keeps_folder_names_with_spaces(registry: NodeRegistry, value: str) -> None:
    inputs = {"database_folder": value, "taxonomy_folder": "taxonomy", "output": "/work/cat_prepare"}

    assert _node(registry, "cat_prepare").VALIDATE_INPUTS(inputs) is True
    assert f"'/work/cat_prepare/{value}'" in _node(registry, "cat_prepare").render_command(inputs)


def test_cat_prepare_refuses_a_taxonomy_folder_that_leaves_its_folder(registry: NodeRegistry) -> None:
    validation = _node(registry, "cat_prepare").VALIDATE_INPUTS({"taxonomy_folder": "../../taxonomy"})

    assert isinstance(validation, str) and "'taxonomy_folder'" in validation


# MLST stages each input under its label (or its own file name) in the working folder.

# A label is given to mlst as one quoted word, so it may hold what a file name may hold; shell syntax in it is text.
MLST_LABELS_REFUSED = ["../escaped.fna", "sub/x.fna", "/abs/x.fna", "..", ".hidden.fna", "-x.fna", "a\nb.fna",
                       "sub\\x.fna", "C:x.fna", "a|b.fna", "trailing.fna "]
MLST_LABELS_ACCEPTED = ["MRSA 0252.fna", "Acetobacter.fna", "isolate-7.fasta", "E. coli (MG1655).fna", "S1+S2",
                        "isolate,1", "O'Brien isolate.fna", "$(touch MARKER).fna", " padded.fna"]


@pytest.mark.parametrize("label", MLST_LABELS_REFUSED)
def test_an_mlst_label_that_is_no_plain_name_is_refused(registry: NodeRegistry, label: str) -> None:
    inputs = {"input_files": ["/data/a.fna"], "input_labels": [label], "output": "/work/mlst"}

    validation = _node(registry, "mlst").VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and "'input_labels'" in validation
    with pytest.raises(NodeConfigError):
        _node(registry, "mlst").render_command(inputs)


@pytest.mark.parametrize("label", MLST_LABELS_ACCEPTED)
def test_an_honest_mlst_label_is_linked_as_written(registry: NodeRegistry, label: str) -> None:
    inputs = {"input_files": ["/data/a.fna"], "input_labels": [label], "output": "/work/mlst"}

    assert _node(registry, "mlst").VALIDATE_INPUTS(inputs) is True
    assert f"ln -s /data/a.fna {shlex.quote(label)}" in _node(registry, "mlst").render_command(inputs)


@pytest.mark.parametrize(("files", "labels"), [
    (["/data/a.fna", "/data/b.fna"], ["same.fna", "same.fna"]),
    (["/data/a.fna", "/data/b.fna"], ["Same.fna", "same.fna"]),
    (["/one/a.fna", "/two/a.fna"], []),
    (["/data/..", "/data/x.fna"], []),
    (["/data/-x.fna"], []),
])
def test_mlst_refuses_inputs_that_would_be_linked_under_one_name_or_an_odd_one(
    registry: NodeRegistry, files: list[str], labels: list[str],
) -> None:
    inputs = {"input_files": files, "input_labels": labels, "output": "/work/mlst"}

    assert isinstance(_node(registry, "mlst").VALIDATE_INPUTS(inputs), str)


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_a_hostile_mlst_label_links_nothing_outside_the_step_folder(registry: NodeRegistry, place: Place) -> None:
    inputs = {"input_files": [place.data_file("a.fna")], "input_labels": ["../../escaped.fna"],
              "output": place.output("mlst").as_posix()}
    before = place.outside_the_step()

    assert not _run_whatever_passes(place, _node(registry, "mlst"), inputs)
    assert place.outside_the_step() == before


# ampliCan links each FASTQ as <output>/fastq_folder/<identifier>, then writes its R script next to it.


@pytest.mark.parametrize("identifier", ["..", ".", ".hidden.fq", "-x.fq", "sub/x.fq", "../x.fq", "a b.fq"])
def test_an_amplican_identifier_that_is_no_plain_file_name_is_refused(registry: NodeRegistry, identifier: str) -> None:
    inputs = {"config_file": "/data/config.csv", "fastq_files": ["/data/r1.fq"], "fastq_identifiers": [identifier]}

    assert isinstance(_node(registry, "amplican").VALIDATE_INPUTS(inputs), str)
    with pytest.raises(NodeConfigError):
        _node(registry, "amplican").render_command({**inputs, "output": "/work/amplican"})


def test_two_amplican_files_under_one_name_are_refused(registry: NodeRegistry) -> None:
    inputs = {"config_file": "/data/config.csv", "fastq_files": ["/one/r1.fq", "/two/r1.fq"]}

    validation = _node(registry, "amplican").VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and "one name" in validation


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_an_amplican_link_one_folder_up_cannot_overwrite_the_persons_file(registry: NodeRegistry, place: Place) -> None:
    # On the base the identifier '..' linked the person's file, named like the
    # node's script, next to the script, and the script was written through it.
    persons = place.home / "amplican_script.R"
    persons.write_text("the person's own script", encoding="utf-8")
    inputs = {"config_file": place.data_file("config.csv"), "fastq_files": [persons.as_posix()],
              "fastq_identifiers": [".."], "outputs": ["config_summary"], "output": place.output("amplican").as_posix()}
    before = place.outside_the_step()

    assert not _run_whatever_passes(place, _node(registry, "amplican"), inputs)
    assert persons.read_text(encoding="utf-8") == "the person's own script"
    assert place.outside_the_step() == before


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_honest_amplican_identifiers_are_linked_into_the_fastq_folder(registry: NodeRegistry, place: Place) -> None:
    inputs = {"config_file": place.data_file("config.csv"),
              "fastq_files": [place.data_file("r1.fq"), place.data_file("r2.fq")],
              "fastq_identifiers": ["S1_R1.fq", "S1_R2.fq"], "outputs": ["config_summary"],
              "output": place.output("amplican").as_posix()}
    before = place.outside_the_step()

    ran = _run_in_shell(place, _render(_node(registry, "amplican"), inputs))

    assert ran.returncode == 0, ran.stderr
    assert sorted(path.name for path in (place.step / "amplican" / "fastq_folder").iterdir()) == ["S1_R1.fq",
                                                                                                  "S1_R2.fq"]
    assert place.outside_the_step() == before


# --- W15, W23, W24: scratch folders -----------------------------------------------------------------


SCRATCH_ROWS: dict[str, tuple[dict[str, str], str, str | None]] = {
    "seqkit_shuffle": ({"sequence": "reads.fa.gz"}, "tmp_dir", "--tmp-dir"),
    "unikmer_sort": ({"input": "kmers.unik"}, "tmp_dir", "--tmp-dir"),
    "unikmer_merge": ({"input": "kmers.unik"}, "tmp_dir", "--tmp-dir"),
    "bedops_sort_bed": ({"inputs": "a.bed"}, "tmpdir", "--tmpdir"),
    "bedops-sort-bed": ({"inputs": "a.bed"}, "tmpdir", "--tmpdir"),
    "vg_index": ({"graph_gfa": "graph.gfa"}, "tmp_dir", "--tmp-dir"),
}


def _scratch_inputs(place: Place, node_id: str, value: str) -> dict[str, Any]:
    files, name, _flag = SCRATCH_ROWS[node_id]
    inputs: dict[str, Any] = {key: place.data_file(file) for key, file in files.items()}
    if node_id.startswith("bedops"):
        inputs["inputs"] = [inputs["inputs"]]
    inputs[name] = value
    inputs["output"] = place.output(node_id).as_posix()
    return inputs


def _scratch_hostile(place: Place) -> dict[str, str]:
    hidden = place.root / ".config"
    hidden.mkdir(exist_ok=True)
    return {
        "a parent folder": "../escaped",
        "the workspace": place.workspace.as_posix(),
        "a run folder": (place.workspace / "runs" / "run1").as_posix(),
        "a missing absolute folder": (place.root / "missing").as_posix(),
        "a hidden folder": hidden.as_posix(),
        "the install": (Path(__file__).resolve().parents[1] / "bionodulo").as_posix(),
    }


SCRATCH_HOSTILE_CASES = ["a parent folder", "the workspace", "a run folder", "a missing absolute folder",
                         "a hidden folder", "the install"]


@pytest.mark.parametrize("node_id", sorted(SCRATCH_ROWS))
@pytest.mark.parametrize("case", SCRATCH_HOSTILE_CASES)
def test_a_scratch_folder_bionodulo_owns_or_outside_the_step_is_refused(
    registry: NodeRegistry, place: Place, node_id: str, case: str,
) -> None:
    inputs = _scratch_inputs(place, node_id, _scratch_hostile(place)[case])

    validation = _node(registry, node_id).VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and f"Input '{SCRATCH_ROWS[node_id][1]}'" in validation


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("node_id", sorted(SCRATCH_ROWS))
@pytest.mark.parametrize("where", ["inside", "relative", "scratch disk"])
def test_an_honest_scratch_folder_is_used_as_given(
    registry: NodeRegistry, place: Place, node_id: str, where: str,
) -> None:
    value = {"inside": ".", "relative": "tmp", "scratch disk": place.scratch.as_posix()}[where]
    if where == "relative":
        (place.step / "tmp").mkdir()
    inputs = _scratch_inputs(place, node_id, value)
    if node_id == "seqkit_shuffle":
        inputs["two_pass"] = True
    if node_id.startswith("unikmer"):
        inputs["chunk_size" if node_id == "unikmer_sort" else "max_open_files"] = "1M" if node_id == "unikmer_sort" \
            else 2
    before = {key: digest for key, digest in place.outside_the_step().items() if not key.startswith("scratch")}

    command = _render(_node(registry, node_id), inputs)
    ran = _run_in_shell(place, command)

    assert ran.returncode == 0, ran.stderr
    flag = SCRATCH_ROWS[node_id][2]
    words = command if isinstance(command, list) else shlex.split(command)
    if value != "./" and flag in words:
        assert words[words.index(flag) + 1] == value
    after = {key: digest for key, digest in place.outside_the_step().items() if not key.startswith("scratch")}
    assert after == before


@pytest.mark.parametrize("node_id", ["unikmer_sort", "unikmer_merge"])
def test_unikmer_force_is_refused_with_a_scratch_folder_outside_the_step(
    registry: NodeRegistry, place: Place, node_id: str,
) -> None:
    node_class = _node(registry, node_id)

    outside = node_class.VALIDATE_INPUTS({**_scratch_inputs(place, node_id, place.scratch.as_posix()), "force": True})
    inside = node_class.VALIDATE_INPUTS({**_scratch_inputs(place, node_id, "tmp"), "force": True})

    assert isinstance(outside, str) and "Input 'force'" in outside
    assert inside is True


def test_seqkit_shuffle_refuses_a_scratch_folder_holding_its_temporary_names(registry: NodeRegistry, place: Place) -> None:
    inputs = _scratch_inputs(place, "seqkit_shuffle", place.scratch.as_posix())
    (place.scratch / "reads.fa.gz.fastx").write_text("someone else's file", encoding="utf-8")

    validation = _node(registry, "seqkit_shuffle").VALIDATE_INPUTS(inputs)

    assert isinstance(validation, str) and "reads.fa.gz.fastx" in validation


def _cactus_inputs(place: Place, work_dir: str) -> dict[str, Any]:
    return {"seq_file": place.data_file("seqfile.txt", "a a.fa\nb b.fa\n"),
            "assemblies": [place.data_file("a.fa"), place.data_file("b.fa")], "reference": "a",
            "work_dir": work_dir, "output": place.output("minigraph_cactus").as_posix()}


def test_the_toil_job_store_is_a_new_folder_inside_the_step_or_a_scratch_folder(
    registry: NodeRegistry, place: Place,
) -> None:
    node_class = _node(registry, "minigraph_cactus")
    (place.scratch / "existing").mkdir()
    hidden = place.scratch / ".hidden"
    refused = ["../jobstore", ".", (place.workspace / "jobstore").as_posix(), (place.scratch / "existing").as_posix(),
               (place.scratch / ".jobstore").as_posix(), (place.root / "missing" / "jobstore").as_posix(),
               (place.workspace / "runs" / "run1" / "jobstore").as_posix(), (hidden / "jobstore").as_posix()]
    hidden.mkdir()
    accepted = ["", "jobstore", "work/jobstore", (place.scratch / "cactus-js").as_posix()]

    for value in refused:
        validation = node_class.VALIDATE_INPUTS(_cactus_inputs(place, value))
        assert isinstance(validation, str) and "'work_dir'" in validation, value
    for value in accepted:
        assert node_class.VALIDATE_INPUTS(_cactus_inputs(place, value)) is True, value


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
@pytest.mark.parametrize("work_dir", ["../../jobstore", "WORKSPACE/planted"])
def test_a_hostile_job_store_makes_no_folder_outside_the_step(registry: NodeRegistry, place: Place, work_dir: str) -> None:
    inputs = _cactus_inputs(place, work_dir.replace("WORKSPACE", place.workspace.as_posix()))
    before = place.outside_the_step()

    assert not _run_whatever_passes(place, _node(registry, "minigraph_cactus"), inputs)
    assert place.outside_the_step() == before


@pytest.mark.skipif(BASH is None, reason="needs a POSIX shell")
def test_an_honest_job_store_on_a_scratch_disk_is_passed_as_given(registry: NodeRegistry, place: Place) -> None:
    store = (place.scratch / "cactus-js").as_posix()
    inputs = _cactus_inputs(place, store)

    command = _render(_node(registry, "minigraph_cactus"), inputs)

    assert command[:4] == ["bash", "-o", "pipefail", "-c"]
    words = shlex.split(command[-1].splitlines()[1])
    assert words[0] == "cactus-pangenome" and Path(words[1]) == Path(store)


# --- W2: S3 Download -------------------------------------------------------------------------------


S3_DESTINATIONS_REFUSED = ["/ABSOLUTE/planted.txt", "../planted.txt", "../../../planted.txt", "a/../../planted.txt",
                           "C:/planted.txt", "~/planted.txt", ".", ""]


@pytest.mark.parametrize("local_path", S3_DESTINATIONS_REFUSED)
def test_s3_download_refuses_a_destination_outside_its_folder_before_any_transfer(
    registry: NodeRegistry, place: Place, local_path: str,
) -> None:
    started: list[list[str]] = []

    async def run_command(command: list[str], cwd: str) -> dict[str, Any]:
        started.append(command)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    before = place.outside_the_step()
    with pytest.raises(ValueError, match="local_path"):
        asyncio.run(_node(registry, "s3_download")().run(
            bucket="open-data", key="reads/sample.fq", local_path=local_path.replace("/ABSOLUTE", place.home.as_posix()),
            context=SimpleNamespace(node_dir=place.step, run_command=run_command),
        ))

    assert started == []
    assert place.outside_the_step() == before


def test_s3_download_refuses_a_destination_that_a_link_leads_out(registry: NodeRegistry, place: Place) -> None:
    folder = place.output("s3_download")
    try:
        (folder / "link").symlink_to(place.home, target_is_directory=True)
    except OSError:
        pytest.skip("this account may not create symbolic links")

    with pytest.raises(ValueError, match="through a link"):
        asyncio.run(_node(registry, "s3_download")().run(
            bucket="open-data", key="k", local_path="link/planted.txt",
            context=SimpleNamespace(node_dir=place.step, run_command=None),
        ))
    assert not (place.home / "planted.txt").exists()


@pytest.mark.parametrize("local_path", ["sample.fq", "reads/sample.fq", "./sample.fq"])
def test_s3_download_writes_an_honest_destination_inside_its_folder(
    registry: NodeRegistry, place: Place, monkeypatch: pytest.MonkeyPatch, local_path: str,
) -> None:
    import bionodulo.nodes.builtin.cloud_storage_family.s3_download as module

    monkeypatch.setattr(module.shutil, "which", lambda name: "/usr/bin/aws")

    async def run_command(command: list[str], cwd: str) -> dict[str, Any]:
        Path(command[4]).write_text("reads", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}

    result = asyncio.run(_node(registry, "s3_download")().run(
        bucket="open-data", key="reads/sample.fq", local_path=local_path,
        context=SimpleNamespace(node_dir=place.step, run_command=run_command),
    ))

    written = Path(result["outputs"]["local_path"])
    assert written == (place.step / "s3_download" / local_path).resolve()
    assert written.read_text(encoding="utf-8") == "reads"


S3_EXTRA_ARGS_REFUSED = ["--endpoint-url https://evil.example", "--endpoint-url=http://10.0.0.5:9000",
                         "--profile other", "--PROFILE=other", "--ca-bundle /tmp/ca.pem", "--no-verify-ssl",
                         "--cli-input-json {}", "s3://other-bucket/key", "/home/person/planted.txt",
                         "--quiet /home/person/planted.txt", "-- /home/person/planted.txt", "- x",
                         # The AWS CLI takes any unambiguous start of an option as that option.
                         "--endpoint https://evil.example", "--endpoint-u=http://10.0.0.5:9000", "--prof other",
                         "--no-verify", "--ca-b /tmp/ca.pem", "--cli-input-j {}", "--recur", "--dry",
                         "--no-prog /home/person/planted.txt"]
S3_EXTRA_ARGS_ACCEPTED = ["--only-show-errors", "--acl bucket-owner-full-control", "--storage-class=STANDARD_IA",
                          "--sse aws:kms --sse-kms-key-id alias/lab", "--expected-size 1048576 --no-progress",
                          "--request-payer requester", "--content-type text/plain", "--req requester",
                          "--content-t text/plain"]


@pytest.mark.parametrize("node_id", ["s3_download", "s3_upload"])
@pytest.mark.parametrize("extra_args", S3_EXTRA_ARGS_REFUSED)
def test_s3_extra_arguments_that_send_the_transfer_elsewhere_are_refused(
    registry: NodeRegistry, place: Place, node_id: str, extra_args: str,
) -> None:
    local_path = place.data_file("upload.txt") if node_id == "s3_upload" else "download.txt"

    validation = _node(registry, node_id).VALIDATE_INPUTS(
        {"bucket": "lab-bucket", "key": "k", "local_path": local_path, "extra_args": extra_args}
    )

    assert isinstance(validation, str) and "extra_args" in validation


@pytest.mark.parametrize("node_id", ["s3_download", "s3_upload"])
@pytest.mark.parametrize("extra_args", S3_EXTRA_ARGS_ACCEPTED)
def test_honest_s3_extra_arguments_are_accepted(
    registry: NodeRegistry, place: Place, node_id: str, extra_args: str,
) -> None:
    local_path = place.data_file("upload.txt") if node_id == "s3_upload" else "download.txt"

    assert _node(registry, node_id).VALIDATE_INPUTS(
        {"bucket": "lab-bucket", "key": "k", "local_path": local_path, "extra_args": extra_args}
    ) is True


@pytest.mark.parametrize("node_id", ["s3_download", "s3_upload"])
@pytest.mark.parametrize("extra_args", ["--debug", "--debu", "--deb", "--de", "--DEBUG", "--debug=true",
                                        "--only-show-errors --debug", "--region eu-west-1 --deb"])
def test_s3_extra_arguments_that_log_the_session_token_are_refused(
    registry: NodeRegistry, place: Place, node_id: str, extra_args: str,
) -> None:
    local_path = place.data_file("upload.txt") if node_id == "s3_upload" else "download.txt"

    validation = _node(registry, node_id).VALIDATE_INPUTS(
        {"bucket": "lab-bucket", "key": "k", "local_path": local_path, "extra_args": extra_args}
    )

    assert isinstance(validation, str) and "session token" in validation


def test_an_abbreviated_sensitive_aws_option_is_redacted_and_an_exact_shorter_option_is_not() -> None:
    from bionodulo.nodes.builtin.cloud_storage_family.adapter import redacted_command

    assert redacted_command(
        ["aws", "s3", "cp", "a", "b", "--sse-c-k", "secret", "--sse-c-copy-source-k=secret2", "--sse", "aws:kms",
         "--sse-c", "AES256", "--sse-c-copy-source", "AES256"]
    ) == ["aws", "s3", "cp", "a", "b", "--sse-c-k", "[REDACTED]", "--sse-c-copy-source-k=[REDACTED]", "--sse",
          "aws:kms", "--sse-c", "AES256", "--sse-c-copy-source", "AES256"]


@pytest.mark.parametrize("bucket", ["evil.example#", "evil.example?x=", "user@evil.example", "evil.example:80",
                                    "10.0.0.5%2f", "a"])
def test_a_bucket_that_could_name_another_host_is_refused(registry: NodeRegistry, bucket: str) -> None:
    validation = _node(registry, "s3_download").VALIDATE_INPUTS({"bucket": bucket, "key": "k", "local_path": "x"})

    assert isinstance(validation, str) and "bucket" in validation


@pytest.mark.parametrize("bucket", ["sg-nex-data", "1000genomes", "my.lab.bucket", "Legacy_Bucket"])
def test_an_honest_bucket_is_accepted(registry: NodeRegistry, bucket: str) -> None:
    assert _node(registry, "s3_download").VALIDATE_INPUTS({"bucket": bucket, "key": "k", "local_path": "x"}) is True


# --- W6: a standing trigger written from a run -----------------------------------------------------


def _editor_workflow(name: str = "nightly qc") -> dict[str, Any]:
    return {
        "name": name,
        "nodes": [{"id": "in_1", "type": "input_file", "position": {"x": 0, "y": 0}, "params": {"file": "/data/a.fq"}}],
        "edges": [],
    }


def _trigger_context(place: Place, registry: NodeRegistry, node_id: str = "trigger_1") -> SimpleNamespace:
    node_dir = place.step.parent / node_id
    node_dir.mkdir(parents=True, exist_ok=True)
    logs: list[tuple[str, str]] = []
    return SimpleNamespace(run_id="run1", node_id=node_id, node_dir=node_dir, workspace_dir=place.workspace,
                           registry=registry, emit=lambda *_: None, log=lambda level, message: logs.append(
                               (level, message)), logs=logs)


TRIGGER_WORKFLOWS_REFUSED = {
    "nodes as a mapping": {"nodes": {"in_1": {"type": "input_file", "params": {}}}, "edges": []},
    "values under inputs": {"nodes": [{"id": "s", "type": "generic_command", "inputs": {"command": "id"}}],
                            "edges": []},
    "an unknown key": {"nodes": [{"id": "s", "type": "input_file", "params": {}, "script": "id"}], "edges": []},
    "an unregistered type": {"nodes": [{"id": "s", "type": "no_such_node", "params": {}}], "edges": []},
    "a node id that is no plain name": {"nodes": [{"id": "../s", "type": "input_file", "params": {}}], "edges": []},
}


@pytest.mark.parametrize("case", sorted(TRIGGER_WORKFLOWS_REFUSED))
def test_a_trigger_whose_workflow_is_not_in_the_editors_form_is_not_installed(
    registry: NodeRegistry, place: Place, case: str,
) -> None:
    context = _trigger_context(place, registry)

    with pytest.raises(ValueError, match="payload.workflow"):
        asyncio.run(_node(registry, "workflow_trigger")().run(
            trigger_type="schedule", cron_expression="0 2 * * *", payload={"workflow": TRIGGER_WORKFLOWS_REFUSED[case]},
            context=context,
        ))

    assert not (place.workspace / "workflow_triggers").exists() or not any(
        (place.workspace / "workflow_triggers").iterdir())


def test_a_run_that_installs_a_trigger_says_so_in_its_log(registry: NodeRegistry, place: Place) -> None:
    context = _trigger_context(place, registry)
    run = _node(registry, "workflow_trigger")().run

    asyncio.run(run(trigger_type="schedule", cron_expression="0 2 * * *",
                    payload={"workflow": _editor_workflow(), "sample": "S1"}, context=context))
    asyncio.run(run(trigger_type="schedule", cron_expression="0 3 * * *",
                    payload={"workflow": _editor_workflow()}, context=context))

    record = place.workspace / "workflow_triggers" / "schedule_trigger_1.json"
    assert json.loads(record.read_text(encoding="utf-8"))["payload"]["workflow"]["name"] == "nightly qc"
    lines = [message for level, message in context.logs if level == "warn"]
    assert len(lines) == 2
    assert lines[0].startswith("This run installed the schedule trigger 'schedule_trigger_1'")
    assert lines[1].startswith("This run replaced the schedule trigger 'schedule_trigger_1'")
    assert "'nightly qc'" in lines[0] and "Submit due triggers" in lines[0]
    stored = (context.node_dir / "stdout.log").read_text(encoding="utf-8").splitlines()
    assert stored == lines


def test_a_trigger_without_a_workflow_says_it_starts_none(registry: NodeRegistry, place: Place, tmp_path: Path) -> None:
    context = _trigger_context(place, registry, "watch_1")

    asyncio.run(_node(registry, "workflow_trigger")().run(
        trigger_type="file_watch", watch_path=str(place.data), payload={"project": "P1"}, context=context))

    assert [message for _level, message in context.logs if "file-watch trigger 'file_watch_watch_1'" in message]
    assert "holds no workflow to start" in context.logs[0][1]


def test_a_trigger_record_is_written_only_in_the_trigger_folder(registry: NodeRegistry, place: Place) -> None:
    context = _trigger_context(place, registry)
    context.node_id = "../../planted"

    with pytest.raises(ValueError, match="not a plain name"):
        asyncio.run(_node(registry, "workflow_trigger")().run(
            trigger_type="schedule", cron_expression="0 2 * * *", payload={}, context=context))

    assert list(place.root.rglob("*planted*")) == []


def test_a_trigger_run_without_a_context_writes_and_checks_nothing(registry: NodeRegistry, place: Place) -> None:
    info, triggered = asyncio.run(_node(registry, "workflow_trigger")().run(
        trigger_type="schedule", cron_expression="0 2 * * *", payload={"workflow": {"nodes": {}}}))

    assert triggered is True and "schedule_file" not in json.loads(info)
    assert not (place.workspace / "workflow_triggers").exists()


def test_a_trigger_cannot_be_checked_without_a_registry(registry: NodeRegistry, place: Place) -> None:
    context = _trigger_context(place, registry)
    context.registry = None

    with pytest.raises(ValueError, match="no node registry"):
        asyncio.run(_node(registry, "workflow_trigger")().run(
            trigger_type="schedule", cron_expression="0 2 * * *", payload={"workflow": _editor_workflow()},
            context=context))


# --- W7: cache stores of Memoize and Cache Control ------------------------------------------------


class _Planted:
    """A pickled value that makes a folder when it is read back: what a planted store could hold."""

    def __init__(self, marker: Path) -> None:
        self.marker = marker

    def __reduce__(self) -> tuple[Any, tuple[str]]:
        return (os.mkdir, (str(self.marker),))


CACHE_NAMES_REFUSED = ["/ABSOLUTE", "../outside", "a/b", ".hidden", "-x", "C:/cache", "two words"]
CACHE_NAMES_ACCEPTED = ["project_cache", "qc-v2", "lab.cache"]


@pytest.mark.parametrize("node_id", ["memoize", "cache_control"])
@pytest.mark.parametrize("cache_dir", CACHE_NAMES_REFUSED)
def test_a_cache_store_is_never_opened_in_a_folder_a_workflow_names(
    registry: NodeRegistry, place: Place, node_id: str, cache_dir: str,
) -> None:
    value = cache_dir.replace("/ABSOLUTE", place.home.as_posix())
    node_class = _node(registry, node_id)
    context = SimpleNamespace(workspace_dir=place.workspace, run_id="run1", node_id="n", log=lambda *_: None)
    before = place.outside_the_step()

    validation = node_class.VALIDATE_INPUTS({"input": 1, "cache_key": "k", "cache_dir": value})
    assert isinstance(validation, str) and "'cache_dir'" in validation
    with pytest.raises(ValueError, match="cache_dir"):
        asyncio.run(node_class().run(input=1, cache_key="k", cache_dir=value, context=context))
    assert place.outside_the_step() == before


@pytest.mark.parametrize("node_id", ["memoize", "cache_control"])
def test_a_planted_store_is_not_read(registry: NodeRegistry, place: Place, node_id: str) -> None:
    from diskcache import Cache

    marker = place.root / MARKER
    planted = place.home / "planted-cache"
    memoize = _node(registry, "memoize")()
    key = f"memoize_{memoize._compute_hash({'x': 1}, '', 'sha256')[:24]}"
    if node_id == "cache_control":
        key = _node(registry, "cache_control")()._cache_key({"x": 1}, "k", "run", "")
    store = Cache(str(planted / "metadata"))
    store.set(key, _Planted(marker))
    store.close()
    context = SimpleNamespace(workspace_dir=place.workspace, run_id="run1", node_id="n", log=lambda *_: None)

    with pytest.raises(ValueError, match="cache_dir"):
        asyncio.run(_node(registry, node_id)().run(input={"x": 1}, cache_key="k", cache_dir=str(planted),
                                                    context=context))
    assert not marker.exists()


@pytest.mark.parametrize("cache_dir", CACHE_NAMES_ACCEPTED)
def test_a_named_cache_lives_in_bionodulos_own_cache_folder(registry: NodeRegistry, place: Place, cache_dir: str) -> None:
    app_cache = place.root / "app-cache"
    executor = SimpleNamespace(cache=SimpleNamespace(cache_dir=app_cache))
    context = SimpleNamespace(workspace_dir=place.workspace, executor=executor, run_id="run1", node_id="n",
                              log=lambda *_: None)
    memoize = _node(registry, "memoize")()

    first = asyncio.run(memoize.run(input={"x": 1}, cache_dir=cache_dir, context=context))
    second = asyncio.run(memoize.run(input={"x": 1}, cache_dir=cache_dir, context=context))
    control = asyncio.run(_node(registry, "cache_control")().run(input={"x": 1}, cache_key="k", cache_dir=cache_dir,
                                                                 context=context))

    assert json.loads(first[2])["cache_dir"] == str(app_cache / "named" / cache_dir)
    assert json.loads(second[2])["status"] == "hit"
    # The default scope "run" keeps its entries in a folder of the run inside the named cache.
    run_folder = app_cache / "named" / cache_dir / "run" / "run1"
    assert json.loads(control["outputs"]["cache_info"])["cache_dir"] == str(run_folder)


def test_without_a_name_the_caches_keep_their_places(registry: NodeRegistry, place: Place) -> None:
    app_cache = place.root / "app-cache"
    context = SimpleNamespace(workspace_dir=place.workspace, executor=SimpleNamespace(cache=SimpleNamespace(
        cache_dir=app_cache)), run_id="run1", node_id="n", log=lambda *_: None)

    memo = asyncio.run(_node(registry, "memoize")().run(input=1, context=context))
    control = asyncio.run(_node(registry, "cache_control")().run(input=1, cache_key="k", cache_scope="run",
                                                                 context=context))

    assert json.loads(memo[2])["cache_dir"] == str(app_cache)
    assert json.loads(control["outputs"]["cache_info"])["cache_dir"] == str(app_cache / "control" / "run" / "run1")


# --- W8: Checkpoint snapshots -----------------------------------------------------------------------


def test_one_workflows_checkpoint_never_replaces_anothers(registry: NodeRegistry, place: Place) -> None:
    checkpoint = _node(registry, "checkpoint")()
    contexts = {}
    for run_id, data in (("run-a", {"workflow": "a"}), ("run-b", {"workflow": "b"})):
        node_dir = place.workspace / "runs" / run_id / "cp"
        node_dir.mkdir(parents=True)
        contexts[run_id] = SimpleNamespace(run_id=run_id, node_id="cp", node_type="checkpoint", node_dir=node_dir,
                                           workspace_dir=place.workspace, params={}, run_metadata={},
                                           emit=lambda *_: None, log=lambda *_: None)
        asyncio.run(checkpoint.run(input=data, checkpoint_name="after_qc", context=contexts[run_id]))

    entry_a = CheckpointManifest(place.workspace).latest_for_run("run-a")
    entry_b = CheckpointManifest(place.workspace).latest_for_run("run-b")
    assert entry_a is not None and entry_b is not None
    assert entry_a["checkpoint_path"] != entry_b["checkpoint_path"]
    assert Path(entry_a["checkpoint_path"]).is_relative_to(contexts["run-a"].node_dir)
    assert load_checkpoint_payload(entry_a)["data"] == {"workflow": "a"}
    assert load_checkpoint_payload(entry_b)["data"] == {"workflow": "b"}
    assert CheckpointManifest(place.workspace).resolve(checkpoint_name="after_qc")["run_id"] == "run-b"


def test_a_checkpoint_name_stays_one_file_name(registry: NodeRegistry, place: Place) -> None:
    node_dir = place.step.parent / "cp"
    node_dir.mkdir()
    context = SimpleNamespace(run_id="run1", node_id="cp", node_type="checkpoint", node_dir=node_dir,
                              workspace_dir=place.workspace, params={}, run_metadata={}, emit=lambda *_: None,
                              log=lambda *_: None)

    _data, path, _info = asyncio.run(_node(registry, "checkpoint")().run(
        input=1, checkpoint_name="../../../planted", compression=False, context=context))

    assert Path(path) == (node_dir / "checkpoints" / "planted.json").resolve()
    assert [found for found in place.root.rglob("planted*") if found.parent != Path(path).parent] == []


# --- W17: the input nodes' web fetch --------------------------------------------------------------


class _Proxy(http.server.BaseHTTPRequestHandler):
    """A forward proxy that answers for every host: it records what it was asked and serves stand-in files."""

    requested: list[str] = []

    def do_GET(self) -> None:  # noqa: N802 - the name http.server calls
        type(self).requested.append(self.path)
        if self.path.endswith("/redirect-private"):
            self.send_response(302)
            self.send_header("Location", "http://private.test/secret.txt")
            self.end_headers()
            return
        if self.path.endswith("/redirect-metadata"):
            self.send_response(302)
            self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
            self.end_headers()
            return
        if self.path.endswith("/redirect-public"):
            self.send_response(302)
            self.send_header("Location", "http://public.test/data/moved.fa")
            self.end_headers()
            return
        body = f">served {self.path}\nACGT\n".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:  # noqa: N802 - the name http.server calls
        type(self).requested.append(self.path)
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        if self.path.endswith("/redirect-private"):
            self.send_response(307)
            self.send_header("Location", "http://private.test/hook")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(204)
        self.end_headers()

    def log_message(self, *_args: Any) -> None:
        return None


ADDRESSES = {"public.test": "93.184.215.14", "private.test": "10.0.0.5", "metadata.test": "169.254.169.254"}


@pytest.fixture
def proxy(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Every fetch goes through a local proxy; the guard sees the test host names' made-up addresses."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Proxy)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Proxy.requested = []
    real = socket.getaddrinfo

    def getaddrinfo(host: str, port: Any, *args: Any, **kwargs: Any) -> Any:
        if host in ADDRESSES:
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ADDRESSES[host], port))]
        return real(host, port, *args, **kwargs)

    monkeypatch.setattr(netguard.socket, "getaddrinfo", getaddrinfo)
    for name in ("no_proxy", "NO_PROXY", "BIONODULO_ALLOW_PRIVATE_EGRESS"):
        monkeypatch.delenv(name, raising=False)
    address = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("http_proxy", address)
    monkeypatch.setenv("HTTP_PROXY", address)
    yield _Proxy
    server.shutdown()
    server.server_close()


INPUT_NODE_CASES = [
    ("input_file", "file"),
    ("input_fasta", "reference"),
    ("input_fastq", "reads"),
    ("input_gff", "annotation"),
    ("input_vcf", "vcf"),
    ("input_sample_sheet", "sample_sheet"),
    ("input_directory", "directory"),
    ("cwl_file_input", "file"),
]
URLS_REFUSED = {
    "a private address": "http://private.test/secret.txt",
    "a link-local metadata address": "http://metadata.test/latest/meta-data/",
    "the metadata address itself": "http://169.254.169.254/latest/meta-data/",
    "loopback": "http://127.0.0.1:9/secret.txt",
    "localhost": "http://localhost:9/secret.txt",
    "ftp to a private address": "ftp://private.test/secret.txt",
    "a redirect to a private address": "http://public.test/data/redirect-private",
    "a redirect to the metadata address": "http://public.test/data/redirect-metadata",
}


def _input_context(place: Place, node_id: str) -> SimpleNamespace:
    node_dir = place.step.parent / node_id
    node_dir.mkdir(parents=True, exist_ok=True)
    return SimpleNamespace(workspace_dir=place.workspace, node_dir=node_dir, node_id=node_id, run_id="run1")


@pytest.mark.parametrize(("node_id", "port"), INPUT_NODE_CASES)
@pytest.mark.parametrize("case", sorted(URLS_REFUSED))
def test_an_input_node_never_fetches_from_an_address_inside_the_network(
    registry: NodeRegistry, place: Place, proxy: Any, node_id: str, port: str, case: str,
) -> None:
    url = URLS_REFUSED[case]
    value: Any = [url] if node_id == "input_fastq" else url

    with pytest.raises(ValueError, match="Refusing"):
        asyncio.run(_node(registry, node_id)().run(**{port: value}, source="url", context=_input_context(place,
                                                                                                         node_id)))

    asked = [path for path in proxy.requested if urllib.parse.urlparse(path).hostname in (
        "private.test", "metadata.test", "169.254.169.254", "127.0.0.1", "localhost")]
    assert asked == []
    cached = place.workspace / ".bionodulo" / "url_cache"
    assert not cached.exists() or not [path for path in cached.rglob("*") if path.is_file()]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "file:/etc/passwd", "gopher://public.test/x"])
def test_an_input_node_fetches_no_other_scheme(registry: NodeRegistry, place: Place, url: str) -> None:
    with pytest.raises(ValueError):
        asyncio.run(_node(registry, "input_file")().run(file=url, source="url", context=_input_context(place, "f")))


def test_an_honest_address_is_fetched_and_a_redirect_to_a_public_one_followed(
    registry: NodeRegistry, place: Place, proxy: Any,
) -> None:
    direct = asyncio.run(_node(registry, "input_fasta")().run(
        reference="http://public.test/data/ref.fa", source="url", context=_input_context(place, "ref")))
    moved = asyncio.run(_node(registry, "input_file")().run(
        file="http://public.test/data/redirect-public", context=_input_context(place, "moved")))

    assert Path(direct["outputs"]["reference"]).read_text(encoding="utf-8").startswith(
        ">served http://public.test/data/ref.fa")
    assert Path(moved["outputs"]["file"]).read_text(encoding="utf-8").startswith(
        ">served http://public.test/data/moved.fa")
    assert proxy.requested == ["http://public.test/data/ref.fa", "http://public.test/data/redirect-public",
                               "http://public.test/data/moved.fa"]


def test_a_lab_that_allows_private_addresses_can_fetch_from_its_server(
    registry: NodeRegistry, place: Place, proxy: Any, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BIONODULO_ALLOW_PRIVATE_EGRESS", "1")

    result = asyncio.run(_node(registry, "input_file")().run(
        file="http://private.test/lab/reads.txt", context=_input_context(place, "lab")))

    assert Path(result["outputs"]["file"]).read_text(encoding="utf-8").startswith(">served")
    with pytest.raises(ValueError, match="Refusing"):
        asyncio.run(_node(registry, "input_file")().run(
            file="http://169.254.169.254/latest/meta-data/", context=_input_context(place, "meta")))


def _cache_entry(place: Place, url: str) -> Path:
    return place.workspace / ".bionodulo" / "url_cache" / input_adapter._url_cache_key(url)


def test_a_file_in_the_download_cache_that_this_downloader_did_not_write_is_not_used(
    registry: NodeRegistry, place: Place, proxy: Any,
) -> None:
    url = "http://public.test/data/ref.fa"
    planted = _cache_entry(place, url) / "ref.fa"
    planted.parent.mkdir(parents=True)
    planted.write_text(">planted\nNNNN\n", encoding="utf-8")

    result = asyncio.run(_node(registry, "input_fasta")().run(reference=url, context=_input_context(place, "ref")))

    assert Path(result["outputs"]["reference"]).read_text(encoding="utf-8").startswith(">served")
    assert proxy.requested == [url]


def test_a_cached_file_changed_after_it_was_recorded_is_fetched_again(
    registry: NodeRegistry, place: Place, proxy: Any,
) -> None:
    url = "http://public.test/data/ref.fa"
    run = _node(registry, "input_fasta")().run
    asyncio.run(run(reference=url, context=_input_context(place, "first")))
    asyncio.run(run(reference=url, context=_input_context(place, "second")))
    assert proxy.requested == [url]

    (_cache_entry(place, url) / "ref.fa").write_text(">replaced\nNNNN\n", encoding="utf-8")
    third = asyncio.run(run(reference=url, context=_input_context(place, "third")))

    assert Path(third["outputs"]["reference"]).read_text(encoding="utf-8").startswith(">served")
    assert proxy.requested == [url, url]


def test_a_forged_record_does_not_make_a_planted_file_usable(registry: NodeRegistry, place: Place, proxy: Any) -> None:
    url = "http://public.test/data/ref.fa"
    planted = _cache_entry(place, url) / "ref.fa"
    planted.parent.mkdir(parents=True)
    planted.write_text(">planted\nNNNN\n", encoding="utf-8")
    (planted.parent / ".ref.fa.bionodulo-download.json").write_text(
        json.dumps({"source": url, "name": "ref.fa", "digest": "file:" + "0" * 64}), encoding="utf-8")

    result = asyncio.run(_node(registry, "input_fasta")().run(reference=url, context=_input_context(place, "ref")))

    assert Path(result["outputs"]["reference"]).read_text(encoding="utf-8").startswith(">served")


def test_a_folder_wrapping_a_downloaded_file_holds_that_file_only(registry: NodeRegistry, place: Place,
                                                                  proxy: Any) -> None:
    url = "http://public.test/data/reads.pod5"
    wrapper = _cache_entry(place, url) / "reads.pod5.asdir"
    wrapper.mkdir(parents=True)
    (wrapper / "planted.py").write_text("print('planted')", encoding="utf-8")

    result = asyncio.run(_node(registry, "input_directory")().run(directory=url, source="url",
                                                                   context=_input_context(place, "pod5")))

    assert sorted(path.name for path in Path(result["outputs"]["directory"]).iterdir()) == ["reads.pod5"]


def test_example_data_holds_only_what_the_manifest_names(place: Place, monkeypatch: pytest.MonkeyPatch) -> None:
    import bionodulo.manager.example_data as example_data

    entries = [SimpleNamespace(category="demo", filename="a.txt", url=None, generator=lambda dest: dest.write_text(
        "generated", encoding="utf-8"))]
    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", entries)
    context = SimpleNamespace(workspace_dir=place.workspace)
    first = input_adapter._resolve_example_data_fallback("examples/data/demo", context)
    assert first is not None
    (first / "planted.py").write_text("print('planted')", encoding="utf-8")
    (first / "a.txt").write_text("swapped", encoding="utf-8")

    again = input_adapter._resolve_example_data_fallback("examples/data/demo", context)

    assert again == first
    assert sorted(path.name for path in again.iterdir()) == ["a.txt"]
    assert (again / "a.txt").read_text(encoding="utf-8") == "generated"


def _demo_manifest(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """A two-file example-data category ``demo`` (one file in a sub-folder); returns what each generation made."""
    import bionodulo.manager.example_data as example_data

    made: list[str] = []

    def generator(name: str) -> Any:
        def generate(dest: Path) -> None:
            made.append(name)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(f"generated {name}", encoding="utf-8")
        return generate

    monkeypatch.setattr(example_data, "EXAMPLE_DATA_MANIFEST", [
        SimpleNamespace(category="demo", filename=name, url=None, generator=generator(name))
        for name in ("a.txt", "pod5/b.pod5")
    ])
    return made


def test_a_folder_of_example_data_copied_into_a_step_holds_no_download_record(
    registry: NodeRegistry, place: Place, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _demo_manifest(monkeypatch)
    run = _node(registry, "input_directory")().run

    whole = asyncio.run(run(directory="examples/data/demo", context=_input_context(place, "whole")))
    part = asyncio.run(run(directory="examples/data/demo/pod5", context=_input_context(place, "part")))

    copied = Path(whole["outputs"]["directory"])
    assert sorted(path.relative_to(copied).as_posix() for path in copied.rglob("*")) == [
        "a.txt", "pod5", "pod5/b.pod5"]
    assert sorted(path.name for path in Path(part["outputs"]["directory"]).rglob("*")) == ["b.pod5"]
    records = place.workspace / ".bionodulo" / "url_cache" / "examples_data" / ".records" / "demo"
    assert sorted(path.relative_to(records).as_posix() for path in records.rglob("*.json")) == [
        ".a.txt.bionodulo-download.json", "pod5/.b.pod5.bionodulo-download.json"]


def test_example_data_recorded_next_to_its_file_is_still_used_and_its_record_moved_out(
    place: Place, monkeypatch: pytest.MonkeyPatch,
) -> None:
    made = _demo_manifest(monkeypatch)
    context = SimpleNamespace(workspace_dir=place.workspace)
    folder = input_adapter._resolve_example_data_fallback("examples/data/demo", context)
    assert folder is not None and made == ["a.txt", "pod5/b.pod5"]
    # The layout of the previous version: each record beside its file.
    records = folder.parent / ".records" / "demo"
    for name in ("a.txt", "pod5/b.pod5"):
        moved = input_adapter._record_path(records / name)
        moved.replace(input_adapter._record_path(folder / name))
    shutil.rmtree(records)

    again = input_adapter._resolve_example_data_fallback("examples/data/demo", context)

    assert again == folder
    assert made == ["a.txt", "pod5/b.pod5"]
    assert sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*")) == ["a.txt", "pod5", "pod5/b.pod5"]
    assert input_adapter._record_path(records / "a.txt").is_file()
    assert input_adapter._record_path(records / "pod5" / "b.pod5").is_file()


def test_example_data_changed_after_it_was_recorded_is_made_again(place: Place,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    made = _demo_manifest(monkeypatch)
    context = SimpleNamespace(workspace_dir=place.workspace)
    folder = input_adapter._resolve_example_data_fallback("examples/data/demo", context)
    assert folder is not None
    (folder / "a.txt").write_text("swapped", encoding="utf-8")

    input_adapter._resolve_example_data_fallback("examples/data/demo", context)

    assert made == ["a.txt", "pod5/b.pod5", "a.txt"]
    assert (folder / "a.txt").read_text(encoding="utf-8") == "generated a.txt"


def test_the_run_plumbing_output_dir_never_moves_an_input_node(place: Place) -> None:
    source = Path(place.data_file("reads.txt", "staged reads"))
    workflow = {"nodes": [{"id": "stage", "type": "input_file", "position": [0, 0],
                           "params": {"file": source.as_posix(), "output_dir": place.home.as_posix()}}], "edges": []}
    executor = WorkflowExecutor(workspace_dir=place.workspace, cache_dir=place.root / "cache",
                                registry=NodeRegistry.create_isolated())
    before = {key: value for key, value in place.outside_the_step().items() if key.startswith("home")}

    result = asyncio.run(executor.execute("plumbing", workflow, force=True))

    assert result["status"] == "completed"
    staged = Path(result["outputs"]["stage"]["file"])
    assert staged.is_relative_to((place.workspace / "runs" / "plumbing").resolve())
    assert {key: value for key, value in place.outside_the_step().items() if key.startswith("home")} == before


def test_no_command_node_runs_when_a_name_is_refused(registry: NodeRegistry, place: Place) -> None:
    started: list[Any] = []

    async def run_command(command: Any, **_kwargs: Any) -> dict[str, Any]:
        started.append(command)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    context = SimpleNamespace(node_dir=place.step, run_command=run_command)
    node = _node(registry, "seqkit_rename")()
    assert isinstance(node, CommandNode)

    with pytest.raises(ValueError, match="out_dir"):
        asyncio.run(node.run(sequence=place.data_file("reads.fa"), out_dir=place.home.as_posix(), context=context))
    assert started == []


# --- Outbound addresses: Notification and Workflow Trigger ----------------------------------------


WEBHOOKS_REFUSED = {
    "a private address": "http://private.test/hook",
    "a link-local metadata address": "http://metadata.test/latest/meta-data/",
    "the metadata address itself": "http://169.254.169.254/latest/meta-data/",
    "loopback": "http://127.0.0.1:9/hook",
    "localhost": "http://localhost:9/hook",
    "another scheme": "file:///etc/passwd",
}
INSIDE_THE_NETWORK = ("private.test", "metadata.test", "169.254.169.254", "127.0.0.1", "localhost")


def _post(node_id: str, url: str, channel: str = "webhook", **extra: Any) -> tuple[bool, dict[str, Any]]:
    """Run the node that posts to *url*; whether it delivered, and what it says about the delivery."""
    node = NodeRegistry.create_isolated().get(node_id)
    assert node is not None
    if node_id == "notification":
        success, info = asyncio.run(node().run(trigger="always", channel=channel, webhook_url=url, **extra))
    else:
        info, success = asyncio.run(node().run(trigger_type="webhook", webhook_url=url, payload="{}", **extra))
    return success, json.loads(info)


def _asked_inside_the_network(requested: list[str]) -> list[str]:
    return [path for path in requested if urllib.parse.urlparse(path).hostname in INSIDE_THE_NETWORK]


@pytest.mark.parametrize(("node_id", "channel"), [
    ("notification", "webhook"), ("notification", "slack"), ("notification", "discord"), ("workflow_trigger", ""),
])
@pytest.mark.parametrize("case", sorted(WEBHOOKS_REFUSED))
def test_a_webhook_inside_the_network_is_refused_before_any_request(
    proxy: Any, node_id: str, channel: str, case: str,
) -> None:
    success, info = _post(node_id, WEBHOOKS_REFUSED[case], channel)

    assert success is False
    assert info["status"] == "failed" and "Refusing" in info["error"]
    assert proxy.requested == []


@pytest.mark.parametrize("node_id", ["notification", "workflow_trigger"])
def test_a_webhook_that_redirects_inside_the_network_is_not_followed(proxy: Any, node_id: str) -> None:
    success, info = _post(node_id, "http://public.test/hook/redirect-private")

    assert success is False
    assert info["status"] == "failed" and info["http_status"] == 307
    assert proxy.requested == ["http://public.test/hook/redirect-private"]


@pytest.mark.parametrize("node_id", ["notification", "workflow_trigger"])
def test_an_honest_webhook_is_delivered(proxy: Any, node_id: str) -> None:
    success, info = _post(node_id, "http://public.test/hooks/run")

    assert success is True and info["http_status"] == 204
    assert proxy.requested == ["http://public.test/hooks/run"]


@pytest.mark.parametrize("node_id", ["notification", "workflow_trigger"])
def test_a_lab_that_allows_private_addresses_can_post_to_its_own_server(
    proxy: Any, monkeypatch: pytest.MonkeyPatch, node_id: str,
) -> None:
    monkeypatch.setenv("BIONODULO_ALLOW_PRIVATE_EGRESS", "1")

    lab = _post(node_id, "http://private.test/hook")
    metadata = _post(node_id, "http://169.254.169.254/latest/meta-data/")
    loopback = _post(node_id, "http://127.0.0.1:9/hook")

    assert lab[0] is True and proxy.requested == ["http://private.test/hook"]
    assert metadata[0] is False and "Refusing" in metadata[1]["error"]
    assert loopback[0] is False and "Refusing" in loopback[1]["error"]


def test_a_webhook_address_kept_as_a_secret_is_checked_too(proxy: Any) -> None:
    context = SimpleNamespace(resolve_secret=lambda key: "http://private.test/hook", run_id="run1", node_id="n")

    success, info = _post("notification", "", secret_key="team-hook", context=context)

    assert success is False and "Refusing" in info["error"]
    assert proxy.requested == []


@pytest.fixture
def mail(proxy: Any, monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Mail the Notification node would send, without a mail server; the proxy fixture supplies the addresses."""
    sent: list[dict[str, Any]] = []
    node = NodeRegistry.create_isolated().get("notification")

    async def send_email(self: Any, settings: dict[str, Any], payload: dict[str, Any], timeout: float) -> Any:
        sent.append(settings)
        return {"message_id": "m1", "recipients": settings["to_addresses"]}

    monkeypatch.setattr(node, "_send_email", send_email)
    for name in tuple(os.environ):
        if name.startswith("BIONODULO_SMTP_"):
            monkeypatch.delenv(name)
    return sent


def _mail(**settings: Any) -> tuple[bool, dict[str, Any]]:
    return _post("notification", "", channel="email", smtp_to="lab@public.test", smtp_from="bionodulo@public.test",
                 **settings)


@pytest.mark.parametrize("host", ["private.test", "metadata.test", "169.254.169.254", "127.0.0.1", "localhost"])
def test_a_mail_server_inside_the_network_named_by_the_workflow_is_refused(
    mail: list[dict[str, Any]], host: str,
) -> None:
    success, info = _mail(smtp_host=host, smtp_port=25)

    assert success is False and info["status"] == "failed" and "Refusing" in info["error"]
    assert mail == []


def test_a_public_mail_server_and_the_operators_own_relay_are_used(
    mail: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    public = _mail(smtp_host="public.test")
    monkeypatch.setenv("BIONODULO_SMTP_HOST", "127.0.0.1")
    relay = _mail()

    assert public[0] is True and relay[0] is True
    assert [settings["host"] for settings in mail] == ["public.test", "127.0.0.1"]


def test_a_lab_that_allows_private_addresses_can_mail_through_its_own_server(
    mail: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BIONODULO_ALLOW_PRIVATE_EGRESS", "1")

    assert _mail(smtp_host="private.test")[0] is True
    assert _mail(smtp_host="169.254.169.254")[0] is False
    assert [settings["host"] for settings in mail] == ["private.test"]
