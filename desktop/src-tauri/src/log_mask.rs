//! Credentials masked out of a log line before the shell keeps or shows it.
//!
//! backend.log, shell.log and "Copy diagnostics" are what users attach to bug
//! reports, and the backend's own lines can carry the signed-in user's access
//! token: uvicorn logs every event-socket handshake as
//! `"WebSocket /ws?token=<token>" [accepted]`. Every line is masked here before
//! it reaches the in-memory buffer, a log file, a page or the clipboard.
//!
//! Hand-written rather than a regex: the shell has no regex dependency, and the
//! rules below only need ASCII scanning, each in one pass over the line. A
//! masked value becomes `***`, which masks to itself, so masking twice changes
//! nothing.

use std::borrow::Cow;

pub const MASK: &str = "***";

/// Query parameters whose value authorises a request: tokens, the parts of a
/// presigned S3 or Cloud Storage URL that sign it, API keys (`?key=AIza...`)
/// and the invite token of a `bionodulo://open` link (`i`).
const SECRET_QUERY_NAMES: [&str; 16] = [
    "token",
    "access_token",
    "refresh_token",
    "id_token",
    "code",
    "password",
    "sig",
    "signature",
    "x-amz-signature",
    "x-amz-credential",
    "x-amz-security-token",
    "x-goog-signature",
    "x-goog-credential",
    "key",
    "invite",
    "i",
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

/// How far back from a secret word its name is read (`DB_PASSWORD`,
/// `--registry-token`). Without a limit a line that is one long name full of
/// secret words is read again from every one of them.
const MAX_NAME_BYTES: usize = 64;

/// `line` with every credential value replaced by [`MASK`].
pub fn mask_secrets(line: &str) -> Cow<'_, str> {
    if !might_hold_a_secret(line) {
        return Cow::Borrowed(line);
    }
    let masked = mask_query_values(line);
    let masked = mask_authorization_values(&masked);
    let masked = mask_bearer_values(&masked);
    let masked = mask_url_user_info(&masked);
    let masked = mask_conda_token_paths(&masked);
    let masked = mask_curl_passwords(&masked);
    let masked = mask_netrc_passwords(&masked);
    let masked = mask_keyword_values(&masked);
    if masked == line {
        Cow::Borrowed(line)
    } else {
        Cow::Owned(masked)
    }
}

