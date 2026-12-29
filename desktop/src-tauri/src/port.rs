//! Which port the backend listens on.
//!
//! The editor is served from `http://127.0.0.1:<port>`, and the webview keeps
//! local storage (drafts, open tabs, preferences, the cloud sign-in) per
//! origin. So every launch mode has a home port that never moves: a launch
//! that finds it taken runs on a temporary port, after asking, and the next
//! launch with the home port free shows the person's data again.

use std::net::{Ipv4Addr, SocketAddrV4, TcpListener};

use serde::Serialize;
use serde_json::Value;

/// Ports after the base that are tried before falling back to an ephemeral one.
const FALLBACK_RANGE: u16 = 50;

/// The settings keys of one launch mode's ports. Native and WSL launches keep
/// their own, so that switching local execution on and off moves neither
/// origin.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PortKeys {
    pub home: &'static str,
    pub away: &'static str,
}

pub const NATIVE_KEYS: PortKeys = PortKeys { home: "backendPort", away: "backendPortAway" };
pub const WSL_KEYS: PortKeys = PortKeys { home: "backendPortWsl", away: "backendPortAwayWsl" };

pub fn keys(via_wsl: bool) -> PortKeys {
    if via_wsl {
        WSL_KEYS
    } else {
        NATIVE_KEYS
    }
}

/// The ports kept in the settings for one launch mode.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct StoredPorts {
    /// Where the editor's local data lives. Written once, never by a fallback.
    pub home: Option<u16>,
    /// The temporary port of launches that found home taken, kept so that the
    /// temporary address is the same each time.
    pub away: Option<u16>,
}

/// What the settings said when the shell started, before the first-run wizard
/// could change them in this launch.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct EarlierUse {
    /// The native backend ran before: the setup was completed.
    pub native: bool,
    /// The WSL backend ran before: local execution was on as well.
    pub wsl: bool,
}

impl EarlierUse {
    pub fn from_settings(first_run: bool, local_execution: bool) -> EarlierUse {
        EarlierUse { native: !first_run, wsl: !first_run && local_execution }
    }

    /// Whether a launch in this mode ran before this version stored a home
    /// port: earlier versions used the base port whenever it was free, so the
    /// person's data is there.
    pub fn used_base(self, via_wsl: bool) -> bool {
        if via_wsl {
            self.wsl
        } else {
            self.native
        }
    }
}

/// The home port to record before the first choice, when none is stored yet
/// and an earlier version kept its data on `base`. Recorded even when `base`
/// is taken right now: that is the case where it matters most.
pub fn seed_home(stored_home: Option<u16>, used_base_before: bool, base: u16) -> Option<u16> {
    (stored_home.is_none() && used_base_before).then_some(base)
}

/// Where the backend listens for one launch.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Place {
    /// The home port.
    Home,
    /// No home yet (a fresh installation): this port becomes the home once
    /// the backend answers on it.
    NewHome,
    /// The home port is taken, so a temporary one is used.
    Away { home: u16 },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Choice {
    pub port: u16,
    pub place: Place,
}

impl Choice {
    pub fn home_port(&self) -> u16 {
        match self.place {
            Place::Away { home } => home,
            Place::Home | Place::NewHome => self.port,
        }
    }

    /// The ports to keep once the backend has answered on this one: a new
    /// home, or the temporary port; never a fallback in place of the home.
    pub fn to_store(&self, stored: StoredPorts) -> StoredPorts {
        match self.place {
            Place::Home => stored,
            Place::NewHome => StoredPorts { home: Some(self.port), ..stored },
            Place::Away { .. } => StoredPorts { away: Some(self.port), ..stored },
        }
    }

    pub fn address(&self) -> BackendAddress {
        BackendAddress { port: self.port, home_port: self.home_port() }
    }
}

/// Where the editor runs, and where its local data lives. They differ while
/// it runs on a temporary address.
#[derive(Serialize, Clone, Copy, Debug, PartialEq, Eq)]
pub struct BackendAddress {
    pub port: u16,
    pub home_port: u16,
}

