"""Shared helpers of the declarative CWL contract layer and its runtimes."""

from __future__ import annotations

import hashlib
import json
from decimal import Decimal, localcontext
from pathlib import Path

import pytest
import yaml

from bionodulo.nodes._fsutil import atomic_write_json, coerce_local_file, sha256_file
from bionodulo.nodes._strict_yaml import load_strict_yaml
from bionodulo.nodes.contract._common import (
    canonical_json_bytes,
    first_duplicate,
    require_unique_sorted,
    validate_source_uri,
)


def test_strict_yaml_parses_ordinary_documents() -> None:
    assert load_strict_yaml("a: 1\nb: [x, y]\n") == {"a": 1, "b": ["x", "y"]}


@pytest.mark.parametrize(
    ("text", "message"),
    (
        ("a: 1\na: 2\n", "duplicate mapping key"),
        ("outer:\n  inner: 1\n  inner: 2\n", "duplicate mapping key"),
        ("? [a, b]\n: 1\n", "mapping keys must be scalar"),
    ),
)
def test_strict_yaml_refuses_ambiguous_mappings(text: str, message: str) -> None:
    with pytest.raises(yaml.YAMLError, match=message):
        load_strict_yaml(text)


def test_sha256_file_is_the_prefixed_digest_of_the_bytes(tmp_path: Path) -> None:
    target = tmp_path / "data.bin"
    content = bytes(range(256)) * 9000
    target.write_bytes(content)

    assert sha256_file(target) == "sha256:" + hashlib.sha256(content).hexdigest()


