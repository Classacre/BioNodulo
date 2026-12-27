"""An address in a file input that its step cannot fetch is named before the run (unfetchable_addresses).

The sentences of tests/fixtures/address_messages.json are read by the editor's
tests too (web/src/test/addressIssues.test.ts), which turn them into rows of
the issue list.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.builtin.input_family.adapter import URL_SCHEMES, CopyInputNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow import cloud_files
from bionodulo.workflow.cloud_files import unfetchable_addresses
from bionodulo.workflow.validation import ValidationResult, validate_for_run, validate_selection, validate_workflow

ROOT = Path(__file__).resolve().parents[1]
MESSAGES = json.loads((ROOT / "tests" / "fixtures" / "address_messages.json").read_text(encoding="utf-8"))
TEMPLATES = sorted((ROOT / "templates").glob("*.json"))
S3 = "s3://bucket/reads.fq"


def _node(node_type: str, params: dict[str, Any], node_id: str = "n", **rest: Any) -> dict[str, Any]:
    return {"id": node_id, "type": node_type, "params": params, **rest}


def _reads(value: Any, **rest: Any) -> dict[str, Any]:
    return _node("input_file", {"file": value}, **rest)


def _index(value: Any, **rest: Any) -> dict[str, Any]:
    return _node("samtools_faidx", {"reference": value}, **rest)


def _workflow(*nodes: dict[str, Any], **rest: Any) -> dict[str, Any]:
    return {"nodes": list(nodes), "edges": [], **rest}


def _found(workflow: dict[str, Any], registry: Any, **run: Any) -> list[tuple[str, str, str, str]]:
    return [
        ("/".join(entry.path), entry.input, entry.scheme, "error" if entry.certain else "warning")
        for entry in unfetchable_addresses(workflow, registry, **run)
    ]


def _address_warnings(result: ValidationResult) -> list[str]:
    """The warnings about addresses; the data contracts have warnings of their own."""
    return [warning for warning in result.warnings if "holds an address" in warning]


@pytest.mark.parametrize("case", MESSAGES, ids=[case["name"] for case in MESSAGES])
def test_validation_writes_exactly_the_sentence_the_editor_reads(case: dict[str, Any], builtin_registry: Any) -> None:
    result = validate_workflow(case["workflow"], builtin_registry)

    if case["code"] is None:
        assert (result.valid, result.errors, _address_warnings(result)) == (True, [], [case["message"]])
        return
    entry = {"code": case["code"], "message": case["message"]}
    assert result.valid is False
    assert result.errors == [case["message"]]
    assert result.node_errors == {case["node"]: [entry | ({"input": case["input"]} if case["input"] else {})]}
    assert _address_warnings(result) == []


def test_the_sentence_names_the_schemes_the_input_steps_fetch() -> None:
    assert URL_SCHEMES == {"http", "https", "ftp"}


def test_the_sentence_never_holds_the_address(builtin_registry: Any) -> None:
    workflow = _workflow(_reads("s3://bucket/a?key=SECRET"), _index("https://u:SECRET@example.org/a.fa", node_id="tool"))

    result = validate_workflow(workflow, builtin_registry)

    assert len(result.errors) == len(_address_warnings(result)) == 1
    assert "SECRET" not in json.dumps([result.errors, result.warnings, result.node_errors])


@pytest.mark.parametrize("node", [
    _reads(S3),
    _reads("S3://bucket/reads.fq"),
    _reads(f"  {S3}"),
    _node("input_file", {"file_path": S3}),
    _node("input_file", {"file": "", "file_path": S3}),
    _node("input_file", {"file": "data/a.txt"}, inputs={"file": {"value": S3}}),
    _node("input_fastq", {"reads": [S3, "https://example.org/R2.fq"]}),
    _node("input_directory", {"directory": S3}),
    _node("input_vcf", {"vcf": "https://example.org/a.vcf.gz", "vcf_index": S3}),
    _node("cwl_file_input", {"file": S3}),
    # The engine reads the flag under ui and meta only, so this step runs.
    _reads(S3, muted=True),
], ids=lambda node: f"{node['type']} {node['params']}")
def test_an_input_step_that_cannot_fetch_its_address_is_an_error(node: dict[str, Any], builtin_registry: Any) -> None:
    [(path, _name, scheme, severity)] = _found(_workflow(node), builtin_registry)

    assert (path, scheme, severity) == ("n", "s3", "error")


def test_the_input_steps_do_fail_on_such_an_address(builtin_registry: Any) -> None:
    built_in = [node_class for node_class in builtin_registry.all().values() if getattr(node_class, "SOURCE_KEYS", None)]

    assert len(built_in) >= 8
    for node_class in built_in:
        for source in (S3, "gs://bucket/x"):
            with pytest.raises(ValueError, match="Unsupported URL scheme"):
                node_class._resolve_source(source, None)
        params = {node_class.SOURCE_KEYS[0]: S3}
        [entry] = unfetchable_addresses(_workflow(_node(node_class.NODE_ID, params)), builtin_registry)
        assert entry.certain, node_class.NODE_ID


@pytest.mark.parametrize("node", [
    _reads("http://example.org/a"),
    _reads("HTTPS://example.org/a"),
    _reads("ftp://example.org/a"),
    _reads("data/reads.fq"),
    _reads("C://Users/me/reads.fq"),
    _reads(S3, ui={"muted": True}),
    _reads(S3, meta={"muted": True}),
    _reads(S3, ui={"bypassed": True}),
    _reads(S3, meta={"continue_on_fail": True}),
    _node("input_file", {"file": "data/a.txt", "file_path": S3}),
    _node("input_fasta", {"reference": S3, "source": "ncbi"}),
    _index("https://example.org/a.fa", ui={"muted": True}),
    _node("s3_download", {"bucket": "b", "key": "k", "local_path": "x", "endpoint_url": "https://s3.example.org"}),
    _node("http_request", {"url": "https://example.org"}),
    _node("string_primitive", {"value": S3}),
], ids=lambda node: json.dumps({key: value for key, value in node.items() if key != "id"}))
def test_nothing_is_said_of_a_step_that_can_or_may_not_run(node: dict[str, Any], builtin_registry: Any) -> None:
    assert _found(_workflow(node), builtin_registry, parameters={}) == []


@pytest.mark.parametrize("node", [
    _node("input_file", {"source": "local", "file": "http://host/reads.fq"}),
    _node("input_file", {"source": " Local ", "file": "https://host/reads.fq"}),
    _node("input_fastq", {"source": "local", "reads": ["ftp://host/R1.fq"]}),
], ids=lambda node: json.dumps(node["params"]))
def test_a_web_address_a_step_set_to_read_a_local_file_cannot_fetch_is_an_error(
    node: dict[str, Any], builtin_registry: Any
) -> None:
    """With the source set to a local file the engine treats the text as a path, which no cloud machine has."""
    [(path, _name, _scheme, severity)] = _found(_workflow(node), builtin_registry)

    assert (path, severity) == ("n", "error")


def test_a_web_address_is_still_fetched_where_the_source_is_not_local(builtin_registry: Any) -> None:
    for origin in ("auto", "url", "", None):
        params = {"file": "https://host/reads.fq"} | ({} if origin is None else {"source": origin})
        assert _found(_workflow(_node("input_file", params)), builtin_registry) == [], origin


def test_a_file_address_in_an_input_step_is_an_error_and_no_missing_file(builtin_registry: Any) -> None:
    """The engine refuses the scheme outright. One text gives one message: an address, never also a missing file."""
    from bionodulo.workflow.cloud_files import files_the_cloud_lacks

    workflow = _workflow(_reads("file:///data/reads.fq"))

    assert _found(workflow, builtin_registry) == [("n", "file", "file", "error")]
    assert files_the_cloud_lacks(workflow, builtin_registry) == []


def test_a_file_address_in_a_tool_step_is_a_warning_and_no_missing_file(builtin_registry: Any) -> None:
    from bionodulo.workflow.cloud_files import files_the_cloud_lacks

    workflow = _workflow(_index("file:///data/genome.fa"))

    assert _found(workflow, builtin_registry) == [("n", "reference", "file", "warning")]
    assert files_the_cloud_lacks(workflow, builtin_registry) == []


def test_a_step_behind_an_if_is_not_accused(builtin_registry: Any) -> None:
    workflow = {
        "nodes": [_node("if_condition", {}, "if"), _index("https://example.org/a.fa")],
        "edges": [{"id": "1", "from": {"node": "if", "output": "true"}, "to": {"node": "n", "input": "threads"}}],
    }

    assert _found(workflow, builtin_registry) == []
    assert _found({**workflow, "edges": []}, builtin_registry) == [("n", "reference", "https", "warning")]


def test_a_linked_input_with_an_old_address_behind_it_is_not_accused(builtin_registry: Any) -> None:
    workflow = {
        "nodes": [_reads("https://example.org/a.fa", node_id="a"), _index(S3)],
        "edges": [{"id": "1", "from": {"node": "a", "output": "file"}, "to": {"node": "n", "input": "reference"}}],
    }

    assert _found(workflow, builtin_registry) == []


def test_an_address_that_is_uploaded_with_the_run_is_no_address(builtin_registry: Any) -> None:
    workflow = _workflow(_reads(S3), _index(S3, node_id="tool"), _reads("{{r}}", node_id="by_name"))
    run = {"parameters": {"r": S3}}

    assert len(_found(workflow, builtin_registry, **run)) == 3
    assert _found(workflow, builtin_registry, **run, uploaded=[S3]) == []


def test_a_parameter_is_judged_only_when_the_run_gives_its_values(builtin_registry: Any) -> None:
    declared = [{"name": "r", "type": "STRING", "default": S3}]
    workflow = _workflow(
        _reads("{{r}}"), _node("input_fastq", {"reads": ["{{r}}", "gs://b/2.fq"]}, "pair"),
        _node("input_file", {"file": "{{r}}", "file_path": S3}, "older"), parameters=declared,
    )

    assert _found(workflow, builtin_registry) == [("pair", "reads", "gs", "error")]
    assert ("n", "file", "s3", "error") in _found(workflow, builtin_registry, parameters={})
    assert _found(workflow, builtin_registry, parameters={"r": "https://example.org/a"}) == [
        ("pair", "reads", "gs", "error"),
    ]


def test_an_address_a_subgraph_hands_in_is_reported_at_the_step_that_reads_it(builtin_registry: Any) -> None:
    port = {"name": "file", "innerNodeId": "n", "innerSlot": "file"}
    inner = {"workflow": _workflow(_reads("data/a.txt")), "input_ports": [port], "output_ports": []}
    workflow = _workflow(
        _node("subgraph", {**inner, "file": "{{r}}"}, "sub"), parameters=[{"name": "r", "type": "STRING", "default": S3}]
    )

    assert _found(workflow, builtin_registry) == []
    assert _found(workflow, builtin_registry, parameters={}) == [("sub/n", "file", "s3", "error")]


@pytest.mark.parametrize("path", TEMPLATES, ids=[path.stem for path in TEMPLATES])
def test_the_shipped_workflows_hold_no_address_a_step_cannot_fetch(path: Path, builtin_registry: Any) -> None:
    workflow = json.loads(path.read_text(encoding="utf-8"))

    assert _found(workflow, builtin_registry, parameters={}) == []


def test_no_node_type_is_accused_for_its_own_default(builtin_registry: Any) -> None:
    accused = []
    for node_type, node_class in builtin_registry.all().items():
        for section in ("required", "optional"):
            for name, spec in (node_class.INPUT_TYPES().get(section) or {}).items():
                options = spec[1] if len(spec) > 1 and isinstance(spec[1], dict) else {}
                if isinstance(options.get("default"), (str, list)):
                    accused += _found(_workflow(_node(node_type, {name: options["default"]})), builtin_registry)

    assert accused == []


class _TeamStore(CopyInputNode):
    """An input step from outside the application that inherits the lookup and fetches in its own run()."""

    NODE_ID = "team_store_input"
    CATEGORY = "input"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("file",)
    SOURCE_KEYS = ("file",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"file": ("FILE", {})}, "optional": {}}

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        return {"outputs": {"file": str(kwargs["file"])}}


class _OwnLookup(_TeamStore):
    """One that resolves its source itself."""

    NODE_ID = "own_lookup_input"

    @classmethod
    def _resolve_source(cls, source: Any, context: Any, mode: str = "auto", *, ncbi_email: Any = "") -> Path:
        return Path(str(source))


class _BucketReader(BaseNode):
    """One that shares nothing with the application's input steps but the category."""

    NODE_ID = "bucket_reader"
    CATEGORY = "Input"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("file",)

    INPUT_TYPES = _TeamStore.INPUT_TYPES

    async def run(self, **kwargs: Any) -> dict[str, Any]:
        return {"outputs": {"file": str(kwargs["file"])}}


