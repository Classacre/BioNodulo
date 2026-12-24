//! The main window: which page it opens on, how it appears, its title, and
//! what happens when the user closes it.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::webview::{NewWindowResponse, PageLoadEvent};
use tauri::window::Color;
use tauri::{App, AppHandle, Manager, WebviewUrl, WebviewWindow, WebviewWindowBuilder, WindowEvent};
use tauri_plugin_window_state::{StateFlags, WindowExt};

pub const LABEL: &str = "main";
const APP_TITLE: &str = "BioNodulo";
/// The pages' own background (#0b1020), so the window never flashes white.
const BACKGROUND: Color = Color(11, 16, 32, 255);
/// Shown even if the first page never reports that it finished loading.
const SHOW_AT_THE_LATEST: Duration = Duration::from_secs(3);

/// Set once the editor has been asked to save before the window closes.
static CLOSE_FLUSHED: AtomicBool = AtomicBool::new(false);
/// Set once the window has been shown for the first time.
static REVEALED: AtomicBool = AtomicBool::new(false);
/// How long the editor gets to run its page-exit handlers.
const FLUSH_EVAL_WAIT: Duration = Duration::from_secs(1);
/// How long its keepalive requests get to leave before the webview goes away.
const FLUSH_SEND_WAIT: Duration = Duration::from_millis(300);
/// What the editor does when its page goes away: send pending settings and
/// assistant sessions with keepalive. Closing the window destroys the webview
/// without a guaranteed `pagehide`, so the shell raises one itself.
const FLUSH_PAGE_SCRIPT: &str = "window.dispatchEvent(new Event('pagehide'));";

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

/// Whether closing should first let the page save: only the editor (served by
/// the backend) has anything to save, and only once.
pub fn close_needs_flush(
    already_flushed: bool,
    page_url: Option<&str>,
    backend_origin: Option<&str>,
) -> bool {
    if already_flushed {
        return false;
    }
    match (page_url.and_then(|u| tauri::Url::parse(u).ok()), backend_origin) {
        (Some(url), Some(origin)) => crate::security::origin_of(&url).as_deref() == Some(origin),
        _ => false,
    }
}

/// Whether the page has anything to save before the backend goes away: only
/// the editor, served by the backend, has.
pub fn page_needs_save(page_url: Option<&str>, backend_origin: Option<&str>) -> bool {
    close_needs_flush(false, page_url, backend_origin)
}

pub fn build(app: &App, page: &str) -> tauri::Result<WebviewWindow> {
    let browser = app.handle().clone();
    let window = WebviewWindowBuilder::new(app, LABEL, WebviewUrl::App(page.into()))
        .title(APP_TITLE)
        .inner_size(1400.0, 900.0)
        .min_inner_size(800.0, 600.0)
        // Shown once the first page has painted, on the pages' own colour.
        .visible(false)
        .background_color(BACKGROUND)
        // Drags are the page's: it opens a workflow file dropped on the canvas
        // and refuses any other place. Tauri's own handler would take every
        // drag of the window instead, and on Windows also those inside the
        // page: a node, a file of the Files panel, a tab.
        .disable_drag_drop_handler()
        .on_page_load(|window, payload| {
            if payload.event() == PageLoadEvent::Finished {
                reveal(&window);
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
    // Size and position while the window is still hidden.
    let _ = window.restore_state(geometry_flags());

    let late = window.clone();
    tauri::async_runtime::spawn(async move {
        tokio::time::sleep(SHOW_AT_THE_LATEST).await;
        reveal(&late);
    });

    let closing = window.clone();
    window.on_window_event(move |event| {
        if let WindowEvent::CloseRequested { api, .. } = event {
            let page = closing.url().ok().map(|u| u.to_string());
            let origin = crate::backend_origin_opt();
            if close_needs_flush(CLOSE_FLUSHED.load(Ordering::SeqCst), page.as_deref(), origin.as_deref()) {
                CLOSE_FLUSHED.store(true, Ordering::SeqCst);
                api.prevent_close();
                flush_then_close(closing.clone());
            }
        }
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

/// Let the editor send what it has not saved yet, then close for real.
fn flush_then_close(window: WebviewWindow) {
    tauri::async_runtime::spawn(async move {
        let_page_save(&window).await;
        let _ = window.close();
    });
}

/// Give the editor in the main window the same save as closing it, while its
/// backend still runs: an update stops the backend and ends the app without
/// the page ever going away on its own. Returns at once for any other page.
pub async fn let_editor_save(app: &AppHandle) {
    let Some(window) = app.get_webview_window(LABEL) else {
        return;
    };
    let page = window.url().ok().map(|u| u.to_string());
    if page_needs_save(page.as_deref(), crate::backend_origin_opt().as_deref()) {
        let_page_save(&window).await;
    }
}

/// Raise the page-exit handlers and give their requests time to leave. The
/// wait is bounded: a hung page must not hold up a close or an update.
async fn let_page_save(window: &WebviewWindow) {
    let (tx, rx) = tokio::sync::oneshot::channel::<()>();
    let tx = Mutex::new(Some(tx));
    let evaluated = window.eval_with_callback(FLUSH_PAGE_SCRIPT, move |_| {
        if let Some(tx) = tx.lock().unwrap().take() {
            let _ = tx.send(());
        }
    });
    if evaluated.is_ok() {
        let _ = tokio::time::timeout(FLUSH_EVAL_WAIT, rx).await;
        tokio::time::sleep(FLUSH_SEND_WAIT).await;
    }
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
    fn only_the_editor_is_given_time_to_save_and_only_once() {
        let origin = Some("http://127.0.0.1:8188");
        assert!(close_needs_flush(false, Some("http://127.0.0.1:8188/?tab=1"), origin));
        assert!(!close_needs_flush(true, Some("http://127.0.0.1:8188/"), origin));
        assert!(!close_needs_flush(false, Some("http://tauri.localhost/loading.html"), origin));
        assert!(!close_needs_flush(false, Some("tauri://localhost/error.html"), origin));
        assert!(!close_needs_flush(false, Some("http://127.0.0.1:9999/"), origin));
        assert!(!close_needs_flush(false, Some("http://127.0.0.1:8188/"), None));
        assert!(!close_needs_flush(false, None, origin));
    }

    #[test]
    fn only_the_editor_is_asked_to_save_before_an_update() {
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
