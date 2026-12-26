"""What a ``requirements.txt`` beside a custom step asks for and the app's Python lacks.

A custom step runs inside the app, so its Python packages have to be installed
where the app is. The file is read as pip reads it. A line that does not say
which package it brings (a folder, an address without a name) is passed over:
nothing can be said about it without fetching it.
"""
from __future__ import annotations

import codecs
import importlib.metadata
import importlib.util
import logging
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion

from bionodulo import __version__

logger = logging.getLogger(__name__)

REQUIREMENTS_FILE = "requirements.txt"

_COMMENT_RE = re.compile(r"(^|\s+)#.*$")
_INCLUDE_RE = re.compile(r"(?:-r|--requirement)(?:\s*=\s*|\s*)(?P<path>.+)")
_EDITABLE_RE = re.compile(r"(?:-e|--editable)(?:\s*=\s*|\s*)(?P<target>.+)")
_EGG_RE = re.compile(r"[#&]egg=(?P<name>[^&]+)")
_ENCODINGS = (
    (codecs.BOM_UTF8, "utf-8-sig"),
    (codecs.BOM_UTF16_LE, "utf-16"),
    (codecs.BOM_UTF16_BE, "utf-16"),
)


@dataclass(frozen=True)
class MissingRequirement:
    """A package that a requirement needs and the app's Python has not, or not in that version."""

    name: str
    wanted: str
    installed: str = ""


def missing_requirements(path: Path) -> list[MissingRequirement]:
    """The packages *path* asks for, on this computer, that the running Python does not have."""
    missing: dict[str, MissingRequirement] = {}
    for line in _requirement_lines(path, set()):
        requirement = _requirement_of(line)
        if requirement is None:
            continue
        try:
            for lack in _lacking(requirement, set()):
                missing.setdefault(canonicalize_name(lack.name), lack)
        except (InvalidVersion, UndefinedComparison, UndefinedEnvironmentName) as exc:
            logger.warning("%s: %s cannot be compared with what is installed: %s", path, requirement.name, exc)
    return list(missing.values())


def install_command(path: Path) -> str:
    """The command that installs *path* into the Python the app runs in."""
    # PowerShell takes a quoted program at the start of a line for a text.
    python = f'"{sys.executable}"' if " " in sys.executable else sys.executable
    if importlib.util.find_spec("pip") is not None:
        return f'{python} -m pip install -r "{path}"'
    # The desktop app makes its Python with uv, which leaves pip out.
    return f'uv pip install --python {python} -r "{path}"'


def _requirement_lines(path: Path, seen: set[Path]) -> Iterator[str]:
    """The lines of *path* and of the files it includes, without comments and options."""
    path = path.resolve()
    if path in seen:
        return
    seen.add(path)
    for line in _joined_lines(_decoded(path.read_bytes())):
        line = _COMMENT_RE.sub("", line).strip()
        if not line:
            continue
        include = _INCLUDE_RE.fullmatch(line)
        if include is not None:
            included = include["path"].strip("\"'")
            if "://" in included:
                continue
            try:
                yield from _requirement_lines(path.parent / included, seen)
            except OSError as exc:
                logger.warning("%s: %s cannot be read: %s", path, included, exc)
            continue
        editable = _EDITABLE_RE.fullmatch(line)
        if editable is not None:
            line = editable["target"]
        elif line.startswith("-"):
            continue
        # Options for one package stand behind it: "numpy==2.1 --hash=sha256:...".
        yield re.split(r"\s+-{1,2}[A-Za-z]", line, maxsplit=1)[0].strip()


def _decoded(content: bytes) -> str:
    # Windows PowerShell writes UTF-16 for "pip freeze > requirements.txt".
    for mark, encoding in _ENCODINGS:
        if content.startswith(mark):
            return content.decode(encoding, errors="replace")
    return content.decode("utf-8", errors="replace")


def _joined_lines(text: str) -> Iterator[str]:
    """The lines of *text*, one that ends with a backslash joined with the next, as pip joins them."""
    begun: list[str] = []
    for line in text.splitlines():
        is_comment = _COMMENT_RE.match(line) is not None
        if line.endswith("\\") and not is_comment:
            begun.append(line.rstrip("\\"))
            continue
        # The space keeps a comment behind a backslash a comment.
        yield "".join([*begun, f" {line}" if is_comment else line])
        begun = []
    if begun:
        yield "".join(begun)


def _requirement_of(line: str) -> Requirement | None:
    """The requirement *line* states, or None when it names no package."""
    try:
        return Requirement(line)
    except InvalidRequirement:
        pass
    egg = _EGG_RE.search(line)
    try:
        if egg is not None:
            return Requirement(egg["name"])
        file_name = re.split(r"[?#;\s]", line, maxsplit=1)[0].replace("\\", "/").rpartition("/")[2]
        return Requirement(parse_wheel_filename(file_name)[0])
    except (InvalidRequirement, InvalidWheelFilename, InvalidVersion):
        return None


def _lacking(requirement: Requirement, seen: set[tuple[str, str]], extra: str = "") -> Iterator[MissingRequirement]:
    """What *requirement* needs and this Python lacks: the package itself, or what one of its extras brings."""
    if requirement.marker is not None and not requirement.marker.evaluate({"extra": extra}):
        return
    # The text of an address may hold a password.
    wanted = requirement.name if requirement.url else f"{requirement.name}{requirement.specifier}"
    if canonicalize_name(requirement.name) == "bionodulo":
        # A checkout runs without being installed.
        installed: str | None = __version__
        needs: list[str] = []
    else:
        try:
            distribution = importlib.metadata.distribution(requirement.name)
        except importlib.metadata.PackageNotFoundError:
            yield MissingRequirement(requirement.name, wanted)
            return
        installed = distribution.version
        needs = distribution.requires or [] if requirement.extras else []
    if installed and not requirement.specifier.contains(installed, prereleases=True):
        yield MissingRequirement(requirement.name, wanted, installed)
        return
    for name in sorted(requirement.extras):
        if (key := (canonicalize_name(requirement.name), canonicalize_name(name))) in seen:
            continue
        seen.add(key)
        for text in needs:
            try:
                need = Requirement(text)
            except InvalidRequirement:
                continue
            # Without the extra it was installed together with the package.
            if need.marker is not None and not need.marker.evaluate({"extra": ""}):
                yield from _lacking(need, seen, name)
