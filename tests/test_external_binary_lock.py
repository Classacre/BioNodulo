"""A vendor binary is provisioned once, and only nodes that need one wait for a thread.

Nodes provision their binary from a worker thread (``CommandNode.run``) or
straight from the event loop (nodes with their own ``run()``, such as the
dorado basecaller). Two callers at once used to share one staging directory,
and the second one cleared it under the first one's download.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import hashlib
import io
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from bionodulo.execution import external_binary
from bionodulo.nodes.command_node import CommandNode


def _tarball(name: str) -> bytes:
    payload = b"#!/bin/sh\n"
    info = tarfile.TarInfo(f"{name}-1.0-linux-x64/bin/{name}")
    info.size = len(payload)
    info.mode = 0o755
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as handle:
        handle.addfile(info, io.BytesIO(payload))
    return stream.getvalue()


def _vendor_node(name: str) -> type:
    class _Vendor:
        REQUIRED_EXECUTABLES = [name]
        ENVIRONMENT = {
            "provisioning": "external_worker_binary",
            "source": f"https://vendor.example/{name}-1.0-linux-x64.tar.gz",
            "version": "1.0",
            "sha256": hashlib.sha256(_tarball(name)).hexdigest(),
        }

    return _Vendor


@pytest.fixture
def isolated_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "extbin"
    monkeypatch.setenv("EXTERNAL_BINARY_DIR", str(root))
    monkeypatch.delenv("REFERENCE_CACHE_BUCKET", raising=False)
    # conftest forbids downloads suite-wide; these tests stub the download.
    monkeypatch.delenv("BIONODULO_EXTERNAL_BINARY_OFFLINE", raising=False)
    return root


def test_a_second_caller_during_the_download_waits_for_it_and_downloads_nothing(
    isolated_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    node = _vendor_node("cp12probe")
    downloads: list[str] = []
    started = threading.Event()
    finish = threading.Event()

    def _slow_download(url: str, destination: Path) -> None:
        downloads.append(url)
        started.set()
        assert finish.wait(timeout=30)
        destination.write_bytes(_tarball("cp12probe"))

    monkeypatch.setattr(external_binary, "_download", _slow_download)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(external_binary.provision, node, "cp12probe")
        assert started.wait(timeout=30)
        second = pool.submit(external_binary.env_with_binary, node, None)
        # Give the second caller time to reach the staging directory.
        time.sleep(0.3)
        finish.set()
        bin_dir = first.result(timeout=30)
        env = second.result(timeout=30)

    assert len(downloads) == 1
    assert bin_dir is not None and (bin_dir / "cp12probe").is_file()
    assert env is not None and env["PATH"].startswith(str(bin_dir))


def test_different_binaries_download_at_the_same_time(
    isolated_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    both_downloading = threading.Barrier(2, timeout=30)

    def _download(url: str, destination: Path) -> None:
        # Fails with BrokenBarrierError if one download waits for the other.
        both_downloading.wait()
        destination.write_bytes(_tarball(url.rsplit("/", 1)[-1].split("-", 1)[0]))

    monkeypatch.setattr(external_binary, "_download", _download)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(external_binary.provision, _vendor_node(name), name) for name in ("cp12one", "cp12two")]
        bin_dirs = [future.result(timeout=60) for future in futures]

    assert [(bin_dir / name).is_file() for bin_dir, name in zip(bin_dirs, ("cp12one", "cp12two"))] == [True, True]


class _PlainNode(CommandNode):
    NODE_ID = "cp12_plain_probe"
    RETURN_TYPES = ("FILE",)
    RETURN_NAMES = ("report",)
    REQUIRED_EXECUTABLES = ["samtools"]
    ENV_VARS = {"PROBE": "1"}

    @classmethod
    def PLAN_OUTPUTS(cls, inputs: dict[str, Any], output_dir: str | Path) -> list[Path]:
        return [Path(output_dir) / cls.NODE_ID / "report.txt"]

    @classmethod
    def render_command(cls, inputs: dict[str, Any]) -> list[str]:
        return ["samtools", "--version"]


class _RecordingContext:
    def __init__(self) -> None:
        self.calls: list[tuple[Any, Any]] = []

    async def run_command(self, cmd: str | list[str], **kwargs: Any) -> dict[str, Any]:
        self.calls.append((cmd, kwargs["env"]))
        report = Path(kwargs["cwd"]) / _PlainNode.NODE_ID / "report.txt"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("samtools 1.21\n", encoding="utf-8")
        return {"returncode": 0, "stdout": "", "stderr": ""}


def test_a_node_without_a_vendor_binary_starts_while_every_pool_thread_is_busy(tmp_path: Path) -> None:
    context = _RecordingContext()

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        loop.set_default_executor(concurrent.futures.ThreadPoolExecutor(max_workers=1))
        release = threading.Event()
        busy = loop.run_in_executor(None, release.wait)
        try:
            await asyncio.wait_for(_PlainNode().run(output_dir=str(tmp_path), context=context), timeout=5)
        finally:
            release.set()
            await busy

    asyncio.run(scenario())

    assert context.calls == [(["samtools", "--version"], {"PROBE": "1"})]
