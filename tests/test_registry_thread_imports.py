"""Node code on worker threads and registry lookups never break each other's imports.

Node bodies run in worker threads, outside the registry's import lock, and some
import another builtin family inside a function. The registry imports those
modules when it resolves the family, so a body never imports a builtin module
for the first time. Where an import outside the lock does collide with a lookup
(a custom node's body), the lookup recovers: such a failure is tried again, and
no failure is final.
"""
from __future__ import annotations

import importlib
import json
import logging
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest

from bionodulo.nodes import registry as registry_module
from bionodulo.nodes.registry import NodeRegistry

REPO_ROOT = Path(__file__).resolve().parents[1]
NODE_INDEX: dict[str, str] = json.loads((REPO_ROOT / "bionodulo/nodes/node_index.json").read_text(encoding="utf-8"))
SAMPLE_ID = "bwa_index"
SAMPLE_MODULE = NODE_INDEX[SAMPLE_ID]
NCBI_ADAPTER = "bionodulo.nodes.builtin.ncbi_family.adapter"
# The delays between a node body starting its import on a worker thread and
# the lookup, or the second run, that may collide with it.
STAGGERED_DELAYS = [0.0, 0.005, 0.01, 0.02]


def _fresh_python(script: str, workspace: Path, *args: str) -> dict[str, Any]:
    """Run ``script`` in a new interpreter and return the JSON object it prints last."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("BIONODULO_") or key in {"BIONODULO_STATE_DIR", "BIONODULO_EXTERNAL_BINARY_OFFLINE"}
    }
    env.update(
        BIONODULO_ROOT=str(workspace),
        PYTHONPATH=os.pathsep.join([str(REPO_ROOT), os.environ.get("PYTHONPATH", "")]),
    )
    completed = subprocess.run(
        [sys.executable, "-c", textwrap.dedent(script), *args],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )
    assert completed.returncode == 0, completed.stderr[-4000:]
    return json.loads(completed.stdout.strip().splitlines()[-1])


# ── The registry imports what node code imports inside functions ──────────


def test_resolving_a_node_imports_what_its_family_imports_inside_functions(tmp_path: Path) -> None:
    result = _fresh_python(
        """
        import json, sys
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry.create_isolated()
        registry.get("samtools_sort")
        after_samtools = "bionodulo.nodes.builtin.ncbi_family" in sys.modules
        registry.get("input_fasta")
        print(json.dumps({
            "after_samtools": after_samtools,
            "ncbi_adapter": sys.modules["bionodulo.nodes.builtin.ncbi_family.adapter"].__spec__._initializing,
            "ncbi_nodes": sorted(name for name in sys.modules if name.startswith("bionodulo.nodes.builtin.ncbi_family.")),
            "registered": sorted(registry.all()),
        }))
        """,
        tmp_path,
    )

    # A family whose code imports no other family pulls nothing extra in.
    assert result["after_samtools"] is False
    # input_fasta imports the NCBI adapter inside VALIDATE_INPUTS: it is there,
    # whole, before the node's body can run.
    assert result["ncbi_adapter"] is False
    assert NCBI_ADAPTER in result["ncbi_nodes"]
    # Imported only; its nodes are registered when they are looked up.
    assert "ncbi_efetch" not in result["registered"]


def test_custom_node_extending_a_builtin_family_gets_its_deferred_imports(tmp_path: Path) -> None:
    custom_nodes = tmp_path / "custom_nodes"
    custom_nodes.mkdir()
    (custom_nodes / "reference_from_accession.py").write_text(
        textwrap.dedent(
            """
            from bionodulo.nodes.builtin.input_family.fasta import InputFASTANode

            class ReferenceFromAccessionNode(InputFASTANode):
                NODE_ID = "thread_imports_reference"
                GIT_URL = "https://example.test/reference.git"
            """
        ),
        encoding="utf-8",
    )

    result = _fresh_python(
        f"""
        import json, sys
        from bionodulo.nodes.registry import NodeRegistry

        registry = NodeRegistry.create_isolated()
        registry.load_custom_nodes({str(custom_nodes)!r})
        print(json.dumps({{
            "custom": registry.get("thread_imports_reference") is not None,
            "ncbi_adapter": {NCBI_ADAPTER!r} in sys.modules,
        }}))
        """,
        tmp_path,
    )

    assert result == {"custom": True, "ncbi_adapter": True}


def test_builtin_modules_custom_node_code_imports_inside_functions_are_imported_with_it(tmp_path: Path) -> None:
    custom_nodes = tmp_path / "custom_nodes"
    package = custom_nodes / "accession_tools"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("from .nodes import AccessionLookupNode\n", encoding="utf-8")
    (package / "nodes.py").write_text(
        textwrap.dedent(
            """
            from bionodulo.nodes.base import BaseNode
            from . import helpers


            class AccessionLookupNode(BaseNode):
                NODE_ID = "thread_imports_accession_lookup"
                GIT_URL = "https://example.test/accession-tools.git"

                async def run(self, **kwargs):
                    from bionodulo.nodes.builtin.input_family import fasta
                    from .helpers import polish
                    return {}
            """
        ),
        encoding="utf-8",
    )
    # A submodule the package imports: its functions are read too.
    (package / "helpers.py").write_text(
        "def polish():\n    import bionodulo.nodes.builtin.long_read_family.medaka\n", encoding="utf-8"
    )
    (custom_nodes / "reshape_wrapper.py").write_text(
        textwrap.dedent(
            """
            from bionodulo.nodes.base import BaseNode


            class ReshapeWrapperNode(BaseNode):
                NODE_ID = "thread_imports_reshape_wrapper"
                GIT_URL = "https://example.test/reshape-wrapper.git"

                async def run(self, **kwargs):
                    from bionodulo.nodes.builtin.data_transform_family.reshape_table import ReshapeTableNode
                    from bionodulo.nodes.builtin import thread_imports_absent
                    return {}
            """
        ),
        encoding="utf-8",
    )
    # The loader skips this file, so what it imports is left alone.
    (custom_nodes / "_draft.py").write_text(
        "def later():\n    import bionodulo.nodes.builtin.nim_family.adapter\n", encoding="utf-8"
    )
    expected = [
        "bionodulo.nodes.builtin.data_transform_family.reshape_table",
        "bionodulo.nodes.builtin.input_family.fasta",
        "bionodulo.nodes.builtin.long_read_family.medaka",
        # Imported inside functions of the input family, which is now in use.
        NCBI_ADAPTER,
    ]
    skipped = "bionodulo.nodes.builtin.nim_family.adapter"

    result = _fresh_python(
        f"""
        import json, sys
        from bionodulo.nodes.registry import NodeRegistry

        watched = {[*expected, skipped]!r}
        before = [name for name in watched if name in sys.modules]
        registry = NodeRegistry.create_isolated()
        loaded = registry.load_custom_nodes({str(custom_nodes)!r})
        print(json.dumps({{
            "before": before,
            "loaded": loaded,
            "registered": sorted(node_id for node_id in registry.all() if node_id.startswith("thread_imports_")),
            "whole": {{name: not sys.modules[name].__spec__._initializing for name in watched if name in sys.modules}},
        }}))
        """,
        tmp_path,
    )

    assert result["before"] == []
    assert result["loaded"] == 2
    assert result["registered"] == ["thread_imports_accession_lookup", "thread_imports_reshape_wrapper"]
    assert result["whole"] == dict.fromkeys(expected, True)


def test_a_deferred_module_that_fails_to_import_does_not_fail_the_lookup(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    family = registry_module._family(SAMPLE_MODULE)
    monkeypatch.setattr(registry_module, "_PREPARED_FAMILIES", set())
    monkeypatch.setattr(
        registry_module, "_deferred_imports", lambda: {family: ("bionodulo.nodes.builtin.thread_imports_absent",)}
    )
    registry = NodeRegistry.create_isolated()

    with caplog.at_level(logging.WARNING, logger="bionodulo.nodes.registry"):
        assert registry.get(SAMPLE_ID) is not None

    # The node that needs the module reports it when it runs; the lookup does not.
    assert registry.import_errors == {}
    assert caplog.records == []
    assert family in registry_module._PREPARED_FAMILIES


# ── A node body's import and a lookup of the same family at once ─────────

_BODY_AND_LOOKUP = """
import json, sys, threading, time
from bionodulo.nodes.registry import NodeRegistry

