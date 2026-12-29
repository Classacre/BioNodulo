//! The main window: which page it opens on, how it appears, its title, and
//! what happens when the user closes it.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use serde_json::Value;
use tauri::webview::{NewWindowResponse, PageLoadEvent};
use tauri::window::Color;
use tauri::{App, AppHandle, Manager, Theme, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_window_state::{StateFlags, WindowExt};

use crate::{leaving, settings};

pub const LABEL: &str = "main";
const APP_TITLE: &str = "BioNodulo";
/// The pages' own ground (`--canvas` in frontend/theme.css) on a light and on
/// a dark system, so the window never flashes another colour before a page is
/// drawn.
const LIGHT_GROUND: Color = Color(238, 243, 244, 255);
const DARK_GROUND: Color = Color(15, 23, 42, 255);
/// Where the settings keep the appearance the person saved in the editor:
/// "light", "dark", or "system" when nothing is saved there.
const THEME_KEY: &str = "editorTheme";
/// Shown even if the first page never reports that it finished loading.
const SHOW_AT_THE_LATEST: Duration = Duration::from_secs(3);

/// Set once the window has been shown for the first time.
static REVEALED: AtomicBool = AtomicBool::new(false);
/// How long the page gets to run a script of the shell, such as the one that
/// raises its page-exit handlers.
const EVAL_WAIT: Duration = Duration::from_secs(1);
/// How long its keepalive requests get to leave before the webview goes away.
const FLUSH_SEND_WAIT: Duration = Duration::from_millis(300);
/// What the editor does when its page goes away: send pending settings and
/// assistant sessions with keepalive. Closing the window destroys the webview
/// without a guaranteed `pagehide`, so the shell raises one itself.
const FLUSH_PAGE_SCRIPT: &str = "window.dispatchEvent(new Event('pagehide'));";
/// Which appearance the person saved in the editor, or null while it starts.
const EDITOR_THEME_SCRIPT: &str = include_str!("editor_theme.js");
/// Whether changes of a file that is edited in the file window are not saved
/// (web/src/features/fileEditor/unsaved.ts). Nothing saves them by itself.
const UNSAVED_FILE_SCRIPT: &str = "document.documentElement.hasAttribute('data-unsaved-file')";
/// How often, and how many times, the editor is asked once its page has
/// loaded. Its start screen is gone, or has given up, after 30 seconds.
const THEME_ASK_EVERY: Duration = Duration::from_millis(500);
const THEME_ASKS: u32 = 80;
/// Set while the window has the saved appearance instead of the system's.
static HOLDS_SAVED_THEME: AtomicBool = AtomicBool::new(false);

/// The first run opens the setup wizard; every later start goes to the
/// loading page, where the supervisor checks the runtime this start uses and
/// builds or updates it in view if needed. Which runtime that is depends on
/// local execution: with it on, the venv on this computer need not exist, and
/// with it switched off later, that venv is built at the next start.
pub fn initial_page(first_run: bool) -> &'static str {
    if first_run {
        "first-run.html"
    } else {
        "loading.html"
    }
}

/// The window title for a document title: the editor names the open workflow
/// and its run progress there, and the taskbar should say the same.
pub fn window_title(document_title: &str) -> &str {
    let title = document_title.trim();
    if title.is_empty() {
        APP_TITLE
    } else {
        title
    }
}

/// Whether the page has anything to save before the backend goes away: only
/// the editor, served by the backend, has.
pub fn page_needs_save(page_url: Option<&str>, backend_origin: Option<&str>) -> bool {
    match (page_url.and_then(|u| tauri::Url::parse(u).ok()), backend_origin) {
        (Some(url), Some(origin)) => crate::security::origin_of(&url).as_deref() == Some(origin),
        _ => false,
    }
}

/// The appearance the settings ask for; `None` leaves it to the system.
fn saved_theme(setting: &Value) -> Option<Theme> {
    match setting.as_str() {
        Some("light") => Some(Theme::Light),
        Some("dark") => Some(Theme::Dark),
        _ => None,
    }
}

/// What to keep of the page's answer to [`EDITOR_THEME_SCRIPT`]. Nothing when
/// it could not say: an earlier answer then stands.
fn answered_theme(answer: &str) -> Option<Value> {
    let answer = serde_json::from_str::<Value>(answer).ok()?;
    matches!(answer.as_str(), Some("light" | "dark" | "system")).then_some(answer)
}

/// The window's colour before a page is drawn. A system that states no
/// preference counts as light, as it does in the pages' own style.
fn ground(theme: Theme) -> Color {
    match theme {
        Theme::Dark => DARK_GROUND,
        _ => LIGHT_GROUND,
    }
}

