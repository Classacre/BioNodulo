"""Which tools written in Python need a module that Python no longer has?

Python 3.12 dropped distutils, and setuptools 81 dropped pkg_resources. A tool
that imports one of them when it starts stops at its first run, and the solver
cannot see that: the package of the tool does not ask for the module.

``tests/fixtures/python_tool_imports.json`` says for each release of each
package the nodes name which of these modules it needs. This file holds what
``scripts/check_node_environments.py`` does with that record every week: it
compares the record with the environments the solver gives, and reads the
source of each release nobody has read yet.

The record:

``tools``
    Package, version, and the modules that version needs, each with the file
    that imports it. A need of one of its libraries counts as its own.
``not_started``
    Package and files, or folders, that import such a module but that no step
    starts, each with the reason.
``without_python``
    Packages the nodes name that were opened and hold no Python: another
    language, or a name that only brings in another package. Their new releases
    are not read.
"""
from __future__ import annotations

import ast
import bz2
import io
import json
import re
import tarfile
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import IO, Any

import httpx
from packaging.version import Version

# The first Python without each module. Setuptools brings back distutils only.
LEFT_PYTHON: dict[str, tuple[int, int]] = {
    **dict.fromkeys(("formatter", "parser", "symbol"), (3, 10)),
    "binhex": (3, 11),
    **dict.fromkeys(("asynchat", "asyncore", "distutils", "imp", "smtpd"), (3, 12)),
    **dict.fromkeys(
        (
            "aifc", "audioop", "cgi", "cgitb", "chunk", "crypt", "imghdr", "lib2to3", "mailcap", "nis", "nntplib",
            "ossaudiodev", "pipes", "sndhdr", "spwd", "sunau", "telnetlib", "uu", "xdrlib",
        ),
        (3, 13),
    ),
    **dict.fromkeys(("sre_compile", "sre_constants", "sre_parse"), (3, 15)),
}
FIRST_SETUPTOOLS_WITHOUT_PKG_RESOURCES = 81
MODULES = frozenset({*LEFT_PYTHON, "pkg_resources", "setuptools"})

_CAUGHT = re.compile(r"\b(?:ImportError|ModuleNotFoundError|Exception|BaseException)\b")
# The test of an ``if`` whose first branch is for an older Python, or for a type checker.
_OLDER_PYTHON = re.compile(r"\b_?PY2\b|\bnot \w*\.?PY3\b|version_info\S* (?:<=? \(?[23]|== \(?2)|TYPE_CHECKING")
_NEWER_PYTHON = re.compile(r"\b_?PY3\b|version_info")
# Source for Python 2 is read line by line. A line that starts at the margin and
# opens no block runs at the start.
_OLD_LINE = re.compile(r"^(?!(?:class|def|elif|else|except|finally|for|if|try|while|with)\b)[\w@].*", re.M)
_OLD_IMPORT = re.compile(r"from[ \t]+([\w.]+)|import[ \t]+(.+)")
_OLD_CALL = re.compile(r"""\b(?:__import__|import_module)\([ \t]*["']([\w.]+)["']""")
# Files of a package that no step starts and no tool loads.
_NOT_THE_TOOL = re.compile(r"(?:^|/)(?:tests?|testing|examples?|docs?|info|etc)/|(?:^|/)(?:setup|conftest|test_\w+)\.py$")


@dataclass(frozen=True)
class Installed:
    """The packages one environment holds: file address by package name."""

    urls: Mapping[str, str] = field(default_factory=dict)

    def version(self, package: str) -> str | None:
        url = self.urls.get(package)
        return None if url is None else split_file_name(url)[1]

    def lacks(self, module: str) -> bool:
        """Does an import of *module* fail in this environment?"""
        setuptools = self.version("setuptools")
        if module == "setuptools":
            return setuptools is None
        if module == "pkg_resources":
            return setuptools is None or Version(setuptools).major >= FIRST_SETUPTOOLS_WITHOUT_PKG_RESOURCES
        python = self.version("python")
        if python is None or Version(python).release[:2] < LEFT_PYTHON[module]:
            return False
        return module != "distutils" or setuptools is None


