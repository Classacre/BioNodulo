# Copied from bionodulo/core/credentials.py by mcp/scripts/vendor_masking.py. Do not edit: change the source and copy again.
"""Credential resolution and response redaction helpers."""

from __future__ import annotations

import json
import re
from bisect import bisect_left, bisect_right
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Iterable, Mapping, NamedTuple
from urllib.parse import unquote

from .secret_keys import (
    COUNT_NAME_ENDINGS,
    KEY_DATA_FOLLOWERS,
    KEY_DATA_WORDS,
    KEY_OWNER_WORDS,
    MEMBER_LIST_NAMES,
    ORDINARY_PLURALS,
    PASS_COUNT_WORDS,
    SECRET_KEY_ENDINGS,
    SECRET_KEY_PLURAL_WORDS,
    SECRET_KEY_WORDS,
    SECRET_KIND_FOLLOWERS,
    SECRET_TEXT_KEYWORD,
    STORED_SECRET_NAME_PARAMETERS,
    STORED_SECRET_NAME_PATTERN,
    TOKEN_COUNT_WORDS,
    TOKEN_CREDENTIAL_WORDS,
    TOKENS_COUNT_WORDS,
    URL_SIGNATURE_PARTS,
)

REDACTED = "***"
CREDENTIAL_REFERENCE_PREFIX = "credential://"

# The rule is published through the contract, which the editor's copy
# (web/src/utils/redaction.ts) is tested against.
_SECRET_KEY_WORDS = frozenset(SECRET_KEY_WORDS)
_SECRET_WORDS = _SECRET_KEY_WORDS | frozenset(SECRET_KEY_PLURAL_WORDS)
_COUNT_NAME_ENDINGS = frozenset(COUNT_NAME_ENDINGS)
_ORDINARY_PLURALS = frozenset(ORDINARY_PLURALS)
_PASS_COUNT_WORDS = frozenset(PASS_COUNT_WORDS)
_TOKEN_COUNT_WORDS = frozenset(TOKEN_COUNT_WORDS)
_TOKENS_COUNT_WORDS = _TOKEN_COUNT_WORDS | frozenset(TOKENS_COUNT_WORDS)
_CREDENTIAL_KEY_WORDS = _SECRET_KEY_WORDS - {"token"}
_TOKEN_CREDENTIAL_WORDS = (
    _CREDENTIAL_KEY_WORDS | {word + "s" for word in _CREDENTIAL_KEY_WORDS} | frozenset(TOKEN_CREDENTIAL_WORDS)
)
_KEY_OWNER_WORDS = frozenset(KEY_OWNER_WORDS)
_KEY_DATA_WORDS = frozenset(KEY_DATA_WORDS)
_KEY_DATA_FOLLOWERS = frozenset(KEY_DATA_FOLLOWERS)
_SECRET_KIND_FOLLOWERS = frozenset(SECRET_KIND_FOLLOWERS)
_MEMBER_LIST_WORDS = tuple(tuple(name.split("_")) for name in MEMBER_LIST_NAMES)
_STORED_SECRET_NAME_PARAMETERS = {
    node_type: frozenset(names) for node_type, names in STORED_SECRET_NAME_PARAMETERS.items()
}
_STORED_SECRET_NAME_RE = re.compile(STORED_SECRET_NAME_PATTERN)
_SECRET_ENDINGS = tuple(
    ending + plural
    for ending in (*SECRET_KEY_ENDINGS, *(owner + "key" for owner in KEY_OWNER_WORDS))
    for plural in ("", "s")
)
_TOKEN_WORDS = frozenset({"token", "tokens"})
_NON_TOKEN_ENDINGS = tuple(ending for ending in _SECRET_ENDINGS if ending not in _TOKEN_WORDS)
_RUN_TOGETHER_TOKEN_COUNTS = frozenset(
    spelling
    for token, counts in (("token", _TOKEN_COUNT_WORDS), ("tokens", _TOKENS_COUNT_WORDS))
    for count in counts
    for spelling in (count + token, token + count)
)

_ACRONYM_BOUNDARY = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")
_WORD_BREAK = re.compile(r"[^a-z0-9]+")

# Entries of a {"name": "OPENAI_API_KEY", "value": "..."} list (container env,
# CI variables) carry the secret under a neutral key.
_PAIR_NAME_KEYS = frozenset({"name", "key"})
_PAIR_VALUE_KEY = "value"


def _name_words(name: Any) -> list[str]:
    """The lower-case words of a name written in snake, kebab, dotted, spaced or camel case."""
    text = _CAMEL_BOUNDARY.sub(r"\1_\2", _ACRONYM_BOUNDARY.sub(r"\1_\2", str(name).strip()))
    return [word for word in _WORD_BREAK.split(text.lower()) if word]


def is_pass_name(name: Any, *, bare: bool = True) -> bool:
    """Whether a name ends in the word "pass" the way a password's name does.

    ``bare`` says whether the name "pass" alone counts: it does as a key of a
    JSON or YAML file, not in free text, where "tests pass: 12" and a VCF's
    "PASS" are not passwords.
    """
    return _ends_in_pass(_name_words(name), bare)


def _ends_in_pass(words: list[str], bare: bool) -> bool:
    if not words or words[-1] != "pass":
        return False
    return bare if len(words) == 1 else words[-2] not in _PASS_COUNT_WORDS


def is_secret_key(key: Any) -> bool:
    """Return whether a mapping key is likely to contain a secret value.

    The rule is spelt out in :mod:`bionodulo.contract.secret_keys`. A count
    (``max_tokens``, ``key_count``) is not a secret; an access, refresh or API
    token is, and so are plural names (``api_keys``, ``credentials``), a
    provider's keys (``aws_keys``) and a password called ``pass``. A key that
    selects a column (``sort_key``, ``key_col``) is not.
    """
    name = str(key)
    return _is_secret_name(name) if len(name) <= _REMEMBERED_NAME_LENGTH else _is_secret_name.__wrapped__(name)


# The objects of a log repeat the same few names in every row, and reading one is most of the time an object takes.
_REMEMBERED_NAME_LENGTH = 100


@lru_cache(maxsize=4096)
def _is_secret_name(name: str) -> bool:
    words = _name_words(name)
    if not words:
        return False
    if len(words) > 1 and words[-1] in _COUNT_NAME_ENDINGS:
        return False
    if len(words) == 1 and words[0] in _ORDINARY_PLURALS:
        return False
    if _ends_in_pass(words, True):
        return True
    compact = "".join(words)
    if _is_token_count(words, compact):
        return False
    if "_".join(words) in _SECRET_KEY_WORDS or compact in _SECRET_KEY_WORDS:
        return True
    if compact.endswith(_SECRET_ENDINGS) or any(
        word in _SECRET_WORDS
        and not (_is_data_key(words, index) if word == "key" else _is_secret_kind(words, index))
        for index, word in enumerate(words)
    ):
        return True
    # An owner word before "keys" or "tokens" inside the name: access_keys_file, refresh_tokens_used.
    return any(
        "".join(words[: index + 1]).endswith(_SECRET_ENDINGS)
        for index, word in enumerate(words[:-1])
        if index and word in _ORDINARY_PLURALS
    )


def _is_data_key(words: list[str], index: int) -> bool:
    """Whether the word ``key`` at ``index`` names a column, a field or a name (``sort_key``, ``key_col``)."""
    before = words[index - 1] if index else ""
    after = words[index + 1] if index + 1 < len(words) else ""
    if before not in _KEY_DATA_WORDS and after not in _KEY_DATA_FOLLOWERS:
        return False
    return not any(word in _KEY_OWNER_WORDS or word.endswith(_SECRET_ENDINGS) for word in words)


def _is_secret_kind(words: list[str], index: int) -> bool:
    """Whether the secret word at ``index`` names a kind of secret or a stored secret's name (``auth_mode``).

    A key (``apikey_name``, ``passkey_type``) is read by rule 7 alone, as ``key`` is.
    """
    if words[index].endswith(("key", "keys")) or index + 1 >= len(words) or words[index + 1] not in _SECRET_KIND_FOLLOWERS:
        return False
    return not any(_ends_like_a_secret(word) for other, word in enumerate(words) if other != index)


def _is_token_count(words: list[str], compact: str) -> bool:
    """Whether the words name a count of tokens (``max_tokens``), not a token (``refresh_token_used``)."""
    if len(words) == 1:
        return compact in _RUN_TOGETHER_TOKEN_COUNTS
    present = frozenset(words)
    if present & _TOKEN_CREDENTIAL_WORDS or any(_ends_like_a_secret(word) for word in present):
        return False
    if compact.endswith(_NON_TOKEN_ENDINGS):
        return False
    if any(_ends_in_pass(words[: index + 1], True) for index, word in enumerate(words) if word == "pass"):
        return False
    if "token" in present:
        return bool(present & _TOKEN_COUNT_WORDS)
    return "tokens" in present and bool(present & _TOKENS_COUNT_WORDS)


def _ends_like_a_secret(word: str) -> bool:
    """Whether one word is a run-together secret (``privatekey``, ``accesstokens``), not ``token`` or ``maxtokens``."""
    return word not in _TOKEN_WORDS and word not in _RUN_TOGETHER_TOKEN_COUNTS and word.endswith(_SECRET_ENDINGS)


def _names_a_secret(mapping: dict[Any, Any]) -> bool:
    return any(
        str(key).lower() in _PAIR_NAME_KEYS and isinstance(item, str) and is_secret_key(item)
        for key, item in mapping.items()
    )


def holds_members(key: Any) -> bool:
    """Whether a name holds name-value members (``headers``, ``query_params``): contract rule 9."""
    name = str(key)
    return _holds_members(name) if len(name) <= _REMEMBERED_NAME_LENGTH else _holds_members.__wrapped__(name)


@lru_cache(maxsize=4096)
def _holds_members(name: str) -> bool:
    words = tuple(_name_words(name))
    return any(words[-len(ending):] == ending for ending in _MEMBER_LIST_WORDS)


# The name of a member in text that is not JSON: "Authorization: Bearer x",
# "api_key=x&q=1", "?key=x". A name starts the text or follows a separator.
_MEMBER_NAME_RE = re.compile(r"""(?:^|[\s,;&?{\[(])["']?([A-Za-z0-9_.\-]+)["']?[ \t]*[:=]""")
_JSON_CONTAINER_RE = re.compile(r"\s*[\[{]")
# JSON nested deeper than this is read as plain text: the walks over a parsed
# value are recursive, and a log may hold any number of brackets. The brackets
# of a JSON text and of the JSON texts inside it count together.
_JSON_MAX_DEPTH = 100
_TOO_DEEP = object()


def parse_json_container(text: str) -> dict[str, Any] | list[Any] | None:
    """The object or array a text is the JSON of, or None for any other text and for JSON nested too deep to walk."""
    parsed = _read_json_container(text, None)
    return None if parsed is _TOO_DEEP else parsed


def _read_json_container(text: str, levels: int | None) -> Any:
    """:func:`parse_json_container`, but ``_TOO_DEEP`` for JSON that needs more than ``levels`` (see :func:`redact_tree`)."""
    if not _JSON_CONTAINER_RE.match(text):
        return None
    try:
        parsed = json.loads(text)
    except ValueError:
        return None
    except RecursionError:
        return _TOO_DEEP
    depth = _JSON_MAX_DEPTH if levels is None else levels
    may_be_deep = text.count("[") + text.count("{") > depth
    return _TOO_DEEP if may_be_deep and _is_nested_deeper(parsed, depth) else parsed


def _is_nested_deeper(value: Any, depth: int) -> bool:
    level = [value]
    for _ in range(depth):
        level = [
            item for container in level
            for item in (container.values() if isinstance(container, dict) else container)
            if isinstance(item, (dict, list))
        ]
        if not level:
            return False
    return True


def read_every_member(text: str) -> Any:
    """A JSON text read with every member of its objects, or None when no object in it names a member twice.

    ``json.loads`` keeps the last member of a name only, so nothing would look
    at the one in front of it. An object that names a member twice is read as
    a list with one object for each member, which also holds the first name of
    the object that makes its ``value`` a secret. ``text`` is one that
    :func:`parse_json_container` reads.
    """
    named_twice = False

    def members(pairs: list[tuple[str, Any]]) -> Any:
        nonlocal named_twice
        read = dict(pairs)
        if len(read) == len(pairs):
            return read
        named_twice = True
        name = next(({key: item} for key, item in pairs if _names_a_secret({key: item})), {})
        return [{**name, key: item} for key, item in pairs]

    every = json.loads(text, object_pairs_hook=members)
    return every if named_twice else None


def _redact_member_text(text: str, keep_empty: bool, levels: int | None) -> str:
    """Headers or query parameters written as text, with their secret members masked (contract rule 9)."""
    parsed = _read_json_container(text, levels)
    if parsed is _TOO_DEEP and levels is not None:
        return REDACTED
    if parsed is None or parsed is _TOO_DEEP:
        names_a_secret = any(is_secret_key(match.group(1)) for match in _MEMBER_NAME_RE.finditer(text))
        return REDACTED if names_a_secret else text
    depth = _JSON_MAX_DEPTH if levels is None else levels
    every = read_every_member(text)
    if every is not None:
        return text if redact_tree(every, keep_empty=keep_empty, levels=depth) == every else REDACTED
    masked = redact_tree(parsed, keep_empty=keep_empty, levels=depth)
    return text if masked == parsed else json.dumps(masked, ensure_ascii=False)


def _below(levels: int | None) -> int | None:
    """The levels left for what stands inside a bracket."""
    return None if levels is None else levels - 1


def _stored_secret_names(node: dict[Any, Any]) -> frozenset[str]:
    """The parameters of a workflow node that hold a stored secret's name (contract rule 10)."""
    node_type = node.get("type")
    if not isinstance(node_type, str) or not isinstance(node.get("params"), dict):
        return frozenset()
    return _STORED_SECRET_NAME_PARAMETERS.get(node_type, frozenset())


def _is_stored_secret_name(value: Any) -> bool:
    return value == "" or (isinstance(value, str) and _STORED_SECRET_NAME_RE.fullmatch(value) is not None)


def redact_tree(
    value: Any, *, parent_key: Any = "", keep_empty: bool = False, schema_keys: frozenset[str] = frozenset(),
    levels: int | None = None,
) -> Any:
    """Recursively mask values under secret-like keys.

    The ``value`` of a name/value pair whose name is secret-like is masked too.
    A true or false stays: it says whether there is a secret, as a switch named
    ``inherit_secrets`` or ``pass`` does, and is none itself. The secret
    members of headers and query parameters are masked one by one, and a
    node's parameter that names a stored secret shows that name (contract
    rules 9 and 10).

    ``keep_empty`` shows an empty string or None under a secret name, so a
    reader can tell a secret that is set from one that is not. A value under a
    key of ``schema_keys`` (the catalogue schema a workflow node carries as
    ``node_info``) is a description of parameters, not their values, and is
    left as it is.

    ``levels`` is given by a walk below a JSON text only: how many brackets
    deep a JSON text found there may still be. One that needs more reads
    ``***`` as a whole, so the walks end however texts are put inside texts.
    Without it a text may use all of ``_JSON_MAX_DEPTH``, and a deeper one is
    ordinary data (a clustering tree) and read as plain text.
    """
    if is_secret_key(parent_key) and not isinstance(value, bool):
        return value if keep_empty and value in ("", None) else REDACTED
    if isinstance(value, str):
        return _redact_member_text(value, keep_empty, levels) if value and holds_members(parent_key) else value
    left = _below(levels)
    if isinstance(value, dict):
        names_secret = _names_a_secret(value)
        stored_names = _stored_secret_names(value)
        masked: dict[Any, Any] = {}
        for key, item in value.items():
            if names_secret and str(key).lower() == _PAIR_VALUE_KEY:
                masked[key] = REDACTED
            elif key in schema_keys:
                masked[key] = item
            elif stored_names and key == "params":
                masked[key] = {
                    name: param if name in stored_names and _is_stored_secret_name(param)
                    else redact_tree(
                        param, parent_key=name, keep_empty=keep_empty, schema_keys=schema_keys, levels=_below(left)
                    )
                    for name, param in item.items()
                }
            else:
                masked[key] = redact_tree(
                    item, parent_key=key, keep_empty=keep_empty, schema_keys=schema_keys, levels=left
                )
        return masked
    if isinstance(value, (list, tuple)):
        return [
            redact_tree(item, parent_key=parent_key, keep_empty=keep_empty, schema_keys=schema_keys, levels=left)
            for item in value
        ]
    return value


# A text that holds no secret whatever the rules are: one word shorter than any token known by its shape, or no letter
# and no digit (and no brackets that may be nested too deep to read). Most texts of a JSON object are, and the rules
# take their time over each.
_NOTHING_TO_HIDE_RE = re.compile(r"[\w.-]{0,14}|[^\w\[{]*|[^\w\[\]{}]*[\[{][^\w\[\]{}]*")


def redact_value_text(text: str, *, levels: int | None = None) -> str:
    """A text value as a reader without the right to its credentials sees it.

    The name rule (:func:`redact_tree`) knows a secret by the name of its
    parameter. A credential inside an ordinary value (a URL's user info or
    signed query, a request body, a shell command) is masked here by the text
    itself: JSON of an object or array member by member, any other text by
    :func:`redact_error_text`, so a checksum and a plain query stay readable.
    Of a JSON object inside such a text, or a Python dictionary, only a
    name/value pair is read as well: the text rule knows ``"api_key": "x"`` by
    itself, and ``{"key": "gene_id"}`` in a script is data.
    JSON that names a member twice reads ``***`` as a whole when anything in it
    is a credential: written anew it would lose a member. A text without a
    credential is returned as it is, its formatting included, and masking a
    masked text changes nothing. ``levels`` is that of :func:`redact_tree`.
    """
    return _masked_value_text(text, levels, every_member=False)


def _masked_value_text(text: str, levels: int | None, *, every_member: bool) -> str:
    """:func:`redact_value_text`; ``every_member`` says that a printed object in it is read by the name rule in full."""
    if _NOTHING_TO_HIDE_RE.fullmatch(text):
        return text
    parsed = _read_json_container(text, levels)
    if parsed is _TOO_DEEP and levels is not None:
        return REDACTED
    if parsed is None or parsed is _TOO_DEEP:
        shown = _mask_json_inside(text, _mask_pairs_of_json)
        # A text that comes back as it was has been read by the text rule there, which found nothing in it.
        if shown != text or "{" not in text:
            shown = redact_error_text(shown)
        # The printed objects last: what is hidden there comes on top of what the other rules hide, and takes nothing
        # from them.
        return _mask_printed(shown, every_member)
    depth = _JSON_MAX_DEPTH if levels is None else levels
    every = read_every_member(text)
    masked = redact_value_tree(redact_tree(parsed if every is None else every, keep_empty=True, levels=depth), levels=depth)
    if every is not None:
        return text if masked == every and redact_error_text(text) == text else REDACTED
    return text if masked == parsed else json.dumps(masked, ensure_ascii=False)


