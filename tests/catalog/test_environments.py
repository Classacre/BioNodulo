from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

import bionodulo.nodes.contract.environments as env


SHA_A = "sha256:" + "a" * 64
SHA_B = "sha256:" + "b" * 64
SHA_C = "sha256:" + "c" * 64
SHA_D = "sha256:" + "d" * 64


_ALLOWED_CONTRACT_IMPORT_MODULES = frozenset(
    {
        "__future__",
        "bionodulo.nodes.contract._common",
        "bionodulo.nodes.contract._package_identity",
        "bionodulo.nodes.contract.artifacts",
        "bionodulo.nodes.contract.environments",
        "enum",
        "hashlib",
        "ipaddress",
        "json",
        "math",
        "pydantic",
        "re",
        "typing",
        "urllib.parse",
    }
)


_PROHIBITED_CALLS = frozenset(
    {
        "__import__",
        "builtins.__import__",
        "importlib.import_module",
        "os.popen",
        "os.system",
        "shlex.join",
    }
)


_PROHIBITED_MODULE_PREFIXES = (
    "aiohttp",
    "aiodocker",
    "apptainer",
    "bionodulo.execution",
    "bionodulo.environments",
    "bionodulo.manager.runtime_installer",
    "bionodulo.nodes.base",
    "bionodulo.nodes.builtin",
    "bionodulo.nodes.command_node",
    "bionodulo.nodes.legacy",
    "bionodulo.nodes.registry",
    "bionodulo.nodes.types",
    "containerd",
    "curl_cffi",
    "docker",
    "http.client",
    "httpcore",
    "httplib2",
    "httpx",
    "kubernetes",
    "legacy",
    "podman",
    "pycurl",
    "requests",
    "shlex",
    "singularity",
    "spython",
    "subprocess",
    "urllib.request",
    "urllib3",
)


def _dotted_ast_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parent = _dotted_ast_name(node.value)
        if parent is not None:
            return f"{parent}.{node.attr}"
    return None


def _expand_ast_binding(value: str, bindings: dict[str, str]) -> str:
    first, separator, remainder = value.partition(".")
    seen: set[str] = set()
    while first in bindings and first not in seen:
        seen.add(first)
        replacement = bindings[first]
        value = replacement + (f".{remainder}" if separator else "")
        first, separator, remainder = value.partition(".")
    return value


def _is_prohibited_reference(value: str) -> bool:
    return (
        value in _PROHIBITED_CALLS
        or value == "_shell_join"
        or value.endswith("._shell_join")
        or any(value == prefix or value.startswith(prefix + ".") for prefix in _PROHIBITED_MODULE_PREFIXES)
    )


def _contract_ast_violations(source: str, *, filename: str) -> tuple[str, ...]:
    tree = ast.parse(source, filename=filename)
    bindings: dict[str, str] = {}
    violations: set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name not in _ALLOWED_CONTRACT_IMPORT_MODULES:
                    violations.add(f"{filename}:{node.lineno}: prohibited import {alias.name}")
                local_name = alias.asname or alias.name.split(".", 1)[0]
                bindings[local_name] = alias.name if alias.asname else local_name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level or module not in _ALLOWED_CONTRACT_IMPORT_MODULES:
                violations.add(f"{filename}:{node.lineno}: prohibited import {module or '<relative>'}")
            for alias in node.names:
                if alias.name == "*":
                    violations.add(f"{filename}:{node.lineno}: wildcard import")
                    continue
                bindings[alias.asname or alias.name] = f"{module}.{alias.name}"

    assignments = sorted(
        (node for node in ast.walk(tree) if isinstance(node, (ast.Assign, ast.AnnAssign, ast.NamedExpr))),
        key=lambda node: (node.lineno, node.col_offset),
    )
    for node in assignments:
        dotted = _dotted_ast_name(node.value)
        if dotted is None:
            continue
        resolved = _expand_ast_binding(dotted, bindings)
        targets = node.targets if isinstance(node, ast.Assign) else (node.target,)
        for target in targets:
            if isinstance(target, ast.Name):
                bindings[target.id] = resolved

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_shell_join":
            violations.add(f"{filename}:{node.lineno}: prohibited helper _shell_join")
        if isinstance(node, ast.Call):
            dotted = _dotted_ast_name(node.func)
            if dotted is None:
                continue
            resolved = _expand_ast_binding(dotted, bindings)
            if _is_prohibited_reference(resolved):
                violations.add(f"{filename}:{node.lineno}: prohibited call {resolved}")

    return tuple(sorted(violations))


def test_package_requirement_accepts_only_small_explicit_constraint_language() -> None:
    exact = env.PackageRequirement(name="samtools", constraint="==1.20")
    bounded = env.PackageRequirement(name="numpy", constraint=">=1.26,<3")

    assert exact.as_string() == "samtools==1.20"
    assert bounded.as_string() == "numpy>=1.26,<3"
    assert hash(exact)


def test_bounded_constraints_normalize_numeric_aliases_before_digesting() -> None:
    aliases = (
        ">=01,<02",
        ">=1,<2",
        ">=1.0,<2.0",
        ">=1.0.0,<2.0.0",
        ">=0001.000,<0002.000",
    )
    requirements = tuple(env.PackageRequirement(name="numpy", constraint=value) for value in aliases)
    environments = tuple(python_environment(packages=(f"numpy{value}",), locks=()) for value in aliases)

    assert {requirement.constraint for requirement in requirements} == {">=1,<2"}
    assert len({hash(requirement) for requirement in requirements}) == 1
    assert len({environment.environment_digest() for environment in environments}) == 1


def test_exact_pins_preserve_upstream_version_spelling() -> None:
    requirement = env.PackageRequirement(name="tool", constraint="==01.0")

    assert requirement.constraint == "==01.0"


def test_package_string_parser_accepts_exclusive_lower_bound() -> None:
    environment = python_environment(packages=("numpy>1,<2",), locks=())

    assert environment.packages[0].constraint == ">1,<2"


