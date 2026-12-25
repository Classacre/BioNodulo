from __future__ import annotations

import json
from typing import Any

import pytest

from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class


def test_utility_collection_nodes_are_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    expected = {
        "string_operations": ("String Operations", "utils", ["STRING", "INT", "BOOLEAN"], ["result", "length", "matched"]),
        "regex_extract": ("Regex Extract", "utils", ["STRING", "INT"], ["matches_json", "count"]),
        "text_template": ("Text Template", "utils", ["STRING"], ["output"]),
        "list_operations": ("List Operations", "utils", ["STRING", "INT", "BOOLEAN"], ["result", "length", "contains"]),
        "select_from_list": ("Select From List", "utils", ["STRING", "INT"], ["item", "index"]),
        "flatten_nested": ("Flatten Nested", "utils", ["STRING", "INT"], ["flattened_json", "count"]),
        "dictionary": ("Dictionary", "utils", ["STRING", "STRING", "INT"], ["result_json", "value", "count"]),
    }

    for node_id, (display_name, category, outputs, output_names) in expected.items():
        node_info = info[node_id]
        assert node_info["display_name"] == display_name
        assert node_info["category"] == category
        assert node_info["output"] == outputs
        assert node_info["output_name"] == output_names
        assert node_info["search_aliases"]
        assert node_info["required_executables"] == []
        assert node_info["required_conda_packages"] == []


@pytest.mark.asyncio
async def test_string_operations_support_required_string_modes() -> None:
    node = builtin_node_class("string_operations")()

    assert await node.run(operation="concat", string="sample", string_b="R1", delimiter="_") == ("sample_R1", 9, False)
    assert await node.run(operation="upper", string="atcg") == ("ATCG", 4, False)
    assert await node.run(operation="lower", string="ATCG") == ("atcg", 4, False)
    assert await node.run(operation="regex_replace", string="sample-001", pattern=r"\d+", replacement="002") == (
        "sample-002",
        10,
        True,
    )
    assert await node.run(operation="split", string="S1,S2,S3", delimiter=",", index=1) == ("S2", 3, True)
    assert await node.run(operation="length", string="BioNodulo") == ("BioNodulo", 9, False)
    assert await node.run(operation="contains", string="sample_R1.fastq", substring="R1") == ("", 0, True)


@pytest.mark.asyncio
async def test_string_operations_support_planned_stage2_alias_modes() -> None:
    node = builtin_node_class("string_operations")()

    assert await node.run(operation="concatenate", string="sample", string_b="R1", delimiter="_") == (
        "sample_R1",
        9,
        False,
    )
    assert await node.run(operation="uppercase", string="atcg") == ("ATCG", 4, False)
    assert await node.run(operation="lowercase", string="ATCG") == ("atcg", 4, False)
    assert await node.run(operation="trim", string="  BioNodulo  ") == ("BioNodulo", 9, False)
    assert await node.run(operation="substring", string="BioNodulo", start=3, end=6) == ("Nod", 3, False)
    assert await node.run(operation="replace", string="sample_R1.fastq", old="R1", new="R2") == (
        "sample_R2.fastq",
        15,
        False,
    )
    assert await node.run(operation="replace", string="AAAA", old="A", new="T", count=2) == ("TTAA", 4, False)
    assert await node.run(operation="regex_match", string="depth=42", pattern=r"depth=(\d+)", group=1) == (
        "42",
        1,
        True,
    )
    assert await node.run(operation="startswith", string="sample_R1.fastq", string_b="sample") == ("", 0, True)
    assert await node.run(operation="endswith", string="sample_R1.fastq", string_b=".fastq") == ("", 0, True)


def test_string_operations_metadata_exposes_planned_stage2_alias_modes(builtin_registry: NodeRegistry) -> None:
    operations = builtin_registry.object_info()["string_operations"]["input"]["required"]["operation"][1]["options"]

    assert {"trim", "substring", "replace", "startswith", "endswith"}.issubset(operations)
    assert {"concatenate", "uppercase", "lowercase", "regex_match"}.issubset(operations)


