"""Credential resolution and response redaction helpers."""

from __future__ import annotations

import re
from bisect import bisect_left
from typing import Any, Mapping

REDACTED = "***"
CREDENTIAL_REFERENCE_PREFIX = "credential://"

_SECRET_KEY_PARTS = frozenset({
    "apikey",
    "api_key",
    "authorization",
    "auth",
    "bearer",
    "client_secret",
    "credential",
    "key",
    "password",
    "secret",
    "token",
})


# Run-together spellings such as "accesstoken" or "openaiapikey" are matched by
# their ending. Bare "key" and "auth" are left out on purpose: "monkey",
# "turnkey" and "oauth" are not secrets.
_SECRET_KEY_SUFFIXES = (
    "apikey",
    "credential",
    "password",
    "privatekey",
    "secret",
    "token",
)

_ACRONYM_BOUNDARY = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")

# Entries of a {"name": "OPENAI_API_KEY", "value": "..."} list (container env,
# CI variables) carry the secret under a neutral key.
_PAIR_NAME_KEYS = frozenset({"name", "key"})
_PAIR_VALUE_KEY = "value"


def is_secret_key(key: Any) -> bool:
    """Return whether a mapping key is likely to contain a secret value."""
    text = _CAMEL_BOUNDARY.sub(r"\1_\2", _ACRONYM_BOUNDARY.sub(r"\1_\2", str(key).strip()))
    normalized = text.lower().replace("-", "_").replace(".", "_")
    compact = normalized.replace("_", "")
    if normalized in _SECRET_KEY_PARTS or compact in _SECRET_KEY_PARTS:
        return True
    if compact.endswith(_SECRET_KEY_SUFFIXES):
        return True
    return any(part in normalized.split("_") for part in _SECRET_KEY_PARTS)


def _names_a_secret(mapping: dict[Any, Any]) -> bool:
    return any(
        str(key).lower() in _PAIR_NAME_KEYS and isinstance(item, str) and is_secret_key(item)
        for key, item in mapping.items()
    )


def redact_tree(value: Any, *, parent_key: Any = "") -> Any:
    """Recursively mask values under secret-like keys.

    The ``value`` of a name/value pair whose name is secret-like is masked too.
    """
    if is_secret_key(parent_key):
        return REDACTED
    if isinstance(value, dict):
        names_secret = _names_a_secret(value)
        return {
            key: REDACTED
            if names_secret and str(key).lower() == _PAIR_VALUE_KEY
            else redact_tree(item, parent_key=key)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_tree(item, parent_key=parent_key) for item in value]
    if isinstance(value, tuple):
        return [redact_tree(item, parent_key=parent_key) for item in value]
    return value


