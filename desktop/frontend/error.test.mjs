import assert from "node:assert/strict";
import test from "node:test";
import { flush, loadPage, readPage } from "./page-harness.mjs";

function failure(kind, action, extra = {}) {
  return {
    stage: "health_wait",
    label: "",
    done: false,
    elapsed_secs: 0,
    rev: 7,
    notices: [],
    recent_log: ["INFO: importing", "ModuleNotFoundError: No module named 'uvicorn'"],
    error: {
      kind,
      headline: `headline for ${kind}`,
      detail: `detail for ${kind}`,
      action,
      message: `raw ${kind} error`,
    },
    ...extra,
  };
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

test("shows the classified failure from the startup state", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("timeout", null, { notices: ["Settings were reset."] }) },
    search: "?message=fallback",
  });
  await flush();
  assert.equal(page.$("headline").textContent, "headline for timeout");
  assert.equal(page.$("detail").textContent, "detail for timeout");
  assert.equal(page.$("message").textContent, "raw timeout error");
  assert.match(page.$("recent-log").textContent, /No module named 'uvicorn'/);
  assert.equal(page.$("recent-log").hidden, false);
  assert.match(page.$("notices").textContent, /Settings were reset\./);
  assert.equal(page.$("action").hidden, true, "a timeout has no fix beyond Retry");
});

test("falls back to ?message= when the state cannot be read", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => { throw new Error("no state"); } },
    search: "?message=Backend%20exited%20(1)",
  });
  await flush();
  assert.equal(page.$("message").textContent, "Backend exited (1)");
  assert.equal(page.$("headline").textContent, "BioNodulo failed to start");
  assert.equal(page.$("action").hidden, true);
});

test("Retry asks the shell to restart and is disabled while it is pending", async () => {
  const pending = deferred();
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("exited", null), retry_start: () => pending.promise },
  });
  await flush();
  page.$("restart").click();
  assert.deepEqual(page.commandsCalled().filter((c) => c === "retry_start"), ["retry_start"]);
  assert.equal(page.$("restart").disabled, true);
  // A second click while the first is pending does nothing.
  page.$("restart").click();
  assert.equal(page.commandsCalled().filter((c) => c === "retry_start").length, 1);
  pending.resolve();
  await flush();
  assert.equal(page.$("status").textContent, "");
  assert.deepEqual(page.replaced, [], "the shell navigates; the page does not reload itself");
});

test("a rejected Retry is shown as text and the button comes back", async () => {
  const page = loadPage("error", {
    commands: {
      get_startup_state: () => failure("exited", null),
      retry_start: () => { throw "BioNodulo is already starting."; },
    },
  });
  await flush();
  page.$("restart").click();
  await flush();
  assert.equal(page.$("status").textContent, "BioNodulo is already starting.");
  assert.equal(page.$("restart").disabled, false);
});

test("a missing module offers Repair environment, which calls the shell", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("missing_module", "repair_environment"), repair_environment: () => null },
  });
  await flush();
  const action = page.$("action");
  assert.equal(action.hidden, false);
  assert.equal(action.textContent, "Repair environment");
  assert.ok(!action.classList.contains("secondary"), "the fix is the primary button");
  assert.ok(page.$("restart").classList.contains("secondary"));
  action.click();
  await flush();
  assert.ok(page.commandsCalled().includes("repair_environment"));
});

test("a missing interpreter offers Run setup again, which opens the wizard", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("python_missing", "run_setup") },
  });
  await flush();
  assert.equal(page.$("action").textContent, "Run setup again");
  page.$("action").click();
  await flush();
  assert.deepEqual(page.replaced, ["first-run.html"]);
});

test("local execution that is not ready offers its setup page", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("wsl_unavailable", "local_execution_setup") },
  });
  await flush();
  const action = page.$("action");
  assert.equal(action.hidden, false);
  assert.equal(action.textContent, "Open local execution setup");
  action.click();
  await flush();
  assert.deepEqual(page.replaced, ["first-run.html#local-execution"]);
  assert.ok(!page.commandsCalled().includes("repair_environment"));
});

test("a WSL that did not answer keeps Retry as the main button, with the setup page beside it", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("wsl_not_answering", "local_execution_setup"), retry_start: () => null },
  });
  await flush();
  const action = page.$("action");
  assert.equal(action.hidden, false);
  assert.equal(action.textContent, "Open local execution setup");
  assert.ok(action.classList.contains("secondary"));
  assert.ok(!page.$("restart").classList.contains("secondary"), "Retry is the primary button");
  page.$("restart").click();
  await flush();
  assert.ok(page.commandsCalled().includes("retry_start"));
});

test("Copy diagnostics copies the shell's report", async () => {
  const copied = [];
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("timeout", null), get_diagnostics: () => "BioNodulo 0.1 (windows)" },
    clipboard: { writeText: async (text) => { copied.push(text); } },
  });
  await flush();
  page.$("copy").click();
  await flush();
  assert.deepEqual(copied, ["BioNodulo 0.1 (windows)"]);
  assert.match(page.$("status").textContent, /copied/);
  assert.equal(page.$("diagnostics").hidden, true);
});

test("without clipboard access the diagnostics are shown to copy by hand", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("timeout", null), get_diagnostics: () => "report" },
    clipboard: { writeText: async () => { throw new Error("denied"); } },
  });
  await flush();
  page.$("copy").click();
  await flush();
  assert.equal(page.$("diagnostics").hidden, false);
  assert.equal(page.$("diagnostics").value, "report");
  assert.equal(page.$("diagnostics").selected, true);
});

test("Open logs reports a folder that could not be opened", async () => {
  const page = loadPage("error", {
    commands: { get_startup_state: () => failure("timeout", null), show_logs: () => "access denied" },
  });
  await flush();
  page.$("logs").click();
  await flush();
  assert.match(page.$("status").textContent, /access denied/);
});

test("the page never reloads itself to retry", () => {
  assert.doesNotMatch(readPage("error.js"), /location\.reload/);
});
