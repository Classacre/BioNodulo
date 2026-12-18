//! A large file fetched over HTTP straight to disk and accepted only when its
//! SHA-256 is the pinned one.
//!
//! The file is written to `<name>.partial` and renamed once it has been
//! checked, so a file under its final name was always verified. A download
//! that breaks off keeps what it has and the next attempt asks the server for
//! the rest; a file that ends up with the wrong checksum is deleted.

use std::fs::{File, OpenOptions};
use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use sha2::{Digest, Sha256};

/// How often one download is tried before the failure is reported.
pub const ATTEMPTS: u32 = 3;
/// The wait before the second attempt; it doubles for each one after.
pub const BACKOFF: Duration = Duration::from_secs(2);
/// A connection that delivers nothing for this long counts as broken.
const STALL_TIMEOUT: Duration = Duration::from_secs(60);
const HASH_BUFFER_BYTES: usize = 1024 * 1024;

/// What to fetch and what it must hash to.
#[derive(Clone, Copy, Debug)]
pub struct Source<'a> {
    pub url: &'a str,
    /// Lower-case hex SHA-256 of the whole file.
    pub sha256: &'a str,
    /// What the file is, for error messages ("the Linux environment").
    pub what: &'a str,
}

/// Where a download is kept until it has been verified.
pub fn partial_path(dest: &Path) -> PathBuf {
    let mut name = dest.as_os_str().to_os_string();
    name.push(".partial");
    PathBuf::from(name)
}

fn hex(digest: &[u8]) -> String {
    digest.iter().map(|byte| format!("{byte:02x}")).collect()
}

/// Feed a file to `hasher` in pieces; returns its length.
fn hash_into(path: &Path, hasher: &mut Sha256) -> std::io::Result<u64> {
    let mut file = File::open(path)?;
    let mut buffer = vec![0u8; HASH_BUFFER_BYTES];
    let mut total = 0u64;
    loop {
        let read = file.read(&mut buffer)?;
        if read == 0 {
            return Ok(total);
        }
        hasher.update(&buffer[..read]);
        total += read as u64;
    }
}

/// Lower-case hex SHA-256 of `bytes`.
pub fn sha256_hex(bytes: &[u8]) -> String {
    hex(&Sha256::digest(bytes))
}

/// Hash a file off the async threads: hundreds of megabytes take seconds.
async fn hash_file_in_background(path: PathBuf) -> Result<(Sha256, u64), String> {
    tokio::task::spawn_blocking(move || {
        let mut hasher = Sha256::new();
        let length = hash_into(&path, &mut hasher).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
        Ok((hasher, length))
    })
    .await
    .map_err(|e| e.to_string())?
}

/// Make sure `dest` holds the file `source` names, downloading whatever is
/// missing. `on_progress` gets the bytes on disk and, when the server says it,
/// the size of the whole file.
pub async fn fetch_verified(
    client: &reqwest::Client,
    source: Source<'_>,
    dest: &Path,
    backoff: Duration,
    on_progress: &mut (dyn FnMut(u64, Option<u64>) + Send),
) -> Result<(), String> {
    if dest.exists() {
        // Kept from an earlier attempt, or written by a version that did not
        // check what it downloaded.
        let (hasher, _) = hash_file_in_background(dest.to_path_buf()).await?;
        if hex(&hasher.finalize()) == source.sha256 {
            return Ok(());
        }
        log::warn!("[download] {} does not match its checksum; fetching it again", dest.display());
        std::fs::remove_file(dest).map_err(|e| format!("cannot remove {}: {e}", dest.display()))?;
    }

    let partial = partial_path(dest);
    let mut last_error = String::new();
    for attempt in 1..=ATTEMPTS {
        if attempt > 1 {
            tokio::time::sleep(backoff * 2u32.pow(attempt - 2)).await;
        }
        match attempt_once(client, source, &partial, on_progress).await {
            Ok(()) => {
                return std::fs::rename(&partial, dest)
                    .map_err(|e| format!("cannot move the download to {}: {e}", dest.display()));
            }
            Err(error) => {
                log::warn!("[download] attempt {attempt} of {ATTEMPTS} for {} failed: {error}", source.url);
                last_error = error;
            }
        }
    }
    Err(format!(
        "The download of {} failed after {ATTEMPTS} attempts: {last_error}",
        source.what
    ))
}

