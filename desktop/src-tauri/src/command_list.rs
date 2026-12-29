// The one list of commands the shell answers.
//
// `build.rs` includes this file and declares the list as the application's
// access-control manifest, so Tauri generates a permission `allow-<name>` for
// each (underscores written as dashes) and refuses a command no capability
// grants. `lib.rs` registers its handlers from the same list, so a command
// cannot be registered without being under the access control, or be granted
// without existing. Which page may call which command is decided in
// `capabilities/`: `default.json` for the bundled pages, `spa.json` for the
// editor.
//
// Plain comments only: `include!` does not accept inner documentation.

/// Hands the command names to the macro `$then`.
macro_rules! with_app_commands {
    ($then:ident) => {
        $then! {
            // Bundled pages (first run, loading, error).
            run_setup,
            complete_setup,
            get_startup_state,
            get_python_logs,
            retry_start,
            repair_environment,
            get_diagnostics,
            show_logs,
            setup_local_execution,
            reset_local_execution,
            // Bundled pages and the editor.
            get_local_execution_status,
            // The editor.
            get_desktop_info,
            check_for_update,
            request_update_install,
            take_pending_deep_link,
            open_external,
            open_in_window,
            open_local_execution_setup,
            reveal_path,
        }
    };
}

macro_rules! command_names {
    ($($name:ident),* $(,)?) => {
        &[$(stringify!($name)),*]
    };
}

/// Every command the shell registers, by the name a page invokes it with.
pub const APP_COMMANDS: &[&str] = with_app_commands!(command_names);
