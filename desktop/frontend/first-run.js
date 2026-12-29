// First-run wizard, and with "#local-execution" the page that sets local
// execution up or removes it after first run. Uses the global Tauri API
// (withGlobalTauri) so this page needs no bundler. All privileged work goes
// through guarded Rust commands.
const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

const api = {
  runSetup: () => invoke("run_setup"),
  completeSetup: () => invoke("complete_setup"),
  // Two kinds of setup event: a phase (what the headline and the bar follow)
  // and a log line (what a tool printed, for the log pane only).
  onSetupPhase: (cb) => listen("setup:phase", (e) => cb(e.payload)),
  onSetupLog: (cb) => listen("setup:log", (e) => cb(e.payload)),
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
// Shown next to the headline. It counts from the start of the current phase,
// so a long step shows that time is passing even while its log is quiet.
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
  $("elapsed").textContent = "";
}

function updateElapsed() {
  const secs = Math.floor((Date.now() - elapsedStart) / 1000);
  $("elapsed").textContent = secs < 5 ? "" : `${secs}s`;
}

// ---- hints ----
// What a phase that takes a while is doing, by the phase's id.
const PHASE_HINTS = {
  download:
    "Downloading a small Linux system for running bioinformatics tools (about 340 MB). " +
    "This happens once; a download that breaks off continues where it stopped.",
  import:
    "Registering the Linux environment with Windows. Usually under a minute.",
  system:
    "Installing Python inside the Linux environment. This usually takes 1–3 minutes.",
  engine:
    "Installing BioNodulo's engine and its packages into the Linux environment. " +
    "A few minutes the first time.",
  venv:
    "Setting up an isolated Python environment. Under a minute.",
  deps:
    "Downloading and installing BioNodulo's packages with uv. " +
    "This is a one-time install — future launches start immediately.",
};

let hintTimeout = null;

function showHint(phaseId) {
  clearHint();
  const hint = PHASE_HINTS[phaseId];
  if (!hint) return;
  // Shown after 4 seconds: a phase that is over by then needs no explanation.
  hintTimeout = setTimeout(() => { $("hint").textContent = hint; }, 4000);
}

function clearHint() {
  clearTimeout(hintTimeout);
  $("hint").textContent = "";
}

// ---- setup events ----
// The headline, the bar, the timer and the hint follow phases only. A line a
// tool printed goes to the log and changes none of them.
let currentPhase = null;

function beginProgress(headline) {
  currentPhase = null;
  clearHint();
  $("phase").textContent = headline;
  $("bar").style.width = "0%";
  $("log").textContent = "";
  startElapsed();
}

function endProgress() {
  currentPhase = null;
  stopElapsed();
  clearHint();
}

api.onSetupPhase((p) => {
  if (!p || typeof p.label !== "string") return;
  // A phase that arrives after its setup has been answered must not start
  // the timer of a step that is no longer shown.
  if (!steps.install.classList.contains("active")) return;
  $("phase").textContent = p.label;
  if (typeof p.fraction === "number") {
    $("bar").style.width = Math.round(p.fraction * 100) + "%";
  }
  if (p.id !== currentPhase) {
    currentPhase = p.id;
    if (p.id === "done") {
      stopElapsed();
      clearHint();
    } else {
      startElapsed();
      showHint(p.id);
    }
  }
});

api.onSetupLog((entry) => {
  if (entry && typeof entry.line === "string") appendLog(entry.line);
});

// The install streams every line of uv, apt and pip; keep the newest only.
const MAX_LOG_LINES = 500;
function appendLog(text) {
  const logEl = $("log");
  logEl.appendChild(document.createTextNode(text + "\n"));
  while (logEl.childNodes.length > MAX_LOG_LINES) logEl.removeChild(logEl.firstChild);
  logEl.scrollTop = logEl.scrollHeight;
}

// ---- wizard flow ----
function finish(title, message, { error = false, retry = false } = {}) {
  endProgress();
  $("doneTitle").textContent = title;
  $("doneTitle").classList.toggle("error", error);
  $("doneMsg").textContent = message;
  $("retry").style.display = retry ? "" : "none";
  $("launch").style.display = retry ? "none" : "";
  show("done");
}

function showInstall(title, sub, headline) {
  $("installTitle").textContent = title;
  $("installSub").textContent = sub;
  show("install");
  beginProgress(headline);
}

// Local execution could not be set up: say why, and offer the cloud.
function showLocalProblem(detail) {
  endProgress();
  $("localDetail").textContent = detail || "";
  show("local");
}

// Which environment setup builds. On Windows workflows run inside BioNodulo's
// own Linux environment, and so does the backend: that environment is the one
// to build, and the Python environment on Windows is built only when local
// execution cannot be set up or is declined.
async function localExecutionStatus() {
  try {
    return await api.getLocalExecutionStatus();
  } catch {
    return null; // Unknown: set up the environment on this computer.
  }
}

async function installOnThisComputer(doneMessage) {
  showInstall(
    "Setting up Python environment",
    "Creating an isolated environment and installing dependencies with uv. This runs once.",
    "Preparing…",
  );
  try {
    await api.runSetup();
    finish("Setup complete", doneMessage);
  } catch (err) {
    finish("Setup failed", errText(err), { error: true, retry: true });
  }
}

async function runSetup() {
  const status = await localExecutionStatus();
  if (!status || !status.requiresWsl) {
    await installOnThisComputer("BioNodulo is ready to launch.");
    return;
  }
  // What the user cannot resolve from here (WSL missing, a pending restart)
  // is explained instead of tried.
  if (status.state !== "ready" && !status.userFixable) {
    showLocalProblem(status.message);
    return;
  }
  // A distribution that is already there is set up again too: setup keeps it
  // and reinstalls the engine inside it, which is what a failed start under
  // WSL needs, and it switches local execution back on when the settings were
  // reset.
  showInstall(
    "Setting up local execution",
    "Preparing the Linux environment that runs BioNodulo and its workflows on this PC. This runs once.",
    "Setting up local execution…",
  );
  try {
    await api.setupLocalExecution();
    finish("Setup complete", "BioNodulo is ready to launch. Workflows run on this PC.");
  } catch (err) {
    showLocalProblem(errText(err));
  }
}

// Without local execution the backend runs on Windows itself, which needs the
// Python environment there.
$("skipLocal").addEventListener("click", async () => {
  $("skipLocal").disabled = true;
  await installOnThisComputer("BioNodulo is ready to launch. Workflows will run on the cloud.");
  $("skipLocal").disabled = false;
});

$("retryLocal").addEventListener("click", async () => {
  $("retryLocal").disabled = true;
  await runSetup();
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
  // The distribution is on this PC, whatever state it is in.
  const registered = installed || status.registered === true;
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
    setup.textContent = registered ? "Set up again" : "Set up";
  }
  // What the user cannot resolve from here (WSL missing, a pending restart)
  // is explained by the message; setup would only fail.
  setup.hidden = !installed && !status.userFixable;
  // Only a distribution that is there can be removed.
  reset.hidden = !registered;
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
    endProgress();
    for (const b of manageButtons) b.disabled = false;
  }
}

$("manageSetup").addEventListener("click", () => manageBusy(async () => {
  manageNote("");
  showInstall(
    "Setting up local execution",
    "Preparing the Linux environment that runs workflows on this PC.",
    "Setting up local execution…",
  );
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
