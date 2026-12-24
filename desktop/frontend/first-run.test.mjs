import assert from "node:assert/strict";
import test from "node:test";
import { flush, loadPage } from "./page-harness.mjs";

const ON = { requiresWsl: true, state: "ready", userFixable: true, enabled: true, message: "Local execution is ready." };
const OFF_BUT_INSTALLED = { ...ON, enabled: false };
const NOT_SET_UP = {
  requiresWsl: true, state: "distro-missing", userFixable: true, enabled: false,
  message: "WSL2 is enabled but the BioNodulo environment has not been set up yet.",
};
const ENGINE_MISSING = {
  requiresWsl: true, state: "engine-missing", userFixable: true, enabled: true, registered: true,
  message: "The BioNodulo Linux environment is on this PC, but the engine inside it is missing or incomplete.",
};
const NEEDS_RESTART = {
  requiresWsl: true, state: "reboot-required", userFixable: false, enabled: false,
  message: "Windows needs to restart before workflows can run on this PC.",
};
const NOT_ANSWERING = {
  requiresWsl: true, state: "wsl-not-answering", userFixable: false, enabled: true, registered: false,
  message: "WSL2, which runs workflows on this PC, did not answer. Wait a moment and try again.",
};
const NATIVE = {
  requiresWsl: false, state: "ready", userFixable: true, enabled: false,
  message: "Local execution runs natively on this platform.",
};

/** The page as the editor's "Local execution" entry opens it. */
async function manage(commands) {
  const page = loadPage("first-run", { hash: "#local-execution", commands });
  await flush();
  return page;
}

const activeStep = (page) =>
  ["welcome", "install", "local", "manage", "done"].filter((name) =>
    page.$(`step-${name}`).classList.contains("active"));

/** A command stub whose answer the test gives later. */
function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { stub: () => promise, resolve, reject };
}

test("with #local-execution the page shows local execution, not the wizard", async () => {
  const page = await manage({ get_local_execution_status: () => ON });
  assert.deepEqual(activeStep(page), ["manage"]);
  assert.deepEqual(page.commandsCalled(), ["get_local_execution_status"]);
  assert.match(page.$("manageStatus").textContent, /Local execution is on/);
});

test("without the hash the wizard starts as before", async () => {
  const page = loadPage("first-run", { commands: { get_local_execution_status: () => NATIVE } });
  await flush();
  assert.deepEqual(activeStep(page), ["welcome"]);
  assert.equal(page.$("welcomeNote").hidden, true);
});

test("what is offered follows the state of local execution", async () => {
  for (const [status, text, setup, reset] of [
    [ON, /Local execution is on/, "Reinstall the engine", true],
    [OFF_BUT_INSTALLED, /is off, but its Linux environment is still on this PC/, "Turn on", true],
    [NOT_SET_UP, /has not been set up yet/, "Set up", false],
    // The distribution is there without its engine: it can be set up again,
    // and removed.
    [ENGINE_MISSING, /engine inside it is missing/, "Set up again", true],
    [NEEDS_RESTART, /needs to restart/, null, false],
    // Nothing is known about the distribution, so nothing is done to it.
    [NOT_ANSWERING, /did not answer/, null, false],
    [NATIVE, /runs natively/, null, false],
  ]) {
    const page = await manage({ get_local_execution_status: () => status });
    const label = JSON.stringify(status);
    assert.match(page.$("manageStatus").textContent, text, label);
    assert.equal(page.$("manageSetup").hidden, setup === null, label);
    if (setup) assert.equal(page.$("manageSetup").textContent, setup, label);
    assert.equal(page.$("manageReset").hidden, !reset, label);
    assert.equal(page.$("manageBack").hidden, false, label);
  }
});

test("a status that cannot be read leaves only the way back", async () => {
  const page = await manage({ get_local_execution_status: () => { throw new Error("wsl.exe did not answer"); } });
  assert.match(page.$("manageStatus").textContent, /could not be read/);
  assert.equal(page.$("manageNote").textContent, "wsl.exe did not answer");
  assert.ok(page.$("manageNote").classList.contains("error"));
  assert.equal(page.$("manageSetup").hidden, true);
  assert.equal(page.$("manageReset").hidden, true);
  assert.equal(page.$("manageBack").hidden, false);
});

