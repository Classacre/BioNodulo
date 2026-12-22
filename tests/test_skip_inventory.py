"""The Windows skip inventory finds its tests and notices an entry that finds none."""

from __future__ import annotations

from tests.support.skip_matching import skip_reason, stale_entries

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


def test_an_entry_that_names_no_collected_test_is_stale() -> None:
    collected = ["tests/test_a.py::test_every_case[x]", "tests/test_a.py::test_one_case[a]"]

    assert stale_entries(INVENTORY, collected) == ["tests/test_a.py::test_one_case[b]"]
    assert stale_entries(INVENTORY, []) == sorted(INVENTORY)
    assert stale_entries(INVENTORY, [*collected, "tests/test_a.py::test_one_case[b]"]) == []
