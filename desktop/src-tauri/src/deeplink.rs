//! `bionodulo://` links: kept until the editor asks for them.
//!
//! The editor cannot listen to Tauri events (its origin is granted commands
//! only), and a link can arrive before there is an editor at all: at a cold
//! start, on the loading page, on the error page. So a link is validated,
//! kept here, and handed out once by the `take_pending_deep_link` command,
//! which the editor calls when it mounts, when its window gets the focus and
//! when the shell raises [`EDITOR_EVENT`] in the page.

use std::sync::Mutex;

use tauri::{AppHandle, Manager};

use crate::security::validated_deep_link;

/// The DOM event raised in the editor when a link is waiting for it.
pub const EDITOR_EVENT: &str = "bionodulo:deep-link";

/// The newest link nobody has taken yet.
pub struct PendingLink(Mutex<Option<String>>);

impl PendingLink {
    pub const fn new() -> Self {
        PendingLink(Mutex::new(None))
    }

    /// Keep `raw` when it is a link this app answers; it replaces a link that
    /// was still waiting. The raw text is never kept, only the validated link.
    pub fn stash(&self, raw: &str) -> bool {
        match validated_deep_link(raw) {
            Some(link) => {
                *self.0.lock().unwrap() = Some(link);
                true
            }
            None => false,
        }
    }

    /// The waiting link, handed out once.
    pub fn take(&self) -> Option<String> {
        self.0.lock().unwrap().take()
    }
}

static PENDING: PendingLink = PendingLink::new();

/// A link the app was started with, before any window exists.
pub fn receive_at_start(raw: &str) {
    if !PENDING.stash(raw) {
        log::warn!("[deeplink] dropped unrecognized link: {raw}");
    }
}

/// A link that arrived while the app runs: keep it, tell the editor if it is
/// showing, and bring the window forward.
pub fn receive(app: &AppHandle, raw: &str) {
    if PENDING.stash(raw) {
        crate::notify_editor(app, EDITOR_EVENT, serde_json::Value::Null);
    } else {
        log::warn!("[deeplink] dropped unrecognized link: {raw}");
    }
    focus_main(app);
}

/// The link waiting for the editor, if any; it is gone afterwards.
pub fn take_pending() -> Option<String> {
    PENDING.take()
}

/// Links for a running app, on every platform: macOS delivers them as an
/// `open-url` event, and on Windows and Linux the single-instance plugin
/// passes the second launch's argument to the deep-link plugin, which raises
/// the same event. Handling the second launch's arguments as well would
/// deliver every link twice.
#[cfg(desktop)]
pub fn setup_runtime_deep_link(app: &AppHandle) {
    use tauri_plugin_deep_link::DeepLinkExt;
    let handle = app.clone();
    app.deep_link().on_open_url(move |event| {
        for url in event.urls() {
            receive(&handle, url.as_str());
        }
    });
}

fn focus_main(app: &AppHandle) {
    if let Some(win) = app.get_webview_window(crate::main_window::LABEL) {
        let _ = win.unminimize();
        let _ = win.set_focus();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_link_is_handed_out_once() {
        let pending = PendingLink::new();
        assert_eq!(pending.take(), None);
        assert!(pending.stash("bionodulo://open?w=wf-1&i=tok"));
        assert_eq!(pending.take().as_deref(), Some("bionodulo://open?w=wf-1&i=tok"));
        assert_eq!(pending.take(), None);
    }

    #[test]
    fn the_newest_link_replaces_one_still_waiting() {
        let pending = PendingLink::new();
        assert!(pending.stash("bionodulo://open?w=first"));
        assert!(pending.stash("bionodulo://open?w=second"));
        assert_eq!(pending.take().as_deref(), Some("bionodulo://open?w=second"));
        assert_eq!(pending.take(), None);
    }

    #[test]
    fn the_same_link_delivered_twice_is_one_link() {
        let pending = PendingLink::new();
        assert!(pending.stash("bionodulo://open?w=wf-1"));
        assert!(pending.stash("bionodulo://open?w=wf-1"));
        assert!(pending.take().is_some());
        assert_eq!(pending.take(), None);
    }

    #[test]
    fn a_link_that_is_not_ours_is_not_kept_and_leaves_a_waiting_one() {
        let pending = PendingLink::new();
        for raw in ["bionodulo://desktop-auth?code=abc", "https://open/?x=1", "--flag", ""] {
            assert!(!pending.stash(raw), "{raw}");
        }
        assert_eq!(pending.take(), None);

        assert!(pending.stash("bionodulo://open?w=kept"));
        assert!(!pending.stash("bionodulo://evil?x=1"));
        assert_eq!(pending.take().as_deref(), Some("bionodulo://open?w=kept"));
    }
}
