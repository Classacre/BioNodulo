//! Starts and ends the real shell in every way a person or the system does,
//! and looks at what is left.
//!
//! Which events a window library raises when the Dock quits an app, when
//! Windows logs out or when the shell is killed cannot be learned from unit
//! tests. So this runs the built app, with a window, laid out as an installer
//! lays it out, with the bundled Python and uv. `stand_ins/main.py` plays the
//! backend and says what happened to it.
//!
//! Ignored by default: it opens windows, needs a desktop and the staged Python
//! (`npm run prepare:python`), and on Windows works in the data folder of the
//! installed app. There it refuses to run when that folder exists, so it never
//! touches one that is in use. CI runs it on its own machines, one test at a
//! time and in this order:
//!
//!     cargo test --features tauri/custom-protocol --test start_and_leave -- --ignored --test-threads=1
//!
//! Without that feature the shell takes its files from the checkout, as
//! `tauri dev` does.

use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicU32, Ordering};
use std::time::{Duration, Instant};

use app_lib::{paths, provision};
use serde_json::{json, Value};

const IDENTIFIER: &str = "com.bionodulo.desktop";
/// Not the usual port: it may be in use on the computer that runs this.
const PORT: u16 = 28188;
/// A computer that is busy with other builds is slow to show a window.
const PATIENCE: Duration = Duration::from_secs(90);
/// How long the stand-in and its tool may take to be gone.
const ENDS_WITHIN: Duration = Duration::from_secs(20);

/// A user name in every script. The data folder of the app lies below it,
/// except on Windows, which does not take that folder from the environment.
const HOME: &str = "Łukasz Ωμέγα 山田 🧬 Müller";

/// A folder of the staged assets for this system.
fn staged(kind: &str) -> PathBuf {
    let assets = Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("assets").join(kind);
    let folder = assets.join(paths::os_key());
    let filled = std::fs::read_dir(&folder).is_ok_and(|mut files| files.next().is_some());
    assert!(filled, "{kind} is not staged: run `npm run prepare:python` in desktop/");
    plain(&folder)
}

