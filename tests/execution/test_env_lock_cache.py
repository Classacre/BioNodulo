"""Environment locks that come from a cache, not from a committed repo bundle.

Cloud workers refuse to solve environments at runtime, so every run needs an
exact ``pixi.toml``/``pixi.lock`` pair. Committing one bundle per environment
only works for the curated templates: the moment a user edits a workflow into a
different package set, the environment ID is unknown and the run dies *after* a
VM is already provisioned.

The first tests pin the seam that lets a lock be supplied from elsewhere while
keeping the worker's rule intact: it still never solves, it only installs a lock
it was handed, and a stale or partial bundle is still a hard error. The later
ones cover the object-storage cache that fills the seam. The lock cache must
never break a run, and never serve the wrong lock.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from bionodulo.environments import lockfiles
from bionodulo.environments.lockfiles import (
    environment_lock_available,
    materialize_committed_environment,
    set_lock_cache,
)
from bionodulo.environments.plan import (
    WorkflowEnvironmentPlan,
    _manifest_text_for_plan,
    get_environment_plan_id,
)
from bionodulo.execution import env_lock_cache

PACKAGES = ("samtools", "bwa")
UNKNOWN = WorkflowEnvironmentPlan(default_packages=("definitely-not-a-real-package-xyz",))


@pytest.fixture(autouse=True)
def _clear_cache():
    """No test may leak a cache into another."""
    set_lock_cache(None)
    yield
    set_lock_cache(None)


def test_no_cache_and_no_committed_bundle_still_returns_none(tmp_path: Path) -> None:
    """Unchanged behaviour: an unknown package set has no lock."""
    assert materialize_committed_environment(tmp_path, UNKNOWN) is None
    assert environment_lock_available(UNKNOWN) is False


def test_cache_supplies_a_lock_when_no_committed_bundle_exists(tmp_path: Path) -> None:
    manifest_text = _manifest_text_for_plan(UNKNOWN)
    lock_bytes = b"version: 6\n# solved at submit time\n"
    seen: list[tuple[str, str]] = []

    def cache(env_id: str, platform: str):
        seen.append((env_id, platform))
        return manifest_text, lock_bytes

    set_lock_cache(cache)
    digest = materialize_committed_environment(tmp_path, UNKNOWN)

    assert digest == hashlib.sha256(lock_bytes).hexdigest()
    assert (tmp_path / "pixi.toml").read_text(encoding="utf-8") == manifest_text
    assert (tmp_path / "pixi.lock").read_bytes() == lock_bytes
    assert seen == [(get_environment_plan_id(UNKNOWN), "linux-64")]


def test_committed_bundle_wins_over_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The repo is the source of truth for curated environments."""
    called = False

    def cache(env_id: str, platform: str):
        nonlocal called
        called = True
        return "poisoned", b"poisoned"

    # Stand up a committed bundle for a package set that has none, so this
    # asserts precedence rather than depending on which locks happen to exist.
    plan = WorkflowEnvironmentPlan(default_packages=PACKAGES)
    locks_root = tmp_path / "locks"
    bundle = locks_root / get_environment_plan_id(plan)
    bundle.mkdir(parents=True)
    (bundle / "pixi.toml").write_text(_manifest_text_for_plan(plan), encoding="utf-8")
    (bundle / "pixi.lock").write_bytes(b"committed-lock")
    monkeypatch.setattr(lockfiles, "_COMMITTED_LOCKS_ROOT", locks_root)

    set_lock_cache(cache)
    env_dir = tmp_path / "env"
    digest = materialize_committed_environment(env_dir, plan)

    assert called is False, "cache must not be consulted when a bundle is committed"
    assert (env_dir / "pixi.lock").read_bytes() == b"committed-lock"
    assert digest == hashlib.sha256(b"committed-lock").hexdigest()


def test_cache_miss_is_not_an_error(tmp_path: Path) -> None:
    set_lock_cache(lambda env_id, platform: None)
    assert materialize_committed_environment(tmp_path, UNKNOWN) is None


