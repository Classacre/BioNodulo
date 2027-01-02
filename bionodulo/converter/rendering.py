"""The command of a step as it is written for a pipeline, the same whatever computer the export is made on.

A node class writes its command with ``pathlib``, which on Windows writes
backslashes, and may look at the files it is given. :func:`rendering` lets a
class do its work on made-up places below one scratch folder and tells whether
it looked at the disk: what it found there would be of this computer and not of
the one that runs the pipeline.

Some questions have an answer that holds for the pipeline as well, when it asks
them again before the tool starts: is this file there, does it hold anything.
With *follow* such a question about a file of the workflow is answered as a run
would find it, and noted, so that the command can begin with the same question
(:mod:`bionodulo.converter.real_command`).

The look itself is not taken. A workflow may come from anybody, and on Windows
a question about a file on a share signs in there with the person's account. So
only the scratch folder and the program's own files are there for a class.
"""

from __future__ import annotations

import builtins
import errno
import io
import os
import pathlib
import posixpath
import re
import shlex
import shutil
import stat
import sys
import tempfile
import threading
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from bionodulo.nodes import packed_files
from bionodulo.nodes.command_node import _unprobed
from bionodulo.nodes.custom_nodes import custom_folder_of
from bionodulo.nodes.in_shell import ReadsAFile, watched_by

