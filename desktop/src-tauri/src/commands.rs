use std::future::Future;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::time::Duration;

use serde::Serialize;
use serde_json::Value;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_opener::OpenerExt;

use crate::supervisor::{PythonStatus, StartupState, Supervisor};
use crate::{deeplink, failure, paths, port, provision, security, settings};

/// The DOM event raised in the editor while an update downloads; its detail
/// is `{downloaded, total, finished}` (bytes; `total` is null when unknown).
pub const UPDATE_PROGRESS_EVENT: &str = "bionodulo:update-progress";

/// The bundled page that sets local execution up, in its after-first-run mode.
const LOCAL_EXECUTION_PAGE: &str = "first-run.html#local-execution";

/// How long the editor gets to send what it has not saved when it is left for
/// a bundled page, before the backend that takes those requests is stopped.
const EDITOR_LEAVE_WAIT: Duration = Duration::from_millis(500);

const NOT_ON_THIS_PLATFORM: &str = "Local execution needs no setup on this platform.";

/// Windows opened by `open_in_window` so far; names each one.
static VIEW_WINDOWS: AtomicU64 = AtomicU64::new(0);

/// Set while an update is being asked about, downloaded or installed.
static UPDATING: AtomicBool = AtomicBool::new(false);
/// Set while the editor is being left for the local-execution page.
static OPENING_SETUP: AtomicBool = AtomicBool::new(false);