def test_atomic_write_json_replaces_the_file_and_leaves_no_temporary(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "catalog.json"
    atomic_write_json(target, {"b": 1, "a": [True, None]})
    atomic_write_json(target, {"b": 2})

    assert target.read_bytes() == b'{\n  "b": 2\n}\n'
    assert sorted(path.name for path in target.parent.iterdir()) == ["catalog.json"]


def test_atomic_write_json_refuses_non_finite_numbers_and_keeps_the_old_file(tmp_path: Path) -> None:
    target = tmp_path / "catalog.json"
    atomic_write_json(target, {"value": 1})

    with pytest.raises(ValueError):
        atomic_write_json(target, {"value": float("nan")})
    assert json.loads(target.read_text(encoding="utf-8")) == {"value": 1}
    assert sorted(path.name for path in tmp_path.iterdir()) == ["catalog.json"]


def test_coerce_local_file_accepts_paths_file_uris_and_cwl_file_objects(tmp_path: Path) -> None:
    target = tmp_path / "with space.txt"
    target.write_text("x", encoding="utf-8")
    uri = target.as_uri()

    assert coerce_local_file(str(target), label="input") == target
    assert coerce_local_file(target, label="input") == target
    assert coerce_local_file(uri, label="input") == coerce_local_file(str(target), label="input")
    assert coerce_local_file({"class": "File", "path": str(target)}, label="input") == target
    assert coerce_local_file({"class": "File", "location": str(target)}, label="input") == target


@pytest.mark.parametrize(
    ("value", "message"),
    (
        ("file://elsewhere/data.txt", "input has a nonlocal file URI"),
        ("https://example.org/data.txt", "input must use a local file location"),
        (42, "input must be a path or File object"),
        ({"class": "File"}, "input must be a path or File object"),
    ),
)
def test_coerce_local_file_refuses_remote_and_malformed_values(value: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        coerce_local_file(value, label="input")


def test_coerce_local_file_requires_an_existing_regular_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="is not an existing regular file"):
        coerce_local_file(str(tmp_path / "missing.txt"), label="input")
    with pytest.raises(ValueError, match="is not an existing regular file"):
        coerce_local_file(str(tmp_path), label="input")


@pytest.mark.parametrize(
    "uri",
    (
        "https://example.org/tool.cwl",
        "file:///opt/tools/tool.cwl",
    ),
)
def test_source_uri_accepts_absolute_https_and_file_uris(uri: str) -> None:
    assert validate_source_uri(uri, label="source") == uri


@pytest.mark.parametrize(
    ("uri", "message"),
    (
        ("http://example.org/tool.cwl", "must use https or file"),
        ("tool.cwl", "must use https or file"),
        ("https:///tool.cwl", "must name a host"),
        ("file:relative/tool.cwl", "must be an absolute path"),
        ("https://user@example.org/tool.cwl", "credentials or a fragment"),
        ("https://@example.org/tool.cwl", "credentials or a fragment"),
        ("https://example.org/tool.cwl#main", "credentials or a fragment"),
    ),
)
def test_source_uri_refuses_other_schemes_credentials_and_fragments(uri: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_source_uri(uri, label="source")


def test_unique_sorted_and_first_duplicate() -> None:
    require_unique_sorted(("a", "b"), label="IDs")
    with pytest.raises(ValueError, match="IDs must be unique"):
        require_unique_sorted(("a", "a"), label="IDs")
    with pytest.raises(ValueError, match="IDs must be canonically ordered"):
        require_unique_sorted(("b", "a"), label="IDs")
    assert first_duplicate(("a", "b", "a", "b")) == "a"
    assert first_duplicate(("a", "b")) is None


# canonical_json_bytes defines the bytes every contract digest hashes. These
# outputs are part of the recorded digests and must not change.


@pytest.mark.parametrize(
    ("value", "expected"),
    (
        ({"b": [1, 2.5, True, False, None], "a": {}}, b'{"a":{},"b":[1,2.5,true,false,null]}'),
        ("caf\u00e9", b'"caf\\u00e9"'),
        (0.1, b"1e-1"),
        (-0.0, b"0"),
        (1500, b"1.5e3"),
        (Decimal("9007199254740992.0"), b"9.007199254740992e15"),
        (Decimal("9007199254740993.0"), b"9.007199254740993e15"),
        (Decimal("1.0"), b"1"),
        (Decimal("1e0"), b"1"),
    ),
)
def test_canonical_json_bytes_spell_each_value_one_way(value: object, expected: bytes) -> None:
    assert canonical_json_bytes(value, label="value") == expected


def test_canonical_decimals_ignore_the_ambient_decimal_context() -> None:
    with localcontext() as context:
        context.prec = 3
        assert canonical_json_bytes(Decimal("123456789.987654321"), label="value") == b"1.23456789987654321e8"


def test_canonical_json_output_and_nesting_are_bounded() -> None:
    limit = 1024 * 1024
    assert len(canonical_json_bytes("x" * (limit - 2), label="value")) == limit
    with pytest.raises(ValueError, match=f"canonical JSON may be at most {limit} bytes"):
        canonical_json_bytes("x" * (limit - 1), label="value")

    def nested(depth: int) -> object:
        value: object = None
        for _ in range(depth):
            value = [value]
        return value

    assert canonical_json_bytes(nested(64), label="value") == b"[" * 64 + b"null" + b"]" * 64
    with pytest.raises(ValueError, match="nesting depth may be at most 64"):
        canonical_json_bytes(nested(65), label="value")


@pytest.mark.parametrize(
    ("value", "message"),
    (
        (int("1" * 257), "coefficient may have at most 256 digits"),
        (float("nan"), "must be finite"),
        ({1: "key"}, "keys must be strings"),
        ((1, 2), "unsupported JSON value type: tuple"),
    ),
)
def test_canonical_json_bytes_refuse_values_without_one_spelling(value: object, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        canonical_json_bytes(value, label="value")


@pytest.mark.parametrize("container_kind", ("list", "dict"))
def test_canonical_json_bytes_refuse_container_cycles(container_kind: str) -> None:
    value: object
    if container_kind == "list":
        cycle: list[object] = []
        cycle.append(cycle)
        value = cycle
    else:
        mapping: dict[str, object] = {}
        mapping["self"] = mapping
        value = mapping
    with pytest.raises(ValueError, match="container cycles"):
        canonical_json_bytes(value, label="value")
