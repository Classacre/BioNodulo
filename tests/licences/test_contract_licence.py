"""The shared contract is under the MIT License, the rest of BioNodulo under the GPL-3.0.

The private website keeps a copy of ``contract/``, which is generated from
``bionodulo/contract/``. Both folders carry the MIT text for that, and every
place that names the license of BioNodulo names the exception too.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FOLDERS = ("contract", "bionodulo/contract")
MIT = """
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _project() -> dict:
    return tomllib.loads(_read("pyproject.toml"))["project"]


@pytest.mark.parametrize("folder", FOLDERS)
def test_a_contract_folder_carries_the_mit_text_and_its_holder(folder: str) -> None:
    title, holder, text = re.split(r"\n\n", _read(f"{folder}/LICENSE"), maxsplit=2)

    assert title == "MIT License"
    assert holder == f"Copyright (c) 2026 {_project()['authors'][0]['name']}"
    assert text.strip() == MIT.strip()


def test_the_rest_stays_under_the_gpl() -> None:
    assert _read("LICENSE").split("\n", 2)[:2] == [
        "                    GNU GENERAL PUBLIC LICENSE",
        "                       Version 3, 29 June 2007",
    ]


def test_the_package_names_both_licenses_and_brings_both_texts() -> None:
    project = _project()

    assert project["license"] == "GPL-3.0-only AND MIT"
    # contract/ is not part of the package, only bionodulo/contract/ is.
    assert project["license-files"] == ["LICENSE", "bionodulo/contract/LICENSE"]
    # An expression and a classifier would be two statements about one thing: build tools refuse both together.
    assert [name for name in project["classifiers"] if name.startswith("License ::")] == []


@pytest.mark.parametrize("page", ["README.md", "THIRD_PARTY_NOTICES.md"])
def test_a_page_that_names_the_gpl_names_the_exception(page: str) -> None:
    paragraphs = [part for part in _read(page).split("\n\n") if "[GNU General Public License v3](LICENSE)" in part]

    assert len(paragraphs) == 1
    for named in ("`contract/`", "`bionodulo/contract/`", "[MIT License](contract/LICENSE)"):
        assert named in paragraphs[0], named


def test_the_folders_say_it_themselves() -> None:
    assert "[MIT License](LICENSE)" in _read("contract/README.md")
    assert "MIT License" in _read("bionodulo/contract/__init__.py")