/// One run at a time of a command that asks a question and then acts: a page
/// that calls it again meanwhile is refused instead of stacking dialogs and
/// starting the work twice. Released when dropped.
struct OneAtATime(&'static AtomicBool);

impl OneAtATime {
    fn claim(flag: &'static AtomicBool) -> Result<Self, String> {
        if flag.swap(true, Ordering::SeqCst) {
            Err("This is already under way.".into())
        } else {
            Ok(OneAtATime(flag))
        }
    }
}

impl Drop for OneAtATime {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

/// Ask a question in a native dialog over the main window. The page that
/// caused the question does not draw it and cannot answer it; closing the
/// dialog is a no.
async fn confirm(app: &AppHandle, question: String, yes: &str, no: &str) -> bool {
    use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
    let (answer, answered) = tokio::sync::oneshot::channel();
    let mut dialog = app
        .dialog()
        .message(question)
        .title("BioNodulo")
        .kind(MessageDialogKind::Warning)
        .buttons(MessageDialogButtons::OkCancelCustom(yes.into(), no.into()));
    if let Some(window) = app.get_webview_window(crate::main_window::LABEL) {
        dialog = dialog.parent(&window);
    }
    dialog.show(move |yes| {
        let _ = answer.send(yes);
    });
    #[cfg(target_os = "macos")]
    let _ = app.run_on_main_thread(crate::macos_quit::let_the_session_end_over_dialogs);
    answered.await.unwrap_or(false)
}

/// Run `action` only after `answer` was yes. Every command that removes,
/// replaces or interrupts something goes through here with [`confirm`] as the
/// answer, so no page can reach the action by calling the command alone.
async fn only_if_confirmed<T>(
    answer: impl Future<Output = bool>,
    action: impl Future<Output = Result<T, String>>,
) -> Result<Option<T>, String> {
    if !answer.await {
        return Ok(None);
    }
    action.await.map(Some)
}

/// The backend's newest output and the sequence number of the last line, so a
/// page that opens late can show what it missed and then follow `python:log`.
#[tauri::command]
pub fn get_python_logs(sup: State<'_, Supervisor>) -> Value {
    let (seq, lines) = sup.logs();
    serde_json::json!({ "seq": seq, "lines": lines })
}

/// Where startup stands, including the classified failure once there is one.
#[tauri::command]
pub fn get_startup_state(sup: State<'_, Supervisor>) -> StartupState {
    sup.startup_state()
}

/// Stop whatever is left of the backend and start again from the loading page.
#[tauri::command]
pub async fn retry_start(app: AppHandle) -> Result<(), String> {
    crate::restart_through_loading(&app).await
}

/// Which environment "Repair environment" reinstalls.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RepairTarget {
    /// The virtualenv inside the private WSL2 distribution, where the backend
    /// runs when local execution is on.
    Distribution,
    /// The Windows (or native) venv, reinstalling its packages.
    NativeUpdate,
    /// The native venv is gone: build it from scratch.
    NativeSetup,
}

/// Repair the runtime the backend actually runs in. Under WSL that is the
/// distribution's venv, whatever state the native venv is in.
pub fn repair_target(wsl_mode: bool, native_venv_exists: bool) -> RepairTarget {
    match (wsl_mode, native_venv_exists) {
        (true, _) => RepairTarget::Distribution,
        (false, true) => RepairTarget::NativeUpdate,
        (false, false) => RepairTarget::NativeSetup,
    }
}

/// Reinstall the backend's packages, then start again. Offered when the
/// backend stopped because a module was missing.
#[tauri::command]
pub async fn repair_environment(app: AppHandle) -> Result<(), String> {
    let sup = app.state::<Supervisor>();
    if sup.status() == PythonStatus::Starting {
        return Err("BioNodulo is already starting.".into());
    }
    let target =
        repair_target(crate::wsl_mode_enabled(&app), paths::venv_python(&paths::venv_path(&app)).exists());
    // The packages cannot be replaced while the interpreter has them open.
    sup.stop().await?;
    sup.clear_failure(&app);
    let label = match target {
        RepairTarget::Distribution => "Repairing the Linux environment…",
        RepairTarget::NativeUpdate | RepairTarget::NativeSetup => "Repairing the Python environment…",
    };
    sup.progress(&app, "check_env", label, false);
    crate::show_local_page(&app, "loading.html");
    tauri::async_runtime::spawn(async move {
        let repaired = match target {
            RepairTarget::Distribution => repair_distribution(&app).await,
            RepairTarget::NativeUpdate => provision::update_dependencies(&app).await,
            RepairTarget::NativeSetup => provision::setup(&app).await,
        };
        match repaired {
            Ok(()) => crate::start_backend_and_load(&app).await,
            Err(e) => crate::show_startup_failure(&app, &repair_failure_text(target, &e)),
        }
    });
    Ok(())
}

/// What the error page is given when a repair failed. "could not be repaired"
/// is what sends the user to setup (see `failure::classify_failure`), which
/// sets the distribution up again when it is missing; the text names the
/// environment that was being repaired.
fn repair_failure_text(target: RepairTarget, error: &str) -> String {
    let environment = match target {
        RepairTarget::Distribution => "Linux",
        RepairTarget::NativeUpdate | RepairTarget::NativeSetup => "Python",
    };
    format!("The {environment} environment could not be repaired: {error}")
}

/// Reinstall the engine into the distribution's venv, the same install that
/// local-execution setup runs.
async fn repair_distribution(app: &AppHandle) -> Result<(), String> {
    let readiness = crate::local_execution_readiness(app, true).await.state;
    repairable(&readiness)?;
    install_engine(app).await
}

/// Whether the engine can be installed into the distribution again, or what
/// stands in the way. A WSL that did not answer says nothing about the
/// environment, so the error page has to recognise it behind
/// [`repair_failure_text`].
fn repairable(readiness: &crate::wsl::WslReadiness) -> Result<(), String> {
    use crate::wsl::WslReadiness::{NotAnswering, Ready};
    match readiness {
        Ready => Ok(()),
        NotAnswering => Err(failure::local_execution_failure(readiness)),
        _ => Err(readiness.message()),
    }
}

/// Install the engine into the distribution and record which dependency set
/// it now holds, with the progress shown on the page.
async fn install_engine(app: &AppHandle) -> Result<(), String> {
    let backend = paths::backend_path(app);
    let stamp = provision::deps_stamp(&backend)?;
    crate::wsl::runtime::install_backend(&backend, &stamp, &mut |event| provision::report_wsl(app, event))
        .await
}

/// Everything a bug report about a failed start needs, with credentials
/// masked and the user's home directory replaced by `~` so it can be pasted
/// publicly.
#[tauri::command]
pub fn get_diagnostics(app: AppHandle, sup: State<'_, Supervisor>) -> String {
    let mut environment = provision::diagnostics(&app);
    environment.push_str(&format!("\n  logs:    {}", paths::logs_path(&app).display()));
    let home = app.path().home_dir().ok().map(|h| h.to_string_lossy().into_owned());
    diagnostics_text(&environment, sup.startup_state(), &sup.log_tail(200), home.as_deref())
}

/// The text of [`get_diagnostics`]. Masking and redaction run over the whole
/// text, after the startup state is serialised, so they also reach the paths
/// and lines quoted inside its JSON strings.
fn diagnostics_text(
    environment: &str,
    mut state: StartupState,
    tail: &[String],
    home: Option<&str>,
) -> String {
    state.recent_log.clear();
    let mut out = environment.to_string();
    out.push_str("\n\nStartup state:\n");
    out.push_str(&serde_json::to_string_pretty(&state).unwrap_or_default());
    out.push_str("\n\nLast backend output:\n");
    out.push_str(&tail.join("\n"));
    let out = crate::log_mask::mask_secrets(&out).into_owned();
    match home {
        Some(home) => failure::redact_home(&out, home),
        None => out,
    }
}

#[tauri::command]
pub async fn run_setup(app: AppHandle) -> Result<Value, String> {
    provision::setup(&app).await?;
    Ok(serde_json::json!({ "success": true }))
}

#[tauri::command]
pub async fn complete_setup(app: AppHandle) -> Result<Value, String> {
    settings::set_internal(&app, "firstRun", Value::Bool(false));
    // Show the loading screen at once: the backend start takes a while and the
    // wizard page would otherwise sit unchanged, as if Launch did nothing.
    crate::restart_through_loading(&app).await?;
    Ok(serde_json::json!({ "success": true }))
}

/// Open a web or mail address, or one of this app's own links, with the
/// program the operating system uses for it.
#[tauri::command]
pub fn open_external(app: AppHandle, url: String) -> bool {
    match security::external_url(&url) {
        Some(target) => {
            let _ = app.opener().open_url(target.as_str(), None::<&str>);
            true
        }
        None => {
            log::warn!("[ipc] refused open_external for {url}");
            false
        }
    }
}

fn next_view_window_label() -> String {
    format!("view-{}", VIEW_WINDOWS.fetch_add(1, Ordering::Relaxed) + 1)
}

/// Show one of the backend's pages (an image, a report) in a window of its
/// own. Such a window may call no command at all: what it shows can be a
/// report written by a tool.
///
/// Async on purpose: building a window inside a synchronous command deadlocks
/// on Windows.
#[tauri::command]
pub async fn open_in_window(app: AppHandle, url: String, title: String) -> Result<(), String> {
    use tauri::webview::NewWindowResponse;
    use tauri::WebviewWindowBuilder;
    let Some(page) = security::backend_page(&url, crate::backend_origin_opt().as_deref()) else {
        log::warn!("[ipc] refused open_in_window for {url}");
        return Err("Only a page of BioNodulo itself can be shown in a window.".into());
    };
    let browser = app.clone();
    WebviewWindowBuilder::new(&app, next_view_window_label(), tauri::WebviewUrl::External(page))
        .title(&title)
        .inner_size(1200.0, 800.0)
        .on_navigation(|u| {
            crate::security::is_allowed_navigation(u.as_str(), crate::backend_origin_opt().as_deref())
        })
        .on_new_window(move |url, _features| {
            crate::open_in_browser(&browser, &url);
            NewWindowResponse::Deny
        })
        .build()
        .map(|_| ())
        .map_err(|e| format!("The window could not be opened: {e}"))
}

/// Show a file or folder of the workspace in the system file manager, selected
/// in its folder. Nothing is opened or started, whatever the path names, and a
/// path outside the workspace the backend reports is refused.
#[tauri::command]
pub async fn reveal_path(app: AppHandle, path: String) -> Result<(), String> {
    let sup = app.state::<Supervisor>();
    if sup.status() != PythonStatus::Running {
        return Err("BioNodulo's backend is not running.".into());
    }
    let via_wsl = crate::wsl_mode_enabled(&app);
    let root = as_the_shell_sees_it(&backend_workspace_root(&sup.server_url()).await?, via_wsl)?;
    let path = as_the_shell_sees_it(&path, via_wsl)?;
    // Resolving links reads the disk, under WSL across the VM boundary.
    let target = tauri::async_runtime::spawn_blocking(move || security::resolve_inside(&path, &root))
        .await
        .map_err(|e| e.to_string())??;
    app.opener()
        .reveal_item_in_dir(security::without_verbatim_prefix(target))
        .map_err(|e| format!("The file manager could not be opened: {e}"))
}

/// Ask the backend where its workspace is: a config file can move it away
/// from the folder the shell started it with.
async fn backend_workspace_root(server_url: &str) -> Result<String, String> {
    let unreachable = |e: reqwest::Error| format!("The backend did not say where its workspace is: {e}");
    let client = reqwest::Client::builder().timeout(Duration::from_secs(5)).build().map_err(unreachable)?;
    let body = client
        .get(format!("{server_url}/api/workspace/root"))
        .send()
        .await
        .and_then(reqwest::Response::error_for_status)
        .map_err(unreachable)?
        .bytes()
        .await
        .map_err(unreachable)?;
    workspace_root_in(&body).ok_or_else(|| "The backend did not say where its workspace is.".to_string())
}

/// The `root` of the backend's `GET /api/workspace/root` answer.
fn workspace_root_in(body: &[u8]) -> Option<String> {
    let answer: Value = serde_json::from_slice(body).ok()?;
    let root = answer.get("root")?.as_str()?;
    (!root.is_empty()).then(|| root.to_string())
}

/// A location the backend named, as a path this process can open. Under WSL
/// the backend names places inside the distribution, which Windows reaches
/// through the distribution's share; a Windows path is not one of those.
fn as_the_shell_sees_it(location: &str, via_wsl: bool) -> Result<PathBuf, String> {
    if !via_wsl {
        return Ok(PathBuf::from(location));
    }
    if !location.starts_with('/') || location.contains('\\') {
        return Err("That location is outside the workspace.".into());
    }
    Ok(PathBuf::from(crate::wsl::windows_share_path(location)))
}

#[tauri::command]
pub fn show_logs(app: AppHandle) -> String {
    let logs = paths::logs_path(&app);
    // Before the first backend start nothing has created the folder yet.
    let _ = std::fs::create_dir_all(&logs);
    match app.opener().open_path(logs.to_string_lossy(), None::<&str>) {
        Ok(()) => String::new(),
        Err(e) => e.to_string(),
    }
}

/// Report whether local workflow execution can run on this machine.
///
/// Only Windows needs the WSL2 path: bioconda publishes no win-64 packages, so
/// nothing can be installed natively there. Every other platform already is
/// the target platform and is always ready.
///
/// While local execution is off, only the list of distributions is read, which
/// leaves WSL as it is: this is asked when a settings page opens and before a
/// run, and a look inside the distribution would start its virtual machine.
/// `ready` then means that the distribution is registered as WSL 2; turning
/// local execution on installs what is missing in it.
#[tauri::command]
pub async fn get_local_execution_status(app: AppHandle) -> Value {
    let enabled = matches!(settings::get(&app, "localExecution"), Value::Bool(true));

    if !cfg!(windows) {
        return serde_json::json!({
            "supported": true,
            "requiresWsl": false,
            "enabled": enabled,
            "state": "ready",
            "message": "Local execution runs natively on this platform.",
            "userFixable": true,
            "registered": false,
        });
    }

    let readiness = crate::local_execution_readiness(&app, enabled).await.state;
    serde_json::json!({
        "supported": true,
        "requiresWsl": true,
        "enabled": enabled,
        "state": readiness.state_key(),
        "message": readiness.message(),
        "userFixable": readiness.user_fixable(),
        "registered": readiness.registered(),
    })
}

/// Provision the private WSL2 distribution and install the engine into it.
///
/// A distribution that is already there is kept, with its workspace and
/// results: only what is missing in it is done, and the engine is installed
/// again. That is what "Run setup again" needs after a failed start, what
/// finishes a setup that stopped half-way, and what brings local execution
/// back after the settings were reset.
#[tauri::command]
pub async fn setup_local_execution(app: AppHandle) -> Result<(), String> {
    if !cfg!(windows) {
        return Err("Local execution needs no setup on this platform.".into());
    }
    // Nothing may be running from the environment that is installed again.
    // The pages that call this are shown with the backend stopped already.
    app.state::<Supervisor>().stop().await?;

    let readiness = crate::local_execution_readiness(&app, true).await.state;
    if needs_provisioning(&readiness)? {
        let data = paths::data_root(&app);
        crate::wsl::runtime::provision(&data, &mut |event| provision::report_wsl(&app, event)).await?;
    }
    install_engine(&app).await?;

    // Only recorded once both steps succeeded: a half-provisioned distribution
    // that the app believes is ready fails every run instead of offering setup.
    settings::set_internal(&app, "localExecution", Value::Bool(true));
    Ok(())
}

/// Whether setup has to work on the distribution itself before the engine is
/// installed, or the reason setup cannot go on from here. A distribution that
/// is ready gets the engine installed again and nothing else; provisioning
/// itself never imports over one that is registered.
pub fn needs_provisioning(readiness: &crate::wsl::WslReadiness) -> Result<bool, String> {
    use crate::wsl::WslReadiness::{
        DistroMissing, EngineMissing, NotAnswering, NotInstalled, Ready, RebootRequired, Version1Only,
    };
    match readiness {
        Ready => Ok(false),
        DistroMissing | EngineMissing => Ok(true),
        // Nothing the app can do without the user: enabling WSL, waiting for
        // it, restarting Windows, or converting the distribution.
        NotInstalled | NotAnswering | RebootRequired | Version1Only => Err(readiness.message()),
    }
}

const RESET_QUESTION: &str = "Remove the Linux environment for local execution?\n\n\
    This deletes the BioNodulo WSL distribution together with the local workspace and every \
    result of a workflow that ran on this computer. It cannot be undone. Workflows run on the \
    cloud until local execution is set up again.";

/// Remove the private distribution so setup can start from scratch. Asks in a
/// native dialog first; answers whether the distribution was removed.
#[tauri::command]
pub async fn reset_local_execution(app: AppHandle) -> Result<bool, String> {
    if !cfg!(windows) {
        return Err(NOT_ON_THIS_PLATFORM.into());
    }
    let removed =
        only_if_confirmed(confirm(&app, RESET_QUESTION.into(), "Remove", "Keep"), remove_distribution(&app))
            .await?;
    Ok(removed.is_some())
}

async fn remove_distribution(app: &AppHandle) -> Result<(), String> {
    // A backend still running inside the distribution would be cut off and
    // reported as a crash.
    app.state::<Supervisor>().stop().await?;
    settings::set_internal(app, "localExecution", Value::Bool(false));
    crate::wsl::runtime::unregister().await
}

const OPEN_SETUP_QUESTION: &str = "Open local execution setup?\n\n\
    The editor closes while setup is open and BioNodulo's engine stops, so workflows that are \
    running on this computer are stopped. Workflows on the cloud keep running. \"Back to the \
    app\" starts the engine and opens the editor again.";

/// Leave the editor for the bundled local-execution page, where setup and
/// removal live. Asks in a native dialog first; answers whether it opened.
#[tauri::command]
pub async fn open_local_execution_setup(app: AppHandle) -> Result<bool, String> {
    if !cfg!(windows) {
        return Err(NOT_ON_THIS_PLATFORM.into());
    }
    let _one = OneAtATime::claim(&OPENING_SETUP)?;
    let opened = only_if_confirmed(
        confirm(&app, OPEN_SETUP_QUESTION.into(), "Open setup", "Cancel"),
        leave_editor_for_setup(&app),
    )
    .await?;
    Ok(opened.is_some())
}

/// Setup reinstalls the engine the backend runs on, and removal deletes the
/// distribution it runs in, so the backend does not run while that page shows.
async fn leave_editor_for_setup(app: &AppHandle) -> Result<(), String> {
    crate::show_local_page(app, LOCAL_EXECUTION_PAGE);
    tokio::time::sleep(EDITOR_LEAVE_WAIT).await;
    app.state::<Supervisor>().stop().await
}

/// What the editor needs to know about the shell it runs in.
#[derive(Serialize, Debug, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct DesktopInfo {
    version: String,
    backend_url: String,
    /// `windows`, `macos` or `linux`.
    platform: &'static str,
    /// Whether workflows can run on this computer as far as the settings say:
    /// always true outside Windows, and on Windows once local execution is
    /// set up.
    local_execution: bool,
    /// The port the backend listens on and the editor's home port; they differ
    /// while the editor runs on a temporary address.
    address: Option<port::BackendAddress>,
}

