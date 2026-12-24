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

/// How many backslashes a quote is looked for behind, and how long the name of
/// a cookie can be. Without a limit a line full of either is read again from
/// every one of them.
const MAX_BACKSLASHES: usize = 31;
const MAX_COOKIE_NAME_BYTES: usize = 256;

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
    let masked = mask_cookie_values(&masked);
    let masked = mask_program_passwords(&masked);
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
        "cookie",
        "mysql",
        "mariadb",
        "login",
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

/// A quote and the backslashes in front of it. A text inside a JSON string or a
/// quoted command has its own quotes escaped (`\"`), one level deeper `\\\"`.
#[derive(Clone, Copy)]
struct Quote {
    backslashes: usize,
    kind: u8,
    /// Where what follows the quote starts.
    after: usize,
}

/// The quote that starts at `p`, backslashes included, if one does there.
fn quote_at(bytes: &[u8], p: usize) -> Option<Quote> {
    let ahead = bytes[p.min(bytes.len())..].iter().take(MAX_BACKSLASHES);
    let backslashes = ahead.take_while(|&&b| b == b'\\').count();
    match bytes.get(p + backslashes) {
        Some(&kind @ (b'"' | b'\'')) => Some(Quote { backslashes, kind, after: p + backslashes + 1 }),
        _ => None,
    }
}

/// `p`, or what follows the quote that starts there.
fn skip_quote(bytes: &[u8], p: usize) -> usize {
    quote_at(bytes, p).map_or(p, |quote| quote.after)
}

fn ends_line(b: u8) -> bool {
    matches!(b, b'\n' | b'\r')
}

/// Where the text in `open` ends: before the next quote of its kind with the
/// same number of backslashes, or at the line end when there is none. The
/// second value is where what follows that quote starts.
fn end_of_quoted(bytes: &[u8], open: Quote) -> (usize, usize) {
    let mut p = open.after;
    while p < bytes.len() && !ends_line(bytes[p]) {
        let Some(quote) = quote_at(bytes, p) else {
            p += bytes[p..].iter().take_while(|&&b| b == b'\\').count().max(1);
            continue;
        };
        // An unescaped quote also closes behind an escaped backslash ("C:\\").
        let closes =
            quote.backslashes == open.backslashes || (open.backslashes == 0 && quote.backslashes % 2 == 0);
        if quote.kind == open.kind && closes {
            return (quote.after - 1 - open.backslashes, quote.after);
        }
        p = quote.after;
    }
    (p, p)
}

/// Whether a list of parameters starts at `start` (`username="ada", ...`,
/// `Credential=AKIA..., ...`): a name and a `=` that is neither base64 padding
/// nor the end of the value (`dXNlcjpwYXN=`).
fn starts_parameter_list(bytes: &[u8], start: usize) -> bool {
    let name = bytes[start..].iter().take_while(|&&b| is_name_byte(b)).count();
    let equals = start + name;
    if name == 0 || bytes.get(equals) != Some(&b'=') {
        return false;
    }
    match quote_at(bytes, equals + 1) {
        Some(quote) => {
            let blank_behind = bytes.get(quote.after).is_some_and(u8::is_ascii_whitespace);
            opens_value(bytes, quote) && !(blank_behind && (name + 1) % 4 == 0)
        }
        None => bytes
            .get(equals + 1)
            .is_some_and(|&b| !(b.is_ascii_whitespace() || ends_value(b) || matches!(b, b'=' | b'\\'))),
    }
}

/// What can stand behind a value, unlike in front of one.
fn ends_value(b: u8) -> bool {
    matches!(b, b',' | b';' | b')' | b']' | b'}' | b'>')
}

/// Whether the quote behind a `=` opens a value (`realm="x"`) rather than
/// closing the text around it (`"Basic dXNlcjpwYXN=", "n": 1`). Two alike in a
/// row are an empty value (`nonce=""`), a second one with fewer backslashes
/// closes the text further out.
fn opens_value(bytes: &[u8], quote: Quote) -> bool {
    match quote_at(bytes, quote.after) {
        Some(next) => next.backslashes >= quote.backslashes,
        None => bytes.get(quote.after).is_some_and(|&b| !ends_value(b)),
    }
}