# Secrets that give themselves away by their shape, whatever name they sit
# under: PEM private keys, bearer headers, JSON web tokens and the prefixed
# keys of common providers (OpenAI, Anthropic, Stripe, GitHub, GitLab, Slack,
# AWS access key ids, Google, Hugging Face).
_SECRET_SHAPE_RE = re.compile(
    r"""
      -----BEGIN[ ][A-Z ]*PRIVATE[ ]KEY-----.*?(?:-----END[ ][A-Z ]*PRIVATE[ ]KEY-----|\Z)
    | \bBearer\s+[A-Za-z0-9._~+/=-]{8,}
    | \beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}
    | \b[sr]k[-_][A-Za-z0-9_-]{16,}
    | \bgh[pousr]_[A-Za-z0-9]{20,}
    | \bgithub_pat_[A-Za-z0-9_]{20,}
    | \bglpat-[A-Za-z0-9_-]{16,}
    | \bxox[abeprs]-[A-Za-z0-9-]{10,}
    | \bA[KS]IA[0-9A-Z]{16}\b
    | \bAIza[0-9A-Za-z_-]{30,}
    | \bhf_[A-Za-z0-9]{20,}
    """,
    re.VERBOSE | re.DOTALL,
)
# A value written right after a secret keyword: "--password hunter2",
# "--db-password=tiger", "DB_PASSWORD=tiger123", "Password=tiger123;",
# "spring.datasource.password=tiger", '"api_key": "..."'. The keyword is the
# last part of the name, so "token_count=5" and "tokens: 12" are not one. A
# value after a plain space counts only behind a command-line flag, and not
# when it is the next flag, so "token count 5" and "--no-password --verbose"
# stay as they are; a value without a letter or digit is no secret
# ("Unexpected token: '}'").
#
# Ordinary failure text stays readable. A keyword inside a path is a file name
# ("/etc/passwd: Permission denied"). "pwd" alone is the shell's working
# directory ("pwd: /home/user", "PWD=/data"); it names a password as a flag
# (--pwd), as the end of a longer name (DB_PWD, MYSQL_PWD) and as "Pwd=" with a
# value that is not a path (an ODBC connection string's "Uid=sa;Pwd=x;", R's
# PWD = "x").
_SECRET_KEYWORD = r"(?:password|passwd|secret|token|api[ _-]?key|access[_-]?key|secret[_-]?key|private[_-]?key)"
_KEYWORD_VALUE_RE = re.compile(
    rf"""
    (?<![A-Za-z0-9_./\\-])
    (
        --?(?:[A-Za-z0-9]+[_-])*(?:{_SECRET_KEYWORD}|pwd)(?:=|\s+(?!-))
      | (?:(?:[A-Za-z0-9]+[._-])*{_SECRET_KEYWORD}|(?:[A-Za-z0-9]+[._-])+pwd)["']?[ \t]*[=:][ \t]*
      | pwd["']?[ \t]*=[ \t]*(?!["']?(?:[/~\\]|\.\.?[/\\]|[A-Za-z]:[/\\]))
    )
    (
        "(?=[^"\n]*[A-Za-z0-9])[^"\n]+
      | '(?=[^'\n]*[A-Za-z0-9])[^'\n]+
      | (?=[^\s;&'"]*[A-Za-z0-9])[^\s;&'"]+
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
# A parser names what it did not expect: "unexpected token: ATG", "invalid
# token: 'EOF'". After the bare word "token" and a colon, a plain word (lower
# case, upper case or capitalised, quoted or not) is that word, not a token's
# value; a real token mixes cases or carries digits. A longer name
# (GITHUB_TOKEN: ..., access_token: ...) is always an assignment.
_TOKEN_COLON_RE = re.compile(r"""token["']?[ \t]*:[ \t]+""", re.IGNORECASE)
_PLAIN_WORD_RE = re.compile(r"""["']?(?:[A-Z]?[a-z]+|[A-Z]+)[.,:!?)\]]*""")
# A yes or no after any keyword says whether there is one: MySQL's "Access
# denied for user 'admin'@'host' (using password: YES)".
_NO_VALUE_RE = re.compile(r"""["']?(?:yes|no|true|false|none|null)[.,:!?)\]]*""", re.IGNORECASE)
# The payload of HTTP basic authentication is the user name and password,
# base64 encoded: short, so no other rule recognises it.
_BASIC_AUTH_RE = re.compile(r"""(\bAuthorization\s*[:=]\s*["']?Basic\s+)[A-Za-z0-9+/=._~-]+""", re.IGNORECASE)
# A password handed to a command on its own flag, which no keyword names:
# "curl -u user:password" (also --user, --user=, short flags run together
# such as -su, and a quoted value) and "sshpass -p password". Only these two
# commands are read, and only within one command of a pipeline, because -u
# and -p mean something else to most tools (samtools -u, bwa -p, mkdir -p,
# ssh -p 22). The user name stays; a quoted password is masked up to its
# closing quote.
#
# The command line is read the way a shell reads it: a backslash before a line
# break continues the command on the next line (the usual way to write a long
# curl call), and a separator inside quotes ("?db=n&id=1", "Accept: a; q=1")
# does not end the command. A quoted span ends on its own line, so a lone
# apostrophe in an error message ("can't") does not join the lines after it.
#
# Masking stays linear in the length of the text: no part of it is read again
# from each "curl" or "sshpass" in front of it.
_CURL_WORD_RE = re.compile(r"\bcurl\b")
# The inside of a double-quoted span, where a backslash escapes the next
# character; a single-quoted span has no escapes.
_DOUBLE_QUOTED = r'(?:[^"\\\n]|\\.)'
_COMMAND_TOKEN_RE = re.compile(rf"""\\(?:\r?\n|.)|'[^'\n]*'|"{_DOUBLE_QUOTED}*"|(?P<end>[\n|;&])""")
# Blanks between words, a backslash line continuation included.
_GAP = r"(?:[ \t]|\\\r?\n)"
# An unquoted shell word, which may hold quoted parts (alice:"pass word").
_SHELL_WORD = rf"""(?:[^\s"'\\]|\\.|"{_DOUBLE_QUOTED}*"|'[^'\n]*')+"""
# The user flag, the user name and its colon, then the password. Letters in
# front of the "u" are other short options run together with it; they exclude
# "u", so the first "u" is the flag and nothing is tried twice. A quoted value
# opens its quote before the user name and its password ends at that same
# quote, whatever other quote it holds; inside double quotes the user name
# may hold an escaped character ("al\"ice:pw").
_CURL_USER_RE = re.compile(
    rf"""\s(?:-[A-Za-tv-z]*u|--user)(?:=|{_GAP}*)"""
    rf"""(?:"(?:[^:"\\\n]|\\.)*:(?P<double>{_DOUBLE_QUOTED}+)"""
    r"""|'[^:'\n]*:(?P<single>[^'\n]+)"""
    rf"""|[^\s:"']*:(?P<bare>{_SHELL_WORD}))"""
)
# sshpass and the options it takes before -p, each read once, then -p and the
# password. Without a -p the match still takes the options, so a long run of
# them is not read again from the next "sshpass" among them.
_SSHPASS_RE = re.compile(
    rf"""\bsshpass(?:(?:\s|\\\r?\n)+-(?:[fdP]{_GAP}*\S+|[ehvV]\S*))*"""
    rf"""(?:(?:\s|\\\r?\n)+-p{_GAP}*"""
    rf"""(?:"(?P<double>{_DOUBLE_QUOTED}+)|'(?P<single>[^'\n]+)|(?P<bare>{_SHELL_WORD})))?"""
)
_PASSWORD_GROUPS = ("double", "single", "bare")
# scheme://, optional user info, host and path, optional query string. The
# scheme is bounded so a long dotted word is not rescanned from every dot.
_URL_RE = re.compile(r"""\b([A-Za-z][A-Za-z0-9+.-]{1,15}://)([^\s/?#@'"<>]*@)?([^\s?#'"<>]*)(\?[^\s#'"<>]*)?""")
# Query parameters that sign or authorise a URL besides those
# :func:`is_secret_key` knows: X-Amz-Signature, X-Goog-Signature, Azure's sig.
_SIGNATURE_PARTS = frozenset({"sig", "signature"})
# A long unbroken run of key-like characters is taken apart into its pieces
# (a UUID, or letters and digits between separators). A piece that reads as
# ordinary text is a word (camelCase included), an acronym or a number, each
# optionally numbered (chr12, R1); every camelCase hump must start with a
# capital, which keeps that match linear. What is left is mixed letters and
# digits, and enough of it side by side is taken for a key or a digest.
_OPAQUE_RUN_RE = re.compile(r"[A-Za-z0-9+/=_-]{24,}")
_OPAQUE_PIECE_RE = re.compile(
    r"(?<![A-Za-z0-9])[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}(?![A-Za-z0-9])|[A-Za-z0-9]+"
)
_PLAIN_PIECE_RE = re.compile(r"[A-Z]?[a-z]+(?:[A-Z][a-z]+)*[0-9]*|[A-Z]+[0-9]*|[0-9]+")
_OPAQUE_MIN_CHARS = 20


def _mask_url(match: re.Match[str]) -> str:
    scheme, user_info, location, query = match.groups()
    return f"{scheme}{f'{REDACTED}@' if user_info else ''}{location}{f'?{REDACTED}' if query else ''}"


def _signs_a_url(name: str) -> bool:
    return is_secret_key(name) or not _SIGNATURE_PARTS.isdisjoint(re.split(r"[-_.]", name.lower()))


def _mask_signed_url(match: re.Match[str]) -> str:
    """Mask the user info of a URL, and its whole query when a parameter signs or authorises it.

    A signed URL carries its credential in several parameters (signature,
    credential, security token), so the query goes as a whole; a plain query
    such as ``?db=nuccore&id=1`` is what a failing request is debugged with.
    """
    scheme, user_info, location, query = match.groups()
    signed = bool(query) and any(
        _signs_a_url(parameter.split("=", 1)[0]) for parameter in re.split(r"[&;]", query[1:]) if parameter
    )
    return f"{scheme}{f'{REDACTED}@' if user_info else ''}{location}{f'?{REDACTED}' if signed else query or ''}"


def _mask_secret_words(text: str) -> str:
    """Mask known token shapes, basic authentication, command passwords and values after a secret keyword."""
    text = _SECRET_SHAPE_RE.sub(REDACTED, text)
    text = _BASIC_AUTH_RE.sub(rf"\g<1>{REDACTED}", text)
    text = _mask_curl_passwords(text)
    text = _SSHPASS_RE.sub(_mask_sshpass_password, text)
    return _KEYWORD_VALUE_RE.sub(_mask_keyword_value, text)


def _mask_curl_passwords(text: str) -> str:
    """Mask the password of each user flag that follows "curl" in the same command."""
    curls = [match.start() for match in _CURL_WORD_RE.finditer(text)]
    if not curls:
        return text
    ends = [match.start() for match in _COMMAND_TOKEN_RE.finditer(text) if match.lastgroup == "end"]
    pieces: list[str] = []
    copied = position = 0
    while flag := _CURL_USER_RE.search(text, position):
        # The command holding the flag starts after the last separator in
        # front of the blank before the flag.
        separators_before = bisect_left(ends, flag.start())
        command_start = ends[separators_before - 1] + 1 if separators_before else 0
        first_curl = bisect_left(curls, command_start)
        if first_curl < len(curls) and curls[first_curl] < flag.start():
            start, end = _password_span(flag)
            pieces += (text[copied:start], REDACTED)
            copied = position = end
        else:
            # Not a flag of curl; one of curl's may still start inside it.
            position = flag.start() + 1
    pieces.append(text[copied:])
    return "".join(pieces)


def _password_span(match: re.Match[str]) -> tuple[int, int]:
    """Where the password of a curl or sshpass match is, or an empty span at its end."""
    for group in _PASSWORD_GROUPS:
        if match.group(group) is not None:
            return match.span(group)
    return match.end(), match.end()


def _mask_sshpass_password(match: re.Match[str]) -> str:
    start, end = _password_span(match)
    if start == end:
        return match.group(0)
    return f"{match.string[match.start():start]}{REDACTED}"


def _mask_keyword_value(match: re.Match[str]) -> str:
    name, value = match.groups()
    if _NO_VALUE_RE.fullmatch(value) or (_TOKEN_COLON_RE.fullmatch(name) and _PLAIN_WORD_RE.fullmatch(value)):
        return match.group(0)
    # A quoted value is masked up to its closing quote, which stays.
    quote = value[0] if value[0] in "\"'" else ""
    return f"{name}{quote}{REDACTED}"


def _mask_opaque_run(match: re.Match[str]) -> str:
    run = match.group(0)
    masked: list[str] = []
    copied = 0
    start = end = size = 0

    def mask_group() -> None:
        nonlocal copied
        if size >= _OPAQUE_MIN_CHARS:
            masked.append(run[copied:start] + REDACTED)
            copied = end

    for piece in _OPAQUE_PIECE_RE.finditer(run):
        text = piece.group(0)
        # A UUID names a run or a file; masking it would blank most paths.
        if "-" in text or _PLAIN_PIECE_RE.fullmatch(text):
            mask_group()
            size = 0
            continue
        if size == 0:
            start = piece.start()
        end = piece.end()
        size += len(text)
    mask_group()
    masked.append(run[copied:])
    return "".join(masked)


def redact_secret_text(text: str) -> str:
    """Mask what looks like a secret inside free text, by the value alone.

    :func:`redact_tree` only knows a secret by the name of its key. Text that
    is stored or shown without one (an error message quoting a command line, a
    node output on a port called ``text``) is masked here instead: known token
    shapes, the payload of basic authentication, a value written after a
    secret keyword (``--password hunter2``, ``DB_PASSWORD=tiger123``), the
    password of ``curl -u user:password`` and ``sshpass -p password``, the
    user info and the query string of a URL (where a signed URL keeps its
    signature), and long random-looking runs such as hex digests and base64
    keys. File paths, sample names, sequences and UUIDs are left alone; a
    random-looking part of a path is masked on its own.
    """
    text = _mask_secret_words(text)
    text = _URL_RE.sub(_mask_url, text)
    return _OPAQUE_RUN_RE.sub(_mask_opaque_run, text)


def redact_error_text(text: str) -> str:
    """Mask the secrets in a failure reason, and keep what the user acts on.

    A failure reason often quotes the command or the request that failed, so
    it gets the rules of :func:`redact_secret_text` that recognise a secret
    for certain: token shapes, basic authentication, a value after a secret
    keyword, the password given to curl or sshpass on its own flag, the user
    info of a URL and the query of a URL that a parameter signs or
    authorises. It does not get the guesses: a checksum in "expected
    <md5>, got <md5>", a plain query string, a hashed directory in a path or
    an image digest is what the user needs to act on the failure.
    """
    return _URL_RE.sub(_mask_signed_url, _mask_secret_words(text))


def merge_api_secrets(
    configured: Mapping[str, Any] | None,
    overrides: Mapping[str, Any] | None,
) -> dict[str, str]:
    """Merge configured and per-run secrets; per-run values take precedence."""
    merged: dict[str, str] = {}
    for source in (configured or {}, overrides or {}):
        for key, value in source.items():
            if value is None:
                continue
            merged[str(key)] = str(value)
    return merged


def credential_reference_key(value: Any) -> str:
    """Return the secret key from a credential:// reference, or an empty string."""
    text = str(value or "").strip()
    if not text.lower().startswith(CREDENTIAL_REFERENCE_PREFIX):
        return ""
    return text[len(CREDENTIAL_REFERENCE_PREFIX):].strip()


def resolve_secret_value(
    explicit: Any,
    context: Any,
    *fallback_keys: str,
    default: str = "",
) -> str:
    """Resolve a direct value, credential:// reference, or fallback context secret."""
    text = str(explicit or "").strip()
    reference_key = credential_reference_key(text)
    if reference_key:
        if context is not None and hasattr(context, "resolve_secret"):
            resolved = context.resolve_secret(reference_key)
            if resolved not in (None, ""):
                return str(resolved).strip()
        return default
    if text:
        return text
    if context is not None and hasattr(context, "resolve_secret"):
        for key in fallback_keys:
            resolved = context.resolve_secret(key)
            if resolved not in (None, ""):
                return str(resolved).strip()
    return default
