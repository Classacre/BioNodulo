//! Credentials masked out of a log line before the shell keeps or shows it.
//!
//! backend.log, shell.log and "Copy diagnostics" are what users attach to bug
//! reports, and the backend's own lines can carry the signed-in user's access
//! token: uvicorn logs every event-socket handshake as
//! `"WebSocket /ws?token=<token>" [accepted]`. Every line is masked here before
//! it reaches the in-memory buffer, a log file, a page or the clipboard.
//!
//! Hand-written rather than a regex: the shell has no regex dependency, and the
//! three rules below only need ASCII scanning. A masked value becomes `***`,
//! which none of the rules matches again, so masking twice changes nothing.

use std::borrow::Cow;

pub const MASK: &str = "***";

/// Query parameters whose value authorises a request.
const SECRET_QUERY_NAMES: [&str; 8] = [
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "code",
    "password",
    "sig",
    "signature",
];

/// Words whose value follows them: `password=...`, `"api_key": "..."`,
/// `--token abc`. A keyword may end a longer name (`client_secret`,
/// `DB_PASSWORD`), but must not run on into one (`token_count`, `tokens`).
/// A keyword that begins a longer one comes after it, so the longer one is
/// tried first at the same place.
const SECRET_WORDS: [&str; 14] = [
    "password",
    "passwd",
    "secret_key",
    "secret-key",
    "secret",
    "token",
    "apikey",
    "api_key",
    "api-key",
    "api key",
    "access_key",
    "access-key",
    "private_key",
    "private-key",
];

/// A bearer value shorter than this is ordinary text ("Bearer auth").
const MIN_BEARER_CHARS: usize = 8;

/// `line` with every credential value replaced by [`MASK`].
pub fn mask_secrets(line: &str) -> Cow<'_, str> {
    if !might_hold_a_secret(line) {
        return Cow::Borrowed(line);
    }
    let masked = mask_query_values(line);
    let masked = mask_bearer_values(&masked);
    let masked = mask_keyword_values(&masked);
    if masked == line {
        Cow::Borrowed(line)
    } else {
        Cow::Owned(masked)
    }
}

/// Cheap test so the common line is not copied three times.
fn might_hold_a_secret(line: &str) -> bool {
    let lower = line.to_ascii_lowercase();
    ["token", "code", "sig", "pass", "secret", "bearer", "api", "key"]
        .iter()
        .any(|word| lower.contains(word))
}

/// Replace the given byte ranges (sorted, not overlapping) with [`MASK`].
/// Every range starts and ends next to an ASCII byte, so slicing is safe.
fn replace_ranges(text: &str, ranges: &[(usize, usize)]) -> String {
    let mut out = String::with_capacity(text.len());
    let mut copied = 0;
    for &(start, end) in ranges {
        out.push_str(&text[copied..start]);
        out.push_str(MASK);
        copied = end;
    }
    out.push_str(&text[copied..]);
    out
}

fn is_name_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || b == b'_' || b == b'-' || b == b'.'
}

/// Where a query value ends: the next parameter, the fragment, or the end of
/// the URL inside a log line.
fn ends_query_value(b: u8) -> bool {
    b.is_ascii_whitespace() || matches!(b, b'&' | b'#' | b'"' | b'\'' | b'<' | b'>' | b'`')
}

/// `?token=abc&x=1` -> `?token=***&x=1`, for the names in [`SECRET_QUERY_NAMES`].
fn mask_query_values(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] != b'?' && bytes[i] != b'&' {
            i += 1;
            continue;
        }
        let name_start = i + 1;
        let mut j = name_start;
        while j < bytes.len() && is_name_byte(bytes[j]) {
            j += 1;
        }
        if j < bytes.len() && bytes[j] == b'=' {
            let name = text[name_start..j].to_ascii_lowercase();
            let value_start = j + 1;
            let mut end = value_start;
            while end < bytes.len() && !ends_query_value(bytes[end]) {
                end += 1;
            }
            if SECRET_QUERY_NAMES.contains(&name.as_str()) && end > value_start {
                ranges.push((value_start, end));
            }
            i = end;
        } else {
            i = j.max(i + 1);
        }
    }
    replace_ranges(text, &ranges)
}

fn is_bearer_byte(b: u8) -> bool {
    b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'~' | b'+' | b'/' | b'=' | b'-')
}

