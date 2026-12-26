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
    Packages the nodes name that hold no Python: another language, or a name
    that only brings in another package. Their new releases are not read.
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
from typing import Any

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
_OLDER_PYTHON = re.compile(r"\bPY2\b|\bnot \w*\.?PY3\b|version_info\S* (?:<=? \(?[23]|== \(?2)|TYPE_CHECKING")
_NEWER_PYTHON = re.compile(r"\bPY3\b|version_info")
_OLD_IMPORT = re.compile(r"^(?:import|from)[ \t]+([\w.]+)", re.M)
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

    An import inside a function runs later or never, and one in a ``try`` that
    catches its failure has another way. Of an ``if`` that asks for the version
    of Python only the branch for the newer one counts.
    """
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        # Written for Python 2: the lines that start with an import.
        names: Iterable[str] = _OLD_IMPORT.findall(source)
    else:
        names = _names(tree.body)
    return {name.split(".")[0] for name in names} & MODULES


def _names(body: list[ast.stmt]) -> Iterator[str]:
    for statement in body:
        match statement:
            case ast.Import():
                yield from (alias.name for alias in statement.names)
            case ast.ImportFrom(module=str() as module, level=0):
                yield module
            case ast.Try():
                caught = [ast.unparse(handler.type) if handler.type else "Exception" for handler in statement.handlers]
                if not any(_CAUGHT.search(text) for text in caught):
                    yield from _names(statement.body)
                yield from _names(statement.orelse)
                yield from _names(statement.finalbody)
            case ast.If():
                test = ast.unparse(statement.test)
                older = _OLDER_PYTHON.search(test)
                if not older:
                    yield from _names(statement.body)
                if older or not _NEWER_PYTHON.search(test):
                    yield from _names(statement.orelse)
            case ast.ClassDef() | ast.With() | ast.For() | ast.While():
                yield from _names(statement.body)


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
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        for member in archive:
            path = member.name.removeprefix("./")
            stream = archive.extractfile(member) if member.isfile() else None
            if stream is None or _NOT_THE_TOOL.search(path):
                continue
            if not path.endswith(".py"):
                first_line = stream.readline(1000)
                if not first_line.startswith(b"#!") or b"python" not in first_line:
                    continue
            yield re.sub(r"^(?:lib/python[\d.]+/)?site-packages/", "", path), stream.read().decode("utf-8", "replace")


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
