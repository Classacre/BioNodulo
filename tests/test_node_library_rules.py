"""Rules that every node of the library keeps, asked of all of them with made-up inputs. No tool is started.

1. Every node starts: with its required inputs given, and nothing else set,
   its own check passes and its command can be made.
2. No command holds an argument without a value (an empty text, None, nan, []
   or {}), or a shell variable that stands in quotes and so reaches the tool
   as text. This is asked of every choice a node offers.

The other four are asked of the nodes that start a tool, in every choice too.

3. Each file a step plans stands under an output the node declares, the same
   file always under the same one, and several files under one output only
   where its type is a list. What the tool prints always goes to one output.
4. Every declared output is made in some choice.
5. The run hands on the outputs the plan names, and Validate names the same.
   Only a ``run`` method of a node's own is run, with a stand-in for its tool:
   the common one returns the plan, which is named by the same function.
6. Planning makes the node's own folder and none below it: many tools stop at a
   folder that is there already, or write into a new one below it.

tests/fixtures/node_library_rules.json holds what the rules need to know:
``extra_inputs``, the few inputs a node needs besides the required ones (see
made_up_inputs), ``more_choices``, settings that only together make an output,
``helper_folders``, the folders of files a person has to bring along, named by
an environment variable, and ``exceptions``, per rule the nodes that do not
keep it, each with one of the REASONS. The exceptions only become fewer: an
entry that is no longer needed fails the test, and so does one more than
``at_most``.

Three more are asked at the end of this file: a node starts on the threads the
engine gives it, whatever the machine, a cache revision written on a class
reaches the key, and an input that a class leaves out of the key at its default
is an optional input of it.
"""

from __future__ import annotations

import asyncio
import json
import re
import socket
import subprocess
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import external_binary
from bionodulo.execution.engine.node_policy import cache_version, declared_input_types, threads_for_pass
from bionodulo.execution.engine.node_runner import normalize_result
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from bionodulo.nodes.planned_outputs import outputs_by_name, outputs_made_with, plan_names_all_outputs
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import (
    WritesWhatIsPlanned,
    as_the_engine_gives_them,
    choices,
    made_up_file,
    made_up_inputs,
)

KNOWN: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "node_library_rules.json").read_text(encoding="utf-8")
)
STARTS, ARGUMENTS = "every node starts", "no argument without a value"
NAMED, MADE = "each file stands under its output", "every output is made in some choice"
SAME, FOLDERS = "the run hands on what is planned", "no folder is made before the tool runs"
RULES = (STARTS, ARGUMENTS, NAMED, MADE, SAME, FOLDERS)
REASONS = {
    "needs real file content",
    "its default is not among its own choices",
    "a real value of this option",
    "a place argument of its own script",
    "starts without an input this setting needs",
    "passes an optional text on when it is empty",
    # every node starts
    "the tool cannot run at this version, the node says so",
    # each file stands under its output
    "one output holds several files",
    "the mode decides which output this file is",
    "no output is declared for this file",
    "still named by position, to be repaired with its node",
    # every output is made in some choice
    "only the run can know this output",
    "no choice makes this output, to be repaired with its node",
    "the tool writes no file for this output, and it may not be removed",
    "the tool cannot make this output, it stays for saved workflows",
    # no folder is made before the tool runs
    "FastQC requires --outdir to exist before the process starts",
    "CheckM 1.2.5 was read, it does not mind the folder",
    "not checked against the tool yet",
}

_WITHOUT_A_VALUE = {"", "None", "nan", "[]", "{}"}
_SHELL_VARIABLE = re.compile(r"\$\{[A-Z][A-Z0-9_]*[^}]*\}|\$(?:TMPDIR|HOME|GALAXY_\w+)\b|\$\(\(")
_HERE_DOCUMENT = re.compile(r"<<-?\s*(['\"]?)(\w+)\1")


