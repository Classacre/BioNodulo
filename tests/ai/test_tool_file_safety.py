"""Files the assistant writes and reads.

No tool replaces an existing data file, template, custom node or skill folder
other than the one named with an explicit overwrite, and every write goes
through a temporary name, so a write cut short (an error, the size limit, the
tool time limit) never leaves a partial file under the final name. Reads of
workspace files and run logs read no more than they return. The run a failure
is explained from is the open workflow's.
"""
from __future__ import annotations

import asyncio
import json
import os
import tracemalloc
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import bionodulo.ai.tools as tools_module
from bionodulo.ai import skills
from bionodulo.ai.tools import ALLOW_CODE_TOOLS_SETTING, ToolContext, _redact_structured_text, aexecute_tool, execute_tool
from bionodulo.core.config import SettingsManager
from bionodulo.execution.executor import WorkflowExecutor
from bionodulo.execution.queue import RunQueue

MIB = 1024 * 1024


def _ctx(workspace: Path, **extra: Any) -> ToolContext:
    manager = SettingsManager(workspace / "settings.json", persistent=False)
    manager.set(ALLOW_CODE_TOOLS_SETTING, True)
    return ToolContext(
        workflow={"id": "wf-open", "nodes": [], "edges": []},
        settings=SimpleNamespace(project_root=str(workspace), custom_nodes_dir="custom_nodes"),
        settings_manager=manager,
        **extra,
    )


# --- download_dataset -----------------------------------------------------------------


class _Body:
    def __init__(self, size: int, delay: float = 0.0, fail_after: int | None = None) -> None:
        self.size, self.delay, self.fail_after = size, delay, fail_after

    async def __aenter__(self) -> _Body:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    def raise_for_status(self) -> None:
        return None

    async def aiter_bytes(self, chunk_size: int):
        sent = 0
        while sent < self.size:
            if self.fail_after is not None and sent >= self.fail_after:
                raise ConnectionResetError("connection reset by peer")
            if self.delay:
                await asyncio.sleep(self.delay)
            step = min(chunk_size, self.size - sent)
            sent += step
            yield b"d" * step


class _Client:
    bodies: dict[str, _Body] = {}
    portal_rows = ""
    fetched: list[str] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    async def __aenter__(self) -> _Client:
        return self

    async def __aexit__(self, *args: Any) -> bool:
        return False

    def stream(self, method: str, url: str) -> _Body:
        self.fetched.append(url)
        return self.bodies[url]

    async def get(self, url: str) -> SimpleNamespace:
        return SimpleNamespace(text=self.portal_rows, raise_for_status=lambda: None)


@pytest.fixture
def network(monkeypatch: pytest.MonkeyPatch):
    import httpx

    from bionodulo.core import netguard

    async def allow(url: str) -> None:
        return None

    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    monkeypatch.setattr(netguard, "assert_safe_url_async", allow)
    monkeypatch.setattr(netguard, "safe_request_event_hook", lambda: None)
    _Client.bodies = {}
    _Client.fetched = []
    _Client.portal_rows = (
        "run_accession\tfastq_ftp\n"
        "SRR000001\tftp.sra.ebi.ac.uk/vol1/SRR000001_1.fastq.gz;ftp.sra.ebi.ac.uk/vol1/SRR000001_2.fastq.gz\n"
    )
    return _Client


URL = "https://example.org/files/reads.fq.gz"
MATES = ["https://ftp.sra.ebi.ac.uk/vol1/SRR000001_1.fastq.gz", "https://ftp.sra.ebi.ac.uk/vol1/SRR000001_2.fastq.gz"]


def _data(workspace: Path) -> dict[str, int]:
    folder = workspace / "data"
    return {path.name: path.stat().st_size for path in folder.iterdir()} if folder.is_dir() else {}


