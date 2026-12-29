"""YAML loading that refuses ambiguous mappings.

A descriptor with a repeated key would otherwise keep whichever value came
last, so two readers could disagree on what the document says.
"""

from __future__ import annotations

from typing import Any

import yaml  # type: ignore[import-untyped]


class UniqueKeyLoader(yaml.SafeLoader):
    """Safe loader that rejects duplicate and unhashable mapping keys."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict[object, object]:
        self.flatten_mapping(node)
        mapping: dict[object, object] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                if key in mapping:
                    raise yaml.constructor.ConstructorError(
                        "while parsing a YAML mapping",
                        node.start_mark,
                        f"duplicate mapping key: {key!r}",
                        key_node.start_mark,
                    )
                mapping[key] = self.construct_object(value_node, deep=deep)
            except TypeError as error:
                raise yaml.constructor.ConstructorError(
                    "while parsing a YAML mapping",
                    node.start_mark,
                    "mapping keys must be scalar",
                    key_node.start_mark,
                ) from error
        return mapping


def load_strict_yaml(text: str) -> Any:
    """Parse one YAML document with :class:`UniqueKeyLoader`."""

    return yaml.load(text, Loader=UniqueKeyLoader)


__all__ = ["UniqueKeyLoader", "load_strict_yaml"]
