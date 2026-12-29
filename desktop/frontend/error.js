// Error screen, shown when the backend did not start. The shell keeps the
// classified failure on the startup state (get_startup_state); `?message=`
// carries the raw error in case that cannot be read.
const { invoke } = window.__TAURI__.core;

const $ = (id) => document.getElementById(id);

// The fix offered next to Retry, by the action the shell chose for the failure.
const ACTIONS = {
  repair_environment: {
    label: "Repair environment",
    // The shell shows the loading page while it reinstalls, then starts again.
    run: () => invoke("repair_environment"),
  },
  run_setup: {
    label: "Run setup again",
    run: async () => { location.replace("first-run.html"); },
  },
  local_execution_setup: {
    label: "Open local execution setup",
    // The page that shows the state of WSL and of BioNodulo's Linux
    // environment and sets it up again. The backend is not running here.
    run: async () => { location.replace("first-run.html#local-execution"); },
  },
};

function errText(err) {
  if (err && typeof err.message === "string") return err.message;
  if (typeof err === "string") return err;
  try { return JSON.stringify(err); } catch { return "An error occurred."; }
}

function setStatus(text, ok = false) {
  const el = $("status");
  el.textContent = text || "";
  el.classList.toggle("ok", ok);
}

const buttons = ["restart", "action", "logs", "copy"].map($);
let currentState = null;

// Run one button's work with every button disabled, so a second click cannot
// start a second attempt; a failure is shown as text and the buttons return.
async function busy(work) {
  setStatus("");
  for (const b of buttons) b.disabled = true;
  try {
    return await work();
  } catch (err) {
    setStatus(errText(err));
    return undefined;
  } finally {
    for (const b of buttons) b.disabled = false;
  }
}

function render(state, fallbackMessage) {
  const error = state && state.error;
  if (error) {
    $("headline").textContent = error.headline || "BioNodulo failed to start";
    $("detail").textContent = error.detail || "";
  }
  $("message").textContent = (error && error.message) || fallbackMessage || "Unknown error.";

  const recent = (state && state.recent_log) || [];
  $("recent-log").hidden = recent.length === 0;
  $("recent-log").textContent = recent.join("\n");

  const notices = $("notices");
  notices.textContent = "";
  for (const text of (state && state.notices) || []) {
    const p = document.createElement("p");
    p.className = "notice";
    p.textContent = text;
    notices.appendChild(p);
  }

  const action = error && ACTIONS[error.action];
  const button = $("action");
  button.hidden = !action;
  if (action) {
    button.textContent = action.label;
    // The fix for this failure is the main choice; Retry stays beside it. A
    // WSL that did not answer usually does a moment later: there Retry is it.
    const retryFirst = error.kind === "wsl_not_answering";
    button.classList.toggle("secondary", retryFirst);
    $("restart").classList.toggle("secondary", !retryFirst);
  }
}

$("restart").addEventListener("click", () => busy(() => invoke("retry_start")));

$("action").addEventListener("click", () => busy(async () => {
  const error = currentState && currentState.error;
  const action = error && ACTIONS[error.action];
  if (action) await action.run();
}));

$("logs").addEventListener("click", () => busy(async () => {
  const problem = await invoke("show_logs");
  if (problem) setStatus("Could not open the log folder: " + problem);
}));

$("copy").addEventListener("click", () => busy(async () => {
  const text = await invoke("get_diagnostics");
  try {
    await navigator.clipboard.writeText(text);
    setStatus("Diagnostics copied. Paste them into your bug report.", true);
  } catch {
    // No clipboard access: show the text so it can be copied by hand.
    const box = $("diagnostics");
    box.value = text;
    box.hidden = false;
    box.focus();
    box.select();
    setStatus("Copy the diagnostics below into your bug report.", true);
  }
}));

const fallbackMessage = new URLSearchParams(location.search).get("message");
render(null, fallbackMessage);
invoke("get_startup_state").then(
  (state) => { currentState = state; render(state, fallbackMessage); },
  () => { /* keep the fallback message */ },
);
