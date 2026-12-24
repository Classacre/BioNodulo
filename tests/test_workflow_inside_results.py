"""The workflow a run writes into its pictures, side files and crate can be opened and run again.

A run hides the credentials a person typed in all three copies, and a run is
refused when it finds ``***`` where a credential belongs. So nothing else may
read ``***`` there: an empty password, a column called ``gene`` under the name
``key``, a default everybody can read in the catalogue.
"""

from __future__ import annotations

import copy
import json
import struct
import time
import zlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from bionodulo.core.credentials import REDACTED, is_secret_key
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.provenance.rocrate_export import write_run_crate
from bionodulo.provenance.workflow_embed import embed_workflow_in_outputs, extract_workflow
from bionodulo.workflow.validation import validate_workflow


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"\0\xff\0\0")) + chunk(b"IEND", b"")


def _from_result(name: str, data: bytes) -> Callable[..., dict[str, Any]]:
    def copy_in(folder: Path, workflow: dict[str, Any], registry: Any) -> dict[str, Any]:
        result = folder / name
        result.write_bytes(data)
        assert embed_workflow_in_outputs(workflow, [str(result)], run_dir=folder, registry=registry) == [str(result)]
        found = extract_workflow(result)
        assert found is not None
        workflow_inside: dict[str, Any] = found["workflow"]
        return workflow_inside

    return copy_in


def _from_crate(folder: Path, workflow: dict[str, Any], registry: Any) -> dict[str, Any]:
    write_run_crate(folder / "ro-crate", workflow, registry=registry)
    read: dict[str, Any] = json.loads(
        (folder / "ro-crate" / "workflow" / "bionodulo-workflow.json").read_text(encoding="utf-8")
    )
    return read


COPIES = {
    "picture": _from_result("plot.png", _png()),
    "side file": _from_result("table.tsv", b"gene\tcount\n"),
    "crate": _from_crate,
}


@pytest.fixture(params=COPIES)
def copy_inside(request: pytest.FixtureRequest, tmp_path: Path, builtin_registry: Any) -> Callable[..., dict[str, Any]]:
    """The workflow as one of the three results of a run holds it."""
    return lambda workflow, registry=builtin_registry: COPIES[request.param](tmp_path, workflow, registry)


def _as_stored(info: dict[str, Any]) -> dict[str, Any]:
    """The values the editor stores for a new step: the declared defaults, an empty text for a required input without."""
    values = {}
    for section in ("required", "optional"):
        for name, spec in ((info.get("input") or {}).get(section) or {}).items():
            options = spec[1] if isinstance(spec, (list, tuple)) and len(spec) > 1 and isinstance(spec[1], dict) else {}
            if "default" in options:
                values[name] = options["default"]
            elif section == "required":
                values[name] = ""
    return values


def _node(node_type: str, **params: Any) -> dict[str, Any]:
    return {"id": node_type, "type": node_type, "params": params}


def _workflow(*nodes: dict[str, Any], **rest: Any) -> dict[str, Any]:
    return {"name": "w", "nodes": list(nodes), "edges": [], **rest}


def _masks(workflow: dict[str, Any], registry: Any) -> list[str]:
    return [error for error in validate_workflow(workflow, registry).errors if "holds ***" in error]


def test_a_new_step_of_every_type_comes_back_as_it_was(
    copy_inside: Callable[..., dict[str, Any]], builtin_registry: Any
) -> None:
    workflow = _workflow(*(
        {"id": f"n{number}", "type": node_type, "params": _as_stored(info), "node_info": info}
        for number, (node_type, info) in enumerate(builtin_registry.object_info().items())
    ))
    assert len(workflow["nodes"]) > 1000
    # What the file format itself changes (a tuple becomes a list) is no matter here.
    before = json.loads(json.dumps(workflow))

    inside = copy_inside(workflow)

    changed = [one["type"] for one, other in zip(before["nodes"], inside["nodes"], strict=True) if one != other]
    assert changed == []
    assert inside == {**before, "groups": []}
    assert _masks(inside, builtin_registry) == []


#: How a node may hold a value: as the editor writes it, and as an importer does.
FORMS: dict[str, Callable[[str, Any], dict[str, Any]]] = {
    "params": lambda name, value: {"params": {name: value}},
    "widgets": lambda name, value: {"params": {}, "widgets": {name: value}},
    "inputs": lambda name, value: {"params": {}, "inputs": {name: value}},
    "inputs, in a dict": lambda name, value: {"params": {}, "inputs": {name: {"value": value}}},
    "inputs, with its type": lambda name, value: {"params": {}, "inputs": {name: {"type": "FILE", "value": value}}},
}


