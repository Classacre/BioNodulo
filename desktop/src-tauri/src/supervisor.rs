use std::collections::VecDeque;
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Emitter};
use tokio::io::{AsyncBufReadExt, AsyncRead, BufReader};
use tokio::process::{Child, Command};

use crate::backend_log::BackendLog;
use crate::failure::ShellError;
use crate::{paths, port};

const MAX_LOG_LINES: usize = 2000;
/// Lines a page gets when it backfills its log view; also its DOM cap.
pub const BACKFILL_LOG_LINES: usize = 500;
/// Lines carried by the startup state for the error page.
const STATE_LOG_LINES: usize = 20;
const FORCE_KILL_GRACE: Duration = Duration::from_secs(10);
const HEALTH_TIMEOUT_NATIVE: Duration = Duration::from_secs(60);
/// A cold WSL VM boots, mounts and imports over 9P before the backend listens.
const HEALTH_TIMEOUT_WSL: Duration = Duration::from_secs(180);
const HEALTH_REQ_TIMEOUT: Duration = Duration::from_secs(2);

pub fn health_budget(via_wsl: bool) -> Duration {
    if via_wsl {
        HEALTH_TIMEOUT_WSL
    } else {
        HEALTH_TIMEOUT_NATIVE
    }
}

/// What the loading page says while it waits for `/api/health`.
pub fn waiting_label(elapsed_secs: u64, budget: Duration) -> String {
    if elapsed_secs < 10 {
        "Waiting for backend to become ready…".to_string()
    } else if elapsed_secs < 30 {
        format!("Still starting… ({elapsed_secs}s)")
    } else {
        format!(
            "Starting (this can take up to {}s on first launch)… ({elapsed_secs}s)",
            budget.as_secs()
        )
    }
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum PythonStatus {
    Starting,
    Running,
    Stopping,
    Stopped,
    Error,
}

impl PythonStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            PythonStatus::Starting => "starting",
            PythonStatus::Running => "running",
            PythonStatus::Stopping => "stopping",
            PythonStatus::Stopped => "stopped",
            PythonStatus::Error => "error",
        }
    }
}

/// Where startup stands, readable at any time by the local pages.
///
/// Events alone lose whatever happened before a page subscribed (the loading
/// page appears after the backend start has begun), so every change is stored
/// here and also emitted as `startup:progress` with the whole state. `rev`
/// grows with every change, so a page can ignore an event older than what it
/// already shows.
#[derive(Serialize, Clone, Debug, Default, PartialEq)]
pub struct StartupState {
    /// `check_env`, `start_process` or `health_wait`.
    pub stage: String,
    pub label: String,
    pub done: bool,
    pub elapsed_secs: u64,
    pub error: Option<ShellError>,
    /// Things the user should know that did not stop the start.
    pub notices: Vec<String>,
    pub rev: u64,
    /// The backend's last lines; filled only in [`Supervisor::startup_state`].
    pub recent_log: Vec<String>,
}

impl StartupState {
    /// The state at the beginning of an attempt: notices stay, and `rev` keeps
    /// growing so pages never mistake the new state for an old one.
    fn fresh(&self) -> StartupState {
        StartupState {
            stage: "check_env".into(),
            notices: self.notices.clone(),
            rev: self.rev,
            ..StartupState::default()
        }
    }
}

struct Inner {
    status: PythonStatus,
    logs: VecDeque<String>,
    /// Number of lines ever appended; the sequence number of the newest one.
    log_seq: u64,
    /// `log_seq` when the current start began: a failure is explained by its
    /// own output, not by an earlier attempt's.
    attempt_seq: u64,
    log_file: Option<BackendLog>,
    startup: StartupState,
    server_url: String,
    port: u16,
    child_pid: Option<u32>,
}

pub struct Supervisor {
    inner: Arc<Mutex<Inner>>,
    child: Arc<tokio::sync::Mutex<Option<Child>>>,
}

