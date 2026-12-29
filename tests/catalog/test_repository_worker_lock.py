from __future__ import annotations

import tomllib
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name
from packaging.version import Version

from bionodulo.nodes.contract._package_identity import parse_pypi_wheel_tags
from bionodulo.nodes.contract.environments import _wheel_tag_matches_python
from tests.support.pixi_lock_guard import NativePackage, validate_pixi_lock


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BOTO3_STACK = frozenset(
    {"boto3", "botocore", "jmespath", "python-dateutil", "s3transfer", "six", "urllib3"}
)
ENVIRONMENT_NAMES = ("default", "worker")
RESOLVER_PLATFORMS = ("linux-64", "linux-aarch64")
BOTO3_CONTEXTS = tuple(
    (environment_name, resolver_platform)
    for environment_name in ENVIRONMENT_NAMES
    for resolver_platform in RESOLVER_PLATFORMS
)
TARGET_MACHINE = {"linux-64": "x86_64", "linux-aarch64": "aarch64"}
UNAVAILABLE_TARGET_MARKERS = ("platform_release", "platform_version")


def _manifest_pypi_spec(name: str) -> SpecifierSet:
    manifest = tomllib.loads((REPOSITORY_ROOT / "pixi.toml").read_text(encoding="utf-8"))
    spec = manifest["pypi-dependencies"][name]
    assert isinstance(spec, str), f"pixi.toml must pin {name} with a plain version specifier"
    return SpecifierSet(spec)


def _selected_python_version(
    selected: tuple[NativePackage, ...],
    *,
    resolver_platform: str,
) -> Version:
    python_records = [
        item
        for item in selected
        if item.kind == "conda" and canonicalize_name(item.name) == "python"
    ]
    assert len(python_records) == 1, "selected context must contain exactly one Python runtime"
    python_record = python_records[0]
    assert python_record.subdir == resolver_platform
    assert python_record.build is not None and python_record.build.endswith("_cpython")

    python_version = Version(python_record.version)
    assert len(python_version.release) >= 2
    return python_version


def _wheel_is_architecture_neutral_and_python_compatible(
    filename: str,
    *,
    python_version: Version,
) -> bool:
    release = python_version.release
    assert len(release) >= 2
    runtime_version = (release[0], release[1])
    return any(
        tag_platform == "any" and _wheel_tag_matches_python(interpreter, abi, runtime_version)
        for interpreter, abi, tag_platform in parse_pypi_wheel_tags(filename)
    )


def _marker_environment(python_version: Version, *, resolver_platform: str) -> dict[str, str]:
    return {
        "implementation_name": "cpython",
        "implementation_version": str(python_version),
        "os_name": "posix",
        "platform_machine": TARGET_MACHINE[resolver_platform],
        "platform_release": "",
        "platform_system": "Linux",
        "platform_version": "",
        "python_full_version": str(python_version),
        "platform_python_implementation": "CPython",
        "python_version": ".".join(str(part) for part in python_version.release[:2]),
        "sys_platform": "linux",
        "extra": "",
    }


def _selected_pypi_by_name(
    selected: tuple[NativePackage, ...],
) -> dict[str, NativePackage]:
    records = [item for item in selected if item.kind == "pypi"]
    normalized_names = [canonicalize_name(item.name) for item in records]
    assert len(normalized_names) == len(
        set(normalized_names)
    ), "selected lock contains a duplicate normalized PyPI name"
    return dict(zip(normalized_names, records, strict=True))


def _requirement_is_active(requirement: Requirement, marker_environment: dict[str, str]) -> bool:
    if requirement.marker is None:
        return True
    marker_text = str(requirement.marker)
    assert not any(name in marker_text for name in UNAVAILABLE_TARGET_MARKERS), (
        "boto3 dependency marker uses target values unavailable from pixi.lock"
    )
    return requirement.marker.evaluate(environment=marker_environment)


