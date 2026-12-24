import assert from "node:assert/strict";
import test from "node:test";
import { flush, loadPage } from "./page-harness.mjs";

function state(rev, stage, { done = false, label = "", error = null } = {}) {
  return { rev, stage, done, label, error, elapsed_secs: 0, notices: [], recent_log: [] };
}

function stepState(page, key) {
  return ["pending", "active", "done", "error"].find((s) => page.$("s-" + key).classList.contains(s));
}

function logLines(page) {
  return page.$("log").childNodes.map((n) => n.textContent.replace(/\n$/, ""));
}

test("shows what happened before the page loaded", async () => {
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(9, "health_wait", { label: "Still starting… (12s)" }),
      get_python_logs: () => ({ seq: 3, lines: ["one", "two", "three"] }),
    },
  });
  await flush();
  assert.equal(stepState(page, "check_env"), "done");
  assert.equal(stepState(page, "start_process"), "done");
  assert.equal(stepState(page, "health_wait"), "active");
  assert.equal(page.$("d-health_wait").textContent, "Still starting… (12s)");
  assert.deepEqual(logLines(page), ["one", "two", "three"]);
});

test("events that arrive during the backfill are applied once, in order", async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => gate.then(() => state(5, "start_process", { label: "Starting local backend…" })),
      get_python_logs: () => gate.then(() => ({ seq: 2, lines: ["a", "b"] })),
    },
  });
  await flush();
  assert.ok(page.listening("python:log"), "listeners are registered before the backfill");
  // Already covered by the backfill, then newer.
  page.emit("python:log", { seq: 2, line: "b" });
  page.emit("python:log", { seq: 3, line: "c" });
  page.emit("startup:progress", state(4, "check_env", { label: "older" }));
  page.emit("startup:progress", state(6, "health_wait", { label: "Waiting for backend to become ready…" }));
  assert.deepEqual(logLines(page), [], "nothing is applied before the backfill");
  release();
  await flush();
  assert.deepEqual(logLines(page), ["a", "b", "c"]);
  assert.equal(stepState(page, "health_wait"), "active");
  assert.equal(page.$("d-health_wait").textContent, "Waiting for backend to become ready…");
  // An event older than what is shown is ignored afterwards too.
  page.emit("startup:progress", state(5, "check_env"));
  assert.equal(stepState(page, "health_wait"), "active");
});

test("follows live events after the backfill", async () => {
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(1, "check_env", { label: "Checking Python environment…" }),
      get_python_logs: () => ({ seq: 0, lines: [] }),
    },
  });
  await flush();
  assert.equal(stepState(page, "check_env"), "active");
  page.emit("setup:phase", { id: "venv", label: "Rebuilding the Python environment…", fraction: 0.05 });
  assert.equal(
    page.$("d-check_env").textContent,
    "Checking Python environment: Rebuilding the Python environment…",
  );
  // What a tool prints is for the log, not for the step's text.
  page.emit("setup:log", { line: "Using CPython 3.12.8" });
  assert.equal(
    page.$("d-check_env").textContent,
    "Checking Python environment: Rebuilding the Python environment…",
  );
  page.emit("startup:progress", state(2, "check_env", { done: true }));
  assert.equal(stepState(page, "check_env"), "done");
  page.emit("python:log", { seq: 1, line: "INFO: Uvicorn running" });
  assert.deepEqual(logLines(page), [
    "[setup] Rebuilding the Python environment…",
    "[setup] Using CPython 3.12.8",
    "INFO: Uvicorn running",
  ]);
});