/// The port for this launch: home when it is free; with no home yet, `base`
/// or the first free port after it; with home taken, the stored temporary
/// port when it is free, else the first free one from `base` on.
pub fn choose_port(stored: StoredPorts, base: u16) -> std::io::Result<Choice> {
    choose_port_with(stored, base, is_port_free, ephemeral_port)
}

/// [`choose_port`] with the availability check and the ephemeral fallback
/// passed in, so every branch can be tested without holding real ports.
pub fn choose_port_with(
    stored: StoredPorts,
    base: u16,
    is_free: impl Fn(u16) -> bool,
    ephemeral: impl FnOnce() -> std::io::Result<u16>,
) -> std::io::Result<Choice> {
    let Some(home) = stored.home else {
        let port = first_free(base, None, &is_free, ephemeral)?;
        return Ok(Choice { port, place: Place::NewHome });
    };
    if is_free(home) {
        return Ok(Choice { port: home, place: Place::Home });
    }
    let port = match stored.away.filter(|&away| away != home && is_free(away)) {
        Some(away) => away,
        None => first_free(base, Some(home), &is_free, ephemeral)?,
    };
    Ok(Choice { port, place: Place::Away { home } })
}

fn first_free(
    base: u16,
    except: Option<u16>,
    is_free: &impl Fn(u16) -> bool,
    ephemeral: impl FnOnce() -> std::io::Result<u16>,
) -> std::io::Result<u16> {
    let last = base.saturating_add(FALLBACK_RANGE);
    match (base..=last).find(|&p| p > 0 && Some(p) != except && is_free(p)) {
        Some(port) => Ok(port),
        None => ephemeral(),
    }
}

/// A stored port, if the settings value is one this launch mode may use.
/// Anything below `min` is ignored: under WSL low ports are not forwarded.
pub fn stored_port(value: &Value, min: u16) -> Option<u16> {
    value.as_u64().and_then(|n| u16::try_from(n).ok()).filter(|&port| port > 0 && port >= min)
}

/// True when `port` can be bound on 127.0.0.1 right now.
pub fn is_port_free(port: u16) -> bool {
    bind_loopback(port).is_ok()
}

fn bind_loopback(port: u16) -> std::io::Result<TcpListener> {
    TcpListener::bind(SocketAddrV4::new(Ipv4Addr::LOCALHOST, port))
}

/// Whether `port` cannot be bound because Windows keeps it for itself: a
/// port inside an excluded port range (Hyper-V and WSL reserve such ranges at
/// boot) is refused with "access denied", with no program listening on it.
/// Waiting for a program to close does not free such a port.
pub fn is_reserved_by_the_system(port: u16) -> bool {
    bind_loopback(port).is_err_and(|error| refused_as_reserved(&error))
}

fn refused_as_reserved(error: &std::io::Error) -> bool {
    error.kind() == std::io::ErrorKind::PermissionDenied
}

fn ephemeral_port() -> std::io::Result<u16> {
    let listener = TcpListener::bind(SocketAddrV4::new(Ipv4Addr::LOCALHOST, 0))?;
    Ok(listener.local_addr()?.port())
}

/// The program listening on a port, as far as the system tells.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Holder {
    pub pid: u32,
    /// The executable's file name; `None` when the process may not be asked.
    pub name: Option<String>,
}

/// The holder in words, for the question and the log.
pub fn describe_holder(holder: &Holder) -> String {
    match holder.name.as_deref() {
        // The Windows side of a WSL port forward: the listener is a Linux
        // program, whose name Windows does not know.
        Some(name) if name.eq_ignore_ascii_case("wslrelay.exe") => "a program running inside WSL".to_string(),
        Some(name) => format!("{name} (process {})", holder.pid),
        None => format!("process {}", holder.pid),
    }
}

pub const TRY_AGAIN: &str = "Try again";
/// ComfyUI's default port, the likeliest holder of the native home.
const COMFYUI_PORT: u16 = 8188;
pub const CONTINUE_AWAY: &str = "Continue on a temporary address";