def split_file_name(url: str) -> tuple[str, str]:
    """Name and version of the conda package at *url*."""
    file_name = url.rsplit("/", 1)[-1]
    name, version, _build = re.sub(r"\.(?:conda|tar\.bz2)$", "", file_name).rsplit("-", 2)
    return name, version


def urls_of_lock(text: str) -> dict[str, str]:
    """The address of every package of a ``pixi.lock``, by package name."""
    return {split_file_name(url)[0]: url for url in re.findall(r"^\s*- conda: (\S+)", text, re.M)}


def modules_at_start(source: str) -> set[str]:
    """Those of ``MODULES`` that running *source* imports without another way.

    ``__import__("name")`` and ``import_module("name")`` count as imports: the
    start scripts and shared folders that old releases of setuptools made have
    no other. An import inside a function runs later or never, and one in a
    ``try`` that catches its failure has another way. Of an ``if`` that asks
    for the version of Python only the branch for the newer one counts.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        names = _names_in_python_2(source)
    else:
        names = _names(tree)
    return {name.split(".")[0] for name in names} & MODULES


def _names(tree: ast.AST) -> Iterator[str]:
    waiting: list[ast.AST] = [tree]
    while waiting:
        node = waiting.pop()
        match node:
            case ast.Import():
                yield from (alias.name for alias in node.names)
            case ast.ImportFrom(module=str() as module, level=0):
                yield module
            case ast.Try() | ast.TryStar():
                caught = [ast.unparse(handler.type) if handler.type else "Exception" for handler in node.handlers]
                if not any(_CAUGHT.search(text) for text in caught):
                    waiting += node.body
                waiting += node.orelse + node.finalbody
            case ast.If() | ast.IfExp():
                test = ast.unparse(node.test)
                older = _OLDER_PYTHON.search(test)
                waiting.append(node.test)
                if not older:
                    waiting += node.body if isinstance(node, ast.If) else [node.body]
                if older or not _NEWER_PYTHON.search(test):
                    waiting += node.orelse if isinstance(node, ast.If) else [node.orelse]
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                waiting += [*node.decorator_list, node.args]
            case ast.Lambda():
                waiting.append(node.args)
            case _:
                if isinstance(node, ast.Call) and (called := _name_in_call(node)):
                    yield called
                waiting += ast.iter_child_nodes(node)


def _name_in_call(call: ast.Call) -> str | None:
    """The module that ``__import__`` or ``import_module`` loads, when the call spells it out."""
    match call.func, call.args:
        case ast.Name(id=function) | ast.Attribute(attr=function), [ast.Constant(value=str() as module), *_]:
            return module if function in ("__import__", "import_module") else None
    return None


def _names_in_python_2(source: str) -> Iterator[str]:
    for line in _OLD_LINE.findall(source):
        if found := _OLD_IMPORT.match(line):
            module, modules = found.groups()
            yield from [module] if module else (words[0] for part in modules.split(",") if (words := part.split()))
        else:
            yield from _OLD_CALL.findall(line.split("lambda")[0])


def read_package(url: str) -> dict[str, set[str]] | None:
    """Download the package at *url* and read it: the files that need a module, by module.

    ``None`` for a package that holds no Python. Nothing of it is run or
    written to the disk.
    """
    response = httpx.get(url, follow_redirects=True, timeout=120)
    response.raise_for_status()
    found: dict[str, set[str]] = {}
    any_python = False
    for name, content in python_files(url, response.content):
        any_python = True
        for module in modules_at_start(content):
            found.setdefault(module, set()).add(name)
    return found if any_python else None


def python_files(file_name: str, content: bytes) -> Iterator[tuple[str, str]]:
    """The Python text of a conda package, by path, without its tests and set-up files."""
    if file_name.endswith(".conda"):
        import zstandard

        with zipfile.ZipFile(io.BytesIO(content)) as outer:
            inner = next(name for name in outer.namelist() if name.startswith("pkg-"))
            packed = zstandard.ZstdDecompressor(max_window_size=2**31).stream_reader(outer.read(inner))
            data = packed.read()
    else:
        data = bz2.decompress(content)
    for path, stream in _members(data):
        if not _NOT_THE_TOOL.search(path) and (path.endswith(".py") or _is_python_script(stream)):
            stream.seek(0)
            yield re.sub(r"^(?:lib/python[\d.]+/)?site-packages/", "", path), stream.read().decode("utf-8", "replace")


def _members(data: bytes) -> Iterator[tuple[str, IO[bytes]]]:
    """The files of an unpacked conda package, and those inside a zipped egg, which Python imports from as it is."""
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            stream = archive.extractfile(member) if member.isfile() else None
            if stream is None:
                continue
            path = member.name.removeprefix("./")
            if path.endswith(".egg") and zipfile.is_zipfile(stream):
                with zipfile.ZipFile(stream) as egg:
                    for name in egg.namelist():
                        yield f"{path}/{name}", io.BytesIO(egg.read(name))
            else:
                stream.seek(0)
                yield path, stream


def _is_python_script(stream: IO[bytes]) -> bool:
    """Does the file start Python? An address too long for the first line stands in the second, behind ``/bin/sh``."""
    first, second = stream.readline(1000), stream.readline(1000)
    return first.startswith(b"#!") and (b"python" in first or second.startswith(b"'''exec'"))


@dataclass
class Outcome:
    """What the check says about the tools: its lines, whether a tool lacks a module, whether one was not read."""

    lines: list[str] = field(default_factory=list)
    missing: bool = False
    unread: bool = False


def compare(
    record: dict[str, Any],
    environments: Iterable[tuple[Iterable[str], Iterable[str]]],
    read: Callable[[str], dict[str, set[str]] | None],
) -> Outcome:
    """Does every environment hold what its Python tools import when they start?

    *environments* are the names of the steps and the addresses of the
    packages of each environment. A release the record does not know is read
    and added to *record*.
    """
    outcome = Outcome()
    tools, not_started, others = record["tools"], record["not_started"], set(record["without_python"])
    unreadable: set[str] = set()
    lacking: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    for steps, urls in environments:
        installed = Installed({split_file_name(url)[0]: url for url in urls})
        for package, url in installed.urls.items():
            if package in ("python", "setuptools") or package in others or url in unreadable:
                continue
            version = split_file_name(url)[1]
            if version not in tools.get(package, {}):
                try:
                    found = read(url)
                except (httpx.HTTPError, ImportError, OSError) as error:
                    unreadable.add(url)
                    outcome.unread = True
                    outcome.lines.append(f"{package} {version} is new and could not be read: {error}")
                    continue
                if found is None and package not in tools:
                    others.add(package)
                    continue
                ignored = tuple(not_started.get(package, {}))
                needs = {
                    module: min(started)
                    for module, files in sorted((found or {}).items())
                    if (started := [file for file in files if not file.startswith(ignored)])
                }
                tools.setdefault(package, {})[version] = needs
            for module in tools[package][version]:
                if installed.lacks(module):
                    lacking[package, version, module].update(steps)
    record["without_python"] = sorted(others)
    for (package, version, module), steps in sorted(lacking.items()):
        outcome.missing = True
        outcome.lines.append(
            f"{package} {version} imports {module} when it starts ({tools[package][version][module]}), "
            f"and its environment does not have it: {', '.join(sorted(steps))}"
        )
    return outcome


def read_record(path: Path) -> dict[str, Any]:
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return document


def write_record(path: Path, record: Mapping[str, Any], today: date) -> None:
    document = {**record, "checked": today.isoformat(), "tools": dict(sorted(record["tools"].items()))}
    path.write_text(json.dumps(document, indent=1) + "\n", encoding="utf-8", newline="\n")
