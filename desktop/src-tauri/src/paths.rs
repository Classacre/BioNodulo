use std::path::{Path, PathBuf};
use tauri::{AppHandle, Manager};

pub fn os_key() -> &'static str {
    if cfg!(target_os = "windows") {
        "windows"
    } else if cfg!(target_os = "macos") {
        "macos"
    } else {
        "linux"
    }
}

/// Interpreter inside the runtime venv (what actually runs the backend).
pub fn venv_python(venv: &Path) -> PathBuf {
    if cfg!(target_os = "windows") {
        venv.join("Scripts").join("python.exe")
    } else {
        venv.join("bin").join("python")
    }
}

/// Embedded/standalone interpreter used to *bootstrap* the venv via uv.
pub fn embedded_python_exe(dir: &Path) -> PathBuf {
    if cfg!(target_os = "windows") {
        return dir.join("python.exe");
    }
    let candidates = [
        dir.join("bin").join("python3"),
        dir.join("python3"),
        dir.join("bin").join("python3.12"),
        dir.join("bin").join("python3.11"),
    ];
    for c in &candidates {
        if c.exists() {
            return c.clone();
        }
    }
    candidates[0].clone()
}

/// Whether the venv's interpreter can actually start and belongs to THIS
/// installation.
///
/// The venv lives in the user's data directory and outlives upgrades, while
/// the bundled interpreter it was built from can move or disappear. Such a venv
/// may still start (`python --version` succeeds) yet fail every dependency
/// build, because uv isolates builds into a temporary venv created from the
/// base interpreter that `pyvenv.cfg` records -- in up to three keys that need
/// not agree. So the rule is: every interpreter `pyvenv.cfg` names must resolve
/// to the interpreter bundled with this installation ([`venv_was_built_by`]),
/// and the venv's own interpreter must start. The `built_by_this_installation`
/// tests and `tests/venv_recovery.rs` (real uv) pin the cases that broke.
pub fn venv_is_usable(app: &AppHandle, venv: &Path) -> bool {
    let bundled = embedded_python_exe(&embedded_python_dir(app));
    venv_is_usable_against(venv, &bundled)
}

/// The decision itself, separated from the app handle so it can be tested.
pub fn venv_is_usable_against(venv: &Path, bundled: &Path) -> bool {
    let python = venv_python(venv);
    if !python.exists() {
        return false;
    }
    if !venv_was_built_by(venv, bundled) {
        return false;
    }
    let mut cmd = std::process::Command::new(&python);
    cmd.arg("--version");
    crate::provision::clean_environment(&mut cmd);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
    }
    matches!(cmd.output(), Ok(out) if out.status.success())
}

/// Whether every interpreter this venv records is the one `bundled` names.
///
/// All of them, not the first that parses: the whole point is that the keys can
/// disagree, and uv is free to consult whichever it likes.
///
/// Two deliberate leniencies, both to avoid rebuilding a working environment on
/// every launch -- which costs minutes and is how an over-eager check gets
/// reverted. A venv recording nothing is accepted, because absent metadata is
/// not evidence of a wrong base. And if the bundled interpreter itself cannot
/// be resolved -- running unbundled, or a broken install -- there is nothing to
/// compare against, so fall back to requiring only that the recorded ones exist.
pub fn venv_was_built_by(venv: &Path, bundled: &Path) -> bool {
    let recorded = Recorded::of(venv);
    if recorded.executables.is_empty() && recorded.home.is_none() {
        return true;
    }
    let (Ok(bundled), Some(Ok(bundled_folder))) =
        (bundled.canonicalize(), bundled.parent().map(Path::canonicalize))
    else {
        return recorded.interpreters().iter().all(|p| p.exists());
    };
    let leads_to = |recorded: &Path, ours: &Path| matches!(recorded.canonicalize(), Ok(recorded) if same_path(&recorded, ours));
    // `home` names a folder. Outside Windows the bundled one holds the same
    // interpreter as three files (python, python3, python3.12), so asking
    // whether one of them is the other would reject our own environment.
    recorded.executables.iter().all(|p| leads_to(p, &bundled))
        && recorded.home.iter().all(|folder| leads_to(folder, &bundled_folder))
}

