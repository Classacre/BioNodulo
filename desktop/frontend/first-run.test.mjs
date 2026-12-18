import assert from "node:assert/strict";
import test from "node:test";
import { flush, loadPage } from "./page-harness.mjs";

const ON = { requiresWsl: true, state: "ready", userFixable: true, enabled: true, message: "Local execution is ready." };
const OFF_BUT_INSTALLED = { ...ON, enabled: false };
const NOT_SET_UP = {
  requiresWsl: true, state: "distro-missing", userFixable: true, enabled: false,
  message: "WSL2 is enabled but the BioNodulo environment has not been set up yet.",
};
const NEEDS_RESTART = {
  requiresWsl: true, state: "reboot-required", userFixable: false, enabled: false,
  message: "Windows needs to restart before workflows can run on this PC.",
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
    [NEEDS_RESTART, /needs to restart/, null, false],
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
  assert.equal(page.$("barWrap").hidden, true, "these steps report no fraction");
  for (const id of ["manageReset", "manageSetup", "manageBack"]) assert.equal(page.$(id).disabled, true, id);
  // A second click while setup runs starts nothing.
  page.$("manageSetup").click();

  page.emit("setup:progress", { phase: "wsl", message: "Installing Python" });
  assert.equal(page.$("phase").textContent, "Installing Python");
  assert.equal(page.$("log").textContent, "Installing Python\n");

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
