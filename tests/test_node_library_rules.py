"""Rules that every node of the library keeps, asked of all of them with made-up inputs. No tool is started.

1. Every node starts: with its required inputs given, and nothing else set,
   its own check passes and its command can be made.
2. No command holds an argument without a value (an empty text, None, nan, []
   or {}), or a shell variable that stands in quotes and so reaches the tool
   as text. This is asked of every choice a node offers.

tests/fixtures/node_library_rules.json holds what the rules need to know:
``extra_inputs``, the few inputs a node needs besides the required ones (see
made_up_inputs), ``helper_folders``, the folders of files a person has to bring
along, named by an environment variable, and ``exceptions``, per rule the
nodes that do not keep it, each with one of the REASONS. The exceptions only
become fewer: an entry that is no longer needed fails the test, and so does one
more than ``at_most``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.command_node import CommandNode, render_command_for_run
from tests.support.builtin_registry import shared_builtin_registry
from tests.support.made_up_inputs import as_the_engine_gives_them, choices, made_up_file, made_up_inputs

KNOWN: dict[str, Any] = json.loads(
    (Path(__file__).parent / "fixtures" / "node_library_rules.json").read_text(encoding="utf-8")
)
STARTS, ARGUMENTS = "every node starts", "no argument without a value"
REASONS = {
    "needs real file content",
    "its default is not among its own choices",
    "a real value of this option",
    "a place argument of its own script",
    "starts without an input this setting needs",
    "passes an optional text on when it is empty",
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
    node_class: type[BaseNode], folder: Path, step: Path, extra: dict[str, Any] | None = None
) -> tuple[dict[str, str], dict[str, str]]:
    """What *node_class* does against each of the two rules: the name of an exception for it, and what was seen."""
    node_id = node_class.NODE_ID
    given = as_the_engine_gives_them(node_class, made_up_inputs(node_class, folder, extra))
    refused: dict[str, str] = {}
    unfit: dict[str, str] = {}
    for label, inputs in choices(node_class, given, folder):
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
            refused[node_id] = str(answer)
        for option, what in faults(command):
            unfit.setdefault(f"{node_id} {option}", f"{what} with {label}")
    return refused, unfit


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


def test_the_library_keeps_the_rules(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One test for all rules, because the inputs and commands of 1,370 nodes are made only once."""
    files = tmp_path / "data"
    for variable, names in KNOWN["helper_folders"].items():
        for name in names:
            made_up_file(tmp_path / variable, name)
        monkeypatch.setenv(variable, str(tmp_path / variable))
    refused: dict[str, str] = {}
    unfit: dict[str, str] = {}
    library = shared_builtin_registry().all()
    for number, (node_id, node_class) in enumerate(sorted(library.items())):
        # A node may write a script into the folder of its step while it makes the command.
        step = tmp_path / "steps" / str(number)
        step.mkdir(parents=True)
        for found, more in zip((refused, unfit), broken_rules(node_class, files, step, KNOWN["extra_inputs"].get(node_id))):
            found.update(more)

    wrong = [
        *complaints(STARTS, refused, KNOWN["exceptions"][STARTS]),
        *complaints(ARGUMENTS, unfit, KNOWN["exceptions"][ARGUMENTS]),
        *(f"extra_inputs: there is no node {node_id}" for node_id in sorted(KNOWN["extra_inputs"].keys() - library.keys())),
    ]
    assert not wrong, "\n".join(wrong)


class _Bad(CommandNode):
    """A node that breaks each rule in one of its choices; the tests below turn the choices on."""

    NODE_ID = "bad_node"
    SHELL = True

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


def test_a_node_that_breaks_a_rule_is_named(tmp_path: Path) -> None:
    refused, unfit = broken_rules(_NeverStarts, tmp_path, tmp_path)
    assert (refused, unfit) == ({"bad_node": "depth is required"}, {})
    nobody: dict[str, Any] = {"at_most": 0, "nodes": {}}
    assert complaints(STARTS, refused, nobody) == ["every node starts: bad_node: depth is required"]

    refused, unfit = broken_rules(_Bad, tmp_path, tmp_path)
    assert refused == {}
    assert complaints(ARGUMENTS, unfit, nobody) == [
        "no argument without a value: bad_node --label: '' with the defaults",
        "no argument without a value: bad_node -t: the text '${GALAXY_SLOTS:-1}' with mode=quoted",
    ]


@pytest.mark.parametrize("rule", [STARTS, ARGUMENTS])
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