delay = float(sys.argv[1])
registry = NodeRegistry.create_isolated()
assert registry.get("input_fasta") is not None
start = threading.Barrier(2)
body = {}


def node_body():
    # The statement InputFASTANode.VALIDATE_INPUTS runs with source=ncbi, on
    # the worker thread its body runs in.
    start.wait()
    try:
        from bionodulo.nodes.builtin.ncbi_family.adapter import resolve_email, validate_email  # noqa: F401
        body["outcome"] = "ok"
    except Exception as error:
        body["outcome"] = f"{type(error).__name__}: {error}"


thread = threading.Thread(target=node_body)
thread.start()
start.wait()
time.sleep(delay)
looked_up = {node_id: registry.get(node_id) is not None for node_id in ("ncbi_efetch", "sra_download")}
thread.join()
print(json.dumps({"body": body["outcome"], "looked_up": looked_up, "import_errors": registry.import_errors}))
"""


@pytest.mark.parametrize("delay", STAGGERED_DELAYS)
def test_node_body_import_and_family_lookup_at_once_both_succeed(tmp_path: Path, delay: float) -> None:
    result = _fresh_python(_BODY_AND_LOOKUP, tmp_path, str(delay))

    assert result == {
        "body": "ok",
        "looked_up": {"ncbi_efetch": True, "sra_download": True},
        "import_errors": {},
    }


# ── Two runs started together on a fresh process ─────────────────────────

_TWO_RUNS = """
import asyncio, importlib.machinery, io, json, sys, threading, time, urllib.request
from importlib.abc import MetaPathFinder
from pathlib import Path