@pytest.mark.asyncio
async def test_string_operations_reject_bad_inputs_clearly() -> None:
    node = builtin_node_class("string_operations")()

    with pytest.raises(ValueError, match="Unsupported string operation"):
        await node.run(operation="reverse_words", string="abc")

    with pytest.raises(ValueError, match="regex_replace requires a non-empty pattern"):
        await node.run(operation="regex_replace", string="abc", pattern="")

    with pytest.raises(ValueError, match="split index 5 is out of range"):
        await node.run(operation="split", string="a,b", delimiter=",", index=5)


@pytest.mark.asyncio
async def test_regex_extract_returns_capture_group_matches_as_json() -> None:
    node = builtin_node_class("regex_extract")()

    matches_json, count = await node.run(
        text="sample=S1 depth=12\nsample=S2 depth=25",
        pattern=r"sample=(S\d+)\s+depth=(\d+)",
        group=1,
    )

    assert json.loads(matches_json) == ["S1", "S2"]
    assert count == 2


@pytest.mark.asyncio
async def test_regex_extract_supports_full_match_and_rejects_bad_inputs() -> None:
    node = builtin_node_class("regex_extract")()

    matches_json, count = await node.run(text="chr1:10-20 chr2:30-40", pattern=r"chr\d+:\d+-\d+", group=0)
    assert json.loads(matches_json) == ["chr1:10-20", "chr2:30-40"]
    assert count == 2

    with pytest.raises(ValueError, match="pattern is required"):
        await node.run(text="abc", pattern="", group=0)

    with pytest.raises(ValueError, match="group 3 is out of range"):
        await node.run(text="abc-123", pattern=r"([a-z]+)-(\d+)", group=3)

    with pytest.raises(ValueError, match="Invalid regex pattern"):
        await node.run(text="abc", pattern="[", group=0)


@pytest.mark.asyncio
async def test_text_template_renders_json_variables() -> None:
    node = builtin_node_class("text_template")()

    (output,) = await node.run(
        template="sample=${sample}\ncondition=${condition}\nreads=${reads}",
        variables='{"sample": "S1", "condition": "tumor", "reads": 42}',
    )

    assert output == "sample=S1\ncondition=tumor\nreads=42"


@pytest.mark.asyncio
async def test_text_template_rejects_invalid_variables_and_missing_keys() -> None:
    node = builtin_node_class("text_template")()

    with pytest.raises(ValueError, match="variables must be a JSON object"):
        await node.run(template="${sample}", variables='["S1"]')

    with pytest.raises(ValueError, match="Missing template variable: sample"):
        await node.run(template="${sample}", variables="{}")

    with pytest.raises(ValueError, match="Invalid template"):
        await node.run(template="${sample", variables='{"sample": "S1"}')


@pytest.mark.asyncio
async def test_list_operations_parse_json_and_text_inputs() -> None:
    node = builtin_node_class("list_operations")()

    assert await node.run(operation="join", items='["S1", "S2", "S3"]', delimiter="|") == ("S1|S2|S3", 3, False)
    assert await node.run(operation="append", items="S1\nS2", item="S3") == ('["S1", "S2", "S3"]', 3, False)
    assert await node.run(operation="prepend", items="S2,S3", item="S1") == ('["S1", "S2", "S3"]', 3, False)
    assert await node.run(operation="get", items='["S1", "S2", "S3"]', index=1) == ("S2", 3, True)
    assert await node.run(operation="get", items='["S1", "S2", "S3"]', index=-1) == ("S3", 3, True)
    assert await node.run(operation="get", items='["S1", "S2", "S3"]', index=9) == ("", 3, False)
    assert await node.run(operation="slice", items='["S1", "S2", "S3", "S4"]', start=1, end=3) == ('["S2", "S3"]', 2, False)
    assert await node.run(operation="slice", items='["S1", "S2", "S3", "S4"]', start=2, end=-1) == ('["S3", "S4"]', 2, False)
    assert await node.run(operation="reverse", items='["S1", "S2", "S3"]') == ('["S3", "S2", "S1"]', 3, False)
    assert await node.run(operation="unique", items="S1\nS2\nS1") == ('["S1", "S2"]', 2, False)
    assert await node.run(operation="sort", items='["10", "2", "1"]') == ('["1", "2", "10"]', 3, False)
    assert await node.run(operation="length", items="S1,S2") == ("", 2, False)
    assert await node.run(operation="contains", items="S1\nS2", item="S2") == ("", 2, True)


