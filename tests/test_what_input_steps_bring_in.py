"""The catalogue marks what an input step brings into the workflow, so that the editor gives it a path field.

The mark follows from the category of the step and the declared type of the
input, not from a list of names: a custom step of that category gets it too.
"""

from __future__ import annotations

from typing import Any

import pytest

from bionodulo.nodes.node_info import node_info
from bionodulo.nodes.registry import NodeRegistry
from tests.templates.test_input_step_heights import FIELDS


def _step(spec: Any, category: str = "input") -> Any:
    """A step class by its looks alone: a real one would register itself."""
    from bionodulo.nodes.builtin.input_family.file import InputFileNode

    names = {
        "CATEGORY": category,
        "INPUT_TYPES": classmethod(lambda cls: {"required": {"mine": spec}}),
        "__module__": "tests.custom_step",
        "__init_subclass__": classmethod(lambda cls, **kwargs: None),
    }
    return type("MyReads", (), {**{key: getattr(InputFileNode, key) for key in dir(InputFileNode) if not key.startswith("__")}, **names})


def _mark(spec: Any, category: str = "input") -> str | None:
    return node_info(_step(spec, category))["input"]["required"]["mine"][1].get("brings_in")


def test_only_the_files_and_folders_of_the_input_steps_are_marked() -> None:
    registry = NodeRegistry.create_isolated()
    registry.load_builtin_nodes()
    marked: dict[str, dict[str, str]] = {}
    for node_type, info in registry.object_info().items():
        for section in ("required", "optional", "hidden"):
            for name, (_type, config) in (info["input"].get(section) or {}).items():
                if "brings_in" in config:
                    marked.setdefault(node_type, {})[name] = config["brings_in"]
    assert {node_type: list(names) for node_type, names in marked.items()} == FIELDS
    folders = [(node_type, name) for node_type, names in marked.items() for name, kind in names.items() if kind == "folder"]
    assert folders == [("input_directory", "directory")]


@pytest.mark.parametrize(("declared", "kind"), [
    ("FASTQ", "file"), ("FASTQ_LIST", "file"), ("VCF|VCF_GZ", "file"), (("BAM", "CRAM"), "file"), ("MODEL_FILE", "file"),
    ("DIRECTORY", "folder"), ("INDEX_DIR", "folder"), ("KRAKEN_DB_DIR", "folder"), ("FILE|DIRECTORY", "file"),
    ("STRING", None), ("INT", None), ("DATAFRAME", None), ("ANY", None), (["a", "b"], None),
])
def test_the_declared_type_decides(declared: Any, kind: str | None) -> None:
    assert _mark((declared, {})) == kind


def test_the_category_decides_and_a_port_or_a_choice_stays_one() -> None:
    assert _mark(("FASTQ", {}), "Input") == "file"
    assert _mark(("FASTQ", {}), "alignment") is None
    assert _mark(("FASTQ", {"forceInput": True})) is None
    assert _mark(("FASTQ", {"link": True})) is None
    assert _mark(("FILE", {"options": ["hg38", "mm39"]})) is None
