//! What went wrong when the backend did not start, in words the error page can
//! show, and the one action most likely to fix it.

use serde::Serialize;

use crate::wsl::WslReadiness;

#[derive(Serialize, Clone, Copy, Debug, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum FailureKind {
    /// A rebuild or repair of the Python environment itself failed.
    SetupFailed,
    /// The venv interpreter is missing or points at one that is gone.
    PythonMissing,
    /// wsl.exe could not start the private distribution.
    WslUnavailable,
    /// WSL works on this computer but did not answer this time.
    WslNotAnswering,
    /// The backend started but a Python package is not installed.
    MissingModule,
    /// The backend could not bind its port.
    PortInUse,
    /// The backend was still not answering when the budget ran out.
    Timeout,
    /// The backend stopped, or could not be launched, for another reason.
    Exited,
}

/// The fix the error page offers next to Retry.
#[derive(Serialize, Clone, Copy, Debug, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum FailureAction {
    /// Reinstall the backend's packages into the existing environment.
    RepairEnvironment,
    /// Go back to the first-run page and build the environment again.
    RunSetup,
    /// Open the local-execution page, which shows what is wrong with WSL or
    /// the distribution and sets it up again.
    LocalExecutionSetup,
}

#[derive(Serialize, Clone, Debug, PartialEq, Eq)]
pub struct ShellError {
    pub kind: FailureKind,
    pub headline: String,
    pub detail: String,
    pub action: Option<FailureAction>,
    /// The raw error, for the details box and bug reports.
    pub message: String,
}

/// What the supervisor says when a backend that was already running exits.
pub const STOPPED_AFTER_START: &str = "The backend stopped after it had started";

/// What the supervisor says when local execution is on but WSL or the
/// distribution is not in a state to start the backend; the readiness message
/// follows after a colon.
pub const LOCAL_EXECUTION_NOT_READY: &str = "Local execution is not ready";

/// What it says instead when WSL did not answer, which passes by itself most of
/// the time.
pub const WSL_NOT_ANSWERING: &str = "WSL did not answer";

/// The text of a start or a repair that `state` stopped, in the form
/// [`classify_failure`] recognises.
pub fn local_execution_failure(state: &WslReadiness) -> String {
    let what = match state {
        WslReadiness::NotAnswering => WSL_NOT_ANSWERING,
        _ => LOCAL_EXECUTION_NOT_READY,
    };
    format!("{what}: {}", state.message())
}

/// How the supervisor calls a backend in the distribution that did not answer
/// in time. There Windows can also be the reason: it hands the address through.
pub const BACKEND_INSIDE_WSL: &str = "Backend inside WSL";

/// What the supervisor says when the packages could not be brought up to date
/// after an app update; the installer's error follows after a colon.
pub const COMPONENTS_NOT_UPDATED: &str = "BioNodulo's components could not be updated";

