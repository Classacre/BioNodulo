"""pixi must install on Windows, which the shell-script approach never could.

The reported failure was "failed to install pixi ... HTTP Error 403: Forbidden"
on a Windows laptop. Three independent causes, all fixed by fetching the release
binary instead of running the POSIX install script.
"""

from __future__ import annotations

import io
import tarfile
import zipfile
from pathlib import Path

import pytest

from bionodulo.environments import pixi as ri


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("Windows", "AMD64", "pixi-x86_64-pc-windows-msvc.zip"),
        ("Windows", "ARM64", "pixi-aarch64-pc-windows-msvc.zip"),
        ("Linux", "x86_64", "pixi-x86_64-unknown-linux-musl.tar.gz"),
        ("Linux", "aarch64", "pixi-aarch64-unknown-linux-musl.tar.gz"),
        ("Darwin", "arm64", "pixi-aarch64-apple-darwin.tar.gz"),
        ("Darwin", "x86_64", "pixi-x86_64-apple-darwin.tar.gz"),
    ],
)
def test_every_supported_platform_maps_to_a_real_asset(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: str
) -> None:
    """Windows reports AMD64/ARM64; the release names use x86_64/aarch64."""
    monkeypatch.setattr(ri.platform, "system", lambda: system)
    monkeypatch.setattr(ri.platform, "machine", lambda: machine)

    assert ri._pixi_asset_name() == expected


def test_an_unsupported_platform_is_reported_rather_than_guessed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(ri.platform, "system", lambda: "Plan9")
    monkeypatch.setattr(ri.platform, "machine", lambda: "sparc")

    assert ri._pixi_asset_name() is None


def test_windows_gets_a_zip_and_everyone_else_a_tarball() -> None:
    """The extractor branches on suffix, so this pairing is load-bearing."""
    for (system, _machine), asset in ri._PIXI_ASSETS.items():
        if system == "Windows":
            assert asset.endswith(".zip")
        else:
            assert asset.endswith(".tar.gz")


def test_the_executable_is_pulled_out_of_a_zip(tmp_path: Path) -> None:
    archive = tmp_path / "pixi.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("pixi.exe", b"windows-binary")
        zf.writestr("README.md", b"noise")
    target = tmp_path / "bin" / "pixi.exe"
    target.parent.mkdir()

    ri._extract_pixi(archive, "pixi.exe", target)

    assert target.read_bytes() == b"windows-binary"


def test_the_executable_is_pulled_out_of_a_tarball(tmp_path: Path) -> None:
    archive = tmp_path / "pixi.tar.gz"
    payload = b"unix-binary"
    with tarfile.open(archive, "w:gz") as tf:
        info = tarfile.TarInfo("pixi")
        info.size = len(payload)
        tf.addfile(info, io.BytesIO(payload))
    target = tmp_path / "bin" / "pixi"
    target.parent.mkdir()

    ri._extract_pixi(archive, "pixi", target)

    assert target.read_bytes() == payload


def test_a_missing_executable_fails_loudly(tmp_path: Path) -> None:
    """Silently writing nothing would surface much later as "pixi not found"."""
    archive = tmp_path / "pixi.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        info = tarfile.TarInfo("something-else")
        info.size = 0
        tf.addfile(info, io.BytesIO(b""))
    target = tmp_path / "pixi"

    with pytest.raises(RuntimeError, match="not found inside"):
        ri._extract_pixi(archive, "pixi", target)


def test_a_user_agent_is_set() -> None:
    """GitHub answers urllib's default User-Agent with 403 Forbidden."""
    assert ri._USER_AGENT
    assert "python-urllib" not in ri._USER_AGENT.lower()


def test_no_shell_is_invoked_anywhere_in_the_installer() -> None:
    """Stock Windows has no bash; the old installer shelled out to it.

    Comments are stripped first: the module explains the old approach, and
    matching that prose would make this pass or fail for the wrong reason.
    """
    code = "\n".join(
        line
        for line in Path(ri.__file__).read_text(encoding="utf-8").splitlines()
        if not line.lstrip().startswith("#")
    )

    assert "install.sh" not in code
    assert '"bash"' not in code
    assert "pixi.sh/install" not in code


def _zip_with(name: str, payload: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr(name, payload)
    return buffer.getvalue()


class _Download:
    """Stands in for urlopen and remembers which URL was asked for."""

    def __init__(self, body: bytes) -> None:
        self.body = body
        self.urls: list[str] = []

    def __call__(self, request, timeout=None):  # noqa: ANN001 - urllib signature
        self.urls.append(request.full_url)
        body = self.body

        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, *_exc):
                return False

            def read(self) -> bytes:
                return body

        return _Response()


