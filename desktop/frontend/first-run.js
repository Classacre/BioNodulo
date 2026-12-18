// First-run wizard, and with "#local-execution" the page that sets local
// execution up or removes it after first run. Uses the global Tauri API
// (withGlobalTauri) so this page needs no bundler. All privileged work goes
// through guarded Rust commands.
const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

const api = {
  runSetup: () => invoke("run_setup"),
  completeSetup: () => invoke("complete_setup"),
  onSetupProgress: (cb) => listen("setup:progress", (e) => cb(e.payload)),
  getLocalExecutionStatus: () => invoke("get_local_execution_status"),
  setupLocalExecution: () => invoke("setup_local_execution"),
  resetLocalExecution: () => invoke("reset_local_execution"),
  backToTheApp: () => invoke("retry_start"),
};

// The editor's "Local execution" entry opens this page with the hash; the
// shell has stopped the backend by then, so nothing runs in the distribution
// while it is set up or removed.
const MANAGE_MODE = location.hash === "#local-execution";

const $ = (id) => document.getElementById(id);
const steps = {
  welcome: $("step-welcome"),
  install: $("step-install"),
  local: $("step-local"),
  manage: $("step-manage"),
  done: $("step-done"),
};
function show(name) {
  for (const k of Object.keys(steps)) steps[k].classList.toggle("active", k === name);
}

function errText(err) {
  if (err && typeof err.message === "string") return err.message;
  if (typeof err === "string") return err;
  try { return JSON.stringify(err); } catch { return "An error occurred."; }
}

// ---- elapsed timer ----
// Shown next to the phase message for operations that may feel stuck.
// Reassures the user that something is happening even when the log is quiet.
let elapsedTimer = null;
let elapsedStart = 0;

function startElapsed() {
  stopElapsed();
  elapsedStart = Date.now();
  elapsedTimer = setInterval(updateElapsed, 1000);
  updateElapsed();
}

function stopElapsed() {
  if (elapsedTimer !== null) { clearInterval(elapsedTimer); elapsedTimer = null; }
  const el = $("elapsed");
  if (el) el.textContent = "";
}

function updateElapsed() {
  const el = $("elapsed");
  if (!el) return;
  const secs = Math.floor((Date.now() - elapsedStart) / 1000);
  el.textContent = secs < 5 ? "" : `${secs}s`;
}

// ---- hint messages ----
// For known-slow phases, rotate through hints so the screen never looks frozen.
const PHASE_HINTS = {
  "Downloading Linux userland":
    "Downloading a small Linux system for running bioinformatics tools (~200 MB). " +
    "This happens once.",
  "Importing the Linux environment":
    "Registering the Linux environment with Windows. Usually under a minute.",
  "Preparing the environment":
    "Configuring the Linux environment. Should finish shortly.",
  "Installing Python":
    "Setting up Python inside the Linux environment. This usually takes 1–3 minutes.",
  "Installing the workflow engine":
    "Installing BioNodulo's backend into the Linux environment. Usually under a minute.",
  "Installing dependencies":
    "Downloading and installing workflow dependencies with uv. " +
    "This is a one-time install — future launches start immediately.",
  "Creating Python environment":
    "Setting up an isolated Python environment. Under a minute.",
  "Rebuilding the Python environment":
    "The Python environment needs to be rebuilt after an upgrade. Under a minute.",
};

let currentHintKey = null;
let hintTimeout = null;

function showHint(message) {
  // Find the most specific hint key that matches the current message
  const key = Object.keys(PHASE_HINTS).find((k) => message.includes(k));
  if (!key || key === currentHintKey) return;
  currentHintKey = key;
  clearTimeout(hintTimeout);
  // Show the hint after 4 seconds — short operations don't need it
  hintTimeout = setTimeout(() => {
    const el = $("hint");
    if (el) el.textContent = PHASE_HINTS[key] || "";
  }, 4000);
}

