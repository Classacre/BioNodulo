"""THIRD_PARTY_NOTICES.md against the files it speaks of: what ships from others has its row, its copyright line and its text."""

from __future__ import annotations

import gzip
import json
import re
import sqlite3
import subprocess
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LICENSES = ROOT / "bionodulo" / "licenses"
#: The builds write these; the tests below ask the build files.
MADE_BY_A_BUILD = {"bionodulo/licenses/rust.md", "web/dist/third-party-licenses.md"}


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


NOTICES = _read("THIRD_PARTY_NOTICES.md")
NAMED = set(re.findall(r"`([^`\n]+)`", NOTICES))


def _in_git(*folders: str) -> list[str]:
    """The files git tracks or would add, so that a file which only lies on one computer does not count."""
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *folders],
        cwd=ROOT,
        capture_output=True,
        check=True,
    ).stdout.decode("utf-8")
    return sorted(name for name in set(listing.split("\0")) if name and (ROOT / name).is_file())


def _license_texts() -> list[str]:
    return [name for name in _in_git("bionodulo/licenses") if name != "bionodulo/licenses/README.md"]


def test_every_file_and_folder_the_page_names_exists() -> None:
    parts = ("bionodulo/", "data/", "desktop/", "mcp/", "templates/", "web/")
    named = {name for name in NAMED if name.startswith(parts)}

    assert len(named) > 40
    missing = [name for name in named - MADE_BY_A_BUILD if not (ROOT / name).exists()]
    assert sorted(missing) == []


def test_every_helper_script_has_a_row() -> None:
    scripts = [
        name
        for name in _in_git("bionodulo/nodes")
        if name.startswith("bionodulo/nodes/scripts/") or "/assets/" in name
        if not name.endswith("/__init__.py")
    ]

    assert len(scripts) > 20
    assert [name for name in scripts if Path(name).name not in NAMED] == []


def test_every_data_file_has_a_row() -> None:
    files = _in_git("data", "templates/data")
    folders = tuple(name for name in NAMED if name.endswith("/") and name.startswith(("data/", "templates/data/")))

    assert len(files) > 20
    assert [name for name in files if name not in NAMED and not name.startswith(folders)] == []


def test_every_license_text_is_named_and_has_its_source() -> None:
    sources = set(re.findall(r"`([^`\n]+)`", _read("bionodulo/licenses/README.md")))
    rust = _read("desktop/scripts/prepare-licenses.mjs")
    npm = json.loads(_read("web/package-lock.json"))["packages"]
    unnamed, unsourced = [], []
    for name in _license_texts():
        inside = name.removeprefix("bionodulo/licenses/")
        folder, _, file = inside.rpartition("/")
        named = {
            "": name in NAMED,
            "fonts": file in NAMED or f"bionodulo/licenses/{inside}" in NAMED,
            "python": file in NAMED,
            "rust": f'"{inside}"' in rust,
            "editor": f"node_modules/{file.removesuffix('.txt').replace('__', '/')}" in npm,
        }
        if not named[folder]:
            unnamed.append(name)
        if inside not in sources and f"{folder}/*.txt" not in sources:
            unsourced.append(name)

    assert unnamed == []
    assert unsourced == []
    assert {"bionodulo/licenses/python/", "bionodulo/licenses/rust/", "bionodulo/licenses/editor/"} <= NAMED


def _plain(text: str) -> str:
    text = re.sub(r"\S+@\S+", "", text).lower()
    # In the text of bzip2 the sentence goes on in the next line.
    text = re.sub(r"\ball(?: rights reserved|$)", "", text)
    return re.sub(r"[\s.()]+", " ", text).strip()


@pytest.mark.parametrize("name", [name for name in _license_texts() if "/rust/" not in name and "/editor/" not in name])
def test_the_copyright_line_of_a_text_is_on_the_page(name: str) -> None:
    lines = re.findall(r"^.*?(copyright (?:\(c\)|©|\d).*)$", _read(name), re.M | re.I)
    page = _plain(NOTICES)

    assert [line for line in lines if _plain(line) not in page] == []


