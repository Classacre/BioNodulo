"""The pixi executable: finding it, installing a pinned copy, and running lock and install.

Committed locks were made with one pixi release, and what ``pixi install
--locked`` accepts changes between releases. The managed copy is therefore
that release, downloaded by version and checked against the digest the
release publishes, never "latest".
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import os
import platform
import re
import shutil
import subprocess
import threading
from collections import deque
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, Callable, Iterable

from bionodulo.execution.line_reader import CHUNK_SIZE, iter_lines
from bionodulo.execution.subprocess_runner import sanitized_parent_env, working_folder

logger = logging.getLogger(__name__)

EmitCallback = Callable[[str, dict[str, Any]], Any]

PIXI_VERSION = "0.75.0"

# (system, normalised machine) -> release asset. Windows ships a .zip, the rest
# a .tar.gz; both contain a single `pixi` executable at the archive root.
_PIXI_ASSETS = {
    ("Windows", "x86_64"): "pixi-x86_64-pc-windows-msvc.zip",
    ("Windows", "aarch64"): "pixi-aarch64-pc-windows-msvc.zip",
    ("Darwin", "x86_64"): "pixi-x86_64-apple-darwin.tar.gz",
    ("Darwin", "aarch64"): "pixi-aarch64-apple-darwin.tar.gz",
    ("Linux", "x86_64"): "pixi-x86_64-unknown-linux-musl.tar.gz",
    ("Linux", "aarch64"): "pixi-aarch64-unknown-linux-musl.tar.gz",
}

# The sha256 the release publishes next to each asset (<asset>.sha256) for
# PIXI_VERSION. A download that does not match is never extracted.
PIXI_SHA256 = {
    "pixi-x86_64-pc-windows-msvc.zip": "0c478f9efcb0f8ba984b21c3fa9f484a3d098fc9a46be896f0ac260939ddeaa9",
    "pixi-aarch64-pc-windows-msvc.zip": "826d9c588092351d5b15d485fca02cb7df984dbee647bb8a62e1b93c58cdf15d",
    "pixi-x86_64-apple-darwin.tar.gz": "f129e890366ad5502304c8f863cc5585d82143b64731f36bcd1283a27781097e",
    "pixi-aarch64-apple-darwin.tar.gz": "52a43f9268f3accb7155cf229937f2f5333559b1333615d610362c6151fded66",
    "pixi-x86_64-unknown-linux-musl.tar.gz": "bcd825d62905c29b3c754b71f9cdc9d6f119454398f58330f111a7b6a0de0a3f",
    "pixi-aarch64-unknown-linux-musl.tar.gz": "6476588859faa7232def49ff590f199390bd93fae3826617596befc52382724f",
}

# The app's own copy has a folder of its own. pixi's installer uses the other
# one, and so did BioNodulo until 0.1.1-alpha.10, which took the newest pixi of
# the day: what is there has any version, and may be somebody's own.
_DEFAULT_ROOT = Path.home() / ".bionodulo" / "pixi"
_SHARED_ROOT = Path.home() / ".pixi"
_PIXI_BIN = Path("bin") / "pixi" if platform.system() != "Windows" else Path("bin") / "pixi.exe"
# Written beside the managed binary: the version it was installed as.
_VERSION_MARKER = "pixi.version"

# GitHub rejects urllib's default User-Agent with 403.
_USER_AGENT = "BioNodulo-runtime-installer"

_VERSION_RE = re.compile(r"\bpixi\s+v?(\d+\.\d+\.\d+\S*)")

# Answers per (binary path, mtime, size), so each binary is asked once.
_BinaryKey = tuple[str, int, int]
_VERSIONS: dict[_BinaryKey, str | None] = {}
_STARTS: dict[_BinaryKey, bool] = {}
_VERSIONS_GUARD = threading.Lock()
_WARNED: set[tuple[str, str]] = set()
_INSTALLING = threading.Lock()
# How long a freshly written program may take to answer: a virus scanner reads
# all of it before its first start.
_FIRST_START_SECONDS = 120


def _normalise_machine(machine: str) -> str:
    """Map platform.machine() spellings onto the release naming."""
    m = machine.lower()
    if m in ("amd64", "x86_64", "x64"):
        return "x86_64"
    if m in ("arm64", "aarch64"):
        return "aarch64"
    return m


def _pixi_asset_name() -> str | None:
    return _PIXI_ASSETS.get((platform.system(), _normalise_machine(platform.machine())))


def _pixi_download_url(asset: str) -> str:
    return f"https://github.com/prefix-dev/pixi/releases/download/v{PIXI_VERSION}/{asset}"


def _extract_pixi(archive: Path, wanted: str, destination: Path) -> None:
    """Write the executable called *wanted* (pixi or pixi.exe) in *archive* to *destination*."""
    import tarfile
    import zipfile

    if archive.suffix == ".zip":
        with zipfile.ZipFile(archive) as zf:
            member = next(
                (n for n in zf.namelist() if Path(n).name.lower() == wanted.lower()),
                None,
            )
            if member is None:
                raise RuntimeError(f"{wanted} not found inside {archive.name}")
            with zf.open(member) as src:
                destination.write_bytes(src.read())
        return

    with tarfile.open(archive, "r:gz") as tf:
        tar_member = next(
            (m for m in tf.getmembers() if Path(m.name).name == wanted), None
        )
        if tar_member is None:
            raise RuntimeError(f"{wanted} not found inside {archive.name}")
        extracted = tf.extractfile(tar_member)
        if extracted is None:
            raise RuntimeError(f"could not read {wanted} from {archive.name}")
        destination.write_bytes(extracted.read())


def managed_pixi_root() -> Path:
    """Root of the managed pixi installation (``BIONODULO_PIXI_ROOT`` or ~/.bionodulo/pixi)."""
    env_root = os.environ.get("BIONODULO_PIXI_ROOT", "")
    if env_root:
        return Path(env_root)
    return _DEFAULT_ROOT


def managed_pixi_path() -> Path:
    """Path of the managed pixi executable."""
    return managed_pixi_root() / _PIXI_BIN


def _pixis_here() -> Iterator[Path]:
    """Every pixi of this computer that works: the one on PATH, the managed copy, the one in pixi's own folder."""
    on_path = shutil.which("pixi")
    if on_path:
        yield Path(on_path)
    managed = managed_pixi_path()
    places = [managed]
    if not os.environ.get("BIONODULO_PIXI_ROOT"):
        places.append(_SHARED_ROOT / _PIXI_BIN)
    yield from (place for place in places if _is_whole(place))


