"""What a step type says about its run, held against what its run does."""

from __future__ import annotations

import asyncio
import copy
import gzip
import http.server
import json
import os
import shlex
import shutil
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.converter.real_command import FOLDER_TESTS
from bionodulo.execution.engine.inputs import file_parameter_names
from bionodulo.execution.engine.node_runner import normalize_result
from bionodulo.nodes.command_node import CommandNode, runs_as_its_command
from bionodulo.nodes.in_shell import left_out_in_a_shell, not_packed, packed_with_gzip, watched_by, whole, whole_in_folder
from bionodulo.nodes.planned_outputs import outputs_known_before, shell_step_of
from tests.support.builtin_registry import shared_builtin_registry

pytest.register_assert_rewrite("tests.converter.pipeline_runs")

from tests.converter.pipeline_runs import compare, in_shell  # noqa: E402
from tests.converter.test_run_step import _node, _workflow  # noqa: E402

TYPES = dict(sorted(shared_builtin_registry().all().items()))


# -- a run that is only its command ------------------------------------------


def _settings(node_class: Any) -> dict[str, Any]:
    """Something for each input: the default, a file, or a word."""
    files, given = file_parameter_names(node_class), {}
    for section, specs in node_class.INPUT_TYPES().items():
        for name, spec in specs.items():
            kind, options = spec[0], spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
            if section == "hidden" or (section == "optional" and name in files):
                continue
            if name in files:
                given[name] = [f"data/{name}1.bam", f"data/{name}2.bam"] if "LIST" in str(kind) else f"data/{name}.bam"
            elif options.get("default") is not None:
                given[name] = options["default"]
            elif section == "required":
                given[name] = {"INT": 3, "FLOAT": 0.5, "BOOLEAN": True}.get(str(kind), "word")
    return given


WRAPPED = [name for name, found in TYPES.items() if runs_as_its_command(found) and found.run is not CommandNode.run]
# Their plan asks for more than one setting of each kind: the comparison with real runs covers them.
NOT_PLANNED_BY_DEFAULT = {"drep_compare", "drep_dereplicate", "trim_galore"}


def test_most_steps_with_a_run_of_their_own_say_that_it_is_only_their_command() -> None:
    assert len(WRAPPED) > 100