def test_normalized_range_uses_the_same_lock_comparator_representation() -> None:
    environment = pixi_environment(
        packages=("samtools>=01.0,<02.0",),
        locks=(platform_lock(),),
    )

    assert environment.packages[0].constraint == ">=1,<2"
    assert environment.is_fully_locked is False


@pytest.mark.parametrize(
    "constraint",
    (
        "",
        "1.20",
        "*",
        "==*",
        ">=1.0",
        "<2",
        ">=1,<1",
        ">=1,<=1",
        "~=1.2",
        "==1.2;python_version>'3'",
        "==https://example.org/a.whl",
        "==git+https://example.org/repo",
        " ==1.2",
        "==1.2 ",
        "==1.2\n",
        "==1.2$(id)",
    ),
)
def test_package_requirement_rejects_unpinned_or_unsafe_constraints(constraint: str) -> None:
    with pytest.raises(ValidationError):
        env.PackageRequirement(name="samtools", constraint=constraint)


@pytest.mark.parametrize(
    "name",
    ("", "Samtools", "-samtools", "sam tools", "sam/tools", "samtools\n", "samtools;id"),
)
def test_package_requirement_names_are_canonical(name: str) -> None:
    with pytest.raises(ValidationError):
        env.PackageRequirement(name=name, constraint="==1.20")


def test_environment_platform_wire_values_are_unambiguous() -> None:
    assert tuple(platform.value for platform in env.ExecutionPlatform) == (
        "linux/amd64",
        "linux/arm64",
    )


@pytest.mark.parametrize(
    "image",
    (
        "example.org/tools/samtools:latest",
        "example.org/tools/samtools:1.20@" + SHA_A,
        "example.org/tools/samtools@sha256:" + "A" * 64,
        "example.org/tools/samtools@sha256:abc",
        "ubuntu@" + SHA_A,
        "library/ubuntu@" + SHA_A,
        "registry..example.org/team/tool@" + SHA_A,
        "registry.-example.org/team/tool@" + SHA_A,
        "registry.example-.org/team/tool@" + SHA_A,
        "Registry.example.org/team/tool@" + SHA_A,
        "registry.example.org:05000/team/tool@" + SHA_A,
        "registry.example.org:0/team/tool@" + SHA_A,
        "registry.example.org:65536/team/tool@" + SHA_A,
        "127.000.0.1:5000/team/tool@" + SHA_A,
        "https://example.org/tools/samtools@" + SHA_A,
        "example.org/tools/../samtools@" + SHA_A,
        "example.org/tools/samtools@" + SHA_A + "?x=1",
    ),
)
def test_oci_references_reject_mutable_or_ambiguous_images(image: str) -> None:
    with pytest.raises(ValidationError):
        env.ContainerImageLock(
            platform=env.ExecutionPlatform.LINUX_AMD64,
            resolver_platform="linux-64",
            index_image="registry.example.org/tools/samtools@" + SHA_A,
            image=image,
        )


def test_oci_reference_accepts_registry_ports_and_lowercase_digest() -> None:
    lock = env.ContainerImageLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        resolver_platform="linux-64",
        index_image="registry.example.org:5000/team/tool@" + SHA_A,
        image="registry.example.org:5000/team/tool@" + SHA_A,
    )

    assert lock.image.endswith(SHA_A)
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", lock.lock_digest())


@pytest.mark.parametrize(
    "image",
    (
        "localhost/team/tool@" + SHA_A,
        "localhost:5000/team/tool@" + SHA_A,
        "127.0.0.1:5000/team/tool@" + SHA_A,
    ),
)
def test_oci_reference_accepts_explicit_canonical_local_and_ipv4_registries(
    image: str,
) -> None:
    lock = env.ContainerImageLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        resolver_platform="linux-64",
        index_image=image,
        image=image,
    )

    assert lock.image == image


def test_container_environment_roundtrips_canonical_ipv4_repository() -> None:
    image = "127.0.0.1:5000/team/tool@" + SHA_A
    platform_image = "127.0.0.1:5000/team/tool@" + SHA_B
    environment = container_environment(
        image=image,
        image_locks=(
            env.ContainerImageLock(
                platform=env.ExecutionPlatform.LINUX_AMD64,
                resolver_platform="linux-64",
                index_image=image,
                image=platform_image,
            ),
        ),
    )

    assert env.ContainerEnvironment.model_validate_json(environment.model_dump_json()) == environment


def resolver() -> env.ResolverIdentity:
    return env.ResolverIdentity(
        name="pixi",
        version="0.68.1",
        config_digest=SHA_A,
    )


def artifact(
    name: str = "samtools",
    *,
    version: str = "1.20",
    build: str = "h50ea8bc_0",
    digest: str = SHA_B,
    filename: str | None = None,
    url: str | None = None,
) -> env.CondaLockedArtifact:
    locked_filename = filename or f"{name}-{version}-{build}.conda"
    return env.CondaLockedArtifact(
        kind="conda",
        name=name,
        version=version,
        build=build,
        filename=locked_filename,
        url=url or f"https://packages.example.org/linux-64/{locked_filename}",
        sha256=digest,
        size_bytes=1234,
    )


def platform_lock(
    platform: env.ExecutionPlatform = env.ExecutionPlatform.LINUX_AMD64,
) -> env.PlatformLock:
    resolver_platform = "linux-64" if platform is env.ExecutionPlatform.LINUX_AMD64 else "linux-aarch64"
    locked = artifact(
        url=f"https://packages.example.org/{resolver_platform}/samtools-1.20-h50ea8bc_0.conda"
    )
    return env.PlatformLock(
        platform=platform,
        environment_name="alignment-tools",
        resolver_platform=resolver_platform,
        resolver=resolver(),
        native_lock_sha256=SHA_C,
        artifacts=(locked,),
    )


def pypi_artifact(
    name: str = "numpy",
    *,
    version: str = "1.26.4",
    digest: str = SHA_D,
    filename: str | None = None,
    url: str | None = None,
) -> env.PypiLockedArtifact:
    locked_filename = filename or f"{name}-{version}-cp311-cp311-manylinux_2_17_x86_64.whl"
    return env.PypiLockedArtifact(
        kind="pypi",
        name=name,
        version=version,
        filename=locked_filename,
        url=url or f"https://files.pythonhosted.org/packages/{locked_filename}",
        sha256=digest,
        size_bytes=5678,
    )