/// Where the list of parameters at `start` ends: at the line end, or before the
/// first quote that belongs to no parameter, which closes the text around the
/// list. A quote directly behind a `=` opens the value of its parameter.
fn end_of_parameters(bytes: &[u8], start: usize) -> usize {
    let mut p = start;
    while p < bytes.len() && !ends_line(bytes[p]) {
        if quote_at(bytes, p).is_some() {
            return p;
        }
        p = match quote_at(bytes, p + 1).filter(|_| bytes[p] == b'=') {
            Some(open) => end_of_quoted(bytes, open).1,
            None => p + 1,
        };
    }
    p
}

/// Whether `word` is the name of an authorization scheme: letters (`Digest`),
/// or the longer form in capitals (`AWS4-HMAC-SHA256`). Anything else in a
/// scheme's place can be a token.
fn is_scheme(word: &str) -> bool {
    word.bytes().all(|b| b.is_ascii_alphabetic())
        || (word.contains('-') && !word.bytes().any(|b| b.is_ascii_lowercase()))
}

/// `Authorization: Basic dXNlcjpw` -> `Authorization: Basic ***`, for any
/// scheme (`token ghp_...`) or none, also as `Proxy-Authorization` and in the
/// quoted JSON and Python forms (`"authorization": "Basic ..."`). A list of
/// parameters (`Digest username="ada", response="..."`) goes as a whole. The
/// scheme stays readable; a single value shorter than [`MIN_BEARER_CHARS`] is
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
        let mut p = skip_blanks(bytes, skip_quote(bytes, i + WORD.len()));
        if !matches!(bytes.get(p), Some(b':' | b'=')) {
            i += WORD.len();
            continue;
        }
        p = skip_quote(bytes, skip_blanks(bytes, p + 1));
        // A scheme is a word with the value after a blank; anything else is the
        // value itself. Only in front of a list, or of a value that is masked
        // already, may the word hold digits and hyphens: a bare token followed
        // by a word would otherwise pass for a scheme.
        let word_end = p + bytes[p..].iter().take_while(|&&b| b.is_ascii_alphanumeric() || b == b'-').count();
        let behind_word = skip_blanks(bytes, word_end);
        let has_word = word_end > p && behind_word > word_end;
        if has_word && bytes[behind_word..].starts_with(MASK.as_bytes()) {
            i = behind_word + MASK.len();
            continue;
        }
        if has_word && starts_parameter_list(bytes, behind_word) {
            let end = end_of_parameters(bytes, behind_word);
            ranges.push((if is_scheme(&text[p..word_end]) { behind_word } else { p }, end));
            i = end;
            continue;
        }
        let one_word_scheme = has_word && bytes[p..word_end].iter().all(u8::is_ascii_alphabetic);
        let value_start = if one_word_scheme { behind_word } else { p };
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

/// `Cookie: sid=abc; lang=en` -> `Cookie: sid=***; lang=***`, also in the
/// quoted forms, and of `Set-Cookie` the first value only: `Path=/` and the
/// other attributes stay. A cookie holds a login as often as a language, so
/// every value goes.
fn mask_cookie_values(text: &str) -> String {
    let bytes = text.as_bytes();
    let mut ranges = Vec::new();
    let mut i = 0;
    while i < bytes.len() {
        let Some((first, sets)) = cookie_header_at(bytes, i) else {
            i += 1;
            continue;
        };
        let read_to = cookie_ranges(bytes, first, sets, &mut ranges);
        i = ranges.last().map_or(read_to, |&(_, end)| end.max(read_to));
    }
    replace_ranges(text, &ranges)
}

/// Where the first cookie starts if the word at `i` is the `cookie` of a
/// `Cookie:` or `Set-Cookie:` header, and whether it is the latter.
fn cookie_header_at(bytes: &[u8], i: usize) -> Option<(usize, bool)> {
    const WORD: &[u8] = b"cookie";
    let behind = i + WORD.len();
    if !bytes.get(i..behind)?.eq_ignore_ascii_case(WORD) {
        return None;
    }
    let sets = i >= 4 && bytes[i - 4..i].eq_ignore_ascii_case(b"set-");
    let name_start = if sets { i - 4 } else { i };
    let starts_word = name_start == 0 || !is_name_byte(bytes[name_start - 1]);
    let colon = skip_blanks(bytes, skip_quote(bytes, behind));
    (starts_word && bytes.get(colon) == Some(&b':'))
        .then(|| (skip_quote(bytes, skip_blanks(bytes, colon + 1)), sets))
}