/// The resolved path, without the prefix Windows puts before one, which not
/// every program takes.
fn plain(path: &Path) -> PathBuf {
    let resolved = path.canonicalize().unwrap_or_else(|e| panic!("{}: {e}", path.display()));
    PathBuf::from(resolved.to_string_lossy().trim_start_matches(r"\\?\"))
}

fn copy_folder(from: &Path, to: &Path) {
    std::fs::create_dir_all(to).unwrap();
    for entry in std::fs::read_dir(from).unwrap() {
        let entry = entry.unwrap();
        let target = to.join(entry.file_name());
        if entry.file_type().unwrap().is_dir() {
            copy_folder(&entry.path(), &target);
        } else {
            std::fs::copy(entry.path(), &target).unwrap();
        }
    }
}

fn new_folder(name: &str) -> PathBuf {
    static MADE: AtomicU32 = AtomicU32::new(0);
    let number = MADE.fetch_add(1, Ordering::Relaxed);
    let folder = plain(&std::env::temp_dir()).join(format!("{name}{}{number}", std::process::id()));
    std::fs::create_dir_all(&folder).unwrap();
    folder
}

fn until<T>(what: &str, at_most: Duration, mut happened: impl FnMut() -> Option<T>) -> T {
    let started = Instant::now();
    loop {
        if let Some(result) = happened() {
            return result;
        }
        assert!(started.elapsed() < at_most, "not within {} s: {what}", at_most.as_secs());
        std::thread::sleep(Duration::from_millis(100));
    }
}

fn is_running(pid: u32) -> bool {
    if cfg!(windows) {
        let listed =
            Command::new("tasklist").args(["/FI", &format!("PID eq {pid}"), "/NH"]).output().unwrap();
        String::from_utf8_lossy(&listed.stdout).contains(&format!(" {pid} "))
    } else {
        // A process that has ended and that nobody has asked about yet is a Z.
        let listed = Command::new("ps").args(["-o", "stat=", "-p", &pid.to_string()]).output().unwrap();
        let state = String::from_utf8_lossy(&listed.stdout).trim().to_string();
        !state.is_empty() && !state.starts_with('Z')
    }
}

/// An installation with its own home folder. Dropping it ends what is left.
struct Installation {
    folder: PathBuf,
    exe: PathBuf,
    data: PathBuf,
    environment: Vec<(String, String)>,
}

/// What one start of the stand-in said about itself.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Backend {
    pid: u32,
    tool: u32,
    port: u16,
}

impl Installation {
    /// What an installer puts on the computer, and settings of a person who
    /// has been through the setup. Not the environment that setup makes.
    fn laid_out(folder: PathBuf, home: &Path) -> Installation {
        // The layout tells the app where its resources are.
        let (exe, resources) = if cfg!(windows) {
            (folder.join("bionodulo-desktop.exe"), folder.clone())
        } else if cfg!(target_os = "macos") {
            let contents = folder.join("BioNodulo.app").join("Contents");
            std::fs::create_dir_all(&contents).unwrap();
            std::fs::write(contents.join("Info.plist"), INFO_PLIST).unwrap();
            (contents.join("MacOS").join("bionodulo-desktop"), contents.join("Resources"))
        } else {
            (folder.join("usr/bin/bionodulo-desktop"), folder.join("usr/lib/BioNodulo"))
        };
        let backend = resources.join("bionodulo-backend");
        std::fs::create_dir_all(exe.parent().unwrap()).unwrap();
        std::fs::create_dir_all(&backend).unwrap();
        std::fs::copy(env!("CARGO_BIN_EXE_bionodulo-desktop"), &exe).unwrap();
        std::fs::write(backend.join("main.py"), include_str!("stand_ins/main.py")).unwrap();
        std::fs::write(backend.join("pyproject.toml"), include_str!("stand_ins/pyproject.toml")).unwrap();
        // What setup imports to see whether the installation worked.
        for package in ["bionodulo", "uvicorn", "fastapi"] {
            std::fs::create_dir(backend.join(package)).unwrap();
            std::fs::write(backend.join(package).join("__init__.py"), "").unwrap();
        }
        for tool in ["python-embedded", "uv"] {
            copy_folder(&staged(tool), &resources.join(tool));
        }

        let data = if cfg!(windows) {
            PathBuf::from(std::env::var_os("APPDATA").unwrap()).join(IDENTIFIER)
        } else if cfg!(target_os = "macos") {
            home.join("Library/Application Support").join(IDENTIFIER)
        } else {
            home.join(".local/share").join(IDENTIFIER)
        };
        assert!(!data.exists(), "{} belongs to an installed app; not touching it", data.display());
        std::fs::create_dir_all(data.join("workspace")).unwrap();
        let settings = json!({ "firstRun": false, "backendPort": PORT });
        std::fs::write(data.join("bionodulo-settings.json"), settings.to_string()).unwrap();

        let mut environment = vec![
            ("HOME".to_string(), home.to_string_lossy().into_owned()),
            // Another Python of the computer, which must lead nothing astray.
            ("PYTHONHOME".to_string(), "/no/such/python".to_string()),
        ];
        if cfg!(windows) {
            environment.remove(0);
        }
        Installation { folder, exe, data, environment }
    }

    /// Installed, with no environment yet.
    fn new() -> Installation {
        let folder = new_folder("bn-leave-");
        let home = folder.join(HOME);
        std::fs::create_dir_all(&home).unwrap();
        Installation::laid_out(folder, &home)
    }

    /// Installed, with the environment that setup makes, but without the
    /// packages: the stand-in needs none, and they would take the network.
    fn ready() -> Installation {
        let installation = Installation::new();
        let resources = installation.resources();
        let interpreter = paths::embedded_python_exe(&resources.join("python-embedded"));
        let made = Command::new(resources.join("uv").join(if cfg!(windows) { "uv.exe" } else { "uv" }))
            .args(["venv", "--offline", "--python"])
            .arg(interpreter)
            .arg(installation.venv())
            .env("UV_NO_CONFIG", "1")
            .env("UV_PYTHON_PREFERENCE", "only-system")
            .output()
            .unwrap();
        assert!(made.status.success(), "{}", String::from_utf8_lossy(&made.stderr));
        let stamp = provision::deps_stamp(&resources.join("bionodulo-backend")).unwrap();
        std::fs::write(installation.venv().join(".bionodulo-stamp"), stamp).unwrap();
        installation
    }

    fn venv(&self) -> PathBuf {
        self.data.join("venv")
    }

    /// Start with an environment to build, leave, and start again, both times
    /// as `between` leaves things. The second start has no uv, which alone
    /// builds anything and alone needs the network.
    fn builds_its_environment_once(&mut self, between: impl FnOnce(&mut Installation)) {
        let mut running = self.start();
        leave(&running.app);
        running.is_gone();
        drop(running);
        let mark = self.venv().join("this is the first environment");
        std::fs::write(&mark, "").unwrap();

        between(self);
        std::fs::remove_dir_all(self.resources().join("uv")).unwrap();
        let mut running = self.start();

        assert!(mark.exists(), "the environment was built again");
        leave(&running.app);
        running.is_gone();
    }

    fn resources(&self) -> PathBuf {
        if cfg!(windows) {
            self.folder.clone()
        } else if cfg!(target_os = "macos") {
            self.folder.join("BioNodulo.app/Contents/Resources")
        } else {
            self.folder.join("usr/lib/BioNodulo")
        }
    }

    fn workspace(&self) -> PathBuf {
        self.data.join("workspace")
    }

    /// Make the stand-in behave in some way: see its use of these files.
    fn play(&self, file: &str, text: &str) {
        std::fs::write(self.workspace().join(file), text).unwrap();
    }

    fn noted(&self, file: &str) -> Vec<String> {
        let text = std::fs::read_to_string(self.workspace().join(file)).unwrap_or_default();
        text.lines().map(str::to_string).collect()
    }

    fn command(&self) -> Command {
        let mut command = Command::new(&self.exe);
        for (key, _) in std::env::vars() {
            if key.starts_with("BIONODULO_") || key.starts_with("CARGO") {
                command.env_remove(key);
            }
        }
        command.env_remove("XDG_DATA_HOME").envs(self.environment.iter().cloned());
        let log =
            std::fs::File::options().create(true).append(true).open(self.folder.join("app.log")).unwrap();
        command.stdin(Stdio::null()).stdout(log.try_clone().unwrap()).stderr(log);
        command
    }

    /// Start the app and wait until it shows the editor.
    fn start(&self) -> Running<'_> {
        let before = self.noted("started").len();
        let app = App(self.command().spawn().unwrap());
        let backend = self.backend_after(before);
        until("the editor shows", PATIENCE, || (self.noted("editor").len() > before).then_some(()));
        until("the app says where its backend is", PATIENCE, || self.announced().is_some().then_some(()));
        // The page has asked the app what it asks at its start.
        std::thread::sleep(Duration::from_secs(1));
        Running { installation: self, app, backend }
    }

    /// The start of the stand-in after the first `before` ones.
    fn backend_after(&self, before: usize) -> Backend {
        until("the backend starts", PATIENCE, || {
            let said: Value = serde_json::from_str(self.noted("started").get(before)?).ok()?;
            let number = |key: &str| u32::try_from(said[key].as_u64().unwrap()).unwrap();
            Some(Backend { pid: number("backend"), tool: number("tool"), port: number("port") as u16 })
        })
    }

    fn announced(&self) -> Option<u64> {
        let text = std::fs::read_to_string(self.data.join("backend.json")).ok()?;
        serde_json::from_str::<Value>(&text).ok()?["port"].as_u64()
    }
}

