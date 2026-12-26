//! Local workflow execution on Windows, via a private WSL2 distribution.
//!
//! Windows cannot run these workflows natively: every tool comes from bioconda,
//! which publishes no win-64 packages. WSL2 gives a real linux-64 userland on
//! the same machine, and the committed environment locks apply unchanged.
//!
//! Four constraints from the platform shape everything here:
//!
//! * **Enabling WSL needs administrator once.** `VirtualMachinePlatform` is a
//!   machine-wide optional component. There is no supported way around it, so
//!   the app detects the situation and hands the user an exact command rather
//!   than pretending it can self-install.
//! * **`wsl --import` does not need elevation** and does not touch the Store,
//!   so once WSL exists we provision a private distro without admin rights and
//!   without group policy blocking us.
//! * **`/mnt/c` is roughly ten times slower** than ext4 (9P, uncached, a host
//!   round trip per stat). The workspace therefore lives inside the distro and
//!   is reached from Windows through `\\wsl.localhost`, not the other way
//!   round.
//! * **localhost forwarding is not a stable contract.** It breaks after
//!   sleep/wake, under VPN filter drivers, and historically on low ports. The
//!   backend binds 0.0.0.0 on a high port and the caller is given both
//!   candidate URLs to try, loopback first.

use std::path::{Path, PathBuf};

/// Name of the private distribution. Deliberately not a user's own distro: we
/// install a pinned userland and must never mutate something they rely on.
pub const DISTRO: &str = "BioNodulo";

/// Ports at or below this have a documented history of not being forwarded to
/// the Windows host (microsoft/WSL#5942). Stay well clear.
pub const MIN_FORWARDED_PORT: u16 = 8300;

/// Enforced at compile time so lowering the constant into the range that is
/// known not to forward fails the build rather than a user's first run.
const _: () = assert!(MIN_FORWARDED_PORT > 3088);

/// Where the distro keeps its own state, inside ext4 rather than on /mnt/c.
pub const LINUX_HOME: &str = "/opt/bionodulo";

/// Why local execution is unavailable, and what the user can do about it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum WslReadiness {
    /// Provisioned and usable.
    Ready,
    /// WSL itself is missing; enabling it requires an elevated command.
    NotInstalled,
    /// WSL has worked here, or works, but did not answer this time.
    NotAnswering,
    /// The installer enabled WSL, but Windows has not restarted yet.
    RebootRequired,
    /// WSL exists but our distribution has not been imported yet.
    DistroMissing,
    /// Our distribution is registered as WSL version 1, which cannot run our
    /// userland.
    Version1Only,
    /// The distribution is there, but the Python environment the backend runs
    /// in is not: an earlier setup stopped half-way, or it was removed.
    EngineMissing,
}

impl WslReadiness {
    /// Message shown to the user, in their terms, with the next action.
    pub fn message(&self) -> String {
        match self {
            Self::Ready => "Local execution is ready.".into(),
            Self::NotInstalled => "Windows cannot run these tools directly, so local \
                 execution uses WSL2. Enabling it is a one-time step that needs \
                 administrator rights: open PowerShell as administrator, run \
                 `wsl --install --no-distribution`, then restart Windows. Running on the \
                 cloud needs no setup at all."
                .into(),
            // One line: the error page quotes the first one. What helps nearly
            // always comes first, the command for administrators last.
            Self::NotAnswering => "WSL2, which runs workflows on this PC, did not answer. That \
                 happens when the PC has just started or woken up, or while Windows updates WSL: \
                 wait a moment and try again. If it stays like this, restart Windows. Only if WSL \
                 was removed from this PC, enable it again: open PowerShell as administrator, run \
                 `wsl --install --no-distribution`, then restart Windows."
                .into(),
            Self::RebootRequired => "BioNodulo enabled WSL2 during installation, but \
                 Windows needs to restart before workflows can run on this PC. Until then \
                 they will run on the cloud."
                .into(),
            Self::DistroMissing => format!(
                "WSL2 is enabled but the {DISTRO} environment has not been set up yet. \
                 This downloads a small Linux userland and needs no administrator rights."
            ),
            Self::Version1Only => format!(
                "The {DISTRO} Linux environment is registered as WSL version 1, which cannot \
                 run these tools. Run `wsl --set-version {DISTRO} 2` in PowerShell, then set up \
                 local execution again."
            ),
            Self::EngineMissing => format!(
                "The {DISTRO} Linux environment is on this PC, but the engine inside it is \
                 missing or incomplete. Setting local execution up again installs it and keeps \
                 the workspace and results that are there."
            ),
        }
    }

    /// Stable identifier for the UI to branch on.
    pub fn state_key(&self) -> &'static str {
        match self {
            Self::Ready => "ready",
            Self::NotInstalled => "wsl-missing",
            Self::NotAnswering => "wsl-not-answering",
            Self::RebootRequired => "reboot-required",
            Self::DistroMissing => "distro-missing",
            Self::Version1Only => "wsl-v1",
            Self::EngineMissing => "engine-missing",
        }
    }

    /// Whether the user can resolve this without an administrator.
    pub fn user_fixable(&self) -> bool {
        // A pending restart is the user's to perform, but not from inside this
        // wizard, so it is grouped with the states we cannot resolve here.
        // Setup needs a WSL that answers, so it cannot help one that does not.
        matches!(self, Self::DistroMissing | Self::Version1Only | Self::EngineMissing)
    }

    /// Whether our distribution is known to be registered, so that removing it
    /// is on offer.
    pub fn registered(&self) -> bool {
        matches!(self, Self::Ready | Self::Version1Only | Self::EngineMissing)
    }
}

/// What the probes of one readiness check found.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Probe {
    /// `wsl --status` succeeded.
    pub wsl_answers: bool,
    /// `wsl --list --verbose` said which distributions there are.
    pub list_answers: bool,
    /// The installer recorded that Windows has to restart for WSL.
    pub restart_flagged: bool,
    /// `wsl --status` has succeeded on this installation before.
    pub worked_before: bool,
    /// The WSL version our distribution is registered with, when it is.
    pub version: Option<u8>,
    /// Whether the distribution's venv interpreter is there; `None` when the
    /// distribution was not or could not be asked.
    pub engine_present: Option<bool>,
}

/// The readiness the probes add up to.
pub fn readiness_of(probe: &Probe) -> WslReadiness {
    if !probe.wsl_answers {
        // The installer's flag is deleted only by the uninstaller. Once WSL
        // has answered, a later failure has another cause: neither a restart
        // nor installing WSL is the advice to give. Where it never answered, a
        // timeout counts as not installed, because the stub some versions of
        // Windows ship as wsl.exe waits for a key press.
        return if probe.worked_before {
            WslReadiness::NotAnswering
        } else if probe.restart_flagged {
            WslReadiness::RebootRequired
        } else {
            WslReadiness::NotInstalled
        };
    }
    match probe.version {
        None if !probe.list_answers => WslReadiness::NotAnswering,
        None => WslReadiness::DistroMissing,
        Some(1) => WslReadiness::Version1Only,
        // A distribution that could not be asked is not called incomplete:
        // the start itself then says what is wrong with it.
        Some(_) if probe.engine_present == Some(false) => WslReadiness::EngineMissing,
        Some(_) => WslReadiness::Ready,
    }
}

/// One step of setting local execution up, with its share of the whole.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SetupPhase {
    /// Fetch the root filesystem.
    Download,
    /// Register it with WSL.
    Import,
    /// Configure the distribution and install its system Python.
    System,
    /// Install the engine and its packages into the distribution's venv.
    Engine,
    /// Check that the engine imports.
    Verify,
}

impl SetupPhase {
    pub const ALL: [SetupPhase; 5] = [Self::Download, Self::Import, Self::System, Self::Engine, Self::Verify];

    /// Stable identifier for the pages.
    pub fn id(self) -> &'static str {
        match self {
            Self::Download => "download",
            Self::Import => "import",
            Self::System => "system",
            Self::Engine => "engine",
            Self::Verify => "verify",
        }
    }

    /// Where this phase starts and ends on the progress bar. The download and
    /// the two installs are what takes minutes.
    pub fn span(self) -> (f64, f64) {
        match self {
            Self::Download => (0.0, 0.35),
            Self::Import => (0.35, 0.45),
            Self::System => (0.45, 0.70),
            Self::Engine => (0.70, 0.95),
            Self::Verify => (0.95, 1.0),
        }
    }

    /// The overall fraction when `within` (0 to 1) of this phase is done.
    pub fn fraction(self, within: f64) -> f64 {
        let (start, end) = self.span();
        start + (end - start) * within.clamp(0.0, 1.0)
    }
}