def _holding(form: str, node_type: str, name: str, value: Any) -> dict[str, Any]:
    """A workflow with the value in a step, and in one inside a subgraph."""
    node = {"id": "step", "type": node_type, **FORMS[form](name, value)}
    inner = {"nodes": [copy.deepcopy(node)], "edges": []}
    return _workflow(node, {"id": "sub", "type": "subgraph", "params": {"workflow": inner}}, groups=[])


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("node_type", "name", "value"),
    [
        ("json_operations", "key", "gene"),
        ("best_so_far", "key", "score"),
        ("s3_download", "key", "in/reads.fq"),
        ("anndata_manipulate", "new_key", "leiden"),
        ("extract_metaphlan_database", "database_key", "mpa_v31"),
        ("notification", "webhook_url", ""),
        ("notification", "smtp_password", None),
        ("beacon2_gene", "db_password", "example"),
    ],
)
def test_an_ordinary_value_under_a_secret_like_name_comes_back(
    form: str, node_type: str, name: str, value: Any, copy_inside: Callable[..., dict[str, Any]], builtin_registry: Any
) -> None:
    workflow = _holding(form, node_type, name, value)

    inside = copy_inside(workflow)

    assert inside == workflow
    assert _masks(inside, builtin_registry) == []


def test_an_empty_header_and_the_description_of_an_input_come_back(
    copy_inside: Callable[..., dict[str, Any]], builtin_registry: Any
) -> None:
    pairs = [{"name": "X-API-Key", "value": ""}, {"name": "Accept", "value": "text/csv"}]
    workflow = _workflow(
        _node("http_request", headers=pairs, query_params=json.dumps(pairs, indent=1)),
        {"id": "imported", "type": "msfragger", "params": {}, "inputs": {"license_key": {"type": "FILE"}}},
        groups=[],
    )

    inside = copy_inside(workflow)

    assert inside == workflow
    assert _masks(inside, builtin_registry) == []


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize(
    ("node_type", "name", "value"),
    [
        ("notification", "webhook_url", "https://hooks.example/T0/Hq7fake"),
        ("notification", "smtp_password", "Sq7fake"),
        ("ai_embedding", "api_key", "Aq7fake"),
        ("beacon2_gene", "db_password", "Rq7fake"),
        ("msfragger", "license_key", "Lq7fake"),
        # A type the catalogue does not have: nothing says the value is no secret.
        ("lab_sequencer", "key", "Kq7fake"),
        ("lab_sequencer", "key", {"id": "ada", "text": "Kq7fake"}),
        ("lab_sequencer", "api_key", {"type": "FILE", "value": "", "note": "Kq7fake"}),
    ],
)
def test_a_typed_credential_stays_hidden(
    form: str, node_type: str, name: str, value: Any, copy_inside: Callable[..., dict[str, Any]]
) -> None:
    inside = copy_inside(_holding(form, node_type, name, value))

    assert "q7fake" not in json.dumps(inside)
    step, sub = inside["nodes"]
    held = next(part for part in ("widgets", "inputs", "params") if part in step)
    assert step[held] == {name: REDACTED}
    assert sub["params"]["workflow"]["nodes"][0][held] == {name: REDACTED}


def test_a_secret_header_in_a_text_stays_hidden_beside_an_empty_one(
    copy_inside: Callable[..., dict[str, Any]], builtin_registry: Any
) -> None:
    pairs = [{"name": "Authorization", "value": "Bearer Bq7fake"}, {"name": "X-API-Key", "value": ""}]
    named = {"Authorization": "Bearer Bq7fake", "X-API-Key": "", "Accept": "text/csv"}
    workflow = _workflow(_node("http_request", headers=json.dumps(pairs), query_params=json.dumps(named)))

    inside = copy_inside(workflow)

    params = inside["nodes"][0]["params"]
    assert json.loads(params["headers"]) == [{**pairs[0], "value": REDACTED}, pairs[1]]
    assert json.loads(params["query_params"]) == {**named, "Authorization": REDACTED}
    # The person has to give the hidden one again: that refusal stays.
    assert len(_masks(inside, builtin_registry)) == 2


@pytest.mark.parametrize("registry", [None, object()], ids=["none", "one that cannot be asked"])
def test_without_the_catalogue_a_default_stays_hidden(registry: Any, tmp_path: Path) -> None:
    workflow = _workflow(_node("beacon2_gene", db_password="example"), _node("json_operations", key="gene"))

    inside = COPIES["picture"](tmp_path, workflow, registry)

    assert [node["params"] for node in inside["nodes"]] == [{"db_password": REDACTED}, {"key": "gene"}]


