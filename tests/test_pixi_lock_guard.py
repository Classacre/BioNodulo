"""The lock guard accepts the committed pixi.lock and rejects malformed locks.

The fixtures write small native lock-v7 documents by hand; each negative case
changes one field away from what Pixi 0.68.1 serializes.
"""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

import pytest
import yaml  # type: ignore[import-untyped]
from packaging.utils import canonicalize_name, parse_wheel_filename

from tests.support import package_url, pixi_lock_guard


SHA_A = "a" * 64
SHA_B = "b" * 64
SHA_C = "d" * 64
PYPI_DEPENDENCY = "typing-extensions>=4.0 ; python_version < '3.11'"


def conda_record(**updates: object) -> dict[str, object]:
    filename = "samtools-1.20-h50ea8bc_0.conda"
    record: dict[str, object] = {
        "size_bytes": 1_234_567,
        "license": "MIT",
        "license_family": "MIT",
        "md5": "c" * 32,
        "sha256": SHA_A,
        "timestamp": 1_716_000_000_000,
        "url": f"https://conda.anaconda.org/bioconda/linux-64/{filename}",
        "constrains": [],
        "depends": ["htslib >=1.20,<1.21.0a0"],
    }
    record.update(updates)
    return record


def pypi_record() -> dict[str, object]:
    filename = "numpy-1.26.4-cp311-cp311-manylinux_2_17_x86_64.whl"
    return {
        "sha256": SHA_B,
        "url": f"https://files.pythonhosted.org/packages/{filename}",
    }


def python_record() -> dict[str, object]:
    filename = "python-3.11.9-h0_cpython.conda"
    return conda_record(
        size_bytes=31_000_000,
        license="Python-2.0",
        license_family=None,
        md5="e" * 32,
        sha256=SHA_C,
        url=f"https://conda.anaconda.org/conda-forge/linux-64/{filename}",
        constrains=["python_abi 3.11.* *_cp311"],
        depends=[],
    )


def lockfile(
    environment_name: str = "alignment-tools",
    *,
    version: object = 7,
    resolver_platform: str = "linux-64",
    package_references: tuple[tuple[str, str], ...] | None = None,
    native_sha256: str | None = None,
    include_platforms: bool = True,
    include_packages: bool = True,
    duplicate_top_package: bool = False,
) -> bytes:
    references = package_references or (("conda", str(conda_record()["url"])),)
    selected = "".join(f"      - {kind}: {json.dumps(url)}\n" for kind, url in references)
    platform_section = f"platforms:\n- name: {resolver_platform}\n" if include_platforms else ""
    indexes = "    indexes:\n    - https://pypi.org/simple\n" if any(kind == "pypi" for kind, _ in references) else ""
    top_level = "".join(
        _native_conda_package(url, sha256=native_sha256)
        if kind == "conda"
        else _native_pypi_package(url, sha256=native_sha256)
        for kind, url in references
    )
    if duplicate_top_package:
        top_level += _native_conda_package(references[0][1], sha256=native_sha256)
    packages_section = f"packages:\n{top_level}" if include_packages else ""
    return (
        f"version: {json.dumps(version)}\n{platform_section}environments:\n  {environment_name}:\n"
        "    channels:\n    - url: https://conda.anaconda.org/bioconda/\n"
        f"{indexes}    packages:\n      {resolver_platform}:\n{selected}{packages_section}"
    ).encode("utf-8")


def _native_conda_package(url: str, *, sha256: str | None = None) -> str:
    filename = urlsplit(url).path.rsplit("/", 1)[-1]
    listed = python_record() if filename.startswith("python-") else conda_record()
    depends = tuple(str(dependency) for dependency in cast(list[object], listed["depends"]))
    constrains = tuple(str(constraint) for constraint in cast(list[object], listed["constrains"]))
    depends_yaml = "  depends: []\n" if not depends else "  depends:\n" + "".join(f"  - {item}\n" for item in depends)
    constrains_yaml = "" if not constrains else "  constrains:\n" + "".join(f"  - {item}\n" for item in constrains)
    license_family_yaml = "" if listed["license_family"] is None else f"  license_family: {listed['license_family']}\n"
    return (
        f"- conda: {json.dumps(url)}\n"
        f"  sha256: {sha256 or listed['sha256']}\n"
        f"  md5: {listed['md5']}\n"
        f"{depends_yaml}"
        f"{constrains_yaml}"
        f"  license: {listed['license']}\n"
        f"{license_family_yaml}"
        "  purls: []\n"
        "  run_exports: {}\n"
        f"  size: {listed['size_bytes']}\n"
        f"  timestamp: {listed['timestamp']}\n"
    )


