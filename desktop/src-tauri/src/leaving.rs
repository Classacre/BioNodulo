//! The way out of the app. It is the same from every side, so that no way of
//! leaving forgets a part of it: ask first when a file is edited and not saved
//! or a workflow runs on this computer, let the editor save, close the windows, stop the backend and
//! everything it started, end.
//!
//! | who leaves | how it gets here | asks |
//! | --- | --- | --- |
//! | the window is closed | `CloseRequested` ([`crate::main_window`]) | yes |
//! | Quit on macOS: menu, Dock, Cmd+Q | `applicationShouldTerminate:` ([`crate::macos_quit`]) | yes |
//! | macOS ends the session | the same, with a reason | no |
//! | Windows ends the session | `RunEvent::Exit` alone: the system does not wait | no |
//! | SIGTERM or SIGINT | [`listen_for_signals`] | no |
//! | an update | asks and saves itself (`commands::install_update`) | itself |
//!
//! When this process is gone without any of them, nothing here runs: then the
//! job object ends the backend on Windows, and on macOS and Linux it ends
//! itself (`Launch::watches_stdin` in [`crate::supervisor`]).

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Mutex;
use std::time::Duration;

use tauri::{AppHandle, ExitRequestApi, Manager};

use crate::supervisor::Supervisor;
use crate::{commands, deeplink, main_window};

/// The longest a stop may hold up the end of the process. The supervisor ends
/// a backend by force before that.
const STOP_AT_THE_LATEST: Duration = Duration::from_secs(15);

/// How far leaving has come.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Stage {
    /// Nobody is leaving.
    Staying,
    /// The person wants to leave, and may be reading the question about it.
    Asking,
    /// Decided: the editor saves and the windows close.
    Closing,
}

/// Which of several calls to leave goes on, when they come one over the other,
/// and whether the app is wanted again after it.
struct Leave {
    stage: Mutex<Stage>,
    wanted_again: AtomicBool,
}

impl Leave {
    const fn new() -> Self {
        Leave { stage: Mutex::new(Stage::Staying), wanted_again: AtomicBool::new(false) }
    }

    /// The person wants to leave. Not twice at a time: a second click on the
    /// close button does not ask a second time.
    fn ask(&self) -> bool {
        let mut stage = self.stage.lock().unwrap();
        let first = *stage == Stage::Staying;
        if first {
            *stage = Stage::Asking;
        }
        first
    }

    /// The answer was to stay.
    fn stay(&self) {
        let mut stage = self.stage.lock().unwrap();
        if *stage == Stage::Asking {
            *stage = Stage::Staying;
        }
    }

    /// Leave now, whether or not somebody is still being asked. Answers
    /// whether this call decided it.
    fn decide(&self) -> bool {
        let mut stage = self.stage.lock().unwrap();
        let first = *stage != Stage::Closing;
        *stage = Stage::Closing;
        first
    }

    fn decided(&self) -> bool {
        *self.stage.lock().unwrap() == Stage::Closing
    }

    /// The person starts the app while it runs. Answers whether it is on its
    /// way out, and then has to open again once it has ended. While nobody is
    /// leaving this asks for nothing, also when there is no window yet: a
    /// second double-click during the start finds none.
    fn started_once_more(&self) -> bool {
        let leaving = self.decided();
        if leaving {
            self.wanted_again.store(true, Ordering::SeqCst);
        }
        leaving
    }

    fn opens_again(&self) -> bool {
        self.wanted_again.load(Ordering::SeqCst)
    }
}

static LEAVE: Leave = Leave::new();
/// Set once the exit has been put off to stop the backend, so that the exit
/// that follows the stop is let through.
static STOPPING: AtomicBool = AtomicBool::new(false);

/// Whether leaving is decided, so that a window may close.
pub fn decided() -> bool {
    LEAVE.decided()
}

/// The person closes the window or quits: ask if something would be lost, then go.
pub fn ask_to_leave(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        if !LEAVE.ask() {
            return;
        }
        if !commands::may_drop_unsaved_file(&app).await || !commands::may_stop_local_runs(&app).await {
            LEAVE.stay();
            return;
        }
        // The system may have ended the session over the open question.
        if LEAVE.decide() {
            save_and_close(&app).await;
        }
    });
}

/// Leave without a question: the system or another program has decided.
#[cfg(unix)]
fn leave_unasked(app: &AppHandle) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        if LEAVE.decide() {
            save_and_close(&app).await;
        }
    });
}

async fn save_and_close(app: &AppHandle) {
    main_window::let_editor_save(app).await;
    // The last window to go requests the exit.
    match app.get_webview_window(main_window::LABEL) {
        Some(window) if window.close().is_ok() => {}
        _ => app.exit(0),
    }
}

