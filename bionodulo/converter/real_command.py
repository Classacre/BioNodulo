"""The command that a run of a step would start, when it can be known before the run.

Around its tool a step may look whether its input is there, put it under
another name into its folder, write a settings file and look at the results.
:func:`real_command` lets it do all that on files that stand for those of the
pipeline and watches (:mod:`bionodulo.converter.rendering`). What it did becomes
lines of a shell, and what it asked becomes the same question there. So the
pipeline runs the tool only where BioNodulo would have started the very same
command, and stops everywhere else.

Whether a file is there that nobody can know of, such as one in the folder of a
database, is tried both ways: when its absence makes another command, only the
run can tell which one it is, and the step stays one for the engine. A step
that reads a file before it starts stays one too.
"""

from __future__ import annotations

import copy
import logging
import os
import re
import shutil
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from shlex import quote
from typing import Any

from bionodulo.converter.rendering import (
    ANY_PATH,
    PATH_WITHOUT_QUOTES,
    PLAIN_PATH,
    Asked,
    Follow,
    Look,
    Relative,
    rendering,
)
from bionodulo.nodes.command_node import CommandNode, render_command_for_run, runs_as_its_command
from bionodulo.nodes.in_shell import ShellStep, for_each, not_packed, packed_with_gzip, whole
from bionodulo.nodes.planned_outputs import shell_step_of

logger = logging.getLogger(__name__)

# The names of all files in a folder, in each of the forms a tool may leave them, the usual one first.
Forms = tuple[tuple[str, ...], ...]

# A command line may hold 128 KB as one word of a shell. Larger files belong beside the pipeline.
_LARGEST_FILE = 32 * 1024
_MOST_GUESSES = 40
_MOST_FORMS = 2


class _EngineOnly(Exception):
    """Why only the engine can run the step."""


@dataclass
class RealCommand:
    """What the run of a step does, on the places of the scratch folder."""

    command: str | list[str] | None
    shell: ShellStep | None
    planned: list[Path]
    folders: list[str]
    """Those it makes before its tool starts."""
    required: list[str]
    written: dict[str, str]
    """Path -> text of each file the step writes before its tool starts."""
    in_full: bool
    asked: Asked
    other_forms: list[Asked] = field(default_factory=list)
    """What is asked when a folder holds its files in another of the forms that the step before may give them."""

    def result(self) -> tuple[Any, ...]:
        """What has to be the same for two runs to be the same."""
        return (
            self.command, self.shell, self.planned, self.folders, self.required, self.written,
            list(self.asked.put.items()),
        )

    def asks_no_more_than(self, other: RealCommand) -> bool:
        """Whether it was told nothing that *other* was not: a further question could have another answer in the pipeline."""
        mine, others = self.asked, other.asked
        return (
            mine.questions.keys() <= others.questions.keys() and mine.lists.keys() <= others.lists.keys()
            and mine.packing.keys() <= others.packing.keys() and mine.guessed.keys() <= others.guessed.keys()
        )