/// What is said instead of [`away_question`] when Windows itself keeps the
/// home port: there is no program to close, so trying again is not offered.
pub fn reserved_notice(home: u16) -> String {
    format!(
        "BioNodulo keeps your open workflows, preferences and cloud sign-in at its usual \
         address, which uses port {home}. Windows has reserved that port for itself, so \
         BioNodulo starts on a temporary address this time. This usually ends after a restart \
         of Windows (`netsh int ipv4 show excludedportrange protocol=tcp` lists the reserved \
         ranges).\n\n\
         Nothing is lost: your usual workflows, preferences and sign-in are kept and come back \
         once BioNodulo can use port {home} again. Work done on the temporary address is kept \
         there and is shown the next time BioNodulo has to use it. To move a workflow from one \
         to the other, save it to a file and open it there."
    )
}

/// The question asked before a launch away from home.
pub fn away_question(home: u16, holder: Option<&Holder>) -> String {
    let by = match holder {
        Some(holder) => format!("another program, {}", describe_holder(holder)),
        None if home == COMFYUI_PORT => "another program (ComfyUI, for example, uses it)".to_string(),
        None => "another program".to_string(),
    };
    format!(
        "BioNodulo keeps your open workflows, preferences and cloud sign-in at its usual \
         address, which uses port {home}. That port is in use by {by}.\n\n\
         Close that program and choose \"{TRY_AGAIN}\", or continue on a temporary address.\n\n\
         Nothing is lost: your usual workflows, preferences and sign-in are kept and come back \
         once BioNodulo can use port {home} again. Work done on the temporary address is kept \
         there and is shown the next time BioNodulo has to use it. To move a workflow from one \
         to the other, save it to a file and open it there."
    )
}

/// The `shell.log` line of a launch away from home. `reserved` says that no
/// program holds the port: Windows keeps it in an excluded port range.
pub fn away_log_line(choice: &Choice, holder: Option<&Holder>, reserved: bool) -> String {
    let home = choice.home_port();
    let why = match holder {
        Some(holder) => format!("is in use by {}", describe_holder(holder)),
        None if reserved => "is reserved by Windows (an excluded port range)".to_string(),
        None => "is in use".to_string(),
    };
    format!(
        "home port {home} {why}, so the backend uses the temporary port {}: the editor \
         opens without the workflows, preferences and sign-in kept for port {home}, which come \
         back at a launch with port {home} free",
        choice.port
    )
}

/// The process listening on `port` on 127.0.0.1 or every IPv4 interface.
#[cfg(windows)]
pub fn holder_of(port: u16) -> Option<Holder> {
    windows::listener_pid(port).map(|pid| Holder { pid, name: windows::process_name(pid) })
}

/// Not looked up off Windows: there is no cheap system call for it, and the
/// question reads well without the name.
#[cfg(not(windows))]
pub fn holder_of(_port: u16) -> Option<Holder> {
    None
}

#[cfg(windows)]
mod windows {
    use windows_sys::Win32::Foundation::{CloseHandle, ERROR_INSUFFICIENT_BUFFER, NO_ERROR};
    use windows_sys::Win32::NetworkManagement::IpHelper::{
        GetExtendedTcpTable, MIB_TCPROW_OWNER_PID, TCP_TABLE_OWNER_PID_LISTENER,
    };
    use windows_sys::Win32::System::Threading::{
        OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION,
    };

    /// `AF_INET`; the constant lives in a WinSock feature this crate does not
    /// otherwise need.
    const AF_INET: u32 = 2;
    const LOOPBACK: [u8; 4] = [127, 0, 0, 1];