#[tauri::command]
pub fn get_desktop_info(app: AppHandle, sup: State<'_, Supervisor>) -> DesktopInfo {
    DesktopInfo {
        version: app.package_info().version.to_string(),
        backend_url: sup.server_url(),
        platform: std::env::consts::OS,
        local_execution: !cfg!(windows) || crate::wsl_mode_enabled(&app),
        address: sup.startup_state().address,
    }
}

/// The `bionodulo://` link waiting for the editor, if any; each link is
/// handed out once.
#[tauri::command]
pub fn take_pending_deep_link() -> Option<String> {
    deeplink::take_pending()
}

/// Whether a newer release is published, without downloading it. The editor
/// asks once it has loaded.
///
/// Returns `available: false` rather than an error when the check itself fails:
/// a user who is offline, or behind a proxy that blocks GitHub, should not be
/// shown an error they can do nothing about on every launch.
#[tauri::command]
pub async fn check_for_update(app: AppHandle) -> Value {
    #[cfg(desktop)]
    {
        use tauri_plugin_updater::UpdaterExt;
        match app.updater() {
            Ok(updater) => match updater.check().await {
                Ok(Some(update)) => {
                    return serde_json::json!({
                        "available": true,
                        "version": update.version,
                        "notes": update.body,
                        "currentVersion": app.package_info().version.to_string(),
                    });
                }
                Ok(None) => {}
                Err(error) => {
                    log::info!("[update] check failed: {error}");
                }
            },
            Err(error) => log::info!("[update] updater unavailable: {error}"),
        }
    }
    serde_json::json!({
        "available": false,
        "currentVersion": app.package_info().version.to_string(),
    })
}

