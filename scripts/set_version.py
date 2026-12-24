#!/usr/bin/env python
"""Set the product version everywhere it is declared.

The version lives in several files, in two spellings: npm's `0.1.0-alpha.7` and
PEP 440's `0.1.0a7`. Bumping them by hand has drifted three releases running --
the desktop app shipped as alpha.7 while the editor's title bar said alpha.3 and
the Python package said 0.1.0a3 -- because a release only ever touched the files
it needed and nothing checked the rest.

    python -m scripts.set_version 0.1.1-alpha.11

`tests/test_version_consistency.py` fails if they diverge again.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: JSON files carrying an npm-style version under a top-level "version" key.
JSON_TARGETS = (
    Path("web/package.json"),
    Path("desktop/package.json"),
    Path("desktop/src-tauri/tauri.conf.json"),
)
NPM_LOCKS = (
    Path("web/package-lock.json"),
    Path("desktop/package-lock.json"),
)

CARGO = Path("desktop/src-tauri/Cargo.toml")
CARGO_LOCK = Path("desktop/src-tauri/Cargo.lock")
PYPROJECT = Path("pyproject.toml")
#: The MCP package ships with the app, and `uv run --locked` refuses a lock that
#: records another version of it.
MCP_PYPROJECT = Path("mcp/pyproject.toml")
MCP_LOCK = Path("mcp/uv.lock")
#: The runtime value. Reaches users through the HTTP User-Agent and the run
#: attestation, so a stale one misattributes real artefacts.
INIT = Path("bionodulo/__init__.py")

#: Every file that declares the version.
TARGETS = (*JSON_TARGETS, *NPM_LOCKS, CARGO, CARGO_LOCK, PYPROJECT, MCP_PYPROJECT, MCP_LOCK, INIT)

#: One pattern per single-version file: (file, what precedes the value, spelled for Python).
_LINES: tuple[tuple[Path, str, bool], ...] = (
    (CARGO, r'^version = ', False),
    (CARGO_LOCK, r'^\[\[package\]\]\nname = "bionodulo-desktop"\nversion = ', False),
    (PYPROJECT, r'^version = ', True),
    (MCP_PYPROJECT, r'^version = ', True),
    (MCP_LOCK, r'^\[\[package\]\]\nname = "bionodulo-mcp"\nversion = ', True),
    (INIT, r'^__version__ = ', True),
)

_NPM_PRERELEASE = re.compile(r"^(\d+\.\d+\.\d+)-(alpha|beta|rc)\.(\d+)$")
_PEP440_PRERELEASE = re.compile(r"^(\d+\.\d+\.\d+)(a|b|rc)(\d+)$")

_TO_PEP440 = {"alpha": "a", "beta": "b", "rc": "rc"}
_TO_NPM = {v: k for k, v in _TO_PEP440.items()}


def to_pep440(npm_version: str) -> str:
    """`0.1.0-alpha.7` -> `0.1.0a7`; a plain `1.2.3` passes through."""
    match = _NPM_PRERELEASE.match(npm_version)
    if not match:
        return npm_version
    base, kind, number = match.groups()
    return f"{base}{_TO_PEP440[kind]}{number}"


def to_npm(pep440_version: str) -> str:
    """`0.1.0a7` -> `0.1.0-alpha.7`; a plain `1.2.3` passes through."""
    match = _PEP440_PRERELEASE.match(pep440_version)
    if not match:
        return pep440_version
    base, kind, number = match.groups()
    return f"{base}-{_TO_NPM[kind]}.{number}"


def read_versions() -> dict[str, str]:
    """Every declared version by file, normalised to the npm spelling.

    A file that no longer declares one is left out, which the consistency test
    reports against ``TARGETS``.
    """
    found: dict[str, str] = {}
    for rel in JSON_TARGETS:
        found[rel.as_posix()] = json.loads((REPO / rel).read_text(encoding="utf-8"))["version"]

    for rel in NPM_LOCKS:
        lock = json.loads((REPO / rel).read_text(encoding="utf-8"))
        top = lock["version"]
        root = lock["packages"][""]["version"]
        if top != root:
            raise ValueError(f"{rel} root versions disagree: {top!r} != {root!r}")
        found[rel.as_posix()] = top

    for rel, prefix, python_spelling in _LINES:
        match = re.search(rf'{prefix}"([^"]+)"', (REPO / rel).read_text(encoding="utf-8"), re.M)
        if match:
            found[rel.as_posix()] = to_npm(match.group(1)) if python_spelling else match.group(1)
    return found


def write_version(npm_version: str) -> list[str]:
    """Apply the version everywhere; return the files actually changed."""
    changed: list[str] = []

    def replace(rel: Path, pattern: str, value: str, count: int) -> None:
        # Rewritten textually rather than re-serialised, so key order, comments,
        # indentation and the trailing newline survive untouched.
        path = REPO / rel
        text = path.read_text(encoding="utf-8")
        updated, replaced = re.subn(pattern, rf'\g<1>"{value}"', text, count=count, flags=re.M)
        if replaced != count:
            raise ValueError(f"expected {count} version field(s) in {rel.as_posix()}, found {replaced}")
        if updated != text:
            path.write_text(updated, encoding="utf-8", newline="\n")
            changed.append(rel.as_posix())

    for rel in JSON_TARGETS:
        replace(rel, r'("version"\s*:\s*)"[^"]+"', npm_version, 1)
    for rel in NPM_LOCKS:
        # package-lock v3 repeats the project version at the document root and
        # in packages[""]. Limit replacement to those first two occurrences.
        replace(rel, r'("version"\s*:\s*)"[^"]+"', npm_version, 2)
    for rel, prefix, python_spelling in _LINES:
        replace(rel, rf'({prefix})"[^"]+"', to_pep440(npm_version) if python_spelling else npm_version, 1)
    return changed


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        current = read_versions()
        print("Current versions:")
        for name, value in current.items():
            print(f"  {name:38s} {value}")
        print("\nUsage: python -m scripts.set_version <version>   e.g. 0.1.1-alpha.11")
        return 1 if len(set(current.values())) != 1 else 0

    version = argv[1]
    if not re.match(r"^\d+\.\d+\.\d+(-(alpha|beta|rc)\.\d+)?$", version):
        print(f"Not an npm-style version: {version!r}", file=sys.stderr)
        return 2

    for name in write_version(version):
        print(f"updated {name}")
    print(f"\nAll versions now {version} ({to_pep440(version)} for Python).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