def executable_probe(probe_id: str = "samtools") -> env.ExecutableProbe:
    return env.ExecutableProbe(
        probe_id=probe_id,
        locator="bin/samtools",
        version_arguments=("--version",),
        version_line_prefix="samtools ",
        expected_version="1.20",
    )


def test_platform_lock_contains_exact_resolver_and_artifact_identity() -> None:
    lock = platform_lock()
    rebuilt = env.PlatformLock.model_validate_json(lock.model_dump_json())

    assert rebuilt == lock
    assert hash(rebuilt) == hash(lock)
    assert lock.artifacts[0].sha256 == SHA_B
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", lock.lock_digest())
    assert lock.lock_digest() == rebuilt.lock_digest()


@pytest.mark.parametrize(
    ("platform", "resolver_platform"),
    (
        (env.ExecutionPlatform.LINUX_AMD64, "linux-aarch64"),
        (env.ExecutionPlatform.LINUX_ARM64, "linux-64"),
    ),
)
def test_platform_lock_requires_exact_execution_to_resolver_platform_mapping(
    platform: env.ExecutionPlatform,
    resolver_platform: str,
) -> None:
    values = platform_lock(platform).model_dump(mode="python")
    values["resolver_platform"] = resolver_platform

    with pytest.raises(ValidationError, match="resolver platform.*platform"):
        env.PlatformLock.model_validate(values)


def test_package_environment_rejects_mixed_platform_lock_environment_names() -> None:
    arm_lock = platform_lock(env.ExecutionPlatform.LINUX_ARM64).model_copy(
        update={"environment_name": "other-environment"}
    )

    with pytest.raises(ValidationError, match="one environment_name|same environment_name"):
        pixi_environment(locks=(platform_lock(), arm_lock))


def test_platform_lock_rejects_conda_url_from_windows_subdir_on_linux() -> None:
    windows = artifact(
        url="https://packages.example.org/win-64/samtools-1.20-h50ea8bc_0.conda"
    )

    with pytest.raises(ValidationError, match="Conda.*platform|win-64"):
        platform_lock().model_copy(update={"artifacts": (windows,)})


def _python_wheel_lock(
    wheel_filename: str,
    *,
    python_version: str,
    platform: env.ExecutionPlatform = env.ExecutionPlatform.LINUX_AMD64,
) -> env.PlatformLock:
    resolver_platform = "linux-64" if platform is env.ExecutionPlatform.LINUX_AMD64 else "linux-aarch64"
    wheel = pypi_artifact(
        filename=wheel_filename,
        url=f"https://files.pythonhosted.org/packages/{wheel_filename}",
    )
    python = artifact(
        "python",
        version=python_version,
        build="h0_cpython",
        digest=SHA_C,
        url=f"https://packages.example.org/{resolver_platform}/python-{python_version}-h0_cpython.conda",
    )
    return env.PlatformLock(
        platform=platform,
        environment_name="python-analysis",
        resolver_platform=resolver_platform,
        resolver=resolver(),
        native_lock_sha256=SHA_A,
        artifacts=(wheel, python),
    )


def test_platform_lock_rejects_windows_wheel_on_linux() -> None:
    with pytest.raises(ValidationError, match="wheel.*platform|win_amd64"):
        _python_wheel_lock(
            "numpy-1.26.4-cp311-cp311-win_amd64.whl",
            python_version="3.11.9",
        )


@pytest.mark.parametrize(
    ("wheel_filename", "python_version"),
    (
        ("numpy-1.26.4-cp313-cp313-manylinux_2_17_x86_64.whl", "3.11.9"),
        ("numpy-1.26.4-cp311-cp311-manylinux_2_17_x86_64.whl", "3.13.1"),
    ),
)
def test_platform_lock_rejects_wheel_for_different_locked_python_runtime(
    wheel_filename: str,
    python_version: str,
) -> None:
    with pytest.raises(ValidationError, match="wheel.*Python|runtime"):
        _python_wheel_lock(wheel_filename, python_version=python_version)


@pytest.mark.parametrize(
    ("platform", "python_version"),
    (
        (env.ExecutionPlatform.LINUX_AMD64, "3.11.9"),
        (env.ExecutionPlatform.LINUX_ARM64, "3.13.1"),
    ),
)
def test_platform_lock_preserves_universal_wheels_for_supported_python_runtimes(
    platform: env.ExecutionPlatform,
    python_version: str,
) -> None:
    lock = _python_wheel_lock(
        "numpy-1.26.4-py3-none-any.whl",
        python_version=python_version,
        platform=platform,
    )

    assert lock.artifacts[0].filename.endswith("py3-none-any.whl")


def test_locked_artifact_union_roundtrips_by_explicit_kind() -> None:
    adapter = TypeAdapter(env.LockedArtifact)
    artifacts = (artifact(), pypi_artifact())

    rebuilt = tuple(adapter.validate_json(item.model_dump_json()) for item in artifacts)

    assert tuple(type(item) for item in rebuilt) == (
        env.CondaLockedArtifact,
        env.PypiLockedArtifact,
    )
    assert {item.kind for item in rebuilt} == {"conda", "pypi"}
    assert adapter.json_schema()["discriminator"]["propertyName"] == "kind"


@pytest.mark.parametrize("suffix", (".zip", ".whl", ".tar.gz"))
def test_conda_locked_artifact_accepts_only_conda_binary_suffixes(suffix: str) -> None:
    filename = "samtools-1.20-h50ea8bc_0" + suffix

    with pytest.raises(ValidationError, match="conda"):
        artifact(filename=filename, url=f"https://packages.example.org/linux-64/{filename}")


def test_conda_locked_artifact_accepts_legacy_tar_bz2_binary() -> None:
    filename = "samtools-1.20-h50ea8bc_0.tar.bz2"

    locked = artifact(filename=filename, url=f"https://packages.example.org/linux-64/{filename}")

    assert locked.filename == filename


