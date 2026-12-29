"""The native workflow document: what the editor saves, the website stores and the engine runs.

The website keeps a workflow definition as an opaque blob; only the editor,
the MCP tools and the engine read inside it. Documents carry more than these
fields (editor view state, template metadata), so every level stays open.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import ConfigDict, Field

from bionodulo.contract._base import ContractModel, OpenModel, example


class SourcePort(ContractModel):
    """The output end of a link."""

    model_config = example({"node": "reads", "output": "file"})

    node: str
    output: str


class TargetPort(ContractModel):
    """The input end of a link."""

    model_config = example({"node": "fastqc", "input": "reads"})

    node: str
    input: str


class NodeUi(OpenModel):
    """Editor state of one node. The engine reads only ``muted`` and ``bypassed``."""

    model_config = example({"title": "Quality report", "collapsed": False, "muted": False, "bypassed": False})

    title: str | None = None
    color: str | None = None
    shape: Literal["round", "box", "card"] | None = None
    collapsed: bool | None = None
    previewCollapsed: bool | None = None
    pinned: bool | None = None
    muted: bool | None = Field(default=None, description="The node does not run and passes nothing on.")
    bypassed: bool | None = Field(default=None, description="The node does not run and passes its main input on.")
    output: bool | None = None
    promotedInputs: list[str] | None = Field(
        default=None,
        description="Written by older editors only; kept in saved documents and read by the export converters.",
    )
    paramsExpanded: Literal["more", "all"] | None = None
    shownParams: list[str] | None = None
    width: float | None = None
    height: float | None = None
    validation: dict[str, Any] | None = None


class WorkflowNode(OpenModel):
    """One node: an instance of a node type with its parameter values."""

    model_config = example({
        "id": "fastqc",
        "type": "fastqc",
        "position": [320, 80],
        "params": {"threads": 2},
        "ui": {"title": "Quality report"},
    })

    id: str
    type: str = Field(description="Node type id from the catalogue (GET /api/object_info).")
    position: tuple[float, float] = Field(description="Canvas position [x, y].")
    params: dict[str, Any] = Field(default_factory=dict)
    ui: NodeUi | None = None
    parentId: str | None = Field(default=None, description="The frame or subgraph this node belongs to.")


class WorkflowEdge(OpenModel):
    """A link from one node's output to another node's input."""

    model_config = ConfigDict(
        populate_by_name=True,
        json_schema_extra={"examples": [{
            "id": "reads-fastqc",
            "from": {"node": "reads", "output": "file"},
            "to": {"node": "fastqc", "input": "reads"},
        }]},
    )

    id: str
    from_: SourcePort = Field(alias="from")
    to: TargetPort


class WorkflowParameter(ContractModel):
    """A run-time parameter a workflow declares; nodes refer to it as ``{{name}}``."""

    model_config = example({"name": "sample", "type": "STRING", "required": True, "description": "Sample name"})

    name: str
    type: str
    required: bool | None = None
    default: Any = None
    value: Any = None
    description: str | None = None


class Workflow(OpenModel):
    """A workflow document as the editor exports it and the website stores its definition.

    The website keeps ``id``, ``name`` and ``description`` in its own columns and
    stores the rest as the definition; templates and exports carry all of them.
    """

    model_config = example({
        "version": "2.0",
        "app": "bionodulo",
        "name": "Read quality",
        "description": "FastQC on one FASTQ file.",
        "nodes": [
            {"id": "reads", "type": "file_input", "position": [0, 80], "params": {"path": "reads.fastq.gz"}},
            {"id": "fastqc", "type": "fastqc", "position": [320, 80], "params": {}},
        ],
        "edges": [{"id": "reads-fastqc", "from": {"node": "reads", "output": "file"},
                   "to": {"node": "fastqc", "input": "reads"}}],
        "groups": [],
        "outputs": {},
    })

    nodes: list[WorkflowNode]
    edges: list[WorkflowEdge]
    id: str | None = None
    version: str | None = None
    app: str | None = None
    name: str | None = None
    description: str | None = None
    groups: list[dict[str, Any]] | None = Field(
        default=None, description="Frames saved by older editors; frames are nodes of type \"group\" now.",
    )
    outputs: dict[str, str] | None = None
    environment: dict[str, Any] | None = None
    dependencies: dict[str, str] | None = None
    parameters: list[WorkflowParameter] | None = None
    comments: list[dict[str, Any]] | None = Field(
        default=None, description="Collaboration comments, stored flat (threads through parent_id).",
    )
