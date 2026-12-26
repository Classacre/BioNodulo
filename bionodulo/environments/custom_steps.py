"""The packages and versions a person's own step names, and whether they fit the workflow.

The versions a builtin step names were compared with the app's tables when it
was written, so ``constants`` and ``tool_versions`` decide what it runs with.
Nobody did that for a step somebody writes for themselves: a version it names
is kept, and where it cannot be kept beside the other steps of the workflow
the plan refuses, by the name of the step and the package.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import zip_longest
from typing import Any

from bionodulo.environments.constants import normalize_conda_package

_NAME = r"[A-Za-z0-9_][A-Za-z0-9_.+-]*"
_OPERATOR = r"==|>=|<=|!=|~=|=|<|>"
_VERSION = r"[A-Za-z0-9_][A-Za-z0-9_.+-]*\*?|\*"
_CLAUSE_RE = re.compile(rf"(?P<operator>{_OPERATOR})?\s*(?P<version>{_VERSION})")
# "samtools", "samtools==1.20", "samtools 1.20", "bioconda::samtools>=1.20,<2".
# A version without an operator starts with a digit, or a sentence of two words
# would be a package and its version.
_STATEMENT_RE = re.compile(
    rf"(?:(?:bioconda|conda-forge)::)?(?P<name>{_NAME}?)\s*"
    rf"(?P<versions>(?:(?:{_OPERATOR})\s*|(?<=\s)(?=[0-9*]))(?:{_VERSION})"
    rf"(?:\s*,\s*(?:{_OPERATOR})\s*(?:{_VERSION}))*)?"
)

# The fields besides REQUIRED_CONDA_PACKAGES in which a step names versions: the
# text fields hold statements, separated by ";" or as a list, the map package
# to version. ENVIRONMENT["package_constraints"] is a second map.
_TEXT_FIELDS = ("PACKAGE_CONSTRAINTS", "PACKAGE_CONSTRAINT", "BIOCONDA_CONSTRAINT")
_MAP_FIELD = "CONDA_PACKAGE_CONSTRAINTS"


@dataclass(frozen=True)
class NamedVersion:
    """The version one environment of a plan holds a package at because a custom step names it."""

    environment: str
    package: str
    spec: str
    # Says who asked, for a message; the same version named by another step is
    # the same environment.
    steps: tuple[str, ...] = field(default=(), compare=False)


def is_custom_step(node_class: Any | None) -> bool:
    """Whether *node_class* was written outside the app: every class of the app lives in the ``bionodulo`` package."""
    return node_class is not None and not str(getattr(node_class, "__module__", "")).startswith("bionodulo.")


def packages_a_step_names(node_class: Any) -> tuple[tuple[str, ...], dict[str, str]]:
    """The packages of ``REQUIRED_CONDA_PACKAGES`` of a custom step, in order, and the versions it names.

    The versions are conda specifications (``==1.20``, ``1.20.*``,
    ``>=1.2,<2``) by package name, of every field that may hold one. Raises
    ``ValueError`` for an entry of ``REQUIRED_CONDA_PACKAGES`` that is no
    package, because leaving it out would leave out a tool.
    """
    listed: list[str] = []
    named: dict[str, list[str]] = {}
    declared = getattr(node_class, "REQUIRED_CONDA_PACKAGES", None) or ()
    for entry in [declared] if isinstance(declared, str) else declared:
        text = str(entry or "").strip()
        if not text:
            continue
        statement = _read_statement(text)
        if statement is None:
            raise ValueError(
                f"Custom step '{_type_of(node_class)}': REQUIRED_CONDA_PACKAGES: {text!r} is not a conda package. "
                "Write its name, or its name and version, for example 'samtools==1.23.1'."
            )
        package, spec = statement
        listed.append(package)
        if spec:
            named.setdefault(package, []).append(spec)
    for _field, text, statement in _other_statements(node_class):
        if statement is not None and statement[1]:
            named.setdefault(statement[0], []).append(statement[1])
    versions = {
        # The same version is often written in two fields.
        package: ",".join(dict.fromkeys(clause for spec in specs for clause in spec.split(",") if clause != "*"))
        for package, specs in named.items()
    }
    return tuple(listed), {package: spec for package, spec in versions.items() if spec}


def unread_versions(node_class: Any) -> list[str]:
    """What stands in a version field of a custom step and names no version, as ``FIELD: text``."""
    return [
        f"{field_name}: {text}"
        for field_name, text, statement in _other_statements(node_class)
        if statement is None or not statement[1]
    ]


def agreed_version(
    package: str,
    shared: str,
    named: Sequence[tuple[str, str]],
    needed_by: str | None = None,
) -> str | None:
    """The version of *package* that serves everybody in one environment, or ``None`` for the app's own.

    *shared* is the specification of the app's tables (``*`` for a package
    they do not hold), *named* what each custom step names, by step, and
    *needed_by* a builtin step that runs the package too and was written for
    *shared*. Raises ``ValueError`` naming the step and the package when no
    version serves them all.
    """
    exact = sorted(
        (version, step) for step, spec in named for version in [_exact_version(spec)] if version is not None
    )
    if exact:
        version, step = exact[0]
        for other, spec in named:
            if not _allows(spec, version):
                raise _conflict(package, step, version, other, spec)
        if needed_by is not None and not _allows(shared, version):
            raise _conflict(package, step, version, needed_by, shared)
        shared_version = _exact_version(shared)
        if shared_version is not None and _compare(shared_version, version) == 0:
            return None
        return f"=={version}"
    shared_version = _exact_version(shared)
    if shared_version is not None:
        refused = [(step, spec) for step, spec in named if not _allows(spec, shared_version)]
        if not refused:
            return None
        if needed_by is not None:
            step, spec = refused[0]
            raise _conflict(package, step, spec, needed_by, shared)
    clauses = {clause for _step, spec in named for clause in spec.split(",")}
    if needed_by is not None and shared != "*":
        clauses.update(shared.split(","))
    combined = ",".join(sorted(clauses))
    return None if combined == shared else combined


def named_versions_note(named: Iterable[NamedVersion]) -> str:
    """The sentence a failed solve gets for the versions custom steps brought, or ``""`` without any."""
    parts = [f"{version.package} {version.spec} (step {', '.join(version.steps)})" for version in named]
    if not parts:
        return ""
    return (
        f"Your own steps name these versions: {', '.join(parts)}. If one does not exist or does not fit the other "
        "tools, name another, or give the step an environment of its own with "
        "ENVIRONMENT = {'type': 'pixi', 'name': 'my-tools'}."
    )


def _type_of(node_class: Any) -> str:
    return str(getattr(node_class, "NODE_ID", "") or node_class.__name__)


def _own_value(node_class: Any, name: str) -> Any:
    """A field of *node_class* unless a class of the app declares it.

    A step built on a builtin one inherits versions the app's tables have
    already answered.
    """
    for owner in getattr(node_class, "__mro__", (node_class,)):
        if name in vars(owner):
            return getattr(node_class, name) if is_custom_step(owner) else None
    return None


def _other_statements(node_class: Any) -> Iterator[tuple[str, str, tuple[str, str] | None]]:
    """``(field, text, (package, specification))`` for the fields besides REQUIRED_CONDA_PACKAGES.

    The last part is None for a text that is no statement about a version.
    """
    for name in _TEXT_FIELDS:
        declared = _own_value(node_class, name)
        texts = [declared] if isinstance(declared, str) else declared if isinstance(declared, (list, tuple)) else []
        for text in (part.strip() for entry in texts for part in str(entry).split(";")):
            if text:
                yield name, text, _read_statement(text)
    environment = _own_value(node_class, "ENVIRONMENT")
    in_environment = environment.get("package_constraints") if isinstance(environment, dict) else None
    for name, declared in (
        (_MAP_FIELD, _own_value(node_class, _MAP_FIELD)),
        ("ENVIRONMENT['package_constraints']", in_environment),
    ):
        if not isinstance(declared, dict):
            continue
        for package, version in declared.items():
            text = str(version).strip()
            spec = _read_versions(text) if re.fullmatch(_NAME, str(package).strip()) else None
            read = None if spec is None else (normalize_conda_package(str(package)), spec)
            yield name, f"{package}: {text}", read


def _read_statement(text: str) -> tuple[str, str] | None:
    """The package and version specification of ``samtools==1.20``; ``""`` for a bare name, None for other text."""
    match = _STATEMENT_RE.fullmatch(text)
    if match is None:
        return None
    versions = match["versions"]
    spec = _read_versions(versions) if versions else ""
    return None if spec is None else (normalize_conda_package(match["name"]), spec)


def _read_versions(text: str) -> str | None:
    """A version specification in the one form the manifest and the comparison here use, or None."""
    clauses = []
    for part in text.split(","):
        match = _CLAUSE_RE.fullmatch(part.strip())
        if match is None:
            return None
        operator, version = match["operator"], match["version"]
        if version == "*":
            clause = "*"
        elif not re.search(r"\d", version):
            return None  # a word such as "latest"
        elif version.endswith("*"):
            # Conda reads "==1.2.*" and "=1.2.*" as "1.2.*"; an order against a pattern says nothing.
            if operator not in (None, "=", "=="):
                return None
            clause = f"{version[:-1].rstrip('.')}.*"
        elif operator == "=":
            clause = f"{version}.*"
        else:
            clause = f"{operator or '=='}{version}"
        clauses.append(clause)
    return ",".join(clauses)


def _exact_version(spec: str) -> str | None:
    """The one version *spec* asks for, or None when it leaves a choice. A bare version of the tables is exact."""
    for clause in spec.split(","):
        if clause.startswith("==") or (clause[:1] not in "<>=!~" and "*" not in clause):
            return clause.removeprefix("==")
    return None


def _allows(spec: str, version: str) -> bool:
    """Whether the conda specification *spec* takes *version*."""
    return all(_clause_allows(clause, version) for clause in spec.split(","))


def _clause_allows(clause: str, version: str) -> bool:
    if clause == "*":
        return True
    if clause.endswith("*"):
        return _starts_with(version, clause.rstrip(".*"))
    match = _CLAUSE_RE.fullmatch(clause)
    if match is None:
        return False
    operator, wanted = match["operator"], match["version"]
    order = _compare(version, wanted)
    if operator == ">=":
        return order >= 0
    if operator == ">":
        return order > 0
    if operator == "<=":
        return order <= 0
    if operator == "<":
        return order < 0
    if operator == "!=":
        return order != 0
    if operator == "~=":
        return order >= 0 and _starts_with(version, wanted.rpartition(".")[0] or wanted)
    return order == 0


_Part = tuple[int, int, str]
_NO_PART: _Part = (1, 0, "")
_NO_COMPONENT: tuple[_Part, ...] = (_NO_PART,)


def _components(version: str) -> list[tuple[_Part, ...]]:
    """*version* in the pieces conda compares: numbers by value, letters before numbers (1.1rc1 is older than 1.1)."""
    components = []
    for component in re.split(r"[._+-]", version.lower()):
        parts: list[_Part] = []
        for piece in re.findall(r"\d+|[a-z]+", component):
            if piece.isdigit():
                parts.append((1, int(piece), ""))
            elif piece in ("dev", "post"):
                parts.append((-1 if piece == "dev" else 2, 0, ""))
            else:
                parts.append((0, 0, piece))
        if parts and component[0].isalpha():
            parts.insert(0, _NO_PART)
        components.append(tuple(parts))
    return components


def _compare(left: str, right: str) -> int:
    """-1, 0 or 1 for conda's order of two versions; a part that one of them lacks counts as 0."""
    for one, other in zip_longest(_components(left), _components(right), fillvalue=_NO_COMPONENT):
        for a, b in zip_longest(one, other, fillvalue=_NO_PART):
            if a != b:
                return -1 if a < b else 1
    return 0


def _starts_with(version: str, start: str) -> bool:
    wanted = _components(start)
    components = _components(version)
    components.extend([_NO_COMPONENT] * (len(wanted) - len(components)))
    return components[: len(wanted)] == wanted


def _conflict(package: str, step: str, version: str, other: str, spec: str) -> ValueError:
    # The editor cuts the message of a failed run at 300 characters.
    return ValueError(
        f"Step {step} names {package} {version}, but step {other} needs {package} {spec.removeprefix('==')} in the "
        "same environment. Name that version, or give your step its own: "
        "ENVIRONMENT = {'type': 'pixi', 'name': 'my-tools'}."
    )
