"""The schema every assistant tool is declared with.

``tools``, ``research_tools`` and ``skills`` each define tools with these
types. Keeping them out of ``tools`` lets ``tools`` import the other two
modules' tool lists without a circular import.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class ToolParameter:
    """Schema for a single tool parameter."""

    name: str
    type: str
    description: str
    required: bool = True
    default: Any = None
    #: What an entry of a list is, as a JSON schema.
    items: dict[str, Any] | None = None


@dataclass
class ToolDefinition:
    """Definition of a tool available to the AI."""

    name: str
    description: str
    parameters: list[ToolParameter]
    execute: Callable[..., Any] = field(repr=False)
    mutates: bool = False
    # Tools that plant code or run programs the user installed are neither
    # advertised nor executed unless the user turned on the code-tools
    # setting: retrieved paper text can steer the model.
    requires_opt_in: bool = False


def workspace_root(ctx: Any) -> Path:
    """The workspace a tool works in: the app's project root, else the repository."""
    project_root = getattr(ctx.settings, "project_root", None)
    return Path(project_root) if project_root else REPO_ROOT
