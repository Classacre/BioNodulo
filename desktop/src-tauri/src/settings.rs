use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{json, Value};
use tauri::{AppHandle, Manager, Wry};
use tauri_plugin_store::{Store, StoreExt};

use crate::port;
use crate::security::is_renderer_writable_setting;

pub const STORE_FILE: &str = "bionodulo-settings.json";

fn defaults() -> Value {
    json!({
        "firstRun": true,
        "localExecution": false
    })
}

/// The settings store, or `None` when the plugin cannot open one.
///
/// Without a store every read falls back to the defaults and writes are
/// dropped with a warning: a broken settings file must never stop the app.
fn store(app: &AppHandle) -> Option<Arc<Store<Wry>>> {
    match app.store(STORE_FILE) {
        Ok(store) => Some(store),
        Err(error) => {
            log::error!("[settings] cannot open {STORE_FILE}: {error}");
            None
        }
    }
}

/// Move an unreadable settings file aside before the store first loads it.
///
/// The store plugin ignores a file it cannot parse, starts empty and overwrites
/// the file on the next save, so the user's settings would vanish without a
/// trace. Keeping the bad copy next to it, and saying so on the startup state,
/// leaves something to recover from. Call once, before the first read.
pub fn recover_corrupt_store(app: &AppHandle) {
    let Ok(dir) = app.path().app_data_dir() else {
        return;
    };
    if let Some(moved) = quarantine_if_corrupt(&dir.join(STORE_FILE), unix_now()) {
        log::warn!("[settings] unreadable settings moved to {}", moved.display());
        let bytes = std::fs::read(&moved).unwrap_or_default();
        // The ports name the origins the editor's local data lives under;
        // starting without them could open the editor on another one.
        for (key, port) in ports_in(&bytes) {
            set_internal(app, key, json!(port));
        }
        app.state::<crate::supervisor::Supervisor>()
            .add_notice(reset_notice(&moved, local_execution_was_on(&bytes)));
    }
}

/// What the user is told after the settings were reset.
pub fn reset_notice(moved: &Path, had_local_execution: bool) -> String {
    let mut notice = format!(
        "Your settings file could not be read, so BioNodulo started with default settings. \
         The unreadable copy was kept as {}.",
        moved.display()
    );
    if had_local_execution {
        notice.push_str(
            " Local execution through WSL was switched on in it, and the defaults switch it \
             off. Setup switches it back on while the BioNodulo Linux environment is still \
             installed; otherwise workflows run on the cloud until local execution is set up \
             again.",
        );
    }
    notice
}

/// Whether an unreadable settings file still says `"localExecution": true`.
/// A file cut short by a crash usually keeps its first keys.
pub fn local_execution_was_on(bytes: &[u8]) -> bool {
    const KEY: &str = "\"localExecution\"";
    let text = String::from_utf8_lossy(bytes);
    text.match_indices(KEY).any(|(at, _)| {
        let rest = text[at + KEY.len()..].trim_start();
        rest.strip_prefix(':')
            .is_some_and(|value| value.trim_start().starts_with("true"))
    })
}

/// The port keys an unreadable settings file still holds with a whole number.
/// A number that runs into the end of the file may have been cut short, so it
/// is not taken.
pub fn ports_in(bytes: &[u8]) -> Vec<(&'static str, u64)> {
    let text = String::from_utf8_lossy(bytes);
    let keys = [port::NATIVE_KEYS, port::WSL_KEYS];
    keys.iter()
        .flat_map(|keys| [keys.home, keys.away])
        .filter_map(|key| {
            let quoted = format!("\"{key}\"");
            text.match_indices(&quoted).find_map(|(at, _)| {
                let value = text[at + quoted.len()..].trim_start().strip_prefix(':')?.trim_start();
                let digits = value.len() - value.trim_start_matches(|c: char| c.is_ascii_digit()).len();
                let after = value[digits..].chars().next()?;
                let whole = digits > 0 && (after == ',' || after == '}' || after.is_whitespace());
                whole.then(|| value[..digits].parse().ok()).flatten().map(|port| (key, port))
            })
        })
        .collect()
}

/// Rename `path` to `<name>.corrupt-<timestamp>` when it exists and is not a
/// JSON object. Returns the new path when the file was moved.
pub fn quarantine_if_corrupt(path: &Path, timestamp: u64) -> Option<PathBuf> {
    let bytes = std::fs::read(path).ok()?;
    if matches!(serde_json::from_slice::<Value>(&bytes), Ok(Value::Object(_))) {
        return None;
    }
    let name = path.file_name()?.to_string_lossy().into_owned();
    let moved = path.with_file_name(format!("{name}.corrupt-{timestamp}"));
    match std::fs::rename(path, &moved) {
        Ok(()) => Some(moved),
        Err(error) => {
            log::error!("[settings] could not move {} aside: {error}", path.display());
            None
        }
    }
}