@pytest.mark.asyncio
async def test_download_never_replaces_an_existing_data_file(tmp_path: Path, network) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "sample_R1.fastq.gz").write_bytes(b"the user's own reads" * 900)
    network.bodies = {URL: _Body(1000)}

    result = await aexecute_tool("download_dataset", {"source": URL, "dest_name": "sample_R1.fastq.gz"}, _ctx(tmp_path))

    assert result["status"] == "error"
    assert "data/sample_R1.fastq.gz already exists" in result["error"]
    assert network.fetched == []
    assert (tmp_path / "data" / "sample_R1.fastq.gz").read_bytes() == b"the user's own reads" * 900
    assert _data(tmp_path) == {"sample_R1.fastq.gz": 18000}


@pytest.mark.asyncio
async def test_an_accession_with_one_file_present_downloads_nothing(tmp_path: Path, network) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "sample_2.fastq.gz").write_bytes(b"mine")
    network.bodies = {url: _Body(1000) for url in MATES}

    result = await aexecute_tool("download_dataset", {"source": "SRR000001", "dest_name": "sample.fastq.gz"},
                                 _ctx(tmp_path))

    assert result["status"] == "error"
    assert "data/sample_2.fastq.gz" in result["error"]
    assert network.fetched == []
    assert _data(tmp_path) == {"sample_2.fastq.gz": 4}


@pytest.mark.asyncio
async def test_a_download_cut_off_by_the_tool_limit_leaves_no_file(tmp_path: Path, network) -> None:
    network.bodies = {url: _Body(64 * MIB, delay=0.02) for url in MATES}

    with pytest.raises(TimeoutError):
        await asyncio.wait_for(aexecute_tool("download_dataset", {"source": "SRR000001"}, _ctx(tmp_path)), 0.3)

    assert _data(tmp_path) == {}


@pytest.mark.asyncio
async def test_a_download_that_fails_part_way_leaves_no_file(tmp_path: Path, network) -> None:
    network.bodies = {URL: _Body(2 * MIB, fail_after=MIB)}

    failed = await aexecute_tool("download_dataset", {"source": URL}, _ctx(tmp_path))

    assert failed["status"] == "error" and "reset" in failed["error"]
    assert _data(tmp_path) == {}


@pytest.mark.asyncio
async def test_an_oversized_download_leaves_no_file(tmp_path: Path, network) -> None:
    network.bodies = {URL: _Body(2 * MIB)}

    oversized = await aexecute_tool("download_dataset", {"source": URL, "max_mb": 1}, _ctx(tmp_path))

    assert oversized["status"] == "error" and "limit" in oversized["error"]
    assert _data(tmp_path) == {}


def test_the_temporary_name_stays_short_whatever_the_target_name(tmp_path: Path) -> None:
    descriptor, temporary = tools_module._temporary_sibling(tmp_path / ("n" * 200 + ".fastq.gz"))
    os.close(descriptor)

    assert temporary.parent == tmp_path
    assert temporary.name.startswith(".") and temporary.name.endswith(".part")
    assert len(temporary.name) <= 80


@pytest.mark.asyncio
async def test_a_finished_download_appears_whole_under_its_name(tmp_path: Path, network) -> None:
    network.bodies = {url: _Body(700_000) for url in MATES}

    result = await aexecute_tool("download_dataset", {"source": "SRR000001"}, _ctx(tmp_path))

    assert result["status"] == "ok", result
    assert [item["bytes"] for item in result["result"]["downloaded"]] == [700_000, 700_000]
    assert _data(tmp_path) == {"SRR000001_1.fastq.gz": 700_000, "SRR000001_2.fastq.gz": 700_000}


# --- save_as_template ------------------------------------------------------------------


