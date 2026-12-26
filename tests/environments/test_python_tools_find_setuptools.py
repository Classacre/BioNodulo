"""A tool written in Python finds the modules it imports when it starts.

Python 3.12 dropped distutils and setuptools 81 dropped pkg_resources. A tool
that imports one of them stops at its first run in an environment without it,
and the solver sees no fault, because the package of the tool does not ask for
setuptools. So the step names it. No network:
``tests/fixtures/python_tool_imports.json`` says what each tool imports, and
``scripts/check_node_environments.py`` compares that with the solved
environments every week.
"""

from __future__ import annotations

import bz2
import io
import json
import tarfile
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest

from bionodulo.environments.plan import _bare_version, node_environment_identity
from bionodulo.nodes.registry import NodeRegistry
from scripts import check_node_environments as check
from scripts import python_tool_imports as imports

RECORD = check.IMPORTS_PATH
ASK_AGAIN = "Run scripts/check_node_environments.py --write-names: it reads the source of the tool."

# Tools that need such a module and whose step names no setuptools, because
# something in the package of the tool already sees to it. The weekly check
# says when that is no longer so.
HELD_BY_THE_PACKAGE = {
    "bigscape": "its package is built for Python 3.7",
    "bx-python": "its package asks for setuptools",
    "centrifuge": "its package needs Python 2.7",
    "checkm2": "its tensorflow brings tensorboard, whose package asks for setuptools",
    "cherri": "the scikit-learn it needs ends at Python 3.9, and joblib brings setuptools",
    "cite-seq-count": "its environment has Python 3.7, and its pandas asks for setuptools",
    "clair3": "its package is built for Python 3.11",
    "colabfold": "its tensorflow is built for Python 3.11",
    "comebin": "its package is built for Python 3.7 and asks for setuptools",
    "eggnog-mapper": "its package needs a Python below 3.12",
    "export2graphlan": "its package needs Python 2.7",
    "fargene": "its package is built for Python 2.7",
    "graphlan": "its package needs Python 2.7",
    "hap.py": "its package is built for Python 2.7",
    "plasclass": "its package is built for Python 3.7",
    "plasflow": "its package is built for Python 3.5",
    "plasmidfinder": "its package asks for setuptools",
    "seqsero2": "the SPAdes it needs ends at Python 3.6",
    "svtyper": "its package needs Python 2.7, and its pandas asks for setuptools",
    # Libraries, in the old releases of the CITE-seq-Count environment.
    "pandas": "its environment has Python 3.7",
}


@pytest.fixture(scope="module")
def record() -> dict[str, Any]:
    return imports.read_record(RECORD)


def _asked(builtin_registry: NodeRegistry) -> list[tuple[str, dict[str, str]]]:
    """Every active node with the packages of its environment it asks for, and their versions."""
    asked = []
    for node_id, node in sorted(builtin_registry.all().items()):
        identity = None if node.DEPRECATED else node_environment_identity({"type": node_id}, builtin_registry)
        if identity is not None:
            asked.append((node_id, {
                package: constraint if isinstance(constraint, str) else str(constraint["version"])
                for package, constraint in identity["packages"].items()
            }))
    return asked


def _needs(record: dict[str, Any], package: str, constraint: str) -> set[str]:
    """What the releases of *package* that *constraint* can mean import; all known ones when it is a range."""
    releases = record["tools"].get(package, {})
    exact = releases.get(_bare_version(constraint).replace("-", "_"))
    return set(exact) if exact is not None else set().union(*releases.values()) if releases else set()


def test_a_step_whose_tool_needs_setuptools_names_it(record: dict[str, Any], builtin_registry: NodeRegistry) -> None:
    without: dict[str, list[str]] = {}
    for node_id, packages in _asked(builtin_registry):
        for package, constraint in packages.items():
            needs = _needs(record, package, constraint) & {"distutils", "pkg_resources", "setuptools"}
            if needs and package not in HELD_BY_THE_PACKAGE and "setuptools" not in packages:
                without.setdefault(f"{package} ({', '.join(sorted(needs))})", []).append(node_id)
    assert not without, (
        f"these tools stop when they start, because their environment has no setuptools: {without}. "
        "Add setuptools to REQUIRED_CONDA_PACKAGES of the step."
    )


def test_a_step_whose_tool_needs_pkg_resources_gets_a_setuptools_that_has_it(
    record: dict[str, Any], builtin_registry: NodeRegistry,
) -> None:
    checked = set()
    for node_id, packages in _asked(builtin_registry):
        needing = {package for package, constraint in packages.items()
                   if "pkg_resources" in _needs(record, package, constraint)}
        if needing and "setuptools" in packages:
            checked.add(node_id)
            assert packages["setuptools"] in {"80.10.2", "<81"}, node_id
    assert {"medaka", "medaka_consensus", "kleborate", "eukrep", "hybpiper", "sbol_design_import"} <= checked