def get_pixi_path() -> Path | None:
    """The pixi to run: one of :data:`PIXI_VERSION` wherever it is, else the first there is, else None.

    An older pixi cannot read the committed locks, and a newer one may refuse
    them, so the version counts before the place.
    """
    first = None
    for candidate in _pixis_here():
        if pixi_version(candidate) == PIXI_VERSION:
            return candidate
        first = first or candidate
    return first


def is_pixi_installed() -> bool:
    """Whether there is a pixi to run, of whatever version."""
    return get_pixi_path() is not None


def has_pinned_pixi() -> bool:
    """Whether the pixi to run is the one the locks are made with. If not, an installation fetches it."""
    found = get_pixi_path()
    return found is not None and pixi_version(found) == PIXI_VERSION


def _binary_key(pixi: Path) -> _BinaryKey | None:
    try:
        stat = pixi.stat()
    except OSError:
        return None
    return str(pixi), stat.st_mtime_ns, stat.st_size


def _is_whole(managed: Path) -> bool:
    """Whether the program at *managed* is there and works.

    An installation writes its version marker last, so a managed copy with a
    marker was written to its end. Any other is somebody's own pixi, or half a
    file that an earlier release of BioNodulo left when it was cut off: it is
    asked, once.
    """
    key = _binary_key(managed)
    if key is None:
        return False
    if _read_version_marker(managed) is not None:
        return True
    with _VERSIONS_GUARD:
        if key in _STARTS:
            return _STARTS[key]
    starts = _start_problem(managed, timeout=10) is None
    with _VERSIONS_GUARD:
        _STARTS[key] = starts
    return starts


