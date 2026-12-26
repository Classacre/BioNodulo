use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Emitter};
use tokio::io::{AsyncBufReadExt, AsyncRead, BufReader};
use tokio::process::{Child, Command};

use crate::backend_log::BackendLog;
use crate::discovery::{self, Discovery};
use crate::failure::{local_execution_failure, ShellError, COMPONENTS_NOT_UPDATED, STOPPED_AFTER_START};
use crate::provision::{self, BeforeStart, NativeVenv, Runtime};
use crate::{paths, port, processes, settings, wsl};

const MAX_LOG_LINES: usize = 2000;
/// Lines a page gets when it backfills its log view; also its DOM cap.
pub const BACKFILL_LOG_LINES: usize = 500;
/// Lines carried by the startup state for the error page.
const STATE_LOG_LINES: usize = 20;
const FORCE_KILL_GRACE: Duration = Duration::from_secs(10);
/// How often a running backend is checked for having exited.
const WATCH_INTERVAL: Duration = Duration::from_secs(1);
/// The native backend's preferred port, the one every earlier version used
/// when it was free.
const NATIVE_BASE_PORT: u16 = 8188;
/// How long a stored port may stay busy after a stop before it counts as
/// taken: under WSL the Windows side of the port forwarding lets go of a port
/// a moment after the backend inside the distribution has.
const PORT_RELEASE_WAIT: Duration = Duration::from_secs(3);
/// Inside the distribution the backend listens on every interface, so the
/// shell can fall back to the distribution's own address when loopback
/// forwarding is broken.
const WSL_BIND_HOST: &str = "0.0.0.0";
const NATIVE_BIND_HOST: &str = "127.0.0.1";
const HEALTH_TIMEOUT_NATIVE: Duration = Duration::from_secs(60);
/// A cold WSL VM boots, mounts and imports over 9P before the backend listens.
const HEALTH_TIMEOUT_WSL: Duration = Duration::from_secs(180);
const HEALTH_REQ_TIMEOUT: Duration = Duration::from_secs(2);
/// The header in which a backend's `/api/health` names the start it belongs to.
const LAUNCH_HEADER: &str = "x-bionodulo-launch";
/// Added to a timeout when something answered without the right start's name.
const ANSWERED_AS_SOMEONE_ELSE: &str = " Something else answered on this address without the identity \
     of this start: another program, or a BioNodulo engine of another version.";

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
        format!("Starting (this can take up to {}s on first launch)… ({elapsed_secs}s)", budget.as_secs())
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
    /// `check_env`, `update_components` (only when the packages have to be
    /// brought up to date after an app update), `start_process` or
    /// `health_wait`.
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
    /// Where this attempt's backend listens and where the editor's local data
    /// lives; they differ while it runs on a temporary address.
    pub address: Option<port::BackendAddress>,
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
    /// The port of the current (or last) backend: the discovery file and the
    /// WSL stop name it.
    port: u16,
    /// Whether the current backend runs inside the WSL distribution.
    via_wsl: bool,
    /// Grows with every start, so a watcher of an earlier backend never acts
    /// on a later one.
    generation: u64,
    /// The discovery file, while it exists.
    discovery: Option<PathBuf>,
    /// Which launch modes ran before this shell started, for the home port of
    /// an installation that an earlier version used.
    earlier_use: port::EarlierUse,
}

pub struct Supervisor {
    inner: Arc<Mutex<Inner>>,
    child: Arc<tokio::sync::Mutex<Option<Child>>>,
    /// The kill-on-close job the backend runs in. Closing it ends the backend
    /// and everything it started, and Windows closes it when the shell exits,
    /// however it exits.
    #[cfg(windows)]
    job: Arc<Mutex<Option<job::Job>>>,
    /// Held while a backend line is recorded and emitted (see
    /// [`SupervisorHandles::append_log_with`]).
    log_order: Arc<Mutex<()>>,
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
                via_wsl: false,
                generation: 0,
                discovery: None,
                earlier_use: port::EarlierUse::default(),
            })),
            child: Arc::new(tokio::sync::Mutex::new(None)),
            #[cfg(windows)]
            job: Arc::new(Mutex::new(None)),
            log_order: Arc::new(Mutex::new(())),
        }
    }
}

/// How a backend launch is set up: where it listens and what it accepts.
struct Launch {
    via_wsl: bool,
    port: u16,
    /// The WSL distribution's own address, when it could be resolved.
    vm_ip: Option<String>,
    /// A random name for this start, handed to the backend in its
    /// environment and expected back from `/api/health`: whatever else
    /// answers on the port in the seconds before the backend binds it is not
    /// taken for the backend. It is no credential and is never logged.
    launch_id: String,
}

impl Launch {
    fn new(via_wsl: bool, port: u16, vm_ip: Option<String>) -> Result<Self, String> {
        let mut random = [0u8; 16];
        getrandom::fill(&mut random).map_err(|e| format!("Could not name this start of the backend: {e}"))?;
        let launch_id = random.iter().map(|b| format!("{b:02x}")).collect();
        Ok(Launch { via_wsl, port, vm_ip, launch_id })
    }