# One export at a time: the functions below stand in for those of the whole process.
_ONE_AT_A_TIME = threading.RLock()
# Python tells of these itself (sys.addaudithook), however a module got hold of the function.
_TOLD_WITH_A_PLACE = frozenset({
    "open", "os.listdir", "os.scandir", "glob.glob", "pathlib.Path.glob", "pathlib.Path.rglob", "sqlite3.connect",
    # A change outside of its own folder is one no pipeline would have.
    "os.chmod", "os.link", "os.mkdir", "os.remove", "os.rename", "os.rmdir", "os.symlink", "os.truncate", "os.utime",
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
}
_IN_FULL: dict[Any, tuple[str, ...]] = {os.path: ("abspath", "realpath"), pathlib.Path: ("absolute", "resolve")}
# A Path asks in another way in each version of Python, and a file is told of only when it is being opened.
_OPENS: dict[Any, tuple[str, ...]] = {
    builtins: ("open",), io: ("open",), pathlib.Path: ("exists", "is_dir", "is_file", "is_symlink", "lstat", "open", "stat"),
}
# What a question about a place nobody looks at is answered with; any other asks for something that is not there.
_NO = frozenset({"access", "exists", "is_dir", "is_file", "is_symlink", "isdir", "isfile", "islink", "ismount", "lexists"})
_PLAIN = re.compile(r"[\w@%+=:,./-]+", re.ASCII)
# The questions a shell can ask as well.
_QUESTIONS = {
    "exists": "there", "lexists": "there", "is_file": "file", "isfile": "file", "is_dir": "folder", "isdir": "folder",
    "getsize": "size", "stat": "stat", "access": "readable",
}
# What puts a file of the workflow into the step's own folder, each with the places of source and target in its arguments.
_PUTS: dict[Any, dict[str, tuple[int, int]]] = {
    os: {"link": (0, 1), "symlink": (0, 1)},
    shutil: {"copy": (0, 1), "copy2": (0, 1), "copyfile": (0, 1), "copytree": (0, 1)},
    pathlib.Path: {"hardlink_to": (1, 0), "symlink_to": (1, 0)},
}
# What gives a file another name.
_MOVES: dict[Any, tuple[str, ...]] = {
    os: ("rename", "replace"), shutil: ("move",), pathlib.Path: ("rename", "replace"),
}


@dataclass(frozen=True)
class Follow:
    """How the questions of a step about the files of the workflow are answered."""

    absent: frozenset[str] = frozenset()
    """Places that are not there, to see what the step makes of that."""
    packed_otherwise: frozenset[str] = frozenset()
    """Files that are packed with gzip although their name does not say so, or the other way round."""
    listed: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    """Folders whose files are all known, with their names: a step before has said what it leaves there."""
    unsure: frozenset[str] = frozenset()
    """Places that name several files by what they begin with: there need be none of just that name."""


@dataclass
class Asked:
    """What a step asked, and what it did with the files it was given."""

    questions: dict[tuple[bool, str, str], bool] = field(default_factory=dict)
    """(after the command, what, place) -> the answer. What is ``there``, ``file``, ``folder``, ``readable`` or ``filled``."""
    lists: dict[tuple[bool, str, str], tuple[str, ...]] = field(default_factory=dict)
    """(after the command, folder, pattern) -> the names found."""
    guessed: dict[str, None] = field(default_factory=dict)
    """Places nobody knows of before the run, taken to be there."""
    put: dict[str, str] = field(default_factory=dict)
    """Place in the step's own folder -> the file or folder that was linked or copied there."""
    packing: dict[str, str | None] = field(default_factory=dict)
    """How a file is packed, by its name."""
    whole: dict[str, bool] = field(default_factory=dict)
    """Packed files that have to be whole, and whether nothing may follow the packed data."""
    left_out: bool = False
    """A check of what a file holds was left out (:func:`bionodulo.nodes.in_shell.left_out_in_a_shell`)."""


class Look:
    """What the code that was watched looked at."""

    def __init__(self, own: Path, places: Iterable[str], around: Path | None = None, follow: Follow | None = None) -> None:
        self._own = f"{_spelled(str(own))}/"
        self._places = tuple(places)
        self._own_folder, self._around, self._follow = own.as_posix(), (around or own).as_posix(), follow
        self.asked = Asked()
        self.after = False
        """The command has ended: what the step asks now is about its results."""
        self.answering = False
        """The disk is asked on behalf of this look, and not by the step."""
        self.listed = dict(follow.listed) if follow else {}
        self.lenient = 0
        """How many checks are under way that are left out where they take more than a shell."""
        self._outside = False
        self.looked_at = ""
        """What it asked first that no pipeline can: a place, or a word about it."""
        self.in_full = False
        """It asked for a path from the root of the disk."""

    @property
    def outside(self) -> bool:
        """It looked at the disk outside of *own*, the folder it may write to, or at this computer."""
        return self._outside

    @outside.setter
    def outside(self, is_so: bool) -> None:
        if is_so and self.lenient:
            self.asked.left_out = True
            raise ReadsAFile
        self._outside = is_so

    def beyond(self, what: Any) -> None:
        """Note that the step asks for *what*, which only the computer that runs it has."""
        self.looked_at = self.looked_at or str(what)
        self.outside = True

    def may_be_asked(self, place: Any) -> bool:
        """Whether the disk is asked about *place* at all."""
        try:
            return f"{_spelled(os.fsdecode(os.fspath(place)))}/".startswith((self._own, *self._places))
        except TypeError:
            return True

    def note(self, place: Any) -> bool:
        """Note a question about *place*; returns whether the disk is asked."""
        if self.answering or place == "":  # Nowhere is anything there without a name.
            return True
        try:
            asked = f"{_spelled(os.fsdecode(os.fspath(place)))}/"
        except TypeError:  # an open file by its number
            return True
        if _imports() or asked.startswith(self._own) and not self._only_stands_for_it(asked):
            return True
        self.beyond(place)
        return asked.startswith(self._places)

    def _only_stands_for_it(self, asked: str) -> bool:
        """Whether *asked*, in the step's own folder, is a result, or a file put there, that only a run has."""
        return self._follow is not None and (
            self.after or any(asked.startswith(f"{_spelled(target)}/") for target in self.asked.put)
        )

    # -- questions that the pipeline can ask as well -------------------------

    def _followed(self, place: Any) -> str | None:
        """*place* as the workflow names it, when questions about it are followed."""
        if self._follow is None or self.answering or isinstance(place, int):
            return None
        try:
            # A command is also written with other characters in place of those that mean something to a shell.
            text = posixpath.normpath(_unprobed(os.fsdecode(os.fspath(place))).replace("\\", "/"))
        except TypeError:
            return None
        if not text.startswith(f"{self._around}/"):
            return None
        for target, source in () if self.after else self.asked.put.items():
            if text == target or text.startswith(f"{target}/"):
                return source + text[len(target):]
        own = text == self._own_folder or text.startswith(f"{self._own_folder}/")
        return None if own and not self.after else text

    def _here(self, text: str) -> bool | None:
        """Whether the file or folder *text* is there: None when nobody can know."""
        assert self._follow is not None
        if text in self._follow.absent:
            return False
        folder, _, name = text.rpartition("/")
        if folder in self.listed:
            return name in self.listed[folder]
        with self.by_itself():
            return True if os.path.lexists(text) and text not in self._follow.unsure else None

    @contextmanager
    def by_itself(self) -> Iterator[None]:
        """Ask the disk in this block on behalf of the look, and not for the step."""
        before, self.answering = self.answering, True
        try:
            yield
        finally:
            self.answering = before

    def is_folder(self, text: str) -> bool:
        with self.by_itself():
            return os.path.isdir(text)

    def answer(self, what: str, place: Any) -> Any:
        """The answer to a question about a file of the workflow, NotImplemented when it is none that can be followed."""
        text = self._followed(place)
        if text is None:
            return NotImplemented
        here = self._here(text)
        if here is None:
            if what == "folder":
                return NotImplemented
            self.asked.guessed[text] = None
        if here is False:
            if what in ("size", "stat"):
                raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(place))
            return self.noted(what, text, False)
        if what == "size":
            return NotImplemented if self.is_folder(text) else Size(self, text)
        if what == "stat":
            self.noted("there", text, True)
            return Status(self, text)
        return self.noted(what, text, what in ("there", "readable") or self.is_folder(text) == (what == "folder"))

    def noted(self, what: str, text: str, answer: bool) -> bool:
        self.asked.questions.setdefault((self.after, what, text), answer)
        return answer

    def names_in(self, folder: Any, pattern: str) -> list[str] | None:
        """The names in *folder* that fit *pattern*, None when nobody can know them before the run."""
        text = self._followed(folder)
        if text is None or text not in self.listed or not re.fullmatch(r"\*[\w.-]+", pattern):
            return None
        names = sorted(name for name in self.listed[text] if name.endswith(pattern[1:]))
        self.asked.lists[(self.after, text, pattern)] = tuple(names)
        return names

    def put(self, source: Any, target: Any, name: str) -> bool:
        """Note that *source* is linked or copied to *target*; returns whether it was no more than that."""
        given, text = self._followed(source), posixpath.normpath(str(target).replace("\\", "/"))
        if given is None or self.after or not text.startswith(f"{self._own_folder}/"):
            return False
        here = self._here(given)
        if here is False:
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), given)
        if here is None:
            self.asked.guessed[given] = None
        self.noted("there", given, True)
        with self.by_itself():
            folder = os.path.isdir(given)
            if name in ("copy", "copy2") and os.path.isdir(text):
                text = f"{text}/{posixpath.basename(given)}"
            if os.path.lexists(text) and (folder or name not in ("copy", "copy2", "copyfile")):
                # Into a folder that is there, or over a file: not one file at one place any more.
                return False
            if folder:
                os.mkdir(text)
            else:
                Path(text).write_bytes(b".")
        self.asked.put[text] = given
        return True

    def moved(self, source: Any, target: Any) -> bool:
        """Note that a file that was put into the step's folder gets another name there; returns whether it was one."""
        old, new = (posixpath.normpath(str(place).replace("\\", "/")) for place in (source, target))
        if old not in self.asked.put or self.after or not new.startswith(f"{self._own_folder}/") or self.is_folder(new):
            return False
        with self.by_itself():
            os.replace(old, new)
        self.asked.put[new] = self.asked.put.pop(old)
        return True

    def packing(self, place: Any) -> Any:
        """How a file is packed, as its name says it; NotImplemented when that cannot be followed."""
        text = self._followed(place)
        if text is None or self._here(text) is not True or self.is_folder(text):
            return NotImplemented
        ending = posixpath.splitext(text.lower())[1]
        if ending in _PACKED_OTHERWISE:
            return NotImplemented
        packing = "gzip" if (ending in _PACKED) != (text in (self._follow or Follow()).packed_otherwise) else None
        self.asked.packing[text] = packing
        return packing

    def whole(self, paths: Iterable[Any], nothing_behind: bool) -> bool:
        """Note that the packed ones of *paths* have to be whole; returns whether the command can see to it."""
        texts = [self._followed(path) for path in paths]
        if None in texts or any(posixpath.splitext(str(text).lower())[1] in _PACKED_OTHERWISE for text in texts):
            return False
        for text in texts:
            self.asked.whole[str(text)] = nothing_behind or self.asked.whole.get(str(text), False)
        return True


