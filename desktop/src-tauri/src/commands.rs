use serde_json::Value;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_opener::OpenerExt;

use crate::supervisor::{PythonStatus, StartupState, Supervisor};
use crate::{failure, paths, provision, settings};

#[tauri::command]
pub fn get_paths(app: AppHandle) -> Value {
    // Under WSL the workspace lives on ext4 inside the distribution, so the
    // Windows-visible path is a \\wsl.localhost share rather than a drive
    // path. Without this the user has no way to open their own results.
    let workspace: Value = if crate::wsl_mode_enabled(&app) {
        Value::String(crate::wsl::windows_share_path(&crate::wsl::linux_workspace()))
    } else {
        serde_json::json!(paths::workspace_path(&app))
    };
    serde_json::json!({
        "userData": paths::data_root(&app),
        "workspace": workspace,
        "venv": paths::venv_path(&app),
        "logs": paths::logs_path(&app),
        "temp": std::env::temp_dir(),
        "downloads": app.path().download_dir().ok(),
    })
}

#[tauri::command]
pub fn set_setting(app: AppHandle, key: String, value: Value) -> bool {
    settings::set_checked(&app, &key, value)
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

/// Reinstall the backend's packages, then start again. Offered when the
/// backend stopped because a module was missing.
#[tauri::command]
pub async fn repair_environment(app: AppHandle) -> Result<(), String> {
    let sup = app.state::<Supervisor>();
    if sup.status() == PythonStatus::Starting {
        return Err("BioNodulo is already starting.".into());
    }
    // The packages cannot be replaced while the interpreter has them open.
    sup.stop().await?;
    sup.clear_failure(&app);
    sup.progress(&app, "check_env", "Repairing the Python environment…", false);
    crate::show_local_page(&app, "loading.html");
    tauri::async_runtime::spawn(async move {
        let venv = paths::venv_path(&app);
        let repaired = if paths::venv_python(&venv).exists() {
            provision::update_dependencies(&app).await
        } else {
            provision::setup(&app).await
        };
        match repaired {
            Ok(()) => crate::start_backend_and_load(&app).await,
            Err(e) => crate::show_startup_failure(
                &app,
                &format!("The Python environment could not be repaired: {e}"),
            ),
        }
    });
    Ok(())
}

/// Everything a bug report about a failed start needs, with the user's home
/// directory replaced by `~` so it can be pasted publicly.
#[tauri::command]
pub fn get_diagnostics(app: AppHandle, sup: State<'_, Supervisor>) -> String {
    let mut state = sup.startup_state();
    state.recent_log.clear();
    let mut out = provision::diagnostics(&app);
    out.push_str(&format!("\n  logs:    {}", paths::logs_path(&app).display()));
    out.push_str("\n\nStartup state:\n");
    out.push_str(&serde_json::to_string_pretty(&state).unwrap_or_default());
    out.push_str("\n\nLast backend output:\n");
    out.push_str(&sup.log_tail(200).join("\n"));
    match app.path().home_dir() {
        Ok(home) => failure::redact_home(&out, &home.to_string_lossy()),
        Err(_) => out,
    }
}

#[tauri::command]
pub async fn update_dependencies(app: AppHandle) -> Result<Value, String> {
    provision::update_dependencies(&app).await?;
    Ok(serde_json::json!({ "success": true }))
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

#[tauri::command]
pub fn open_external(app: AppHandle, url: String) -> bool {
    let lower = url.to_ascii_lowercase();
    if lower.starts_with("https:")
        || lower.starts_with("http:")
        || lower.starts_with("mailto:")
        || lower.starts_with("bionodulo:")
    {
        let _ = app.opener().open_url(url, None::<&str>);
        true
    } else {
        log::warn!("[ipc] refused open_external for {url}");
        false
    }
}

#[tauri::command]
pub fn open_in_window(app: AppHandle, url: String, title: String) {
    use tauri::WebviewWindowBuilder;
    // Unique-enough label: timestamp in milliseconds.
    let ts = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    let label = format!("view-{ts}");
    let parsed = match url.parse::<tauri::Url>() {
        Ok(u) => u,
        Err(e) => {
            log::warn!("[ipc] open_in_window: bad URL {url:?}: {e}");
            return;
        }
    };
    let _ = WebviewWindowBuilder::new(&app, &label, tauri::WebviewUrl::External(parsed))
        .title(&title)
        .inner_size(1200.0, 800.0)
        .on_navigation(|u| {
            crate::security::is_allowed_navigation(
                u.as_str(),
                crate::backend_origin_opt().as_deref(),
            )
        })
        .build();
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
        });
    }

    let readiness = crate::wsl::runtime::readiness().await;
    serde_json::json!({
        "supported": true,
        "requiresWsl": true,
        "enabled": enabled,
        "state": readiness.state_key(),
        "message": readiness.message(),
        "userFixable": readiness.user_fixable(),
    })
}

/// Provision the private WSL2 distribution and install the engine into it.
#[tauri::command]
pub async fn setup_local_execution(app: AppHandle) -> Result<(), String> {
    if !cfg!(windows) {
        return Err("Local execution needs no setup on this platform.".into());
    }
    let data = paths::data_root(&app);
    let backend = paths::backend_path(&app);

    let notify = |app: &AppHandle, message: &str| {
        let _ = tauri::Emitter::emit(
            app,
            "setup:progress",
            provision::SetupProgress {
                phase: "wsl".into(),
                message: message.into(),
                fraction: None,
            },
        );
    };

    let handle = app.clone();
    crate::wsl::runtime::provision(&data, |m| notify(&handle, m)).await?;
    let handle = app.clone();
    crate::wsl::runtime::install_backend(&backend, |m| notify(&handle, m)).await?;

    // Only recorded once both steps succeeded: a half-provisioned distribution
    // that the app believes is ready fails every run instead of offering setup.
    settings::set_internal(&app, "localExecution", Value::Bool(true));
    Ok(())
}

/// Remove the private distribution so setup can be retried from scratch.
#[tauri::command]
pub async fn reset_local_execution(app: AppHandle) -> Result<(), String> {
    settings::set_internal(&app, "localExecution", Value::Bool(false));
    if !cfg!(windows) {
        return Ok(());
    }
    crate::wsl::runtime::unregister().await
}

/// Whether a newer release is published, without downloading it.
///
/// The updater plugin, its signing key and the signed `latest.json` feed have
/// been configured since the Tauri migration, but nothing ever asked it a
/// question -- so the app shipped with a working auto-updater that never
/// updated anything. This is the missing call.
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

/// Download and install the pending update, then restart into it.
///
/// Signature verification is the plugin's job and is not optional: the feed is
/// signed with the minisign key baked into tauri.conf.json, so a tampered or
/// substituted artifact fails here rather than being installed.
#[tauri::command]
pub async fn install_update(app: AppHandle) -> Result<(), String> {
    #[cfg(desktop)]
    {
        use tauri_plugin_updater::UpdaterExt;
        let updater = app.updater().map_err(|e| e.to_string())?;
        let update = updater
            .check()
            .await
            .map_err(|e| e.to_string())?
            .ok_or_else(|| "No update is available.".to_string())?;

        update
            .download_and_install(|_chunk, _total| {}, || {})
            .await
            .map_err(|e| format!("Could not install the update: {e}"))?;

        // The backend is a child process; restarting the app replaces it too.
        app.restart();
    }
    #[cfg(not(desktop))]
    {
        let _ = &app;
        Err("Updates are only available in the desktop app.".into())
    }
}
