"""Strict immutable node specifications and local cross-field validation."""

from __future__ import annotations

import hashlib
import re
from enum import StrEnum
from functools import cached_property
from typing import Annotated, Self

from pydantic import Field, StringConstraints, field_validator, model_validator

from bionodulo.nodes.contract._common import canonical_json_bytes, first_duplicate
from bionodulo.nodes.contract.artifacts import ArtifactId, ArtifactPort, Cardinality, _StrictFrozenModel
from bionodulo.nodes.contract.cwl import (
    CWL_ADAPTER_RESERVED_INPUT_IDS,
    CwlInputKind,
    CwlInvocation,
)
from bionodulo.nodes.contract.cwl_factories import (
    CWL_OCI_FACTORY,
    CWL_REFERENCE_FACTORY,
    DECLARATIVE_CWL_FACTORY,
)
from bionodulo.nodes.contract.cwl_reference import (
    CwlReferenceContract,
    validate_cwl_reference_environment,
)
from bionodulo.nodes.contract.cwl_oci import CwlOciContract
from bionodulo.nodes.contract.environments import (
    ContainerEnvironment,
    EnvironmentSpec,
    ExactVersion,
    PixiEnvironment,
    _validate_exact_version,
    _validate_oci_reference,
)
from bionodulo.nodes.contract.outputs import ConditionalCollector, OutputSpec
from bionodulo.nodes.contract.parameters import ParameterSpec, ValueKind, ValuePort


MACHINE_ID_PATTERN = r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$"
SEMVER_PATTERN = (
    r"^(?:0|[1-9][0-9]*)\."
    r"(?:0|[1-9][0-9]*)\."
    r"(?:0|[1-9][0-9]*)"
    r"(?:-(?:"
    r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*))*"
    r"))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)

_MACHINE_ID_RE = re.compile(MACHINE_ID_PATTERN)
_SEMVER_RE = re.compile(SEMVER_PATTERN)
_FACTORY_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+:"
    r"[A-Za-z_][A-Za-z0-9_]*$"
)
_MAX_ID_LENGTH = 128
_MAX_TEXT_LENGTH = 2_048
StableId = Annotated[str, StringConstraints(min_length=1, max_length=_MAX_ID_LENGTH)]
MachineId = Annotated[str, StringConstraints(min_length=1, max_length=_MAX_ID_LENGTH)]
SemVer = Annotated[str, StringConstraints(min_length=5, max_length=_MAX_ID_LENGTH)]
PresentationText = Annotated[
    str,
    StringConstraints(min_length=1, max_length=_MAX_TEXT_LENGTH),
]
PaletteSegment = Annotated[str, StringConstraints(min_length=1, max_length=128)]
ExecutionFactory = Annotated[str, StringConstraints(min_length=3, max_length=512)]


def _validate_printable_text(
    value: str,
    *,
    label: str,
    allow_outer_whitespace: bool,
) -> str:
    if not allow_outer_whitespace and value != value.strip():
        raise ValueError(f"{label} must not have outer whitespace")
    if not all(character.isprintable() for character in value):
        raise ValueError(f"{label} must contain only printable characters")
    return value


def _validate_factory_reference(value: str) -> str:
    if _FACTORY_RE.fullmatch(value) is None:
        raise ValueError("execution factory must be an absolute module.path:symbol reference")
    module, symbol = value.split(":", 1)
    components = (*module.split("."), symbol)
    if any(component.startswith("__") or component.endswith("__") for component in components):
        raise ValueError("execution factory must not reference dunder components")
    return value


class ExecutionKind(StrEnum):
    ARGV = "argv"
    CONTAINER = "container"


