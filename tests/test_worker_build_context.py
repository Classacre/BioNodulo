"""What the root .dockerignore lets into the cloud worker's build context.

The worker image (Dockerfile.worker in the website repository) is the only
image built with this repository root as its context. It copies pixi.toml,
pixi.lock, pyproject.toml, bionodulo/, templates/data/, LICENSE and
THIRD_PARTY_NOTICES.md, and recomputes the catalogue digest from the node
manifests inside bionodulo/. Everything else must stay out: local environments
and caches, the editor's bio.tools database, and source the worker never runs.

The rules are evaluated the way Docker evaluates them (the matcher below
follows moby's patternmatcher), so the test checks what a build would admit,
not how the file is spelled.
"""

from __future__ import annotations

import posixpath
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _read_rules(text: str) -> list[tuple[bool, re.Pattern[str]]]:
    rules: list[tuple[bool, re.Pattern[str]]] = []
    for line in text.splitlines():
        if line.startswith("#"):
            continue
        pattern = line.strip()
        if not pattern:
            continue
        exception = pattern.startswith("!")
        if exception:
            pattern = pattern[1:].strip()
        pattern = posixpath.normpath(pattern)
        if len(pattern) > 1 and pattern.startswith("/"):
            pattern = pattern[1:]
        rules.append((exception, _compile(pattern)))
    return rules


def _compile(pattern: str) -> re.Pattern[str]:
    regex = "^"
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if char == "*":
            if pattern[i + 1 : i + 2] == "*":
                i += 1
                if pattern[i + 1 : i + 2] == "/":
                    i += 1
                regex += ".*" if i + 1 == len(pattern) else "(.*/)?"
            else:
                regex += "[^/]*"
        elif char == "?":
            regex += "[^/]"
        elif char in ".+()|{}$":
            regex += "\\" + char
        elif char == "\\":
            i += 1
            regex += re.escape(pattern[i]) if i < len(pattern) else "\\\\"
        else:
            regex += char
        i += 1
    return re.compile(regex + "$")


def _excluded(rules: list[tuple[bool, re.Pattern[str]]], path: str) -> bool:
    """Docker's verdict for one path: the last rule that matches it, or a parent of it, wins."""
    parents = path.split("/")[:-1]
    excluded = False
    for exception, regex in rules:
        if exception != excluded:
            continue
        matched = regex.match(path) is not None or any(
            regex.match("/".join(parents[: depth + 1])) for depth in range(len(parents))
        )
        if matched:
            excluded = not exception
    return excluded


RULES = _read_rules((ROOT / ".dockerignore").read_text(encoding="utf-8"))


def admitted(path: str) -> bool:
    return not _excluded(RULES, path)


def test_the_matcher_follows_docker_semantics() -> None:
    rules = _read_rules("*\n!keep/\n**/cache/\nkeep/drop.bin\n# comment\n")
    assert _excluded(rules, "other.txt")
    assert not _excluded(rules, "keep/a/b.txt")
    assert _excluded(rules, "keep/a/cache/c.txt")
    assert _excluded(rules, "keep/drop.bin")
    assert not _excluded(_read_rules("*.py[cod]\n"), "a.py")
    assert _excluded(_read_rules("**/*.py[cod]\n"), "a/b/c.pyc")
    assert _excluded(_read_rules("**/x\n"), "x")


def _template_data_file() -> str:
    files = sorted(path for path in (ROOT / "templates" / "data").rglob("*") if path.is_file())
    assert files, "templates/data holds the synthetic inputs the worker copies"
    return files[0].relative_to(ROOT).as_posix()


@pytest.mark.parametrize(
    "path",
    [
        "pixi.toml",
        "pixi.lock",
        "pyproject.toml",
        "bionodulo/__init__.py",
        "bionodulo/nodes/registry.py",
        # The digest the image recomputes reads these three manifests.
        "bionodulo/nodes/node_index.json",
        "bionodulo/nodes/node_metadata.json",
        "bionodulo/nodes/generated/semantic_contracts.json",
        "bionodulo/nodes/generated/catalog.lock.json",
        # The image passes the work of others on, so it carries their terms.
        "LICENSE",
        "THIRD_PARTY_NOTICES.md",
        "bionodulo/contract/LICENSE",
        "bionodulo/licenses/tools-iuc.txt",
        "bionodulo/licenses/python/openssl-3.txt",
    ],
)
def test_what_the_worker_copies_is_admitted(path: str) -> None:
    assert (ROOT / path).is_file(), path
    assert admitted(path), path


def test_the_template_inputs_runs_read_are_admitted() -> None:
    assert admitted(_template_data_file())


@pytest.mark.parametrize(
    "path",
    [
        # The editor's bio.tools database and the build ledger.
        "bionodulo/nodes/generated/biotools_catalog.sqlite.gz",
        "bionodulo/nodes/generated/baseline-ledger.json",
        # Local environments, caches and secrets.
        ".venv/Lib/site-packages/x.py",
        ".pixi/envs/worker/bin/python",
        "bionodulo/nodes/__pycache__/registry.cpython-311.pyc",
        "bionodulo/core/config.pyc",
        "bionodulo/.env",
        "templates/data/.env.local",
        ".git/HEAD",
        # Source and data the worker does not run.
        "data/egfp_u55762.fasta",
        "web/dist/index.html",
        "web/src/main.tsx",
        "web/node_modules/react/index.js",
        "desktop/src-tauri/src/main.rs",
        "tests/test_worker_build_context.py",
        "templates/robust_designer.json",
        "server.py",
        "main.py",
        "uv.lock",
    ],
)
def test_everything_else_stays_out(path: str) -> None:
    assert not admitted(path), path