def _native_pypi_package(url: str, *, sha256: str | None = None) -> str:
    listed = pypi_record()
    filename = urlsplit(url).path.rsplit("/", 1)[-1]
    name, version, _, _ = parse_wheel_filename(filename)
    return (
        f"- pypi: {json.dumps(url)}\n"
        f"  name: {canonicalize_name(str(name))}\n"
        f"  version: {version}\n"
        f"  sha256: {sha256 or listed['sha256']}\n"
        "  requires_dist:\n"
        f"  - {PYPI_DEPENDENCY}\n"
        "  requires_python: '>=3.9'\n"
    )


_CONDA_V7_FIELDS = (
    "conda",
    "name",
    "version",
    "build",
    "build_number",
    "subdir",
    "noarch",
    "variants",
    "sha256",
    "md5",
    "legacy_bz2_md5",
    "depends",
    "constrains",
    "extra_depends",
    "channel",
    "features",
    "flags",
    "track_features",
    "file_name",
    "license",
    "license_family",
    "purls",
    "run_exports",
    "size",
    "legacy_bz2_size",
    "timestamp",
    "python_site_packages_path",
)


def lockfile_with_conda_field(field: str, value: object, *, content: bytes | None = None) -> bytes:
    document = yaml.safe_load(lockfile() if content is None else content)
    package = document["packages"][0]
    document["packages"][0] = {
        key: value if key == field else package[key] for key in _CONDA_V7_FIELDS if key == field or key in package
    }
    return yaml.safe_dump(document, sort_keys=False).encode("utf-8")


_PYPI_V7_FIELDS = (
    "pypi",
    "name",
    "version",
    "md5",
    "sha256",
    "index",
    "requires_dist",
    "requires_python",
    "build_packages",
    "host_packages",
)


def lockfile_with_pypi_field(field: str, value: object) -> bytes:
    python = python_record()
    wheel = pypi_record()
    document = yaml.safe_load(
        lockfile(
            package_references=(
                ("conda", str(python["url"])),
                ("pypi", str(wheel["url"])),
            )
        )
    )
    package = document["packages"][1]
    document["packages"][1] = {
        key: value if key == field else package[key] for key in _PYPI_V7_FIELDS if key == field or key in package
    }
    return yaml.safe_dump(document, sort_keys=False).encode("utf-8")


def lockfile_with_environment_options(options: object) -> bytes:
    document = yaml.safe_load(lockfile())
    environment = document["environments"]["alignment-tools"]
    document["environments"]["alignment-tools"] = {
        "channels": environment["channels"],
        "options": options,
        "packages": environment["packages"],
    }
    return yaml.safe_dump(document, sort_keys=False).encode("utf-8")


def validate_lock(content: bytes, environment_name: str = "alignment-tools") -> tuple[pixi_lock_guard.NativePackage, ...]:
    return pixi_lock_guard.validate_pixi_lock(
        content,
        environment_name=environment_name,
        resolver_platform="linux-64",
    )


@pytest.mark.parametrize("environment_name", ["default", "worker"])
def test_guard_accepts_repository_lock_emitted_by_pinned_pixi_0681(environment_name: str) -> None:
    repository_root = Path(__file__).resolve().parents[1]
    content = (repository_root / "pixi.lock").read_bytes()

    selected = pixi_lock_guard.validate_pixi_lock(
        content,
        environment_name=environment_name,
        resolver_platform="linux-64",
    )

    # The worker's base set alone is about fifty conda and PyPI records.
    assert len(selected) > 40
    assert any(package.kind == "conda" and package.name == "python" for package in selected)
    assert any(package.kind == "pypi" and package.name == "numpy" for package in selected)


PIXI_075_VIRTUAL_PACKAGES = b"  virtual-packages:\n  - __unix=0=0\n  - __linux=4.18\n  - __glibc=2.28\n  - __archspec=0=x86_64\n"


