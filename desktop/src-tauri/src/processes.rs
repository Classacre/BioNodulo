//! The processes of this computer, as far as ending a backend needs them: the
//! tools one has started, and a backend that an earlier run of the app left
//! behind on the port this one starts on.

use std::path::Path;
use std::time::{Duration, Instant};

/// A process and the one that started it.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Process {
    pub pid: u32,
    pub parent: u32,
}

/// How many generations of parents are looked at: a table read while
/// processes come and go can hold a circle.
const GENERATIONS: usize = 32;

/// Everything `root` has started and what those processes started, not `root`
/// itself.
#[cfg(any(unix, test))]
pub fn descendants(table: &[Process], root: u32) -> Vec<u32> {
    let mut found = vec![root];
    let mut next = 0;
    while next < found.len() {
        let parent = found[next];
        for process in table.iter().filter(|p| p.parent == parent) {
            if !found.contains(&process.pid) {
                found.push(process.pid);
            }
        }
        next += 1;
    }
    found.split_off(1)
}

/// Whether a command line is that of a backend this installation started for
/// this person on `port`: `main.py` with the arguments every version of the
/// shell has given it, in their order, and this person's workspace.
fn is_own_backend(arguments: &[String], bind_host: &str, port: u16, workspace: &Path) -> bool {
    let Some(script) = arguments
        .iter()
        .position(|argument| Path::new(argument).file_name().is_some_and(|name| name == "main.py"))
    else {
        return false;
    };
    let port = port.to_string();
    let [host_flag, host, port_flag, own_port, root_flag, root, ..] = &arguments[script + 1..] else {
        return false;
    };
    [host_flag, host, port_flag, own_port, root_flag]
        == ["--host", bind_host, "--port", &port, "--project-root"]
        && same_path(root, &workspace.to_string_lossy())
}

fn same_path(a: &str, b: &str) -> bool {
    if cfg!(windows) {
        a.to_lowercase() == b.to_lowercase()
    } else {
        a == b
    }
}

/// Whether a shell other than this one still runs the process: the app open in
/// another session of the same person.
fn belongs_to_another_shell(
    table: &[Process],
    pid: u32,
    this_shell: u32,
    is_shell: &impl Fn(u32) -> bool,
) -> bool {
    let mut child = pid;
    for _ in 0..GENERATIONS {
        let Some(parent) = table.iter().find(|p| p.pid == child).map(|p| p.parent) else {
            return false;
        };
        if parent == this_shell {
            return false;
        }
        if is_shell(parent) {
            return true;
        }
        child = parent;
    }
    false
}

/// The backends of this app that listen on `port` although no shell runs them.
fn left_behind(bind_host: &str, port: u16, workspace: &Path) -> Vec<u32> {
    let shell_name = std::env::current_exe().ok().and_then(|exe| exe.file_name().map(|n| n.to_os_string()));
    let is_shell = |pid: u32| {
        let program = system::arguments(pid).and_then(|arguments| arguments.into_iter().next());
        program.is_some_and(|program| Path::new(&program).file_name() == shell_name.as_deref())
    };
    let table = system::table();
    let own: Vec<u32> = table
        .iter()
        .map(|process| process.pid)
        .filter(|&pid| {
            system::arguments(pid)
                .is_some_and(|arguments| is_own_backend(&arguments, bind_host, port, workspace))
        })
        .collect();
    own.iter()
        .copied()
        // On Windows an environment's python.exe starts the real interpreter
        // with the same arguments: the first of the two takes the other along.
        .filter(|&pid| !table.iter().any(|p| p.pid == pid && own.contains(&p.parent)))
        .filter(|&pid| !belongs_to_another_shell(&table, pid, std::process::id(), &is_shell))
        .collect()
}

