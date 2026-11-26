mod backend_log;
mod commands;
mod deeplink;
mod discovery;
mod failure;
mod log_mask;
mod main_window;
// Public so the venv-recovery integration test can ask the same question the
// app asks, rather than a reimplementation of it that could drift.
pub mod paths;
mod port;
pub mod provision;
mod security;
mod settings;
mod supervisor;
pub mod wsl;

/// Set once the first exit request has been handled, so the exit that follows
/// the backend shutdown is allowed through instead of being prevented again.
static SHUTTING_DOWN: AtomicBool = AtomicBool::new(false);

use once_cell::sync::Lazy;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, Ordering};

use tauri::{Manager, RunEvent};
use tauri_plugin_log::{RotationStrategy, Target, TargetKind, TimezoneStrategy};

use supervisor::{PythonStatus, Supervisor};

/// Origin of the running backend, set once the backend URL is known. Read by the
/// window `on_navigation` guard so the loopback origin is allowed while all other
/// origins are blocked (H6 navigation lockdown).
static BACKEND_ORIGIN: Lazy<Mutex<Option<String>>> = Lazy::new(|| Mutex::new(None));

/// Deep link captured before the window/backend existed; flushed once ready.
static PENDING_DEEP_LINK: Lazy<Mutex<Option<String>>> = Lazy::new(|| Mutex::new(None));

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
    // WebKitGTK white-screen workaround (Linux only). WebKitGTK's hardware
    // (DMABUF) rendering path paints nothing on many Intel/NVIDIA + Wayland
    // setups — the window chrome shows but the web content stays blank. This is
    // a WebKitGTK/driver bug (WebView2 on Windows and WKWebView on macOS are
    // unaffected), so we force the software-fallback renderer at process start,
    // before any GTK/WebKit initialization. Users can override by exporting the
    // vars themselves. See https://github.com/tauri-apps/tauri/issues/9304.
    #[cfg(target_os = "linux")]
    {
        if std::env::var_os("WEBKIT_DISABLE_DMABUF_RENDERER").is_none() {
            std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
        }
    }

    let mut builder = tauri::Builder::default();

    #[cfg(desktop)]
    {
        // single-instance MUST be registered before deep-link.
        builder = builder
            .plugin(tauri_plugin_single_instance::init(|app, argv, _cwd| {
                // Surface the window that is already running. Without this a
                // second launch -- from the Start menu, a desktop shortcut, a
                // file association -- is swallowed: the plugin stops the new
                // process and the existing window stays wherever it was,
                // including minimised or behind other windows, so the app looks
                // like it simply refuses to open.
                if let Some(window) = app.get_webview_window("main") {
                    let _ = window.unminimize();
                    let _ = window.show();
                    let _ = window.set_focus();
                }
                deeplink::on_second_instance(app, &argv);
            }))
            .plugin(tauri_plugin_deep_link::init())
            .plugin(tauri_plugin_updater::Builder::new().build());
    }

    builder
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_store::Builder::default().build())
        .plugin(
            tauri_plugin_window_state::Builder::default()
                .with_state_flags(main_window::restored_state_flags())
                // main_window restores the main window itself, in two steps,
                // so that a maximized window does not appear before it paints.
                .skip_initial_state(main_window::LABEL)
                .build(),
        )
        .plugin(
            // The shell's own log goes to the platform log directory, next to
            // backend.log, so "Open logs" shows both.
            tauri_plugin_log::Builder::default()
                .targets([
                    Target::new(TargetKind::Stdout),
                    Target::new(TargetKind::LogDir { file_name: Some("shell".into()) }),
                ])
                .level(log::LevelFilter::Info)
                // The plugin's own layout, with credentials masked: the
                // shell logs refused links and URLs, and shell.log is attached
                // to bug reports like backend.log.
                .format(|out, message, record| {
                    let now = TimezoneStrategy::UseUtc.get_now();
                    out.finish(format_args!(
                        "[{:04}-{:02}-{:02}][{:02}:{:02}:{:02}][{}][{}] {}",
                        now.year(),
                        u8::from(now.month()),
                        now.day(),
                        now.hour(),
                        now.minute(),
                        now.second(),
                        record.target(),
                        record.level(),
                        log_mask::mask_secrets(&message.to_string()),
                    ))
                })
                .max_file_size(u128::from(backend_log::MAX_BYTES))
                .rotation_strategy(RotationStrategy::KeepSome(backend_log::KEEP))
                .build(),
        )
        .manage(Supervisor::default())
        .invoke_handler(tauri::generate_handler![
            commands::get_paths,
            commands::set_setting,
            commands::get_python_logs,
            commands::get_startup_state,
            commands::retry_start,
            commands::repair_environment,
            commands::get_diagnostics,
            commands::update_dependencies,
            commands::run_setup,
            commands::complete_setup,
            commands::open_external,
            commands::open_in_window,
            commands::show_logs,
            commands::get_local_execution_status,
            commands::setup_local_execution,
            commands::reset_local_execution,
            commands::check_for_update,
            commands::install_update
        ])
        .setup(|app| {
            let handle = app.handle().clone();

            #[cfg(desktop)]
            deeplink::setup_runtime_deep_link(&handle);

            // Capture a deep link passed at cold start (Windows/Linux).
            if let Some(link) = std::env::args().find(|a| a.starts_with("bionodulo://")) {
                stash_pending_deep_link(link);
            }

            settings::recover_corrupt_store(&handle);

            // Read before the first-run wizard can change it in this launch:
            // the home port of an installation an earlier version used is the
            // port that version used.
            let first_run = settings::get_first_run(&handle);
            handle
                .state::<Supervisor>()
                .remember_earlier_use(port::EarlierUse::from_settings(first_run, wsl_mode_enabled(&handle)));

            // Decided from a flag and a file check only: this runs on the main
            // thread before the window exists.
            let page = main_window::initial_page(
                first_run,
                paths::venv_python(&paths::venv_path(&handle)).exists(),
            );
            main_window::build(app, page)?;

            if page == "loading.html" {
                // Check for updates immediately at startup — before the backend even
                // warms up. Previously this ran in a useEffect after the SPA mounted,
                // which on Windows/WSL2 meant waiting 30+ seconds. Now the check fires
                // in the background the moment the app opens and emits an event the
                // SPA picks up whenever it finishes loading.
                {
                    let h_update = handle.clone();
                    tauri::async_runtime::spawn(async move {
                        check_and_emit_update(&h_update).await;
                    });
                }
                let h2 = handle.clone();
                tauri::async_runtime::spawn(async move {
                    start_backend_and_load(&h2).await;
                });
            }
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app, event| {
            if let RunEvent::ExitRequested { api, .. } = event {
                // `handle.exit(0)` raises ExitRequested again. Without this
                // latch the handler prevented its own exit forever: the window
                // closed, the process kept running, and because the plugin
                // above then treated every relaunch as a second instance, the
                // app could never be reopened either.
                if SHUTTING_DOWN.swap(true, Ordering::SeqCst) {
                    return;
                }
                // Drain the backend before the process exits.
                api.prevent_exit();
                let handle = app.clone();
                tauri::async_runtime::spawn(async move {
                    let sup = handle.state::<Supervisor>();
                    let _ = sup.stop().await;
                    handle.exit(0);
                });
            }
        });
}