impl Drop for Installation {
    fn drop(&mut self) {
        if std::thread::panicking() {
            let log = std::fs::read(self.folder.join("app.log")).unwrap_or_default();
            eprintln!("--- app.log\n{}", String::from_utf8_lossy(&log));
            for file in ["started", "stopped", "saved", "editor", "report"] {
                eprintln!("--- {file}: {:?}", self.noted(file));
            }
        }
        let started = self.noted("started");
        for line in started {
            let said: Value = serde_json::from_str(&line).unwrap_or_default();
            for key in ["backend", "tool"] {
                if let Some(pid) = said[key].as_u64().filter(|&pid| is_running(pid as u32)) {
                    kill(pid as u32);
                }
            }
        }
        // Windows lets go of the files of a process a moment after it ended.
        for folder in [&self.data, &self.folder] {
            for _ in 0..50 {
                if std::fs::remove_dir_all(folder).is_ok() || !folder.exists() {
                    break;
                }
                std::thread::sleep(Duration::from_millis(200));
            }
        }
    }
}

/// The process of the app. It ends with the test, also when the start fails:
/// a later start would hand over to it instead of running itself.
struct App(Child);

impl std::ops::Deref for App {
    type Target = Child;

    fn deref(&self) -> &Child {
        &self.0
    }
}