/// What happens to running workflows, in the words of every question whose
/// answer stops the backend.
const LOCAL_RUNS_STOP: &str = "Workflows that are running on this computer are stopped; workflows on \
    the cloud keep running.";

/// The workflows this computer has not finished.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct LocalRuns {
    running: usize,
    waiting: usize,
}

/// The question before the app closes, when closing would stop something.
fn close_question(runs: LocalRuns) -> Option<String> {
    let count = |n: usize, one: &str, more: &str| {
        if n == 1 {
            format!("1 workflow {one}")
        } else {
            format!("{n} workflows {more}")
        }
    };
    let now = match runs {
        LocalRuns { running: 0, waiting: 0 } => return None,
        LocalRuns { running, waiting: 0 } => count(running, "is running", "are running"),
        LocalRuns { running: 0, waiting } => count(waiting, "is waiting", "are waiting"),
        LocalRuns { running, waiting } => {
            format!("{} and {waiting} more waiting", count(running, "is running", "are running"))
        }
    };
    Some(format!(
        "Close BioNodulo?\n\n{now} on this computer. {LOCAL_RUNS_STOP}\n\n\
         What a running step has done so far is lost. Finished steps are kept: after the next start \
         the run is listed as \"{STOPPED_LABEL}\", and Retry uses them again."
    ))
}