def test_save_as_template_never_writes_over_a_shipped_template(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)
    shipped = tmp_path / "rna_seq_pipeline.json"
    shipped.write_text('{"name": "RNA-seq pipeline", "nodes": []}\n', encoding="utf-8")
    original = shipped.read_bytes()
    ctx = ToolContext(workflow={"id": "wf", "name": "Mine", "nodes": [{"id": "n", "type": "note"}], "edges": []})

    result = execute_tool("save_as_template", {"name": "RNA-seq pipeline", "description": "mine"}, ctx)

    assert result["status"] == "ok", result
    assert result["result"]["template_name"] == "rna_seq_pipeline_2"
    assert "left as it was" in result["result"]["note"]
    assert shipped.read_bytes() == original
    saved = json.loads((tmp_path / "rna_seq_pipeline_2.json").read_text(encoding="utf-8"))
    assert saved["name"] == "RNA-seq pipeline (2)"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["rna_seq_pipeline.json", "rna_seq_pipeline_2.json"]


def test_a_template_write_that_fails_leaves_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tools_module, "TEMPLATES_DIR", tmp_path)

    def no_space(temporary: Path, target: Path) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(tools_module, "_publish_new_file", no_space)
    ctx = ToolContext(workflow={"id": "wf", "nodes": [], "edges": []})

    result = execute_tool("save_as_template", {"name": "Mine", "description": "x"}, ctx)

    assert result["status"] == "error"
    assert list(tmp_path.iterdir()) == []


# --- import_skills -----------------------------------------------------------------------


@pytest.fixture
def skill_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("BIONODULO_EDITOR_MODE", raising=False)
    monkeypatch.setattr(skills, "BUNDLED_SKILLS_DIR", tmp_path / "no-bundled")
    monkeypatch.setattr(skills, "USER_SKILLS_DIR", tmp_path / "no-user")
    skills.invalidate_cache()
    yield tmp_path / "ws"
    skills.invalidate_cache()


def _skill(folder: Path, name: str, body: str = "Do the thing.") -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: A skill\n---\n\n{body}\n",
                                     encoding="utf-8", newline="\n")
    return folder


@pytest.mark.parametrize("name", [".", "..", "a/..", "a/b", "a\\b", "C:evil", "con", "NUL.txt", "lpt1",
                                  "trailing.", "tab\there"])
def test_import_skills_refuses_a_name_that_is_not_one_plain_folder(skill_roots: Path, name: str) -> None:
    workspace = skill_roots
    _skill(workspace / "skills" / "keep", "keep", body="Keep me.")
    _skill(workspace / "data" / "pack", name)

    result = execute_tool("import_skills", {"path": "data/pack", "overwrite": True}, _ctx(workspace))

    assert result["status"] == "error", result
    assert result["result"]["imported"] == []
    assert sorted(path.name for path in (workspace / "skills").iterdir()) == ["keep"]
    assert "Keep me." in (workspace / "skills" / "keep" / "SKILL.md").read_text(encoding="utf-8")


def test_overwrite_replaces_only_the_named_skill(skill_roots: Path) -> None:
    workspace = skill_roots
    _skill(workspace / "skills" / "keep", "keep", body="Keep me.")
    _skill(workspace / "skills" / "review", "review", body="Old review.")
    _skill(workspace / "data" / "pack", "review", body="New review.")

    result = execute_tool("import_skills", {"path": "data/pack", "overwrite": True}, _ctx(workspace))

    assert result["status"] == "ok", result
    assert "New review." in (workspace / "skills" / "review" / "SKILL.md").read_text(encoding="utf-8")
    assert "Keep me." in (workspace / "skills" / "keep" / "SKILL.md").read_text(encoding="utf-8")
    assert not [path for path in workspace.iterdir() if path.name.startswith(".skill-import-")]


