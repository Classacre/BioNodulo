from __future__ import annotations

import pytest

from bionodulo.nodes.contract.compiler import CatalogCompiler, CatalogError
from bionodulo.nodes.contract.model import (
    ExecutionKind,
    NodeIdentity,
    NodeOwnership,
    NodePresentation,
    NodeSpec,
)
from bionodulo.nodes.contract.parameters import ParameterSpec, ValueKind


def _spec(*, stable_id: str = "legacy::String Value", machine_id: str = "string_primitive") -> NodeSpec:
    return NodeSpec(
        identity=NodeIdentity(
            stable_id=stable_id,
            machine_id=machine_id,
            contract_version="2.0.0",
            implementation_version="1.0.0",
        ),
        presentation=NodePresentation(
            display_name="String",
            description="Emit a string.",
            palette_path=("Core", "Values"),
            domain_tags=("core",),
            operation_kind="source",
            owner=NodeOwnership.BIONODULO_CORE,
        ),
        parameters=(ParameterSpec(parameter_id="value", kind=ValueKind.STRING, required=True),),
        execution_kind=ExecutionKind.PYTHON,
        execution_factory="bionodulo.nodes.catalog.core.values.string:build_plan",
    )


def test_compiler_rejects_duplicate_ids_and_digest_is_stable() -> None:
    compiler = CatalogCompiler()
    spec = _spec()
    with pytest.raises(CatalogError, match="duplicate node_id"):
        compiler.compile((spec, spec))
    first = compiler.compile((spec,))
    second = compiler.compile((spec,))
    assert first.catalog_digest == second.catalog_digest
    assert first.node_index["catalog_digest"] == first.catalog_digest


def test_compile_modules_fails_closed_on_import_error() -> None:
    def broken_importer(_module_name: str) -> object:
        raise RuntimeError("broken")

    with pytest.raises(CatalogError, match="broken"):
        CatalogCompiler(importer=broken_importer).compile_modules(("bad.module",))
