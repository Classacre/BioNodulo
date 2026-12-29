use std::ffi::OsStr;
use std::path::{Component, Path, PathBuf};

use tauri::Url;

/// H6 — allow navigation only to a bundled page (tauri://) or the loopback
/// backend origin. Everything else is denied, a file of this computer too: a
/// file dropped on a bundled page would otherwise take its place.
pub fn is_allowed_navigation(target: &str, backend_origin: Option<&str>) -> bool {
    // Bundled pages on macOS and Linux: the custom `tauri://` scheme.
    if target.starts_with("tauri://") {
        return true;
    }
    match Url::parse(target) {
        Ok(u) => {
            // Windows/Android serve the bundled app from http(s)://tauri.localhost.
            if matches!(u.scheme(), "http" | "https") && u.host_str() == Some("tauri.localhost") {
                return true;
            }
            match backend_origin {
                Some(origin) => origin_of(&u).as_deref() == Some(origin),
                None => false,
            }
        }
        Err(_) => false,
    }
}

pub(crate) fn origin_of(u: &Url) -> Option<String> {
    let scheme = u.scheme();
    let host = u.host_str()?;
    match u.port() {
        Some(p) => Some(format!("{scheme}://{host}:{p}")),
        None => Some(format!("{scheme}://{host}")),
    }
}

/// Whether the page at `page` is the editor: served by the backend, not one
/// of the bundled pages.
pub fn shows_editor(page: Option<&Url>, backend_origin: Option<&str>) -> bool {
    match (page.and_then(origin_of), backend_origin) {
        (Some(origin), Some(backend)) => origin == backend,
        _ => false,
    }
}

/// The address a page asked to show in a window of its own, if the backend
/// serves it. A relative address is one of the backend's; anything that ends
/// up on another origin, or is no web address at all, is refused.
pub fn backend_page(raw: &str, backend_origin: Option<&str>) -> Option<Url> {
    let origin = backend_origin?;
    let base = Url::parse(origin).ok()?;
    let url = base.join(raw.trim()).ok()?;
    (origin_of(&url).as_deref() == Some(origin)).then_some(url)
}

/// What `open_external` hands to the operating system: web and mail
/// addresses, and this app's own links.
const EXTERNAL_SCHEMES: [&str; 4] = ["https", "http", "mailto", "bionodulo"];

/// `raw` as an address the operating system may open, or `None`. Never a
/// file, a script or another program's scheme.
pub fn external_url(raw: &str) -> Option<Url> {
    let url = Url::parse(raw.trim()).ok()?;
    EXTERNAL_SCHEMES.contains(&url.scheme()).then_some(url)
}

/// Whether a link that asks for a new window goes to the system browser. The
/// shell opens no window for a page's `window.open` or `target="_blank"`.
pub fn opens_in_browser(url: &Url) -> bool {
    matches!(url.scheme(), "http" | "https")
}

// M11 — deep-link validation
const ALLOWED_DEEP_LINK_HOSTS: [&str; 1] = ["open"];
/// Longer than any link the website builds; a longer one is not kept.
const MAX_DEEP_LINK_BYTES: usize = 4096;

/// The link as the editor gets it, if it is one this app answers:
/// `bionodulo://open?...`, as the URL parser wrote it back.
pub fn validated_deep_link(raw: &str) -> Option<String> {
    if raw.len() > MAX_DEEP_LINK_BYTES {
        return None;
    }
    let url = Url::parse(raw).ok()?;
    if url.scheme() != "bionodulo" {
        return None;
    }
    ALLOWED_DEEP_LINK_HOSTS.contains(&url.host_str()?).then(|| url.to_string())
}

/// Where `path` really is, when that is inside `root`. Links are followed
/// before the comparison, so a link inside the folder that points out of it is
/// refused, like `..` steps and a neighbour whose name only starts the same.
///
/// A path on another drive or share is refused before anything is looked up:
/// asking Windows about `\\host\share\x` (also written `\\?\UNC\host\...`, or
/// `\\host@SSL\...` for WebDAV) makes it sign in to that host with the
/// person's account, and a page chooses `path`.
pub fn resolve_inside(path: &Path, root: &Path) -> Result<PathBuf, String> {
    if !path.is_absolute() {
        return Err("Only a full path can be shown.".into());
    }
    if !on_the_same_volume(path, root) {
        return Err("That location is outside the workspace.".into());
    }
    let root =
        std::fs::canonicalize(root).map_err(|e| format!("The workspace folder could not be read: {e}"))?;
    let target = std::fs::canonicalize(path).map_err(|_| "That location does not exist.".to_string())?;
    if target.starts_with(&root) {
        Ok(target)
    } else {
        Err("That location is outside the workspace.".into())
    }
}

