"""Run ids made from workflow names must be ids the run endpoints accept."""
from __future__ import annotations

from pathlib import Path

import pytest

from bionodulo.api.routes import _generate_run_id
from bionodulo.core.paths import run_id_stem, safe_run_dir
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
        _generate_run_id(name),
        WorkflowTriggerRunner._default_run_id({"name": name}, {}),
    ):
        assert safe_run_dir(tmp_path, run_id) == tmp_path / run_id
