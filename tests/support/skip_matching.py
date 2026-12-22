"""How a skip inventory is matched against collected tests (see tests/conftest.py).

A key is a pytest node id. A key without a parameter part covers every case of
that test.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _without_parameters(nodeid: str) -> str:
    return nodeid.split("[", 1)[0]


def skip_reason(nodeid: str, inventory: Mapping[str, str]) -> str | None:
    return inventory.get(nodeid) or inventory.get(_without_parameters(nodeid))


def collected_whole_suite(config: pytest.Config) -> bool:
    """Whether this run collected every test under tests/, with nothing selected out."""
    options = config.option
    selected_out = (options.keyword, options.markexpr, options.deselect, options.ignore, options.ignore_glob)
    if any(selected_out) or getattr(options, "lf", False):
        return False
    starts = {_REPO_ROOT, _REPO_ROOT / "tests"}
    return all(Path(str(arg).split("::", 1)[0]).resolve() in starts for arg in config.args)


def stale_entries(inventory: Mapping[str, str], collected: Iterable[str]) -> list[str]:
    """The keys of *inventory* that name none of the *collected* node ids."""
    named = set(collected)
    named.update([_without_parameters(nodeid) for nodeid in named])
    return sorted(set(inventory) - named)