const UNSAVED_FILE_QUESTION: &str = "Discard the changes to the open file?\n\n\
    You changed a file in BioNodulo and did not save it. When the app closes, these changes are lost.";

/// Whether changes of a file in the editor may be lost: at once when there are
/// none, otherwise as the person answers. Asked before the editor saves the
/// rest by itself.
pub(crate) async fn may_drop_unsaved_file(app: &AppHandle) -> bool {
    if !crate::main_window::has_unsaved_file(app).await {
        return true;
    }
    show_for_a_question(app);
    confirm(app, UNSAVED_FILE_QUESTION.into(), "Discard changes", "Keep editing").await
}

/// Quit reaches a minimized window too, and the question is on it.
fn show_for_a_question(app: &AppHandle) {
    if let Some(window) = app.get_webview_window(crate::main_window::LABEL) {
        let _ = window.unminimize();
        let _ = window.set_focus();
    }
}

/// How the editor's list of runs names one that a closed app has cut off.
const STOPPED_LABEL: &str = "Stopped by restart";

/// How long the backend gets to say what is running. One that does not answer
/// must not keep the window open.
const RUNS_ANSWER_WAIT: Duration = Duration::from_secs(3);

/// Whether the app may stop what runs on this computer: at once when nothing
/// does, otherwise as the person answers. Runs on the cloud are not counted:
/// they are not in the backend's queue, and go on.
pub(crate) async fn may_stop_local_runs(app: &AppHandle) -> bool {
    let sup = app.state::<Supervisor>();
    if sup.status() != PythonStatus::Running {
        return true;
    }
    let runs = local_runs(&sup.server_url()).await.unwrap_or_else(|| {
        log::warn!("[leaving] the backend did not say what is running; closing without a question");
        LocalRuns::default()
    });
    let Some(question) = close_question(runs) else {
        return true;
    };
    show_for_a_question(app);
    confirm(app, question, "Stop and close", "Keep open").await
}

async fn local_runs(server_url: &str) -> Option<LocalRuns> {
    let client = reqwest::Client::builder().timeout(RUNS_ANSWER_WAIT).build().ok()?;
    let answer = client.get(format!("{server_url}/api/queue")).send().await.ok()?;
    runs_in(&answer.error_for_status().ok()?.bytes().await.ok()?)
}

/// The runs in the backend's `GET /api/queue` answer.
fn runs_in(body: &[u8]) -> Option<LocalRuns> {
    let answer: Value = serde_json::from_slice(body).ok()?;
    let count = |key: &str| answer.get(key)?.as_array().map(Vec::len);
    Some(LocalRuns { running: count("running")?, waiting: count("pending")? })
}

/// The question before an update. The Windows installer is per-machine, so
/// Windows asks for administrator rights as the app closes, and the updater
/// ends the app whether they are given or not: the person has to know before.
fn update_question(new_version: &str, current_version: &str, asks_for_administrator: bool) -> String {
    let mut question = format!(
        "Install BioNodulo {new_version}?\n\n\
         BioNodulo {current_version} closes and starts again as the new version. {LOCAL_RUNS_STOP}"
    );
    if asks_for_administrator {
        question.push_str(&format!(
            "\n\nWindows then asks for administrator rights. Without them nothing is installed \
             and BioNodulo stays closed in version {current_version}; start it again from the \
             Start menu."
        ));
    }
    question
}

/// Which steps of a download the editor is told about: every whole percent
/// when the size is known, every mebibyte otherwise. The updater reports
/// every network chunk, far more often than a progress bar can show.
#[derive(Default)]
struct DownloadMeter {
    downloaded: u64,
    reported_step: Option<u64>,
}

impl DownloadMeter {
    const UNSIZED_STEP_BYTES: u64 = 1024 * 1024;

    /// Count a chunk; the event detail when this one is worth telling.
    fn add(&mut self, chunk: usize, total: Option<u64>) -> Option<Value> {
        self.downloaded = self.downloaded.saturating_add(chunk as u64);
        let step = match total {
            Some(total) if total > 0 => self.downloaded.saturating_mul(100) / total,
            _ => self.downloaded / Self::UNSIZED_STEP_BYTES,
        };
        if self.reported_step == Some(step) {
            return None;
        }
        self.reported_step = Some(step);
        Some(serde_json::json!({ "downloaded": self.downloaded, "total": total, "finished": false }))
    }
}

/// Install the published update and restart into it, after the person agreed
/// in a native dialog that names the version. Answers `false` when they did
/// not; an answer of `true` is never seen, the app has restarted by then.
///
/// Signature verification is the plugin's job and is not optional: the feed is
/// signed with the minisign key baked into tauri.conf.json, so a tampered or
/// substituted artifact fails here rather than being installed.
#[tauri::command]
pub async fn request_update_install(app: AppHandle) -> Result<bool, String> {
    #[cfg(desktop)]
    {
        use tauri_plugin_updater::UpdaterExt;
        let _one = OneAtATime::claim(&UPDATING)?;
        let update = app
            .updater()
            .map_err(|e| e.to_string())?
            .check()
            .await
            .map_err(|e| e.to_string())?
            .ok_or_else(|| "No update is available.".to_string())?;
        let question =
            update_question(&update.version, &app.package_info().version.to_string(), cfg!(windows));
        let installed = only_if_confirmed(
            confirm(&app, question, "Install and restart", "Not now"),
            install_update(&app, &update),
        )
        .await?;
        Ok(installed.is_some())
    }
    #[cfg(not(desktop))]
    {
        let _ = &app;
        Err("Updates are only available in the desktop app.".into())
    }
}