def shell_words(line: str) -> Iterator[tuple[str, list[str] | None]]:
    """The words of a shell line, each with the parts of it that stood in single quotes; None marks an operator.

    Made for the lines the nodes write. What stands in double quotes is text
    of the word, also a command in it, and a here-document is left out.
    """
    word, quoted, begun = "", [], False
    documents: list[str] = []
    position = 0
    while position < len(line):
        character = line[position]
        if character in " \t\n;|&<>()":
            if begun:
                yield word, quoted
            word, quoted, begun = "", [], False
            document = _HERE_DOCUMENT.match(line, position)
            if document and not line.startswith("<<<", position):
                documents.append(document[2])
                position = document.end()
                continue
            position += 1
            if character == "\n":
                for name in documents:
                    end = re.compile(rf"^\s*{name}$", re.MULTILINE).search(line, position)
                    position = end.end() if end else len(line)
                documents = []
            if character not in " \t":
                yield character, None
            continue
        if character == "#" and not begun:
            position += len(line[position:].partition("\n")[0])
            continue
        begun = True
        if character == "'":
            text = line[position + 1 :].partition("'")[0]
            quoted.append(text)
            word += text
            position += len(text) + 2
        elif character == '"':
            position += 1
            while position < len(line) and line[position] != '"':
                position += line[position] == "\\"
                word += line[position : position + 1]
                position += 1
            position += 1
        else:
            position += character == "\\"
            word += line[position : position + 1]
            position += 1
    if begun:
        yield word, quoted


def _is_the_file_found(words: list[tuple[str, list[str] | None]], position: int) -> bool:
    """Whether the {} at *position* belongs to ``find ... -exec``: the text find replaces by the files it found."""
    begin = max((number + 1 for number, (_text, quoted) in enumerate(words[:position]) if quoted is None), default=0)
    command = [text for text, _quoted in words[begin:position]]
    return command[:1] == ["find"] and "-exec" in command


def faults(command: str | list[str]) -> Iterator[tuple[str, str]]:
    """The arguments without a value and the quoted shell variables: the option each belongs to, and what it is."""
    words = list(shell_words(command)) if isinstance(command, str) else [(word, [word]) for word in command]
    for position, (word, quoted) in enumerate(words):
        if quoted is None:
            continue
        before = [text for text, _quoted in words[max(0, position - 4) : position]]
        if before and re.fullmatch(r"-\w*c", before[-1]) and any(Path(text).name in ("bash", "sh") for text in before):
            yield from faults(word)
            continue
        option = before[-1] if before and before[-1].startswith("-") else "argument"
        # Outside quotes {} is a node's own text for find or parallel: a value is quoted. Behind find's -exec it
        # stands for the files found, also in the quotes a command list gives it.
        if word in _WITHOUT_A_VALUE and (word != "{}" or quoted and not _is_the_file_found(words, position)):
            yield option, f"{word!r}"
        for variable in filter(None, map(_SHELL_VARIABLE.search, quoted)):
            yield option, f"the text {variable[0]!r}"


def broken_rules(
    node_class: type[BaseNode],
    folder: Path,
    step: Path,
    extra: dict[str, Any] | None = None,
    more: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, str]]:
    """What *node_class* does against each rule: the name of an exception for it, and what was seen."""
    node_id = node_class.NODE_ID
    given = as_the_engine_gives_them(node_class, made_up_inputs(node_class, folder, extra))
    broken: dict[str, dict[str, str]] = {rule: {} for rule in RULES}
    outputs = _Outputs(node_class, step / "planned", broken) if issubclass(node_class, CommandNode) else None
    together = (
        (str(settings), as_the_engine_gives_them(node_class, made_up_inputs(node_class, folder, {**(extra or {}), **settings})))
        for settings in more or ()
    )
    for label, inputs in (*choices(node_class, given, folder), *together):
        inputs |= {"output": step.as_posix(), "output_dir": step.as_posix()}
        try:
            answer = node_class.VALIDATE_INPUTS(dict(inputs))
            command = (
                render_command_for_run(node_class, dict(inputs))[0]
                if answer is True and issubclass(node_class, CommandNode) else []
            )
        except ValueError as exc:
            answer, command = str(exc), []
        except Exception as exc:
            raise AssertionError(f"{node_id} fails with {label}: {type(exc).__name__}: {exc}") from exc
        if answer is not True and label == "the defaults":
            broken[STARTS][node_id] = str(answer)
        for option, what in faults(command):
            broken[ARGUMENTS].setdefault(f"{node_id} {option}", f"{what} with {label}")
        if outputs is not None:
            outputs.look(label, inputs, runs=answer is True and bool(command))
    if outputs is not None:
        outputs.never_made()
    return broken


