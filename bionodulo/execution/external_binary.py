"""Provision tool binaries that no conda channel publishes.

Some tools are only distributed as vendor tarballs. Dorado is the case that
forced this module: Oxford Nanopore ships it exclusively as a ~4 GB
linux-x64 tarball from their CDN, and it exists in neither bioconda nor
conda-forge, so `pixi run dorado` can only ever be exit 127.

A node opts in by declaring::

    ENVIRONMENT = {
        "provisioning": "external_worker_binary",
        "source": "https://.../tool-1.2.3-linux-x64.tar.gz",
        "version": "1.2.3",
        "platform": "linux-64",
    }

`provision()` returns the directory holding the executable, which the caller
prepends to PATH for that node's command. Placement is content-addressed by
(url, version), so the download happens once per worker and is reused by every
later node and run on the same VM. When the shared reference cache is
configured the maker's archive is published there too, so a *later VM* stages
it from object storage in-region instead of re-pulling from the vendor.

The archive is only unpacked when it has the SHA-256 on record for it
(`PROGRAM_SHA256`), whether it comes from the maker or from the shared store.
The store holds the archive as the maker made it, not the unpacked tree, so
that the same number answers for both: every worker can write to the store.

Failure is explicit: a node whose binary cannot be provisioned must not fall
through to a confusing exit 127 from the tool itself.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import zipfile
import urllib.request
from pathlib import Path
from typing import Any

from bionodulo.execution import reference_cache
from bionodulo.execution.subprocess_runner import sanitized_parent_env

logger = logging.getLogger(__name__)

PROVISIONING_KEY = "external_worker_binary"

#: SHA-256 of the archive at each address a node of this app names. A new
#: version of a program comes with its number.
#:
#: None: the maker publishes no checksum and nobody has recorded one yet. Such
#: a program is taken from its maker only, never from the shared store, and the
#: log gives the SHA-256 of what arrived.
PROGRAM_SHA256: dict[str, str | None] = {
    # Neither maker publishes a checksum. Both were read once from the maker on 2026-12-26; for Dorado the ETag of the
    # server (the MD5 of its 482 parts) agreed with the same bytes.
    # Dorado 0.9.6, 4,038,871,998 bytes.
    "https://cdn.oxfordnanoportal.com/software/analysis/dorado-0.9.6-linux-x64.tar.gz": (
        "d306e5dfd309f132ff07f9cb32c8835e0fcf797a69898f83da7939c1d16ffd55"
    ),
    # COPASI 4.45 (Build 298), 45,655,143 bytes.
    "https://github.com/copasi/COPASI/releases/download/Build-298/COPASI-4.45.298-AllSE.tar.gz": (
        "36d068113a9efb6cd2d60397dfb151bbd4ec1d9b838d7a9c8ab6764fb675a04e"
    ),
}

#: Beside an unpacked program: the SHA-256 of the archive it came from.
_UNPACKED_FROM = ".bionodulo-archive-sha256"

_PROVISION_LOCKS: dict[str, threading.Lock] = {}
_PROVISION_LOCKS_GUARD = threading.Lock()

#: Only extract members whose type we understand. A vendor tarball is not
#: hostile input, but `filter="data"` is still the correct default and this
#: keeps the behaviour identical on Python versions where it is not.
_TAR_FILTER = "data"


def _reject_unsafe_members(root: Path, names: list[str]) -> None:
    """Refuse any zip member that would land outside `root` (the zip-slip class)."""
    resolved_root = root.resolve()
    for name in names:
        target = (resolved_root / name).resolve()
        if target != resolved_root and resolved_root not in target.parents:
            raise ValueError(f"Refusing to extract archive member outside the target directory: {name}")


def spec_for(node_class: Any) -> dict[str, str] | None:
    """Return the external-binary spec for a node class, or None."""
    environment = getattr(node_class, "ENVIRONMENT", None)
    if not isinstance(environment, dict):
        return None
    if environment.get("provisioning") != PROVISIONING_KEY:
        return None
    source = str(environment.get("source", "")).strip()
    if not source:
        return None
    return {
        "source": source,
        "version": str(environment.get("version", "")).strip(),
        "platform": str(environment.get("platform", "")).strip(),
        # Path of the executable INSIDE the archive, relative to its root. Needed
        # whenever an archive ships one binary per platform: COPASI's AllSE
        # tarball holds Linux64/, Linux/, Darwin-arm/, WIN64/ copies of CopasiSE,
        # and a search would pick whichever sorted first.
        "executable_path": str(environment.get("executable_path", "")).strip(),
        # For a node outside this app, whose program PROGRAM_SHA256 does not know.
        "sha256": str(environment.get("sha256", "")).strip().lower(),
    }


def _sha256_on_record(spec: dict[str, str]) -> str | None:
    """The SHA-256 the archive of a program must have; None where PROGRAM_SHA256 says that none is known yet."""
    source = spec["source"]
    if source in PROGRAM_SHA256:
        return PROGRAM_SHA256[source]
    if spec["sha256"]:
        return spec["sha256"]
    raise RuntimeError(
        f"{source} is not used: no checksum is on record for it. A node that downloads a program names the "
        'SHA-256 of the archive as "sha256" in its ENVIRONMENT'
    )


def cache_id(spec: dict[str, str]) -> str:
    """Stable id for a provisioned binary tree."""
    digest = hashlib.sha256(spec["source"].encode()).hexdigest()[:16]
    version = spec.get("version") or "unversioned"
    return f"extbin-{version}-{digest}"


def _root_dir() -> Path:
    """Where provisioned trees live on this worker."""
    configured = os.environ.get("EXTERNAL_BINARY_DIR", "").strip()
    if configured:
        return Path(configured)
    local = os.environ.get("REFERENCE_LOCAL_DIR", "").strip()
    if local:
        return Path(local).parent / "extbin"
    temp = os.environ.get("TEMP_DIR", "").strip()
    return (Path(temp) if temp else Path(tempfile.gettempdir())) / "bionodulo-extbin"


def _find_executable(tree: Path, name: str, relative: str = "") -> Path | None:
    """Locate `name` inside an unpacked vendor tree.

    When the spec gives `executable_path`, only that path is accepted -- a search
    would otherwise be free to pick a different platform's copy of the same
    filename. Otherwise fall back to bin/<name> then a recursive search, because
    vendor tarballs unpack to a versioned root
    (dorado-0.9.6-linux-x64/bin/dorado) and the depth is not fixed.
    """
    if relative:
        exact = tree / relative
        if exact.is_file():
            if not os.access(exact, os.X_OK):
                # Zip archives do not preserve the executable bit.
                exact.chmod(exact.stat().st_mode | 0o111)
            return exact
        return None
    direct = tree / "bin" / name
    if direct.is_file() and os.access(direct, os.X_OK):
        return direct
    for candidate in sorted(tree.rglob(name)):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def _download(url: str, destination: Path) -> None:
    """Fetch `url` to `destination`, preferring curl for multi-GB transfers."""
    curl = shutil.which("curl")
    if curl:
        result = subprocess.run(  # noqa: S603 — fixed argv, url from node metadata
            [curl, "-sSL", "--retry", "3", "--retry-delay", "5", "-o", str(destination), url],
            capture_output=True,
            text=True,
            check=False,
            timeout=7200,  # generous for multi-GB downloads, but bounded
            env=sanitized_parent_env(),
        )
        if result.returncode == 0 and destination.is_file() and destination.stat().st_size > 0:
            return
        raise RuntimeError(
            f"download failed for {url} (curl exit {result.returncode}): {result.stderr[:300]}"
        )
    # The timeout bounds each wait for the server, not the whole transfer.
    with urllib.request.urlopen(url, timeout=60) as response, destination.open("wb") as handle:  # noqa: S310
        shutil.copyfileobj(response, handle)


def env_with_binary(node_class: Any, base_env: dict[str, str] | None = None) -> dict[str, str] | None:
    """Return the env a node's command needs, provisioning its binary first.

    Use this from any node that runs a command, including nodes with their own
    `run()` override -- `CommandNode.run` is not the only execution path, and a
    node that bypasses it would otherwise still die as exit 127.

    PATH is built from the FULL parent value because `env` is merged over the
    sanitized parent environment: a bare {"PATH": dir} would erase every other
    tool the command needs.
    """
    executables = getattr(node_class, "REQUIRED_EXECUTABLES", None) or []
    if not executables:
        return dict(base_env) if base_env else None

    bin_dir = provision(node_class, executables[0])
    if bin_dir is None:
        return dict(base_env) if base_env else None

    merged = dict(base_env or {})
    inherited = merged.get("PATH") or os.environ.get("PATH", "")
    # An empty entry means the working folder to a POSIX shell, and the
    # working folder is the step's, which earlier steps write.
    merged["PATH"] = os.pathsep.join(part for part in (str(bin_dir), inherited) if part)
    return merged


def provision(node_class: Any, executable: str) -> Path | None:
    """Ensure `executable` exists on this worker; return its directory.

    Returns None when the node declares no external binary. Raises when the
    node DOES declare one and it cannot be provisioned -- silently continuing
    would surface as the tool's own exit 127, which names nothing useful.
    """
    spec = spec_for(node_class)
    if spec is None:
        return None

    # Already on PATH -- baked into the worker image, or a dev box that installed
    # it by hand. Nothing to fetch and PATH needs no change.
    on_path = shutil.which(executable)
    if on_path:
        # On Windows which() looks in the server's working folder first and
        # then answers .\tool.EXE: a relative folder would name the step's
        # own folder once it is on the step's PATH.
        return Path(on_path).absolute().parent

    # Tests and offline environments must never trigger a multi-GB vendor
    # download. Returning None leaves PATH untouched, which is exactly the
    # behaviour that existed before provisioning.
    if os.environ.get("BIONODULO_EXTERNAL_BINARY_OFFLINE", "").strip():
        return None

    # Vendor archives are built for one platform. Fetching gigabytes only to
    # fail on an exec-format error teaches the user nothing.
    required = spec["platform"]
    host = _host_platform()
    if required and required != host:
        raise RuntimeError(
            f"{executable} is published only for {required} and this machine is {host}; "
            f"run this node on a {required} worker, such as a cloud run"
        )

    identity = cache_id(spec)
    # Nodes provision from worker threads and from the event loop alike. A
    # second caller must not clear the staging directory under a download in
    # progress, so it waits here and then finds the finished tree below.
    with _provision_lock(identity):
        return _provision_tree(spec, executable, identity)


def _host_platform() -> str:
    """This machine as a conda platform name (linux-64, osx-arm64, ...)."""
    from bionodulo.environments.pixi import host_conda_subdir

    return host_conda_subdir()


def _provision_lock(identity: str) -> threading.Lock:
    with _PROVISION_LOCKS_GUARD:
        return _PROVISION_LOCKS.setdefault(identity, threading.Lock())


def _archive_from_store(identity: str, sha256: str, archive: Path) -> bool:
    """Put the maker's archive from the shared store at `archive`; False unless it is exactly the one on record."""
    staged = reference_cache.stage(identity)
    if staged is None:
        return False
    try:
        # Moved first and compared then: what is compared is what gets unpacked.
        shutil.move(staged / archive.name, archive)
    except OSError:
        pass
    reference_cache.discard(identity)
    known = reference_cache.file_identity(archive) == sha256
    if not known:
        logger.warning(
            "%s in the shared store is not the program on record (SHA-256 %s) and is not used", identity, sha256
        )
    return known