/// What setup tells whoever shows its progress.
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum SetupEvent<'a> {
    /// A phase began or moved on; `within` is how much of it is done.
    Phase { phase: SetupPhase, label: &'a str, within: f64 },
    /// One line a tool printed (apt, pip, wsl.exe).
    Log(&'a str),
}

/// The headline while the root filesystem downloads.
pub fn download_label(done: u64, total: Option<u64>) -> String {
    const MIB: u64 = 1024 * 1024;
    match total {
        Some(total) if total > 0 => {
            format!("Downloading the Linux environment ({} of {} MB)…", done / MIB, total.div_ceil(MIB))
        }
        _ => format!("Downloading the Linux environment ({} MB)…", done / MIB),
    }
}

/// Free space the drive of the app data needs before the distribution is
/// imported: the archive, the disk image it becomes, and the packages
/// installed into it.
pub const MIN_FREE_BYTES: u64 = 8 * 1024 * 1024 * 1024;

/// Why setup cannot start on a drive with `free` bytes left; `None` when
/// there is room, or when the system did not say.
pub fn disk_space_problem(free: Option<u64>, dir: &Path) -> Option<String> {
    const GIB: f64 = 1024.0 * 1024.0 * 1024.0;
    let free = free.filter(|&free| free < MIN_FREE_BYTES)?;
    Some(format!(
        "Not enough free disk space for local execution: the drive of \"{}\" has {:.1} GB \
         free and the Linux environment needs {:.0} GB. Free some space and try again; running \
         on the cloud needs none.",
        dir.display(),
        free as f64 / GIB,
        MIN_FREE_BYTES as f64 / GIB,
    ))
}

/// Translate a Windows path to its WSL equivalent.
///
/// Implemented directly rather than by shelling out to `wslpath` because this
/// runs on every path crossing the boundary and a process spawn per path is
/// visible. UNC paths have no `/mnt` form and are returned as an error so the
/// caller can fall back to `wslpath` or refuse the file.
pub fn to_wsl_path(path: &Path) -> Result<String, String> {
    let mut raw = path.to_string_lossy().replace('\\', "/");

    // Windows hands out extended-length paths (\\?\C:\...) from canonicalize
    // and several shell APIs. Those denote an ordinary drive path, so strip the
    // prefix rather than mistaking the leading slashes for a network share.
    if let Some(rest) = raw.strip_prefix("//?/") {
        raw = match rest.strip_prefix("UNC/") {
            // \\?\UNC\server\share is genuinely a network path.
            Some(share) => format!("//{share}"),
            None => rest.to_string(),
        };
    }

    if raw.starts_with("//") {
        return Err(format!(
            "Network paths like \"{raw}\" are not reachable from the local Linux environment. \
             Copy the file to a local drive first."
        ));
    }

    let bytes = raw.as_bytes();
    let is_drive = bytes.len() >= 2
        && bytes[0].is_ascii_alphabetic()
        && bytes[1] == b':'
        && (bytes.len() == 2 || bytes[2] == b'/');
    if !is_drive {
        // Already a POSIX path (or a relative one); pass through untouched.
        return Ok(raw);
    }

    let drive = (bytes[0] as char).to_ascii_lowercase();
    let rest = raw[2..].trim_start_matches('/');
    if rest.is_empty() {
        Ok(format!("/mnt/{drive}"))
    } else {
        Ok(format!("/mnt/{drive}/{rest}"))
    }
}

/// Windows-visible path for a location inside the distribution.
///
/// Files under this share are on ext4, so tools inside WSL read them at full
/// speed while Explorer and file dialogs can still open them.
pub fn windows_share_path(linux_path: &str) -> String {
    let trimmed = linux_path.trim_start_matches('/').replace('/', "\\");
    format!("\\\\wsl.localhost\\{DISTRO}\\{trimmed}")
}

/// Arguments for running a command inside the distribution.
///
/// `--cd` sets the working directory inside Linux; without it wsl.exe inherits
/// the Windows working directory and lands the process in `/mnt/c/...`, which
/// is both slow and surprising.
pub fn exec_args(working_dir: &str, program: &str, program_args: &[String]) -> Vec<String> {
    let mut args = vec![
        "--distribution".to_string(),
        DISTRO.to_string(),
        "--cd".to_string(),
        working_dir.to_string(),
        "--exec".to_string(),
        program.to_string(),
    ];
    args.extend(program_args.iter().cloned());
    args
}

/// Full wsl.exe argument list for launching the backend inside the distro.
///
/// Two things make this more than `exec_args` plus a script name, and getting
/// either wrong kills the backend instantly with nothing in the logs:
///
/// * every path must already be a Linux path. A Windows path handed to the
///   Linux interpreter simply does not exist.
/// * environment variables set on the wsl.exe process do **not** reach the
///   Linux process -- WSL forwards only what WSLENV names. The environment is
///   therefore passed explicitly by running the interpreter under `env`.
pub fn backend_argv(
    working_dir: &str,
    python: &str,
    script: &str,
    app_args: &[String],
    envs: &[(String, String)],
) -> Vec<String> {
    let mut args = vec![
        "--distribution".to_string(),
        DISTRO.to_string(),
        "--cd".to_string(),
        working_dir.to_string(),
        "--exec".to_string(),
        // /usr/bin/env, not a shell: argv is passed through untouched, so a
        // value containing spaces needs no quoting and cannot be re-split.
        "env".to_string(),
    ];
    for (key, value) in envs {
        args.push(format!("{key}={value}"));
    }
    args.push(python.to_string());
    args.push(script.to_string());
    args.extend(app_args.iter().cloned());
    args
}

/// A `pkill -f` / `pgrep -f` pattern that matches the command line of the
/// backend listening on `port`, and no other process.
///
/// `[.]` rather than `\.`: no backslash has to survive the Windows argument
/// quoting on the way through wsl.exe. The port must end the match, or 830
/// would also match 8300.
pub fn backend_pattern(bind_host: &str, port: u16) -> String {
    let host = bind_host.replace('.', "[.]");
    format!("main[.]py --host {host} --port {port}( |$)")
}

/// wsl.exe arguments that send `signal` (`TERM`, `KILL`) to the backend
/// listening on `port` inside the distribution.
///
/// Killing wsl.exe on Windows does not reliably end the Linux process it
/// started, so stopping the backend has to happen inside the distribution.
pub fn signal_backend_args(signal: &str, bind_host: &str, port: u16) -> Vec<String> {
    vec![
        "--distribution".to_string(),
        DISTRO.to_string(),
        "--exec".to_string(),
        "pkill".to_string(),
        format!("-{signal}"),
        "-f".to_string(),
        backend_pattern(bind_host, port),
    ]
}

/// `sh` text that ends the backend listening on `port` and everything it
/// started. KILL cannot be caught, so the backend does not get to end its tool
/// processes, and without this they would be left running under init. The
/// children of a process are looked up before it is ended, while they still
/// name it as their parent.
///
/// The text holds no double quote and no backslash: neither survives the
/// Windows argument quoting on the way through wsl.exe unchanged.
pub fn kill_tree_script(bind_host: &str, port: u16) -> String {
    let pattern = backend_pattern(bind_host, port);
    format!(
        "end_tree() {{ for c in $(pgrep -P $1); do end_tree $c; done; kill -KILL $1 2>/dev/null; }}; \
         for p in $(pgrep -f '{pattern}'); do end_tree $p; done; true"
    )
}

/// `sh` text that ends a backend still listening on one of `ports` from an
/// earlier run: TERM first, so that it can shut down, then the whole tree
/// once `wait_fifths` fifths of a second have passed. Prints `ended <port>`
/// for each backend it found.
pub fn end_strays_script(bind_host: &str, ports: &[u16], wait_fifths: u32) -> String {
    ports
        .iter()
        .map(|&port| {
            let pattern = backend_pattern(bind_host, port);
            let kill_tree = kill_tree_script(bind_host, port);
            format!(
                "if pgrep -f '{pattern}' > /dev/null; then pkill -TERM -f '{pattern}'; n=0; \
                 while pgrep -f '{pattern}' > /dev/null && [ $n -lt {wait_fifths} ]; \
                 do sleep 0.2; n=$((n+1)); done; {kill_tree}; echo ended {port}; fi"
            )
        })
        .collect::<Vec<_>>()
        .join("; ")
}

/// The Host names the backend accepts when it runs inside the distribution:
/// the loopback names, plus the distribution's own address when it is known,
/// because the shell falls back to that address when loopback forwarding is
/// broken. Without an address this is the backend's `localhost` shorthand.
pub fn allowed_hosts(vm_ip: Option<&str>) -> String {
    match vm_ip {
        Some(ip) => format!("localhost,127.0.0.1,[::1],{ip}"),
        None => "localhost".to_string(),
    }
}

/// Arguments that import the distribution from a rootfs tarball.
pub fn import_args(install_dir: &Path, tarball: &Path) -> Vec<String> {
    vec![
        "--import".to_string(),
        DISTRO.to_string(),
        install_dir.to_string_lossy().into_owned(),
        tarball.to_string_lossy().into_owned(),
        "--version".to_string(),
        "2".to_string(),
    ]
}

/// The WSL version our distribution is registered with, from the output of
/// `wsl --list --verbose`; `None` when it is not listed.
///
/// The row of our own distribution decides, not WSL's default version: the
/// import pins version 2 whatever the default is. Only the first and the last
/// column are read, so a translated header or state does not matter. Callers
/// decode the output first; stray NUL and BOM characters that survive a lossy
/// decode are dropped here.
pub fn registered_version(listing: &str) -> Option<u8> {
    listing.lines().find_map(|line| {
        let line = line.replace(['\u{0}', '\u{feff}'], "");
        // The default distribution is marked with a leading asterisk.
        let mut columns = line.trim().trim_start_matches('*').split_whitespace();
        if columns.next()? != DISTRO {
            return None;
        }
        // A version column this build cannot read is taken as the 2 the
        // import asked for.
        Some(columns.last().and_then(|version| version.parse().ok()).unwrap_or(2))
    })
}

/// The error code of the WSL service in what wsl.exe printed, such as
/// `Wsl/Service/E_UNEXPECTED`: WSL is there but does not work right now. A code
/// that only says there is no such distribution is an answer and not one of
/// these.
pub fn service_error(output: &str) -> Option<&str> {
    output.split_whitespace().map(|word| word.trim_matches(|c: char| !c.is_ascii_alphanumeric())).find(
        |word| {
            crate::failure::is_wsl_error_code(word)
                && word.starts_with("Wsl/Service/")
                && !word.ends_with("DISTRO_NOT_FOUND")
        },
    )
}

/// Decode what a wsl.exe invocation printed.
///
/// An older wsl.exe that does not know `WSL_UTF8` (see `wsl_command`) writes
/// its own messages (listings, errors) as UTF-16LE, while a
/// program it runs inside the distribution writes UTF-8 through the same
/// pipe. Text in UTF-16 has a NUL in every ASCII character, line ends
/// included, and UTF-8 text from a Linux tool has none, so that tells them
/// apart. Decoding everything of even length as UTF-16 turned an address like
/// `172.24.160.3` into two-byte nonsense whenever its length happened to be
/// even.
pub fn decode_wsl_output(bytes: &[u8]) -> String {
    if bytes.len() % 2 != 0 || !bytes.contains(&0) {
        return String::from_utf8_lossy(bytes).into_owned();
    }
    let units: Vec<u16> = bytes.chunks_exact(2).map(|pair| u16::from_le_bytes([pair[0], pair[1]])).collect();
    match String::from_utf16(&units) {
        Ok(text) => text,
        Err(_) => String::from_utf8_lossy(bytes).into_owned(),
    }
}

/// Extract the distribution's IP from `hostname -I`.
///
/// Used only as a fallback: loopback forwarding is preferred because the VM
/// address changes across restarts.
pub fn parse_vm_ip(output: &str) -> Option<String> {
    output
        .split_whitespace()
        .find(|token| token.contains('.') && token.parse::<std::net::Ipv4Addr>().is_ok())
        .map(str::to_string)
}

/// Candidate base URLs for the backend, in the order they should be tried.
///
/// Loopback first because it survives VM restarts; the mirrored address second
/// because loopback forwarding is the part that breaks under VPNs and after
/// sleep/wake.
pub fn candidate_urls(port: u16, vm_ip: Option<&str>) -> Vec<String> {
    let mut urls = vec![format!("http://127.0.0.1:{port}")];
    if let Some(ip) = vm_ip {
        urls.push(format!("http://{ip}:{port}"));
    }
    urls
}

/// Path inside the distribution for a workspace directory.
pub fn linux_workspace() -> String {
    format!("{LINUX_HOME}/workspace")
}

/// Virtualenv inside the distribution. On ext4, never under /mnt.
pub fn venv_path() -> String {
    format!("{LINUX_HOME}/venv")
}

/// Where the distribution records which dependency set its venv holds.
pub fn stamp_path() -> String {
    format!("{LINUX_HOME}/.bionodulo-stamp")
}

/// Where the Linux interpreter writes compiled modules. The sources are read
/// from the Windows drive, where writing them next to the source is slow and,
/// in a per-machine install, not allowed.
pub fn pycache_path() -> String {
    format!("{LINUX_HOME}/pycache")
}

/// What `engine_probe_script` prints for a venv interpreter that is there.
const ENGINE_PRESENT: &str = "engine-present";
const ENGINE_ABSENT: &str = "engine-absent";
/// What `configure_script` prints when it replaced `/etc/wsl.conf`.
const CONF_WRITTEN: &str = "wsl-conf-written";

/// `sh` text that says whether the venv interpreter exists and, when it does,
/// prints the dependency stamp.
pub fn engine_probe_script() -> String {
    format!(
        "if [ -x {} ]; then echo {ENGINE_PRESENT}; cat {} 2>/dev/null; echo; \
         else echo {ENGINE_ABSENT}; fi",
        linux_python(),
        stamp_path()
    )
}

/// Read the answer of [`engine_probe_script`]: whether the interpreter is
/// there (`None` when the script did not get to say), and the stamp.
pub fn parse_engine_probe(output: &str) -> (Option<bool>, Option<String>) {
    let mut lines = output.lines().map(str::trim).filter(|line| !line.is_empty());
    while let Some(line) = lines.next() {
        if line == ENGINE_ABSENT {
            return (Some(false), None);
        }
        if line == ENGINE_PRESENT {
            return (Some(true), lines.next().filter(|stamp| is_stamp(stamp)).map(str::to_string));
        }
    }
    (None, None)
}

/// A dependency stamp is a SHA-256 in lower-case hex.
pub fn is_stamp(text: &str) -> bool {
    text.len() == 64 && text.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

/// `sh` text that prepares the distribution: the workspace on ext4, and a
/// `/etc/wsl.conf` that keeps the Windows PATH out. The file is replaced only
/// when it differs, and the script says so, because WSL reads it when the
/// distribution starts: the caller then has to stop the distribution.
pub fn configure_script() -> String {
    format!(
        "set -e; mkdir -p {LINUX_HOME}/workspace; \
         printf '[automount]\\nenabled=true\\n[interop]\\nappendWindowsPath=false\\n' \
         > {LINUX_HOME}/wsl.conf.new; \
         if cmp -s {LINUX_HOME}/wsl.conf.new /etc/wsl.conf; then rm -f {LINUX_HOME}/wsl.conf.new; \
         else mv {LINUX_HOME}/wsl.conf.new /etc/wsl.conf; echo {CONF_WRITTEN}; fi"
    )
}

/// `sh` text that installs the system Python and creates the venv.
pub fn system_script() -> String {
    format!(
        "set -e; export DEBIAN_FRONTEND=noninteractive; apt-get -q update; \
         apt-get -q install -y python3 python3-venv python3-pip; python3 -m venv {}",
        venv_path()
    )
}

/// `sh` text that installs the engine from `linux_backend` (a Linux path)
/// into the venv. The stamp goes first: an install that stops half-way must
/// not leave a stamp that calls the environment complete.
pub fn install_script(linux_backend: &str) -> String {
    format!(
        "set -e; rm -f {}; {}/bin/pip install --progress-bar off -e {}",
        stamp_path(),
        venv_path(),
        shell_quote(linux_backend)
    )
}

/// `sh` text that records `stamp` as the installed dependency set.
pub fn write_stamp_script(stamp: &str) -> Result<String, String> {
    if !is_stamp(stamp) {
        return Err(format!("not a dependency stamp: {stamp:?}"));
    }
    Ok(format!("set -e; printf %s '{stamp}' > {}", stamp_path()))
}

/// What the engine check imports: the backend itself and the server it runs
/// on.
pub const VERIFY_IMPORTS: &str = "import bionodulo, uvicorn, fastapi";

/// One line of a tool's output, as shown and kept, without its line end or a
/// byte-order mark. `None` for a line left empty.
///
/// An older wsl.exe that does not know `WSL_UTF8` writes its own messages as
/// UTF-16, and the reader cuts the stream behind every byte 0x0A: a line then
/// ends in the first half of its line feed, and the next one starts with the
/// second half, a NUL. (A UTF-16 character whose low byte is 0x0A is cut in two
/// the same way, and stays garbled.)
pub fn clean_line(bytes: &[u8]) -> Option<String> {
    // Only the line feed goes here: the carriage return before it holds the
    // one NUL of a line of Chinese or Russian text.
    let mut line = bytes.strip_suffix(b"\n").unwrap_or(bytes);
    if let [0, rest @ ..] = line {
        // In a first line the NUL can be half of a letter such as U+0100: then
        // the length is even, and the carriage return holds another one.
        if line.len() % 2 != 0 || !rest.contains(&0) {
            line = rest;
        }
    }
    let text = if line.len() % 2 == 0 && line.contains(&0) {
        let units: Vec<u16> =
            line.chunks_exact(2).map(|pair| u16::from_le_bytes([pair[0], pair[1]])).collect();
        String::from_utf16_lossy(&units)
    } else {
        String::from_utf8_lossy(line).into_owned()
    };
    let line = text.replace(['\u{0}', '\u{feff}'], "");
    let line = line.trim_end();
    (!line.trim_start().is_empty()).then(|| line.to_string())
}

/// What the user is told when a setup step failed: the step, and the last
/// lines its tool printed, with credentials masked (package installers echo
/// the addresses they fetch from).
pub fn step_failure(step: &str, tail: &[String]) -> String {
    if tail.is_empty() {
        return format!("{step} failed, and printed nothing to explain why.");
    }
    let lines: Vec<_> = tail.iter().map(|line| crate::log_mask::mask_secrets(line)).collect();
    format!("{step} failed:\n{}", lines.join("\n"))
}

/// What the distribution still needs before the engine can be installed.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ProvisionPlan {
    /// Download and import the root filesystem.
    pub import: bool,
    /// Install the system Python and create the venv.
    pub system_python: bool,
}

/// `wsl --import` refuses a name that is taken, and the distribution holds
/// the local workspace and results, so one that is registered is never
/// imported again; its system step runs again only while the venv is missing.
pub fn provision_plan(registered: bool, engine_present: bool) -> ProvisionPlan {
    ProvisionPlan { import: !registered, system_python: !registered || !engine_present }
}

/// The Linux interpreter that runs the backend.
pub fn linux_python() -> String {
    format!("{}/bin/python", venv_path())
}

/// Quote a path for `sh -lc`.
///
/// Windows paths reach here translated, and a user directory containing a
/// space or an apostrophe would otherwise split the command.
pub fn shell_quote(value: &str) -> String {
    format!("'{}'", value.replace('\'', r"'\''"))
}

/// Local filesystem location for the imported distribution's disk image.
pub fn install_dir(app_data: &Path) -> PathBuf {
    app_data.join("wsl").join(DISTRO)
}

/// The root filesystem archive the distribution is imported from, while it
/// is on disk.
pub fn import_archive(app_data: &Path) -> PathBuf {
    install_dir(app_data).join("rootfs.tar.gz")
}

/// Delete the import archive and an unfinished download of it. Only the
/// import reads the archive, so once the distribution is registered it is
/// several hundred megabytes of nothing; versions that never deleted it left
/// one next to every disk image.
pub fn remove_import_archive(app_data: &Path) {
    let archive = import_archive(app_data);
    for leftover in [crate::download::partial_path(&archive), archive] {
        match std::fs::remove_file(&leftover) {
            Ok(()) => log::info!("[wsl] removed {}", leftover.display()),
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(error) => log::warn!("[wsl] could not remove {}: {error}", leftover.display()),
        }
    }
}

/// Runtime probing and provisioning.
///
/// Compiled on every platform even though wsl.exe only exists on Windows, so
/// that this logic is type-checked and reviewable from a Linux or macOS
/// checkout. Callers are gated by `wsl_mode_enabled`, which is false off
/// Windows; if one ever slips through, spawning wsl.exe simply fails and is
/// reported as "not available".
pub mod runtime {
    use super::*;
    use std::collections::VecDeque;
    use std::future::Future;
    use std::process::Stdio;
    use std::time::Duration;
    use tokio::io::{AsyncBufReadExt, AsyncRead, BufReader};
    use tokio::process::Command;

    use crate::download;

    /// The root filesystem local execution is set up from: a minimal userland
    /// only, because pixi and the environment locks provide the tools, exactly
    /// as they do on Linux and macOS.
    ///
    /// A dated release directory, not `current/`, so that the checksum below
    /// keeps describing the file. Note the `releases/` segment: the sibling
    /// `wsl/noble/current/` path publishes only manifests, and 404s for the
    /// tarball.
    pub const ROOTFS_URL: &str = "https://cloud-images.ubuntu.com/wsl/releases/noble/20240423/\
ubuntu-noble-wsl-amd64-wsl.rootfs.tar.gz";
    /// From the `SHA256SUMS` file published in that directory. Changing the
    /// image means changing both constants together.
    pub const ROOTFS_SHA256: &str = "8251e27ffff381a4af5f41dcb94d867de3e0d9774a9241908ab34555d99315ea";

    const PROBE_TIMEOUT: Duration = Duration::from_secs(20);
    /// The first command inside the distribution also boots the WSL virtual
    /// machine, which on a cold or busy computer takes far longer than a
    /// probe.
    const BOOT_TIMEOUT: Duration = Duration::from_secs(120);
    /// A signal is sent at shutdown, when the window is already closing.
    const SIGNAL_TIMEOUT: Duration = Duration::from_secs(10);
    const IMPORT_TIMEOUT: Duration = Duration::from_secs(600);
    /// apt plus a pip install of the engine; slow on a cold machine.
    const SETUP_TIMEOUT: Duration = Duration::from_secs(1800);
    /// The engine's imports, read from the Windows drive on first use.
    const VERIFY_TIMEOUT: Duration = Duration::from_secs(300);
    /// How long a backend left over from an earlier run gets to shut down
    /// after TERM, in fifths of a second.
    const STRAY_WAIT_FIFTHS: u32 = 25;
    /// Lines of a failed step that are quoted back.
    const FAILURE_TAIL_LINES: usize = 12;

    /// wsl.exe without a console window, which would otherwise flash on every
    /// probe, and writing its own messages as UTF-8 instead of UTF-16. The
    /// variable does not reach the programs inside the distribution: WSL passes
    /// on only what WSLENV names.
    pub(crate) fn wsl_command() -> Command {
        let mut cmd = Command::new("wsl.exe");
        crate::provision::clean_environment(cmd.as_std_mut());
        cmd.env("WSL_UTF8", "1");
        #[cfg(windows)]
        cmd.creation_flags(0x0800_0000); // CREATE_NO_WINDOW
        cmd
    }

    /// Whether wsl.exe succeeded and what it printed, or why there is no
    /// answer: it could not be started, or did not end in time.
    type Answer = Result<(bool, String), String>;

    async fn run(args: &[String], timeout: Duration) -> Answer {
        let mut cmd = wsl_command();
        cmd.args(args).stdout(Stdio::piped()).stderr(Stdio::piped());
        let child = cmd.spawn().map_err(|e| format!("wsl.exe not available: {e}"))?;
        let out = tokio::time::timeout(timeout, child.wait_with_output())
            .await
            .map_err(|_| format!("wsl.exe timed out after {}s", timeout.as_secs()))?
            .map_err(|e| e.to_string())?;
        let mut text = decode_wsl_output(&out.stdout);
        text.push_str(&decode_wsl_output(&out.stderr));
        Ok((out.status.success(), text))
    }

    /// [`run`] in the form the checks below ask through, so that a test can
    /// answer for wsl.exe and see what was asked.
    async fn ask_wsl(args: Vec<String>, timeout: Duration) -> Answer {
        run(&args, timeout).await
    }

    fn sh(script: String) -> Vec<String> {
        exec_args("/", "sh", &["-lc".to_string(), script])
    }

    /// Send every line of `stream` down `lines`. Bytes that are not UTF-8 are
    /// replaced rather than ending the reader: a reader that stopped would
    /// leave the pipe full and block the tool on its next write.
    async fn forward_lines(
        stream: impl AsyncRead + Unpin,
        lines: tokio::sync::mpsc::UnboundedSender<String>,
    ) {
        let mut reader = BufReader::new(stream);
        let mut buffer = Vec::new();
        loop {
            buffer.clear();
            match reader.read_until(b'\n', &mut buffer).await {
                Ok(0) | Err(_) => return,
                Ok(_) => {
                    if let Some(line) = clean_line(&buffer) {
                        if lines.send(line).is_err() {
                            return;
                        }
                    }
                }
            }
        }
    }

    /// Run wsl.exe and hand every line it or its tool prints to `on_line` as
    /// it arrives. Returns whether it succeeded and its last lines, for the
    /// failure message.
    async fn run_streaming(
        args: &[String],
        timeout: Duration,
        on_line: &mut (dyn FnMut(&str) + Send),
    ) -> Result<(bool, Vec<String>), String> {
        let mut cmd = wsl_command();
        cmd.args(args);
        stream(cmd, "wsl.exe", timeout, on_line).await
    }

    /// [`run_streaming`] for any command, so the reading can be tested
    /// without WSL. `program` names it in an error.
    async fn stream(
        mut cmd: Command,
        program: &str,
        timeout: Duration,
        on_line: &mut (dyn FnMut(&str) + Send),
    ) -> Result<(bool, Vec<String>), String> {
        cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
        let mut child = cmd.spawn().map_err(|e| format!("{program} not available: {e}"))?;

        let (sender, mut lines) = tokio::sync::mpsc::unbounded_channel();
        if let Some(out) = child.stdout.take() {
            tokio::spawn(forward_lines(out, sender.clone()));
        }
        if let Some(err) = child.stderr.take() {
            tokio::spawn(forward_lines(err, sender.clone()));
        }
        // The readers hold the only senders left: the channel closes when
        // both pipes have.
        drop(sender);

        let mut tail = VecDeque::with_capacity(FAILURE_TAIL_LINES);
        let finished = tokio::time::timeout(timeout, async {
            while let Some(line) = lines.recv().await {
                on_line(&line);
                if tail.len() == FAILURE_TAIL_LINES {
                    tail.pop_front();
                }
                tail.push_back(line);
            }
            child.wait().await
        })
        .await;
        match finished {
            Ok(status) => Ok((status.map_err(|e| e.to_string())?.success(), tail.into())),
            Err(_) => {
                let _ = child.start_kill();
                Err(format!("{program} timed out after {}s", timeout.as_secs()))
            }
        }
    }

    /// One setup step inside the distribution, with its output shown as log
    /// lines.
    async fn step(
        what: &str,
        args: &[String],
        timeout: Duration,
        on_event: &mut (dyn FnMut(SetupEvent<'_>) + Send),
    ) -> Result<(), String> {
        let (ok, tail) = run_streaming(args, timeout, &mut |line| on_event(SetupEvent::Log(line))).await?;
        if ok {
            Ok(())
        } else {
            Err(step_failure(what, &tail))
        }
    }

    /// What one readiness check found.
    #[derive(Debug, Clone, PartialEq, Eq)]
    pub struct Readiness {
        pub state: WslReadiness,
        /// `wsl --status` succeeded: WSL itself works on this computer.
        pub wsl_answers: bool,
        /// Whether the distribution's venv interpreter exists; `None` when
        /// the distribution was not asked or did not answer.
        pub engine_present: Option<bool>,
        /// The dependency stamp of the distribution's venv, when it has one.
        pub stamp: Option<String>,
    }

    /// Determine what, if anything, blocks local execution. `worked_before`
    /// says whether WSL has answered on this installation before.
    ///
    /// Only with `look_inside` is a command run in the distribution, which
    /// starts the WSL virtual machine. Without it `Ready` means that the
    /// distribution is registered as WSL 2, and nothing is known about the
    /// engine in it.
    pub async fn readiness(worked_before: bool, look_inside: bool) -> Readiness {
        readiness_through(&ask_wsl, reboot_pending(), worked_before, look_inside).await
    }

    /// [`readiness`], asking wsl.exe through `ask` and the registry through
    /// `restart_flagged`.
    async fn readiness_through<Ask, Reply>(
        ask: &Ask,
        restart_flagged: impl Future<Output = bool>,
        worked_before: bool,
        look_inside: bool,
    ) -> Readiness
    where
        Ask: Fn(Vec<String>, Duration) -> Reply,
        Reply: Future<Output = Answer>,
    {
        // `--status` fails outright when the optional component is absent,
        // which is the only case needing administrator rights.
        let wsl_answers = matches!(ask(vec!["--status".to_string()], PROBE_TIMEOUT).await, Ok((true, _)));
        let mut probe = Probe {
            wsl_answers,
            list_answers: false,
            restart_flagged: false,
            worked_before,
            version: None,
            engine_present: None,
        };
        let mut stamp = None;
        if wsl_answers {
            match registered_version_now(ask).await {
                Ok(version) => {
                    probe.list_answers = true;
                    probe.version = version;
                }
                Err(error) => log::warn!("[wsl] {error}"),
            }
            if look_inside && probe.version.is_some_and(|version| version != 1) {
                (probe.engine_present, stamp) = engine_probe(ask).await;
            }
        } else if !worked_before {
            probe.restart_flagged = restart_flagged.await;
        }
        Readiness { state: readiness_of(&probe), wsl_answers, engine_present: probe.engine_present, stamp }
    }

    /// The WSL version our distribution is registered with; `None` when it is
    /// not registered. An error means that nobody knows: wsl.exe did not
    /// answer, or the WSL service behind it does not work.
    async fn registered_version_now<Ask, Reply>(ask: &Ask) -> Result<Option<u8>, String>
    where
        Ask: Fn(Vec<String>, Duration) -> Reply,
        Reply: Future<Output = Answer>,
    {
        let unknown = |reason: &str| format!("WSL did not list the Linux environments on this PC: {reason}");
        let (ok, listed) = ask(vec!["--list".into(), "--verbose".into()], PROBE_TIMEOUT)
            .await
            .map_err(|error| unknown(&error))?;
        // wsl.exe also ends with a failure code when no distribution is
        // installed at all, which is an answer.
        if let Some(code) = service_error(&listed).filter(|_| !ok) {
            return Err(unknown(code));
        }
        Ok(registered_version(&listed))
    }

    async fn engine_probe<Ask, Reply>(ask: &Ask) -> (Option<bool>, Option<String>)
    where
        Ask: Fn(Vec<String>, Duration) -> Reply,
        Reply: Future<Output = Answer>,
    {
        match ask(sh(engine_probe_script()), BOOT_TIMEOUT).await {
            Ok((_, output)) => parse_engine_probe(&output),
            Err(error) => {
                log::warn!("[wsl] the distribution could not be asked about its engine: {error}");
                (None, None)
            }
        }
    }

    /// What setup still has to do. An error when WSL did not say which
    /// distributions there are: importing over one that is there is refused by
    /// wsl.exe, and only after a download of several hundred megabytes.
    async fn plan_through<Ask, Reply>(ask: &Ask) -> Result<ProvisionPlan, String>
    where
        Ask: Fn(Vec<String>, Duration) -> Reply,
        Reply: Future<Output = Answer>,
    {
        let registered = registered_version_now(ask).await?.is_some();
        let engine_present = registered && engine_probe(ask).await.0 == Some(true);
        Ok(provision_plan(registered, engine_present))
    }

    /// Import the private distribution and install its system Python, doing
    /// only what is still missing: a distribution that is registered is kept
    /// as it is, with its workspace and results.
    ///
    /// Needs no administrator rights and does not use the Microsoft Store, so
    /// it still works on machines where Store installs are blocked by policy.
    pub async fn provision(
        app_data: &Path,
        on_event: &mut (dyn FnMut(SetupEvent<'_>) + Send),
    ) -> Result<(), String> {
        let dir = install_dir(app_data);
        std::fs::create_dir_all(&dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
        let archive = import_archive(app_data);

        let plan = plan_through(&ask_wsl).await?;

        if plan.import {
            if let Some(problem) = disk_space_problem(crate::paths::free_disk_space(&dir), &dir) {
                return Err(problem);
            }
            download_rootfs(&archive, on_event).await?;
            on_event(SetupEvent::Phase {
                phase: SetupPhase::Import,
                label: "Importing the Linux environment…",
                within: 0.0,
            });
            step("Importing the Linux environment", &import_args(&dir, &archive), IMPORT_TIMEOUT, on_event)
                .await?;
        }
        remove_import_archive(app_data);

        on_event(SetupEvent::Phase {
            phase: SetupPhase::System,
            label: "Preparing the Linux environment…",
            within: 0.0,
        });
        // Workspace and Python live on ext4. /mnt/c costs roughly 10x per file
        // operation, and a run touches a great many files.
        let (ok, output) = run(&sh(configure_script()), BOOT_TIMEOUT).await?;
        if !ok {
            return Err(format!("Preparing the Linux environment failed: {}", output.trim()));
        }
        if output.contains(CONF_WRITTEN) {
            // wsl.conf is read when the distribution starts; the steps below
            // must already run without the Windows PATH.
            let (ok, output) = run(&["--terminate".to_string(), DISTRO.to_string()], PROBE_TIMEOUT).await?;
            if !ok {
                return Err(format!("wsl --terminate failed: {}", output.trim()));
            }
        }

        if plan.system_python {
            on_event(SetupEvent::Phase {
                phase: SetupPhase::System,
                label: "Installing Python (a few minutes)…",
                within: 0.1,
            });
            step("Installing Python", &sh(system_script()), SETUP_TIMEOUT, on_event).await?;
        }
        Ok(())
    }

    /// Fetch the pinned root filesystem to `archive`, straight to disk, and
    /// accept it only with the pinned checksum.
    async fn download_rootfs(
        archive: &Path,
        on_event: &mut (dyn FnMut(SetupEvent<'_>) + Send),
    ) -> Result<(), String> {
        on_event(SetupEvent::Phase {
            phase: SetupPhase::Download,
            label: &download_label(0, None),
            within: 0.0,
        });
        let client = reqwest::Client::builder()
            .connect_timeout(Duration::from_secs(30))
            .build()
            .map_err(|e| e.to_string())?;
        let source =
            download::Source { url: ROOTFS_URL, sha256: ROOTFS_SHA256, what: "the Linux environment" };
        // The connection reports every network chunk; the page is told once
        // per percent.
        let mut reported = None;
        let mut on_progress = |done: u64, total: Option<u64>| {
            let within = match total {
                Some(total) if total > 0 => done as f64 / total as f64,
                _ => 0.0,
            };
            let percent = (within * 100.0) as u32;
            if reported != Some(percent) {
                reported = Some(percent);
                on_event(SetupEvent::Phase {
                    phase: SetupPhase::Download,
                    label: &download_label(done, total),
                    within,
                });
            }
        };
        download::fetch_verified(&client, source, archive, download::BACKOFF, &mut on_progress).await
    }

    /// Install the backend into the distribution's virtualenv, check that it
    /// imports, and record `stamp` as the dependency set it now holds.
    ///
    /// Installed editable from the Windows-side resources directory so an app
    /// update takes effect without re-provisioning. The cost is that Python
    /// imports cross the 9P boundary at startup; the run itself does not,
    /// because the workspace and the pixi environments are on ext4.
    pub async fn install_backend(
        backend_dir: &Path,
        stamp: &str,
        on_event: &mut (dyn FnMut(SetupEvent<'_>) + Send),
    ) -> Result<(), String> {
        let record_stamp = write_stamp_script(stamp)?;
        let linux_backend = to_wsl_path(backend_dir)?;
        on_event(SetupEvent::Phase {
            phase: SetupPhase::Engine,
            label: "Installing the workflow engine…",
            within: 0.0,
        });
        step("Installing the workflow engine", &sh(install_script(&linux_backend)), SETUP_TIMEOUT, on_event)
            .await?;

        on_event(SetupEvent::Phase {
            phase: SetupPhase::Verify,
            label: "Checking the workflow engine…",
            within: 0.0,
        });
        let verify = exec_args("/", &linux_python(), &["-c".to_string(), VERIFY_IMPORTS.to_string()]);
        step("Checking the workflow engine", &verify, VERIFY_TIMEOUT, on_event).await?;
        let (ok, output) = run(&sh(record_stamp), PROBE_TIMEOUT).await?;
        if !ok {
            return Err(format!("Recording the installed components failed: {}", output.trim()));
        }
        on_event(SetupEvent::Phase {
            phase: SetupPhase::Verify,
            label: "The workflow engine is ready.",
            within: 1.0,
        });
        Ok(())
    }

    async fn reboot_pending() -> bool {
        // reg.exe rather than a registry crate: one probe, at startup, and it
        // keeps the dependency surface of the desktop shell unchanged.
        let mut cmd = tokio::process::Command::new("reg.exe");
        cmd.args(["query", r"HKLM\Software\BioNodulo", "/v", "WslRebootPending"])
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        #[cfg(windows)]
        cmd.creation_flags(0x0800_0000);
        match cmd.output().await {
            Ok(out) => out.status.success(),
            Err(_) => false,
        }
    }

    /// Current IP of the distribution, used only if loopback forwarding fails.
    pub async fn vm_ip() -> Option<String> {
        let args = exec_args("/", "hostname", &["-I".to_string()]);
        match run(&args, PROBE_TIMEOUT).await {
            Ok((true, out)) => parse_vm_ip(&out),
            _ => None,
        }
    }

    /// Stop the backend that `child` (the wsl.exe running it) started.
    ///
    /// TERM inside the distribution lets the backend shut down cleanly, and
    /// wsl.exe exits with it. If it is still there after `grace`, end it and
    /// everything it started inside the distribution, and wsl.exe as well.
    pub async fn stop_backend(
        child: &mut tokio::process::Child,
        bind_host: &str,
        port: u16,
        grace: Duration,
    ) {
        signal_backend("TERM", bind_host, port).await;
        if tokio::time::timeout(grace, child.wait()).await.is_err() {
            log::warn!("[wsl] backend still running {}s after TERM; killing it", grace.as_secs());
            if let Err(error) = run(&sh(kill_tree_script(bind_host, port)), SIGNAL_TIMEOUT).await {
                log::warn!("[wsl] could not kill the backend: {error}");
            }
            let _ = child.start_kill();
            let _ = child.wait().await;
        }
    }

    async fn signal_backend(signal: &str, bind_host: &str, port: u16) {
        match run(&signal_backend_args(signal, bind_host, port), SIGNAL_TIMEOUT).await {
            Ok(_) => {}
            Err(error) => log::warn!("[wsl] could not send {signal} to the backend: {error}"),
        }
    }

    /// End a backend that is still listening on one of `ports` inside the
    /// distribution although no shell runs it: the shell crashed, or wsl.exe
    /// ended while the Linux process went on. Left alone it holds the port,
    /// and the start that follows would find its home taken by itself.
    pub async fn end_stray_backends(bind_host: &str, ports: &[u16]) {
        if ports.is_empty() {
            return;
        }
        let script = end_strays_script(bind_host, ports, STRAY_WAIT_FIFTHS);
        match run(&sh(script), PROBE_TIMEOUT).await {
            Ok((_, output)) => {
                for line in output.lines().filter(|line| line.starts_with("ended ")) {
                    log::warn!("[wsl] a backend left from an earlier run was {line}");
                }
            }
            Err(error) => log::warn!("[wsl] could not look for a backend left from an earlier run: {error}"),
        }
    }

    /// Remove the distribution, for a clean retry after a failed setup.
    pub async fn unregister() -> Result<(), String> {
        let (ok, out) = run(&["--unregister".to_string(), DISTRO.to_string()], IMPORT_TIMEOUT).await?;
        if ok {
            Ok(())
        } else {
            Err(out.trim().to_string())
        }
    }

    #[cfg(test)]
    mod tests {
        use super::*;

        /// A command line for the platform's own shell.
        fn shell(windows: &str, unix: &str) -> Command {
            if cfg!(windows) {
                let mut cmd = Command::new("cmd");
                cmd.args(["/C", windows]);
                cmd
            } else {
                let mut cmd = Command::new("sh");
                cmd.args(["-c", unix]);
                cmd
            }
        }

        async fn collect(
            cmd: Command,
            timeout: Duration,
        ) -> (Result<(bool, Vec<String>), String>, Vec<String>) {
            let mut seen = Vec::new();
            let result =
                stream(cmd, "the test command", timeout, &mut |line| seen.push(line.to_string())).await;
            (result, seen)
        }

        #[tokio::test]
        async fn every_line_of_both_streams_is_handed_on_as_it_is_printed() {
            let cmd = shell("echo one& echo two 1>&2& echo three", "echo one; echo two 1>&2; echo three");
            let (result, mut seen) = collect(cmd, Duration::from_secs(30)).await;
            let (ok, tail) = result.unwrap();
            assert!(ok);
            assert_eq!(tail.len(), 3);
            // The two pipes are read side by side, so only the order within
            // one of them is fixed.
            let one = seen.iter().position(|line| line == "one").expect("one");
            let three = seen.iter().position(|line| line == "three").expect("three");
            assert!(one < three, "{seen:?}");
            seen.sort();
            assert_eq!(seen, ["one", "three", "two"]);
        }

        #[tokio::test]
        async fn a_failed_command_keeps_its_last_lines_only() {
            let cmd = shell(
                "(for /L %i in (1,1,30) do @echo line %i) & exit 3",
                "i=1; while [ $i -le 30 ]; do echo line $i; i=$((i+1)); done; exit 3",
            );
            let (result, seen) = collect(cmd, Duration::from_secs(30)).await;
            let (ok, tail) = result.unwrap();
            assert!(!ok);
            assert_eq!(seen.len(), 30, "every line was shown");
            assert_eq!(tail.len(), FAILURE_TAIL_LINES);
            assert_eq!(tail.first().map(String::as_str), Some("line 19"));
            assert_eq!(tail.last().map(String::as_str), Some("line 30"));
            let failure = step_failure("Installing Python", &tail);
            assert!(failure.ends_with("line 30"), "{failure}");
        }

        #[tokio::test]
        async fn a_command_that_does_not_finish_is_ended_and_reported() {
            // Started without a shell in between, so that ending it ends
            // the process that waits.
            let cmd = if cfg!(windows) {
                let mut cmd = Command::new("ping");
                cmd.args(["-n", "30", "127.0.0.1"]);
                cmd
            } else {
                let mut cmd = Command::new("sleep");
                cmd.arg("30");
                cmd
            };
            let started = std::time::Instant::now();
            let (result, _) = collect(cmd, Duration::from_secs(1)).await;
            assert_eq!(result, Err("the test command timed out after 1s".to_string()));
            assert!(started.elapsed() < Duration::from_secs(15), "the wait ended with the timeout");
        }

        #[tokio::test]
        async fn lines_are_split_and_cleaned_whatever_wrote_them() {
            let (sender, mut lines) = tokio::sync::mpsc::unbounded_channel();
            let mut bytes = b"Collecting fastapi\r\n\r\n".to_vec();
            // What wsl.exe itself writes, as UTF-16.
            bytes.extend("The operation timed out.\r\n".encode_utf16().flat_map(u16::to_le_bytes));
            bytes.extend_from_slice(b"no line end at the end");
            forward_lines(&bytes[..], sender).await;
            let mut seen = Vec::new();
            while let Some(line) = lines.recv().await {
                seen.push(line);
            }
            assert_eq!(seen, ["Collecting fastapi", "The operation timed out.", "no line end at the end"]);
        }

        #[tokio::test]
        async fn utf16_lines_keep_their_letters_wherever_they_stand() {
            const LINES: [&str; 4] = [
                "Die angeforderte Änderung wird ausgeführt…",
                "No se encontró ninguna distribución con el nombre proporcionado.",
                "操作超时",
                "Fertig für heute",
            ];
            let (sender, mut lines) = tokio::sync::mpsc::unbounded_channel();
            let mut bytes: Vec<u8> =
                LINES.iter().flat_map(|line| utf16_bytes(&format!("{line}\r\n"))).collect();
            // A tool inside the distribution writes UTF-8 down the same pipe,
            // in a line of odd length and in one of even length.
            bytes.extend_from_slice("één\nzwei\n".as_bytes());
            forward_lines(&bytes[..], sender).await;
            let mut seen = Vec::new();
            while let Some(line) = lines.recv().await {
                seen.push(line);
            }
            assert_eq!(seen[..4], LINES);
            assert_eq!(seen[4..], ["één", "zwei"]);
        }

        fn utf16_bytes(text: &str) -> Vec<u8> {
            text.encode_utf16().flat_map(u16::to_le_bytes).collect()
        }

        #[test]
        fn wsl_exe_is_asked_to_write_utf8() {
            let cmd = wsl_command();
            let envs: Vec<_> = cmd.as_std().get_envs().collect();
            assert_eq!(cmd.as_std().get_program(), "wsl.exe");
            assert!(envs.contains(&("WSL_UTF8".as_ref(), Some("1".as_ref()))), "{envs:?}");
            // WSLENV could name it, and a Python of Windows is none of Linux's.
            assert!(envs.contains(&("PYTHONHOME".as_ref(), None)), "{envs:?}");
        }

        const LISTED: &str = "  NAME         STATE      VERSION\r\n* BioNodulo    Stopped    2\r\n";

        /// Answers for wsl.exe, and remembers what it was asked.
        struct StandIn {
            status: Answer,
            list: Answer,
            asked: std::sync::Mutex<Vec<String>>,
        }

        impl StandIn {
            fn new(status: Answer, list: Answer) -> Self {
                StandIn { status, list, asked: Default::default() }
            }

            fn answer(&self, args: Vec<String>) -> std::future::Ready<Answer> {
                let asked = args.join(" ");
                let answer = match asked.as_str() {
                    "--status" => self.status.clone(),
                    "--list --verbose" => self.list.clone(),
                    _ if asked.contains("--exec") => Ok((true, format!("{ENGINE_PRESENT}\n"))),
                    _ => panic!("nothing should ask wsl.exe for {asked}"),
                };
                self.asked.lock().unwrap().push(asked);
                std::future::ready(answer)
            }

            fn asked(&self) -> Vec<String> {
                self.asked.lock().unwrap().clone()
            }

            async fn readiness(&self, restart_flagged: bool, worked_before: bool, inside: bool) -> Readiness {
                let ask = |args, _| self.answer(args);
                readiness_through(&ask, std::future::ready(restart_flagged), worked_before, inside).await
            }

            async fn plan(&self) -> Result<ProvisionPlan, String> {
                plan_through(&|args, _| self.answer(args)).await
            }
        }

        fn answered(text: &str) -> Answer {
            Ok((true, text.to_string()))
        }

        fn failed(text: &str) -> Answer {
            Ok((false, text.to_string()))
        }

        fn timed_out() -> Answer {
            Err("wsl.exe timed out after 20s".into())
        }

        #[tokio::test]
        async fn a_wsl_that_worked_before_and_is_silent_now_is_not_called_missing() {
            for status in [timed_out(), failed("Error code: Wsl/Service/E_UNEXPECTED"), failed("")] {
                for flagged in [false, true] {
                    let readiness =
                        StandIn::new(status.clone(), timed_out()).readiness(flagged, true, true).await;
                    assert_eq!(readiness.state, WslReadiness::NotAnswering, "{status:?}");
                    assert!(!readiness.wsl_answers);
                }
            }
        }

        #[tokio::test]
        async fn a_wsl_that_never_answered_still_gets_the_advice_to_install_or_restart() {
            for status in [timed_out(), failed("")] {
                let wsl = StandIn::new(status, timed_out());
                assert_eq!(wsl.readiness(false, false, true).await.state, WslReadiness::NotInstalled);
                assert_eq!(wsl.readiness(true, false, true).await.state, WslReadiness::RebootRequired);
            }
        }

        #[tokio::test]
        async fn a_list_that_does_not_come_does_not_say_that_nothing_is_set_up() {
            for list in [
                timed_out(),
                failed("Catastrophic failure\r\nError code: Wsl/Service/E_UNEXPECTED\r\n"),
                failed("错误代码：Wsl/Service/0x8000ffff。"),
            ] {
                for worked_before in [true, false] {
                    let wsl = StandIn::new(answered(""), list.clone());
                    let readiness = wsl.readiness(false, worked_before, true).await;
                    assert_eq!(readiness.state, WslReadiness::NotAnswering, "{list:?}");
                    assert!(readiness.wsl_answers);
                    assert_eq!(wsl.asked(), ["--status", "--list --verbose"]);
                }
            }
        }

        #[tokio::test]
        async fn a_pc_without_any_distribution_is_one_where_nothing_is_set_up() {
            // wsl.exe ends with a failure code then.
            for list in [
                failed("Windows Subsystem for Linux has no installed distributions.\r\n"),
                failed("Error code: Wsl/WSL_E_DEFAULT_DISTRO_NOT_FOUND\r\n"),
                failed("Error code: Wsl/Service/WSL_E_DEFAULT_DISTRO_NOT_FOUND\r\n"),
                answered("  NAME      STATE      VERSION\r\n* Ubuntu    Stopped    2\r\n"),
            ] {
                let wsl = StandIn::new(answered(""), list.clone());
                assert_eq!(
                    wsl.readiness(false, true, true).await.state,
                    WslReadiness::DistroMissing,
                    "{list:?}"
                );
                assert_eq!(wsl.plan().await, Ok(provision_plan(false, false)), "{list:?}");
            }
        }

        #[tokio::test]
        async fn setup_plans_nothing_while_the_list_does_not_come() {
            for list in [timed_out(), failed("Error code: Wsl/Service/E_UNEXPECTED")] {
                let wsl = StandIn::new(answered(""), list);
                let error = wsl.plan().await.unwrap_err();
                assert!(error.starts_with("WSL did not list the Linux environments"), "{error}");
                assert_eq!(wsl.asked(), ["--list --verbose"]);
            }
            let there = StandIn::new(answered(""), answered(LISTED));
            assert_eq!(there.plan().await, Ok(provision_plan(true, true)));
        }

        #[tokio::test]
        async fn only_a_look_inside_runs_a_command_in_the_distribution() {
            let wsl = StandIn::new(answered(""), answered(LISTED));
            let from_the_list = wsl.readiness(false, true, false).await;
            assert_eq!(from_the_list.state, WslReadiness::Ready);
            assert_eq!(from_the_list.engine_present, None);
            assert_eq!(wsl.asked(), ["--status", "--list --verbose"]);

            let wsl = StandIn::new(answered(""), answered(LISTED));
            let looked_inside = wsl.readiness(false, true, true).await;
            assert_eq!(looked_inside.state, WslReadiness::Ready);
            assert_eq!(looked_inside.engine_present, Some(true));
            let asked = wsl.asked();
            assert_eq!(asked[..2], ["--status", "--list --verbose"]);
            assert!(asked.len() == 3 && asked[2].contains("--exec"), "{asked:?}");
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn drive_paths_become_mnt_paths() {
        assert_eq!(
            to_wsl_path(Path::new(r"C:\Users\mika\reads.fastq")).unwrap(),
            "/mnt/c/Users/mika/reads.fastq"
        );
    }

    #[test]
    fn drive_letters_are_lowercased() {
        // /mnt uses lowercase drive letters; /mnt/D does not exist.
        assert_eq!(to_wsl_path(Path::new(r"D:\data")).unwrap(), "/mnt/d/data");
    }

    #[test]
    fn a_bare_drive_root_is_translated() {
        assert_eq!(to_wsl_path(Path::new(r"C:\")).unwrap(), "/mnt/c");
        assert_eq!(to_wsl_path(Path::new("C:")).unwrap(), "/mnt/c");
    }

    #[test]
    fn posix_paths_pass_through() {
        // The same code runs on Linux and macOS builds, where paths are already
        // POSIX and must not be mangled.
        assert_eq!(to_wsl_path(Path::new("/home/mika/reads.fastq")).unwrap(), "/home/mika/reads.fastq");
    }

    #[test]
    fn extended_length_paths_are_ordinary_drive_paths() {
        // std::fs::canonicalize returns this form on Windows, so it reaches
        // to_wsl_path routinely. Refusing it as a network path made the engine
        // install fail with advice about copying to a local drive.
        assert_eq!(to_wsl_path(Path::new(r"\\?\D:\a\BioNodulo")).unwrap(), "/mnt/d/a/BioNodulo");
    }

    #[test]
    fn an_extended_length_unc_path_is_still_a_network_path() {
        let err = to_wsl_path(Path::new(r"\\?\UNC\server\share\r.fastq")).unwrap_err();
        assert!(err.contains("Network paths"), "{err}");
    }

    #[test]
    fn unc_paths_are_refused_with_a_reason() {
        // \\server\share has no /mnt equivalent. Silently passing it through
        // would produce a file-not-found deep inside a run.
        let err = to_wsl_path(Path::new(r"\\server\share\reads.fastq")).unwrap_err();
        assert!(err.contains("Network paths"), "{err}");
    }

    #[test]
    fn a_colon_in_a_filename_is_not_a_drive() {
        assert_eq!(to_wsl_path(Path::new("/tmp/od:d/name")).unwrap(), "/tmp/od:d/name");
    }

    #[test]
    fn share_paths_point_into_the_distro() {
        assert_eq!(
            windows_share_path("/opt/bionodulo/workspace"),
            r"\\wsl.localhost\BioNodulo\opt\bionodulo\workspace"
        );
    }

    #[test]
    fn exec_args_set_the_linux_working_directory() {
        // Without --cd the process starts in /mnt/c/... via the inherited
        // Windows cwd: slow, and not where the workspace is.
        let args = exec_args("/opt/bionodulo", "python", &["-m".into(), "server".into()]);

        let cd = args.iter().position(|a| a == "--cd").expect("--cd present");
        assert_eq!(args[cd + 1], "/opt/bionodulo");
        assert_eq!(args.last().unwrap(), "server");
    }

    #[test]
    fn exec_args_target_our_own_distro() {
        let args = exec_args("/tmp", "true", &[]);
        let d = args.iter().position(|a| a == "--distribution").unwrap();
        assert_eq!(args[d + 1], DISTRO);
    }

    fn sample_argv() -> Vec<String> {
        backend_argv(
            "/mnt/c/app",
            "/opt/bionodulo/venv/bin/python",
            "/mnt/c/app/main.py",
            &["--port".into(), "8400".into()],
            &[("BIONODULO_PORT".into(), "8400".into())],
        )
    }

    #[test]
    fn the_script_path_is_passed_through_verbatim() {
        // The caller translates it. Shipping a Windows path here made Python
        // exit instantly with an empty log, because C:\... does not exist in
        // the distribution.
        let argv = sample_argv();
        assert!(argv.contains(&"/mnt/c/app/main.py".to_string()));
        assert!(!argv.iter().any(|a| a.contains('\\')
            || a.contains(':') && a.chars().next().is_some_and(|c| c.is_ascii_uppercase())));
    }

    #[test]
    fn the_environment_travels_inside_the_distribution() {
        // Variables set on the wsl.exe process are NOT inherited by the Linux
        // process; WSL forwards only what WSLENV names. Passing them through
        // `env` is what makes them arrive.
        let argv = sample_argv();
        let env_at = argv.iter().position(|a| a == "env").expect("env prefix");
        let var_at = argv.iter().position(|a| a == "BIONODULO_PORT=8400").expect("variable present");
        let py_at = argv.iter().position(|a| a.ends_with("/python")).expect("interpreter present");

        // env, then assignments, then the interpreter -- any other order and
        // `env` treats the interpreter as a variable or vice versa.
        assert!(env_at < var_at, "{argv:?}");
        assert!(var_at < py_at, "{argv:?}");
    }

    #[test]
    fn application_arguments_follow_the_script() {
        let argv = sample_argv();
        let script_at = argv.iter().position(|a| a.ends_with("main.py")).unwrap();
        let port_at = argv.iter().position(|a| a == "--port").unwrap();
        assert!(script_at < port_at, "{argv:?}");
    }

    #[test]
    fn a_value_with_spaces_needs_no_quoting() {
        // argv goes straight to execve, so quoting would become part of the
        // value rather than protecting it.
        let argv = backend_argv("/w", "/p", "/s.py", &[], &[("DIR".into(), "/mnt/c/My Data".into())]);
        assert!(argv.contains(&"DIR=/mnt/c/My Data".to_string()), "{argv:?}");
    }

    #[test]
    fn the_backend_runs_in_our_distribution_and_its_own_directory() {
        let argv = sample_argv();
        let d = argv.iter().position(|a| a == "--distribution").unwrap();
        assert_eq!(argv[d + 1], DISTRO);
        let cd = argv.iter().position(|a| a == "--cd").unwrap();
        assert_eq!(argv[cd + 1], "/mnt/c/app");
    }

    #[test]
    fn the_backend_is_signalled_inside_our_distribution_by_its_own_command_line() {
        let args = signal_backend_args("TERM", "0.0.0.0", 8300);
        assert_eq!(
            args,
            [
                "--distribution",
                DISTRO,
                "--exec",
                "pkill",
                "-TERM",
                "-f",
                "main[.]py --host 0[.]0[.]0[.]0 --port 8300( |$)",
            ]
        );
        assert_eq!(signal_backend_args("KILL", "0.0.0.0", 8300)[4], "-KILL");
        assert!(args.iter().all(|a| !a.contains('\\')), "{args:?}");
    }

    /// pkill reads the pattern as an extended regular expression over the
    /// command line with its arguments joined by spaces; this pattern uses
    /// nothing whose meaning differs between that and the regex crate.
    fn pattern_matches(pattern: &str, cmdline: &str) -> bool {
        regex::Regex::new(pattern).unwrap().is_match(cmdline)
    }

    #[test]
    fn the_pattern_matches_this_backend_and_not_one_on_another_port() {
        let pattern = backend_pattern("0.0.0.0", 830);
        let ours = "/opt/bionodulo/venv/bin/python /mnt/c/Program Files/BioNodulo/bionodulo-backend/main.py \
                    --host 0.0.0.0 --port 830 --project-root /opt/bionodulo/workspace";
        assert!(pattern_matches(&pattern, ours));
        assert!(pattern_matches(&pattern, "python main.py --host 0.0.0.0 --port 830"));
        assert!(!pattern_matches(&pattern, &ours.replace("--port 830", "--port 8300")));
        assert!(!pattern_matches(&pattern, "pkill -TERM -f something else"));
    }

    #[test]
    fn the_distribution_address_is_an_allowed_host_only_when_known() {
        assert_eq!(allowed_hosts(None), "localhost");
        assert_eq!(allowed_hosts(Some("172.24.60.3")), "localhost,127.0.0.1,[::1],172.24.60.3");
    }

    #[test]
    fn import_pins_wsl_version_2() {
        // A version-1 import silently produces a userland that cannot run these
        // tools, and the failure surfaces much later.
        let args = import_args(Path::new(r"C:\d"), Path::new(r"C:\rootfs.tar"));
        let v = args.iter().position(|a| a == "--version").unwrap();
        assert_eq!(args[v + 1], "2");
    }

    /// What `wsl --list --verbose` printed on a Windows 11 machine.
    const LISTING: &str = "  NAME              STATE           VERSION\r\n\
                           * docker-desktop    Stopped         2\r\n\
                           \x20 BioNodulo         Stopped         2\r\n\
                           \x20 Ubuntu-Sky        Running         2\r\n";

    #[test]
    fn the_version_comes_from_our_own_row_of_the_listing() {
        assert_eq!(registered_version(LISTING), Some(2));
        assert_eq!(
            registered_version(
                &LISTING.replace("Stopped         2\r\n  Ubuntu", "Stopped         1\r\n  Ubuntu")
            ),
            Some(1)
        );
        // Our distribution as the default one, and in a translated listing.
        assert_eq!(registered_version("* BioNodulo    Running    2\r\n"), Some(2));
        assert_eq!(
            registered_version("  NOMBRE      ESTADO      VERSIÓN\n  BioNodulo   Detenido    1\n"),
            Some(1)
        );
    }

    #[test]
    fn a_distribution_that_is_not_listed_has_no_version() {
        assert_eq!(registered_version("  NAME      STATE    VERSION\r\n* Ubuntu    Stopped  2\r\n"), None);
        assert_eq!(registered_version(""), None);
        // Another distribution's version is not ours, and a name that only
        // starts like ours is another distribution.
        assert_eq!(registered_version("* Ubuntu  Stopped  1\n  BioNodulo-old  Stopped  1\n"), None);
        assert_eq!(
            registered_version("Windows Subsystem for Linux has no installed distributions.\r\n"),
            None
        );
    }

    #[test]
    fn the_listing_survives_utf16_leftovers_and_an_unreadable_version() {
        assert_eq!(registered_version("\u{feff}  BioNodulo\u{0}  Stopped  2\u{0}\n"), Some(2));
        // The import pins version 2.
        assert_eq!(registered_version("  BioNodulo  Stopped\n"), Some(2));
    }

    fn utf16(text: &str) -> Vec<u8> {
        text.encode_utf16().flat_map(u16::to_le_bytes).collect()
    }

    #[test]
    fn wsl_exes_own_messages_are_decoded_from_utf16le() {
        assert_eq!(decode_wsl_output(&utf16("BioNodulo")), "BioNodulo");
        assert_eq!(registered_version(&decode_wsl_output(&utf16(LISTING))), Some(2));
    }

    #[test]
    fn output_of_a_linux_tool_is_read_as_utf8_whatever_its_length() {
        assert_eq!(decode_wsl_output(b"abc"), "abc");
        // Fourteen bytes: as UTF-16 this would be seven unrelated characters,
        // and the address would be lost.
        let hostname = b"172.24.160.3 \n";
        assert_eq!(hostname.len() % 2, 0);
        assert_eq!(parse_vm_ip(&decode_wsl_output(hostname)).as_deref(), Some("172.24.160.3"));
        assert_eq!(decode_wsl_output("Paquete instalado ✓\n".as_bytes()), "Paquete instalado ✓\n");
    }

    #[test]
    fn a_streamed_line_loses_its_utf16_halves_and_its_line_end() {
        assert_eq!(clean_line(b"Collecting fastapi\r\n").as_deref(), Some("Collecting fastapi"));
        let wsl_message = utf16("The operation timed out.\r\n");
        assert_eq!(clean_line(&wsl_message).as_deref(), Some("The operation timed out."));
        assert_eq!(clean_line(b"  indented stays\n").as_deref(), Some("  indented stays"));
        for empty in [&b""[..], b"\n", b"\r\n", b"\0\n\0", b"   \n"] {
            assert_eq!(clean_line(empty), None, "{empty:?}");
        }
        // The first half of a letter is no leftover of a line end.
        assert_eq!(clean_line(&utf16("Āķis\r\n")).as_deref(), Some("Āķis"));
        // What the cut left in front of a tool's own line, of either length.
        assert_eq!(clean_line(b"\0abc\n").as_deref(), Some("abc"));
        assert_eq!(clean_line(b"\0abcd\n").as_deref(), Some("abcd"));
    }

    fn probe(wsl_answers: bool, version: Option<u8>, engine_present: Option<bool>) -> Probe {
        Probe {
            wsl_answers,
            list_answers: wsl_answers,
            restart_flagged: false,
            worked_before: false,
            version,
            engine_present,
        }
    }

    #[test]
    fn readiness_follows_what_the_probes_found() {
        assert_eq!(readiness_of(&probe(true, Some(2), Some(true))), WslReadiness::Ready);
        assert_eq!(readiness_of(&probe(true, None, None)), WslReadiness::DistroMissing);
        assert_eq!(readiness_of(&probe(true, Some(1), None)), WslReadiness::Version1Only);
        assert_eq!(readiness_of(&probe(true, Some(2), Some(false))), WslReadiness::EngineMissing);
        assert_eq!(readiness_of(&probe(false, None, None)), WslReadiness::NotInstalled);
        let without_a_list = Probe { list_answers: false, ..probe(true, None, None) };
        assert_eq!(readiness_of(&without_a_list), WslReadiness::NotAnswering);
    }

    #[test]
    fn a_distribution_that_could_not_be_asked_is_not_called_incomplete() {
        // A slow boot of the virtual machine must not send the user to setup.
        assert_eq!(readiness_of(&probe(true, Some(2), None)), WslReadiness::Ready);
    }

    #[test]
    fn the_restart_flag_counts_only_until_wsl_has_answered_once() {
        let flagged = Probe { restart_flagged: true, ..probe(false, None, None) };
        assert_eq!(readiness_of(&flagged), WslReadiness::RebootRequired);
        // The installer's flag stays in the registry for good. Once WSL has
        // worked here, a later failure is not a pending restart.
        let later = Probe { worked_before: true, ..flagged };
        assert_eq!(readiness_of(&later), WslReadiness::NotAnswering);
        // And a flag never hides a WSL that answers.
        let working = Probe { restart_flagged: true, ..probe(true, Some(2), Some(true)) };
        assert_eq!(readiness_of(&working), WslReadiness::Ready);
    }

    #[test]
    fn the_engine_probe_reports_the_interpreter_and_the_stamp() {
        let stamp = "0123456789abcdef".repeat(4);
        assert_eq!(
            parse_engine_probe(&format!("engine-present\n{stamp}\n\n")),
            (Some(true), Some(stamp.clone()))
        );
        // No stamp yet: a venv from a version that wrote none.
        assert_eq!(parse_engine_probe("engine-present\n\n"), (Some(true), None));
        assert_eq!(parse_engine_probe("engine-present\nnot a stamp\n"), (Some(true), None));
        assert_eq!(parse_engine_probe("engine-absent\n"), (Some(false), None));
        // wsl.exe failed before the script ran: nothing is known.
        assert_eq!(parse_engine_probe("Error code: Wsl/Service/CreateInstance/E_FAIL"), (None, None));
        assert_eq!(parse_engine_probe(""), (None, None));
        // A login shell may print something first.
        assert_eq!(
            parse_engine_probe(&format!("Welcome\nengine-present\n{stamp}\n")),
            (Some(true), Some(stamp))
        );
    }

    #[test]
    fn the_engine_probe_looks_at_the_venv_interpreter_and_the_stamp_file() {
        let script = engine_probe_script();
        assert!(script.contains("[ -x /opt/bionodulo/venv/bin/python ]"), "{script}");
        assert!(script.contains("cat /opt/bionodulo/.bionodulo-stamp"), "{script}");
    }

    #[test]
    fn only_a_sha256_is_written_as_a_stamp() {
        let stamp = "ab".repeat(32);
        assert_eq!(
            write_stamp_script(&stamp).unwrap(),
            format!("set -e; printf %s '{stamp}' > /opt/bionodulo/.bionodulo-stamp")
        );
        // The stamp is put into shell text, so nothing else is accepted.
        for bad in ["", "abc", &"AB".repeat(32), &format!("{}'; rm -rf /; '", "a".repeat(48))] {
            assert!(write_stamp_script(bad).is_err(), "{bad}");
        }
    }

    #[test]
    fn the_install_forgets_the_old_stamp_before_it_changes_anything() {
        let script = install_script("/mnt/c/Program Files/BioNodulo/bionodulo-backend");
        let forget = script.find("rm -f /opt/bionodulo/.bionodulo-stamp").expect("stamp removed");
        let install = script.find("/opt/bionodulo/venv/bin/pip install").expect("pip install");
        assert!(forget < install, "{script}");
        assert!(script.starts_with("set -e;"), "{script}");
        assert!(script.ends_with("-e '/mnt/c/Program Files/BioNodulo/bionodulo-backend'"), "{script}");
        // pip's lines are what the wizard's log shows.
        assert!(!script.contains("--quiet"), "{script}");
    }

    /// wsl.exe hands its arguments on with Windows quoting rules, which a
    /// double quote does not survive unchanged.
    #[test]
    fn no_script_needs_a_double_quote() {
        let stamp = "ab".repeat(32);
        for script in [
            engine_probe_script(),
            configure_script(),
            system_script(),
            install_script("/mnt/c/O'Brien/My Data"),
            write_stamp_script(&stamp).unwrap(),
            kill_tree_script("0.0.0.0", 8300),
            end_strays_script("0.0.0.0", &[8300, 8301], 25),
        ] {
            assert!(!script.contains('"'), "{script}");
        }
        for script in [kill_tree_script("0.0.0.0", 8300), end_strays_script("0.0.0.0", &[8300], 25)] {
            assert!(!script.contains('\\'), "{script}");
        }
    }

    #[test]
    fn the_configuration_is_written_only_when_it_differs() {
        let script = configure_script();
        assert!(script.contains("mkdir -p /opt/bionodulo/workspace"), "{script}");
        assert!(script.contains("appendWindowsPath=false"), "{script}");
        assert!(script.contains("cmp -s /opt/bionodulo/wsl.conf.new /etc/wsl.conf"), "{script}");
        let unchanged = script.find("then rm -f").unwrap();
        let written = script.find("echo wsl-conf-written").unwrap();
        assert!(unchanged < written, "only the replacing branch reports: {script}");
    }

    #[test]
    fn the_import_archive_goes_once_the_distribution_is_there() {
        let data = std::env::temp_dir().join("bn-wsl-import-archive");
        let _ = std::fs::remove_dir_all(&data);
        let dir = install_dir(&data);
        std::fs::create_dir_all(&dir).unwrap();
        let archive = import_archive(&data);
        assert_eq!(archive, dir.join("rootfs.tar.gz"));
        std::fs::write(&archive, b"archive").unwrap();
        std::fs::write(dir.join("rootfs.tar.gz.partial"), b"part").unwrap();
        std::fs::write(dir.join("ext4.vhdx"), b"the distribution's disk").unwrap();

        remove_import_archive(&data);

        assert!(!archive.exists());
        assert!(!dir.join("rootfs.tar.gz.partial").exists());
        assert!(dir.join("ext4.vhdx").exists(), "nothing else in the folder is touched");
        // Nothing to remove is not a problem, nor is a folder that is not there.
        remove_import_archive(&data);
        remove_import_archive(&data.join("no-such-folder"));
    }

    #[test]
    fn a_registered_distribution_is_never_imported_again() {
        assert_eq!(provision_plan(false, false), ProvisionPlan { import: true, system_python: true });
        // Registered with its venv: nothing but the engine install follows.
        assert_eq!(provision_plan(true, true), ProvisionPlan { import: false, system_python: false });
        // Registered, but an earlier setup stopped before the venv existed.
        assert_eq!(provision_plan(true, false), ProvisionPlan { import: false, system_python: true });
    }

    #[test]
    fn the_phases_cover_the_bar_in_order_without_gaps() {
        let spans: Vec<_> = SetupPhase::ALL.iter().map(|phase| phase.span()).collect();
        assert_eq!(spans, [(0.0, 0.35), (0.35, 0.45), (0.45, 0.70), (0.70, 0.95), (0.95, 1.0)]);
        for pair in SetupPhase::ALL.windows(2) {
            assert_eq!(pair[0].span().1, pair[1].span().0, "{pair:?}");
        }
        assert_eq!(SetupPhase::Download.fraction(0.5), 0.175);
        assert_eq!(SetupPhase::Verify.fraction(1.0), 1.0);
        // A tool that reports more than everything does not push the bar on.
        assert_eq!(SetupPhase::Download.fraction(7.0), 0.35);
        assert_eq!(SetupPhase::Engine.fraction(-1.0), 0.70);
        let ids: Vec<_> = SetupPhase::ALL.iter().map(|phase| phase.id()).collect();
        assert_eq!(ids, ["download", "import", "system", "engine", "verify"]);
    }

    #[test]
    fn the_download_headline_counts_megabytes() {
        const MIB: u64 = 1024 * 1024;
        assert_eq!(
            download_label(120 * MIB, Some(356_739_129)),
            "Downloading the Linux environment (120 of 341 MB)…"
        );
        assert_eq!(download_label(0, None), "Downloading the Linux environment (0 MB)…");
    }

    #[test]
    fn setup_refuses_a_drive_without_room_and_says_how_much_is_needed() {
        let dir = Path::new(r"C:\Users\a\AppData\Roaming\com.bionodulo.desktop\wsl\BioNodulo");
        let problem = disk_space_problem(Some(3 * 1024 * 1024 * 1024), dir).expect("too little");
        assert!(problem.contains("3.0 GB free"), "{problem}");
        assert!(problem.contains("needs 8 GB"), "{problem}");
        assert!(problem.contains("com.bionodulo.desktop"), "{problem}");
        assert_eq!(disk_space_problem(Some(MIN_FREE_BYTES), dir), None);
        assert_eq!(disk_space_problem(Some(u64::MAX), dir), None);
        // A system that does not say is not a full disk.
        assert_eq!(disk_space_problem(None, dir), None);
    }

    #[test]
    fn a_failed_step_quotes_its_last_lines_without_credentials() {
        let tail = vec![
            "Looking in indexes: https://ci:hunter2@pypi.example.org/simple".to_string(),
            "ERROR: No matching distribution found for fastapi".to_string(),
        ];
        let text = step_failure("Installing the workflow engine", &tail);
        assert!(text.starts_with("Installing the workflow engine failed:\n"), "{text}");
        assert!(text.contains("No matching distribution found"), "{text}");
        assert!(!text.contains("hunter2"), "{text}");
        assert!(step_failure("Installing Python", &[]).contains("printed nothing"));
    }

    #[test]
    fn the_root_filesystem_is_pinned_to_a_dated_release_and_its_checksum() {
        assert!(
            runtime::ROOTFS_URL.starts_with("https://cloud-images.ubuntu.com/wsl/releases/noble/20240423/")
        );
        assert!(!runtime::ROOTFS_URL.contains("/current/"), "a moving address has no checksum");
        assert!(is_stamp(runtime::ROOTFS_SHA256), "a lower-case sha256");
    }

    #[test]
    fn a_stray_backend_is_asked_to_stop_before_its_tree_is_ended() {
        let script = end_strays_script("0.0.0.0", &[8300, 8301], 25);
        let pattern = backend_pattern("0.0.0.0", 8300);
        let term = script.find(&format!("pkill -TERM -f '{pattern}'")).expect("TERM first");
        let kill = script.find("kill -KILL").expect("then KILL");
        assert!(term < kill, "{script}");
        assert!(script.contains("[ $n -lt 25 ]"), "{script}");
        assert!(script.contains("echo ended 8300") && script.contains("echo ended 8301"), "{script}");
        assert_eq!(end_strays_script("0.0.0.0", &[], 25), "");
    }

    #[test]
    fn the_tree_is_ended_children_first() {
        let script = kill_tree_script("0.0.0.0", 8300);
        let children = script.find("for c in $(pgrep -P $1); do end_tree $c; done").expect("children");
        let itself = script.find("kill -KILL $1").expect("the process itself");
        assert!(children < itself, "{script}");
        assert!(script.ends_with("; true"), "nothing to end is not a failure: {script}");
    }

    #[test]
    fn the_stopping_scripts_do_not_match_themselves() {
        // pgrep -f sees the shell that runs the script, whose command line
        // holds the pattern as text.
        for port in [830, 8300] {
            let pattern = backend_pattern("0.0.0.0", port);
            for script in [kill_tree_script("0.0.0.0", port), end_strays_script("0.0.0.0", &[port], 25)] {
                assert!(!pattern_matches(&pattern, &format!("sh -lc {script}")), "{script}");
            }
        }
    }

    #[test]
    fn vm_ip_takes_the_first_address() {
        // `hostname -I` prints every address, IPv6 included.
        assert_eq!(parse_vm_ip("172.24.60.3 fe80::215:5dff:fe0a:1").as_deref(), Some("172.24.60.3"));
    }

    #[test]
    fn vm_ip_is_absent_when_nothing_parses() {
        assert_eq!(parse_vm_ip(""), None);
        assert_eq!(parse_vm_ip("fe80::1"), None);
    }

    #[test]
    fn loopback_is_tried_before_the_vm_address() {
        let urls = candidate_urls(8400, Some("172.24.60.3"));
        assert_eq!(urls[0], "http://127.0.0.1:8400");
        assert_eq!(urls[1], "http://172.24.60.3:8400");
    }

    #[test]
    fn a_missing_vm_address_still_yields_loopback() {
        assert_eq!(candidate_urls(8400, None), vec!["http://127.0.0.1:8400"]);
    }

    #[test]
    fn every_state_has_a_distinct_key() {
        let keys: Vec<_> = [
            WslReadiness::Ready,
            WslReadiness::NotInstalled,
            WslReadiness::NotAnswering,
            WslReadiness::RebootRequired,
            WslReadiness::DistroMissing,
            WslReadiness::Version1Only,
            WslReadiness::EngineMissing,
        ]
        .iter()
        .map(|s| s.state_key())
        .collect();
        let mut unique = keys.clone();
        unique.sort_unstable();
        unique.dedup();
        assert_eq!(unique.len(), keys.len());
    }

    #[test]
    fn readiness_messages_name_the_next_action() {
        assert!(WslReadiness::NotInstalled.message().contains("wsl --install"));
        assert!(WslReadiness::NotInstalled.message().contains("administrator"));
        // Our own distribution is converted, not WSL's default changed.
        assert!(WslReadiness::Version1Only.message().contains("wsl --set-version BioNodulo 2"));
        assert!(WslReadiness::EngineMissing.message().contains("keeps the workspace and results"));
    }

    #[test]
    fn a_silent_wsl_is_waited_for_before_anything_is_installed() {
        let message = WslReadiness::NotAnswering.message();
        let place = |part: &str| message.find(part).unwrap_or_else(|| panic!("{part} is not in {message}"));
        assert!(place("did not answer") < place("try again"), "{message}");
        assert!(place("try again") < place("restart Windows"), "{message}");
        assert!(place("restart Windows") < place("Only if WSL was removed"), "{message}");
        assert!(place("Only if WSL was removed") < place("as administrator"), "{message}");
        assert!(place("as administrator") < place("`wsl --install --no-distribution`"), "{message}");
        // The error page quotes one line.
        assert!(!message.contains('\n'), "{message}");
        assert!(!WslReadiness::NotAnswering.user_fixable(), "setup cannot help while WSL is silent");
        assert_eq!(WslReadiness::NotAnswering.state_key(), "wsl-not-answering");
    }

    #[test]
    fn a_distribution_that_is_there_can_be_set_up_again_or_removed() {
        for state in [WslReadiness::Ready, WslReadiness::EngineMissing, WslReadiness::Version1Only] {
            assert!(state.registered(), "{state:?}");
        }
        for state in [
            WslReadiness::DistroMissing,
            WslReadiness::NotInstalled,
            WslReadiness::NotAnswering,
            WslReadiness::RebootRequired,
        ] {
            assert!(!state.registered(), "{state:?}");
        }
        assert!(WslReadiness::EngineMissing.user_fixable());
        assert_eq!(WslReadiness::EngineMissing.state_key(), "engine-missing");
    }

    #[test]
    fn a_pending_restart_does_not_ask_for_an_elevated_command() {
        // The installer already ran it. Repeating that advice would be wrong
        // and would read as the setup having failed.
        let message = WslReadiness::RebootRequired.message();
        assert!(message.contains("restart"), "{message}");
        assert!(!message.contains("wsl --install"), "{message}");
        assert!(message.contains("cloud"), "{message}");
    }

    #[test]
    fn the_cloud_is_offered_when_administrator_rights_are_needed() {
        // The one case the user may be unable to resolve themselves.
        assert!(!WslReadiness::NotInstalled.user_fixable());
        assert!(WslReadiness::NotInstalled.message().contains("cloud"));
        assert!(WslReadiness::DistroMissing.user_fixable());
    }

    #[test]
    fn the_virtualenv_is_not_on_the_windows_drive() {
        // Python imports over 9P would tax every backend start.
        assert!(!venv_path().starts_with("/mnt/"));
        assert!(linux_python().starts_with(&venv_path()));
    }

    #[test]
    fn shell_quoting_survives_spaces_and_apostrophes() {
        // "C:\Users\O'Brien\My Data" is an ordinary Windows home directory.
        assert_eq!(shell_quote("/mnt/c/My Data"), "'/mnt/c/My Data'");
        assert_eq!(shell_quote("/mnt/c/O'B"), r"'/mnt/c/O'\''B'");
    }

    #[test]
    fn the_workspace_is_not_on_the_windows_drive() {
        // Living under /mnt/c would cost roughly 10x on every file operation.
        assert!(!linux_workspace().starts_with("/mnt/"));
    }
}