class _Outputs:
    """Rules 3 to 6 for one node that starts a tool: what it plans in each choice, and what it hands on."""

    def __init__(self, node_class: type[CommandNode], folder: Path, broken: dict[str, dict[str, str]]) -> None:
        self.node_class, self.folder, self.broken = node_class, folder, broken
        self.own = folder / node_class.NODE_ID
        self.types = dict(zip(node_class.RETURN_NAMES, node_class.RETURN_TYPES, strict=True))
        self.outputs_of: dict[str, set[str]] = {}
        self.made: set[str] = set()
        self.driven: set[frozenset[str]] = set()

    def look(self, label: str, inputs: dict[str, Any], *, runs: bool) -> None:
        node_class, node_id = self.node_class, self.node_class.NODE_ID
        inputs = inputs | {"output": str(self.own), "output_dir": str(self.own)}
        try:
            planned = node_class.PLAN_OUTPUTS(dict(inputs), self.folder)
        except ValueError as exc:
            assert not runs, f"{node_id} cannot plan with {label}: {exc}"
            return
        early = sorted(path.name for path in self.own.iterdir() if path.is_dir()) if self.own.is_dir() else []
        if early:
            self.broken[FOLDERS].setdefault(node_id, f"{', '.join(early)} with {label}")
        if not runs:
            return
        named = outputs_by_name(node_class, planned)
        self._names(label, planned, named)
        names = _with_a_file(named)
        self.made |= names
        if frozenset(names) not in self.driven:
            self.driven.add(frozenset(names))
            self._hands_on(label, inputs, planned, named)

    def _names(self, label: str, planned: Any, named: dict[str, Any]) -> None:
        node_id = self.node_class.NODE_ID
        files: dict[str, set[str]] = defaultdict(set)
        for name, value in named.items():
            paths = [Path(path).name for path in value] if isinstance(value, (list, tuple)) else [Path(value).name]
            for path in paths:
                files[path].add(name)
                if name not in self.types:
                    self.broken[NAMED].setdefault(f"{node_id} {path}", f"has no output with {label}")
            if len(paths) > 1 and name in self.types and "LIST" not in self.types[name]:
                self.broken[NAMED].setdefault(f"{node_id} {name}", f"gets {', '.join(paths)} with {label}")
        for stream in ("STDOUT", "STDERR"):
            index = getattr(self.node_class, f"{stream}_OUTPUT_INDEX")
            if index is not None:
                files[stream] = files[Path(planned[index]).name]
        for path, names in files.items():
            before = self.outputs_of.setdefault(path, names)
            if before != names:
                what = f"is {', '.join(sorted(names))} with {label}, else {', '.join(sorted(before))}"
                self.broken[NAMED].setdefault(f"{node_id} {path}", what)

    def _hands_on(self, label: str, inputs: dict[str, Any], planned: Any, named: dict[str, Any]) -> None:
        node_class, node_id = self.node_class, self.node_class.NODE_ID
        if plan_names_all_outputs(node_class):
            checked = outputs_made_with(node_class, inputs)
            assert _with_a_file(checked) == _with_a_file(named), f"Validate names other outputs of {node_id} with {label}"
        if node_class.run is CommandNode.run:
            raw: Any = tuple(str(path) for path in planned)
        else:
            step = self.folder / f"run{len(self.driven)}"
            context = WritesWhatIsPlanned(node_class, inputs, step)
            given = {name: value for name, value in inputs.items() if name not in ("output", "output_dir")}
            try:
                raw = asyncio.run(node_class().run(context=context, **given))
            except Exception as exc:  # noqa: BLE001 - most say what they miss in a made-up file
                self.broken[SAME].setdefault(node_id, f"fails with {label}: {type(exc).__name__}: {exc}")
                return
        handed_on = normalize_result(raw, node_class)["outputs"]
        if _with_a_file(handed_on) != _with_a_file(named):
            what = f"hands on {sorted(_with_a_file(handed_on))} where {sorted(_with_a_file(named))} is planned with {label}"
            self.broken[SAME].setdefault(node_id, what)

    def never_made(self) -> None:
        if not self.made:
            return  # A node that does not start is named by the first rule.
        for name in self.types.keys() - self.made:
            self.broken[MADE][f"{self.node_class.NODE_ID} {name}"] = "is made in no choice"


