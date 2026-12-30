use serde::Serialize;
use std::collections::VecDeque;
use std::path::Path;
use std::process::Stdio;
use std::sync::Arc;
use tauri::{AppHandle, Emitter};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::process::Command;
use tokio::sync::Mutex;

use crate::{download, paths, wsl};

const PYTHON_VERSION: &str = "3.12";

/// How much stderr to quote back in a failure. Enough to carry a resolver
/// error and its context; not so much that the dialog becomes a log file.
const STDERR_TAIL_LINES: usize = 12;

/// The event a setup step is announced with: the pages' headline and progress
/// bar follow these and nothing else.
pub const PHASE_EVENT: &str = "setup:phase";
/// The event that carries one line a tool printed: the pages' log pane.
pub const LOG_EVENT: &str = "setup:log";

#[derive(Serialize, Clone, Debug, PartialEq)]
pub struct PhaseEvent {
    /// Stable name of the step (`venv`, `deps`, `verify`, `done`, or a
    /// [`wsl::SetupPhase`] id).
    pub id: String,
    pub label: String,
    /// How much of the whole setup is done, when the step can say.
    pub fraction: Option<f64>,
}

#[derive(Serialize, Clone, Debug, PartialEq)]
pub struct LogEvent {
    pub line: String,
}

/// A tool's line as the pages get it. uv and pip print the index addresses
/// they install from, and a private index carries its credentials in the
/// address.
pub fn log_event(line: &str) -> LogEvent {
    LogEvent { line: crate::log_mask::mask_secrets(line).into_owned() }
}

/// A step of local-execution setup as the pages get it, placed on the bar by
/// the phase's share of the whole.
pub fn wsl_phase_event(phase: wsl::SetupPhase, label: &str, within: f64) -> PhaseEvent {
    PhaseEvent {
        id: phase.id().to_string(),
        label: label.to_string(),
        fraction: Some(phase.fraction(within)),
    }
}

fn phase(app: &AppHandle, id: &str, label: &str, fraction: Option<f64>) {
    let _ = app.emit(PHASE_EVENT, PhaseEvent { id: id.to_string(), label: label.to_string(), fraction });
}

fn log_line(app: &AppHandle, line: &str) {
    let _ = app.emit(LOG_EVENT, log_event(line));
}

/// Pass what local-execution setup reports on to the pages.
pub fn report_wsl(app: &AppHandle, event: wsl::SetupEvent<'_>) {
    match event {
        wsl::SetupEvent::Phase { phase, label, within } => {
            let _ = app.emit(PHASE_EVENT, wsl_phase_event(phase, label, within));
        }
        wsl::SetupEvent::Log(line) => log_line(app, line),
    }
}

/// The file in an environment that says which dependency set it holds.
const STAMP_FILE: &str = ".bionodulo-stamp";

/// The dependency set the bundled backend asks for: its `pyproject.toml`
/// together with the app version. The backend is installed editable from the
/// install directory, so an app update replaces the code in place while the
/// environment keeps the packages of the version before; an environment whose
/// stamp differs is brought up to date before the backend starts.
pub fn deps_stamp(backend_dir: &Path) -> Result<String, String> {
    let manifest = backend_dir.join("pyproject.toml");
    let bytes = std::fs::read(&manifest).map_err(|e| format!("cannot read {}: {e}", manifest.display()))?;
    Ok(stamp_of(&bytes, env!("CARGO_PKG_VERSION")))
}

pub fn stamp_of(manifest: &[u8], app_version: &str) -> String {
    let mut bytes = manifest.to_vec();
    // Keeps the end of the manifest and the start of the version apart.
    bytes.push(0);
    bytes.extend_from_slice(app_version.as_bytes());
    download::sha256_hex(&bytes)
}

/// The stamp the native venv carries; `None` for a venv built by a version
/// that wrote none, or one whose last install did not finish.
pub fn installed_stamp(venv: &Path) -> Option<String> {
    let text = std::fs::read_to_string(venv.join(STAMP_FILE)).ok()?;
    let stamp = text.trim();
    (!stamp.is_empty()).then(|| stamp.to_string())
}

fn write_stamp(venv: &Path, stamp: &str) -> Result<(), String> {
    let file = venv.join(STAMP_FILE);
    std::fs::write(&file, stamp).map_err(|e| format!("cannot write {}: {e}", file.display()))
}

/// Which runtime the backend is about to start in, as far as it was checked.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Runtime {
    /// The venv on this computer.
    Native(NativeVenv),
    /// The venv inside the WSL distribution, which was found ready.
    Distribution,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum NativeVenv {
    /// No interpreter: local execution ran in the distribution so far, or the
    /// folder was removed.
    Missing,
    /// It cannot start, or belongs to another installation.
    Unusable,
    Usable,
}

/// What has to happen before the backend is spawned.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum BeforeStart {
    Start,
    /// The environment holds another dependency set than the bundled backend
    /// asks for (or does not say): install, then record the new stamp.
    UpdateComponents,
    /// Build the native venv from nothing.
    BuildEnvironment,
}

pub fn before_start(runtime: Runtime, installed_stamp: Option<&str>, bundled_stamp: &str) -> BeforeStart {
    match runtime {
        Runtime::Native(NativeVenv::Missing | NativeVenv::Unusable) => BeforeStart::BuildEnvironment,
        _ if installed_stamp == Some(bundled_stamp) => BeforeStart::Start,
        _ => BeforeStart::UpdateComponents,
    }
}

/// First run and "Run setup again": make the native environment whole,
/// whatever state it is in.
pub async fn setup(app: &AppHandle) -> Result<(), String> {
    let venv = paths::venv_path(app);
    let usable = paths::venv_python(&venv).exists() && paths::venv_is_usable(app, &venv);
    finish(app, install(app, usable, false).await, "Environment ready.")
}

/// Build the native environment from nothing. For a caller that has just
/// found it missing or unable to start, so the interpreter is not asked
/// again.
pub async fn rebuild(app: &AppHandle) -> Result<(), String> {
    finish(app, install(app, false, false).await, "Environment ready.")
}

