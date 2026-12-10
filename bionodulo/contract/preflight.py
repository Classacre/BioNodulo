"""The answer of POST /api/workflow/validate, which the website also calls before a cloud run."""

from __future__ import annotations

from enum import StrEnum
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

    execution_node_ids: list[str] = Field(description="The nodes that execute, in run order (no notes or frames).")
    requires_gpu: bool
    gpu_nodes: list[GpuNode]
    reserved_node_types: list[str] = Field(description="Catalogue definitions that cannot execute.")


class ValidationErrorCode(StrEnum):
    """What kind of error validation found; the editor marks nodes by it."""

    MISSING_REQUIRED_INPUT = "missing_required_input"
    MISSING_REQUIRED_VALUE = "missing_required_value"
    UNREGISTERED_TYPE = "unregistered_type"
    UNKNOWN_PORT = "unknown_port"
    INVALID_NODE_ID = "invalid_node_id"
    DUPLICATE_NODE_ID = "duplicate_node_id"
    EMPTY_NODE = "empty_node"
    INVALID_NODE = "invalid_node"
    MISSING_NODE_ID = "missing_node_id"
    MISSING_TYPE = "missing_type"
    INVALID_TYPE = "invalid_type"
    INVALID_NODE_VALUES = "invalid_node_values"
    UNKNOWN_PARAMETER = "unknown_parameter"
    CYCLE = "cycle"
    MISSING_SUBGRAPH_WORKFLOW = "missing_subgraph_workflow"
    INVALID_SUBGRAPH_PORT = "invalid_subgraph_port"
    SEMANTIC_VIOLATION = "semantic_violation"
    INVALID_NODES = "invalid_nodes"
    INVALID_EDGES = "invalid_edges"
    INVALID_PARAMETER = "invalid_parameter"
    UNKNOWN_NODE = "unknown_node"
    UNKNOWN_TARGET_NODE = "unknown_target_node"
    SUBGRAPH_TOO_DEEP = "subgraph_too_deep"


class NodeError(ContractModel):
    """One error of one node. A node inside a subgraph reports on its subgraph node."""

    model_config = example({
        "code": "missing_required_input",
        "message": "Node 'fastqc' (fastqc) missing required input 'reads'",
        "input": "reads",
    })

    code: ValidationErrorCode
    message: str = Field(description="The same text as the entry of errors.")
    input: str | None = Field(default=None, description="The input concerned, for the two missing_required codes.")


class GraphError(ContractModel):
    """One error of the workflow as a whole."""

    model_config = example({
        "code": "cycle",
        "message": "Cycle detected: Workflow contains a cycle. Remaining nodes: {'a', 'b'}",
    })

    code: ValidationErrorCode
    message: str


class PreflightReport(ContractModel):
    """The validation report of one workflow."""

    # A real answer of POST /api/workflow/validate (reads -> FastQC -> MultiQC), from a
    # backend that has the environment lock.
    model_config = example({
        "valid": True,
        "errors": [],
        "warnings": [
            "node 'reads' (type input_file) has no semantic contract; its data state is unknown",
            "node 'fastqc' (type fastqc) has no semantic contract; its data state is unknown",
            "node 'report' (type multiqc) has no semantic contract; its data state is unknown",
        ],
        "sorted_node_order": ["reads", "fastqc", "report"],
        "semantics": {
            "ok": True,
            "violations": [],
            "suggestions": [],
            "warnings": [
                "node 'reads' (type input_file) has no semantic contract; its data state is unknown",
                "node 'fastqc' (type fastqc) has no semantic contract; its data state is unknown",
                "node 'report' (type multiqc) has no semantic contract; its data state is unknown",
            ],
            "node_states": {"reads": {}, "fastqc": {}, "report": {}},
            "checks": [],
            "verification": "unverified",
            "scope": (
                "static declared contracts only; file contents and binary identity are not inspected here. "
                "Successful artifact-validation nodes emit separate runtime evidence"
            ),
            "evidence_basis": {
                "edge_states": "declared_postconditions",
                "artifact_contents": "not_inspected",
                "binary_identity": "not_inspected",
            },
        },
        "environment": {"id": "b3652c3f60039c6f", "packages": ["fastqc", "multiqc"], "lock_available": True},
        "preflight": {
            "execution_node_ids": ["reads", "fastqc", "report"],
            "requires_gpu": False,
            "gpu_nodes": [],
            "reserved_node_types": [],
        },
        "node_errors": {},
        "graph_errors": [],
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
    node_errors: dict[str, list[NodeError]] = Field(
        default_factory=dict,
        description="The errors by node id; absent from a backend that does not sort them yet.",
    )
    graph_errors: list[GraphError] = Field(
        default_factory=list,
        description="The errors that concern no single node; absent from a backend that does not sort them yet.",
    )
