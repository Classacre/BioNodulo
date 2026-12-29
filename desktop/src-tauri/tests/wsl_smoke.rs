//! End-to-end smoke test for Windows local execution.
//!
//! Everything else about the WSL path is unit-tested pure logic. This is the
//! part that can only be proven by running it: importing the distribution,
//! installing the engine, and launching the backend so it answers on a port
//! reachable from Windows.
//!
//! Ignored by default because it needs a real Windows host with WSL2, takes
//! several minutes, downloads a Linux userland, and works on the distribution
//! named `BioNodulo`: never run it on a computer where the app is in use.
//! CI runs it explicitly, one test at a time:
//!
//!     cargo test --test wsl_smoke -- --ignored --nocapture --test-threads=1
//!
//! It exists because two bugs shipped that no unit test could have caught: a
//! Windows path handed to the Linux interpreter, and an environment set on
//! wsl.exe that never reached the process inside the distribution. Both killed
//! the backend instantly, with an empty log.

#![cfg(windows)]

use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::time::{Duration, Instant};

use app_lib::wsl::{self, SetupEvent, SetupPhase, WslReadiness};

/// What these tests record as the installed dependency set; the app records
/// the hash of the bundled backend's manifest and its own version.
const STAMP: &str = "5a0c0ffee5a0c0ffee5a0c0ffee5a0c0ffee5a0c0ffee5a0c0ffee5a0c0ffee0";

/// Repository root: this crate is at desktop/src-tauri.
fn repo_root() -> PathBuf {
    Path::new(env!("CARGO_MANIFEST_DIR")).join("..").join("..").canonicalize().expect("repository root")
}

fn scratch() -> PathBuf {
    let data = std::env::temp_dir().join("bionodulo-wsl-smoke");
    std::fs::create_dir_all(&data).expect("scratch directory");
    data
}

fn wsl_command() -> tokio::process::Command {
    let mut cmd = tokio::process::Command::new("wsl.exe");
    cmd.creation_flags(0x0800_0000);
    cmd
}

/// Run `script` in the distribution and return what it printed.
async fn in_distribution(script: &str) -> (bool, String) {
    let output = wsl_command()
        .args(wsl::exec_args("/", "sh", &["-lc".to_string(), script.to_string()]))
        .output()
        .await
        .expect("run a command in the distribution");
    (output.status.success(), String::from_utf8_lossy(&output.stdout).trim().to_string())
}

/// Set local execution up the way the app does, from the Windows-side
/// checkout instead of the resources directory. Returns the phases it went
/// through.
async fn set_up() -> Vec<SetupPhase> {
    let mut phases = Vec::new();
    let mut report = |event: SetupEvent<'_>| match event {
        SetupEvent::Phase { phase, label, .. } => {
            if phases.last() != Some(&phase) {
                eprintln!("[smoke] {label}");
                phases.push(phase);
            }
        }
        SetupEvent::Log(line) => eprintln!("[smoke]   {line}"),
    };
    wsl::runtime::provision(&scratch(), &mut report).await.expect("provision the distribution");
    wsl::runtime::install_backend(&repo_root(), STAMP, &mut report).await.expect("install the engine");
    phases
}

async fn assert_wsl_is_usable() {
    let state = wsl::runtime::readiness(false, true).await.state;
    assert!(
        !matches!(
            state,
            WslReadiness::NotInstalled | WslReadiness::NotAnswering | WslReadiness::RebootRequired
        ),
        "WSL2 is not usable on this machine: {}",
        state.message()
    );
}

/// What one start of the backend showed.
struct Look {
    /// Whether it answered on loopback from Windows within the time.
    reached: bool,
    /// The local addresses it listened on, in the hexadecimal form of
    /// `/proc/net/tcp` and `/proc/net/tcp6`.
    listening_on: Vec<String>,
    /// The addresses of the distribution itself that took a connection from
    /// Windows, out of those that were tried.
    own_addresses: Vec<String>,
    open_addresses: Vec<String>,
}

/// The local addresses of the sockets that listen on `port` in what
/// `/proc/net/tcp` and `/proc/net/tcp6` hold.
fn listeners_in(table: &str, port: u16) -> Vec<String> {
    const LISTEN: &str = "0A";
    let wanted = format!("{port:04X}");
    table
        .lines()
        .filter_map(|line| {
            let columns: Vec<&str> = line.split_whitespace().collect();
            let (address, port) = columns.get(1)?.rsplit_once(':')?;
            (port == wanted && columns.get(3) == Some(&LISTEN)).then(|| address.to_string())
        })
        .collect()
}