impl std::ops::DerefMut for App {
    fn deref_mut(&mut self) -> &mut Child {
        &mut self.0
    }
}

impl Drop for App {
    fn drop(&mut self) {
        let _ = self.0.kill();
        let _ = self.0.wait();
    }
}

struct Running<'a> {
    installation: &'a Installation,
    app: App,
    backend: Backend,
}

impl Running<'_> {
    /// The app, its backend and the tool have ended, in that order or another.
    fn is_gone(&mut self) {
        let app = &mut self.app;
        until("the app ends", ENDS_WITHIN, || app.try_wait().unwrap().map(|_| ()));
        self.backend.is_gone();
        assert_eq!(self.installation.announced(), None, "backend.json names a backend that is gone");
    }

    /// Windows itself ends a program that has answered the end of the session,
    /// which this test cannot play: there only the rest has to be gone.
    fn is_gone_with_the_session(&mut self) {
        if cfg!(windows) {
            self.backend.is_gone();
        } else {
            self.is_gone();
        }
    }

    fn has_saved(&self) {
        assert!(!self.installation.noted("saved").is_empty(), "the editor was not asked to save");
    }

    fn still_runs(&mut self) {
        assert!(self.app.try_wait().unwrap().is_none(), "the app has ended");
        assert!(is_running(self.backend.pid), "the backend has ended");
        assert!(is_running(self.backend.tool), "the tool has ended");
    }
}

impl Backend {
    fn is_gone(&self) {
        until("the backend ends", ENDS_WITHIN, || (!is_running(self.pid)).then_some(()));
        until("the tool ends", ENDS_WITHIN, || (!is_running(self.tool)).then_some(()));
    }
}

/// End a process where it stands, as a crash does.
fn kill(pid: u32) {
    let pid = pid.to_string();
    if cfg!(windows) {
        let _ = Command::new("taskkill").args(["/PID", &pid, "/F"]).output();
    } else {
        let _ = Command::new("kill").args(["-KILL", &pid]).output();
    }
}

/// The person leaves: the close button on Windows and Linux, Quit in the Dock
/// on macOS, which sends the same request as the menu and Cmd+Q.
#[cfg(windows)]
fn leave(_app: &Child) {
    windows::close_the_main_window();
}

#[cfg(target_os = "linux")]
fn leave(_app: &Child) {
    // Through the window manager, as its close button does it.
    let closed = Command::new("wmctrl").args(["-F", "-c", "stand-in editor"]).status().unwrap();
    assert!(closed.success(), "no window to close");
}

