"""The answer of POST /api/workflow/validate, which the website also calls before a cloud run."""

from __future__ import annotations

from typing import Any

from pydantic import Field

from bionodulo.contract._base import ContractModel, example


class EnvironmentReadiness(ContractModel):
    """Whether the workflow's tool environment can be installed without solving it again.

    Cloud workers refuse to solve an environment at run time, so the website
    refuses a run whose lock is not available before it starts a machine.
    """

    model_config = example({
        "id": "env-3f9a1c2b7d4e",
        "packages": ["fastqc"],
        "lock_available": True,
    })

    id: str | None
    packages: list[str]
    lock_available: bool | None = Field(description="null when the check could not tell.")
    execution_ready: bool | None = Field(default=None, description="false when a node can never run (blockers).")
    blockers: list[str] | None = None
    manifest: str | None = Field(default=None, description="The environment manifest, sent only when no lock is available.")


class GpuNode(ContractModel):
    """A node that needs a GPU."""

    model_config = example({"id": "basecall", "type": "dorado_basecaller"})

    id: str
    type: str


class PreflightFacts(ContractModel):
    """What the website needs to admit a cloud run, computed from the node catalogue."""

    model_config = example({
        "execution_node_ids": ["reads", "fastqc"],
        "requires_gpu": False,
        "gpu_nodes": [],
        "reserved_node_types": [],
    })

    execution_node_ids: list[str] = Field(description="The nodes that execute, in run order (no notes, reroutes or frames).")
    requires_gpu: bool
    gpu_nodes: list[GpuNode]
    reserved_node_types: list[str] = Field(description="Catalogue definitions that cannot execute.")


class PreflightReport(ContractModel):
    """The validation report of one workflow."""

    model_config = example({
        "valid": True,
        "errors": [],
        "warnings": [],
        "sorted_node_order": ["reads", "fastqc"],
        "semantics": {},
        "environment": {"id": "env-3f9a1c2b7d4e", "packages": ["fastqc"], "lock_available": True},
        "preflight": {
            "execution_node_ids": ["reads", "fastqc"],
            "requires_gpu": False,
            "gpu_nodes": [],
            "reserved_node_types": [],
        },
    })

    valid: bool
    errors: list[str]
    warnings: list[str]
    sorted_node_order: list[str]
    semantics: dict[str, Any]
    environment: EnvironmentReadiness
    preflight: PreflightFacts | None = Field(
        default=None, description="Absent from a backend that does not compute these facts yet.",
    )