/// Fire-and-forget update check that emits an event the SPA listens for.
///
/// Runs at app startup, before the Python backend is ready, so the
/// notification arrives as soon as the SPA loads rather than waiting for
/// the backend to finish warming up.
async fn check_and_emit_update(app: &tauri::AppHandle) {
    #[cfg(desktop)]
    {
        use tauri_plugin_updater::UpdaterExt;
        let result = match app.updater() {
            Ok(updater) => updater.check().await,
            Err(_) => return,
        };
        if let Ok(Some(update)) = result {
            let payload = serde_json::json!({
                "available": true,
                "version": update.version,
                "notes": update.body,
                "currentVersion": app.package_info().version.to_string(),
            });
            let _ = tauri::Emitter::emit(app, "app:update-available", payload);
        }
    }
}

/// Start the backend, point the main window at its loopback UI, and flush any
/// pending deep link. On failure, show the error page.
pub async fn start_backend_and_load(app: &tauri::AppHandle) {
    let sup = app.state::<Supervisor>();
    match sup.start(app).await {
        Ok(()) => {
            // `start` also returns at once when another start is under way;
            // that one navigates when it is done.
            if sup.status() != PythonStatus::Running {
                return;
            }
            let url = sup.server_url();
            set_backend_origin(&url);
            navigate_main(app, &url);
            flush_pending_deep_link(app);
            show_notices(app, sup.take_notices());
        }
        Err(e) => show_startup_failure(app, &e),
    }
}

/// Tell the user, once, what did not stop the start (settings that could not
/// be read). The local pages only show it when the start fails, and a start
/// that succeeds leaves them at once.
fn show_notices(app: &tauri::AppHandle, notices: Vec<String>) {
    use tauri_plugin_dialog::{DialogExt, MessageDialogKind};
    if notices.is_empty() {
        return;
    }
    let mut dialog = app
        .dialog()
        .message(notices.join("\n\n"))
        .title("BioNodulo")
        .kind(MessageDialogKind::Warning);
    if let Some(window) = app.get_webview_window(main_window::LABEL) {
        dialog = dialog.parent(&window);
    }
    dialog.show(|_| {});
}

/// Stop whatever is left of the backend, show the loading page and start again.
/// The only way back from the error page, and how first-run setup hands over.
pub async fn restart_through_loading(app: &tauri::AppHandle) -> Result<(), String> {
    let sup = app.state::<Supervisor>();
    if sup.status() == PythonStatus::Starting {
        show_local_page(app, "loading.html");
        return Ok(());
    }
    sup.stop().await?;
    sup.clear_failure(app);
    show_local_page(app, "loading.html");
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        start_backend_and_load(&app).await;
    });
    Ok(())
}