/// Give the window the appearance its next page is shown in: the one saved in
/// the editor, else the system's. The pages follow it by themselves, because
/// `prefers-color-scheme` answers with the window's theme.
fn dress(window: &WebviewWindow) {
    if let Some(theme) = saved_theme(&settings::get(window.app_handle(), THEME_KEY)) {
        HOLDS_SAVED_THEME.store(true, Ordering::SeqCst);
        let _ = window.set_theme(Some(theme));
    }
    let _ = window.set_background_color(Some(ground(window.theme().unwrap_or(Theme::Light))));
}

/// Leave the appearance to the system again once the editor shows its own.
/// The editor asks the page for the system's preference when its theme is
/// reset, and the answer must not be the saved one.
fn follow_system(window: &WebviewWindow) {
    if !HOLDS_SAVED_THEME.swap(false, Ordering::SeqCst) {
        return;
    }
    let _ = window.set_theme(None);
    // On Linux "no theme" means light, so the system's has to be named.
    if cfg!(target_os = "linux") {
        if let Ok(system) = window.theme() {
            let _ = window.set_theme(Some(system));
        }
    }
}

/// Once the editor has replaced its start screen, keep the appearance saved
/// in it for the next start and stop holding the window to the last one.
fn learn_theme(window: WebviewWindow) {
    tauri::async_runtime::spawn(async move {
        for _ in 0..THEME_ASKS {
            tokio::time::sleep(THEME_ASK_EVERY).await;
            if !shows_editor(&window) {
                return;
            }
            let answer = evaluate(&window, EDITOR_THEME_SCRIPT).await.ok().flatten();
            if keep_theme(window.app_handle(), answer.as_deref()) {
                follow_system(&window);
                return;
            }
        }
    });
}

/// Save the page's answer if it is one, and say whether it was. The settings
/// file is written only when the answer changed.
fn keep_theme(app: &AppHandle, answer: Option<&str>) -> bool {
    let Some(theme) = answer.and_then(answered_theme) else {
        return false;
    };
    if settings::get(app, THEME_KEY) != theme {
        settings::set_internal(app, THEME_KEY, theme);
    }
    true
}

fn shows_editor(window: &WebviewWindow) -> bool {
    let page = window.url().ok().map(|u| u.to_string());
    page_needs_save(page.as_deref(), crate::backend_origin_opt().as_deref())
}

pub fn build(app: &App, page: &str) -> tauri::Result<WebviewWindow> {
    let browser = app.handle().clone();
    let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App(page.into()))
        .title(APP_TITLE)
        .inner_size(1400.0, 900.0)
        .min_inner_size(800.0, 600.0)
        // Shown once the first page has painted, on the pages' own colour.
        .visible(false)
        .background_color(LIGHT_GROUND)
        // Drags are the page's: it opens a workflow file dropped on the canvas
        // and refuses any other place. Tauri's own handler would take every
        // drag of the window instead, and on Windows also those inside the
        // page: a node, a file of the Files panel, a tab.
        .disable_drag_drop_handler()
        .on_page_load(|window, payload| {
            let editor =
                page_needs_save(Some(payload.url().as_str()), crate::backend_origin_opt().as_deref());
            match payload.event() {
                // A bundled page can come back after the editor: a restart, a
                // failure, the local execution setup.
                PageLoadEvent::Started if !editor => dress(&window),
                PageLoadEvent::Started => {}
                PageLoadEvent::Finished => {
                    reveal(&window);
                    if editor {
                        learn_theme(window);
                    }
                }
            }
        })
        .on_document_title_changed(|window, title| {
            let _ = window.set_title(window_title(&title));
        })
        .on_navigation(|u| {
            crate::security::is_allowed_navigation(u.as_str(), crate::backend_origin_opt().as_deref())
        })
        // A link that asks for a new window (window.open, target="_blank")
        // would otherwise get a bare webview window that the navigation guard
        // above does not cover, or nothing at all, depending on the platform.
        .on_new_window(move |url, _features| {
            crate::open_in_browser(&browser, &url);
            NewWindowResponse::Deny
        })
        .build()?;
    // The system's appearance is known once the window exists; it is still
    // hidden, so nobody sees the colour it was built with.
    dress(&window);
    // Size and position while the window is still hidden.
    let _ = window.restore_state(geometry_flags());

    let late = window.clone();
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(SHOW_AT_THE_LATEST).await;
        reveal(&late);
    });

    let handle = app.handle().clone();
    window.on_window_event(move |event| match event {
        // The way out closes the window again once it is decided and saved.
        WindowEvent::CloseRequested { api, .. } if !leaving::decided() => {
            api.prevent_close();
            leaving::ask_to_leave(&handle);
        }
        WindowEvent::Destroyed => leaving::close_other_windows(&handle),
        _ => {}
    });
    Ok(window)
}