@pytest.mark.parametrize(
    ("filename", "message"),
    (
        ("numpy-1.26.4.tar.gz", "wheel"),
        ("pandas-1.26.4-cp311-cp311-manylinux_2_17_x86_64.whl", "name"),
        ("numpy-1.25.0-cp311-cp311-manylinux_2_17_x86_64.whl", "version"),
        ("not-a-wheel.whl", "wheel"),
    ),
)
def test_pypi_locked_artifact_requires_matching_wheel_identity(filename: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        pypi_artifact(
            filename=filename,
            url=f"https://files.pythonhosted.org/packages/{filename}",
        )


def test_pypi_locked_artifact_rejects_invalid_normalized_project_name() -> None:
    filename = "foo_-1.0-py3-none-any.whl"

    with pytest.raises(ValidationError, match="valid Python project name"):
        pypi_artifact(
            name="foo-",
            version="1.0",
            filename=filename,
            url=f"https://files.pythonhosted.org/packages/{filename}",
        )


def test_pypi_locked_artifact_uses_pep440_wheel_version_parsing() -> None:
    filename = "epoch_pkg-1!2.0-py3-none-any.whl"

    locked = pypi_artifact(
        name="epoch-pkg",
        version="1!2.0",
        filename=filename,
        url=f"https://files.pythonhosted.org/packages/{filename}",
    )

    assert locked.name == "epoch-pkg"
    assert locked.version == "1!2.0"


@pytest.mark.parametrize("version", ("v1.26.4", " 1.26.4 ", "01.26.4", "1.26.4.0"))
def test_pypi_locked_artifact_requires_exact_canonical_pep440_version(version: str) -> None:
    filename = "numpy-1.26.4-py3-none-any.whl"

    with pytest.raises(ValidationError, match="canonical|version"):
        pypi_artifact(
            version=version,
            filename=filename,
            url=f"https://files.pythonhosted.org/packages/{filename}",
        )


@pytest.mark.parametrize(
    "url",
    (
        "git+https://example.org/repo@abc/numpy-1.26.4-py3-none-any.whl",
        "file:///tmp/numpy-1.26.4-py3-none-any.whl",
        "../numpy-1.26.4-py3-none-any.whl",
        "https://files.pythonhosted.org/packages/numpy-1.26.4-py3-none-any.whl?download=1",
        "https://files.pythonhosted.org/packages/numpy-1.26.4-py3-none-any.whl#sha256=abc",
    ),
)
def test_pypi_locked_artifact_rejects_mutable_or_noncanonical_sources(url: str) -> None:
    with pytest.raises(ValidationError):
        pypi_artifact(
            filename="numpy-1.26.4-py3-none-any.whl",
            url=url,
        )


def test_platform_lock_digest_binds_exact_environment_name() -> None:
    lock = platform_lock()
    renamed = lock.model_copy(update={"environment_name": "other-environment"})

    assert lock.environment_name == "alignment-tools"
    assert lock.lock_digest() != renamed.lock_digest()
    with pytest.raises(ValidationError, match="environment_name"):
        env.PlatformLock.model_validate(
            {key: value for key, value in lock.model_dump(mode="python").items() if key != "environment_name"}
        )


def test_platform_lock_rejects_legacy_lockfile_digest_wire_name() -> None:
    values = platform_lock().model_dump(mode="python")
    values["lockfile_sha256"] = values.pop("native_lock_sha256")

    with pytest.raises(ValidationError, match="native_lock_sha256|lockfile_sha256"):
        env.PlatformLock.model_validate(values)


def test_platform_lock_attests_resolver_output_and_transitive_artifact_closure() -> None:
    lock = env.PlatformLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        environment_name="alignment-tools",
        resolver_platform="linux-64",
        resolver=resolver(),
        native_lock_sha256=SHA_C,
        artifacts=(artifact(),),
    )
    changed_closure = lock.model_copy(update={"native_lock_sha256": SHA_D})

    assert lock.native_lock_sha256 == SHA_C
    assert lock.model_dump(mode="json")["native_lock_sha256"] == SHA_C
    assert lock.lock_digest() != changed_closure.lock_digest()
    with pytest.raises(ValidationError, match="native_lock_sha256"):
        env.PlatformLock(
            platform=env.ExecutionPlatform.LINUX_AMD64,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
            resolver=resolver(),
            artifacts=(artifact(),),
        )


@pytest.mark.parametrize(
    "url",
    (
        "http://packages.example.org/linux-64/samtools-1.20-h0.conda",
        "HTTPS://packages.example.org/linux-64/samtools-1.20-h0.conda",
        "Https://packages.example.org/linux-64/samtools-1.20-h0.conda",
        "https://user:secret@packages.example.org/linux-64/samtools-1.20-h0.conda",
        "https://packages.example.org/linux-64/samtools-1.20-h0.conda?token=secret",
        "https://packages.example.org/linux-64/samtools-1.20-h0.conda?",
        "https://packages.example.org/linux-64/samtools-1.20-h0.conda#fragment",
        "https://packages.example.org/linux-64/samtools-1.20-h0.conda#",
        "https://PACKAGES.example.org/linux-64/samtools-1.20-h0.conda",
        "https://packages.example.org:443/linux-64/samtools-1.20-h0.conda",
        "https://packages.example.org:08443/linux-64/samtools-1.20-h0.conda",
        "https://packages.example.org/linux-64/%73amtools-1.20-h0.conda",
        "https://packages.example.org/linux-64/latest.conda",
        "https://packages.example.org/linux-64/../samtools-1.20-h0.conda",
    ),
)
def test_locked_artifact_rejects_nonimmutable_or_credential_bearing_urls(url: str) -> None:
    with pytest.raises(ValidationError):
        env.CondaLockedArtifact(
            kind="conda",
            name="samtools",
            version="1.20",
            build="h0",
            filename="samtools-1.20-h0.conda",
            url=url,
            sha256=SHA_A,
            size_bytes=1,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("version", "latest"),
        ("version", ">=1.20"),
        ("build", ""),
        ("build", "*"),
        ("sha256", "a" * 64),
        ("sha256", "sha256:" + "A" * 64),
        ("size_bytes", True),
        ("size_bytes", 0),
    ),
)
def test_locked_artifact_fields_are_exact_and_strict(field: str, value: object) -> None:
    values = artifact().model_dump(mode="python")
    values[field] = value

    with pytest.raises(ValidationError):
        env.CondaLockedArtifact.model_validate(values)