/// `Authorization: Bearer abc.def` -> `Authorization: Bearer ***`.
fn mask_bearer_values(text: &str) -> String {
    const WORD: &[u8] = b"bearer";
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i + WORD.len() < bytes.len() {
        let starts_word = i == 0 || !bytes[i - 1].is_ascii_alphanumeric();
        if !starts_word || !bytes[i..i + WORD.len()].eq_ignore_ascii_case(WORD) {
            i += 1;
            continue;
        }
        let mut j = i + WORD.len();
        let gap = j;
        while j < bytes.len() && (bytes[j] == b' ' || bytes[j] == b'\t') {
            j += 1;
        }
        let value_start = j;
        while j < bytes.len() && is_bearer_byte(bytes[j]) {
            j += 1;
        }
        if value_start > gap && j - value_start >= MIN_BEARER_CHARS {
            ranges.push((value_start, j));
        }
        i = j.max(i + 1);
    }
    replace_ranges(text, &ranges)
}

/// The keyword of [`SECRET_WORDS`] that starts at `i`, if one does there.
fn keyword_at(bytes: &[u8], i: usize) -> Option<usize> {
    if i > 0 && bytes[i - 1].is_ascii_alphanumeric() {
        return None;
    }
    SECRET_WORDS
        .iter()
        .find(|word| {
            let word = word.as_bytes();
            bytes.len() >= i + word.len() && bytes[i..i + word.len()].eq_ignore_ascii_case(word)
        })
        .map(|word| i + word.len())
}

/// Where the value written after the keyword ending at `end` starts, if one
/// is: `=value`, `: value`, `"key": "value"`, or a flag's `--token value`.
fn value_after_keyword(bytes: &[u8], name_start: usize, end: usize) -> Option<usize> {
    let skip_blanks = |mut p: usize| {
        while p < bytes.len() && (bytes[p] == b' ' || bytes[p] == b'\t') {
            p += 1;
        }
        p
    };
    let mut p = end;
    if p < bytes.len() && (bytes[p] == b'"' || bytes[p] == b'\'') {
        p += 1;
    }
    p = skip_blanks(p);
    if p < bytes.len() && (bytes[p] == b'=' || bytes[p] == b':') {
        return Some(skip_blanks(p + 1));
    }
    // "--password hunter2", but not "--no-password --verbose".
    let is_flag = bytes[name_start] == b'-';
    let spaced = end < bytes.len() && bytes[end].is_ascii_whitespace();
    let mut p = end;
    while p < bytes.len() && bytes[p].is_ascii_whitespace() && bytes[p] != b'\n' {
        p += 1;
    }
    (is_flag && spaced && p < bytes.len() && bytes[p] != b'-' && bytes[p] != b'\n').then_some(p)
}

/// The range to mask for the value starting at `start`: up to the closing
/// quote (which stays) when quoted, otherwise up to a blank or separator.
/// A value with no letter or digit is no secret ("Unexpected token: '}'").
fn value_range(bytes: &[u8], start: usize) -> Option<(usize, usize)> {
    let quote = match *bytes.get(start)? {
        q @ (b'"' | b'\'') => Some(q),
        _ => None,
    };
    let from = if quote.is_some() { start + 1 } else { start };
    let stops = |b: u8| match quote {
        Some(q) => b == q || b == b'\n',
        None => b.is_ascii_whitespace() || matches!(b, b';' | b'&' | b'"' | b'\''),
    };
    let mut end = from;
    while end < bytes.len() && !stops(bytes[end]) {
        end += 1;
    }
    bytes[from..end]
        .iter()
        .any(u8::is_ascii_alphanumeric)
        .then_some((from, end))
}