/// Show the window. The first time, maximize it first if it was maximized
/// when it last closed: maximizing shows a window, so it waits until the page
/// has painted.
pub fn reveal(window: &WebviewWindow) {
    if !REVEALED.swap(true, Ordering::SeqCst) {
        let _ = window.restore_state(StateFlags::MAXIMIZED);
    }
    let _ = window.show();
}

/// Let the editor in the main window send what it has not saved yet, while its
/// backend still runs. Every way out goes through here: neither closing the
/// window nor an update lets the page go away on its own. Returns at once for
/// any other page.
pub async fn let_editor_save(app: &AppHandle) {
    let Some(window) = app.get_webview_window(LABEL) else {
        return;
    };
    if shows_editor(&window) {
        let_page_save(&window).await;
    }
}

/// Whether the editor holds a changed file that nobody has saved. A page that
/// does not answer in time counts as none: it must not keep the window open.
pub async fn has_unsaved_file(app: &AppHandle) -> bool {
    let Some(window) = app.get_webview_window(LABEL).filter(shows_editor) else {
        return false;
    };
    says_yes(evaluate(&window, UNSAVED_FILE_SCRIPT).await.ok().flatten().as_deref())
}

fn says_yes(answer: Option<&str>) -> bool {
    answer == Some("true")
}

/// The same save when the process may not go on until it is done: Windows ends
/// the session, and waits only while the app is still handling that message.
/// No answer can come in the meantime, so the page just gets the time.
pub fn save_without_waiting(app: &AppHandle) {
    let Some(window) = app.get_webview_window(LABEL).filter(shows_editor) else {
        return;
    };
    if window.eval(FLUSH_PAGE_SCRIPT).is_ok() {
        std::thread::sleep(FLUSH_SEND_WAIT);
    }
}

/// Raise the page-exit handlers and give their requests time to leave. The
/// wait is bounded: a hung page must not hold up a close or an update. The
/// same call asks for the saved appearance, which may have changed since the
/// editor started.
async fn let_page_save(window: &WebviewWindow) {
    if let Ok(answer) = evaluate(window, &format!("{FLUSH_PAGE_SCRIPT}\n{EDITOR_THEME_SCRIPT}")).await {
        keep_theme(window.app_handle(), answer.as_deref());
        tokio::time::sleep(FLUSH_SEND_WAIT).await;
    }
}

/// Run a script in the page and return the JSON of its last value, or `None`
/// when the page did not answer in time.
async fn evaluate(window: &WebviewWindow, script: &str) -> tauri::Result<Option<String>> {
    let (tx, rx) = tokio::sync::oneshot::channel::<String>();
    let tx = Mutex::new(Some(tx));
    window.eval_with_callback(script, move |answer| {
        if let Some(tx) = tx.lock().unwrap().take() {
            let _ = tx.send(answer);
        }
    })?;
    Ok(tokio::time::timeout(EVAL_WAIT, rx).await.ok().and_then(Result::ok))
}

/// What the window-state plugin saves for every window. Hide-until-loaded
/// only works if visibility is never restored.
pub fn restored_state_flags() -> StateFlags {
    StateFlags::all() - StateFlags::VISIBLE
}

