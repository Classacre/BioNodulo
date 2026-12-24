from __future__ import annotations

from tests.support.builtin_registry import shared_builtin_registry


def test_bionodulo_builtin_wrapped_nodes_do_not_use_generic_galaxy_alias() -> None:
    info = shared_builtin_registry().object_info()
    allowlist = {"taxonomy_krona_chart"}

    offenders = sorted(
        node_id
        for node_id, node_info in info.items()
        if node_id not in allowlist
        and node_info["python_class"].startswith("bionodulo.nodes.builtin.")
        and "Galaxy" in node_info["search_aliases"]
    )

    assert offenders == []


def test_bionodulo_builtin_wrapped_nodes_live_in_flat_builtin_modules() -> None:
    info = shared_builtin_registry().object_info()

    offenders = sorted(
        node_id
        for node_id, node_info in info.items()
        if node_info["python_class"].startswith("bionodulo.nodes.builtin.galaxy_parity")
    )

    assert offenders == []