delay, workspace, pre_import = float(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] == "pre-import"
FASTA = b">stub\\nACGTACGT\\n"


class SlowFamilyImport(MetaPathFinder):
    # Importing the NCBI family takes a few milliseconds on a warm machine; a
    # slow disk or a cold bytecode cache stretches it. Stretched here on worker
    # threads only, so that a body importing it there always overlaps the
    # second run's lookup instead of only now and then.
    def find_spec(self, name, path, target=None):
        if name != "bionodulo.nodes.builtin.ncbi_family" or threading.current_thread() is threading.main_thread():
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        execute = spec.loader.exec_module

        def slow_exec_module(module):
            time.sleep(0.3)
            execute(module)

        spec.loader.exec_module = slow_exec_module
        return spec


sys.meta_path.insert(0, SlowFamilyImport())


class StubResponse(io.BytesIO):
    status = 200
    headers = {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def getheader(self, name, default=None):
        return default


# No network: the FASTA download and the E-utilities request get a stub answer.
urllib.request.urlopen = lambda request, timeout=None: StubResponse(FASTA)
# The input nodes open URLs through an opener of their own, which checks
# every redirect before following it.
urllib.request.OpenerDirector.open = lambda self, request, data=None, timeout=None: StubResponse(FASTA)
import httpx


async def stub_send(self, request, **kwargs):
    return httpx.Response(200, text=FASTA.decode(), request=request)


httpx.AsyncClient.send = stub_send

from bionodulo.nodes import registry as registry_module

if not pre_import:
    # What a custom node's body may do: import a builtin family that nothing
    # imported ahead of it.
    registry_module._deferred_imports = lambda: {}
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.nodes.registry import NodeRegistry

registry = NodeRegistry.create_isolated()
executor = WorkflowExecutor(workspace_dir=workspace, cache_dir=workspace / "cache", registry=registry)

# The second run starts when the first one's body has begun on its worker
# thread: that is where input_fasta, with source=ncbi, imports the NCBI family.
fasta_class = registry.get("input_fasta")
validate_inputs = fasta_class.VALIDATE_INPUTS.__func__
body_started = threading.Event()


def signalling_validate_inputs(cls, inputs):
    if threading.current_thread() is not threading.main_thread():
        body_started.set()
    return validate_inputs(cls, inputs)


fasta_class.VALIDATE_INPUTS = classmethod(signalling_validate_inputs)


def single(node_id, node_type, params):
    return {"nodes": [{"id": node_id, "type": node_type, "position": [0, 0], "params": params}], "edges": []}


# The second run's plan looks a node of the NCBI family up on the event loop.
fasta = single("fasta", "input_fasta", {"reference": "NC_045512.2", "source": "ncbi", "email": "runner@example.org"})
fetch = single("fetch", "ncbi_efetch", {"accessions": "NC_045512.2", "database": "nuccore", "email": "runner@example.org"})


async def main():
    async def later():
        # Bounded: a body that no longer ran on a worker thread would fail the
        # test below rather than hang it.
        deadline = time.monotonic() + 60
        while not body_started.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.001)
        await asyncio.sleep(delay)
        return await executor.execute("fetch", fetch, force=True)

    return await asyncio.gather(executor.execute("fasta", fasta, force=True), later())


first, second = asyncio.run(main())


def summary(result):
    nodes = (result.get("metadata") or {}).get("nodes") or {}
    return {
        "status": result.get("status"),
        "errors": [str(node.get("error")) for node in nodes.values() if node.get("error")],
        "outputs": sorted(next(iter((result.get("outputs") or {}).values()), {})),
    }