/// The values of the cookies from `p` on (`a=1; b=2`), added to `ranges`; only
/// the first with `first_only`. Returns where the last name starts: the text
/// in front of it needs no second look, the name can be a header of its own
/// (`Cookie: Cookie: a=1`).
fn cookie_ranges(bytes: &[u8], mut p: usize, first_only: bool, ranges: &mut Vec<(usize, usize)>) -> usize {
    let ends_part =
        |p: usize| bytes[p].is_ascii_whitespace() || bytes[p] == b';' || quote_at(bytes, p).is_some();
    let mut behind_value = false;
    'cookies: loop {
        p = skip_blanks(bytes, p);
        let name = p;
        while p < bytes.len() && bytes[p] != b'=' && !ends_part(p) && p - name < MAX_COOKIE_NAME_BYTES {
            p += 1;
        }
        if bytes.get(p) == Some(&b'=') {
            let start = p + 1;
            let (value, next) = match quote_at(bytes, start).filter(|&quote| opens_value(bytes, quote)) {
                Some(open) => {
                    let (end, next) = end_of_quoted(bytes, open);
                    ((open.after, end), next)
                }
                None => {
                    let end = (start..bytes.len()).find(|&p| ends_part(p)).unwrap_or(bytes.len());
                    ((start, end), end)
                }
            };
            if value.1 > value.0 {
                ranges.push(value);
            }
            if first_only {
                return name;
            }
            p = next;
            behind_value = true;
        } else if behind_value {
            p = name;
        }
        // The rest of a value that holds a blank is not read as a cookie,
        // unless another header starts in it.
        while behind_value
            && p < bytes.len()
            && bytes[p] != b';'
            && !ends_line(bytes[p])
            && quote_at(bytes, p).is_none()
        {
            if let Some((first, _)) = cookie_header_at(bytes, p) {
                p = first;
                continue 'cookies;
            }
            p += 1;
        }
        if bytes.get(p) != Some(&b';') {
            return name;
        }
        p += 1;
        behind_value = false;
    }
}

/// How a program takes a password on its flag `-p`.
#[derive(Clone, Copy, PartialEq)]
enum PasswordFlag {
    /// Only in the same word: `mysql -px`. Alone it asks for the password.
    Attached,
    /// Also in the next word: `docker login -p x`.
    AttachedOrNext,
    /// The same, but only among the options right behind the program, because
    /// a command with a `-p` of its own follows: `sshpass -p x ssh -p 22 host`.
    BeforeCommand,
}

/// How the program that `word` starts takes its password, if it is one of
/// those; `before` is the word in front of it.
fn password_flag_of(word: &str, before: &str) -> Option<PasswordFlag> {
    let name = |word: &str| {
        let word = word.trim_matches(|c: char| !c.is_ascii_alphanumeric()).to_ascii_lowercase();
        word.strip_suffix(".exe").map(str::to_string).unwrap_or(word)
    };
    // A folder of that name is no program (`find /data/mysql -print`).
    if word.contains(['/', '\\']) {
        return None;
    }
    let word = name(word);
    if let Some(tool) = word.strip_prefix("mysql").or_else(|| word.strip_prefix("mariadb")) {
        const TOOLS: [&str; 8] = ["", "dump", "admin", "import", "check", "show", "slap", "binlog"];
        return TOOLS.contains(&tool.trim_start_matches('-')).then_some(PasswordFlag::Attached);
    }
    match word.as_str() {
        "sshpass" => Some(PasswordFlag::BeforeCommand),
        "login" if ["docker", "podman", "nerdctl", "buildah", "skopeo"].contains(&name(before).as_str()) => {
            Some(PasswordFlag::AttachedOrNext)
        }
        _ => None,
    }
}

/// `mysql -pTIGER` -> `mysql -p***`, `sshpass -p x ssh h` ->
/// `sshpass -p *** ssh h`, `docker login -p x` -> `docker login -p ***`. Only
/// behind these programs: to others `-p` is a port or a folder option.
fn mask_program_passwords(text: &str) -> String {
    let mut ranges = Vec::new();
    let mut line_start = 0;
    for line in text.split_inclusive('\n') {
        if line.contains("-p") {
            program_password_ranges(text, line_start, line_start + line.len(), &mut ranges);
        }
        line_start += line.len();
    }
    replace_ranges(text, &ranges)
}

