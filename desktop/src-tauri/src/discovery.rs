//! `backend.json`: where other programs on this machine (the desktop MCP
//! server) find the running backend.
//!
//! The file exists only while the backend is running. It is written once the
//! backend answers and removed when it stops, crashes or the app quits; a file
//! left behind by a shell that was killed is replaced at the next start, and
//! readers confirm it with `/api/health` before trusting it.

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

pub const FILE_NAME: &str = "backend.json";
pub const SCHEMA: u32 = 1;

#[derive(Serialize, Deserialize, Clone, Debug, PartialEq, Eq)]
pub struct Discovery {
    pub schema: u32,
    /// Always the loopback URL: readers accept only loopback, and under WSL the
    /// shell itself may be talking to the distribution's own address.
    pub url: String,
    pub port: u16,
    pub app_version: String,
    /// Unix time in seconds.
    pub started_at: u64,
}

impl Discovery {
    pub fn new(port: u16, app_version: &str, started_at: u64) -> Discovery {
        Discovery {
            schema: SCHEMA,
            url: format!("http://127.0.0.1:{port}"),
            port,
            app_version: app_version.to_string(),
            started_at,
        }
    }
}

pub fn file_in(dir: &Path) -> PathBuf {
    dir.join(FILE_NAME)
}

/// Write the file atomically: a reader sees the old file, the new one or
/// none, never half of one.
pub fn write(dir: &Path, discovery: &Discovery) -> std::io::Result<PathBuf> {
    std::fs::create_dir_all(dir)?;
    let path = file_in(dir);
    let partial = dir.join(format!("{FILE_NAME}.tmp"));
    let body = serde_json::to_vec_pretty(discovery).map_err(std::io::Error::other)?;
    std::fs::write(&partial, body)?;
    // On Windows a reader that has the file open without delete sharing makes
    // the rename fail for that moment.
    let mut attempt = 0;
    loop {
        match std::fs::rename(&partial, &path) {
            Ok(()) => return Ok(path),
            Err(_) if attempt < 4 => {
                attempt += 1;
                std::thread::sleep(std::time::Duration::from_millis(50));
            }
            Err(error) => {
                let _ = std::fs::remove_file(&partial);
                return Err(error);
            }
        }
    }
}

/// Remove the file. A missing file is not an error.
pub fn remove(path: &Path) {
    match std::fs::remove_file(path) {
        Ok(()) => {}
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(error) => log::warn!("[discovery] could not remove {}: {error}", path.display()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("bn-discovery-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        dir
    }

    #[test]
    fn the_payload_names_the_loopback_url_and_its_schema() {
        let discovery = Discovery::new(8300, "0.1.1", 1_700_000_000);
        let json = serde_json::to_value(&discovery).unwrap();
        assert_eq!(
            json,
            serde_json::json!({
                "schema": 1,
                "url": "http://127.0.0.1:8300",
                "port": 8300,
                "app_version": "0.1.1",
                "started_at": 1_700_000_000u64,
            })
        );
    }

    #[test]
    fn writing_replaces_an_older_file_and_leaves_no_temporary_file() {
        let dir = tmp("replace");
        write(&dir, &Discovery::new(8188, "a", 1)).unwrap();
        let path = write(&dir, &Discovery::new(8190, "b", 2)).unwrap();

        assert_eq!(path, file_in(&dir));
        let read: Discovery = serde_json::from_slice(&std::fs::read(&path).unwrap()).unwrap();
        assert_eq!(read, Discovery::new(8190, "b", 2));
        let names: Vec<_> = std::fs::read_dir(&dir)
            .unwrap()
            .map(|e| e.unwrap().file_name().to_string_lossy().into_owned())
            .collect();
        assert_eq!(names, [FILE_NAME]);
    }

    #[test]
    fn removing_deletes_the_file_and_tolerates_a_missing_one() {
        let dir = tmp("remove");
        let path = write(&dir, &Discovery::new(8188, "a", 1)).unwrap();
        remove(&path);
        assert!(!path.exists());
        remove(&path);
    }
}
