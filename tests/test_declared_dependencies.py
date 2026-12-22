"""Every third-party module the application imports is a declared dependency.

The app, the editor image and the desktop backend install from pyproject.toml,
and the cloud worker from pixi.toml. A module that only happens to be present
(transitively, or in a developer's environment) fails the first time a user
reaches the code that imports it, so the application's imports are checked
against what the manifests declare, and the runtime dependencies against what
the code imports.

Tool nodes (bionodulo/nodes/builtin) and their scripts are excluded from the
first check. The tools and scripts a node starts get their libraries from the
environment provisioned per workflow. What a node's own Python imports runs in
the backend's process and does not; test_shipped_installs.py checks that for
the nodes of the shipped templates.
"""

from __future__ import annotations

import ast
import functools
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "bionodulo"
PER_WORKFLOW_CODE = (PACKAGE / "nodes" / "builtin", PACKAGE / "nodes" / "scripts")
APPLICATION_ENTRY_POINTS = (ROOT / "server.py", ROOT / "main.py")

# Import name -> the distribution that installs it, where the two differ. The
# longest dotted prefix wins, so namespace packages map per sub-package.
DISTRIBUTION_OF_MODULE = {
    "Bio": "biopython",
    "PIL": "pillow",
    "botocore": "boto3",
    "fastapi_users": "fastapi-users",
    "jwt": "pyjwt",
    "multipart": "python-multipart",
    "pycrdt.store": "pycrdt-store",
    "pycrdt.websocket": "pycrdt-websocket",
    "starlette": "fastapi",
    "yaml": "pyyaml",
}

# Imported by the application but deliberately undeclared: each import sits in
# a try block and the feature degrades with a clear message without it.
OPTIONAL_MODULES = {
    "galaxy": "the opt-in IUC parser (--parse-iuc-official) explains that galaxy-tool-util is required",
    "pynvml": "system stats report GPUs only when NVIDIA's management library is installed",
}

# Declared runtime dependencies that no source file imports by name.
USED_WITHOUT_AN_IMPORT = {
    "litellm": "loaded with importlib in a worker thread (bionodulo/ai/llm_backend.py)",
    "matplotlib": (
        "in the worker's locked base environment; no source file imports it in-process any more (plotting "
        "tool nodes provision it per workflow), and removing it changes the worker image"
    ),
    "python-multipart": "FastAPI parses form and file uploads with it",
    "redis": "slowapi's rate-limit storage when BIONODULO_RATE_LIMIT_REDIS_URL or BIONODULO_REDIS_URL is set",
    "uvloop": "uvicorn's event loop where it is installed",
    "websockets": "uvicorn's websocket protocol; the API tests also connect with its client",
}

# Counted as declared, which is not the same as installed: what the shipped
# installs carry is checked in test_shipped_installs.py.
RUNTIME_EXTRAS = ("cloud", "nanopore")


def _python_files(*roots: Path) -> Iterator[Path]:
    for root in roots:
        if root.is_file():
            yield root
        else:
            yield from sorted(root.rglob("*.py"))


# Parsing the whole package (about 2,000 files) once serves every test here.
@functools.cache
def _imported_modules(path: Path) -> tuple[str, ...]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.append(node.module)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "import_module"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            modules.append(node.args[0].value)
    return tuple(modules)


def _third_party(module: str) -> bool:
    top = module.split(".")[0]
    return top not in sys.stdlib_module_names and top not in {"__future__", "bionodulo", "tests", "scripts"}


def _distribution(module: str) -> str:
    parts = module.split(".")
    for length in range(len(parts), 0, -1):
        mapped = DISTRIBUTION_OF_MODULE.get(".".join(parts[:length]))
        if mapped is not None:
            return canonicalize_name(mapped)
    return canonicalize_name(parts[0])


def _imports_by_distribution(paths: Iterator[Path], *, skip: tuple[Path, ...] = ()) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for path in paths:
        if any(excluded in path.parents for excluded in skip):
            continue
        for module in _imported_modules(path):
            if _third_party(module) and module.split(".")[0] not in OPTIONAL_MODULES:
                found.setdefault(_distribution(module), set()).add(path.relative_to(ROOT).as_posix())
    return found


def _requirement_names(requirements: list[str]) -> set[str]:
    return {canonicalize_name(Requirement(text).name) for text in requirements}


def _pyproject() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _runtime_declared() -> set[str]:
    project = _pyproject()["project"]
    extras = project["optional-dependencies"]
    names = _requirement_names(project["dependencies"])
    for extra in RUNTIME_EXTRAS:
        names |= _requirement_names(extras[extra])
    return names


def _worker_declared() -> set[str]:
    manifest = tomllib.loads((ROOT / "pixi.toml").read_text(encoding="utf-8"))
    return {canonicalize_name(name) for name in manifest["pypi-dependencies"]}


def _all_declared() -> set[str]:
    extras = _pyproject()["project"]["optional-dependencies"]
    names = _runtime_declared() | _worker_declared()
    for requirements in extras.values():
        names |= _requirement_names(requirements)
    return names


def test_every_application_import_is_declared() -> None:
    imports = _imports_by_distribution(
        _python_files(PACKAGE, *APPLICATION_ENTRY_POINTS), skip=PER_WORKFLOW_CODE
    )
    declared = _all_declared()

    undeclared = {name: sorted(files) for name, files in imports.items() if name not in declared}

    assert not undeclared, (
        "imported but declared neither in pyproject.toml nor in pixi.toml "
        f"(or map the import name in DISTRIBUTION_OF_MODULE): {undeclared}"
    )


def test_every_runtime_dependency_is_imported_or_explained() -> None:
    # Tool nodes count here: a dependency that only a node imports is still used.
    imported = set(_imports_by_distribution(_python_files(PACKAGE, *APPLICATION_ENTRY_POINTS)))
    declared = _runtime_declared() | _worker_declared()

    unused = sorted(name for name in declared if name not in imported and name not in USED_WITHOUT_AN_IMPORT)

    assert not unused, f"declared but never imported; remove them or explain them in USED_WITHOUT_AN_IMPORT: {unused}"


def test_the_exception_tables_name_real_dependencies() -> None:
    application = list(_python_files(PACKAGE, *APPLICATION_ENTRY_POINTS))
    imported_tops = {module.split(".")[0] for path in application for module in _imported_modules(path)}
    declared = _runtime_declared() | _worker_declared()

    assert set(OPTIONAL_MODULES) <= imported_tops, "an optional module is no longer imported"
    assert set(OPTIONAL_MODULES).isdisjoint(_all_declared()), "a declared module is not optional"
    assert set(USED_WITHOUT_AN_IMPORT) <= declared, "an explained dependency is no longer declared"


def test_the_scan_sees_lazy_and_dynamic_imports(tmp_path: Path) -> None:
    source = tmp_path / "module.py"
    source.write_text(
        "import importlib\n"
        "from . import sibling\n"
        "from pycrdt.websocket.yroom import read_message\n"
        "def client():\n"
        "    import boto3\n"
        "    return importlib.import_module('yaml')\n",
        encoding="utf-8",
    )

    modules = [module for module in _imported_modules(source) if _third_party(module)]

    assert modules == ["pycrdt.websocket.yroom", "boto3", "yaml"]
    assert [_distribution(module) for module in modules] == ["pycrdt-websocket", "boto3", "pyyaml"]
