"""What the steps of a template store about where their file comes from.

A person puts an own file into an input step of a template. The step must then
read it, so it may not be told to take whatever it holds for a web address, and
least of all by a parameter that it has no field for.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.builtin.input_family import adapter
from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import levels, load_template, template_paths

TEMPLATES = [path.stem for path in template_paths()]


def _steps() -> Iterator[tuple[str, dict[str, Any]]]:
    for name in TEMPLATES:
        for level in levels(load_template(name)):
            for node in level["nodes"]:
                yield f"{name}: {node['id']}", node


def _declared(node_class: Any) -> set[str]:
    return {name for section in node_class.INPUT_TYPES().values() for name in section}


def test_no_step_stores_a_parameter_it_does_not_declare(builtin_registry: NodeRegistry) -> None:
    unknown = []
    for place, node in _steps():
        if node["type"] in {"subgraph", "group"}:
            continue
        extra = set(node.get("params") or {}) - _declared(builtin_registry.get(node["type"]))
        if extra:
            unknown.append((place, sorted(extra)))
    assert unknown == []


def _addresses() -> list[Any]:
    found = []
    for place, node in _steps():
        params = node.get("params") or {}
        for value in params.values() if node["type"].startswith("input_") else ():
            for text in value if isinstance(value, list) else [value]:
                if isinstance(text, str) and "://" in text:
                    found.append(pytest.param(node["type"], text, id=f"{place} {text.rsplit('/', 1)[-1]}"))
    return found


def test_no_input_step_is_told_to_take_a_file_for_an_address() -> None:
    assert len(_addresses()) >= 26
    assert [place for place, node in _steps() if (node.get("params") or {}).get("source") in {"url", "ncbi"}] == []


@pytest.mark.parametrize(("node_type", "address"), _addresses())
def test_an_address_is_read_the_same_way_without_being_told(
    node_type: str, address: str, builtin_registry: NodeRegistry, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``auto`` asks the same downloader for the same address with the same settings as ``url``."""
    asked: list[tuple[Any, ...]] = []

    def downloader(name: str) -> Any:
        def fetch(url: str, _context: Any, **settings: Any) -> Path:
            asked.append((name, url, settings))
            got = tmp_path / name
            got.mkdir(exist_ok=True)
            return got

        return fetch

    for name in ("_download_to_cache", "_download_archive_to_cache"):
        monkeypatch.setattr(adapter, name, downloader(name))
    node_class = builtin_registry.get(node_type)
    context = SimpleNamespace(workspace_dir=tmp_path)
    told = node_class._resolve_source(address, context, "url")
    assert node_class._resolve_source(address, context, "auto") == told
    assert len(asked) == 2 and asked[0] == asked[1]
