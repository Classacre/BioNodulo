//! Quit on macOS. The menu, the Dock, Cmd+Q and the end of the session do not
//! close a window. They ask the application whether it may terminate, and the
//! window library (tao) has no answer to that: the process would end where it
//! stands, with its backend still running. This module gives the answer.

use std::ffi::{c_char, c_void};
use std::sync::OnceLock;

use objc2::runtime::{AnyClass, AnyObject, Bool, Imp, Sel};
use objc2::{class, ffi, msg_send, sel};
use tauri::AppHandle;

use crate::leaving;

/// `NSApplicationTerminateReply`.
const TERMINATE_CANCEL: usize = 0;
const TERMINATE_LATER: usize = 2;
/// `kAEQuitReason`, which only the system's own request to quit carries: it
/// ends the session, restarts or shuts down.
const QUIT_REASON: u32 = u32::from_be_bytes(*b"why?");

static APP: OnceLock<AppHandle> = OnceLock::new();

/// Answer for the application from now on. Call it on the main thread, once
/// the application runs.
pub fn answer_for(app: &AppHandle) {
    let _ = APP.set(app.clone());
    type ShouldTerminate = extern "C-unwind" fn(&AnyObject, Sel, *mut AnyObject) -> usize;
    let answer: ShouldTerminate = should_terminate;
    // SAFETY: on the main thread, with objects the application owns. The
    // method has the signature its type encoding names: an NSUInteger from an
    // object, a selector and an object.
    unsafe {
        let application: *mut AnyObject = msg_send![class!(NSApplication), sharedApplication];
        let delegate: *mut AnyObject = msg_send![application, delegate];
        let Some(object) = delegate.as_ref() else {
            log::error!("[leaving] the application has no delegate: Quit does not stop the backend first");
            return;
        };
        let class: *const AnyClass = object.class();
        let added = ffi::class_addMethod(
            class.cast_mut(),
            sel!(applicationShouldTerminate:),
            std::mem::transmute::<ShouldTerminate, Imp>(answer),
            b"Q@:@\0".as_ptr().cast::<c_char>(),
        );
        if !added.as_bool() {
            log::error!("[leaving] the window library answers Quit itself now: see macos_quit.rs");
            return;
        }
        // An application asks its delegate what it answers when it gets it.
        let () = msg_send![application, setDelegate: std::ptr::null_mut::<AnyObject>()];
        let () = msg_send![application, setDelegate: delegate];
    }
}

extern "C-unwind" fn should_terminate(_: &AnyObject, _: Sel, _: *mut AnyObject) -> usize {
    let Some(app) = APP.get() else {
        return TERMINATE_CANCEL;
    };
    if session_ends() {
        // "Cancel" would stop the whole computer from logging out.
        leaving::end_with_the_session(app, || on_the_main_queue(terminate_now));
        return TERMINATE_LATER;
    }
    // The way out ends the process itself, after the question and the save.
    leaving::ask_to_leave(app);
    TERMINATE_CANCEL
}

/// Whether the request that is being handled comes from the system at the end
/// of the session.
fn session_ends() -> bool {
    // SAFETY: on the main thread, while the request is handled; both getters
    // may answer nil, and a message to nil answers nil.
    unsafe {
        let manager: *mut AnyObject = msg_send![class!(NSAppleEventManager), sharedAppleEventManager];
        let event: *mut AnyObject = msg_send![manager, currentAppleEvent];
        if event.is_null() {
            return false;
        }
        let reason: *mut AnyObject = msg_send![event, attributeDescriptorForKeyword: QUIT_REASON];
        !reason.is_null()
    }
}

extern "C" fn terminate_now(_: *mut c_void) {
    // SAFETY: on the main queue, that is on the main thread.
    unsafe {
        let application: *mut AnyObject = msg_send![class!(NSApplication), sharedApplication];
        let () = msg_send![application, replyToApplicationShouldTerminate: Bool::YES];
    }
}

/// Run `work` on the main thread through the system's own queue. Not through
/// Tauri: that would run it inside the window library's event handler, which
/// the reply above enters again when the application terminates.
fn on_the_main_queue(work: extern "C" fn(*mut c_void)) {
    extern "C" {
        static _dispatch_main_q: c_void;
        fn dispatch_async_f(queue: *const c_void, context: *mut c_void, work: extern "C" fn(*mut c_void));
    }
    // SAFETY: the main queue exists for as long as the process, and `work`
    // takes no context.
    unsafe { dispatch_async_f(std::ptr::addr_of!(_dispatch_main_q), std::ptr::null_mut(), work) };
}

/// While a dialog is open over a window, macOS refuses to quit and to end the
/// session without asking the application at all, unless the dialog's window
/// says otherwise. Call it on the main thread once the dialog shows.
pub fn let_the_session_end_over_dialogs() {
    // SAFETY: on the main thread, with the application's own list of windows.
    unsafe {
        let application: *mut AnyObject = msg_send![class!(NSApplication), sharedApplication];
        let windows: *mut AnyObject = msg_send![application, windows];
        let count: usize = msg_send![windows, count];
        for index in 0..count {
            let window: *mut AnyObject = msg_send![windows, objectAtIndex: index];
            let is_dialog: Bool = msg_send![window, isSheet];
            if is_dialog.as_bool() {
                let () = msg_send![window, setPreventsApplicationTerminationWhenModal: Bool::NO];
            }
        }
    }
}