def test_locked_artifact_url_basename_must_equal_explicit_filename() -> None:
    locked = artifact()

    with pytest.raises(ValidationError, match="filename"):
        locked.model_copy(update={"filename": "different-1.20-h0.conda"})


def test_platform_lock_rejects_duplicate_or_noncanonical_artifacts() -> None:
    alpha = artifact("alpha", version="1.0", build="h0")
    zeta = artifact("zeta", version="2.0", build="h1")

    with pytest.raises(ValidationError, match="canonically ordered"):
        env.PlatformLock(
            platform=env.ExecutionPlatform.LINUX_AMD64,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
            resolver=resolver(),
            native_lock_sha256=SHA_C,
            artifacts=(zeta, alpha),
        )
    with pytest.raises(ValidationError, match="unique"):
        env.PlatformLock(
            platform=env.ExecutionPlatform.LINUX_AMD64,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
            resolver=resolver(),
            native_lock_sha256=SHA_C,
            artifacts=(alpha, alpha),
        )


def test_platform_lock_rejects_artifact_digest_identity_aliases() -> None:
    first = artifact("alpha", version="1.0", build="h0", digest=SHA_A)
    second = artifact("beta", version="2.0", build="h1", digest=first.sha256)

    with pytest.raises(ValidationError, match="sha256"):
        env.PlatformLock(
            platform=env.ExecutionPlatform.LINUX_AMD64,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
            resolver=resolver(),
            native_lock_sha256=SHA_C,
            artifacts=(first, second),
        )


@pytest.mark.parametrize(
    "case",
    (
        "empty_artifacts",
        "list_artifacts",
        "bad_platform",
        "bad_resolver",
    ),
)
def test_platform_lock_copy_revalidates_nested_content(case: str) -> None:
    updates: dict[str, object]
    if case == "empty_artifacts":
        updates = {"artifacts": ()}
    elif case == "list_artifacts":
        updates = {"artifacts": [artifact()]}
    elif case == "bad_platform":
        updates = {"resolver_platform": " linux-64"}
    else:
        updates = {"resolver": {"name": "pixi", "version": "latest", "config_digest": SHA_A}}

    with pytest.raises(ValidationError):
        platform_lock().model_copy(update=updates)


def test_executable_probe_binds_a_locator_not_a_path_lookup_name() -> None:
    probe = executable_probe()

    assert probe.locator == "bin/samtools"
    assert probe.version_arguments == ("--version",)
    assert hash(probe)


def test_executable_probe_uses_a_bounded_literal_exact_version_matcher() -> None:
    probe = env.ExecutableProbe(
        probe_id="samtools",
        locator="bin/samtools",
        version_arguments=("--version",),
        version_line_prefix="samtools ",
        expected_version="1.20",
    )

    assert probe.version_line_prefix + probe.expected_version == "samtools 1.20"
    assert "expected_version_pattern" not in probe.model_dump()


@pytest.mark.parametrize(
    "version",
    (
        "1.23.1-beta",
        "1.23.1+galaxy0",
        "1.23.1.post1",
        "1.23.1rc1",
        "5.71-102.0",
        "000005845.2_ASM584v2",
    ),
)
def test_exact_versions_preserve_supported_upstream_suffix_forms(version: str) -> None:
    captured = env.ResolverIdentity(name="resolver", version=version, config_digest=SHA_A)

    assert captured.version == version


@pytest.mark.parametrize("version", ("1.x", "1..2", "1.2.x", "1.2.", "1.2-", "1.2+"))
def test_exact_versions_reject_wildcards_and_malformed_segments(version: str) -> None:
    with pytest.raises(ValidationError, match="exact upstream version"):
        env.ResolverIdentity(name="resolver", version=version, config_digest=SHA_A)


@pytest.mark.parametrize("pattern", (".*", "(a+)+$", "^$"))
def test_executable_probe_rejects_legacy_regex_matchers(pattern: str) -> None:
    with pytest.raises(ValidationError):
        env.ExecutableProbe(
            probe_id="samtools",
            locator="bin/samtools",
            version_arguments=("--version",),
            expected_version_pattern=pattern,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("locator", "samtools"),
        ("locator", "/bin/samtools"),
        ("locator", "/usr/bin/python"),
        ("locator", "../bin/samtools"),
        ("locator", "bin\\samtools"),
        ("locator", "bin//samtools"),
        ("locator", "bin/samtools\x00"),
        ("version_arguments", ()),
        ("version_arguments", ["--version"]),
        ("version_arguments", ("--version\x00",)),
        ("version_line_prefix", ""),
        ("version_line_prefix", "samtools\n"),
        ("expected_version", ""),
        ("expected_version", "latest"),
    ),
)
def test_executable_probe_rejects_path_fallback_and_unbounded_probe_data(
    field: str,
    value: object,
) -> None:
    values = executable_probe().model_dump(mode="python")
    values[field] = value

    with pytest.raises(ValidationError):
        env.ExecutableProbe.model_validate(values)


def test_import_and_r_package_probes_are_typed_and_versioned() -> None:
    python_probe = env.ImportProbe(
        probe_id="numpy",
        module="numpy.linalg",
        expected_version="1.26.4",
    )
    r_probe = env.RPackageProbe(
        probe_id="deseq2",
        package="DESeq2",
        expected_version="1.42.0",
    )

    assert python_probe.module == "numpy.linalg"
    assert r_probe.package == "DESeq2"