_PACKED = frozenset({".gz", ".bgz", ".tgz", ".bam"})
# A shell may lack the program that tells whether such a file is whole.
_PACKED_OTHERWISE = frozenset({".bz2", ".tbz2", ".xz", ".txz", ".zst"})


class Size(int):
    """The size of a file that only the pipeline has. It can be asked whether it is 0, as ``test -s`` does."""

    _look: Look
    _place: str

    def __new__(cls, look: Look, place: str) -> Size:
        size = super().__new__(cls, 1)
        size._look, size._place = look, place
        return size

    def _filled(self) -> None:
        self._look.noted("filled", self._place, True)


def _asks_for_a_size() -> None:
    """Have each operation on a :class:`Size` say what it asks."""
    filled = {("__eq__", 0), ("__ne__", 0), ("__gt__", 0), ("__ge__", 1), ("__lt__", 1), ("__le__", 0), ("__bool__", None)}

    def asking(name: str) -> Callable[..., Any]:
        real = getattr(int, name)

        def call(self: Size, *others: Any) -> Any:
            other = others[0] if others else None
            if (name, other) in filled and type(other) in (int, type(None)):
                self._filled()
            else:
                # Another number than here decides in the pipeline.
                self._look.beyond(f"the size of {self._place}")
            return real(self, *others)

        return call

    for name, held in vars(int).items():
        if name.startswith("__") and callable(held) and name not in ("__new__", "__getattribute__", "__getnewargs__"):
            setattr(Size, name, asking(name))