#[cfg(target_os = "macos")]
fn leave(app: &Child) {
    osascript(&format!(
        "ObjC.import('AppKit');
         const app = $.NSRunningApplication.runningApplicationWithProcessIdentifier({});
         if (!app.terminate) throw new Error('the app did not take the request');",
        app.id()
    ));
}

/// The system ends the session and does not wait for a person.
#[cfg(windows)]
fn end_the_session(app: &Child) {
    windows::end_the_session(app.id());
}

#[cfg(target_os = "linux")]
fn end_the_session(app: &Child) {
    assert!(Command::new("kill").args(["-TERM", &app.id().to_string()]).status().unwrap().success());
}

/// The request to quit with the reason "log out", as loginwindow sends it.
#[cfg(target_os = "macos")]
fn end_the_session(app: &Child) {
    osascript(&format!(
        "ObjC.import('Foundation');
         const code = (text) => [...text].reduce((sum, c) => sum * 256 + c.charCodeAt(0), 0);
         const Descriptor = $.NSAppleEventDescriptor;
         const event = Descriptor.appleEventWithEventClassEventIDTargetDescriptorReturnIDTransactionID(
           code('aevt'), code('quit'), Descriptor.descriptorWithProcessIdentifier({}), -1, 0);
         event.setAttributeDescriptorForKeyword(Descriptor.descriptorWithTypeCode(code('logo')), code('why?'));
         const error = Ref();
         event.sendEventWithOptionsTimeoutError(1, 10, error);
         if (error[0] && !error[0].isNil()) throw new Error(ObjC.unwrap(error[0].localizedDescription));",
        app.id()
    ));
}

#[cfg(target_os = "macos")]
fn osascript(script: &str) {
    let done = Command::new("osascript").args(["-l", "JavaScript", "-e", script]).output().unwrap();
    assert!(done.status.success(), "{}", String::from_utf8_lossy(&done.stderr));
}

const INFO_PLIST: &str = r#"<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleExecutable</key><string>bionodulo-desktop</string>
  <key>CFBundleIdentifier</key><string>com.bionodulo.desktop</string>
  <key>CFBundleName</key><string>BioNodulo</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>"#;

#[cfg(windows)]
mod windows {
    use windows_sys::Win32::Foundation::{HWND, LPARAM};
    use windows_sys::Win32::UI::WindowsAndMessaging::{
        EnumWindows, FindWindowW, GetWindowThreadProcessId, SendNotifyMessageW, WM_CLOSE, WM_ENDSESSION,
        WM_QUERYENDSESSION,
    };

    const ENDSESSION_LOGOFF: isize = 0x8000_0000;

    /// The main window is titled after the page it shows.
    pub fn close_the_main_window() {
        let title: Vec<u16> = "stand-in editor\0".encode_utf16().collect();
        // SAFETY: `title` ends with a NUL and lives through the call.
        let window = unsafe { FindWindowW(std::ptr::null(), title.as_ptr()) };
        assert!(!window.is_null(), "no window to close");
        send(window, WM_CLOSE, 0, 0);
    }

    /// Windows asks every window that is not inside another one, also those
    /// nobody sees, and then tells them all.
    pub fn end_the_session(pid: u32) {
        let windows = windows_of(pid);
        assert!(!windows.is_empty(), "no window to tell");
        for (message, wparam) in [(WM_QUERYENDSESSION, 0), (WM_ENDSESSION, 1)] {
            for &window in &windows {
                send(window, message, wparam, ENDSESSION_LOGOFF);
            }
        }
    }

    fn send(window: HWND, message: u32, wparam: usize, lparam: isize) {
        // SAFETY: the messages used here carry no pointer.
        unsafe { SendNotifyMessageW(window, message, wparam, lparam) };
    }

