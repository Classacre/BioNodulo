"""Which inputs the editor hides on the screen: ``password`` in the node's metadata (``nodes/node_info.py``)."""

from __future__ import annotations

from typing import Any

from bionodulo.core.credentials import is_secret_key
from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.node_info import node_info
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.workflow_file import ORDINARY_VALUES_UNDER_SECRET_NAMES


class _ToolWithKeys(BaseNode):
    NODE_ID = "tool_with_keys"
    DISPLAY_NAME = "Tool with keys"
    CATEGORY = "tests"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {
                "service_password": ("STRING", {}),
                "pin": ("STRING", {"password": True}),
                "sample": ("STRING", {}),
            },
            "optional": {
                "credentials": ("JSON", {}),
                "auth_header": ("STRING", {"password": False}),
                "token_file": ("STRING", {"accept": ".txt"}),
                "secret": (["one", "two"], {}),
                "key": ("STRING", {}),
                "pass": ("BOOLEAN", {"default": False}),
                "max_tokens": ("INT", {"default": 10}),
            },
        }

    async def run(self, **kwargs: Any) -> tuple[str]:
        return ("",)


def _marks(info: dict[str, Any]) -> dict[str, Any]:
    return {
        name: config["password"]
        for section in info["input"].values()
        for name, (_type, config) in section.items()
        if "password" in config
    }


def test_a_secret_is_marked_by_the_flag_or_by_its_name() -> None:
    declared = _ToolWithKeys.INPUT_TYPES()

    assert _marks(node_info(_ToolWithKeys)) == {
        "service_password": True, "pin": True, "credentials": True, "key": True,
        # The node says that it holds none.
        "auth_header": False,
    }
    assert _ToolWithKeys.INPUT_TYPES() == declared


def test_the_library_hides_its_keys_and_shows_its_columns_and_objects() -> None:
    entries = NodeRegistry().object_info()
    hidden = {
        (node_id, name)
        for node_id, info in entries.items()
        for name, marked in _marks(info).items()
        if marked
    }

    assert {
        ("ai_data_extraction", "api_key"), ("geo_query", "api_key"), ("http_request", "password"),
        ("http_request", "bearer_token"), ("notification", "smtp_password"), ("notification", "webhook_url"),
        ("msfragger", "license_key"), ("fragpipe", "ionquant_key"), ("beacon2_import", "db_password"),
    } <= hidden
    for node_id, names in ORDINARY_VALUES_UNDER_SECRET_NAMES.items():
        assert not {(node_id, name) for name in names} & hidden
    # Every text a person types under a secret's name is hidden, or the table of ordinary values names it.
    for node_id, info in entries.items():
        for section in info["input"].values():
            for name, (input_type, config) in section.items():
                if input_type == "STRING" and not config.get("options") and is_secret_key(name):
                    assert (node_id, name) in hidden or name in ORDINARY_VALUES_UNDER_SECRET_NAMES[node_id]
