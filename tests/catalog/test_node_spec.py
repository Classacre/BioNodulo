"""NodeSpec: identity, ports, environment, runtime binding and the contract digest.

Every node contract is imported from a CWL descriptor, so the specs here are
built on a native-profile import and then varied one field at a time.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from bionodulo.nodes.contract.artifacts import ArtifactPort, Cardinality
from bionodulo.nodes.contract.cwl import import_cwl
from bionodulo.nodes.contract.cwl_factories import CWL_REFERENCE_FACTORY, DECLARATIVE_CWL_FACTORY
from bionodulo.nodes.contract.environments import (
    CondaLockedArtifact,
    ContainerEnvironment,
    ContainerImageLock,
    ExecutableProbe,
    ExecutionPlatform,
    ImportProbe,
    PixiEnvironment,
    PlatformLock,
    ResolverIdentity,
)
from bionodulo.nodes.contract.model import (
    ExecutionKind,
    NodeIdentity,
    NodeOwnership,
    NodePresentation,
    NodeSpec,
    PortAlias,
    PortAliasScope,
    RuntimeBinding,
)
from bionodulo.nodes.contract.outputs import (
    ConditionalCollector,
    ExactCollector,
    OutputSpec,
)
from bionodulo.nodes.contract.parameters import (
    ParameterSpec,
    ValueKind,
    ValuePort,
)


SHA_A = "sha256:" + "a" * 64
SHA_B = "sha256:" + "b" * 64
SHA_C = "sha256:" + "c" * 64
PLATFORM = ExecutionPlatform.LINUX_AMD64
CONTAINER_IMAGE = "registry.example.org/tools/samtools@" + SHA_A


def locked_artifact(name: str, version: str, *, digest: str = SHA_B) -> CondaLockedArtifact:
    filename = f"{name}-{version}-build.conda"
    return CondaLockedArtifact(
        kind="conda",
        name=name,
        version=version,
        build="build",
        filename=filename,
        url=f"https://packages.example.org/linux-64/{filename}",
        sha256=digest,
        size_bytes=1024,
    )


def platform_lock(environment_name: str, *artifacts: CondaLockedArtifact) -> PlatformLock:
    return PlatformLock(
        platform=PLATFORM,
        environment_name=environment_name,
        resolver_platform="linux-64",
        resolver=ResolverIdentity(name="pixi", version="0.68.1", config_digest=SHA_A),
        native_lock_sha256=SHA_C,
        artifacts=artifacts,
    )


def pixi_environment(
    *,
    locked: bool = True,
    tool_id: str = "samtools",
    tool_version: str = "1.20",
) -> PixiEnvironment:
    return PixiEnvironment(
        environment_id=f"{tool_id}-runtime",
        platforms=(PLATFORM,),
        packages=(f"{tool_id}=={tool_version}",),
        locks=(platform_lock(f"{tool_id}-runtime", locked_artifact(tool_id, tool_version)),) if locked else (),
    )


def probed_environment(*, locked: bool = True) -> PixiEnvironment:
    """The Samtools environment with a fingerprinted executable probe, as native import needs."""

    return pixi_environment(locked=locked).model_copy(
        update={
            "executable_probes": (
                ExecutableProbe(
                    probe_id="samtools-executable",
                    locator="bin/samtools",
                    version_arguments=("--version",),
                    version_line_prefix="samtools ",
                    expected_version="1.20",
                    fingerprint=SHA_A,
                ),
            ),
        }
    )


def container_environment(*, locked: bool = True) -> ContainerEnvironment:
    return ContainerEnvironment(
        environment_id="container-runtime",
        platforms=(PLATFORM,),
        image=CONTAINER_IMAGE,
        image_locks=(
            ContainerImageLock(
                platform=PLATFORM,
                resolver_platform="linux-64",
                index_image=CONTAINER_IMAGE,
                image=CONTAINER_IMAGE,
            ),
        )
        if locked
        else (),
    )


def runtime_binding(
    *,
    execution_kind: ExecutionKind = ExecutionKind.ARGV,
    **updates: object,
) -> RuntimeBinding:
    values: dict[str, object] = {
        "tool_id": "samtools",
        "tool_version": "1.20",
        "execution_kind": execution_kind,
        "execution_factory": DECLARATIVE_CWL_FACTORY,
        "package_name": "samtools" if execution_kind is ExecutionKind.ARGV else None,
        "probe_id": None,
        "container_image": CONTAINER_IMAGE if execution_kind is ExecutionKind.CONTAINER else None,
    }
    values.update(updates)
    return RuntimeBinding(**values)


def samtools_document() -> dict[str, object]:
    return {
        "cwlVersion": "v1.2",
        "class": "CommandLineTool",
        "label": "Samtools Sort",
        "doc": "Sort a BAM alignment file.",
        "baseCommand": ["samtools", "sort"],
        "inputs": {},
        "outputs": {"result": {"type": "File", "outputBinding": {"glob": "result.bam"}}},
    }


def imported_spec() -> NodeSpec:
    return import_cwl(
        samtools_document(),
        node_id="samtools_sort",
        environment=probed_environment(),
        tool_id="samtools",
        tool_version="1.20",
        source_uri="https://example.org/cwl/samtools-sort.cwl",
    )


def identity(**updates: object) -> NodeIdentity:
    values = imported_spec().identity.model_dump(mode="python")
    values.update(updates)
    return NodeIdentity(**values)


def presentation(**updates: object) -> NodePresentation:
    values = imported_spec().presentation.model_dump(mode="python")
    values.update(updates)
    return NodePresentation(**values)


def spec(**updates: object) -> NodeSpec:
    base = imported_spec()
    values = {name: getattr(base, name) for name in NodeSpec.model_fields}
    values.update(updates)
    return NodeSpec(**values)


def bam_input(port_id: str = "input_bam") -> ArtifactPort:
    return ArtifactPort(port_id=port_id, artifact_type="alignment.bam", cardinality=Cardinality.ONE)


def bam_output(port_id: str = "result", path: str = "result.bam") -> OutputSpec:
    return OutputSpec(port_id=port_id, artifact_type="alignment.bam", collector=ExactCollector(relative_path=path))


def test_public_wire_values_are_exact() -> None:
    assert tuple(kind.value for kind in ExecutionKind) == ("argv", "container")
    assert tuple(owner.value for owner in NodeOwnership) == (
        "bionodulo_core",
        "external_tool",
        "external_library",
        "external_provider",
    )
    assert tuple(scope.value for scope in PortAliasScope) == (
        "artifact_input",
        "value_input",
        "parameter",
        "output",
    )


@pytest.mark.parametrize(
    ("stable_id", "machine_id"),
    (
        ("BayeScan", "bayescan"),
        ("abyss-pe", "abyss_pe"),
        ("Legacy Node.Name-v1", "legacy_node_name_v1"),
    ),
)
def test_stable_identity_is_preserved_and_machine_identity_is_explicit(stable_id: str, machine_id: str) -> None:
    declared = identity(stable_id=stable_id, machine_id=machine_id)

    assert declared.stable_id == stable_id
    assert declared.machine_id == machine_id


def test_stable_identity_is_not_trimmed_or_unicode_normalized() -> None:
    stable_id = " Caf\u00e9\u0301 Node "

    assert identity(stable_id=stable_id, machine_id="cafe_node").stable_id == stable_id


@pytest.mark.parametrize("stable_id", ("", "line\nbreak", "nul\x00byte", "x" * 129))
def test_stable_identity_is_nonempty_printable_and_bounded(stable_id: str) -> None:
    with pytest.raises(ValidationError):
        identity(stable_id=stable_id)


@pytest.mark.parametrize(
    "machine_id",
    ("", "Samtools", "samtools-sort", "samtools.sort", "samtools__sort", "_samtools", "samtools_", "1samtools", "sämtools"),
)
def test_machine_identity_uses_segmented_lowercase_ascii(machine_id: str) -> None:
    with pytest.raises(ValidationError):
        identity(machine_id=machine_id)


@pytest.mark.parametrize("version", ("0.0.0", "1.2.3-alpha.1", "1.2.3+linux.amd64", "1.2.3-rc.1+build.7"))
def test_contract_versions_accept_strict_semver(version: str) -> None:
    declared = identity(contract_version=version, implementation_version=version)

    assert declared.contract_version == version
    assert declared.implementation_version == version


@pytest.mark.parametrize(
    ("field", "version"),
    (
        ("contract_version", "2"),
        ("contract_version", "02.0.0"),
        ("implementation_version", "1.0.0.0"),
        ("implementation_version", "v1.0.0"),
        ("implementation_version", "1.0.0-01"),
        ("implementation_version", "1.0.0\n"),
    ),
)
def test_contract_versions_reject_non_semver(field: str, version: str) -> None:
    with pytest.raises(ValidationError):
        identity(**{field: version})


def test_upstream_tool_version_is_exact_but_not_forced_to_semver() -> None:
    assert identity(tool_version="2024.04p1").tool_version == "2024.04p1"
    with pytest.raises(ValidationError):
        identity(tool_version="latest")


@pytest.mark.parametrize("updates", ({"tool_id": None}, {"tool_version": None}))
def test_tool_id_and_version_are_declared_together(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="tool identity"):
        identity(**updates)


def test_a_node_contract_requires_an_exact_tool_identity() -> None:
    with pytest.raises(ValidationError, match="exact tool identity"):
        spec(identity=identity(tool_id=None, tool_version=None))


def test_identity_aliases_are_explicit_exact_and_unique() -> None:
    assert identity(aliases=("Samtools Sort", "samtools-sort")).aliases == ("Samtools Sort", "samtools-sort")
    with pytest.raises(ValidationError, match="alias"):
        identity(aliases=("Samtools Sort", "Samtools Sort"))
    with pytest.raises(ValidationError, match="alias"):
        identity(aliases=("cwl::samtools_sort",))


def test_identity_serializes_only_its_declared_fields() -> None:
    assert tuple(identity().model_dump()) == (
        "stable_id",
        "machine_id",
        "contract_version",
        "implementation_version",
        "tool_id",
        "tool_version",
        "aliases",
        "port_aliases",
    )


@pytest.mark.parametrize(
    "updates",
    (
        {"display_name": ""},
        {"display_name": " Sort"},
        {"description": "Description\nwith control"},
        {"palette_path": ()},
        {"palette_path": ("Alignment", "")},
        {"domain_tags": ()},
        {"domain_tags": ("alignment", "alignment")},
        {"operation_kind": "Transform"},
        {"owner": "external_tool"},
    ),
)
def test_presentation_fields_are_strict_and_bounded(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        presentation(**updates)


@pytest.mark.parametrize(
    ("owner", "updates"),
    (
        (NodeOwnership.EXTERNAL_TOOL, {"tool_family": None}),
        (NodeOwnership.EXTERNAL_LIBRARY, {"tool_family": None}),
        (NodeOwnership.EXTERNAL_PROVIDER, {"tool_family": None, "provider": None}),
    ),
)
def test_external_ownership_requires_explicit_family_or_provider_metadata(
    owner: NodeOwnership,
    updates: dict[str, object],
) -> None:
    with pytest.raises(ValidationError, match="metadata"):
        presentation(owner=owner, **updates)


def test_scoped_port_aliases_resolve_only_in_their_namespace() -> None:
    aliases = (
        PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="data", canonical_id="input_bam"),
        PortAlias(scope=PortAliasScope.OUTPUT, old_id="data", canonical_id="result"),
    )

    declared = spec(artifact_inputs=(bam_input(),), identity=identity(port_aliases=aliases))

    assert declared.identity.port_aliases == aliases


@pytest.mark.parametrize("canonical_id", ("input_bam", "other"))
def test_port_aliases_reject_duplicate_or_ambiguous_mappings(canonical_id: str) -> None:
    aliases = (
        PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="bam", canonical_id="input_bam"),
        PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="bam", canonical_id=canonical_id),
    )
    with pytest.raises(ValidationError, match="alias"):
        identity(port_aliases=aliases)


def test_port_alias_rejects_a_self_mapping() -> None:
    with pytest.raises(ValidationError, match="itself"):
        PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="input_bam", canonical_id="input_bam")


@pytest.mark.parametrize(
    "alias",
    (
        PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="bam", canonical_id="missing"),
        PortAlias(scope=PortAliasScope.OUTPUT, old_id="sorted_bam", canonical_id="input_bam"),
        PortAlias(scope=PortAliasScope.VALUE_INPUT, old_id="value", canonical_id="input_bam"),
        PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="input_bam", canonical_id="result"),
    ),
)
def test_port_alias_targets_are_not_guessed_across_namespaces(alias: PortAlias) -> None:
    with pytest.raises(ValidationError, match="alias"):
        spec(artifact_inputs=(bam_input(),), identity=identity(port_aliases=(alias,)))


def test_port_alias_old_id_cannot_shadow_a_canonical_id_in_its_scope() -> None:
    alias = PortAlias(scope=PortAliasScope.ARTIFACT_INPUT, old_id="input_bam", canonical_id="other_bam")

    with pytest.raises(ValidationError, match="collides"):
        spec(
            artifact_inputs=(bam_input(), bam_input("other_bam")),
            identity=identity(port_aliases=(alias,)),
        )


@pytest.mark.parametrize(
    "updates",
    (
        {"artifact_inputs": (bam_input("shared"), bam_input("shared"))},
        {"artifact_inputs": (bam_input("shared"),), "parameters": (ParameterSpec(parameter_id="shared", kind=ValueKind.STRING),)},
        {
            "parameters": (
                ParameterSpec(parameter_id="shared", kind=ValueKind.STRING),
                ParameterSpec(parameter_id="shared", kind=ValueKind.INTEGER),
            )
        },
    ),
)
def test_duplicate_input_ids_across_input_kinds_are_rejected(updates: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="duplicate input ID"):
        spec(**updates)


def test_output_namespace_is_unique_but_separate_from_inputs() -> None:
    declared = spec(artifact_inputs=(bam_input("result"),), outputs=(bam_output(),))

    assert declared.artifact_inputs[0].port_id == declared.outputs[0].port_id
    with pytest.raises(ValidationError, match="duplicate output ID"):
        spec(outputs=(bam_output(), bam_output()))


def test_cwl_contracts_do_not_take_value_inputs() -> None:
    with pytest.raises(ValidationError, match="value inputs"):
        spec(value_inputs=(ValuePort(port_id="label", kind=ValueKind.STRING),))


def conditional_output(condition_key: str, expected_value: object = True) -> OutputSpec:
    return OutputSpec(
        port_id="index",
        artifact_type="alignment.bai",
        cardinality=Cardinality.OPTIONAL_ONE,
        collector=ConditionalCollector(
            condition_key=condition_key,
            expected_value=expected_value,
            collector=ExactCollector(relative_path="result.bai"),
        ),
    )


def with_condition(parameter: ParameterSpec, expected_value: object) -> NodeSpec:
    return spec(parameters=(parameter,), outputs=(bam_output(), conditional_output(parameter.parameter_id, expected_value)))


def test_conditional_output_references_an_existing_parameter_only() -> None:
    declared = with_condition(ParameterSpec(parameter_id="write_index", kind=ValueKind.BOOLEAN), True)

    assert declared.outputs[1].collector.condition_key == "write_index"
    with pytest.raises(ValidationError, match="conditional output"):
        spec(outputs=(bam_output(), conditional_output("missing")))


@pytest.mark.parametrize(
    ("parameter", "expected_value"),
    (
        (ParameterSpec(parameter_id="condition", kind=ValueKind.BOOLEAN), "true"),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.INTEGER), 1.0),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.NUMBER), True),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.INTEGER, minimum=2), 1),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.INTEGER, maximum=2), 3),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.STRING, min_length=2), "x"),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.STRING, max_length=2), "xxx"),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.STRING, pattern=r"^yes$"), "no"),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.STRING, choices=("yes", "no")), "maybe"),
    ),
)
def test_conditional_output_expected_value_must_be_reachable_by_its_parameter(
    parameter: ParameterSpec,
    expected_value: object,
) -> None:
    with pytest.raises(ValidationError, match="conditional output"):
        with_condition(parameter, expected_value)


@pytest.mark.parametrize(
    ("parameter", "expected_value"),
    (
        (ParameterSpec(parameter_id="condition", kind=ValueKind.BOOLEAN), True),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.INTEGER, minimum=2), 2),
        (ParameterSpec(parameter_id="condition", kind=ValueKind.NUMBER, maximum=2.5), 2.5),
        (
            ParameterSpec(
                parameter_id="condition",
                kind=ValueKind.STRING,
                choices=("no", "yes"),
                min_length=2,
                max_length=3,
                pattern=r"^[a-z]+$",
            ),
            "yes",
        ),
    ),
)
def test_conditional_output_accepts_an_exact_reachable_parameter_value(
    parameter: ParameterSpec,
    expected_value: object,
) -> None:
    assert with_condition(parameter, expected_value).outputs[1].collector.expected_value == expected_value


@pytest.mark.parametrize("kind", (ValueKind.STRING, ValueKind.INTEGER, ValueKind.NUMBER, ValueKind.BOOLEAN))
def test_conditional_output_null_means_absence_only_for_an_optional_parameter_without_default(kind: ValueKind) -> None:
    assert with_condition(ParameterSpec(parameter_id="condition", kind=kind), None).outputs[1].collector.expected_value is None
    with pytest.raises(ValidationError, match="conditional output"):
        with_condition(ParameterSpec(parameter_id="condition", kind=kind, required=True), None)


@pytest.mark.parametrize(
    ("kind", "default"),
    ((ValueKind.STRING, "value"), (ValueKind.INTEGER, 1), (ValueKind.NUMBER, 1.5), (ValueKind.BOOLEAN, True)),
)
def test_conditional_output_rejects_null_when_an_optional_parameter_has_a_default(kind: ValueKind, default: object) -> None:
    parameter = ParameterSpec(parameter_id="condition", kind=kind, has_default=True, default=default)

    with pytest.raises(ValidationError, match="conditional output"):
        with_condition(parameter, None)


def test_conditional_output_json_null_follows_requiredness_and_choices() -> None:
    allowed = ParameterSpec(parameter_id="condition", kind=ValueKind.JSON, required=True, choices=(None, {"state": "set"}))
    excluded = ParameterSpec(parameter_id="condition", kind=ValueKind.JSON, required=True, choices=({"state": "set"},))

    assert with_condition(allowed, None).outputs[1].collector.expected_value is None
    with pytest.raises(ValidationError, match="conditional output"):
        with_condition(excluded, None)
    with pytest.raises(ValidationError, match="ambiguous"):
        with_condition(ParameterSpec(parameter_id="condition", kind=ValueKind.JSON), None)


@pytest.mark.parametrize(
    "path",
    (
        "bionodulo.nodes.declarative_cwl.DeclarativeCwlNode",
        "bionodulo.nodes.declarative_cwl:",
        ":DeclarativeCwlNode",
        "relative:DeclarativeCwlNode",
        ".relative.module:DeclarativeCwlNode",
        "bionodulo.nodes..declarative_cwl:DeclarativeCwlNode",
        "bionodulo.nodes.declarative_cwl:Declarative-Node",
        "bionodulo.nodes.declarative_cwl:DeclarativeCwlNode()",
        "bionodulo.nodes.declarative_cwl:__DeclarativeCwlNode__",
        "bionodulo.nodes.declarative_cwl:DeclarativeCwlNode\n",
    ),
)
def test_execution_factory_is_a_strict_import_reference(path: str) -> None:
    with pytest.raises(ValidationError):
        spec(execution_factory=path)


def test_a_cwl_contract_requires_its_shared_runtime_factory() -> None:
    with pytest.raises(ValidationError, match="declarative CWL execution factory"):
        spec(
            execution_factory=CWL_REFERENCE_FACTORY,
            runtime_binding=runtime_binding(execution_factory=CWL_REFERENCE_FACTORY),
        )


def test_a_node_contract_requires_a_cwl_descriptor() -> None:
    with pytest.raises(ValidationError, match="requires a CWL descriptor"):
        spec(cwl_invocation=None)


def test_argv_execution_takes_a_package_environment_and_container_execution_a_container() -> None:
    container = spec(
        execution_kind=ExecutionKind.CONTAINER,
        environment=container_environment(),
        runtime_binding=runtime_binding(execution_kind=ExecutionKind.CONTAINER),
    )

    assert container.runtime_binding is not None
    assert container.runtime_binding.container_image == CONTAINER_IMAGE
    with pytest.raises(ValidationError, match="argv execution requires a locked package environment"):
        spec(environment=container_environment())
    with pytest.raises(ValidationError, match="container execution requires a container environment"):
        spec(
            execution_kind=ExecutionKind.CONTAINER,
            runtime_binding=runtime_binding(execution_kind=ExecutionKind.CONTAINER),
        )


@pytest.mark.parametrize(
    ("kind", "environment"),
    (
        (ExecutionKind.ARGV, probed_environment(locked=False)),
        (ExecutionKind.CONTAINER, container_environment(locked=False)),
    ),
)
def test_declared_environments_must_be_fully_locked(kind: ExecutionKind, environment: object) -> None:
    with pytest.raises(ValidationError, match="locked"):
        spec(execution_kind=kind, environment=environment, runtime_binding=runtime_binding(execution_kind=kind))


def test_a_node_contract_requires_an_environment_and_a_runtime_binding() -> None:
    with pytest.raises(ValidationError, match="locked execution environment"):
        spec(environment=None)
    with pytest.raises(ValidationError, match="explicit runtime binding"):
        spec(runtime_binding=None)


def test_runtime_binding_resolves_a_package_or_a_fingerprinted_executable() -> None:
    package = spec(runtime_binding=runtime_binding())
    executable = spec(runtime_binding=runtime_binding(package_name=None, probe_id="samtools-executable"))

    assert package.runtime_binding is not None and package.runtime_binding.package_name == "samtools"
    assert executable.runtime_binding is not None and executable.runtime_binding.probe_id == "samtools-executable"


def test_runtime_binding_refuses_probes_the_environment_does_not_run() -> None:
    with_import_probe = probed_environment().model_copy(
        update={"import_probes": (ImportProbe(probe_id="samtools-import", module="samtools", expected_version="1.20"),)}
    )

    with pytest.raises(ValidationError, match="missing from the environment"):
        spec(
            environment=with_import_probe,
            runtime_binding=runtime_binding(package_name=None, probe_id="samtools-import"),
        )
    with pytest.raises(ValidationError, match="missing from the environment"):
        spec(runtime_binding=runtime_binding(package_name=None, probe_id="absent"))


def test_runtime_binding_requires_one_reference_and_matches_tool_factory_and_execution_kind() -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        runtime_binding(package_name=None)
    with pytest.raises(ValidationError, match="exactly one"):
        runtime_binding(probe_id="samtools-executable")
    with pytest.raises(ValidationError, match="execution kind"):
        spec(runtime_binding=runtime_binding(execution_kind=ExecutionKind.CONTAINER, container_image=None, package_name="samtools"))
    with pytest.raises(ValidationError, match="execution factory"):
        spec(runtime_binding=runtime_binding(execution_factory=CWL_REFERENCE_FACTORY))
    with pytest.raises(ValidationError, match="tool ID and version"):
        spec(runtime_binding=runtime_binding(tool_version="1.21"))


def test_contract_projection_keeps_the_historical_top_level_shape() -> None:
    projection = spec().contract_projection()

    assert tuple(projection) == (
        "identity",
        "presentation",
        "artifact_inputs",
        "value_inputs",
        "parameters",
        "secrets",
        "outputs",
        "environment",
        "execution_kind",
        "execution_factory",
        "runtime_binding",
        "cwl_invocation",
    )
    # The digest of every stored node hashed an empty secrets map.
    assert projection["secrets"] == {}
    assert projection["value_inputs"] == {}


def test_contract_projection_uses_sorted_id_keyed_complete_collections() -> None:
    inputs = (bam_input("z_input"), bam_input("a_input"))
    parameters = (
        ParameterSpec(parameter_id="z_parameter", kind=ValueKind.STRING, description="Last."),
        ParameterSpec(parameter_id="a_parameter", kind=ValueKind.BOOLEAN, description="First."),
    )
    outputs = (bam_output("z_output", "z.bam"), bam_output("a_output", "a.bam"))
    forward = spec(artifact_inputs=inputs, parameters=parameters, outputs=outputs)
    backward = spec(artifact_inputs=inputs[::-1], parameters=parameters[::-1], outputs=outputs[::-1])
    projection = forward.contract_projection()

    for field, items, id_field in (
        ("artifact_inputs", inputs, "port_id"),
        ("parameters", parameters, "parameter_id"),
        ("outputs", outputs, "port_id"),
    ):
        projected = projection[field]
        assert isinstance(projected, dict)
        assert tuple(projected) == tuple(sorted(getattr(item, id_field) for item in items))
        for item in items:
            assert projected[getattr(item, id_field)] == item.model_dump(mode="json", round_trip=True)
    assert projection == backward.contract_projection()
    assert forward.contract_digest() == backward.contract_digest()


def test_contract_projection_keeps_stable_output_collector_shape() -> None:
    projection = spec().contract_projection()

    assert projection["outputs"]["result"]["collector"] == {"kind": "exact", "relative_path": "result.bam"}


@pytest.mark.parametrize(
    "updates",
    (
        {"artifact_inputs": (ArtifactPort(port_id="input_bam", artifact_type="alignment.cram", cardinality=Cardinality.ONE),)},
        {"parameters": (ParameterSpec(parameter_id="threads", kind=ValueKind.INTEGER, description="Changed."),)},
        {
            "outputs": (
                OutputSpec(
                    port_id="result",
                    artifact_type="artifact.file",
                    collector=ExactCollector(relative_path="result.bam"),
                    require_nonempty=True,
                ),
            )
        },
    ),
)
def test_contract_digest_changes_when_a_collection_item_changes(updates: dict[str, object]) -> None:
    base = spec(
        artifact_inputs=(bam_input(),),
        parameters=(ParameterSpec(parameter_id="threads", kind=ValueKind.INTEGER),),
    )
    values = {name: getattr(base, name) for name in NodeSpec.model_fields} | updates

    assert NodeSpec(**values).contract_digest() != base.contract_digest()


@pytest.mark.parametrize(
    "field",
    ("identity", "presentation", "environment", "execution_kind", "execution_factory", "runtime_binding", "cwl_invocation"),
)
def test_contract_digest_changes_when_any_other_contract_field_changes(field: str) -> None:
    base = spec()
    assert base.environment is not None and base.runtime_binding is not None and base.cwl_invocation is not None
    mutations: dict[str, object] = {
        "identity": base.identity.model_copy(update={"implementation_version": "1.0.1"}),
        "presentation": base.presentation.model_copy(update={"description": "Sort alignments reproducibly."}),
        "environment": base.environment.model_copy(update={"environment_id": "samtools-runtime-v2"}),
        "execution_kind": ExecutionKind.CONTAINER,
        "execution_factory": CWL_REFERENCE_FACTORY,
        "runtime_binding": base.runtime_binding.model_copy(update={"execution_factory": CWL_REFERENCE_FACTORY}),
        "cwl_invocation": base.cwl_invocation.model_copy(update={"source_uri": "https://example.org/cwl/other.cwl"}),
    }
    # Isolate one digest input even where validation couples it to others.
    changed = NodeSpec.model_construct(**(base.__dict__ | {field: mutations[field]}))

    assert changed.contract_projection()[field] != base.contract_projection()[field]
    assert changed.contract_digest() != base.contract_digest()


@pytest.mark.parametrize("model", (NodeIdentity, NodePresentation, PortAlias, RuntimeBinding, NodeSpec))
def test_node_contract_models_share_the_strict_frozen_contract(model: type) -> None:
    assert model.model_config["extra"] == "forbid"
    assert model.model_config["frozen"] is True
    assert model.model_config["strict"] is True
    assert model.model_config["validate_default"] is True


@pytest.mark.parametrize("field", ("maturity", "evidence", "retained_evidence", "secrets", "released"))
def test_node_spec_refuses_retired_and_unknown_fields(field: str) -> None:
    with pytest.raises(ValidationError, match="extra_forbidden"):
        spec(**{field: None})


def test_node_spec_rejects_mutation_and_mutable_python_collections() -> None:
    declared = spec()

    with pytest.raises(ValidationError):
        spec(artifact_inputs=[])
    with pytest.raises(ValidationError):
        identity(aliases=["legacy-id"])
    with pytest.raises(ValidationError, match="frozen_instance"):
        declared.execution_factory = CWL_REFERENCE_FACTORY  # type: ignore[misc]


def test_model_copy_validates_an_update() -> None:
    with pytest.raises(ValidationError):
        spec().model_copy(update={"artifact_inputs": []})
    with pytest.raises(ValidationError, match="explicit runtime binding"):
        spec().model_copy(update={"runtime_binding": None})


def test_node_spec_is_hashable_and_json_roundtrippable() -> None:
    declared = spec()
    rebuilt = NodeSpec.model_validate_json(declared.model_dump_json())

    assert rebuilt == declared
    assert hash(rebuilt) == hash(declared)
    assert rebuilt.contract_digest() == declared.contract_digest()


def test_the_remembered_digest_is_invisible_and_never_carried_into_an_updated_copy() -> None:
    declared = spec()
    digest = declared.contract_digest()
    fresh = spec()

    assert declared == fresh and hash(declared) == hash(fresh)
    assert declared.model_dump() == fresh.model_dump()
    assert declared.model_copy().contract_digest() == digest
    renamed = declared.model_copy(
        update={"presentation": declared.presentation.model_copy(update={"display_name": "Sort reads"})}
    )
    assert renamed.contract_digest() != digest
    assert renamed.contract_digest() == NodeSpec.model_validate_json(renamed.model_dump_json()).contract_digest()


def test_json_dump_contains_only_declared_contract_state() -> None:
    dumped = json.loads(spec().model_dump_json())

    assert tuple(dumped) == (
        "identity",
        "presentation",
        "artifact_inputs",
        "value_inputs",
        "parameters",
        "outputs",
        "environment",
        "execution_kind",
        "execution_factory",
        "runtime_binding",
        "cwl_invocation",
    )
    assert dumped["identity"]["stable_id"] == "cwl::samtools_sort"
    assert dumped["identity"]["machine_id"] == "samtools_sort"


def test_artifact_registry_membership_is_deferred_to_the_compiler() -> None:
    declared = spec(
        artifact_inputs=(ArtifactPort(port_id="input", artifact_type="unregistered.custom.type", cardinality=Cardinality.ONE),),
        outputs=(
            OutputSpec(
                port_id="output",
                artifact_type="unregistered.custom.type",
                collector=ExactCollector(relative_path="result.bin"),
            ),
        ),
    )

    assert declared.artifact_inputs[0].artifact_type == "unregistered.custom.type"
    assert declared.outputs[0].artifact_type == "unregistered.custom.type"


def test_model_module_is_declarative_and_has_no_import_or_execution_side_effects() -> None:
    path = Path("bionodulo/nodes/contract/model.py")
    tree = ast.parse(path.read_text(encoding="utf-8"))
    forbidden_import_roots = {"aiohttp", "httpx", "importlib", "requests", "subprocess", "urllib"}
    forbidden_calls = {"__import__", "compile", "eval", "exec", "open"}

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(alias.name.split(".", 1)[0] not in forbidden_import_roots for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            assert node.module.split(".", 1)[0] not in forbidden_import_roots
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden_calls