@pytest.mark.asyncio
async def test_list_operations_reject_bad_inputs_clearly() -> None:
    node = builtin_node_class("list_operations")()

    with pytest.raises(ValueError, match="Unsupported list operation"):
        await node.run(operation="shuffle", items="S1,S2")

    with pytest.raises(ValueError, match="items JSON must be a list"):
        await node.run(operation="length", items='{"S1": true}')


@pytest.mark.asyncio
async def test_select_from_list_selects_by_index_and_modes() -> None:
    node = builtin_node_class("select_from_list")()

    assert await node.run(mode="index", items='["S1", "S2", "S3"]', index=1) == ("S2", 1)
    assert await node.run(mode="first", items="S1,S2,S3") == ("S1", 0)
    assert await node.run(mode="last", items="S1\nS2\nS3") == ("S3", 2)
    item, index = await node.run(mode="random", items="S1\nS2\nS3", seed=7)
    assert item in {"S1", "S2", "S3"}
    assert index in {0, 1, 2}


@pytest.mark.asyncio
async def test_select_from_list_rejects_bad_inputs_clearly() -> None:
    node = builtin_node_class("select_from_list")()

    with pytest.raises(ValueError, match="Cannot select from an empty list"):
        await node.run(mode="first", items="")

    with pytest.raises(ValueError, match="index 4 is out of range"):
        await node.run(mode="index", items="S1,S2", index=4)


@pytest.mark.asyncio
async def test_flatten_nested_flattens_json_lists_and_object_values() -> None:
    node = builtin_node_class("flatten_nested")()

    flattened_json, count = await node.run(data='["S1", ["S2", ["S3"]], {"sample": "S4", "lanes": ["L1", "L2"]}]')

    assert json.loads(flattened_json) == ["S1", "S2", "S3", "S4", "L1", "L2"]
    assert count == 6


@pytest.mark.asyncio
async def test_flatten_nested_respects_max_depth() -> None:
    node = builtin_node_class("flatten_nested")()

    flattened_json, count = await node.run(data='["S1", ["S2", ["S3"]]]', max_depth=1)

    assert json.loads(flattened_json) == ["S1", "S2", ["S3"]]
    assert count == 3

    shallow_json, shallow_count = await node.run(data='["S1", ["S2", ["S3"]]]', max_depth=0)
    assert json.loads(shallow_json) == ["S1", ["S2", ["S3"]]]
    assert shallow_count == 2


@pytest.mark.asyncio
async def test_flatten_nested_handles_scalars_and_rejects_invalid_json() -> None:
    node = builtin_node_class("flatten_nested")()

    assert await node.run(data='"S1"') == ('["S1"]', 1)

    with pytest.raises(ValueError, match="data must be valid JSON"):
        await node.run(data="[")