def redact_value_tree(
    value: Any, *, schema_keys: frozenset[str] = frozenset(), levels: int | None = None,
) -> Any:
    """The same tree with :func:`redact_value_text` applied to every text in it.

    Keys and other values stay, and so does what stands under a key of
    ``schema_keys`` (see :func:`redact_tree`, for ``levels`` too). A list of
    texts may be the arguments of a command, where an option and its password
    are two items: it gets the rules of an argument list first.
    """
    if isinstance(value, str):
        return redact_value_text(value, levels=levels)
    left = _below(levels)
    if isinstance(value, dict):
        return {
            key: item if key in schema_keys else redact_value_tree(item, schema_keys=schema_keys, levels=left)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        items = redact_argument_list(value, text_rules=False) if _is_text_list(value) else value
        return [redact_value_tree(item, schema_keys=schema_keys, levels=left) for item in items]
    return value


def _is_text_list(value: Any) -> bool:
    return isinstance(value, (list, tuple)) and len(value) > 1 and all(isinstance(item, str) for item in value)


def read_view(value: Any, key: Any) -> Any:
    """What a reader sees of the value of the parameter ``key``: the name rule, then the text rule."""
    return redact_value_tree(redact_tree(value, parent_key=key, keep_empty=True))


# The first and the last line of a private key, as _SECRET_SHAPE_RE knows them.
_KEY_BEGIN_RE = re.compile("-----BEGIN [A-Z ]*PRIVATE KEY-----")
_KEY_END_RE = re.compile("-----END [A-Z ]*PRIVATE KEY-----")


def redact_log_lines(lines: Sequence[str]) -> list[str]:
    """The lines of one stream, masked as the one text they are; as many as came in, in their order.

    Line by line a password on the line below its name, a YAML block and the
    body of a private key say nothing about themselves. A log is read from its
    end or in pages, so a key may begin before the first line: when a key ends
    here that did not begin here, everything up to its last line reads ``***``.
    The text of a log is no JSON where one of its lines holds some, so an object
    or a list inside a line is read member by member on its own, and so is an
    object printed over several lines or as a Python dictionary.

    Every line of the answer is a line of the masked text, or ``***`` where
    the text has fewer lines than came in. A line that holds a mask may stand
    a line or two earlier than it was; every other line keeps its place.
    """
    text = "\n".join(lines)
    given = text.split("\n")
    end = _KEY_END_RE.search(text)
    if end and not _KEY_BEGIN_RE.search(text, 0, end.start()):
        text = REDACTED + text[end.end() :]
    shown = [REDACTED] * len(given)
    place = 0
    for line in _masked_log_text(text).split("\n"):
        if REDACTED not in line:
            # The text rule leaves this line as it was: its place is the next one that holds it.
            while place < len(given) and given[place] != line:
                place += 1
        if place == len(given):
            break
        shown[place] = line
        place += 1
    # An entry may itself hold line breaks.
    answer = []
    place = 0
    for entry in lines:
        after = place + entry.count("\n") + 1
        answer.append("\n".join(shown[place:after]))
        place = after
    return answer


def _masked_log_text(text: str) -> str:
    if "{" in text and parse_json_container(text) is None:
        masked = _mask_json_inside(text, redact_value_text)
        if masked == text:
            # The text rule and every JSON object have been read, and hold nothing that the rules below would find.
            return _mask_printed(text, every_member=True)
        text = masked
    return _masked_value_text(text, None, every_member=True)


# JSON inside a line of a longer text, read as its grammar has it: in a list a
# value, in an object a name and a value; then a comma or a closing bracket.
# NaN and Infinity are how Python writes such a number, and *** without quotes is
# a value the text rule has masked. A string that the end of
# the line cuts off counts as far as it goes, without the rest of an escape. Only
# a bracket with a string, an object or a list behind it can hold a credential.
_JSON_BLANK = r"[ \t\r]*+"
_JSON_STRING = (
    r'"[^"\\\x00-\x1f]*+(?:\\(?:["\\/bfnrt]|u[0-9A-Fa-f]{4})[^"\\\x00-\x1f]*+)*+'
)
_JSON_NUMBER = r"NaN|-?(?:Infinity|(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)"
_JSON_VALUE = (
    rf"""{_JSON_BLANK}(?:(?P<opens>[\[{{])"""
    rf"""|{_JSON_STRING}(?:"|(?P<cut>(?:\\(?:u[0-9A-Fa-f]{{0,3}})?)?(?=[\r\n]|\Z)))"""
    rf"""|(?:true|false|null|{_JSON_NUMBER})(?![A-Za-z0-9_.+-])|{re.escape(REDACTED)})"""
)
_JSON_ITEM_RES = {
    "]": re.compile(_JSON_VALUE),
    "}": re.compile(rf'{_JSON_BLANK}{_JSON_STRING}"{_JSON_BLANK}:{_JSON_VALUE}'),
}
_JSON_STRING_OR_MASK_RE = re.compile(rf'{_JSON_STRING}"|{re.escape(REDACTED)}')
_JSON_NEXT_RE = re.compile(rf"{_JSON_BLANK}([,\]}}])")
_NO_JSON_BEHIND_RE = re.compile(rf"{_JSON_BLANK}[^\s,\]}}]")
_JSON_START_RE = re.compile(rf"""\{{(?={_JSON_BLANK}")|\[(?={_JSON_BLANK}["\[{{])""")


def _mask_json_inside(text: str, mask: Callable[[str], str]) -> str:
    """*text* with each JSON object or list that stands inside one of its lines as ``mask`` leaves it.

    Everything around the JSON stays as it is, and so does JSON that ``mask``
    leaves alone. An object that is cut off, by the end of the line or by
    something that is no JSON, is read up to its last whole value, and what is
    missing there is missing in the answer. A list that does not close may as
    well be a bracket of the text ("[ 12 %"): what stands in it is read by itself.
    """
    # A list without an object holds nothing that the rules for any text do not see.
    if "{" not in text:
        return text
    # The text rule reads the text first, because masking JSON may take away what
    # it goes by. A string that ends too early, at a quote nobody escaped
    # ({"auth":"password="x""}), would become "***" together with the word that
    # tells what stands behind it, and a text cut off in front of a printed
    # argument list may hide the bracket and the quote that the list begins with.
    text = redact_error_text(text)
    pieces: list[str] = []
    copied = position = 0
    # The brackets a reading came by, which would read the same again. That bounds
    # how often a part of the text is read: once more for what stands in a list
    # that does not close, and as often from a bracket inside a string, where the
    # quotes pair up the other way round.
    read: set[int] = set()
    while opening := _JSON_START_RE.search(text, position):
        start = opening.start()
        position = start + 1
        if start in read:
            continue
        end, missing, brackets = _json_from(text, start)
        read.update(brackets)
        if missing and text.endswith('"', start, end) and _NO_JSON_BEHIND_RE.match(text, end):
            # The last string may have ended too early as well, at the quote of an object it holds ("a {"name":"b"}"):
            # a bracket in front of that quote stays, and is read next.
            opens = len(text[start : end - 1].rstrip("[{ \t")) + start
            if "{" in text[opens : end - 1]:
                end, missing = opens, f'"{missing}'
        json_text = text[start:end] + missing
        if "{" not in json_text:
            continue
        if REDACTED in json_text:
            json_text = _JSON_STRING_OR_MASK_RE.sub(_quote_mask, json_text)
        if (masked := mask(json_text)) == json_text:
            continue
        pieces += (text[copied:start], masked.removesuffix(missing))
        copied = position = end
    return "".join((*pieces, text[copied:]))


def _quote_mask(match: re.Match[str]) -> str:
    return f'"{REDACTED}"' if match.group() == REDACTED else match.group()


def _json_from(text: str, start: int) -> tuple[int, str, list[int]]:
    """How far the text is JSON from the bracket at *start* on.

    That is where its last whole value ends (*start* where it has none or is a
    list that does not close), what closes the brackets, and a string cut off,
    that are open there, and where the brackets stand that need no other reading.
    """
    closers = [_CLOSING_JSON[text[start]]]
    # Where the brackets stand that are open, and where all of them do.
    opened = [start]
    brackets = [start]
    end = position = start
    quote = ""
    # How many of the brackets are open behind the last whole value.
    depth = 0
    position += 1
    while item := _JSON_ITEM_RES[closers[-1]].match(text, position):
        position = item.end()
        if item["opens"]:
            closers.append(_CLOSING_JSON[item["opens"]])
            opened.append(position - 1)
            brackets.append(position - 1)
        elif item["cut"] is not None:
            end, depth, quote = item.start("cut"), len(closers), '"'
            break
        else:
            end, depth = position, len(closers)
        following = _JSON_NEXT_RE.match(text, position)
        if item["opens"] and not (following and following[1] == closers[-1]):
            # Its first member comes next.
            continue
        while following and following[1] == closers[-1]:
            closers.pop()
            opened.pop()
            end = position = following.end()
            depth = len(closers)
            if not closers:
                return end, "", brackets
            following = _JSON_NEXT_RE.match(text, position)
        if following is None or following[1] != ",":
            break
        position = following.end()
    if closers[0] == "]":
        return start, "", opened[: closers.index("}") if "}" in closers else None]
    return end, quote + "".join(reversed(closers[:depth])), brackets


_CLOSING_JSON = {"[": "]", "{": "}"}


def _mask_pairs_of_json(text: str) -> str:
    """A JSON text with only the values of its name/value pairs masked whose name is a secret's."""
    parsed = parse_json_container(text)
    if parsed is None:
        return text
    every = read_every_member(text)
    given = parsed if every is None else every
    masked = _mask_pairs(given)
    if masked == given:
        return text
    return json.dumps(masked, ensure_ascii=False) if every is None else REDACTED


def _mask_pairs(value: Any) -> Any:
    if isinstance(value, dict):
        names_secret = _names_a_secret(value)
        return {
            key: REDACTED if names_secret and str(key).lower() == _PAIR_VALUE_KEY and _may_be_a_credential(item)
            else _mask_pairs(item)
            for key, item in value.items()
        }
    return [_mask_pairs(item) for item in value] if isinstance(value, list) else value


def _may_be_a_credential(value: Any) -> bool:
    """Whether the value of such a pair can be one: no yes or no, nothing empty and no variable."""
    return _is_credential(value) if isinstance(value, str) else value is not None and not isinstance(value, bool)


# An object that a program prints in another way than as JSON on one line: as a
# Python dictionary, as JSON in escaped quotes, over several lines, or with a
# raw tab in a string. What it holds is read loosely (a comma may stand behind
# the last member, two strings behind each other are one, a value may be a call
# such as PosixPath('/x')), and masked in its place, so everything around a
# value and the number of the lines stay. A line end may be written as \n.
_PRINTED_BLANK = r"(?:[ \t\r\n]|\\+[nrt])*+"
_PRINTED_OBJECT_RE = re.compile(rf"""\{{(?={_PRINTED_BLANK}\\*["'])""")
_PRINTED_PART_RE = re.compile(
    rf"""(?P<blank>{_PRINTED_BLANK})(?:(?P<mark>[\[{{(\])}},:])|(?:[A-Za-z]{{1,2}}|{re.escape(REDACTED)})?(?P<slashes>\\*+)(?P<quote>["'])"""
    rf"""|(?P<word><[^<>"'\n]*(?:'[^'\n]*'[^<>"'\n]*)*>|[^\s\\"'\[\]{{}}(),:]+)(?P<call>[(\[])?)"""
)
_BACKSLASHES_RE = re.compile(r"\\+")
_PRINTED_NUMBER_START_RE = re.compile(r"[+-]?\.?[0-9]")
# The names in front of the values that are no mask yet, wherever the quotes of the text pair up. A string that goes on
# behind a mask ('***' 'x') is none: Python prints a long text in pieces, of which the text rule masks the first.
_PRINTED_NAME_RE = re.compile(
    rf"""(?=(["'])(?P<name>[^"'\\\n]*+)\\*+\1{_PRINTED_BLANK}:"""
    rf"""(?!{_PRINTED_BLANK}(?:\\*["']\*\*\*\\*["'](?!{_PRINTED_BLANK}\\*["'])|\*\*\*(?!["'(]))))["']"""
)
_PRINTED_CLOSERS = {"{": "}", "[": "]", "(": ")"}
# The first line of a log may be one in the middle of such an object, whose beginning is on the page before.
_PRINTED_MEMBER_RE = re.compile(rf"""{_PRINTED_BLANK}(?:"[^"\\\n]*"|'[^'\\\n]*')[ \t]*:""")


class _Place(NamedTuple):
    """Where a value stands in a printed text, and the places of what stands in it."""

    start: int
    end: int
    # What a mask may take the place of: the text of a string, whose quotes stay ("text"), a number, an object or a
    # list ("whole"), or only what stands in it (a call, "inside"). A true, a None and code hide nothing.
    hides: str = ""
    # By name in an object, in their order in a list.
    inside: Any = None


class _Bracket:
    """An object, a list or the arguments of a call in a printed text that is read, as far as it is known."""

    __slots__ = ("closer", "start", "hides", "names", "values", "places", "name", "last")

    def __init__(self, closer: str, start: int, hides: str = "whole") -> None:
        self.closer, self.start, self.hides = closer, start, hides
        self.names: list[str] = []
        self.values: list[Any] = []
        self.places: list[_Place] = []
        # The name in front of the last colon (an item of a set has none), and the last value: a name itself when a
        # colon follows.
        self.name: str | None = None
        self.last: tuple[Any, _Place] | None = None

    def end_member(self) -> None:
        if self.last is not None:
            self.names.append(self.name or "")
            self.values.append(self.last[0])
            self.places.append(self.last[1])
        self.name = self.last = None

    def ended(self, end: int) -> tuple[Any, _Place]:
        self.end_member()
        value: Any = self.values
        inside: Any = self.places
        if self.closer == "}":
            value, inside = dict(zip(self.names, self.values)), dict(zip(self.names, self.places))
            if len(value) < len(self.names):
                # A name that stands twice: one object for each member, as in read_every_member.
                members = list(zip(self.names, self.values, self.places))
                named = next((member for member in members if _names_a_secret({member[0]: member[1]})), None)
                pairs = [(member,) if named is None else (named, member) for member in members]
                value = [{name: item for name, item, _place in pair} for pair in pairs]
                inside = [_Place(0, 0, inside={name: place for name, _item, place in pair}) for pair in pairs]
        return value, _Place(self.start, end, self.hides, inside)


def _mask_printed(text: str, every_member: bool) -> str:
    """*text* with the credentials of the objects printed in it masked, whichever language printed them."""
    return _mask_loose_objects(_mask_printed_objects(text, every_member), every_member)


def _mask_printed_objects(text: str, every_member: bool) -> str:
    """*text* with the credentials of the objects printed in it masked in their places.

    ``every_member`` reads them by the name rule in full, as the lines of a log
    are read. Of any other text only the value beside a secret's name is
    hidden, and only where it is one: ``str(key)`` in a script is code.
    """
    starts = [found.start() for found in _PRINTED_OBJECT_RE.finditer(text)]
    if every_member and _PRINTED_MEMBER_RE.match(text):
        starts.insert(0, -1)
    if not starts:
        return text
    # Most objects name no secret, and in JSON on one line it is hidden already. Behind the last name of one nothing
    # is left to find.
    names = {found["name"]: found.start() for found in _PRINTED_NAME_RE.finditer(text)}
    last_name = max((
        at for name, at in names.items()
        if name.lower() == _PAIR_VALUE_KEY or (every_member and (is_secret_key(name) or holds_members(name)))
    ), default=-1)
    found: list[tuple[int, int, str]] = []
    # The objects a reading came by, which would read the same again. The others begin inside a string of it, where
    # the quotes pair up in another way, so that a part of the text is read a few times at most.
    read: set[int] = set()
    # Where the word ends that an object begins in. A text shortened by Python has many that do not close in their word
    # (<Job {'id': 1, ...>), and each would be read to the end of the text.
    limits: dict[int, int] = {}
    for start in starts:
        if start in read:
            continue
        if start >= last_name:
            break
        value, place, quote = _read_printed(text, start, every_member, read, limits)
        masked = redact_tree(value, keep_empty=True) if every_member else _mask_pairs(value)
        found += [(at.start, at.end, "" if at.hides == "text" else quote) for at in _hidden_places(value, masked, place)]
    return mask_places(text, found)


def mask_places(text: str, found: list[tuple[int, int, str]]) -> str:
    """*text* with a mask, in the given quotes, in the place of each part from a start to an end."""
    if not found:
        return text
    hidden: list[tuple[int, int, str]] = []
    for start, end, quote in sorted(found):
        if hidden and start < hidden[-1][1]:
            hidden[-1] = hidden[-1][0], max(end, hidden[-1][1]), hidden[-1][2]
        else:
            hidden.append((start, end, quote))
    pieces: list[str] = []
    copied = 0
    for start, end, quote in hidden:
        # As many lines as before, so that each line of a log keeps its place.
        pieces += (text[copied:start], quote, REDACTED, quote, f"\n{REDACTED}" * text.count("\n", start, end))
        copied = end
    return "".join((*pieces, text[copied:]))


def _hidden_places(value: Any, masked: Any, place: _Place) -> Iterator[_Place]:
    """The places to mask of the values that differ between *value* and its masked copy."""
    if isinstance(place.inside, dict) and isinstance(masked, dict):
        for name, inside in place.inside.items():
            yield from _hidden_places(value[name], masked[name], inside)
    elif isinstance(place.inside, list) and isinstance(masked, list):
        for item, masked_item, inside in zip(value, masked, place.inside):
            yield from _hidden_places(item, masked_item, inside)
    elif masked != value:
        yield from _places_to_mask(place)


def _places_to_mask(place: _Place) -> Iterator[_Place]:
    if place.hides == "inside":
        for argument in place.inside:
            yield from _places_to_mask(argument)
    elif place.hides:
        yield place


def _read_printed(
    text: str, start: int, calls: bool, read: set[int], limits: dict[int, int],
) -> tuple[Any, _Place, str]:
    """The object at the bracket at *start*, up to its end or to where it can be read no further, its place and its quotes.

    A string and a mask are themselves, a number is 1 and any other word None:
    only a text and a number can be a credential. ``calls`` says that one may
    stand in a call. The objects it comes by are added to ``read``, and those
    that begin inside a word to ``limits``, with the end of the word: an object
    is read no further than its own limit.
    """
    brackets = [_Bracket("}", start)]
    read.add(start)
    limit = limits.get(start, len(text))
    position = start + 1
    quote: str | None = None
    # How the texts around the object write a backslash of it.
    backslashes = 1
    while part := _PRINTED_PART_RE.match(text, position, limit):
        bracket = brackets[-1]
        mark, word, call = part.group("mark", "word", "call")
        after = part.end()
        if word and "{" in word:
            begins, ends = part.span("word")
            limits.update((begins + at, ends) for at, character in enumerate(word) if character == "{")
        begins_a_value = mark is None or mark in _PRINTED_CLOSERS
        if begins_a_value and bracket.last is not None and bracket.last[0] == REDACTED and not bracket.last[1].hides:
            # A mask without quotes may have taken the comma behind it along.
            bracket.end_member()
        if mark == ",":
            bracket.end_member()
        elif mark == ":":
            if bracket.closer != "}" or bracket.last is None or bracket.name is not None:
                break
            place = bracket.last[1]
            bracket.name, bracket.last = text[place.start : place.end] if place.inside is None else "", None
        elif mark and mark == bracket.closer:
            ended = brackets.pop().ended(after)
            if not brackets:
                return *ended, quote or '"'
            brackets[-1].last = ended
        elif word and word.endswith("=") and not call and bracket.closer == ")":
            # The name of an argument: EnvVar(name='API_KEY').
            pass
        elif mark or call:
            if not begins_a_value or bracket.last is not None or len(brackets) == _JSON_MAX_DEPTH:
                break
            opens = after - 1
            if mark == "{":
                read.add(opens)
            hides = "whole" if not call else "inside" if calls and call == "(" else ""
            brackets.append(_Bracket(_PRINTED_CLOSERS[text[opens]], part.start("word") if call else opens, hides))
        elif word:
            if bracket.last is not None:
                break
            is_number = _PRINTED_NUMBER_START_RE.match(word) is not None
            value = 1 if is_number else REDACTED if word == REDACTED else None
            bracket.last = value, _Place(part.start("word"), after, "whole" if is_number else "")
        else:
            slashes = len(part["slashes"])
            if quote is None:
                quote = part["slashes"] + part["quote"]
                # A line end written as \n says it too, also where the texts around have quotes of the other kind.
                line_end = _BACKSLASHES_RE.search(part["blank"])
                backslashes = 2 * len(line_end.group()) if line_end else slashes + 1
            # Another run of backslashes belongs to a text around this one, or to one inside it.
            if slashes != len(quote) - 1 or backslashes & (backslashes - 1) or backslashes > 32:
                break
            string = _printed_string_re(part["quote"], slashes, backslashes).match(text, after, limit)
            assert string is not None
            begins, ends = string.span("inside")
            shown = _unescaped(string["inside"], backslashes)
            if bracket.last is not None:
                before, place = bracket.last
                if not isinstance(before, str):
                    break
                shown, begins = before + shown, place.start
            is_cut = string["end"] is None
            bracket.last = shown, _Place(begins, ends, "" if is_cut and shown.startswith(REDACTED) else "text")
            after = string.end()
            if is_cut:
                position = after
                break
        position = after
    while len(brackets) > 1:
        ended = brackets.pop().ended(position)
        brackets[-1].last = ended
    return *brackets.pop().ended(position), quote or '"'


@lru_cache(maxsize=32)
def _printed_string_re(quote: str, slashes: int, one: int) -> re.Pattern[str]:
    r"""The inside of a string whose quotes stand behind *slashes* backslashes, and the quote that ends it.

    *one* is how many write a backslash of the string: every text around it
    doubles them, and adds one in front of a quote of its own kind. Where ``\"``
    ends the string, ``\\\"`` is a quote in it and ``\\\\`` a backslash. A shorter run
    ends the text around the string, and the string is cut off there, as at the
    end of its line.
    """
    escape = (
        rf"(?:\\{{{2 * one}}}(?=\\{{{slashes}}})|\\{{{one + slashes}}}{quote}|\\{{1,{3 * one}}}(?![\\{quote}]))"
    )
    return re.compile(rf"(?P<inside>[^\\{quote}\n]*+(?:{escape}[^\\{quote}\n]*+)*+)(?P<end>\\{{{slashes}}}{quote})?")


def _unescaped(inside: str, one: int) -> str:
    """The text of a string in which *one* backslashes write one."""
    if "\\" in inside:
        for _ in range(one.bit_length()):
            inside = _PRINTED_ESCAPE_RE.sub(_printed_character, inside)
    return inside


# The same objects as other languages print them, whose names stand without quotes: Node ({ name: 'API_KEY', value: 'x' }),
# Java ({name=API_KEY, value=x}, EnvVar[name=API_KEY, value=x]) and the classes of Python (EnvVar(name='API_KEY',
# value='x')); and the pairs of a list ([('name', 'API_KEY'), ('value', 'x')], [('API_KEY', 'x')]). A value without quotes
# goes up to a comma, a bracket or the end of its line.
_LOOSE_NAME = r"[A-Za-z_$][\w$.\-]*+"
_LOOSE_SETS = r"(?::|=(?![=>]))"
_TEXT_PREFIX = r"(?:[bBuUrR]{1,2})?"
_PAIR_START = rf"""\({_PRINTED_BLANK}{_TEXT_PREFIX}\\*["']"""
_LOOSE_OBJECT_RE = re.compile(
    rf"""[({{\[](?={_PRINTED_BLANK}{_LOOSE_NAME}[ \t]*=(?![=>]))|\{{(?={_PRINTED_BLANK}(?:{_LOOSE_NAME}[ \t]*:|\\*["']))"""
    rf"""|[(\[](?={_PRINTED_BLANK}{_PAIR_START})"""
)
_LOOSE_MEMBER_RE = re.compile(rf"(?P<blank>{_PRINTED_BLANK})(?P<name>{_LOOSE_NAME})[ \t]*(?P<sets>{_LOOSE_SETS})")
_LOOSE_PART_RE = re.compile(
    rf"""(?P<blank>{_PRINTED_BLANK})(?:(?P<mark>[\[{{(\])}},:])|{_TEXT_PREFIX}(?P<slashes>\\*+)(?P<quote>["'`])"""
    r"""|(?P<word>[^\s,()\[\]{}"'`\\](?:[^\n,()\[\]{}]*[^\s,()\[\]{}])?)(?P<call>[(\[{])?)"""
)
# The names that may have a credential behind them: in an object, and as the first of two texts.
_LOOSE_NAME_RES = (
    re.compile(rf"[({{\[,]{_PRINTED_BLANK}(?P<name>{_LOOSE_NAME})[ \t]*{_LOOSE_SETS}"),
    re.compile(rf"""{_PAIR_START}(?<=(["']))(?P<name>[^"'\\\n]*+)\\*+\1{_PRINTED_BLANK},"""),
)
# A line end in what _PRINTED_BLANK reads, real or written as \n.
_LINE_END_IN_BLANK_RE = re.compile("[\nn]")
_NO_VALUE_WORDS = frozenset({"true", "false", "null", "none", "undefined"})


class _Loose(NamedTuple):
    """A value of such an object: its text if it is one, the places of the credentials it may hold, and the pair it is."""

    text: str | None
    places: list[tuple[int, int, str]]
    pair: tuple[str, _Loose] | None = None
    # "text", "number", "word" (code, a true, the value of a Java object) or "group" (what stands in a bracket).
    kind: str = "group"


class _LooseBracket:
    """An object, a list, a pair or the arguments of a call in such a text, as far as it is read."""

    __slots__ = ("opens", "is_call", "members", "name", "sets", "last")

    def __init__(self, opens: str, is_call: bool) -> None:
        self.opens, self.is_call = opens, is_call
        self.members: list[tuple[str | None, _Loose]] = []
        self.name: str | None = None
        # How it sets the values of its names, with ":" or with "=".
        self.sets = ""
        self.last: _Loose | None = None

    def add(self, value: _Loose) -> None:
        """What stands behind a value without a comma is part of it: 'a long text' 'in two pieces', Map(1) {...}."""
        if self.last is not None:
            text, places = self.last.text, self.last.places
            # Only a short text is a name, and a long one in many pieces is not put together anew for each.
            if text is not None and len(text) <= _REMEMBERED_NAME_LENGTH:
                text = None if value.text is None else text + value.text
            places += value.places
            value = _Loose(text, places, kind=value.kind)
        self.last = value

    def may_go_on(self, kind: str, blank: str = "") -> bool:
        """Whether this can stand here: at the place of a value, or as the next piece of one.

        Without this limit an object that never ends would be read to the end of the log.
        """
        if self.last is None:
            return True
        if self.sets == "=" and not _LINE_END_IN_BLANK_RE.search(blank):
            return kind != "text" or self.last.kind == "text"
        return kind == self.last.kind != "word"

    def end_member(self) -> None:
        if self.last is not None:
            if self.name is None and self.sets == "=" and self.opens != "(" and self.members:
                # A comma inside a value that stands without quotes: {name=API_KEY, value=a,b}.
                self.members[-1][1].places.extend(self.last.places)
            else:
                self.members.append((self.name, self.last))
        self.name = self.last = None

    def ended(self, every_member: bool, found: list[tuple[int, int, str]]) -> _Loose:
        """The whole as a value; the places of the credentials in it are added to *found*."""
        self.end_member()
        members = [item.pair if name is None and item.pair else (name, item) for name, item in self.members]
        names_secret = any(
            name is not None and name.lower() in _PAIR_NAME_KEYS and item.text is not None and is_secret_key(item.text)
            for name, item in members
        )
        for (name, item), (own_name, _item) in zip(members, self.members):
            if name is None:
                continue
            if names_secret and name.lower() == _PAIR_VALUE_KEY:
                found += item.places
            elif own_name is None or (self.opens == "{" and item.kind != "number"):
                # The text rule has read {password: 'x'}. In a log an object is read by the name rule in full, but for
                # a count: a bracket may stand alone in front of "pass: 12".
                if is_secret_key(name) if every_member else own_name is None and _is_named_in_text(name):
                    found += item.places
        places = [place for _name, item in self.members for place in item.places]
        if self.opens == "(" and len(self.members) == 2 and not self.is_call:
            (first_name, first), (second_name, second) = self.members
            if first_name is second_name is None and first.text is not None:
                return _Loose(None, places, (first.text, second))
        return _Loose(None, places if every_member or not self.is_call else [])


@lru_cache(maxsize=4096)
def _is_named_in_text(name: str) -> bool:
    """Whether the text rule hides what stands behind *name* in a dictionary."""
    member = f'"{name}": "aaaa1111"'
    return redact_error_text(member) != member


def _mask_loose_objects(text: str, every_member: bool) -> str:
    """:func:`_mask_printed_objects` for objects whose names stand without quotes, and for lists of pairs.

    Outside a log a value without quotes counts only in an object of Java:
    ``EnvVar(name=API_KEY, value=key)`` is code.
    """
    last_name = max((
        found.start("name") for names in _LOOSE_NAME_RES for found in names.finditer(text)
        if (name := found["name"]).lower() == _PAIR_VALUE_KEY or is_secret_key(name)
    ), default=-1)
    found: list[tuple[int, int, str]] = []
    # As in _mask_printed_objects: what a reading came by would read the same again.
    read: set[int] = set()
    for opening in _LOOSE_OBJECT_RE.finditer(text) if last_name >= 0 else ():
        start = opening.start()
        if start >= last_name:
            break
        if start not in read:
            _read_loose(text, start, every_member, read, found)
    return mask_places(text, found)


def _read_loose(
    text: str, start: int, every_member: bool, read: set[int], found: list[tuple[int, int, str]],
) -> None:
    """Read the object at the bracket at *start* up to its end, or to where it can be read no further.

    The places of the credentials in it are added to *found*, and the brackets
    it comes by to *read*.
    """
    brackets = [_LooseBracket(text[start], False)]
    read.add(start)
    position = start + 1
    quote: str | None = None
    backslashes = 1
    while brackets:
        bracket = brackets[-1]
        if bracket.name is None and bracket.last is None and (member := _LOOSE_MEMBER_RE.match(text, position)):
            bracket.name, bracket.sets = member["name"], member["sets"]
            position = member.end()
            continue
        part = _LOOSE_PART_RE.match(text, position)
        if part is None:
            break
        mark, word, call = part.group("mark", "word", "call")
        position = part.end()
        opens = call or mark
        if mark == ",":
            bracket.end_member()
        elif mark == ":":
            # The name of a member in quotes: { 'x-y': 1, name: 'API_KEY' }.
            if bracket.opens != "{" or bracket.last is None or bracket.last.text is None or bracket.name is not None:
                break
            bracket.name, bracket.sets, bracket.last = bracket.last.text, ":", None
        elif mark and mark == _PRINTED_CLOSERS[bracket.opens]:
            value = brackets.pop().ended(every_member, found)
            if brackets:
                brackets[-1].add(value)
        elif opens in _PRINTED_CLOSERS:
            if len(brackets) == _JSON_MAX_DEPTH or not bracket.may_go_on("group", part["blank"]):
                break
            read.add(position - 1)
            brackets.append(_LooseBracket(opens, call is not None))
        elif mark:
            break
        elif word:
            if word == "+" and bracket.last is not None and bracket.last.kind == "text":
                # Between two pieces of a text in Node.
                continue
            if not bracket.may_go_on("word", part["blank"]):
                break
            if bracket.last is None and bracket.name is None and _LINE_END_IN_BLANK_RE.search(part["blank"]):
                # On a line of its own it is no part of the value in front of it.
                bracket.sets = ""
            is_number = _PRINTED_NUMBER_START_RE.match(word) is not None
            is_text = bracket.sets == "=" and (every_member or bracket.opens == "{")
            is_value = word.lower() not in _NO_VALUE_WORDS and _is_credential(word)
            begins = part.start("word")
            bracket.add(_Loose(
                word if is_text else None,
                [(begins, begins + len(word), "")] if is_value and (is_number or is_text) else [],
                kind="number" if is_number else "word",
            ))
        else:
            slashes = len(part["slashes"])
            if quote is None:
                quote = part["slashes"] + part["quote"]
                line_end = _BACKSLASHES_RE.search(part["blank"])
                backslashes = 2 * len(line_end.group()) if line_end else slashes + 1
            if slashes != len(quote) - 1 or backslashes & (backslashes - 1) or backslashes > 32:
                break
            if not bracket.may_go_on("text"):
                break
            string = _printed_string_re(part["quote"], slashes, backslashes).match(text, position)
            assert string is not None
            begins, ends = string.span("inside")
            shown = _unescaped(string["inside"], backslashes)
            bracket.add(_Loose(shown, [(begins, ends, "")] if _is_credential(shown) else [], kind="text"))
            position = string.end()
            if string["end"] is None:
                break
    while brackets:
        value = brackets.pop().ended(every_member, found)
        if brackets:
            brackets[-1].add(value)


# A bearer or basic credential masked together with its scheme.
_SCHEME_AND_CREDENTIAL_RE = re.compile(r"(?:bearer|basic)\s+(\S+)", re.IGNORECASE)
# The secret part of an authorization header that is a list of parameters.
_HEADER_SIGNATURE_RE = re.compile(r"""\b(?:response|signature)=\\*["']?([^\s"',\\]+)""", re.IGNORECASE)
# A cookie's value counts from this length on: cookies also hold lang=en, and
# a short secret is hidden wherever it is a whole value.
_COOKIE_PIECE_MIN_LENGTH = 8
# What the text rule masks after a secret's name although it is no secret: a
# braced shell variable, or a call up to its first argument (os.environ.get().
_CODE_REFERENCE_RE = re.compile(r"\$\{\w+\}|\w+(?:\.\w+)+\(\)?")
_VARIABLE_RE = re.compile(r"\$(?:[A-Za-z_]|\{[A-Za-z0-9_]+\})")
# What a shell word may hold beside its quoted parts. A blank, a bracket or what joins pairs says that a text is none:
# JSON, a query, the lines of a block.
_AROUND_QUOTED_PARTS_RE = re.compile(r"(?:\$\{[A-Za-z0-9_]+\}|[^\s{}()\[\]&=;,])*")
_MASK_RUN_RE = re.compile(r"(?:\*\*\*)+")
_BETWEEN_PUNCTUATION_RE = re.compile(r"""[^\s"'\\,;&=:@()\[\]{}]+""")


def masked_pieces(original: str, masked: str) -> set[str]:
    """What the text rule hid in ``original`` to make ``masked``: each hidden span, and the credentials inside it.

    A span can hold more than the secret (``user:password`` of a URL, a whole
    signed query, ``Bearer`` with its token, the lines of a YAML block), and a
    log may quote the secret or one line alone. The plain members of a signed
    query are not secrets, and neither is a short value of a cookie.
    """
    if original == masked:
        return set()
    pieces: set[str] = set()
    short_cookies = _short_cookie_values(original)
    for start, end in _masked_spans(original, masked):
        if (start, end) in short_cookies:
            continue
        span = original[start:end]
        found = {span}
        if original.startswith("@", end) and original.endswith("://", 0, start):
            password = span.partition(":")[2]
            found |= {password, unquote(password)}
        for member in re.split("[&;]", span):
            name, _, value = member.partition("=")
            if value and _signs_a_url(name):
                found |= {value, unquote(value)}
        found |= set(_HEADER_SIGNATURE_RE.findall(span))
        if scheme := _SCHEME_AND_CREDENTIAL_RE.fullmatch(span):
            found.add(scheme.group(1))
        elif (scheme := _SCHEME_AND_BLANK_RE.match(span)) and _is_header_credential(span[scheme.end() :]):
            found.add(span[scheme.end() :])
        if "\n" in span:
            found |= {line.strip() for line in span.split("\n") if any(map(str.isalnum, line))}
        found |= _quoted_beside_a_variable(span)
        # Behind a value in escaped quotes the quoting may have been taken along.
        pieces |= found | {piece.rstrip("\\\"'") for piece in found}
    return {piece for piece in pieces if piece.strip("*") and not _CODE_REFERENCE_RE.fullmatch(piece)}


def _quoted_beside_a_variable(word: str) -> set[str]:
    """The texts in quotes of a shell word that a variable is a part of (``$PRE"x"``).

    What the variable holds is not known, so the whole password cannot be found elsewhere: these parts of it can.
    """
    if not _VARIABLE_RE.search(word) or not _AROUND_QUOTED_PARTS_RE.fullmatch(_WORD_PART_RE.sub("", word)):
        return set()
    quoted = (part for part in _WORD_PART_RE.finditer(word) if part.lastgroup not in (None, "character"))
    return {value for value in map(_part_value, quoted) if _is_credential(value)}


def _short_cookie_values(text: str) -> set[tuple[int, int]]:
    """Where the values of cookies stand in *text* that are too short to look for elsewhere."""
    if "cookie" not in text.lower():
        return set()
    return {(start, end) for start, end in _cookie_values(text) if end - start < _COOKIE_PIECE_MIN_LENGTH}


def _masked_spans(original: str, masked: str) -> set[tuple[int, int]]:
    """Where the spans of ``original`` are that read ``***`` in ``masked``.

    The text between two masks is unchanged, so its places in the original
    bound the spans. Where that text also stands inside a credential, it can
    be placed in more than one way: the first and the last way are both taken.
    """
    kept = _MASK_RUN_RE.split(masked)
    first = _spans_between(original, kept)
    if first is None:
        # A printed argument list is quoted anew around a masked argument, so
        # its text is not all there: take the words that are gone.
        left = set(_BETWEEN_PUNCTUATION_RE.findall(masked))
        return {word.span() for word in _BETWEEN_PUNCTUATION_RE.finditer(original) if word.group() not in left}
    last = _spans_between(original[::-1], [text[::-1] for text in reversed(kept)]) or []
    size = len(original)
    return {*first, *((size - end, size - start) for start, end in last)}


def _spans_between(text: str, kept: list[str]) -> list[tuple[int, int]] | None:
    """The spans of ``text`` between the ``kept`` parts, each part placed as early as it can be; None if one is missing."""
    end = len(text) - len(kept[-1])
    if not text.startswith(kept[0]) or not text.endswith(kept[-1]):
        return None
    spans = []
    position = len(kept[0])
    for part in kept[1:-1]:
        start = text.find(part, position + 1, end)
        if start < 0:
            return None
        spans.append((position, start))
        position = start + len(part)
    if position >= end:
        return None
    return [*spans, (position, end)]


def same_value(one: Any, other: Any) -> bool:
    """Whether two JSON values are the same.

    Python's ``==`` also takes true for 1 and false for 0. Compared as JSON
    text instead, 1 and 1.0 would differ, and a host written in JavaScript
    sends a stored 1.0 back as 1.
    """
    if isinstance(one, bool) or isinstance(other, bool):
        return one is other
    if isinstance(one, dict) and isinstance(other, dict):
        return one.keys() == other.keys() and all(same_value(item, other[name]) for name, item in one.items())
    if isinstance(one, list) and isinstance(other, list):
        return len(one) == len(other) and all(map(same_value, one, other))
    return bool(one == other) or (one != one and other != other)


_ABSENT = object()
# A list item with a mask that may stand for more than one stored item, or for none that is known.
_UNCERTAIN = object()


class UnknownMaskError(Exception):
    """A mask written back whose stored value is not known for certain."""


def restore_masked(written: Any, stored: Any) -> Any:
    """A value written back after a masked read, with each mask replaced by what it stands for.

    The inverse of :func:`redact_tree` for an editor of the masked view (the
    assistant's model, an MCP host): ``***`` where the rule masks (under a
    secret name, as the value of a secret name/value pair, as a secret member
    of headers or query parameters) means "unchanged", and the value at the
    same place in ``stored`` is kept. With nothing stored there, the entry is
    left out, so a node falls back to its default rather than to the text
    ``***``. A value equal to its :func:`read_view` was copied as read and
    stands for the stored one. The masked members of a JSON text are
    restored one by one, all of them or none: where one has no stored value at
    its place, stands in a list whose entries moved, or in a text that names a
    member twice, the text is returned as written, and so is any other text
    changed around a ``***``, for the caller to refuse. In a list that was changed, nodes and other items with an ``id``
    are matched by id, and name/value pairs by their name (any case): a masked
    pair value comes only from the stored pair of the same name. An item whose
    ``type`` differs from the stored item's is new: no mask in it is restored.
    An item without an id or name of its own is restored only where it stands
    unchanged at its place and no other item reads the same; a mask in any
    other one raises :class:`UnknownMaskError`, since it could stand for
    another item's credential. Any other value, a new secret or an empty one
    included, is written as given. A value nested too deep to walk is refused
    too.
    """
    try:
        return _restore(written, stored, "")
    except RecursionError:
        raise UnknownMaskError from None


def _restore(written: Any, stored: Any, key: Any) -> Any:
    # First of all: the branches below take a value apart, and what a mask in a part stands for can be less certain.
    if _is_copied_as_read(written, stored, key):
        return stored
    if written == REDACTED and (is_secret_key(key) or holds_members(key)):
        return stored
    if isinstance(written, str) and holds_members(key) and written:
        return _restore_member_text(written, stored)
    if isinstance(written, dict):
        old = stored if isinstance(stored, dict) else {}
        names_secret = _names_a_secret(written)
        result: dict[Any, Any] = {}
        for name, item in written.items():
            if names_secret and str(name).lower() == _PAIR_VALUE_KEY and item == REDACTED:
                same_pair = _names_a_secret(old) and _pair_name(old) == _pair_name(written)
                value = old.get(name, _ABSENT) if same_pair else _ABSENT
            else:
                value = _restore(item, old.get(name, _ABSENT), name)
            if value is not _ABSENT:
                result[name] = value
        return result
    if isinstance(written, list):
        items = []
        for item, match in zip(written, _stored_items_or_absent(written, stored, key)):
            if not _holds_a_mask(item):
                items.append(item)
            elif match is _UNCERTAIN:
                raise UnknownMaskError
            elif (value := _restore(item, match, key)) is not _ABSENT:
                items.append(value)
        return items
    if isinstance(written, str) and REDACTED in written and isinstance(stored, str):
        try:
            return _restore_json_text(written, stored)
        except UnknownMaskError:
            return written
    return written


def _is_copied_as_read(written: Any, stored: Any, key: Any) -> bool:
    return _holds_a_mask(written) and same_value(written, read_view(stored, key))


def _stored_items_or_absent(written: list[Any], stored: Any, key: Any) -> list[Any]:
    """:func:`_stored_items` for a list parameter, also over a list that hides nothing.

    The asterisks such a list holds are the person's own, so each ``***`` in
    the new one stands for itself. Over a list without any it stands for nothing.
    """
    if not isinstance(stored, list):
        return [_ABSENT] * len(written)
    if read_view(stored, key) == stored:
        return list(written) if _holds_a_mask(stored) else [_ABSENT] * len(written)
    if len(written) == len(stored) == 1 and _item_name(written[0]) is _item_name(stored[0]) is None:
        # The only item, masked by name alone, may be changed around its mask as an object on its own may.
        if read_view(stored[0], key) == redact_tree(stored[0], parent_key=key, keep_empty=True):
            return [_ABSENT if _retyped(written[0], stored[0]) else stored[0]]
    return _stored_items(written, stored, key)


def _stored_items(written: list[Any], stored: list[Any], key: Any) -> list[Any]:
    """For each item of a changed list the stored item that a mask in it stands for.

    An item with an id or a pair name of its own stands for the stored item of
    that id or name: ``_ABSENT`` when there is none, or one of another type.
    Any other item stands for the stored item at its place, and only when it
    was not changed: after an entry is added, removed or moved, another item
    stands there. Two items that read the same cannot be told apart, so
    neither is certain.
    """
    read = [read_view(item, key) for item in stored]
    names, stored_names = [_item_name(item) for item in written], [_item_name(item) for item in stored]
    texts, stored_texts = [_item_text(item) for item in written], [_item_text(item) for item in read]
    name_times, stored_name_times = Counter(names), Counter(stored_names)
    text_times, stored_text_times = Counter(texts), Counter(stored_texts)
    by_name = dict(zip(stored_names, stored))
    matches: list[Any] = []
    for index, (item, name, text) in enumerate(zip(written, names, texts)):
        if name is not None and name_times[name] == 1 and stored_name_times[name] <= 1:
            match = by_name.get(name, _ABSENT)
            matches.append(_ABSENT if _retyped(item, match) else match)
        # What a text that is nothing but a mask stands for depends on the item before it, as in ["--token", "***"].
        elif (item != REDACTED and index < len(stored) and text == stored_texts[index]
              and text_times[text] == stored_text_times[text] == 1):
            matches.append(stored[index])
        else:
            matches.append(_UNCERTAIN)
    return matches


def _item_name(item: Any) -> tuple[str, str] | None:
    """What a list item goes by: its id, else its pair name. None where that is masked, as in {"key": "***"}."""
    kind, name = ("id", item_id) if (item_id := _item_id(item)) is not None else ("name", _pair_name(item))
    return None if name is None or REDACTED in name else (kind, name)


def _item_text(item: Any) -> str:
    return json.dumps(item, sort_keys=True, default=str)


def _item_id(item: Any) -> str | None:
    """The ``id`` a list item (a node, an edge) is matched by, or None."""
    return item["id"] if isinstance(item, dict) and isinstance(item.get("id"), str) else None


def _pair_name(item: Any) -> str | None:
    """The name a name/value pair goes by, in lower case: its ``name`` member, else its ``key`` member.

    None for an item with neither.
    """
    if not isinstance(item, dict):
        return None
    names = {
        str(key).lower(): value for key, value in item.items()
        if str(key).lower() in _PAIR_NAME_KEYS and isinstance(value, str)
    }
    name = names.get("name", names.get("key"))
    return name.lower() if name is not None else None


def _retyped(written: Any, stored: Any) -> bool:
    """Whether a list item was written with another ``type`` than its stored match: a node made anew."""
    return (
        isinstance(written, dict) and isinstance(stored, dict)
        and isinstance(written.get("type"), str) and isinstance(stored.get("type"), str)
        and written["type"] != stored["type"]
    )


def _restore_member_text(written: str, stored: Any) -> Any:
    parsed = parse_json_container(written)
    if parsed is None:
        return written
    old = parse_json_container(stored) if isinstance(stored, str) else None
    every = read_every_member(written)
    named_twice = every is not None or (old is not None and _names_a_member_twice(stored))
    if named_twice and _holds_a_mask(parsed if every is None else every):
        # Nothing is lost where no text is stored: the caller names the mask, or refuses it over an object.
        if isinstance(stored, str):
            raise UnknownMaskError
        return written
    restored = _restore(parsed, {} if old is None else old, "")
    return written if same_value(restored, parsed) else json.dumps(restored, ensure_ascii=False)


def _restore_json_text(written: str, stored: str) -> str:
    """A JSON text (a request body) written back, with every mask in it replaced by the value it stands for.

    Raises :class:`UnknownMaskError` where that value is not certain. A body
    without its masked member, or with the password of another host, would be
    stored and sent without anyone noticing, so nothing is left out or guessed.
    """
    parsed, old = parse_json_container(written), parse_json_container(stored)
    if parsed is None or old is None or _names_a_member_twice(written) or _names_a_member_twice(stored):
        raise UnknownMaskError
    return json.dumps(_restore_certain(parsed, old, ""), ensure_ascii=False)


def _names_a_member_twice(json_text: str) -> bool:
    return read_every_member(json_text) is not None


def _restore_certain(written: Any, stored: Any, key: Any) -> Any:
    if not _holds_a_mask(written):
        return written
    if same_value(written, read_view(stored, key)):
        return stored
    if isinstance(written, dict) and isinstance(stored, dict):
        return {name: _restore_certain_member(written, stored, name) for name in written}
    if isinstance(written, list) and isinstance(stored, list):
        return _restore_certain_items(written, stored, key)
    if isinstance(written, str) and isinstance(stored, str):
        return _restore_json_text(written, stored)
    raise UnknownMaskError


def _restore_certain_member(written: dict[str, Any], stored: dict[str, Any], name: str) -> Any:
    item = written[name]
    if not _holds_a_mask(item):
        return item
    if name not in stored:
        raise UnknownMaskError
    if name.lower() == _PAIR_VALUE_KEY:
        if _pair_name(written) != _pair_name(stored):
            raise UnknownMaskError
        if item == REDACTED and _names_a_secret(stored):
            return stored[name]
    return _restore_certain(item, stored[name], name)


def _restore_certain_items(written: list[Any], stored: list[Any], key: Any) -> list[Any]:
    """The items of a changed list inside a JSON text, where a mask without one certain value raises."""
    items = []
    for item, match in zip(written, _stored_items(written, stored, key)):
        if _holds_a_mask(item) and (match is _UNCERTAIN or match is _ABSENT):
            raise UnknownMaskError
        items.append(_restore_certain(item, match, key))
    return items


def _holds_a_mask(value: Any) -> bool:
    if isinstance(value, str):
        return REDACTED in value
    items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return any(map(_holds_a_mask, items))


def masked_lines(value: Any, marks: tuple[str, ...] = (REDACTED,)) -> Counter[str]:
    """The lines of every text in a value that hold one of ``marks``: a mask, or asterisks the person typed."""
    return Counter(_lines_with(value, marks))


def _lines_with(value: Any, marks: tuple[str, ...]) -> Iterator[str]:
    if isinstance(value, str):
        if any(mark in value for mark in marks):
            yield from (line for line in value.splitlines() if any(mark in line for mark in marks))
        return
    for item in value.values() if isinstance(value, dict) else value if isinstance(value, (list, tuple)) else ():
        yield from _lines_with(item, marks)


def has_unknown_mask(written: Any, restored: Any, stored: Any) -> bool:
    """Whether a ``***`` of a value written back got no stored value.

    ``restored`` is what :func:`restore_masked` made of ``written`` over
    ``stored``. Such a mask was left out of it, stands there over an empty
    value, or is still in it as text where ``stored`` has no such line (as
    often): asterisks the person typed are known by the line they stand in.
    """
    return _lacks_a_masked_member(written, restored) or bool(masked_lines(restored) - masked_lines(stored))


def _lacks_a_masked_member(written: Any, restored: Any) -> bool:
    if not _holds_a_mask(written):
        return False
    if restored is None or (isinstance(restored, (str, dict, list)) and not restored):
        return True
    if isinstance(written, str):
        if not isinstance(restored, str) or restored == written:
            return False
        before, after = parse_json_container(written), parse_json_container(restored)
        return before is not None and after is not None and _lacks_a_masked_member(before, after)
    if isinstance(written, dict):
        return not isinstance(restored, dict) or any(
            _lacks_a_masked_member(item, restored.get(name)) for name, item in written.items()
        )
    return not isinstance(restored, list) or len(restored) != len(written) or any(
        map(_lacks_a_masked_member, written, restored)
    )


# An address as the text rule leaves it (scheme://***@host/path?***), alone or in a list of addresses.
_ADDRESS_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]{1,15}://\S+")
_MASK_IN_ADDRESS_RE = re.compile(r"://\*\*\*@|\?\*\*\*(?![^#,;])")