@pytest.mark.parametrize("module", ("", ".numpy", "numpy..linalg", "../numpy", "numpy module", "numpy\n"))
def test_import_probe_rejects_traversal_or_control_characters(module: str) -> None:
    with pytest.raises(ValidationError):
        env.ImportProbe(
            probe_id="numpy",
            module=module,
            expected_version="1.26.4",
        )


def pixi_environment(**updates: object) -> env.PixiEnvironment:
    values: dict[str, object] = {
        "environment_id": "alignment-tools",
        "packages": ("samtools==1.20",),
        "channels": ("https://conda.anaconda.org/bioconda",),
        "platforms": (
            env.ExecutionPlatform.LINUX_AMD64,
            env.ExecutionPlatform.LINUX_ARM64,
        ),
        "locks": (platform_lock(),),
        "executable_probes": (executable_probe(),),
        "import_probes": (),
    }
    values.update(updates)
    return env.PixiEnvironment(**values)


def python_environment(**updates: object) -> env.PythonEnvironment:
    values: dict[str, object] = {
        "environment_id": "python-analysis",
        "python_version": ">=3.11,<3.13",
        "packages": ("numpy==1.26.4",),
        "indexes": ("https://pypi.org/simple",),
        "platforms": (env.ExecutionPlatform.LINUX_AMD64,),
        "locks": (),
        "executable_probes": (executable_probe("python"),),
        "import_probes": (
            env.ImportProbe(
                probe_id="numpy",
                module="numpy",
                expected_version="1.26.4",
            ),
        ),
    }
    values.update(updates)
    return env.PythonEnvironment(**values)


def r_environment(**updates: object) -> env.REnvironment:
    values: dict[str, object] = {
        "environment_id": "r-analysis",
        "r_version": "==4.3.3",
        "packages": ("deseq2==1.42.0",),
        "repositories": ("https://cran.r-project.org/src/contrib",),
        "platforms": (env.ExecutionPlatform.LINUX_AMD64,),
        "locks": (),
        "executable_probes": (executable_probe("rscript"),),
        "package_probes": (
            env.RPackageProbe(
                probe_id="deseq2",
                package="DESeq2",
                expected_version="1.42.0",
            ),
        ),
    }
    values.update(updates)
    return env.REnvironment(**values)


def container_environment(**updates: object) -> env.ContainerEnvironment:
    values: dict[str, object] = {
        "environment_id": "container-tools",
        "image": "registry.example.org/tools/samtools@" + SHA_A,
        "platforms": (env.ExecutionPlatform.LINUX_AMD64,),
        "image_locks": (
            env.ContainerImageLock(
                platform=env.ExecutionPlatform.LINUX_AMD64,
                resolver_platform="linux-64",
                index_image="registry.example.org/tools/samtools@" + SHA_A,
                image="registry.example.org/tools/samtools@" + SHA_B,
            ),
        ),
        "executable_probes": (executable_probe(),),
    }
    values.update(updates)
    return env.ContainerEnvironment(**values)


@pytest.mark.parametrize(
    "factory",
    (pixi_environment, python_environment, r_environment, container_environment),
)
def test_every_environment_variant_is_frozen_hashable_and_json_roundtrippable(
    factory: object,
) -> None:
    environment = factory()
    rebuilt = TypeAdapter(env.EnvironmentSpec).validate_json(environment.model_dump_json())

    assert rebuilt == environment
    assert hash(rebuilt) == hash(environment)
    assert rebuilt.environment_digest() == environment.environment_digest()
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", environment.environment_digest())
    with pytest.raises(ValidationError, match="frozen_instance"):
        environment.environment_id = "changed"


def test_environment_union_discriminator_selects_all_four_variants() -> None:
    adapter = TypeAdapter(env.EnvironmentSpec)
    variants = (
        pixi_environment(),
        python_environment(),
        r_environment(),
        container_environment(),
    )

    rebuilt = tuple(adapter.validate_json(item.model_dump_json()) for item in variants)

    assert tuple(type(item) for item in rebuilt) == tuple(type(item) for item in variants)
    schema = adapter.json_schema()
    assert schema["discriminator"]["propertyName"] == "kind"


def test_pixi_parses_pinned_strings_but_rejects_bare_packages() -> None:
    environment = pixi_environment(
        packages=("bcftools>=1.19,<2", "samtools==1.20"),
        locks=(),
    )

    assert tuple(package.as_string() for package in environment.packages) == (
        "bcftools>=1.19,<2",
        "samtools==1.20",
    )
    with pytest.raises(ValidationError):
        pixi_environment(packages=("samtools",))


@pytest.mark.parametrize(
    ("factory", "field", "value"),
    (
        (pixi_environment, "platforms", ()),
        (
            pixi_environment,
            "platforms",
            (env.ExecutionPlatform.LINUX_ARM64, env.ExecutionPlatform.LINUX_AMD64),
        ),
        (
            pixi_environment,
            "platforms",
            (env.ExecutionPlatform.LINUX_AMD64, env.ExecutionPlatform.LINUX_AMD64),
        ),
        (pixi_environment, "packages", ("samtools==1.20", "samtools==1.21")),
        (
            pixi_environment,
            "channels",
            ("https://conda.anaconda.org/bioconda", "https://conda.anaconda.org/bioconda"),
        ),
        (python_environment, "python_version", ">=3.11"),
        (r_environment, "r_version", "latest"),
        (container_environment, "image", "registry.example.org/tools/samtools:latest"),
    ),
)
def test_environment_variants_reject_ambiguous_or_duplicate_declarations(
    factory: object,
    field: str,
    value: object,
) -> None:
    with pytest.raises(ValidationError):
        factory(**{field: value})


@pytest.mark.parametrize(
    "url",
    (
        "http://pypi.org/simple",
        "HTTPS://pypi.org/simple",
        "Https://pypi.org/simple",
        "https://user:secret@pypi.org/simple",
        "https://pypi.org/simple?token=secret",
        "https://pypi.org/simple?",
        "https://pypi.org/simple#fragment",
        "https://pypi.org/simple#",
        "https://PYPI.org/simple",
        "https://pypi.org:443/simple",
        "https://pypi.org:08443/simple",
        "https://pypi.org/%73imple",
        "https://pypi.org/simple path",
        "https://pypi.org",
        "https://pypi.org//simple",
    ),
)
def test_package_repository_urls_are_https_and_credential_free(url: str) -> None:
    with pytest.raises(ValidationError):
        python_environment(indexes=(url,))