print(json.dumps({
    "body_on_worker_thread": body_started.is_set(),
    "fasta": summary(first),
    "fetch": summary(second),
    "again": {node_id: registry.get(node_id) is not None for node_id in ("ncbi_efetch", "sra_download")},
    "import_errors": registry.import_errors,
}))
"""


@pytest.mark.parametrize("delay", STAGGERED_DELAYS)
def test_two_runs_started_together_both_resolve_and_run(tmp_path: Path, delay: float) -> None:
    result = _fresh_python(_TWO_RUNS, tmp_path, str(delay), str(tmp_path), "pre-import")

    assert result["body_on_worker_thread"] is True
    assert result["fasta"] == {"status": "completed", "errors": [], "outputs": ["reference"]}
    assert result["fetch"] == {"status": "completed", "errors": [], "outputs": ["metadata", "records"]}
    assert result["again"] == {"ncbi_efetch": True, "sra_download": True}
    assert result["import_errors"] == {}


def test_body_importing_a_family_beside_a_run_leaves_the_registry_working(tmp_path: Path) -> None:
    result = _fresh_python(_TWO_RUNS, tmp_path, "0.005", str(tmp_path), "no-pre-import")

    # Without the pre-import the first body's own import may fail; the
    # second run and every later lookup of the family still work.
    assert result["body_on_worker_thread"] is True
    assert result["fetch"] == {"status": "completed", "errors": [], "outputs": ["metadata", "records"]}
    assert result["again"] == {"ncbi_efetch": True, "sra_download": True}
    assert result["import_errors"] == {}


# ── A lookup that met an import outside the lock recovers ────────────────

_UNPROTECTED_IMPORT = """
import json, sys, threading, time
from bionodulo.nodes import registry as registry_module

# What a custom node's body may do: import a builtin family that nothing
# imported ahead of it, on a worker thread, outside the registry's lock.
registry_module._deferred_imports = lambda: {}
from bionodulo.nodes.registry import NodeRegistry

delay = float(sys.argv[1])
registry = NodeRegistry.create_isolated()
assert registry.get("input_fasta") is not None
assert "bionodulo.nodes.builtin.ncbi_family" not in sys.modules
start = threading.Barrier(2)
body = {}


def node_body():
    start.wait()
    try:
        from bionodulo.nodes.builtin.ncbi_family.adapter import resolve_email  # noqa: F401
        body["outcome"] = "ok"
    except Exception as error:
        body["outcome"] = type(error).__name__