function clearHint() {
  currentHintKey = null;
  clearTimeout(hintTimeout);
  const el = $("hint");
  if (el) el.textContent = "";
}

// ---- progress events ----
api.onSetupProgress((p) => {
  if (!p) return;
  const msg = p.message || "";

  $("phase").textContent = msg;

  if (typeof p.fraction === "number") {
    $("bar").style.width = Math.round(p.fraction * 100) + "%";
  }

  // Start the elapsed timer when we hit a phase known to be slow
  const slowPhases = [
    "Downloading", "Installing", "Rebuilding", "Preparing", "Importing",
  ];
  if (slowPhases.some((s) => msg.includes(s))) {
    if (elapsedTimer === null) startElapsed();
  } else {
    stopElapsed();
  }

  showHint(msg);
  appendLog(msg);
});

// The install streams every uv line; keep the newest ones only.
const MAX_LOG_LINES = 500;
function appendLog(text) {
  const logEl = $("log");
  logEl.appendChild(document.createTextNode(text + "\n"));
  while (logEl.childNodes.length > MAX_LOG_LINES) logEl.removeChild(logEl.firstChild);
  logEl.scrollTop = logEl.scrollHeight;
}

// ---- wizard flow ----
function finish(title, message, { error = false, retry = false } = {}) {
  stopElapsed();
  clearHint();
  $("doneTitle").textContent = title;
  $("doneTitle").classList.toggle("error", error);
  $("doneMsg").textContent = message;
  $("retry").style.display = retry ? "" : "none";
  $("launch").style.display = retry ? "none" : "";
  show("done");
}

async function setUpLocalExecution() {
  let status;
  try {
    status = await api.getLocalExecutionStatus();
  } catch {
    return false; // Not a Windows build, or the command is unavailable.
  }
  if (!status || !status.requiresWsl) return false;

  // A distribution that is already there is set up again too: setup keeps it
  // and reinstalls the engine inside it, which is what a failed start under
  // WSL needs, and it switches local execution back on when the settings were
  // reset.
  if (status.state !== "ready" && !status.userFixable) {
    $("localDetail").textContent = status.message || "";
    show("local");
    return true;
  }

  try {
    $("phase").textContent = "Setting up local execution…";
    startElapsed();
    await api.setupLocalExecution();
    stopElapsed();
    return false;
  } catch (err) {
    stopElapsed();
    $("localDetail").textContent = errText(err);
    show("local");
    return true;
  }
}

async function runSetup() {
  show("install");
  clearHint();
  $("bar").style.width = "5%";
  $("phase").textContent = "Preparing…";
  startElapsed();
  try {
    await api.runSetup();
    $("bar").style.width = "100%";
    stopElapsed();
    clearHint();
    if (await setUpLocalExecution()) return;
    finish("Setup complete", "BioNodulo is ready to launch.");
  } catch (err) {
    stopElapsed();
    finish("Setup failed", errText(err), { error: true, retry: true });
  }
}

$("skipLocal").addEventListener("click", () => {
  finish("Setup complete", "BioNodulo is ready to launch. Workflows will run on the cloud.");
});

$("retryLocal").addEventListener("click", async () => {
  $("retryLocal").disabled = true;
  show("install");
  clearHint();
  $("phase").textContent = "Setting up local execution…";
  startElapsed();
  if (!(await setUpLocalExecution())) {
    finish("Setup complete", "Local execution is ready. Workflows will run on this PC.");
  }
  $("retryLocal").disabled = false;
});

// ---- local execution after first run ----
const manageButtons = ["manageReset", "manageSetup", "manageBack"].map($);

function manageNote(text, error = false) {
  const el = $("manageNote");
  el.textContent = text || "";
  el.hidden = !text;
  el.classList.toggle("error", Boolean(text) && error);
}