    fn windows_of(pid: u32) -> Vec<HWND> {
        unsafe extern "system" fn keep(window: HWND, found: LPARAM) -> i32 {
            // SAFETY: `found` is the list below, which outlives the call.
            unsafe { (*(found as *mut Vec<HWND>)).push(window) };
            1
        }
        let mut found: Vec<HWND> = Vec::new();
        // SAFETY: `keep` gets a pointer to `found`, which lives through the
        // call; the owner of each window is written to `owner`.
        unsafe {
            EnumWindows(Some(keep), std::ptr::from_mut(&mut found) as LPARAM);
            found.retain(|&window| {
                let mut owner = 0;
                GetWindowThreadProcessId(window, &mut owner);
                owner == pid
            });
        }
        found
    }
}

#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn a1_leaving_saves_and_ends_the_backend_and_its_tool() {
    let installation = Installation::ready();
    let mut running = installation.start();
    running.still_runs();
    assert_eq!(running.backend.port, PORT);

    leave(&running.app);

    running.is_gone();
    running.has_saved();
}

#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn a2_the_end_of_the_session_saves_and_ends_the_backend_and_its_tool() {
    let installation = Installation::ready();
    let mut running = installation.start();

    end_the_session(&running.app);

    running.is_gone_with_the_session();
    running.has_saved();
}

#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn a3_a_shell_that_is_killed_takes_the_backend_and_its_tool_along() {
    let installation = Installation::ready();
    let mut running = installation.start();

    kill(running.app.id());

    let app = &mut running.app;
    until("the app ends", ENDS_WITHIN, || app.try_wait().unwrap().map(|_| ()));
    running.backend.is_gone();
}

#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn b1_leaving_during_a_run_asks_and_the_end_of_the_session_does_not_wait_for_the_answer() {
    let installation = Installation::ready();
    let mut running = installation.start();
    installation.play("queue.json", r#"{"pending": [], "running": [{"run_id": "r1"}]}"#);

    leave(&running.app);
    std::thread::sleep(Duration::from_secs(6));

    running.still_runs();
    assert!(installation.noted("saved").is_empty(), "nobody has decided to leave yet");

    end_the_session(&running.app);

    running.is_gone_with_the_session();
    running.has_saved();
}

#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn b2_a_report_window_does_not_keep_the_app_when_the_main_window_goes() {
    let installation = Installation::ready();
    installation.play("opens-a-report", "");
    let mut running = installation.start();
    until("the report window shows", PATIENCE, || (!installation.noted("report").is_empty()).then_some(()));

    leave(&running.app);

    running.is_gone();
}

/// Not on Windows, where the backend is gone before a second start could come.
#[cfg(unix)]
#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn b3_an_app_that_is_started_while_it_closes_opens_again() {
    let installation = Installation::ready();
    installation.play("stops-slowly", "");
    let mut running = installation.start();

    leave(&running.app);
    std::thread::sleep(Duration::from_secs(3));
    let mut second = App(installation.command().spawn().unwrap());
    until("the second start hands over", ENDS_WITHIN, || second.try_wait().unwrap().map(|_| ()));

    running.is_gone_but_opens_again();
}

#[cfg(unix)]
impl Running<'_> {
    fn is_gone_but_opens_again(&mut self) {
        let app = &mut self.app;
        until("the app ends", ENDS_WITHIN, || app.try_wait().unwrap().map(|_| ()));
        self.backend.is_gone();
        let again = self.installation.backend_after(1);
        assert_ne!(again.pid, self.backend.pid);
        let listed = Command::new("ps").args(["-o", "ppid=", "-p", &again.pid.to_string()]).output().unwrap();
        let app: u32 = String::from_utf8_lossy(&listed.stdout).trim().parse().unwrap();
        assert!(Command::new("kill").args(["-TERM", &app.to_string()]).status().unwrap().success());
        again.is_gone();
    }
}