def test_a_copy_that_fails_part_way_keeps_the_installed_skill(
    skill_roots: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace = skill_roots
    _skill(workspace / "skills" / "review", "review", body="Old review.")
    _skill(workspace / "data" / "pack", "review", body="New review.")
    real_copytree = skills.shutil.copytree

    def copy_then_fail(source: Any, destination: Any, *args: Any, **kwargs: Any) -> Any:
        real_copytree(source, destination, *args, **kwargs)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(skills.shutil, "copytree", copy_then_fail)

    result = execute_tool("import_skills", {"path": "data/pack", "overwrite": True}, _ctx(workspace))

    assert result["status"] == "error"
    assert "Old review." in (workspace / "skills" / "review" / "SKILL.md").read_text(encoding="utf-8")
    assert sorted(path.name for path in (workspace / "skills").iterdir()) == ["review"]
    assert not [path for path in workspace.iterdir() if path.name.startswith(".skill-import-")]


# --- write_custom_node -------------------------------------------------------------------


@pytest.mark.parametrize("name", ["_helper", "__init__", "my.node", "a/b", "../evil", "1abc", "my-node",
                                  "con", "x" * 101, ""])
def test_write_custom_node_refuses_names_the_loader_would_not_load_as_given(tmp_path: Path, name: str) -> None:
    result = execute_tool("write_custom_node", {"name": name, "code": "X = 1\n"}, _ctx(tmp_path))

    assert result["status"] == "error", result
    folder = tmp_path / "custom_nodes"
    assert not folder.exists() or list(folder.iterdir()) == []
    assert not (tmp_path / "evil.py").exists()


def test_write_custom_node_says_which_file_it_wrote(tmp_path: Path) -> None:
    result = execute_tool("write_custom_node", {"name": "MyAligner2", "code": "X = 1\n"}, _ctx(tmp_path))

    assert result["status"] == "ok", result
    module = tmp_path / "custom_nodes" / "MyAligner2.py"
    assert result["result"]["written"] == [str(module)]
    assert "MyAligner2.py" in result["result"]["note"]
    assert sorted(path.name for path in module.parent.iterdir()) == ["MyAligner2.py"]


@pytest.mark.parametrize("failing", ["requirements.txt", "__init__.py"])
def test_a_node_whose_requirements_cannot_be_written_is_taken_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing: str,
) -> None:
    real_write = tools_module._write_new_text_file

    def fail_on_one_file(target: Path, text: str) -> None:
        if target.name == failing:
            raise OSError(28, "No space left on device")
        real_write(target, text)

    monkeypatch.setattr(tools_module, "_write_new_text_file", fail_on_one_file)

    result = execute_tool("write_custom_node", {"name": "my_tool_node", "code": "X = 1\n",
                                                "requirements": ["samtools"]}, _ctx(tmp_path))

    assert result["status"] == "error"
    assert list((tmp_path / "custom_nodes").iterdir()) == []


# --- read_workspace_file -------------------------------------------------------------------


def _peak_bytes(call: Any) -> tuple[Any, int]:
    tracemalloc.start()
    try:
        result = call()
        return result, tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def test_read_workspace_file_reads_only_the_head_it_returns(tmp_path: Path) -> None:
    with (tmp_path / "reads.fastq").open("wb") as handle:
        for index in range(200_000):
            handle.write(b"@read%07d\nACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGTACGT\n+\nIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIIII\n" % index)
    assert (tmp_path / "reads.fastq").stat().st_size > 20 * MIB
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result, peak = _peak_bytes(lambda: execute_tool("read_workspace_file", {"path": "reads.fastq", "max_bytes": 256}, ctx))

    content = result["result"]["content"]
    assert content.startswith("@read0000000\nACGT")
    assert len(content.encode("utf-8")) <= 256
    assert result["result"]["truncated"] is True
    assert peak < MIB, peak