impl Default for Supervisor {
    fn default() -> Self {
        Supervisor {
            inner: Arc::new(Mutex::new(Inner {
                status: PythonStatus::Stopped,
                logs: VecDeque::with_capacity(MAX_LOG_LINES),
                log_seq: 0,
                attempt_seq: 0,
                log_file: None,
                startup: StartupState::default(),
                server_url: String::new(),
                port: 0,
                child_pid: None,
            })),
            child: Arc::new(tokio::sync::Mutex::new(None)),
        }
    }
}

impl Supervisor {
    pub fn status(&self) -> PythonStatus {
        self.inner.lock().unwrap().status
    }

    pub fn server_url(&self) -> String {
        self.inner.lock().unwrap().server_url.clone()
    }

    /// The newest lines for a page's log view, and the sequence number of the
    /// last one: `python:log` events with a higher `seq` are newer.
    pub fn logs(&self) -> (u64, Vec<String>) {
        let inner = self.inner.lock().unwrap();
        (inner.log_seq, tail(&inner.logs, BACKFILL_LOG_LINES))
    }

    pub fn log_tail(&self, lines: usize) -> Vec<String> {
        tail(&self.inner.lock().unwrap().logs, lines)
    }

    /// Like [`Self::log_tail`], but only lines printed since the current (or
    /// last) start began.
    pub fn attempt_log_tail(&self, lines: usize) -> Vec<String> {
        attempt_tail(&self.inner.lock().unwrap(), lines)
    }

    pub fn startup_state(&self) -> StartupState {
        let inner = self.inner.lock().unwrap();
        let mut state = inner.startup.clone();
        state.recent_log = attempt_tail(&inner, STATE_LOG_LINES);
        state
    }

    /// Record why startup failed, for the error page.
    pub fn fail(&self, app: &AppHandle, error: ShellError) {
        self.handles().update(app, |state| state.error = Some(error));
    }

    /// Forget the last attempt before starting again, so the loading page does
    /// not show its failure or its last step while the new one has not begun.
    pub fn clear_failure(&self, app: &AppHandle) {
        self.handles().update(app, |state| *state = state.fresh());
    }

    pub fn add_notice(&self, notice: String) {
        let mut inner = self.inner.lock().unwrap();
        inner.startup.notices.push(notice);
        inner.startup.rev += 1;
    }

    /// The notices, handed out once. A start that succeeds shows them in the
    /// app; until then they stay on the state for the error page.
    pub fn take_notices(&self) -> Vec<String> {
        let mut inner = self.inner.lock().unwrap();
        let notices = std::mem::take(&mut inner.startup.notices);
        if !notices.is_empty() {
            inner.startup.rev += 1;
        }
        notices
    }

    pub fn progress(&self, app: &AppHandle, stage: &str, label: &str, done: bool) {
        self.handles().progress(app, stage, label, done, 0);
    }

    fn set_status(&self, app: &AppHandle, status: PythonStatus) {
        {
            let mut inner = self.inner.lock().unwrap();
            if inner.status == status {
                return;
            }
            inner.status = status;
        }
        let _ = app.emit("python:status-change", status.as_str());
    }

    /// Move to Starting unless a start is under way or done, in one step, so
    /// two callers (a Retry clicked twice) cannot both spawn a backend.
    fn begin_start(&self, app: &AppHandle) -> bool {
        {
            let mut inner = self.inner.lock().unwrap();
            if matches!(inner.status, PythonStatus::Running | PythonStatus::Starting) {
                return false;
            }
            inner.status = PythonStatus::Starting;
            inner.startup = inner.startup.fresh();
            inner.attempt_seq = inner.log_seq;
        }
        let _ = app.emit("python:status-change", PythonStatus::Starting.as_str());
        true
    }

    /// Start the backend and wait until it answers. Returns `Ok` at once when
    /// it is already running or another start is under way.
    pub async fn start(&self, app: &AppHandle) -> Result<(), String> {
        if !self.begin_start(app) {
            return Ok(());
        }
        let result = self.launch(app).await;
        if result.is_err() {
            self.set_status(app, PythonStatus::Error);
        }
        result
    }