/// "Repair environment": reinstall the packages of an environment that
/// exists.
pub async fn update_dependencies(app: &AppHandle) -> Result<(), String> {
    let venv = paths::venv_path(app);
    if !paths::venv_python(&venv).exists() {
        return Err("Environment not set up yet.".into());
    }
    // Upgrading into an environment whose base interpreter is gone fails in the
    // build step, not here, and reports a path the user never chose. Setup
    // already refuses to use such an environment; this path has to as well.
    let usable = paths::venv_is_usable(app, &venv);
    finish(app, install(app, usable, true).await, "Dependencies up to date.")
}

/// Bring the packages of a venv that was just found usable up to what the
/// bundled backend asks for, after an app update.
pub async fn sync_dependencies(app: &AppHandle) -> Result<(), String> {
    finish(app, install(app, true, true).await, "Dependencies up to date.")
}

/// The file in a kept runtime that says which AppImage it was copied from.
const KEPT_FROM_FILE: &str = ".kept-from";

/// Keep what the environment is built from outside the AppImage, whose folder
/// has another name at each start. Copied once per AppImage; every other
/// installation has its files in one place and needs no copy.
pub async fn keep_appimage_runtime(app: &AppHandle) -> Result<(), String> {
    if paths::appimage_mount().is_none() {
        return Ok(());
    }
    let (mounted, kept) = (paths::resources_root(app), paths::appimage_runtime_path(app));
    let appimage = std::env::var_os("APPIMAGE").unwrap_or_default();
    let identity = appimage_identity(Path::new(&appimage), env!("CARGO_PKG_VERSION"));
    let copied = tauri::async_runtime::spawn_blocking(move || keep_runtime(&mounted, &kept, &identity))
        .await
        .map_err(|e| e.to_string())??;
    if copied {
        log::info!("[provision] copied the runtime of this AppImage into the data folder");
    }
    Ok(())
}

/// What tells one AppImage from another: the version, and the size and time of
/// the file, which change when it is replaced. Not where it is, nor where it is
/// mounted.
fn appimage_identity(file: &Path, app_version: &str) -> String {
    let metadata = std::fs::metadata(file).ok();
    let size = metadata.as_ref().map_or(0, std::fs::Metadata::len);
    let changed = metadata
        .and_then(|m| m.modified().ok())
        .and_then(|t| t.duration_since(std::time::UNIX_EPOCH).ok())
        .map_or(0, |d| d.as_nanos());
    format!("{app_version} {size} {changed}")
}

/// Copy the runtime folders from `mounted` to `kept` unless the copy there
/// came from the same AppImage. The copy gets its name only when it is whole,
/// so one that was cut off is made again. Answers whether it copied.
fn keep_runtime(mounted: &Path, kept: &Path, identity: &str) -> Result<bool, String> {
    if std::fs::read_to_string(kept.join(KEPT_FROM_FILE)).is_ok_and(|from| from == identity) {
        return Ok(false);
    }
    let failed = |e: std::io::Error| {
        format!("Could not copy BioNodulo's Python from the AppImage to \"{}\": {e}", kept.display())
    };
    let unfinished = kept.with_extension("partial");
    for old in [&unfinished, kept] {
        match std::fs::remove_dir_all(old) {
            Err(e) if e.kind() != std::io::ErrorKind::NotFound => return Err(failed(e)),
            _ => {}
        }
    }
    for folder in paths::RUNTIME_FOLDERS {
        copy_folder(&mounted.join(folder), &unfinished.join(folder)).map_err(failed)?;
    }
    std::fs::write(unfinished.join(KEPT_FROM_FILE), identity).map_err(failed)?;
    std::fs::rename(&unfinished, kept).map_err(failed)?;
    Ok(true)
}

/// Copy a folder with its links as links: the interpreter is one file under
/// several names.
fn copy_folder(from: &Path, to: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(to)?;
    for entry in std::fs::read_dir(from)? {
        let entry = entry?;
        let target = to.join(entry.file_name());
        let kind = entry.file_type()?;
        if kind.is_dir() {
            copy_folder(&entry.path(), &target)?;
        } else if kind.is_symlink() {
            #[cfg(unix)]
            std::os::unix::fs::symlink(std::fs::read_link(entry.path())?, &target)?;
            #[cfg(not(unix))]
            std::fs::copy(entry.path(), &target)?;
        } else {
            std::fs::copy(entry.path(), &target)?;
        }
    }
    Ok(())
}

async fn install(app: &AppHandle, venv_usable: bool, upgrade: bool) -> Result<(), String> {
    keep_appimage_runtime(app).await?;
    let venv = paths::venv_path(app);
    let stamp = deps_stamp(&paths::backend_path(app))?;
    if !venv_usable {
        rebuild_venv(app).await?;
    }
    // An install that stops half-way must not leave a stamp that calls the
    // environment complete.
    let _ = std::fs::remove_file(venv.join(STAMP_FILE));
    install_with_recovery(app, upgrade).await?;
    verify(app).await?;
    write_stamp(&venv, &stamp)
}

fn finish(app: &AppHandle, result: Result<(), String>, done: &str) -> Result<(), String> {
    match result {
        Ok(()) => {
            phase(app, "done", done, Some(1.0));
            Ok(())
        }
        Err(e) => {
            let e = format!("{e}\n\n{}", diagnostics(app));
            for line in e.lines().filter(|line| !line.trim().is_empty()) {
                log_line(app, line);
            }
            Err(e)
        }
    }
}

/// What a report of a provisioning failure has to contain to be actionable.
///
/// Three rounds of this bug were spent guessing at facts only the machine had.
/// Which build is installed was assumed twice and wrong at least once; whether
/// the recorded interpreter existed had to be asked for; that a *directory*
/// survived while the interpreter inside it did not was discovered by asking a
/// third time. All of it is one paste away if the app simply says so.
pub(crate) fn diagnostics(app: &AppHandle) -> String {
    let venv = paths::venv_path(app);
    let bundled = paths::embedded_python_exe(&paths::embedded_python_dir(app));
    let mark = |p: &std::path::Path| if p.exists() { "present" } else { "MISSING" };

    let mut out = format!(
        "BioNodulo {} ({})\n  venv:    {}\n  bundled: {} [{}]",
        env!("CARGO_PKG_VERSION"),
        paths::os_key(),
        venv.display(),
        bundled.display(),
        mark(&bundled),
    );
    let short =
        |stamp: Option<String>| stamp.map_or_else(|| "none".to_string(), |s| s.chars().take(12).collect());
    out.push_str(&format!(
        "\n  deps:    installed {}, bundled {}",
        short(installed_stamp(&venv)),
        short(deps_stamp(&paths::backend_path(app)).ok()),
    ));
    let recorded = paths::recorded_interpreters(&venv);
    if recorded.is_empty() {
        out.push_str("\n  recorded: none (no pyvenv.cfg)");
    }
    for path in recorded {
        out.push_str(&format!("\n  recorded: {} [{}]", path.display(), mark(&path)));
    }
    // Stripped before anything runs, but worth naming: a report where one of these is
    // set explains a failure that otherwise looks impossible.
    for key in HOSTILE_TO_INHERIT {
        if let Ok(value) = std::env::var(key) {
            out.push_str(&format!("\n  inherited: {key}={value} (ignored)"));
        }
    }
    out
}