/// The drive or share a Windows path starts on (`C:`, `\\server\share`), as it
/// is written. A path has none on other systems.
fn volume_of(path: &Path) -> Option<&OsStr> {
    match path.components().next() {
        Some(Component::Prefix(prefix)) => Some(prefix.as_os_str()),
        _ => None,
    }
}

/// Whether both paths are written with the same drive or share, whatever the
/// case of its letters. Read from the text alone: the disk is not asked.
fn on_the_same_volume(path: &Path, root: &Path) -> bool {
    match (volume_of(path), volume_of(root)) {
        (Some(a), Some(b)) => a.eq_ignore_ascii_case(b),
        (None, None) => true,
        _ => false,
    }
}

/// `path` without the verbatim prefix `std::fs::canonicalize` answers with on
/// Windows (`\\?\C:\...`, `\\?\UNC\server\share\...`): the shell's
/// file-manager functions do not all take it. Unchanged elsewhere.
pub fn without_verbatim_prefix(path: PathBuf) -> PathBuf {
    if !cfg!(windows) {
        return path;
    }
    match path.to_str().and_then(strip_verbatim_prefix) {
        Some(plain) => PathBuf::from(plain),
        None => path,
    }
}

fn strip_verbatim_prefix(path: &str) -> Option<String> {
    if let Some(share) = path.strip_prefix(r"\\?\UNC\") {
        return Some(format!(r"\\{share}"));
    }
    path.strip_prefix(r"\\?\").map(str::to_string)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::command_list::APP_COMMANDS;
    use std::collections::BTreeSet;

    #[test]
    fn nav_allows_bundled_pages_and_loopback_only() {
        assert!(is_allowed_navigation("tauri://localhost/loading.html", None));
        // Windows/Android app host must be allowed regardless of backend origin.
        assert!(is_allowed_navigation("http://tauri.localhost/error.html", None));
        // But a look-alike host must not slip through.
        assert!(!is_allowed_navigation("http://tauri.localhost.evil.com/", None));
        assert!(is_allowed_navigation("http://127.0.0.1:8188/app", Some("http://127.0.0.1:8188")));
        assert!(!is_allowed_navigation("https://evil.example/login", Some("http://127.0.0.1:8188")));
        assert!(!is_allowed_navigation("http://127.0.0.1:9999/", Some("http://127.0.0.1:8188")));
        assert!(!is_allowed_navigation("http://127.0.0.1:8188/", None));
        // A file dropped on the window, or named like a bundled page.
        for file in ["file:///x/first-run.html", "file:///C:/Users/a/x.png", "file://tauri.localhost/x.png"] {
            assert!(!is_allowed_navigation(file, None), "{file}");
            assert!(!is_allowed_navigation(file, Some("http://127.0.0.1:8188")), "{file}");
        }
    }

    #[test]
    fn only_a_page_of_the_backend_is_the_editor() {
        let origin = Some("http://127.0.0.1:8188");
        let page = |s: &str| Url::parse(s).unwrap();
        assert!(shows_editor(Some(&page("http://127.0.0.1:8188/?tab=1")), origin));
        assert!(!shows_editor(Some(&page("http://tauri.localhost/error.html")), origin));
        assert!(!shows_editor(Some(&page("tauri://localhost/first-run.html#local-execution")), origin));
        assert!(!shows_editor(Some(&page("http://127.0.0.1:9999/")), origin));
        assert!(!shows_editor(Some(&page("http://127.0.0.1:8188/")), None));
        assert!(!shows_editor(None, origin));
    }

    #[test]
    fn a_window_of_its_own_shows_backend_pages_only() {
        let origin = Some("http://127.0.0.1:8188");
        for (raw, expected) in [
            ("http://127.0.0.1:8188/api/view?path=a.png", Some("http://127.0.0.1:8188/api/view?path=a.png")),
            ("/api/view?path=a.png", Some("http://127.0.0.1:8188/api/view?path=a.png")),
            ("report.html", Some("http://127.0.0.1:8188/report.html")),
            ("https://evil.example/x", None),
            ("//evil.example/x", None),
            ("http://127.0.0.1:9999/", None),
            ("http://127.0.0.1.evil.example:8188/", None),
            ("http://user@evil.example:8188/", None),
            ("https://127.0.0.1:8188/", None),
            ("javascript:alert(1)", None),
            ("data:text/html,<script>1</script>", None),
            ("file:///C:/Windows/win.ini", None),
            ("tauri://localhost/first-run.html", None),
        ] {
            let got = backend_page(raw, origin).map(|u| u.to_string());
            assert_eq!(got.as_deref(), expected, "{raw}");
        }
        assert_eq!(backend_page("/api/view", None), None, "no backend yet");
    }

    #[test]
    fn the_system_opens_web_mail_and_app_links_only() {
        for raw in [
            "https://docs.bionodulo.com/",
            "http://example.org/a?b=c",
            "  https://bionodulo.com/changelog ",
            "mailto:help@example.org",
            "bionodulo://open?w=1",
            "HTTPS://EXAMPLE.ORG/",
        ] {
            assert!(external_url(raw).is_some(), "{raw}");
        }
        for raw in [
            "file:///C:/Windows/System32/calc.exe",
            r"C:\Windows\System32\calc.exe",
            "javascript:alert(1)",
            "ms-settings:privacy",
            "vscode://file/x",
            "/etc/passwd",
            "not a url",
            "",
        ] {
            assert!(external_url(raw).is_none(), "{raw}");
        }
    }

    #[test]
    fn a_new_window_request_goes_to_the_browser_for_web_addresses_only() {
        let url = |s: &str| Url::parse(s).unwrap();
        assert!(opens_in_browser(&url("https://docs.bionodulo.com/")));
        assert!(opens_in_browser(&url("http://127.0.0.1:8188/api/view?path=report.html")));
        for other in
            ["file:///etc/passwd", "javascript:alert(1)", "mailto:a@b.c", "bionodulo://open", "about:blank"]
        {
            assert!(!opens_in_browser(&url(other)), "{other}");
        }
    }

    #[test]
    fn deep_link_allowlist() {
        assert_eq!(
            validated_deep_link("bionodulo://open?doi=10.1/x").as_deref(),
            Some("bionodulo://open?doi=10.1/x")
        );
        assert_eq!(
            validated_deep_link("bionodulo://open?h=https%3A%2F%2Fa.trycloudflare.com&w=wf-1&i=tok")
                .as_deref(),
            Some("bionodulo://open?h=https%3A%2F%2Fa.trycloudflare.com&w=wf-1&i=tok")
        );
        assert!(validated_deep_link("bionodulo://desktop-auth?code=abc").is_none());
        assert!(validated_deep_link("bionodulo://evil?x=1").is_none());
        assert!(validated_deep_link("bionodulo://open.evil?x=1").is_none());
        assert!(validated_deep_link("bionodulo:open?x=1").is_none());
        assert!(validated_deep_link("https://open/?x=1").is_none());
        assert!(validated_deep_link("not a url").is_none());
    }

    #[test]
    fn an_oversized_deep_link_is_not_kept() {
        let prefix = "bionodulo://open?w=";
        let fits = format!("{prefix}{}", "a".repeat(MAX_DEEP_LINK_BYTES - prefix.len()));
        assert!(validated_deep_link(&fits).is_some());
        assert!(validated_deep_link(&format!("{fits}a")).is_none());
    }

    /// A fresh folder for one test, removed when it goes out of scope.
    struct Scratch(PathBuf);

    impl Scratch {
        fn new(name: &str) -> Self {
            let dir = std::env::temp_dir().join(format!("bionodulo-shell-{name}-{}", std::process::id()));
            let _ = std::fs::remove_dir_all(&dir);
            std::fs::create_dir_all(&dir).unwrap();
            Scratch(dir)
        }
    }

    impl Drop for Scratch {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn only_a_place_inside_the_workspace_is_shown() {
        let scratch = Scratch::new("reveal");
        let workspace = scratch.0.join("workspace");
        let run = workspace.join("runs").join("run-1");
        std::fs::create_dir_all(&run).unwrap();
        std::fs::write(run.join("out.txt"), "x").unwrap();
        let neighbour = scratch.0.join("workspace-other");
        std::fs::create_dir_all(&neighbour).unwrap();
        std::fs::write(scratch.0.join("secret.txt"), "x").unwrap();

        let canonical = |p: &Path| std::fs::canonicalize(p).unwrap();
        assert_eq!(resolve_inside(&run, &workspace).unwrap(), canonical(&run));
        assert_eq!(
            resolve_inside(&run.join("out.txt"), &workspace).unwrap(),
            canonical(&run.join("out.txt"))
        );
        assert_eq!(resolve_inside(&workspace, &workspace).unwrap(), canonical(&workspace));
        // `..` steps are resolved before the comparison.
        assert_eq!(resolve_inside(&run.join("..").join("run-1"), &workspace).unwrap(), canonical(&run));

        for outside in [
            scratch.0.join("secret.txt"),
            scratch.0.clone(),
            neighbour,
            workspace.join("..").join("secret.txt"),
            run.join("..").join("..").join("..").join("secret.txt"),
        ] {
            let refused = resolve_inside(&outside, &workspace).unwrap_err();
            assert!(refused.contains("outside the workspace"), "{}: {refused}", outside.display());
        }
        assert!(resolve_inside(&workspace.join("missing"), &workspace)
            .unwrap_err()
            .contains("does not exist"));
        assert!(resolve_inside(Path::new("runs/run-1"), &workspace).unwrap_err().contains("full path"));
        assert!(resolve_inside(&run, &scratch.0.join("no-workspace"))
            .unwrap_err()
            .contains("workspace folder could not be read"));
    }

    #[cfg(windows)]
    #[test]
    fn a_path_on_another_share_or_drive_is_refused_before_anything_is_looked_up() {
        // This workspace is not on disk: any answer but "outside" would mean
        // the disk, or the network, was asked before the path was refused.
        let workspace = Path::new(r"C:\bionodulo-test-no-such-folder\workspace");
        for elsewhere in [
            r"\\attacker.invalid\share\x",
            r"\\ATTACKER.invalid\C$\bionodulo-test-no-such-folder\workspace\x",
            "//attacker.invalid/share/x",
            r"\\?\UNC\attacker.invalid\share\x",
            r"\\.\UNC\attacker.invalid\share\x",
            r"\\?\GLOBALROOT\Device\Mup\attacker.invalid\share\x",
            r"\\attacker.invalid@SSL\share\x",
            r"\\attacker.invalid@SSL@8443\DavWWWRoot\x",
            r"\\attacker.invalid@8080\share\x",
            r"D:\bionodulo-test-no-such-folder\workspace\x",
        ] {
            let refused = resolve_inside(Path::new(elsewhere), workspace).unwrap_err();
            assert!(refused.contains("outside the workspace"), "{elsewhere}: {refused}");
        }
        // The workspace's own drive in the other case is no other drive: this
        // one gets as far as the workspace folder, which is not there.
        let refused = resolve_inside(Path::new(r"c:\bionodulo-test-no-such-folder\workspace\x"), workspace)
            .unwrap_err();
        assert!(refused.contains("workspace folder could not be read"), "{refused}");
    }

    #[cfg(windows)]
    #[test]
    fn a_drive_or_share_is_the_same_whatever_the_case_of_its_letters() {
        let same = |a: &str, b: &str| on_the_same_volume(Path::new(a), Path::new(b));
        assert!(same(r"c:\Users\a", r"C:\workspace"));
        assert!(same(
            r"\\WSL.LOCALHOST\bionodulo\opt\x",
            r"\\wsl.localhost\BioNodulo\opt\bionodulo\workspace"
        ));
        assert!(!same(r"\\wsl.localhost\Ubuntu\opt\x", r"\\wsl.localhost\BioNodulo\opt\bionodulo\workspace"));
        assert!(!same(r"\\nas\home\x", r"\\nas\backup\workspace"));
        assert!(!same(r"\\C\share\x", r"C:\workspace"));
        assert!(!same(r"C:\workspace\x", r"\\nas\home\workspace"));
        assert!(!same(r"C:\workspace\x", "workspace"));
    }

    #[test]
    fn a_canonical_windows_path_loses_its_verbatim_prefix() {
        assert_eq!(
            strip_verbatim_prefix(r"\\?\C:\Users\a\workspace\runs").as_deref(),
            Some(r"C:\Users\a\workspace\runs")
        );
        assert_eq!(
            strip_verbatim_prefix(r"\\?\UNC\wsl.localhost\BioNodulo\opt\bionodulo\workspace").as_deref(),
            Some(r"\\wsl.localhost\BioNodulo\opt\bionodulo\workspace")
        );
        assert_eq!(strip_verbatim_prefix(r"C:\Users\a"), None);
        assert_eq!(strip_verbatim_prefix("/home/a/workspace"), None);
    }

    #[cfg(unix)]
    #[test]
    fn a_link_out_of_the_workspace_is_not_followed() {
        let scratch = Scratch::new("reveal-link");
        let workspace = scratch.0.join("workspace");
        std::fs::create_dir_all(&workspace).unwrap();
        let outside = scratch.0.join("outside");
        std::fs::create_dir_all(&outside).unwrap();
        std::os::unix::fs::symlink(&outside, workspace.join("way-out")).unwrap();
        let refused = resolve_inside(&workspace.join("way-out"), &workspace).unwrap_err();
        assert!(refused.contains("outside the workspace"), "{refused}");
    }

    // ---- what each kind of page may call ---------------------------------

    struct Capability {
        file: String,
        json: serde_json::Value,
    }

    impl Capability {
        fn permissions(&self) -> Vec<String> {
            self.json["permissions"]
                .as_array()
                .unwrap_or_else(|| panic!("{} has no permission list", self.file))
                .iter()
                .map(|p| p.as_str().unwrap_or_else(|| panic!("{}: {p} is not a name", self.file)).to_string())
                .collect()
        }

        /// The commands this capability grants.
        fn commands(&self) -> BTreeSet<String> {
            self.permissions()
                .iter()
                .filter_map(|p| p.strip_prefix("allow-"))
                .map(|name| name.replace('-', "_"))
                .collect()
        }
    }

    /// Every capability file of the app, read from the source tree.
    fn capabilities() -> Vec<Capability> {
        let dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("capabilities");
        let mut found: Vec<Capability> = std::fs::read_dir(&dir)
            .unwrap()
            .map(|entry| entry.unwrap().path())
            .filter(|path| path.extension().is_some_and(|e| e == "json"))
            .map(|path| Capability {
                file: path.file_name().unwrap().to_string_lossy().into_owned(),
                json: serde_json::from_str(&std::fs::read_to_string(&path).unwrap()).unwrap(),
            })
            .collect();
        found.sort_by(|a, b| a.file.cmp(&b.file));
        found
    }

    fn capability(file: &str) -> Capability {
        capabilities()
            .into_iter()
            .find(|c| c.file == file)
            .unwrap_or_else(|| panic!("capabilities/{file} is missing"))
    }

    fn names(list: &[&str]) -> BTreeSet<String> {
        list.iter().map(|s| s.to_string()).collect()
    }

    /// What the editor may call, and nothing else.
    const EDITOR_COMMANDS: [&str; 9] = [
        "get_desktop_info",
        "check_for_update",
        "request_update_install",
        "get_local_execution_status",
        "take_pending_deep_link",
        "open_external",
        "open_in_window",
        "open_local_execution_setup",
        "reveal_path",
    ];

    #[test]
    fn the_capability_files_are_the_two_that_are_described() {
        let files: Vec<String> = capabilities().into_iter().map(|c| c.file).collect();
        assert_eq!(files, ["default.json", "spa.json"]);
    }

    #[test]
    fn every_granted_permission_names_a_registered_command() {
        let known = names(APP_COMMANDS);
        for capability in capabilities() {
            for permission in capability.permissions() {
                if capability.file == "default.json" && permission == "core:default" {
                    continue;
                }
                let command = permission
                    .strip_prefix("allow-")
                    .unwrap_or_else(|| {
                        panic!("{}: {permission} is not a command permission", capability.file)
                    })
                    .replace('-', "_");
                assert!(known.contains(&command), "{}: {permission} names no command", capability.file);
            }
        }
    }

    #[test]
    fn every_registered_command_is_granted_to_some_page() {
        let granted: BTreeSet<String> = capabilities().iter().flat_map(Capability::commands).collect();
        assert_eq!(granted, names(APP_COMMANDS), "a command nothing may call should not be registered");
        assert_eq!(names(APP_COMMANDS).len(), APP_COMMANDS.len(), "a command is listed twice");
    }

    #[test]
    fn the_editor_gets_its_short_list_and_no_event_or_plugin_permission() {
        let spa = capability("spa.json");
        assert_eq!(spa.commands(), names(&EDITOR_COMMANDS));
        assert_eq!(spa.permissions().len(), EDITOR_COMMANDS.len());
        for permission in spa.permissions() {
            assert!(permission.starts_with("allow-") && !permission.contains(':'), "{permission}");
        }
    }

    #[test]
    fn the_editor_gets_nothing_from_the_setup_wizard() {
        let spa = capability("spa.json").commands();
        for command in [
            "run_setup",
            "complete_setup",
            "set_setting",
            "setup_local_execution",
            "reset_local_execution",
            "update_dependencies",
            "retry_start",
            "repair_environment",
            "install_update",
            "get_diagnostics",
            "get_python_logs",
            "get_startup_state",
            "show_logs",
        ] {
            assert!(!spa.contains(command), "the editor must not call {command}");
        }
    }

    #[test]
    fn the_editor_capability_is_for_loopback_pages_in_the_main_window_only() {
        let spa = capability("spa.json").json;
        assert_eq!(spa["local"], serde_json::json!(false));
        assert_eq!(spa["windows"], serde_json::json!(["main"]));
        assert!(spa.get("webviews").is_none());
        assert_eq!(spa["remote"]["urls"], serde_json::json!(["http://127.0.0.1:*"]));
    }

    #[test]
    fn the_editor_origin_pattern_matches_loopback_on_any_port_and_nothing_else() {
        use tauri::utils::acl::RemoteUrlPattern;
        let spa = capability("spa.json").json;
        let patterns: Vec<RemoteUrlPattern> = spa["remote"]["urls"]
            .as_array()
            .unwrap()
            .iter()
            .map(|p| p.as_str().unwrap().parse().unwrap())
            .collect();
        let granted = |url: &str| {
            let url = Url::parse(url).unwrap();
            patterns.iter().any(|p| p.test(&url))
        };
        for editor in [
            "http://127.0.0.1:8188/",
            "http://127.0.0.1:8300/?tab=2#x",
            "http://127.0.0.1:49152/assets/index.html",
        ] {
            assert!(granted(editor), "{editor}");
        }
        for other in [
            "https://127.0.0.1:8188/",
            "http://127.0.0.1.evil.example:8188/",
            "http://evil.example:8188/",
            "http://user@evil.example:8188/",
            "http://localhost:8188/",
            "http://127.0.0.2:8188/",
            "http://172.24.60.3:8300/",
            "https://cloud.bionodulo.com/",
        ] {
            assert!(!granted(other), "{other}");
        }
    }

    /// Tauri's own access control for this build: its resolver over the
    /// manifest and capabilities `build.rs` wrote, inside the authority that
    /// answers every call a page makes at run time.
    fn access_control() -> tauri::ipc::RuntimeAuthority {
        use std::collections::BTreeMap;
        use tauri::utils::acl::capability::Capability as TauriCapability;
        use tauri::utils::acl::manifest::Manifest;
        use tauri::utils::acl::resolved::Resolved;
        use tauri::utils::acl::{ACL_MANIFESTS_FILE_NAME, CAPABILITIES_FILE_NAME};
        let built = |name: &str| std::fs::read_to_string(Path::new(env!("OUT_DIR")).join(name)).unwrap();
        let manifests: BTreeMap<String, Manifest> =
            serde_json::from_str(&built(ACL_MANIFESTS_FILE_NAME)).unwrap();
        let capabilities: BTreeMap<String, TauriCapability> =
            serde_json::from_str(&built(CAPABILITIES_FILE_NAME)).unwrap();
        let resolved =
            Resolved::resolve(&manifests, capabilities, tauri::utils::platform::Target::current()).unwrap();
        assert!(resolved.has_app_acl, "without the manifest every bundled page could call every command");
        tauri::ipc::RuntimeAuthority::new(manifests, resolved)
    }

    /// Whether a call of `command` from a page at `origin` (`None`: a bundled
    /// page) in the window `window` would be let through.
    fn lets_through(
        access: &tauri::ipc::RuntimeAuthority,
        command: &str,
        window: &str,
        origin: Option<&str>,
    ) -> bool {
        let origin = match origin {
            Some(url) => tauri::ipc::Origin::Remote { url: Url::parse(url).unwrap() },
            None => tauri::ipc::Origin::Local,
        };
        access.resolve_access(command, window, window, &origin).is_some()
    }

    /// Commands of Tauri and its plugins that no page of ours should reach
    /// unless a capability says so.
    const PLUGIN_COMMANDS: [&str; 8] = [
        "plugin:event|listen",
        "plugin:event|emit",
        "plugin:window|close",
        "plugin:opener|open_path",
        "plugin:opener|open_url",
        "plugin:dialog|message",
        "plugin:store|set",
        "plugin:updater|download_and_install",
    ];

    #[test]
    fn tauri_lets_the_editor_call_its_nine_commands_and_nothing_else() {
        let access = access_control();
        let editor = Some("http://127.0.0.1:8188/?tab=1");
        for command in APP_COMMANDS {
            assert_eq!(
                lets_through(&access, command, "main", editor),
                EDITOR_COMMANDS.contains(command),
                "{command} from the editor"
            );
        }
        for command in PLUGIN_COMMANDS {
            assert!(!lets_through(&access, command, "main", editor), "{command} from the editor");
        }
    }

    #[test]
    fn tauri_refuses_every_command_outside_the_main_window_or_the_loopback_origin() {
        let access = access_control();
        let everything = APP_COMMANDS.iter().chain(PLUGIN_COMMANDS.iter());
        for command in everything {
            // A window opened by `open_in_window`, showing a backend page.
            assert!(
                !lets_through(&access, command, "view-1", Some("http://127.0.0.1:8188/api/view")),
                "{command}"
            );
            assert!(!lets_through(&access, command, "view-1", None), "{command}");
            for origin in [
                "https://evil.example/",
                "http://127.0.0.1.evil.example:8188/",
                "http://localhost:8188/",
                "https://127.0.0.1:8188/",
                "http://172.24.60.3:8300/",
            ] {
                assert!(!lets_through(&access, command, "main", Some(origin)), "{command} from {origin}");
            }
        }
    }

    #[test]
    fn tauri_lets_the_bundled_pages_call_their_commands_and_events_only() {
        let access = access_control();
        let granted = capability("default.json").commands();
        for command in APP_COMMANDS {
            assert_eq!(
                lets_through(&access, command, "main", None),
                granted.contains(*command),
                "{command} from a bundled page"
            );
        }
        // The loading page follows the start through events.
        assert!(lets_through(&access, "plugin:event|listen", "main", None));
        for command in PLUGIN_COMMANDS
            .iter()
            .filter(|c| !c.starts_with("plugin:event|") && !c.starts_with("plugin:window|"))
        {
            assert!(!lets_through(&access, command, "main", None), "{command} from a bundled page");
        }
    }

    #[test]
    fn the_bundled_pages_get_no_editor_only_command() {
        let default = capability("default.json");
        assert_eq!(default.json["local"], serde_json::json!(true));
        assert!(default.json.get("remote").is_none());
        assert_eq!(default.json["windows"], serde_json::json!(["main"]));
        let shared: BTreeSet<String> =
            default.commands().intersection(&names(&EDITOR_COMMANDS)).cloned().collect();
        assert_eq!(shared, names(&["get_local_execution_status"]));
    }
}