    async fn launch(&self, app: &AppHandle) -> Result<(), String> {
        self.progress(app, "check_env", "Checking Python environment…", false);

        let venv = paths::venv_path(app);
        let python = paths::venv_python(&venv);
        let backend = paths::backend_path(app);
        let main_script = paths::backend_entry_script(app);
        let workspace = paths::workspace_path(app);
        let logs = paths::logs_path(app);

        if !python.exists() {
            return Err(format!(
                "Python interpreter not found at \"{}\". Run first-run setup.",
                python.display()
            ));
        }
        // Existing is not the same as working. After an upgrade the venv can
        // still point at an interpreter the previous installation owned, and
        // launching it exits 103 with "No Python at ..." -- an error about a
        // path the user never chose. Rebuild instead of spawning it.
        if !paths::venv_is_usable(app, &venv) {
            log::warn!("[supervisor] venv at {} cannot start; rebuilding", venv.display());
            self.progress(app, "check_env", "Rebuilding the Python environment…", false);
            crate::provision::setup(app)
                .await
                .map_err(|err| format!("The Python environment could not be rebuilt: {err}"))?;
        }
        self.progress(app, "check_env", "Python environment ready", true);
        if !main_script.exists() {
            return Err(format!(
                "Backend entry script not found at \"{}\".",
                main_script.display()
            ));
        }

        // Local execution on Windows runs the backend inside WSL2, because
        // bioconda publishes no Windows packages. That changes two things: the
        // process is launched through wsl.exe, and the socket has to be
        // reachable across the VM boundary.
        let via_wsl = crate::wsl_mode_enabled(app);
        let base_port = if via_wsl { crate::wsl::MIN_FORWARDED_PORT } else { 8188 };
        let free = port::find_free_port(base_port).map_err(|e| e.to_string())?;
        // Loopback-only would be unreachable from Windows; WSL forwards a
        // listener bound to all interfaces.
        let bind_host = if via_wsl { "0.0.0.0" } else { "127.0.0.1" };
        let url = format!("http://127.0.0.1:{free}");
        {
            let mut inner = self.inner.lock().unwrap();
            inner.port = free;
            inner.server_url = url.clone();
        }

        let _ = std::fs::create_dir_all(&workspace);
        self.open_backend_log(&logs, via_wsl);

        // Under WSL the workspace lives on ext4 inside the distribution. Runs
        // touch a great many files, and /mnt/c costs roughly 10x each time.
        let project_root: String = if via_wsl {
            crate::wsl::linux_workspace()
        } else {
            workspace.to_string_lossy().into_owned()
        };

        let cors_origins = format!("{},https://cloud.bionodulo.com", url);
        let cf = crate::paths::cloudflared_path(app);

        // Every path handed across the WSL boundary must already be a Linux
        // path, and the environment must travel explicitly: variables set on
        // wsl.exe do not reach the process inside the distribution.
        let to_side = |path: &std::path::Path| -> Result<String, String> {
            if via_wsl {
                crate::wsl::to_wsl_path(path)
            } else {
                Ok(path.to_string_lossy().into_owned())
            }
        };
        let script = to_side(&main_script)?;
        let workdir = to_side(&backend)?;
        let py_path = to_side(&backend)?;
        let venv_dir = if via_wsl {
            crate::wsl::venv_path()
        } else {
            venv.to_string_lossy().into_owned()
        };

        let app_args: Vec<String> = vec![
            "--host".into(),
            bind_host.into(),
            "--port".into(),
            free.to_string(),
            "--project-root".into(),
            project_root.clone(),
        ];
        let mut envs: Vec<(String, String)> = vec![
            ("PYTHONPATH".into(), py_path),
            ("PYTHONUNBUFFERED".into(), "1".into()),
            ("VIRTUAL_ENV".into(), venv_dir),
            ("BIONODULO_HOST".into(), bind_host.into()),
            ("BIONODULO_PORT".into(), free.to_string()),
            ("BIONODULO_CORS_ORIGINS".into(), cors_origins),
            ("BIONODULO_CORS_ALLOW_LOOPBACK".into(), "1".into()),
        ];
        // cloudflared is a Windows executable, so it cannot be launched from
        // inside the distribution. Sharing a workflow falls back to the cloud
        // path there rather than silently pointing at an unrunnable binary.
        if cf.exists() && !via_wsl {
            envs.push((
                "BIONODULO_CLOUDFLARED".into(),
                cf.to_string_lossy().into_owned(),
            ));
        }

        let mut cmd = if via_wsl {
            let mut c = Command::new("wsl.exe");
            c.args(crate::wsl::backend_argv(
                &workdir,
                &crate::wsl::linux_python(),
                &script,
                &app_args,
                &envs,
            ));
            c
        } else {
            let mut c = Command::new(&python);
            c.arg(&script).args(&app_args).current_dir(&backend);
            for (key, value) in &envs {
                c.env(key, value);
            }
            c
        };
        cmd.stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .kill_on_drop(false);
        #[cfg(windows)]
        {
            use std::os::windows::process::CommandExt;
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let starting = if via_wsl {
            "Starting backend inside WSL2…"
        } else {
            "Starting local backend…"
        };
        self.progress(app, "start_process", starting, false);
        let mut child = cmd.spawn().map_err(|e| format!("Failed to spawn backend: {e}"))?;
        let pid = child.id();
        self.inner.lock().unwrap().child_pid = pid;

        // Stream stdout + stderr into the ring buffer, backend.log and events.
        if let Some(out) = child.stdout.take() {
            tokio::spawn(pump_lines(out, self.handles(), app.clone()));
        }
        if let Some(err) = child.stderr.take() {
            tokio::spawn(pump_lines(err, self.handles(), app.clone()));
        }

        *self.child.lock().await = Some(child);

        self.progress(app, "start_process", "Backend process launched", true);
        let budget = health_budget(via_wsl);
        self.progress(app, "health_wait", &waiting_label(0, budget), false);

        // Elapsed time updates while we wait for the backend to answer. This
        // keeps the loading screen from looking frozen during WSL2 boot.
        let ticker_app = app.clone();
        let ticker_handles = self.handles();
        let ticker = tauri::async_runtime::spawn(async move {
            let t0 = Instant::now();
            loop {
                tokio::time::sleep(Duration::from_secs(3)).await;
                let elapsed = t0.elapsed().as_secs();
                ticker_handles.waiting(&ticker_app, &waiting_label(elapsed, budget), elapsed);
            }
        });

        let waited = self.wait_for_ready(url, free, via_wsl, budget).await;
        ticker.abort();
        match waited {
            Ok(reachable) => {
                self.progress(app, "health_wait", "Backend ready", true);
                // Adopt whichever address answered: under WSL that may be the
                // distribution's own IP rather than loopback.
                self.inner.lock().unwrap().server_url = reachable;
                self.set_status(app, PythonStatus::Running);
                Ok(())
            }
            Err(e) => {
                // A backend that never answered must not linger: it holds the
                // port and, under WSL, keeps the VM busy.
                let _ = self.stop().await;
                Err(e)
            }
        }
    }

    fn open_backend_log(&self, dir: &std::path::Path, via_wsl: bool) {
        let opened = BackendLog::open(dir).and_then(|mut file| {
            let started = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map(|d| d.as_secs())
                .unwrap_or(0);
            file.append(&format!(
                "=== BioNodulo {} starting the backend{} (unix time {started}) ===",
                env!("CARGO_PKG_VERSION"),
                if via_wsl { " inside WSL2" } else { "" },
            ))?;
            Ok(file)
        });
        let file = match opened {
            Ok(file) => Some(file),
            Err(error) => {
                log::warn!("[supervisor] backend.log unavailable in {}: {error}", dir.display());
                None
            }
        };
        self.inner.lock().unwrap().log_file = file;
    }

    /// Last few captured lines, for embedding in a startup failure.
    fn recent_output(&self) -> String {
        let lines = self.attempt_log_tail(8);
        if lines.is_empty() {
            return " It produced no output at all, which usually means the command \
                     itself could not run."
                .to_string();
        }
        format!("\n\n{}", lines.join("\n"))
    }

    /// Probe `/api/health` until the backend answers, returning the base URL
    /// that did.
    ///
    /// Loopback is probed from the first moment. Under WSL the distribution's
    /// own address is a fallback for when loopback forwarding is broken (after
    /// sleep/wake, under some VPN drivers); finding it spawns another wsl.exe,
    /// so it is resolved beside the probes rather than before them and joins
    /// the candidates once known. Every candidate is tried on each pass.
    async fn wait_for_ready(
        &self,
        loopback: String,
        port: u16,
        via_wsl: bool,
        budget: Duration,
    ) -> Result<String, String> {
        let client = reqwest::Client::builder()
            .timeout(HEALTH_REQ_TIMEOUT)
            .build()
            .map_err(|e| e.to_string())?;
        let mut candidates = vec![loopback];
        let mut vm_ip = via_wsl.then(|| tokio::spawn(crate::wsl::runtime::vm_ip()));

        let start = Instant::now();
        let outcome = loop {
            if start.elapsed() >= budget {
                break Err(format!(
                    "Backend did not become ready within {}s.{}",
                    budget.as_secs(),
                    self.recent_output()
                ));
            }
            if vm_ip.as_ref().is_some_and(|task| task.is_finished()) {
                if let Some(task) = vm_ip.take() {
                    if let Ok(Some(ip)) = task.await {
                        candidates = crate::wsl::candidate_urls(port, Some(&ip));
                    }
                }
            }
            {
                let mut guard = self.child.lock().await;
                if let Some(c) = guard.as_mut() {
                    if let Ok(Some(status)) = c.try_wait() {
                        // "Check the logs" is useless advice when the backend
                        // died before writing any: quote what it actually
                        // printed, which is where the real cause is.
                        break Err(format!(
                            "Backend exited ({status}) before becoming ready.{}",
                            self.recent_output()
                        ));
                    }
                }
            }
            let mut answered = None;
            for base in &candidates {
                if let Ok(resp) = client.get(format!("{base}/api/health")).send().await {
                    if resp.status().is_success() {
                        answered = Some(base.clone());
                        break;
                    }
                }
            }
            if let Some(base) = answered {
                break Ok(base);
            }
            tokio::time::sleep(Duration::from_millis(150)).await;
        };
        if let Some(task) = vm_ip {
            task.abort();
        }
        outcome
    }

    pub async fn stop(&self) -> Result<(), String> {
        let mut guard = self.child.lock().await;
        let Some(mut child) = guard.take() else {
            self.force_status(PythonStatus::Stopped);
            return Ok(());
        };
        self.force_status(PythonStatus::Stopping);

        // Graceful SIGTERM (Unix) then SIGKILL after grace; on Windows, kill().
        #[cfg(unix)]
        {
            if let Some(pid) = child.id() {
                use nix::sys::signal::{kill, Signal};
                use nix::unistd::Pid;
                let _ = kill(Pid::from_raw(pid as i32), Signal::SIGTERM);
            }
        }
        #[cfg(windows)]
        {
            let _ = child.start_kill();
        }

        let killed = tokio::time::timeout(FORCE_KILL_GRACE, child.wait()).await;
        if killed.is_err() {
            let _ = child.start_kill(); // SIGKILL on Unix
            let _ = child.wait().await;
        }
        self.force_status(PythonStatus::Stopped);
        Ok(())
    }

    fn force_status(&self, status: PythonStatus) {
        self.inner.lock().unwrap().status = status;
    }

    // Cheap handle clone for the reader and ticker tasks (shares the Arcs).
    fn handles(&self) -> SupervisorHandles {
        SupervisorHandles {
            inner: self.inner.clone(),
        }
    }
}

fn tail(lines: &VecDeque<String>, n: usize) -> Vec<String> {
    lines.iter().skip(lines.len().saturating_sub(n)).cloned().collect()
}

fn attempt_tail(inner: &Inner, n: usize) -> Vec<String> {
    let since_start = usize::try_from(inner.log_seq - inner.attempt_seq).unwrap_or(usize::MAX);
    tail(&inner.logs, n.min(since_start))
}

/// Forward every line of a child's output. Bytes that are not UTF-8 are
/// replaced rather than ending the stream: a reader that stopped would leave
/// the pipe full and block the backend on its next write.
async fn pump_lines(stream: impl AsyncRead + Unpin, handles: SupervisorHandles, app: AppHandle) {
    let mut reader = BufReader::new(stream);
    let mut buf = Vec::new();
    loop {
        buf.clear();
        match reader.read_until(b'\n', &mut buf).await {
            Ok(0) | Err(_) => break,
            Ok(_) => {
                let line = String::from_utf8_lossy(&buf);
                handles.append_log(&app, line.trim_end_matches(['\r', '\n']).to_string());
            }
        }
    }
}

#[derive(Clone)]
struct SupervisorHandles {
    inner: Arc<Mutex<Inner>>,
}

impl SupervisorHandles {
    /// Change the startup state and tell the pages.
    fn update(&self, app: &AppHandle, change: impl FnOnce(&mut StartupState)) {
        let snapshot = {
            let mut inner = self.inner.lock().unwrap();
            change(&mut inner.startup);
            inner.startup.rev += 1;
            inner.startup.clone()
        };
        let _ = app.emit("startup:progress", snapshot);
    }

