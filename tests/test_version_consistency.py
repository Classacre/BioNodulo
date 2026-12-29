"""Every declared version agrees.

The version is written in several files, in two spellings: npm's `0.1.0-alpha.7`
and PEP 440's `0.1.0a7`. Bumping them by hand drifted three releases running --
the desktop app shipped as alpha.7 while the editor's title bar still said
alpha.3 and the Python package said 0.1.0a3 -- because a release touched only
the files it needed and nothing checked the rest. A user reported the editor
showing a version that had been superseded twice.

`scripts/set_version.py` writes them all; this fails the build if they diverge.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts import set_version

REPO = Path(__file__).resolve().parents[1]


def test_every_declared_version_is_identical() -> None:
    versions = set_version.read_versions()

    assert set(versions) == {path.as_posix() for path in set_version.TARGETS}
    assert "mcp/pyproject.toml" in versions and "mcp/uv.lock" in versions
    distinct = set(versions.values())
    assert len(distinct) == 1, (
        "version declarations disagree — run scripts/set_version.py:\n  "
        + "\n  ".join(f"{name}: {value}" for name, value in sorted(versions.items()))
    )


def test_the_python_package_reports_the_same_version() -> None:
    """The runtime value, not just the file it is read from.

    `bionodulo.__version__` reaches users through the HTTP User-Agent and the
    run attestation, so a stale value there misattributes real artefacts.
    """
    import bionodulo

    declared = set_version.read_versions()["pyproject.toml"]

    assert set_version.to_npm(bionodulo.__version__) == declared


def test_openapi_reports_the_package_version(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import bionodulo
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    app = create_app()

    assert app.openapi()["info"]["version"] == bionodulo.__version__


@pytest.mark.parametrize(
    ("npm", "pep440"),
    [
        ("0.1.0-alpha.7", "0.1.0a7"),
        ("1.2.3-beta.10", "1.2.3b10"),
        ("2.0.0-rc.1", "2.0.0rc1"),
        ("1.0.0", "1.0.0"),
    ],
)
def test_the_two_spellings_convert_both_ways(npm: str, pep440: str) -> None:
    assert set_version.to_pep440(npm) == pep440
    assert set_version.to_npm(pep440) == npm


def test_an_unrecognised_version_is_left_alone() -> None:
    # Better to pass a value through untouched than to mangle it into something
    # that looks valid and is wrong.
    assert set_version.to_pep440("not-a-version") == "not-a-version"
    assert set_version.to_npm("not-a-version") == "not-a-version"


def test_the_editor_ships_the_declared_version() -> None:
    """The SPA's version is compiled in from web/package.json.

    This is the one a user actually sees, in the loading screen and the title
    bar, and it is the one that was reported stale.
    """
    import json

    declared = set_version.read_versions()["pyproject.toml"]
    web = json.loads((REPO / "web" / "package.json").read_text())["version"]

    assert web == declared


def test_writing_a_version_updates_every_target_and_nothing_else(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for target in set_version.TARGETS:
        copy = tmp_path / target
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_bytes((REPO / target).read_bytes().replace(b"\r\n", b"\n"))
    monkeypatch.setattr(set_version, "REPO", tmp_path)

    changed = set_version.write_version("9.8.7-rc.6")

    assert sorted(changed) == sorted(path.as_posix() for path in set_version.TARGETS)
    assert set(set_version.read_versions().values()) == {"9.8.7-rc.6"}
    for target in set_version.TARGETS:
        before = (REPO / target).read_text(encoding="utf-8").splitlines()
        after = (tmp_path / target).read_text(encoding="utf-8").splitlines()
        assert len(before) == len(after)
        assert all(new.count("9.8.7") == 1 for old, new in zip(before, after) if old != new)
    assert set_version.write_version("9.8.7-rc.6") == []