/// `DB_PASSWORD=tiger`, `"token": "abc"`, `--api-key abc` -> the value masked.
fn mask_keyword_values(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        let Some(end) = keyword_at(bytes, i) else {
            i += 1;
            continue;
        };
        let mut name_start = i;
        while name_start > 0 && matches!(bytes[name_start - 1], b'-' | b'_' | b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9') {
            name_start -= 1;
        }
        match value_after_keyword(bytes, name_start, end).and_then(|start| value_range(bytes, start)) {
            Some((from, to)) => {
                ranges.push((from, to));
                i = to.max(i + 1);
            }
            None => i = end,
        }
    }
    replace_ranges(text, &ranges)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn masked(line: &str) -> String {
        mask_secrets(line).into_owned()
    }

    #[test]
    fn the_uvicorn_event_socket_line_loses_its_token() {
        for line in [
            "INFO:     127.0.0.1:5000 - \"WebSocket /ws?token=abc.def.ghi\" [accepted]",
            "INFO:     127.0.0.1:5000 - \"WebSocket /ws?token=abc.def.ghi\" 403",
            "INFO:     127.0.0.1:5000 - \"WebSocket /ws?token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1In0.c2ln\" [accepted]",
        ] {
            let out = masked(line);
            assert!(!out.contains("abc.def.ghi") && !out.contains("eyJ"), "{out}");
            assert!(out.contains("\"WebSocket /ws?token=***\""), "{out}");
        }
    }

    #[test]
    fn every_secret_parameter_of_a_url_is_masked_and_the_others_stay() {
        let line = "GET /api/auth/callback?state=s1&code=c0de1&next=%2F&access_token=at1&Refresh_Token=rt1\
                    &id_token=it1&sig=sg1&signature=sn1&password=pw1&page=2#frag HTTP/1.1";
        let out = masked(line);
        for secret in ["c0de1", "at1", "rt1", "it1", "sg1", "sn1", "pw1"] {
            assert!(!out.contains(secret), "{secret} left in {out}");
        }
        for kept in ["state=s1", "next=%2F", "page=2#frag", "Refresh_Token=***"] {
            assert!(out.contains(kept), "{kept} missing from {out}");
        }
    }

    #[test]
    fn a_bearer_header_is_masked() {
        let out = masked("Authorization: Bearer eyJhbGci.payload.sig-value");
        assert_eq!(out, "Authorization: Bearer ***");
        assert_eq!(masked("authorization: bearer\tabcdefgh1234"), "authorization: bearer\t***");
    }

    #[test]
    fn values_after_secret_words_are_masked() {
        for (line, expected) in [
            ("DB_PASSWORD=tiger123 next", "DB_PASSWORD=*** next"),
            ("{\"api_key\": \"sk-abc123\", \"n\": 1}", "{\"api_key\": \"***\", \"n\": 1}"),
            ("client_secret: hush42", "client_secret: ***"),
            ("run --password hunter2 --verbose", "run --password *** --verbose"),
            ("Token=abc;Other=1", "Token=***;Other=1"),
            ("api key: k3y", "api key: ***"),
            ("AWS_SECRET_KEY=abc1 private-key: x2", "AWS_SECRET_KEY=*** private-key: ***"),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn ordinary_lines_are_returned_unchanged() {
        for line in [
            "INFO:     Uvicorn running on http://0.0.0.0:8300 (Press CTRL+C to quit)",
            "INFO:     127.0.0.1:5000 - \"GET /api/runs?status=running&limit=20 HTTP/1.1\" 200 OK",
            "INFO:     127.0.0.1:5000 - \"WebSocket /ws\" [accepted]",
            "token_count=5 tokens: 12",
            "Unexpected token: '}'",
            "token count 5",
            "run --no-password --verbose",
            "Bearer auth is required",
            "Error code: Wsl/Service/CreateInstance/E_FAIL",
            "ModuleNotFoundError: No module named 'uvicorn'",
            "  File \"C:\\Users\\Alice\\AppData\\Roaming\\server.py\", line 3, in <module>",
            "mypassword=not-a-keyword-boundary",
            "é ünïcode ?token",
            "",
        ] {
            assert!(matches!(mask_secrets(line), Cow::Borrowed(_)), "{line} -> {}", masked(line));
        }
    }

    #[test]
    fn masking_twice_changes_nothing() {
        for line in [
            "\"WebSocket /ws?token=abc.def.ghi\" [accepted]",
            "Authorization: Bearer eyJhbGci.payload.sig-value",
            "DB_PASSWORD=tiger123 and api_key=\"x1\"",
        ] {
            let once = masked(line);
            assert_eq!(masked(&once), once);
        }
    }

    #[test]
    fn non_ascii_text_around_a_secret_survives() {
        assert_eq!(masked("Zoë ?token=ä1ö&x=ü"), "Zoë ?token=***&x=ü");
    }
}