def test_cache_manifest_must_match_the_plan(tmp_path: Path) -> None:
    """A cached bundle whose manifest drifted is a hard error, never installed.

    Same guard the committed path has: the lock must belong to the exact
    environment we asked for.
    """
    set_lock_cache(lambda env_id, platform: ("[project]\nname = 'wrong'\n", b"lock"))
    with pytest.raises(RuntimeError, match="stale"):
        materialize_committed_environment(tmp_path, UNKNOWN)
    assert not (tmp_path / "pixi.lock").exists()


def test_named_environment_plans_also_consult_the_cache(tmp_path: Path) -> None:
    plan = WorkflowEnvironmentPlan(
        default_packages=("samtools",),
        named_environments=(("tools", ("definitely-not-a-real-package-xyz",)),),
    )
    manifest_text = _manifest_text_for_plan(plan)
    lock_bytes = b"version: 6\n# named env\n"
    seen: list[tuple[str, str]] = []

    def cache(env_id: str, platform: str):
        seen.append((env_id, platform))
        return manifest_text, lock_bytes

    set_lock_cache(cache)
    digest = materialize_committed_environment(tmp_path, plan)

    assert digest == hashlib.sha256(lock_bytes).hexdigest()
    assert seen == [(get_environment_plan_id(plan), "linux-64")]


def test_cache_is_asked_for_the_target_platform(tmp_path: Path) -> None:
    """Platform namespacing: an aarch64 lock must never satisfy a linux-64 run.

    The environment ID deliberately does not hash the platform, so the cache
    key must carry it or a Graviton-solved lock could be served to an x86 run.
    """
    manifest_text = _manifest_text_for_plan(UNKNOWN)
    seen: list[str] = []

    def cache(env_id: str, platform: str):
        seen.append(platform)
        return manifest_text, b"lock"

    set_lock_cache(cache)
    materialize_committed_environment(tmp_path, UNKNOWN, platform="linux-aarch64")
    assert seen == ["linux-aarch64"]


def test_lock_availability_reads_the_committed_bundle_without_writing(tmp_path: Path) -> None:
    def cache(env_id: str, platform: str):
        raise AssertionError("a committed bundle must not ask the cache")

    set_lock_cache(cache)
    committed = WorkflowEnvironmentPlan(default_packages=("samtools",))

    assert environment_lock_available(committed) is True


def test_a_found_lock_is_remembered_and_a_miss_is_asked_again() -> None:
    manifest_text = _manifest_text_for_plan(UNKNOWN)
    answers: list[tuple[str, bytes] | None] = [None, (manifest_text, b"lock")]
    asked: list[str] = []

    def cache(env_id: str, platform: str):
        asked.append(env_id)
        return answers.pop(0) if answers else (manifest_text, b"lock")

    set_lock_cache(cache)

    assert environment_lock_available(UNKNOWN) is False
    # Solved and published in the meantime: the next question sees it.
    assert environment_lock_available(UNKNOWN) is True
    assert environment_lock_available(UNKNOWN) is True
    assert len(asked) == 2

    # Registering the same source again keeps what is known; another source does not.
    set_lock_cache(cache)
    assert environment_lock_available(UNKNOWN) is True
    assert len(asked) == 2
    set_lock_cache(lambda env_id, platform: None)
    assert environment_lock_available(UNKNOWN) is False


def test_lock_availability_rejects_a_stale_cached_manifest() -> None:
    set_lock_cache(lambda env_id, platform: ("[project]\nname = 'wrong'\n", b"lock"))

    with pytest.raises(RuntimeError, match="stale"):
        environment_lock_available(UNKNOWN)


class FakeS3:
    def __init__(self, objects: dict[str, bytes] | None = None, fail: bool = False):
        self.objects = dict(objects or {})
        self.fail = fail
        self.puts: list[str] = []

    def get_object(self, Bucket: str, Key: str):  # noqa: N803 - boto3 kwarg names
        if self.fail:
            raise RuntimeError("storage unavailable")
        if Key not in self.objects:
            raise KeyError(Key)
        return {"Body": _Body(self.objects[Key])}

    def put_object(self, Bucket: str, Key: str, Body: bytes):  # noqa: N803
        if self.fail:
            raise RuntimeError("storage unavailable")
        self.objects[Key] = Body
        self.puts.append(Key)