def test_every_other_need_has_its_reason_and_no_reason_outlives_it(
    record: dict[str, Any], builtin_registry: NodeRegistry,
) -> None:
    unexplained: dict[str, set[str]] = {}
    explained = set()
    for _node_id, packages in _asked(builtin_registry):
        for package, constraint in packages.items():
            needs = _needs(record, package, constraint)
            if not needs or "setuptools" in packages and needs <= {"distutils", "pkg_resources", "setuptools"}:
                continue
            (explained.add(package) if package in HELD_BY_THE_PACKAGE else unexplained.setdefault(package, needs))
    assert not unexplained, f"what gives these tools the modules they import? {unexplained}"
    assert explained == set(HELD_BY_THE_PACKAGE)


def test_every_package_a_node_names_was_read(record: dict[str, Any], builtin_registry: NodeRegistry) -> None:
    unread = {
        f"{package} {constraint}": node_id
        for node_id, packages in _asked(builtin_registry)
        for package, constraint in packages.items()
        if package not in {"python", "setuptools", *record["tools"], *record["without_python"]}
    }
    assert not unread, f"nobody knows what these import when they start: {unread}. {ASK_AGAIN}"


def test_every_exact_release_of_a_python_tool_was_read(record: dict[str, Any], builtin_registry: NodeRegistry) -> None:
    unread = {}
    for node_id, packages in _asked(builtin_registry):
        for package, constraint in packages.items():
            version = _bare_version(constraint).replace("-", "_")
            if package in record["tools"] and version and not any(character in version for character in "*<>=,| "):
                if version not in record["tools"][package]:
                    unread[f"{package} {version}"] = node_id
    assert not unread, f"nobody knows what these releases import when they start: {unread}. {ASK_AGAIN}"


@pytest.mark.parametrize("node_id, package", [("hybpiper", "hybpiper"), ("pangenome_gene", "panaroo")])
def test_a_tool_that_imports_the_mafft_wrapper_of_biopython_gets_a_release_that_has_it(
    node_id: str, package: str, builtin_registry: NodeRegistry,
) -> None:
    """Both import Bio.Align.Applications when they start, and Biopython 1.86 dropped it."""
    identity = node_environment_identity({"type": node_id}, builtin_registry)
    assert identity is not None
    assert identity["name"] == package
    assert identity["packages"]["biopython"] == "<1.86"


# The reader of the weekly check.


@pytest.mark.parametrize("source, found", [
    ("import distutils.spawn\n", {"distutils"}),
    ("from pkg_resources import resource_filename\n", {"pkg_resources"}),
    ("import os, imp\n", {"imp"}),
    ("class Tool:\n    import pipes\n", {"pipes"}),
    # Another way when the import fails.
    ("try:\n    import imp\nexcept ImportError:\n    imp = None\n", set()),
    ("try:\n    import imp\nexcept ValueError:\n    pass\n", {"imp"}),
    # Later, or never.
    ("def build():\n    import distutils\n", set()),
    # A module of the tool with the same name.
    ("from . import parser\nfrom .parser import Parser\n", set()),
    # Only for an older Python.
    ("import sys\nif sys.version_info[0] < 3:\n    import imp\nelse:\n    import cgi\n", {"cgi"}),
    ("import sys\nif sys.version_info >= (3, 8):\n    import cgi\nelse:\n    import imp\n", {"cgi"}),
    ("if PY2:\n    import imp\n", set()),
    # Python 2.
    ("import imp\nprint 'x'\n", {"imp"}),
    ("import numpy\n", set()),
])
def test_the_reader_finds_what_a_file_needs_at_its_start(source: str, found: set[str]) -> None:
    assert imports.modules_at_start(source) == found


@pytest.mark.parametrize("python, setuptools, lacking", [
    ("3.11.18", None, {"pkg_resources"}),
    ("3.12.16", None, {"distutils", "imp", "pkg_resources"}),
    ("3.12.16", "84.2.1", {"imp", "pkg_resources"}),
    ("3.13.18", "80.10.2", {"cgi", "imp"}),
])
def test_what_an_environment_lacks(python: str, setuptools: str | None, lacking: set[str]) -> None:
    urls = {"python": f"https://x/linux-64/python-{python}-h1_0_cpython.conda"}
    if setuptools:
        urls["setuptools"] = f"https://x/noarch/setuptools-{setuptools}-pyh1_0.conda"
    installed = imports.Installed(urls)
    assert {module for module in ("cgi", "distutils", "imp", "pkg_resources") if installed.lacks(module)} == lacking