/// Discard whatever environment is there and build a fresh one.
///
/// The usual reason is an upgrade that replaced or moved the interpreter the
/// venv was created from: the venv lives in the user's roaming data directory,
/// which no installer touches, so it outlives the installation it points at.
/// Rebuilding is the only recovery, and doing it here spares the user deleting
/// a directory they have no reason to know exists.
async fn rebuild_venv(app: &AppHandle) -> Result<(), String> {
    let venv = paths::venv_path(app);
    if venv.exists() {
        phase(app, "venv", "Rebuilding the Python environment…", Some(0.05));
        log::warn!("[provision] discarding the venv at {}", venv.display());
        // Not ignored. A removal that quietly fails -- Windows holds a handle
        // on a running interpreter, and antivirus locks files mid-scan --
        // leaves the old `pyvenv.cfg` in place, so the "rebuilt" environment
        // would still name the dead interpreter and fail exactly as before.
        std::fs::remove_dir_all(&venv).map_err(|e| {
            format!(
                "Could not remove the old Python environment at \"{}\": {e}. \
                 Close BioNodulo and delete that folder, then run setup again.",
                venv.display()
            )
        })?;
    } else {
        phase(app, "venv", "Creating the Python environment…", Some(0.1));
    }
    if let Some(parent) = venv.parent() {
        let _ = std::fs::create_dir_all(parent);
    }

    let selector = python_selector(app);
    run_uv(
        app,
        &["venv".into(), venv.to_string_lossy().into_owned(), "--python".into(), selector, "--seed".into()],
    )
    .await
}

/// Which packages uv may take: the newest that come ready-made.
///
/// Without the second pair uv takes the newest version there is, and where that
/// one has no file for this computer it compiles it, which needs a compiler and
/// Rust. That is what the newest cryptography, bcrypt, biopython and argon2 are
/// for an Intel Mac; their last versions with a file for it work as well. The
/// backend itself is a folder and is still built.
const PACKAGE_CHOICE: [&str; 4] = ["--index-strategy", "unsafe-best-match", "--only-binary", ":all:"];

async fn install_requirements(app: &AppHandle, upgrade: bool) -> Result<(), String> {
    phase(
        app,
        "deps",
        if upgrade {
            "Upgrading dependencies…"
        } else {
            "Installing dependencies (this may take a few minutes)…"
        },
        Some(0.3),
    );
    let backend = paths::backend_path(app);
    let mut args: Vec<String> = vec!["pip".into(), "install".into()];
    if upgrade {
        args.push("--upgrade".into());
    }
    args.extend(["-e".into(), backend.to_string_lossy().into_owned()]);
    args.extend(PACKAGE_CHOICE.map(String::from));
    run_uv(app, &args).await
}

/// Install, and if the environment turns out to be dead, rebuild it and retry.
///
/// `venv_is_usable` inspects `pyvenv.cfg` before we get here, so this should
/// not trigger. It exists because that check and uv are two separate readers of
/// the same file, and a user who hits a case where they disagree gets a dead
/// end: an error naming a path they never chose, and no way to recover short of
/// deleting a directory they cannot be expected to find.
///
/// It has earned its place. This class of failure shipped three times, and the
/// third report came from a build where the pre-flight check passed on a venv
/// uv then refused. Load-bearing, not belt-and-braces.
async fn install_with_recovery(app: &AppHandle, upgrade: bool) -> Result<(), String> {
    let Err(err) = install_requirements(app, upgrade).await else {
        return Ok(());
    };
    if !is_dead_environment(&err) {
        return Err(err);
    }
    log::warn!("[provision] environment is unusable, rebuilding and retrying: {err}");
    rebuild_venv(app).await?;
    // Nothing is installed in a freshly built environment, so there is nothing
    // to upgrade.
    let Err(err) = install_requirements(app, false).await else {
        return Ok(());
    };
    if !is_dead_environment(&err) {
        return Err(err);
    }
    // A freshly built environment, from an interpreter this installation ships
    // and has just verified, and uv STILL cannot make a build environment out
    // of it. At that point the fault is not in the venv and rebuilding it again
    // would be superstition, so stop trying to make that step work and stop
    // performing it.
    log::warn!("[provision] build isolation is broken on this machine; installing without it");
    phase(app, "deps", "Retrying without an isolated build environment…", Some(0.6));
    install_without_build_isolation(app).await
}

/// What the build needs present when nothing isolates it.
///
/// A superset of `[build-system] requires`, and it has to be:
/// `hatchling` alone fails an EDITABLE install with `ModuleNotFoundError: No
/// module named 'editables'`, because that is a dependency of hatchling's
/// editable-wheel builder rather than of hatchling itself, and nothing declares
/// it. With build isolation uv resolves it; without isolation, nobody does.
///
/// `build_requirements_cover_the_backend` fails if the declared requirements
/// grow beyond this list.
const BUILD_REQUIREMENTS: [&str; 2] = ["hatchling", "editables"];

/// Install with no temporary build environment at all.
///
/// Every report of this failure has been the same line -- `Failed to create
/// temporary virtualenv` -- from a machine whose venv was correct and whose
/// bundled interpreter was present. Three rounds went into making that step
/// succeed. It cannot fail if it does not happen.
///
/// The cost is that the build backend has to live in the environment itself
/// rather than in a throwaway one, which is why this is the last resort and not
/// the default: it is a slightly dirtier environment, in exchange for an
/// install that completes.
async fn install_without_build_isolation(app: &AppHandle) -> Result<(), String> {
    let mut seed: Vec<String> = vec!["pip".into(), "install".into()];
    seed.extend(BUILD_REQUIREMENTS.iter().map(|s| (*s).to_string()));
    seed.extend(PACKAGE_CHOICE.map(String::from));
    run_uv(app, &seed).await?;

    let backend = paths::backend_path(app).to_string_lossy().into_owned();
    let mut args: Vec<String> =
        vec!["pip".into(), "install".into(), "-e".into(), backend, "--no-build-isolation".into()];
    args.extend(PACKAGE_CHOICE.map(String::from));
    run_uv(app, &args).await
}