@pytest.mark.parametrize("name", WRAPPED)
def test_such_a_run_starts_the_command_once_and_changes_nothing(
    name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    node_class, started = TYPES[name], []
    given = _settings(node_class)

    async def run(self: Any, **kwargs: Any) -> tuple[str, ...]:
        started.append({key: value for key, value in kwargs.items() if key not in ("context", "output_dir")})
        planned = [Path(path) for path in node_class.PLAN_OUTPUTS(copy.deepcopy(given), tmp_path)]
        for path in planned:
            if not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("made")
        return tuple(map(str, planned))

    monkeypatch.setattr(CommandNode, "run", run)
    context = SimpleNamespace(node_dir=str(tmp_path), log=lambda *_said: None, register_preview=lambda *_shown, **_as: None)
    try:
        planned = node_class.PLAN_OUTPUTS(copy.deepcopy(given), tmp_path)
    except (TypeError, ValueError):
        assert name in NOT_PLANNED_BY_DEFAULT
        return
    result = asyncio.run(node_class().run(context=context, output_dir=str(tmp_path), **copy.deepcopy(given)))
    # What is not a setting of the step makes no difference to its command.
    assert [{key: value for key, value in one.items() if key in given} for one in started] == [given]
    known = outputs_known_before(node_class, copy.deepcopy(given), planned, tmp_path)
    assert normalize_result(result, node_class)["outputs"] == known


# -- the files in a folder that a step makes ----------------------------------

WITH_FILES = [
    name for name, found in TYPES.items()
    if next(owner for owner in found.__mro__ if "FILES_IN_OUTPUTS" in vars(owner)).__name__ != "BaseNode"
]


@pytest.mark.parametrize("name", WITH_FILES)
def test_a_step_refuses_a_folder_without_one_of_the_files_it_names(name: str, tmp_path: Path) -> None:
    node_class = TYPES[name]
    given = _settings(node_class)
    (forms,) = node_class.FILES_IN_OUTPUTS(given).values()
    for number, form in enumerate(forms):
        (folder,) = node_class.PLAN_OUTPUTS(given, tmp_path / str(number))
        folder.mkdir(parents=True, exist_ok=True)
        for file in form:
            (folder / file).write_text("x")
        node_class.VERIFY_OUTPUTS(given, [folder])
        for file in form:
            (folder / file).unlink()
            with pytest.raises((RuntimeError, FileNotFoundError)):
                node_class.VERIFY_OUTPUTS(given, [folder])
            (folder / file).write_text("x")


# -- a check that is left out --------------------------------------------------


def test_a_check_is_left_out_only_where_a_command_is_written_down() -> None:
    @left_out_in_a_shell(True)
    def check(look: Any) -> str:
        if look is not None:
            look.reads()
        return "asked"

    class Look:
        lenient = 0

        def reads(self) -> None:
            from bionodulo.nodes.in_shell import ReadsAFile

            assert self.lenient == 1
            raise ReadsAFile

    look = Look()
    assert check(None) == "asked"
    with watched_by(look):
        assert check(look) is True
    assert look.lenient == 0


# -- packed files ---------------------------------------------------------------


PACKED = gzip.compress(b"some text\n" * 400, mtime=0)
FILES = {
    "plain.txt": b"text\n", "empty.gz": b"", "whole.gz": PACKED, "cut.gz": PACKED[:-9], "short.gz": PACKED[:1],
    "two.gz": PACKED + PACKED, "zeros.gz": PACKED + b"\0" * 64, "behind.gz": PACKED + b"more", "named.txt": PACKED,
    "b.bz2": b"BZh91AY&SYxx", "x.xz": b"\xfd7zXZ\x00xx", "z.zst": b"\x28\xb5\x2f\xfdxx", "only.gz": b"text\n",
}


def _passes(line: str, folder: Path) -> bool:
    done = in_shell(line, folder)
    assert done.returncode == 0 or done.stderr, line
    return done.returncode == 0


def test_a_shell_tells_a_packed_file_that_breaks_off(tmp_path: Path) -> None:
    for name, data in FILES.items():
        (tmp_path / name).write_bytes(data)

    def passing(line: Any) -> set[str]:
        return {name for name in FILES if _passes(line([name]), tmp_path)}

    fine = {"plain.txt", "empty.gz", "only.gz"}
    # A single first byte of gzip is one the shell takes for text; the program behind refuses it.
    assert passing(whole) == fine | {"whole.gz", "two.gz", "zeros.gz", "behind.gz", "named.txt", "short.gz"}
    assert passing(lambda paths: whole(paths, nothing_behind=True)) == passing(whole) - {"behind.gz"}
    assert passing(not_packed) == fine | {"short.gz"}
    assert passing(packed_with_gzip) == {"whole.gz", "two.gz", "zeros.gz", "behind.gz", "named.txt", "cut.gz"}


def test_a_shell_finds_the_broken_file_in_a_folder(tmp_path: Path) -> None:
    folder = tmp_path / "a folder" / "deeper"
    folder.mkdir(parents=True)
    for name in ("plain.txt", "empty.gz", "whole.gz", "behind.gz", "only.gz"):
        (folder / name).write_bytes(FILES[name])
    assert _passes(whole_in_folder("a folder"), tmp_path)
    (folder / "it's.FQ.GZ").write_bytes(FILES["cut.gz"])
    done = in_shell(whole_in_folder("a folder"), tmp_path)
    assert done.returncode != 0 and "it's.FQ.GZ breaks off" in done.stderr


@pytest.mark.parametrize(("name", "answers"), [
    ("plain", (0, 0)), ("with a blank", (0, 1)), ("a'quote", (1, 1)), ("$HOME", (1, 1)), ("Zählung", (0, 1)),
])
def test_a_folder_whose_name_would_be_read_as_code_is_refused(name: str, answers: tuple[int, int], tmp_path: Path) -> None:
    (tmp_path / name).mkdir()
    assert tuple(in_shell(f"here=$PWD && {test}", tmp_path / name).returncode for test in FOLDER_TESTS.values()) == answers


# -- the checks a person asks for ------------------------------------------------

TABLES = {
    "good.fasta": ">a\nACGT\n>b\nAC\nGT\n", "windows.fasta": "\ufeff>a\r\nACGT\r\n", "no header.fasta": "ACGT\n>a\nACGT\n",
    "no sequence.fasta": ">a\n>b\nACGT\n", "ends.fasta": ">a\nACGT\n>b\n", "note.fasta": ";note\n>a\nACGT\n", "none.fasta": "",
    "blank.fasta": "\n\n", "good.fastq": "@a\nACGT\n+\n!!!!\n@b\nAC\n+b\n!!\n", "windows.fastq": "@a\r\nAC\r\n+\r\n!!\r\n",
    "short.fastq": "@a\nACGT\n+\n!!!\n", "cut.fastq": "@a\nACGT\n+\n", "no sign.fastq": "a\nACGT\n+\n!!!!\n",
    "empty read.fastq": "@a\n\n+\n\n", "none.fastq": "", "a blank line.fastq": "@a\nAC\n+\n!!\n\n", "no end.fastq": "@a\nAC\n+\n!!",
    "two.tsv": "h\tx\n1\t2\n", "head.tsv": "h\tx\n", "none.tsv": "", "two.csv": "h,x\n1,2\n3,4\n", "text.txt": "a\nb\n",
}
RULES: list[dict[str, Any]] = [
    {"expected_format": "auto"}, {"expected_format": "auto", "min_size_bytes": 1}, {"expected_format": "auto", "min_records": 1},
    {"expected_format": "auto", "min_records": 2, "min_size_bytes": 1}, {"expected_format": "text", "min_records": 2},
    {"expected_format": "auto", "min_size_bytes": 9, "max_size_bytes": 20}, {"expected_format": "fasta"},
    {"expected_format": "auto", "min_size_bytes": 10**9, "fail_on_error": False}, {"expected_format": "directory"},
]


def _checked(rule: dict[str, Any], value: Any, folder: Path) -> bool:
    values = {**rule, "input": value}
    try:
        asyncio.run(TYPES["data_validator"]().run(context=None, **values))
    except RuntimeError:
        return False
    return True


def test_a_check_of_a_file_says_the_same_in_a_shell(tmp_path: Path) -> None:
    for name, text in TABLES.items():
        (tmp_path / name).write_bytes(text.encode())
        (tmp_path / f"{name}.gz").write_bytes(gzip.compress(text.encode(), mtime=0))
    lines, expected = [], {}
    for name in [*TABLES, *(f"{name}.gz" for name in TABLES), "missing.fasta", "missing.txt"]:
        for number, rule in enumerate(RULES):
            checks = TYPES["data_validator"].CHECKS_IN_A_SHELL(rule, name)
            expected[f"{name} {number}"] = _checked(rule, str(tmp_path / name), tmp_path)
            lines.append(f"if {' && '.join(checks) or ':'}; then echo {shlex.quote(f'{name} {number}')}; fi")
    script = tmp_path / "checks.sh"
    script.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    passed = in_shell("sh checks.sh", tmp_path).stdout.splitlines()
    assert passed == [name for name, answer in expected.items() if answer]


def test_a_check_of_a_folder_or_of_several_files_says_the_same_in_a_shell(tmp_path: Path) -> None:
    check = TYPES["data_validator"].CHECKS_IN_A_SHELL
    (tmp_path / "filled" / "deeper").mkdir(parents=True)
    (tmp_path / "filled" / "deeper" / "a").write_text("x")
    (tmp_path / "bare").mkdir()
    (tmp_path / "bare" / "nothing").write_text("")
    (tmp_path / "good.fasta").write_text(TABLES["good.fasta"])
    (tmp_path / "bad.fasta").write_text("ACGT\n")
    for rule in ({"expected_format": "directory"}, {"expected_format": "directory", "min_size_bytes": 1}):
        for name in ("filled", "bare", "missing", "good.fasta"):
            assert _passes(" && ".join(check(rule, name)), tmp_path) == _checked(rule, str(tmp_path / name), tmp_path), (rule, name)
    for names in (["good.fasta", "good.fasta"], ["good.fasta", "bad.fasta"]):
        rule = {"expected_format": "fasta", "min_records": 1}
        assert _passes(" && ".join(check(rule, names)), tmp_path) == _checked(rule, [str(tmp_path / name) for name in names], tmp_path)
    for rule, value in (
        ({"required_fields": "a"}, "a.csv"), ({"checksum_expected": "ab"}, "a.csv"), ({"min_records": 1}, "a.json"),
        ({"min_records": 2}, ["a.csv", "b.csv"]), ({}, 3), ({}, []), ({"expected_format": "directory", "min_size_bytes": 2}, "a"),
    ):
        assert check(rule, value) is None


# -- steps without a tool ----------------------------------------------------------


def _both_ways(name: str, inputs: dict[str, Any], folder: Path) -> tuple[Any, Any]:
    """The outputs and files of a run, and those the class says of it in a shell; None where it fails."""
    node_class = TYPES[name]
    found = []
    for way in ("run", "shell"):
        step_dir = folder / way / "step"
        step_dir.mkdir(parents=True)
        values = copy.deepcopy(inputs)
        outputs: Any = None
        if way == "run":
            context = SimpleNamespace(
                node_dir=str(step_dir), workspace_dir=str(folder / "run"), node_id="s", run_id="r", emit=lambda *_told: None,
                log=lambda *_said: None, register_preview=lambda *_shown, **_as: None, run_metadata={},
            )
            try:
                outputs = normalize_result(asyncio.run(node_class().run(context=context, **values)), node_class)["outputs"]
            except (OSError, RuntimeError, ValueError):
                pass
        else:
            step = shell_step_of(node_class, values, step_dir)
            assert step is not None
            done = in_shell(" && ".join(step.commands) or ":", folder)
            if done.returncode == 0:
                outputs = outputs_known_before(node_class, values, [], step_dir)
        files = {
            path.relative_to(step_dir).as_posix(): path.read_bytes() for path in sorted(step_dir.rglob("*")) if path.is_file()
        }
        plain = json.loads(json.dumps(outputs, default=str).replace(json.dumps(str(folder / way))[1:-1], "<folder>"))
        plain = json.loads(json.dumps(plain).replace("\\\\", "/")) if os.name == "nt" else plain
        found.append(None if outputs is None else (plain, files))
    return found[0], found[1]


@pytest.fixture
def brought(tmp_path: Path) -> Path:
    place = tmp_path / "what a person has"
    (place / "a folder" / "deeper").mkdir(parents=True)
    for name, data in FILES.items():
        (place / name).write_bytes(data)
    (place / "a folder" / "deeper" / "whole.gz").write_bytes(PACKED)
    (place / "a folder" / "it's.txt").write_bytes(b"x")
    return place


@pytest.mark.parametrize(("name", "inputs", "ends_well"), [
    ("input_file", {"file": "{}/plain.txt"}, True), ("input_file", {"file": "{}/whole.gz", "source": "local"}, True),
    ("input_file", {"file": "{}/cut.gz"}, False), ("input_file", {"file": "{}/a folder"}, False),
    ("input_file", {"file": "{}/missing"}, False), ("input_fasta", {"reference": "{}/whole.gz"}, True),
    ("input_fastq", {"reads": ["{}/whole.gz", "{}/two.gz"]}, True), ("input_fastq", {"reads": ["{}/whole.gz", "{}/cut.gz"]}, False),
    ("input_fastq", {"reads": ["{}/plain.txt"]}, True), ("input_vcf", {"vcf": "{}/plain.txt"}, True),
    ("input_directory", {"directory": "{}/a folder"}, True), ("input_directory", {"directory": "{}"}, False),
    ("input_directory", {"directory": "{}/plain.txt"}, False),
    ("gate", {"value": "{}/plain.txt", "condition_mode": "file_exists", "on_fail": "halt"}, True),
    ("gate", {"value": ["{}/plain.txt"], "condition_mode": "is_not_empty", "on_fail": "halt"}, True),
    ("gate", {"value": 3, "condition_mode": "numeric_greater", "compare_to": "2", "on_fail": "halt"}, True),
    ("gate", {"value": True, "condition_mode": "boolean_is_true", "on_fail": "halt"}, True),
    ("merge", {"num_inputs": 3, "input_0": "{}/a", "input_1": ["{}/b", "c"], "input_2": None}, True),
    ("merge", {"num_inputs": 2, "input_0": 1, "input_1": 2, "strategy": "first_valid", "wait_mode": "any"}, True),
    ("merge", {"num_inputs": 2, "input_0": [1, 2], "input_1": [3], "strategy": "interleave"}, True),
    ("string_primitive", {"value": "./a\n$b"}, True), ("integer_primitive", {"value": 7}, True),
    ("float_primitive", {"value": "0.5"}, True), ("boolean_primitive", {"value": "no"}, True),
    ("math", {"operation": "divide", "a": 1, "b": 4}, True), ("seed", {"mode": "fixed", "seed": 5, "increment": 2}, True),
    ("constants", {"constant": "KB"}, True), ("compare", {"operation": "<", "a": 1, "b": 2}, True),
    ("range_list", {"start": 1, "stop": 9, "step": 3}, True),
])
def test_a_step_in_a_shell_does_what_its_run_does(
    name: str, inputs: dict[str, Any], ends_well: bool, tmp_path: Path, brought: Path,
) -> None:
    given = json.loads(json.dumps(inputs).replace("{}", brought.as_posix()))
    run, shell = _both_ways(name, given, tmp_path)
    assert run == shell and (run is not None) is ends_well


@pytest.mark.parametrize(("name", "inputs"), [
    ("gate", {"value": "a", "condition_mode": "string_contains", "compare_to": "a", "on_fail": "halt"}),
    ("gate", {"value": "", "condition_mode": "is_not_empty", "on_fail": "halt"}), ("gate", {"value": "a", "condition_mode": "always_pass"}),
    ("merge", {"num_inputs": 1, "input_0": [1], "strategy": "zip"}), ("seed", {"mode": "random"}), ("integer_primitive", {"value": "x"}),
    ("data_validator", {"input": "a", "fail_on_error": False}),
])
def test_what_only_the_run_can_tell_is_not_said_before(name: str, inputs: dict[str, Any], tmp_path: Path) -> None:
    try:
        assert outputs_known_before(TYPES[name], inputs, [], tmp_path) is None
    except ValueError:
        pass


@pytest.fixture
def address(brought: Path) -> Iterator[str]:
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *_said: Any) -> None:
            return None

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *args: Quiet(*args, directory=str(brought)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.mark.skipif(shutil.which("curl") is None, reason="needs curl")
@pytest.mark.parametrize(("name", "inputs", "ends_well"), [
    ("input_file", {"file": "{}/whole.gz?a=[1]&b"}, True), ("input_file", {"file": "{}/cut.gz"}, False),
    ("input_file", {"file": "{}/missing"}, False), ("input_fasta", {"reference": "{}/whole.gz"}, True),
    ("input_fasta", {"reference": "{}/cut.gz"}, False), ("input_fastq", {"reads": ["{}/whole.gz", "{}/two.gz"]}, True),
])
def test_a_download_in_a_shell_brings_what_the_run_brings(
    name: str, inputs: dict[str, Any], ends_well: bool, tmp_path: Path, address: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # No step fetches from this computer itself.
    adapter = next(owner for owner in TYPES[name].__mro__ if "_download_in_a_shell" in vars(owner)).__module__
    monkeypatch.setattr(sys.modules[adapter], "_check_address", lambda _url: None)
    assert shell_step_of(TYPES[name], json.loads(json.dumps(inputs).replace("{}", address)), tmp_path) is None
    monkeypatch.setattr(sys.modules[adapter], "reads_as_public", lambda _url: True)
    run, shell = _both_ways(name, json.loads(json.dumps(inputs).replace("{}", address)), tmp_path)
    assert run == shell and (run is not None) is ends_well
    assert shell_step_of(TYPES["input_directory"], {"directory": f"{address}/a.tar.gz"}, tmp_path) is None


@pytest.mark.parametrize("host", [
    "127.0.0.1:8000", "127.1", "2130706433", "0x7f.1", "[::1]", "10.0.0.5", "169.254.169.254", "100.100.100.200", "localhost",
    "LOCALHOST.", "x.localhost", "printer.local", "metadata.google.internal", "intranet", "%6c%6fcalhost", "me@127.0.0.1",
    "example.org\\@127.0.0.1", "１２７.0.0.1",
])
def test_an_address_that_a_run_refuses_or_reads_otherwise_is_not_fetched_in_a_shell(host: str, tmp_path: Path) -> None:
    for name, port in (("input_file", "file"), ("input_vcf", "vcf"), ("input_fasta", "reference")):
        assert shell_step_of(TYPES[name], {port: f"http://{host}/a.txt"}, tmp_path) is None


@pytest.mark.parametrize("host", ["example.org", "ftp.sra.ebi.ac.uk:443", "a_b.s3.amazonaws.com", "8.8.8.8", "localhost.example.org"])
def test_an_address_of_the_internet_is_fetched_in_a_shell(host: str, tmp_path: Path) -> None:
    step = shell_step_of(TYPES["input_file"], {"file": f"https://{host}/a.txt"}, tmp_path)
    assert step is not None and f"https://{host}/a.txt" in step.commands[0]


# -- a whole workflow without BioNodulo ----------------------------------------------


def test_a_workflow_without_python_steps_runs_without_bionodulo(tmp_path: Path) -> None:
    workflow = _workflow(
        [
            _node("reads", "input_file", file="data/a.txt"), _node("both", "input_fastq", reads=["in/b.txt", "data/a.txt"]),
            _node("all", "input_directory", directory="in"),
            _node("gate", "gate", condition_mode="file_exists", on_fail="halt"),
            _node("filled", "gate", condition_mode="is_not_empty", on_fail="halt"),
            _node("word", "string_primitive", value="it's a 'word' \"$x\" ./y"),
            _node("staged", "xp_staged", ui={"validation": {"outputs": {"copy": {"min_size_bytes": 1, "min_records": 1}}}}),
            _node("full", "xp_full"), _node("made", "xp_make"), _node("list", "merge", num_inputs=3),
            _node("join", "xp_join"), _node("again", "retry"), _node("told", "xp_told"),
        ],
        "reads.file > gate.value", "gate.output > filled.value", "filled.output > staged.file", "word.value > staged.word",
        "staged.copy > full.file", "word.value > made.text", "both.read2 > list.input_0", "full.out > list.input_1",
        "made.made > list.input_2", "list.merged > join.files", "join.joined > again.input", "again.passthrough > told.value",
        "all.directory > full.folder",
    )
    pipeline = compare(workflow, {"data/a.txt": "first\n", "in/b.txt": "second\nthird\n"}, tmp_path)
    assert {step.node_id for step in pipeline.steps if step.needs_bionodulo} == {"again", "told"}
