"""Credential resolution and response redaction helpers."""

from __future__ import annotations

import re
from bisect import bisect_left
from functools import lru_cache
from typing import Any, Iterable, Mapping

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
# AWS access key ids, Google, Hugging Face). The word boundary stands once in
# front of the prefixes, not in each of them: the match is the same and takes
# a sixth of the time, since a branch that starts with a letter is given up at
# once where the text has another one.
_SECRET_SHAPE_RE = re.compile(
    r"""
      -----BEGIN[ ][A-Z ]*PRIVATE[ ]KEY-----.*?(?:-----END[ ][A-Z ]*PRIVATE[ ]KEY-----|\Z)
    | \b(?:
          Bearer\s+[A-Za-z0-9._~+/=-]{8,}
        | eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}
        | [sr]k[-_][A-Za-z0-9_-]{16,}
        | gh[pousr]_[A-Za-z0-9]{20,}
        | github_pat_[A-Za-z0-9_]{20,}
        | glpat-[A-Za-z0-9_-]{16,}
        | xox[abeprs]-[A-Za-z0-9-]{10,}
        | A[KS]IA[0-9A-Z]{16}\b
        | AIza[0-9A-Za-z_-]{30,}
        | hf_[A-Za-z0-9]{20,}
      )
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
# PWD = "x"). A name may end in "password" or "passwd" without a separator
# (PGPASSWORD=x, DBPASSWD=x, userPassword: x); "pwd" may not, so OLDPWD=/home
# stays.
#
# A quoted value is read to its closing quote: a double-quoted one past an
# escaped quote ("it\"s"), a single-quoted one to the end of its shell word
# (_SINGLE_QUOTED), and so is a bare value that stands inside a quoted word
# ('--password=it'"'"'s').
_SECRET_KEYWORD = (
    r"(?:[A-Za-z0-9]*(?:password|passwd)|secret|token|api[ _-]?key|access[_-]?key|secret[_-]?key|private[_-]?key)"
)
# The inside of a double-quoted span, where a backslash escapes the next
# character; a single-quoted span has no escapes.
_DOUBLE_QUOTED = r'(?:[^"\\\n]|\\.)'
# An apostrophe inside a single-quoted shell word, as shlex.quote writes it
# ('"'"') or as written by hand ('\''): the quotes close, the apostrophe
# stands in double quotes or behind a backslash, and the quotes open again.
_QUOTE_BREAK = rf"""'(?:\\.|"{_DOUBLE_QUOTED}*")+'"""
# One character of a single-quoted shell word, up to the quote that ends the
# word. A password is read with it, so one holding an apostrophe is masked
# whole and not up to its first quote.
_SINGLE_QUOTED = rf"(?:[^'\n]|{_QUOTE_BREAK})"
# The two ways a secret is named: as an option, and as the name in front of
# "=" or ":". redact_argument_list reads single arguments with the same names.
_OPTION_NAME = rf"--?(?:[A-Za-z0-9]+[._-])*(?:{_SECRET_KEYWORD}|pwd)"
_ASSIGNED_NAME = (
    rf"""(?:(?:(?:[A-Za-z0-9]+[._-])*{_SECRET_KEYWORD}|(?:[A-Za-z0-9]+[._-])+pwd)["']?[ \t]*[=:][ \t]*"""
    r"""|pwd["']?[ \t]*=[ \t]*(?!["']?(?:[/~\\]|\.\.?[/\\]|[A-Za-z]:[/\\])))"""
)
_KEYWORD_VALUE_RE = re.compile(
    rf"""
    (?<![A-Za-z0-9_./\\-])
    (
        {_OPTION_NAME}(?:=|\s+(?!-))
      | {_ASSIGNED_NAME}
    )
    (
        "(?={_DOUBLE_QUOTED}*[A-Za-z0-9]){_DOUBLE_QUOTED}+
      | '(?:(?=[^'\n]*[A-Za-z0-9])|(?=[^'\n]*{_QUOTE_BREAK})){_SINGLE_QUOTED}+
      | (?=[^\s;&'"]*[A-Za-z0-9])[^\s;&'"]+(?:{_QUOTE_BREAK}{_SINGLE_QUOTED}*)?
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
# An option quoted together with its value as one word, as shlex.quote and
# the repr of an argument list write one whose value holds a blank:
# '--password=two words', "--token=it's". The value ends where the quoted word
# ends. A quoted word that begins NAME=value is not read this way: it may be a
# whole command ('PGPASSWORD=x psql -h db').
_QUOTED_OPTION_RE = re.compile(
    rf"""(?<![A-Za-z0-9_./\\-])(?:"""
    rf"""'(?P<single>{_OPTION_NAME}=)(?P<single_value>{_SINGLE_QUOTED}+)"""
    rf"""|"(?P<double>{_OPTION_NAME}=)(?P<double_value>{_DOUBLE_QUOTED}+))""",
    re.IGNORECASE,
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
# "curl -u user:password" (also --user, --user=, the proxy's -U and
# --proxy-user, short flags run together such as -su, and a quoted value) and
# "sshpass -p password". Only these two commands are read, and only within
# one command of a pipeline, because -u and -p mean something else to most
# tools (samtools -u, bwa -p, mkdir -p, ssh -p 22). The user name stays; a
# quoted password is masked up to the quote that ends its word.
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
_COMMAND_TOKEN_RE = re.compile(rf"""\\(?:\r?\n|.)|'[^'\n]*'|"{_DOUBLE_QUOTED}*"|(?P<end>[\n|;&])""")
# Blanks between words, a backslash line continuation included.
_GAP = r"(?:[ \t]|\\\r?\n)"
# An unquoted shell word, which may hold quoted parts (alice:"pass word").
_SHELL_WORD = rf"""(?:[^\s"'\\]|\\.|"{_DOUBLE_QUOTED}*"|'[^'\n]*')+"""
# The user flag, the user name and its colon, then the password. Letters in
# front of the "u" (or the proxy's "U") are other short options run together
# with it; they exclude both, so the first one is the flag and nothing is
# tried twice. A quoted value opens its quote before the user name and its
# password ends where that quoted word ends, whatever other quote it holds;
# inside double quotes the user name may hold an escaped character
# ("al\"ice:pw"). The long flag is followed by "=" or a blank, so
# --user-agent=x:y is not one.
_CURL_SHORT_USER = r"-[A-TV-Za-tv-z]*[uU]"
_CURL_LONG_USER = r"--(?:proxy-)?user"
_CURL_USER_RE = re.compile(
    rf"""\s(?:(?:{_CURL_SHORT_USER}(?:=|{_GAP}*)|{_CURL_LONG_USER}(?:=|{_GAP}+))"""
    rf"""(?:"(?:[^:"\\\n]|\\.)*:(?P<double>{_DOUBLE_QUOTED}+)"""
    rf"""|'(?:[^:'\n]|{_QUOTE_BREAK})*:(?P<single>{_SINGLE_QUOTED}+)"""
    rf"""|[^\s:"']*:(?P<bare>{_SHELL_WORD}))"""
    # The flag quoted together with its value as one word ('-ualice:two words').
    rf"""|'(?:{_CURL_SHORT_USER}|{_CURL_LONG_USER}=)(?:[^:'\n]|{_QUOTE_BREAK})*:(?P<quoted>{_SINGLE_QUOTED}+))"""
)
# sshpass and the options it takes before -p, each read once, then -p and the
# password. Without a -p the match still takes the options, so a long run of
# them is not read again from the next "sshpass" among them.
_SSHPASS_RE = re.compile(
    rf"""\bsshpass(?:(?:\s|\\\r?\n)+-(?:[fdP]{_GAP}*\S+|[ehvV]\S*))*"""
    rf"""(?:(?:\s|\\\r?\n)+(?:-p{_GAP}*"""
    rf"""(?:"(?P<double>{_DOUBLE_QUOTED}+)|'(?P<single>{_SINGLE_QUOTED}+)|(?P<bare>{_SHELL_WORD}))"""
    rf"""|'-p(?P<quoted>{_SINGLE_QUOTED}+)))?"""
)
_PASSWORD_GROUPS = ("double", "single", "bare", "quoted")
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


# The same few parameter names come back in every URL of a long command.
@lru_cache(maxsize=256)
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
    text = _QUOTED_OPTION_RE.sub(_mask_quoted_option, text)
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


def _is_no_secret(name: str, value: str) -> bool:
    """Whether the word after a secret's name says something else: a yes or no, or what a parser met after "token:"."""
    return bool(
        _NO_VALUE_RE.fullmatch(value) or (_TOKEN_COLON_RE.fullmatch(name) and _PLAIN_WORD_RE.fullmatch(value))
    )


def _mask_quoted_option(match: re.Match[str]) -> str:
    quote = "'" if match.group("single") else '"'
    name = match.group("single") or match.group("double")
    value = match.group("single_value") or match.group("double_value")
    return f"{quote}{name}{REDACTED}" if _is_secret_value(value, name) else match.group(0)


def _mask_keyword_value(match: re.Match[str]) -> str:
    name, value = match.groups()
    if _is_no_secret(name, value):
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


# A command given as an argument list is masked argument by argument, before
# anything quotes it: where a value ends is then known, whatever characters a
# password holds. The names and flags are those of the text rules above.
# The curl rule knows its command by the word "curl" (_CURL_WORD_RE), as in a
# text; sshpass is the argument that names the program.
_SSHPASS_PROGRAM_RE = re.compile(r"(?:\A|[/\\])sshpass(?:\.exe)?\Z", re.IGNORECASE)
_CURL_USER_ARGUMENT_RE = re.compile(rf"({_CURL_LONG_USER}(?:=|\Z)|{_CURL_SHORT_USER})(.*)", re.DOTALL)
_SECRET_OPTION_RE = re.compile(_OPTION_NAME, re.IGNORECASE)
# NAME=value and "Name: value", also as the value of another option
# (--env=PGPASSWORD=x).
_SECRET_ASSIGNMENT_RE = re.compile(
    rf"((?:--?[A-Za-z][A-Za-z0-9_.-]*=)?(?:{_OPTION_NAME}=|{_ASSIGNED_NAME}))(.+)", re.IGNORECASE | re.DOTALL
)
# The separators of a list of NAME=value pairs given as one argument, each in
# a group so that splitting keeps them.
_PAIR_SEPARATORS = (re.compile("(&)"), re.compile("(;)"), re.compile(r"(\s+)"))
# What stands after a secret option is its value unless it reads as the next
# option ("--no-password --verbose", "--use-token -v").
_OPTION_SHAPED_RE = re.compile(r"--[A-Za-z][A-Za-z0-9_.-]*(?:=.*)?|-[A-Za-z]", re.DOTALL)
# Programs that the password reaches on a flag no keyword names, the program
# matched by its base name (also behind a path and env NAME=value): the
# MySQL and MariaDB clients take it attached to -p (a bare -p prompts for it,
# -P is the port); docker login, podman login and az login take it after -p.
_MYSQL_PROGRAM_RE = re.compile(
    r"(?:\A|[/\\])(?:mysql|mysqldump|mysqladmin|mysqlimport|mariadb|mariadb-dump)(?:\.exe)?\Z", re.IGNORECASE
)
_LOGIN_PROGRAM_RE = re.compile(r"(?:\A|[/\\])(?:docker|podman|az)(?:\.exe|\.cmd)?\Z", re.IGNORECASE)
_ATTACHED_P_RE = re.compile(r"-p(?=.)", re.DOTALL)
# What stands after -c is a script, not one value, when a shell or Python
# runs it (bash -c, sh -lc, python -c): one that begins "PGPASSWORD=x psql
# ..." keeps the rest of its text. That holds while every argument since the
# program has been one of its options (a shell's -o takes a value:
# bash -o pipefail -c). To other programs -c is an ordinary flag (wget -c,
# pg_dump -c, git -c name=value), and the next argument is read like any other.
_SCRIPT_PROGRAM_RE = re.compile(
    r"(?:\A|[/\\])(?:(?P<shell>(?:ba|da|z|k|a)?sh)|python[0-9.]*)(?:\.exe)?\Z", re.IGNORECASE
)
_SCRIPT_OPTION_RE = re.compile(r"-[A-Za-z]*c")
_SHELL_VALUE_OPTION_RE = re.compile(r"-[A-Za-z]*[oO]")
# A URL that is an argument, or the value attached to an option or a name
# (--index-url=URL, DATABASE_URL=URL, --env=DATABASE_URL=URL, -xURL).
_URL_ARGUMENT_RE = re.compile(r"((?:(?:[^=\s]*=){1,2}|-[A-Za-z])?[A-Za-z][A-Za-z0-9+.-]{1,15}://)(.*)", re.DOTALL)
_AUTHORITY_END_RE = re.compile(r"[/?#]")


def redact_argument_list(arguments: Iterable[object], *, text_rules: bool = True) -> list[str]:
    """Mask the secrets in a command given as an argument list; one masked argument for each one given.

    Each argument is read as the program gets it, so a value is masked up to
    the end of its argument whatever it holds (a quote, a blank, a line
    break): the password of ``user:password`` after curl's ``-u``, ``--user``,
    ``-U`` and ``--proxy-user``, separate or attached (``-uuser:password``,
    ``--user=user:password``); the argument after sshpass's ``-p`` and what
    is attached to it; the argument after an option that names a secret
    (``--password``, ``--db-password``, ``--token``, ``--api-key``) and what
    follows its ``=``; the value of an argument that is ``NAME=value`` or
    ``Name: value`` with a secret's name (``PGPASSWORD=x``, ``X-Api-Key: x``);
    the password attached to ``-p`` of the MySQL and MariaDB clients
    (``mysql -px``) and the argument after ``-p`` of ``docker login``,
    ``podman login`` and ``az login``; and the user info of a URL argument.
    Everything :func:`redact_error_text` recognises inside one argument (an
    authorization header, a token, a signed URL) is masked as well. The
    argument after ``-c`` of a shell or Python (``bash -c``, ``python -c``)
    is a script, read with those text rules and the URL rule only. Quote the
    result for display afterwards, never before. A caller that reads the
    arguments with the text rules itself (``display_command``) turns them off
    here.
    """
    shown: list[str] = []
    after_curl = after_mysql = after_login = False
    login_program = False
    sshpass_options = False
    # "shell" or "python" while every argument since such a program has been one of its options.
    script_options = ""
    expected = ""
    for argument in map(str, arguments):
        value_of, expected = expected, ""
        curl_flags, after_curl = after_curl, after_curl or bool(_CURL_WORD_RE.search(argument))
        opens_script = bool(script_options) and not value_of and bool(_SCRIPT_OPTION_RE.fullmatch(argument))
        if script_program := _SCRIPT_PROGRAM_RE.search(argument):
            script_options = "shell" if script_program.group("shell") else "python"
        elif value_of != "shell option" and (value_of or not argument.startswith("-")):
            script_options = ""
        elif script_options == "shell" and not value_of and _SHELL_VALUE_OPTION_RE.fullmatch(argument):
            expected = "shell option"
        if value_of == "user":
            shown.append(_mask_user_password(argument))
            continue
        if value_of == "password" and argument:
            shown.append(REDACTED)
            continue
        if value_of == "secret" and _is_secret_value(argument):
            shown.append(REDACTED)
            continue
        if sshpass_options and not value_of:
            # sshpass's own options; the first other word is the command it runs.
            if argument.startswith("-"):
                argument, expected = _mask_sshpass_option(argument)
                shown.append(argument)
                continue
            sshpass_options = False
        if _SSHPASS_PROGRAM_RE.search(argument):
            sshpass_options = True
        after_mysql = after_mysql or bool(_MYSQL_PROGRAM_RE.search(argument))
        if _LOGIN_PROGRAM_RE.search(argument):
            login_program = True
        elif login_program and argument == "login":
            after_login = True
        if not value_of and (after_mysql or after_login) and _ATTACHED_P_RE.match(argument):
            shown.append(f"-p{REDACTED}")
            continue
        if not value_of and after_login and argument == "-p":
            expected = "password"
            shown.append(argument)
            continue
        if curl_flags and (user_flag := _CURL_USER_ARGUMENT_RE.fullmatch(argument)):
            flag, user = user_flag.groups()
            expected = "" if user else "user"
            shown.append(flag + _mask_user_password(user))
            continue
        if _SECRET_OPTION_RE.fullmatch(argument):
            expected = "secret"
        elif opens_script:
            expected = "script"
        elif value_of == "script":
            # A URL is one whole argument, so this cannot cut a script.
            argument = _mask_url_user_info(argument)
        else:
            masked = _mask_secret_pair(argument)
            if masked != argument:
                shown.append(masked)
                continue
            argument = _mask_url_user_info(_mask_secret_pairs(argument))
        shown.append(redact_error_text(argument) if text_rules else argument)
    return shown


def _mask_user_password(user: str) -> str:
    """Mask what follows the first colon of curl's ``user:password``."""
    name, colon, password = user.partition(":")
    return f"{name}:{REDACTED}" if password else user


def _mask_sshpass_option(option: str) -> tuple[str, str]:
    """One option argument of sshpass with its password masked, and what the next argument is.

    Options may run together (``-vp``); ``-p``, ``-f``, ``-d`` and ``-P`` take
    what follows them in the argument, or else the next argument.
    """
    for position, letter in enumerate(option[1:], start=2):
        if letter == "p":
            return (f"{option[:position]}{REDACTED}", "") if option[position:] else (option, "password")
        if letter in "fdP":
            return option, "" if option[position:] else "value"
    return option, ""


def _is_secret_value(value: str, name: str = "") -> bool:
    """Whether an argument, or the rest of one, is the value of the secret named in front of it.

    The whole value is read for a yes or no (``--use-token=true``), so a
    passphrase that begins with one (``no Kq8Wj5``) is a secret; only a
    parser's ``token: word`` is read by its first word.
    """
    words = value.split(None, 1)
    if not words or _NO_VALUE_RE.fullmatch(value.strip()):
        return False
    if _TOKEN_COLON_RE.fullmatch(name) and _PLAIN_WORD_RE.fullmatch(words[0]):
        return False
    return bool(name) or not _OPTION_SHAPED_RE.fullmatch(value)


def _mask_secret_pairs(argument: str) -> str:
    """Mask the secret values of an argument that is a list of NAME=value pairs.

    Form data (``user=a&password=x``), a connection string
    (``Server=db;Pwd=x;``) and ``host=db password=x``: a value ends at the
    separator of the list, whatever else it holds.
    """
    if "=" not in argument:
        return argument
    for separator in _PAIR_SEPARATORS:
        parts = separator.split(argument)
        if len(parts) > 1 and all("=" in pair for pair in parts[::2] if pair):
            return "".join(_mask_secret_pair(part) for part in parts)
    return argument


def _mask_secret_pair(pair: str) -> str:
    """Mask the value of ``NAME=value`` or ``Name: value`` when the name is a secret's."""
    assignment = _SECRET_ASSIGNMENT_RE.fullmatch(pair)
    if assignment and _is_secret_value(assignment.group(2), assignment.group(1)):
        return assignment.group(1) + REDACTED
    return pair


def _mask_url_user_info(argument: str) -> str:
    """Mask the user info of an argument that is a URL, found the way a URL is parsed.

    The text rule stops at a quote, a blank or a bracket. Here the user info
    ends at the last "@" of the authority, whatever stands before it. A "/",
    "?" or "#" ends the authority unless what it leaves is ``name:word`` with
    a word that is no port number: then the password holds that character,
    and the user info ends at the last "@" of the argument.
    """
    match = _URL_ARGUMENT_RE.fullmatch(argument)
    if match is None:
        return argument
    scheme, rest = match.groups()
    end = _AUTHORITY_END_RE.search(rest)
    authority = rest[: end.start()] if end else rest
    at = authority.rfind("@")
    if at < 0:
        _, colon, port = authority.partition(":")
        if not colon or not port or port.isdigit() or authority.startswith("["):
            return argument
        at = rest.rfind("@")
        if at < 0:
            return argument
    return f"{scheme}{REDACTED}@{rest[at + 1:]}"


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
