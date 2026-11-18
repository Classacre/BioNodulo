"""Custom node package metadata for BioNodulo.

Reads the ``bionodulo.toml`` manifest of a third-party custom node package.
"""
from __future__ import annotations

import dataclasses
import tomllib
from pathlib import Path
from typing import Any

@dataclasses.dataclass(frozen=True)
class CustomNodePackage:
    """Manifest-backed metadata for a custom node package."""

    name: str
    version: str
    directory: str
    description: str = ""
    repository: str = ""
    entrypoints: list[str] = dataclasses.field(default_factory=list)
    requirements: list[str] = dataclasses.field(default_factory=list)
    manifest_path: str = ""
    manifest_present: bool = False
    valid: bool = True
    errors: list[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize package metadata for manager/UI consumers."""
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "repository": self.repository,
            "entrypoints": list(self.entrypoints),
            "requirements": list(self.requirements),
            "directory": self.directory,
            "manifest_path": self.manifest_path,
            "manifest_present": self.manifest_present,
            "valid": self.valid,
            "errors": list(self.errors),
        }


def load_package_manifest(package_dir: str | Path) -> CustomNodePackage:
    """Load and validate a custom node package manifest.

    The manifest lives at ``bionodulo.toml`` and uses a ``[package]`` table.
    Required fields are ``name`` and ``version``. Optional fields are
    ``description``, ``repository``, ``entrypoints``, and ``requirements``.
    """
    path = Path(package_dir)
    manifest_path = path / "bionodulo.toml"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Custom node package manifest not found: {manifest_path}")

    data = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    package = data.get("package", {})
    if not isinstance(package, dict):
        raise ValueError("bionodulo.toml must contain a [package] table")

    errors: list[str] = []
    name = _string_field(package, "name")
    version = _string_field(package, "version")
    if not name:
        errors.append("package.name is required")
    if not version:
        errors.append("package.version is required")
    if errors:
        raise ValueError("; ".join(errors))

    entrypoints = _string_list_field(package, "entrypoints")
    requirements = _string_list_field(package, "requirements")

    return CustomNodePackage(
        name=name,
        version=version,
        description=_string_field(package, "description"),
        repository=_string_field(package, "repository"),
        entrypoints=entrypoints,
        requirements=requirements,
        directory=path.name,
        manifest_path=str(manifest_path),
        manifest_present=True,
        valid=True,
        errors=[],
    )


def _string_field(data: dict[str, Any], key: str) -> str:
    value = data.get(key, "")
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"package.{key} must be a string")
    return value.strip()


def _string_list_field(data: dict[str, Any], key: str) -> list[str]:
    value = data.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"package.{key} must be a list of strings")
    result: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ValueError(f"package.{key} must be a list of strings")
        if item.strip():
            result.append(item.strip())
    return result