fn unix_now() -> u64 {
    std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0)
}

pub fn get(app: &AppHandle, key: &str) -> Value {
    store(app)
        .and_then(|store| store.get(key))
        .unwrap_or_else(|| defaults().get(key).cloned().unwrap_or(Value::Null))
}

pub fn set_checked(app: &AppHandle, key: &str, value: Value) -> bool {
    if !is_renderer_writable_setting(key) {
        log::warn!("[settings] refused renderer write for disallowed key {key}");
        return false;
    }
    set_internal(app, key, value);
    true
}

pub fn set_internal(app: &AppHandle, key: &str, value: Value) {
    let Some(store) = store(app) else {
        log::warn!("[settings] {key} not saved: no settings store");
        return;
    };
    store.set(key, value);
    if let Err(error) = store.save() {
        log::warn!("[settings] could not save {STORE_FILE}: {error}");
    }
}

pub fn get_first_run(app: &AppHandle) -> bool {
    match get(app, "firstRun") {
        Value::Bool(b) => b,
        Value::Null => true, // unset → treat as first run
        _ => false,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("bn-settings-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn defaults_hold_only_the_keys_the_shell_reads() {
        let Value::Object(map) = defaults() else { panic!("not an object") };
        let mut keys: Vec<&str> = map.keys().map(String::as_str).collect();
        keys.sort_unstable();
        assert_eq!(keys, ["firstRun", "localExecution"]);
    }

    #[test]
    fn a_corrupt_file_is_moved_aside_with_a_timestamp() {
        let dir = tmp("corrupt");
        let file = dir.join(STORE_FILE);
        std::fs::write(&file, b"{\"firstRun\": fal").unwrap();

        let moved = quarantine_if_corrupt(&file, 1_700_000_000).expect("moved");

        assert_eq!(
            moved.file_name().unwrap().to_string_lossy(),
            format!("{STORE_FILE}.corrupt-1700000000")
        );
        assert!(!file.exists(), "the store must start from defaults");
        assert_eq!(std::fs::read(&moved).unwrap(), b"{\"firstRun\": fal");
    }

    #[test]
    fn valid_json_that_is_not_an_object_is_also_moved_aside() {
        // The store needs a key/value map; anything else loads as empty.
        let dir = tmp("array");
        let file = dir.join(STORE_FILE);
        std::fs::write(&file, b"[1, 2]").unwrap();

        assert!(quarantine_if_corrupt(&file, 1).is_some());
        assert!(!file.exists());
    }

    #[test]
    fn a_reset_that_switched_local_execution_off_says_so() {
        assert!(local_execution_was_on(b"{\"firstRun\": false, \"localExecution\" :\n true, \"x"));
        assert!(local_execution_was_on(b"{\"localExecution\":true"));
        assert!(!local_execution_was_on(b"{\"localExecution\": false, \"fir"));
        assert!(!local_execution_was_on(b"{\"firstRun\": fal"));
        assert!(!local_execution_was_on(&[0xff, 0xfe, 0x00]));

        let moved = Path::new("bionodulo-settings.json.corrupt-1");
        let on = reset_notice(moved, true);
        let off = reset_notice(moved, false);
        assert!(on.starts_with(&off), "{on}");
        assert!(on.contains("Local execution through WSL was switched on"), "{on}");
        assert!(!off.contains("Local execution"), "{off}");
        assert!(off.contains("bionodulo-settings.json.corrupt-1"), "{off}");
    }

    #[test]
    fn a_reset_keeps_the_ports_that_are_still_whole() {
        let cut = b"{\"backendPort\": 8189, \"backendPortAway\" :
8188,\"backendPortWsl\":8300}";
        assert_eq!(
            ports_in(cut),
            [("backendPort", 8189), ("backendPortAway", 8188), ("backendPortWsl", 8300)]
        );
        assert_eq!(ports_in(b"{\"firstRun\": false, \"backendPort\": 81"), [], "cut short");
        assert_eq!(ports_in(b"{\"backendPortAwayWsl\": 8301 "), [("backendPortAwayWsl", 8301)]);
        assert_eq!(ports_in(b"{\"backendPort\": \"8188\"}"), []);
        assert_eq!(ports_in(&[0xff, 0xfe, 0x00]), []);
    }

    #[test]
    fn a_readable_file_and_a_missing_file_are_left_alone() {
        let dir = tmp("ok");
        let file = dir.join(STORE_FILE);
        assert_eq!(quarantine_if_corrupt(&file, 1), None);

        std::fs::write(&file, b"{\"firstRun\": false}").unwrap();
        assert_eq!(quarantine_if_corrupt(&file, 1), None);
        assert!(file.exists());
    }
}