test("Set up shows the progress and returns with the new state", async () => {
  const setup = deferred();
  let status = NOT_SET_UP;
  const page = await manage({
    get_local_execution_status: () => status,
    setup_local_execution: setup.stub,
  });

  const clicked = page.$("manageSetup").click();
  await flush();
  assert.deepEqual(activeStep(page), ["install"]);
  assert.equal(page.$("installTitle").textContent, "Setting up local execution");
  assert.equal(page.$("phase").textContent, "Setting up local execution…");
  assert.equal(page.$("bar").style.width, "0%");
  for (const id of ["manageReset", "manageSetup", "manageBack"]) assert.equal(page.$(id).disabled, true, id);
  // A second click while setup runs starts nothing.
  page.$("manageSetup").click();

  page.emit("setup:phase", { id: "system", label: "Installing Python (a few minutes)…", fraction: 0.475 });
  page.emit("setup:log", { line: "Setting up python3-venv (3.12.3-0ubuntu2) ..." });
  assert.equal(page.$("phase").textContent, "Installing Python (a few minutes)…");
  assert.equal(page.$("bar").style.width, "48%");
  assert.equal(page.$("log").textContent, "Setting up python3-venv (3.12.3-0ubuntu2) ...\n");

  status = ON;
  setup.resolve(null);
  await Promise.all(clicked);
  await flush();

  assert.deepEqual(activeStep(page), ["manage"]);
  assert.equal(page.commandsCalled().filter((c) => c === "setup_local_execution").length, 1);
  assert.match(page.$("manageStatus").textContent, /Local execution is on/);
  assert.match(page.$("manageNote").textContent, /Local execution is set up/);
  assert.ok(!page.$("manageNote").classList.contains("error"));
  for (const id of ["manageReset", "manageSetup", "manageBack"]) assert.equal(page.$(id).disabled, false, id);
  // The wizard's own steps were never part of this.
  assert.ok(!page.commandsCalled().includes("run_setup"));
  assert.ok(!page.commandsCalled().includes("complete_setup"));
});

test("a failed setup comes back with the reason and can be tried again", async () => {
  let attempts = 0;
  const page = await manage({
    get_local_execution_status: () => NOT_SET_UP,
    setup_local_execution: () => {
      attempts += 1;
      throw "The download of the Linux userland failed.";
    },
  });
  await Promise.all(page.$("manageSetup").click());
  await flush();
  assert.deepEqual(activeStep(page), ["manage"]);
  assert.equal(page.$("manageNote").textContent, "The download of the Linux userland failed.");
  assert.ok(page.$("manageNote").classList.contains("error"));
  assert.equal(page.$("manageSetup").disabled, false);

  await Promise.all(page.$("manageSetup").click());
  await flush();
  assert.equal(attempts, 2);
});

test("Remove reports what the shell did after its own confirmation", async () => {
  let status = ON;
  let removed = true;
  const page = await manage({
    get_local_execution_status: () => status,
    reset_local_execution: () => {
      if (removed) status = NOT_SET_UP;
      return removed;
    },
  });

  // Declined in the shell's dialog: nothing changed, nothing is claimed.
  removed = false;
  await Promise.all(page.$("manageReset").click());
  await flush();
  assert.match(page.$("manageStatus").textContent, /Local execution is on/);
  assert.equal(page.$("manageNote").textContent, "");
  assert.equal(page.$("manageReset").hidden, false);

  removed = true;
  await Promise.all(page.$("manageReset").click());
  await flush();
  assert.match(page.$("manageStatus").textContent, /has not been set up yet/);
  assert.match(page.$("manageNote").textContent, /The Linux environment was removed/);
  assert.equal(page.$("manageReset").hidden, true);
  assert.equal(page.$("manageSetup").textContent, "Set up");
  assert.deepEqual(activeStep(page), ["manage"]);
});

test("a removal the shell could not finish is shown", async () => {
  const page = await manage({
    get_local_execution_status: () => ON,
    reset_local_execution: () => { throw "The distribution is in use."; },
  });
  await Promise.all(page.$("manageReset").click());
  await flush();
  assert.equal(page.$("manageNote").textContent, "The distribution is in use.");
  assert.ok(page.$("manageNote").classList.contains("error"));
});