/// Whether a failure means the environment's interpreter is gone.
///
/// uv builds each dependency in a *temporary* virtualenv created from the
/// interpreter the target environment records, so an environment that starts
/// perfectly can still be unable to install anything:
///
///     ├─▶ Failed to create temporary virtualenv
///     ╰─▶ Could not find a suitable Python executable for the virtual
///         environment based on the interpreter: …\python-embedded\python.exe
///
/// The same dead base reports itself differently depending on how far uv gets,
/// and which one you see depends on whether the venv's own interpreter still
/// runs. All of these were observed for one cause:
///
///   - it runs           -> uv resolves, then fails building (the report above)
///   - it does not run   -> before resolving, `Failed to inspect Python
///     interpreter from active virtual environment` (uv 0.13) or `No virtual
///     environment found` (uv 0.5)
///   - launched directly -> the Windows stub exits 103 with `No Python at '…'`
///
/// The two that come before resolving are safe to treat as fatal here only
/// because this runs after the venv has been created and confirmed to exist.
/// Reaching them means the environment is there and unusable, which is
/// precisely the case worth rebuilding for.
///
/// Public so `tests/venv_recovery.rs` can hold real uv output against it rather
/// than a copy of these strings, which would pass while the app still failed.
pub fn is_dead_environment(message: &str) -> bool {
    const SIGNATURES: [&str; 5] = [
        "Failed to create temporary virtualenv",
        "Could not find a suitable Python executable",
        "No virtual environment found",
        "Failed to inspect Python interpreter from active virtual environment",
        "No Python at",
    ];
    SIGNATURES.iter().any(|s| message.contains(s))
}

async fn verify(app: &AppHandle) -> Result<(), String> {
    phase(app, "verify", "Verifying the environment…", Some(0.95));
    let venv = paths::venv_path(app);
    let python = paths::venv_python(&venv);
    if !python.exists() {
        return Err(format!("venv interpreter missing after setup: {}", python.display()));
    }
    run_stream(app, python.to_string_lossy().as_ref(), &["-c".into(), wsl::VERIFY_IMPORTS.into()], &[]).await
}

fn python_selector(app: &AppHandle) -> String {
    let embedded = paths::embedded_python_exe(&paths::embedded_python_dir(app));
    if embedded.exists() {
        embedded.to_string_lossy().into_owned()
    } else {
        PYTHON_VERSION.to_string()
    }
}

async fn run_uv(app: &AppHandle, args: &[String]) -> Result<(), String> {
    let uv = paths::uv_exe(app);
    if !uv.exists() {
        return Err(format!("Bundled uv binary not found at \"{}\".", uv.display()));
    }
    let venv = paths::venv_path(app);
    let extra = [
        ("VIRTUAL_ENV", venv.to_string_lossy().into_owned()),
        ("UV_PYTHON_PREFERENCE", "only-system".into()),
        ("UV_NO_PROGRESS", "1".into()),
        // Ignore any uv.toml on the machine. The app's environment is not the
        // user's Python project, and a setting meant for their work should not
        // decide how the bundled backend installs.
        ("UV_NO_CONFIG", "1".into()),
        // A cache of our own, beside the venv it describes. uv caches
        // interpreter metadata keyed by executable path, and this app rebuilds
        // to the SAME path every time; a shared cache therefore carries
        // knowledge of environments belonging to installations that are gone.
        // Costs one re-download after upgrading, and buys a machine whose past
        // cannot reach into this install.
        ("UV_CACHE_DIR", paths::data_root(app).join("uv-cache").to_string_lossy().into_owned()),
    ];
    run_stream(app, uv.to_string_lossy().as_ref(), args, &extra).await
}

/// Inherited variables that lead a Python or uv astray: to another
/// interpreter or library, to another encoding of its output and its files, or
/// away from ending as the app expects. The one list, for every program the
/// shell starts ([`clean_environment`]).
///
/// A user hit a failure naming an interpreter from an installation removed
/// versions ago, on a machine where the venv was correct and the bundled
/// interpreter present -- so something outside both was steering uv. None of
/// these are ours to honour: whatever the user's shell has configured for their
/// own Python work, this install has exactly one interpreter and one
/// environment, and both are decided here.
///
/// The two `MANAGED_PYTHON` switches do worse than redirect: uv refuses to run
/// at all when one of them meets the `UV_PYTHON_PREFERENCE` set in `run_uv`.
///
/// An AppImage sets three of them itself before the app starts, for a Python
/// it does not hold: `PYTHONHOME`, `PYTHONPATH` and `PYTHONDONTWRITEBYTECODE`.
/// With the last one every start would compile every module again.
const HOSTILE_TO_INHERIT: [&str; 16] = [
    "UV_PYTHON",
    "UV_MANAGED_PYTHON",
    "UV_NO_MANAGED_PYTHON",
    "UV_PYTHON_INSTALL_DIR",
    "UV_SYSTEM_PYTHON",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONPLATLIBDIR",
    "PYTHONEXECUTABLE",
    "__PYVENV_LAUNCHER__",
    "PYTHONIOENCODING",
    "PYTHONLEGACYWINDOWSSTDIO",
    "PYTHONLEGACYWINDOWSFSENCODING",
    "PYTHONWARNINGS",
    "PYTHONINSPECT",
    "PYTHONDONTWRITEBYTECODE",
];

/// Makes Python use UTF-8 for its output, its arguments and every file it
/// opens without naming an encoding. On Windows a pipe otherwise takes the
/// code page of the system, and printing a path fails for a person whose name
/// that code page does not hold.
pub(crate) const PYTHON_IN_UTF8: (&str, &str) = ("PYTHONUTF8", "1");