/// Compare two already-canonical paths.
///
/// Canonicalising first is what makes this safe: it resolves 8.3 short names
/// (`RUNNER~1`), symlinks and `.` segments, and on Windows returns the same
/// verbatim `\\?\` form for both sides, so an extended-length path and a plain
/// one compare equal. Windows paths are then compared case-insensitively
/// because the filesystem is.
fn same_path(a: &Path, b: &Path) -> bool {
    if cfg!(target_os = "windows") {
        a.as_os_str().to_string_lossy().eq_ignore_ascii_case(&b.as_os_str().to_string_lossy())
    } else {
        a == b
    }
}

/// Every interpreter `pyvenv.cfg` names, in the keys that can name one.
///
/// `base-executable` and `executable` are full paths; `home` is the directory
/// holding the interpreter. uv 0.13.17 writes only `home`, CPython's `venv`
/// writes `home` and `executable`, and other tools write `base-executable` --
/// so which key is authoritative depends on who built the venv, and the reader
/// is not always the writer.
pub fn recorded_interpreters(venv: &Path) -> Vec<PathBuf> {
    Recorded::of(venv).interpreters()
}

/// What `pyvenv.cfg` says about the interpreter: full paths, and a folder.
#[derive(Default)]
struct Recorded {
    executables: Vec<PathBuf>,
    home: Option<PathBuf>,
}

impl Recorded {
    fn of(venv: &Path) -> Recorded {
        let Ok(cfg) = std::fs::read_to_string(venv.join("pyvenv.cfg")) else {
            return Recorded::default();
        };
        let value_of = |key: &str| -> Option<PathBuf> {
            cfg.lines()
                .find_map(|line| {
                    // Split on the FIRST `=` only: a Windows path contains no `=`, but
                    // "C:\Program Files\..." must survive intact.
                    let (k, v) = line.split_once('=')?;
                    (k.trim() == key).then(|| v.trim())
                })
                .filter(|v| !v.is_empty())
                .map(PathBuf::from)
        };
        Recorded {
            executables: ["base-executable", "executable"].into_iter().filter_map(value_of).collect(),
            home: value_of("home"),
        }
    }

    fn interpreters(self) -> Vec<PathBuf> {
        let exe_name = if cfg!(target_os = "windows") { "python.exe" } else { "python" };
        let in_home = self.home.map(|home| home.join(exe_name));
        self.executables.into_iter().chain(in_home).collect()
    }
}

fn is_dev() -> bool {
    // tauri::is_dev() is compiled in for `tauri dev`; env override for staged tests.
    tauri::is_dev() || std::env::var("BIONODULO_DEV").as_deref() == Ok("1")
}

/// Dev assets tree (desktop/assets), used when running unbundled.
fn dev_assets_root() -> PathBuf {
    // CARGO_MANIFEST_DIR = desktop/src-tauri; assets live one level up.
    PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("..").join("assets")
}

pub fn resources_root(app: &AppHandle) -> PathBuf {
    app.path().resource_dir().expect("resource_dir unavailable")
}

pub fn data_root(app: &AppHandle) -> PathBuf {
    app.path().app_data_dir().expect("app_data_dir unavailable")
}

/// Where the AppImage this app was started from is mounted; `None` for every
/// other installation. The two variables alone do not say so: a program that
/// another AppImage has started inherits them.
pub fn appimage_mount() -> Option<String> {
    if !cfg!(target_os = "linux") {
        return None;
    }
    std::env::var_os("APPIMAGE")?;
    let mount = std::env::var_os("APPDIR")?.into_string().ok()?;
    let exe = std::env::current_exe().ok()?;
    exe.starts_with(Path::new(&mount).canonicalize().ok()?).then_some(mount)
}

/// The bundled folders that the Python environment and the backend run from.
pub const RUNTIME_FOLDERS: [&str; 2] = ["python-embedded", "bionodulo-backend"];