@pytest.mark.parametrize("node_class", [_TeamStore, _OwnLookup, _BucketReader])
def test_an_input_step_from_outside_the_application_is_not_accused(node_class: type[BaseNode]) -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(node_class)

    for address in (S3, "https://example.org/a"):
        assert _found(_workflow(_node(node_class.NODE_ID, {"file": address})), registry) == []


def test_a_built_in_step_that_would_resolve_its_source_itself_is_not_accused(
    builtin_registry: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    own = classmethod(lambda cls, source, context, mode="auto", **_rest: Path(source))
    monkeypatch.setattr(builtin_registry.get("input_file"), "_resolve_source", own, raising=False)

    assert _found(_workflow(_reads(S3)), builtin_registry) == []


# --- The doors ---------------------------------------------------------------


def test_the_check_of_a_selection_reports_once_and_only_the_part_that_runs(builtin_registry: Any) -> None:
    workflow = _workflow(_reads(S3), _reads("gs://b/x", node_id="other"))

    whole, _ = validate_selection(workflow, builtin_registry, ())
    part, _ = validate_selection(workflow, builtin_registry, ["n"])

    assert sorted(whole.node_errors) == ["n", "other"]
    assert [len(entries) for entries in whole.node_errors.values()] == [1, 1]
    assert {node: len(entries) for node, entries in part.node_errors.items()} == {"n": 1}


def test_a_run_is_judged_with_its_values(builtin_registry: Any) -> None:
    workflow = _workflow(_reads("{{r}}"), parameters=[{"name": "r", "type": "STRING", "default": S3}])

    def refusal(options: dict[str, Any] | None) -> Any:
        return validate_for_run(workflow, builtin_registry, check_semantics=None, options=options)

    for options in (None, {}, {"parameters": {}}):
        assert refusal(options).kind == "invalid"
        assert "S3 Download" in refusal(options).reasons()[0]
    assert refusal({"parameters": {"r": "https://example.org/a"}}) is None
    assert validate_workflow(workflow, builtin_registry).valid


def test_a_warning_does_not_refuse_a_run(builtin_registry: Any) -> None:
    assert validate_for_run(_workflow(_index("https://example.org/a.fa")), builtin_registry, check_semantics=None) is None


def test_a_failure_of_the_search_does_not_fail_the_validation(
    builtin_registry: Any, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("no luck")

    monkeypatch.setattr(cloud_files, "unfetchable_addresses", broken)

    result = validate_workflow(_workflow(_reads("https://example.org/a")), builtin_registry)

    assert result.valid
    assert "addresses no step can fetch" in caplog.text


@pytest.fixture()
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_run_queue: Any) -> Iterator[SimpleNamespace]:
    from server import create_app

    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    monkeypatch.delenv("BIONODULO_CONFIG", raising=False)
    with TestClient(create_app()) as client:
        queue = fake_run_queue(executor=client.app.state.run_queue.executor)
        client.app.state.run_queue = queue
        yield SimpleNamespace(http=client, queue=queue)


def test_post_runs_refuses_the_run(app: SimpleNamespace) -> None:
    response = app.http.post("/api/runs", json={"workflow": _workflow(_reads(S3)), "name": "x"})

    assert response.status_code == 422, response.text
    [entry] = response.json()["detail"]["node_errors"]["n"]
    assert (entry["code"], entry["input"], entry["message"]) == ("missing_required_value", "file", MESSAGES[0]["message"].replace("'reads'", "'n'"))
    assert app.queue.submit_calls == []


def test_the_validate_route_judges_a_cloud_run_with_its_values_and_uploads(app: SimpleNamespace) -> None:
    workflow = _workflow(_reads("{{r}}"), parameters=[{"name": "r", "type": "STRING", "default": S3}])

    def errors(**body: Any) -> list[str]:
        response = app.http.post("/api/workflow/validate", json={"workflow": workflow, **body})
        assert response.status_code == 200, response.text
        return list(response.json()["errors"])

    assert errors() == []
    assert len(errors(cloud_run={"parameters": {}, "uploaded": []})) == 1
    assert len(errors(cloud_run={"parameters": {}, "uploaded": []}, target_nodes=["n"])) == 1
    assert errors(cloud_run={"parameters": {"r": "https://example.org/a"}, "uploaded": []}) == []
    assert errors(cloud_run={"parameters": {}, "uploaded": [S3]}) == []