@pytest.mark.asyncio
async def test_dictionary_operations_support_json_objects() -> None:
    node = builtin_node_class("dictionary")()

    source = '{"sample": "S1", "condition": "tumor"}'
    assert await node.run(operation="get", dictionary=source, key="condition") == (source, "tumor", 2)

    set_json, set_value, set_count = await node.run(operation="set", dictionary=source, key="batch", value="A")
    assert json.loads(set_json) == {"sample": "S1", "condition": "tumor", "batch": "A"}
    assert set_value == "A"
    assert set_count == 3

    keys_json, keys_value, keys_count = await node.run(operation="keys", dictionary=source)
    assert json.loads(keys_json) == {"sample": "S1", "condition": "tumor"}
    assert keys_value == '["sample", "condition"]'
    assert keys_count == 2

    values_json, values_value, values_count = await node.run(operation="values", dictionary=source)
    assert json.loads(values_json) == {"sample": "S1", "condition": "tumor"}
    assert values_value == '["S1", "tumor"]'
    assert values_count == 2

    merged_json, merged_value, merged_count = await node.run(
        operation="merge",
        dictionary=source,
        dictionary_b='{"condition": "normal", "replicate": "1"}',
    )
    assert json.loads(merged_json) == {"sample": "S1", "condition": "normal", "replicate": "1"}
    assert merged_value == ""
    assert merged_count == 3

    remove_json, remove_value, remove_count = await node.run(operation="remove", dictionary=source, key="condition")
    assert json.loads(remove_json) == {"sample": "S1"}
    assert remove_value == ""
    assert remove_count == 1

    assert await node.run(operation="has_key", dictionary=source, key="sample") == (source, "true", 2)


@pytest.mark.asyncio
async def test_dictionary_operations_reject_bad_inputs_clearly() -> None:
    node = builtin_node_class("dictionary")()

    with pytest.raises(ValueError, match="dictionary must be a JSON object"):
        await node.run(operation="get", dictionary='["S1"]', key="sample")

    with pytest.raises(ValueError, match="Unsupported dictionary operation"):
        await node.run(operation="delete", dictionary="{}", key="sample")


async def _with_the_offered_defaults(node_id: str, **given: Any) -> tuple[Any, ...]:
    """Run a node as the engine does: every input that is not given holds its default."""
    node_class = builtin_node_class(node_id)
    declared = node_class.INPUT_TYPES()
    inputs = {name: spec[1]["default"] for section in ("required", "optional") for name, spec in declared[section].items()}
    return await node_class().run(**{**inputs, **given})


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["contains", "startswith", "endswith"])
async def test_string_operations_look_for_string_b_when_their_own_input_is_empty(operation: str) -> None:
    own = {"contains": "substring", "startswith": "prefix", "endswith": "suffix"}[operation]

    assert await _with_the_offered_defaults("string_operations", operation=operation, string="abc", string_b="zzz") == ("", 0, False)
    assert await _with_the_offered_defaults("string_operations", operation=operation, string="abc", string_b="abc") == ("", 0, True)
    both = {"string_b": "zzz", own: "abc"}
    assert await _with_the_offered_defaults("string_operations", operation=operation, string="abc", **both) == ("", 0, True)


@pytest.mark.asyncio
@pytest.mark.parametrize(("count", "expected"), [(-1, ("bbb", 3, True)), (1, ("baa", 3, True)), (0, ("aaa", 3, False))])
async def test_string_operations_regex_replace_keeps_to_count(count: int, expected: tuple[str, int, bool]) -> None:
    given = {"operation": "regex_replace", "string": "aaa", "pattern": "a", "replacement": "b", "count": count}

    assert await _with_the_offered_defaults("string_operations", **given) == expected


@pytest.mark.asyncio
async def test_string_operations_split_at_commas_without_a_delimiter() -> None:
    assert await _with_the_offered_defaults("string_operations", operation="split", string="a,b,c", index=1) == ("b", 3, True)


@pytest.mark.asyncio
@pytest.mark.parametrize(("end", "expected"), [(0, ("[]", 0, False)), (-1, ('["b", "c"]', 2, False))])
async def test_list_operations_slice_up_to_its_end(end: int, expected: tuple[str, int, bool]) -> None:
    start = 0 if end == 0 else 1

    assert await _with_the_offered_defaults("list_operations", operation="slice", items="a,b,c", start=start, end=end) == expected


def test_select_from_list_draws_again_only_without_a_seed() -> None:
    is_changed = builtin_node_class("select_from_list").IS_CHANGED

    def same(**inputs: Any) -> bool:
        return is_changed({"items": "a,b", **inputs}) == is_changed({"items": "a,b", **inputs})

    assert not same(mode="random", seed=0)
    assert same(mode="random", seed=7)
    assert same(mode="index", seed=0)
