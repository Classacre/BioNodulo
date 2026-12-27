"""What ROBUST Designer needs from its installation: its tools, their versions and its data files."""

from __future__ import annotations

import csv
import hashlib
import re
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from bionodulo.environments.constants import PACKAGE_MIN_VERSIONS
from bionodulo.environments.plan import (
    _manifest_text_for_plan,
    get_environment_plan_id,
    nodes_at_every_level,
    workflow_to_environment_plan,
)
from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class
from tests.support.templates import load_template

ROOT = Path(__file__).resolve().parents[1]
ENVIRONMENT_ID = "db446556e9c86920"


def test_its_tools_install_from_a_committed_lock(builtin_registry: NodeRegistry) -> None:
    plan = workflow_to_environment_plan(load_template("robust_designer"), builtin_registry)

    assert plan.named_environments == ()
    assert plan.default_packages == ("awscli", "numpy", "ont-modkit", "pod5", "samtools", "viennarna")
    assert get_environment_plan_id(plan) == ENVIRONMENT_ID

    bundle = ROOT / "bionodulo" / "environments" / "locks" / ENVIRONMENT_ID
    assert (bundle / "pixi.toml").read_text(encoding="utf-8") == _manifest_text_for_plan(plan)
    lock = yaml.safe_load((bundle / "pixi.lock").read_text(encoding="utf-8"))
    files = {item["conda"].rpartition("/")[2] for item in lock["environments"]["default"]["packages"]["linux-64"]}
    # awscli 2.36.2 and pod5 0.3.44 could not be installed together.
    assert any(name.startswith("pod5-0.3.49-") for name in files)
    assert any(name.startswith("awscli-2.36.2-") for name in files)


def test_the_pod5_step_names_one_version() -> None:
    node = builtin_node_class("pod5_subset")
    version = PACKAGE_MIN_VERSIONS["pod5"]

    assert node.VERSION == version
    assert node.PACKAGE_CONSTRAINT == f"pod5 = {version}"
    assert node.CONDA_PACKAGE_CONSTRAINTS == {"pod5": version}


def test_the_gates_files_hold_the_same_bytes_on_a_windows_checkout(tmp_path: Path) -> None:
    if not (ROOT / ".git").exists():
        pytest.skip("not a Git checkout, so there is nothing to check out")
    manifest = (ROOT / "templates" / "data" / "accession_manifest.tsv").read_text(encoding="utf-8")
    expected = {
        row["file"]: row["sha256"]
        for row in csv.DictReader(manifest.splitlines(), delimiter="\t")
        if row["file"].startswith("data/")
    }
    assert len(expected) == 8

    # Git for Windows converts line endings on checkout unless .gitattributes says otherwise.
    subprocess.run(
        ["git", "-c", "core.autocrlf=true", "checkout-index", "-f", f"--prefix={tmp_path.as_posix()}/", "--", *expected],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )

    assert {name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest() for name in expected} == expected


def _texts(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _texts(item)
    elif isinstance(value, list):
        for item in value:
            yield from _texts(item)


def test_the_desktop_ships_every_data_file_the_template_names() -> None:
    named: set[str] = set()
    fetched: set[str] = set()
    for node in nodes_at_every_level(load_template("robust_designer")):
        # An S3 key is the name of an object in a bucket, whatever it looks like.
        params = {
            name: value
            for name, value in node.get("params", {}).items()
            if (node["type"], name) != ("s3_download", "key")
        }
        # A value may hold a table with one file per line.
        words = {word for text in _texts(params) for word in text.split()}
        named |= {word for word in words if word.startswith("data/")}
        fetched |= {word for word in words if word.startswith("examples/data/")}
    # The PERSIST construct panel is fetched at run time (example_data.py), so
    # the template names it under examples/data/ and no installer carries it.
    assert "examples/data/mrna_design/constructs.tsv" in fetched
    assert {"data/egfp_u55762.fasta"} <= named

    source = (ROOT / "desktop" / "scripts" / "backend-files.mjs").read_text(encoding="utf-8")
    [listed] = re.findall(r"const BUNDLED_DATA_FILES = \[(.*?)\];", source, re.DOTALL)
    shipped = {f"data/{name}" for name in re.findall(r'"([^"]+)"', listed)}

    assert sorted(named - shipped) == []