def _with_a_file(outputs: dict[str, Any]) -> set[str]:
    return {name for name, value in outputs.items() if value not in (None, [], ())}


def complaints(rule: str, found: dict[str, str], known: dict[str, Any]) -> list[str]:
    """What is wrong between what the library does and the exceptions *known* for the rule."""
    listed: dict[str, str] = known["nodes"]
    return [
        *(f"{rule}: {name}: {found[name]}" for name in sorted(found.keys() - listed.keys())),
        *(f"{rule}: {name} keeps the rule now, take it off the list" for name in sorted(listed.keys() - found.keys())),
        *(f"{rule}: {name}: unknown reason {reason!r}" for name, reason in listed.items() if reason not in REASONS),
        *([f"{rule}: {len(listed)} exceptions, at_most says {known['at_most']}: the list only becomes shorter, and at_most with it"]
          if len(listed) != known["at_most"] else []),
    ]


@pytest.fixture
def nothing_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    """A node's own run method may neither start a program, nor fetch one, nor look up another machine."""

    def refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("a node reached past the stand-in for its tool")

    monkeypatch.setattr(subprocess.Popen, "__init__", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(external_binary, "spec_for", lambda _node_class: None)


@pytest.mark.usefixtures("nothing_starts")
def test_the_library_keeps_the_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One test for all rules, because the inputs and commands of 1,370 nodes are made only once."""
    files = tmp_path / "data"
    for variable, names in KNOWN["helper_folders"].items():
        for name in names:
            made_up_file(tmp_path / variable, name)
        monkeypatch.setenv(variable, str(tmp_path / variable))
    found: dict[str, dict[str, str]] = {rule: {} for rule in RULES}
    library = shared_builtin_registry().all()
    for number, (node_id, node_class) in enumerate(sorted(library.items())):
        # A node may write a script into the folder of its step while it makes the command.
        step = tmp_path / "steps" / str(number)
        step.mkdir(parents=True)
        extra, more = KNOWN["extra_inputs"].get(node_id), KNOWN["more_choices"].get(node_id)
        for rule, broken in broken_rules(node_class, files, step, extra, more).items():
            found[rule].update(broken)

    wrong = [
        *(complaint for rule in RULES for complaint in complaints(rule, found[rule], KNOWN["exceptions"][rule])),
        *(
            f"{key}: there is no node {node_id}"
            for key in ("extra_inputs", "more_choices") for node_id in sorted(KNOWN[key].keys() - library.keys())
        ),
    ]
    assert not wrong, "\n".join(wrong)


class _Bad(CommandNode):
    """A node that breaks each rule in one of its choices; the tests below turn the choices on."""

    NODE_ID = "bad_node"
    SHELL = True
    RETURN_TYPES = ("TXT",)
    RETURN_NAMES = ("report",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {
            "required": {"reads": ("FASTQ", {})},
            "optional": {"mode": ("STRING", {"default": "plain", "options": ["plain", "quoted", "refused"]}), "label": ("STRING", {"default": ""})},
        }

    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        return "mode is refused" if inputs["mode"] == "refused" else True

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        threads = "${GALAXY_SLOTS:-1}" if inputs["mode"] == "quoted" else "4"
        return ["tool", "-t", threads, "--label", inputs["label"], inputs["reads"], ">", "out.txt"]


class _NeverStarts(_Bad):
    @classmethod
    def VALIDATE_INPUTS(cls, inputs: dict[str, Any]) -> bool | str:
        return "depth is required"


class _Good(CommandNode):
    """A node that keeps every rule; each class below it breaks one."""

    NODE_ID = "a_node"
    RETURN_TYPES = ("TXT", "FASTQ")
    RETURN_NAMES = ("report", "kept")
    OUTPUT_NAME_BY_BASENAME = {"report.txt": "report", "kept.fq": "kept"}
    STDOUT_OUTPUT_INDEX: int | None = 0
    FILES = {"report": ["report.txt"], "both": ["report.txt", "kept.fq"]}

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {"files": ("STRING", {"default": "report", "options": list(cls.FILES)})}}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        own = Path(output_dir) / cls.NODE_ID
        own.mkdir(parents=True, exist_ok=True)
        return [own / name for name in cls.FILES[inputs["files"]]]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["tool", inputs["files"]]


class _ByPosition(_Good):
    OUTPUT_NAME_BY_BASENAME = {}
    STDOUT_OUTPUT_INDEX = None
    FILES = {"report": ["report.txt", "kept.fq"], "kept": ["kept.fq"]}


class _PrintsElsewhere(_Good):
    FILES = {"report": ["report.txt"], "both": ["kept.fq", "report.txt"]}


class _UnknownFile(_Good):
    FILES = {"report": ["report.txt"], "both": ["report.txt", "kept.fq", "new.txt"]}


class _TwoFiles(_Good):
    OUTPUT_NAME_BY_BASENAME = {"report.txt": "report", "kept_1.fq": "kept", "kept_2.fq": "kept"}
    FILES = {"report": ["report.txt"], "both": ["report.txt", "kept_1.fq", "kept_2.fq"]}


class _NeverMade(_Good):
    FILES = {"report": ["report.txt"]}


class _RunsAnotherWay(_Good):
    async def run(self, **kwargs: Any) -> Any:
        await super().run(**kwargs)
        return {"outputs": {"kept": "x"}}


class _RunFails(_Good):
    async def run(self, **kwargs: Any) -> Any:
        await super().run(**kwargs)
        raise RuntimeError("the report is empty")


class _FolderTooEarly(_Good):
    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        planned = super().PLAN_OUTPUTS(inputs, output_dir)
        if inputs["files"] == "both":
            (planned[0].parent / "results").mkdir(exist_ok=True)
        return planned


NOBODY: dict[str, Any] = {"at_most": 0, "nodes": {}}


def _complaints_about(node_class: type[CommandNode], folder: Path) -> list[str]:
    (folder / "step").mkdir()
    broken = broken_rules(node_class, folder / "data", folder / "step")
    return [complaint for rule in RULES for complaint in complaints(rule, broken[rule], NOBODY)]


@pytest.mark.parametrize(
    ("node_class", "expected"),
    [
        (_NeverStarts, ["every node starts: bad_node: depth is required"]),
        (
            _Bad,
            [
                "no argument without a value: bad_node --label: '' with the defaults",
                "no argument without a value: bad_node -t: the text '${GALAXY_SLOTS:-1}' with mode=quoted",
            ],
        ),
        (_Good, []),
        (_ByPosition, ["each file stands under its output: a_node kept.fq: is report with files=kept, else kept"]),
        (_PrintsElsewhere, ["each file stands under its output: a_node STDOUT: is kept with files=both, else report"]),
        (_UnknownFile, ["each file stands under its output: a_node new.txt: has no output with files=both"]),
        (_TwoFiles, ["each file stands under its output: a_node kept: gets kept_1.fq, kept_2.fq with files=both"]),
        (_NeverMade, ["every output is made in some choice: a_node kept: is made in no choice"]),
        (_RunsAnotherWay, ["the run hands on what is planned: a_node: hands on ['kept'] where ['report'] is planned with the defaults"]),
        (_RunFails, ["the run hands on what is planned: a_node: fails with the defaults: RuntimeError: the report is empty"]),
        (_FolderTooEarly, ["no folder is made before the tool runs: a_node: results with files=both"]),
    ],
)
def test_a_node_that_breaks_a_rule_is_named(tmp_path: Path, node_class: type[CommandNode], expected: list[str]) -> None:
    assert _complaints_about(node_class, tmp_path) == expected


@pytest.mark.parametrize("rule", RULES)
def test_the_exceptions_only_become_fewer(rule: str) -> None:
    reason = "needs real file content"
    known = {"at_most": 1, "nodes": {"bad_node": reason}}
    assert complaints(rule, {"bad_node": "seen"}, known) == []
    assert complaints(rule, {}, known) == [f"{rule}: bad_node keeps the rule now, take it off the list"]

    grown = {"at_most": 1, "nodes": {"bad_node": reason, "another": reason}}
    (complaint,) = complaints(rule, dict.fromkeys(grown["nodes"], "seen"), grown)
    assert complaint.startswith(f"{rule}: 2 exceptions, at_most says 1")
    (complaint,) = complaints(rule, {}, {"at_most": 1, "nodes": {}})
    assert complaint.startswith(f"{rule}: 0 exceptions, at_most says 1")

    (complaint,) = complaints(rule, {"bad_node": "seen"}, {"at_most": 1, "nodes": {"bad_node": "later"}})
    assert complaint == f"{rule}: bad_node: unknown reason 'later'"


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        (["tool", "--label", "", "x"], [("--label", "''")]),
        (["tool", "", "None", "none", "nan", "[]", "{}"], [("argument", repr(text)) for text in ("", "None", "nan", "[]", "{}")]),
        (["tool", "--label=", "0", "False"], []),
        (["tool", "-t", "${GALAXY_SLOTS:-1}", "$HOME", "$1"], [("-t", "the text '${GALAXY_SLOTS:-1}'"), ("argument", "the text '$HOME'")]),
        ("tool --label '' x", [("--label", "''")]),
        ('tool --label "" x', [("--label", "''")]),
        ("tool --sep=''", []),
        ("tool -t '${GALAXY_SLOTS:-1}' -T \"$TMPDIR\" -m $((4 * 2)) '$(( 1 ))'",
         [("-t", "the text '${GALAXY_SLOTS:-1}'"), ("argument", "the text '$(('")]),
        ("mkdir a;tool -x None|sort>out", [("-x", "'None'")]),
        ("find a -exec mv {} b \\; && tool -x '{}'", [("-x", "'{}'")]),
        ("find a -exec sh -c 'cp \"$@\" b' sh '{}' + && tool '{}'", [("argument", "'{}'")]),
        ("find a -name '{}' && tool -exec '{}'", [("-name", "'{}'"), ("-exec", "'{}'")]),
        ("awk '{ print $1, ${x} }' a # it's ''\ntool ''", [("argument", "''")]),
        ("cat > a <<'PY' && python a\nprint('')\nPY\ntool -x ''", [("-x", "''")]),
        ("tool -a 'it'\"'\"'s' \\'", []),
        (["bash", "-c", "tool \"${GALAXY_SLOTS:-1}\" -x ''"], [("-x", "''")]),
        ("bash -euo pipefail -c 'tool ${GALAXY_SLOTS:-1} -x None'", [("-x", "'None'")]),
        (["python", "-c", "print('')"], []),
    ],
)
def test_what_counts_as_an_argument_without_a_value(command: str | list[str], expected: list[tuple[str, str]]) -> None:
    assert list(faults(command)) == expected


@pytest.mark.parametrize("cores", [16, 1024])
def test_a_node_takes_the_threads_the_engine_raises_it_to(
    cores: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A node that checks its own maximum must not be handed more on a machine with more cores."""
    monkeypatch.setenv("BIONODULO_MAX_THREADS", str(cores))
    for variable, names in KNOWN["helper_folders"].items():
        for name in names:
            made_up_file(tmp_path / variable, name)
        monkeypatch.setenv(variable, str(tmp_path / variable))
    asked = 0
    refused: dict[str, Any] = {}
    for node_id, node_class in sorted(shared_builtin_registry().all().items()):
        declared = declared_input_types(node_class) or {}
        if not any("threads" in (declared.get(section) or {}) for section in ("required", "optional")):
            continue
        inputs = made_up_inputs(node_class, tmp_path / "data", KNOWN["extra_inputs"].get(node_id))
        inputs = threads_for_pass(node_class, {**inputs, "threads": 1, "output": str(tmp_path / "step")})
        verdict = node_class.VALIDATE_INPUTS(inputs)
        asked += 1
        # Two nodes want a real index and refuse a made-up one whatever the threads.
        if verdict is not True and node_class.VALIDATE_INPUTS({**inputs, "threads": 1}) is True:
            refused[node_id] = (inputs["threads"], verdict)

    assert refused == {}
    assert asked > 250


def hidden_revisions(node_class: type) -> list[Any]:
    """The ``CACHE_VERSION`` values below *node_class* that never reach a cache key: another one is served."""
    served = getattr(node_class, "CACHE_VERSION", None)
    written = [vars(base)["CACHE_VERSION"] for base in node_class.__mro__ if "CACHE_VERSION" in vars(base)]
    return [revision for revision in written if revision != served]


def test_a_cache_revision_is_not_hidden_by_the_file_of_the_node() -> None:
    """Raising a hidden revision changes no key, so a wrong stored result would be shown again.

    Keep the one the registry serves, in the node's own file, and take the other out.
    """
    found = {
        node_id: hidden
        for node_id, node_class in shared_builtin_registry().all().items()
        if (hidden := hidden_revisions(node_class))
    }

    assert found == {}


def test_a_hidden_cache_revision_is_named() -> None:
    contract = type("Contract", (), {"VERSION": "1.0", "CACHE_VERSION": "1.0-raised"})
    same = type("Same", (contract,), {"CACHE_VERSION": "1.0-raised"})
    other = type("Other", (contract,), {"CACHE_VERSION": "1.0-old"})
    switched_off = type("SwitchedOff", (contract,), {"CACHE_VERSION": None})

    assert hidden_revisions(contract) == hidden_revisions(same) == []
    assert hidden_revisions(type("Plain", (contract,), {})) == []
    assert hidden_revisions(other) == hidden_revisions(switched_off) == ["1.0-raised"]
    assert "1.0-raised" not in str(cache_version(other))


def test_what_a_type_names_as_added_later_is_an_optional_input_of_it() -> None:
    """``KEYED_WHEN_CHANGED`` leaves an input at its default out of the key: a required one has none, a wrong name does nothing."""
    unknown = {
        node_id: names
        for node_id, node_class in shared_builtin_registry().all().items()
        if (names := set(getattr(node_class, "KEYED_WHEN_CHANGED", ())) - set(node_class.INPUT_TYPES().get("optional", {})))
    }

    assert unknown == {}