    fn bind_host(&self) -> &'static str {
        if self.via_wsl {
            WSL_BIND_HOST
        } else {
            NATIVE_BIND_HOST
        }
    }

    fn loopback_url(&self) -> String {
        format!("http://127.0.0.1:{}", self.port)
    }

    /// Where `/api/health` is probed, in order.
    fn candidate_urls(&self) -> Vec<String> {
        wsl::candidate_urls(self.port, self.vm_ip.as_deref())
    }

    /// The first six are how `processes` and `wsl::backend_pattern` recognise
    /// a backend, also one that another version of the app started: new ones
    /// go behind them.
    fn app_args(&self, project_root: &str) -> Vec<String> {
        let mut args: Vec<String> = vec![
            "--host".into(),
            self.bind_host().into(),
            "--port".into(),
            self.port.to_string(),
            "--project-root".into(),
            project_root.into(),
        ];
        if self.watches_stdin() {
            args.push("--stop-when-stdin-closes".into());
        }
        args
    }

    /// Whether the backend ends itself when its standard input does, which is
    /// when this process is gone, however it went. On Windows the job object
    /// does that for the native backend, and for `wsl.exe`, whose Linux
    /// process the next start ends if it stayed.
    fn watches_stdin(&self) -> bool {
        cfg!(unix) && !self.via_wsl
    }

    /// The backend's environment. The Host allowlist turns on the backend's
    /// guard against DNS rebinding: without it a web page can point a name it
    /// controls at this unauthenticated API.
    ///
    /// `pycache` is where Python keeps compiled modules: the sources sit in
    /// the install directory, which a standard user cannot write to, so
    /// without it every launch compiles every imported module again.
    fn env(
        &self,
        py_path: String,
        venv_dir: String,
        pycache: String,
        cloudflared: Option<String>,
    ) -> Vec<(String, String)> {
        let allowed_hosts =
            if self.via_wsl { wsl::allowed_hosts(self.vm_ip.as_deref()) } else { "localhost".to_string() };
        let mut envs: Vec<(String, String)> = vec![
            ("PYTHONPATH".into(), py_path),
            (provision::PYTHON_IN_UTF8.0.into(), provision::PYTHON_IN_UTF8.1.into()),
            ("PYTHONUNBUFFERED".into(), "1".into()),
            ("PYTHONPYCACHEPREFIX".into(), pycache),
            ("VIRTUAL_ENV".into(), venv_dir),
            ("BIONODULO_HOST".into(), self.bind_host().into()),
            ("BIONODULO_PORT".into(), self.port.to_string()),
            ("BIONODULO_ALLOWED_HOSTS".into(), allowed_hosts),
            ("BIONODULO_CORS_ORIGINS".into(), format!("{},https://cloud.bionodulo.com", self.loopback_url())),
            ("BIONODULO_CORS_ALLOW_LOOPBACK".into(), "1".into()),
            ("BIONODULO_LAUNCH_ID".into(), self.launch_id.clone()),
        ];
        if let Some(path) = cloudflared {
            envs.push(("BIONODULO_CLOUDFLARED".into(), path));
        }
        envs
    }
}

/// Whether a `/api/health` answer comes from the backend of this start.
fn answers_as_this_launch(status: reqwest::StatusCode, launch_header: Option<&str>, expected: &str) -> bool {
    status.is_success() && !expected.is_empty() && launch_header == Some(expected)
}

/// What one look at a running backend found.
#[derive(Debug, PartialEq, Eq)]
enum Watch {
    Running,
    /// Stopped on purpose, or replaced by a newer start: stop watching.
    Gone,
    /// It exited on its own; the text is its exit status.
    Crashed(String),
}

/// The error text for a backend that exited after it had become ready.
fn crash_message(status: &str) -> String {
    format!("{STOPPED_AFTER_START} ({status}).")
}

/// Look at the child once. A child that has exited while the status still
/// says Running is a crash: the status becomes Error, the child is reaped and
/// the discovery file goes, all before anyone is told.
async fn check_child(
    inner: &Mutex<Inner>,
    child: &tokio::sync::Mutex<Option<Child>>,
    generation: u64,
) -> Watch {
    let mut guard = child.lock().await;
    if inner.lock().unwrap().generation != generation {
        return Watch::Gone;
    }
    let Some(running) = guard.as_mut() else {
        return Watch::Gone;
    };
    let status = match running.try_wait() {
        Ok(None) => return Watch::Running,
        Ok(Some(status)) => status.to_string(),
        Err(error) => {
            log::warn!("[supervisor] cannot check the backend process: {error}");
            return Watch::Running;
        }
    };
    let published = {
        let mut inner = inner.lock().unwrap();
        if inner.status != PythonStatus::Running {
            return Watch::Gone;
        }
        inner.status = PythonStatus::Error;
        inner.discovery.take()
    };
    guard.take();
    if let Some(path) = published {
        discovery::remove(&path);
    }
    Watch::Crashed(status)
}