/// Cheap test so the common line is not copied once per rule.
fn might_hold_a_secret(line: &str) -> bool {
    let lower = line.to_ascii_lowercase();
    [
        "token",
        "code",
        "sig",
        "pass",
        "secret",
        "bearer",
        "api",
        "key",
        "curl",
        "authorization",
        "/t/",
        "credential",
        "invite",
        "?i=",
        "&i=",
    ]
    .iter()
    .any(|word| lower.contains(word))
        || (line.contains("://") && line.contains('@'))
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

/// `Authorization: Basic dXNlcjpw` -> `Authorization: Basic ***`, for any
/// scheme (`token ghp_...`, `Digest ...`) or none, also as `Proxy-Authorization`
/// and in the quoted JSON and Python forms (`"authorization": "Basic ..."`).
/// The scheme stays readable; a value shorter than [`MIN_BEARER_CHARS`] is
/// taken for ordinary text, as for a bearer value.
fn mask_authorization_values(text: &str) -> String {
    const WORD: &[u8] = b"authorization";
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i + WORD.len() < bytes.len() {
        let starts_word = i == 0 || !bytes[i - 1].is_ascii_alphanumeric();
        if !starts_word || !bytes[i..i + WORD.len()].eq_ignore_ascii_case(WORD) {
            i += 1;
            continue;
        }
        let mut p = i + WORD.len();
        if matches!(bytes.get(p), Some(b'"' | b'\'')) {
            p += 1;
        }
        p = skip_blanks(bytes, p);
        if !matches!(bytes.get(p), Some(b':' | b'=')) {
            i += WORD.len();
            continue;
        }
        p = skip_blanks(bytes, p + 1);
        if matches!(bytes.get(p), Some(b'"' | b'\'')) {
            p += 1;
        }
        // A scheme is a word of letters with the value after a blank;
        // anything else is the value itself.
        let mut scheme_end = p;
        while scheme_end < bytes.len() && bytes[scheme_end].is_ascii_alphabetic() {
            scheme_end += 1;
        }
        let value_start = if scheme_end > p && matches!(bytes.get(scheme_end), Some(b' ' | b'\t')) {
            skip_blanks(bytes, scheme_end)
        } else {
            p
        };
        let mut end = value_start;
        while end < bytes.len() && is_bearer_byte(bytes[end]) {
            end += 1;
        }
        if end - value_start >= MIN_BEARER_CHARS {
            ranges.push((value_start, end));
        }
        i = end.max(i + WORD.len());
    }
    replace_ranges(text, &ranges)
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

/// Where the part of a URL that names its host ends.
fn ends_authority(b: u8) -> bool {
    b.is_ascii_whitespace() || matches!(b, b'/' | b'?' | b'#' | b'"' | b'\'' | b'<' | b'>')
}

/// `https://deploy:hunter2@pypi.example.org/simple` ->
/// `https://***@pypi.example.org/simple`: the user name goes too, a lone one
/// is usually a token.
fn mask_url_user_info(text: &str) -> String {
    const MARK: &[u8] = b"://";
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i + MARK.len() <= bytes.len() {
        if &bytes[i..i + MARK.len()] != MARK {
            i += 1;
            continue;
        }
        let start = i + MARK.len();
        let mut end = start;
        while end < bytes.len() && bytes[end] != b'@' && !ends_authority(bytes[end]) {
            end += 1;
        }
        let after_a_scheme = i > 0 && bytes[i - 1].is_ascii_alphanumeric();
        if after_a_scheme && end > start && end < bytes.len() && bytes[end] == b'@' {
            ranges.push((start, end));
        }
        i = end.max(start);
    }
    replace_ranges(text, &ranges)
}

fn skip_blanks(bytes: &[u8], mut p: usize) -> usize {
    while p < bytes.len() && (bytes[p] == b' ' || bytes[p] == b'\t') {
        p += 1;
    }
    p
}

/// A segment that holds a token rather than a name is at least this long.
const MIN_PATH_TOKEN_CHARS: usize = 8;

/// `https://conda.anaconda.org/t/<token>/private/...` ->
/// `https://conda.anaconda.org/t/***/private/...`: anaconda.org and its
/// mirrors put the token of a private channel in the path, after `/t/`.
/// Only inside a URL, and only for a segment that a `/` ends.
fn mask_conda_token_paths(text: &str) -> String {
    const MARK: &[u8] = b"://";
    const TOKEN_DIR: &[u8] = b"/t/";
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i + MARK.len() <= bytes.len() {
        if &bytes[i..i + MARK.len()] != MARK {
            i += 1;
            continue;
        }
        let mut p = i + MARK.len();
        while p < bytes.len() && !bytes[p].is_ascii_whitespace() {
            if bytes[p..].starts_with(TOKEN_DIR) {
                let start = p + TOKEN_DIR.len();
                let mut end = start;
                while end < bytes.len() && is_name_byte(bytes[end]) {
                    end += 1;
                }
                if end - start >= MIN_PATH_TOKEN_CHARS && bytes.get(end) == Some(&b'/') {
                    ranges.push((start, end));
                }
                p = end.max(p + 1);
            } else {
                p += 1;
            }
        }
        i = p.max(i + 1);
    }
    replace_ranges(text, &ranges)
}

/// `machine host login u password hunter2` -> `... password ***`: the netrc
/// form, where the value follows the word after a blank. Only on a line that
/// reads as netrc (`machine` or `default` before the word, or `login <user>`
/// right before it), so prose such as "wrong password for user" stays.
fn mask_netrc_passwords(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut line_start = 0;
    for line in text.split_inclusive('\n') {
        netrc_password_ranges(bytes, line_start, line_start + line.len(), &mut ranges);
        line_start += line.len();
    }
    replace_ranges(text, &ranges)
}

/// The netrc passwords between `from` and `to`, added to `ranges`.
fn netrc_password_ranges(bytes: &[u8], from: usize, to: usize, ranges: &mut Vec<(usize, usize)>) {
    let word =
        |(start, end): (usize, usize), name: &str| bytes[start..end].eq_ignore_ascii_case(name.as_bytes());
    let mut netrc = false;
    let mut before: [Option<(usize, usize)>; 2] = [None, None];
    let mut expects_password = false;
    let mut p = from;
    while p < to {
        while p < to && bytes[p].is_ascii_whitespace() {
            p += 1;
        }
        let start = p;
        while p < to && !bytes[p].is_ascii_whitespace() {
            p += 1;
        }
        if start == p {
            break;
        }
        let token = (start, p);
        if expects_password {
            expects_password = false;
            if bytes[start..p].iter().any(u8::is_ascii_alphanumeric) {
                ranges.push(token);
            }
        } else if word(token, "machine") || word(token, "default") {
            netrc = true;
        } else if word(token, "password") || word(token, "passwd") {
            let after_login = before[0].is_some_and(|t| word(t, "login")) && before[1].is_some();
            expects_password = netrc || after_login;
        }
        before = [before[1], Some(token)];
    }
}

/// Where the value of curl's user flag starting at `i` begins: `-u`, a group
/// of short flags that ends in it (`-sSu`), `--user` or `--proxy-user`,
/// followed by `=`, blanks or, for the short form, the value itself.
/// `--user-agent` is not one.
fn curl_user_value(bytes: &[u8], i: usize) -> Option<usize> {
    for long in [&b"--proxy-user"[..], b"--user"] {
        if bytes[i..].starts_with(long) {
            let p = i + long.len();
            return match bytes.get(p) {
                Some(b'=') => Some(p + 1),
                Some(b' ' | b'\t') => Some(skip_blanks(bytes, p)),
                _ => None,
            };
        }
    }
    let mut p = i + 1;
    while p < bytes.len() && bytes[p].is_ascii_alphabetic() && !matches!(bytes[p], b'u' | b'U') {
        p += 1;
    }
    if !matches!(bytes.get(p), Some(b'u' | b'U')) {
        return None;
    }
    p += 1;
    Some(if bytes.get(p) == Some(&b'=') { p + 1 } else { skip_blanks(bytes, p) })
}

/// `curl -u alice:s3cret https://host` -> `curl -u alice:*** https://host`.
/// Only on a line that names curl: other programs give `-u` another meaning
/// (`pip install -U git+https://host/x`).
fn mask_curl_passwords(text: &str) -> String {
    let mut ranges = Vec::new();
    let mut line_start = 0;
    for line in text.split_inclusive('\n') {
        if line.contains("curl") {
            curl_password_ranges(text.as_bytes(), line_start, line_start + line.len(), &mut ranges);
        }
        line_start += line.len();
    }
    replace_ranges(text, &ranges)
}

/// The passwords of curl's user flags between `from` and `to`, added to `ranges`.
fn curl_password_ranges(bytes: &[u8], from: usize, to: usize, ranges: &mut Vec<(usize, usize)>) {
    let bytes = &bytes[..to];
    let mut i = from;
    while i < bytes.len() {
        let starts_flag = bytes[i] == b'-' && i > 0 && bytes[i - 1].is_ascii_whitespace();
        let Some(value) = starts_flag.then(|| curl_user_value(bytes, i)).flatten() else {
            i += 1;
            continue;
        };
        let quote = bytes.get(value).copied().filter(|b| matches!(b, b'"' | b'\''));
        let ends = |b: u8| match quote {
            Some(q) => b == q || b == b'\n',
            None => b.is_ascii_whitespace() || matches!(b, b'"' | b'\''),
        };
        let name = if quote.is_some() { value + 1 } else { value };
        let mut colon = name;
        while colon < bytes.len() && bytes[colon] != b':' && !ends(bytes[colon]) {
            colon += 1;
        }
        let mut end = colon;
        if bytes.get(colon) == Some(&b':') {
            end = colon + 1;
            while end < bytes.len() && !ends(bytes[end]) {
                end += 1;
            }
            if end > colon + 1 {
                ranges.push((colon + 1, end));
            }
        }
        i = end.max(i + 1);
    }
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
    bytes[from..end].iter().any(u8::is_ascii_alphanumeric).then_some((from, end))
}

/// Where the name that the secret word at `i` ends begins (`DB_` in
/// `DB_PASSWORD`, `--registry-` in `--registry-token`), read back at most
/// [`MAX_NAME_BYTES`].
fn name_start(bytes: &[u8], i: usize) -> usize {
    let earliest = i.saturating_sub(MAX_NAME_BYTES);
    let mut start = i;
    while start > earliest
        && matches!(bytes[start - 1], b'-' | b'_' | b'a'..=b'z' | b'A'..=b'Z' | b'0'..=b'9')
    {
        start -= 1;
    }
    start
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
        let name_start = name_start(bytes, i);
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
    fn the_user_info_of_a_url_is_masked() {
        for (line, expected) in [
            (
                "Looking in indexes: https://deploy:hunter2@pypi.example.org/simple",
                "Looking in indexes: https://***@pypi.example.org/simple",
            ),
            (
                "  Downloading git+https://ghp_abc123@github.com/org/repo.git (2.1 MB)",
                "  Downloading git+https://***@github.com/org/repo.git (2.1 MB)",
            ),
            (
                "--index-url=\"https://u:p%40ss@host:8443/simple/\" --extra-index-url https://a:b@other/x",
                "--index-url=\"https://***@host:8443/simple/\" --extra-index-url https://***@other/x",
            ),
            ("Zoë https://ü:ö@host/ä", "Zoë https://***@host/ä"),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn the_password_of_a_curl_user_flag_is_masked() {
        for (line, expected) in [
            ("curl -u alice:s3cret https://host/x", "curl -u alice:*** https://host/x"),
            ("curl -sSu alice:s3cret https://host/x", "curl -sSu alice:*** https://host/x"),
            ("curl -ualice:s3cret https://host/x", "curl -ualice:*** https://host/x"),
            ("curl --user=alice:s3cret https://host/x", "curl --user=alice:*** https://host/x"),
            ("curl --user 'alice:two words' https://host/x", "curl --user 'alice:***' https://host/x"),
            (
                "curl --proxy-user \"bob:pw 1\" -x proxy:3128 https://host/x",
                "curl --proxy-user \"bob:***\" -x proxy:3128 https://host/x",
            ),
            (
                "$ curl -fsSL -U bob:pw1 host && curl -u carol:pw2 host",
                "$ curl -fsSL -U bob:*** host && curl -u carol:*** host",
            ),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn a_user_flag_is_curls_only_on_a_line_that_names_curl() {
        let report = "$ pip install -U git+https://host/pkg.git\n$ curl -u alice:s3cret https://host/x\n$ sort -u names:list\n";
        assert_eq!(
            masked(report),
            "$ pip install -U git+https://host/pkg.git\n$ curl -u alice:*** https://host/x\n$ sort -u names:list\n"
        );
        // A quoted value does not run on into the next line.
        assert_eq!(masked("curl -u 'alice:pw\nnext: line"), "curl -u 'alice:***\nnext: line");
    }

    #[test]
    fn a_name_is_read_back_a_bounded_way_from_its_secret_word() {
        let flag = format!("run --{}token abc123", "registry-".repeat(6));
        assert_eq!(masked(&flag), format!("run --{}token ***", "registry-".repeat(6)));

        // One long name full of secret words: each is read back the same
        // bounded distance, not to the start of the line.
        let line = "token_".repeat(50_000);
        let bytes = line.as_bytes();
        for i in [0, 6, 60, 600, bytes.len() - 6] {
            assert!(i - name_start(bytes, i) <= MAX_NAME_BYTES, "from {i}");
        }
        assert_eq!(masked(&line), line);
    }

    #[test]
    fn ordinary_lines_are_returned_unchanged() {
        for line in [
            "see http://example.org/docs and write to help@example.org",
            "curl --user-agent=bionodulo:1.0 -o out.txt https://host/x",
            "curl -sS https://host/x -o update.tar.gz",
            "ssh -u alice:pw host",
            "user@host:~$ ls ://",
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
            "pip install --index-url https://deploy:hunter2@pypi.example.org/simple x",
            "curl -u alice:s3cret https://host/x",
            "> Authorization: Basic dXNlcjpwYXNzd29yZA==",
            "curl -H \"Authorization: token ghp_abcdefghijklmnopqrstuvwxyz0123\" https://api.github.com",
            "{\"authorization\": \"Basic dXNlcjpwYXNzd29yZA==\"}",
            "GET https://b.s3.amazonaws.com/k?X-Amz-Credential=AKIA%2F1&X-Amz-Signature=deadbeef&key=AIza1",
            "https://conda.anaconda.org/t/ab-12345678-abcd-efgh/private/linux-64/repodata.json",
            "machine example.org login u password hunter2",
            "bionodulo://open?invite=tok123456&i=tok123456",
        ] {
            let once = masked(line);
            assert_eq!(masked(&once), once);
        }
    }

    #[test]
    fn every_authorization_value_is_masked_and_its_scheme_stays() {
        for (line, expected) in [
            ("> Authorization: Basic dXNlcjpwYXNzd29yZA==", "> Authorization: Basic ***"),
            (
                "curl -H \"Authorization: token ghp_abcdefghijklmnopqrstuvwxyz0123\" https://api.github.com",
                "curl -H \"Authorization: token ***\" https://api.github.com",
            ),
            ("Authorization: abcdefghijklmnop", "Authorization: ***"),
            ("Proxy-Authorization: Basic dXNlcjpwYXNzd29yZA==", "Proxy-Authorization: Basic ***"),
            (
                "{\"authorization\": \"Basic dXNlcjpwYXNzd29yZA==\", \"n\": 1}",
                "{\"authorization\": \"Basic ***\", \"n\": 1}",
            ),
            ("{'Authorization': 'Bearer abcdefghijkl'}", "{'Authorization': 'Bearer ***'}"),
            ("authorization=Digest abcdefgh12345678", "authorization=Digest ***"),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn signed_url_and_key_parameters_are_masked() {
        for (line, expected) in [
            (
                "GET https://b.s3.amazonaws.com/k?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=AKIAEXAMPLE%2F20261218&X-Amz-Signature=deadbeefcafe0123456789",
                "GET https://b.s3.amazonaws.com/k?X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=***&X-Amz-Signature=***",
            ),
            (
                "GET https://b.s3.amazonaws.com/k?X-Amz-Security-Token=FQoGZXIvYXdzEXAMPLE&X-Amz-Signature=deadbeef",
                "GET https://b.s3.amazonaws.com/k?X-Amz-Security-Token=***&X-Amz-Signature=***",
            ),
            (
                "GET https://storage.googleapis.com/b/o?X-Goog-Signature=0123456789abcdef",
                "GET https://storage.googleapis.com/b/o?X-Goog-Signature=***",
            ),
            (
                "GET https://maps.googleapis.com/x?key=AIzaSyEXAMPLEEXAMPLE",
                "GET https://maps.googleapis.com/x?key=***",
            ),
            ("bionodulo://open?h=x&w=wf1&i=invite-secret-token", "bionodulo://open?h=x&w=wf1&i=***"),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn a_secret_alone_on_its_line_is_still_found() {
        // Each of these holds none of the words the cheap first test knew
        // before; it must still let the line through to the rules.
        for (line, expected) in [
            ("Proxy-Authorization: abcdefghijklmnop", "Proxy-Authorization: ***"),
            (
                "GET https://storage.googleapis.com/b/o?X-Goog-Credential=svc%40p.iam.gserviceaccount.com%2F20261218",
                "GET https://storage.googleapis.com/b/o?X-Goog-Credential=***",
            ),
            ("GET /join?invite=tok123456", "GET /join?invite=***"),
            ("GET /join?i=tok123456", "GET /join?i=***"),
            ("GET /join?w=1&i=tok123456", "GET /join?w=1&i=***"),
            (
                "Fetching https://conda.anaconda.org/t/ab-12345678-abcd-efgh/private/linux-64/repodata.json",
                "Fetching https://conda.anaconda.org/t/***/private/linux-64/repodata.json",
            ),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn a_token_in_a_conda_channel_path_is_masked() {
        for (line, expected) in [
            (
                "https://conda.anaconda.org/t/ab-12345678-abcd-efgh/private/linux-64/repodata.json",
                "https://conda.anaconda.org/t/***/private/linux-64/repodata.json",
            ),
            (
                "channels: https://repo.example.org/t/tk-0123456789/bio https://x.org/t/tk-abcdefgh/c",
                "channels: https://repo.example.org/t/***/bio https://x.org/t/***/c",
            ),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn a_netrc_password_is_masked() {
        for (line, expected) in [
            ("machine example.org login u password hunter2", "machine example.org login u password ***"),
            ("default login anonymous password me@example.org", "default login anonymous password ***"),
            ("login u passwd hunter2", "login u passwd ***"),
            ("machine h password p4ss login u", "machine h password *** login u"),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn words_near_a_credential_form_are_not_masked() {
        for line in [
            "Authorization required",
            "Authorization: Bearer abc",
            "Authorization: Bearer",
            "Wrong password for user alice",
            "password prompt",
            "login failed: wrong password for user alice",
            "keyboard=1",
            "GET /api/files?keys=3&page=2",
            "see docs/t/x",
            "see docs/t/abcdefghijk/x",
            "https://example.org/t/short/x",
            "https://example.org/t/abcdefghijk",
        ] {
            assert!(matches!(mask_secrets(line), Cow::Borrowed(_)), "{line} -> {}", masked(line));
        }
    }

    #[test]
    fn non_ascii_text_around_a_secret_survives() {
        assert_eq!(masked("Zoë ?token=ä1ö&x=ü"), "Zoë ?token=***&x=ü");
    }
}