class RuntimeBinding(_StrictFrozenModel):
    tool_id: ArtifactId
    tool_version: ExactVersion
    execution_kind: ExecutionKind
    execution_factory: ExecutionFactory
    package_name: ArtifactId | None = None
    probe_id: ArtifactId | None = None
    container_image: Annotated[str, StringConstraints(min_length=1, max_length=512)] | None = None

    @field_validator("tool_version")
    @classmethod
    def _validate_tool_version(cls, value: str) -> str:
        return _validate_exact_version(value)

    @field_validator("execution_factory")
    @classmethod
    def _validate_runtime_factory(cls, value: str) -> str:
        return _validate_factory_reference(value)

    @field_validator("container_image")
    @classmethod
    def _validate_container_image(cls, value: str | None) -> str | None:
        return None if value is None else _validate_oci_reference(value)

    @model_validator(mode="after")
    def _validate_single_reference(self) -> Self:
        references = (self.package_name, self.probe_id, self.container_image)
        if sum(reference is not None for reference in references) != 1:
            raise ValueError(
                "runtime binding requires exactly one package, probe, or immutable container image reference"
            )
        return self


class NodeOwnership(StrEnum):
    BIONODULO_CORE = "bionodulo_core"
    EXTERNAL_TOOL = "external_tool"
    EXTERNAL_LIBRARY = "external_library"
    EXTERNAL_PROVIDER = "external_provider"


class PortAliasScope(StrEnum):
    ARTIFACT_INPUT = "artifact_input"
    VALUE_INPUT = "value_input"
    PARAMETER = "parameter"
    OUTPUT = "output"


class PortAlias(_StrictFrozenModel):
    scope: PortAliasScope
    old_id: ArtifactId
    canonical_id: ArtifactId

    @model_validator(mode="after")
    def _validate_mapping(self) -> Self:
        if self.old_id == self.canonical_id:
            raise ValueError("port alias cannot map an ID to itself")
        return self


