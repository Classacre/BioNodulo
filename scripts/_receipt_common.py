"""What the run-receipt scripts share: digests, timestamps and the container call."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import subprocess

from bionodulo.nodes._fsutil import sha256_file as _prefixed_sha256

#: Where the receipt folder's work directory is mounted inside the container.
WORKDIR = "/work"


def sha256_file(path: Path) -> str:
    """The file's digest as receipts record it: bare hex."""
    return _prefixed_sha256(path).removeprefix("sha256:")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def to_posix(argument: str) -> str:
    """A work path a node rendered on Windows, with the slashes a Linux worker would use."""
    return argument.replace("\\", "/") if "\\" in argument and "work" in argument else argument


def docker_run(
    work: Path, image: str, digest: str, argv: list[str], *, timeout: int, text: bool = True
) -> subprocess.CompletedProcess:
    """Run *argv* in the digest-pinned image, with *work* mounted and no network."""
    return subprocess.run([
        "docker", "run", "--rm", "--network", "none", "--cpus", "1", "--memory", "2048m",
        "-v", f"{str(work.resolve()).replace(chr(92), '/')}:{WORKDIR}", "-w", WORKDIR,
        "--entrypoint", "sh", f"{image}@{digest}", "-c", 'exec "$@"', "sh", *argv,
    ], capture_output=True, text=text, timeout=timeout, check=False)
