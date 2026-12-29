//! `backend.log`: every line the backend prints, kept on disk so a failure can
//! still be read after the window that showed it is gone.

use std::fs::{File, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};

pub const FILE_NAME: &str = "backend.log";
/// Rotate once the current file reaches this size.
pub const MAX_BYTES: u64 = 5 * 1024 * 1024;
/// Files kept in total: `backend.log` plus `backend.log.1` .. `backend.log.{KEEP - 1}`.
pub const KEEP: usize = 3;

pub fn file_in(log_dir: &Path) -> PathBuf {
    log_dir.join(FILE_NAME)
}

/// An append-only `backend.log` with size-based rotation.
pub struct BackendLog {
    dir: PathBuf,
    max_bytes: u64,
    file: File,
    written: u64,
}

impl BackendLog {
    pub fn open(dir: &Path) -> std::io::Result<Self> {
        Self::open_with_limit(dir, MAX_BYTES)
    }

    pub fn open_with_limit(dir: &Path, max_bytes: u64) -> std::io::Result<Self> {
        std::fs::create_dir_all(dir)?;
        let path = file_in(dir);
        let file = OpenOptions::new().create(true).append(true).open(&path)?;
        let written = file.metadata()?.len();
        let mut log = BackendLog { dir: dir.to_path_buf(), max_bytes, file, written };
        if log.written >= log.max_bytes {
            log.rotate()?;
        }
        Ok(log)
    }

    /// Append one line. A full file is rotated first, so a single line is never
    /// split across files.
    pub fn append(&mut self, line: &str) -> std::io::Result<()> {
        if self.written > 0 && self.written + line.len() as u64 + 1 > self.max_bytes {
            self.rotate()?;
        }
        self.file.write_all(line.as_bytes())?;
        self.file.write_all(b"\n")?;
        self.written += line.len() as u64 + 1;
        Ok(())
    }

    fn rotate(&mut self) -> std::io::Result<()> {
        let current = file_in(&self.dir);
        let numbered = |n: usize| self.dir.join(format!("{FILE_NAME}.{n}"));
        let _ = std::fs::remove_file(numbered(KEEP - 1));
        for n in (1..KEEP - 1).rev() {
            let from = numbered(n);
            if from.exists() {
                std::fs::rename(&from, numbered(n + 1))?;
            }
        }
        // Windows refuses to rename a file that is open, so the handle is
        // swapped for a placeholder first.
        self.file = placeholder()?;
        let renamed = std::fs::rename(&current, numbered(1));
        self.file = OpenOptions::new().create(true).append(true).open(&current)?;
        self.written = self.file.metadata()?.len();
        renamed
    }
}

#[cfg(windows)]
fn placeholder() -> std::io::Result<File> {
    File::open("NUL")
}

#[cfg(not(windows))]
fn placeholder() -> std::io::Result<File> {
    File::open("/dev/null")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("bn-backend-log-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        dir
    }

    fn read(path: PathBuf) -> String {
        std::fs::read_to_string(path).unwrap_or_default()
    }

    #[test]
    fn writes_backend_log_in_the_given_log_directory() {
        let dir = tmp("plain");
        let mut log = BackendLog::open(&dir).unwrap();
        log.append("INFO: started").unwrap();
        log.append("INFO: ready").unwrap();

        assert_eq!(file_in(&dir), dir.join("backend.log"));
        assert_eq!(read(file_in(&dir)), "INFO: started\nINFO: ready\n");
    }

    #[test]
    fn appends_across_restarts() {
        let dir = tmp("reopen");
        BackendLog::open(&dir).unwrap().append("first run").unwrap();
        BackendLog::open(&dir).unwrap().append("second run").unwrap();

        assert_eq!(read(file_in(&dir)), "first run\nsecond run\n");
    }

    #[test]
    fn rotates_at_the_limit_and_keeps_three_files() {
        let dir = tmp("rotate");
        // Each line is 9 bytes with its newline; 25 bytes hold two lines.
        let mut log = BackendLog::open_with_limit(&dir, 25).unwrap();
        for n in 0..10 {
            log.append(&format!("line-{n:03}")).unwrap();
        }

        assert_eq!(read(file_in(&dir)), "line-008\nline-009\n");
        assert_eq!(read(dir.join("backend.log.1")), "line-006\nline-007\n");
        assert_eq!(read(dir.join("backend.log.2")), "line-004\nline-005\n");
        assert!(!dir.join("backend.log.3").exists());
        let files = std::fs::read_dir(&dir).unwrap().count();
        assert_eq!(files, KEEP);
    }

    #[test]
    fn a_full_file_from_an_earlier_run_is_rotated_on_open() {
        let dir = tmp("full");
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(file_in(&dir), "x".repeat(40)).unwrap();

        let mut log = BackendLog::open_with_limit(&dir, 25).unwrap();
        log.append("fresh").unwrap();

        assert_eq!(read(file_in(&dir)), "fresh\n");
        assert_eq!(read(dir.join("backend.log.1")).len(), 40);
    }

    #[test]
    fn a_line_longer_than_the_limit_is_still_written_whole() {
        let dir = tmp("long");
        let mut log = BackendLog::open_with_limit(&dir, 8).unwrap();
        log.append("a-very-long-line").unwrap();
        log.append("next").unwrap();

        assert_eq!(read(dir.join("backend.log.1")), "a-very-long-line\n");
        assert_eq!(read(file_in(&dir)), "next\n");
    }
}
