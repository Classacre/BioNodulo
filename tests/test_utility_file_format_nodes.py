from __future__ import annotations

import errno
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bionodulo.nodes.registry import NodeRegistry
from tests.support.builtin_registry import builtin_node_class
from tests.support.paths import posix


def test_file_format_utility_nodes_are_registered_for_frontend_discovery(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    expected = {
        "file_info": ("File Info", "utils", ["STRING", "INT", "FLOAT", "BOOLEAN"], ["info_json", "size_bytes", "size_mb", "exists"]),
        "path_operations": ("Path Operations", "utils", ["STRING", "BOOLEAN"], ["result", "exists"]),
        "read_file": ("Read File", "utils", ["STRING", "STRING", "INT"], ["content", "lines", "line_count"]),
        "write_file": ("Write File", "utils", ["STRING", "INT"], ["file_path", "bytes_written"]),
        "json_operations": ("JSON Operations", "utils/format", ["STRING", "STRING", "BOOLEAN"], ["result_json", "value", "valid"]),
        "yaml_operations": ("YAML Operations", "utils/format", ["STRING", "STRING", "BOOLEAN"], ["result_yaml", "value", "valid"]),
        "csv_to_json": ("CSV to JSON", "utils/format", ["JSON", "STRING", "INT"], ["json_file", "preview_json", "record_count"]),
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

    csv_to_json_inputs = info["csv_to_json"]["input"]
    assert set(csv_to_json_inputs["required"]) == {"csv_file"}
    assert set(csv_to_json_inputs["optional"]["delimiter"][1]["options"]) >= {"auto", "csv", "tsv", "pipe", "semicolon"}
    assert set(csv_to_json_inputs["optional"]) == {
        "delimiter",
        "key_column",
        "nest_separator",
        "output_name",
        "pretty",
    }


def test_json_and_yaml_operation_metadata_exposes_planned_aliases(builtin_registry: NodeRegistry) -> None:
    info = builtin_registry.object_info()

    json_operations = set(info["json_operations"]["input"]["required"]["operation"][1]["options"])
    yaml_operations = set(info["yaml_operations"]["input"]["required"]["operation"][1]["options"])

    assert {"stringify", "pretty_print"}.issubset(json_operations)
    assert {"stringify", "pretty_print"}.issubset(yaml_operations)


@pytest.mark.asyncio
async def test_file_info_reports_metadata_for_existing_and_missing_paths(tmp_path: Path) -> None:
    sample = tmp_path / "sample.fastq"
    sample.write_text("@r1\nACGT\n+\n!!!!\n", encoding="utf-8")

    info_json, size_bytes, size_mb, exists = await builtin_node_class("file_info")().run(
        file=str(sample),
        checksum_algo="sha256",
    )
    info = json.loads(info_json)

    assert exists is True
    assert size_bytes == sample.stat().st_size
    assert size_mb == pytest.approx(size_bytes / (1024 * 1024))
    assert info["path"] == str(sample.resolve())
    assert info["name"] == "sample.fastq"
    assert info["extension"] == ".fastq"
    assert info["exists"] is True
    assert info["is_file"] is True
    assert info["is_dir"] is False
    assert info["size_bytes"] == size_bytes
    assert info["size_mb"] == pytest.approx(size_mb)
    assert info["line_count"] == 4
    assert info["checksum_algo"] == "sha256"
    assert info["checksum"] == hashlib.sha256(sample.read_bytes()).hexdigest()
    assert isinstance(info["modified_time"], str)
    assert info["modified_time"]

    missing_json, missing_size, missing_mb, missing_exists = await builtin_node_class("file_info")().run(file=str(tmp_path / "missing.txt"))
    missing_info = json.loads(missing_json)

    assert missing_exists is False
    assert missing_size == 0
    assert missing_mb == 0.0
    assert missing_info["exists"] is False
    assert missing_info["is_file"] is False
    assert missing_info["is_dir"] is False


@pytest.mark.asyncio
async def test_path_operations_manipulate_paths_and_report_existence(tmp_path: Path) -> None:
    sample = tmp_path / "reads" / "sample.fastq.gz"
    sample.parent.mkdir()
    sample.write_text("ACGT\n", encoding="utf-8")
    node = builtin_node_class("path_operations")()

    assert await node.run(operation="basename", path=str(sample)) == ("sample.fastq.gz", True)
    assert await node.run(operation="dirname", path=str(sample)) == (str(sample.parent), True)
    assert await node.run(operation="extension", path=str(sample)) == (".gz", True)
    assert await node.run(operation="stem", path=str(sample)) == ("sample.fastq", True)
    assert await node.run(operation="join", path=str(tmp_path), path_b="out/result.txt") == (str(tmp_path / "out/result.txt"), False)
    assert await node.run(operation="exists", path=str(sample)) == (str(sample), True)
    assert await node.run(operation="absolute", path=str(sample)) == (str(sample.resolve()), True)

    with pytest.raises(ValueError, match="Unsupported path operation"):
        await node.run(operation="unknown", path=str(sample))


@pytest.mark.asyncio
async def test_path_operations_support_documented_relative_type_and_rewrite_modes(tmp_path: Path) -> None:
    sample = tmp_path / "reads" / "sample.fastq.gz"
    sample.parent.mkdir()
    sample.write_text("ACGT\n", encoding="utf-8")
    node = builtin_node_class("path_operations")()

    assert posix(await node.run(operation="relative", path=str(sample), path_b=str(tmp_path))) == ("reads/sample.fastq.gz", True)
    assert await node.run(operation="is_file", path=str(sample)) == (str(sample), True)
    assert await node.run(operation="is_dir", path=str(sample.parent)) == (str(sample.parent), True)
    assert await node.run(operation="with_suffix", path=str(sample), suffix=".bam") == (
        str(sample.with_suffix(".bam")),
        False,
    )
    assert await node.run(operation="with_name", path=str(sample), name="trimmed.fastq.gz") == (
        str(sample.with_name("trimmed.fastq.gz")),
        False,
    )


@pytest.mark.asyncio
async def test_read_file_returns_content_lines_and_line_count(tmp_path: Path) -> None:
    sample = tmp_path / "notes.txt"
    sample.write_text("alpha\nbeta\n\n", encoding="utf-8")

    content, lines, line_count = await builtin_node_class("read_file")().run(file_path=str(sample), encoding="utf-8")

    assert content == "alpha\nbeta\n\n"
    assert lines == "alpha\nbeta\n"
    assert line_count == 3


@pytest.mark.asyncio
async def test_write_file_writes_text_and_formatted_json(tmp_path: Path) -> None:
    node = builtin_node_class("write_file")()
    context = SimpleNamespace(node_dir=tmp_path)
    text_path = tmp_path / "write_file" / "out" / "notes.txt"

    written_path, bytes_written = await node.run(
        content="alpha\nbeta\n",
        file_path="out/notes.txt",
        format="text",
        encoding="utf-8",
        context=context,
    )

    assert written_path == str(text_path)
    assert text_path.read_text(encoding="utf-8") == "alpha\nbeta\n"
    assert bytes_written == len("alpha\nbeta\n".encode("utf-8"))

    json_path = tmp_path / "write_file" / "payload.json"
    written_path, bytes_written = await node.run(
        content='{"enabled":true,"sample":"S1"}',
        file_path="payload.json",
        format="json",
        encoding="utf-8",
        context=context,
    )

    assert written_path == str(json_path)
    assert json_path.read_text(encoding="utf-8") == '{\n  "enabled": true,\n  "sample": "S1"\n}\n'
    assert bytes_written == len(json_path.read_bytes())


@pytest.mark.asyncio
async def test_json_operations_support_string_and_file_inputs(tmp_path: Path) -> None:
    node = builtin_node_class("json_operations")()
    payload = {"samples": [{"id": "S1", "reads": 12}], "enabled": True}
    json_text = json.dumps(payload)
    json_file = tmp_path / "payload.json"
    json_file.write_text(json_text, encoding="utf-8")

    result_json, value, valid = await node.run(operation="get", json_input=str(json_file), key="samples.0.id")
    assert json.loads(result_json) == payload
    assert value == "S1"
    assert valid is True

    result_json, value, valid = await node.run(operation="set", json_input=json_text, key="samples.0.reads", value="24")
    assert json.loads(result_json)["samples"][0]["reads"] == 24
    assert value == "24"
    assert valid is True

    result_json, value, valid = await node.run(operation="delete", json_input=result_json, key="enabled")
    assert "enabled" not in json.loads(result_json)
    assert value == ""
    assert valid is True

    keys_json, keys_value, keys_valid = await node.run(operation="keys", json_input=json_text)
    assert json.loads(keys_json) == payload
    assert keys_value == "samples\nenabled"
    assert keys_valid is True

    invalid_json, invalid_value, invalid_valid = await node.run(operation="validate", json_input="{bad json")
    assert invalid_json == ""
    assert "Invalid JSON" in invalid_value
    assert invalid_valid is False

    with pytest.raises(ValueError, match="key is required"):
        await node.run(operation="get", json_input=json_text)


@pytest.mark.asyncio
async def test_yaml_operations_support_flat_yaml_and_json_conversion(tmp_path: Path) -> None:
    node = builtin_node_class("yaml_operations")()
    yaml_text = "sample: S1\nreads: 12\nenabled: true\n"
    yaml_file = tmp_path / "payload.yaml"
    yaml_file.write_text(yaml_text, encoding="utf-8")

    result_yaml, value, valid = await node.run(operation="get", yaml_input=str(yaml_file), key="sample")
    assert "sample:" in result_yaml
    assert value == "S1"
    assert valid is True

    result_yaml, value, valid = await node.run(operation="set", yaml_input=yaml_text, key="reads", value="24")
    assert "reads: 24" in result_yaml
    assert value == "24"
    assert valid is True

    result_json, value, valid = await node.run(operation="to_json", yaml_input=result_yaml)
    assert json.loads(result_json)["reads"] == 24
    assert value == ""
    assert valid is True

    keys_yaml, keys_value, keys_valid = await node.run(operation="keys", yaml_input=yaml_text)
    assert "sample:" in keys_yaml
    assert keys_value == "sample\nreads\nenabled"
    assert keys_valid is True
    assert await node.run(operation="validate", yaml_input="sample: S1\n") == ("sample: S1\n", "", True)

    with pytest.raises(ValueError, match="key is required"):
        await node.run(operation="get", yaml_input=yaml_text)


@pytest.mark.asyncio
async def test_yaml_operations_set_preserves_structured_values() -> None:
    node = builtin_node_class("yaml_operations")()

    result_yaml, value, valid = await node.run(
        operation="set",
        yaml_input="sample: S1\n",
        key="metrics",
        value='{"depth": 24, "flags": ["pass", "review"]}',
    )

    result_json, _, _ = await node.run(operation="to_json", yaml_input=result_yaml)
    result = json.loads(result_json)
    assert result["metrics"] == {"depth": 24, "flags": ["pass", "review"]}
    assert value == '{"depth": 24, "flags": ["pass", "review"]}'
    assert valid is True


@pytest.mark.asyncio
async def test_csv_to_json_writes_array_output_and_preview(tmp_path: Path) -> None:
    table = tmp_path / "samples.csv"
    table.write_text("sample,depth,status\nS1,12,pass\nS2,8,warn\n", encoding="utf-8")

    json_path, preview_json, record_count = await builtin_node_class("csv_to_json")().run(
        csv_file=str(table),
        delimiter="auto",
        pretty=True,
        context=type("Context", (), {"node_dir": tmp_path})(),
    )

    output = Path(json_path)
    assert output.name == "samples.json"
    assert record_count == 2
    assert json.loads(output.read_text(encoding="utf-8")) == [
        {"sample": "S1", "depth": "12", "status": "pass"},
        {"sample": "S2", "depth": "8", "status": "warn"},
    ]
    assert json.loads(preview_json) == [{"sample": "S1", "depth": "12", "status": "pass"}]


@pytest.mark.asyncio
async def test_csv_to_json_supports_named_pipe_delimiter(tmp_path: Path) -> None:
    table = tmp_path / "samples.psv"
    table.write_text("sample|depth|status\nS1|12|pass\nS2|8|warn\n", encoding="utf-8")

    json_path, preview_json, record_count = await builtin_node_class("csv_to_json")().run(
        csv_file=str(table),
        delimiter="pipe",
        context=type("Context", (), {"node_dir": tmp_path})(),
    )

    assert record_count == 2
    assert json.loads(Path(json_path).read_text(encoding="utf-8")) == [
        {"sample": "S1", "depth": "12", "status": "pass"},
        {"sample": "S2", "depth": "8", "status": "warn"},
    ]
    assert json.loads(preview_json) == [{"sample": "S1", "depth": "12", "status": "pass"}]


@pytest.mark.asyncio
async def test_csv_to_json_supports_keyed_object_and_nested_keys(tmp_path: Path) -> None:
    table = tmp_path / "samples.tsv"
    table.write_text(
        "sample\tmetrics.depth\tmetrics.status\n"
        "S1\t12\tpass\n"
        "S2\t8\twarn\n",
        encoding="utf-8",
    )

    json_path, preview_json, record_count = await builtin_node_class("csv_to_json")().run(
        csv_file=str(table),
        delimiter="auto",
        key_column="sample",
        nest_separator=".",
        output_name="keyed_samples",
        context=type("Context", (), {"node_dir": tmp_path})(),
    )

    output = json.loads(Path(json_path).read_text(encoding="utf-8"))
    assert record_count == 2
    assert output == {
        "S1": {"sample": "S1", "metrics": {"depth": "12", "status": "pass"}},
        "S2": {"sample": "S2", "metrics": {"depth": "8", "status": "warn"}},
    }
    assert json.loads(preview_json) == {"S1": {"sample": "S1", "metrics": {"depth": "12", "status": "pass"}}}


@pytest.mark.asyncio
async def test_csv_to_json_rejects_duplicate_key_values(tmp_path: Path) -> None:
    table = tmp_path / "samples.csv"
    table.write_text("sample,depth\nS1,12\nS1,8\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate key_column value"):
        await builtin_node_class("csv_to_json")().run(csv_file=str(table), key_column="sample")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("node_id", "name", "text"),
    [
        ("json_operations", "json_input", '{"sequence": "' + "A" * 300 + '"}'),
        ("yaml_operations", "yaml_input", "sequence: " + "A" * 300),
    ],
)
async def test_long_inline_text_is_read_as_text_not_as_a_file_name(
    monkeypatch: pytest.MonkeyPatch, node_id: str, name: str, text: str
) -> None:
    # Linux answers a file name of more than 255 bytes with an error, not with "no such file".
    exists = Path.exists

    def linux_exists(path: Path, *args: object, **kwargs: object) -> bool:
        if any(len(part.encode()) > 255 for part in path.parts):
            raise OSError(errno.ENAMETOOLONG, "File name too long")
        return exists(path, *args, **kwargs)

    monkeypatch.setattr(Path, "exists", linux_exists)

    result = await builtin_node_class(node_id)().run(operation="validate", **{name: text})

    assert result == (text, "", True)


@pytest.mark.asyncio
async def test_yaml_to_json_writes_unquoted_dates_as_text() -> None:
    node = builtin_node_class("yaml_operations")()

    result = await node.run(operation="to_json", yaml_input="run_date: 2024-01-01\nstarted: 2024-01-01 10:30:00\n")

    assert json.loads(result[0]) == {"run_date": "2024-01-01", "started": "2024-01-01T10:30:00"}


async def _csv_to_json(folder: Path, content: str, **settings: Any) -> Any:
    table = folder / "t.csv"
    table.write_bytes(content.encode())
    written = (await builtin_node_class("csv_to_json")().run(csv_file=str(table), context=SimpleNamespace(node_dir=folder), **settings))[0]
    raw = Path(written).read_bytes()
    assert b"\r" not in raw
    return json.loads(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("content", "settings", "message"),
    [
        ("id,cell,cell\nx,1,2\n", {}, "csv_file has two columns named 'cell'"),
        (",id,\n1,x,2\n", {}, "csv_file has two columns without a name"),
        ("id,m.depth,m..depth\nx,1,2\n", {"nest_separator": "."}, "Column 'm..depth' has the same place in the JSON as another"),
        ("id,m.depth,m\nx,1,2\n", {"nest_separator": "."}, "Column 'm' has the same place in the JSON as another"),
        ('id,cell\nx,"a\ny,b\n', {}, "Table row 2 has a cell that begins with a quote and is not closed"),
    ],
)
async def test_csv_to_json_stops_where_it_would_lose_a_column_or_a_row(
    tmp_path: Path, content: str, settings: dict[str, str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        await _csv_to_json(tmp_path, content, **settings)


@pytest.mark.asyncio
async def test_csv_to_json_reads_past_a_byte_order_mark(tmp_path: Path) -> None:
    content = "\ufeffid,cell\r\nx,1\r\n"

    assert await _csv_to_json(tmp_path, content) == [{"id": "x", "cell": "1"}]
    assert await _csv_to_json(tmp_path, content, key_column="id") == {"x": {"id": "x", "cell": "1"}}


@pytest.mark.asyncio
async def test_csv_to_json_keeps_the_column_without_a_name(tmp_path: Path) -> None:
    # R and pandas write the names of the rows into such a column.
    assert await _csv_to_json(tmp_path, ",a.b\nr1,1\n") == [{"": "r1", "a.b": "1"}]
    assert await _csv_to_json(tmp_path, ",a.b\nr1,1\n", nest_separator=".") == [{"": "r1", "a": {"b": "1"}}]


@pytest.mark.asyncio
async def test_a_name_that_json_or_yaml_has_twice_is_named(tmp_path: Path) -> None:
    json_text, yaml_text = '{"a": {"b": 1, "b": 2}}', "a: 1\nc: 3\na: 2\n"
    json_step, yaml_step = builtin_node_class("json_operations")(), builtin_node_class("yaml_operations")()

    for operation in ("parse", "keys"):
        with pytest.raises(ValueError, match="has the name 'b' twice"):
            await json_step.run(operation=operation, json_input=json_text)
        with pytest.raises(ValueError, match="Line 3 of the YAML has the name 'a' for the second time"):
            await yaml_step.run(operation=operation, yaml_input=yaml_text)
    with pytest.raises(ValueError, match="has the name 'b' twice"):
        await builtin_node_class("write_file")().run(
            content=json_text, file_path="a.json", format="json", context=SimpleNamespace(node_dir=tmp_path)
        )
    with pytest.raises(ValueError, match="has the name 'b' twice"):
        await yaml_step.run(operation="set", yaml_input="a: 1\n", key="a", value='{"b": 1, "b": 2}')
    # Such a JSON text is valid, and validate hands it on as it is. YAML asks for unique names.
    assert await json_step.run(operation="validate", json_input=json_text) == (json_text, "", True)
    _text, problem, valid = await yaml_step.run(operation="validate", yaml_input=yaml_text)
    assert not valid and "'a' for the second time" in problem


@pytest.mark.asyncio
async def test_a_name_that_a_yaml_merge_brings_in_may_be_there_already() -> None:
    text = "base: &base {depth: 1, kind: x}\nrun:\n  <<: *base\n  depth: 2\n"

    result = await builtin_node_class("yaml_operations")().run(operation="to_json", yaml_input=text)

    assert json.loads(result[0])["run"] == {"depth": 2, "kind": "x"}


@pytest.mark.asyncio
async def test_a_byte_order_mark_is_no_part_of_a_text(tmp_path: Path) -> None:
    given = tmp_path / "given"
    given.write_text('{"a": 1}\n', encoding="utf-8-sig")

    assert (await builtin_node_class("read_file")().run(file_path=str(given), encoding="utf-8"))[0] == '{"a": 1}\n'
    assert (await builtin_node_class("json_operations")().run(operation="keys", json_input=str(given)))[1] == "a"
    assert (await builtin_node_class("yaml_operations")().run(operation="keys", yaml_input=str(given)))[1] == "a"
