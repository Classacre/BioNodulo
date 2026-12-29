"""Secret values: masked where they are shown, resolved where a node asks for them."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.execution.executor import WorkflowExecutor


def test_redact_tree_masks_nested_secret_values() -> None:
    from bionodulo.core.credentials import REDACTED, redact_tree

    payload = {
        "api_key": "secret-key",
        "nested": {
            "Authorization": "Bearer secret-token",
            "safe": "visible",
            "items": [{"password": "secret-password"}, "plain"],
        },
    }

    redacted = redact_tree(payload)

    assert redacted["api_key"] == REDACTED
    assert redacted["nested"]["Authorization"] == REDACTED
    assert redacted["nested"]["safe"] == "visible"
    assert redacted["nested"]["items"][0]["password"] == REDACTED
    assert redacted["nested"]["items"][1] == "plain"


def test_resolve_secret_value_handles_credential_references() -> None:
    from bionodulo.core.credentials import resolve_secret_value

    context = SimpleNamespace(resolve_secret=lambda key: {"api_prod": "resolved-key"}.get(key))

    assert resolve_secret_value("credential://api_prod", context) == "resolved-key"
    assert resolve_secret_value("literal-key", context) == "literal-key"
    assert resolve_secret_value("", context, "api_prod") == "resolved-key"
    assert resolve_secret_value("credential://missing", context) == ""
    assert resolve_secret_value("credential://missing", context, default="fallback") == "fallback"


@pytest.mark.asyncio
async def test_executor_context_merges_settings_api_secrets_with_option_overrides(tmp_path: Path) -> None:
    class SecretProbeNode:
        RETURN_NAMES = ("out",)
        observed: dict[str, str | None] = {}

        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            return {}

        def run(self, context, **_: Any) -> tuple[str]:
            type(self).observed = {
                "configured": context.resolve_secret("configured"),
                "override": context.resolve_secret("override"),
                "option_only": context.resolve_secret("option_only"),
            }
            return ("ok",)

    class Registry:
        def get(self, node_type: str) -> type | None:
            return {"secret_probe": SecretProbeNode}.get(node_type)

    settings = SimpleNamespace(api_secrets={"configured": "from-settings", "override": "from-settings"})
    executor = WorkflowExecutor(
        workspace_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        registry=Registry(),
        settings=settings,
    )

    result = await executor.execute(
        "secret-run",
        {"nodes": [{"id": "probe", "type": "secret_probe", "outputs": {"out": {}}}], "edges": []},
        options={"api_secrets": {"override": "from-options", "option_only": "from-options"}},
    )

    assert result["status"] == "completed"
    assert SecretProbeNode.observed == {
        "configured": "from-settings",
        "override": "from-options",
        "option_only": "from-options",
    }
