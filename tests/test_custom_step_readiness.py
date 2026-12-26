"""Steps a person writes: what they need, what is asked about it, and what the loader says.

Every step here is a file in a custom-node folder of its own, loaded as the app
loads it.
"""
from __future__ import annotations

import importlib.metadata
import logging
import sys
import textwrap
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from bionodulo import __version__
from bionodulo.manager import requirements_file
from bionodulo.manager.requirements_file import install_command, missing_requirements
from bionodulo.manager.resolver import ResolutionReport, resolve_workflow
from bionodulo.nodes.registry import NodeRegistry

ABSENT = "cp-no-such-package"

Load = Callable[[dict[str, str]], NodeRegistry]


def step(name: str, fields: str = "", *, base: str = "BaseNode", inputs: str = '{"required": {}}') -> str:
    """The source of one step class whose id is its name in small letters."""
    header = f"""
        from bionodulo.nodes.base import BaseNode
        from bionodulo.nodes.command_node import CommandNode


        class {name}({base}):
            NODE_ID = "{name.lower()}"
            DISPLAY_NAME = "{name}"
            GIT_URL = "https://example.test/steps.git"
            RETURN_TYPES = ("STRING",)
            RETURN_NAMES = ("text",)
    """
    methods = f"""
            @classmethod
            def INPUT_TYPES(cls):
                return {inputs}

            async def run(self, **kwargs):
                return {{"outputs": {{"text": "ok"}}}}
    """
    return "\n".join((textwrap.dedent(header), textwrap.indent(textwrap.dedent(fields), "    "),
                      textwrap.indent(textwrap.dedent(methods), "    ")))


@pytest.fixture
def load(tmp_path: Path) -> Iterator[Load]:
    modules_before = set(sys.modules)

    def _load(files: dict[str, str]) -> NodeRegistry:
        root = tmp_path / "custom_nodes"
        for name, text in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        registry = NodeRegistry.create_isolated()
        registry.load_custom_nodes(root)
        return registry

    yield _load
    for name in set(sys.modules) - modules_before:
        if (getattr(sys.modules.get(name), "__file__", None) or "").startswith(str(tmp_path)):
            sys.modules.pop(name, None)


def workflow(*types: str) -> dict[str, Any]:
    return {"nodes": [{"id": f"{kind}-1", "type": kind, "params": {}} for kind in types], "edges": []}


def resolve(registry: NodeRegistry, tmp_path: Path, *types: str, **options: Any) -> ResolutionReport:
    return resolve_workflow(workflow(*types), registry, tmp_path / "workspace", **options)


# --- a step without packages ----------------------------------------------------------


@pytest.mark.parametrize("isolation", ["auto", "always", "off"])
def test_a_plain_python_step_is_ready_without_an_environment(load: Load, tmp_path: Path, isolation: str) -> None:
    registry = load({"plain.py": step("Plain")})
    report = resolve(registry, tmp_path, "plain", "aggregate", env_isolation=isolation)
    assert report.execution_ready
    assert not report.has_issues
    assert not report.legacy_runtime_required
    assert report.summary == "All dependencies satisfied"


def test_a_step_that_names_a_tool_still_needs_the_environment(load: Load, tmp_path: Path) -> None:
    registry = load({"plain.py": step("Plain"), "tool.py": step("Tool", 'REQUIRED_CONDA_PACKAGES = ["seqtk"]')})
    report = resolve(registry, tmp_path, "plain", "tool")
    assert report.legacy_runtime_required
    assert not report.execution_ready
    assert report.installable
    assert report.required_packages == ["seqtk"]


def test_a_step_nobody_has_is_never_ready(load: Load, tmp_path: Path) -> None:
    assert not resolve(load({}), tmp_path, "somebody_elses").execution_ready