/// One request: continue `partial` when the server allows it, start over when
/// it does not, and check the result.
async fn attempt_once(
    client: &reqwest::Client,
    source: Source<'_>,
    partial: &Path,
    on_progress: &mut (dyn FnMut(u64, Option<u64>) + Send),
) -> Result<(), String> {
    let (mut hasher, mut have) = if partial.exists() {
        hash_file_in_background(partial.to_path_buf()).await?
    } else {
        (Sha256::new(), 0)
    };
    // Everything arrived but the rename did not happen.
    if have > 0 && hex(&hasher.clone().finalize()) == source.sha256 {
        return Ok(());
    }

    let mut request = client.get(source.url);
    if have > 0 {
        request = request.header(reqwest::header::RANGE, format!("bytes={have}-"));
    }
    let mut response = tokio::time::timeout(STALL_TIMEOUT, request.send())
        .await
        .map_err(|_| "the server did not answer".to_string())?
        .map_err(|e| e.to_string())?;

    let status = response.status();
    let mut file = if have > 0 && status == reqwest::StatusCode::PARTIAL_CONTENT {
        OpenOptions::new().append(true).open(partial)
    } else if status.is_success() {
        // No kept part, or a server that ignores the range and sends the
        // whole file again.
        hasher = Sha256::new();
        have = 0;
        File::create(partial)
    } else {
        if status == reqwest::StatusCode::RANGE_NOT_SATISFIABLE {
            // The kept part is longer than the file: useless.
            let _ = std::fs::remove_file(partial);
        }
        return Err(format!("the server answered {status}"));
    }
    .map_err(|e| format!("cannot write {}: {e}", partial.display()))?;

    let total = response.content_length().map(|rest| have + rest);
    on_progress(have, total);
    loop {
        let chunk = tokio::time::timeout(STALL_TIMEOUT, response.chunk())
            .await
            .map_err(|_| "the connection stalled".to_string())?
            .map_err(|e| e.to_string())?;
        let Some(chunk) = chunk else { break };
        file.write_all(&chunk)
            .map_err(|e| format!("cannot write {}: {e}", partial.display()))?;
        hasher.update(&chunk);
        have += chunk.len() as u64;
        on_progress(have, total);
    }
    file.flush().map_err(|e| format!("cannot write {}: {e}", partial.display()))?;
    drop(file);

    if let Some(total) = total {
        if have < total {
            return Err(format!("the connection closed after {have} of {total} bytes"));
        }
    }
    let got = hex(&hasher.finalize());
    if got != source.sha256 {
        // Nothing of a file that failed its check is worth continuing from.
        let _ = std::fs::remove_file(partial);
        return Err(format!(
            "checksum mismatch: expected sha256 {}, got {got}",
            source.sha256
        ));
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{BufRead, BufReader};
    use std::net::{TcpListener, TcpStream};
    use std::sync::{Arc, Mutex};

    const BODY: &[u8] = b"a small stand-in for a root filesystem archive, long enough to cut in two";

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("bn-download-{name}"));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    /// What a test server sends for one request.
    struct Reply {
        status: &'static str,
        /// The Content-Length header; larger than `body` cuts the answer short.
        declared: usize,
        body: Vec<u8>,
    }

    impl Reply {
        fn whole(body: &[u8]) -> Reply {
            Reply { status: "200 OK", declared: body.len(), body: body.to_vec() }
        }
    }

    /// A one-thread HTTP server on loopback. `answer` gets each request's
    /// `Range` header; the requests seen so far are returned alongside the URL.
    fn serve(
        answer: impl Fn(usize, Option<&str>) -> Reply + Send + 'static,
    ) -> (String, Arc<Mutex<Vec<Option<String>>>>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}/rootfs.tar.gz", listener.local_addr().unwrap());
        let seen = Arc::new(Mutex::new(Vec::new()));
        let log = seen.clone();
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(stream) = stream else { return };
                let range = read_range(&stream);
                let number = {
                    let mut log = log.lock().unwrap();
                    log.push(range.clone());
                    log.len()
                };
                let reply = answer(number, range.as_deref());
                let mut stream = stream;
                let head = format!(
                    "HTTP/1.1 {}\r\nContent-Length: {}\r\nConnection: close\r\n\r\n",
                    reply.status, reply.declared
                );
                let _ = stream.write_all(head.as_bytes());
                let _ = stream.write_all(&reply.body);
            }
        });
        (url, seen)
    }

    fn read_range(stream: &TcpStream) -> Option<String> {
        let mut range = None;
        for line in BufReader::new(stream).lines() {
            let line = line.unwrap_or_default();
            if line.is_empty() {
                break;
            }
            if let Some(value) = line.strip_prefix("range: ").or_else(|| line.strip_prefix("Range: ")) {
                range = Some(value.to_string());
            }
        }
        range
    }

    fn client() -> reqwest::Client {
        // A proxy configured on the machine must not sit between the test and
        // its own loopback server.
        reqwest::Client::builder().no_proxy().build().unwrap()
    }

    async fn fetch(url: &str, sha256: &str, dest: &Path) -> (Result<(), String>, Vec<(u64, Option<u64>)>) {
        let mut progress = Vec::new();
        let source = Source { url, sha256, what: "the test file" };
        let result = fetch_verified(&client(), source, dest, Duration::from_millis(1), &mut |done, total| {
            progress.push((done, total));
        })
        .await;
        (result, progress)
    }

    #[tokio::test]
    async fn a_download_lands_under_its_name_only_after_its_checksum_matched() {
        let dir = scratch("whole");
        let dest = dir.join("rootfs.tar.gz");
        let (url, seen) = serve(|_, _| Reply::whole(BODY));

        let (result, progress) = fetch(&url, &sha256_hex(BODY), &dest).await;

        assert_eq!(result, Ok(()));
        assert_eq!(std::fs::read(&dest).unwrap(), BODY);
        assert!(!partial_path(&dest).exists());
        assert_eq!(seen.lock().unwrap().len(), 1);
        let size = BODY.len() as u64;
        assert_eq!(progress.first(), Some(&(0, Some(size))));
        assert_eq!(progress.last(), Some(&(size, Some(size))));
    }

    #[tokio::test]
    async fn a_file_with_another_checksum_is_refused_and_nothing_of_it_is_kept() {
        let dir = scratch("mismatch");
        let dest = dir.join("rootfs.tar.gz");
        let (url, seen) = serve(|_, _| Reply::whole(b"not the pinned image"));

        let (result, _) = fetch(&url, &sha256_hex(BODY), &dest).await;

        let error = result.unwrap_err();
        assert!(error.contains("checksum mismatch"), "{error}");
        assert!(error.contains("the test file"), "{error}");
        assert!(!dest.exists(), "an unverified file must never get the final name");
        assert!(!partial_path(&dest).exists());
        assert_eq!(seen.lock().unwrap().len(), ATTEMPTS as usize, "each attempt starts from nothing");
        assert!(seen.lock().unwrap().iter().all(Option::is_none));
    }

    #[tokio::test]
    async fn a_download_that_breaks_off_continues_where_it_stopped() {
        let dir = scratch("resume");
        let dest = dir.join("rootfs.tar.gz");
        let half = BODY.len() / 2;
        let (url, seen) = serve(move |number, range| {
            if number == 1 {
                return Reply { status: "200 OK", declared: BODY.len(), body: BODY[..half].to_vec() };
            }
            assert_eq!(range, Some(format!("bytes={half}-").as_str()));
            let rest = &BODY[half..];
            Reply { status: "206 Partial Content", declared: rest.len(), body: rest.to_vec() }
        });

        let (result, progress) = fetch(&url, &sha256_hex(BODY), &dest).await;

        assert_eq!(result, Ok(()));
        assert_eq!(std::fs::read(&dest).unwrap(), BODY);
        assert_eq!(seen.lock().unwrap().len(), 2);
        let size = BODY.len() as u64;
        assert!(progress.contains(&(half as u64, Some(size))), "the second request starts at the kept part");
        assert_eq!(progress.last(), Some(&(size, Some(size))));
    }

    #[tokio::test]
    async fn a_server_that_ignores_the_range_makes_the_download_start_over() {
        let dir = scratch("no-range");
        let dest = dir.join("rootfs.tar.gz");
        std::fs::write(partial_path(&dest), &BODY[..10]).unwrap();
        let (url, seen) = serve(|_, _| Reply::whole(BODY));

        let (result, _) = fetch(&url, &sha256_hex(BODY), &dest).await;

        assert_eq!(result, Ok(()));
        assert_eq!(std::fs::read(&dest).unwrap(), BODY, "the kept part was not written twice");
        assert_eq!(seen.lock().unwrap().as_slice(), [Some("bytes=10-".to_string())]);
    }

    #[tokio::test]
    async fn a_kept_part_that_is_not_the_start_of_the_file_is_thrown_away() {
        let dir = scratch("bad-partial");
        let dest = dir.join("rootfs.tar.gz");
        std::fs::write(partial_path(&dest), b"garbage!!!").unwrap();
        let (url, seen) = serve(|_, range| match range {
            Some(_) => {
                let rest = &BODY[10..];
                Reply { status: "206 Partial Content", declared: rest.len(), body: rest.to_vec() }
            }
            None => Reply::whole(BODY),
        });

        let (result, _) = fetch(&url, &sha256_hex(BODY), &dest).await;

        assert_eq!(result, Ok(()));
        assert_eq!(std::fs::read(&dest).unwrap(), BODY);
        let seen = seen.lock().unwrap();
        assert_eq!(seen.as_slice(), [Some("bytes=10-".to_string()), None]);
    }

    #[tokio::test]
    async fn a_verified_file_is_not_fetched_again_and_an_unverified_one_is_replaced() {
        let dir = scratch("existing");
        let dest = dir.join("rootfs.tar.gz");
        let (url, seen) = serve(|_, _| Reply::whole(BODY));

        std::fs::write(&dest, BODY).unwrap();
        let (result, progress) = fetch(&url, &sha256_hex(BODY), &dest).await;
        assert_eq!(result, Ok(()));
        assert!(progress.is_empty());
        assert_eq!(seen.lock().unwrap().len(), 0);

        std::fs::write(&dest, b"left by a version that checked nothing").unwrap();
        let (result, _) = fetch(&url, &sha256_hex(BODY), &dest).await;
        assert_eq!(result, Ok(()));
        assert_eq!(std::fs::read(&dest).unwrap(), BODY);
        assert_eq!(seen.lock().unwrap().len(), 1);
    }

    #[tokio::test]
    async fn a_part_that_is_already_whole_is_accepted_without_a_request() {
        let dir = scratch("whole-partial");
        let dest = dir.join("rootfs.tar.gz");
        std::fs::write(partial_path(&dest), BODY).unwrap();
        let (url, seen) = serve(|_, _| Reply { status: "416 Range Not Satisfiable", declared: 0, body: Vec::new() });

        let (result, _) = fetch(&url, &sha256_hex(BODY), &dest).await;

        assert_eq!(result, Ok(()));
        assert_eq!(std::fs::read(&dest).unwrap(), BODY);
        assert_eq!(seen.lock().unwrap().len(), 0);
    }

    #[tokio::test]
    async fn a_server_error_is_reported_after_the_last_attempt() {
        let dir = scratch("error");
        let dest = dir.join("rootfs.tar.gz");
        let (url, seen) = serve(|_, _| Reply { status: "503 Service Unavailable", declared: 0, body: Vec::new() });

        let (result, _) = fetch(&url, &sha256_hex(BODY), &dest).await;

        let error = result.unwrap_err();
        assert!(error.contains("failed after 3 attempts"), "{error}");
        assert!(error.contains("503"), "{error}");
        assert_eq!(seen.lock().unwrap().len(), ATTEMPTS as usize);
        assert!(!dest.exists());
    }

    #[test]
    fn a_file_is_hashed_like_its_bytes() {
        let dir = scratch("hash");
        let path = dir.join("x");
        std::fs::write(&path, b"abc").unwrap();
        // The SHA-256 test vector for "abc".
        let abc = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";
        assert_eq!(sha256_hex(b"abc"), abc);
        let mut hasher = Sha256::new();
        assert_eq!(hash_into(&path, &mut hasher).unwrap(), 3);
        assert_eq!(hex(&hasher.finalize()), abc);
        assert_eq!(partial_path(Path::new("d/rootfs.tar.gz")), Path::new("d/rootfs.tar.gz.partial"));
    }
}
