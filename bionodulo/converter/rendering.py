"""The command of a step as it is written for a pipeline, the same whatever computer the export is made on.

A node class writes its command with ``pathlib``, which on Windows writes
backslashes, and may look at the files it is given. :func:`rendering` lets a
class do its work on made-up places below one scratch folder and tells whether
it looked at the disk: what it found there would be of this computer and not of
the one that runs the pipeline.
"""

from __future__ import annotations

import os
import pathlib
import re
import shlex
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

from bionodulo.nodes.custom_nodes import custom_folder_of

# One export at a time: the functions below stand in for those of the whole process.
_ONE_AT_A_TIME = threading.RLock()
# Python tells of these itself (sys.addaudithook), however a module got hold of the function.
_TOLD_WITH_A_PLACE = frozenset({
    "open", "os.listdir", "os.scandir", "glob.glob", "pathlib.Path.glob", "pathlib.Path.rglob", "sqlite3.connect",
})
# What another program or computer answers is not in the inputs either.
_TOLD = frozenset({
    "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.startfile", "socket.connect", "socket.getaddrinfo",
    "urllib.Request",
})
# Of these it does not tell, so others stand in for them.
_ASKS: dict[Any, tuple[str, ...]] = {
    os: ("stat", "lstat", "access", "readlink"),
    os.path: (
        "exists", "getatime", "getctime", "getmtime", "getsize", "isdir", "isfile", "islink", "ismount", "lexists",
        "samefile",
    ),
}
_ABOUT_THE_COMPUTER: dict[Any, tuple[str, ...]] = {
    os: ("cpu_count", "process_cpu_count", "sched_getaffinity"),
    type(os.environ): ("__getitem__",),
}
_IN_FULL: dict[Any, tuple[str, ...]] = {os.path: ("abspath", "realpath"), pathlib.Path: ("absolute", "resolve")}
_PLAIN = re.compile(r"[\w@%+=:,./-]+", re.ASCII)


class Look:
    """What the code that was watched looked at."""

    def __init__(self, own: Path) -> None:
        self._own = own.as_posix()
        self.outside = False
        """It looked at the disk outside of *own*, the folder it may write to, or at this computer."""
        self.in_full = False
        """It asked for a path from the root of the disk."""

    def note(self, place: Any) -> None:
        try:
            text = os.fsdecode(os.fspath(place)).replace("\\", "/")
        except TypeError:  # an open file by its number
            return
        if text != self._own and not text.startswith(f"{self._own}/"):
            self.outside = self.outside or not _imports()


def _imports() -> bool:
    """Whether the call comes from an import: a module is looked for the first time only, and says nothing of a command."""
    frame = sys._getframe(1)
    while frame is not None:
        if frame.f_code.co_filename.startswith("<frozen importlib"):
            return True
        frame = frame.f_back  # type: ignore[assignment]
    return False


# The look that is being taken, with its thread.
_taken: tuple[int, Look] | None = None
_hooked = False


def _told(event: str, details: tuple[Any, ...]) -> None:
    taken = _taken
    if taken is None or taken[0] != threading.get_ident():
        return
    if event in _TOLD_WITH_A_PLACE:
        taken[1].note(details[0] if details and details[0] is not None else ".")
    elif event in _TOLD:
        taken[1].outside = True


def _holders(node_class: Any) -> Iterable[ModuleType]:
    """The modules whose code renders *node_class*: a name one of them imported from ``os.path`` is its own."""
    own = {vars(owner).get("__module__") for owner in getattr(node_class, "__mro__", ())}
    found = {name: module for name in own if (module := sys.modules.get(str(name)))}
    folder = custom_folder_of(node_class)
    if folder is not None:
        # The helpers a person's own steps import.
        start = os.path.normcase(folder) + os.sep
        for name, module in list(sys.modules.items()):
            if os.path.normcase(str(getattr(module, "__file__", None) or "")).startswith(start):
                found[name] = module
    return [module for module in found.values() if isinstance(module, ModuleType)]