/// Classify a startup failure from its error text and the backend's last lines.
///
/// wsl.exe writes UTF-16, which reaches the log as text with NUL bytes between
/// the characters; they are dropped before matching.
pub fn classify_failure(error_text: &str, log_tail: &[String]) -> ShellError {
    let error = error_text.replace('\0', "");
    let tail = log_tail.join("\n").replace('\0', "");
    let all = format!("{error}\n{tail}");
    let lower = all.to_lowercase();
    let first_line = error.lines().find(|l| !l.trim().is_empty()).unwrap_or("").trim();

    let make = |kind, headline: &str, detail: String, action| ShellError {
        kind,
        headline: headline.to_string(),
        detail,
        action,
        message: error.trim().to_string(),
    };

    // The shell wrote this itself when a backend that had been running exited,
    // so it names the failure for certain; the log shows the backend's last
    // words.
    if error.contains(STOPPED_AFTER_START) {
        return make(
            FailureKind::Exited,
            "BioNodulo's backend stopped",
            format!("{first_line}\nRetry starts it again. The log shows the backend's last lines."),
            None,
        );
    }
    // Before the failed repair: a repair that met a silent WSL quotes this, and
    // its environment is not broken.
    if let Some(reason) = said_after(&error, WSL_NOT_ANSWERING) {
        return make(
            FailureKind::WslNotAnswering,
            WSL_NOT_ANSWERING,
            reason.to_string(),
            Some(FailureAction::LocalExecutionSetup),
        );
    }
    if let Some(reason) = said_after(&error, LOCAL_EXECUTION_NOT_READY) {
        return make(
            FailureKind::WslUnavailable,
            "Local execution is not ready on this PC",
            format!("{reason}\nLocal execution setup shows its state and what can be done from there."),
            Some(FailureAction::LocalExecutionSetup),
        );
    }
    if error.contains(COMPONENTS_NOT_UPDATED) {
        return make(
            FailureKind::SetupFailed,
            COMPONENTS_NOT_UPDATED,
            "BioNodulo was updated, and the packages it runs on have to be brought up to date \
             before it starts. That needs the internet. Repairing the environment tries again; \
             the details below say what stopped it."
                .into(),
            Some(FailureAction::RepairEnvironment),
        );
    }
    if lower.contains("could not be rebuilt") || lower.contains("could not be repaired") {
        // Under WSL the environment that was being repaired is the one inside
        // the distribution, and the error says so.
        let headline = if lower.contains("the linux environment could not be") {
            "The Linux environment could not be rebuilt"
        } else {
            "The Python environment could not be rebuilt"
        };
        return make(
            FailureKind::SetupFailed,
            headline,
            "Something stopped the reinstall (the details below say what). Running setup \
             again starts from a clean environment."
                .into(),
            Some(FailureAction::RunSetup),
        );
    }
    if all.contains("No Python at") || lower.contains("interpreter not found") {
        return make(
            FailureKind::PythonMissing,
            "BioNodulo's Python environment is missing",
            "The environment BioNodulo runs in is gone or belongs to an older installation. \
             Running setup again builds it; it takes a few minutes."
                .into(),
            Some(FailureAction::RunSetup),
        );
    }
    if all.lines().any(is_wsl_complaint) {
        let said = matching_line(&all, is_wsl_complaint);
        return make(
            FailureKind::WslUnavailable,
            "The Linux environment for local workflows did not start",
            format!(
                "wsl.exe reported: {said}\nIf Windows has just enabled WSL, restart Windows, \
                 then retry."
            ),
            None,
        );
    }
    // The shell wrote this text itself, so it names the failure for certain;
    // the lines quoted after it are only the backend's last words.
    if error.contains("did not become ready within") {
        let detail = if error.contains(BACKEND_INSIDE_WSL) { WSL_TIMEOUT_DETAIL } else { TIMEOUT_DETAIL };
        return make(FailureKind::Timeout, "The backend did not answer in time", detail.into(), None);
    }
    // A backend whose own package is missing dies on the import, so the
    // error is the last thing it printed. A "No module named" line earlier in
    // the output is something that started anyway (a custom node whose module
    // needs a package the app does not ship is logged and skipped), and the
    // repair could not install that package.
    let final_line = last_non_empty_line(if tail.trim().is_empty() { &error } else { &tail });
    if ends_on_missing_module(final_line) {
        let said = final_line.trim().to_string();
        return make(
            FailureKind::MissingModule,
            "A Python package BioNodulo needs is missing",
            format!(
                "The backend stopped with: {said}\nRepairing the environment reinstalls \
                 BioNodulo's packages; it takes a few minutes."
            ),
            Some(FailureAction::RepairEnvironment),
        );
    }
    // Linux and macOS say "address already in use"; Windows says "only one usage
    // of each socket address" (WSAEADDRINUSE, errno 10048).
    if lower.contains("address already in use")
        || lower.contains("only one usage of each socket address")
        || lower.contains("errno 10048")
    {
        return make(
            FailureKind::PortInUse,
            "The port BioNodulo picked was taken",
            "Another program started listening on the same port while the backend was \
             starting. Retry starts it again, and asks first if BioNodulo's usual port is \
             still taken."
                .into(),
            None,
        );
    }
    make(
        FailureKind::Exited,
        "BioNodulo's backend stopped while starting",
        if first_line.is_empty() {
            "The backend gave no reason. The log shows its last lines.".into()
        } else {
            format!("{first_line}\nThe log shows the backend's last lines.")
        },
        None,
    )
}