_asks_for_a_size()


class Status:
    """What ``stat`` says of a file that only the pipeline has."""

    def __init__(self, look: Look, place: str) -> None:
        self._look, self._place = look, place

    @property
    def st_size(self) -> int:
        if self._look.is_folder(self._place):
            self._look.beyond(f"the size of {self._place}")
            return 1
        return Size(self._look, self._place)

    @property
    def st_mode(self) -> int:
        folder = self._look.is_folder(self._place)
        self._look.noted("folder" if folder else "file", self._place, True)
        return stat.S_IFDIR | 0o755 if folder else stat.S_IFREG | 0o644

    def __getattr__(self, name: str) -> Any:
        self._look.beyond(f"{name} of {self._place}")
        return getattr(os.stat_result((0,) * 10), name)


def _spelled(place: str) -> str:
    return posixpath.normpath(os.path.normcase(place).replace("\\", "/"))


def _may_be_read(node_class: Any) -> Iterator[str]:
    """The folders whose files say the same whatever a workflow holds: those of Python, of the app and of a person's step."""
    import bionodulo

    for folder in (*bionodulo.__path__, sys.prefix, sys.base_prefix, custom_folder_of(node_class)):
        if folder:
            yield f"{_spelled(str(folder))}/"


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
    if taken is None or taken[0] != threading.get_ident() or taken[1].answering:
        return
    if event in _TOLD_WITH_A_PLACE:
        place = details[0] if details and details[0] is not None else "."
        if not taken[1].note(place):
            raise _not_there(place)
    elif event in _TOLD:
        taken[1].beyond(event)
        raise PermissionError("An export starts no program and asks no other computer")


def _watch_the_environment() -> None:
    """Have a look told of each variable that is read.

    Once and for good: Python keeps what it knows of ``[]`` of a class, and
    after a thousand changes to one class it no longer notices the next.
    """
    environment = type(os.environ)
    read = environment.__getitem__

    def reading(self: Any, name: Any) -> Any:
        taken = _taken
        if taken is not None and taken[0] == threading.get_ident() and not taken[1].answering and not _imports():
            taken[1].beyond(f"the environment variable {name}")
        return read(self, name)

    setattr(environment, "__getitem__", reading)