/// End the backends an earlier run of this app left on `port`, and their
/// tools: the shell crashed or was killed, or an earlier version did not stop
/// its backend when the person quit. Left alone, one holds the port, and the
/// start that follows would find its home taken by itself. A program that is
/// not a backend of this app is never touched. Blocks for as long as a
/// backend takes to end, `grace` at most.
pub fn end_left_behind(bind_host: &str, port: u16, workspace: &Path, grace: Duration) {
    for pid in left_behind(bind_host, port, workspace) {
        system::ask_to_end(pid);
        let asked = Instant::now();
        while system::is_running(pid) && asked.elapsed() < grace {
            std::thread::sleep(Duration::from_millis(100));
        }
        if system::is_running(pid) {
            end_tree(pid);
        }
        log::warn!("[supervisor] ended a backend left on port {port} by an earlier run (process {pid})");
    }
}

/// End a process and everything it has started, now.
pub fn end_tree(root: u32) {
    system::end_tree(root);
}

#[cfg(unix)]
mod system {
    use nix::sys::signal::{kill, Signal};
    use nix::unistd::Pid;

    use super::{descendants, Process};

    fn send(pid: u32, signal: Signal) {
        // 0 and negative numbers name whole groups of processes.
        if let Some(pid) = i32::try_from(pid).ok().filter(|&pid| pid > 1) {
            let _ = kill(Pid::from_raw(pid), signal);
        }
    }

    pub fn ask_to_end(pid: u32) {
        send(pid, Signal::SIGTERM);
    }

    pub fn is_running(pid: u32) -> bool {
        i32::try_from(pid).is_ok_and(|pid| kill(Pid::from_raw(pid), None).is_ok())
    }

    /// Each tool runs in a session of its own, so no signal to a group reaches
    /// them all, and once the backend is gone nothing names them as its own:
    /// it is stopped first, then looked at, then ended with what it started.
    pub fn end_tree(root: u32) {
        send(root, Signal::SIGSTOP);
        for pid in descendants(&table(), root) {
            send(pid, Signal::SIGKILL);
        }
        send(root, Signal::SIGKILL);
    }

    pub fn table() -> Vec<Process> {
        let listed = std::process::Command::new("ps").args(["-A", "-o", "pid=,ppid="]).output();
        match listed {
            Ok(listed) => super::parse_table(&String::from_utf8_lossy(&listed.stdout)),
            Err(error) => {
                log::warn!("[supervisor] cannot list the running processes: {error}");
                Vec::new()
            }
        }
    }

    #[cfg(target_os = "linux")]
    pub fn arguments(pid: u32) -> Option<Vec<String>> {
        let line = std::fs::read(format!("/proc/{pid}/cmdline")).ok()?;
        let line = line.strip_suffix(b"\0").unwrap_or(&line);
        Some(line.split(|&b| b == 0).map(|part| String::from_utf8_lossy(part).into_owned()).collect())
    }

    #[cfg(target_os = "macos")]
    pub fn arguments(pid: u32) -> Option<Vec<String>> {
        use nix::libc;
        let mut name = [libc::CTL_KERN, libc::KERN_PROCARGS2, i32::try_from(pid).ok()?];
        // The kernel's own limit for the arguments and the environment of a
        // process; asked for by size first, it answers with this number too.
        let mut buffer = vec![0u8; 1024 * 1024];
        let mut size = buffer.len();
        // SAFETY: `name` and `buffer` live through the call with the lengths
        // given; the kernel writes at most `size` bytes and sets it.
        let answer = unsafe {
            libc::sysctl(
                name.as_mut_ptr(),
                name.len() as libc::c_uint,
                buffer.as_mut_ptr().cast(),
                &mut size,
                std::ptr::null_mut(),
                0,
            )
        };
        (answer == 0).then(|| super::parse_procargs(&buffer[..size.min(buffer.len())])).flatten()
    }
}

#[cfg(windows)]
mod system {
    use std::os::windows::process::CommandExt;

    use windows_sys::Wdk::System::Threading::{NtQueryInformationProcess, ProcessCommandLineInformation};
    use windows_sys::Win32::Foundation::{CloseHandle, LocalFree, INVALID_HANDLE_VALUE, UNICODE_STRING};
    use windows_sys::Win32::System::Diagnostics::ToolHelp::{
        CreateToolhelp32Snapshot, Process32FirstW, Process32NextW, PROCESSENTRY32W, TH32CS_SNAPPROCESS,
    };
    use windows_sys::Win32::System::Threading::{OpenProcess, PROCESS_QUERY_LIMITED_INFORMATION};
    use windows_sys::Win32::UI::Shell::CommandLineToArgvW;