def test_the_versions_on_the_page_are_those_in_use() -> None:
    python = _read("desktop/scripts/prepare-python.mjs")
    cloudflared = _read("desktop/scripts/prepare-cloudflared.mjs")
    found = {
        variable: re.search(rf'{variable} \|\| "([^"]+)"', python)
        for variable in ("BIONODULO_PY_VERSION", "BIONODULO_UV_VERSION", "BIONODULO_PBS_TAG")
    }
    py, uv, release = (match.group(1) for match in found.values() if match)
    tunnel = re.search(r'"darwin" \? "([^"]+)" : "([^"]+)"', cloudflared)
    assert tunnel
    on_mac, elsewhere = tunnel.groups()

    assert f"| Python {py} |" in NOTICES
    assert f"python-build-standalone) {release}," in NOTICES
    assert f"| uv {uv} |" in NOTICES
    assert f"| cloudflared {elsewhere}, on macOS {on_mac} |" in NOTICES
    # The texts were read at these versions.
    sources = _read("bionodulo/licenses/README.md")
    for address in (
        f"python-build-standalone/{release}/",
        f"astral-sh/uv/{uv}/",
        f"cloudflare/cloudflared/{elsewhere}/",
        f"tauri-cli-v{json.loads(_read('desktop/package-lock.json'))['packages']['node_modules/@tauri-apps/cli']['version']}/",
    ):
        assert address in sources, address


def test_the_rust_packages_on_the_page_are_those_in_the_lock() -> None:
    locked = {(package["name"], package["version"]) for package in tomllib.loads(_read("desktop/src-tauri/Cargo.lock"))["package"]}
    mentioned = set(re.findall(r"\b(cssparser(?:-macros)?|dtoa-short|option-ext|selectors|webpki-roots) (\d+\.\d+\.\d+)", NOTICES))

    assert len(mentioned) == 6
    assert mentioned - locked == set()


def test_the_row_of_the_bio_tools_catalogue_describes_the_file() -> None:
    database = sqlite3.connect(":memory:")
    database.deserialize(gzip.decompress((ROOT / "bionodulo/nodes/generated/biotools_catalog.sqlite.gz").read_bytes()))
    metadata = json.loads(database.execute("SELECT value FROM catalog_metadata").fetchone()[0])
    database.close()

    assert metadata["license"] == "CC-BY-4.0"
    assert f"{metadata['records']:,} records" in NOTICES
    assert f"snapshot of {metadata['updated_at'][:10]}" in NOTICES


def test_the_installer_carries_the_page_and_both_lists() -> None:
    shipped = _read("desktop/scripts/backend-files.mjs")
    resources = json.loads(_read("desktop/src-tauri/tauri.conf.json"))["bundle"]["resources"]

    assert resources["../assets/bionodulo-backend"] == "bionodulo-backend"
    for entry in ("LICENSE", "THIRD_PARTY_NOTICES.md", "bionodulo", "web/dist", "web/dist/third-party-licenses.md"):
        assert f'"{entry}"' in shipped, entry
    assert "node scripts/prepare-licenses.mjs" in json.loads(_read("desktop/package.json"))["scripts"]["prepare:assets"]
    assert "license: { fileName: LICENSES_FILE }" in _read("web/vite.config.ts")


def test_scripts_taken_from_others_say_so_at_their_head() -> None:
    for name in ("infer_stasis_clusters.py", "ivar_complete_mask.py"):
        head = _read(f"bionodulo/nodes/scripts/{name}")[:400]
        assert "https://github.com/galaxyproject/tools-iuc" in head, name
        assert "Copyright (c) 2014 galaxy-iuc" in head, name
    assert "Copyright (c) 2026 Lucide Icons and Contributors" in _read("web/src/components/ui/Icon.tsx")[:400]


def test_the_mcp_package_carries_the_license() -> None:
    project = tomllib.loads(_read("mcp/pyproject.toml"))["project"]

    assert (project["license"], project["license-files"]) == ("GPL-3.0-only", ["LICENSE"])
    assert _read("mcp/LICENSE") == _read("LICENSE")


def test_nothing_needs_the_dbm_module_the_installer_leaves_out() -> None:
    files = [name for name in _in_git("bionodulo", "main.py", "server.py") if name.endswith(".py")]

    assert len(files) > 1000
    needs = re.compile(r"^\s*(?:import|from)\s+(?:dbm|shelve)\b|import_module\(\s*['\"](?:dbm|shelve)", re.M)
    assert [name for name in files if needs.search(_read(name))] == []