/// What is restored while the main window is still hidden. Maximizing would
/// show it before its first page paints, so that waits for [`reveal`].
fn geometry_flags() -> StateFlags {
    restored_state_flags() - StateFlags::MAXIMIZED
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_the_first_run_opens_the_wizard() {
        assert_eq!(initial_page(true), "first-run.html");
        // A runtime that is missing or stale is the supervisor's to build or
        // update, on the loading page.
        assert_eq!(initial_page(false), "loading.html");
    }

    #[test]
    fn the_window_title_follows_the_document() {
        assert_eq!(window_title("[42%] • RNA-seq QC — BioNodulo"), "[42%] • RNA-seq QC — BioNodulo");
        assert_eq!(window_title("  "), "BioNodulo");
        assert_eq!(window_title(""), "BioNodulo");
    }

    #[test]
    fn only_the_editor_is_asked_to_save() {
        let origin = Some("http://127.0.0.1:8188");
        assert!(page_needs_save(Some("http://127.0.0.1:8188/?tab=1"), origin));
        assert!(page_needs_save(Some("http://127.0.0.1:8188/"), origin));
        assert!(!page_needs_save(Some("http://tauri.localhost/loading.html"), origin));
        assert!(!page_needs_save(Some("tauri://localhost/error.html"), origin));
        assert!(!page_needs_save(Some("http://127.0.0.1:9999/"), origin));
        assert!(!page_needs_save(Some("http://127.0.0.1:8188/"), None));
        assert!(!page_needs_save(None, origin));
    }

    #[test]
    fn the_saved_theme_wins_and_without_one_the_system_decides() {
        assert_eq!(saved_theme(&Value::from("light")), Some(Theme::Light));
        assert_eq!(saved_theme(&Value::from("dark")), Some(Theme::Dark));
        for unsaved in [Value::Null, Value::from("system"), Value::from("fluorescence"), Value::from(1)] {
            assert_eq!(saved_theme(&unsaved), None, "{unsaved}");
        }
    }

    #[test]
    fn only_a_real_answer_of_the_editor_replaces_the_saved_theme() {
        for theme in ["light", "dark", "system"] {
            assert_eq!(answered_theme(&format!("\"{theme}\"")), Some(Value::from(theme)));
        }
        // Still starting, no value at all (macOS), another page's answer.
        for answer in ["null", "", "undefined", "\"\"", "\"blue\"", "true"] {
            assert_eq!(answered_theme(answer), None, "{answer}");
        }
    }

    #[test]
    fn the_window_is_painted_in_the_ground_of_its_theme() {
        assert_eq!(ground(Theme::Light), LIGHT_GROUND);
        assert_eq!(ground(Theme::Dark), DARK_GROUND);
    }

    /// A window needs a desktop, so what it does with its theme is read from
    /// the source: dressed before it is shown and before every bundled page,
    /// asked for the saved theme once the editor is there and when it closes.
    #[test]
    fn the_window_is_dressed_for_its_pages_and_learns_the_theme_of_the_editor() {
        let source = include_str!("main_window.rs").replace("\r\n", "\n");
        let body = |name: &str| {
            let start = source.find(name).unwrap_or_else(|| panic!("{name} is gone"));
            let end = start + source[start..].find("\n}\n").expect("no end");
            &source[start..end]
        };
        let build = body("pub fn build(");
        let built = build.find(".build()?;").expect("no window is built");
        assert!(build[built..].contains("\n    dress(&window);"), "{build}");
        assert!(build.contains("PageLoadEvent::Started if !editor => dress(&window)"), "{build}");
        assert!(build.contains("if editor {\n                        learn_theme(window);"), "{build}");
        assert!(body("fn learn_theme(").contains("follow_system(&window);"));
        assert!(body("async fn let_page_save(").contains("keep_theme("));
    }

    #[test]
    fn only_a_page_that_says_so_holds_an_unsaved_file() {
        assert!(says_yes(Some("true")));
        for answer in [None, Some("false"), Some("null"), Some(""), Some("\"true\"")] {
            assert!(!says_yes(answer), "{answer:?}");
        }
    }

    /// Closing goes through the way out, which asks and saves, until that has
    /// decided; and the windows beside the main one go with it.
    #[test]
    fn closing_the_window_goes_through_the_way_out() {
        let source = include_str!("main_window.rs").replace("\r\n", "\n");
        let build = &source[source.find("pub fn build(").unwrap()..source.find("pub fn reveal(").unwrap()];
        assert!(build.contains("WindowEvent::CloseRequested { api, .. } if !leaving::decided()"), "{build}");
        assert!(
            build.contains("api.prevent_close();\n            leaving::ask_to_leave(&handle);"),
            "{build}"
        );
        assert!(build.contains("WindowEvent::Destroyed => leaving::close_other_windows(&handle)"), "{build}");
    }

    #[test]
    fn window_state_restores_geometry_but_not_visibility() {
        let flags = restored_state_flags();
        assert!(!flags.contains(StateFlags::VISIBLE));
        assert!(flags.contains(StateFlags::SIZE));
        assert!(flags.contains(StateFlags::POSITION));
        assert!(flags.contains(StateFlags::MAXIMIZED), "still saved");
    }

    #[test]
    fn a_hidden_window_is_not_maximized_before_it_paints() {
        let flags = geometry_flags();
        assert!(!flags.contains(StateFlags::MAXIMIZED));
        assert!(!flags.contains(StateFlags::VISIBLE));
        assert!(flags.contains(StateFlags::SIZE) && flags.contains(StateFlags::POSITION));
    }
}