    use super::Process;

    /// Windows has no request a program without a window hears.
    pub fn ask_to_end(pid: u32) {
        end_tree(pid);
    }

    pub fn is_running(pid: u32) -> bool {
        table().iter().any(|process| process.pid == pid)
    }

    pub fn end_tree(root: u32) {
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let system = std::env::var_os("SYSTEMROOT").unwrap_or_else(|| r"C:\Windows".into());
        let ended = std::process::Command::new(std::path::Path::new(&system).join(r"System32\taskkill.exe"))
            .args(["/PID", &root.to_string(), "/T", "/F"])
            .creation_flags(CREATE_NO_WINDOW)
            .output();
        if let Err(error) = ended {
            log::warn!("[supervisor] could not end process {root}: {error}");
        }
    }

    pub fn table() -> Vec<Process> {
        let mut found = Vec::new();
        // SAFETY: the snapshot is closed below; `entry` is a plain structure
        // that carries its own size, as the calls ask.
        unsafe {
            let snapshot = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
            if snapshot == INVALID_HANDLE_VALUE {
                return found;
            }
            let mut entry: PROCESSENTRY32W = std::mem::zeroed();
            entry.dwSize = std::mem::size_of::<PROCESSENTRY32W>() as u32;
            let mut more = Process32FirstW(snapshot, &mut entry);
            while more != 0 {
                found.push(Process { pid: entry.th32ProcessID, parent: entry.th32ParentProcessID });
                more = Process32NextW(snapshot, &mut entry);
            }
            CloseHandle(snapshot);
        }
        found
    }

    /// The command line of a process this person may ask about.
    pub fn arguments(pid: u32) -> Option<Vec<String>> {
        // A UNICODE_STRING and the text it points to, which is at most 64 KiB;
        // in words, so that the structure at the front is aligned.
        let mut answer = vec![0u64; (66 * 1024) / 8];
        let mut size = 0u32;
        // SAFETY: a plain query into a buffer of the length given, with a
        // handle that is closed right after it.
        let status = unsafe {
            let process = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid);
            if process.is_null() {
                return None;
            }
            let status = NtQueryInformationProcess(
                process,
                ProcessCommandLineInformation,
                answer.as_mut_ptr().cast(),
                (answer.len() * 8) as u32,
                &mut size,
            );
            CloseHandle(process);
            status
        };
        if status < 0 {
            return None;
        }
        // SAFETY: on success the buffer starts with the structure, whose text
        // lies inside the same buffer.
        let mut line = unsafe {
            let text = &*answer.as_ptr().cast::<UNICODE_STRING>();
            if text.Buffer.is_null() || text.Length == 0 {
                return None;
            }
            std::slice::from_raw_parts(text.Buffer, usize::from(text.Length) / 2).to_vec()
        };
        line.push(0);
        let mut count = 0;
        // SAFETY: `line` ends with a NUL. The array and its texts are one
        // block that belongs to this process until it is freed.
        unsafe {
            let parts = CommandLineToArgvW(line.as_ptr(), &mut count);
            if parts.is_null() {
                return None;
            }
            let arguments = (0..usize::try_from(count).unwrap_or(0))
                .map(|index| {
                    let part = *parts.add(index);
                    let length = (0..).take_while(|&at| *part.add(at) != 0).count();
                    String::from_utf16_lossy(std::slice::from_raw_parts(part, length))
                })
                .collect();
            LocalFree(parts.cast());
            Some(arguments)
        }
    }
}

/// The lines of `ps -o pid=,ppid=`.
#[cfg(any(unix, test))]
fn parse_table(listing: &str) -> Vec<Process> {
    listing
        .lines()
        .filter_map(|line| {
            let mut numbers = line.split_whitespace().map(str::parse::<u32>);
            Some(Process { pid: numbers.next()?.ok()?, parent: numbers.next()?.ok()? })
        })
        .collect()
}

