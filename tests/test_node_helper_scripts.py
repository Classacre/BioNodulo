"""Helper scripts shipped in ``bionodulo.nodes.scripts`` and run by built-in nodes."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

import bionodulo.nodes.scripts as scripts_package
from bionodulo.nodes.scripts import script_path
from bionodulo.nodes.scripts.pangenome_gene_plot import write_svg

SCRIPTS_DIR = Path(scripts_package.__file__).resolve().parent
BUILTIN_DIR = SCRIPTS_DIR.parent / "builtin"
HELPERS = sorted(path.name for path in SCRIPTS_DIR.iterdir() if path.is_file() and path.name != "__init__.py")


def test_there_are_helpers_to_check() -> None:
    assert "infer_stasis_clusters.py" in HELPERS
    assert "tximport_stringtie.R" in HELPERS


@pytest.mark.parametrize("name", HELPERS)
def test_script_path_resolves_every_helper(name: str) -> None:
    path = script_path(name)

    assert path.is_absolute()
    assert path.is_file()
    assert path == SCRIPTS_DIR / name


def test_script_path_rejects_a_missing_helper() -> None:
    with pytest.raises(FileNotFoundError, match="no_such_helper.py"):
        script_path("no_such_helper.py")


@pytest.fixture(scope="module")
def builtin_source() -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in BUILTIN_DIR.rglob("*.py"))


@pytest.mark.parametrize("name", HELPERS)
def test_every_helper_is_used_by_a_builtin_node(name: str, builtin_source: str) -> None:
    module = f"bionodulo.nodes.scripts.{Path(name).stem}"
    assert name in builtin_source or module in builtin_source, f"no built-in node runs {name}"


def _bstill_result(path: Path) -> Path:
    # Column 12 of each site row is the Empirical Bayes Factor the script thresholds.
    ebfs = [0.0] * 60
    for index in (5, 6, 7, 9, 30, 31, 33, 34, 52):
        ebfs[index] = 50.0
    rows = [[0.0] * 12 + [value] for value in ebfs]
    path.write_text(json.dumps({"MLE": {"content": {"0": rows}}}), encoding="utf-8")
    return path


def _run_stasis(input_path: Path, output_path: Path, *extra: str) -> dict:
    subprocess.run(
        [
            sys.executable,
            str(script_path("infer_stasis_clusters.py")),
            str(input_path),
            "--permutations",
            "200",
            "--output",
            str(output_path),
            *extra,
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(output_path.read_text(encoding="utf-8"))


def test_infer_stasis_clusters_is_reproducible_and_records_its_seed(tmp_path: Path) -> None:
    pytest.importorskip("scipy")
    source = _bstill_result(tmp_path / "bstill.json")

    first = _run_stasis(source, tmp_path / "first.json")
    second = _run_stasis(source, tmp_path / "second.json")

    assert first["parameters"]["seed"] == 0
    assert first["summary"] == second["summary"]
    assert first["clusters"] == second["clusters"]

    reseeded = _run_stasis(source, tmp_path / "reseeded.json", "--seed", "7")
    assert reseeded["parameters"]["seed"] == 7


def test_pangenome_gene_plot_escapes_gene_names(tmp_path: Path) -> None:
    matrix = tmp_path / "gene_presence_absence.Rtab"
    matrix.write_text(
        "Gene\tsample_a\tsample_b\n"
        "rpoB&<script>alert(1)</script>\t1\t1\n"
        "plain_gene\t1\t0\n",
        encoding="utf-8",
    )
    output = tmp_path / "plot.svg"

    write_svg(matrix, output)

    import xml.etree.ElementTree as ElementTree

    svg = output.read_text(encoding="utf-8")
    assert "<script>" not in svg
    labels = [element.text for element in ElementTree.fromstring(svg).iter("{http://www.w3.org/2000/svg}text")]
    assert "rpoB&<script>alert(1)</s" in labels
    assert "plain_gene" in labels
    assert "Isolates per gene cluster (first 2 of 2 clusters)" in labels