    /// The owner of the IPv4 listening socket on `port` that keeps 127.0.0.1
    /// from being bound: one on loopback or on every interface.
    pub fn listener_pid(port: u16) -> Option<u32> {
        let table = listening_table()?;
        let header = std::mem::size_of::<u32>();
        let row_size = std::mem::size_of::<MIB_TCPROW_OWNER_PID>();
        // The table starts with its row count (`dwNumEntries`), a u32 like
        // the buffer's elements. Read as that one number: a reference to the
        // whole table type would also cover a first row that may not be
        // there.
        let count = *table.first()?;
        let bytes = table.len() * std::mem::size_of::<u32>();
        let count = (count as usize).min(bytes.saturating_sub(header) / row_size);
        // SAFETY: `count` rows fit in the buffer after the header (clamped
        // above); the rows follow the count without padding (all fields u32).
        let rows = unsafe {
            std::slice::from_raw_parts(
                table.as_ptr().cast::<u8>().add(header).cast::<MIB_TCPROW_OWNER_PID>(),
                count,
            )
        };
        // The port is in network byte order in the low 16 bits; the address
        // is in network byte order as a whole.
        let on = |address: [u8; 4]| {
            rows.iter()
                .find(|row| {
                    u16::from_be(row.dwLocalPort as u16) == port && row.dwLocalAddr.to_ne_bytes() == address
                })
                .map(|row| row.dwOwningPid)
        };
        on(LOOPBACK).or_else(|| on([0, 0, 0, 0]))
    }

    fn listening_table() -> Option<Vec<u32>> {
        let mut size: u32 = 0;
        for _ in 0..4 {
            let mut buffer = vec![0u32; (size as usize).div_ceil(4).max(1)];
            size = (buffer.len() * 4) as u32;
            // SAFETY: `buffer` is writable for `size` bytes; the call writes at
            // most that many and reports the size it needs otherwise.
            let status = unsafe {
                GetExtendedTcpTable(
                    buffer.as_mut_ptr().cast(),
                    &mut size,
                    0,
                    AF_INET,
                    TCP_TABLE_OWNER_PID_LISTENER,
                    0,
                )
            };
            match status {
                NO_ERROR => return Some(buffer),
                ERROR_INSUFFICIENT_BUFFER => continue,
                _ => return None,
            }
        }
        None
    }

