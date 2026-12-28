"""The committed contract/ folder is exactly what the export writes, and the emitter refuses what it cannot type."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from bionodulo.contract import _emit_ts as ts
from bionodulo.contract.__main__ import export, main

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_DIR = REPO_ROOT / "contract"
HAND_WRITTEN = {"README.md", "LICENSE"}


def _files(root: Path) -> dict[str, bytes]:
    return {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file() and path.relative_to(root).as_posix() not in HAND_WRITTEN
    }


def test_committed_contract_matches_a_fresh_export(tmp_path: Path) -> None:
    assert main(["export", "--out", str(tmp_path)]) == 0
    fresh, committed = _files(tmp_path), _files(CONTRACT_DIR)
    assert sorted(fresh) == sorted(committed), "run: python -m bionodulo.contract export --out contract"
    stale = [name for name in fresh if fresh[name] != committed[name]]
    assert not stale, f"regenerate contract/ (python -m bionodulo.contract export --out contract): {stale}"


def test_export_is_deterministic_and_lf_only(tmp_path: Path) -> None:
    export(tmp_path / "a")
    export(tmp_path / "b")
    first, second = _files(tmp_path / "a"), _files(tmp_path / "b")
    assert first == second
    for name, content in first.items():
        assert b"\r" not in content, name
        assert content.endswith(b"\n"), name
    assert first["index.ts"].startswith(b"// GENERATED")
    schema = json.loads(first["schema.json"])
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    assert list(schema["$defs"]) == sorted(schema["$defs"])


def test_export_removes_fixtures_of_models_that_are_gone_and_keeps_other_files(tmp_path: Path) -> None:
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "RemovedModel.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("kept\n", encoding="utf-8")
    export(tmp_path)
    assert not (tmp_path / "fixtures" / "RemovedModel.json").exists()
    assert (tmp_path / "README.md").read_text(encoding="utf-8") == "kept\n"
    assert (tmp_path / "fixtures" / "Workflow.json").is_file()


def test_the_contract_imports_nothing_else_from_bionodulo() -> None:
    code = (
        "import sys, bionodulo.contract._export, bionodulo.contract.__main__\n"
        "print('\\n'.join(sorted(m for m in sys.modules if m.startswith('bionodulo'))))\n"
    )
    loaded = subprocess.run(
        [sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    ).stdout.split()
    assert loaded and all(name == "bionodulo" or name.startswith("bionodulo.contract") for name in loaded), loaded


@pytest.mark.parametrize(
    "schema",
    [
        {"allOf": [{"type": "string"}]},
        {"oneOf": [{"type": "string"}, {"type": "integer"}]},
        {"type": ["string", "null"]},
        {"type": "object", "properties": {"a": {"type": "string"}}},
        {"type": "object", "additionalProperties": False},
        {"type": "object", "patternProperties": {"^x": {"type": "string"}}},
        {"type": "array", "prefixItems": [{"type": "number"}], "minItems": 1},
        {"$ref": "#/$defs/NotExported"},
        {"$ref": "other.json#/Thing"},
        {"not": {"type": "string"}},
    ],
)
def test_unsupported_schema_constructs_raise_instead_of_widening(schema: dict[str, object]) -> None:
    with pytest.raises(ts.ContractEmitError):
        ts.type_of(schema, known={"Exported"})


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "string", "maxLength": 4}, "string"),
        ({"anyOf": [{"$ref": "#/$defs/Exported"}, {"type": "null"}]}, "Exported | null"),
        ({"type": "array", "items": {"anyOf": [{"type": "integer"}, {"type": "null"}]}}, "(number | null)[]"),
        ({"type": "array", "prefixItems": [{"type": "number"}, {"type": "number"}], "minItems": 2, "maxItems": 2},
         "[number, number]"),
        ({"type": "object", "additionalProperties": {"type": "string"}}, "Record<string, string>"),
        ({"type": "object", "additionalProperties": True}, "Record<string, unknown>"),
        ({"enum": ["a", "b"], "type": "string"}, '"a" | "b"'),
        ({"const": 1, "type": "integer"}, "1"),
        ({"title": "Anything"}, "unknown"),
    ],
)
def test_supported_constructs_map_to_typescript(schema: dict[str, object], expected: str) -> None:
    assert ts.type_of(schema, known={"Exported"}) == expected
