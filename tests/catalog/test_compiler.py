from __future__ import annotations

import json
import re

import pytest

from bionodulo.nodes.contract.artifacts import ArtifactPort, Cardinality
from bionodulo.nodes.contract.compiler import CatalogError, parse_catalog_entry, validate_specs
from bionodulo.nodes.contract.model import NodeSpec

from .test_node_spec import identity, presentation, spec


def _spec(
    *,
    stable_id: str = "cwl::samtools_sort",
    machine_id: str = "samtools_sort",
    description: str = "Sort a BAM alignment file.",
    artifact_inputs: tuple[ArtifactPort, ...] = (),
) -> NodeSpec:
    return spec(
        identity=identity(stable_id=stable_id, machine_id=machine_id),
        presentation=presentation(description=description),
        artifact_inputs=artifact_inputs,
    )


def test_validate_specs_rejects_duplicate_ids_and_digest_is_stable() -> None:
    first_spec = _spec()
    with pytest.raises(CatalogError, match="duplicate node_id"):
        validate_specs((first_spec, first_spec))
    first = validate_specs((first_spec,))
    second = validate_specs((first_spec,))
    assert first.specs == (first_spec,)
    assert first.catalog_digest == second.catalog_digest
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", first.catalog_digest)


def test_validate_specs_orders_by_stable_id_and_digests_every_contract() -> None:
    alpha = _spec(stable_id="cwl::alpha", machine_id="alpha")
    beta = _spec(stable_id="cwl::beta", machine_id="beta")
    changed_beta = _spec(stable_id="cwl::beta", machine_id="beta", description="Sort another file.")

    forward = validate_specs((alpha, beta))
    backward = validate_specs((beta, alpha))

    assert forward.specs == backward.specs == (alpha, beta)
    assert forward.catalog_digest == backward.catalog_digest
    assert validate_specs((alpha, changed_beta)).catalog_digest != forward.catalog_digest
    assert validate_specs((alpha,)).catalog_digest != forward.catalog_digest


def test_validate_specs_rejects_alias_collisions_empty_input_and_unknown_artifact_types() -> None:
    with pytest.raises(CatalogError, match="collides|duplicate"):
        validate_specs((_spec(), _spec(stable_id="samtools_sort", machine_id="other_sort")))
    with pytest.raises(CatalogError, match="at least one NodeSpec"):
        validate_specs(())
    unknown_port = ArtifactPort(port_id="reads", artifact_type="alignment.bam", cardinality=Cardinality.ONE)
    with pytest.raises(CatalogError, match="unknown artifact type alignment.bam"):
        validate_specs((_spec(artifact_inputs=(unknown_port,)),))


def _stored(**retired: object) -> dict[str, object]:
    """A catalog entry as import_cwl wrote it before the retired fields were removed."""

    entry = json.loads(_spec().model_dump_json())
    entry.update(retired)
    return entry


def test_stored_entries_with_empty_retired_fields_still_load() -> None:
    entry = _stored(maturity=None, retained_evidence=None, evidence=None, secrets=[])

    loaded = parse_catalog_entry(entry)

    assert loaded == _spec()
    assert loaded.contract_digest() == _spec().contract_digest()
    assert parse_catalog_entry(_stored()) == loaded


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("maturity", {"schema_version": 1, "assessments": []}),
        ("retained_evidence", {"artifacts": []}),
        ("evidence", {"schema_version": 2}),
        ("secrets", [{"secret_id": "token", "environment_variable": "TOKEN", "required": True}]),
        ("secrets", None),
        ("maturity", False),
    ),
)
def test_stored_entries_that_set_a_retired_field_are_refused(field: str, value: object) -> None:
    with pytest.raises(CatalogError, match=f"cwl::samtools_sort sets '{field}'"):
        parse_catalog_entry(_stored(**{field: value}))


def test_stored_entries_must_be_objects_and_valid_contracts() -> None:
    with pytest.raises(CatalogError, match="JSON objects"):
        parse_catalog_entry([])
    with pytest.raises(ValueError, match="extra_forbidden"):
        parse_catalog_entry(_stored(released=True))
