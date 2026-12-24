mod backend_log;
// Its macro registers the handlers below. Public because, inside this crate,
// only the capability tests read the list itself (`build.rs` includes the
// file by path).
#[macro_use]
pub mod command_list;
mod commands;
mod deeplink;
mod discovery;
mod download;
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
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;

use tauri::{Manager, RunEvent};
use tauri_plugin_log::{RotationStrategy, Target, TargetKind, TimezoneStrategy};

use supervisor::{PythonStatus, Supervisor};

/// Origin of the running backend, set once the backend URL is known. Read by the
/// window `on_navigation` guard so the loopback origin is allowed while all other
/// origins are blocked (H6 navigation lockdown).
static BACKEND_ORIGIN: Lazy<Mutex<Option<String>>> = Lazy::new(|| Mutex::new(None));

/// The handlers of every command in `command_list.rs`.
macro_rules! command_handlers {
    ($($name:ident),* $(,)?) => {
        tauri::generate_handler![$(commands::$name),*]
    };
}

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
            .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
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
                // A link the second launch was started with reaches this
                // instance through the deep-link plugin (see deeplink.rs).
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
        .invoke_handler(with_app_commands!(command_handlers))
        .setup(|app| {
            let handle = app.handle().clone();

            #[cfg(desktop)]
            deeplink::setup_runtime_deep_link(&handle);

            // A deep link the app was started with (Windows/Linux). The editor
            // asks for it once it has loaded.
            if let Some(link) = std::env::args().find(|a| a.starts_with("bionodulo://")) {
                deeplink::receive_at_start(&link);
            }

            settings::recover_corrupt_store(&handle);

            // Read before the first-run wizard can change it in this launch:
            // the home port of an installation an earlier version used is the
            // port that version used.
            let first_run = settings::get_first_run(&handle);
            handle
                .state::<Supervisor>()
                .remember_earlier_use(port::EarlierUse::from_settings(first_run, wsl_mode_enabled(&handle)));

            // Decided from a flag only: this runs on the main thread before
            // the window exists. Whether the runtime this start uses is there
            // (the venv on this computer, or the one inside the WSL
            // distribution) is the supervisor's to find out.
            let page = main_window::initial_page(first_run);
            main_window::build(app, page)?;

            if page == "loading.html" {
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

/// Start the backend and point the main window at its loopback UI. On
/// failure, show the error page.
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
    let mut dialog =
        app.dialog().message(notices.join("\n\n")).title("BioNodulo").kind(MessageDialogKind::Warning);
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
    let on_bundled_page =
        current.map_or(true, |url| url.scheme() == "tauri" || url.host_str() == Some("tauri.localhost"));
    if on_bundled_page {
        page.to_string()
    } else {
        format!("{BUNDLED_PAGES_ORIGIN}/{page}")
    }
}

/// Where Tauri serves the bundled pages (no development server is configured).
const BUNDLED_PAGES_ORIGIN: &str = if cfg!(windows) { "http://tauri.localhost" } else { "tauri://localhost" };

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

/// Raise a DOM event in the editor. The editor is granted commands but no
/// Tauri events, so this is how the shell tells it something; a bundled page
/// showing in its place is told nothing.
pub fn notify_editor(app: &tauri::AppHandle, event: &str, detail: serde_json::Value) {
    let app2 = app.clone();
    let script = editor_event_script(event, &detail);
    let _ = app.run_on_main_thread(move || {
        if let Some(win) = app2.get_webview_window(main_window::LABEL) {
            if security::shows_editor(win.url().ok().as_ref(), backend_origin_opt().as_deref()) {
                let _ = win.eval(&script);
            }
        }
    });
}

/// The script that raises `event` on the page's `window` with `detail` as the
/// event's detail. Both are written as JSON, which is also JavaScript.
fn editor_event_script(event: &str, detail: &serde_json::Value) -> String {
    format!(
        "window.dispatchEvent(new CustomEvent({}, {{ detail: {detail} }}));",
        serde_json::Value::from(event)
    )
}

/// Hand a web address to the system browser. A page's `window.open` or
/// `target="_blank"` ends here: the shell opens no window for it.
pub fn open_in_browser(app: &tauri::AppHandle, url: &tauri::Url) {
    use tauri_plugin_opener::OpenerExt;
    if !security::opens_in_browser(url) {
        log::warn!("[window] refused to open {url}");
        return;
    }
    if let Err(error) = app.opener().open_url(url.as_str(), None::<&str>) {
        log::warn!("[window] could not open {url} in the browser: {error}");
    }
}

/// Minimal percent-encoder for the error message query parameter. Encodes the
/// UTF-8 bytes, so text with non-ASCII characters (paths, quoted log lines)
/// decodes back unchanged.
fn urlencoding_min(s: &str) -> String {
    s.bytes()
        .map(|b| match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => (b as char).to_string(),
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

/// Internal settings key: `wsl --status` has succeeded on this installation.
const WSL_HAS_ANSWERED: &str = "wslHasAnswered";

/// What, if anything, blocks local execution through WSL right now.
///
/// Remembers the first time WSL answers. The installer's "restart pending"
/// flag stays in the registry until the app is uninstalled, so only an
/// installation where WSL never worked may read a failure as a pending
/// restart. Local execution is recorded as on only after a setup that finished,
/// so WSL also worked where it is on: an installation from before the answer
/// was remembered is one of those.
///
/// `look_inside` also looks for the engine, which starts the WSL virtual
/// machine; see [`wsl::runtime::readiness`].
pub async fn local_execution_readiness(app: &tauri::AppHandle, look_inside: bool) -> wsl::runtime::Readiness {
    let answered_before = matches!(settings::get(app, WSL_HAS_ANSWERED), serde_json::Value::Bool(true));
    let worked_before = answered_before || wsl_mode_enabled(app);
    let readiness = wsl::runtime::readiness(worked_before, look_inside).await;
    if readiness.wsl_answers && !answered_before {
        settings::set_internal(app, WSL_HAS_ANSWERED, serde_json::Value::Bool(true));
    }
    readiness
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

    /// `BUNDLED_PAGES_ORIGIN` is Tauri's default for pages embedded in the
    /// app. A development server, or a window declared in the configuration
    /// (which could ask for the https scheme), would serve them elsewhere.
    #[test]
    fn the_configuration_keeps_the_bundled_pages_at_tauris_default_origin() {
        let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("tauri.conf.json");
        let config: serde_json::Value = serde_json::from_slice(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!(config["build"].get("devUrl"), None, "a development server changes the origin");
        let pages = config["build"]["frontendDist"].as_array().expect("the pages are listed one by one");
        assert!(pages.iter().any(|page| page == "../frontend/error.html"), "{pages:?}");
        assert_eq!(
            config["app"]["windows"],
            serde_json::json!([]),
            "the main window is built in main_window.rs, where no scheme is chosen"
        );
        let expected = if cfg!(windows) { "http://tauri.localhost" } else { "tauri://localhost" };
        assert_eq!(BUNDLED_PAGES_ORIGIN, expected);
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
    fn an_editor_event_carries_its_name_and_detail_as_data() {
        assert_eq!(
            editor_event_script("bionodulo:deep-link", &serde_json::Value::Null),
            r#"window.dispatchEvent(new CustomEvent("bionodulo:deep-link", { detail: null }));"#
        );
        // Text that would end a string or a statement stays inside its string.
        let detail = serde_json::json!({ "note": "\"); alert(1); (\"" });
        assert_eq!(
            editor_event_script("x\"y", &detail),
            r#"window.dispatchEvent(new CustomEvent("x\"y", { detail: {"note":"\"); alert(1); (\""} }));"#
        );
    }

    #[test]
    fn error_message_encoding_keeps_non_ascii_text() {
        assert_eq!(urlencoding_min("a b/é"), "a%20b%2F%C3%A9");
        assert_eq!(urlencoding_min("line\nnext"), "line%0Anext");
    }
}
