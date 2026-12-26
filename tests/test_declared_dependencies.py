"""Every third-party module the application imports is a declared dependency.

The app, the editor image and the desktop backend install from pyproject.toml,
and the cloud worker from pixi.toml. A module that only happens to be present
(transitively, or in a developer's environment) fails the first time a user
reaches the code that imports it. So the application's imports are checked
against the runtime dependencies in pyproject.toml, the imports the worker
reaches against pixi.toml, and the runtime dependencies of both against what
the code imports.

Tool nodes (bionodulo/nodes/builtin) and their scripts are excluded from the
first two checks. The tools and scripts a node starts get their libraries from the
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

# What the cloud worker imports from this package. It mirrors the bionodulo
# imports of infrastructure/worker/run_worker.py and smoke_runtime.py in the
# website repository; an import added there belongs here too.
WORKER_START_MODULES = (
    "bionodulo.contract.progress",
    "bionodulo.contract.run_events",
    "bionodulo.core.credentials",
    "bionodulo.environments.pixi",
    "bionodulo.environments.plan",
    "bionodulo.environments.provision",
    "bionodulo.environments.store",
    "bionodulo.execution.cache",
    "bionodulo.execution.env_lock_cache",
    "bionodulo.execution.headless",
    "bionodulo.execution.known_credentials",
)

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
    "pod5": "the program of the POD5 Subset step imports it; the extra lets the tests run it with the real library",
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


def _absolute_modules(node: ast.AST) -> list[str]:
    """The modules one syntax node imports by their full name."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
        return [node.module]
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "import_module"
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ):
        return [node.args[0].value]
    return []


# Parsing the whole package (about 2,000 files) once serves every test here.
@functools.cache
def _imported_modules(path: Path) -> tuple[str, ...]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return tuple(module for node in ast.walk(tree) for module in _absolute_modules(node))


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


def _undeclared(imports: dict[str, set[str]], declared: set[str]) -> dict[str, list[str]]:
    return {name: sorted(files) for name, files in imports.items() if name not in declared}


def _is_type_checking(test: ast.expr) -> bool:
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _runtime_nodes(node: ast.AST) -> Iterator[ast.AST]:
    """Every node below ``node``, without the bodies of ``if TYPE_CHECKING:``."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.If) and _is_type_checking(child.test):
            for statement in child.orelse:
                yield statement
                yield from _runtime_nodes(statement)
            continue
        yield child
        yield from _runtime_nodes(child)


def _runtime_imports(path: Path, root: Path) -> set[str]:
    """What a file imports when it runs, relative imports resolved.

    ``from package import name`` yields both ``package`` and ``package.name``,
    because the name may be a submodule; one that is not resolves to no file.
    """
    package = path.relative_to(root).parts[:-1]
    found: set[str] = set()
    for node in _runtime_nodes(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        found.update(_absolute_modules(node))
        if isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else ()
            module = ".".join((*base, *filter(None, [node.module])))
            found.update((module, *(f"{module}.{alias.name}" for alias in node.names)))
    return found


def _reached_imports(start: tuple[str, ...], *, root: Path = ROOT, skip: tuple[Path, ...] = ()) -> dict[Path, set[str]]:
    """The files that run when the start modules are used, with what each imports."""
    reached: dict[Path, set[str]] = {}
    pending = list(start)
    while pending:
        parts = pending.pop().split(".")
        # Importing a.b.c runs a/__init__.py and a/b/__init__.py as well.
        for length in range(1, len(parts) + 1):
            target = root.joinpath(*parts[:length])
            path = next((file for file in (target / "__init__.py", target.with_suffix(".py")) if file.is_file()), None)
            if path is None or path in reached or any(excluded in path.parents for excluded in skip):
                continue
            reached[path] = _runtime_imports(path, root)
            pending.extend(module for module in reached[path] if module.split(".")[0] == "bionodulo")
    return reached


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
    imports = _imports_by_distribution(_python_files(PACKAGE, *APPLICATION_ENTRY_POINTS), skip=PER_WORKFLOW_CODE)

    undeclared = _undeclared(imports, _runtime_declared())

    assert not undeclared, (
        "imported but not a runtime dependency in pyproject.toml "
        f"(or map the import name in DISTRIBUTION_OF_MODULE): {undeclared}"
    )


def test_a_development_dependency_does_not_count_as_declared() -> None:
    imports = {"pillow": {"bionodulo/a.py"}, "pytest": {"bionodulo/b.py"}, "pydantic": {"bionodulo/c.py"}}

    assert set(imports) <= _all_declared(), "the example needs packages that some extra declares"
    assert _undeclared(imports, _runtime_declared()) == {
        "pillow": ["bionodulo/a.py"],
        "pytest": ["bionodulo/b.py"],
    }


def test_every_import_the_worker_reaches_is_declared_in_pixi_toml() -> None:
    reached = _reached_imports(WORKER_START_MODULES, skip=PER_WORKFLOW_CODE)
    files = {path.relative_to(ROOT).as_posix() for path in reached}
    missing = [
        module
        for module in WORKER_START_MODULES
        if not any(f"{module.replace('.', '/')}{ending}" in files for ending in (".py", "/__init__.py"))
    ]
    imports: dict[str, set[str]] = {}
    for path, modules in reached.items():
        for module in modules:
            if _third_party(module) and module.split(".")[0] not in OPTIONAL_MODULES:
                imports.setdefault(_distribution(module), set()).add(path.relative_to(ROOT).as_posix())

    undeclared = _undeclared(imports, _worker_declared())

    assert not missing, f"WORKER_START_MODULES names modules that do not exist: {missing}"
    # Reached only through several other modules: a walk that stops early misses it.
    assert "bionodulo/nodes/contract/_package_identity.py" in files
    assert not undeclared, (
        "imported on the cloud worker's path but not declared in pixi.toml "
        f"(or map the import name in DISTRIBUTION_OF_MODULE): {undeclared}"
    )


def test_the_worker_walk_follows_what_runs(tmp_path: Path) -> None:
    sources = {
        "bionodulo/__init__.py": "",
        "bionodulo/start.py": (
            "from typing import TYPE_CHECKING\n"
            "from . import sibling\n"
            "if TYPE_CHECKING:\n"
            "    from bionodulo import only_for_types\n"
            "def later():\n"
            "    from bionodulo.package.inner import name\n"
        ),
        "bionodulo/sibling.py": "import boto3\n",
        "bionodulo/only_for_types.py": "import pytest\n",
        "bionodulo/package/__init__.py": "",
        "bionodulo/package/inner.py": "from ..skipped import tool\nfrom .. import last\n",
        "bionodulo/last.py": "import yaml\n",
        "bionodulo/skipped/__init__.py": "",
        "bionodulo/skipped/tool.py": "import scanpy\n",
    }
    for name, source in sources.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(source, encoding="utf-8")

    reached = _reached_imports(("bionodulo.start",), root=tmp_path, skip=(tmp_path / "bionodulo" / "skipped",))

    assert {path.relative_to(tmp_path).as_posix() for path in reached} == {
        "bionodulo/__init__.py",
        "bionodulo/start.py",
        "bionodulo/sibling.py",
        "bionodulo/package/__init__.py",
        "bionodulo/package/inner.py",
        "bionodulo/last.py",
    }
    third_party = {module for modules in reached.values() for module in modules if _third_party(module)}
    assert {module.split(".")[0] for module in third_party} == {"boto3", "yaml"}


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