def _active_pypi_dependency_closure(
    selected_pypi: dict[str, NativePackage],
    *,
    marker_environment: dict[str, str],
    python_version: Version,
    root: str = "boto3",
) -> frozenset[str]:
    pending = [root]
    active: set[str] = set()
    while pending:
        name = pending.pop()
        if name in active:
            continue
        package = selected_pypi.get(name)
        assert package is not None, f"active {root} dependency {name!r} is missing from selected lock"
        active.add(name)
        if package.requires_python is not None:
            requires_python = SpecifierSet(package.requires_python)
            assert python_version in requires_python, (
                f"selected Python {python_version} does not satisfy requires_python "
                f"{requires_python} for {name}"
            )
        for requirement_text in package.requires_dist:
            requirement = Requirement(requirement_text)
            if not _requirement_is_active(requirement, marker_environment):
                continue
            assert requirement.url is None, "active direct-URL requirement cannot be validated without fetching"
            assert not requirement.extras, f"active {root} dependency extras require solver semantics"
            dependency_name = canonicalize_name(requirement.name)
            dependency = selected_pypi.get(dependency_name)
            assert dependency is not None, (
                f"active {root} dependency {dependency_name!r} is missing from selected lock"
            )
            dependency_version = Version(dependency.version)
            assert not dependency_version.is_prerelease, (
                "active boto3 dependency prerelease requires resolver selection semantics"
            )
            assert dependency_version in requirement.specifier, (
                f"selected {dependency_name} {dependency_version} does not satisfy active requirement "
                f"{requirement.specifier}"
            )
            pending.append(dependency_name)
    return frozenset(active)


def _assert_universal_boto3_stack(lock_content: bytes) -> None:
    context_identities: dict[tuple[str, str], dict[str, tuple[str, str]]] = {}
    for environment_name, resolver_platform in BOTO3_CONTEXTS:
        selected = validate_pixi_lock(
            lock_content,
            environment_name=environment_name,
            resolver_platform=resolver_platform,
        )
        selected_pypi = _selected_pypi_by_name(selected)
        python_version = _selected_python_version(selected, resolver_platform=resolver_platform)
        closure = _active_pypi_dependency_closure(
            selected_pypi,
            marker_environment=_marker_environment(
                python_version,
                resolver_platform=resolver_platform,
            ),
            python_version=python_version,
        )
        assert closure == BOTO3_STACK, "active boto3 dependency closure must be exactly seven packages"
        stack = {name: selected_pypi[name] for name in sorted(closure)}
        assert Version(stack["boto3"].version) in _manifest_pypi_spec("boto3")
        assert "awscrt" not in selected_pypi
        assert all(
            _wheel_is_architecture_neutral_and_python_compatible(
                item.filename,
                python_version=python_version,
            )
            for item in stack.values()
        ), (
            "boto3 stack artifacts must be architecture-neutral wheels compatible with locked Python "
            f"{python_version}"
        )
        context_identities[(environment_name, resolver_platform)] = {
            name: (item.url, item.sha256) for name, item in stack.items()
        }

    universal_identity = context_identities[BOTO3_CONTEXTS[0]]
    assert context_identities == {
        context: universal_identity for context in BOTO3_CONTEXTS
    }, "boto3 stack URL/SHA identities must match across every lock context"


def _assert_worker_semantic_runtime(lock_content: bytes, resolver_platform: str) -> None:
    selected = validate_pixi_lock(
        lock_content, environment_name="worker", resolver_platform=resolver_platform,
    )
    selected_pypi = _selected_pypi_by_name(selected)
    python_version = _selected_python_version(selected, resolver_platform=resolver_platform)
    closure = _active_pypi_dependency_closure(
        selected_pypi,
        marker_environment=_marker_environment(python_version, resolver_platform=resolver_platform),
        python_version=python_version,
        root="pydantic",
    )
    assert {"pydantic", "pydantic-core"} <= closure
    assert Version(selected_pypi["pydantic"].version) in _manifest_pypi_spec("pydantic")


def test_worker_manifest_declares_bounded_boto3_runtime() -> None:
    operators = {specifier.operator for specifier in _manifest_pypi_spec("boto3")}

    assert operators & {">=", ">"}, "boto3 needs a lower bound in pixi.toml"
    assert operators & {"<", "<="}, "boto3 needs an upper bound in pixi.toml"


def test_worker_manifest_declares_pydantic_for_executor_semantic_checks() -> None:
    assert _manifest_pypi_spec("pydantic")


@pytest.mark.parametrize("resolver_platform", RESOLVER_PLATFORMS)
def test_worker_lock_contains_semantic_validation_runtime(resolver_platform: str) -> None:
    # Do not import an ambient Pydantic from the test/server environment: check
    # the exact worker selection and all active transitive version constraints.
    _assert_worker_semantic_runtime((REPOSITORY_ROOT / "pixi.lock").read_bytes(), resolver_platform)


def test_repository_lock_contains_one_universal_boto3_stack() -> None:
    _assert_universal_boto3_stack((REPOSITORY_ROOT / "pixi.lock").read_bytes())