test("Back to the app asks the shell to start again, once", async () => {
  const back = deferred();
  const page = await manage({ get_local_execution_status: () => ON, retry_start: back.stub });
  const clicked = page.$("manageBack").click();
  await flush();
  assert.equal(page.$("manageBack").disabled, true);
  page.$("manageBack").click();
  back.resolve(null);
  await Promise.all(clicked);
  await flush();
  assert.equal(page.commandsCalled().filter((c) => c === "retry_start").length, 1);
});

test("the wizard says so before it switches local execution back on", async () => {
  for (const [status, shown] of [
    [OFF_BUT_INSTALLED, true],
    [ON, false],
    [NOT_SET_UP, false],
    [NATIVE, false],
  ]) {
    const page = loadPage("first-run", { commands: { get_local_execution_status: () => status } });
    await flush();
    const note = page.$("welcomeNote");
    assert.equal(note.hidden, !shown, JSON.stringify(status));
    if (shown) assert.match(note.textContent, /switches local execution back on/);
    assert.deepEqual(activeStep(page), ["welcome"]);
  }
  // A status that cannot be read changes nothing about the wizard.
  const page = loadPage("first-run", { commands: {} });
  await flush();
  assert.equal(page.$("welcomeNote").hidden, true);
});

test("a phase moves the headline and the bar; a log line only adds to the log", async (t) => {
  // Each start of the elapsed timer is one setInterval.
  const timer = t.mock.method(globalThis, "setInterval", () => 0);
  const setup = deferred();
  const page = await manage({ get_local_execution_status: () => NOT_SET_UP, setup_local_execution: setup.stub });
  const clicked = page.$("manageSetup").click();
  await flush();
  const started = timer.mock.callCount();

  page.emit("setup:phase", { id: "download", label: "Downloading the Linux environment (0 of 341 MB)…", fraction: 0 });
  assert.equal(page.$("phase").textContent, "Downloading the Linux environment (0 of 341 MB)…");
  assert.equal(timer.mock.callCount(), started + 1, "a new phase counts from its own start");

  for (const line of ["Get:1 http://archive.ubuntu.com/ubuntu noble InRelease", "Collecting fastapi>=0.115", "Installing Python"]) {
    page.emit("setup:log", { line });
  }
  assert.equal(page.$("phase").textContent, "Downloading the Linux environment (0 of 341 MB)…");
  assert.equal(page.$("bar").style.width, "0%");
  assert.equal(page.$("hint").textContent, "");
  assert.equal(timer.mock.callCount(), started + 1, "a log line does not restart the timer");
  assert.equal(page.$("log").childNodes.length, 3);

  // The same phase moving on: headline and bar follow, the timer goes on.
  page.emit("setup:phase", { id: "download", label: "Downloading the Linux environment (170 of 341 MB)…", fraction: 0.175 });
  assert.equal(page.$("phase").textContent, "Downloading the Linux environment (170 of 341 MB)…");
  assert.equal(page.$("bar").style.width, "18%");
  assert.equal(timer.mock.callCount(), started + 1);

  page.emit("setup:phase", { id: "import", label: "Importing the Linux environment…", fraction: 0.35 });
  assert.equal(page.$("bar").style.width, "35%");
  assert.equal(timer.mock.callCount(), started + 2);
  assert.equal(page.$("log").childNodes.length, 3, "a phase is not a log line");

  // The timer sits beside the headline and survives every headline change.
  assert.equal(page.$("elapsed").parentNode, page.$("phase").parentNode);

  // Events that are not what they should be change nothing.
  page.emit("setup:phase", null);
  page.emit("setup:phase", { id: "verify" });
  page.emit("setup:log", { message: "an event of the old kind" });
  assert.equal(page.$("phase").textContent, "Importing the Linux environment…");
  assert.equal(page.$("log").childNodes.length, 3);

  setup.resolve(null);
  await Promise.all(clicked);
  await flush();

  // A phase that arrives after setup was answered starts no timer.
  assert.deepEqual(activeStep(page), ["manage"]);
  const afterSetup = timer.mock.callCount();
  page.emit("setup:phase", { id: "verify", label: "The workflow engine is ready.", fraction: 1 });
  assert.equal(timer.mock.callCount(), afterSetup);
  assert.equal(page.$("elapsed").textContent, "");
});