def _tar(files: dict[str, str]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for name, text in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(text.encode())
            archive.addfile(member, io.BytesIO(text.encode()))
    return data.getvalue()


FILES = {
    "site-packages/tool/main.py": "import distutils\n",
    "site-packages/tool/tests/test_main.py": "import pkg_resources\n",
    "setup.py": "import setuptools\n",
    "bin/tool": "#!/opt/python\nimport imp\n",
    "bin/other": "#!/bin/bash\nimport cgi\n",
}


def test_the_reader_opens_both_kinds_of_package() -> None:
    zstandard = pytest.importorskip("zstandard")
    conda = io.BytesIO()
    with zipfile.ZipFile(conda, "w") as outer:
        outer.writestr("info-tool-1.0-0.tar.zst", b"")
        outer.writestr("pkg-tool-1.0-0.tar.zst", zstandard.compress(_tar(FILES)))
    expected = {"tool/main.py": "import distutils\n", "bin/tool": "import imp\n"}
    assert dict(imports.python_files("tool-1.0-0.conda", conda.getvalue())) == expected


def test_the_reader_opens_the_older_kind_of_package() -> None:
    files = dict(imports.python_files("tool-1.0-0.tar.bz2", bz2.compress(_tar(FILES))))
    assert set(files) == {"tool/main.py", "bin/tool"}


def _url(name: str, version: str) -> str:
    return f"https://conda.example/noarch/{name}-{version}-py_0.conda"


PYTHON = _url("python", "3.13.18")


def _record() -> dict[str, Any]:
    return {
        "tools": {"quast": {"5.3.0": {"distutils": "quast_libs/qconfig.py"}}},
        "not_started": {"drep": {"bin/old/": "nobody starts it"}},
        "without_python": ["bwa"],
    }


def _no_reading(url: str) -> None:
    raise AssertionError(url)


def test_the_check_names_a_tool_whose_environment_lost_setuptools() -> None:
    environments = [
        (["quast"], [PYTHON, _url("quast", "5.3.0"), _url("bwa", "0.7.19")]),
        (["other"], [PYTHON, _url("quast", "5.3.0"), _url("setuptools", "80.10.2")]),
    ]
    outcome = imports.compare(_record(), environments, _no_reading)
    assert outcome.missing and not outcome.unread
    assert len(outcome.lines) == 1
    assert "quast 5.3.0 imports distutils" in outcome.lines[0]
    assert outcome.lines[0].endswith(": quast")


def test_the_check_reads_a_release_once_and_says_when_it_needs_a_module() -> None:
    read: list[str] = []

    def reading(url: str) -> dict[str, set[str]] | None:
        read.append(url)
        return {"imp": {"quast.py"}} if "quast" in url else {"distutils": {"bin/old/x.py"}} if "drep" in url else None

    record = _record()
    packages = [PYTHON, _url("quast", "6.0"), _url("drep", "4.0"), _url("star", "3.0")]
    outcome = imports.compare(record, [(["a"], packages), (["b"], packages)], reading)
    assert sorted(read) == sorted(packages[1:])
    assert outcome.missing
    assert outcome.lines == [
        "quast 6.0 imports imp when it starts (quast.py), and its environment does not have it: a, b"
    ]
    assert record["tools"]["quast"]["6.0"] == {"imp": "quast.py"}
    assert record["tools"]["drep"] == {"4.0": {}}
    assert record["without_python"] == ["bwa", "star"]


def test_the_check_says_when_a_release_could_not_be_read() -> None:
    def failing(url: str) -> None:
        raise httpx.ConnectError("no network")

    record = _record()
    outcome = imports.compare(record, [(["a"], [PYTHON, _url("quast", "6.0")])] * 2, failing)
    assert outcome.unread and not outcome.missing
    assert outcome.lines == ["quast 6.0 is new and could not be read: no network"]
    assert record["tools"] == _record()["tools"]


def test_the_record_is_written_as_it_is_read(tmp_path: Path, record: dict[str, Any]) -> None:
    path = tmp_path / "record.json"
    imports.write_record(path, record, date.fromisoformat(record["checked"]))
    assert path.read_bytes() == RECORD.read_bytes().replace(b"\r\n", b"\n")
    assert json.loads(path.read_text(encoding="utf-8")) == record


def test_the_addresses_of_a_lock_are_found() -> None:
    lock = (
        "version: 6\nenvironments:\n  default:\n    packages:\n      linux-64:\n"
        f"      - conda: {PYTHON}\n      - conda: {_url('r-base', '4.5.3')}\n"
        f"packages:\n- conda: {PYTHON}\n  sha256: ab\n"
    )
    assert imports.urls_of_lock(lock) == {"python": PYTHON, "r-base": _url("r-base", "4.5.3")}