def _not_there(place: Any) -> OSError:
    return FileNotFoundError(errno.ENOENT, "An export looks at no file of the workflow", str(place))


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
def rendering(
    own: Path, node_class: Any = None, *, within: Path | None = None, follow: Follow | None = None,
) -> Iterator[Look]:
    """Watch what this thread looks at, and have paths written with slashes in it. Other threads notice nothing.

    *own* is the folder the class may write to, *within* the one around it with
    what stands for the files of the person and for what the steps before have
    left. With *follow* questions about these are answered (:class:`Follow`).
    """
    global _taken, _hooked
    places = [f"{_spelled(str(within or own))}/", *_may_be_read(node_class)]
    look, thread = Look(own, places, within, follow), threading.get_ident()
    replaced: list[tuple[Any, str, Any]] = []

    def standing_in(
        real: Callable[..., Any], tell: Callable[[Any], bool], instead: Callable[[Any], Any], what: str | None = None,
    ) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            if threading.get_ident() == thread and not look.answering:
                asked = args[0] if args else kwargs.get("path", kwargs.get("filename", kwargs.get("file", ".")))
                if what is not None and kwargs.get("follow_symlinks", True) and (what != "readable" or args[1:] == (os.R_OK,)):
                    answer = look.answer(what, asked)
                    if answer is not NotImplemented:
                        return answer
                if not tell(asked):
                    return instead(asked)
                if tell is in_full:
                    # Each folder on the way is asked where it leads, which is no news of what lies there.
                    with look.by_itself():
                        return real(*args, **kwargs)
            return real(*args, **kwargs)

        return call

    def about_the_computer(_asked: Any) -> bool:
        if not _imports():
            look.beyond("the cores of the computer")
        return True

    def in_full(path: Any) -> bool:
        look.in_full = True
        return look.may_be_asked(path)

    def putting(real: Callable[..., Any], name: str, source: int, target: int) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            if threading.get_ident() == thread and not look.answering and len(args) > 1:
                if look.put(args[source], args[target], name):
                    return args[target]
                look.beyond(f"{args[source]} put at {args[target]}")
                raise _not_there(args[source])
            return real(*args, **kwargs)

        return call

    def moving(real: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kwargs: Any) -> Any:
            if threading.get_ident() == thread and not look.answering and len(args) > 1 and look.moved(*args[:2]):
                return args[1]
            return real(*args, **kwargs)

        return call

    def listing(real: Callable[..., Any]) -> Callable[..., Any]:
        def call(folder: Any, pattern: Any, *args: Any, **kwargs: Any) -> Any:
            names = look.names_in(folder, str(pattern)) if threading.get_ident() == thread and not (args or kwargs) else None
            return real(folder, pattern, *args, **kwargs) if names is None else (folder / name for name in names)

        return call

    def packing_of(path: Path) -> str | None:
        found = look.packing(path) if threading.get_ident() == thread else NotImplemented
        return packed_files.packing_of(path) if found is NotImplemented else found

    def require_whole(paths: Any, *, nothing_behind: bool = False) -> None:
        if threading.get_ident() != thread or not look.whole(paths, nothing_behind):
            packed_files.require_whole(paths, nothing_behind=nothing_behind)

    def no(_path: Any) -> bool:
        return False

    def missing(path: Any) -> Any:
        raise _not_there(path)

    # By the text alone: where a link leads is a question to the disk.
    full = os.path.abspath

    def joined(path: Any) -> Any:
        text = full(path)
        return type(path)(text) if isinstance(path, pathlib.Path) else text.replace("\\", "/") if os.name == "nt" else text

    written = pathlib.PurePath.__str__

    def with_slashes(path: pathlib.PurePath) -> str:
        text = written(path)
        return text.replace("\\", "/") if threading.get_ident() == thread else text

    def replace(holder: Any, name: str, by: Any) -> None:
        # None for a method that Path inherits, as some do in some versions of Python.
        replaced.append((holder, name, vars(holder).get(name)))
        setattr(holder, name, by)

    with _ONE_AT_A_TIME:
        if not _hooked:
            sys.addaudithook(_told)
            _watch_the_environment()
            _hooked = True
        around = _taken
        try:
            stand_ins: dict[Any, Any] = {}
            for functions, tell in (
                (_ASKS, look.note), (_OPENS, look.note), (_ABOUT_THE_COMPUTER, about_the_computer), (_IN_FULL, in_full),
            ):
                for holder, names in functions.items():
                    for name in names:
                        if hasattr(holder, name):
                            real = vars(holder).get(name) or getattr(holder, name)
                            instead = joined if functions is _IN_FULL else no if name in _NO else missing
                            what = _QUESTIONS.get(name) if functions in (_ASKS, _OPENS) else None
                            stand_ins[real] = standing_in(real, tell, instead, what)
                            replace(holder, name, stand_ins[real])
            if follow is not None:
                for holder, puts in _PUTS.items():
                    for name, order in puts.items():
                        real = vars(holder)[name]
                        stand_ins[real] = putting(real, name, *order)
                        replace(holder, name, stand_ins[real])
                for holder, names in _MOVES.items():
                    for name in names:
                        replace(holder, name, moving(vars(holder)[name]))
                replace(pathlib.Path, "glob", listing(vars(pathlib.Path)["glob"]))
                for module in [module for name, module in sys.modules.items() if name.startswith("bionodulo.nodes.")]:
                    for name, real, instead in (
                        ("packing_of", packed_files.packing_of, packing_of),
                        ("require_whole", packed_files.require_whole, require_whole),
                    ):
                        if module is not packed_files and vars(module).get(name) is real:
                            replace(module, name, instead)
            for module in _holders(node_class):
                if module in _ASKS:
                    continue
                for name, held in list(vars(module).items()):
                    if callable(held) and isinstance(held, _FUNCTIONS) and held in stand_ins:
                        replace(module, name, stand_ins[held])
            if os.name == "nt":
                setattr(pathlib.PureWindowsPath, "__str__", with_slashes)
            _taken = (thread, look)
            with watched_by(look if follow is not None else None):
                yield look
        finally:
            _taken = around
            if os.name == "nt":
                delattr(pathlib.PureWindowsPath, "__str__")
            for holder, name, real in reversed(replaced):
                setattr(holder, name, real) if real is not None else delattr(holder, name)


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