def test_a_character_cut_by_the_limit_is_left_out(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_bytes(("a" * 255 + "é" * 200).encode("utf-8"))
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    content = execute_tool("read_workspace_file", {"path": "notes.txt", "max_bytes": 256}, ctx)["result"]["content"]

    assert content == "a" * 255


def test_a_secret_in_a_head_that_no_longer_parses_is_still_masked(tmp_path: Path) -> None:
    # Whole, the file parses and the value under api_key is masked; cut inside
    # the quoted note it does not parse, and the line-by-line mask applies.
    text = "service:\n  api_key:\n    S-1\n  note: '" + "x" * 1000 + "'\n"
    (tmp_path / "service.yaml").write_text(text, encoding="utf-8", newline="\n")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    whole = execute_tool("read_workspace_file", {"path": "service.yaml"}, ctx)["result"]["content"]
    head = execute_tool("read_workspace_file", {"path": "service.yaml", "max_bytes": 300}, ctx)["result"]

    assert "S-1" not in whole
    assert head["truncated"] is True
    assert "S-1" not in head["content"]
    assert "api_key:" in head["content"]


def test_a_secret_key_whose_value_is_on_the_next_lines_is_masked() -> None:
    text = "a: [unclosed\npassword:\n  S-1\nauth:\n  user: bob\n  key: S-2\nhost: h\nthreads:\n  4\n"

    assert _redact_structured_text(text, ".yaml") == (
        "a: [unclosed\npassword:\n  ***\nauth:\n  ***\n  ***\nhost: h\nthreads:\n  4\n"
    )


# --- read_run_logs -----------------------------------------------------------------------


def _old_tail(run_dir: Path, line_cap: int) -> list[str]:
    """What read_run_logs returned when it read every log whole."""
    lines: list[str] = []
    for node_dir in sorted(p for p in run_dir.iterdir() if p.is_dir()):
        for stream in ("stdout", "stderr"):
            path = node_dir / f"{stream}.log"
            if path.is_file():
                lines += [f"[{node_dir.name}/{stream}] {line}"
                          for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    return lines[-line_cap:]


def test_read_run_logs_reads_only_the_tail_of_a_huge_log(tmp_path: Path) -> None:
    node_dir = tmp_path / "runs" / "r1" / "align"
    node_dir.mkdir(parents=True)
    with (node_dir / "stdout.log").open("wb") as handle:
        for index in range(400_000):
            handle.write(b"progress line %07d of a very chatty aligner\n" % index)
    (node_dir / "stderr.log").write_text("warning: low quality\n\nerror: out of disk\n", encoding="utf-8")
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    result, peak = _peak_bytes(lambda: execute_tool("read_run_logs", {"run_id": "r1", "tail": 50}, ctx))

    tail = result["result"]["log_tail"]
    assert tail == _old_tail(tmp_path / "runs" / "r1", 50)
    assert tail[-2:] == ["[align/stderr] warning: low quality", "[align/stderr] error: out of disk"]
    assert tail[0] == "[align/stdout] progress line 0399952 of a very chatty aligner"
    assert peak < MIB, peak


def test_read_run_logs_opens_only_the_files_the_tail_needs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run_dir = tmp_path / "runs" / "r1"
    for index in range(200):
        node_dir = run_dir / f"node_{index:03d}"
        node_dir.mkdir(parents=True)
        (node_dir / "stdout.log").write_text("".join(f"node {index} line {n}\n" for n in range(20)), encoding="utf-8")
        (node_dir / "stderr.log").write_text(f"node {index} done\n", encoding="utf-8")
    read: list[Path] = []
    real_tail = tools_module._tail_lines

    def recording_tail(path: Path, wanted: int, budget: int) -> tuple[list[str], int]:
        read.append(path)
        return real_tail(path, wanted, budget)

    monkeypatch.setattr(tools_module, "_tail_lines", recording_tail)
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    for tail in (1, 25, 2000):
        read.clear()
        result = execute_tool("read_run_logs", {"run_id": "r1", "tail": tail}, ctx)
        assert result["result"]["log_tail"] == _old_tail(run_dir, tail)
    # The longest tail reads 2000 lines, not all 4200, and stops at the files that hold them.
    assert len(read) == 2 * 96


def test_a_line_longer_than_the_read_budget_is_marked_as_cut(tmp_path: Path) -> None:
    node_dir = tmp_path / "runs" / "r1" / "dump"
    node_dir.mkdir(parents=True)
    (node_dir / "stdout.log").write_bytes(b"x" * (3 * MIB))
    ctx = ToolContext(workflow={}, settings=SimpleNamespace(project_root=tmp_path))

    [line] = execute_tool("read_run_logs", {"run_id": "r1"}, ctx)["result"]["log_tail"]

    assert line.startswith("[dump/stdout] …xxx")
    assert len(line) <= tools_module._LOG_TAIL_BUDGET + 20


# --- explain_last_failure ------------------------------------------------------------------


class _Fails:
    RETURN_NAMES = ("done",)

    @classmethod
    def INPUT_TYPES(cls) -> dict[str, Any]:
        return {"required": {}, "optional": {}, "hidden": {}}

    async def run(self, context: Any = None, **_: Any) -> dict[str, Any]:
        raise RuntimeError("this node always fails")


class _Registry:
    def get(self, node_type: str) -> Any:
        return {"fails": _Fails}.get(node_type)

    def object_info(self, node_type: str | None = None) -> Any:
        data = {"fails": {"display_name": "Fails", "category": "Test", "return_names": ["done"]}}
        return data if node_type is None else data.get(node_type)


async def _failed_run(queue: RunQueue, workflow_id: str) -> str:
    # The assistant queues the run itself only with the code tools on.
    manager = SimpleNamespace(get=lambda key, default=None: True if key == ALLOW_CODE_TOOLS_SETTING else default)
    ctx = ToolContext(workflow={"id": workflow_id, "name": f"Workflow {workflow_id}", "edges": [],
                                "nodes": [{"id": "n1", "type": "fails", "params": {}}]},
                      registry=_Registry(), run_queue=queue, settings_manager=manager)
    run_id = (await aexecute_tool("run_workflow", {}, ctx))["result"]["run_id"]
    for _ in range(500):
        record = queue.get_run(run_id)
        if record and record["status"] not in {"pending", "running"}:
            return run_id
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not finish")


@pytest.mark.asyncio
async def test_explain_last_failure_explains_the_open_workflow(tmp_path: Path) -> None:
    registry = _Registry()
    queue = RunQueue(executor=WorkflowExecutor(workspace_dir=tmp_path, cache_dir=tmp_path / "cache", registry=registry))
    try:
        run_a = await _failed_run(queue, "wf-a")
        run_b = await _failed_run(queue, "wf-b")

        def ask(workflow_id: str) -> Any:
            ctx = ToolContext(workflow={"id": workflow_id, "nodes": [], "edges": []},
                              settings=SimpleNamespace(project_root=tmp_path), run_queue=queue)
            return aexecute_tool("explain_last_failure", {}, ctx)

        open_a, open_c = await ask("wf-a"), await ask("wf-c")
    finally:
        await queue.shutdown()

    assert open_a["result"]["run_id"] == run_a
    assert open_a["result"]["workflow_id"] == "wf-a"
    assert "note" not in open_a["result"]
    # No failure of the open workflow: the newest of any, and the result says so.
    assert open_c["result"]["run_id"] == run_b
    assert "another workflow" in open_c["result"]["note"]


@pytest.mark.asyncio
async def test_explain_last_failure_reads_the_failing_node_log(tmp_path: Path) -> None:
    run_dir = tmp_path / "runs" / "r1"
    for node, text in (("align", "bwa: index not found\n"), ("zz_report", "report skipped\n")):
        (run_dir / node).mkdir(parents=True)
        (run_dir / node / "stderr.log").write_text(text, encoding="utf-8")
    queue = SimpleNamespace(
        list_runs=lambda: [],
        list_history=lambda: [{"run_id": "r1", "workflow_id": "wf-open", "status": "failed",
                               "node_statuses": [{"node_id": "align", "status": "failed", "error": "exit 1"}]}],
        get_run=lambda run_id: None,
    )
    ctx = ToolContext(workflow={"id": "wf-open"}, settings=SimpleNamespace(project_root=tmp_path), run_queue=queue)

    result = await aexecute_tool("explain_last_failure", {}, ctx)

    assert result["result"]["log_tail"] == ["[align/stderr] bwa: index not found"]