def real_command(
    node_class: Any, values: dict[str, Any], step_dir: Path, scratch: Path, *,
    listed: Mapping[str, Forms], unsure: frozenset[str], stand_in: Callable[[list[Path]], Mapping[str, Forms]],
) -> RealCommand | None:
    """What a run of *node_class* with *values* does, None when only the engine can tell.

    *step_dir* is cleared and holds afterwards what stands for the results.
    *listed* are folders of the steps before whose files are all known,
    *unsure* places that only begin the names of files, and
    *stand_in* makes something for each planned result; it returns the folders
    of these whose files are all known.
    """

    def played(
        absent: Iterable[str] = (), otherwise: Iterable[str] = (), form: int = 0,
    ) -> RealCommand | None:
        def chosen(forms: Mapping[str, Forms]) -> dict[str, tuple[str, ...]]:
            return {folder: names[min(form, len(names) - 1)] for folder, names in forms.items()}

        follow = Follow(frozenset(absent), frozenset(otherwise), chosen(listed), unsure)
        return _played(node_class, values, step_dir, scratch, follow, lambda planned: chosen(stand_in(planned)))

    try:
        first = played()
        if first is None:
            return None
        guessed = list(first.asked.guessed)
        if len(guessed) > _MOST_GUESSES:
            return None
        # Of each place nobody knows of: the step refuses to start without it, goes on alike, or does something else.
        makes_no_difference = []
        for place in guessed:
            other = played([place])
            if other is None:
                continue
            if other.result() != first.result() or not other.asks_no_more_than(first):
                return None
            makes_no_difference.append(place)
        if len(makes_no_difference) > 1:
            other = played(makes_no_difference)
            if other is None or other.result() != first.result() or not other.asks_no_more_than(first):
                return None
        as_named, packed = [], dict(first.asked.packing)
        for place in packed:
            try:
                other = played((), [place])
            except _EngineOnly:
                other = None
            if other is None or other.result() != first.result() or not other.asks_no_more_than(first):
                as_named.append(place)
            else:
                first.asked.whole.update(other.asked.whole)
        for form in range(1, _MOST_FORMS):
            other = played(makes_no_difference, form=form)
            if other is None or other.result() != first.result():
                return None
            first.other_forms.append(other.asked)
        # Also leaves the results as the steps behind this one expect them.
        again = played()
        if again is None or again.result() != first.result():
            return None
    except _EngineOnly as exc:
        logger.debug("%s needs the engine: %s", node_class.NODE_ID, exc)
        return None
    for asked in (first.asked, *first.other_forms):
        for question in [key for key in asked.questions if key[2] in makes_no_difference]:
            del asked.questions[question]
    asks = [(asked.questions, asked.lists) for asked in (first.asked, *first.other_forms)]
    first.other_forms = [asked for number, asked in enumerate(first.other_forms, 1) if asks[number] not in asks[:number]]
    first.asked.packing = {place: packed[place] for place in as_named}
    return first


def _played(
    node_class: Any, given: dict[str, Any], step_dir: Path, scratch: Path, follow: Follow,
    stand_in: Callable[[list[Path]], Mapping[str, tuple[str, ...]]],
) -> RealCommand | None:
    """One run of the step with the answers of *follow*, None when it refuses to start or to end well."""
    shutil.rmtree(step_dir, ignore_errors=True)
    step_dir.mkdir(parents=True)
    values = copy.deepcopy(given)
    with rendering(step_dir, node_class, within=scratch, follow=follow) as look:
        try:
            if runs_as_its_command(node_class):
                done = _with_a_tool(node_class, values, step_dir, look, stand_in)
            else:
                done = _without_one(node_class, values, step_dir, look)
        except _EngineOnly:
            raise
        except Exception as exc:  # noqa: BLE001 - the step's own word that it does not run
            if look.outside:
                raise _EngineOnly(f"{exc} (it looks at {look.looked_at})") from exc
            logger.debug("%s does not run: %s", node_class.NODE_ID, exc)
            return None
        if look.outside:
            raise _EngineOnly(f"it looks at more than a shell can ask, first at {look.looked_at}")
        return done


def _without_one(node_class: Any, values: dict[str, Any], step_dir: Path, look: Look) -> RealCommand | None:
    valid = node_class.VALIDATE_INPUTS(values)
    if valid is not True:
        raise ValueError(valid)
    shell = shell_step_of(node_class, values, step_dir)
    if shell is None:
        raise _EngineOnly("its work is done in Python")
    return RealCommand(None, shell, [], [step_dir.as_posix()], [], {}, False, look.asked)


