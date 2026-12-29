"""Base classes of the contract models."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict


class ContractModel(BaseModel):
    """A payload with a fixed set of fields: a field the contract does not name is refused.

    Refusing unknown fields is what lets an example document, the worker's
    image check or a fixture replay notice that one side renamed a field.
    """

    model_config = ConfigDict(extra="forbid")


class OpenModel(BaseModel):
    """A document that may carry more than the contract names, such as a workflow graph."""

    model_config = ConfigDict(extra="allow")


def example(document: dict[str, Any]) -> ConfigDict:
    """Model configuration that records one valid example of the model.

    The example is written to the JSON Schema and to ``contract/fixtures``;
    the contract tests validate every one of them against its model.
    """
    return ConfigDict(json_schema_extra={"examples": [document]})