def _fetch_archive(spec: dict[str, str], executable: str, identity: str, archive: Path) -> str:
    """Put the archive of a program at `archive` and return its SHA-256.

    Raises, without unpacking anything, when it is not the archive on record.
    """
    known = _sha256_on_record(spec)
    # A copy nobody can check is neither taken from the store nor put there.
    shared = known is not None and reference_cache.cache_enabled()
    if known is not None and shared and _archive_from_store(identity, known, archive):
        return known

    _download(spec["source"], archive)
    arrived = reference_cache.file_identity(archive)
    if arrived is None:
        raise RuntimeError(f"{executable} from {spec['source']} could not be read after the download")
    if known is None:
        logger.warning(
            "%s from %s is used without a check, because no checksum is on record for it; its SHA-256 is %s",
            executable, spec["source"], arrived,
        )
    elif arrived != known:
        raise RuntimeError(
            f"{executable} is not used: {spec['source']} gave another file than the one on record "
            f"(SHA-256 {arrived} instead of {known}). Nothing of it was unpacked or started"
        )
    if shared:
        reference_cache.publish(identity, archive.parent)
    return arrived


def _unpack(archive: Path, folder: Path) -> None:
    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zip_handle:
            _reject_unsafe_members(folder, zip_handle.namelist())
            zip_handle.extractall(folder)  # noqa: S202 — members checked above
    else:
        with tarfile.open(archive) as handle:
            handle.extractall(folder, filter=_TAR_FILTER)  # noqa: S202 — data filter