/// Prepare the environment a program of the app starts in: what the computer
/// or an AppImage would tell it about another Python is taken out, and Python
/// works in UTF-8. Call it before the program's own variables are set.
pub(crate) fn clean_environment(cmd: &mut std::process::Command) {
    for key in HOSTILE_TO_INHERIT {
        cmd.env_remove(key);
    }
    cmd.env(PYTHON_IN_UTF8.0, PYTHON_IN_UTF8.1);
    #[cfg(target_os = "linux")]
    if let Some(mount) = paths::appimage_mount() {
        for (key, value) in std::env::vars_os() {
            let Some(value) = value.to_str().filter(|value| value.contains(&mount)) else {
                continue;
            };
            match outside_the_mount(value, &mount) {
                Some(rest) => cmd.env(key, rest),
                None => cmd.env_remove(key),
            };
        }
    }
}

/// A list of folders without those inside the mounted AppImage; `None` when
/// nothing is left. An AppImage puts its own folders in front of `PATH`,
/// `LD_LIBRARY_PATH` and a dozen others for the window. A tool of a workflow
/// must not load the libraries of the window instead of the system's, and an
/// empty entry, which such a list gets when there was none before, would name
/// the folder the tool works in.
#[cfg(any(target_os = "linux", test))]
fn outside_the_mount(value: &str, mount: &str) -> Option<String> {
    let inside = |folder: &str| {
        folder.strip_prefix(mount).is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
    };
    let kept: Vec<&str> = value.split(':').filter(|folder| !folder.is_empty() && !inside(folder)).collect();
    (!kept.is_empty()).then(|| kept.join(":"))
}

async fn run_stream(
    app: &AppHandle,
    exe: &str,
    args: &[String],
    extra_env: &[(&str, String)],
) -> Result<(), String> {
    let mut cmd = Command::new(exe);
    cmd.args(args).stdout(Stdio::piped()).stderr(Stdio::piped());
    clean_environment(cmd.as_std_mut());
    for (k, v) in extra_env {
        cmd.env(k, v);
    }
    #[cfg(windows)]
    cmd.creation_flags(0x0800_0000);
    let mut child = cmd.spawn().map_err(|e| format!("failed to launch {exe}: {e}"))?;

    if let Some(out) = child.stdout.take() {
        let app2 = app.clone();
        tokio::spawn(async move {
            let mut lines = BufReader::new(out).lines();
            while let Ok(Some(l)) = lines.next_line().await {
                let l = l.trim_end();
                if !l.is_empty() {
                    log_line(&app2, l);
                }
            }
        });
    }
    // Kept so the failure message can say WHY. Without this the user gets
    // `"…\uv.exe pip" exited with code Some(1)` and nothing else -- a report
    // nobody can act on, which is exactly what happened.
    let tail = Arc::new(Mutex::new(VecDeque::<String>::new()));
    let mut drained = None;
    if let Some(err) = child.stderr.take() {
        let app2 = app.clone();
        let tail = Arc::clone(&tail);
        drained = Some(tokio::spawn(async move {
            let mut lines = BufReader::new(err).lines();
            while let Ok(Some(l)) = lines.next_line().await {
                let l = l.trim_end();
                if !l.is_empty() {
                    {
                        let mut t = tail.lock().await;
                        // The tail ends up in an error a page shows.
                        t.push_back(crate::log_mask::mask_secrets(l).into_owned());
                        // Bounded: a resolver failure can print thousands of
                        // lines, and the last few are the ones that explain it.
                        while t.len() > STDERR_TAIL_LINES {
                            t.pop_front();
                        }
                    }
                    log_line(&app2, l);
                }
            }
        }));
    }

    let status = child.wait().await.map_err(|e| e.to_string())?;
    if status.success() {
        return Ok(());
    }

    // Wait for the reader before quoting it. `wait()` can return while the
    // pipe still holds buffered output, which would leave the tail empty in
    // exactly the case it exists for. The pipe is closed once the process is
    // gone, so this cannot hang.
    if let Some(handle) = drained {
        let _ = handle.await;
    }

    let lines: Vec<String> = tail.lock().await.iter().cloned().collect();
    Err(format_failure(exe, args, status.code(), &lines))
}

/// Assemble the message a user actually sees when provisioning fails.
///
/// It used to be `"<exe> <args[0]>" exited with code Some(1)` and nothing else.
/// A real report read `"\\?\C:\Program Files\BioNodulo\uv\uv.exe pip" exited
/// with code Some(1)`, which does not say which of several uv invocations ran,
/// what path it was given, or why it failed -- and the reason had already been
/// captured and thrown away.
pub(crate) fn format_failure(
    exe: &str,
    args: &[String],
    code: Option<i32>,
    stderr_tail: &[String],
) -> String {
    let rendered = std::iter::once(exe.to_string())
        .chain(args.iter().cloned())
        .map(|a| if a.contains(' ') { format!("\"{a}\"") } else { a })
        .collect::<Vec<_>>()
        .join(" ");

    let code = match code {
        Some(c) => c.to_string(),
        // Killed by a signal, or by antivirus.
        None => "unknown (terminated by a signal)".to_string(),
    };

    if stderr_tail.is_empty() {
        format!("{rendered} exited with code {code}, and printed nothing to explain why")
    } else {
        format!("{rendered} exited with code {code}:\n{}", stderr_tail.join("\n"))
    }
}

#[cfg(test)]
mod tests {
    use super::{format_failure, is_dead_environment};

    fn args(list: &[&str]) -> Vec<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    /// The message a user actually received, verbatim.
    const REPORTED_FAILURE: &str = concat!(
        r#""\\?\C:\Program Files\BioNodulo\uv\uv.exe" pip install -e "#,
        r#""\\?\C:\Program Files\BioNodulo\bionodulo-backend" "#,
        "--index-strategy unsafe-best-match exited with code 1:\n",
        "Using Python 3.12.8 environment at: ",
        r"C:\Users\nieuw\AppData\Roaming\com.bionodulo.desktop\venv",
        "\n",
        "Resolved 110 packages in 275ms\n",
        "  × Failed to build bionodulo @ ",
        "file:///C:/Program%20Files/BioNodulo/bionodulo-backend\n",
        "  ├─▶ Failed to create temporary virtualenv\n",
        "  ╰─▶ Could not find a suitable Python executable for the virtual ",
        "environment based on the interpreter: ",
        r"C:\Users\nieuw\AppData\Local\BioNodulo\python-embedded\python.exe",
    );