test("an update of the components after an app update is shown under the environment step", async () => {
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(1, "check_env", { label: "Checking Python environment…" }),
      get_python_logs: () => ({ seq: 0, lines: [] }),
    },
  });
  await flush();
  page.emit("startup:progress", state(2, "update_components", { label: "Updating components" }));
  assert.equal(stepState(page, "check_env"), "active");
  assert.equal(page.$("d-check_env").textContent, "Updating components");
  assert.equal(stepState(page, "start_process"), "pending");

  page.emit("setup:phase", { id: "deps", label: "Upgrading dependencies…", fraction: 0.3 });
  assert.equal(page.$("d-check_env").textContent, "Updating components: Upgrading dependencies…");
  page.emit("setup:log", { line: "Resolved 110 packages in 275ms" });
  page.emit("setup:log", { line: "Installed 3 packages in 1.2s" });
  assert.equal(page.$("d-check_env").textContent, "Updating components: Upgrading dependencies…");
  assert.deepEqual(logLines(page), [
    "[setup] Upgrading dependencies…",
    "[setup] Resolved 110 packages in 275ms",
    "[setup] Installed 3 packages in 1.2s",
  ]);

  // Done updating is not yet a start: the row stays active until the next
  // stage begins.
  page.emit("startup:progress", state(3, "update_components", { label: "Components up to date", done: true }));
  assert.equal(stepState(page, "check_env"), "active");
  page.emit("startup:progress", state(4, "start_process", { label: "Starting local backend…" }));
  assert.equal(stepState(page, "check_env"), "done");
  assert.equal(stepState(page, "start_process"), "active");
});

test("a failed update of the components marks the environment step", async () => {
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(5, "update_components", {
        label: "Updating components",
        error: { headline: "BioNodulo's components could not be updated" },
      }),
      get_python_logs: () => ({ seq: 0, lines: [] }),
    },
  });
  await flush();
  assert.equal(stepState(page, "check_env"), "error");
  assert.equal(page.$("d-check_env").textContent, "BioNodulo's components could not be updated");
});

test("a line that arrives after a newer one is still shown", async () => {
  // stdout and stderr are read by two tasks, so seq 3 can be emitted first.
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(1, "health_wait"),
      get_python_logs: () => gate.then(() => ({ seq: 1, lines: ["one"] })),
    },
  });
  await flush();
  page.emit("python:log", { seq: 1, line: "one" });
  release();
  await flush();
  page.emit("python:log", { seq: 3, line: "three" });
  page.emit("python:log", { seq: 2, line: "two" });
  page.emit("python:log", { seq: 4, line: "four" });
  assert.deepEqual(logLines(page), ["one", "three", "two", "four"]);
});

test("a failure marks the stage it happened in", async () => {
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(3, "health_wait", { error: { headline: "The backend did not answer in time" } }),
      get_python_logs: () => ({ seq: 0, lines: [] }),
    },
  });
  await flush();
  assert.equal(stepState(page, "health_wait"), "error");
  assert.equal(page.$("d-health_wait").textContent, "The backend did not answer in time");
});

test("keeps at most 500 log lines", async () => {
  const page = loadPage("loading", {
    commands: {
      get_startup_state: () => state(1, "health_wait"),
      get_python_logs: () => ({ seq: 0, lines: [] }),
    },
  });
  await flush();
  for (let seq = 1; seq <= 600; seq++) page.emit("python:log", { seq, line: `line ${seq}` });
  const lines = logLines(page);
  assert.equal(lines.length, 500);
  assert.equal(lines[0], "line 101");
  assert.equal(lines.at(-1), "line 600");
});

test("the log toggle opens and closes the log", async () => {
  const page = loadPage("loading", {
    commands: { get_startup_state: () => null, get_python_logs: () => null },
  });
  await flush();
  page.$("log-toggle").click();
  assert.ok(page.$("log-body").classList.contains("open"));
  assert.equal(page.$("log-toggle").getAttribute("aria-expanded"), "true");
  assert.equal(page.$("log-arrow").textContent, "▾");
  page.$("log-toggle").click();
  assert.ok(!page.$("log-body").classList.contains("open"));
  assert.equal(page.$("log-toggle").getAttribute("aria-expanded"), "false");
});

test("the first row names neither of the two runtimes it can be about", () => {
  const page = loadPage("loading", {
    commands: { get_startup_state: () => state(1, "check_env"), get_python_logs: () => ({ seq: 0, lines: [] }) },
  });
  const label = page.$("s-check_env").querySelector(".step-label").textContent;
  assert.match(label, /environment/);
  assert.doesNotMatch(label, /python|linux|wsl|windows/i);
});