@pytest.mark.parametrize(
    ("factory", "field"),
    (
        (pixi_environment, "channels"),
        (python_environment, "indexes"),
        (r_environment, "repositories"),
    ),
)
def test_package_environment_variants_share_canonical_url_rules(
    factory: object,
    field: str,
) -> None:
    canonical = factory(**{field: ("https://repo.example.org:8443/",)})

    assert (
        canonical.environment_digest()
        == type(canonical).model_validate_json(canonical.model_dump_json()).environment_digest()
    )
    for alias in (
        "HTTPS://repo.example.org:8443/",
        "https://repo.example.org:08443/",
        "https://repo.example.org:8443",
        "https://repo.example.org:8443/?",
        "https://repo.example.org:8443/#",
    ):
        with pytest.raises(ValidationError):
            factory(**{field: (alias,)})


def test_locked_artifact_accepts_canonical_nondefault_port_url() -> None:
    locked = artifact().model_copy(
        update={"url": "https://packages.example.org:8443/linux-64/samtools-1.20-h50ea8bc_0.conda"}
    )

    assert locked.url.startswith("https://packages.example.org:8443/")


def test_locks_may_be_absent_or_partial_without_claiming_full_resolution() -> None:
    unlocked = pixi_environment(locks=())
    partial = pixi_environment(locks=(platform_lock(),))
    arm_lock = platform_lock(env.ExecutionPlatform.LINUX_ARM64)
    fully_locked = pixi_environment(locks=(platform_lock(), arm_lock))

    assert unlocked.is_fully_locked is False
    assert partial.is_fully_locked is False
    assert fully_locked.is_fully_locked is True


@pytest.mark.parametrize(
    ("factory", "package_name", "package_version"),
    (
        (python_environment, "numpy", "1.26.4"),
        (r_environment, "deseq2", "1.42.0"),
    ),
)
def test_present_language_locks_require_the_canonical_runtime_artifact(
    factory: object,
    package_name: str,
    package_version: str,
) -> None:
    lock = env.PlatformLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        environment_name="python-analysis",
        resolver_platform="linux-64",
        resolver=resolver(),
        native_lock_sha256=SHA_A,
        artifacts=(artifact(package_name, version=package_version, build="h0"),),
    )

    with pytest.raises(ValidationError, match="runtime"):
        factory(locks=(lock,))


@pytest.mark.parametrize(
    ("factory", "runtime_name", "runtime_version", "package_name", "package_version"),
    (
        (python_environment, "python", "3.10.14", "numpy", "1.26.4"),
        (r_environment, "r-base", "4.2.3", "deseq2", "1.42.0"),
    ),
)
def test_language_runtime_artifact_must_satisfy_the_declared_version(
    factory: object,
    runtime_name: str,
    runtime_version: str,
    package_name: str,
    package_version: str,
) -> None:
    artifacts = tuple(
        sorted(
            (
                artifact(package_name, version=package_version, build="h0", digest=SHA_C),
                artifact(runtime_name, version=runtime_version, build="h1", digest=SHA_D),
            ),
            key=lambda item: item.name,
        )
    )
    lock = env.PlatformLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        environment_name="python-analysis" if runtime_name == "python" else "r-analysis",
        resolver_platform="linux-64",
        resolver=resolver(),
        native_lock_sha256=SHA_A,
        artifacts=artifacts,
    )

    with pytest.raises(ValidationError, match="runtime"):
        factory(locks=(lock,))


def test_python_runtime_lock_attests_closure_without_claiming_missing_platforms() -> None:
    artifacts = (
        artifact("numpy", version="1.26.4", build="h0", digest=SHA_C),
        artifact("python", version="3.11.9", build="h1", digest=SHA_D),
    )
    lock = env.PlatformLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        environment_name="python-analysis",
        resolver_platform="linux-64",
        resolver=resolver(),
        native_lock_sha256=SHA_A,
        artifacts=artifacts,
    )
    partial = python_environment(
        platforms=(env.ExecutionPlatform.LINUX_AMD64, env.ExecutionPlatform.LINUX_ARM64),
        locks=(lock,),
    )

    assert partial.is_fully_locked is False
    assert partial.locks[0].native_lock_sha256 == SHA_A
    assert (
        partial.environment_digest()
        == env.PythonEnvironment.model_validate_json(partial.model_dump_json()).environment_digest()
    )


@pytest.mark.parametrize(
    ("name", "version", "build"),
    (
        ("unrelated", "1.0", "h0"),
        ("samtools", "1.19", "h0"),
    ),
)
def test_lock_inventory_must_resolve_every_direct_package_request(
    name: str,
    version: str,
    build: str,
) -> None:
    locked_artifact = artifact(name, version=version, build=build)
    incomplete = env.PlatformLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        environment_name="alignment-tools",
        resolver_platform="linux-64",
        resolver=resolver(),
        native_lock_sha256=SHA_A,
        artifacts=(locked_artifact,),
    )

    with pytest.raises(ValidationError, match="package request"):
        pixi_environment(locks=(incomplete,))


def test_locks_are_unique_sorted_and_cover_only_declared_platforms() -> None:
    amd = platform_lock()
    arm = platform_lock(env.ExecutionPlatform.LINUX_ARM64)

    with pytest.raises(ValidationError, match="canonically ordered"):
        pixi_environment(locks=(arm, amd))
    with pytest.raises(ValidationError, match="unique"):
        pixi_environment(locks=(amd, amd))
    with pytest.raises(ValidationError, match="declared"):
        python_environment(locks=(arm,))


def test_container_platform_image_locks_have_the_same_full_lock_semantics() -> None:
    unlocked = container_environment(image_locks=())
    full = container_environment()

    assert unlocked.is_fully_locked is False
    assert full.is_fully_locked is True
    with pytest.raises(ValidationError, match="unique"):
        container_environment(image_locks=(full.image_locks[0], full.image_locks[0]))