#[test]
#[ignore = "opens windows; run explicitly in CI"]
fn c1_a_start_ends_the_backend_an_earlier_version_left_and_keeps_its_port() {
    let installation = Installation::ready();
    // Without the option by which it would end by itself, as an earlier
    // version started it.
    let mut left = Command::new(paths::venv_python(&installation.venv()))
        .arg(installation.resources().join("bionodulo-backend").join("main.py"))
        .args(["--host", "127.0.0.1", "--port", &PORT.to_string(), "--project-root"])
        .arg(installation.workspace())
        .env("PYTHONUTF8", "1")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let old = installation.backend_after(0);

    let mut running = installation.start_after_another();

    // This test started it, so it has to ask for its end.
    until("the old backend ends", ENDS_WITHIN, || left.try_wait().unwrap().map(|_| ()));
    old.is_gone();
    assert_eq!(running.backend.port, PORT, "the home port is free again");
    running.still_runs();
    leave(&running.app);
    running.is_gone();
}

impl Installation {
    /// Like [`Self::start`], when the stand-in has run before without the app.
    fn start_after_another(&self) -> Running<'_> {
        let app = App(self.command().spawn().unwrap());
        let backend = self.backend_after(1);
        until("the editor shows", PATIENCE, || (!self.noted("editor").is_empty()).then_some(()));
        std::thread::sleep(Duration::from_secs(1));
        Running { installation: self, app, backend }
    }
}

#[test]
#[ignore = "opens windows and uses the network; run explicitly in CI"]
fn d1_an_installation_builds_its_environment_once() {
    Installation::new().builds_its_environment_once(|_| ());
}

/// The folder an AppImage is mounted at has another name at each start.
#[cfg(target_os = "linux")]
#[test]
#[ignore = "opens windows and uses the network; run explicitly in CI"]
fn d2_an_appimage_builds_its_environment_once_whatever_its_mount_is_called() {
    let first = new_folder(".mount_BioNod");
    let elsewhere = new_folder("bn-leave-home-");
    let home = elsewhere.join(HOME);
    std::fs::create_dir_all(&home).unwrap();
    let file = home.join("BioNodulo.AppImage");
    std::fs::write(&file, "stands for the file that is mounted").unwrap();
    let mut installation = Installation::laid_out(first.clone(), &home);
    installation.mounted_at(&first, &file);

    installation.builds_its_environment_once(|installation| {
        let environment = std::fs::read(installation.workspace().join("environment.json")).unwrap();
        let environment: Value = serde_json::from_slice(&environment).unwrap();
        for (key, value) in environment.as_object().unwrap() {
            assert!(!value.as_str().unwrap().contains(".mount_BioNod"), "{key}={value} leads into the mount");
        }

        let second = new_folder(".mount_BioNod");
        std::fs::remove_dir(&second).unwrap();
        std::fs::rename(&first, &second).unwrap();
        installation.folder.clone_from(&second);
        installation.exe = second.join("usr/bin/bionodulo-desktop");
        installation.mounted_at(&second, &file);
    });
    drop(installation);
    let _ = std::fs::remove_dir_all(elsewhere);
}

#[cfg(target_os = "linux")]
impl Installation {
    /// The variables an AppImage sets before it starts the app: its runtime
    /// says where it is, and its AppRun puts its own folders in front.
    fn mounted_at(&mut self, mount: &Path, file: &Path) {
        let mount = mount.display();
        self.environment = [
            ("HOME", self.data.ancestors().nth(3).unwrap().display().to_string()),
            ("APPIMAGE", file.display().to_string()),
            ("APPDIR", mount.to_string()),
            ("PYTHONHOME", format!("{mount}/usr/")),
            ("PYTHONPATH", format!("{mount}/usr/share/pyshared/:")),
            ("PYTHONDONTWRITEBYTECODE", "1".to_string()),
            ("LD_LIBRARY_PATH", format!("{mount}/usr/lib/:{mount}/usr/lib/x86_64-linux-gnu/:")),
            ("PATH", format!("{mount}/usr/bin/:{mount}/usr/sbin/:{}", std::env::var("PATH").unwrap())),
        ]
        .map(|(key, value)| (key.to_string(), value))
        .to_vec();
    }
}