fn unix_now() -> u64 {
    std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0)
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

    /// Remember what the settings said at shell start, before the first-run
    /// wizard of this launch can change them. Call once, before any start.
    pub fn remember_earlier_use(&self, earlier_use: port::EarlierUse) {
        self.inner.lock().unwrap().earlier_use = earlier_use;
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
            inner.generation += 1;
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
        // Local execution on Windows runs the backend inside WSL2, because
        // bioconda publishes no Windows packages. That changes three things:
        // the environment that has to be there is the one inside the
        // distribution, the process is launched through wsl.exe, and the
        // socket has to be reachable across the VM boundary.
        let via_wsl = crate::wsl_mode_enabled(app);
        let checking =
            if via_wsl { "Checking the Linux environment…" } else { "Checking Python environment…" };
        self.progress(app, "check_env", checking, false);

        let venv = paths::venv_path(app);
        let python = paths::venv_python(&venv);
        let backend = paths::backend_path(app);
        let main_script = paths::backend_entry_script(app);
        let workspace = paths::workspace_path(app);
        let logs = paths::logs_path(app);

        let keys = port::keys(via_wsl);
        let base_port = if via_wsl { wsl::MIN_FORWARDED_PORT } else { NATIVE_BASE_PORT };
        let mut stored = port::StoredPorts {
            home: port::stored_port(&settings::get(app, keys.home), base_port),
            away: port::stored_port(&settings::get(app, keys.away), base_port),
        };
        let earlier_use = self.inner.lock().unwrap().earlier_use;
        if let Some(home) = port::seed_home(stored.home, earlier_use.used_base(via_wsl), base_port) {
            log::info!(
                "[supervisor] port {home} is the home port: earlier versions kept the editor's data there"
            );
            settings::set_internal(app, keys.home, serde_json::json!(home));
            stored.home = Some(home);
        }
        if !via_wsl {
            // Before the environment is looked at: one that is still in use
            // cannot be replaced.
            end_own_native_backends(stored, workspace.clone()).await;
        }

        provision::keep_appimage_runtime(app).await?;
        if !main_script.exists() {
            return Err(format!("Backend entry script not found at \"{}\".", main_script.display()));
        }
        self.prepare_runtime(app, via_wsl).await?;

        // The backend's Host allowlist has to name the distribution's own
        // address before it starts, for the fallback when loopback forwarding
        // is broken, so it is resolved now, beside the port choice.
        let vm_ip_lookup = via_wsl.then(|| tokio::spawn(wsl::runtime::vm_ip()));

        let data_root = paths::data_root(app);
        // Left behind by a shell that did not get to clean up.
        discovery::remove(&discovery::file_in(&data_root));

        if via_wsl {
            // Ending wsl.exe does not end the Linux process: after a crash of
            // the shell, or a restart of the WSL service, a backend of ours
            // can still hold the port inside the distribution. It is ended
            // here rather than asked about as "another program".
            let mut ports: Vec<u16> = [stored.home, stored.away].into_iter().flatten().collect();
            ports.dedup();
            wsl::runtime::end_stray_backends(WSL_BIND_HOST, &ports).await;
        }
        let choice = self.settle_port(app, stored, base_port).await?;
        let free = choice.port;
        self.handles().update(app, |state| state.address = Some(choice.address()));

        let starting = if via_wsl { "Starting backend inside WSL2…" } else { "Starting local backend…" };
        self.progress(app, "start_process", starting, false);
        let vm_ip = match vm_ip_lookup {
            Some(lookup) => lookup.await.ok().flatten(),
            None => None,
        };
        let launch = Launch::new(via_wsl, free, vm_ip)?;
        {
            let mut inner = self.inner.lock().unwrap();
            inner.port = free;
            inner.via_wsl = via_wsl;
            inner.server_url = launch.loopback_url();
        }

        let _ = std::fs::create_dir_all(&workspace);
        self.open_backend_log(&logs, via_wsl);

        // Under WSL the workspace lives on ext4 inside the distribution. Runs
        // touch a great many files, and /mnt/c costs roughly 10x each time.
        let project_root: String =
            if via_wsl { wsl::linux_workspace() } else { workspace.to_string_lossy().into_owned() };

        let cf = paths::cloudflared_path(app);

        // Every path handed across the WSL boundary must already be a Linux
        // path, and the environment must travel explicitly: variables set on
        // wsl.exe do not reach the process inside the distribution.
        let to_side = |path: &Path| -> Result<String, String> {
            if via_wsl {
                wsl::to_wsl_path(path)
            } else {
                Ok(path.to_string_lossy().into_owned())
            }
        };
        let script = to_side(&main_script)?;
        let workdir = to_side(&backend)?;
        let py_path = to_side(&backend)?;
        let venv_dir = if via_wsl { wsl::venv_path() } else { venv.to_string_lossy().into_owned() };

        let pycache = if via_wsl {
            wsl::pycache_path()
        } else {
            paths::pycache_path(app).to_string_lossy().into_owned()
        };

        let app_args = launch.app_args(&project_root);
        // cloudflared is a Windows executable, so it cannot be launched from
        // inside the distribution. Sharing a workflow falls back to the cloud
        // path there rather than silently pointing at an unrunnable binary.
        let cloudflared = (cf.exists() && !via_wsl).then(|| cf.to_string_lossy().into_owned());
        let envs = launch.env(py_path, venv_dir, pycache, cloudflared);

        let mut cmd = if via_wsl {
            let mut c = wsl::runtime::wsl_command();
            c.args(wsl::backend_argv(&workdir, &wsl::linux_python(), &script, &app_args, &envs));
            c
        } else {
            let mut c = Command::new(&python);
            c.arg(&script).args(&app_args).current_dir(&backend);
            provision::clean_environment(c.as_std_mut());
            for (key, value) in &envs {
                c.env(key, value);
            }
            c
        };
        cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).kill_on_drop(false);
        if launch.watches_stdin() {
            // The other end stays with the child in `self.child`, so it closes
            // when the backend is stopped and when this process ends.
            cmd.stdin(Stdio::piped());
        }
        #[cfg(windows)]
        {
            const CREATE_NO_WINDOW: u32 = 0x0800_0000;
            cmd.creation_flags(CREATE_NO_WINDOW);
        }

        let mut child = cmd.spawn().map_err(|e| format!("Failed to spawn backend: {e}"))?;
        #[cfg(windows)]
        self.adopt_into_job(&child);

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

        let waited = self.wait_for_ready(launch.candidate_urls(), budget, &launch.launch_id).await;
        ticker.abort();
        match waited {
            Ok(reachable) => {
                self.progress(app, "health_wait", "Backend ready", true);
                // Adopt whichever address answered: under WSL that may be the
                // distribution's own IP rather than loopback.
                self.inner.lock().unwrap().server_url = reachable;
                let keep = choice.to_store(stored);
                if keep.home != stored.home {
                    log::info!("[supervisor] port {free} is the home port from now on");
                    settings::set_internal(app, keys.home, serde_json::json!(free));
                }
                if keep.away != stored.away {
                    settings::set_internal(app, keys.away, serde_json::json!(free));
                }
                self.publish(&data_root, free);
                self.set_status(app, PythonStatus::Running);
                self.watch(app);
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

    /// Make sure the runtime this start uses is there and holds the packages
    /// the bundled backend asks for. Only that runtime: with local execution
    /// on, the venv on Windows runs nothing, so it is neither required nor
    /// built; it is built here at the first start with local execution off.
    async fn prepare_runtime(&self, app: &AppHandle, via_wsl: bool) -> Result<(), String> {
        let backend = paths::backend_path(app);
        let bundled = provision::deps_stamp(&backend)?;
        let (runtime, installed) = if via_wsl {
            let readiness = crate::local_execution_readiness(app, true).await;
            if readiness.state != wsl::WslReadiness::Ready {
                return Err(local_execution_failure(&readiness.state));
            }
            // Versions that kept the archive the distribution was imported
            // from left it next to the disk image.
            wsl::remove_import_archive(&paths::data_root(app));
            if readiness.engine_present.is_none() {
                // The distribution did not answer in time (a slow boot of the
                // virtual machine), so its stamp was not read either. That is
                // no reason to reinstall its packages: the start itself says
                // what is wrong with it, if anything is.
                log::warn!(
                    "[supervisor] the distribution did not say which packages it holds; starting as it is"
                );
                self.progress(app, "check_env", "Linux environment ready", true);
                return Ok(());
            }
            (Runtime::Distribution, readiness.stamp)
        } else {
            let venv = paths::venv_path(app);
            // Existing is not the same as working. After an upgrade the venv
            // can still point at an interpreter the previous installation
            // owned, and launching it exits 103 with "No Python at ..." -- an
            // error about a path the user never chose.
            let state = if !paths::venv_python(&venv).exists() {
                NativeVenv::Missing
            } else if paths::venv_is_usable(app, &venv) {
                NativeVenv::Usable
            } else {
                NativeVenv::Unusable
            };
            (Runtime::Native(state), provision::installed_stamp(&venv))
        };

        match provision::before_start(runtime, installed.as_deref(), &bundled) {
            BeforeStart::Start => {
                let ready = if via_wsl { "Linux environment ready" } else { "Python environment ready" };
                self.progress(app, "check_env", ready, true);
            }
            BeforeStart::BuildEnvironment => {
                let building = if runtime == Runtime::Native(NativeVenv::Missing) {
                    "Setting up the Python environment…"
                } else {
                    "Rebuilding the Python environment…"
                };
                log::warn!("[supervisor] no usable venv at {}; building it", paths::venv_path(app).display());
                self.progress(app, "check_env", building, false);
                provision::rebuild(app)
                    .await
                    .map_err(|err| format!("The Python environment could not be rebuilt: {err}"))?;
                self.progress(app, "check_env", "Python environment ready", true);
            }
            BeforeStart::UpdateComponents => {
                log::info!("[supervisor] the environment holds another dependency set than this version asks for; updating it");
                self.progress(app, "update_components", "Updating components", false);
                let updated = if via_wsl {
                    wsl::runtime::install_backend(&backend, &bundled, &mut |event| {
                        provision::report_wsl(app, event)
                    })
                    .await
                } else {
                    provision::sync_dependencies(app).await
                };
                updated.map_err(|err| format!("{COMPONENTS_NOT_UPDATED}: {err}"))?;
                self.progress(app, "update_components", "Components up to date", true);
            }
        }
        Ok(())
    }

    /// The port for this start. When the home port is taken, the person is
    /// asked first: wait for it, or run on the temporary address. A launch
    /// away from home is always logged.
    async fn settle_port(
        &self,
        app: &AppHandle,
        stored: port::StoredPorts,
        base: u16,
    ) -> Result<port::Choice, String> {
        let choose = || port::choose_port(stored, base).map_err(|e| e.to_string());
        if let Some(home) = stored.home {
            wait_until_free(home, PORT_RELEASE_WAIT).await;
        }
        let mut choice = choose()?;
        let mut holder = None;
        let mut reserved = false;
        while let port::Place::Away { home } = choice.place {
            holder = port::holder_of(home);
            // No program to close: Windows keeps the port, and "Try again"
            // could never succeed.
            reserved = holder.is_none() && port::is_reserved_by_the_system(home);
            let wait = if reserved {
                self.progress(app, "start_process", &format!("Port {home} is reserved by Windows"), false);
                home_port_dialog(app, port::reserved_notice(home), false).await
            } else {
                self.progress(
                    app,
                    "start_process",
                    &format!("Port {home} is in use by another program"),
                    false,
                );
                home_port_dialog(app, port::away_question(home, holder.as_ref()), true).await
            };
            if !wait {
                log::info!("[supervisor] continuing on a temporary address, as chosen");
                if let Some(away) = stored.away.filter(|&away| away != home) {
                    wait_until_free(away, PORT_RELEASE_WAIT).await;
                }
                choice = choose()?;
                break;
            }
            wait_until_free(home, PORT_RELEASE_WAIT).await;
            choice = choose()?;
        }
        if let port::Place::Away { .. } = choice.place {
            log::warn!("[supervisor] {}", port::away_log_line(&choice, holder.as_ref(), reserved));
        }
        Ok(choice)
    }

    /// Write the discovery file for the backend that just became ready.
    fn publish(&self, dir: &Path, port: u16) {
        let record = Discovery::new(port, env!("CARGO_PKG_VERSION"), unix_now());
        match discovery::write(dir, &record) {
            Ok(path) => self.inner.lock().unwrap().discovery = Some(path),
            Err(error) => log::warn!("[supervisor] could not write {}: {error}", discovery::FILE_NAME),
        }
    }

    fn unpublish(&self) {
        let published = self.inner.lock().unwrap().discovery.take();
        if let Some(path) = published {
            discovery::remove(&path);
        }
    }

    /// Watch the backend that just became ready: one that exits on its own is
    /// reported through the error page, with a Retry.
    fn watch(&self, app: &AppHandle) {
        let generation = self.inner.lock().unwrap().generation;
        let inner = self.inner.clone();
        let child = self.child.clone();
        #[cfg(windows)]
        let job = self.job.clone();
        let app = app.clone();
        tauri::async_runtime::spawn(async move {
            loop {
                tokio::time::sleep(WATCH_INTERVAL).await;
                match check_child(&inner, &child, generation).await {
                    Watch::Running => {}
                    Watch::Gone => return,
                    Watch::Crashed(status) => {
                        log::error!("[supervisor] the backend exited while running ({status})");
                        // Ends whatever the backend left running.
                        #[cfg(windows)]
                        drop(job.lock().unwrap().take());
                        let _ = app.emit("python:status-change", PythonStatus::Error.as_str());
                        crate::show_startup_failure(&app, &crash_message(&status));
                        return;
                    }
                }
            }
        });
    }

    #[cfg(windows)]
    fn adopt_into_job(&self, child: &Child) {
        let adopted = job::Job::kill_on_close().and_then(|job| {
            let handle =
                child.raw_handle().ok_or_else(|| std::io::Error::other("the backend has already exited"))?;
            job.assign(handle)?;
            Ok(job)
        });
        match adopted {
            Ok(job) => *self.job.lock().unwrap() = Some(job),
            Err(error) => log::warn!(
                "[supervisor] backend not in a job object, so it may outlive a crash of the shell: {error}"
            ),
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

    /// Probe `/api/health` until the backend of this start answers, returning
    /// the base URL that did. An answer without `launch_id` is someone else's:
    /// another program that took the port first must not get the editor's
    /// window and its commands.
    ///
    /// Under WSL the distribution's own address follows loopback, for when
    /// loopback forwarding is broken (after sleep/wake, under some VPN
    /// drivers). Every candidate is tried on each pass.
    async fn wait_for_ready(
        &self,
        candidates: Vec<String>,
        budget: Duration,
        launch_id: &str,
    ) -> Result<String, String> {
        let client =
            reqwest::Client::builder().timeout(HEALTH_REQ_TIMEOUT).build().map_err(|e| e.to_string())?;

        let start = Instant::now();
        let mut someone_else_answered = false;
        loop {
            if start.elapsed() >= budget {
                // The first sentence is what the error page classifies by.
                return Err(format!(
                    "Backend did not become ready within {}s.{}{}",
                    budget.as_secs(),
                    if someone_else_answered { ANSWERED_AS_SOMEONE_ELSE } else { "" },
                    self.recent_output()
                ));
            }
            {
                let mut guard = self.child.lock().await;
                if let Some(c) = guard.as_mut() {
                    if let Ok(Some(status)) = c.try_wait() {
                        // "Check the logs" is useless advice when the backend
                        // died before writing any: quote what it actually
                        // printed, which is where the real cause is.
                        return Err(format!(
                            "Backend exited ({status}) before becoming ready.{}",
                            self.recent_output()
                        ));
                    }
                }
            }
            for base in &candidates {
                if let Ok(resp) = client.get(format!("{base}/api/health")).send().await {
                    let named = resp.headers().get(LAUNCH_HEADER).and_then(|v| v.to_str().ok());
                    if answers_as_this_launch(resp.status(), named, launch_id) {
                        return Ok(base.clone());
                    }
                    someone_else_answered |= resp.status().is_success();
                }
            }
            tokio::time::sleep(Duration::from_millis(150)).await;
        }
    }

    /// Stop the backend and everything it started, and withdraw the discovery
    /// file.
    pub async fn stop(&self) -> Result<(), String> {
        let mut guard = self.child.lock().await;
        self.unpublish();
        let Some(mut child) = guard.take() else {
            self.release_job();
            self.force_status(PythonStatus::Stopped);
            return Ok(());
        };
        self.force_status(PythonStatus::Stopping);

        let (via_wsl, port) = {
            let inner = self.inner.lock().unwrap();
            (inner.via_wsl, inner.port)
        };
        if via_wsl {
            wsl::runtime::stop_backend(&mut child, WSL_BIND_HOST, port, FORCE_KILL_GRACE).await;
        } else {
            self.stop_native(&mut child).await;
        }
        self.release_job();
        self.force_status(PythonStatus::Stopped);
        Ok(())
    }

    /// Unix: SIGTERM, then SIGKILL after the grace period, for the tools of the
    /// backend too: they run in sessions of their own and would go on.
    /// Windows has no signal to ask with, so the job ends the backend and its
    /// children at once.
    async fn stop_native(&self, child: &mut Child) {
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
            let terminated = self.job.lock().unwrap().as_ref().is_some_and(|job| job.terminate().is_ok());
            if !terminated {
                let _ = child.start_kill();
            }
        }

        let ended = tokio::time::timeout(FORCE_KILL_GRACE, child.wait()).await;
        if ended.is_err() {
            #[cfg(unix)]
            if let Some(pid) = child.id() {
                log::warn!("[supervisor] the backend did not end when asked to; ending it by force");
                processes::end_tree(pid);
            }
            let _ = child.start_kill(); // SIGKILL on Unix
            let _ = child.wait().await;
        }
    }

    /// Close the job, which ends anything still in it.
    fn release_job(&self) {
        #[cfg(windows)]
        drop(self.job.lock().unwrap().take());
    }

    fn force_status(&self, status: PythonStatus) {
        self.inner.lock().unwrap().status = status;
    }

    // Cheap handle clone for the reader and ticker tasks (shares the Arcs).
    fn handles(&self) -> SupervisorHandles {
        SupervisorHandles { inner: self.inner.clone(), log_order: self.log_order.clone() }
    }
}

/// Say that the home port cannot be used and, with `offer_retry`, ask whether
/// to wait for it ("Try again") or to continue on a temporary address. Without
/// it the only button continues. Closing the dialog continues too: the app
/// should start. Answers whether to try the home port again.
async fn home_port_dialog(app: &AppHandle, text: String, offer_retry: bool) -> bool {
    use tauri::Manager;
    use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
    let (answer, answered) = tokio::sync::oneshot::channel();
    let buttons = if offer_retry {
        MessageDialogButtons::OkCancelCustom(port::TRY_AGAIN.into(), port::CONTINUE_AWAY.into())
    } else {
        MessageDialogButtons::OkCustom(port::CONTINUE_AWAY.into())
    };
    let mut dialog =
        app.dialog().message(text).title("BioNodulo").kind(MessageDialogKind::Warning).buttons(buttons);
    if let Some(window) = app.get_webview_window(crate::main_window::LABEL) {
        // A dialog over a window that is not shown yet would be hidden too.
        crate::main_window::reveal(&window);
        dialog = dialog.parent(&window);
    }
    dialog.show(move |first_button| {
        let _ = answer.send(first_button);
    });
    answered.await.unwrap_or(false) && offer_retry
}

/// End what an earlier run of this app left on the ports it keeps. Looked for
/// also while the port is free: a backend whose shell has just crashed lets go
/// of it first and then stops its tools, in the workspace this start opens. On
/// Windows none can stay (see [`Supervisor::adopt_into_job`]) but one of a
/// version without the job object, so there only a taken port is a reason.
async fn end_own_native_backends(ports: port::StoredPorts, workspace: PathBuf) {
    let suspect: Vec<u16> = [ports.home, ports.away]
        .into_iter()
        .flatten()
        .filter(|&port| cfg!(unix) || !port::is_port_free(port))
        .collect();
    if suspect.is_empty() {
        return;
    }
    let looked = tauri::async_runtime::spawn_blocking(move || {
        for port in suspect {
            processes::end_left_behind(NATIVE_BIND_HOST, port, &workspace, FORCE_KILL_GRACE);
        }
    });
    if let Err(error) = looked.await {
        log::warn!("[supervisor] could not look for a backend left from an earlier run: {error}");
    }
}

/// Wait, briefly, for a port we used last time to be released.
async fn wait_until_free(port: u16, at_most: Duration) {
    let start = Instant::now();
    while !port::is_port_free(port) && start.elapsed() < at_most {
        tokio::time::sleep(Duration::from_millis(200)).await;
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
    log_order: Arc<Mutex<()>>,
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
        self.append_log_with(line, |seq, line| {
            let _ = app.emit("python:log", serde_json::json!({ "seq": seq, "line": line }));
        });
    }

    /// Record a line and hand it to `emit` in one step. The stdout and stderr
    /// readers both call this, and a page drops a line whose `seq` is not
    /// above the last one it showed, so lines must leave in sequence order.
    fn append_log_with(&self, line: String, emit: impl FnOnce(u64, &str)) {
        let _order = self.log_order.lock().unwrap();
        let (seq, line) = self.record_line(line);
        emit(seq, &line);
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

#[cfg(windows)]
mod job {
    use std::os::windows::io::RawHandle;

    use windows_sys::Win32::Foundation::{CloseHandle, HANDLE};
    use windows_sys::Win32::System::JobObjects::{
        AssignProcessToJobObject, CreateJobObjectW, JobObjectExtendedLimitInformation,
        SetInformationJobObject, TerminateJobObject, JOBOBJECT_EXTENDED_LIMIT_INFORMATION,
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE,
    };

    /// A Windows job object whose processes all end when its last handle
    /// closes. The shell holds the only handle, so the backend and whatever it
    /// started (tool processes, a collaboration tunnel) end with the shell,
    /// even when the shell crashes or is killed.
    pub struct Job(HANDLE);

    // The handle is only ever passed to the kernel, which synchronises access.
    unsafe impl Send for Job {}
    unsafe impl Sync for Job {}

    impl Job {
        pub fn kill_on_close() -> std::io::Result<Job> {
            // SAFETY: null attributes and name create an anonymous job; the
            // handle is owned by the returned Job and closed by its Drop.
            let handle = unsafe { CreateJobObjectW(std::ptr::null(), std::ptr::null()) };
            if handle.is_null() {
                return Err(std::io::Error::last_os_error());
            }
            let job = Job(handle);
            let mut limits = JOBOBJECT_EXTENDED_LIMIT_INFORMATION::default();
            limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE;
            // SAFETY: `limits` is the structure this information class names,
            // passed with its exact size.
            let set = unsafe {
                SetInformationJobObject(
                    job.0,
                    JobObjectExtendedLimitInformation,
                    std::ptr::from_ref(&limits).cast(),
                    std::mem::size_of::<JOBOBJECT_EXTENDED_LIMIT_INFORMATION>() as u32,
                )
            };
            if set == 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(job)
        }

        pub fn assign(&self, process: RawHandle) -> std::io::Result<()> {
            // SAFETY: `process` is the live handle of a child we spawned.
            if unsafe { AssignProcessToJobObject(self.0, process) } == 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        }

        /// End every process in the job now.
        pub fn terminate(&self) -> std::io::Result<()> {
            // SAFETY: the handle is valid until Drop.
            if unsafe { TerminateJobObject(self.0, 1) } == 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        }

        #[cfg(test)]
        pub fn contains(&self, process: RawHandle) -> bool {
            use windows_sys::Win32::System::JobObjects::IsProcessInJob;
            let mut inside = 0;
            // SAFETY: both handles are live; `inside` is a valid out pointer.
            unsafe { IsProcessInJob(process, self.0, &mut inside) != 0 && inside != 0 }
        }
    }

    impl Drop for Job {
        fn drop(&mut self) {
            // SAFETY: the handle is owned by this Job and closed exactly once.
            unsafe { CloseHandle(self.0) };
        }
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
        for key in
            ["stage", "label", "done", "elapsed_secs", "error", "notices", "rev", "recent_log", "address"]
        {
            assert!(json.get(key).is_some(), "{key} missing from {json}");
        }
    }

    #[test]
    fn the_startup_state_says_when_the_editor_is_away_from_home() {
        let away = port::Choice { port: 8189, place: port::Place::Away { home: 8188 } };
        let state = StartupState { address: Some(away.address()), ..Default::default() };
        let json = serde_json::to_value(&state).unwrap();
        assert_eq!(json["address"], serde_json::json!({ "port": 8189, "home_port": 8188 }));
        assert_eq!(state.fresh().address, None, "a new attempt chooses again");
    }

    fn env_value<'a>(envs: &'a [(String, String)], key: &str) -> Option<&'a str> {
        envs.iter().find(|(k, _)| k == key).map(|(_, v)| v.as_str())
    }

    fn launch_env(launch: &Launch) -> Vec<(String, String)> {
        launch.env("/backend".into(), "/venv".into(), "/pycache".into(), None)
    }

    #[test]
    fn compiled_modules_go_to_a_folder_the_user_can_write() {
        let native = Launch::new(false, 8188, None).unwrap();
        let envs = native.env("/b".into(), "/v".into(), r"C:\Users\a\AppData\Roaming\x\pycache".into(), None);
        assert_eq!(env_value(&envs, "PYTHONPYCACHEPREFIX"), Some(r"C:\Users\a\AppData\Roaming\x\pycache"));
        // Inside the distribution it is on ext4, not on the Windows drive the
        // sources are read from.
        assert_eq!(wsl::pycache_path(), "/opt/bionodulo/pycache");
        assert!(!wsl::pycache_path().starts_with("/mnt/"));
    }

    /// The workspace path holds the person's name, and the backend prints it.
    #[test]
    fn the_backend_writes_utf8_in_both_launch_modes() {
        for via_wsl in [false, true] {
            let launch = Launch::new(via_wsl, 8300, None).unwrap();
            assert_eq!(env_value(&launch_env(&launch), "PYTHONUTF8"), Some("1"), "via WSL: {via_wsl}");
        }
    }

    #[test]
    fn a_backend_without_a_job_object_is_told_to_end_with_the_shell() {
        let native = Launch::new(false, 8188, None).unwrap().app_args("/w");
        assert_eq!(native.last().is_some_and(|last| last == "--stop-when-stdin-closes"), cfg!(unix));
        assert_eq!(native[4..6], ["--project-root", "/w"]);
        // The other end of its standard input is wsl.exe, not this process.
        let wsl = Launch::new(true, 8300, None).unwrap().app_args("/w");
        assert_eq!(wsl.len(), 6, "{wsl:?}");
    }

    #[test]
    fn both_launch_modes_turn_the_host_allowlist_on() {
        let native = Launch::new(false, 8188, None).unwrap();
        let envs = launch_env(&native);
        assert_eq!(env_value(&envs, "BIONODULO_ALLOWED_HOSTS"), Some("localhost"));
        assert_eq!(env_value(&envs, "BIONODULO_HOST"), Some("127.0.0.1"));
        assert_eq!(env_value(&envs, "BIONODULO_PORT"), Some("8188"));
        assert_eq!(native.app_args("/w")[..4], ["--host", "127.0.0.1", "--port", "8188"]);

        let wsl = Launch::new(true, 8300, None).unwrap();
        let envs = launch_env(&wsl);
        assert_eq!(env_value(&envs, "BIONODULO_ALLOWED_HOSTS"), Some("localhost"));
        assert_eq!(env_value(&envs, "BIONODULO_HOST"), Some("0.0.0.0"));
        assert_eq!(wsl.app_args("/w")[..4], ["--host", "0.0.0.0", "--port", "8300"]);

        // The fallback address must pass the allowlist, or the fallback that
        // exists for broken loopback forwarding would be refused.
        let wsl = Launch::new(true, 8300, Some("172.24.60.3".into())).unwrap();
        let envs = launch_env(&wsl);
        assert_eq!(
            env_value(&envs, "BIONODULO_ALLOWED_HOSTS"),
            Some("localhost,127.0.0.1,[::1],172.24.60.3")
        );
        assert_eq!(wsl.candidate_urls(), ["http://127.0.0.1:8300", "http://172.24.60.3:8300"]);
    }

    #[test]
    fn the_environment_keeps_cors_on_the_loopback_origin_and_cloudflared_when_given() {
        let launch = Launch::new(true, 8300, Some("172.24.60.3".into())).unwrap();
        let envs = launch.env("/b".into(), "/v".into(), "/p".into(), Some("C:\\cf.exe".into()));
        assert_eq!(
            env_value(&envs, "BIONODULO_CORS_ORIGINS"),
            Some("http://127.0.0.1:8300,https://cloud.bionodulo.com")
        );
        assert_eq!(env_value(&envs, "BIONODULO_CORS_ALLOW_LOOPBACK"), Some("1"));
        assert_eq!(env_value(&envs, "BIONODULO_CLOUDFLARED"), Some("C:\\cf.exe"));
        assert_eq!(env_value(&launch_env(&launch), "BIONODULO_CLOUDFLARED"), None);
    }

    #[test]
    fn each_launch_names_itself_to_its_backend() {
        for via_wsl in [false, true] {
            let first = Launch::new(via_wsl, 8188, None).unwrap();
            let second = Launch::new(via_wsl, 8188, None).unwrap();
            for launch in [&first, &second] {
                assert_eq!(launch.launch_id.len(), 32, "{}", launch.launch_id);
                assert!(
                    launch.launch_id.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)),
                    "{}",
                    launch.launch_id
                );
                assert_eq!(
                    env_value(&launch_env(launch), "BIONODULO_LAUNCH_ID"),
                    Some(launch.launch_id.as_str())
                );
            }
            assert_ne!(first.launch_id, second.launch_id);
        }
        // Under WSL the environment travels as arguments of wsl.exe.
        let wsl = Launch::new(true, 8300, None).unwrap();
        let argv = wsl::backend_argv("/b", "/py", "/main.py", &[], &launch_env(&wsl));
        assert!(argv.contains(&format!("BIONODULO_LAUNCH_ID={}", wsl.launch_id)), "{argv:?}");
    }

    #[test]
    fn only_an_answer_that_names_this_launch_is_adopted() {
        use reqwest::StatusCode;
        let id = "0123456789abcdef0123456789abcdef";
        assert!(answers_as_this_launch(StatusCode::OK, Some(id), id));
        assert!(!answers_as_this_launch(StatusCode::OK, None, id));
        assert!(!answers_as_this_launch(StatusCode::OK, Some("fedcba9876543210fedcba9876543210"), id));
        assert!(!answers_as_this_launch(StatusCode::OK, Some(""), ""));
        assert!(!answers_as_this_launch(StatusCode::SERVICE_UNAVAILABLE, Some(id), id));
    }

    /// A local server on a free port that answers every request with 200 and
    /// the given extra header lines; its base URL.
    fn answering(extra_headers: &'static str) -> String {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let base = format!("http://{}", listener.local_addr().unwrap());
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut request = Vec::new();
                let mut chunk = [0u8; 1024];
                while !request.windows(4).any(|w| w == b"\r\n\r\n") {
                    match stream.read(&mut chunk) {
                        Ok(0) | Err(_) => break,
                        Ok(n) => request.extend_from_slice(&chunk[..n]),
                    }
                }
                let _ = stream.write_all(
                    format!(
                        "HTTP/1.1 200 OK\r\nContent-Length: 0\r\n{extra_headers}Connection: close\r\n\r\n"
                    )
                    .as_bytes(),
                );
            }
        });
        base
    }

    const THIS_LAUNCH: &str = "a1b2c3d4e5f60718293a4b5c6d7e8f90";

    #[tokio::test]
    async fn a_squatter_on_the_port_is_not_adopted() {
        let base = answering("");
        let sup = Supervisor::default();
        let waited = sup.wait_for_ready(vec![base], Duration::from_millis(1500), THIS_LAUNCH).await;
        let error = waited.unwrap_err();
        assert!(error.contains("did not become ready within"), "{error}");
        assert!(error.contains("Something else answered on this address"), "{error}");
        assert!(!error.contains(THIS_LAUNCH), "{error}");
        let shown = crate::failure::classify_failure(&error, &[]);
        assert_eq!(shown.kind, crate::failure::FailureKind::Timeout);
    }

    #[tokio::test]
    async fn the_backend_of_this_launch_is_adopted() {
        let base = answering("X-BioNodulo-Launch: a1b2c3d4e5f60718293a4b5c6d7e8f90\r\n");
        let sup = Supervisor::default();
        let waited = sup.wait_for_ready(vec![base.clone()], Duration::from_secs(5), THIS_LAUNCH).await;
        assert_eq!(waited, Ok(base));

        let other = answering("X-BioNodulo-Launch: fedcba9876543210fedcba9876543210\r\n");
        let waited = sup.wait_for_ready(vec![other], Duration::from_millis(1500), THIS_LAUNCH).await;
        assert!(waited.unwrap_err().contains("did not become ready within"));
    }

    #[test]
    fn lines_from_both_readers_leave_in_sequence_order() {
        let sup = Supervisor::default();
        let emitted = Arc::new(Mutex::new(Vec::new()));
        let readers: Vec<_> = ["stdout", "stderr"]
            .into_iter()
            .map(|name| {
                let handles = sup.handles();
                let emitted = emitted.clone();
                std::thread::spawn(move || {
                    for n in 0..500 {
                        handles.append_log_with(format!("{name} {n}"), |seq, _| {
                            emitted.lock().unwrap().push(seq);
                        });
                    }
                })
            })
            .collect();
        for reader in readers {
            reader.join().unwrap();
        }
        let emitted = emitted.lock().unwrap().clone();
        assert_eq!(emitted, (1..=1000).collect::<Vec<u64>>());
    }

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("bn-supervisor-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        dir
    }

    fn exits_with(code: i32) -> Command {
        let mut cmd = if cfg!(windows) { Command::new("cmd") } else { Command::new("sh") };
        if cfg!(windows) {
            cmd.args(["/C", &format!("exit {code}")]);
        } else {
            cmd.args(["-c", &format!("exit {code}")]);
        }
        cmd.stdout(Stdio::null()).stderr(Stdio::null());
        cmd
    }

    /// A process that runs until it is stopped (or for about 30 s).
    fn lingers() -> Command {
        let mut cmd = if cfg!(windows) {
            let mut c = Command::new("ping");
            c.args(["-n", "30", "127.0.0.1"]);
            c
        } else {
            let mut c = Command::new("sleep");
            c.arg("30");
            c
        };
        cmd.stdout(Stdio::null()).stderr(Stdio::null());
        cmd
    }

    /// A supervisor in the state a ready backend leaves it in.
    async fn running(child: Child, generation: u64, published: Option<PathBuf>) -> Supervisor {
        let sup = Supervisor::default();
        {
            let mut inner = sup.inner.lock().unwrap();
            inner.status = PythonStatus::Running;
            inner.generation = generation;
            inner.discovery = published;
        }
        *sup.child.lock().await = Some(child);
        sup
    }

    async fn watch_until_settled(sup: &Supervisor, generation: u64) -> Watch {
        let deadline = Instant::now() + Duration::from_secs(10);
        loop {
            match check_child(&sup.inner, &sup.child, generation).await {
                Watch::Running if Instant::now() < deadline => {
                    tokio::time::sleep(Duration::from_millis(50)).await;
                }
                other => return other,
            }
        }
    }

    #[tokio::test]
    async fn a_backend_that_exits_while_running_is_an_exited_failure_without_a_discovery_file() {
        let dir = scratch("crash");
        let published = discovery::write(&dir, &Discovery::new(8188, "test", 1)).unwrap();
        let sup = running(exits_with(3).spawn().unwrap(), 4, Some(published.clone())).await;

        let Watch::Crashed(status) = watch_until_settled(&sup, 4).await else {
            panic!("the exit was not noticed");
        };

        assert!(status.contains('3'), "{status}");
        assert_eq!(sup.status(), PythonStatus::Error);
        assert!(!published.exists(), "backend.json must go with the backend");
        assert!(sup.child.lock().await.is_none(), "the exited child is reaped");
        let shown = crate::failure::classify_failure(&crash_message(&status), &[]);
        assert_eq!(shown.kind, crate::failure::FailureKind::Exited);
        assert_eq!(check_child(&sup.inner, &sup.child, 4).await, Watch::Gone, "reported once");
    }

    #[tokio::test]
    async fn a_watcher_leaves_a_running_backend_and_a_later_start_alone() {
        let sup = running(lingers().spawn().unwrap(), 2, None).await;
        assert_eq!(check_child(&sup.inner, &sup.child, 2).await, Watch::Running);
        assert_eq!(check_child(&sup.inner, &sup.child, 1).await, Watch::Gone, "an older watcher");
        assert_eq!(sup.status(), PythonStatus::Running);
        sup.stop().await.unwrap();
        assert_eq!(check_child(&sup.inner, &sup.child, 2).await, Watch::Gone, "stopped on purpose");
    }

    #[tokio::test]
    async fn an_exit_during_a_deliberate_stop_is_not_a_crash() {
        let sup = running(exits_with(0).spawn().unwrap(), 1, None).await;
        sup.force_status(PythonStatus::Stopping);
        assert_eq!(watch_until_settled(&sup, 1).await, Watch::Gone);
        assert_eq!(sup.status(), PythonStatus::Stopping);
    }

    #[tokio::test]
    async fn stop_ends_the_backend_and_withdraws_the_discovery_file() {
        let dir = scratch("stop");
        let published = discovery::write(&dir, &Discovery::new(8188, "test", 1)).unwrap();
        let child = lingers().spawn().unwrap();
        #[cfg(windows)]
        let probe = child.raw_handle().unwrap();
        let sup = running(child, 1, Some(published.clone())).await;
        #[cfg(windows)]
        {
            let child = sup.child.lock().await;
            sup.adopt_into_job(child.as_ref().unwrap());
            let job = sup.job.lock().unwrap();
            assert!(job.as_ref().unwrap().contains(probe));
        }

        let started = Instant::now();
        sup.stop().await.unwrap();

        assert!(started.elapsed() < FORCE_KILL_GRACE, "ended at once, not after the grace period");
        assert_eq!(sup.status(), PythonStatus::Stopped);
        assert!(!published.exists());
        assert!(sup.child.lock().await.is_none());
        #[cfg(windows)]
        assert!(sup.job.lock().unwrap().is_none());
    }

    /// A tool runs in a session of its own, so ending the backend alone would
    /// leave it running with nobody to stop it.
    #[cfg(unix)]
    #[tokio::test]
    async fn a_backend_that_does_not_end_when_asked_takes_its_tools_along() {
        let mut backend = Command::new("sh");
        backend.args(["-c", "trap '' TERM; sleep 300 & echo $!; wait; sleep 300"]).stdout(Stdio::piped());
        let mut child = backend.spawn().unwrap();
        let mut said = String::new();
        BufReader::new(child.stdout.take().unwrap()).read_line(&mut said).await.unwrap();
        let tool = nix::unistd::Pid::from_raw(said.trim().parse().unwrap());
        assert!(nix::sys::signal::kill(tool, None).is_ok(), "the tool runs");
        let sup = running(child, 1, None).await;

        sup.stop().await.unwrap();

        // Ended, and taken off the list by the system, which is its parent now.
        for _ in 0..100 {
            if nix::sys::signal::kill(tool, None).is_err() {
                return;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        panic!("the tool outlived the backend that started it");
    }

    #[cfg(windows)]
    #[tokio::test]
    async fn closing_the_job_ends_the_process_in_it() {
        let mut child = lingers().spawn().unwrap();
        let job = job::Job::kill_on_close().unwrap();
        job.assign(child.raw_handle().unwrap()).unwrap();
        assert!(job.contains(child.raw_handle().unwrap()));

        drop(job);

        let ended = tokio::time::timeout(Duration::from_secs(5), child.wait()).await;
        assert!(ended.is_ok(), "the process outlived its job");
    }
}