fn program_password_ranges(text: &str, from: usize, to: usize, ranges: &mut Vec<(usize, usize)>) {
    let bytes = &text.as_bytes()[..to];
    let mut flag = None;
    let mut before = "";
    let mut p = from;
    loop {
        while p < to && bytes[p].is_ascii_whitespace() {
            p += 1;
        }
        if p == to {
            return;
        }
        let start = p;
        while p < to && !bytes[p].is_ascii_whitespace() {
            p += 1;
        }
        let word = &text[start..p];
        let option = skip_quote(bytes, start);
        if let Some(kind) = flag {
            if bytes[option..p].starts_with(b"-p") {
                flag = None;
                let attached = option + 2;
                let value = match kind {
                    _ if attached < p => attached + usize::from(bytes[attached] == b'='),
                    PasswordFlag::Attached => continue,
                    _ => skip_blanks(bytes, p),
                };
                if let Some(range) = flag_password(bytes, value) {
                    ranges.push(range);
                    p = p.max(range.1);
                }
                continue;
            }
            let is_option = bytes.get(option) == Some(&b'-');
            if word.ends_with([';', '|', '&']) || (kind == PasswordFlag::BeforeCommand && !is_option) {
                flag = None;
            }
        }
        flag = password_flag_of(word, before).or(flag);
        before = word;
    }
}

