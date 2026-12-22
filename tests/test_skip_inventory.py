"""The Windows skip inventory finds its tests and notices an entry that finds none."""

from __future__ import annotations

import sys

import pytest

from tests.support.skip_matching import collected_whole_suite, skip_reason, stale_entries
from tests.windows_skip_inventory import WINDOWS_SKIP_TESTS

INVENTORY = {
    "tests/test_a.py::test_every_case": "every case",
    "tests/test_a.py::test_one_case[b]": "one case",
}


def test_a_key_without_parameters_covers_every_case_and_one_with_covers_its_own() -> None:
    assert skip_reason("tests/test_a.py::test_every_case", INVENTORY) == "every case"
    assert skip_reason("tests/test_a.py::test_every_case[x-y]", INVENTORY) == "every case"
    assert skip_reason("tests/test_a.py::test_one_case[b]", INVENTORY) == "one case"
    assert skip_reason("tests/test_a.py::test_one_case[a]", INVENTORY) is None
    assert skip_reason("tests/test_a.py::test_every_case_and_more", INVENTORY) is None


def test_every_entry_of_the_windows_inventory_names_a_collected_test(request: pytest.FixtureRequest) -> None:
    if sys.platform != "win32" or not collected_whole_suite(request.config):
        pytest.skip("needs a Windows run of the whole suite")

    stale = stale_entries(WINDOWS_SKIP_TESTS, (item.nodeid for item in request.session.items))

    assert stale == [], "tests/windows_skip_inventory.py names tests that no longer exist; remove or rename them"


def test_an_entry_that_names_no_collected_test_is_stale() -> None:
    collected = ["tests/test_a.py::test_every_case[x]", "tests/test_a.py::test_one_case[a]"]

    assert stale_entries(INVENTORY, collected) == ["tests/test_a.py::test_one_case[b]"]
    assert stale_entries(INVENTORY, []) == sorted(INVENTORY)
    assert stale_entries(INVENTORY, [*collected, "tests/test_a.py::test_one_case[b]"]) == []