def _is_from(tree: Path, sha256: str) -> bool:
    """Whether the program in `tree` was unpacked from the archive with this SHA-256."""
    try:
        return (tree / _UNPACKED_FROM).read_text(encoding="utf-8") == sha256
    except (OSError, ValueError):
        return False


def _provision_tree(spec: dict[str, str], executable: str, identity: str) -> Path:
    tree = _root_dir() / identity
    known = _sha256_on_record(spec)

    relative = spec.get("executable_path", "")
    existing = _find_executable(tree, executable, relative) if tree.is_dir() else None
    if existing is not None and (known is None or _is_from(tree, known)):
        return existing.parent

    staging = Path(f"{tree}.partial")
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        # Alone in its folder: that folder is what the shared store gets.
        is_zip = spec["source"].lower().endswith(".zip")
        archive = staging / "archive" / ("download.zip" if is_zip else "download.tar.gz")
        archive.parent.mkdir()
        sha256 = _fetch_archive(spec, executable, identity, archive)
        unpacked = staging / "unpacked"
        unpacked.mkdir()
        _unpack(archive, unpacked)
        archive.unlink()
        if _find_executable(unpacked, executable, relative) is None:
            raise RuntimeError(f"{executable} was not found in {spec['source']} after extraction")
        (unpacked / _UNPACKED_FROM).write_text(sha256, encoding="utf-8")
        if tree.exists():
            shutil.rmtree(tree, ignore_errors=True)
        unpacked.rename(tree)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    resolved = _find_executable(tree, executable, relative)
    if resolved is None:  # pragma: no cover — rename preserves layout
        raise RuntimeError(f"{executable} disappeared while installing {identity}")
    return resolved.parent