    fn progress(&self, app: &AppHandle, stage: &str, label: &str, done: bool, elapsed_secs: u64) {
        self.update(app, |state| {
            state.stage = stage.to_string();
            state.label = label.to_string();
            state.done = done;
            state.elapsed_secs = elapsed_secs;
        });
    }

    /// A ticker update, applied only while the health wait is still running:
    /// the ticker may wake once more after the wait has ended.
    fn waiting(&self, app: &AppHandle, label: &str, elapsed_secs: u64) {
        let still_waiting = {
            let inner = self.inner.lock().unwrap();
            let state = &inner.startup;
            state.stage == "health_wait" && !state.done && state.error.is_none()
        };
        if still_waiting {
            self.progress(app, "health_wait", label, false, elapsed_secs);
        }
    }

    fn append_log(&self, app: &AppHandle, line: String) {
        let (seq, line) = self.record_line(line);
        let _ = app.emit("python:log", serde_json::json!({ "seq": seq, "line": line }));
    }

    /// Keep one backend line in the buffer and backend.log; returns its
    /// sequence number and the line as kept.
    fn record_line(&self, line: String) -> (u64, String) {
        // wsl.exe writes its own messages as UTF-16; drop the NUL halves.
        let line = if line.contains('\0') { line.replace('\0', "") } else { line };
        // Masked before the buffer, so backend.log, the pages and the
        // diagnostics never see a credential the backend printed.
        let masked = match crate::log_mask::mask_secrets(&line) {
            std::borrow::Cow::Owned(masked) => Some(masked),
            std::borrow::Cow::Borrowed(_) => None,
        };
        let line = masked.unwrap_or(line);
        let mut inner = self.inner.lock().unwrap();
        if inner.logs.len() >= MAX_LOG_LINES {
            inner.logs.pop_front();
        }
        inner.logs.push_back(line.clone());
        inner.log_seq += 1;
        if let Some(file) = inner.log_file.as_mut() {
            if let Err(error) = file.append(&line) {
                log::warn!("[supervisor] backend.log write failed, no longer writing: {error}");
                inner.log_file = None;
            }
        }
        (inner.log_seq, line)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wsl_gets_a_longer_budget_than_a_native_start() {
        assert_eq!(health_budget(false), Duration::from_secs(60));
        assert_eq!(health_budget(true), Duration::from_secs(180));
    }

    #[test]
    fn the_waiting_text_names_the_real_budget() {
        assert_eq!(waiting_label(3, health_budget(true)), "Waiting for backend to become ready…");
        assert_eq!(waiting_label(12, health_budget(true)), "Still starting… (12s)");
        assert!(waiting_label(45, health_budget(true)).contains("up to 180s"));
        assert!(waiting_label(45, health_budget(false)).contains("up to 60s"));
    }

    #[test]
    fn tail_returns_the_newest_lines_in_order() {
        let lines: VecDeque<String> = (0..5).map(|n| n.to_string()).collect();
        assert_eq!(tail(&lines, 2), ["3", "4"]);
        assert_eq!(tail(&lines, 10).len(), 5);
    }

    #[test]
    fn a_new_attempt_keeps_notices_and_moves_rev_forward_only() {
        let old = StartupState {
            stage: "health_wait".into(),
            label: "Still starting… (40s)".into(),
            done: true,
            error: Some(crate::failure::classify_failure("x", &[])),
            notices: vec!["settings were reset".into()],
            rev: 12,
            ..Default::default()
        };
        let fresh = old.fresh();
        assert_eq!(fresh.stage, "check_env");
        assert_eq!(fresh.label, "");
        assert!(!fresh.done);
        assert_eq!(fresh.error, None);
        assert_eq!(fresh.notices, ["settings were reset"]);
        assert_eq!(fresh.rev, 12);
    }

    #[test]
    fn a_failure_is_explained_by_its_own_attempt_only() {
        let sup = Supervisor::default();
        {
            let mut inner = sup.inner.lock().unwrap();
            for line in ["ModuleNotFoundError: No module named 'old'", "earlier attempt"] {
                inner.logs.push_back(line.into());
                inner.log_seq += 1;
            }
            inner.attempt_seq = inner.log_seq;
            inner.logs.push_back("this attempt".into());
            inner.log_seq += 1;
        }
        assert_eq!(sup.attempt_log_tail(40), ["this attempt"]);
        assert_eq!(sup.log_tail(40).len(), 3, "diagnostics still see everything");
        assert_eq!(sup.startup_state().recent_log, ["this attempt"]);
    }

    #[test]
    fn notices_are_handed_out_once() {
        let sup = Supervisor::default();
        sup.add_notice("settings were reset".into());
        let rev = sup.startup_state().rev;

        assert_eq!(sup.take_notices(), ["settings were reset"]);
        assert!(sup.take_notices().is_empty());
        let state = sup.startup_state();
        assert!(state.notices.is_empty());
        assert!(state.rev > rev, "pages must see the change");
    }

    #[test]
    fn the_access_token_never_reaches_the_buffer_or_backend_log() {
        let dir = std::env::temp_dir().join("bn-supervisor-masked-log");
        let _ = std::fs::remove_dir_all(&dir);
        let sup = Supervisor::default();
        sup.inner.lock().unwrap().log_file = Some(BackendLog::open(&dir).unwrap());
        let handles = sup.handles();

        let line = "INFO:     127.0.0.1:5000 - \"WebSocket /ws?token=abc.def.ghi\" [accepted]";
        let (seq, kept) = handles.record_line(line.to_string());
        handles.record_line("INFO:     Application startup complete.".to_string());

        assert_eq!(seq, 1);
        assert!(!kept.contains("abc.def.ghi"), "{kept}");
        let (_, buffered) = sup.logs();
        assert!(buffered.iter().all(|l| !l.contains("abc.def.ghi")), "{buffered:?}");
        assert_eq!(buffered[1], "INFO:     Application startup complete.");
        let written = std::fs::read_to_string(crate::backend_log::file_in(&dir)).unwrap();
        assert!(written.contains("/ws?token=***") && !written.contains("abc.def.ghi"), "{written}");
    }

    #[test]
    fn startup_state_serialises_for_the_pages() {
        let state = StartupState { stage: "health_wait".into(), rev: 3, ..Default::default() };
        let json = serde_json::to_value(&state).unwrap();
        for key in ["stage", "label", "done", "elapsed_secs", "error", "notices", "rev", "recent_log"] {
            assert!(json.get(key).is_some(), "{key} missing from {json}");
        }
    }
}