/// The password that starts at `start`, without its quotes. A variable or a
/// placeholder in its place is no secret.
fn flag_password(bytes: &[u8], start: usize) -> Option<(usize, usize)> {
    let (from, end) = match quote_at(bytes, start) {
        Some(open) => (open.after, end_of_quoted(bytes, open).0),
        None => {
            let ends = |b: u8| {
                b.is_ascii_whitespace() || matches!(b, b'"' | b'\'' | b';' | b'|' | b'&' | b'<' | b'>' | b')')
            };
            let end =
                bytes[start..].iter().position(|&b| ends(b)).map_or(bytes.len(), |length| start + length);
            (start, end)
        }
    };
    let value = &bytes[from..end];
    let stands_for_one = value.first().is_some_and(|b| matches!(b, b'$' | b'%' | b'{' | b'<' | b'-'));
    (!stands_for_one && value.iter().any(u8::is_ascii_alphanumeric)).then_some((from, end))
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
/// is usually a token. The last `@` ends it: a password can hold one too.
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
        let after_a_scheme = i > 0 && bytes[i - 1].is_ascii_alphanumeric();
        // From here on, and not from the end of this address: that can hold the
        // scheme of the next one (`https://a@h1,https://b@h2`).
        i = start;
        let authority = bytes[start..].iter().take_while(|&&b| !ends_authority(b));
        if let Some(length) = authority.enumerate().filter(|(_, &b)| b == b'@').map(|(at, _)| at).last() {
            if after_a_scheme && length > 0 {
                ranges.push((start, start + length));
                i = start + length;
            }
        }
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
    let p = skip_blanks(skip_quote(bytes, end));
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
/// quote (which stays) when quoted, also in escaped quotes, otherwise up to a
/// blank or separator. A value with no letter or digit is no secret
/// ("Unexpected token: '}'").
fn value_range(bytes: &[u8], start: usize) -> Option<(usize, usize)> {
    let (from, end) = match quote_at(bytes, start) {
        Some(open) => (open.after, end_of_quoted(bytes, open).0),
        None => {
            let stops = |b: u8| b.is_ascii_whitespace() || matches!(b, b';' | b'&' | b'"' | b'\'');
            let end = (start..bytes.len()).find(|&p| stops(bytes[p])).unwrap_or(bytes.len());
            (start, end)
        }
    };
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
            ("postgresql://ada:p@ss@db.example.org/reads", "postgresql://***@db.example.org/reads"),
            ("https://ada:pw1@h1,https://bob:pw2@h2/x", "https://***@h1,https://***@h2/x"),
            ("https://h1,https://bob:pw2@h2/x", "https://h1,https://***@h2/x"),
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
            &format!("Authorization: {DIGEST}"),
            &format!("Authorization: {SIGNED}"),
            &format!("curl -H 'Authorization: {SIGNED}' https://host/x"),
            &format!(r#"{{"authorization": "{}", "n": 1}}"#, in_json(DIGEST)),
            "Authorization: deadbeef-01234567 status=401",
            r#"Cookie: sid=abc123; lang="en""#,
            "Set-Cookie: sid=abc123; Path=/",
            "mysql -ptiger reads && docker login -p tiger quay.io",
            r#"sshpass -p "two words" ssh host"#,
            "postgresql://ada:p@ss@db.example.org/reads",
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
            // Text behind a single value stays, also when that ends in padding.
            ("Authorization: Basic dXNlcjpwYXNzd29yZA== for host=a", "Authorization: Basic *** for host=a"),
            ("Authorization: Basic dXNlcjpwYXN= is refused", "Authorization: Basic *** is refused"),
            ("Authorization: Bearer abcdefghijkl was refused", "Authorization: Bearer *** was refused"),
            (
                r#"{"authorization": "Basic dXNlcjpwYXN=", "n": 1}"#,
                r#"{"authorization": "Basic ***", "n": 1}"#,
            ),
            (
                "curl -H 'Authorization: Basic dXNlcjpwYXN=' https://host/x",
                "curl -H 'Authorization: Basic ***' https://host/x",
            ),
            (
                r#"{"line": "{\"Authorization\": \"Basic dXNlcjpwYXN=\"}", "n": 1}"#,
                r#"{"line": "{\"Authorization\": \"Basic ***\"}", "n": 1}"#,
            ),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    const DIGEST: &str =
        r#"Digest username="ada", realm="lab x", nonce="", uri="/r?a=b", response="deadbeef""#;
    const SIGNED: &str = "AWS4-HMAC-SHA256 Credential=AKIAEXAMPLE/20261218/us-east-1/s3/aws4_request, \
                          SignedHeaders=host;range, Signature=deadbeef";

    /// `text` as it stands inside a JSON string.
    fn in_json(text: &str) -> String {
        text.replace('"', r#"\""#)
    }

    #[test]
    fn every_parameter_of_an_authorization_value_is_masked() {
        for (line, expected) in [
            (format!("Authorization: {DIGEST}"), "Authorization: Digest ***"),
            (format!("Authorization: {SIGNED}"), "Authorization: AWS4-HMAC-SHA256 ***"),
            (format!("> Authorization: {DIGEST}\r\n> Host: x"), "> Authorization: Digest ***\r\n> Host: x"),
            (
                format!("curl -H 'Authorization: {DIGEST}' https://host/x"),
                "curl -H 'Authorization: Digest ***' https://host/x",
            ),
            (
                format!("curl -H \"Authorization: {SIGNED}\" https://host/x"),
                "curl -H \"Authorization: AWS4-HMAC-SHA256 ***\" https://host/x",
            ),
            (
                format!(r#"{{"authorization": "{}", "n": 1}}"#, in_json(DIGEST)),
                r#"{"authorization": "Digest ***", "n": 1}"#,
            ),
            (
                format!(r#"{{"message": "sent Authorization: {}", "n": 1}}"#, in_json(DIGEST)),
                r#"{"message": "sent Authorization: Digest ***", "n": 1}"#,
            ),
            // A parameter whose quote never closes hides the rest of its line.
            (
                "Authorization: Digest realm=\"x, response=deadbeef\nnext".to_string(),
                "Authorization: Digest ***\nnext",
            ),
        ] {
            assert_eq!(masked(&line), expected, "{line}");
        }
    }

    #[test]
    fn a_token_in_front_of_a_parameter_is_not_taken_for_a_scheme() {
        for token in ["7f9a-0123-deadbeef", "deadbeef01234567", "AKIAEXAMPLE0123"] {
            assert_eq!(masked(&format!("Authorization: {token} status=401")), "Authorization: ***");
        }
        assert_eq!(masked("Authorization: deadbeef-01234567 was refused"), "Authorization: *** was refused");
    }

    #[test]
    fn a_value_in_escaped_quotes_is_masked() {
        for (line, expected) in [
            (r#"{\"password\": \"x\", \"n\": 1}"#, r#"{\"password\": \"***\", \"n\": 1}"#),
            (
                r#"{"message": "DB_PASSWORD=\"two words\" tool", "n": 1}"#,
                r#"{"message": "DB_PASSWORD=\"***\" tool", "n": 1}"#,
            ),
            (
                r#"ssh h "curl -d \"{\\\"api_key\\\": \\\"x1\\\", \\\"n\\\": 1}\"""#,
                r#"ssh h "curl -d \"{\\\"api_key\\\": \\\"***\\\", \\\"n\\\": 1}\"""#,
            ),
            // An escaped quote inside a value does not end it.
            (r#"{"password": "a\"b", "n": 1}"#, r#"{"password": "***", "n": 1}"#),
            (r#"{"password": "a\\", "n": 1}"#, r#"{"password": "***", "n": 1}"#),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn every_cookie_value_is_masked_and_the_attributes_stay() {
        for (line, expected) in [
            ("Cookie: sid=abc123; lang=en", "Cookie: sid=***; lang=***"),
            ("< Set-Cookie: sid=abc123; Path=/; HttpOnly", "< Set-Cookie: sid=***; Path=/; HttpOnly"),
            (
                r#"curl -H "Cookie: sid=abc123; b=x" https://host/x"#,
                r#"curl -H "Cookie: sid=***; b=***" https://host/x"#,
            ),
            ("{'Cookie': 'sid=abc123', 'n': 1}", "{'Cookie': 'sid=***', 'n': 1}"),
            (r#"{\"cookie\": \"sid=\", \"n\": 1}"#, r#"{\"cookie\": \"sid=\", \"n\": 1}"#),
            ("Cookie: flag; sid=abc123", "Cookie: flag; sid=***"),
            ("Cookie: Cookie: sid=abc123", "Cookie: Cookie: sid=***"),
            ("Cookie: a; b; Cookie: sid=abc123", "Cookie: a; b; Cookie: sid=***"),
            ("Cookie: a= Cookie: sid=abc123; b=x", "Cookie: a= Cookie: sid=***; b=***"),
            ("Cookie: a=1 Cookie: sid=abc123; b=x", "Cookie: a=*** Cookie: sid=***; b=***"),
            ("Cookie: a=1 Cookie: Cookie: sid=abc123", "Cookie: a=*** Cookie: Cookie: sid=***"),
            ("Cookie: a=1 (no cookie: x y); sid=abc123", "Cookie: a=*** (no cookie: x y); sid=***"),
            ("Set-Cookie: a=; Path=/ Set-Cookie: sid=abc123", "Set-Cookie: a=; Path=/ Set-Cookie: sid=***"),
            (r#"Cookie: name=John Smith; sid="abc 123""#, r#"Cookie: name=*** Smith; sid="***""#),
            ("Cookie: a=1\nnext=2", "Cookie: a=***\nnext=2"),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
    }

    #[test]
    fn a_long_line_of_backslashes_or_cookie_words_is_read_once() {
        for line in [
            format!("Cookie: a{}", "\\".repeat(200_000)),
            format!("Authorization: Digest a=b{}", "\\".repeat(200_000)),
            "cookie:".repeat(50_000),
            "cookie:a;".repeat(22_000),
            "cookie:=;".repeat(22_000),
            "cookie:= ".repeat(22_000),
            "set-cookie:=;".repeat(16_000),
        ] {
            let started = std::time::Instant::now();
            let _ = masked(&line);
            assert!(started.elapsed().as_secs() < 5, "{}... took {:?}", &line[..20], started.elapsed());
        }
    }

    #[test]
    fn the_password_on_a_programs_own_flag_is_masked() {
        for (line, expected) in [
            ("mysql -h db -u root -ptiger reads", "mysql -h db -u root -p*** reads"),
            ("+ mysqldump -p'two words' reads", "+ mysqldump -p'***' reads"),
            (r#"$ mariadb-dump.exe "-ptiger" reads"#, r#"$ mariadb-dump.exe "-p***" reads"#),
            ("sshpass -p tiger ssh -p 22 host", "sshpass -p *** ssh -p 22 host"),
            ("sshpass -e ssh -p 22 host", "sshpass -e ssh -p 22 host"),
            (
                "docker login -u ada -p tiger quay.io && docker run -p 8080:80 img",
                "docker login -u ada -p *** quay.io && docker run -p 8080:80 img",
            ),
            (r#"sh -c "podman login -p \"tiger x\" quay.io""#, r#"sh -c "podman login -p \"***\" quay.io""#),
        ] {
            assert_eq!(masked(line), expected, "{line}");
        }
        for line in [
            "mysql -p reads",
            "mysql -p\"$DB_PASS\" reads",
            "docker login -p <password>",
            "docker run -p 8080:80 mysql",
            "docker login quay.io; docker run -p 8080:80 img",
            "find /data/mysql -print",
            "mkdir -p out && ssh -p 22 login",
        ] {
            assert!(matches!(mask_secrets(line), Cow::Borrowed(_)), "{line} -> {}", masked(line));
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