    /// The executable's file name, when this user may ask for it.
    pub fn process_name(pid: u32) -> Option<String> {
        // SAFETY: a plain query; a null handle means no access or no process.
        let process = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid) };
        if process.is_null() {
            return None;
        }
        let mut path = vec![0u16; 1024];
        let mut len = path.len() as u32;
        // SAFETY: `path` is writable for `len` UTF-16 units and `process` is a
        // live handle, closed right after.
        let ok = unsafe {
            let ok = QueryFullProcessImageNameW(process, PROCESS_NAME_WIN32, path.as_mut_ptr(), &mut len);
            CloseHandle(process);
            ok
        };
        if ok == 0 {
            return None;
        }
        let full = String::from_utf16_lossy(&path[..len as usize]);
        let name = full.rsplit(['\\', '/']).next().unwrap_or(&full).to_string();
        (!name.is_empty()).then_some(name)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn never() -> std::io::Result<u16> {
        panic!("the ephemeral fallback must not be used here")
    }

    fn stored(home: Option<u16>, away: Option<u16>) -> StoredPorts {
        StoredPorts { home, away }
    }

    #[test]
    fn a_free_home_is_used() {
        let got = choose_port_with(stored(Some(8188), Some(8189)), 8188, |_| true, never).unwrap();
        assert_eq!(got, Choice { port: 8188, place: Place::Home });
        assert_eq!(got.to_store(stored(Some(8188), Some(8189))), stored(Some(8188), Some(8189)));
    }

    #[test]
    fn home_comes_back_after_a_launch_away() {
        // The next launch with 8188 free again: home, not the temporary port.
        let got = choose_port_with(stored(Some(8188), Some(8189)), 8188, |_| true, never).unwrap();
        assert_eq!(got.port, 8188);
        assert_eq!(got.place, Place::Home);
    }

    #[test]
    fn a_taken_home_is_not_replaced() {
        let got = choose_port_with(stored(Some(8188), None), 8188, |p| p != 8188, never).unwrap();
        assert_eq!(got, Choice { port: 8189, place: Place::Away { home: 8188 } });
        assert_eq!(
            got.to_store(stored(Some(8188), None)),
            stored(Some(8188), Some(8189)),
            "only the temporary port is stored"
        );
        assert_eq!(got.address(), BackendAddress { port: 8189, home_port: 8188 });
    }

    #[test]
    fn the_away_port_is_stable() {
        let got = choose_port_with(stored(Some(8188), Some(8195)), 8188, |p| p != 8188, never).unwrap();
        assert_eq!(got, Choice { port: 8195, place: Place::Away { home: 8188 } });
    }

    #[test]
    fn a_taken_away_port_moves_the_away_port_only() {
        let got = choose_port_with(stored(Some(8188), Some(8195)), 8188, |p| p != 8188 && p != 8195, never)
            .unwrap();
        assert_eq!(got, Choice { port: 8189, place: Place::Away { home: 8188 } });
        assert_eq!(got.to_store(stored(Some(8188), Some(8195))), stored(Some(8188), Some(8189)));
    }

    #[test]
    fn the_away_port_is_never_the_home_port() {
        // A home that is not the base (a fresh install that started on 8191)
        // and an away port stored as the home after a settings mix-up.
        let got = choose_port_with(stored(Some(8191), Some(8191)), 8188, |p| p != 8191 && p >= 8190, never)
            .unwrap();
        assert_eq!(got, Choice { port: 8190, place: Place::Away { home: 8191 } });
    }

    #[test]
    fn home_is_seeded_with_base_for_an_existing_user() {
        let earlier = EarlierUse::from_settings(false, false);
        let seed = seed_home(None, earlier.used_base(false), 8188);
        assert_eq!(seed, Some(8188));
        // Seeded even with 8188 taken right now: the launch goes away from it.
        let got = choose_port_with(stored(seed, None), 8188, |p| p != 8188, never).unwrap();
        assert_eq!(got, Choice { port: 8189, place: Place::Away { home: 8188 } });
        assert_eq!(seed_home(Some(8191), true, 8188), None, "a stored home is never replaced");
    }

    #[test]
    fn a_fresh_install_keeps_its_first_port() {
        let earlier = EarlierUse::from_settings(true, false);
        assert_eq!(seed_home(None, earlier.used_base(false), 8188), None);
        let got = choose_port_with(StoredPorts::default(), 8188, |p| p != 8188, never).unwrap();
        assert_eq!(got, Choice { port: 8189, place: Place::NewHome });
        assert_eq!(got.to_store(StoredPorts::default()), stored(Some(8189), None));
        assert_eq!(got.home_port(), 8189);
    }

    #[test]
    fn the_wsl_home_is_seeded_only_when_local_execution_was_on() {
        assert!(EarlierUse::from_settings(false, true).used_base(true));
        assert!(!EarlierUse::from_settings(false, false).used_base(true));
        assert!(!EarlierUse::from_settings(true, true).used_base(true));
        assert!(EarlierUse::from_settings(false, true).used_base(false));
        assert_eq!(keys(true), WSL_KEYS);
        assert_eq!(keys(false), NATIVE_KEYS);
    }

    #[test]
    fn an_exhausted_range_takes_an_ephemeral_port() {
        let got = choose_port_with(stored(Some(8188), None), 8188, |p| p > 8238, || Ok(51234)).unwrap();
        assert_eq!(got, Choice { port: 51234, place: Place::Away { home: 8188 } });
        let got = choose_port_with(StoredPorts::default(), 8188, |_| false, || Ok(51234)).unwrap();
        assert_eq!(got, Choice { port: 51234, place: Place::NewHome });
    }

    #[test]
    fn the_range_ends_at_base_plus_fifty() {
        let got = choose_port_with(stored(Some(8188), None), 8188, |p| p == 8238, never).unwrap();
        assert_eq!(got.port, 8238);
    }

    #[test]
    fn the_range_does_not_overflow_at_the_top() {
        let got = choose_port_with(StoredPorts::default(), 65530, |p| p == 65535, never).unwrap();
        assert_eq!(got, Choice { port: 65535, place: Place::NewHome });
    }

    #[test]
    fn a_stored_port_must_be_a_usable_number() {
        assert_eq!(stored_port(&json!(8188), 8188), Some(8188));
        assert_eq!(stored_port(&json!(51234), 8300), Some(51234));
        assert_eq!(stored_port(&json!(8188), 8300), None, "below the WSL minimum");
        assert_eq!(stored_port(&json!(0), 0), None);
        assert_eq!(stored_port(&json!(70000), 8188), None);
        assert_eq!(stored_port(&json!(-1), 8188), None);
        assert_eq!(stored_port(&json!("8188"), 8188), None);
        assert_eq!(stored_port(&Value::Null, 8188), None);
    }

    #[test]
    fn the_question_names_the_port_and_says_nothing_is_lost() {
        let comfy = Holder { pid: 4242, name: Some("python.exe".into()) };
        let text = away_question(8188, Some(&comfy));
        assert!(text.contains("port 8188"), "{text}");
        assert!(text.contains("python.exe (process 4242)"), "{text}");
        assert!(text.contains("Nothing is lost"), "{text}");
        assert!(text.contains("come back once BioNodulo can use port 8188 again"), "{text}");
        assert!(text.contains(TRY_AGAIN), "{text}");
        let unknown = away_question(8188, None);
        assert!(unknown.contains("in use by another program (ComfyUI, for example, uses it)."), "{unknown}");
        let wsl = away_question(8300, None);
        assert!(wsl.contains("in use by another program."), "{wsl}");
        assert!(!wsl.contains("ComfyUI"), "{wsl}");
    }

    #[test]
    fn a_holder_is_described_in_plain_words() {
        let relay = Holder { pid: 7, name: Some("WSLRelay.exe".into()) };
        assert_eq!(describe_holder(&relay), "a program running inside WSL");
        assert_eq!(describe_holder(&Holder { pid: 4, name: None }), "process 4");
        let choice = Choice { port: 8189, place: Place::Away { home: 8188 } };
        let line = away_log_line(&choice, Some(&relay), false);
        assert!(line.starts_with("home port 8188 is in use by a program running inside WSL"), "{line}");
        assert!(line.contains("temporary port 8189"), "{line}");
        assert!(away_log_line(&choice, None, false).starts_with("home port 8188 is in use, so"));
    }

    #[test]
    fn a_port_windows_reserved_is_not_blamed_on_another_program() {
        // What bind() answers inside an excluded port range.
        let denied = std::io::Error::from(std::io::ErrorKind::PermissionDenied);
        assert!(refused_as_reserved(&denied));
        #[cfg(windows)]
        assert!(refused_as_reserved(&std::io::Error::from_raw_os_error(10013)), "WSAEACCES");
        assert!(!refused_as_reserved(&std::io::Error::from(std::io::ErrorKind::AddrInUse)));

        let notice = reserved_notice(8750);
        assert!(notice.contains("Windows has reserved that port for itself"), "{notice}");
        assert!(notice.contains("after a restart of Windows"), "{notice}");
        assert!(notice.contains("netsh int ipv4 show excludedportrange"), "{notice}");
        assert!(notice.contains("Nothing is lost"), "{notice}");
        // Closing a program and trying again cannot help, so neither is said.
        assert!(!notice.contains("another program"), "{notice}");
        assert!(!notice.contains(TRY_AGAIN), "{notice}");

        let choice = Choice { port: 8189, place: Place::Away { home: 8750 } };
        let line = away_log_line(&choice, None, true);
        assert!(
            line.starts_with("home port 8750 is reserved by Windows (an excluded port range), so"),
            "{line}"
        );
        // A program that is found is named, whatever bind() said.
        let holder = Holder { pid: 4, name: None };
        assert!(
            away_log_line(&choice, Some(&holder), true).starts_with("home port 8750 is in use by process 4")
        );
    }

    #[test]
    fn a_port_a_program_holds_is_not_called_reserved() {
        let held = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = held.local_addr().unwrap().port();
        assert!(!is_port_free(port));
        assert!(!is_reserved_by_the_system(port));
        drop(held);
        assert!(!is_reserved_by_the_system(port), "a free port is not reserved either");
    }

    #[cfg(windows)]
    #[test]
    fn the_program_holding_a_port_is_found() {
        let held = TcpListener::bind((Ipv4Addr::LOCALHOST, 0)).unwrap();
        let port = held.local_addr().unwrap().port();
        let holder = holder_of(port).expect("the listener of this test");
        assert_eq!(holder.pid, std::process::id());
        let exe = std::env::current_exe().unwrap();
        assert_eq!(holder.name.as_deref(), exe.file_name().and_then(|n| n.to_str()));
        drop(held);
        assert_eq!(holder_of(port), None);
    }

    /// One launch as the shell runs it, with real sockets: seed the home,
    /// choose, and (the backend having answered, the person having chosen to
    /// continue when asked) store what the choice says.
    fn launch(settings: &mut StoredPorts, earlier: EarlierUse, base: u16) -> Choice {
        if let Some(home) = seed_home(settings.home, earlier.used_base(false), base) {
            settings.home = Some(home);
        }
        let choice = choose_port(*settings, base).unwrap();
        *settings = choice.to_store(*settings);
        choice
    }

    /// Hold `port` the way another program would; `None` when something on
    /// this machine already holds it, which the caller treats the same way.
    fn hold(port: u16) -> Option<TcpListener> {
        TcpListener::bind((Ipv4Addr::LOCALHOST, port)).ok()
    }

    #[test]
    fn the_home_port_policy_with_a_real_listener_on_8188() {
        const BASE: u16 = 8188;
        let upgrader = EarlierUse::from_settings(false, false);
        let fresh = EarlierUse::from_settings(true, false);
        // Something else on this machine may hold 8188 for good; then the
        // steps that need it free cannot be shown here.
        let base_can_be_freed = {
            let probe = hold(BASE);
            probe.is_some()
        };

        // First launch after the update, 8188 taken (ComfyUI): home stays
        // 8188, the launch runs away from it.
        let mut settings = StoredPorts::default();
        let comfy = hold(BASE);
        let first = launch(&mut settings, upgrader, BASE);
        assert_eq!(first.place, Place::Away { home: BASE });
        assert_ne!(first.port, BASE);
        assert_eq!(settings.home, Some(BASE));
        assert_eq!(settings.away, Some(first.port));

        // A second launch with 8188 still taken uses the same temporary port.
        let second = launch(&mut settings, upgrader, BASE);
        assert_eq!(second, first);
        drop(comfy);

        // The next launch with 8188 free is home again, where the old drafts are.
        if !base_can_be_freed {
            eprintln!(
                "SKIPPED: another program holds port {BASE} on this machine, so the launch that \
                 finds it free again was not exercised"
            );
        }
        if base_can_be_freed {
            let back = launch(&mut settings, upgrader, BASE);
            assert_eq!(back, Choice { port: BASE, place: Place::Home });
            assert_eq!(settings.home, Some(BASE), "a launch away never moved the home");
        }

        // A fresh install with 8188 taken: its first port becomes its home and
        // stays it, also once 8188 is free.
        let mut settings = StoredPorts::default();
        let comfy = hold(BASE);
        let first = launch(&mut settings, fresh, BASE);
        assert_eq!(first.place, Place::NewHome);
        assert_ne!(first.port, BASE);
        assert_eq!(settings.home, Some(first.port));
        drop(comfy);
        let later = launch(&mut settings, fresh, BASE);
        assert_eq!(later, Choice { port: first.port, place: Place::Home });

        // Home taken on a later day: away, home unchanged, then home again.
        let fresh_home = first.port;
        let other = hold(fresh_home).expect("the fresh home was just free");
        let away = launch(&mut settings, fresh, BASE);
        assert_eq!(away.place, Place::Away { home: fresh_home });
        assert_ne!(away.port, fresh_home);
        assert_eq!(settings.home, Some(fresh_home));
        drop(other);
        let back = launch(&mut settings, fresh, BASE);
        assert_eq!(back, Choice { port: fresh_home, place: Place::Home });
    }
}