/// The main window is gone. The windows opened beside it (a report, a picture)
/// go with it: left open, one would keep an app running that shows no editor.
pub fn close_other_windows(app: &AppHandle) {
    for (label, window) in app.webview_windows() {
        if label != main_window::LABEL {
            let _ = window.destroy();
        }
    }
}

/// The last window is gone, or the app ends itself: put the exit off until the
/// backend has stopped.
pub fn exit_requested(app: &AppHandle, api: &ExitRequestApi) {
    // `exit(0)` below raises this event again. Without the latch the handler
    // would put off its own exit for ever: the window closed, the process kept
    // running, and every later start handed over to it and ended itself.
    if STOPPING.swap(true, Ordering::SeqCst) {
        return;
    }
    LEAVE.decide();
    api.prevent_exit();
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let _ = app.state::<Supervisor>().stop().await;
        app.exit(0);
    });
}

/// The process ends when this returns. On the usual way everything is done by
/// now; when Windows ends the session this is the first and only thing the app
/// hears, and it may not take long.
pub fn ending(app: &AppHandle) {
    if LEAVE.decide() {
        main_window::save_without_waiting(app);
    }
    tauri::async_runtime::block_on(stop_in_time(app));
    if LEAVE.opens_again() {
        start_again(app);
    }
}

async fn stop_in_time(app: &AppHandle) {
    let supervisor = app.state::<Supervisor>();
    if tokio::time::timeout(STOP_AT_THE_LATEST, supervisor.stop()).await.is_err() {
        log::error!("[leaving] the backend did not stop within {} s", STOP_AT_THE_LATEST.as_secs());
    }
}

/// macOS ends the session and waits for `done`: save and stop, without closing
/// a window or asking.
#[cfg(target_os = "macos")]
pub fn end_with_the_session(app: &AppHandle, done: impl FnOnce() + Send + 'static) {
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        if LEAVE.decide() {
            main_window::let_editor_save(&app).await;
        }
        stop_in_time(&app).await;
        done();
    });
}

/// Another start of the app, or a link: show the window, if it is there yet.
/// Once leaving is decided it is on its way out, or gone while the backend stops.
/// The start that called has already handed over and ended itself, so this
/// process opens the app again when it ends.
pub fn show_app(app: &AppHandle) {
    if LEAVE.started_once_more() {
        log::info!("[leaving] started again while closing; the app opens again when it has closed");
        return;
    }
    if let Some(window) = app.get_webview_window(main_window::LABEL) {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

/// Start the app anew, with the link nobody has taken yet. This process no
/// longer counts as the running one: the single-instance plugin has let go
/// before `RunEvent::Exit` reaches the app.
fn start_again(app: &AppHandle) {
    let started = tauri::process::current_binary(&app.env())
        .and_then(|program| std::process::Command::new(program).args(deeplink::take_pending()).spawn());
    if let Err(error) = started {
        log::error!("[leaving] could not open the app again: {error}");
    }
}

/// A desktop session that ends, a service manager and a terminal end a program
/// with a signal, which would otherwise end it where it stands.
#[cfg(unix)]
pub fn listen_for_signals(app: &AppHandle) {
    use tokio::signal::unix::{signal, SignalKind};
    let app = app.clone();
    tauri::async_runtime::spawn(async move {
        let (Ok(mut terminate), Ok(mut interrupt)) =
            (signal(SignalKind::terminate()), signal(SignalKind::interrupt()))
        else {
            log::warn!("[leaving] cannot listen for signals");
            return;
        };
        tokio::select! {
            _ = terminate.recv() => {}
            _ = interrupt.recv() => {}
        }
        leave_unasked(&app);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_second_click_does_not_ask_twice() {
        let leave = Leave::new();
        assert!(leave.ask());
        assert!(!leave.ask(), "the question is still open");
        leave.stay();
        assert!(leave.ask(), "after 'Keep open' the next click asks again");
        assert!(!leave.decided());
    }

    #[test]
    fn the_end_of_the_session_does_not_wait_for_an_answer() {
        let leave = Leave::new();
        assert!(leave.ask());
        assert!(leave.decide(), "decided over the open question");
        assert!(leave.decided());
        // The answers that come too late change nothing and start nothing.
        leave.stay();
        assert!(leave.decided());
        assert!(!leave.decide());
        assert!(!leave.ask());
    }

    #[test]
    fn only_a_start_while_the_app_is_closing_opens_it_again() {
        let leave = Leave::new();
        // Two quick double-clicks: the second start arrives before the window
        // of the first is there.
        assert!(!leave.started_once_more());
        assert!(leave.ask());
        assert!(!leave.started_once_more(), "the question is open, the window is there");
        assert!(leave.decide());
        assert!(!leave.opens_again(), "closed later on, the app stays closed");

        assert!(leave.started_once_more());
        assert!(leave.opens_again());
    }
}