const TIMEOUT_DETAIL: &str = "It was still starting when the time ran out. A first launch, a slow \
    disk or an antivirus scan can cause this: retry. If it keeps happening, copy the diagnostics \
    into a bug report.";

const WSL_TIMEOUT_DETAIL: &str = "Either it was still starting when the time ran out, or Windows did \
    not pass the connection on to the Linux environment, which happens after sleep and with some VPN \
    programs. Retry first. If that does not help, restart WSL: run \"wsl --shutdown\" in a terminal \
    (it also stops any other Linux environment on this PC) and retry, or restart Windows. If it keeps \
    happening, copy the diagnostics into a bug report.";

/// The text after `prefix` and its colon in the first line of `error` that
/// holds it.
fn said_after<'a>(error: &'a str, prefix: &str) -> Option<&'a str> {
    let line = error.lines().find(|line| line.contains(prefix))?;
    let rest = &line[line.find(prefix)? + prefix.len()..];
    Some(rest.trim_start_matches(':').trim())
}

/// Whether wsl.exe itself wrote `line`: one of its error codes
/// (`Wsl/Service/CreateInstance/E_FAIL`, `WSL_E_DEFAULT_DISTRO_NOT_FOUND`) or
/// one of its sentences. A path with a `wsl/` folder in it, as in a Python
/// traceback, is not that.
fn is_wsl_complaint(line: &str) -> bool {
    const SENTENCES: [&str; 3] = [
        "there is no distribution with the supplied name",
        "windows subsystem for linux has no installed distributions",
        "windows subsystem for linux has not been enabled",
    ];
    let lower = line.to_lowercase();
    line.contains("WSL_E_")
        || SENTENCES.iter().any(|sentence| lower.contains(sentence))
        || line.split_whitespace().any(is_wsl_error_code)
}

/// `Wsl/` followed by the parts of an error code, which hold letters, digits
/// and underscores only: no file name has that shape.
pub(crate) fn is_wsl_error_code(word: &str) -> bool {
    let word = word.trim_matches(|c: char| !c.is_ascii_alphanumeric() && c != '_' && c != '/');
    word.strip_prefix("Wsl/").is_some_and(|code| {
        !code.is_empty()
            && code
                .split('/')
                .all(|part| !part.is_empty() && part.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_'))
    })
}

fn last_non_empty_line(text: &str) -> &str {
    text.lines().rev().find(|l| !l.trim().is_empty()).unwrap_or("")
}

/// Whether `line` is the closing line of a traceback for a module that could
/// not be imported, rather than a log message that quotes one.
fn ends_on_missing_module(line: &str) -> bool {
    let line = line.trim();
    line.starts_with("ModuleNotFoundError:")
        || (line.starts_with("ImportError:") && line.contains("No module named"))
}

/// The last line of `text` that `wanted` accepts, trimmed.
fn matching_line(text: &str, wanted: impl Fn(&str) -> bool) -> String {
    text.lines().rev().find(|l| wanted(l)).unwrap_or("").trim().to_string()
}

/// Replace the user's home directory with `~`, so diagnostics can be pasted
/// publicly: in both separator styles, in the `/mnt/<drive>/...` form WSL
/// uses, escaped inside JSON strings, and percent-encoded in URLs.
pub fn redact_home(text: &str, home: &str) -> String {
    let home = home.trim_end_matches(['\\', '/']);
    if home.len() < 3 {
        return text.to_string();
    }
    let mut paths = vec![home.to_string(), home.replace('\\', "/"), home.replace('/', "\\")];
    // C:\Users\name -> /mnt/c/Users/name
    let bytes = home.as_bytes();
    if bytes.len() > 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        let drive = (bytes[0] as char).to_ascii_lowercase();
        paths.push(format!("/mnt/{drive}{}", home[2..].replace('\\', "/")));
    }
    let mut forms = paths.clone();
    for path in &paths {
        // serde_json writes C:\Users\name as C:\\Users\\name.
        forms.push(path.replace('\\', "\\\\"));
        // A whole URL component, a path with its slashes kept, and one with
        // its drive colon kept as well.
        for keep in ["", "/", "/:"] {
            forms.push(percent_encode(path, keep));
        }
    }
    // Longest first, so a form never replaces part of a longer one.
    forms.sort_by(|a, b| b.len().cmp(&a.len()).then_with(|| a.cmp(b)));
    forms.dedup();
    let mut out = text.to_string();
    for form in forms {
        out = replace_ignoring_ascii_case(&out, &form, "~");
    }
    out
}

