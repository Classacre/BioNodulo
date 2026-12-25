"""The programs the engine starts for itself get no credentials.

A step runs as the same user as the engine and can read the environment of
any program beside it (``/proc/<pid>/environ``). The engine keeps its keys;
curl, tar and every other helper it starts must not carry them.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution import external_binary, reference_cache
from bionodulo.execution.subprocess_runner import _is_sensitive_env_name

ROOT = Path(__file__).resolve().parents[2]
WITHHELD = (
    "AWS_ACCESS_KEY_ID",
    "AWS_SECRET_ACCESS_KEY",
    "OPENAI_API_KEY",
    "NCBI_API_KEY",
    "BIONODULO_RUN_TOKEN",
    "DATABASE_URL",
)
HANDED_ON = ("PATH", "HTTPS_PROXY", "SSL_CERT_FILE", "PLAIN_VARIABLE")
PRINT_NAMES = "import json, os; print(json.dumps(sorted(os.environ)))"


@pytest.fixture(autouse=True)
def _parent_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in WITHHELD:
        monkeypatch.setenv(name, "made up")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "certificates.pem"))
    monkeypatch.setenv("PLAIN_VARIABLE", "plain")
    monkeypatch.setenv("REFERENCE_CACHE_BUCKET", "bucket")
    monkeypatch.setenv("REFERENCE_LOCAL_DIR", str(tmp_path / "refs"))


class Helper:
    """Starts a real child in the place of the asked program and keeps the names it saw."""

    def __init__(self, does: Callable[[list[str]], object]) -> None:
        self.does = does
        self.commands: list[list[str]] = []
        self.seen: set[str] = set()

    def run(self, command: list[str], **kwargs: Any) -> SimpleNamespace:
        child = subprocess.run(
            [sys.executable, "-c", PRINT_NAMES],
            env=kwargs.get("env"), capture_output=True, text=True, check=True, timeout=60,
        )
        self.commands.append(command)
        # Windows keeps names without regard to case.
        self.seen = {name.upper() for name in json.loads(child.stdout)}
        self.does(command)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


def _stand_in(monkeypatch: pytest.MonkeyPatch, module: ModuleType, does: Callable[[list[str]], object]) -> Helper:
    helper = Helper(does)
    monkeypatch.setattr(module, "subprocess", SimpleNamespace(run=helper.run))
    return helper


def _assert_no_credentials(helper: Helper, program: str) -> None:
    assert [Path(command[0]).name for command in helper.commands] == [program]
    assert not helper.seen & set(WITHHELD)
    assert not [name for name in helper.seen if _is_sensitive_env_name(name)]
    assert set(HANDED_ON) <= helper.seen


class Storage:
    """The storage client, made and used in the engine's own process."""

    def __init__(self) -> None:
        self.uploaded: list[tuple[str, str]] = []

    def make(self) -> Storage:
        assert all(os.environ.get(name) == "made up" for name in WITHHELD)
        return self

    def head_object(self, **_kwargs: Any) -> None:
        pass

    def download_file(self, _bucket: str, _key: str, destination: str) -> None:
        Path(destination).write_bytes(b"archive")

    def upload_file(self, source: str, bucket: str, key: str) -> None:
        assert Path(source).read_bytes() == b"archive"
        self.uploaded.append((bucket, key))


def test_curl_gets_no_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    destination = tmp_path / "tool.tar.gz"
    monkeypatch.setattr(external_binary.shutil, "which", lambda name: f"/usr/bin/{name}")
    helper = _stand_in(monkeypatch, external_binary, lambda _command: destination.write_bytes(b"tool"))

    external_binary._download("https://vendor.invalid/tool.tar.gz", destination)

    assert destination.read_bytes() == b"tool"
    _assert_no_credentials(helper, "curl")


def test_the_unpacking_tar_gets_no_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(reference_cache, "_s3", Storage().make)
    listing = json.dumps({"id": "star-abc", "contents": {}})
    helper = _stand_in(
        monkeypatch, reference_cache,
        lambda command: Path(command[-1], reference_cache._CONTENTS_NAME).write_text(listing, encoding="utf-8"),
    )

    staged = reference_cache.stage("star-abc")

    assert staged == tmp_path / "refs" / "star-abc"
    assert (staged / ".staged").is_file()
    _assert_no_credentials(helper, "tar")


def test_the_packing_tar_gets_no_credentials(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    storage = Storage()
    monkeypatch.setattr(reference_cache, "_s3", storage.make)
    built = tmp_path / "built"
    built.mkdir()
    helper = _stand_in(
        monkeypatch, reference_cache,
        lambda command: Path(command[command.index("-cf") + 1]).write_bytes(b"archive"),
    )

    reference_cache.publish("star-abc", built)

    assert storage.uploaded == [("bucket", "refcache/star-abc.tar.zst")]
    _assert_no_credentials(helper, "tar")


STARTERS = {
    "subprocess": {"run", "Popen", "call", "check_call", "check_output"},
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
    # These cannot be given an environment at all.
    "os": {"system", "popen"},
}
# Windows only, a program of the system: it ends a process tree at once, and
# no step can read its environment through a /proc there.
INHERITS_ON_PURPOSE = {
    ("bionodulo/execution/subprocess_runner.py", "_terminate_process", "_windows_system_program('taskkill.exe')"),
}


def _gives_an_environment(call: ast.Call) -> bool:
    return any(
        keyword.arg == "env" and not (isinstance(keyword.value, ast.Constant) and keyword.value.value is None)
        for keyword in call.keywords
    )


def _starts_without_env(path: Path) -> set[tuple[str, str, str]]:
    """The process starts of a module that pass no ``env``: its file, the function around it and the program."""
    found: set[tuple[str, str, str]] = set()

    def visit(node: ast.AST, function: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            function = node.name
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.attr in STARTERS.get(node.func.value.id, ())
            and not _gives_an_environment(node)
        ):
            program = node.args[0] if node.args else node
            found.add((path.relative_to(ROOT).as_posix(), function, ast.unparse(program)))
        # A start under a bare name would not be seen above.
        if isinstance(node, ast.ImportFrom) and node.module in STARTERS:
            for alias in node.names:
                assert alias.name not in STARTERS[node.module], f"{path}: call {node.module}.{alias.name} by that name"
        for child in ast.iter_child_nodes(node):
            visit(child, function)

    visit(ast.parse(path.read_text(encoding="utf-8")), "")
    return found


def test_every_process_start_of_the_engine_says_what_environment_it_gets() -> None:
    modules = [
        path for folder in ("execution", "environments") for path in sorted((ROOT / "bionodulo" / folder).rglob("*.py"))
    ]
    inheriting = {start for path in modules for start in _starts_without_env(path)}

    assert inheriting == INHERITS_ON_PURPOSE, (
        "A program started without env= inherits the storage keys, the run token and the AI keys of a cloud worker, "
        "and a step can read them there. Pass env=sanitized_parent_env() "
        "(bionodulo.execution.subprocess_runner)."
    )