def _windows_x64(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(ri.platform, "system", lambda: "Windows")
    monkeypatch.setattr(ri.platform, "machine", lambda: "AMD64")
    monkeypatch.setattr(ri, "_PIXI_BIN", Path("bin") / "pixi.exe")
    return "pixi-x86_64-pc-windows-msvc.zip"


def test_every_asset_has_a_published_digest() -> None:
    assert set(ri.PIXI_SHA256) == set(ri._PIXI_ASSETS.values())
    assert all(len(digest) == 64 for digest in ri.PIXI_SHA256.values())


def test_the_pinned_version_is_downloaded_never_latest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import hashlib
    import urllib.request

    asset = _windows_x64(monkeypatch)
    archive = _zip_with("pixi.exe", b"pinned-binary")
    download = _Download(archive)
    monkeypatch.setattr(urllib.request, "urlopen", download)
    monkeypatch.setitem(ri.PIXI_SHA256, asset, hashlib.sha256(archive).hexdigest())
    monkeypatch.setattr(ri, "_start_problem", lambda pixi, timeout: None)

    assert ri.install_managed_pixi(prefix=tmp_path) is True

    (url,) = download.urls
    assert f"/releases/download/v{ri.PIXI_VERSION}/{asset}" in url
    assert "latest" not in url
    assert (tmp_path / "bin" / "pixi.exe").read_bytes() == b"pinned-binary"
    assert (tmp_path / "bin" / "pixi.version").read_text(encoding="ascii") == f"{ri.PIXI_VERSION}\n"
    assert not (tmp_path / "bin" / asset).exists()


def test_a_download_that_does_not_match_its_digest_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import urllib.request

    asset = _windows_x64(monkeypatch)
    monkeypatch.setattr(urllib.request, "urlopen", _Download(_zip_with("pixi.exe", b"tampered")))
    messages: list[tuple[str, str]] = []

    installed = ri.install_managed_pixi(
        prefix=tmp_path, emit=lambda level, data: messages.append((level, data["message"])),
    )

    assert installed is False
    assert not (tmp_path / "bin" / "pixi.exe").exists()
    assert not (tmp_path / "bin" / asset).exists()
    assert any(level == "error" and "sha256" in message for level, message in messages)


def test_a_pixi_of_another_version_is_reported_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    binary = tmp_path / "pixi"
    binary.write_bytes(b"pixi")
    asked: list[str] = []

    def ask(path: Path) -> str:
        asked.append(str(path))
        return "0.84.2"

    monkeypatch.setattr(ri, "_ask_version", ask)

    with caplog.at_level("WARNING", logger=ri.__name__):
        assert ri.warn_if_unpinned(binary) == "0.84.2"
        assert ri.warn_if_unpinned(binary) == "0.84.2"

    assert asked == [str(binary)]
    warnings = [record for record in caplog.records if "0.84.2" in record.getMessage()]
    assert len(warnings) == 1
    assert ri.PIXI_VERSION in warnings[0].getMessage()


def test_the_managed_copy_states_its_version_without_being_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("BIONODULO_PIXI_ROOT", str(tmp_path))
    managed = ri.managed_pixi_path()
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b"pixi")
    (managed.parent / "pixi.version").write_text(f"{ri.PIXI_VERSION}\n", encoding="ascii")
    monkeypatch.setattr(ri, "_ask_version", lambda _path: pytest.fail("the managed copy was run"))

    assert ri.pixi_version(managed) == ri.PIXI_VERSION