def _start_problem(pixi: Path, timeout: float) -> str | None:
    """Why the program at *pixi* does not start, or None. One that is only slow to answer passes."""
    try:
        completed = subprocess.run(
            [str(pixi), "--version"], stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout,
            env=sanitized_parent_env(),
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError as exc:
        return str(exc)
    return None if completed.returncode == 0 else f"it ended with exit code {completed.returncode}"


def _forget_managed_copy(pixi: Path) -> None:
    """Take the word of the version marker back: a managed copy that did not start is asked again.

    Until it answers it counts as not installed, so the app offers the
    installation again instead of calling it done.
    """
    if pixi != managed_pixi_path():
        return
    try:
        (pixi.parent / _VERSION_MARKER).unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Could not remove the version marker of %s: %s", pixi, exc)
    key = _binary_key(pixi)
    if key is not None:
        with _VERSIONS_GUARD:
            _VERSIONS.pop(key, None)
            _STARTS.pop(key, None)


def pixi_version(pixi: Path) -> str | None:
    """Version of the pixi at *pixi*, or None when it cannot be told.

    The managed copy says so in its version marker; any other binary is asked
    once (per path, size and modification time).
    """
    key = _binary_key(pixi)
    if key is None:
        return None
    with _VERSIONS_GUARD:
        if key in _VERSIONS:
            return _VERSIONS[key]
    version = _read_version_marker(pixi) or _ask_version(pixi)
    with _VERSIONS_GUARD:
        _VERSIONS[key] = version
    return version


def _read_version_marker(pixi: Path) -> str | None:
    if pixi != managed_pixi_path():
        return None
    try:
        return (pixi.parent / _VERSION_MARKER).read_text(encoding="ascii").strip() or None
    except (OSError, UnicodeError):
        return None


def _ask_version(pixi: Path) -> str | None:
    try:
        completed = subprocess.run(
            [str(pixi), "--version"], capture_output=True, text=True, timeout=10, env=sanitized_parent_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = _VERSION_RE.search(completed.stdout or "")
    return match.group(1) if match else None


def warn_if_unpinned(pixi: Path) -> str | None:
    """Return the version of *pixi*, logging once when it is not :data:`PIXI_VERSION`."""
    version = pixi_version(pixi)
    if version is not None and version != PIXI_VERSION:
        key = (str(pixi), version)
        with _VERSIONS_GUARD:
            first = key not in _WARNED
            _WARNED.add(key)
        if first:
            logger.warning(
                "Using pixi %s at %s; environment locks are made and tested with pixi %s",
                version, pixi, PIXI_VERSION,
            )
    return version


def _emit_log(emit: EmitCallback | None, level: str, message: str) -> None:
    """Emit a log event if a callback is provided."""
    if emit is not None:
        try:
            emit(level, {"message": message, "source": "pixi-installer"})
        except Exception:
            pass


def install_managed_pixi(
    prefix: Path | None = None,
    force: bool = False,
    emit: EmitCallback | None = None,
) -> bool:
    """Install pixi :data:`PIXI_VERSION` to the managed location.

    The program is written under another name and gets its own only once it is
    whole and has started, so an installation that is cut off leaves nothing
    that looks like one, and a copy that was there stays until then.

    Args:
        prefix: Override the installation prefix.
        force: Re-install even if already present.
        emit: Optional callback for progress events. Called with (level, data).

    Returns:
        True if installation succeeded or was already present.
    """
    with _INSTALLING:
        return _install_managed_pixi((prefix or managed_pixi_root()) / _PIXI_BIN, force, emit)


def _install_managed_pixi(bin_path: Path, force: bool, emit: EmitCallback | None) -> bool:
    if (
        bin_path.exists() and not force
        and _start_problem(bin_path, _FIRST_START_SECONDS) is None
        and pixi_version(bin_path) == PIXI_VERSION
    ):
        logger.info("pixi already installed at %s", bin_path)
        _emit_log(emit, "info", f"pixi already installed at {bin_path}")
        return True

    logger.info("Installing pixi to %s", bin_path.parent)
    _emit_log(emit, "info", "Starting pixi installation...")

    # Fetch the release BINARY, not the install script.
    #
    # The previous implementation downloaded https://pixi.sh/install.sh and ran
    # it with `bash`. That is broken on Windows three separate ways: install.sh
    # is a POSIX shell script, stock Windows has no `bash`, and
    # urllib.urlretrieve sends "Python-urllib/3.x" as its User-Agent, which the
    # CDN rejects -- the reported failure was exactly
    # "failed to install pixi ... HTTP Error 403: Forbidden".
    #
    # pixi publishes a plain binary per platform, so no shell is involved at
    # all and the same code path works everywhere.
    asset = _pixi_asset_name()
    if asset is None:
        err = (
            f"No pixi build for this platform ({platform.system()} "
            f"{platform.machine()})."
        )
        logger.error(err)
        _emit_log(emit, "error", err)
        return False

    url = _pixi_download_url(asset)
    archive = bin_path.parent / asset
    # Ends in .exe where the program does: Windows starts nothing else.
    partial = bin_path.with_name(f"{bin_path.stem}.partial{bin_path.suffix}")
    marker = bin_path.parent / _VERSION_MARKER
    try:
        import http.client
        import urllib.error
        import urllib.request

        bin_path.parent.mkdir(parents=True, exist_ok=True)
        logger.info("Downloading pixi from %s", url)
        _emit_log(emit, "info", f"Downloading pixi {PIXI_VERSION} ({asset}) ...")
        # An explicit User-Agent is required: the default one is 403'd.
        request = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=300) as response:
                payload = response.read()
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as exc:
            raise RuntimeError(f"it could not be downloaded ({exc}). Check the internet connection and try again.") from exc

        digest = hashlib.sha256(payload).hexdigest()
        if digest != PIXI_SHA256[asset]:
            err = (
                f"Refusing the downloaded {asset}: its sha256 {digest} is not the "
                f"{PIXI_SHA256[asset]} published for pixi {PIXI_VERSION}."
            )
            logger.error(err)
            _emit_log(emit, "error", err)
            return False

        archive.write_bytes(payload)
        _emit_log(emit, "info", "Extracting pixi ...")
        _extract_pixi(archive, bin_path.name, partial)
        if platform.system() != "Windows":
            partial.chmod(0o755)
        problem = _start_problem(partial, _FIRST_START_SECONDS)
        if problem is not None:
            raise RuntimeError(f"the downloaded program does not start on this computer ({problem})")
        # The marker speaks for the program beside it, so it goes before and
        # comes after.
        marker.unlink(missing_ok=True)
        os.replace(partial, bin_path)
        marker.write_text(f"{PIXI_VERSION}\n", encoding="ascii")
        msg = f"pixi {PIXI_VERSION} installed successfully at {bin_path}"
        logger.info(msg)
        _emit_log(emit, "success", msg)
        return True

    except Exception as exc:
        err = f"Failed to install pixi: {exc}"
        logger.error(err)
        _emit_log(emit, "error", err)
        return False
    finally:
        for leftover in (archive, partial):
            with contextlib.suppress(OSError):
                leftover.unlink(missing_ok=True)


def host_conda_subdir() -> str:
    """Return this machine's conda subdir, e.g. linux-64 / win-64 / osx-arm64."""
    system = platform.system()
    machine = platform.machine().lower()
    is_arm = machine in ("arm64", "aarch64")
    if system == "Windows":
        return "win-64"
    if system == "Darwin":
        return "osx-arm64" if is_arm else "osx-64"
    return "linux-aarch64" if is_arm else "linux-64"


def manifest_platforms(manifest: Path) -> list[str]:
    """Platforms declared by a pixi manifest, in declaration order."""
    try:
        text = manifest.read_text(encoding="utf-8")
    except OSError:
        return []
    match = re.search(r"^platforms\s*=\s*\[([^\]]*)\]", text, re.M)
    if not match:
        return []
    return re.findall(r"['\"]([^'\"]+)['\"]", match.group(1))


def explain_unsupported_platform(declared: list[str], host: str) -> str:
    """Human-readable reason a workflow environment cannot install here.

    pixi's own error ends with "Add it with 'pixi workspace platform add
    win-64'", which is actively misleading here: bioconda publishes NO Windows
    packages at all -- blast and samtools exist only for linux-64,
    linux-aarch64, osx-64 and osx-arm64 -- so following that advice trades a
    clear install failure for a confusing solve failure.
    """
    declared_text = ", ".join(declared) or "none"
    if host == "win-64":
        return (
            "This workflow's tools are not available for Windows. Its "
            f"environment targets {declared_text}, and the bioconda channel that "
            "provides most bioinformatics tools publishes no Windows builds at "
            "all. Running on the cloud is the quickest route and needs no setup. "
            "To run locally instead, enable local execution in Settings: it "
            "installs a private Linux environment via WSL2, which needs "
            "administrator rights once and a few GB of disk."
        )
    return (
        f"This workflow's environment targets {declared_text}, which does not "
        f"include this machine ({host}). Run it on the cloud, or use a machine "
        "matching one of those platforms."
    )


# How a person knows the two kinds of Mac.
_MAC_PROCESSORS = {"osx-64": "Intel", "osx-arm64": "Apple Silicon"}


def explain_refused_tools(refused: Iterable[Sequence[str]], platform: str) -> str:
    """Why a workflow's tools cannot be installed on a Mac of *platform*, and what to do.

    *refused* holds groups of tools: one alone does not exist for this Mac, or
    needs something that does not; several cannot stand in one environment
    there.
    """
    mac = f"this Mac ({_MAC_PROCESSORS[platform]})"
    groups = [", ".join(group) for group in refused if len(group) > 1]
    missing = [group[0] for group in refused if len(group) == 1]
    sentences = [f"Not available for {mac}: {', '.join(missing)}."] if missing else []
    sentences.extend(f"These cannot be installed together on {mac}: {group}." for group in groups)
    without = "take out the steps that need them" if missing else "put the steps that need them into separate workflows"
    sentences.append(f"Run the workflow on the cloud, or {without}.")
    return " ".join(sentences)


def explain_linux_only(reason: str) -> str:
    """Why a step cannot run on a Mac, and what to do; *reason* is the ``LINUX_ONLY`` of its class.

    The editor says the same in its own words (``linuxOnlyText`` in
    web/src/features/issues/issuesStore.ts).
    """
    return f"This step runs only on Linux, because {reason}. Run the workflow on the cloud, or take the step out."


# ANSI escape sequence pattern (colors, cursor movement, etc.)
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
_PIXI_LOCK_TIMEOUT = 1800
_PIXI_INSTALL_TIMEOUT = 3600
# The failure message quotes the end of the output; older lines are not kept.
_PIXI_KEPT_LINES = 2000
_PIXI_LINE_MAX_CHARS = 8192

_CAUSE = "Cannot solve the request because of: "
# The box-drawing characters a line of pixi's failure tree begins with, once
# the indentation in front of them has been stripped off.
_TREE_CHARACTERS = "│├└╰╭─▶× "
_TREE_LINE_START = "│├└╰╭─×"
# A tool of the first level: its name, the version (and the build, if one is
# pinned) the manifest asks for, and the verdict, with nothing between them. An
# entry deeper in the tree is a dependency and reads "<name> <range>, which
# cannot be installed ..." or "<name> <version> would require", so it never
# matches.
_REFUSED_TOOL_RE = re.compile(
    r"(?P<name>[^\s,]+) (?P<version>\S*[^\s,])(?: [^\s,]+)? "
    r"(?:cannot be installed because|can be installed with any of)"
)
_NO_CANDIDATES_RE = re.compile(r"No candidates were found for (?P<name>\S+) (?P<version>\S*[^\s.])(?: \S+)?\.?$")


async def _read_stream(
    stream: asyncio.StreamReader,
    name: str,
    lines: deque[str],
    emit: EmitCallback | None,
    job_id: str | None,
) -> None:
    """Read lines from an asyncio stream and optionally emit them.

    Pixi and other Rust tools redraw a progress line with a bare carriage
    return, which ends a line here, so each redraw is one line. ANSI escape
    codes and surrounding whitespace are stripped and empty lines dropped.
    """
    async for line in iter_lines(stream, max_line_chars=_PIXI_LINE_MAX_CHARS):
        decoded = _ANSI_RE.sub("", line).strip()
        if decoded:
            lines.append(decoded)
            if emit:
                emit("install.log", {"job_id": job_id, "stream": name, "message": decoded})


async def _drain(stream: asyncio.StreamReader) -> None:
    while await stream.read(CHUNK_SIZE):
        pass


async def _stop_process(proc: asyncio.subprocess.Process | None) -> None:
    """Stop a Pixi child nobody waits for any longer; one that has ended is left alone.

    ``wait`` returns only when both pipes have been read to their end, so what
    pixi printed before it was stopped is read here and thrown away.
    """
    if proc is None or proc.returncode is not None:
        return
    assert proc.stdout is not None and proc.stderr is not None
    proc.kill()
    await asyncio.gather(proc.wait(), _drain(proc.stdout), _drain(proc.stderr))


_PIXI_ERROR_RE = re.compile(r"^\s*Error:", re.MULTILINE)
# Tools that exclude each other: the one at fault can stand 800 characters into pixi's tree.
_PIXI_ERROR_CHARS = 2000


def _pixi_failure_excerpt(stderr_lines: Iterable[str], stdout_lines: Iterable[str]) -> str:
    """What Pixi gives as its error: from stderr, or from stdout when it reports there instead."""
    lines = list(stderr_lines) or list(stdout_lines)
    if not lines:
        return "pixi exited without output"
    # Its warnings come first and can fill the excerpt; the cause begins at "Error:".
    said = "\n".join(lines)
    start = _PIXI_ERROR_RE.search(said)
    return said[start.start():][:_PIXI_ERROR_CHARS] if start else said[-500:]


def refused_tools(lines: Sequence[str]) -> list[str]:
    """The tools pixi names as the reason it has no answer, as ``<name> <version>``.

    One tool cannot be had at all: no channel has it for the platform, or
    something it needs is missing there. Several exclude each other. Only the
    entries of the first level are tools of the workflow. Everything below
    them is a dependency of one of those tools (perl-moo, libzlib), which
    tells a person nothing they can act on.

    The lines come as they were read: pixi breaks its text at about eighty
    characters, also behind the hyphen of a name, so the tail of a line carries
    none of the tree it belongs to and is joined back onto the entry above it.
    """
    entries: list[str] = []
    for line in lines:
        if entries and line[:1] not in _TREE_LINE_START:
            entries[-1] += line if entries[-1].endswith("-") else f" {line}"
        else:
            entries.append(line)
    tools: list[str] = []
    for entry in entries:
        text = entry.lstrip(_TREE_CHARACTERS).removeprefix(_CAUSE)
        found = _REFUSED_TOOL_RE.match(text) or _NO_CANDIDATES_RE.match(text)
        if found is None:
            continue
        tool = f"{found['name']} {found['version']}"
        if tool not in tools:
            tools.append(tool)
    return tools


def explain_incompatible_tools(lines: Sequence[str]) -> str:
    """One sentence naming the tools that exclude each other, or ``""``.

    Below two names there is nothing to say: a single tool whose version has
    left the channels reports that it "cannot be installed because there are
    no viable options" about itself alone, and this sentence would be wrong
    about it.
    """
    tools = refused_tools(lines)
    if len(tools) < 2:
        return ""
    return (
        f"These tools cannot be installed together: {', '.join(tools)}. "
        "Put the steps that need them into separate workflows."
    )


async def _read_until_exit(
    proc: asyncio.subprocess.Process,
    stdout_lines: deque[str],
    stderr_lines: deque[str],
    emit: EmitCallback | None,
    job_id: str | None,
) -> int:
    """Stream both pipes to their end, then return the exit code.

    When *emit* fails, both readers have ended before its error is raised: a
    pipe has one reader at a time, and ``_stop_process`` is the next one.
    """
    assert proc.stdout is not None and proc.stderr is not None
    try:
        async with asyncio.TaskGroup() as readers:
            readers.create_task(_read_stream(proc.stdout, "stdout", stdout_lines, emit, job_id))
            readers.create_task(_read_stream(proc.stderr, "stderr", stderr_lines, emit, job_id))
    except BaseExceptionGroup as failed:
        raise failed.exceptions[0] from None
    # Both pipes at their end does not mean the child has been reaped: on
    # Windows returncode is still None at this point.
    return await proc.wait()


async def _run_pixi(
    pixi: Path,
    env_dir: Path,
    args: list[str],
    *,
    timeout: int,
    emit: EmitCallback | None,
    job_id: str | None,
    done_message: str,
    explain: Callable[[Sequence[str]], str] | None = None,
) -> tuple[bool, str]:
    """Run ``pixi <args>`` in *env_dir*, streaming its output to *emit*.

    Pixi gets the process's environment without its credentials, like a
    tool step: an install can run a package's build scripts, and a cloud
    worker holds its run token and storage keys in its environment.

    *explain* reads the kept lines of a failure and may return one sentence to
    put in front of pixi's own text, which begins with a tree of packages.

    Returns (success, message).
    """
    command = args[0]
    try:
        folder = working_folder(env_dir)
    except OSError as exc:
        # The folder is at fault, not pixi: installing it again would not help.
        return False, str(exc)
    if emit:
        emit("install.log", {"job_id": job_id, "stream": "stdout", "message": f"[pixi] Starting pixi {command} in {env_dir}"})
    await asyncio.to_thread(warn_if_unpinned, pixi)

    stdout_lines: deque[str] = deque(maxlen=_PIXI_KEPT_LINES)
    stderr_lines: deque[str] = deque(maxlen=_PIXI_KEPT_LINES)
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            str(pixi), *args,
            cwd=folder,
            env=sanitized_parent_env(),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        returncode = await asyncio.wait_for(
            _read_until_exit(proc, stdout_lines, stderr_lines, emit, job_id), timeout=timeout,
        )
    except asyncio.TimeoutError:
        return False, f"pixi {command} timed out after {timeout}s"
    except FileNotFoundError:
        return False, "pixi executable not found"
    except OSError as exc:
        await asyncio.to_thread(_forget_managed_copy, pixi)
        return False, f"pixi at {pixi} could not be started: {exc}. Install pixi again, then repeat this step."
    finally:
        # Also when *emit* fails or the job is cancelled: pixi would go on writing into the folder.
        await _stop_process(proc)

    if returncode == 0:
        return True, done_message
    excerpt = _pixi_failure_excerpt(stderr_lines, stdout_lines)
    sentence = explain(list(stderr_lines) or list(stdout_lines)) if explain is not None else ""
    reason = "\n".join((sentence, excerpt)) if sentence else excerpt
    return False, f"pixi {command} failed: {reason}"


async def run_pixi_lock(
    env_dir: str | Path,
    timeout: int = _PIXI_LOCK_TIMEOUT,
    emit: EmitCallback | None = None,
    job_id: str | None = None,
    explain: Callable[[Sequence[str]], str] = explain_incompatible_tools,
) -> tuple[bool, str]:
    """Run `pixi lock` in the environment directory.

    When *emit* is provided, stdout/stderr are streamed in real time via
    ``emit("install.log", {"job_id": ..., "stream": "stdout|stderr", "message": ...})``.

    A failure because two of the workflow's tools exclude each other names
    them in one sentence in front of pixi's own text. *explain* finds that
    sentence in the lines pixi printed, and may be replaced.

    Returns (success, message).
    """
    env_dir = Path(env_dir)
    if not (env_dir / "pixi.toml").exists():
        return False, "Manifest not found"

    pixi = await asyncio.to_thread(get_pixi_path)
    if pixi is None:
        return False, "pixi executable not found"
    return await _run_pixi(
        pixi, env_dir, ["lock"], timeout=timeout, emit=emit, job_id=job_id,
        done_message="Lockfile updated",
        explain=explain,
    )


async def run_pixi_install(
    env_dir: str | Path,
    timeout: int = _PIXI_INSTALL_TIMEOUT,
    emit: EmitCallback | None = None,
    job_id: str | None = None,
    locked: bool = False,
    all_environments: bool = False,
) -> tuple[bool, str]:
    """Run `pixi install` in the environment directory.

    When *emit* is provided, stdout/stderr are streamed in real time via
    ``emit("install.log", {"job_id": ..., "stream": "stdout|stderr", "message": ...})``.

    Returns (success, message).
    """
    env_dir = Path(env_dir)
    manifest = env_dir / "pixi.toml"
    if not manifest.exists():
        return False, "Manifest not found"

    pixi = await asyncio.to_thread(get_pixi_path)
    if pixi is None:
        return False, "pixi executable not found"

    # Fail before pixi does, with a reason the user can act on: pixi's own
    # message suggests adding the platform, which cannot work when the packages
    # do not exist for it.
    declared = manifest_platforms(manifest)
    host = host_conda_subdir()
    if declared and host not in declared:
        reason = explain_unsupported_platform(declared, host)
        if emit:
            emit("install.log", {"job_id": job_id, "stream": "stderr", "message": reason})
        return False, reason

    args = ["install"]
    if locked:
        args.append("--locked")
    if all_environments:
        args.append("--all")
    return await _run_pixi(
        pixi, env_dir, args, timeout=timeout, emit=emit, job_id=job_id,
        done_message="Environment installed",
    )