/// Launch the backend through the same argument builder the app uses, on the
/// address the app gives it, wait until it answers on loopback from Windows,
/// look at who else could reach it, and stop it the way the app does.
async fn launch_and_look(port: u16) -> Look {
    let root = repo_root();
    let workdir = wsl::to_wsl_path(&root).expect("translate the repository path");
    let script = wsl::to_wsl_path(&root.join("main.py")).expect("translate the entry script");
    let argv = wsl::backend_argv(
        &workdir,
        &wsl::linux_python(),
        &script,
        &[
            "--host".into(),
            wsl::BIND_HOST.into(),
            "--port".into(),
            port.to_string(),
            "--project-root".into(),
            wsl::linux_workspace(),
        ],
        &[
            ("PYTHONPATH".into(), workdir.clone()),
            ("PYTHONUNBUFFERED".into(), "1".into()),
            ("PYTHONPYCACHEPREFIX".into(), wsl::pycache_path()),
            ("VIRTUAL_ENV".into(), wsl::venv_path()),
            ("BIONODULO_HOST".into(), wsl::BIND_HOST.into()),
            ("BIONODULO_PORT".into(), port.to_string()),
            ("BIONODULO_ALLOWED_HOSTS".into(), "localhost".into()),
            ("BIONODULO_CORS_ALLOW_LOOPBACK".into(), "1".into()),
        ],
    );

    let mut child = wsl_command()
        .args(&argv)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn the backend");

    let client = reqwest::Client::builder().timeout(Duration::from_secs(3)).build().expect("http client");

    let deadline = Instant::now() + Duration::from_secs(180);
    let mut reached = false;
    while Instant::now() < deadline && !reached {
        if let Ok(Some(status)) = child.try_wait() {
            let output = child.wait_with_output().await.expect("collect output");
            panic!(
                "backend exited ({status}) before answering.\nstdout:\n{}\nstderr:\n{}",
                String::from_utf8_lossy(&output.stdout),
                String::from_utf8_lossy(&output.stderr),
            );
        }
        if let Ok(response) = client.get(format!("http://127.0.0.1:{port}/api/health")).send().await {
            reached = response.status().is_success();
        }
        tokio::time::sleep(Duration::from_millis(500)).await;
    }

    let (_, table) = in_distribution("cat /proc/net/tcp /proc/net/tcp6 2>/dev/null").await;
    let listening_on = listeners_in(&table, port);
    let (_, addresses) = in_distribution("hostname -I").await;
    let own_addresses: Vec<String> = addresses
        .split_whitespace()
        .filter(|address| address.parse::<std::net::Ipv4Addr>().is_ok())
        .map(str::to_string)
        .collect();
    let mut open_addresses = Vec::new();
    for address in &own_addresses {
        let connecting = tokio::net::TcpStream::connect((address.as_str(), port));
        if matches!(tokio::time::timeout(Duration::from_secs(5), connecting).await, Ok(Ok(_))) {
            open_addresses.push(address.clone());
        }
    }

    // Stop it the way the app does. Killing wsl.exe alone can leave the Linux
    // process running, holding the port and the VM.
    wsl::runtime::stop_backend(&mut child, port, Duration::from_secs(10)).await;
    let (still_there, leftover) =
        in_distribution(&format!("pgrep -a -f '{}'", wsl::backend_pattern(port))).await;
    assert!(!still_there, "a backend process outlived the stop:\n{leftover}");
    Look { reached, listening_on, own_addresses, open_addresses }
}