def test_a_class_that_cannot_say_what_it_takes_hides_its_value(tmp_path: Path) -> None:
    class Broken:
        @classmethod
        def INPUT_TYPES(cls) -> dict[str, Any]:
            raise RuntimeError("no inputs today")

    class Registry:
        def get(self, node_type: str) -> Any:
            return Broken

    inside = COPIES["picture"](tmp_path, _workflow(_node("broken", api_key="Aq7fake", reads="a.fq")), Registry())

    assert inside["nodes"][0]["params"] == {"api_key": REDACTED, "reads": "a.fq"}


def test_the_workflow_that_ran_is_not_changed(copy_inside: Callable[..., dict[str, Any]]) -> None:
    workflow = _workflow(_node("notification", smtp_password="Sq7fake", webhook_url=""), _node("best_so_far", key="score"))
    before = copy.deepcopy(workflow)

    copy_inside(workflow)

    assert workflow == before


#: The names builtin nodes give a real credential, or a choice that belongs to one (db_auth_source).
CREDENTIAL_INPUTS = frozenset({
    "api_key", "bearer_token", "db_auth_source", "db_password", "ionquant_key", "license_key", "msfragger_key",
    "ncbi_api_key", "password", "secret_key", "smtp_password", "webhook_url",
})


def test_every_builtin_input_named_like_a_secret_has_been_judged(builtin_registry: Any) -> None:
    from bionodulo.workflow.workflow_file import ORDINARY_VALUES_UNDER_SECRET_NAMES

    secret_like = {
        (node_type, name)
        for node_type, info in builtin_registry.object_info().items()
        for section in (info.get("input") or {}).values() if isinstance(section, dict)
        for name, spec in section.items()
        if is_secret_key(name) and (spec[0] if isinstance(spec, (list, tuple)) and spec else spec) != "BOOLEAN"
    }
    ordinary = {(node_type, name) for node_type, names in ORDINARY_VALUES_UNDER_SECRET_NAMES.items() for name in names}

    unjudged = {(node_type, name) for node_type, name in secret_like - ordinary if name not in CREDENTIAL_INPUTS}
    assert unjudged == set(), (
        "Does a person type a credential there? Then add the name to CREDENTIAL_INPUTS here, "
        "else the input to ORDINARY_VALUES_UNDER_SECRET_NAMES."
    )
    assert ordinary <= secret_like
    assert not {name for _type, name in ordinary} & CREDENTIAL_INPUTS


DRAWING_PACK = '''
import base64

from bionodulo.nodes.base import BaseNode


class DrawPicture(BaseNode):
    NODE_ID = "draw_picture_for_test"
    DISPLAY_NAME = "Draw picture"
    CATEGORY = "custom"
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("picture",)

    @classmethod
    def INPUT_TYPES(cls):
        return {{"required": {{}}, "optional": {{"api_key": ("STRING", {{"default": ""}})}}}}

    async def run(self, context=None, **kwargs):
        picture = context.node_dir / "picture.png"
        picture.write_bytes(base64.b64decode("{png}"))
        return {{"outputs": {{"picture": str(picture)}}}}
'''


def test_the_workflow_out_of_a_picture_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import base64

    import server

    pack = tmp_path / "custom_nodes" / "drawing_pack"
    pack.mkdir(parents=True)
    (pack / "bionodulo.toml").write_text('[package]\nname = "drawing-pack"\nversion = "0.1.0"\n', encoding="utf-8")
    (pack / "__init__.py").write_text(
        DRAWING_PACK.format(png=base64.b64encode(_png()).decode("ascii")), encoding="utf-8"
    )
    monkeypatch.setenv("BIONODULO_ROOT", str(tmp_path))
    # The pack must not stay in the registry the process shares.
    monkeypatch.setattr(server, "NodeRegistry", NodeRegistry.create_isolated)
    workflow = _workflow(
        _node("draw_picture_for_test", api_key=""),
        _node("json_operations", operation="get", json_input='{"gene": "TP53"}', key="gene"),
        _node("notification", trigger="always", channel="log", message="done", webhook_url="", smtp_password=""),
    )

    with TestClient(server.create_app()) as client:

        def run(given: dict[str, Any]) -> str:
            answer = client.post("/api/runs", json={"workflow": given})
            assert answer.status_code == 200, answer.text
            run_id: str = answer.json()["run_id"]
            for _ in range(600):
                record = client.get(f"/api/runs/{run_id}").json()
                if record["status"] in ("completed", "failed", "cancelled"):
                    break
                time.sleep(0.05)
            assert record["status"] == "completed", record
            return run_id

        first = tmp_path / "runs" / run(workflow)
        inside = extract_workflow(next(first.rglob("picture.png")))
        assert inside is not None
        assert [node["params"] for node in inside["workflow"]["nodes"]] == [node["params"] for node in workflow["nodes"]]

        run(inside["workflow"])
        crate = first / "ro-crate" / "workflow" / "bionodulo-workflow.json"
        run(json.loads(crate.read_text(encoding="utf-8")))