/// Download with the editor still usable, then stop the backend, install and
/// restart. A failed download changes nothing.
#[cfg(desktop)]
async fn install_update(app: &AppHandle, update: &tauri_plugin_updater::Update) -> Result<(), String> {
    let mut meter = DownloadMeter::default();
    let progress_app = app.clone();
    let package = update
        .download(
            move |chunk, total| {
                if let Some(detail) = meter.add(chunk, total) {
                    crate::notify_editor(&progress_app, UPDATE_PROGRESS_EVENT, detail);
                }
            },
            || {},
        )
        .await
        .map_err(|e| format!("Could not download the update: {e}"))?;
    let size = package.len();
    crate::notify_editor(
        app,
        UPDATE_PROGRESS_EVENT,
        serde_json::json!({ "downloaded": size, "total": size, "finished": true }),
    );

    // The download takes minutes, in which the person can have begun to edit a file.
    if !may_drop_unsaved_file(app).await {
        return Err("The update was not installed, because a file you edit is not saved. Save it and install the update again.".into());
    }
    // The installer replaces files the backend has open. On Windows the
    // updater also ends this process itself as soon as the installer runs,
    // without the exit handler that stops the backend, and without the page
    // ever going away: so the editor first gets the same bounded save as
    // closing the window (at most EVAL_WAIT plus FLUSH_SEND_WAIT, about
    // 1.3 s) while its backend still runs, and then the backend stops.
    save_then_stop(crate::main_window::let_editor_save(app), app.state::<Supervisor>().stop()).await?;
    if let Err(error) = update.install(package) {
        let failure = format!("Could not install the update: {error}");
        log::error!("[update] {failure}");
        // The editor lost its backend above and cannot show this itself.
        tell(app, &format!("{failure}\n\nBioNodulo starts again in the version it had."));
        crate::restart_through_loading(app).await?;
        return Err(failure);
    }
    app.restart()
}

/// Let the page save, then stop what it saves to: in that order, always.
async fn save_then_stop(
    save: impl std::future::Future<Output = ()>,
    stop: impl std::future::Future<Output = Result<(), String>>,
) -> Result<(), String> {
    save.await;
    stop.await
}