/// This is the run that decides whether the app may listen on loopback alone:
/// no unit test can say whether Windows hands `127.0.0.1` through to it.
#[tokio::test]
#[ignore = "needs a Windows host with WSL2; run with --ignored"]
async fn the_backend_answers_on_loopback_from_windows_and_nowhere_else() {
    assert_wsl_is_usable().await;
    set_up().await;

    let port = wsl::MIN_FORWARDED_PORT;
    let look = launch_and_look(port).await;

    // Reachable from Windows. This is the assertion that matters: a backend
    // nobody can reach from the host would pass every unit test.
    assert!(look.reached, "loopback forwarding did not reach the backend on 127.0.0.1:{port}");
    eprintln!("[smoke] the engine was reached from Windows over 127.0.0.1:{port}");

    // 127.0.0.1 in the byte order of the kernel's table.
    assert_eq!(look.listening_on, ["0100007F"], "the backend listens on more than loopback");
    assert!(!look.own_addresses.is_empty(), "the distribution named no address of its own to try");
    assert!(
        look.open_addresses.is_empty(),
        "the backend also answers on the distribution's own address: {:?}",
        look.open_addresses
    );
    eprintln!("[smoke] it does not answer on the distribution's own address {:?}", look.own_addresses);

    // The interpreter kept its compiled modules where the app told it to.
    let (compiled, _) = in_distribution(&format!("test -d {}", wsl::pycache_path())).await;
    assert!(compiled, "no bytecode cache at {}", wsl::pycache_path());
}

/// Needs no WSL: the reader of the kernel's table of sockets.
#[test]
fn only_listening_sockets_on_the_port_count() {
    let table = "  sl  local_address rem_address   st tx_queue rx_queue\n\
                 0: 0100007F:206C 00000000:0000 0A 00000000:00000000\n\
                 1: 0100007F:206C 0100007F:C350 01 00000000:00000000\n\
                 2: 00000000:206D 00000000:0000 0A 00000000:00000000\n\
                 0: 00000000000000000000000000000000:206C 0:0000 0A 00000000:00000000\n";
    assert_eq!(listeners_in(table, 8300), ["0100007F", "00000000000000000000000000000000"]);
    assert_eq!(listeners_in(table, 8301), ["00000000"]);
}

#[tokio::test]
#[ignore = "needs a Windows host with WSL2; run with --ignored"]
async fn setting_up_again_keeps_the_distribution_and_fails_nothing() {
    assert_wsl_is_usable().await;
    set_up().await;
    let (wrote, _) = in_distribution(&format!("echo kept > {}/.smoke-kept", wsl::linux_workspace())).await;
    assert!(wrote, "could not write into the workspace");

    let phases = set_up().await;

    assert!(
        !phases.contains(&SetupPhase::Download) && !phases.contains(&SetupPhase::Import),
        "a registered distribution was fetched or imported again: {phases:?}"
    );
    let (_, kept) = in_distribution(&format!("cat {}/.smoke-kept", wsl::linux_workspace())).await;
    assert_eq!(kept, "kept", "the workspace did not survive a second setup");
    assert!(!wsl::import_archive(&scratch()).exists(), "the archive was kept next to the disk image");

    let readiness = wsl::runtime::readiness(true, true).await;
    assert_eq!(readiness.state, WslReadiness::Ready);
    assert_eq!(readiness.stamp.as_deref(), Some(STAMP));
}

#[tokio::test]
#[ignore = "needs a Windows host with WSL2; run with --ignored"]
async fn a_removed_venv_is_reported_and_setup_brings_it_back() {
    assert_wsl_is_usable().await;
    set_up().await;

    let (removed, _) = in_distribution(&format!("rm -rf {}", wsl::venv_path())).await;
    assert!(removed, "could not remove the venv");
    let readiness = wsl::runtime::readiness(true, true).await;
    assert_eq!(readiness.state, WslReadiness::EngineMissing);
    assert_eq!(readiness.stamp, None);

    let phases = set_up().await;
    assert!(phases.contains(&SetupPhase::System), "the venv was not created again: {phases:?}");
    assert!(!phases.contains(&SetupPhase::Import), "{phases:?}");
    assert_eq!(wsl::runtime::readiness(true, true).await.state, WslReadiness::Ready);
}

#[tokio::test]
#[ignore = "needs a Windows host with WSL2; run with --ignored"]
async fn the_workspace_is_writable_and_lives_on_ext4() {
    // A workspace silently landing on /mnt/c would still work, just ~10x
    // slower on every file operation -- the kind of regression nobody notices
    // until a run takes all afternoon.
    assert_wsl_is_usable().await;
    set_up().await;
    let script = format!(
        "set -e; mkdir -p {0}; touch {0}/.probe; df --output=fstype {0} | tail -1",
        wsl::linux_workspace()
    );
    let (ok, fstype) = in_distribution(&script).await;

    assert!(ok, "probe failed: {fstype}");
    assert!(fstype.contains("ext4"), "workspace is on {fstype:?}, expected ext4");
}
