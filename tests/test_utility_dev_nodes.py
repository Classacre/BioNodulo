from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class


def _context(tmp_path: Path, name: str) -> SimpleNamespace:
    node_dir = tmp_path / name
    node_dir.mkdir()
    return SimpleNamespace(node_dir=node_dir)


def test_utility_dev_nodes_are_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    expected = {
        "debug": ("Debug", "utils/dev", ["STRING"], ["value"], True, False),
        "breakpoint": ("Breakpoint", "utils/dev", ["STRING"], ["value"], True, True),
        "datetime": ("Date / Time", "utils/format", ["STRING", "INT", "STRING"], ["formatted", "timestamp", "iso"], False, False),
        "type_cast": ("Type Cast", "utils/dev", ["STRING", "INT", "FLOAT", "BOOLEAN", "FILE"], ["as_string", "as_int", "as_float", "as_bool", "as_file"], False, False),
    }

    for node_id, (display_name, category, outputs, output_names, output_node, experimental) in expected.items():
        node_info = info[node_id]
        assert node_info["display_name"] == display_name
        assert node_info["category"] == category
        assert node_info["output"] == outputs
        assert node_info["output_name"] == output_names
        assert node_info["output_node"] is output_node
        assert node_info["experimental"] is experimental
        assert node_info["search_aliases"]
        assert node_info["required_executables"] == []
        assert node_info["required_conda_packages"] == []


@pytest.mark.asyncio
async def test_debug_node_formats_and_passes_value_through(capsys: pytest.CaptureFixture[str]) -> None:
    result = await builtin_node_class("debug")().run(
        value={"sample": "S1", "depth": 30},
        label="QC",
        log_level="info",
        show_type=True,
    )

    assert result == ('{\n  "sample": "S1",\n  "depth": 30\n}',)
    captured = capsys.readouterr()
    assert "[QC]" in captured.out
    assert "dict" in captured.out
    assert '"sample": "S1"' in captured.out


@pytest.mark.asyncio
async def test_breakpoint_node_passes_through_when_disabled_or_condition_misses() -> None:
    node = builtin_node_class("breakpoint")()

    assert await node.run(value="aligned=100", enabled=False, timeout=0) == ("aligned=100",)
    assert await node.run(value="aligned=100", enabled=True, condition="failed", timeout=0) == ("aligned=100",)


@pytest.mark.asyncio
async def test_datetime_node_parses_and_formats_fixed_dates() -> None:
    formatted, timestamp, iso = await builtin_node_class("datetime")().run(
        operation="parse",
        date_string="2026-06-03",
        format_string="%Y/%m/%d",
        timezone="UTC",
    )

    assert formatted == "2026/06/03"
    assert timestamp > 0
    assert iso.startswith("2026-06-03T00:00:00")


@pytest.mark.asyncio
async def test_datetime_format_uses_date_string_when_provided() -> None:
    formatted, timestamp, iso = await builtin_node_class("datetime")().run(
        operation="format",
        date_string="2026-06-03T14:30:00Z",
        format_string="%Y%m%d-%H%M",
        timezone="UTC",
    )

    assert formatted == "20260603-1430"
    assert timestamp == 1_780_497_000
    assert iso == "2026-06-03T14:30:00+00:00"


@pytest.mark.asyncio
async def test_type_cast_node_converts_scalars_and_file_content(tmp_path: Path) -> None:
    node = builtin_node_class("type_cast")()

    assert await node.run(target_type="INT", value="30.9") == ("30", 30, 30.0, True, "")
    assert await node.run(target_type="BOOLEAN", value="off") == ("false", 0, 0.0, False, "")

    source = tmp_path / "params.txt"
    source.write_text("alpha=1\n", encoding="utf-8")
    assert await node.run(target_type="FILE_CONTENT", value=str(source)) == ("alpha=1\n", 0, 0.0, True, str(source))

    result = await node.run(
        target_type="FILE_FROM_STRING",
        value="created",
        output_name="created.txt",
        context=_context(tmp_path, "cast-file"),
    )
    output_path = Path(result[4])
    assert output_path.name == "created.txt"
    assert output_path.read_text(encoding="utf-8") == "created"


@pytest.mark.asyncio
@pytest.mark.parametrize("target_type", ["STRING", "BOOLEAN", "FILE_FROM_STRING"])
async def test_type_cast_takes_a_text_default_when_no_number_is_asked_for(tmp_path: Path, target_type: str) -> None:
    node = builtin_node_class("type_cast")()

    result = await node.run(
        target_type=target_type, value="abc", default_on_error="NA", context=_context(tmp_path, "type_cast")
    )

    assert result[1:3] == (0, 0.0) if target_type != "BOOLEAN" else result[0] == "true"


@pytest.mark.asyncio
@pytest.mark.parametrize("target_type", ["INT", "FLOAT"])
async def test_type_cast_refuses_a_text_default_for_a_number(target_type: str) -> None:
    node = builtin_node_class("type_cast")()

    with pytest.raises(ValueError, match="NA"):
        await node.run(target_type=target_type, value="abc", default_on_error="NA")


@pytest.mark.asyncio
async def test_breakpoint_says_that_a_timeout_of_zero_does_not_pause(builtin_registry: NodeRegistry) -> None:
    described = builtin_registry.object_info()["breakpoint"]["input"]["optional"]["timeout"][1]["description"]

    assert "0 = do not pause" in described
    assert await builtin_node_class("breakpoint")().run(value="x", timeout=0) == ("x",)