class NodeIdentity(_StrictFrozenModel):
    stable_id: StableId
    machine_id: MachineId
    contract_version: SemVer
    implementation_version: SemVer
    tool_id: ArtifactId | None = None
    tool_version: ExactVersion | None = None
    aliases: Annotated[tuple[StableId, ...], Field(max_length=1_024)] = ()
    port_aliases: Annotated[tuple[PortAlias, ...], Field(max_length=4_096)] = ()

    @field_validator("stable_id")
    @classmethod
    def _validate_stable_id(cls, value: str) -> str:
        return _validate_printable_text(
            value,
            label="stable ID",
            allow_outer_whitespace=True,
        )

    @field_validator("machine_id")
    @classmethod
    def _validate_machine_id(cls, value: str) -> str:
        if _MACHINE_ID_RE.fullmatch(value) is None:
            raise ValueError(f"machine ID must match {MACHINE_ID_PATTERN}")
        return value

    @field_validator("contract_version", "implementation_version")
    @classmethod
    def _validate_semver(cls, value: str) -> str:
        if _SEMVER_RE.fullmatch(value) is None:
            raise ValueError("version must be a strict semantic version")
        return value

    @field_validator("tool_version")
    @classmethod
    def _validate_tool_version(cls, value: str | None) -> str | None:
        return None if value is None else _validate_exact_version(value)

    @field_validator("aliases")
    @classmethod
    def _validate_alias_text(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            _validate_printable_text(
                value,
                label="identity alias",
                allow_outer_whitespace=True,
            )
        return values

    @model_validator(mode="after")
    def _validate_identity(self) -> Self:
        if (self.tool_id is None) != (self.tool_version is None):
            raise ValueError("tool identity requires both tool ID and exact tool version")

        if len(set(self.aliases)) != len(self.aliases):
            raise ValueError("identity aliases must be unique")
        if self.stable_id in self.aliases:
            raise ValueError("identity alias cannot equal the stable ID")

        seen_port_aliases: set[tuple[PortAliasScope, str]] = set()
        for alias in self.port_aliases:
            key = (alias.scope, alias.old_id)
            if key in seen_port_aliases:
                raise ValueError(f"port alias is ambiguous in {alias.scope.value}: {alias.old_id}")
            seen_port_aliases.add(key)
        return self


class NodePresentation(_StrictFrozenModel):
    display_name: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    description: PresentationText
    palette_path: Annotated[
        tuple[PaletteSegment, ...],
        Field(min_length=1, max_length=16),
    ]
    domain_tags: Annotated[tuple[ArtifactId, ...], Field(min_length=1, max_length=64)]
    operation_kind: ArtifactId
    owner: NodeOwnership
    tool_family: ArtifactId | None = None
    provider: ArtifactId | None = None

    @field_validator("display_name", "description")
    @classmethod
    def _validate_human_text(cls, value: str, info: object) -> str:
        label = getattr(info, "field_name", "presentation text").replace("_", " ")
        return _validate_printable_text(
            value,
            label=label,
            allow_outer_whitespace=False,
        )

    @field_validator("palette_path")
    @classmethod
    def _validate_palette_path(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        for value in values:
            _validate_printable_text(
                value,
                label="palette path segment",
                allow_outer_whitespace=False,
            )
        return values

    @model_validator(mode="after")
    def _validate_metadata(self) -> Self:
        if len(set(self.domain_tags)) != len(self.domain_tags):
            raise ValueError("domain tags must be unique")
        if (
            self.owner
            in (
                NodeOwnership.EXTERNAL_TOOL,
                NodeOwnership.EXTERNAL_LIBRARY,
            )
            and self.tool_family is None
        ):
            raise ValueError("external tool or library ownership requires tool family metadata")
        if self.owner is NodeOwnership.EXTERNAL_PROVIDER and self.provider is None:
            raise ValueError("external provider ownership requires provider metadata")
        return self


class NodeSpec(_StrictFrozenModel):
    """The typed contract of one node imported from a CWL descriptor."""

    identity: NodeIdentity
    presentation: NodePresentation
    artifact_inputs: Annotated[tuple[ArtifactPort, ...], Field(max_length=1_024)] = ()
    value_inputs: Annotated[tuple[ValuePort, ...], Field(max_length=1_024)] = ()
    parameters: Annotated[tuple[ParameterSpec, ...], Field(max_length=1_024)] = ()
    outputs: Annotated[tuple[OutputSpec, ...], Field(max_length=1_024)] = ()
    environment: EnvironmentSpec | None = None
    execution_kind: ExecutionKind
    execution_factory: ExecutionFactory
    runtime_binding: RuntimeBinding | None = None
    cwl_invocation: CwlInvocation | None = Field(default=None, exclude_if=lambda value: value is None)
    cwl_reference: CwlReferenceContract | None = Field(default=None, exclude_if=lambda value: value is None)
    cwl_oci: CwlOciContract | None = Field(default=None, exclude_if=lambda value: value is None)

    @field_validator("execution_factory")
    @classmethod
    def _validate_execution_factory(cls, value: str) -> str:
        return _validate_factory_reference(value)

    @model_validator(mode="after")
    def _validate_composition(self) -> Self:
        self._validate_input_and_output_ids()
        self._validate_cwl_invocation()
        self._validate_cwl_reference()
        self._validate_cwl_oci()
        self._validate_port_aliases()
        self._validate_execution_environment()
        self._validate_tool_identity()
        self._validate_runtime_binding()
        return self

    def contract_projection(self) -> dict[str, object]:
        projection: dict[str, object] = {
            "identity": self.identity.model_dump(mode="json", round_trip=True),
            "presentation": self.presentation.model_dump(mode="json", round_trip=True),
            "artifact_inputs": {
                item.port_id: item.model_dump(mode="json", round_trip=True)
                for item in sorted(self.artifact_inputs, key=lambda item: item.port_id)
            },
            "value_inputs": {
                item.port_id: item.model_dump(mode="json", round_trip=True)
                for item in sorted(self.value_inputs, key=lambda item: item.port_id)
            },
            "parameters": {
                item.parameter_id: item.model_dump(mode="json", round_trip=True)
                for item in sorted(self.parameters, key=lambda item: item.parameter_id)
            },
            # Contracts declare no secrets, but every recorded contract digest
            # hashed this key (empty for every stored node), so it stays.
            "secrets": {},
            "outputs": {
                item.port_id: item.model_dump(mode="json", round_trip=True)
                for item in sorted(self.outputs, key=lambda item: item.port_id)
            },
            "environment": (
                None if self.environment is None else self.environment.model_dump(mode="json", round_trip=True)
            ),
            "execution_kind": self.execution_kind.value,
            "execution_factory": self.execution_factory,
            "runtime_binding": (
                None if self.runtime_binding is None else self.runtime_binding.model_dump(mode="json", round_trip=True)
            ),
        }
        # Preserve every historical contract digest. Descriptor data is part of
        # the contract only for explicitly descriptor-backed nodes.
        if self.cwl_invocation is not None:
            projection["cwl_invocation"] = self.cwl_invocation.model_dump(mode="json", round_trip=True)
        if self.cwl_reference is not None:
            projection["cwl_reference"] = self.cwl_reference.model_dump(mode="json", round_trip=True)
        if self.cwl_oci is not None:
            projection["cwl_oci"] = self.cwl_oci.model_dump(mode="json", round_trip=True)
        return projection

    def contract_digest(self) -> str:
        return self._contract_digest

    # A cached_property, unlike a private attribute, takes no part in equality,
    # hashing or dumps; the spec is frozen, so the digest cannot go stale.
    @cached_property
    def _contract_digest(self) -> str:
        payload = canonical_json_bytes(self.contract_projection(), label="node contract projection")
        return "sha256:" + hashlib.sha256(payload).hexdigest()

    def _validate_input_and_output_ids(self) -> None:
        input_ids = (
            *(port.port_id for port in self.artifact_inputs),
            *(port.port_id for port in self.value_inputs),
            *(parameter.parameter_id for parameter in self.parameters),
        )
        duplicate_input = first_duplicate(input_ids)
        if duplicate_input is not None:
            raise ValueError(f"duplicate input ID: {duplicate_input}")

        output_ids = tuple(output.port_id for output in self.outputs)
        duplicate_output = first_duplicate(output_ids)
        if duplicate_output is not None:
            raise ValueError(f"duplicate output ID: {duplicate_output}")

        parameter_ids = {parameter.parameter_id for parameter in self.parameters}
        parameters_by_id = {parameter.parameter_id: parameter for parameter in self.parameters}
        for output in self.outputs:
            collector = output.collector
            if not isinstance(collector, ConditionalCollector):
                continue
            if collector.condition_key not in parameter_ids:
                raise ValueError(
                    f"conditional output {output.port_id} references missing parameter {collector.condition_key}"
                )
            parameter = parameters_by_id[collector.condition_key]
            if collector.expected_value is None:
                if parameter.kind is ValueKind.JSON:
                    if not parameter.required:
                        raise ValueError(
                            f"conditional output {output.port_id} has ambiguous null expectation for optional JSON "
                            f"parameter {collector.condition_key}"
                        )
                elif not parameter.required and not parameter.has_default:
                    continue
            try:
                parameter.check_value(collector.expected_value)
            except ValueError as error:
                raise ValueError(
                    f"conditional output {output.port_id} expected value is unreachable by parameter "
                    f"{collector.condition_key}"
                ) from error

    def _validate_cwl_invocation(self) -> None:
        invocation = self.cwl_invocation
        if invocation is None:
            return
        if self.execution_factory != DECLARATIVE_CWL_FACTORY:
            raise ValueError("CWL invocation requires the shared declarative CWL execution factory")
        if self.execution_kind not in (ExecutionKind.ARGV, ExecutionKind.CONTAINER):
            raise ValueError("CWL invocation requires argv or container execution")
        if self.value_inputs:
            raise ValueError("the native CWL profile does not support value inputs")

        artifact_inputs = {port.port_id: port for port in self.artifact_inputs}
        parameters = {parameter.parameter_id: parameter for parameter in self.parameters}
        declared_ids = set(artifact_inputs) | set(parameters)
        reserved = sorted(declared_ids & CWL_ADAPTER_RESERVED_INPUT_IDS)
        if reserved:
            raise ValueError(f"CWL input IDs are reserved by the execution adapter: {reserved}")
        binding_ids = {binding.input_id for binding in invocation.input_bindings}
        if not binding_ids <= declared_ids:
            unknown = sorted(binding_ids - declared_ids)
            raise ValueError(f"CWL invocation contains undeclared input bindings: {unknown}")
        parameter_kinds = {
            CwlInputKind.STRING: ValueKind.STRING,
            CwlInputKind.INTEGER: ValueKind.INTEGER,
            CwlInputKind.NUMBER: ValueKind.NUMBER,
            CwlInputKind.BOOLEAN: ValueKind.BOOLEAN,
        }
        for binding in invocation.input_bindings:
            if binding.kind is CwlInputKind.FILE:
                port = artifact_inputs.get(binding.input_id)
                if port is None or port.artifact_type != "artifact.file":
                    raise ValueError(f"CWL File binding {binding.input_id} requires artifact.file input")
                expected = Cardinality.ONE if binding.required else Cardinality.OPTIONAL_ONE
                if port.cardinality is not expected:
                    raise ValueError(f"CWL File binding {binding.input_id} has inconsistent cardinality")
                continue
            parameter = parameters.get(binding.input_id)
            if parameter is None or parameter.kind is not parameter_kinds[binding.kind]:
                raise ValueError(f"CWL scalar binding {binding.input_id} has inconsistent parameter kind")
            if (
                parameter.required != binding.required
                or parameter.has_default != binding.has_default
                or parameter.default != binding.default
            ):
                raise ValueError(f"CWL scalar binding {binding.input_id} has inconsistent default or requiredness")
        if not self.outputs:
            raise ValueError("CWL invocation requires at least one declared output")

    def _validate_cwl_reference(self) -> None:
        reference = self.cwl_reference
        if reference is None:
            return
        if self.cwl_invocation is not None:
            raise ValueError("a node cannot combine native and reference-engine CWL contracts")
        if self.execution_factory != CWL_REFERENCE_FACTORY or self.execution_kind is not ExecutionKind.ARGV:
            raise ValueError("CWL reference contract requires the shared argv reference-engine factory")
        if self.value_inputs:
            raise ValueError("CWL reference contract does not support value inputs")
        if self.runtime_binding is None or self.runtime_binding.package_name != reference.primary_package:
            raise ValueError("CWL reference runtime binding must name its primary locked package")
        if self.identity.tool_version is None:
            raise ValueError("CWL reference contract requires an exact primary package version")
        if self.environment is None:
            raise ValueError("CWL reference contract requires a locked execution environment")
        validate_cwl_reference_environment(
            self.environment,
            primary_package=reference.primary_package,
            primary_package_version=self.identity.tool_version,
        )

        artifacts = {item.port_id: item for item in self.artifact_inputs}
        parameters = {item.parameter_id: item for item in self.parameters}
        outputs = {item.port_id: item for item in self.outputs}
        mapped_inputs = {item.port_id: item for item in reference.input_mappings}
        mapped_outputs = {item.port_id: item for item in reference.output_mappings}
        if set(mapped_inputs) != set(artifacts) | set(parameters):
            raise ValueError("CWL reference input mappings must exactly cover declared inputs")
        if set(mapped_outputs) != set(outputs):
            raise ValueError("CWL reference output mappings must exactly cover declared outputs")
        for port_id, mapping in mapped_inputs.items():
            if mapping.kind in {"file", "directory"}:
                port = artifacts.get(port_id)
                expected_artifact_type = f"artifact.{mapping.kind}"
                if port is None or port.artifact_type != expected_artifact_type:
                    raise ValueError(
                        f"CWL reference {mapping.kind} mapping {port_id} requires "
                        f"{expected_artifact_type} input"
                    )
                if mapping.array and port.cardinality is not Cardinality.MANY:
                    raise ValueError(f"CWL reference artifact array mapping {port_id} requires many cardinality")
                if not mapping.array:
                    expected = Cardinality.OPTIONAL_ONE if mapping.nullable else Cardinality.ONE
                    if port.cardinality is not expected:
                        raise ValueError(f"CWL reference File mapping {port_id} has inconsistent cardinality")
            else:
                parameter = parameters.get(port_id)
                if parameter is None:
                    raise ValueError(f"CWL reference scalar mapping {port_id} requires a parameter")
                expected_kind = {
                    "string": ValueKind.STRING,
                    "enum": ValueKind.STRING,
                    "integer": ValueKind.INTEGER,
                    "number": ValueKind.NUMBER,
                    "boolean": ValueKind.BOOLEAN,
                    "json": ValueKind.JSON,
                }[mapping.kind]
                if parameter.kind is not expected_kind:
                    raise ValueError(f"CWL reference scalar mapping {port_id} has inconsistent parameter kind")
        for port_id, output_mapping in mapped_outputs.items():
            output = outputs[port_id]
            expected = (
                Cardinality.MANY
                if output_mapping.array
                else Cardinality.OPTIONAL_ONE if output_mapping.nullable else Cardinality.ONE
            )
            expected_type = (
                f"artifact.{output_mapping.kind}"
                if output_mapping.kind in {"file", "directory"}
                else "artifact.file"
            )
            if output.artifact_type != expected_type or output.cardinality is not expected:
                raise ValueError(f"CWL reference output mapping {port_id} has inconsistent contract")

    def _validate_cwl_oci(self) -> None:
        reference = self.cwl_oci
        if reference is None:
            return
        if self.cwl_invocation is not None or self.cwl_reference is not None:
            raise ValueError("OCI CWL cannot combine with another CWL contract")
        if self.execution_factory != CWL_OCI_FACTORY:
            raise ValueError("OCI CWL requires its shared reference-engine container factory")
        if self.execution_kind is not ExecutionKind.CONTAINER or self.value_inputs:
            raise ValueError("OCI CWL requires container execution without value inputs")
        environment = self.environment
        if not isinstance(environment, ContainerEnvironment):
            raise ValueError("OCI CWL requires a locked container environment")
        if environment.image != reference.image_index or environment.platforms != (reference.platform,):
            raise ValueError("OCI CWL environment differs from source image index or platform")
        if reference.image_index != reference.image_platform:
            raise ValueError("OCI app execution of a multiarch index requires retained index-to-platform proof")
        if len(environment.image_locks) != 1 or environment.image_locks[0].image != reference.image_platform:
            raise ValueError("OCI CWL environment lacks its exact platform image lock")
        projection = reference.inspection
        if (self.artifact_inputs, self.parameters, self.outputs) != (
            projection.artifact_inputs, projection.parameters, projection.outputs,
        ):
            raise ValueError("OCI CWL ports differ from the retained descriptor projection")

    def _validate_port_aliases(self) -> None:
        declared: dict[PortAliasScope, set[str]] = {
            PortAliasScope.ARTIFACT_INPUT: {port.port_id for port in self.artifact_inputs},
            PortAliasScope.VALUE_INPUT: {port.port_id for port in self.value_inputs},
            PortAliasScope.PARAMETER: {parameter.parameter_id for parameter in self.parameters},
            PortAliasScope.OUTPUT: {output.port_id for output in self.outputs},
        }
        for alias in self.identity.port_aliases:
            scoped_ids = declared[alias.scope]
            if alias.canonical_id not in scoped_ids:
                raise ValueError(f"port alias target {alias.canonical_id} is missing from {alias.scope.value}")
            if alias.old_id in scoped_ids:
                raise ValueError(f"port alias {alias.old_id} collides with a canonical {alias.scope.value} ID")

    def _validate_execution_environment(self) -> None:
        environment = self.environment
        if environment is None:
            raise ValueError("a node contract requires a locked execution environment")
        if not environment.is_fully_locked:
            raise ValueError("declared execution environment must be fully locked")
        if self.execution_kind is ExecutionKind.ARGV:
            if not isinstance(environment, PixiEnvironment):
                raise ValueError("argv execution requires a locked package environment")
            return
        if not isinstance(environment, ContainerEnvironment):
            raise ValueError("container execution requires a container environment")

    def _validate_tool_identity(self) -> None:
        if self.identity.tool_id is None or self.identity.tool_version is None:
            raise ValueError("a node contract requires an exact tool identity")
        if self.cwl_invocation is None and self.cwl_reference is None and self.cwl_oci is None:
            raise ValueError("a node contract requires a CWL descriptor")

    def _validate_runtime_binding(self) -> None:
        binding = self.runtime_binding
        if binding is None:
            raise ValueError("a node contract requires an explicit runtime binding")
        if binding.tool_id != self.identity.tool_id or binding.tool_version != self.identity.tool_version:
            raise ValueError("runtime binding tool ID and version must match the declared identity")
        if binding.execution_kind is not self.execution_kind:
            raise ValueError("runtime binding execution kind must match the node execution kind")
        if binding.execution_factory != self.execution_factory:
            raise ValueError("runtime binding execution factory must match the node execution factory")

        environment = self.environment
        assert environment is not None
        if binding.package_name is not None:
            self._validate_package_runtime_reference(binding.package_name, binding.tool_version)
            return
        if binding.probe_id is not None:
            self._validate_probe_runtime_reference(binding.probe_id, binding.tool_version)
            return
        assert binding.container_image is not None
        if self.execution_kind is not ExecutionKind.CONTAINER or not isinstance(environment, ContainerEnvironment):
            raise ValueError("container runtime binding requires container execution and environment")
        if binding.container_image != environment.image:
            raise ValueError("container runtime binding image must equal the declared environment image")
        repository = environment.image.rsplit("@", 1)[0].rsplit("/", 1)[-1]
        if repository != self.identity.tool_id:
            raise ValueError("container runtime binding image repository must match the declared tool ID")

    def _validate_package_runtime_reference(self, package_name: str, tool_version: str) -> None:
        environment = self.environment
        if not isinstance(environment, PixiEnvironment):
            raise ValueError("package runtime binding requires a package environment")
        if self.identity.tool_id != package_name:
            raise ValueError("runtime package name must match the declared tool ID")
        request = next((item for item in environment.packages if item.name == package_name), None)
        if request is None:
            raise ValueError(f"runtime binding package {package_name} is missing from the environment")
        for lock in environment.locks:
            artifact = next((item for item in lock.artifacts if item.name == package_name), None)
            if artifact is None or artifact.version != tool_version:
                raise ValueError(
                    f"runtime binding package {package_name} must resolve to version {tool_version} in every lock"
                )

    def _validate_probe_runtime_reference(self, probe_id: str, tool_version: str) -> None:
        environment = self.environment
        assert environment is not None
        probe = next((item for item in environment.executable_probes if item.probe_id == probe_id), None)
        if probe is None:
            raise ValueError(f"runtime binding probe {probe_id} is missing from the environment")
        if probe.expected_version != tool_version:
            raise ValueError(f"runtime binding probe {probe_id} version must match the declared tool version")
        if self.execution_kind is not ExecutionKind.ARGV:
            raise ValueError("executable probe runtime binding is only valid for argv execution")
        tool_id = self.identity.tool_id
        assert tool_id is not None
        locator_name = probe.locator.rsplit("/", 1)[-1]
        if locator_name not in (tool_id, tool_id.replace("-", "_")):
            raise ValueError("runtime binding executable probe locator must match the declared tool ID")

__all__ = [
    "ExecutionKind",
    "MACHINE_ID_PATTERN",
    "NodeIdentity",
    "NodeOwnership",
    "NodePresentation",
    "NodeSpec",
    "PortAlias",
    "PortAliasScope",
    "RuntimeBinding",
    "SEMVER_PATTERN",
]