/// `text` percent-encoded byte by byte, leaving unreserved characters and
/// those in `keep` as they are.
fn percent_encode(text: &str, keep: &str) -> String {
    text.bytes()
        .map(|b| {
            if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) || keep.as_bytes().contains(&b) {
                (b as char).to_string()
            } else {
                format!("%{b:02X}")
            }
        })
        .collect()
}

/// Windows paths compare case-insensitively, and the same home directory shows
/// up as `C:\Users\...` and `c:\users\...` in different tools' output.
fn replace_ignoring_ascii_case(text: &str, needle: &str, with: &str) -> String {
    if needle.is_empty() {
        return text.to_string();
    }
    let lower_text = text.to_ascii_lowercase();
    let lower_needle = needle.to_ascii_lowercase();
    let mut out = String::with_capacity(text.len());
    let mut last = 0;
    for (start, _) in lower_text.match_indices(&lower_needle) {
        let end = start + needle.len();
        // The home of "alice" must not match the start of "alicette".
        let continues_name = lower_text[end..]
            .chars()
            .next()
            .is_some_and(|c| c.is_alphanumeric() || c == '_' || c == '-' || c == '.');
        if start < last || continues_name {
            continue;
        }
        out.push_str(&text[last..start]);
        out.push_str(with);
        last = end;
    }
    out.push_str(&text[last..]);
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tail(lines: &[&str]) -> Vec<String> {
        lines.iter().map(|l| l.to_string()).collect()
    }

    #[test]
    fn a_missing_module_offers_repair() {
        let e = classify_failure(
            "Backend exited (exit code: 1) before becoming ready.",
            &tail(&[
                "Traceback (most recent call last):",
                "  File \"main.py\", line 3, in <module>",
                "ModuleNotFoundError: No module named 'uvicorn'",
            ]),
        );
        assert_eq!(e.kind, FailureKind::MissingModule);
        assert_eq!(e.action, Some(FailureAction::RepairEnvironment));
        assert!(e.detail.contains("No module named 'uvicorn'"), "{}", e.detail);
        assert!(e.message.starts_with("Backend exited"));
    }

    #[test]
    fn a_taken_port_is_recognised_on_every_platform() {
        for line in [
            "OSError: [Errno 98] Address already in use",
            "ERROR: [Errno 10048] error while attempting to bind on address ('127.0.0.1', 8188): \
             only one usage of each socket address (protocol/network address/port) is normally permitted",
        ] {
            let e = classify_failure("Backend exited (exit code: 1) before becoming ready.", &tail(&[line]));
            assert_eq!(e.kind, FailureKind::PortInUse, "{line}");
            assert_eq!(e.action, None);
        }
    }

    #[test]
    fn a_missing_interpreter_sends_the_user_back_to_setup() {
        for (error, log) in [
            ("Python interpreter not found at \"C:\\x\\Scripts\\python.exe\". Run first-run setup.", vec![]),
            (
                "Backend exited (exit code: 103) before becoming ready.",
                vec!["No Python at '\"C:\\Program Files\\BioNodulo\\python-embedded\\python.exe'"],
            ),
        ] {
            let e = classify_failure(error, &tail(&log));
            assert_eq!(e.kind, FailureKind::PythonMissing, "{error}");
            assert_eq!(e.action, Some(FailureAction::RunSetup));
        }
    }

    #[test]
    fn a_failed_rebuild_or_repair_sends_the_user_back_to_setup() {
        for error in [
            "The Python environment could not be rebuilt: uv exited 2",
            "The Python environment could not be repaired: uv exited 2",
        ] {
            let e = classify_failure(error, &[]);
            assert_eq!(e.kind, FailureKind::SetupFailed, "{error}");
            assert_eq!(e.action, Some(FailureAction::RunSetup));
            assert_eq!(e.headline, "The Python environment could not be rebuilt");
        }
        let e = classify_failure("The Linux environment could not be repaired: pip exited 1", &[]);
        assert_eq!(e.kind, FailureKind::SetupFailed);
        assert_eq!(e.action, Some(FailureAction::RunSetup));
        assert_eq!(e.headline, "The Linux environment could not be rebuilt");
    }

    #[test]
    fn wsl_errors_are_recognised_even_as_utf16() {
        // What wsl.exe's UTF-16 output looks like after a UTF-8 line reader.
        let utf16: String =
            "Error code: Wsl/Service/CreateInstance/E_FAIL".chars().flat_map(|c| [c, '\0']).collect();
        let e = classify_failure("Backend exited (exit code: 1) before becoming ready.", &[utf16]);
        assert_eq!(e.kind, FailureKind::WslUnavailable);
        assert!(e.detail.contains("Wsl/Service/CreateInstance/E_FAIL"), "{}", e.detail);
        assert!(!e.detail.contains('\0'));

        let e = classify_failure(
            "Backend exited (exit code: 1) before becoming ready.",
            &tail(&["There is no distribution with the supplied name."]),
        );
        assert_eq!(e.kind, FailureKind::WslUnavailable);
    }

    #[test]
    fn a_path_with_a_wsl_folder_is_not_a_wsl_failure() {
        // A traceback from a backend whose files, or whose user, have "wsl/"
        // in a path used to be reported as "WSL unavailable", ahead of the
        // missing module that was the real cause.
        let e = classify_failure(
            "Backend exited (exit code: 1) before becoming ready.",
            &tail(&[
                "Traceback (most recent call last):",
                "  File \"/mnt/c/Users/x/tools/wsl/bionodulo-backend/main.py\", line 3, in <module>",
                "  File \"C:/dev/Wsl/runner.py\", line 9, in start",
                "ModuleNotFoundError: No module named 'uvicorn'",
            ]),
        );
        assert_eq!(e.kind, FailureKind::MissingModule);
        assert_eq!(e.action, Some(FailureAction::RepairEnvironment));

        for line in [
            "Error code: Wsl/Service/CreateInstance/E_FAIL",
            "Código de error: Wsl/Service/0x8007019e.",
            "Error: 0x80370102 Wsl/WSL_E_DEFAULT_DISTRO_NOT_FOUND",
            "WSL_E_DISTRO_NOT_FOUND",
        ] {
            assert!(is_wsl_complaint(line), "{line}");
        }
        for line in
            ["  File \"/home/u/wsl/tool.py\", line 1", "reading Wsl/notes.txt", "cd /opt/wsl/ && ls", "Wsl/"]
        {
            assert!(!is_wsl_complaint(line), "{line}");
        }
    }

    #[test]
    fn local_execution_that_is_not_ready_leads_to_its_setup_page() {
        let message = WslReadiness::EngineMissing.message();
        let e = classify_failure(&local_execution_failure(&WslReadiness::EngineMissing), &[]);
        assert_eq!(e.kind, FailureKind::WslUnavailable);
        assert_eq!(e.action, Some(FailureAction::LocalExecutionSetup));
        assert!(e.detail.starts_with(&message), "{}", e.detail);
        assert!(e.detail.ends_with("what can be done from there."), "{}", e.detail);
        assert_eq!(serde_json::to_value(&e).unwrap()["action"], "local_execution_setup");
        // Every state that stops a start under WSL gets the same way out.
        for state in [
            WslReadiness::NotInstalled,
            WslReadiness::RebootRequired,
            WslReadiness::DistroMissing,
            WslReadiness::Version1Only,
        ] {
            let e = classify_failure(&local_execution_failure(&state), &[]);
            assert_eq!(e.action, Some(FailureAction::LocalExecutionSetup), "{state:?}");
            assert_eq!(e.kind, FailureKind::WslUnavailable, "{state:?}");
            assert_eq!(e.headline, "Local execution is not ready on this PC", "{state:?}");
        }
    }

    #[test]
    fn a_wsl_that_did_not_answer_is_a_failure_of_its_own() {
        let message = WslReadiness::NotAnswering.message();
        let e = classify_failure(&local_execution_failure(&WslReadiness::NotAnswering), &[]);
        assert_eq!(e.kind, FailureKind::WslNotAnswering);
        assert_eq!(e.headline, "WSL did not answer");
        assert_eq!(e.detail, message);
        assert_eq!(e.action, Some(FailureAction::LocalExecutionSetup));
        assert_eq!(serde_json::to_value(&e).unwrap()["kind"], "wsl_not_answering");
    }

    #[test]
    fn a_failed_update_of_the_components_offers_repair_whatever_the_installer_printed() {
        let e = classify_failure(
            &format!(
                "{COMPONENTS_NOT_UPDATED}: uv pip install exited with code 1:\n\
                 error: Failed to fetch: https://pypi.org/simple/fastapi/\n\
                 ModuleNotFoundError: No module named 'hatchling'"
            ),
            &tail(&["Error code: Wsl/Service/CreateInstance/E_FAIL"]),
        );
        assert_eq!(e.kind, FailureKind::SetupFailed);
        assert_eq!(e.action, Some(FailureAction::RepairEnvironment));
        assert_eq!(e.headline, COMPONENTS_NOT_UPDATED);
        assert!(e.message.contains("Failed to fetch"), "{}", e.message);
    }

    #[test]
    fn a_timeout_says_so() {
        let e = classify_failure(
            "Backend did not become ready within 60s.\n\nINFO: importing nodes",
            &tail(&["INFO: importing nodes"]),
        );
        assert_eq!(e.kind, FailureKind::Timeout);
        assert_eq!(e.action, None);
        assert!(!e.detail.contains("WSL"), "{}", e.detail);
    }

    #[test]
    fn a_timeout_under_wsl_names_what_brings_the_connection_back() {
        let e = classify_failure(
            "Backend inside WSL did not become ready within 180s.\n\nINFO: Application startup complete.",
            &tail(&["INFO: Uvicorn running on http://127.0.0.1:8300 (Press CTRL+C to quit)"]),
        );
        assert_eq!(e.kind, FailureKind::Timeout);
        assert!(e.detail.contains("\"wsl --shutdown\""), "{}", e.detail);
        assert!(e.detail.contains("restart Windows"), "{}", e.detail);
    }

    #[test]
    fn a_custom_node_that_could_not_load_does_not_make_a_failure_a_missing_package() {
        let skipped = "Failed to load custom node x.py: No module named 'pysam'";
        let e = classify_failure(
            &format!("Backend did not become ready within 60s.\n\n{skipped}"),
            &tail(&[&format!("WARNING {skipped}")]),
        );
        assert_eq!(e.kind, FailureKind::Timeout);
        assert_eq!(e.action, None);

        let e = classify_failure(
            "Backend exited (exit code: 1) before becoming ready.",
            &tail(&[skipped, "OSError: [Errno 98] Address already in use"]),
        );
        assert_eq!(e.kind, FailureKind::PortInUse);

        let e = classify_failure(
            "Backend exited (exit code: 1) before becoming ready.",
            &tail(&[skipped, "Traceback (most recent call last):", "RuntimeError: boom"]),
        );
        assert_eq!(e.kind, FailureKind::Exited);
        assert_eq!(e.action, None);

        // Even as the last line, a log message that quotes the error is not
        // the backend dying on its own import.
        let e = classify_failure("Backend exited (exit code: 1) before becoming ready.", &tail(&[skipped]));
        assert_eq!(e.kind, FailureKind::Exited);
    }

    #[test]
    fn a_missing_module_that_ends_the_output_still_offers_repair() {
        let e = classify_failure(
            "Backend exited (exit code: 1) before becoming ready.",
            &tail(&[
                "Failed to load custom node x.py: No module named 'pysam'",
                "Traceback (most recent call last):",
                "  File \"server.py\", line 18, in <module>",
                "ModuleNotFoundError: No module named 'fastapi'",
                "",
            ]),
        );
        assert_eq!(e.kind, FailureKind::MissingModule);
        assert!(e.detail.contains("No module named 'fastapi'"), "{}", e.detail);

        // With no output at all, the error text is all there is.
        let e = classify_failure("ModuleNotFoundError: No module named 'uvicorn'", &[]);
        assert_eq!(e.kind, FailureKind::MissingModule);
    }

    #[test]
    fn a_backend_that_stops_after_starting_is_an_exit_whatever_it_printed() {
        let e = classify_failure(
            &format!("{STOPPED_AFTER_START} (exit code: 1)."),
            &tail(&[
                "OSError: [Errno 98] Address already in use",
                "ModuleNotFoundError: No module named 'x'",
            ]),
        );
        assert_eq!(e.kind, FailureKind::Exited);
        assert_eq!(e.headline, "BioNodulo's backend stopped");
        assert!(e.detail.contains("(exit code: 1)"), "{}", e.detail);
        assert_eq!(e.action, None);
    }

    #[test]
    fn anything_else_is_an_exit_that_quotes_the_error() {
        let e = classify_failure("Failed to spawn backend: access denied", &[]);
        assert_eq!(e.kind, FailureKind::Exited);
        assert!(e.detail.contains("Failed to spawn backend: access denied"));
        assert_eq!(e.action, None);
    }

    #[test]
    fn serialises_with_snake_case_names() {
        let e = classify_failure("x", &tail(&["ModuleNotFoundError: No module named 'a'"]));
        let json = serde_json::to_value(&e).unwrap();
        assert_eq!(json["kind"], "missing_module");
        assert_eq!(json["action"], "repair_environment");
    }

    #[test]
    fn redacts_the_home_directory_in_every_form() {
        let home = "C:\\Users\\Alice";
        let text = "venv: C:\\Users\\Alice\\AppData\\Roaming\\x\n\
                    uv: c:/users/alice/AppData/Local\n\
                    wsl: /mnt/c/Users/Alice/project\n\
                    other: C:\\Users\\Alicette\\x";
        let out = redact_home(text, home);
        assert!(out.contains("venv: ~\\AppData\\Roaming\\x"), "{out}");
        assert!(out.contains("uv: ~/AppData/Local"), "{out}");
        assert!(out.contains("wsl: ~/project"), "{out}");
        assert!(out.contains("other: C:\\Users\\Alicette\\x"), "{out}");
    }

    #[test]
    fn redaction_leaves_text_alone_without_a_usable_home() {
        assert_eq!(redact_home("C:\\x", ""), "C:\\x");
        assert_eq!(redact_home("/home/bob/x", "/home/bob"), "~/x");
    }
}
