from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_for_run, validate_workflow


class VersionedValidationNode(BaseNode):
    NODE_ID = "versioned_validation"
    VERSION = "1.1.0"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    async def run(self, **kwargs: Any) -> tuple[str]:
        return ("",)


class MigratableValidationNode(BaseNode):
    NODE_ID = "migratable_validation"
    VERSION = "2.0.0"
    RETURN_TYPES = ("STRING",)
    MIGRATIONS = [
        {
            "from_version": "1.x",
            "to_version": "2.0.0",
            "description": "Rename old_value to value.",
            "rename_params": {"old_value": "value"},
        }
    ]

    async def run(self, **kwargs: Any) -> tuple[str]:
        return ("",)


class RequiredInputValidationNode(BaseNode):
    NODE_ID = "required_input_validation"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("value",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {
            "required": {"label": ("STRING", {}), "mode": ("STRING", {"default": ""})},
            "optional": {},
            "hidden": {},
        }

    async def run(self, **kwargs: Any) -> tuple[str]:
        return ("",)


def test_validation_warns_when_saved_node_version_differs_from_registry() -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(VersionedValidationNode)
    workflow = {
        "nodes": [
            {
                "id": "n1",
                "type": "versioned_validation",
                "params": {},
                "node_info": {
                    "version": "1.0.0",
                },
            }
        ],
        "edges": [],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid is True
    assert result.errors == []
    assert result.warnings == [
        "Node 'n1' (versioned_validation) was saved with version 1.0.0 but registry has 1.1.0",
        "node 'n1' (type versioned_validation) has no semantic contract; its data state is unknown",
    ]
    assert result.semantics["verification"] == "unverified"


def test_validation_warns_when_matching_node_migration_is_available() -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(MigratableValidationNode)
    workflow = {
        "nodes": [
            {
                "id": "n1",
                "type": "migratable_validation",
                "params": {"old_value": "legacy"},
                "node_info": {"version": "1.0.0"},
            }
        ],
        "edges": [],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid is True
    assert result.errors == []
    assert result.warnings == [
        "Node 'n1' (migratable_validation) was saved with version 1.0.0 but registry has 2.0.0",
        "Node 'n1' (migratable_validation) has a migration available from 1.x to 2.0.0: Rename old_value to value.",
        "node 'n1' (type migratable_validation) has no semantic contract; its data state is unknown",
    ]
    assert result.semantics["verification"] == "unverified"


def test_validation_rejects_duplicate_workflow_parameter_names() -> None:
    workflow = {
        "nodes": [],
        "edges": [],
        "parameters": [
            {"name": "sample_id", "type": "STRING"},
            {"name": "sample_id", "type": "STRING"},
        ],
    }

    result = validate_workflow(workflow, registry=None)

    assert result.valid is False
    assert "Workflow parameter 'sample_id' is defined more than once" in result.errors


def test_validation_rejects_malformed_workflow_parameter_definitions() -> None:
    workflow = {
        "nodes": [],
        "edges": [],
        "parameters": [
            {"name": "", "type": "STRING"},
            {"name": "threshold", "type": ""},
            "sample_id",
        ],
    }

    result = validate_workflow(workflow, registry=None)

    assert result.valid is False
    assert "Workflow parameter at index 0 must have a non-empty name" in result.errors
    assert "Workflow parameter 'threshold' must have a non-empty type" in result.errors
    assert "Workflow parameter at index 2 must be an object" in result.errors


def test_validation_accepts_declared_workflow_parameter_references() -> None:
    workflow = {
        "nodes": [
            {
                "id": "input",
                "type": "input_file",
                "params": {"path": "sample-{{sample_id}}.fastq.gz"},
                "inputs": {"threads": {"value": "{{threads}}"}},
            }
        ],
        "edges": [],
        "parameters": [
            {"name": "sample_id", "type": "STRING"},
            {"name": "threads", "type": "INTEGER", "default": 8},
        ],
    }

    result = validate_workflow(workflow, registry=None)

    assert result.valid is True
    assert result.errors == []


def test_validation_rejects_unknown_workflow_parameter_references() -> None:
    workflow = {
        "nodes": [
            {
                "id": "input",
                "type": "input_file",
                "params": {
                    "path": "sample-{{sample_typo}}.fastq.gz",
                    "metadata": {"sample": "{{sample_id}}"},
                },
            }
        ],
        "edges": [],
        "parameters": [
            {"name": "sample_id", "type": "STRING"},
        ],
    }

    result = validate_workflow(workflow, registry=None)

    assert result.valid is False
    assert "Node 'input' references unknown workflow parameter 'sample_typo' in params.path" in result.errors
    assert "Node 'input' references unknown workflow parameter 'sample_id' in params.metadata.sample" not in result.errors


def test_validation_allows_node_local_template_placeholders() -> None:
    workflow = {
        "nodes": [
            {
                "id": "template",
                "type": "text_template",
                "params": {
                    "template": "sample {{sample}}",
                    "workflow_template": '{"name": "qc-{{sample}}"}',
                    "prompt": "Summarize {{gene}}",
                    "custom_script": "output <- '{{sample}}'",
                },
            }
        ],
        "edges": [],
        "parameters": [],
    }

    result = validate_workflow(workflow, registry=None)

    assert result.valid is True
    assert result.errors == []


def test_validation_rejects_explicit_unknown_source_output_ports() -> None:
    registry = NodeRegistry.create_isolated()
    registry.register(VersionedValidationNode)
    workflow = {
        "nodes": [
            {"id": "source", "type": "versioned_validation", "params": {}},
            {"id": "target", "type": "versioned_validation", "params": {}},
        ],
        "edges": [
            {
                "from": {"node": "source", "output": "removed_output"},
                "to": {"node": "target", "input": "value"},
            }
        ],
    }

    result = validate_workflow(workflow, registry)

    assert result.valid is False
    assert result.errors == [
        "Edge from node 'source' (versioned_validation) references unknown output port 'removed_output'"
    ]


def test_validation_warns_on_required_parameter_without_a_value() -> None:
    """A required parameter with no value must fail before provisioning.

    The executor already refuses to run these, but that happens on the worker —
    after a spot VM has booted and a credit has been spent. Two official
    templates failed exactly this way (snpeff_genome / snpeff_database) at ~41s
    into a paid run, so the same check belongs in validation, which preflight
    calls before anything is provisioned.
    """
    workflow = {
        "nodes": [{"id": "input", "type": "input_file", "params": {}}],
        "edges": [],
        "parameters": [
            {"name": "snpeff_database", "type": "STRING", "required": True},
        ],
    }

    result = validate_workflow(workflow, registry=None)

    # A warning, not an error: the run may still supply the value, and some
    # templates require a user-provided file by design. Surfacing it is what
    # stops it being discovered on a paid worker instead.
    assert result.valid is True
    assert any("snpeff_database" in w for w in result.warnings), result.warnings


def test_required_parameter_satisfied_by_default_or_value_is_valid() -> None:
    for filled in ({"default": "GRCh38.99"}, {"value": "GRCh38.99"}):
        workflow = {
            "nodes": [{"id": "input", "type": "input_file", "params": {}}],
            "edges": [],
            "parameters": [
                {"name": "snpeff_database", "type": "STRING", "required": True, **filled},
            ],
        }
        result = validate_workflow(workflow, registry=None)
        assert result.valid is True, (filled, result.errors)
        assert not any("snpeff_database" in w for w in result.warnings), result.warnings


def test_optional_parameter_without_a_value_is_fine() -> None:
    workflow = {
        "nodes": [{"id": "input", "type": "input_file", "params": {}}],
        "edges": [],
        "parameters": [{"name": "optional_thing", "type": "STRING"}],
    }
    r = validate_workflow(workflow, registry=None)
    assert r.valid is True
    assert not any("optional_thing" in w for w in r.warnings)


def test_required_input_is_set_by_a_stored_value_even_empty_text_or_by_a_default() -> None:
    """Empty text a workflow stores in a required input is a value, as a default is.

    Steps take "" on purpose (a filter whose operator needs no value, a model
    input that means "none yet" in ROBUST Designer), so the check does not
    refuse it; the editor's run gate applies the same rule to parameter fields.
    """
    registry = NodeRegistry.create_isolated()
    registry.register(RequiredInputValidationNode)

    def check(params: dict[str, Any]) -> Any:
        node = {"id": "step", "type": "required_input_validation", "params": params}
        return validate_workflow({"nodes": [node], "edges": []}, registry)

    missing = check({})
    assert missing.valid is False
    assert any("missing required input 'label'" in error for error in missing.errors), missing.errors
    assert not any("'mode'" in error for error in missing.errors), missing.errors
    assert check({"label": ""}).valid is True
    assert check({"label": "chr1"}).valid is True


def test_a_node_class_named_in_the_payload_does_not_replace_the_registry_lookup() -> None:
    """Only a real class attached by the engine counts; JSON cannot carry one.

    A submitted ``_node_class`` value would otherwise skip the unregistered-type
    and required-input checks, of POST /api/workflow/validate and of the check
    before a run is queued alike.
    """
    registry = NodeRegistry.create_isolated()
    unknown = {"nodes": [{"id": "a", "type": "no_such_type", "_node_class": "x"}], "edges": []}
    fastqc = {"nodes": [{"id": "q", "type": "fastqc", "params": {}, "_node_class": 1}], "edges": []}

    unknown_result = validate_workflow(unknown, registry)
    fastqc_result = validate_workflow(fastqc, registry)
    refusal = validate_for_run(fastqc, registry, check_semantics=None)

    assert unknown_result.node_errors["a"] == [
        {"code": "unregistered_type", "message": "Node 'a' uses unregistered type 'no_such_type'"}
    ]
    assert fastqc_result.valid is False
    assert [entry["code"] for entry in fastqc_result.node_errors["q"]] == ["missing_required_input"]
    assert fastqc_result.node_errors["q"][0]["input"] == "reads"
    assert refusal is not None and refusal.kind == "invalid"
    assert refusal.detail.node_errors == fastqc_result.node_errors


def test_a_class_the_engine_attached_is_the_one_checked() -> None:
    """The engine attaches real classes (a bypassed node, a test double): those still count."""
    registry = NodeRegistry.create_isolated()
    node = {"id": "step", "type": "not_in_the_registry", "params": {}, "_node_class": RequiredInputValidationNode}

    result = validate_workflow({"nodes": [node], "edges": []}, registry)

    assert [(entry["code"], entry["input"]) for entry in result.node_errors["step"]] == [("missing_required_value", "label")]


class PortAndParameterNode(BaseNode):
    NODE_ID = "port_and_parameter_validation"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("report",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, dict[str, Any]]:
        return {"required": {"reads": ("FILE", {}), "label": ("STRING", {})}, "optional": {}, "hidden": {}}

    async def run(self, **kwargs: Any) -> tuple[str]:
        return ("",)


def _port_registry() -> NodeRegistry:
    registry = NodeRegistry.create_isolated()
    registry.register(PortAndParameterNode)
    return registry


def _step(node_id: str, **extra: Any) -> dict[str, Any]:
    return {"id": node_id, "type": "port_and_parameter_validation", "params": {}, **extra}


def test_every_error_has_a_stable_code_by_node_and_the_flat_text_is_kept() -> None:
    workflow = {
        "nodes": [_step("a", params={"label": "x"}), _step("b"), {"id": "c", "type": "nowhere"}],
        "edges": [
            {"id": "e1", "from": {"node": "a", "output": "report"}, "to": {"node": "b", "input": "reads"}},
            {"id": "e2", "from": {"node": "a", "output": "summary"}, "to": {"node": "b", "input": "label"}},
            {"id": "e3", "from": {"node": "ghost", "output": "x"}, "to": {"node": "b", "input": "label"}},
        ],
    }

    result = validate_workflow(workflow, _port_registry())

    assert result.valid is False
    missing_reads = "Node 'a' (port_and_parameter_validation) missing required input 'reads'"
    assert result.node_errors == {
        "a": [
            {"code": "unknown_port",
             "message": "Edge from node 'a' (port_and_parameter_validation) references unknown output port 'summary'"},
            {"code": "missing_required_input", "message": missing_reads, "input": "reads"},
        ],
        "c": [{"code": "unregistered_type", "message": "Node 'c' uses unregistered type 'nowhere'"}],
    }
    assert result.graph_errors == [{"code": "unknown_node", "message": "Edge references unknown source node 'ghost'"}]
    flat = [entry["message"] for entries in result.node_errors.values() for entry in entries]
    assert sorted(result.errors) == sorted(flat + [entry["message"] for entry in result.graph_errors])


def test_a_required_parameter_without_a_value_is_missing_required_value() -> None:
    workflow = {"nodes": [_step("a")], "edges": []}

    result = validate_workflow(workflow, _port_registry())

    assert [(entry["code"], entry["input"]) for entry in result.node_errors["a"]] == [
        ("missing_required_input", "reads"),
        ("missing_required_value", "label"),
    ]


def test_muted_and_bypassed_nodes_and_widget_values_satisfy_the_required_check() -> None:
    registry = _port_registry()
    for node in (
        _step("a", ui={"muted": True}),
        _step("a", meta={"bypassed": True}),
        _step("a", params={"reads": "x.fq"}, widgets={"label": "sample"}),
    ):
        assert validate_workflow({"nodes": [node], "edges": []}, registry).valid, node
    # The engine runs a step whose flag stands on the node itself, so its check does too.
    for flag in ("muted", "bypassed"):
        assert not validate_workflow({"nodes": [_step("a", **{flag: True})], "edges": []}, registry).valid, flag


def test_two_ids_of_one_level_that_are_equal_after_case_folding_are_refused() -> None:
    from bionodulo.workflow.validation import node_id_errors

    workflow = {"nodes": [_step("Trim", params={"reads": "r", "label": "l"}),
                          _step("trim", params={"reads": "r", "label": "l"})], "edges": []}

    result = validate_workflow(workflow, _port_registry())

    assert result.node_errors["trim"][0]["code"] == "duplicate_node_id"
    assert "differ only in upper and lower case" in result.errors[0]
    assert node_id_errors(workflow) == result.errors


def test_a_node_id_used_twice_is_refused() -> None:
    workflow = {"nodes": [_step("a", params={"reads": "r", "label": "l"})] * 2, "edges": []}

    result = validate_workflow(workflow, _port_registry())

    assert result.errors == ["Node id 'a' is used by more than one node"]


@pytest.mark.parametrize(
    "node",
    [
        {"type": "port_and_parameter_validation"},
        "not a node",
        {"id": "n", "type": 3},
        {"id": "n", "type": "port_and_parameter_validation", "widgets": [["label", "x"]]},
        {"id": "n", "type": "port_and_parameter_validation", "params": "{{values}}"},
        {"id": "n", "type": "port_and_parameter_validation", "inputs": ["reads"]},
    ],
)
def test_a_workflow_not_in_a_readable_form_is_refused_with_a_message_instead_of_raising(node: Any) -> None:
    result = validate_workflow({"nodes": [node], "edges": []}, _port_registry())

    assert result.valid is False
    assert result.errors


def test_validation_does_not_crash_on_edges_that_are_not_a_list() -> None:
    result = validate_workflow({"nodes": [], "edges": {"e": {}}}, _port_registry())

    assert result.graph_errors == [{"code": "invalid_edges", "message": "Invalid workflow: 'edges' must be a list"}]


def test_run_parameters_count_as_defined_for_references() -> None:
    workflow = {"nodes": [_step("a", params={"reads": "{{reads}}", "label": "x"})], "edges": []}

    assert validate_workflow(workflow, _port_registry()).node_errors["a"][0]["code"] == "unknown_parameter"
    assert validate_workflow(workflow, _port_registry(), extra_parameters={"reads"}).valid


def _shipped_workflows() -> list[Path]:
    root = Path(__file__).resolve().parents[1]
    found = sorted((root / "templates").glob("*.json"))
    found += sorted(path for path in (root / "tests" / "fixtures").rglob("*.json") if _is_workflow(path))
    return found


def _is_workflow(path: Path) -> bool:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return False
    return isinstance(document, dict) and isinstance(document.get("nodes"), list) and "edges" in document


@pytest.fixture(scope="module")
def builtin_registry() -> NodeRegistry:
    return NodeRegistry.create_isolated()


@pytest.mark.parametrize("path", _shipped_workflows(), ids=lambda path: path.stem)
def test_every_shipped_workflow_validates_so_run_submission_accepts_it(path: Path, builtin_registry: NodeRegistry) -> None:
    result = validate_workflow(json.loads(path.read_text(encoding="utf-8")), builtin_registry)

    assert result.valid, result.errors
    assert result.node_errors == {} and result.graph_errors == []