/** The wizard after "Install & Continue", with the commands it may call. */
async function wizard(commands) {
  const page = loadPage("first-run", { commands });
  await flush();
  await Promise.all(page.$("start").click());
  await flush();
  return page;
}

const installs = (page) =>
  page.commandsCalled().filter((c) => c === "run_setup" || c === "setup_local_execution");

test("on Windows the wizard builds the Linux environment and not the one on Windows", async () => {
  const page = await wizard({
    get_local_execution_status: () => NOT_SET_UP,
    setup_local_execution: () => null,
    run_setup: () => ({ success: true }),
  });
  assert.deepEqual(installs(page), ["setup_local_execution"]);
  assert.deepEqual(activeStep(page), ["done"]);
  assert.equal(page.$("doneTitle").textContent, "Setup complete");
  assert.match(page.$("doneMsg").textContent, /Workflows run on this PC/);
});

test("where workflows run natively the wizard builds the environment on this computer", async () => {
  for (const status of [NATIVE, null]) {
    const page = await wizard({
      get_local_execution_status: () => { if (!status) throw new Error("unknown command"); return status; },
      run_setup: () => ({ success: true }),
    });
    assert.deepEqual(installs(page), ["run_setup"], JSON.stringify(status));
    assert.deepEqual(activeStep(page), ["done"]);
  }
});

test("when local execution cannot be set up, Continue builds the environment on Windows instead", async () => {
  const page = await wizard({
    get_local_execution_status: () => NOT_SET_UP,
    setup_local_execution: () => { throw "Not enough free disk space for local execution."; },
    run_setup: () => ({ success: true }),
  });
  assert.deepEqual(activeStep(page), ["local"]);
  assert.equal(page.$("localDetail").textContent, "Not enough free disk space for local execution.");
  assert.deepEqual(installs(page), ["setup_local_execution"], "nothing was built on Windows yet");

  await Promise.all(page.$("skipLocal").click());
  await flush();
  assert.deepEqual(installs(page), ["setup_local_execution", "run_setup"]);
  assert.deepEqual(activeStep(page), ["done"]);
  assert.match(page.$("doneMsg").textContent, /run on the cloud/);
});

test("what only the user can resolve is explained, not tried", async () => {
  const page = await wizard({
    get_local_execution_status: () => NEEDS_RESTART,
    setup_local_execution: () => null,
    run_setup: () => ({ success: true }),
  });
  assert.deepEqual(activeStep(page), ["local"]);
  assert.match(page.$("localDetail").textContent, /needs to restart/);
  assert.deepEqual(installs(page), []);
});

test("Try again checks the state again and sets local execution up", async () => {
  let status = NEEDS_RESTART;
  const page = await wizard({
    get_local_execution_status: () => status,
    setup_local_execution: () => null,
    run_setup: () => ({ success: true }),
  });
  assert.deepEqual(activeStep(page), ["local"]);
  status = NOT_SET_UP;
  await Promise.all(page.$("retryLocal").click());
  await flush();
  assert.deepEqual(installs(page), ["setup_local_execution"]);
  assert.deepEqual(activeStep(page), ["done"]);
  assert.equal(page.$("retryLocal").disabled, false);
});

test("a failed install on this computer can be retried", async () => {
  let attempts = 0;
  const page = await wizard({
    get_local_execution_status: () => NATIVE,
    run_setup: () => {
      attempts += 1;
      if (attempts === 1) throw "uv pip install exited with code 1";
      return { success: true };
    },
  });
  assert.equal(page.$("doneTitle").textContent, "Setup failed");
  assert.ok(page.$("doneTitle").classList.contains("error"));
  assert.equal(page.$("doneMsg").textContent, "uv pip install exited with code 1");
  await Promise.all(page.$("retry").click());
  await flush();
  assert.equal(page.$("doneTitle").textContent, "Setup complete");
  assert.equal(attempts, 2);
});