/// Where those folders are. An AppImage is mounted under another name at each
/// start, and an environment made from an interpreter in there would be dead
/// at the next one, so an AppImage works from the copy that
/// `provision::keep_appimage_runtime` keeps in the data folder.
fn runtime_root(app: &AppHandle) -> PathBuf {
    if appimage_mount().is_some() {
        appimage_runtime_path(app)
    } else {
        resources_root(app)
    }
}

pub fn appimage_runtime_path(app: &AppHandle) -> PathBuf {
    data_root(app).join("appimage-runtime")
}

pub fn backend_path(app: &AppHandle) -> PathBuf {
    if is_dev() {
        dev_assets_root().join("bionodulo-backend")
    } else {
        runtime_root(app).join("bionodulo-backend")
    }
}

pub fn backend_entry_script(app: &AppHandle) -> PathBuf {
    backend_path(app).join("main.py")
}

pub fn embedded_python_dir(app: &AppHandle) -> PathBuf {
    if is_dev() {
        dev_assets_root().join("python-embedded").join(os_key())
    } else {
        runtime_root(app).join("python-embedded")
    }
}

pub fn uv_exe(app: &AppHandle) -> PathBuf {
    let dir =
        if is_dev() { dev_assets_root().join("uv").join(os_key()) } else { resources_root(app).join("uv") };
    dir.join(if cfg!(target_os = "windows") { "uv.exe" } else { "uv" })
}

fn cloudflared_bin_name() -> &'static str {
    if cfg!(target_os = "windows") {
        "cloudflared.exe"
    } else {
        "cloudflared"
    }
}

pub fn cloudflared_path(app: &AppHandle) -> PathBuf {
    let dir = if is_dev() {
        dev_assets_root().join("cloudflared").join(os_key())
    } else {
        resources_root(app).join("cloudflared")
    };
    dir.join(cloudflared_bin_name())
}

pub fn venv_path(app: &AppHandle) -> PathBuf {
    data_root(app).join("venv")
}

/// The workspace of the native backend.
///
/// R, STAR, Qualimap and other tools of this field stop at a space in a path,
/// and macOS keeps an app's data in "Library/Application Support". A workspace
/// there gets the place the engine takes itself when its own has a space.
pub fn workspace_path(app: &AppHandle) -> PathBuf {
    let inside = data_root(app).join("workspace");
    match app.path().home_dir() {
        // Nothing is installed natively on Windows, so no such tool meets the path.
        Ok(home) if !cfg!(windows) => workspace_without_space(inside, &home),
        _ => inside,
    }
}

/// A workspace that is there stays: the runs in it name their files by full
/// path. Nothing else makes the folder `inside`, or the next start would pick it.
fn workspace_without_space(inside: PathBuf, home: &Path) -> PathBuf {
    let has_space = |path: &Path| path.to_string_lossy().contains(' ');
    let outside = home.join(".bionodulo").join("workspace");
    if !has_space(&inside) || inside.is_dir() || has_space(&outside) {
        inside
    } else {
        outside
    }
}

/// Where the backend's Python writes compiled modules. The sources are in the
/// install directory, which a standard user cannot write to, so without this
/// every launch compiles every imported module again.
pub fn pycache_path(app: &AppHandle) -> PathBuf {
    data_root(app).join("pycache")
}

/// Free bytes on the drive that holds `dir`, as far as this user may use
/// them; `None` when the system does not say.
#[cfg(windows)]
pub fn free_disk_space(dir: &Path) -> Option<u64> {
    use std::os::windows::ffi::OsStrExt;
    use windows_sys::Win32::Storage::FileSystem::GetDiskFreeSpaceExW;
    let wide: Vec<u16> = dir.as_os_str().encode_wide().chain(std::iter::once(0)).collect();
    let mut available: u64 = 0;
    // SAFETY: `wide` is a NUL-terminated path and `available` a valid out
    // pointer; the two totals are not asked for.
    let ok = unsafe {
        GetDiskFreeSpaceExW(wide.as_ptr(), &mut available, std::ptr::null_mut(), std::ptr::null_mut())
    };
    (ok != 0).then_some(available)
}

/// Only asked before the Linux environment is imported, which happens on
/// Windows alone.
#[cfg(not(windows))]
pub fn free_disk_space(_dir: &Path) -> Option<u64> {
    None
}

