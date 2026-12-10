"""Shared helpers of the declarative CWL contract layer and its runtimes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml

from bionodulo.nodes._fsutil import atomic_write_json, coerce_local_file, sha256_file
from bionodulo.nodes._strict_yaml import load_strict_yaml
from bionodulo.nodes.contract._common import first_duplicate, require_unique_sorted, validate_source_uri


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