def test_a_program_no_package_brings_is_asked_for_only_while_it_is_missing(
    load: Load, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    registry = load({})
    monkeypatch.setattr("bionodulo.manager.resolver.shutil.which", lambda name: None)
    absent = resolve(registry, tmp_path, "dorado_demux")
    assert [tool.name for tool in absent.missing_executables] == ["dorado"]
    assert not absent.execution_ready
    monkeypatch.setattr("bionodulo.manager.resolver.shutil.which", lambda name: f"/opt/{name}")
    assert resolve(registry, tmp_path, "dorado_demux").execution_ready


# --- R packages ------------------------------------------------------------------------


@pytest.fixture
def installed(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    """Says whether the workflow's environment is installed."""
    return lambda ready: monkeypatch.setattr("bionodulo.manager.resolver.is_env_ready", lambda *_args: ready)


def test_an_r_package_the_app_does_not_know_is_reported_before_and_after_the_installation(
    load: Load, tmp_path: Path, installed: Callable[[bool], None],
) -> None:
    registry = load({
        "r.py": step("Plots", 'REQUIRED_R_PACKAGES = ["notInTheTable", "ggplot2"]\nREQUIRED_CONDA_PACKAGES = ["samtools"]'),
    })

    installed(False)
    before = resolve(registry, tmp_path, "plots", "plots")
    installed(True)
    after = resolve(registry, tmp_path, "plots", "plots")

    assert before.required_packages == after.required_packages == ["r-base", "r-ggplot2", "samtools"]
    rows = [(row["name"], row["node_types"], row["installable"]) for row in before.to_dict()["missing_r_packages"]]
    assert rows == [("notInTheTable", ["plots"], False), ("ggplot2", ["plots"], True)]
    # The other tools of the workflow can still be installed.
    assert (before.installable, before.execution_ready) == (True, False)
    [lost] = after.missing_r_packages
    assert (lost.name, lost.node_types) == ("notInTheTable", ["plots"])
    assert "REQUIRED_CONDA_PACKAGES of plots" in lost.message
    assert "'r-notinthetable'" in lost.message and "'bioconductor-notinthetable'" in lost.message
    assert (after.installable, after.execution_ready) == (False, False)


@pytest.mark.parametrize("fields", [
    'REQUIRED_CONDA_PACKAGES = ["r-notinthetable"]',
    'REQUIRED_CONDA_PACKAGES = ["bioconductor-notinthetable==1.2"]',
    'PACKAGE_CONSTRAINTS = ["r-notinthetable>=1.2"]',
])
def test_an_r_package_whose_conda_package_the_step_names_is_there_once_installed(
    load: Load, tmp_path: Path, installed: Callable[[bool], None], fields: str,
) -> None:
    registry = load({"r.py": step("Plots", f'REQUIRED_R_PACKAGES = ["notInTheTable", "stats"]\n{fields}')})

    installed(False)
    before = resolve(registry, tmp_path, "plots")
    installed(True)
    after = resolve(registry, tmp_path, "plots")

    assert before.installable and all(package.installable for package in before.missing_r_packages)
    assert after.missing_r_packages == []
    assert after.execution_ready


def test_the_environment_of_the_step_has_to_hold_the_r_package(
    load: Load, tmp_path: Path, installed: Callable[[bool], None],
) -> None:
    own = "ENVIRONMENT = {'type': 'pixi', 'name': 'mine'}\n"
    named, unnamed = 'REQUIRED_CONDA_PACKAGES = ["r-lost"]', 'REQUIRED_CONDA_PACKAGES = ["samtools"]\nREQUIRED_R_PACKAGES = ["lost"]'
    registry = load({"a.py": step("Named", named), "b.py": step("Beside", unnamed), "c.py": step("Apart", own + unnamed)})
    installed(True)

    assert resolve(registry, tmp_path, "named", "beside").execution_ready
    [lost] = resolve(registry, tmp_path, "named", "apart").missing_r_packages
    assert (lost.name, lost.node_types) == ("lost", ["apart"])


def test_nothing_is_installed_for_an_r_package_alone_that_the_app_does_not_know(load: Load, tmp_path: Path) -> None:
    registry = load({"r.py": step("Plots", 'REQUIRED_R_PACKAGES = ["notInTheTable"]')})
    report = resolve(registry, tmp_path, "plots")
    assert report.required_packages == []
    assert (report.installable, report.execution_ready) == (False, False)


# --- requirements.txt ------------------------------------------------------------------


def test_installed_requirements_are_not_reported(load: Load, tmp_path: Path) -> None:
    registry = load({
        "pack/__init__.py": step("Pack"),
        "pack/requirements.txt": "# what the step reads\n\npydantic >= 2 , < 99  # models\nPyYAML\nuvicorn[standard]\n",
    })
    report = resolve(registry, tmp_path, "pack")
    assert report.missing_packages == []
    assert report.execution_ready


def test_a_missing_requirement_is_named_with_what_to_do(load: Load, tmp_path: Path) -> None:
    registry = load({"pack/__init__.py": step("Pack"), "pack/requirements.txt": f"pydantic\n{ABSENT}>=1.2\n"})
    report = resolve(registry, tmp_path, "pack")
    assert [(package.name, package.node_types) for package in report.missing_packages] == [(ABSENT, ["pack"])]
    message = report.missing_packages[0].message
    assert f"{ABSENT}>=1.2" in message
    assert install_command(tmp_path / "custom_nodes" / "pack" / "requirements.txt") in message
    assert "REQUIRED_CONDA_PACKAGES" in message
    assert not report.execution_ready
    # An install of the workflow's environment brings nothing into the app's Python.
    assert not report.installable


def test_a_missing_requirement_leaves_the_tools_of_the_workflow_installable(load: Load, tmp_path: Path) -> None:
    registry = load({
        "pack/__init__.py": step("Pack", 'REQUIRED_CONDA_PACKAGES = ["seqtk"]'), "pack/requirements.txt": ABSENT,
    })
    assert resolve(registry, tmp_path, "pack").installable


def test_steps_beside_one_file_share_its_row(load: Load, tmp_path: Path) -> None:
    registry = load({"a.py": step("Aaa"), "b.py": step("Bbb"), "requirements.txt": ABSENT})
    packages = resolve(registry, tmp_path, "aaa", "bbb").missing_packages
    assert [(package.name, sorted(package.node_types)) for package in packages] == [(ABSENT, ["aaa", "bbb"])]


def test_a_command_step_may_take_a_requirement_from_its_environment(load: Load, tmp_path: Path) -> None:
    fields = f'REQUIRED_CONDA_PACKAGES = ["python", "{ABSENT}"]\nCOMMAND = ["python", "x.py"]'
    registry = load({
        "command/__init__.py": step("Command", fields, base="CommandNode"), "command/requirements.txt": ABSENT,
        "inside/__init__.py": step("Inside", fields), "inside/requirements.txt": ABSENT,
    })
    assert resolve(registry, tmp_path, "command").missing_packages == []
    # A step that runs in the app finds nothing of the environment.
    assert [package.name for package in resolve(registry, tmp_path, "inside").missing_packages] == [ABSENT]


def _names(tmp_path: Path, text: str | bytes) -> list[str]:
    path = tmp_path / "requirements.txt"
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    return [lack.name for lack in missing_requirements(path)]


@pytest.mark.parametrize("text", [
    "",
    f"# {ABSENT}\n",
    "pydantic\\\n>=2\n",
    f"# a comment that ends with a backslash \\\n   # {ABSENT}\n",
    f"{ABSENT}; python_version < '3'\n",
    "pydantic>=2 --hash=sha256:00\n",
    f"--index-url https://example.test/simple\n--extra-index-url=https://example.test\n-c {ABSENT}.txt\n--no-binary :all:\n",
    "git+https://example.test/repo.git\n./my_folder\n-e .\nhttps://example.test/archive.zip\n",
    "pydantic @ https://example.test/pydantic.zip\n",
    f"bionodulo=={__version__}\n",
    "pydantic\r\npyyaml\r\n",
    "\ufeffpydantic\n",
    "pydantic\n".encode("utf-16"),
    "??? not a requirement ???\n",
])
def test_lines_that_ask_for_nothing_missing(tmp_path: Path, text: str | bytes) -> None:
    assert _names(tmp_path, text) == []


@pytest.mark.parametrize("text", [
    ABSENT,
    f"{ABSENT}[extra]>=1,<2 ; python_version >= '3'  # why\n",
    f"{ABSENT}\\\n==1.0\n",
    f"{ABSENT}==1.0 --hash=sha256:00\n",
    f"{ABSENT} @ https://user:secret@example.test/x.zip\n",
    f"git+https://example.test/x.git@main#egg={ABSENT}\n",
    f"-e git+https://example.test/x.git#egg={ABSENT}&subdirectory=x\n",
    "https://example.test/cp_no_such_package-1.0-py3-none-any.whl\n",
    f"{ABSENT}\n".encode("utf-16"),
    f"{ABSENT}\nCP_No.Such--Package\n",
])
def test_lines_that_ask_for_a_missing_package(tmp_path: Path, text: str | bytes) -> None:
    assert [name.replace("_", "-") for name in _names(tmp_path, text)] == [ABSENT]


def test_an_included_file_is_read_once(tmp_path: Path) -> None:
    (tmp_path / "more").mkdir()
    (tmp_path / "more" / "base.txt").write_text(f"{ABSENT}\n-r ../requirements.txt\n", encoding="utf-8")
    assert _names(tmp_path, "-r more/base.txt\n--requirement=missing.txt\n") == [ABSENT]


def test_another_version_than_the_installed_one_is_missing(tmp_path: Path) -> None:
    path = tmp_path / "requirements.txt"
    path.write_text("pydantic<1\n", encoding="utf-8")
    [lack] = missing_requirements(path)
    assert (lack.name, lack.wanted, lack.installed) == ("pydantic", "pydantic<1", importlib.metadata.version("pydantic"))


def test_an_extra_is_checked_by_what_it_brings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Tool:
        version = "1.0"
        requires = [
            "pydantic", f"{ABSENT}>=3; extra == 'fast-io'", "tool[fast-io]; extra == 'all'", "other-absent; extra == 'docs'",
        ]

    real = importlib.metadata.distribution
    monkeypatch.setattr(
        requirements_file.importlib.metadata, "distribution", lambda name: Tool if name == "tool" else real(name)
    )
    assert _names(tmp_path, "tool\n") == []
    assert _names(tmp_path, "tool[fast_io]\n") == [ABSENT]
    assert _names(tmp_path, "tool[all]\n") == [ABSENT]


def test_an_address_with_a_password_is_not_repeated(load: Load, tmp_path: Path) -> None:
    registry = load({
        "pack/__init__.py": step("Pack"),
        "pack/requirements.txt": f"{ABSENT} @ https://user:hunter2@example.test/x.zip\n",
    })
    assert "hunter2" not in str(resolve(registry, tmp_path, "pack").to_dict())


@pytest.mark.parametrize(("pip", "start"), [(True, "/opt/py/python -m pip"), (False, "uv pip install --python /opt/py/python")])
def test_the_command_fits_a_python_without_pip(monkeypatch: pytest.MonkeyPatch, pip: bool, start: str) -> None:
    monkeypatch.setattr(requirements_file.sys, "executable", "/opt/py/python")
    monkeypatch.setattr(requirements_file.importlib.util, "find_spec", lambda name: object() if pip else None)
    assert install_command(Path("requirements.txt")).startswith(start)


# --- one refused class -------------------------------------------------------------------


def test_a_refused_class_is_named_and_the_others_are_loaded(
    load: Load, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        registry = load({"many.py": step("Aaa") + step("Bbb", 'VERSION = ""') + step("Ccc")})
    assert registry.get("aaa") is not None
    assert registry.get("ccc") is not None
    assert registry.get("bbb") is None
    [(place, reason)] = registry.import_errors.items()
    assert place == f"{tmp_path / 'custom_nodes' / 'many.py'}::Bbb"
    assert "'Bbb' in many.py was not loaded: bbb.VERSION must be a non-empty string" in reason
    assert reason in caplog.text


def test_a_class_that_cannot_describe_itself_leaves_the_list_of_steps_whole(load: Load) -> None:
    registry = load({
        "many.py": step("Aaa") + step("Bbb", inputs="1 / 0") + step("Ccc", inputs="None"),
        "pack/bionodulo.toml": '[package]\nname = "pack"\nversion = "1"\n',
        "pack/__init__.py": step("Ddd") + step("Eee", inputs="1 / 0"),
    })
    served = registry.object_info()
    assert {"aaa", "ddd"} <= set(served)
    assert not {"bbb", "ccc", "eee"} & set(served)
    assert "ZeroDivisionError" in " ".join(registry.import_errors.values())


def test_a_class_put_right_leaves_no_message_behind(load: Load) -> None:
    registry = load({"many.py": step("Bbb", 'VERSION = ""')})
    root = Path(next(iter(registry.import_errors)).partition("::")[0]).parent
    (root / "many.py").write_text(step("Bbb", 'VERSION = "2.0.0"'), encoding="utf-8")
    assert registry.load_custom_nodes(root) == 1
    assert registry.import_errors == {}


def test_a_version_the_app_cannot_read_is_in_the_log(load: Load, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        load({"tool.py": step("Tool", 'PACKAGE_CONSTRAINT = "seqtk==1.4; the newest vsearch"')})
    assert "PACKAGE_CONSTRAINT: the newest vsearch" in caplog.text
    assert "seqtk" not in caplog.text