def test_container_image_lock_records_index_to_platform_child_binding() -> None:
    lock = env.ContainerImageLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        resolver_platform="linux-64",
        index_image="registry.example.org/tools/samtools@" + SHA_A,
        image="registry.example.org/tools/samtools@" + SHA_B,
    )
    environment = container_environment(image_locks=(lock,))

    assert lock.index_image == environment.image
    assert env.ContainerEnvironment.model_validate_json(environment.model_dump_json()) == environment


@pytest.mark.parametrize(
    "index_image",
    (
        "registry.example.org/tools/samtools@" + SHA_B,
        "registry.example.org/other/tool@" + SHA_A,
    ),
)
def test_container_image_lock_parent_must_exactly_match_declared_index(index_image: str) -> None:
    lock = env.ContainerImageLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        resolver_platform="linux-64",
        index_image=index_image,
        image="registry.example.org/tools/samtools@" + SHA_B,
    )

    with pytest.raises(ValidationError, match="index"):
        container_environment(image_locks=(lock,))


def test_container_image_locks_must_use_the_declared_image_repository() -> None:
    unrelated = env.ContainerImageLock(
        platform=env.ExecutionPlatform.LINUX_AMD64,
        resolver_platform="linux-64",
        index_image="registry.example.org/tools/samtools@" + SHA_A,
        image="registry.example.org/other/tool@" + SHA_B,
    )

    with pytest.raises(ValidationError, match="repository"):
        container_environment(image_locks=(unrelated,))


def test_probe_ids_share_one_namespace_within_an_environment() -> None:
    duplicate = env.ImportProbe(
        probe_id="samtools",
        module="samtools",
        expected_version="1.20",
    )

    with pytest.raises(ValidationError, match="probe IDs must be unique"):
        pixi_environment(import_probes=(duplicate,))


@pytest.mark.parametrize(
    "model_name",
    (
        "PackageRequirement",
        "ResolverIdentity",
        "CondaLockedArtifact",
        "PypiLockedArtifact",
        "PlatformLock",
        "ContainerImageLock",
        "ExecutableProbe",
        "ImportProbe",
        "RPackageProbe",
        "VersionRequest",
        "PixiEnvironment",
        "PythonEnvironment",
        "REnvironment",
        "ContainerEnvironment",
    ),
)
def test_all_environment_models_use_the_strict_frozen_contract(model_name: str) -> None:
    model = getattr(env, model_name)

    assert model.model_config["strict"] is True
    assert model.model_config["frozen"] is True
    assert model.model_config["extra"] == "forbid"
    assert model.model_config["revalidate_instances"] == "always"


def test_environment_extras_and_python_collection_coercions_are_rejected() -> None:
    with pytest.raises(ValidationError):
        pixi_environment(shell=True)
    with pytest.raises(ValidationError):
        pixi_environment(platforms=[env.ExecutionPlatform.LINUX_AMD64])
    with pytest.raises(ValidationError):
        pixi_environment(packages=["samtools==1.20"])
    with pytest.raises(ValidationError):
        executable_probe().model_copy(update={"version_arguments": "--version"})


def test_environment_copy_and_construct_revalidate_nested_instances() -> None:
    invalid_probe = env.ExecutableProbe.model_construct(
        probe_id="samtools",
        locator="samtools",
        version_arguments=("--version",),
        version_line_prefix="samtools ",
        expected_version="1.20",
        fingerprint=None,
    )
    valid = pixi_environment()
    forged = env.PixiEnvironment.model_construct(
        **{
            **valid.model_dump(mode="python"),
            "executable_probes": (invalid_probe,),
        }
    )

    with pytest.raises(ValidationError):
        env.PixiEnvironment.model_validate(forged)
    with pytest.raises(ValidationError):
        forged.model_copy()
    with pytest.raises(ValidationError):
        valid.model_copy(update={"platforms": ()})


def test_environment_digest_is_canonical_and_semantically_sensitive() -> None:
    original = pixi_environment()
    reconstructed = env.PixiEnvironment.model_validate_json(original.model_dump_json())
    unlocked_original = pixi_environment(locks=())
    changed_package = pixi_environment(packages=("samtools==1.21",), locks=())
    changed_probe = pixi_environment(
        executable_probes=(executable_probe().model_copy(update={"version_arguments": ("version",)}),)
    )

    assert reconstructed.environment_digest() == original.environment_digest()
    assert changed_package.environment_digest() != unlocked_original.environment_digest()
    assert changed_probe.environment_digest() != original.environment_digest()


def test_environment_module_is_declarative_and_isolated_from_execution_code() -> None:
    source = Path(env.__file__).read_text(encoding="utf-8")

    for forbidden in (
        "_shell_join",
        "subprocess",
        "os.system",
        "shlex.join",
        "legacy.executor",
    ):
        assert forbidden not in source


@pytest.mark.parametrize(
    "source",
    (
        "import subprocess as process\nprocess.run(('tool',))\n",
        "from os import system as launch\nlaunch('tool')\n",
        "import os as operating\nrunner = operating.popen\nrunner('tool')\n",
        "from shlex import join as render\nrender(('tool',))\n",
        "from urllib import request as web\nweb.urlopen('https://example.org')\n",
        "import httpx as client\nclient.get('https://example.org')\n",
        "import docker as runtime\nruntime.from_env()\n",
        "from bionodulo.nodes.legacy import executor\nexecutor.run()\n",
        "def _shell_join(tokens):\n    return ' '.join(tokens)\n_shell_join(('tool',))\n",
        "loader = __import__\nloader('subprocess')\n",
    ),
)
def test_ast_isolation_rejects_prohibited_aliases(source: str) -> None:
    assert _contract_ast_violations(source, filename="synthetic.py")


def test_environment_module_passes_ast_execution_isolation() -> None:
    path = Path(env.__file__)
    source = path.read_text(encoding="utf-8")

    assert _contract_ast_violations(source, filename=str(path)) == ()