// What the page says and offers for a status of get_local_execution_status.
function renderManage(status) {
  const setup = $("manageSetup");
  const reset = $("manageReset");
  if (!status) {
    $("manageStatus").textContent = "The state of local execution could not be read.";
    setup.hidden = true;
    reset.hidden = true;
    return;
  }
  if (!status.requiresWsl) {
    // Linux and macOS run workflows natively: nothing to set up or remove.
    $("manageStatus").textContent = status.message || "";
    setup.hidden = true;
    reset.hidden = true;
    return;
  }
  const installed = status.state === "ready";
  if (installed && status.enabled) {
    $("manageStatus").textContent = "Local execution is on: workflows run on this PC, in BioNodulo's own Linux environment.";
    setup.textContent = "Reinstall the engine";
  } else if (installed) {
    $("manageStatus").textContent =
      "Local execution is off, but its Linux environment is still on this PC. " +
      "Turning it on installs the engine in it again; workflows then run on this PC.";
    setup.textContent = "Turn on";
  } else {
    $("manageStatus").textContent = status.message || "";
    setup.textContent = "Set up";
  }
  // What the user cannot resolve from here (WSL missing, a pending restart)
  // is explained by the message; setup would only fail.
  setup.hidden = !installed && !status.userFixable;
  // Only a distribution that is there can be removed.
  reset.hidden = !installed;
}

async function refreshManage() {
  let status = null;
  try {
    status = await api.getLocalExecutionStatus();
  } catch (err) {
    manageNote(errText(err), true);
  }
  renderManage(status);
}

// One action at a time: a second click must not start a second setup.
async function manageBusy(work) {
  for (const b of manageButtons) b.disabled = true;
  try {
    await work();
  } catch (err) {
    show("manage");
    manageNote(errText(err), true);
  } finally {
    stopElapsed();
    clearHint();
    for (const b of manageButtons) b.disabled = false;
  }
}

$("manageSetup").addEventListener("click", () => manageBusy(async () => {
  manageNote("");
  $("installTitle").textContent = "Setting up local execution";
  $("installSub").textContent = "Preparing the Linux environment that runs workflows on this PC.";
  // These steps report no fraction, so a bar would sit still; the timer and
  // the log show that work is going on.
  $("barWrap").hidden = true;
  $("log").textContent = "";
  $("phase").textContent = "Setting up local execution…";
  show("install");
  startElapsed();
  await api.setupLocalExecution();
  show("manage");
  await refreshManage();
  manageNote("Local execution is set up. \"Back to the app\" starts BioNodulo with it.");
}));

$("manageReset").addEventListener("click", () => manageBusy(async () => {
  manageNote("");
  // The shell asks in a native dialog and answers whether it removed anything.
  const removed = await api.resetLocalExecution();
  await refreshManage();
  if (removed) {
    manageNote("The Linux environment was removed. Workflows run on the cloud until local execution is set up again.");
  }
}));

// The shell shows the loading page and starts the backend again.
$("manageBack").addEventListener("click", () => manageBusy(() => api.backToTheApp()));

// "Run setup again" on the error page lands on the wizard also for someone
// who left local execution off while its distribution is still registered;
// setup installs the engine there again and switches it on, so say so first.
async function noteRegisteredDistribution() {
  let status = null;
  try {
    status = await api.getLocalExecutionStatus();
  } catch {
    return; // Unknown: the wizard goes on as it always did.
  }
  if (status && status.requiresWsl && status.state === "ready" && !status.enabled) {
    const el = $("welcomeNote");
    el.textContent =
      "Local execution is off, but its Linux environment is still on this PC. " +
      "Setup installs the engine in it again and switches local execution back on.";
    el.hidden = false;
  }
}

if (MANAGE_MODE) {
  show("manage");
  refreshManage();
} else {
  noteRegisteredDistribution();
}

$("start").addEventListener("click", runSetup);
$("retry").addEventListener("click", runSetup);
$("launch").addEventListener("click", async () => {
  $("launch").disabled = true;
  await api.completeSetup();
});