# What the path of the pipeline's folder may be where it is put into a text that a program reads.
ANY_PATH, PATH_WITHOUT_QUOTES, PLAIN_PATH = range(3)


class Relative:
    """Turns the places below *scratch* into paths from the folder a command works in."""

    def __init__(self, scratch: Path) -> None:
        self._scratch = scratch.as_posix()
        # The part of its name no other text has.
        self._tag = scratch.name.rpartition("-")[2]
        self._host = _of_this_computer()
        # As a class writes it that takes no care: os.path on Windows, and what json.dumps makes of that.
        self._with_backslashes = re.compile(r"[\\/]+".join(map(re.escape, self._scratch.split("/"))) + r"[^\s\"'|;&<>]*")

    def _with_slashes(self, text: str) -> str:
        return self._with_backslashes.sub(lambda path: re.sub(r"\\+", "/", path[0]), text) if os.name == "nt" else text

    def written(self, text: str, working_folder: str) -> str | None:
        """*text* with paths from *working_folder* (itself relative to *scratch*); None when a place of this computer stays."""
        text = self._with_slashes(text)
        up = "/".join([".."] * len(working_folder.split("/"))) if working_folder else "."
        here = f"{self._scratch}/{working_folder}" if working_folder else self._scratch
        text = re.sub(rf"{re.escape(here)}/(?=[A-Za-z0-9_])", "", text)
        text = re.sub(rf"{re.escape(here)}(?![\w.-])", ".", text)
        text = re.sub(rf"{re.escape(self._scratch)}(?![\w.-])", up, text)
        return None if self._host.search(text) or self._tag in text else text

    def in_full(self, text: str, *, read_by_a_shell: bool = False) -> tuple[str, int] | None:
        """*text* as one word of a shell in which each place starts from the root of the disk.

        ``$here`` stands for the pipeline's folder there. Comes with what the
        path of that folder may not hold (:data:`ANY_PATH` and the others),
        because it is put into the midst of *text* as it is; None when a place
        of this computer stays.
        """
        text = self._with_slashes(text)
        pieces = re.split(rf"{re.escape(self._scratch)}(?![\w.-])", text)
        if any(self._host.search(piece) or self._tag in piece for piece in pieces):
            return None
        word = '"$here"'.join(shlex.quote(piece) if piece else "" for piece in pieces)
        place = rf"{re.escape(self._scratch)}(?![\w.-])"
        # One argument of a program, and not a line of code among them.
        argument = rf"[\w.+-]*[=:,]?(?:\w+:/*)?{place}[^\n;|&()<>{{}}\"'`$]*"
        if len(pieces) == 1 or not read_by_a_shell and (not re.search(r"\s", text) or re.fullmatch(argument, text)):
            return word or "''", ANY_PATH
        between_quotes = rf"([\"'])(?:\w+:/*)?{place}[^\"'\n]*\1|(?m:^|(?<=\t)){place}[^\t\n\"']*(?m:(?=\t)|$)"
        rest = re.sub(between_quotes, "", text)
        return word, PLAIN_PATH if re.search(place, rest) else PATH_WITHOUT_QUOTES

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