def is_only_a_mask(value: Any, key: Any) -> bool:
    """Whether the parameter ``key`` holds ``***`` where a credential belongs, so that a run would send the asterisks.

    That is ``***`` as the value of a secret's name, of all headers or query
    parameters or of a secret one among them, or of a secret name/value pair,
    and an address whose user info or query is ``***``. Asterisks anywhere
    else are text: a message, or a script that prints them.
    """
    if value == REDACTED:
        return is_secret_key(key) or holds_members(key)
    if holds_members(key):
        members = parse_json_container(value) if isinstance(value, str) else value
        if isinstance(members, (dict, list)):
            return _holds_a_masked_secret(members)
    if isinstance(value, str):
        text = value.strip()
        return _ADDRESS_RE.fullmatch(text) is not None and _MASK_IN_ADDRESS_RE.search(text) is not None
    return any(map(_is_a_masked_pair, value if isinstance(value, list) else (value,)))


def _holds_a_masked_secret(members: dict[str, Any] | list[Any]) -> bool:
    entries = members if isinstance(members, list) else [members]
    return any(
        _is_a_masked_pair(entry) or any(item == REDACTED and is_secret_key(name) for name, item in entry.items())
        for entry in entries if isinstance(entry, dict)
    )


def _is_a_masked_pair(item: Any) -> bool:
    return isinstance(item, dict) and _names_a_secret(item) and any(
        str(name).lower() == _PAIR_VALUE_KEY and member == REDACTED for name, member in item.items()
    )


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
# stays. "pass" is read the same way as "pwd": a flag (--pass, openssl's
# -pass, --ftp-pass) or the end of a longer name after a separator (DB_PASS,
# ASPERA_SCP_PASS), and SSHPASS; so "bypass", "--pass-through", "PASS" in a
# VCF and "tests pass: 12" stay. "bearer" names a secret as a flag only
# (curl's --oauth2-bearer). An option written in camelCase names a secret
# when it ends in Token, Secret or Passphrase, or in Key after api, access,
# secret, private or account (--accessToken, --clientSecret, --accountKey);
# --sortKey stays, as --sort-key does.
#
# A quoted value is read to its closing quote: a double-quoted one past an
# escaped quote ("it\"s"), a single-quoted one to the end of its shell word
# (_SINGLE_QUOTED), and so is a bare value that stands inside a quoted word
# ('--password=it'"'"'s'). A bare value ends at a comma that begins the next
# pair of a list ("user=alice,password=x,host=db": host stays). A look-ahead
# for a letter or digit is lazy: a greedy one reads to the end of the text and
# back from every name.
_SECRET_KEYWORD = SECRET_TEXT_KEYWORD
_CAMEL_CASE_SECRET = (
    r"[A-Za-z0-9]+(?-i:Token|Secret|Passphrase)"
    r"|[A-Za-z0-9]*(?-i:[Aa]pi|[Aa]ccess|[Ss]ecret|[Pp]rivate|[Aa]ccount)(?-i:Key)"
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
# Quotes written behind backslashes, as inside a double-quoted script
# (bash -c "tool --password \"two words\"") or a request body in one
# (curl -d "{\"password\": \"x\"}"), with more backslashes for each quoting
# around it. The value ends at the same run of backslashes with the same quote:
# a longer run is a quote inside it, a shorter one ends the text around it, and
# the other kind of quote is part of it ("it\'s"). A value that ends in neither
# its closing quote nor the end of the line is none: the quote belongs to a
# search pattern (grep 'password=\"' conf), and what follows is another text.
# Five quotings inside each other are 31 backslashes; without a limit a text of
# ever longer runs, none with a partner, would be read again from each of them.
_ESCAPED_QUOTE = r"""(?P<esc>\\{1,31})(?P<quote>["'])"""
_IN_QUOTES = r"""(?:[^\\"'\n]|\\+(?!["'\\])|(?P=esc)\\+(?P=quote)|\\*(?!(?P=quote))["'])"""
_QUOTES_END = r"(?=(?P=esc)(?P=quote)|\n|\Z)"
# What stands where a credential would and is none as a whole: a shell or
# batch variable, a command substitution, a template's placeholder (Python,
# Jinja, printf) or a word in angle brackets. It is no password and says how
# the script gets one. The forms that hid a variable before go on hiding it.
_REFERENCE = (
    r"(?:\$[A-Za-z0-9_]+|\$\{[^{}\n]*\}|\$\([^()\n]*\)|\{\{?[^{}\n]*\}?\}|<[^<>\n]*>|%[A-Za-z0-9_]+%|%[-0-9.]*[A-Za-z])"
)
_REFERENCE_RE = re.compile(_REFERENCE)
# Punctuation behind a bare word that is not part of it.
_WORD_END = r"[.,:;!?)\]}]*"
_BARE_REFERENCE_RE = re.compile(rf"{_REFERENCE}[\\.,:;!?)\]}}]*")
# The two ways a secret is named: as an option, and as the name in front of
# "=" or ":". redact_argument_list reads single arguments with the same names.
_OPTION_NAME = rf"--?(?:[A-Za-z0-9]+[._-])*(?:{_SECRET_KEYWORD}|pwd|pass|bearer|{_CAMEL_CASE_SECRET})"
_SECRET_NAME = rf"(?:(?:[A-Za-z0-9]+[._-])*{_SECRET_KEYWORD}|(?:[A-Za-z0-9]+[._-])+(?:pwd|pass)|sshpass)"
# A name in escaped quotes belongs to a value in escaped quotes, or to the bare
# value of a JSON member (_BARE_MEMBER_RE).
_NAME_QUOTE = r"""(?:["']?|\\+["'](?=[ \t]*[=:][ \t]*\\+["']))"""
_ASSIGNED_NAME = (
    rf"""(?:{_SECRET_NAME}{_NAME_QUOTE}[ \t]*[=:][ \t]*"""
    rf"""|pwd{_NAME_QUOTE}[ \t]*=[ \t]*(?!(?:\\*["'])?(?:[/~]|\\(?!\\*["'])|\.\.?[/\\]|[A-Za-z]:[/\\])))"""
)
# The name of a pair in a list of NAME=value pairs.
_PAIR_NAME = r"[A-Za-z_][A-Za-z0-9_.-]*"
_KEYWORD_VALUE_RE = re.compile(
    rf"""
    (?<![A-Za-z0-9_./\\-])
    (?P<name>
        {_OPTION_NAME}(?:=|\s+(?!-))
      | {_ASSIGNED_NAME}
    )
    (?:
        {_ESCAPED_QUOTE}(?P<escaped>{_IN_QUOTES}+){_QUOTES_END}
      | (?P<value>
            "(?={_DOUBLE_QUOTED}*?[A-Za-z0-9]){_DOUBLE_QUOTED}+
          | '(?:(?=[^'\n]*?[A-Za-z0-9])|(?=[^'\n]*{_QUOTE_BREAK})){_SINGLE_QUOTED}+
          | (?![|>][-+0-9]{{1,2}}(?:[ \t]+\#|[ \t]*\r?\n))  # the header of a YAML block (_mask_named_lines)
            (?=[^\s;&'"]*?[A-Za-z0-9])(?:[^\s;&'",]|,(?!{_PAIR_NAME}=))+(?:{_QUOTE_BREAK}{_SINGLE_QUOTED}*)?
        )
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)
# {"pin_password": 1234, "a": 1}, {"password": [1, 2], "a": 1}: numbers that are the value of a member, and the
# punctuation around them, which the bare word above takes in. The same stands behind a text that ends in a secret's
# name (["password:", 1], "a"): the quote that closes that text is no opening one. In Python a call may stand there too,
# up to the quote of its first argument: {'password': SecretStr('x')}. A line end may be written as \n. A number right
# behind a closing bracket is no member of anything, and the bare word is masked as one.
_MEMBER_NAME_END_RE = re.compile(r"""["'][ \t]*:[ \t]*\Z""")
_PRINTED_NUMBER = rf"(?:{_JSON_NUMBER}|true|false|null|True|False|None)(?![A-Za-z0-9_.+-])"
_PRINTED_NUMBER_RE = re.compile(_PRINTED_NUMBER)
_BETWEEN_TEXTS = (
    rf"(?:[ \t\r,:(\[{{]|[)\]}}](?![ \t]*[A-Za-z0-9*-])|\\+[nrt]|{re.escape(REDACTED)}|{_PRINTED_NUMBER})"
)
_BETWEEN_TEXTS_RE = re.compile(rf"{_BETWEEN_TEXTS}++")
_BEHIND_A_TEXT_RE = re.compile(rf"(?P<quote>[\"']?)(?P<between>[ \t\r]*[,\])}}]{_BETWEEN_TEXTS}*+)")
_CALL_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.]*\(")
# {\"pin_password\": 1234}: such a value ends where its member does.
_BARE_MEMBER_RE = re.compile(
    rf"""(?P<name>(?<![A-Za-z0-9_./\\-]){_SECRET_NAME}\\+["'][ \t]*[=:][ \t]*)"""
    rf"""(?P<value>{_REFERENCE}(?=[\s;&"',}}\]\\]|\Z)|[^\s;&"',}}\]\\]+)""",
    re.IGNORECASE,
)
# "pass" and "pwd" on their own name a password as a quoted member
# ({'pass': 'x'}, $login['pass'] = "x"), in a form body (user=a&pass=x) and
# beside a user name (_mask_named_lines), and never with such a value: a yes, a
# result or a count of a quality report, or the working directory.
_NO_PASSWORD_RE = re.compile(
    r"yes|no|true|false|none|null|ok|passed|fail|failed|[0-9][0-9.,:/%+-]*"
    r"|(?:[/~]|\.\.?[/\\]|[A-Za-z]:[/\\]|\\\\)[^\n]*",
    re.IGNORECASE,
)
_QUOTED_PASS_RE = re.compile(
    rf"""(?P<name>(?<!\\)\\*["'](?:pass|pwd)\\*["']\]?[ \t]*(?:=>|[:=])[ \t]*)"""
    rf"""(?P<esc>\\{{0,31}})(?P<quote>["'])(?P<value>{_IN_QUOTES}+){_QUOTES_END}""",
    re.IGNORECASE,
)
# Without a "?" or "&" in front it is one of a form body only when a "&"
# follows, which is asked for behind the match: a look-ahead would read the
# rest of the text again from every "pass=".
_FORM_PASS_RE = re.compile(
    r"""(?P<name>(?:(?P<mark>[?&])|(?<![A-Za-z0-9_./\\-]))(?:pass|pwd)=)(?P<value>[^\s&"'#;<>\\]+)""", re.IGNORECASE
)
# A line that ends behind a secret's name: with the header of a YAML block
# ("password: |", also "- password: >-  # comment"), or with nothing, so that
# its value stands on the line below. The column is that of the name.
_NAMED_LINE_RE = re.compile(
    rf"""(?P<column>[ \t]*(?:-[ \t]+)*)(?P<quote>["']?)(?P<name>{_SECRET_NAME}|pass|pwd)(?P=quote)[ \t]*:"""
    r"""(?P<block>[ \t]*[|>][-+0-9]{0,2})?(?:[ \t]+#[^\n]*)?[ \t]*\r?""",
    re.IGNORECASE,
)
# Whether a text has such a line at all; most logs have none.
_NAME_ABOVE_RE = re.compile(r":[ \t]*(?:[|>][-+0-9]{0,2}[ \t]*)?(?:#|\r?\n)")
# One word or one string in quotes, with a comma or semicolon and a comment behind it.
_LONE_VALUE_RE = re.compile(
    rf"""(?:"(?P<double>{_DOUBLE_QUOTED}+)"|'(?P<single>(?:[^'\n]|'')+)'|(?P<word>[^ \t\r\f\v]+?))"""
    r"""[,;]?(?:[ \t]+#[^\n]*)?[ \t]*\r?"""
)
# What stands below a name and is a list, an object, an alias, a tag, a block or an option, not a value.
_NO_VALUE_BELOW_RE = re.compile(r"[#\[{&*!|>-]")
_PAIR_LINE_RE = re.compile(
    rf"""(?P<column>[ \t]*(?:-[ \t]+)*)(?:(?:export|set)[ \t]+)?(?P<quote>["']?)(?P<name>{_PAIR_NAME})(?P=quote)"""
    r"""[ \t]*[:=][ \t]*(?P<value>[^\n]*)""",
    re.IGNORECASE,
)
# A line of one word that is the next setting and not the value of the name above
# it: a variable in capitals with a value. "=" at the end pads a key in base64.
_VARIABLE_LINE_RE = re.compile(r"[A-Z_][A-Z0-9_]*=[^=\s]")
_USER_NAMES = frozenset({"user", "username", "user_name", "login"})
_PASS_NAMES = frozenset({"pass", "pwd"})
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
_TOKEN_COLON_RE = re.compile(r"""token(?:\\*["'])?[ \t]*:[ \t]+""", re.IGNORECASE)
_PLAIN_WORD_RE = re.compile(r"""["']?(?:[A-Z]?[a-z]+|[A-Z]+)[.,:!?)\]]*""")
# A yes or no after any keyword says whether there is one: MySQL's "Access
# denied for user 'admin'@'host' (using password: YES)". The brackets of JSON
# may stand behind it: [{"password":null},{"a":1}].
_NO_VALUE_RE = re.compile(r"""["']?(?:yes|no|true|false|none|null)[.,:!?)\[\]{}]*""", re.IGNORECASE)
# The payload of HTTP basic authentication is the user name and password,
# base64 encoded: short, so no other rule recognises it.
_BASIC_AUTH_RE = re.compile(r"""(\bAuthorization\s*[:=]\s*["']?Basic\s+)[A-Za-z0-9+/=._~-]+""", re.IGNORECASE)
# HTTP reads the scheme name in any case: "authorization: bearer x" and
# "Authorization: BEARER x" carry a token as "Authorization: Bearer x" does,
# whatever its length. Without the header name only "Bearer" (as written by
# HTTP clients) is read as one, so "invalid bearer credentials" stays.
_BEARER_AUTH_RE = re.compile(r"""(\bAuthorization\s*[:=]\s*["']?)bearer\s+[A-Za-z0-9._~+/=-]+""", re.IGNORECASE)
# An authorization header with any other scheme (Token, ApiKey, Digest,
# AWS4-HMAC-SHA256) or none, also as Proxy-Authorization and
# HTTP_AUTHORIZATION. The scheme's name stays: letters, with hyphens, or one
# of the few that hold a digit. In quotes ("Authorization: Token x") or as a
# quoted member ('Authorization': 'Token x') the credential is all of the rest
# up to the closing quote.
_AUTHORIZATION_NAME = r"(?<![A-Za-z0-9_-])(?:[A-Za-z0-9]+[_-])*Authorization"
_SCHEME = r"(?:(?:AWS4|SCRAM)-[A-Za-z0-9-]+|OAuth2|[A-Za-z]+(?:-[A-Za-z]+)*)"
_SCHEME_AND_BLANK_RE = re.compile(rf"({_SCHEME})[ \t]+", re.IGNORECASE)
_QUOTED_AUTHORIZATION_RES = tuple(
    re.compile(rf"(?P<head>{head})(?P<value>{_IN_QUOTES}+)", re.IGNORECASE)
    for head in (
        rf"""(?<!\\)(?P<esc>\\*)(?P<quote>["']){_AUTHORIZATION_NAME}[ \t]*[:=][ \t]*""",
        rf"""{_AUTHORIZATION_NAME}(?:\\*["'])?\]?[ \t]*[:=][ \t]*(?P<esc>\\*)(?P<quote>["'])(?![ \t])""",
    )
)
_SCHEME_ALONE_RE = re.compile("Basic|Bearer|Digest|Token|ApiKey", re.IGNORECASE)
# Without quotes it is the word after the scheme, or the scheme's list of
# parameters (Digest username="ada", response="x"). Such a line may as well be
# a sentence, so a plain word or a status code there is none: "Authorization:
# required", "Authorization: 401 Unauthorized", "Authorization: Token expired".
_HEADER_PARAMETER = r"""[A-Za-z0-9_-]+=(?:"(?:[^"\\\n]|\\.)*"|\\+"[^"\n]*"|[^\s"',\\&]+)"""
_HEADER_WORD = r"""[^\s"'`\\&;]+"""
_HEADER_VALUE = (
    rf"""(?:{_REFERENCE}(?=[\s"'\\&;,.)\]}}]|\Z)"""
    rf"""|{_HEADER_PARAMETER}(?:[ \t]*,[ \t]*{_HEADER_PARAMETER})*(?:{_HEADER_WORD})?|{_HEADER_WORD})"""
)
_BARE_AUTHORIZATION_RE = re.compile(
    rf"""(?P<head>{_AUTHORIZATION_NAME}(?:\\*["'])?\]?[ \t]*[:=][ \t]*)"""
    rf"""(?P<first>{_HEADER_VALUE})(?:(?P<gap>[ \t]+)(?:(?P<second>{_HEADER_VALUE})|(?=\\*["'])))?""",
    re.IGNORECASE,
)
# The scheme bare and its credential in quotes: Authorization: Token "x".
_QUOTED_CREDENTIAL_RE = re.compile(
    rf"""(?P<head>{_AUTHORIZATION_NAME}(?:\\*["'])?\]?[ \t]*[:=][ \t]*{_SCHEME}[ \t]+(?P<open>\\*["']))"""
    r"""(?P<value>[A-Za-z0-9][^\s"'\\]*)(?=(?P=open))""",
    re.IGNORECASE,
)
_PLAIN_HEADER_WORD_RE = re.compile(rf"(?:[A-Z]?[a-z]+|[A-Z]+|[0-9]{{1,3}}){_WORD_END}")
# What code writes there: "authorization": request.headers.get("x").
_CODE_IN_HEADER_RE = re.compile(r"[a-z_]+(?:\.[a-z_]+)+\[?|.*(?:\(|://).*")
_LETTERS_RE = re.compile("[A-Za-z]+")
# A cookie holds a login as often as a language, so every value of a Cookie
# header and the first one of Set-Cookie go. The names stay, and so do the
# attributes of Set-Cookie (Path=/, HttpOnly), an entry that is no pair
# ("Cookie: flag; sid=x") and a sentence after "Cookie:". A value may stand in
# quotes; the rest of an entry behind it ("name=John Smith") is stepped over.
_COOKIE_HEAD_RE = re.compile(
    r"""(?<![A-Za-z0-9_-])(?P<set>Set-)?Cookie(?:\\*["'])?[ \t]*:[ \t]*(?:\\*["'])?""", re.IGNORECASE
)
_COOKIE_VALUE = rf"""(?:{_REFERENCE}(?=[\s;"'\\]|\Z)|[^\s;"'\\]*)"""
_COOKIE_ENTRY_RE = re.compile(
    r"""[ \t]*(?:(?:(?!://)[^\s=;,"'\\])+="""
    rf"""(?:(?P<open>\\*")(?P<quoted>{_COOKIE_VALUE})(?P=open)|"?(?P<bare>{_COOKIE_VALUE})))?[^;\n"'\\]*(?P<more>;)?"""
)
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
# A quoted word that holds "curl" may be a whole script, given to a shell
# (bash -c '...', ssh host "...", and the engine's own wrapping of a shell
# command for an environment): inside it "&&", ";" and "|" end commands of
# the script, which the quotes hide from the reading above. Such a word is
# read again as the script it quotes (_script_view), nested up to
# _SCRIPT_DEPTH times, so "curl x && pip install -U git+https://h/p" quoted
# as one word ends curl's command at "&&" as it does unquoted.
#
# In a script whose own quotes are missing (a line cut off before its closing
# quote) the quotes behind backslashes pair up: \"A: b; c\" ends no command.
#
# Masking stays linear in the length of the text: no part of it is read again
# from each "curl" or "sshpass" in front of it, nor from each user flag.
_CURL_WORD_RE = re.compile(r"\bcurl\b")
_ESCAPED_SPAN = r"""\\"(?:(?!\\")[^\n])*\\\""""
_COMMAND_TOKEN_RE = re.compile(
    rf"""{_ESCAPED_SPAN}|\\(?:\r?\n|.)|'[^'\n]*'|"{_DOUBLE_QUOTED}*"|(?P<end>[\n|;&])"""
)
_SCRIPT_DEPTH = 3
_SEPARATOR_RE = re.compile(r"[\n|;&]")
# The rest of a shell word after one of its quoted parts.
_WORD_TAIL_RE = re.compile(rf"""(?:[^\s"'\\]|\\(?:\r?\n|.)|'[^'\n]*'|"{_DOUBLE_QUOTED}*")*""")
_BLANKS = " \t\n\r\f\v"
# The quoting of a shell word: its single- and double-quoted parts and the
# characters a backslash escapes; inside double quotes a backslash escapes
# only these five.
_WORD_QUOTING_RE = re.compile(rf"""'([^'\n]*)'|"({_DOUBLE_QUOTED}*)"|((?:\\(?:\r?\n|.))+)""")
_ESCAPED_CHARACTER_RE = re.compile(r"\\(\r?\n|.)")
_DOUBLE_QUOTED_ESCAPE_RE = re.compile(r"""\\([$`"\\\n])""")
_DOUBLE_QUOTED_ESCAPES_RE = re.compile(rf"(?:{_DOUBLE_QUOTED_ESCAPE_RE.pattern})+")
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
# The flag alone, which is looked for first: whose it is, is known before what
# follows is read.
_CURL_FLAG_RE = re.compile(
    rf"""\s(?:{_CURL_SHORT_USER}|{_CURL_LONG_USER}(?=[=\s\\])|'(?:{_CURL_SHORT_USER}|{_CURL_LONG_USER}=))"""
)
# A quoted user name is read up to this length: one without a colon would be
# read to the end of its line again from every flag inside it.
_USER_NAME = "{0,1000}:"
_CURL_USER_RE = re.compile(
    rf"""\s(?:(?:{_CURL_SHORT_USER}(?:=|{_GAP}*)|{_CURL_LONG_USER}(?:=|{_GAP}+))"""
    rf"""(?:"(?:[^:"\\\n]|\\.){_USER_NAME}(?P<double>{_DOUBLE_QUOTED}+)"""
    rf"""|'(?:[^:'\n]|{_QUOTE_BREAK}){_USER_NAME}(?P<single>{_SINGLE_QUOTED}+)"""
    rf"""|{_ESCAPED_QUOTE}(?:(?!:){_IN_QUOTES}){_USER_NAME}(?P<escaped>{_IN_QUOTES}+){_QUOTES_END}"""
    rf"""|[^\s:"']*:(?P<bare>{_SHELL_WORD}))"""
    # The flag quoted together with its value as one word ('-ualice:two words').
    rf"""|'(?:{_CURL_SHORT_USER}|{_CURL_LONG_USER}=)(?:[^:'\n]|{_QUOTE_BREAK}){_USER_NAME}(?P<quoted>{_SINGLE_QUOTED}+))"""
)
# sshpass and the options it takes before -p, each read once, then -p and the
# password. Without a -p the match still takes the options, so a long run of
# them is not read again from the next "sshpass" among them.
_SSHPASS_RE = re.compile(
    rf"""\bsshpass(?:(?:\s|\\\r?\n)+-(?:[fdP]{_GAP}*\S+|[ehvV]\S*))*"""
    rf"""(?:(?:\s|\\\r?\n)+(?:-p{_GAP}*"""
    rf"""(?:"(?P<double>{_DOUBLE_QUOTED}+)|'(?P<single>{_SINGLE_QUOTED}+)"""
    # Where quotes without a backslash follow in the word, they pair up as the shell pairs them.
    rf"""|(?!(?:[^\s"'\\]|\\.)*(?:"{_DOUBLE_QUOTED}*"|'[^'\n]*')){_ESCAPED_QUOTE}"""
    # A quote without one behind the closing quote ends the text around the word.
    rf"""(?P<escaped>{_IN_QUOTES}++(?:(?P<tail>(?P=esc)(?P=quote)(?:[^\s"'\\]|\\.)+)|{_QUOTES_END}))"""
    rf"""|(?P<bare>{_SHELL_WORD}))|'-p(?P<quoted>{_SINGLE_QUOTED}+)))?"""
)
_PASSWORD_GROUPS = ("double", "single", "escaped", "bare", "quoted")
# scheme://, optional user info, host and path, optional query string. The
# scheme is bounded so a long dotted word is not rescanned from every dot. The
# user info ends at the last "@" in front of the path, since a password may
# hold one; the "@" of an image digest (docker://ubuntu@sha256:...) ends none.
# A comma or semicolon in front of the next address of a list ends the host,
# and in front of one with user info also the query.
_URL_SCHEME = "[A-Za-z][A-Za-z0-9+.-]{1,15}://"
_URL_RE = re.compile(
    rf"""\b({_URL_SCHEME})((?:[^\s/?#@'"<>]*@(?!sha256:))+)?((?:[^\s?#'"<>,;]|[,;](?!{_URL_SCHEME}))*)"""
    rf"""(\?(?:[^\s#'"<>,;]|[,;](?!{_URL_SCHEME}[^\s/?#@'"<>]*@))*)?"""
)
# Query parameters that sign or authorise a URL besides those
# :func:`is_secret_key` knows: X-Amz-Signature, X-Goog-Signature, Azure's sig.
_SIGNATURE_PARTS = frozenset(URL_SIGNATURE_PARTS)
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


def _mask_url_password(match: re.Match[str]) -> str:
    """Mask the password of a URL's user info, or all of it where it is one word (a token), and each signature in its query."""
    scheme, user_info, location, query = match.groups()
    if user_info:
        name, colon, _ = user_info[:-1].partition(":")
        user_info = f"{name + colon if colon else ''}{REDACTED}@"
    return f"{scheme}{user_info or ''}{location}{_QUERY_PARAMETER_RE.sub(_mask_signature, query or '')}"


_QUERY_PARAMETER_RE = re.compile("([^?&;=]+)=([^&;]+)")


def _mask_signature(match: re.Match[str]) -> str:
    name, value = match.groups()
    return f"{name}={REDACTED}" if _signs_a_url(name) and _is_credential(value) else match.group(0)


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


def _mask_certain_secrets(text: str, mask_url: Callable[[re.Match[str]], str]) -> str:
    """The rules that every reader of a text applies; only a URL is read in more than one way."""
    text = _mask_printed_argument_lists(text)
    text = _SECRET_SHAPE_RE.sub(REDACTED, text)
    text = _BASIC_AUTH_RE.sub(rf"\g<1>{REDACTED}", text)
    text = _BEARER_AUTH_RE.sub(rf"\g<1>{REDACTED}", text)
    text = _mask_curl_passwords(text)
    text = _SSHPASS_RE.sub(_mask_sshpass_password, text)
    text = _QUOTED_OPTION_RE.sub(_mask_quoted_option, text)
    text = _KEYWORD_VALUE_RE.sub(_mask_keyword_value, text)
    if "\\" in text:
        text = _BARE_MEMBER_RE.sub(_mask_bare_member, text)
    text = _URL_RE.sub(mask_url, text)
    # Last, because these mask a whole word or header, and with it what the rules above go by.
    names = text.lower()
    if "authorization" in names:
        for quoted in _QUOTED_AUTHORIZATION_RES:
            text = quoted.sub(_mask_quoted_authorization, text)
        text = _QUOTED_CREDENTIAL_RE.sub(_mask_quoted_credential, text)
        text = _BARE_AUTHORIZATION_RE.sub(_mask_bare_authorization, text)
    if "cookie" in names:
        text = _mask_cookies(text)
    if _PASSWORD_PROGRAM_RE.search(names):
        text = _mask_program_passwords(text)
    if "pass" in names or "pwd" in names:
        text = _FORM_PASS_RE.sub(_mask_form_pass, _QUOTED_PASS_RE.sub(_mask_quoted_pass, text))
    return _mask_named_lines(text) if "\n" in text else text


def _is_credential(value: str) -> bool:
    """Whether what stands in a credential's place can be one: it holds a letter or a digit and is no reference to one."""
    return any(map(str.isalnum, value)) and _REFERENCE_RE.fullmatch(value) is None


def _is_header_credential(word: str) -> bool:
    """Whether a word behind the name of an authorization header is a credential, not one of a sentence, code or an address."""
    others = (_BARE_REFERENCE_RE, _PLAIN_HEADER_WORD_RE, _CODE_IN_HEADER_RE)
    return any(map(str.isalnum, word)) and not any(other.fullmatch(word) for other in others)


def _is_password(value: str) -> bool:
    """Whether the value behind "pass" or "pwd" is one, where a user name, quotes or a form body say that it may be."""
    return _is_credential(value) and _NO_PASSWORD_RE.fullmatch(value) is None


def _mask_quoted_pass(match: re.Match[str]) -> str:
    name, backslashes, quote, value = match.group("name", "esc", "quote", "value")
    return f"{name}{backslashes}{quote}{REDACTED}" if _is_password(value) else match.group(0)


def _mask_form_pass(match: re.Match[str]) -> str:
    in_a_form = match.group("mark") or match.string.startswith("&", match.end())
    return match.group("name") + REDACTED if in_a_form and _is_password(match.group("value")) else match.group(0)


def _mask_named_lines(text: str) -> str:
    names = text.lower()
    may_name_a_user = ("pass" in names or "pwd" in names) and ("user" in names or "login" in names)
    if not may_name_a_user and not _NAME_ABOVE_RE.search(text):
        return text
    return _NamedLines(text, may_name_a_user).masked()


@dataclass
class _Run:
    """The lines "name: value" or "name = value" below each other in one column, and those of them that may hold a password."""

    column: int
    names_a_user: bool = False
    # Whether nothing stands behind its last name ("roles:"), so that a list below it may stand in the same column.
    opens_a_list: bool = False
    passwords: list[tuple[int, re.Match[str]]] = field(default_factory=list)


class _NamedLines:
    """The lines of a text, read once from the first to the last to mask the values that only the lines around them tell.

    These are a YAML block and a value on a line of its own, below a secret's
    name, and "pass" beside a user name.
    """

    def __init__(self, text: str, may_name_a_user: bool) -> None:
        self._lines = text.split("\n")
        # None where a line belongs to a block that is masked as a whole.
        self._shown: list[str | None] = [*self._lines]
        self._may_name_a_user = may_name_a_user
        # The runs that go on, each deeper than the one before it.
        self._runs: list[_Run] = []

    def masked(self) -> str:
        read_from = 0
        for index, line in enumerate(self._lines):
            if index < read_from:
                continue
            named = _NAMED_LINE_RE.fullmatch(line) if ":" in line else None
            if named:
                read_from = self._mask_below(index, named)
            if self._may_name_a_user:
                self._read_pair(index, line, named is None)
        self._end_runs(-1)
        return "\n".join(line for line in self._shown if line is not None)

    def _mask(self, index: int, value: re.Match[str]) -> None:
        line, (start, end) = self._lines[index], value.span(value.lastgroup or 0)
        self._shown[index] = f"{line[:start]}{REDACTED}{line[end:]}"

    def _mask_below(self, index: int, named: re.Match[str]) -> int:
        """Mask the block, or the one value, below the name on line *index*; the line to read on from."""
        column, is_block = named.end("column"), named.group("block") is not None
        first = last = 0
        for below in range(index + 1, len(self._lines)):
            line = self._lines[below]
            if _is_blank(line):
                continue
            if _indentation(line) <= column or (first and not is_block):
                break
            first, last = first or below, below
        else:
            below = len(self._lines)
        if not first:
            # A value can also stand in the name's own column, which no
            # indentation sets apart: "password:" with the password flush left
            # on the next line. Only a line that is a value of its own counts.
            if not is_block and below < len(self._lines) and _indentation(self._lines[below]) == column:
                self._mask_lone_value(below, named, goes_on=False, own_column=True)
            return index + 1
        line = self._lines[first]
        start = _indentation(line)
        is_credential = _is_password if named.group("name").lower() in _PASS_NAMES else _is_credential
        if is_block:
            if is_credential("\n".join(self._lines[first : last + 1]).strip(f"{_LINE_BLANKS}\n")):
                self._shown[first] = line[:start] + REDACTED + ("\r" if line.endswith("\r") else "")
                self._shown[first + 1 : last + 1] = [None] * (last - first)
            return last + 1
        # Another line as deep as this one: a value of more than one line, or no value.
        goes_on = below < len(self._lines) and _indentation(self._lines[below]) > column
        self._mask_lone_value(first, named, goes_on=goes_on, own_column=False)
        return index + 1

    def _mask_lone_value(
        self, below: int, named: re.Match[str], *, goes_on: bool, own_column: bool
    ) -> None:
        """Mask the one value on line *below*, which stands under the name on the line above it."""
        line = self._lines[below]
        start = _indentation(line)
        if goes_on or _NO_VALUE_BELOW_RE.match(line, start):
            return
        lone = _LONE_VALUE_RE.fullmatch(line, start)
        if lone is None:
            return
        if own_column and _VARIABLE_LINE_RE.match(line, start):
            # In the name's own column the next setting may stand, which is no
            # value of the one above it: "host: example.org" is no single word,
            # and HOST=example.org a variable. "hunter2:extra" may be either a
            # setting without its blank or a password, and is hidden.
            return
        value = lone.group(lone.lastgroup or 0)
        is_credential = _is_password if named.group("name").lower() in _PASS_NAMES else _is_credential
        if not value.endswith(":") and not _is_no_secret(f"{named.group('name')}: ", value) and is_credential(value):
            self._mask(below, lone)

    def _read_pair(self, index: int, line: str, has_a_value: bool) -> None:
        """Take a line into the run it belongs to, and end the runs that end with it."""
        if _is_blank(line):
            return self._end_runs(-1)
        column = _indentation(line)
        if line.startswith("#", column):
            return
        pair = _PAIR_LINE_RE.fullmatch(line)
        # A deeper line, a list or a text below one of the names of a run, does not end it.
        self._end_runs(column)
        if (pair is None or line.startswith("-", column)) and not self._is_item_of_a_run(line, column):
            self._end_runs(column - 1)
        if pair is None:
            return
        column = pair.end("column")
        self._end_runs(column)
        if not self._runs or self._runs[-1].column < column:
            self._runs.append(_Run(column))
        name, value = pair.group("name").lower(), pair.group("value").strip(_LINE_BLANKS)
        is_empty = not value or value.startswith("#")
        self._runs[-1].opens_a_list = is_empty and line[: pair.start("value")].rstrip(_LINE_BLANKS).endswith(":")
        if name in _USER_NAMES and not is_empty:
            self._runs[-1].names_a_user = True
        elif name in _PASS_NAMES and has_a_value and (lone := _LONE_VALUE_RE.fullmatch(line, pair.start("value"))):
            if _is_password(lone.group(lone.lastgroup or 0)):
                self._runs[-1].passwords.append((index, lone))

    def _is_item_of_a_run(self, line: str, column: int) -> bool:
        """Whether *line* is an item of a list that YAML lets stand in the column of the name above it."""
        run = self._runs[-1] if self._runs else None
        is_item = line.startswith("-", column) and _is_blank(line[column + 1 : column + 2])
        return is_item and run is not None and run.column == column and run.opens_a_list

    def _end_runs(self, column: int) -> None:
        """End the runs that stand deeper than *column*: what follows does not belong to them."""
        while self._runs and self._runs[-1].column > column:
            run = self._runs.pop()
            if run.names_a_user:
                for index, value in run.passwords:
                    self._mask(index, value)


_LINE_BLANKS = " \t\r"


def _is_blank(line: str) -> bool:
    return not line.strip(_LINE_BLANKS)


def _indentation(line: str) -> int:
    return len(line) - len(line.lstrip(" \t"))


def _mask_quoted_credential(match: re.Match[str]) -> str:
    return match.group("head") + REDACTED if _is_header_credential(match.group("value")) else match.group(0)


def _mask_quoted_authorization(match: re.Match[str]) -> str:
    head, value = match.group("head", "value")
    scheme = _SCHEME_AND_BLANK_RE.match(value)
    start = scheme.end() if scheme else 0
    if not _is_credential(value[start:].strip()) or _SCHEME_ALONE_RE.fullmatch(value):
        return match.group(0)
    # A bearer token is masked together with its scheme, as _BEARER_AUTH_RE does.
    return head + (REDACTED if scheme and scheme.group(1).lower() == "bearer" else value[:start] + REDACTED)


def _mask_bare_authorization(match: re.Match[str]) -> str:
    head, first, gap, second = match.group("head", "first", "gap", "second")
    scheme = _SCHEME_AND_BLANK_RE.fullmatch(first + " ")
    hides_second = second is not None and _is_header_credential(second)
    if scheme and second and not _PLAIN_HEADER_WORD_RE.fullmatch(second):
        if not hides_second:
            return match.group(0)
        return head + _mask_word(second) if first.lower() == "bearer" else head + first + gap + _mask_word(second)
    # Letters in front of a plain word are a sentence, and in front of a quote a scheme (f"Authorization: Token {x}").
    if (gap and _LETTERS_RE.fullmatch(first)) or not _is_header_credential(first):
        return match.group(0)
    return f"{head}{_mask_word(first)}{gap or ''}{_mask_word(second) if hides_second else second or ''}"


def _mask_word(word: str) -> str:
    """The mask of a bare word, with the punctuation behind it."""
    if word.startswith(("[", "(")) and _BETWEEN_TEXTS_RE.fullmatch(word):
        # A list of numbers in a printed object: {"Authorization": [1, 2], "a": 1}.
        return _PRINTED_NUMBER_RE.sub(REDACTED, word)
    return REDACTED + word[len(word.rstrip(".,:;!?)]}")) :]


def _mask_cookies(text: str) -> str:
    pieces: list[str] = []
    copied = 0
    for start, end in _cookie_values(text):
        pieces += (text[copied:start], REDACTED)
        copied = end
    return "".join((*pieces, text[copied:]))


def _cookie_values(text: str) -> Iterator[tuple[int, int]]:
    """Where the values of cookies stand in *text*, from left to right."""
    heads = list(_COOKIE_HEAD_RE.finditer(text))
    # The entries of a header end with its line, with the quote around it, or where the next header begins.
    for head, end in zip(heads, [*(head.start() for head in heads[1:]), len(text)]):
        position = head.end()
        while entry := _COOKIE_ENTRY_RE.match(text, position, end):
            value = "bare" if entry.group("quoted") is None else "quoted"
            if _is_credential(entry.group(value) or ""):
                yield entry.span(value)
            if head.group("set") or not entry.group("more"):
                break
            position = entry.end()


@dataclass
class _Script:
    """A quoted word read as the script it quotes: where it is, and where its commands end."""

    start: int
    end: int
    ends: list[int]


def _read_commands(text: str, offset: int, curls: list[int], depth: int, scripts: list[list[_Script]]) -> list[int]:
    """Where the commands of *text* end, as positions in the whole text (*text* starts at *offset*).

    Each quoted word of *text* that holds a curl is read as a script and
    added to ``scripts[depth]``, its own scripts to the next level.
    """
    ends: list[int] = []
    quoted_starts: list[int] = []
    quoted_ends: list[int] = []
    for token in _COMMAND_TOKEN_RE.finditer(text):
        if token.lastgroup == "end":
            ends.append(offset + token.start())
        elif text[token.start()] != "\\":
            quoted_starts.append(token.start())
            quoted_ends.append(token.end())
    if depth == _SCRIPT_DEPTH or not quoted_starts:
        return ends
    read_up_to = 0
    for curl in curls[bisect_left(curls, offset) : bisect_left(curls, offset + len(text))]:
        local = curl - offset
        quoted = bisect_right(quoted_starts, local) - 1
        if local < read_up_to or quoted < 0 or local >= quoted_ends[quoted]:
            continue
        word_start = _word_start(text, quoted_starts, quoted_ends, quoted, read_up_to)
        match = _WORD_TAIL_RE.match(text, quoted_ends[quoted])
        word_end = match.end() if match else quoted_ends[quoted]
        read_up_to = word_end
        # Without a separator in it no command of the script ends inside it.
        if _SEPARATOR_RE.search(text, word_start, word_end):
            view = _script_view(text[word_start:word_end])
            inner = _read_commands(view, offset + word_start, curls, depth + 1, scripts)
            scripts[depth].append(_Script(offset + word_start, offset + word_end, inner))
    return ends


def _word_start(text: str, quoted_starts: list[int], quoted_ends: list[int], quoted: int, bound: int) -> int:
    """Where the shell word that holds quoted part *quoted* begins, not before *bound*.

    A blank ends the word unless it stands inside a quoted part; each gap
    between two quoted parts is searched once.
    """
    while True:
        previous = quoted - 1
        gap_start = quoted_ends[previous] if previous >= 0 and quoted_ends[previous] > bound else bound
        blank = max(text.rfind(character, gap_start, quoted_starts[quoted]) for character in _BLANKS)
        if blank >= 0:
            return blank + 1
        if gap_start == bound:
            return bound
        quoted = previous


def _script_view(word: str) -> str:
    """The script a shell word quotes, its own quoting characters replaced by NUL.

    The view is as long as the word, so a position in it is a position in
    the word. What the word's quotes held is kept: the script's own quotes
    (an apostrophe written '"'"'), separators and escapes. A run of escapes is
    as many NUL and then the characters it stands for.
    """

    def unquote(part: re.Match[str]) -> str:
        single, double, escaped = part.groups()
        if single is not None:
            return f"\0{single}\0"
        if double is not None:
            return f"\0{_DOUBLE_QUOTED_ESCAPES_RE.sub(unescape_quoted, double)}\0"
        return unescape(escaped, _ESCAPED_CHARACTER_RE)

    def unescape_quoted(run: re.Match[str]) -> str:
        return unescape(run.group(), _DOUBLE_QUOTED_ESCAPE_RE)

    # The characters of a run stay side by side: what stands for a backslash
    # and a quote (\\\") is an escaped quote of the script.
    def unescape(run: str, escape: re.Pattern[str]) -> str:
        characters = escape.sub(r"\1", run)
        return "\0" * (len(run) - len(characters)) + characters

    return _WORD_QUOTING_RE.sub(unquote, word)


def _command_start(position: int, ends: list[int], scripts: list[list[_Script]]) -> int:
    """Where the innermost command that holds *position* starts."""
    separators_before = bisect_left(ends, position)
    start = ends[separators_before - 1] + 1 if separators_before else 0
    for level in scripts:
        index = bisect_right(level, position, key=lambda script: script.start) - 1
        if index < 0 or position >= level[index].end:
            break
        script = level[index]
        separators_before = bisect_left(script.ends, position)
        if separators_before:
            start = max(start, script.ends[separators_before - 1] + 1)
    return start


# An argument list as Python prints it, which an error text may quote:
# "Command '['curl', '-u', 'alice:x', URL]' returned non-zero exit status 22."
# (CalledProcessError, TimeoutExpired, f"{argv}"); also a tuple, bytes and
# Path items, and the same list written as JSON. Printed, an argument and its
# option no longer stand side by side ("'--password', 'x'") and the quotes
# Python adds pair up wrongly for a shell's reading, so the text rules cannot
# read them: the arguments are masked as an argument list first, each with
# the text rules on its own text (a script after "sh -c" included). Each
# bracket is read once: what follows a bracket that does not open a whole
# printed list is not read again from a bracket inside it.
_PRINTED_STRING = r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*\""""
_PRINTED_ITEM = rf"""(?:[A-Za-z]*Path\((?:{_PRINTED_STRING})\)|b?(?:{_PRINTED_STRING}))"""
_PRINTED_LIST_START_RE = re.compile(r"""[\[(][ \t]*(?:[A-Za-z]*Path\(|b)?['"]""")
_PRINTED_ITEMS_RE = re.compile(rf"""[\[(][ \t]*{_PRINTED_ITEM}(?:[ \t]*,[ \t]*{_PRINTED_ITEM})*+""")
_PRINTED_LIST_END_RE = re.compile(r"""[ \t]*(?:,[ \t]*)?([\])])""")
_PRINTED_ITEM_RE = re.compile(_PRINTED_STRING)
_PRINTED_ESCAPE_RE = re.compile(r"""\\(x[0-9A-Fa-f]{2}|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8}|.)""")
_PRINTED_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "v": "\v", "a": "\a"}
_CLOSING_BRACKET = {"[": "]", "(": ")"}


def _mask_printed_argument_lists(text: str) -> str:
    """Mask the arguments of every argument list printed in *text*, each by the rules of an argument list."""
    pieces: list[str] = []
    copied = position = 0
    while opening := _PRINTED_LIST_START_RE.search(text, position):
        items = _PRINTED_ITEMS_RE.match(text, opening.start())
        if items is None:
            position = opening.start() + 1
            continue
        closing = _PRINTED_LIST_END_RE.match(text, items.end())
        position = items.end()
        if closing is None or closing.group(1) != _CLOSING_BRACKET[text[opening.start()]]:
            continue
        literals = list(_PRINTED_ITEM_RE.finditer(text, opening.start() + 1, items.end()))
        values = [_printed_value(literal.group()) for literal in literals]
        # Python prints a string in double quotes only when it holds an
        # apostrophe; a list of double-quoted strings alone is JSON's.
        printed_by_python = any(literal.group()[0] == "'" for literal in literals)
        for literal, value, shown in zip(literals, values, redact_argument_list(values)):
            if shown != value:
                printed = repr(shown) if printed_by_python else json.dumps(shown, ensure_ascii=False)
                pieces += (text[copied : literal.start()], printed)
                copied = literal.end()
        position = closing.end()
    if not pieces:
        return text
    pieces.append(text[copied:])
    return "".join(pieces)


def _printed_value(literal: str) -> str:
    """The text of a string literal as Python's repr or JSON prints it."""
    body = literal[1:-1]
    return _PRINTED_ESCAPE_RE.sub(_printed_character, body) if "\\" in body else body


def _printed_character(escape: re.Match[str]) -> str:
    code = escape.group(1)
    if len(code) > 1:
        number = int(code[1:], 16)
        return chr(number) if number <= 0x10FFFF else escape.group()
    if code in _PRINTED_ESCAPES:
        return _PRINTED_ESCAPES[code]
    return code if code in "\\'\"/" else escape.group()


def _mask_curl_passwords(text: str) -> str:
    """Mask the password of each user flag that follows "curl" in the same command."""
    curls = [match.start() for match in _CURL_WORD_RE.finditer(text)]
    if not curls:
        return text
    scripts: list[list[_Script]] = [[] for _ in range(_SCRIPT_DEPTH)]
    ends = _read_commands(text, 0, curls, 0, scripts)
    pieces: list[str] = []
    copied = position = 0
    while flag := _CURL_FLAG_RE.search(text, position):
        position = flag.end()
        # The command holding the flag starts after the last separator in
        # front of the blank before the flag, in the script that holds it.
        command_start = _command_start(flag.start(), ends, scripts)
        first_curl = bisect_left(curls, command_start)
        if first_curl == len(curls) or curls[first_curl] >= flag.start():
            continue
        user = _CURL_USER_RE.match(text, flag.start())
        if user and (user.group("escaped") is None or _is_quoted_password(user)):
            start, end = _password_span(user)
            pieces += (text[copied:start], REDACTED)
            copied = position = end
    pieces.append(text[copied:])
    return "".join(pieces)


def _is_quoted_password(user: re.Match[str]) -> bool:
    r"""Whether curl's value in escaped quotes is a password.

    It is none where the quote that seems to close it opens the password of
    sshpass: grep 'curl -u \"a:' f; sshpass -p \"x\" ssh h.
    """
    value = user.group("escaped")
    behind = user.end() + len(user.group("esc") + user.group("quote"))
    opens_a_word = user.string[behind : behind + 1].strip("\"' \t\r\n);&|") != ""
    if opens_a_word and value.rstrip(" \t").endswith("-p") and re.search(r"\bsshpass\b", value):
        return False
    return _is_credential(value)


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
    if match.group("tail"):
        # The word goes on behind the closing quote, which is masked with it.
        start = match.start("esc")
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
    name, value, escaped, backslashes, quote = match.group("name", "value", "escaped", "esc", "quote")
    if _is_no_secret(name, value or escaped):
        return match.group(0)
    # A command substitution may hold a credential itself: $(get --token x).
    if escaped and not _is_credential(escaped) and _KEYWORD_VALUE_RE.sub(_mask_keyword_value, escaped) == escaped:
        return match.group(0)
    # What stands behind a number is still read by its members (_JSON_VALUE takes the mask for a value).
    if _MEMBER_NAME_END_RE.search(name):
        if value and _BETWEEN_TEXTS_RE.fullmatch(value):
            return name + _PRINTED_NUMBER_RE.sub(REDACTED, value)
        if value and _CALL_RE.fullmatch(value):
            return f"{name}{REDACTED}("
    elif behind := _BEHIND_A_TEXT_RE.fullmatch(value or escaped):
        opening = backslashes + quote if escaped else behind["quote"]
        return name + opening + _PRINTED_NUMBER_RE.sub(REDACTED, behind["between"])
    # A quoted value is masked up to its closing quote, which stays.
    opening = backslashes + quote if escaped else value[0] if value[0] in "\"'" else ""
    return f"{name}{opening}{REDACTED}"


def _mask_bare_member(match: re.Match[str]) -> str:
    name, value = match.groups()
    if _is_no_secret(name, value) or not _is_credential(value):
        return match.group(0)
    # The brackets of a list stay, whose end is not masked with its first item: {\"password\": [1, 2], \"a\": 1}.
    opening = value[: len(value) - len(value.lstrip("[("))]
    return name + opening + REDACTED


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
    node output on a port called ``text``) is masked here instead: an
    argument list printed in it (``['curl', '-u', 'alice:x']``) with the
    rules of an argument list, known token shapes, the credential of an
    authorization header and the values of cookies, a value written after a
    secret keyword (``--password hunter2``, ``DB_PASSWORD=tiger123``), the
    password a command takes on its own flag (``curl -u user:password``,
    ``mysql -px``), the user info and the query string of a URL
    (where a signed URL keeps its signature), and long random-looking runs
    such as hex digests and base64 keys. File paths, sample names, sequences
    and UUIDs are left alone; a random-looking part of a path is masked on
    its own.
    """
    return _OPAQUE_RUN_RE.sub(_mask_opaque_run, _mask_certain_secrets(text, _mask_url))


def redact_error_text(text: str) -> str:
    """Mask the secrets in a failure reason, and keep what the user acts on.

    A failure reason often quotes the command or the request that failed, so
    it gets the rules of :func:`redact_secret_text` that recognise a secret
    for certain: a printed argument list, token shapes, authorization and
    cookie headers, a value after a secret keyword, the password given to a
    command on its own flag, the user info of a URL and the query of a URL
    that a parameter signs or authorises. It does not get the guesses: a
    checksum in "expected <md5>, got <md5>", a plain query string, a hashed
    directory in a path or an image digest is what the user needs to act on
    the failure.
    """
    return _mask_certain_secrets(text, _mask_signed_url)


def redact_shell_text(text: str) -> str:
    """Mask the secrets in a command written as shell text, for the preview of a run.

    The rules of :func:`redact_error_text`, except that a URL keeps its user
    name and its query: in the query only the value after a secret's name and
    a signature are masked.
    """
    return _mask_certain_secrets(text, _mask_url_password)


# A command of a step whose secret parameters are known is masked by their
# values as well, wherever they stand. A value this long does not turn up by
# chance, so it is masked also inside a longer argument (a token in a URL, a
# password attached to its flag). A shorter one is masked only where it stands
# on its own, not joined to a letter, digit or one of the characters that join
# the parts of a name, number or path, so that a password "1" does not hide
# the "1" of "sample_1.bam", "0.1" or "runs/1/". The one exception on its left
# is a one-letter option it is attached to, as in "mysql -ppw1" or
# "sshpass -pab12": an argument (or a word of a shell line) that starts with
# "-" and one letter. The cost is that "-t1" is masked when a password is "1".
_SECRET_ANYWHERE_MIN_LENGTH = 8
_JOINED_TO_A_WORD = r"[\w.\-/\\]"
_AFTER_A_ONE_LETTER_OPTION = r"(?<=^-[A-Za-z])|(?<=[\s'\"]-[A-Za-z])"


def redact_known_values(
    command: str | list[str], resolved_params: dict[str, Any], *, ordinary: Collection[str] = (),
) -> str | list[str]:
    """Mask the values of the secret parameters in ``resolved_params`` in ``command``, in the shape it came in.

    The general rules find a password by what stands around it: an option, a
    name, a URL. Where a step passes one as a plain argument nothing says so,
    and only the values themselves tell. Masking an already masked command
    changes nothing, so a caller may use this before those rules. ``ordinary``
    names the parameters of the step whose name reads like a secret's and whose
    value is none (``ORDINARY_VALUES_UNDER_SECRET_NAMES`` of the node's type).
    """
    redacted_params = redact_tree(resolved_params)
    secrets = {
        str(value)
        for key, value in resolved_params.items()
        if key not in ordinary and redacted_params.get(key) == REDACTED and isinstance(value, (str, int, float))
    }
    # A shell command holds an argument with an apostrophe the way shlex.quote writes it.
    secrets |= {raw.replace("'", "'\"'\"'") for raw in secrets}
    # Longest first, so a short secret inside a longer one cannot break the longer one's mask.
    patterns = [
        re.compile(re.escape(raw))
        if len(raw) >= _SECRET_ANYWHERE_MIN_LENGTH
        else re.compile(
            rf"(?:(?<!{_JOINED_TO_A_WORD})|{_AFTER_A_ONE_LETTER_OPTION}){re.escape(raw)}(?!{_JOINED_TO_A_WORD})"
        )
        for raw in sorted(filter(None, secrets), key=len, reverse=True)
    ]

    def masked(text: str) -> str:
        for pattern in patterns:
            text = pattern.sub(REDACTED, text)
        return text

    if isinstance(command, list):
        return [masked(str(part)) for part in command]
    return masked(command)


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
# An authorization header given as one argument carries its credentials to
# the end of the argument, whatever the scheme (curl -H "Authorization: ...").
# The scheme stays, except Bearer, which is masked with its token as the text
# rule masks it.
_AUTHORIZATION_ARGUMENT_RE = re.compile(
    r"((?:--?[A-Za-z][A-Za-z0-9_.-]*=)?(?:Proxy-)?Authorization[ \t]*:[ \t]*(?:(?!bearer\b)[A-Za-z][A-Za-z0-9._-]*[ \t]+)?)"
    r"(\S.*)",
    re.IGNORECASE | re.DOTALL,
)
# The separators of a list of NAME=value pairs given as one argument, each in
# a group so that splitting keeps them (mount -o user=a,password=x,uid=1000).
_PAIR_SEPARATORS = (re.compile("(&)"), re.compile("(;)"), re.compile(r"(\s+)"), re.compile("(,)"))
# What stands after a secret option is its value unless it reads as the next
# option ("--no-password --verbose", "--use-token -v").
_OPTION_SHAPED_RE = re.compile(r"--[A-Za-z][A-Za-z0-9_.-]*(?:=.*)?|-[A-Za-z]", re.DOTALL)
# Programs that take a password on a flag no keyword names. Such a rule
# applies only to the arguments of its program, the program being the
# command (_CommandReader): "find /data/mysql -print" and "docker run img
# tool login -p 4" keep their -p. The MySQL and MariaDB clients take the
# password attached to -p (a bare -p prompts for it, -P is the port); the
# login commands of container and cloud tools take it after -p or attached;
# unzip and zip after -P; 7-Zip attached to -p; openssl after -k (-K is a raw
# key) and as pass:<password> after -passin or -passout; lftp after the comma
# of -u user,password; synapse after -p; redis-cli after -a; the Samba tools
# after the percent sign of -U user%password (also --user and --username);
# sqlcmd and bcp after -P, separate or attached; the MongoDB tools after -p,
# separate or attached (mongosh and mongo prompt for a bare -p, so what stands
# after it is its value only when it does not read as the next option);
# htpasswd, when -b gives it on the command line, as the argument after the
# user name (the third one after the options, the second with -n).
_MYSQL_CLIENTS = frozenset({
    "mysql", "mysqldump", "mysqladmin", "mysqlimport", "mysqlcheck", "mysqlshow", "mysqlslap", "mysqlpump",
    "mysqlbinlog", "mariadb", "mariadb-dump", "mariadb-admin", "mariadb-import", "mariadb-check", "mariadb-show",
    "mariadb-slap", "mariadb-binlog",
})
_LOGIN_PROGRAMS = frozenset({
    "docker", "podman", "nerdctl", "buildah", "skopeo", "oras", "helm", "crane", "az", "apptainer", "singularity",
})
_SEVEN_ZIP = frozenset({"7z", "7za", "7zr", "7zz"})
_SAMBA_CLIENTS = frozenset({"smbclient", "smbget", "net", "rpcclient", "smbcacls", "smbcquotas", "smbtree"})
_SQL_SERVER_CLIENTS = frozenset({"sqlcmd", "bcp"})
_MONGODB_TOOLS = frozenset({
    "mongo", "mongosh", "mongodump", "mongorestore", "mongoexport", "mongoimport", "mongostat", "mongotop",
    "mongofiles",
})
_ATTACHED_P_RE = re.compile(r"-p(?=.)", re.DOTALL)
# NAME=value in front of a command, as a shell or env reads it.
_ENVIRONMENT_ASSIGNMENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _options(names: str) -> frozenset[str]:
    return frozenset(names.split())


@dataclass(frozen=True)
class _Launcher:
    """A program that runs a command written after its own arguments.

    ``values``: its options that take the next argument as their value;
    ``long_values``: every other long option does too, except ``flags``;
    ``words``: the words (an image, a container, a host, a time limit) that
    stand between its options and the command; ``assignments``: NAME=value
    may stand before the command; ``command_options``: an option followed by
    the command; ``after_double_dash``: the command is only what follows
    "--"; ``subcommands``: the program runs a command only through these.
    """

    values: frozenset[str] = frozenset()
    long_values: bool = False
    flags: frozenset[str] = frozenset()
    words: int = 0
    assignments: bool = False
    command_options: frozenset[str] = frozenset()
    after_double_dash: bool = False
    subcommands: Mapping[str, _Launcher] = field(default_factory=dict)

    def takes_value(self, option: str) -> bool:
        if option.startswith("--"):
            return "=" not in option and (option in self.values or (self.long_values and option not in self.flags))
        # Short options run together (-it, -euo); a value-taking one takes
        # the rest of the argument, or the next argument when it is last.
        for position in range(1, len(option)):
            if f"-{option[position]}" in self.values:
                return position == len(option) - 1
        return False


_CONTAINER_FLAGS = _options(
    "--rm --init --privileged --read-only --interactive --tty --detach --publish-all --no-healthcheck"
    " --oom-kill-disable --disable-content-trust --quiet --help --sig-proxy --replace --rmi --no-hosts"
    " --read-only-tmpfs --use-api-socket --latest --no-deps --service-ports --use-aliases --build"
    " --remove-orphans --quiet-pull --no-TTY --dry-run --env-host --passwd --rootfs --tls-verify --http-proxy"
    " --unsetenv-all --no-hostname"
)
_CONTAINER_RUN = _Launcher(_options("-a -c -e -h -l -m -p -u -v -w"), True, _CONTAINER_FLAGS, words=1)
_CONTAINER_EXEC = _Launcher(_options("-e -u -w"), True, _CONTAINER_FLAGS, words=1)
_CONTAINER_TOOL = {
    "run": _CONTAINER_RUN,
    "exec": _CONTAINER_EXEC,
    "container": _Launcher(subcommands={"run": _CONTAINER_RUN, "exec": _CONTAINER_EXEC}),
    "compose": _Launcher(
        _options("-f -p --file --project-name --env-file --profile --project-directory --ansi --progress --parallel"),
        subcommands={"run": _CONTAINER_RUN, "exec": _CONTAINER_EXEC},
    ),
}
_CONTAINER_GLOBAL_VALUES = _options(
    "-c -H -l --config --context --host --log-level --tlscacert --tlscert --tlskey --connection --url --identity"
    " --root --runroot --storage-driver --storage-opt --cgroup-manager --runtime --tmpdir --namespace -n --address -a"
)
_IMAGE_EXEC = _Launcher(
    _options(
        "-B -H -W -o -S --bind --home --workdir --overlay --scratch --env --env-file --pwd --mount --security --app"
        " --network --network-args --dns --hostname --fusemount --drop-caps --add-caps --apply-cgroups --memory --cpus"
    ),
    words=1,
)
_ENVIRONMENT_RUN = _Launcher(
    _options(
        "-n -p -a -e -w --name --prefix --cwd --attach --env --label --environment --manifest-path --color"
        " --executable --auth-file --concurrent-solves --concurrent-downloads --workspace"
    )
)
_KUBERNETES = _Launcher(
    _options("-n -s --namespace --context --kubeconfig --server --cluster --user --token --as --as-group"),
    subcommands={"exec": _Launcher(after_double_dash=True)},
)
_LAUNCHERS: dict[str, _Launcher] = {
    "env": _Launcher(_options("-u -C -S --unset --chdir --split-string"), assignments=True),
    "sudo": _Launcher(
        _options(
            "-u -g -h -p -C -D -R -T -U -r -t --user --group --host --prompt --close-from --chdir --chroot"
            " --command-timeout --other-user --role --type"
        ),
        assignments=True,
    ),
    "doas": _Launcher(_options("-u -C")),
    "time": _Launcher(_options("-f -o --format --output")),
    "nice": _Launcher(_options("-n --adjustment")),
    "nohup": _Launcher(),
    "setsid": _Launcher(),
    "timeout": _Launcher(_options("-s -k --signal --kill-after"), words=1),
    "stdbuf": _Launcher(_options("-i -o -e --input --output --error")),
    "xargs": _Launcher(
        _options(
            "-a -d -E -I -L -n -P -s --arg-file --delimiter --eof --replace --max-lines --max-args --max-procs"
            " --max-chars --process-slot-var"
        )
    ),
    "ssh": _Launcher(_options("-B -b -c -D -E -e -F -I -i -J -L -l -m -O -o -p -Q -R -S -W -w"), words=1),
    "sshpass": _Launcher(_options("-p -f -d -P")),
    "wsl": _Launcher(
        _options("-d -u --distribution --user --cd --shell-type --distribution-id"),
        command_options=_options("-e --exec"),
    ),
    "docker": _Launcher(_CONTAINER_GLOBAL_VALUES, subcommands=_CONTAINER_TOOL),
    "podman": _Launcher(_CONTAINER_GLOBAL_VALUES, subcommands=_CONTAINER_TOOL),
    "nerdctl": _Launcher(_CONTAINER_GLOBAL_VALUES, subcommands=_CONTAINER_TOOL),
    "kubectl": _KUBERNETES,
    "oc": _KUBERNETES,
    "apptainer": _Launcher(subcommands={"exec": _IMAGE_EXEC, "run": _IMAGE_EXEC}),
    "singularity": _Launcher(subcommands={"exec": _IMAGE_EXEC, "run": _IMAGE_EXEC}),
    "conda": _Launcher(subcommands={"run": _ENVIRONMENT_RUN}),
    "mamba": _Launcher(subcommands={"run": _ENVIRONMENT_RUN}),
    "micromamba": _Launcher(subcommands={"run": _ENVIRONMENT_RUN}),
    "pixi": _Launcher(subcommands={"run": _ENVIRONMENT_RUN}),
}


def _program_name(argument: str) -> str:
    """A program's base name in lower case, without .exe, .cmd or .bat."""
    name = argument[max(argument.rfind("/"), argument.rfind("\\")) + 1 :].lower()
    stem, dot, suffix = name.rpartition(".")
    return stem if dot and suffix in ("exe", "cmd", "bat") else name


class _CommandReader:
    """Follows an argument list to tell which program each argument is given to.

    The program is the first word that is not NAME=value. Behind a launcher
    (env, sudo, time, nice, timeout, xargs, ssh HOST, sshpass, docker or
    podman run IMAGE and exec CONTAINER, kubectl exec ... --, wsl, apptainer
    or singularity exec or run IMAGE, conda, mamba, micromamba or pixi run) it is the command the launcher
    runs; a container started with --entrypoint runs that program with the
    words after its image. An argument that only contains a program's name
    (a path such as /data/mysql, a word after another program) is not that
    program.
    """

    def __init__(self) -> None:
        self.program = ""
        # Whether the program's own arguments named its login command.
        self.login = False
        self._launcher: _Launcher | None = None
        self._command_next = True
        self._value_next = False
        self._option = ""
        self._entrypoint = ""
        self._words = 0
        self._options_ended = False

    def runs_a_known_program(self) -> bool:
        """Whether the program read so far runs another one or takes a password on a flag of its own."""
        return self._launcher is not None or _PASSWORD_PROGRAM_RE.fullmatch(self.program) is not None

    def read(self, argument: str) -> bool:
        """Take the next argument; whether it is one of the program's own arguments."""
        if self._command_next:
            if not _ENVIRONMENT_ASSIGNMENT_RE.match(argument):
                self._start(argument)
            return False
        launcher = self._launcher
        if launcher is None:
            if argument == "login" and self.program in _LOGIN_PROGRAMS:
                self.login = True
            return True
        if self._value_next:
            self._value_next = False
            if self._option == "--entrypoint":
                self._entrypoint = argument
        elif argument == "--" and not self._options_ended:
            self._options_ended = True
            self._command_next = launcher.after_double_dash or (not self._words and not launcher.subcommands)
        elif argument.startswith("-") and len(argument) > 1 and not self._options_ended:
            self._command_next = argument in launcher.command_options
            self._value_next = not self._command_next and launcher.takes_value(argument)
            self._option = argument
            if argument.startswith("--entrypoint="):
                self._entrypoint = argument.partition("=")[2]
        elif launcher.after_double_dash:
            pass
        elif launcher.subcommands:
            subcommand = launcher.subcommands.get(argument)
            if subcommand is None:
                # The program runs no command: this is its own argument.
                self._launcher = None
                return self.read(argument)
            self._launcher, self._words, self._options_ended = subcommand, subcommand.words, False
        elif self._words:
            # What follows the image, the container or the host is the
            # command, or the arguments of the container's entrypoint.
            self._words -= 1
            if not self._words and self._entrypoint:
                self._start(self._entrypoint)
            else:
                self._command_next = not self._words
        elif not (launcher.assignments and _ENVIRONMENT_ASSIGNMENT_RE.match(argument)):
            self._start(argument)
        return False

    def _start(self, argument: str) -> None:
        self.program = _program_name(argument)
        self.login = False
        self._launcher = _LAUNCHERS.get(self.program)
        self._command_next = self._value_next = self._options_ended = False
        self._option = self._entrypoint = ""
        self._words = self._launcher.words if self._launcher else 0


def _mask_program_option(program: str, login: bool, argument: str) -> tuple[str | None, str]:
    """An argument of *program* masked by a rule of that program, and what the next argument is.

    ``None`` when no rule of the program reads the argument.
    """
    if program in _MYSQL_CLIENTS:
        return (f"-p{REDACTED}", "") if _ATTACHED_P_RE.match(argument) else (None, "")
    if login or program == "synapse":
        if argument == "-p":
            return argument, "password"
        return (f"-p{REDACTED}", "") if _ATTACHED_P_RE.match(argument) else (None, "")
    if program in ("unzip", "zip"):
        if argument == "-P":
            return argument, "password"
        return (f"-P{REDACTED}", "") if argument.startswith("-P") else (None, "")
    if program in _SEVEN_ZIP:
        return (f"{argument[:2]}{REDACTED}", "") if len(argument) > 2 and argument[:2] in ("-p", "-P") else (None, "")
    if program == "openssl":
        if argument in ("-k", "-K"):
            return argument, "password"
        return (argument, "pass phrase") if argument in ("-passin", "-passout") else (None, "")
    if program == "lftp":
        if argument == "-u":
            return argument, "lftp user"
        return ("-u" + _mask_after(argument[2:], ","), "") if argument.startswith("-u") else (None, "")
    if program == "redis-cli" and argument == "-a":
        return argument, "password"
    if program in _SAMBA_CLIENTS:
        if argument in ("-U", "--user", "--username"):
            return argument, "samba user"
        if argument.startswith("-U"):
            return "-U" + _mask_after(argument[2:], "%"), ""
        name, equals, user = argument.partition("=")
        return (f"{name}={_mask_after(user, '%')}", "") if equals and name in ("--user", "--username") else (None, "")
    if program in _SQL_SERVER_CLIENTS:
        if argument == "-P":
            return argument, "password"
        return (f"-P{REDACTED}", "") if argument.startswith("-P") else (None, "")
    if program in _MONGODB_TOOLS:
        if argument == "-p":
            return argument, "optional password"
        return (f"-p{REDACTED}", "") if _ATTACHED_P_RE.match(argument) else (None, "")
    return None, ""


class _HtpasswdArguments:
    """The arguments of ``htpasswd``, to find the password that ``-b`` puts on its command line.

    The options come first (htpasswd stops reading them at the first other
    argument, so a password that begins with "-" is still one); ``-C`` and
    ``-r`` take a value. With ``-b`` the arguments are the password file, the
    user and the password, and with ``-n`` (the result goes to the screen)
    the file is left out; ``-D`` deletes a user and takes no password. The
    command takes no more than that, so what follows the password (an extra
    argument, a redirection written as an argument) is not the password.
    """

    def __init__(self) -> None:
        self._flags = ""
        self._positions: list[int] = []
        self._value_next = False
        self._options_ended = False

    def read(self, argument: str, position: int) -> None:
        """Take the next argument, which will stand at *position* of the shown list."""
        if self._value_next:
            self._value_next = False
        elif not self._options_ended and argument == "--":
            self._options_ended = True
        elif not self._options_ended and argument.startswith("-") and len(argument) > 1:
            for index, letter in enumerate(argument[1:], start=1):
                if letter in "Cr":
                    self._value_next = index == len(argument) - 1
                    break
                self._flags += letter
        else:
            self._options_ended = True
            if len(self._positions) < self._needed():
                self._positions.append(position)

    def password_position(self) -> int | None:
        """Where the password is in the shown list, when the command gives one."""
        if "b" not in self._flags or "D" in self._flags:
            return None
        needed = self._needed()
        return self._positions[needed - 1] if len(self._positions) >= needed else None

    def _needed(self) -> int:
        """How many arguments the command takes once its options are read."""
        return 2 if "n" in self._flags else 3


def _mask_after(value: str, separator: str) -> str:
    """Mask what follows the first *separator* of ``user<separator>password``."""
    name, found, password = value.partition(separator)
    return f"{name}{separator}{REDACTED}" if found and password else value


def _mask_expected_value(argument: str, expected: str) -> str | None:
    """The argument that a program's own flag asked for (``expected`` of :func:`_mask_program_option`), masked.

    ``None`` when the argument is not what the flag asked for.
    """
    if expected == "password" and argument:
        return REDACTED
    if expected == "pass phrase" and argument.startswith("pass:"):
        return f"pass:{REDACTED}"
    if expected == "lftp user":
        return _mask_after(argument, ",")
    if expected == "samba user":
        return _mask_after(argument, "%")
    if expected == "optional password" and argument and not _OPTION_SHAPED_RE.fullmatch(argument):
        return REDACTED
    return None


# The same flags in a command written as text ("mysql -px reads | gzip > r.gz").
# The text is read once, from left to right, into commands and their words, and
# the words of a command that names such a program go through the same readers
# as an argument list. A quoted word that names one is also read as the script
# it quotes, as for curl. "<" and ">" end a word, except around a placeholder
# (-p<password>).
_PASSWORD_PROGRAMS = sorted(
    _MYSQL_CLIENTS | _LOGIN_PROGRAMS | _SEVEN_ZIP | _SAMBA_CLIENTS | _SQL_SERVER_CLIENTS | _MONGODB_TOOLS
    | _options("synapse unzip zip openssl lftp redis-cli htpasswd")
)
# Read in lower case: that is several times as fast as a pattern for any case.
_PASSWORD_PROGRAM_RE = re.compile(rf"\b(?:{'|'.join(_PASSWORD_PROGRAMS)})\b")
# Lines joined by a backslash count as one: no command goes on behind its end.
_JOINED_LINES_RE = re.compile(r"(?:[^\n\\]+|\\\r?\n|\\)+")
_COMMAND_PART_RE = re.compile(
    rf"""(?P<end>[\n|;&(`])|(?P<quoted>{_ESCAPED_SPAN}|'[^'\n]*'|"{_DOUBLE_QUOTED}*")"""
    rf"""|<[^\s<>|;&(`'"\\]*>|(?P<blank>(?:[ \t\r\f\v]|\\\r?\n)+|[<>])|\\.|[^\s<>|;&(`'"\\]+|."""
)
# The parts of a word that say less than they show: quoted parts, a character
# behind a backslash, and the NUL that stands for the quoting around a script.
_WORD_PART_RE = re.compile(
    rf"""\\"(?P<escaped>(?:(?!\\")[^\n])*)\\"|'(?P<single>[^'\n]*)'|"(?P<double>{_DOUBLE_QUOTED}*)"|\\(?P<character>.)|\0"""
)
# What may stand in front of a command: a prompt, a trace mark (set -x), the
# mark of a list, a comment sign, a word of the shell or of a Dockerfile.
_BEFORE_A_COMMAND = _options("$ # % ! { - + ++ +++ then do else elif if while until exec command eval RUN")
# In a log or a copied terminal also: the level or what the program does, a
# time or the number in a history, a tag or an environment in brackets, and a
# prompt (ada@host:~$, C:\>; that of a folder, C:\Users\ada>, ends in front of
# its ">"). A name of a person or a logger is none of them.
_BEFORE_A_LOGGED_COMMAND_RE = re.compile(
    r"debug|info|notice|warn|warning|error|critical|fatal|trace|running|executing|launching|starting|calling|invoking|ps"
    r"|[0-9][0-9:.,/tz+-]*|\[[^\n]*|[^\n]*[\])]|[^$\n][^\n]*[$#%>]",
    re.IGNORECASE,
)
_PROMPT_FOLDER_RE = re.compile(r"[A-Za-z]:\\[^\n]*")
# The prompt of zsh, the shell of macOS, has blanks in it: "ada@mac ~ %". In front of its "%" stand the name of the
# person, that of the computer and the folder, or only the first or the first two of them.
_PROMPT_PERSON_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*(?P<computer>@[A-Za-z0-9_.-]+)?")
# A program by its Windows path, whose backslashes are no escapes.
_WINDOWS_PATH_RE = re.compile(r"""(?:[A-Za-z]:|\.{1,2})(?:\\{1,2}[^\n\\"']+)+""")


class _Word(NamedTuple):
    """A word of a command written as text: where it is, and where the first quoted part in it begins and the last ends."""

    start: int
    end: int
    quoted_start: int
    quoted_end: int


# A password found in a text: where it begins, where its word ends, and the closing quote that has to stay.
_FoundPassword = tuple[int, int, str]


def _mask_program_passwords(text: str) -> str:
    """Mask the passwords that a program takes on a flag of its own, in every command of *text*."""
    found: list[_FoundPassword] = []
    for lines in _JOINED_LINES_RE.finditer(text):
        if _PASSWORD_PROGRAM_RE.search(lines.group().lower()):
            _find_program_passwords(text, lines.group(), lines.start(), 0, found)
    pieces: list[str] = []
    copied = 0
    # A word masked as a whole may quote a script with a password of its own.
    for start, end, closing in sorted(found, key=lambda password: (password[0], -password[1])):
        if start >= copied:
            pieces += (text[copied:start], REDACTED, closing)
            copied = end
    pieces.append(text[copied:])
    return "".join(pieces)


def _find_program_passwords(text: str, script: str, offset: int, depth: int, found: list[_FoundPassword]) -> None:
    """Add the passwords in *script* to *found*: lines of *text* from *offset* on, or the view of a script quoted there."""
    words: list[_Word] = []
    command_start = word_start = 0
    quoted_start = quoted_end = -1
    in_brackets = False

    def end_word(end: int) -> None:
        nonlocal quoted_start, quoted_end
        # Not the first word: (base) in a prompt opens in the same way.
        if in_brackets and words:
            end = _before_closing_brackets(script, word_start, end)
        if end > word_start:
            words.append(_Word(word_start, end, quoted_start, quoted_end))
        quoted_start = quoted_end = -1

    def end_command(end: int) -> None:
        if words and _PASSWORD_PROGRAM_RE.search(script[command_start:end].lower()):
            _read_program_command(text, script, words, offset, depth, found)
        words.clear()

    for part in _COMMAND_PART_RE.finditer(script):
        if part.lastgroup == "quoted":
            quoted_start = part.start() if quoted_start < 0 else quoted_start
            quoted_end = part.end()
        elif part.lastgroup:
            end_word(part.start())
            word_start = part.end()
            if part.lastgroup == "end":
                end_command(part.start())
                command_start = word_start
                in_brackets = part.group() == "("
    end_word(len(script))
    end_command(len(script))


def _before_closing_brackets(script: str, start: int, end: int) -> int:
    """Where a word of a command in brackets ends, without the brackets that close behind it."""
    word = script[start:end].rstrip("\0")
    kept = word.rstrip(")")
    if len(kept) == len(word):
        return end
    return start + len(kept) + kept.endswith("\\")


def _read_program_command(
    text: str, script: str, words: list[_Word], offset: int, depth: int, found: list[_FoundPassword],
) -> None:
    """Follow one command as :func:`redact_argument_list` does an argument list."""
    reader, htpasswd, expected = _CommandReader(), _HtpasswdArguments(), ""
    starts = True
    # Where a prompt of several words ends.
    prompt_end = 0
    # Whether a log word or a Windows path stands in front, which leaves open what a colon ends:
    # "INFO mysql started: docker login -p x".
    in_a_log = False
    for position, word in enumerate(words):
        written = script[word.start : word.end]
        value = _word_value(written)
        path = _windows_path(written)
        # A log line names what follows: "Command failed: mysql -px".
        names_what_follows = value.endswith(":")
        if names_what_follows and not reader.runs_a_known_program():
            reader, starts, in_a_log = _CommandReader(), True, False
            continue
        if starts and position >= prompt_end:
            prompt_end = _prompt_end(script, words, position)
        if starts and (
            position < prompt_end or value in _BEFORE_A_COMMAND or _stands_before_a_logged_command(script, word, value)
        ):
            reader, in_a_log = _CommandReader(), in_a_log or value not in _BEFORE_A_COMMAND
            continue
        starts = False
        value_of, expected = expected, ""
        own = reader.read(path or value)
        if path and not own and reader.program == _program_name(path) != _program_name(value):
            in_a_log = True
        if own and reader.program == "htpasswd":
            htpasswd.read(value, position)
        shown = _mask_expected_value(value, value_of)
        if own and not value_of:
            shown, expected = _mask_program_option(reader.program, reader.login, value)
        if shown is not None and shown != value:
            _add_password(text, script, word, len(shown) - len(REDACTED), offset, found)
        elif (
            depth < _SCRIPT_DEPTH and word.quoted_start >= 0
            and _PASSWORD_PROGRAM_RE.search(script[word.quoted_start : word.quoted_end].lower())
        ):
            # What a line of code writes behind the quotes is no part of the script: run("mysql -px").
            goes_on = script[word.quoted_end : word.quoted_end + 1] not in ")]},.;:="
            view = _script_view(script[word.quoted_start : word.end if goes_on else word.quoted_end])
            _find_program_passwords(text, view, offset + word.quoted_start, depth + 1, found)
        if names_what_follows and in_a_log:
            reader, expected, starts, in_a_log = _CommandReader(), "", True, False
    if (password := htpasswd.password_position()) is not None:
        _add_password(text, script, words[password], 0, offset, found)


def _prompt_end(script: str, words: list[_Word], position: int) -> int:
    """Behind which word the prompt ends that begins with the word at *position*; *position* where none does."""
    first, *others = (script[word.start : word.end].replace("\0", "") for word in words[position : position + 3])
    person = _PROMPT_PERSON_RE.fullmatch(first)
    if person is None or "%" not in others:
        return position
    if not person.group("computer"):
        # A word alone is a name unless it is the command: "docker % login -p x".
        name = _program_name(first)
        is_prompt = others[0] == "%" and name not in _LAUNCHERS and not _PASSWORD_PROGRAM_RE.fullmatch(name)
        return position + 2 if is_prompt else position
    folder = words[position + 1]
    return position + 2 + others.index("%") if others[0] == "%" or folder.quoted_start < 0 else position


def _stands_before_a_logged_command(script: str, word: _Word, value: str) -> bool:
    # A word in quotes is a script to read, and 7z is no time.
    if word.quoted_start >= 0 or _PASSWORD_PROGRAM_RE.fullmatch(_program_name(value)):
        return False
    is_folder = script.startswith(">", word.end) and _PROMPT_FOLDER_RE.fullmatch(script, word.start, word.end)
    return bool(is_folder or _BEFORE_A_LOGGED_COMMAND_RE.fullmatch(value))


def _windows_path(word: str) -> str:
    """The word as it stands where it is a program by its Windows path, else an empty text."""
    path = word.replace("\0", "")
    if "\\" not in path or '"' in path or "'" in path:
        return ""
    return path if path.lower().endswith((".exe", ".cmd", ".bat")) or _WINDOWS_PATH_RE.fullmatch(path) else ""


def _word_value(word: str) -> str:
    """What the program gets of a word, its quoting removed."""
    if not any(mark in word for mark in "\\'\"\0"):
        return word
    return _WORD_PART_RE.sub(_part_value, word).replace("\0", "")


def _part_value(part: re.Match[str]) -> str:
    if part.lastgroup == "double":
        return _DOUBLE_QUOTED_ESCAPE_RE.sub(r"\1", part.group("double"))
    return part.group(part.lastgroup) if part.lastgroup else ""


def _add_password(
    text: str, script: str, word: _Word, kept: int, offset: int, found: list[_FoundPassword],
) -> None:
    """Add what the program gets of *word* behind its first *kept* characters, unless it is no credential."""
    written = script[word.start : word.end]
    password = _word_value(written)[kept:]
    if not _is_credential(password) and not (any(map(str.isalnum, password)) and _has_two_parts(written, kept)):
        return
    end = word.start + len(written.rstrip("\0"))
    seen, read = 0, word.start
    for part in _WORD_PART_RE.finditer(script, word.start, word.end):
        before = part.start() - read
        if seen + before > kept:
            break
        seen += before
        value = _part_value(part).replace("\0", "")
        if seen + len(value) > kept and part.lastgroup != "character":
            # The password begins inside a quoted part, whose closing quote stays.
            start, inside = part.span(part.lastgroup or 0)
            while seen < kept or script[start] == "\0":
                seen += script[start] != "\0"
                start += 2 if part.lastgroup == "double" and _DOUBLE_QUOTED_ESCAPE_RE.match(script, start) else 1
            closing = script[start:inside].rstrip("\0")
            found.append((offset + start, offset + end, text[offset + start + len(closing) : offset + part.end()]))
            return
        if seen + len(value) > kept:
            found.append((offset + part.start(), offset + end, ""))
            return
        seen, read = seen + len(value), part.end()
    found.append((offset + read + kept - seen, offset + end, ""))


def _has_two_parts(word: str, kept: int) -> bool:
    """Whether what *word* gives the program behind its first *kept* characters comes from two of its parts.

    A part is a quoted text or the text between two of them. ``$PRE"x"`` reads
    like one variable and is a variable with a text behind it.
    """
    parts = seen = read = 0
    # Whether the part before is a text without quotes, which goes on behind a backslash.
    goes_on = False
    for part in (*_WORD_PART_RE.finditer(word), None):
        between = (part.start() if part else len(word)) - read
        if part and part.lastgroup == "character":
            between += 1
        seen += between
        if between and seen > kept and not goes_on:
            parts, goes_on = parts + 1, True
        if part is None:
            break
        read = part.end()
        if part.lastgroup and part.lastgroup != "character":
            quoted = len(_part_value(part).replace("\0", ""))
            seen, goes_on = seen + quoted, False
            parts += quoted > 0 and seen > kept
    return parts > 1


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
    the password a program takes on a flag no keyword names (``mysql -px``,
    ``docker login -p x``, ``unzip -P x``, ``7z x -px``, ``openssl -k x``
    and ``-passin pass:x``, ``lftp -u user,x``, ``synapse -p x``,
    ``redis-cli -a x``), read only among the arguments of that program, the
    command itself or the command a launcher runs (``sudo``, ``env``,
    ``docker run IMAGE``, ``ssh HOST``); and the user info of a URL argument.
    Everything :func:`redact_error_text` recognises inside one argument (an
    authorization header, a token, a signed URL) is masked as well. The
    argument after ``-c`` of a shell or Python (``bash -c``, ``python -c``)
    is a script, read with those text rules and the URL rule only. Quote the
    result for display afterwards, never before. A caller that reads the
    arguments with the text rules itself (``display_command``) turns them off
    here.
    """
    shown: list[str] = []
    reader = _CommandReader()
    after_curl = False
    sshpass_options = False
    # "shell" or "python" while every argument since such a program has been one of its options.
    script_options = ""
    expected = ""
    htpasswd = _HtpasswdArguments()
    for argument in map(str, arguments):
        value_of, expected = expected, ""
        program_argument = reader.read(argument)
        if program_argument and reader.program == "htpasswd":
            htpasswd.read(argument, len(shown))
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
        if value_of == "secret" and _is_secret_value(argument):
            shown.append(REDACTED)
            continue
        if (expected_value := _mask_expected_value(argument, value_of)) is not None:
            shown.append(expected_value)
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
        if program_argument and not value_of:
            masked_option, next_value = _mask_program_option(reader.program, reader.login, argument)
            if masked_option is not None:
                shown.append(masked_option)
                expected = next_value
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
    if (password := htpasswd.password_position()) is not None:
        shown[password] = REDACTED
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
    """Mask the value of ``NAME=value`` or ``Name: value`` when the name is a secret's, and of an authorization header."""
    assignment = _SECRET_ASSIGNMENT_RE.fullmatch(pair) or _AUTHORIZATION_ARGUMENT_RE.fullmatch(pair)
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
