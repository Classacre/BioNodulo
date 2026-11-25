from __future__ import annotations

from typing import Any

from bionodulo.nodes.base import BaseNode
from bionodulo.nodes.registry import NodeRegistry
from bionodulo.workflow.validation import validate_workflow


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