/// Say something in a native message box over the main window.
#[cfg(desktop)]
fn tell(app: &AppHandle, message: &str) {
    use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
    let mut dialog = app.dialog().message(message).title("BioNodulo").kind(MessageDialogKind::Error);
    if let Some(window) = app.get_webview_window(crate::main_window::LABEL) {
        dialog = dialog.parent(&window);
    }
    dialog.show(|_| {});
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wsl::WslReadiness;

    #[test]
    fn repair_acts_on_the_runtime_in_use() {
        assert_eq!(repair_target(true, true), RepairTarget::Distribution);
        assert_eq!(repair_target(true, false), RepairTarget::Distribution);
        assert_eq!(repair_target(false, true), RepairTarget::NativeUpdate);
        assert_eq!(repair_target(false, false), RepairTarget::NativeSetup);
    }

    #[test]
    fn a_failed_repair_names_its_environment_and_still_leads_to_setup() {
        for (target, environment) in [
            (RepairTarget::Distribution, "Linux"),
            (RepairTarget::NativeUpdate, "Python"),
            (RepairTarget::NativeSetup, "Python"),
        ] {
            let text = repair_failure_text(target, "pip exited 1");
            assert_eq!(text, format!("The {environment} environment could not be repaired: pip exited 1"));
            let shown = failure::classify_failure(&text, &[]);
            assert_eq!(shown.kind, failure::FailureKind::SetupFailed, "{text}");
            assert_eq!(shown.action, Some(failure::FailureAction::RunSetup), "{text}");
            assert!(shown.headline.contains(environment), "{}", shown.headline);
        }
    }

    #[tokio::test]
    async fn nothing_happens_without_a_yes() {
        use std::sync::atomic::AtomicBool;
        let ran = AtomicBool::new(false);
        let action = async {
            ran.store(true, Ordering::SeqCst);
            Ok::<_, String>("removed")
        };
        assert_eq!(only_if_confirmed(async { false }, action).await, Ok(None));
        assert!(!ran.load(Ordering::SeqCst), "the action ran although the answer was no");
    }

    #[tokio::test]
    async fn a_yes_runs_the_action_and_hands_back_its_result() {
        assert_eq!(
            only_if_confirmed(async { true }, async { Ok::<_, String>("removed") }).await,
            Ok(Some("removed"))
        );
        assert_eq!(
            only_if_confirmed(async { true }, async { Err::<(), _>("wsl said no".to_string()) }).await,
            Err("wsl said no".to_string())
        );
    }

    #[test]
    fn a_command_that_asks_and_acts_runs_once_at_a_time() {
        static FLAG: AtomicBool = AtomicBool::new(false);
        let first = OneAtATime::claim(&FLAG).unwrap();
        assert!(OneAtATime::claim(&FLAG).is_err(), "a second run started beside the first");
        drop(first);
        assert!(OneAtATime::claim(&FLAG).is_ok(), "the first run did not release its turn");
    }

    #[test]
    fn the_questions_say_what_is_about_to_be_lost() {
        let update = update_question("0.2.0", "0.1.1-alpha.10", false);
        assert!(update.starts_with("Install BioNodulo 0.2.0?"), "{update}");
        assert!(update.contains("BioNodulo 0.1.1-alpha.10 closes"), "{update}");
        assert!(update.contains("running on this computer are stopped"), "{update}");

        assert!(RESET_QUESTION.contains("deletes the BioNodulo WSL distribution"));
        assert!(RESET_QUESTION.contains("every result of a workflow that ran on this computer"));
        assert!(RESET_QUESTION.contains("cannot be undone"));

        assert!(OPEN_SETUP_QUESTION.contains("running on this computer are stopped"));
    }

    #[test]
    fn closing_asks_only_when_something_runs_here_and_in_the_words_of_an_update() {
        assert_eq!(close_question(LocalRuns { running: 0, waiting: 0 }), None);
        for (running, waiting, now) in [
            (1, 0, "1 workflow is running on this computer."),
            (2, 0, "2 workflows are running on this computer."),
            (0, 1, "1 workflow is waiting on this computer."),
            (1, 3, "1 workflow is running and 3 more waiting on this computer."),
            (2, 1, "2 workflows are running and 1 more waiting on this computer."),
        ] {
            let question = close_question(LocalRuns { running, waiting }).unwrap();
            assert!(question.starts_with("Close BioNodulo?"), "{question}");
            assert!(question.contains(now), "{question}");
            assert!(question.contains(LOCAL_RUNS_STOP), "{question}");
            // What is lost, and what is kept and how to get at it.
            assert!(question.contains("running step has done so far is lost"), "{question}");
            assert!(question.contains("Finished steps are kept"), "{question}");
        }
        assert!(update_question("0.2.0", "0.1.1", false).contains(LOCAL_RUNS_STOP));
        assert!(LOCAL_RUNS_STOP.contains("workflows on the cloud keep running"));
    }

    /// The question sends the person to an entry of the list of runs, so it
    /// has to call it what the editor calls it.
    #[test]
    fn the_question_names_a_cut_off_run_as_the_editor_does() {
        let texts = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../web/src/i18n/locales/en.ts");
        let texts = std::fs::read_to_string(&texts).unwrap();
        assert!(texts.contains(&format!("interrupted: '{STOPPED_LABEL}'")), "the editor has another name");
    }

    #[test]
    fn the_runs_are_counted_from_the_backends_queue() {
        let queue = br#"{"pending": [{"run_id": "b"}, {"run_id": "c"}], "running": [{"run_id": "a"}], "max_concurrent": 1}"#;
        assert_eq!(runs_in(queue), Some(LocalRuns { running: 1, waiting: 2 }));
        assert_eq!(runs_in(br#"{"pending": [], "running": []}"#), Some(LocalRuns::default()));
        for body in [&br#"{"detail": "Not Found"}"#[..], br#"{"running": 1, "pending": 0}"#, b"<html>", b""] {
            assert_eq!(runs_in(body), None, "{}", String::from_utf8_lossy(body));
        }
    }

    #[tokio::test]
    async fn a_backend_that_does_not_answer_does_not_hold_the_window() {
        let silent = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let started = std::time::Instant::now();
        assert_eq!(local_runs(&format!("http://{}", silent.local_addr().unwrap())).await, None);
        assert!(started.elapsed() < RUNS_ANSWER_WAIT * 2);
    }

    #[test]
    fn the_update_question_names_the_administrator_prompt_on_windows() {
        let update = update_question("0.2.0", "0.1.1-alpha.10", true);
        assert!(update.starts_with("Install BioNodulo 0.2.0?"), "{update}");
        assert!(update.contains("BioNodulo 0.1.1-alpha.10 closes"), "{update}");
        assert!(update.contains("running on this computer are stopped"), "{update}");
        assert!(update.contains("administrator"), "{update}");
        assert!(
            update.contains(
                "Without them nothing is installed and BioNodulo stays closed in version 0.1.1-alpha.10"
            ),
            "{update}"
        );
        assert!(update.contains("start it again"), "{update}");

        let elsewhere = update_question("0.2.0", "0.1.1-alpha.10", false);
        assert!(!elsewhere.contains("administrator"), "{elsewhere}");
    }

    #[tokio::test]
    async fn an_update_lets_the_editor_save_before_the_backend_stops() {
        let order = std::sync::Mutex::new(Vec::new());
        let save = async { order.lock().unwrap().push("save") };
        let stop = async {
            order.lock().unwrap().push("stop");
            Ok(())
        };
        assert_eq!(save_then_stop(save, stop).await, Ok(()));
        assert_eq!(*order.lock().unwrap(), ["save", "stop"]);

        let failed =
            save_then_stop(async {}, async { Err::<(), _>("the backend would not stop".to_string()) });
        assert_eq!(failed.await, Err("the backend would not stop".to_string()));
    }

    #[test]
    fn install_update_saves_before_it_stops() {
        // A Windows checkout may end the lines of the source with CRLF.
        let source = include_str!("commands.rs").replace("\r\n", "\n");
        let start = source.find("async fn install_update(").expect("install_update is gone");
        let end = start + source[start..].find("\n}\n").expect("install_update has no end");
        let body = &source[start..end];
        assert_eq!(body.matches("let_editor_save").count(), 1, "{body}");
        assert_eq!(body.matches(".stop()").count(), 1, "{body}");
        assert!(body.find("let_editor_save") < body.find(".stop()"), "{body}");
        let direct_stop = ["Supervisor>()", ".stop().await"].concat();
        assert!(!body.contains(&direct_stop), "{body}");
    }

    #[test]
    fn a_download_is_reported_once_per_percent() {
        let mut meter = DownloadMeter::default();
        let total = Some(1_000_000);
        let mut reports = Vec::new();
        for _ in 0..10_000 {
            reports.extend(meter.add(100, total));
        }
        assert_eq!(reports.len(), 101, "0 % to 100 %");
        assert_eq!(
            reports[0],
            serde_json::json!({ "downloaded": 100, "total": 1_000_000, "finished": false })
        );
        assert_eq!(reports[100]["downloaded"], serde_json::json!(1_000_000));
    }

    #[test]
    fn a_download_of_unknown_size_is_reported_once_per_mebibyte() {
        let mut meter = DownloadMeter::default();
        let mut reports = Vec::new();
        for total in [None, Some(0)] {
            for _ in 0..1024 {
                reports.extend(meter.add(4096, total));
            }
        }
        // 8 MiB in 4 KiB chunks: the first chunk, then each whole mebibyte.
        assert_eq!(reports.len(), 9);
        assert_eq!(reports[0], serde_json::json!({ "downloaded": 4096, "total": null, "finished": false }));
    }

    #[test]
    fn each_view_window_gets_a_label_of_its_own() {
        let labels: Vec<String> = (0..3).map(|_| next_view_window_label()).collect();
        let number = |label: &String| label.strip_prefix("view-").unwrap().parse::<u64>().unwrap();
        assert!(
            number(&labels[0]) < number(&labels[1]) && number(&labels[1]) < number(&labels[2]),
            "{labels:?}"
        );
    }

    #[test]
    fn the_workspace_root_is_read_from_the_backends_answer() {
        assert_eq!(
            workspace_root_in(
                br#"{"root": "/opt/bionodulo/workspace", "runs_dir": "/opt/bionodulo/workspace/runs"}"#
            ),
            Some("/opt/bionodulo/workspace".to_string())
        );
        for body in
            [&br#"{"root": ""}"#[..], br#"{"root": 3}"#, br#"{"detail": "Not Found"}"#, b"<html>", b""]
        {
            assert_eq!(workspace_root_in(body), None, "{}", String::from_utf8_lossy(body));
        }
    }

    #[test]
    fn a_backend_location_becomes_a_path_the_shell_can_open() {
        assert_eq!(
            as_the_shell_sees_it(r"C:\Users\a\workspace\runs\r1", false),
            Ok(PathBuf::from(r"C:\Users\a\workspace\runs\r1"))
        );
        assert_eq!(
            as_the_shell_sees_it("/opt/bionodulo/workspace/runs/r1", true),
            Ok(PathBuf::from(r"\\wsl.localhost\BioNodulo\opt\bionodulo\workspace\runs\r1"))
        );
        // Under WSL the backend only ever names places inside the distribution.
        for windows_path in [r"C:\Windows\System32", r"\\server\share\x", "runs/r1", r"/opt\..\..\x", ""] {
            assert!(as_the_shell_sees_it(windows_path, true).is_err(), "{windows_path}");
        }
    }

    #[test]
    fn the_editor_is_told_about_the_shell_in_its_own_spelling() {
        let info = DesktopInfo {
            version: "0.1.1-alpha.10".into(),
            backend_url: "http://127.0.0.1:8189".into(),
            platform: "windows",
            local_execution: true,
            address: Some(port::BackendAddress { port: 8189, home_port: 8188 }),
        };
        assert_eq!(
            serde_json::to_value(&info).unwrap(),
            serde_json::json!({
                "version": "0.1.1-alpha.10",
                "backendUrl": "http://127.0.0.1:8189",
                "platform": "windows",
                "localExecution": true,
                "address": { "port": 8189, "home_port": 8188 },
            })
        );
    }

    #[test]
    fn setup_keeps_a_distribution_that_is_already_there() {
        // Ready: the engine is installed again, nothing else is touched.
        assert_eq!(needs_provisioning(&WslReadiness::Ready), Ok(false));
        // Not there, or there without its Python environment: provisioning
        // does what is missing (and never imports over a registered one, see
        // wsl::provision_plan).
        assert_eq!(needs_provisioning(&WslReadiness::DistroMissing), Ok(true));
        assert_eq!(needs_provisioning(&WslReadiness::EngineMissing), Ok(true));
    }

    #[test]
    fn setup_stops_with_the_reason_when_only_the_user_can_go_on() {
        for readiness in [
            WslReadiness::NotInstalled,
            WslReadiness::NotAnswering,
            WslReadiness::RebootRequired,
            WslReadiness::Version1Only,
        ] {
            assert_eq!(needs_provisioning(&readiness), Err(readiness.message()), "{readiness:?}");
        }
    }

    #[test]
    fn a_repair_that_meets_a_silent_wsl_ends_on_the_page_for_it() {
        let failed = |state: WslReadiness| {
            let error = repairable(&state).unwrap_err();
            failure::classify_failure(&repair_failure_text(RepairTarget::Distribution, &error), &[])
        };
        let silent = failed(WslReadiness::NotAnswering);
        assert_eq!(silent.kind, failure::FailureKind::WslNotAnswering);
        assert_eq!(silent.detail, WslReadiness::NotAnswering.message());

        assert_eq!(
            failed(WslReadiness::DistroMissing).headline,
            "The Linux environment could not be rebuilt"
        );
        assert_eq!(repairable(&WslReadiness::Ready), Ok(()));
    }

    #[test]
    fn diagnostics_show_no_home_directory_and_no_credentials() {
        let home = r"C:\Users\Alice";
        let state = StartupState {
            stage: "check_env".into(),
            label: "Checking C:/Users/Alice/AppData".into(),
            error: Some(failure::classify_failure(
                r#"Python interpreter not found at "C:\Users\Alice\AppData\Roaming\com.bionodulo.desktop\venv\Scripts\python.exe". Run first-run setup."#,
                &[],
            )),
            notices: vec![
                r"The unreadable copy was kept as C:\Users\Alice\AppData\Roaming\bionodulo-settings.json.corrupt-1."
                    .into(),
            ],
            rev: 4,
            recent_log: vec!["dropped from the report".into()],
            ..Default::default()
        };
        let tail = [
            r#"INFO:     127.0.0.1:5000 - "WebSocket /ws?token=abc.def.ghi" [accepted]"#,
            r#"  File "c:\users\alice\AppData\x.py", line 1"#,
            "wsl: /mnt/c/Users/Alice/project",
            "GET file:///C:/Users/Alice/x and C%3A%5CUsers%5CAlice%5Cx and /C:/Users/Alice%20x",
            "quoted: %2Fmnt%2Fc%2FUsers%2FAlice%2Fy",
        ]
        .map(String::from);

        let out = diagnostics_text(r"venv: C:\Users\Alice\AppData\venv", state, &tail, Some(home));

        assert!(!out.to_lowercase().contains("alice"), "{out}");
        assert!(!out.contains("abc.def.ghi"), "{out}");
        assert!(!out.contains("dropped from the report"), "{out}");
        assert!(out.contains(r"venv: ~\AppData\venv"), "{out}");
        assert!(out.contains(r#"not found at \"~\\AppData\\Roaming"#), "{out}");
        assert!(out.contains("/ws?token=***"), "{out}");
        assert!(out.contains("\"rev\": 4"), "{out}");
    }
}