def _with_a_tool(
    node_class: type[CommandNode], values: dict[str, Any], step_dir: Path, look: Look,
    stand_in: Callable[[list[Path]], Mapping[str, tuple[str, ...]]],
) -> RealCommand | None:
    """The steps of ``CommandNode.run``, without the tool."""
    Path(values["output"]).mkdir(parents=True, exist_ok=True)
    valid = node_class.VALIDATE_INPUTS(values)
    if valid is not True:
        raise ValueError(valid)
    planned = [Path(path) for path in node_class.PLAN_OUTPUTS(values, step_dir)]
    node_class.CHECK_FILES(values)
    node_class.PREPARE_EXECUTION(values, planned)
    look.in_full = False
    command, _shown = render_command_for_run(node_class, values)
    if not command:
        return None
    in_full = look.in_full
    with look.by_itself():
        written = {}
        for path in sorted(step_dir.rglob("*")):
            text = path.as_posix()
            if path.is_file() and text not in look.asked.put:
                written[text] = _text_of(path)
        folders = [
            path.as_posix() for path in (step_dir, *sorted(step_dir.rglob("*")))
            if path.is_dir() and not any(f"{path.as_posix()}/".startswith(f"{put}/") for put in look.asked.put)
        ]
        filled = stand_in(planned)
    look.listed.update(filled)
    look.after = True
    required = [Path(path).as_posix() for path in node_class.REQUIRED_OUTPUT_PATHS(values, planned)]
    node_class.VERIFY_OUTPUTS(values, planned)
    return RealCommand(command, None, planned, folders, required, written, in_full, look.asked)


def _text_of(path: Path) -> str:
    data = path.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _EngineOnly(f"it writes {path.name}, which is no text") from exc
    if os.name == "nt":
        # As the same line of Python writes it where the pipeline runs.
        text = text.replace("\r\n", "\n")
    if len(data) > _LARGEST_FILE or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", text):
        raise _EngineOnly(f"it writes {path.name}, which does not fit into a command line")
    return text


# ---------------------------------------------------------------------------
# As lines of a shell
# ---------------------------------------------------------------------------

# In the midst of a script or of a settings file a folder's name can end a text or start a command.
FOLDER_TESTS = {
    PATH_WITHOUT_QUOTES: (
        r"""case $here in *[\\\"\'\`\$]*) echo "This step needs a pipeline folder without quotes, \$ and \\ in its path: $here" >&2; """
        "false;; esac"
    ),
    PLAIN_PATH: (
        'case $here in *[!A-Za-z0-9_@%+=:,./-]*) echo "This step needs a pipeline folder without blanks and special '
        'characters in its path: $here" >&2; false;; esac'
    ),
}
_TESTS = {"there": "-e", "file": "-f", "folder": "-d", "readable": "-r", "filled": "-s"}