@contextmanager
def rendering(own: Path, node_class: Any = None) -> Iterator[Look]:
    """Watch what this thread looks at, and have paths written with slashes in it. Other threads notice nothing."""
    global _taken, _hooked
    look, thread = Look(own), threading.get_ident()
    replaced: list[tuple[Any, str, Any]] = []

    def standing_in(real: Callable[..., Any], tell: Callable[[Any], None]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            if threading.get_ident() == thread:
                tell(args[0] if args else kwargs.get("path", kwargs.get("filename", ".")))
            return real(*args, **kwargs)

        return call

    def about_the_computer(_asked: Any) -> None:
        look.outside = look.outside or not _imports()

    def in_full(_path: Any) -> None:
        look.in_full = True

    written = pathlib.PurePath.__str__

    def with_slashes(path: pathlib.PurePath) -> str:
        text = written(path)
        return text.replace("\\", "/") if threading.get_ident() == thread else text

    def replace(holder: Any, name: str, by: Any) -> None:
        replaced.append((holder, name, vars(holder)[name]))
        setattr(holder, name, by)

    with _ONE_AT_A_TIME:
        if not _hooked:
            sys.addaudithook(_told)
            _hooked = True
        around = _taken
        try:
            stand_ins: dict[Any, Any] = {}
            for functions, tell in ((_ASKS, look.note), (_ABOUT_THE_COMPUTER, about_the_computer), (_IN_FULL, in_full)):
                for holder, names in functions.items():
                    for name in names:
                        if name in vars(holder):
                            real = vars(holder)[name]
                            stand_ins[real] = standing_in(real, tell)
                            replace(holder, name, stand_ins[real])
            for module in _holders(node_class):
                if module in _ASKS:
                    continue
                for name, held in list(vars(module).items()):
                    if callable(held) and isinstance(held, _FUNCTIONS) and held in stand_ins:
                        replace(module, name, stand_ins[held])
            if os.name == "nt":
                setattr(pathlib.PureWindowsPath, "__str__", with_slashes)
            _taken = (thread, look)
            yield look
        finally:
            _taken = around
            if os.name == "nt":
                delattr(pathlib.PureWindowsPath, "__str__")
            for holder, name, real in reversed(replaced):
                setattr(holder, name, real)


_FUNCTIONS = (type(os.path.join), type(os.stat))


@contextmanager
def scratch_folder() -> Iterator[Path]:
    """An empty folder whose path needs no quotes in a shell, so that a command is quoted alike on every computer."""
    made: Path | None = None
    for around in (tempfile.gettempdir(), os.environ.get("PUBLIC"), os.environ.get("PROGRAMDATA"), os.path.abspath(os.sep)):
        if not around:
            continue
        try:
            made = Path(tempfile.mkdtemp(prefix="bionodulo-export-", dir=os.path.realpath(around)))
        except OSError:
            continue
        if _PLAIN.fullmatch(made.as_posix()):
            break
        made.rmdir()
        made = None
    if made is None:
        raise OSError("No folder for temporary files can be written to")
    try:
        yield made
    finally:
        shutil.rmtree(made, ignore_errors=True)


def _of_this_computer() -> re.Pattern[str]:
    import bionodulo

    places = {
        sys.executable, os.path.dirname(os.path.abspath(bionodulo.__file__)), os.getcwd(), os.path.expanduser("~"),
    }
    spelled = {
        text for place in places if len(place) > 3
        for text in (place, os.path.realpath(place), Path(place).as_posix())
    }
    return re.compile("|".join([*map(re.escape, sorted(spelled, key=len, reverse=True)), r"(?<!\w)[A-Za-z]:[\\/](?!/)"]))


class Relative:
    """Turns the places below *scratch* into paths from the folder a command works in."""

    def __init__(self, scratch: Path) -> None:
        self._scratch = scratch.as_posix()
        # The part of its name no other text has.
        self._tag = scratch.name.rpartition("-")[2]
        self._host = _of_this_computer()

    def written(self, text: str, working_folder: str) -> str | None:
        """*text* with paths from *working_folder* (itself relative to *scratch*); None when a place of this computer stays."""
        up = "/".join([".."] * len(working_folder.split("/"))) if working_folder else "."
        here = f"{self._scratch}/{working_folder}" if working_folder else self._scratch
        text = re.sub(rf"{re.escape(here)}/(?=[A-Za-z0-9_])", "", text)
        text = re.sub(rf"{re.escape(here)}(?![\w.-])", ".", text)
        text = re.sub(rf"{re.escape(self._scratch)}(?![\w.-])", up, text)
        return None if self._host.search(text) or self._tag in text else text

    def is_made_of_it(self, text: str) -> bool:
        """Whether *text* still holds a piece of the scratch folder: some steps make a name out of a whole path."""
        return self._tag in text.replace(self._scratch, "")


# The words bash and a plain sh read alike: bare ones and values in single quotes, with pipes, "&&" and files between them.
_READ_ALIKE = re.compile(r"(?:\s++|[\w@%:,./=-]++|'[^']*'|\|(?![|&])|&&|(?<!\S)2?>{1,2}(?![>&|(])|(?<!\S)<(?![<&>(])|(?<!\S)2>&1(?!\S))+")
# Commands that the shell does itself, in bash in another way or not at all in sh. What sets something holds for bash alone.
_OF_THE_SHELL = frozenset(
    "alias bg bind builtin caller cd command compgen complete coproc declare dirs disown echo enable eval exec exit export fc fg "
    "function getopts hash help history jobs kill let local logout mapfile popd printf pushd read readarray readonly "
    "return select set shift shopt source suspend test time times trap type typeset ulimit umask unalias unset until wait".split()
) | {"."}
_FIRST_WORD = re.compile(r"(?:\A|\||&&)\s*([^\s'|&]*)")


def shell_line(command: str | list[str]) -> tuple[str, bool]:
    """*command* for a POSIX sh, and whether it is several commands that have to be held together."""
    if not isinstance(command, str):
        return shlex.join(command), False
    # The engine gives a shell command to bash, so bash gets it here as well, unless sh is sure to read the same.
    first_words = _FIRST_WORD.findall(_IN_SINGLE_QUOTES.sub("''", command))
    if _READ_ALIKE.fullmatch(command) and not any(word in _OF_THE_SHELL or "=" in word for word in first_words):
        return command, True
    return f"bash -c {shlex.quote(command)}", False


_IN_SINGLE_QUOTES = re.compile(r"'[^']*'")