def test_the_version_is_read_from_pixi_itself(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import subprocess

    def run(command, **_kwargs):  # noqa: ANN001 - subprocess signature
        return subprocess.CompletedProcess(command, 0, stdout="pixi 0.75.0\n", stderr="")

    monkeypatch.setattr(ri.subprocess, "run", run)

    assert ri._ask_version(tmp_path / "pixi") == "0.75.0"


def test_pixi_is_asked_its_version_without_the_credentials_of_the_process(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import subprocess

    environments: list[dict[str, str]] = []

    def run(command, **kwargs):  # noqa: ANN001 - subprocess signature
        environments.append(kwargs["env"])
        return subprocess.CompletedProcess(command, 0, stdout="pixi 0.75.0\n", stderr="")

    monkeypatch.setenv("BIONODULO_RUN_TOKEN", "stand-in")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "stand-in")
    monkeypatch.setenv("BIONODULO_PROBE_SETTING", "kept")
    monkeypatch.setattr(ri.subprocess, "run", run)

    assert ri._ask_version(tmp_path / "pixi") == "0.75.0"
    [environment] = environments
    assert environment["BIONODULO_PROBE_SETTING"] == "kept"
    assert "BIONODULO_RUN_TOKEN" not in environment
    assert "AWS_SECRET_ACCESS_KEY" not in environment


# ---------------------------------------------------------------------------
# An installation that is cut off
# ---------------------------------------------------------------------------


@pytest.fixture
def _managed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """The managed location in a folder of its own, with no pixi on PATH; what it would hold."""
    monkeypatch.setenv("BIONODULO_PIXI_ROOT", str(tmp_path))
    monkeypatch.setattr(ri.shutil, "which", lambda _name: None)
    return ri.managed_pixi_path()


def _published(monkeypatch: pytest.MonkeyPatch, program: bytes) -> None:
    """Make the pinned download hold *program*, for the system the test runs on."""
    import hashlib
    import urllib.request

    asset = ri._pixi_asset_name()
    if asset is None:
        pytest.skip("pixi publishes no build for this system")
    if asset.endswith(".zip"):
        archive = _zip_with("pixi.exe", program)
    else:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as tf:
            info = tarfile.TarInfo("pixi")
            info.size = len(program)
            tf.addfile(info, io.BytesIO(program))
        archive = buffer.getvalue()
    monkeypatch.setattr(urllib.request, "urlopen", _Download(archive))
    monkeypatch.setitem(ri.PIXI_SHA256, asset, hashlib.sha256(archive).hexdigest())


def _install(messages: list[str] | None = None) -> bool:
    return ri.install_managed_pixi(
        emit=lambda _level, data: messages.append(data["message"]) if messages is not None else None,
    )


def test_a_full_disk_leaves_no_half_pixi_behind(_managed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _published(monkeypatch, b"x" * 100_000)
    write = Path.write_bytes

    def full(self: Path, data: bytes) -> int:
        if self.name.startswith("pixi") and len(data) == 100_000:
            write(self, data[:5000])
            raise OSError(28, "No space left on device")
        return write(self, data)

    monkeypatch.setattr(Path, "write_bytes", full)

    assert _install() is False

    assert not ri.is_pixi_installed()
    assert list(_managed.parent.iterdir()) == []


def test_a_download_that_does_not_start_is_not_installed(_managed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The checksum fits and the file is whole, and still it is no program for this computer."""
    _published(monkeypatch, b"no program at all")
    messages: list[str] = []

    assert _install(messages) is False

    assert not ri.is_pixi_installed()
    assert "does not start on this computer" in messages[-1]
    assert list(_managed.parent.iterdir()) == []


def test_a_failed_reinstallation_keeps_the_pixi_that_works(_managed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _managed.parent.mkdir(parents=True)
    _managed.write_bytes(b"works")
    marker = _managed.parent / "pixi.version"
    marker.write_text("0.70.0\n", encoding="ascii")
    _published(monkeypatch, b"no program at all")

    assert ri.install_managed_pixi(force=True) is False

    assert _managed.read_bytes() == b"works"
    assert marker.read_text(encoding="ascii") == "0.70.0\n"


def test_half_a_pixi_of_an_earlier_release_is_installed_again(_managed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _managed.parent.mkdir(parents=True)
    _managed.write_bytes(b"MZ" + b"x" * 5000)
    if ri.platform.system() != "Windows":
        _managed.chmod(0o755)

    assert not ri.is_pixi_installed()

    _published(monkeypatch, b"whole")
    started = ri._start_problem
    monkeypatch.setattr(
        ri, "_start_problem", lambda pixi, timeout: None if "partial" in pixi.name else started(pixi, timeout),
    )
    assert _install() is True
    assert _managed.read_bytes() == b"whole"
    assert ri.is_pixi_installed()


@pytest.fixture
def _theirs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Somebody's own pixi 0.60.0 in the folder of pixi's installer, which alpha.10 filled too; none on PATH, none managed."""
    monkeypatch.delenv("BIONODULO_PIXI_ROOT", raising=False)
    monkeypatch.setattr(ri, "_DEFAULT_ROOT", tmp_path / "ours")
    monkeypatch.setattr(ri, "_SHARED_ROOT", tmp_path / "theirs")
    monkeypatch.setattr(ri.shutil, "which", lambda _name: None)
    monkeypatch.setattr(ri, "_start_problem", lambda _pixi, timeout: None)
    monkeypatch.setattr(ri, "_ask_version", lambda pixi: "0.60.0" if pixi.read_bytes() == b"theirs" else ri.PIXI_VERSION)
    pixi = tmp_path / "theirs" / ri._PIXI_BIN
    pixi.parent.mkdir(parents=True)
    pixi.write_bytes(b"theirs")
    return pixi


def test_a_pixi_of_another_version_is_kept_and_the_pinned_one_goes_beside_it(
    _theirs: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An older one cannot read the committed locks. It was used all the same, and nothing ever fetched the right one."""
    assert ri.get_pixi_path() == _theirs and ri.is_pixi_installed()
    assert not ri.has_pinned_pixi()

    _published(monkeypatch, b"ours")
    assert _install() is True

    assert ri.get_pixi_path() == ri.managed_pixi_path() != _theirs
    assert ri.has_pinned_pixi()
    assert _theirs.read_bytes() == b"theirs"


def test_a_pixi_of_the_pinned_version_is_used_wherever_it_is(_theirs: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ri, "_ask_version", lambda _pixi: ri.PIXI_VERSION)

    assert ri.get_pixi_path() == _theirs
    assert ri.has_pinned_pixi()


def test_a_managed_copy_of_an_earlier_release_is_replaced(_managed: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _managed.parent.mkdir(parents=True)
    _managed.write_bytes(b"earlier")
    (_managed.parent / "pixi.version").write_text("0.70.0\n", encoding="ascii")
    monkeypatch.setattr(ri, "_start_problem", lambda _pixi, timeout: None)
    assert ri.is_pixi_installed() and not ri.has_pinned_pixi()

    _published(monkeypatch, b"whole")
    assert _install() is True

    assert _managed.read_bytes() == b"whole"
    assert ri.has_pinned_pixi()


def test_the_message_of_a_failed_installation_begins_with_the_cause() -> None:
    warnings = [f" WARN Encountered ambiguous version specifier `{number}.8`, could be `{number}.8.*`" for number in range(20)]
    cause = ["Error:   x failed to fetch seqkit-2.10.1.tar.bz2", "  |-> error sending request", "  `-> dns error"]

    assert ri._pixi_failure_excerpt([*warnings, *cause], []).splitlines() == cause
    assert ri._pixi_failure_excerpt(warnings, []).endswith(warnings[-1])


def test_a_pixi_that_does_not_start_fails_the_step_and_can_be_installed_again(
    _managed: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import asyncio

    _managed.parent.mkdir(parents=True)
    _managed.write_bytes(b"MZ" + b"x" * 5000)
    if ri.platform.system() != "Windows":
        _managed.chmod(0o755)
    (_managed.parent / "pixi.version").write_text(f"{ri.PIXI_VERSION}\n", encoding="ascii")
    assert ri.is_pixi_installed(), "the marker is believed"
    environment = tmp_path / "environment"
    environment.mkdir()
    (environment / "pixi.toml").write_text("[workspace]\n", encoding="utf-8")

    ok, message = asyncio.run(ri.run_pixi_lock(environment))

    assert not ok
    assert "could not be started" in message and "Install pixi again" in message
    assert not ri.is_pixi_installed(), "the app offers the installation again"


def test_a_folder_pixi_cannot_be_started_in_is_not_blamed_on_pixi(
    _managed: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    import asyncio

    _managed.parent.mkdir(parents=True)
    _managed.write_bytes(b"MZ" + b"x" * 5000)
    if ri.platform.system() != "Windows":
        _managed.chmod(0o755)
    marker = _managed.parent / "pixi.version"
    marker.write_text(f"{ri.PIXI_VERSION}\n", encoding="ascii")
    environment = tmp_path / "environment"
    environment.mkdir()
    (environment / "pixi.toml").write_text("[workspace]\n", encoding="utf-8")
    sentence = "This folder has too long a path. Move the workspace to a folder with a shorter path."

    def no_short_name(folder: Path) -> str:
        assert folder == environment
        raise OSError(sentence)

    monkeypatch.setattr(ri, "working_folder", no_short_name)

    assert asyncio.run(ri.run_pixi_lock(environment)) == (False, sentence)
    assert asyncio.run(ri.run_pixi_install(environment)) == (False, sentence)
    assert marker.is_file()
    assert ri.is_pixi_installed(), "a pixi that works stays installed"


def test_a_slow_first_start_is_no_reason_to_refuse_a_download(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import subprocess

    def run(command, **kwargs):  # noqa: ANN001 - subprocess signature
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(ri.subprocess, "run", run)

    assert ri._start_problem(tmp_path / "pixi", timeout=1) is None
