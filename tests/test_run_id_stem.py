"""Run ids made from workflow names must be ids the run endpoints accept."""
from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.core.paths import name_on_disk, new_run_id, run_id_stem, safe_run_dir
from bionodulo.workflow.trigger_runner import WorkflowTriggerRunner


@pytest.mark.parametrize(
    ("name", "stem"),
    [
        ("Sin título", "Sin_titulo"),
        ("Análisis de RNA-seq", "Analisis_de_RNA-seq"),
        ("Índice", "Indice"),
        ("¿Qué falló?", "Que_fallo_"),
        ("基因组", "run"),
        ("", "run"),
        ("_private", "private"),
        ("RNA-seq QC", "RNA-seq_QC"),
    ],
)
def test_run_id_stem_folds_names_to_safe_ascii(name: str, stem: str) -> None:
    assert run_id_stem(name) == stem


def test_run_id_stem_keeps_the_length_limit() -> None:
    assert run_id_stem("a" * 50) == "a" * 30


@pytest.mark.parametrize("name", ["Sin título", "Índice", "", "¿Qué?", "基因组", "a" * 80])
def test_generated_run_ids_resolve_to_a_run_dir(tmp_path: Path, name: str) -> None:
    for run_id in (
        new_run_id(name),
        WorkflowTriggerRunner._default_run_id({"name": name}, {}),
    ):
        assert safe_run_dir(tmp_path, run_id) == tmp_path / run_id


def test_a_run_folder_is_named_as_it_was_made(tmp_path: Path) -> None:
    (tmp_path / "Other").mkdir()
    (tmp_path / "Assembly_1").mkdir()

    assert name_on_disk(tmp_path / "Assembly_1") == "Assembly_1"
    # Where the file system ignores capitals this opens the same folder; elsewhere there is none of that name.
    other = tmp_path / "assembly_1"
    assert name_on_disk(other) == ("Assembly_1" if other.exists() else "assembly_1")
    assert name_on_disk(tmp_path / "none" / "x") == "x"


def test_a_run_folder_opened_under_another_name_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """What macOS does with R1, on every system: the path keeps the name that was asked for and opens the folder."""
    for name in ("r0", "r1"):
        (tmp_path / name).mkdir()
    monkeypatch.setattr(Path, "samefile", lambda path, other: path.name.lower() == other.name)

    assert name_on_disk(tmp_path / "R1") == "r1"