/// The arguments in what macOS answers for a process: their number, the path
/// of the program, NUL bytes up to an even address, the arguments, and then
/// the environment.
#[cfg(any(target_os = "macos", test))]
fn parse_procargs(answer: &[u8]) -> Option<Vec<String>> {
    let (count, rest) = (answer.get(..4)?, answer.get(4..)?);
    let count = usize::try_from(i32::from_ne_bytes(count.try_into().ok()?)).ok()?;
    let program_end = rest.iter().position(|&b| b == 0)?;
    let first = rest[program_end..].iter().position(|&b| b != 0)? + program_end;
    let arguments: Vec<String> = rest[first..]
        .split(|&b| b == 0)
        .take(count)
        .map(|part| String::from_utf8_lossy(part).into_owned())
        .collect();
    (arguments.len() == count).then_some(arguments)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn table(pairs: &[(u32, u32)]) -> Vec<Process> {
        pairs.iter().map(|&(pid, parent)| Process { pid, parent }).collect()
    }

    fn line(parts: &[&str]) -> Vec<String> {
        parts.iter().map(|part| part.to_string()).collect()
    }

    #[test]
    fn the_tools_of_a_backend_are_found_through_their_shells() {
        let table = table(&[(10, 1), (11, 10), (12, 11), (13, 10), (20, 1), (21, 20)]);
        let mut found = descendants(&table, 10);
        found.sort_unstable();
        assert_eq!(found, [11, 12, 13]);
        assert!(descendants(&table, 21).is_empty());
    }

    #[test]
    fn a_circle_in_the_table_does_not_hang() {
        let table = table(&[(10, 12), (11, 10), (12, 11)]);
        let mut found = descendants(&table, 10);
        found.sort_unstable();
        assert_eq!(found, [11, 12]);
        assert!(!belongs_to_another_shell(&table, 10, 1, &|_| false));
    }

    #[test]
    fn only_this_persons_backend_on_this_port_is_recognised() {
        let workspace = Path::new("/home/Łukasz/.local/share/com.bionodulo.desktop/workspace");
        let root = workspace.to_str().unwrap();
        let start = |port: &str, root: &str| {
            line(&[
                "/venv/bin/python",
                "/opt/app/main.py",
                "--host",
                "127.0.0.1",
                "--port",
                port,
                "--project-root",
                root,
            ])
        };
        assert!(is_own_backend(&start("8188", root), "127.0.0.1", 8188, workspace));
        let mut with_more = start("8188", root);
        with_more.push("--stop-when-stdin-closes".into());
        assert!(is_own_backend(&with_more, "127.0.0.1", 8188, workspace));

        assert!(!is_own_backend(&start("8189", root), "127.0.0.1", 8188, workspace), "another port");
        assert!(!is_own_backend(&start("8188", "/home/ada/workspace"), "127.0.0.1", 8188, workspace));
        assert!(!is_own_backend(&start("8188", root), "0.0.0.0", 8188, workspace), "another way to start");
        // ComfyUI listens on the same port and is started from a main.py too.
        let comfy = line(&["python", "main.py", "--listen", "127.0.0.1", "--port", "8188"]);
        assert!(!is_own_backend(&comfy, "127.0.0.1", 8188, workspace));
        assert!(!is_own_backend(&line(&["python", "main.py"]), "127.0.0.1", 8188, workspace));
        assert!(!is_own_backend(&[], "127.0.0.1", 8188, workspace));
        let editor = line(&["vim", "/opt/app/main.py"]);
        assert!(!is_own_backend(&editor, "127.0.0.1", 8188, workspace));
    }

    #[test]
    fn a_backend_of_an_app_that_is_open_elsewhere_is_left_alone() {
        // 50 is a shell, 51 the launcher of its environment, 52 the backend.
        let table = table(&[(50, 1), (51, 50), (52, 51), (60, 1), (61, 60)]);
        let is_shell = |pid: u32| pid == 50 || pid == 60;
        assert!(belongs_to_another_shell(&table, 52, 60, &is_shell));
        assert!(!belongs_to_another_shell(&table, 61, 60, &is_shell), "this shell's own");
        assert!(!belongs_to_another_shell(&table, 60, 99, &is_shell), "its parent is the system");
    }

    #[test]
    fn the_process_list_is_read_line_by_line() {
        assert_eq!(
            parse_table("    1     0\n  812     1\nnonsense\n 9000   812\n"),
            table(&[(1, 0), (812, 1), (9000, 812)])
        );
    }

    #[test]
    fn the_arguments_macos_answers_are_told_from_the_environment() {
        let mut answer = 3i32.to_ne_bytes().to_vec();
        answer.extend_from_slice(
            "/opt/python3.12\0\0\0\0python\0main.py\0/Users/Łukasz\0HOME=/Users/x\0\0".as_bytes(),
        );
        assert_eq!(parse_procargs(&answer), Some(line(&["python", "main.py", "/Users/Łukasz"])));
        assert_eq!(parse_procargs(b"\x01\0"), None);
        assert_eq!(parse_procargs(&9i32.to_ne_bytes()), None);
    }

    /// This test program itself: what the system says about it is known.
    #[test]
    fn the_system_names_the_arguments_and_the_parent_of_a_process() {
        let own = system::arguments(std::process::id()).expect("a process may ask about itself");
        assert_eq!(own, std::env::args().collect::<Vec<_>>());
        assert!(system::table().iter().any(|p| p.pid == std::process::id() && p.parent > 0));
        assert_eq!(system::arguments(u32::MAX - 7), None);
    }

    /// A stand-in for the backend: a script called main.py with its arguments.
    /// Python is not everywhere these tests run, so a shell plays it.
    fn stand_in(name: &str, port: u16, workspace: &Path) -> std::process::Child {
        let dir = std::env::temp_dir().join(format!("bn-processes-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        let script = dir.join("main.py");
        let mut command = if cfg!(windows) {
            // cmd.exe reads what follows /K as its command and stays.
            let mut c = std::process::Command::new("cmd");
            c.args(["/D", "/Q", "/K", "ping -n 60 127.0.0.1 >NUL & rem"]);
            c
        } else {
            std::fs::write(&script, "trap '' TERM\nsleep 60 &\nsleep 60\n").unwrap();
            std::process::Command::new("sh")
        };
        command
            .arg(&script)
            .args(["--host", "127.0.0.1", "--port", &port.to_string(), "--project-root"])
            .arg(workspace)
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::null())
            .stderr(std::process::Stdio::null())
            .spawn()
            .unwrap()
    }

    fn wait_for(what: &str, mut happened: impl FnMut() -> bool) {
        let started = Instant::now();
        while !happened() {
            assert!(started.elapsed() < Duration::from_secs(20), "{what}");
            std::thread::sleep(Duration::from_millis(50));
        }
    }

    #[test]
    fn a_backend_left_behind_is_ended_with_its_tools_and_another_one_is_not() {
        let workspace = std::env::temp_dir().join("bn-processes Łukasz 山田").join("workspace");
        let elsewhere = std::env::temp_dir().join("bn-processes ada").join("workspace");
        let mut own = stand_in("own", 28188, &workspace);
        let mut other_port = stand_in("port", 28189, &workspace);
        let mut other_person = stand_in("person", 28188, &elsewhere);
        wait_for("the stand-in starts its tool", || !descendants(&system::table(), own.id()).is_empty());
        let tools = descendants(&system::table(), own.id());

        assert_eq!(left_behind("127.0.0.1", 28188, &workspace), [own.id()]);
        end_left_behind("127.0.0.1", 28188, &workspace, Duration::from_millis(300));

        wait_for("the backend ends", || own.try_wait().unwrap().is_some());
        wait_for("its tools end", || !system::table().iter().any(|p| tools.contains(&p.pid)));
        for other in [&mut other_port, &mut other_person] {
            assert!(other.try_wait().unwrap().is_none(), "another program was ended");
            end_tree(other.id());
            other.wait().unwrap();
        }
    }
}