class ShellLines:
    """The lines around the command of a :class:`RealCommand`, run from the pipeline's folder."""

    def __init__(self, real: RealCommand, relative: Relative) -> None:
        self._real, self._relative = real, relative
        self.path_has_to_be = ANY_PATH

    def _place(self, text: str) -> str:
        place = self._relative.written(text, "")
        if place is None:
            raise _EngineOnly(f"{text} is no place of the pipeline")
        return place

    def before(self) -> list[str]:
        asked = self._real.asked
        lines = self._questions(after=False)
        packed = [self._place(path) for path, packing in asked.packing.items() if packing]
        plain = [self._place(path) for path, packing in asked.packing.items() if not packing]
        lines += [packed_with_gzip(packed)] if packed else []
        lines += [not_packed(plain)] if plain else []
        for strict in (True, False):
            paths = [self._place(path) for path, nothing_behind in asked.whole.items() if nothing_behind is strict]
            lines += [whole(paths, nothing_behind=strict)] if paths else []
        for target, source in asked.put.items():
            lines.append(_put(self._place(source), self._place(target), Path(target).is_dir()))
        for path, text in self._real.written.items():
            lines.append(self._write(path, text))
        return lines

    def after(self) -> list[str]:
        required = [self._place(path) for path in dict.fromkeys(self._real.required)]
        return [*(f"test -e {quote(path)}" for path in required), *self._questions(after=True, known=required)]

    def _questions(self, *, after: bool, known: Iterable[str] = ()) -> list[str]:
        forms = [self._asked_about(asked, after, known) for asked in (self._real.asked, *self._real.other_forms)]
        if all(lines == forms[0] for lines in forms):
            return forms[0]
        quiet = [self._asked_about(asked, after, known, quiet=True) for asked in (self._real.asked, *self._real.other_forms)]
        either = " || ".join(f"({' && '.join(lines)})" for lines in quiet)
        return [f'{{ {either} || {{ echo "A file is missing or empty, or there are others than expected" >&2; false; }}; }}']

    def _asked_about(
        self, all_asked: Asked, after: bool, known: Iterable[str], *, quiet: bool = False,
    ) -> list[str]:
        asked: dict[str, dict[str, bool]] = {}
        for (later, what, place), answer in all_asked.questions.items():
            if later is after:
                asked.setdefault(self._place(place), {})[what] = answer
        alike: dict[str, list[str]] = {}
        for place, answers in asked.items():
            if any(answers.get(what) for what in ("file", "folder", "readable", "filled")) or place in known:
                answers.pop("there", None)
            tests = " && ".join(
                f'{"" if answers[what] else "! "}test {_TESTS[what]} "$file"' for what in _TESTS if what in answers
            )
            if tests:
                alike.setdefault(tests, []).append(place)
        lines = [for_each(places, tests, "" if quiet else _what_is_wrong(tests)) for tests, places in alike.items()]
        for (later, folder, pattern), names in all_asked.lists.items():
            if later is after:
                lines.append(self._same_names(folder, pattern, names, quiet))
        return lines

    def _same_names(self, folder: str, pattern: str, names: tuple[str, ...], quiet: bool) -> str:
        place = self._place(folder)
        # A pattern that fits nothing stays as it is.
        found = " ".join(f"{place}/{name}" for name in names or (pattern,))
        # The names come in the order of their bytes.
        test = f"LC_ALL=C; set -- {quote(place)}/{pattern}; test \"$*\" = {quote(found)}"
        if quiet:
            return f"({test})"
        return f"({test} || {{ echo {quote(f'{place} holds other files {pattern} than expected')}: \"$*\" >&2; exit 1; }})"

    def _write(self, path: str, text: str) -> str:
        """Writes the file *path*; a place in its text starts from the root of the disk, as in a run of BioNodulo."""
        *lines, last = text.split("\n")
        commands = []
        for words, form in ((lines, "'%s\\n'"), ([last] if last else [], "%s")):
            if words:
                commands.append(f"printf {form} {' '.join(map(self._full, words))}")
        body = f"{{ {'; '.join(commands)}; }}" if len(commands) > 1 else commands[0] if commands else ":"
        return f"{body} > {quote(self._place(path))}"

    def _full(self, text: str) -> str:
        found = self._relative.in_full(text)
        if found is None:
            raise _EngineOnly("it writes a place of this computer")
        word, has_to_be = found
        self.path_has_to_be = max(self.path_has_to_be, has_to_be)
        return word


def _put(source: str, target: str, folder: bool) -> str:
    """The same file under another name; what stands behind a link is meant, which may lead nowhere from there."""
    if folder:
        return f"cp -RL {quote(source)} {quote(target)}"
    return f"{{ ln -fL {quote(source)} {quote(target)} 2> /dev/null || cp -fL {quote(source)} {quote(target)}; }}"


def _what_is_wrong(tests: str) -> str:
    if "!" in tests:
        return f"is {'missing' if 'test -e' in tests else 'there'}, or is another kind of file than expected"
    return {
        'test -e "$file"': "is missing", 'test -f "$file" && test -r "$file"': "is missing or cannot be read",
        'test -d "$file"': "is no folder", 'test -f "$file"': "is missing or no file",
    }.get(tests, "is missing or empty")


def shell_lines(real: RealCommand, relative: Relative) -> tuple[list[str], list[str], int] | None:
    """The lines before and after the command, and what the folder's path has to be; None for a place of this computer."""
    lines = ShellLines(real, relative)
    try:
        return lines.before(), lines.after(), lines.path_has_to_be
    except _EngineOnly:
        return None


__all__ = ["FOLDER_TESTS", "Forms", "RealCommand", "real_command", "shell_lines"]