def test_guard_accepts_virtual_packages_in_the_order_pinned_pixi_writes() -> None:
    # bionodulo/environments/locks/895ab4720eff4948/pixi.lock, which pixi 0.75.0
    # reproduces byte for byte from its pixi.toml, lists them in this order.
    content = lockfile().replace(b"- name: linux-64\n", b"- name: linux-64\n" + PIXI_075_VIRTUAL_PACKAGES, 1)

    assert validate_lock(content)

    repository_root = Path(__file__).resolve().parents[1]
    committed = (repository_root / "bionodulo/environments/locks/895ab4720eff4948/pixi.lock").read_bytes()
    assert pixi_lock_guard.validate_pixi_lock(committed, environment_name="default", resolver_platform="linux-64")


def test_guard_rejects_a_repeated_virtual_package() -> None:
    repeated = PIXI_075_VIRTUAL_PACKAGES + b"  - __unix=0=0\n"
    content = lockfile().replace(b"- name: linux-64\n", b"- name: linux-64\n" + repeated, 1)

    with pytest.raises(ValueError, match="virtual-packages must be unique"):
        validate_lock(content)


def test_lock_v7_requires_exact_bytes() -> None:
    with pytest.raises(TypeError, match="exact .*bytes"):
        pixi_lock_guard.validate_pixi_lock(
            cast(bytes, bytearray(lockfile())),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    "content",
    (
        pytest.param(b"", id="empty"),
        pytest.param(b"#" + b"x" * (8 * 1024 * 1024), id="oversize_8m"),
    ),
)
@pytest.mark.skipif(sys.platform == "win32", reason="parametrized values exceed Windows env var limit (32767 chars)")
def test_lock_v7_requires_bounded_bytes(content: bytes) -> None:
    with pytest.raises(ValueError, match="size|bytes"):
        pixi_lock_guard.validate_pixi_lock(
            content,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize("version", (6, 8, "7", True, None))
def test_lock_requires_pixi_lock_format_seven(version: object) -> None:
    with pytest.raises(ValueError, match="version 7"):
        validate_lock(lockfile(version=version))


@pytest.mark.parametrize(
    "content",
    (
        lockfile(include_platforms=False),
        lockfile(include_packages=False),
        b"version: 7\nplatforms:\n- name: linux-64\npackages: []\n",
    ),
)
def test_lock_rejects_incomplete_v7_top_level_shape(content: bytes) -> None:
    with pytest.raises(ValueError, match="top-level|platforms|environments|packages"):
        validate_lock(content)


def test_lock_rejects_unknown_v7_fields_and_noncanonical_root_order() -> None:
    unknown = lockfile() + b"unknown: true\n"
    valid = lockfile()
    reordered = valid.replace(b"version: 7\nplatforms:\n", b"platforms:\n", 1)
    reordered += b"version: 7\n"

    with pytest.raises(ValueError, match="unknown|top-level"):
        validate_lock(unknown)
    with pytest.raises(ValueError, match="canonical|order"):
        validate_lock(reordered)


def test_v7_environment_indexes_preserve_semantic_upstream_order() -> None:
    document = yaml.safe_load(lockfile())
    environment = document["environments"]["alignment-tools"]
    document["environments"]["alignment-tools"] = {
        "channels": environment["channels"],
        "indexes": ["https://z.example/simple", "https://a.example/simple"],
        "packages": environment["packages"],
    }
    content = yaml.safe_dump(document, sort_keys=False).encode("utf-8")

    selected = pixi_lock_guard.validate_pixi_lock(
        content,
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].name == "samtools"


@pytest.mark.parametrize(
    "index",
    (
        "https://user@packages.example.org/simple",
        "https://packages.example.org/simple?token=secret",
    ),
)
def test_v7_environment_indexes_reject_noncanonical_https_urls(index: str) -> None:
    document = yaml.safe_load(lockfile())
    environment = document["environments"]["alignment-tools"]
    document["environments"]["alignment-tools"] = {
        "channels": environment["channels"],
        "indexes": [index],
        "packages": environment["packages"],
    }
    content = yaml.safe_dump(document, sort_keys=False).encode("utf-8")

    with pytest.raises(ValueError, match="index"):
        pixi_lock_guard.validate_pixi_lock(
            content,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    "url",
    (
        "https://user@conda.example.org/channel/",
        "https://conda.example.org/channel/?token=secret",
    ),
)
def test_v7_environment_channels_reject_noncanonical_https_urls(url: str) -> None:
    document = yaml.safe_load(lockfile())
    document["environments"]["alignment-tools"]["channels"][0]["url"] = url
    content = yaml.safe_dump(document, sort_keys=False).encode("utf-8")

    with pytest.raises(ValueError, match="channel"):
        pixi_lock_guard.validate_pixi_lock(
            content,
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    ("content", "message"),
    (
        (b"version: !!int 7\nplatforms: []\nenvironments: {}\npackages: []\n", "tag"),
        (b"version: 7\nplatforms: &platforms []\nenvironments: {}\npackages: []\n", "anchor"),
        (
            b"version: 7\nplatforms: &platforms []\nenvironments: {}\npackages: *platforms\n",
            "alias|anchor",
        ),
        (
            b"version: 7\nplatforms: []\nenvironments:\n  default:\n    <<: {}\n"
            b"    channels: []\n    packages: {}\npackages: []\n",
            "merge",
        ),
        (
            lockfile().replace(b"version: 7\n", b"version: 7\nversion: 7\n", 1),
            "duplicate",
        ),
    ),
)
def test_lock_rejects_yaml_graph_features_and_duplicate_keys(content: bytes, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        validate_lock(content)


@pytest.mark.parametrize(
    "value",
    (
        None,
        {},
        [],
        1,
        True,
        "A" * 32,
        "a" * 31,
        "a" * 33,
    ),
)
def test_v7_legacy_bz2_md5_rejects_values_outside_optional_lowercase_md5(value: object) -> None:
    with pytest.raises(ValueError, match="legacy_bz2_md5"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("legacy_bz2_md5", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_legacy_bz2_md5_is_retained_on_native_package() -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("legacy_bz2_md5", "f" * 32),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].legacy_bz2_md5 == "f" * 32


@pytest.mark.parametrize("value", (None, {}, [], True, -1, 1.5, "1", 2**64))
def test_v7_legacy_bz2_size_rejects_values_outside_optional_u64(value: object) -> None:
    with pytest.raises(ValueError, match="legacy_bz2_size"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("legacy_bz2_size", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize("value", (0, 2**64 - 1))
def test_v7_legacy_bz2_size_is_retained_on_native_package(value: int) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("legacy_bz2_size", value),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].legacy_bz2_size == value


@pytest.mark.parametrize("value", (None, {}, [], 1, True, "f" * 257, "feature\nvalue"))
def test_v7_features_rejects_values_outside_optional_bounded_string(value: object) -> None:
    with pytest.raises(ValueError, match="features"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("features", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize("value", ("", "mkl"))
def test_v7_features_is_retained_on_native_package(value: str) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("features", value),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].features == value


@pytest.mark.parametrize("value", (None, {}, [], 1, True, "p" * 1025, "lib\nsite-packages"))
def test_v7_python_site_packages_path_rejects_values_outside_bounded_string(value: object) -> None:
    with pytest.raises(ValueError, match="python_site_packages_path"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("python_site_packages_path", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize("value", ("", "lib/python3.11/site-packages"))
def test_v7_python_site_packages_path_is_retained_on_native_package(value: str) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("python_site_packages_path", value),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].python_site_packages_path == value


@pytest.mark.parametrize("value", ({}, {"python": "3.11"}))
def test_v7_binary_conda_package_rejects_source_variants_field(value: object) -> None:
    with pytest.raises(ValueError, match="variants|binary"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("variants", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize("field", ("build_packages", "host_packages"))
def test_v7_pypi_wheel_rejects_source_selector_fields_even_when_empty(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_pypi_field(field, []),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_conda_timestamp_accepts_signed_upstream_integer() -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("timestamp", -1),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].timestamp == -1


@pytest.mark.parametrize("value", (None, True, 1.5, "1", -(2**63) - 1, 2**63))
def test_v7_conda_timestamp_rejects_values_outside_signed_i64(value: object) -> None:
    with pytest.raises(ValueError, match="timestamp"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("timestamp", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_explicit_null_channel_overrides_url_derived_channel() -> None:
    (derived,) = validate_lock(lockfile())
    (explicit_null,) = validate_lock(lockfile_with_conda_field("channel", None))

    assert derived.source == "https://conda.anaconda.org/bioconda"
    assert explicit_null.name == "samtools"
    assert explicit_null.source is None


@pytest.mark.parametrize(
    "value",
    (
        {},
        [],
        1,
        True,
        "http://packages.example.org/channel",
        "https://user@packages.example.org/channel",
        "https://packages.example.org/channel?query=1",
        "https://packages.example.org/channel/",
    ),
)
def test_v7_channel_rejects_values_outside_canonical_optional_https_url(value: object) -> None:
    with pytest.raises(ValueError, match="channel"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("channel", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_extra_depends_retains_sorted_map_and_ordered_vectors() -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field(
            "extra_depends",
            {"feature-a": ["zlib >=1.3", "openssl >=3"], "feature-b": []},
        ),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].extra_depends == (
        ("feature-a", ("zlib >=1.3", "openssl >=3")),
        ("feature-b", ()),
    )


@pytest.mark.parametrize(
    "value",
    (
        None,
        {},
        [],
        {"feature": "zlib"},
        {"feature": [1]},
        {"z": [], "a": []},
    ),
)
def test_v7_extra_depends_rejects_values_outside_canonical_btree_map(value: object) -> None:
    with pytest.raises(ValueError, match="extra_depends"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("extra_depends", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    (
        ({}, ()),
        (
            {"weak": ["zlib >=1.3"], "noarch": []},
            (("weak", ("zlib >=1.3",)), ("noarch", ())),
        ),
    ),
)
def test_v7_run_exports_retains_known_empty_or_ordered_mapping(
    value: object,
    expected: tuple[tuple[str, tuple[str, ...]], ...],
) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("run_exports", value),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].run_exports == expected


@pytest.mark.parametrize(
    "value",
    (None, [], {"weak": "zlib"}, {"unknown": []}, {"strong": [], "weak": []}),
)
def test_v7_run_exports_rejects_values_outside_exact_upstream_mapping(value: object) -> None:
    with pytest.raises(ValueError, match="run_exports"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("run_exports", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    ("value", "expected"),
    (
        ([], ()),
        (
            ["pkg:conda/samtools@1.20?channel=bioconda"],
            ("pkg:conda/samtools@1.20?channel=bioconda",),
        ),
    ),
)
def test_v7_purls_retains_optional_sorted_package_url_set(
    value: object,
    expected: tuple[str, ...],
) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("purls", value),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].purls == expected


@pytest.mark.parametrize(
    "value",
    (
        "pkg:type/name",
        "pkg:type/namespace/name@version?key=value#subpath",
        "pkg:type/a%2Fb",
        "pkg:type/name@a/b",
        "pkg:type/%C3%A6",
        "pkg:type/name?checksum=hash1:aabb,hash2:1234",
        "pkg:custom/Foo",
        "pkg:maven/name",
        "pkg:generic/a%23/b%3F/c%40/name",
        "pkg:generic/a%23%2Fb%3F%2Fc%40",
        "pkg:generic/name?a=%23&b=%3F&c=%40",
        "pkg:generic/name#a%23/b%3F/c%40",
        "pkg:type/a/b/./c/../d/name",
        "pkg:type/name#a/.../b",
        "pkg:type/name?checksum=%C3%A4:aabb",
    ),
)
def test_v7_purls_accepts_exact_generic_purl_canonical_forms(value: str) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("purls", [value]),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].purls == (value,)


@pytest.mark.parametrize(
    "value",
    (
        "pkg:1type/name",
        "pkg:t_ype/name",
        "pkg:type/",
        "pkg:type/%80",
        "pkg:type/a%2Fb/name",
        "pkg:type/name#a%2Fb",
        "pkg:type/name?bad",
        "pkg:type/name?=x",
        "pkg:type/name?a=x&A=y",
        "pkg:type/name?checksum=hash1:xx",
        "pkg:/type/name",
        "pkg:TYPE/name",
        "pkg:type/n%61me",
        "pkg:type/a%2fb",
        "pkg:type/name@",
        "pkg:type/name?a=",
        "pkg:type/name?b=2&A=1",
        "pkg:type/name#/a//./b/../c/",
        "pkg:type//name",
        "pkg:type/na%GGme",
        "pkg:type/æ",
        "pkg:type/name?a=x+y",
        "pkg:type/name?checksum=hash2:1234,HASH1:aAbB",
        "pkg:type/name?checksum=%C3%84:aabb",
    ),
)
def test_v7_purls_rejects_invalid_or_noncanonical_generic_purls(value: str) -> None:
    with pytest.raises(ValueError, match="purls|package URL"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("purls", [value]),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_purls_uses_decoded_generic_purl_btree_order() -> None:
    expected = ("pkg:t/b", "pkg:t/a/z")

    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("purls", list(expected)),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].purls == expected


def test_v7_purls_rejects_raw_lexical_order_when_structural_order_differs() -> None:
    with pytest.raises(ValueError, match="purls|BTreeSet|order"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("purls", ["pkg:t/a/z", "pkg:t/b"]),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_purls_rejects_checksum_algorithms_duplicated_by_unicode_case() -> None:
    with pytest.raises(ValueError, match="checksum|repeats|algorithm"):
        package_url._canonical_checksum("Ä:aabb,ä:1234", label="Conda purls item")


@pytest.mark.parametrize(
    "value",
    (
        None,
        {},
        [1],
        ["not-a-purl"],
        ["pkg:conda/a", "pkg:conda/a"],
        ["pkg:conda/z", "pkg:conda/a"],
    ),
)
def test_v7_purls_rejects_values_outside_canonical_btree_set(value: object) -> None:
    with pytest.raises(ValueError, match="purls"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("purls", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("strategy", "lowest-version"),
        ("strategy", "lowest-version-direct"),
        ("channel-priority", "disabled"),
        ("pypi-prerelease-mode", "disallow"),
        ("pypi-prerelease-mode", "allow"),
        ("pypi-prerelease-mode", "if-necessary"),
        ("pypi-prerelease-mode", "explicit"),
    ),
)
def test_v7_environment_options_accept_exact_solver_enums(field: str, value: str) -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_environment_options({field: value}),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("strategy", "lowest"),
        ("strategy", "Highest"),
        ("channel-priority", "flexible"),
        ("channel-priority", "Strict"),
        ("pypi-prerelease-mode", "if_needed"),
        ("pypi-prerelease-mode", "always"),
    ),
)
def test_v7_environment_options_reject_values_outside_solver_enums(field: str, value: str) -> None:
    with pytest.raises(ValueError, match=field):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_environment_options({field: value}),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    ("field", "value"),
    (
        ("strategy", "highest"),
        ("channel-priority", "strict"),
        ("pypi-prerelease-mode", "if-necessary-or-explicit"),
    ),
)
def test_v7_environment_options_rejects_explicit_defaults_omitted_by_serializer(
    field: str,
    value: str,
) -> None:
    with pytest.raises(ValueError, match="options|default|canonical"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_environment_options({field: value}),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_environment_options_rejects_empty_table_omitted_by_serializer() -> None:
    with pytest.raises(ValueError, match="options|empty|canonical"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_environment_options({}),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_flags_retains_ordered_upstream_vector() -> None:
    selected = pixi_lock_guard.validate_pixi_lock(
        lockfile_with_conda_field("flags", ["deprecated", "revoked"]),
        environment_name="alignment-tools",
        resolver_platform="linux-64",
    )

    assert selected[0].flags == ("deprecated", "revoked")


@pytest.mark.parametrize("value", (None, {}, "deprecated", [], [1], ["flag\nvalue"]))
def test_v7_flags_rejects_values_outside_nonempty_ordered_string_vector(value: object) -> None:
    with pytest.raises(ValueError, match="flags"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("flags", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize(
    "field",
    ("name", "version", "build", "subdir", "file_name", "license", "license_family"),
)
def test_v7_conda_ordinary_optional_fields_reject_explicit_null(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field(field, None),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


@pytest.mark.parametrize("field", ("md5", "index", "requires_python"))
def test_v7_pypi_ordinary_optional_fields_reject_explicit_null(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_pypi_field(field, None),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_lock_requires_selected_reference_to_resolve_to_exactly_one_top_level_record() -> None:
    missing_document = yaml.safe_load(lockfile())
    missing_document["packages"] = []
    missing = yaml.safe_dump(missing_document, sort_keys=False).encode("utf-8")

    with pytest.raises(ValueError, match="exactly one|top-level package"):
        validate_lock(missing)
    with pytest.raises(ValueError, match="exactly one|duplicate|top-level package"):
        validate_lock(lockfile(duplicate_top_package=True))


def test_lock_rejects_excessive_bytes_depth_and_package_count() -> None:
    oversized = lockfile() + b"#" + b"x" * (8 * 1024 * 1024)
    too_deep = (
        lockfile()
        + b"unknown:\n"
        + b"".join(b"  " * depth + f"level_{depth}:\n".encode("ascii") for depth in range(1, 35))
    )
    document = yaml.safe_load(lockfile())
    document["packages"] = [deepcopy(document["packages"][0]) for _ in range(4097)]
    too_many = yaml.safe_dump(document, sort_keys=False).encode("utf-8")

    with pytest.raises(ValueError, match="bytes|size"):
        validate_lock(oversized)
    with pytest.raises(ValueError, match="depth|nested"):
        validate_lock(too_deep)
    with pytest.raises(ValueError, match="package count|packages"):
        validate_lock(too_many)


def test_lock_requires_exact_environment_name() -> None:
    with pytest.raises(ValueError, match="environment_name"):
        validate_lock(lockfile("other-environment"))


def test_lock_requires_selected_platform() -> None:
    with pytest.raises(ValueError, match="selected platform linux-64"):
        validate_lock(lockfile(resolver_platform="linux-aarch64"))


@pytest.mark.parametrize("value", (None, {}, [], True, "", "none", "Python"))
def test_v7_noarch_rejects_values_outside_exact_upstream_variants(value: object) -> None:
    with pytest.raises(ValueError, match="noarch"):
        pixi_lock_guard.validate_pixi_lock(
            lockfile_with_conda_field("noarch", value),
            environment_name="alignment-tools",
            resolver_platform="linux-64",
        )


def test_v7_noarch_python_heuristic_matches_builds_containing_py() -> None:
    filename = "demo-1.0-h123_py311_0.conda"
    url = f"https://conda.anaconda.org/conda-forge/noarch/{filename}"

    (package,) = validate_lock(lockfile(package_references=(("conda", url),)))

    assert (package.name, package.subdir, package.noarch) == ("demo", "noarch", "python")
    assert (package.platform, package.arch) == (None, None)


def test_v7_build_number_is_derived_from_any_trailing_ascii_digits() -> None:
    filename = "demo-1.0-h123abc4.conda"
    url = f"https://conda.anaconda.org/conda-forge/linux-64/{filename}"

    (package,) = validate_lock(lockfile(package_references=(("conda", url),)))

    assert package.build == "h123abc4"
    assert package.build_number == 4


def test_v7_omitted_pypi_index_uses_selected_environment_first_index() -> None:
    default_index = "https://primary.example/simple/"
    python = python_record()
    wheel = pypi_record()
    references = (
        ("conda", str(python["url"])),
        ("pypi", str(wheel["url"])),
    )
    document = yaml.safe_load(lockfile(package_references=references))
    environment = document["environments"]["alignment-tools"]
    document["environments"]["alignment-tools"] = {
        "channels": environment["channels"],
        "indexes": [default_index, "https://pypi.org/simple"],
        "packages": environment["packages"],
    }
    native_lock = yaml.safe_dump(document, sort_keys=False).encode("utf-8")

    selected = validate_lock(native_lock)

    (selected_wheel,) = (package for package in selected if package.kind == "pypi")
    assert selected_wheel.index_url == default_index
    assert selected_wheel.source == default_index


def test_lock_rejects_malformed_native_pypi_dependency_marker() -> None:
    python = python_record()
    wheel = pypi_record()
    references = (
        ("conda", str(python["url"])),
        ("pypi", str(wheel["url"])),
    )
    document = yaml.safe_load(lockfile(package_references=references))
    document["packages"][1]["requires_dist"] = ["typing-extensions>=4.0 ; python_version ==="]
    content = yaml.safe_dump(document, sort_keys=False).encode("utf-8")

    with pytest.raises(ValueError, match="dependency marker|requires_dist|malformed"):
        validate_lock(content)
