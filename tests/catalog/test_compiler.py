from __future__ import annotations

import re

import pytest

from bionodulo.nodes.contract.artifacts import ArtifactPort, Cardinality
from bionodulo.nodes.contract.compiler import CatalogError, validate_specs
from bionodulo.nodes.contract.model import (
    ExecutionKind,
    NodeIdentity,
    NodeOwnership,
    NodePresentation,
    NodeSpec,
)
from bionodulo.nodes.contract.parameters import ParameterSpec, ValueKind


def _spec(
    *,
    stable_id: str = "legacy::String Value",
    machine_id: str = "string_primitive",
    description: str = "Emit a string.",
    artifact_inputs: tuple[ArtifactPort, ...] = (),
) -> NodeSpec:
    return NodeSpec(
        identity=NodeIdentity(
            stable_id=stable_id,
            machine_id=machine_id,
            contract_version="2.0.0",
            implementation_version="1.0.0",
        ),
        presentation=NodePresentation(
            display_name="String",
            description=description,
            palette_path=("Core", "Values"),
            domain_tags=("core",),
            operation_kind="source",
            owner=NodeOwnership.BIONODULO_CORE,
        ),
        artifact_inputs=artifact_inputs,
        parameters=(ParameterSpec(parameter_id="value", kind=ValueKind.STRING, required=True),),
        execution_kind=ExecutionKind.PYTHON,
        execution_factory="bionodulo.nodes.catalog.core.values.string:build_plan",
    )


def test_validate_specs_rejects_duplicate_ids_and_digest_is_stable() -> None:
    spec = _spec()
    with pytest.raises(CatalogError, match="duplicate node_id"):
        validate_specs((spec, spec))
    first = validate_specs((spec,))
    second = validate_specs((spec,))
    assert first.specs == (spec,)
    assert first.catalog_digest == second.catalog_digest
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", first.catalog_digest)


def test_validate_specs_orders_by_stable_id_and_digests_every_contract() -> None:
    alpha = _spec(stable_id="legacy::Alpha", machine_id="alpha")
    beta = _spec(stable_id="legacy::Beta", machine_id="beta")
    changed_beta = _spec(stable_id="legacy::Beta", machine_id="beta", description="Emit another string.")

    forward = validate_specs((alpha, beta))
    backward = validate_specs((beta, alpha))

    assert forward.specs == backward.specs == (alpha, beta)
    assert forward.catalog_digest == backward.catalog_digest
    assert validate_specs((alpha, changed_beta)).catalog_digest != forward.catalog_digest
    assert validate_specs((alpha,)).catalog_digest != forward.catalog_digest


def test_validate_specs_rejects_alias_collisions_empty_input_and_unknown_artifact_types() -> None:
    with pytest.raises(CatalogError, match="collides|duplicate"):
        validate_specs((_spec(), _spec(stable_id="string_primitive", machine_id="other_string")))
    with pytest.raises(CatalogError, match="at least one NodeSpec"):
        validate_specs(())
    unknown_port = ArtifactPort(port_id="reads", artifact_type="alignment.bam", cardinality=Cardinality.ONE)
    with pytest.raises(CatalogError, match="unknown artifact type alignment.bam"):
        validate_specs((_spec(artifact_inputs=(unknown_port,)),))