/// Classify the failure, keep it on the startup state for the error page, and
/// show that page. `?message=` carries the raw text in case the page cannot
/// read the state.
pub fn show_startup_failure(app: &tauri::AppHandle, error_text: &str) {
    let sup = app.state::<Supervisor>();
    sup.fail(app, failure::classify_failure(error_text, &sup.attempt_log_tail(40)));
    show_local_page(app, &format!("error.html?message={}", urlencoding_min(error_text)));
}

/// Show one of the bundled pages, replacing the current page in the history.
pub fn show_local_page(app: &tauri::AppHandle, page: &str) {
    let app2 = app.clone();
    let page = page.to_string();
    let _ = app.run_on_main_thread(move || {
        if let Some(win) = app2.get_webview_window(main_window::LABEL) {
            let target = local_page_target(&page, win.url().ok().as_ref());
            let _ = win.eval(&format!("window.location.replace({})", serde_json::Value::from(target)));
        }
    });
}

/// Where to send the window for a bundled page. From another bundled page a
/// relative address works whatever the platform's app host is. From the
/// editor, which the backend serves, it would name a page of the backend, so
/// the bundled page's full address is used there.
fn local_page_target(page: &str, current: Option<&tauri::Url>) -> String {
    let on_bundled_page = current.map_or(true, |url| {
        url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost")
    });
    if on_bundled_page {
        page.to_string()
    } else {
        format!("{BUNDLED_PAGES_ORIGIN}/{page}")
    }
}

/// Where Tauri serves the bundled pages (no development server is configured).
const BUNDLED_PAGES_ORIGIN: &str = if cfg!(windows) {
    "http://tauri.localhost"
} else {
    "tauri://localhost"
};

/// Navigate the main window on the main thread (Tauri window ops want it there).
fn navigate_main(app: &tauri::AppHandle, url: &str) {
    let app2 = app.clone();
    let url_owned = url.to_string();
    let _ = app.run_on_main_thread(move || {
        if let Some(win) = app2.get_webview_window(main_window::LABEL) {
            if let Ok(parsed) = url_owned.parse::<tauri::Url>() {
                let _ = win.navigate(parsed);
            }
        }
    });
}

fn set_backend_origin(url: &str) {
    if let Ok(u) = tauri::Url::parse(url) {
        *BACKEND_ORIGIN.lock().unwrap() = security::origin_of(&u);
    }
}

fn backend_origin_opt() -> Option<String> {
    BACKEND_ORIGIN.lock().unwrap().clone()
}

pub fn stash_pending_deep_link(raw: String) {
    *PENDING_DEEP_LINK.lock().unwrap() = Some(raw);
}

fn flush_pending_deep_link(app: &tauri::AppHandle) {
    let pending = PENDING_DEEP_LINK.lock().unwrap().take();
    if let Some(raw) = pending {
        deeplink::dispatch(app, &raw);
    }
}

/// Minimal percent-encoder for the error message query parameter. Encodes the
/// UTF-8 bytes, so text with non-ASCII characters (paths, quoted log lines)
/// decodes back unchanged.
fn urlencoding_min(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                (b as char).to_string()
            }
            other => format!("%{other:02X}"),
        })
        .collect()
}

/// Whether the backend should run inside the private WSL2 distribution.
///
/// Only ever true on Windows: bioconda publishes no win-64 packages, so a
/// native Windows backend cannot install any workflow environment. Elsewhere
/// the host already is the target platform.
pub fn wsl_mode_enabled(app: &tauri::AppHandle) -> bool {
    if !cfg!(windows) {
        return false;
    }
    matches!(settings::get(app, "localExecution"), serde_json::Value::Bool(true))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_bundled_page_is_reached_from_the_editor_by_its_full_address() {
        let editor = tauri::Url::parse("http://127.0.0.1:8188/?tab=2").unwrap();
        assert_eq!(
            local_page_target("error.html?message=x", Some(&editor)),
            format!("{BUNDLED_PAGES_ORIGIN}/error.html?message=x")
        );
        let vm = tauri::Url::parse("http://172.24.60.3:8300/").unwrap();
        assert!(local_page_target("error.html", Some(&vm)).starts_with(BUNDLED_PAGES_ORIGIN));
        // The full address must be one the navigation guard lets through.
        assert!(security::is_allowed_navigation(
            &local_page_target("error.html", Some(&editor)),
            Some("http://127.0.0.1:8188")
        ));
    }

    #[test]
    fn a_bundled_page_is_reached_from_another_by_a_relative_address() {
        for current in ["http://tauri.localhost/loading.html", "tauri://localhost/first-run.html"] {
            let current = tauri::Url::parse(current).unwrap();
            assert_eq!(local_page_target("loading.html", Some(&current)), "loading.html");
        }
        assert_eq!(local_page_target("loading.html", None), "loading.html");
    }

    #[test]
    fn error_message_encoding_keeps_non_ascii_text() {
        assert_eq!(urlencoding_min("a b/é"), "a%20b%2F%C3%A9");
        assert_eq!(urlencoding_min("line\nnext"), "line%0Anext");
    }
}