thread = threading.Thread(target=node_body)
thread.start()
start.wait()
time.sleep(delay)
found = registry.get("ncbi_efetch") is not None
thread.join()
print(json.dumps({
    "found": found,
    "again": registry.get("ncbi_efetch") is not None,
    "import_errors": registry.import_errors,
    "body": body["outcome"],
}))
"""


@pytest.mark.parametrize("delay", STAGGERED_DELAYS)
def test_lookup_recovers_from_an_import_another_thread_has_in_progress(tmp_path: Path, delay: float) -> None:
    result = _fresh_python(_UNPROTECTED_IMPORT, tmp_path, str(delay))

    # The unprotected import itself may still fail (that is what the deferred
    # imports prevent for builtin code); the registry may not.
    assert result["found"] is True
    assert result["again"] is True
    assert result["import_errors"] == {}


# ── Telling a concurrent import from a real failure ──────────────────────


def _half_initialised() -> ImportError:
    return ImportError(
        "cannot import name 'NCBIEFetchNode' from partially initialized module "
        "'bionodulo.nodes.builtin.ncbi_family.efetch' (most likely due to a circular import)"
    )


def _deadlock() -> BaseException:
    deadlock_error = registry_module._DEADLOCK_ERROR
    assert deadlock_error is not None
    return deadlock_error("deadlock detected by _ModuleLock('bionodulo.nodes.builtin.ncbi_family')")


def _wrapped(inner: BaseException) -> BaseException:
    try:
        try:
            raise inner
        except BaseException as error:
            raise RuntimeError("module setup failed") from error
    except RuntimeError as outer:
        return outer


@pytest.mark.parametrize(
    "error,concurrent",
    [
        (_half_initialised(), True),
        (AttributeError("partially initialized module 'pkg' has no attribute 'x' (most likely due to a circular import)"), True),
        (KeyError("bionodulo.nodes.builtin.ncbi_family"), True),
        (_deadlock(), True),
        (_wrapped(_half_initialised()), True),
        (ImportError("No module named 'pysam'"), False),
        (ModuleNotFoundError("No module named 'bionodulo.nodes.builtin.gone'"), False),
        (KeyError("HOME"), False),
        (ValueError("Node class X missing NODE_ID"), False),
        (_wrapped(ValueError("bad")), False),
    ],
)
def test_concurrent_import_failures_are_told_from_real_ones(error: BaseException, concurrent: bool) -> None:
    assert registry_module._is_concurrent_import_failure(error) is concurrent


@pytest.fixture
def flaky_import(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Make the import of SAMPLE_MODULE raise the errors queued in ``state["errors"]`` first."""
    real_import = importlib.import_module
    state: dict[str, Any] = {"errors": [], "attempts": 0}

    def import_module(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == SAMPLE_MODULE:
            state["attempts"] += 1
            if state["errors"]:
                raise state["errors"].pop(0)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("bionodulo.nodes.registry.importlib.import_module", import_module)
    return state


@pytest.mark.parametrize("make_error", [_half_initialised, lambda: KeyError("bionodulo.nodes.builtin.x_family"), _deadlock])
def test_lookup_retries_an_import_that_met_a_concurrent_one(flaky_import: dict[str, Any], make_error: Any) -> None:
    flaky_import["errors"] = [make_error()]
    registry = NodeRegistry.create_isolated()

    assert registry.get(SAMPLE_ID) is not None
    assert flaky_import["attempts"] == 2
    assert registry.import_errors == {}


def _age_failure(registry: NodeRegistry, module_name: str) -> None:
    """Make the recorded failure older than the retry interval, as time passing would."""
    registry._import_failed_at[module_name] -= registry_module._FAILED_IMPORT_RETRY_SECONDS + 1


def test_import_failing_concurrently_every_time_is_tried_again_later(flaky_import: dict[str, Any]) -> None:
    attempts = registry_module._CONCURRENT_IMPORT_ATTEMPTS
    flaky_import["errors"] = [_half_initialised() for _ in range(attempts)]
    registry = NodeRegistry.create_isolated()

    assert registry.get(SAMPLE_ID) is None
    assert flaky_import["attempts"] == attempts
    assert "partially initialized module" in registry.import_errors[SAMPLE_MODULE]

    assert registry.get(SAMPLE_ID) is None
    assert flaky_import["attempts"] == attempts

    _age_failure(registry, SAMPLE_MODULE)
    assert registry.get(SAMPLE_ID) is not None
    assert registry.import_errors == {}
    assert registry._import_failed_at == {}


def test_real_import_failure_is_reported_once_and_tried_again_after_the_interval(
    flaky_import: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    flaky_import["errors"] = [ImportError("No module named 'pysam'"), ImportError("No module named 'pysam'")]
    registry = NodeRegistry.create_isolated()

    with caplog.at_level(logging.WARNING, logger="bionodulo.nodes.registry"):
        assert registry.get(SAMPLE_ID) is None
        assert registry.get(SAMPLE_ID) is None
        assert registry.has(SAMPLE_ID) is False
        # A real failure is not retried on the spot, nor within the interval.
        assert flaky_import["attempts"] == 1

        _age_failure(registry, SAMPLE_MODULE)
        assert registry.get(SAMPLE_ID) is None
        assert flaky_import["attempts"] == 2

    warnings = [record.getMessage() for record in caplog.records]
    assert len(warnings) == 1
    assert SAMPLE_MODULE in warnings[0] and "pysam" in warnings[0]
    assert registry.import_errors[SAMPLE_MODULE] == "ImportError: No module named 'pysam'"

    # The environment was repaired: the next lookup after the interval works.
    _age_failure(registry, SAMPLE_MODULE)
    assert registry.get(SAMPLE_ID) is not None
    assert flaky_import["attempts"] == 3
    assert registry.import_errors == {}


def test_lookup_reads_the_table_again_when_another_thread_registered_the_node(monkeypatch: pytest.MonkeyPatch) -> None:
    node_class = NodeRegistry.create_isolated().get(SAMPLE_ID)
    registry = NodeRegistry.create_isolated()

    def registered_meanwhile(node_id: str) -> bool:
        # Another thread finished importing the module between this thread's
        # first read of the table and its own import attempt.
        registry._nodes[node_id] = node_class  # type: ignore[assignment]
        return False

    monkeypatch.setattr(registry, "_lazy_import", registered_meanwhile)

    assert registry.get(SAMPLE_ID) is node_class