    /// The fallback install puts the build backend in the environment itself,
    /// so everything the package declares has to be in that list. If one is
    /// added to `pyproject.toml` and not here, the fallback fails on a missing
    /// backend at the exact moment it is the last thing standing between the
    /// user and a broken install.
    ///
    /// Coverage, not equality: the list is deliberately larger than what is
    /// declared, because an editable build also needs `editables` and nothing
    /// declares that.
    #[test]
    fn build_requirements_cover_the_backend() {
        let pyproject = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../pyproject.toml");
        let text = std::fs::read_to_string(&pyproject)
            .unwrap_or_else(|e| panic!("cannot read {}: {e}", pyproject.display()));

        let requires = text
            .split("[build-system]")
            .nth(1)
            .and_then(|s| s.split("requires").nth(1))
            .and_then(|s| s.split('[').nth(1))
            .and_then(|s| s.split(']').next())
            .expect("no [build-system] requires in pyproject.toml");

        let declared: Vec<String> = requires
            .split(',')
            .map(|s| s.trim().trim_matches(['"', '\'']).to_string())
            .filter(|s| !s.is_empty())
            .collect();

        assert!(!declared.is_empty(), "parsed no requirements at all");
        for requirement in &declared {
            let name = requirement.split(['>', '<', '=', '!', '~', '[', ' ']).next().unwrap_or(requirement);
            assert!(
                super::BUILD_REQUIREMENTS.contains(&name),
                "the backend declares {name:?} but the fallback install seeds only {:?}",
                super::BUILD_REQUIREMENTS
            );
        }
    }

    /// `run_uv` sets `UV_PYTHON_PREFERENCE`, and uv exits with an error when
    /// either switch is set beside it, so someone who set one for their own
    /// work would lose the app's setup.
    #[test]
    fn a_managed_python_switch_of_the_user_never_reaches_uv() {
        for switch in ["UV_MANAGED_PYTHON", "UV_NO_MANAGED_PYTHON"] {
            assert!(super::HOSTILE_TO_INHERIT.contains(&switch), "{switch} is inherited");
        }
    }

    use super::{
        before_start, clean_environment, deps_stamp, installed_stamp, keep_runtime, log_event,
        outside_the_mount, stamp_of, write_stamp, wsl_phase_event, BeforeStart, NativeVenv, Runtime,
    };
    use crate::paths;
    use crate::wsl::SetupPhase;

