"""Read and validate declarative CWL catalogs.

``python -m bionodulo.nodes.import_cwl`` validates every catalog before it
writes it: every spec must validate, node IDs and aliases must be unique, and
every artifact port must name a registered artifact type.  The result carries
the specs in stable-ID order and one digest over their contract digests.  The
registry and the importer read stored entries through ``parse_catalog_entry``.
Nothing here imports or runs an execution factory.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable
from dataclasses import dataclass

from bionodulo.nodes.contract.artifacts import ARTIFACT_REGISTRY
from bionodulo.nodes.contract.model import NodeSpec


class CatalogError(ValueError):
    """Raised when an explicit catalog input cannot be validated."""


# Fields that node contracts no longer have, with the one value every catalog
# written before their removal carries. An entry that still sets one of them to
# anything else is refused rather than loaded without it.
_RETIRED_EMPTY_FIELDS: dict[str, object] = {
    "evidence": None,
    "retained_evidence": None,
    "maturity": None,
    "secrets": [],
}


def parse_catalog_entry(entry: object) -> NodeSpec:
    """Validate one stored catalog entry, accepting the retired fields only empty."""

    if not isinstance(entry, dict):
        raise CatalogError("declarative catalog entries must be JSON objects")
    current = dict(entry)
    for field, empty in _RETIRED_EMPTY_FIELDS.items():
        if field not in current:
            continue
        value = current.pop(field)
        if type(value) is not type(empty) or value != empty:
            identity = current.get("identity")
            stable_id = identity.get("stable_id") if isinstance(identity, dict) else None
            raise CatalogError(
                f"declarative catalog entry {stable_id or '<unknown>'} sets {field!r}; node contracts no longer "
                f"carry release evidence, maturity or secrets, so the entry must be imported again"
            )
    return NodeSpec.model_validate_json(json.dumps(current))


@dataclass(frozen=True, slots=True)
class CompiledCatalog:
    """Validated specs in stable-ID order and the digest that identifies them."""

    specs: tuple[NodeSpec, ...]
    catalog_digest: str


def _validate_factory(factory: str) -> None:
    # NodeSpec already performs the strict syntax validation.  Retaining this
    # guard here gives a stable CatalogError when a trusted constructed model is
    # handed to the validator.
    if not isinstance(factory, str) or factory.count(":") != 1:
        raise CatalogError(f"invalid execution factory: {factory!r}")
    module, symbol = factory.split(":", 1)
    if not module or not symbol:
        raise CatalogError(f"invalid execution factory: {factory!r}")


def _validate_artifact_ports(spec: NodeSpec) -> None:
    for port in (*spec.artifact_inputs, *spec.outputs):
        try:
            # A self-compatibility lookup validates registration while
            # avoiding assumptions about a particular ArtifactType class.
            ARTIFACT_REGISTRY.is_type_compatible(port.artifact_type, port.artifact_type)
        except Exception as error:
            raise CatalogError(
                f"node {spec.identity.stable_id} references unknown artifact type "
                f"{port.artifact_type}: {error}"
            ) from error


def validate_specs(specs: Iterable[NodeSpec]) -> CompiledCatalog:
    """Validate a sequence of node specs and digest them deterministically."""

    try:
        raw_specs = tuple(specs)
    except TypeError as error:
        raise CatalogError("catalog specs must be an iterable") from error
    if not raw_specs:
        raise CatalogError("catalog validation requires at least one NodeSpec")

    by_stable: dict[str, NodeSpec] = {}
    by_machine: dict[str, NodeSpec] = {}
    by_alias: dict[str, str] = {}
    for index, raw_spec in enumerate(raw_specs):
        try:
            spec = NodeSpec.model_validate(raw_spec)
        except Exception as error:
            raise CatalogError(f"invalid NodeSpec at index {index}: {error}") from error

        stable_id = spec.identity.stable_id
        machine_id = spec.identity.machine_id
        if stable_id in by_stable:
            raise CatalogError(f"duplicate node_id: {stable_id}")
        if machine_id in by_machine:
            raise CatalogError(f"duplicate machine_id: {machine_id}")
        if stable_id in by_machine or machine_id in by_stable:
            raise CatalogError(f"node ID collides across stable and machine IDs: {stable_id}/{machine_id}")

        for alias in (*spec.identity.aliases, machine_id):
            if alias in by_alias or alias in by_stable or alias in by_machine:
                raise CatalogError(f"duplicate node alias: {alias}")
            by_alias[alias] = stable_id

        _validate_artifact_ports(spec)
        _validate_factory(spec.execution_factory)
        by_stable[stable_id] = spec
        by_machine[machine_id] = spec

    ordered = tuple(by_stable[stable_id] for stable_id in sorted(by_stable))
    # Each contract digest already covers the spec's identity, ports,
    # parameters, environment and execution factory.
    payload = {
        "schema_version": 1,
        "node_contract_digests": {spec.identity.stable_id: spec.contract_digest() for spec in ordered},
    }
    encoded = json.dumps(payload, ensure_ascii=True, separators=(",", ":"), sort_keys=True).encode("ascii")
    return CompiledCatalog(specs=ordered, catalog_digest="sha256:" + hashlib.sha256(encoded).hexdigest())


__all__ = ["CatalogError", "CompiledCatalog", "parse_catalog_entry", "validate_specs"]
