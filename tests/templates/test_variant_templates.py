"""What the two variant calling templates, GATK and FreeBayes, both have to hold."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bionodulo.nodes.builtin.bcftools_family.filter_vcf import FilterVCFNode
from bionodulo.nodes.registry import NodeRegistry
from tests.support.templates import load_template, node_types, nodes_by_type

VARIANT_TEMPLATES = ("variant_calling_pipeline", "wgs_variant_pipeline")


@pytest.mark.parametrize("name", VARIANT_TEMPLATES)
def test_template_impact_filter_keeps_both_classes_with_the_pass_guard(name: str, tmp_path: Path) -> None:
    node = nodes_by_type(load_template(name), "filter_vcf")[0]
    command = FilterVCFNode.render_command({
        **node["params"], "vcf": "annotated.vcf", "output": tmp_path,
    })
    expression = command[command.index("--include") + 1]
    prefix = 'FILTER == "PASS" && ('
    assert expression.startswith(prefix) and expression.endswith(")")
    clauses = expression[len(prefix):-1].split(" || ")
    # The pinned filter.c calls regcomp without REG_EXTENDED. An unescaped
    # HIGH|MODERATE inside one regex therefore matches a literal pipe, not OR.
    patterns = [re.fullmatch(r"INFO/ANN ~ '([A-Z]+)'", clause) for clause in clauses]
    assert len(patterns) == 2 and all(patterns)
    impacts = {pattern.group(1) for pattern in patterns if pattern is not None}
    assert impacts == {"HIGH", "MODERATE"}
    for impact, expected in (("HIGH", True), ("MODERATE", True), ("LOW", False), ("MODIFIER", False)):
        annotation = f"label|effect|{impact}|other"
        assert any(pattern in annotation for pattern in impacts) is expected
    # OR remains inside the PASS conjunction and one argv element; it must
    # neither admit non-PASS records nor become a shell pipeline.
    assert command[:2] == ["bcftools", "view"]
    assert FilterVCFNode.SHELL is False
    assert "||" not in command


@pytest.mark.parametrize("name", VARIANT_TEMPLATES)
def test_the_template_builds_its_own_snpeff_database(name: str, builtin_registry: NodeRegistry) -> None:
    """Both variant templates must be runnable with no user-supplied files.

    They previously declared `snpeff_database` as a REQUIRED FILE parameter with
    no default, so `POST /api/runs` rejected them outright ("Missing required
    workflow parameters") and neither could ever run unattended. `snpeff` runs
    with -noDownload by design, so the fix is to build the predictor in-workflow
    from the template's own reference + annotation. The per-template wiring
    tables hold the build node between those and snpeff.
    """
    build_node = builtin_registry.get("snpeff_build")
    snpeff_node = builtin_registry.get("snpeff")
    assert build_node is not None, "snpeff_build must be registered"
    assert snpeff_node is not None

    # The build output must be exactly what snpeff consumes as `database`.
    assert build_node.RETURN_NAMES[0] == "predictor_database"
    assert snpeff_node.INPUT_TYPES()["required"]["database"][0] == "FILE"

    workflow = load_template(name)
    parameters = {parameter["name"]: parameter for parameter in workflow["parameters"]}

    # No parameter may be required-without-default, or the run is rejected
    # before any work happens.
    unrunnable = [
        name
        for name, parameter in parameters.items()
        if parameter.get("required") and parameter.get("default") in (None, "")
    ]
    assert unrunnable == [], f"{name} cannot run unattended: {unrunnable}"
    assert "snpeff_database" not in parameters
    assert node_types(workflow)["snpeff_build_001"] == "snpeff_build"


@pytest.mark.parametrize(
    ("name", "expected_nodes"),
    [
        (
            "variant_calling_pipeline",
            {
                "gatk_001": {"bam_index", "reference_index", "sequence_dictionary"},
                "gatk_genotype_001": {"gvcf_index", "reference_index", "sequence_dictionary"},
                "manta_sv_001": {"bam_index", "reference_index"},
                "delly_sv_001": {"bam_index", "reference_index"},
                "snpeff_001": {"database"},
            },
        ),
        (
            "wgs_variant_pipeline",
            {
                "fb_001": {"bam_index", "reference_index"},
                "manta_sv_001": {"bam_index", "reference_index"},
                "delly_sv_001": {"bam_index", "reference_index"},
                "snpeff_001": {"database"},
            },
        ),
    ],
)
def test_official_variant_templates_wire_every_required_sidecar_input(
    name: str, expected_nodes: dict[str, set[str]], builtin_registry: NodeRegistry
) -> None:
    """Keep template DAG dependencies aligned with the focused node contracts."""
    sidecar_inputs = {
        "bam_index",
        "database",
        "gvcf_index",
        "normal_bam_index",
        "reference_index",
        "sequence_dictionary",
    }
    workflow = load_template(name)
    types = node_types(workflow)
    incoming = {
        node_id: {
            str(edge["to"]["input"])
            for edge in workflow["edges"]
            if edge.get("to", {}).get("node") == node_id
        }
        for node_id in expected_nodes
    }

    producer = builtin_registry.get(types["ref_sidecars_001"])
    assert producer is not None
    assert set(producer.RETURN_NAMES) == {"reference", "fai_index", "sequence_dictionary"}

    for node_id, expected_inputs in expected_nodes.items():
        node_class = builtin_registry.get(types[node_id])
        assert node_class is not None
        declared_required = set(node_class.INPUT_TYPES()["required"]) & sidecar_inputs
        assert declared_required == expected_inputs
        assert incoming[node_id] & sidecar_inputs == expected_inputs

    for node_id in ("manta_sv_001", "delly_sv_001"):
        node_class = builtin_registry.get(types[node_id])
        assert node_class is not None
        assert "normal_bam_index" in node_class.INPUT_TYPES()["optional"]
        assert incoming[node_id].isdisjoint({"normal_bam", "normal_bam_index"})