    fn scratch(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("bn-provision-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    /// What another Python on the computer has set reaches no program of the
    /// app: a Python that is asked for its library finds its own.
    #[test]
    fn no_setting_of_another_python_reaches_a_program_of_the_app() {
        let mut cmd = std::process::Command::new("python");
        for key in ["PYTHONHOME", "PYTHONPATH", "PYTHONIOENCODING", "PYTHONDONTWRITEBYTECODE"] {
            cmd.env(key, "from elsewhere");
        }
        clean_environment(&mut cmd);
        let set: Vec<(&str, &str)> = cmd
            .get_envs()
            .filter_map(|(key, value)| Some((key.to_str().unwrap(), value?.to_str().unwrap())))
            .collect();
        assert_eq!(set, [("PYTHONUTF8", "1")], "{set:?}");
        // `None` is a variable that is taken out of what the program inherits.
        for key in super::HOSTILE_TO_INHERIT {
            assert!(cmd.get_envs().any(|(name, value)| name == key && value.is_none()), "{key} is inherited");
        }
    }

    #[test]
    fn a_program_of_the_app_does_not_look_inside_the_appimage() {
        let mount = "/tmp/.mount_BioNodAbCdEf";
        let outside = |value: &str| outside_the_mount(value, mount);
        assert_eq!(
            outside("/tmp/.mount_BioNodAbCdEf/usr/bin/:/tmp/.mount_BioNodAbCdEf/usr/sbin/:/usr/bin:/bin"),
            Some("/usr/bin:/bin".into())
        );
        // There was no such list before: what is left of it is an empty entry.
        assert_eq!(outside("/tmp/.mount_BioNodAbCdEf/usr/lib/:/tmp/.mount_BioNodAbCdEf/lib/:"), None);
        assert_eq!(outside("/tmp/.mount_BioNodAbCdEf"), None);
        assert_eq!(outside("/tmp/.mount_BioNodAbCdEfG/bin"), Some("/tmp/.mount_BioNodAbCdEfG/bin".into()));
    }

    /// Lay out what an AppImage brings, as it lies below its mount.
    fn mounted(root: &std::path::Path, version: &str) {
        let python = paths::embedded_python_exe(&root.join("python-embedded"));
        std::fs::create_dir_all(python.parent().unwrap()).unwrap();
        std::fs::write(&python, version).unwrap();
        let backend = root.join("bionodulo-backend");
        std::fs::create_dir_all(backend.join("bionodulo").join("api")).unwrap();
        std::fs::write(backend.join("main.py"), version).unwrap();
        std::fs::write(backend.join("bionodulo").join("api").join("x.py"), version).unwrap();
        std::fs::write(backend.join("pyproject.toml"), "[project]\n").unwrap();
    }

    /// The mount has another name at each start. The environment made at the
    /// first start names an interpreter that is still there at the second one,
    /// so nothing is built, and nothing asks for the network.
    #[test]
    fn an_appimage_finds_its_environment_again_under_another_mount() {
        let dir = scratch("appimage");
        let (first, second) = (dir.join(".mount_BioNodAAAAAA"), dir.join(".mount_BioNodBBBBBB"));
        let kept = dir.join("data").join("appimage-runtime");
        let interpreter = paths::embedded_python_exe(&kept.join("python-embedded"));
        mounted(&first, "1");

        assert_eq!(keep_runtime(&first, &kept, "0.1.1 5 7"), Ok(true));
        let venv = dir.join("data").join("venv");
        std::fs::create_dir_all(&venv).unwrap();
        std::fs::write(venv.join("pyvenv.cfg"), format!("executable = {}\n", interpreter.display())).unwrap();
        let stamp = deps_stamp(&kept.join("bionodulo-backend")).unwrap();
        write_stamp(&venv, &stamp).unwrap();

        std::fs::rename(&first, &second).unwrap();
        assert_eq!(keep_runtime(&second, &kept, "0.1.1 5 7"), Ok(false), "copied once per AppImage");
        assert!(paths::venv_was_built_by(&venv, &interpreter));
        assert_eq!(
            before_start(
                Runtime::Native(NativeVenv::Usable),
                installed_stamp(&venv).as_deref(),
                &deps_stamp(&kept.join("bionodulo-backend")).unwrap()
            ),
            BeforeStart::Start
        );
    }

    #[test]
    fn another_appimage_replaces_the_copy_and_a_copy_that_was_cut_off_is_made_again() {
        let dir = scratch("appimage-update");
        let (mount, kept) = (dir.join("mount"), dir.join("appimage-runtime"));
        let script = kept.join("bionodulo-backend").join("bionodulo").join("api").join("x.py");
        mounted(&mount, "old");
        assert_eq!(keep_runtime(&mount, &kept, "1"), Ok(true));
        std::fs::write(kept.join("left over from the old version"), "").unwrap();

        std::fs::remove_dir_all(&mount).unwrap();
        mounted(&mount, "new");
        assert_eq!(keep_runtime(&mount, &kept, "2"), Ok(true));
        assert_eq!(std::fs::read_to_string(&script).unwrap(), "new");
        assert!(!kept.join("left over from the old version").exists());

        // Cut off: the copy has not got its name, or not said where it is from.
        std::fs::create_dir_all(kept.with_extension("partial").join("python-embedded")).unwrap();
        std::fs::remove_file(kept.join(super::KEPT_FROM_FILE)).unwrap();
        assert_eq!(keep_runtime(&mount, &kept, "2"), Ok(true));
        assert!(!kept.with_extension("partial").exists());

        let failed = keep_runtime(&dir.join("nothing here"), &kept, "3").unwrap_err();
        assert!(failed.contains("from the AppImage to"), "{failed}");
    }

    #[cfg(unix)]
    #[test]
    fn the_copy_keeps_the_links_and_the_modes_of_the_interpreter() {
        use std::os::unix::fs::{symlink, PermissionsExt};
        let dir = scratch("appimage-links");
        let bin = dir.join("mount").join("python-embedded").join("bin");
        mounted(&dir.join("mount"), "x");
        std::fs::remove_file(bin.join("python3")).unwrap();
        std::fs::write(bin.join("python3.12"), "elf").unwrap();
        std::fs::set_permissions(bin.join("python3.12"), std::fs::Permissions::from_mode(0o755)).unwrap();
        symlink("python3.12", bin.join("python3")).unwrap();

        assert_eq!(keep_runtime(&dir.join("mount"), &dir.join("kept"), "1"), Ok(true));

        let copied = dir.join("kept").join("python-embedded").join("bin");
        assert_eq!(std::fs::read_link(copied.join("python3")).unwrap(), std::path::Path::new("python3.12"));
        let mode = std::fs::metadata(copied.join("python3")).unwrap().permissions().mode();
        assert_eq!(mode & 0o111, 0o111);
    }

    #[test]
    fn an_appimage_is_told_by_its_file_and_not_by_where_it_is() {
        let dir = scratch("appimage-identity");
        let file = dir.join("BioNodulo.AppImage");
        std::fs::write(&file, b"one").unwrap();
        let first = super::appimage_identity(&file, "0.1.1");
        let moved = dir.join("Renamed.AppImage");
        std::fs::rename(&file, &moved).unwrap();
        assert_eq!(super::appimage_identity(&moved, "0.1.1"), first);
        assert_ne!(super::appimage_identity(&moved, "0.1.2"), first);
        std::fs::write(&moved, b"another").unwrap();
        assert_ne!(super::appimage_identity(&moved, "0.1.1"), first);
    }

    #[test]
    fn the_stamp_follows_the_manifest_and_the_app_version() {
        let manifest = b"[project]\ndependencies = [\"fastapi>=0.115\"]\n";
        let stamp = stamp_of(manifest, "0.1.1-alpha.10");
        assert!(crate::wsl::is_stamp(&stamp), "{stamp}");
        assert_eq!(stamp, stamp_of(manifest, "0.1.1-alpha.10"));
        // A dependency that changed, and an update that changed none.
        assert_ne!(stamp, stamp_of(b"[project]\ndependencies = [\"fastapi>=0.116\"]\n", "0.1.1-alpha.10"));
        assert_ne!(stamp, stamp_of(manifest, "0.1.1-alpha.11"));
        // Text moving between the two parts is another stamp.
        assert_ne!(stamp_of(b"ab", "c"), stamp_of(b"a", "bc"));
    }

    #[test]
    fn the_bundled_stamp_is_read_from_the_backends_manifest() {
        let backend = scratch("bundled");
        let missing = deps_stamp(&backend).unwrap_err();
        assert!(missing.contains("pyproject.toml"), "{missing}");

        std::fs::write(backend.join("pyproject.toml"), b"[project]\nname = \"bionodulo\"\n").unwrap();
        assert_eq!(
            deps_stamp(&backend).unwrap(),
            stamp_of(b"[project]\nname = \"bionodulo\"\n", env!("CARGO_PKG_VERSION"))
        );
    }

    #[test]
    fn an_environment_says_which_dependency_set_it_holds() {
        let venv = scratch("installed");
        assert_eq!(installed_stamp(&venv), None, "a venv from a version that wrote no stamp");
        write_stamp(&venv, "abc123").unwrap();
        assert_eq!(installed_stamp(&venv).as_deref(), Some("abc123"));
        std::fs::write(venv.join(".bionodulo-stamp"), "  \n").unwrap();
        assert_eq!(installed_stamp(&venv), None, "an empty file says nothing");
        assert_eq!(installed_stamp(&venv.join("no-such-venv")), None);
    }

    #[test]
    fn a_start_updates_the_runtime_in_use_when_its_stamp_is_missing_or_different() {
        const BUNDLED: &str = "new";
        for runtime in [Runtime::Native(NativeVenv::Usable), Runtime::Distribution] {
            assert_eq!(before_start(runtime, Some("new"), BUNDLED), BeforeStart::Start, "{runtime:?}");
            assert_eq!(
                before_start(runtime, Some("old"), BUNDLED),
                BeforeStart::UpdateComponents,
                "{runtime:?}"
            );
            assert_eq!(before_start(runtime, None, BUNDLED), BeforeStart::UpdateComponents, "{runtime:?}");
        }
    }

    #[test]
    fn a_native_venv_that_is_missing_or_cannot_start_is_built_whatever_its_stamp_says() {
        for venv in [NativeVenv::Missing, NativeVenv::Unusable] {
            for installed in [None, Some("old"), Some("new")] {
                assert_eq!(
                    before_start(Runtime::Native(venv), installed, "new"),
                    BeforeStart::BuildEnvironment,
                    "{venv:?} {installed:?}"
                );
            }
        }
    }

    #[test]
    fn local_execution_phases_are_placed_on_the_bar_by_their_weight() {
        let event = wsl_phase_event(SetupPhase::Download, "Downloading the Linux environment…", 0.5);
        assert_eq!(event.id, "download");
        assert_eq!(event.label, "Downloading the Linux environment…");
        assert_eq!(event.fraction, Some(0.175));
        assert_eq!(wsl_phase_event(SetupPhase::Import, "x", 0.0).fraction, Some(0.35));
        assert_eq!(wsl_phase_event(SetupPhase::System, "x", 0.0).fraction, Some(0.45));
        assert_eq!(wsl_phase_event(SetupPhase::Engine, "x", 0.0).fraction, Some(0.70));
        assert_eq!(wsl_phase_event(SetupPhase::Verify, "x", 0.0).fraction, Some(0.95));
        assert_eq!(wsl_phase_event(SetupPhase::Verify, "x", 1.0).fraction, Some(1.0));
        let json = serde_json::to_value(&event).unwrap();
        assert_eq!(json, serde_json::json!({ "id": "download", "label": event.label, "fraction": 0.175 }));
    }

    #[test]
    fn a_streamed_installer_line_reaches_the_pages_without_its_credentials() {
        // What pip prints first when a private index is configured.
        let pip = "Looking in indexes: https://__token__:pypi-AgEIcHlwaS5vcmc@pkgs.example.org/simple";
        let event = log_event(pip);
        assert_eq!(event.line, "Looking in indexes: https://***@pkgs.example.org/simple");
        assert_eq!(serde_json::to_value(&event).unwrap(), serde_json::json!({ "line": event.line }));
        // A line without one is passed on as it is.
        assert_eq!(log_event("Collecting fastapi>=0.115").line, "Collecting fastapi>=0.115");
    }

    #[test]
    fn recognises_the_reported_failure_as_a_dead_environment() {
        // If this stops matching, the app stops recovering and the user is
        // back at an error naming a path they never chose.
        assert!(is_dead_environment(REPORTED_FAILURE));
    }

    #[test]
    fn recognises_the_variant_where_the_venv_no_longer_starts() {
        // Observed on Windows CI, from the same cause: with the base gone the
        // venv's own interpreter cannot start, so uv never gets as far as
        // building and reports the environment as absent instead.
        assert!(is_dead_environment(
            "error: No virtual environment found; run `uv venv` to create an \
             environment, or pass `--system` to install into a non-virtual environment"
        ));
    }

    #[test]
    fn recognises_how_current_uv_reports_an_environment_it_cannot_start() {
        // What uv 0.13.17 printed for an environment without its base, without
        // its pyvenv.cfg and without its own interpreter.
        for cause in [
            r"Broken Python trampoline at `venv\Scripts\python.exe`, was the underlying Python interpreter removed?",
            r"Querying Python at `C:\x\venv\Scripts\python.exe` failed with exit status exit code: 106",
            r"Python interpreter not found at `C:\x\venv\Scripts\python.exe`",
        ] {
            let message = format!(
                "error: Failed to inspect Python interpreter from active virtual environment \
                 at `venv\\Scripts\\python.exe`\n  cause: {cause}"
            );
            assert!(is_dead_environment(&message), "{message}");
        }
    }

    #[test]
    fn recognises_the_launcher_stub_variant() {
        // Same dead base, different reporter: the Windows venv launcher.
        assert!(is_dead_environment(
            r#"Backend exited (exit code: 103) ... No Python at '"C:\x\python.exe'"#
        ));
    }

    #[test]
    fn does_not_rebuild_for_unrelated_failures() {
        // Rebuilding costs minutes and discards a working environment, so a
        // network or resolver failure must not trigger it.
        assert!(!is_dead_environment("error: Failed to fetch: https://pypi.org/simple/fastapi/"));
        assert!(!is_dead_environment("error: No solution found when resolving dependencies"));
    }

    #[test]
    fn quotes_the_reason_the_command_failed() {
        // The whole point: the cause was captured and then discarded.
        let msg = format_failure(
            "uv.exe",
            &args(&["pip", "install"]),
            Some(1),
            &args(&["error: Failed to fetch: https://pypi.org/simple/fastapi/"]),
        );

        assert!(msg.contains("error: Failed to fetch"), "{msg}");
    }

    #[test]
    fn names_the_whole_command_not_just_the_subcommand() {
        // "uv.exe pip" does not distinguish install from upgrade, nor say
        // which path was passed.
        let msg = format_failure("uv.exe", &args(&["pip", "install", "-e", "C:/app"]), Some(1), &[]);

        assert!(msg.contains("pip install -e C:/app"), "{msg}");
    }

    #[test]
    fn quotes_arguments_containing_spaces() {
        // Otherwise the message is ambiguous about where the path ends —
        // "Program Files" reads as two arguments.
        let msg = format_failure(
            "uv.exe",
            &args(&["pip", "install", "-e", r"C:\Program Files\BioNodulo"]),
            Some(1),
            &[],
        );

        assert!(msg.contains(r#""C:\Program Files\BioNodulo""#), "{msg}");
    }

    #[test]
    fn says_so_when_there_was_no_output() {
        // Silence is itself a clue (antivirus, OOM), so do not imply a cause.
        let msg = format_failure("uv.exe", &args(&["pip"]), Some(1), &[]);

        assert!(msg.contains("printed nothing"), "{msg}");
    }

    #[test]
    fn reports_a_signal_kill_as_such() {
        // `Some(1)` and `None` mean very different things; "code None" told
        // the user nothing.
        let msg = format_failure("uv.exe", &args(&["pip"]), None, &[]);

        assert!(msg.contains("terminated by a signal"), "{msg}");
        assert!(!msg.contains("None"), "{msg}");
    }

    #[test]
    fn keeps_every_captured_line_in_order() {
        let msg = format_failure("uv.exe", &args(&["pip"]), Some(2), &args(&["first", "second", "third"]));

        let body = msg.split_once(":\n").expect("no reason section").1;
        assert_eq!(body, "first\nsecond\nthird");
    }
}
