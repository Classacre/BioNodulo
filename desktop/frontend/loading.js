// Loading screen shown while the backend boots. The shell navigates away once
// the backend is healthy, or to error.html when it is not.
//
// The page can open after startup has begun, so it first reads what it missed
// (get_startup_state, get_python_logs) and then follows the events:
//   startup:progress — the whole startup state, with a growing `rev`
//   setup:progress   — provision.rs, when the Python environment is rebuilt
//   python:log       — one backend output line, with a growing `seq`
// Events that arrive while the backfill is in flight are held and applied
// after it, skipping any the backfill already covered.
const { invoke } = window.__TAURI__.core;
const { listen } = window.__TAURI__.event;

const STEP_ORDER = ["check_env", "start_process", "health_wait"];
const MAX_LOG_LINES = 500;

const $ = (id) => document.getElementById(id);

// ---- steps ----
// Each step is pending, active, done or error; the stage the shell is in
// decides all of them.
function setStepState(key, state) {
  const el = $("s-" + key);
  if (!el) return;
  el.classList.remove("pending", "active", "done", "error");
  el.classList.add(state);
  const icon = el.querySelector(".step-icon");
  if (icon) icon.textContent = state === "done" ? "✓" : state === "error" ? "✕" : "";
}

function setStepDetail(key, text) {
  const d = $("d-" + key);
  if (d) d.textContent = text || "";
}

let shownRev = -1;
let currentStage = STEP_ORDER[0];

function renderState(state) {
  if (!state || typeof state.rev !== "number" || state.rev <= shownRev) return;
  shownRev = state.rev;
  const index = STEP_ORDER.indexOf(state.stage);
  if (index < 0) return;
  currentStage = state.stage;
  STEP_ORDER.forEach((key, i) => {
    if (i < index) {
      setStepState(key, "done");
      setStepDetail(key, "");
    } else if (i > index) {
      setStepState(key, "pending");
      setStepDetail(key, "");
    }
  });
  if (state.error) {
    setStepState(state.stage, "error");
    setStepDetail(state.stage, state.error.headline || state.label);
  } else if (state.done) {
    setStepState(state.stage, "done");
    setStepDetail(state.stage, "");
  } else {
    setStepState(state.stage, "active");
    setStepDetail(state.stage, state.label);
  }
}

// ---- log area ----
const logEl = $("log");
// Sequence number of the last line the backfill showed. Live lines can arrive
// out of order (stdout and stderr are read by two tasks), so only this
// watermark decides what was already shown: each line is emitted once.
let backfillSeq = 0;

function appendLog(text) {
  if (!text) return;
  logEl.appendChild(document.createTextNode(text + "\n"));
  while (logEl.childNodes.length > MAX_LOG_LINES) logEl.removeChild(logEl.firstChild);
  logEl.scrollTop = logEl.scrollHeight;
}

function appendBackendLine(entry) {
  if (!entry || typeof entry.seq !== "number" || entry.seq <= backfillSeq) return;
  appendLog(entry.line);
}

$("log-toggle").addEventListener("click", () => {
  const open = $("log-body").classList.toggle("open");
  $("log-toggle").setAttribute("aria-expanded", String(open));
  $("log-arrow").textContent = open ? "▾" : "▸";
});

// ---- events, then backfill ----
let held = [];
function whenReady(handle) {
  return (event) => (held ? held.push(() => handle(event.payload)) : handle(event.payload));
}

// A rebuild of the Python environment reports through setup:progress; show it
// under the environment step so the user knows why startup takes longer.
function onSetupProgress(payload) {
  const { phase, message } = payload || {};
  if (!phase || !message) return;
  if (currentStage === "check_env") setStepDetail("check_env", message);
  appendLog("[setup] " + message);
}

const subscribed = Promise.all([
  listen("startup:progress", whenReady(renderState)),
  listen("setup:progress", whenReady(onSetupProgress)),
  listen("python:log", whenReady(appendBackendLine)),
]);

subscribed
  .then(() => Promise.all([
    invoke("get_startup_state").catch(() => null),
    invoke("get_python_logs").catch(() => null),
  ]))
  .then(([state, logs]) => {
    if (logs && Array.isArray(logs.lines)) {
      for (const line of logs.lines) appendLog(line);
      if (typeof logs.seq === "number") backfillSeq = logs.seq;
    }
    renderState(state);
  })
  .finally(() => {
    const pending = held || [];
    held = null;
    for (const apply of pending) apply();
  });