class _Body:
    def __init__(self, data: bytes):
        self._data = data

    def read(self) -> bytes:
        return self._data


def _install(monkeypatch: pytest.MonkeyPatch, s3: FakeS3) -> None:
    """Turn the object-storage cache on, backed by ``s3``."""
    monkeypatch.setenv("ENV_LOCK_CACHE_BUCKET", "locks-bucket")
    monkeypatch.delenv("ENV_LOCK_CACHE_PREFIX", raising=False)
    monkeypatch.setattr(env_lock_cache, "_s3", lambda: s3)


def test_disabled_without_a_bucket(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENV_LOCK_CACHE_BUCKET", raising=False)
    assert env_lock_cache.cache_enabled() is False
    assert env_lock_cache.fetch("abc", "linux-64") is None
    assert env_lock_cache.install() is False


def test_key_separates_platforms() -> None:
    x86 = env_lock_cache.cache_key("abc", "linux-64", "pixi.lock")
    arm = env_lock_cache.cache_key("abc", "linux-aarch64", "pixi.lock")
    assert x86 != arm, "an aarch64 lock must not collide with a linux-64 lock"
    assert "linux-64" in x86 and "linux-aarch64" in arm


def test_round_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    s3 = FakeS3()
    _install(monkeypatch, s3)

    assert env_lock_cache.publish("abc", "linux-64", "[project]\n", b"version: 6\n") is True
    assert env_lock_cache.fetch("abc", "linux-64") == ("[project]\n", b"version: 6\n")


def test_publish_writes_the_lock_last(monkeypatch: pytest.MonkeyPatch) -> None:
    """fetch() reads the manifest first, so a torn write must look like a miss."""
    s3 = FakeS3()
    _install(monkeypatch, s3)
    env_lock_cache.publish("abc", "linux-64", "[project]\n", b"lock")
    assert s3.puts[-1].endswith("pixi.lock")


def test_miss_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, FakeS3())
    assert env_lock_cache.fetch("nothing-here", "linux-64") is None


def test_storage_failure_is_a_miss_not_an_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cache outage must never fail a run."""
    _install(monkeypatch, FakeS3(fail=True))
    assert env_lock_cache.fetch("abc", "linux-64") is None
    assert env_lock_cache.publish("abc", "linux-64", "[project]\n", b"lock") is False


def test_empty_lock_is_not_served(monkeypatch: pytest.MonkeyPatch) -> None:
    s3 = FakeS3()
    _install(monkeypatch, s3)
    s3.objects[env_lock_cache.cache_key("abc", "linux-64", "pixi.toml")] = b"[project]\n"
    s3.objects[env_lock_cache.cache_key("abc", "linux-64", "pixi.lock")] = b""
    assert env_lock_cache.fetch("abc", "linux-64") is None


def test_refuses_to_publish_an_empty_bundle(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, FakeS3())
    with pytest.raises(ValueError):
        env_lock_cache.publish("abc", "linux-64", "", b"lock")
    with pytest.raises(ValueError):
        env_lock_cache.publish("abc", "linux-64", "[project]\n", b"")


def test_install_wires_the_manifest_fallback(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    """End to end: a published bundle satisfies materialize_committed_environment."""
    plan = WorkflowEnvironmentPlan(default_packages=("definitely-not-a-real-package-xyz",))
    manifest_text = _manifest_text_for_plan(plan)
    env_id = get_environment_plan_id(plan)

    s3 = FakeS3()
    _install(monkeypatch, s3)
    env_lock_cache.publish(env_id, "linux-64", manifest_text, b"version: 6\n")
    assert env_lock_cache.install() is True

    digest = materialize_committed_environment(tmp_path, plan)
    assert digest is not None
    assert (tmp_path / "pixi.lock").read_bytes() == b"version: 6\n"