/// The platform log directory. The shell's own log (tauri-plugin-log, `LogDir`
/// target) and `backend.log` both live here, so "Open logs" shows both.
pub fn logs_path(app: &AppHandle) -> PathBuf {
    app.path().app_log_dir().expect("app_log_dir unavailable")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_new_workspace_has_no_space_in_its_path_and_an_old_one_stays() {
        let scratch = std::env::temp_dir().join(format!("bn-workspace-{}", std::process::id()));
        let home = scratch.join("ada");
        let mac = home.join("Library/Application Support/com.bionodulo.desktop/workspace");
        let linux = home.join(".local/share/com.bionodulo.desktop/workspace");

        assert_eq!(workspace_without_space(mac.clone(), &home), home.join(".bionodulo/workspace"));
        assert_eq!(workspace_without_space(linux.clone(), &home), linux);
        // A home folder with a space of its own: no place is better.
        let spaced = scratch.join("Ada L").join("data/workspace");
        assert_eq!(workspace_without_space(spaced.clone(), &scratch.join("Ada L")), spaced);

        std::fs::create_dir_all(&mac).unwrap();
        assert_eq!(workspace_without_space(mac.clone(), &home), mac);
        let _ = std::fs::remove_dir_all(&scratch);
    }

    #[test]
    fn os_key_is_known() {
        assert!(matches!(os_key(), "windows" | "macos" | "linux"));
    }

    /// A venv whose recorded base interpreter is gone is not usable, even
    /// though its own python starts.
    ///
    /// A user upgraded and hit:
    ///   Failed to build bionodulo @ file:///C:/Program%20Files/BioNodulo/...
    ///   ├─▶ Failed to create temporary virtualenv
    ///   ╰─▶ Could not find a suitable Python executable ... based on the
    ///       interpreter: C:\Users\...\AppData\Local\BioNodulo\python-embedded\python.exe
    ///
    /// The venv in the roaming data directory survived an upgrade that moved
    /// the bundled interpreter, so `pyvenv.cfg` still named the old location.
    /// The venv itself ran fine -- `python --version` succeeded, so the probe
    /// passed and it was never rebuilt -- but every build isolates into a
    /// temporary venv created FROM that base interpreter, and that path was
    /// gone. Starting is not the property that matters.
    mod base_interpreter {
        use super::*;

        /// The first interpreter `pyvenv.cfg` names. Only for these tests:
        /// decisions go through [`venv_was_built_by`], which considers all.
        fn recorded_base_interpreter(venv: &Path) -> Option<PathBuf> {
            recorded_interpreters(venv).into_iter().next()
        }

        fn tmp(name: &str) -> PathBuf {
            let dir = std::env::temp_dir().join(format!("bn-venv-test-{name}"));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            dir
        }

        fn write_cfg(dir: &Path, body: &str) {
            std::fs::write(dir.join("pyvenv.cfg"), body).unwrap();
        }

        #[test]
        fn reads_base_executable() {
            let venv = tmp("base-exec");
            write_cfg(&venv, "home = C:\\py\nbase-executable = C:\\py\\python.exe\n");

            assert_eq!(recorded_base_interpreter(&venv), Some(PathBuf::from("C:\\py\\python.exe")));
        }

        #[test]
        fn falls_back_to_home_when_base_executable_is_absent() {
            // Not every tool writes base-executable; `home` is the older key,
            // and is what the Windows launcher stub itself reads.
            let venv = tmp("home-only");
            write_cfg(&venv, "home = /usr/local\nversion = 3.12.8\n");

            let found = recorded_base_interpreter(&venv).expect("no interpreter");
            assert!(found.starts_with("/usr/local"), "{found:?}");
        }

        #[test]
        fn tolerates_spacing_around_the_separator() {
            let venv = tmp("spacing");
            write_cfg(&venv, "base-executable=/opt/py/bin/python\n");

            assert_eq!(recorded_base_interpreter(&venv), Some(PathBuf::from("/opt/py/bin/python")));
        }

        #[test]
        fn keeps_a_path_containing_spaces_intact() {
            // "Program Files" — split on the first `=` only.
            let venv = tmp("spaces");
            write_cfg(&venv, "base-executable = C:\\Program Files\\BioNodulo\\python.exe\n");

            assert_eq!(
                recorded_base_interpreter(&venv),
                Some(PathBuf::from("C:\\Program Files\\BioNodulo\\python.exe"))
            );
        }

        #[test]
        fn reports_nothing_when_there_is_no_config() {
            let venv = tmp("no-cfg");

            assert_eq!(recorded_base_interpreter(&venv), None);
        }

        #[test]
        fn collects_every_key_that_can_name_an_interpreter() {
            // Because they can disagree, and uv reads whichever it likes.
            let venv = tmp("all-keys");
            write_cfg(&venv, "home = /a\nbase-executable = /b/python\nexecutable = /c/python\n");

            let found = recorded_interpreters(&venv);
            assert_eq!(found.len(), 3, "{found:?}");
            assert!(found.contains(&PathBuf::from("/b/python")), "{found:?}");
            assert!(found.contains(&PathBuf::from("/c/python")), "{found:?}");
        }
    }

    /// Whether the venv belongs to THIS installation.
    ///
    /// Checking that the recorded interpreter merely *exists* shipped, and the
    /// same failure came back from a machine where
    /// `%LOCALAPPDATA%\BioNodulo\python-embedded` was still a directory with
    /// `python.exe` removed. Existence was never the property that mattered:
    /// a venv built by an installation that is gone is stale even if some of
    /// its files linger, and healthy only if it names the interpreter shipped
    /// alongside the code doing the asking.
    mod built_by_this_installation {
        use super::*;

        fn tmp(name: &str) -> PathBuf {
            let dir = std::env::temp_dir().join(format!("bn-venv-owner-{name}"));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            dir
        }

        /// A real file, so `canonicalize` has something to resolve.
        fn interpreter(dir: &Path, name: &str) -> PathBuf {
            let path = dir.join(name);
            std::fs::write(&path, b"").unwrap();
            path
        }

        fn write_cfg(dir: &Path, body: &str) {
            std::fs::write(dir.join("pyvenv.cfg"), body).unwrap();
        }

        #[test]
        fn accepts_a_venv_built_from_the_bundled_interpreter() {
            let dir = tmp("match");
            let bundled = interpreter(&dir, "python-bundled");
            let venv = dir.join("venv");
            std::fs::create_dir_all(&venv).unwrap();
            write_cfg(&venv, &format!("base-executable = {}\n", bundled.to_string_lossy()));

            assert!(venv_was_built_by(&venv, &bundled));
        }

        /// The bundled tree holds no links (`cpDir` in prepare-python.mjs), so
        /// outside Windows the interpreter lies there three times, and uv
        /// records only the folder. Taken for another interpreter's, the
        /// environment was built again at every start.
        #[test]
        fn accepts_a_venv_that_names_the_folder_of_the_bundled_interpreter() {
            let dir = tmp("home");
            let bundled_dir = dir.join("python-embedded");
            let bin = if cfg!(windows) { bundled_dir.clone() } else { bundled_dir.join("bin") };
            std::fs::create_dir_all(&bin).unwrap();
            for name in ["python.exe", "python", "python3", "python3.12"] {
                interpreter(&bin, name);
            }
            let bundled = embedded_python_exe(&bundled_dir);
            let venv = dir.join("venv");
            std::fs::create_dir_all(&venv).unwrap();
            write_cfg(&venv, &format!("home = {}\nuv = 0.13.17\n", bin.display()));

            assert!(venv_was_built_by(&venv, &bundled));

            let other = dir.join("other").join("bin");
            std::fs::create_dir_all(&other).unwrap();
            for name in ["python.exe", "python", "python3"] {
                interpreter(&other, name);
            }
            write_cfg(&venv, &format!("home = {}\n", other.display()));
            assert!(!venv_was_built_by(&venv, &bundled));
        }

        #[test]
        fn rejects_a_venv_built_from_a_different_interpreter_that_still_exists() {
            // The case every previous check missed: nothing is missing, the
            // venv simply is not ours.
            let dir = tmp("other");
            let bundled = interpreter(&dir, "python-bundled");
            let other = interpreter(&dir, "python-elsewhere");
            let venv = dir.join("venv");
            std::fs::create_dir_all(&venv).unwrap();
            write_cfg(&venv, &format!("base-executable = {}\n", other.to_string_lossy()));

            assert!(!venv_was_built_by(&venv, &bundled));
        }

        #[test]
        fn rejects_a_venv_whose_keys_disagree() {
            // One key naming the right interpreter is not enough. This is the
            // shape that would let a stale venv through while uv reads the
            // other key and fails.
            let dir = tmp("disagree");
            let bundled = interpreter(&dir, "python-bundled");
            let stale = dir.join("gone").join("python.exe");
            let venv = dir.join("venv");
            std::fs::create_dir_all(&venv).unwrap();
            write_cfg(
                &venv,
                &format!(
                    "base-executable = {}\nhome = {}\n",
                    bundled.to_string_lossy(),
                    stale.parent().unwrap().to_string_lossy()
                ),
            );

            assert!(!venv_was_built_by(&venv, &bundled));
        }

        #[test]
        fn rejects_a_venv_whose_interpreter_is_gone() {
            // Still caught, now as a special case of "not ours".
            let dir = tmp("gone");
            let bundled = interpreter(&dir, "python-bundled");
            let venv = dir.join("venv");
            std::fs::create_dir_all(&venv).unwrap();
            write_cfg(&venv, "base-executable = /definitely/not/here/python\n");

            assert!(!venv_was_built_by(&venv, &bundled));
        }

        #[test]
        fn a_venv_recording_nothing_is_left_alone() {
            // Absent metadata is not evidence of a wrong base, and rebuilding a
            // working environment on every launch is worse than not checking.
            let dir = tmp("no-cfg");
            let bundled = interpreter(&dir, "python-bundled");
            let venv = dir.join("venv");
            std::fs::create_dir_all(&venv).unwrap();

            assert!(venv_was_built_by(&venv, &bundled));
        }

        #[test]
        fn falls_back_to_existence_when_there_is_no_bundled_interpreter() {
            // Running unbundled there is nothing to compare against, so keep
            // the weaker check rather than rebuilding on every launch.
            let dir = tmp("unbundled");
            let live = interpreter(&dir, "python-live");
            let absent = dir.join("nowhere").join("python");

            let ok = dir.join("venv-ok");
            std::fs::create_dir_all(&ok).unwrap();
            write_cfg(&ok, &format!("base-executable = {}\n", live.to_string_lossy()));

            let dead = dir.join("venv-dead");
            std::fs::create_dir_all(&dead).unwrap();
            write_cfg(&dead, &format!("base-executable = {}\n", absent.to_string_lossy()));

            let missing_bundle = dir.join("no-such-python");
            assert!(venv_was_built_by(&ok, &missing_bundle));
            assert!(!venv_was_built_by(&dead, &missing_bundle));
        }
    }

    #[cfg(windows)]
    #[test]
    fn the_free_space_of_an_existing_folder_is_known() {
        let free = free_disk_space(&std::env::temp_dir()).expect("the temp drive answers");
        assert!(free > 0);
        assert_eq!(free_disk_space(Path::new(r"Q:\no-such-drive-here\x")), None);
    }

    #[test]
    fn venv_python_layout() {
        let venv = Path::new("/data/venv");
        let py = venv_python(venv);
        if cfg!(target_os = "windows") {
            assert!(py.ends_with("Scripts/python.exe") || py.ends_with("Scripts\\python.exe"));
        } else {
            assert_eq!(py, Path::new("/data/venv/bin/python"));
        }
    }

    #[test]
    fn embedded_python_exe_defaults_to_first_candidate() {
        let dir = Path::new("/nonexistent-embedded-dir");
        let exe = embedded_python_exe(dir);
        assert!(exe.starts_with(dir));
    }

    #[test]
    fn cloudflared_path_layout() {
        let name = cloudflared_bin_name();
        if cfg!(target_os = "windows") {
            assert_eq!(name, "cloudflared.exe");
        } else {
            assert_eq!(name, "cloudflared");
        }
    }
}
