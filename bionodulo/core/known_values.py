r"""Hide the credentials the application knows by their value, in what an AI model or an MCP program reads.

The rules of :mod:`bionodulo.core.credentials` know a credential by the text
around it, and a program can print one in any way. Most credentials of a run
are known, though: a person typed them into a step or stored them as a key.
:class:`KnownValues` finds such a value whatever stands around it, also written
in another way: with the escapes of a shell, of JSON or of a printed Python
text, percent-encoded, as an XML entity, in base64, in pieces, or split over a
line end. The website does the same (``apps/web/lib/mcp/known-values.ts``
there); both read the table ``known_value_cases.json``.

A person sees the text as the program printed it. The values stay in the
process that answers: they are not logged, stored or sent.
"""

from __future__ import annotations

import base64
import json
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from functools import cached_property
from typing import Any, NamedTuple, TypeVar
from urllib.parse import quote, unquote_to_bytes

from bionodulo.core.credentials import (
    REDACTED,
    mask_places,
    masked_pieces,
    parse_json_container,
    read_every_member,
    redact_error_text,
    redact_log_lines,
    redact_tree,
    redact_value_text,
    redact_value_tree,
)

_T = TypeVar("_T")

#: A shorter value turns up in a text by chance, so it is hidden only by the rules that read what stands around it.
MIN_LENGTH = 8
# The catalogue schema a workflow node carries describes its parameters; it holds none of their values.
_SCHEMA_KEYS = frozenset({"node_info"})
# Words that stand where a credential could and say nothing about one. Everything else of this length is hidden: a
# person who takes a word as the password does not see it in what a program reads.
_ORDINARY_WORDS = frozenset(
    """
    password passwords passphrase passcode credential credentials authorization authentication authenticated
    administrator anonymous automatic basic-auth bearer-token changeme default-token development disabled environment
    external inherited interactive internal keychain keyring localhost no-password not-set optional postgres postgresql
    production readonly read-only required undefined unlimited username workspace
    """.split()
)
# A file is named in ordinary messages: a name with one of these endings, or a path that begins as paths do. A credential may hold a slash and may begin with one, so a slash alone does not make a path.
_FILE_NAME_RE = re.compile(
    r"(?:[A-Za-z]:)?[\w .~/\\-]*\.(?:asc|bam|bed|cer|cfg|conf|crt|csv|db|env|fa|fasta|fastq|fq|gff3?|gpg|gtf|gz|h5|h5ad|html"
    r"|ini|jks|json|kdbx|key|keystore|lic|license|log|p12|parquet|pdf|pem|pfx|png|ppk|pub|py|rds|sh|sqlite|tgz|toml|tsv|txt"
    r"|vcf|xlsx|xml|ya?ml|zip)",
    re.ASCII | re.IGNORECASE,
)
_PATH_RE = re.compile(
    r"(?:[A-Za-z]:[\\/]|\.{1,2}/|~/|/(?:data|etc|home|media|mnt|opt|private|root|run|srv|tmp|usr|Users|var|workspace)/)"
    r"[\w .~/\\-]+",
    re.ASCII,
)
_ADDRESS_RE = re.compile(r"https?://[^/\s]+(/\S+)", re.IGNORECASE)
_KEY_FRAME_RE = re.compile("-----(?:BEGIN|END) [A-Z ]+-----")
# Only what is written as a reference is: a password may begin with a dollar sign or stand in braces.
_REFERENCE_RE = re.compile(r"(?i:credential://.*)|\$[A-Z_][A-Z0-9_]*|\$\{\w+\}|\$?\{\{[^{}]*\}\}")


def is_ordinary_value(value: str) -> bool:
    """Whether a value that stands in a credential's place is not hidden by its value.

    It is short, one of a few words, the name of a file, the first or last line
    of a key, or names where the credential comes from.
    """
    return (
        len(value) < MIN_LENGTH
        or value.lower() in _ORDINARY_WORDS
        or any(shape.fullmatch(value) for shape in (_FILE_NAME_RE, _PATH_RE, _KEY_FRAME_RE, _REFERENCE_RE))
    )


def secret_values(tree: Any, masked: Any = None) -> set[str]:
    """The non-empty texts the masking rules hide in a workflow or in settings, and the credentials inside them.

    ``masked`` is the tree as the rule for names leaves it, for a caller that
    knows which values under a secret's name are none.
    """
    found: set[str] = set()
    masked = redact_tree(tree, schema_keys=_SCHEMA_KEYS) if masked is None else masked
    _collect(tree, redact_value_tree(masked, schema_keys=_SCHEMA_KEYS), found)
    return found


def _collect(original: Any, masked: Any, found: set[str]) -> None:
    if original == masked:
        return
    if isinstance(original, dict):
        for key, item in original.items():
            _collect(item, masked.get(key) if isinstance(masked, dict) else masked, found)
    elif isinstance(original, (list, tuple)):
        for index, item in enumerate(original):
            _collect(item, masked[index] if isinstance(masked, list) else masked, found)
    elif isinstance(original, (int, float)) and not isinstance(original, bool) and masked == REDACTED:
        if len(str(original)) >= MIN_LENGTH:
            found.add(str(original))
    elif isinstance(original, str) and original and isinstance(masked, str):
        if masked == REDACTED:
            # Hidden whole by its name, or as one JSON text too many inside another: the credential in it is one too.
            found.add(original)
            found |= masked_pieces(original, masked)
            if address := _ADDRESS_RE.fullmatch(original):
                # A program that calls a secret address names the server and the rest of it apart.
                found.add(address.group(1))
            masked = redact_value_text(original)
        members, hidden = parse_json_container(original), parse_json_container(masked)
        try:
            if members is not None and (every := read_every_member(original)) is not None:
                # Hidden as a whole, for a credential that the parsed text may not hold.
                found.add(original)
                found |= secret_values(every)
                return
            if members is not None and hidden is not None:
                return _collect(members, hidden, found)
        except RecursionError:
            # JSON texts inside JSON texts, deeper than this walk can go: this one is read as plain text.
            masked = redact_error_text(original)
        found |= masked_pieces(original, masked)


# What a value and a text have in common however the value is written, is found in their plain form: escapes are read,
# quotes, backslashes, colours and line ends with the blanks around them are left out, and "+" is a blank, as in a form.
# A program that wraps a long value or prints it in pieces ('abc' + 'def') only adds what the plain form leaves out.
_WRITTEN_LINE_END = r"(?:\r\n?|\n|\\+r\\+n|\\+[rn])"
# To count them. A run of backslashes is read once: tried from each of them it would take time with its square.
_LINE_END_OR_BACKSLASHES_RE = re.compile(rf"{_WRITTEN_LINE_END}|\\+")
_PIECE_END = rf"""["'`](?:[ \t]*\+)?[ \t]*(?:{_WRITTEN_LINE_END}[ \t]*)+["'`]|["'`][ \t]*\+[ \t]*["'`]"""
_WRITTEN_RE = re.compile(
    rf"""(?P<line_end>{_PIECE_END}|{_WRITTEN_LINE_END}[ \t]*)|(?P<colour>\x1b\[[0-9;?]*[A-Za-z])"""
    r"""|(?P<percent>(?:%(?:25)*[0-9A-Fa-f]{2})+)"""
    r"""|(?P<unicode>(?:\\+u[0-9A-Fa-f]{4})+)|(?P<bytes>(?:\\+(?:x[0-9A-Fa-f]{2}|[0-3][0-7]{2}))+)"""
    r"""|(?P<entity>&(?:amp|lt|gt|quot|apos|\#[0-9]{1,6}|\#x[0-9A-Fa-f]{1,5});)"""
    r"""|(?P<blank>\\+t|[\t+])|(?P<quote>\\+["'`]?|["'`])"""
)
# What each of these begins with: looking for one character first takes a fraction of the time.
_BEGINS_WRITTEN_RE = re.compile(r"""[\\"'`\r\n\t+%&\x1b]""")
_NAMED_ENTITIES = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'"}
_PLAIN_CHARACTERS = {**dict.fromkeys(map(ord, "\\\"'`\r\n")), ord("\t"): " ", ord("+"): " "}


def _read_escape(kind: str, written: str) -> str:
    """The characters that an escape writes, as the plain form shows them."""
    if kind == "percent":
        text = _of_bytes(unquote_to_bytes(re.sub("%(?:25)+(?=[0-9A-Fa-f]{2})", "%", written)))
    elif kind == "unicode":
        units = bytes.fromhex("".join(re.findall("u([0-9A-Fa-f]{4})", written)))
        text = units.decode("utf-16-be", errors="replace")
    elif kind == "bytes":
        text = _of_bytes(bytes(
            int(one[1:], 16) if one[0] == "x" else int(one, 8)
            for one in re.findall(r"x[0-9A-Fa-f]{2}|[0-3][0-7]{2}", written)
        ))
    elif kind == "entity":
        name = written[1:-1]
        number = int(name[2:], 16) if name[1:2] == "x" else int(name[1:]) if name[0] == "#" else 0
        text = _NAMED_ENTITIES.get(name) or (chr(number) if 0 < number < 0x110000 else "")
    else:
        return " " if kind == "blank" else ""
    return text.translate(_PLAIN_CHARACTERS)


_UTF_8_RE = re.compile("[\xc2-\xdf][\x80-\xbf]|[\xe0-\xef][\x80-\xbf]{2}|[\xf0-\xf4][\x80-\xbf]{3}")


def _of_bytes(written: bytes) -> str:
    """The text of these bytes, in which one that is no part of a character of UTF-8 stands for itself."""
    return _UTF_8_RE.sub(
        lambda character: character.group().encode("latin-1").decode("utf-8", errors="replace"), written.decode("latin-1"))


class _Plain:
    """The plain form of a text, and where in the text each part of it stands."""

    def __init__(self, text: str) -> None:
        self.text = text
        pieces: list[str] = []
        # For each piece where it begins in the plain form, and where the text that it is or that writes it stands.
        self._begins: list[int] = []
        self._places: list[tuple[int, int, bool]] = []
        length = position = 0

        def add(piece: str, start: int, end: int, as_written: bool) -> None:
            nonlocal length
            if piece:
                pieces.append(piece)
                self._begins.append(length)
                self._places.append((start, end, as_written))
                length += len(piece)

        after = 0
        while first := _BEGINS_WRITTEN_RE.search(text, after):
            written = _WRITTEN_RE.match(text, first.start())
            if written is None:
                after = first.end()
                continue
            start, end = written.span()
            after = end
            add(text[position:start], position, start, True)
            if written.lastgroup == "line_end":
                while pieces and pieces[-1].endswith(" ") and (self._places[-1][2] or text[self._places[-1][1] - 1] in "\tt"):
                    # The blanks in front of a line end go with it, a plus does not: a long base64 text may end a line in one.
                    kept = pieces.pop().rstrip(" ")
                    place, begins = self._places.pop(), self._begins.pop()
                    length = begins
                    add(kept, *place)
            add(_read_escape(written.lastgroup or "", written.group()), start, end, False)
            position = end
        add(text[position:], position, len(text), True)
        self.form = "".join(pieces)

    def place(self, start: int, end: int) -> tuple[int, int]:
        """Where the part of the plain form from *start* to *end* stands in the text."""
        first, last = bisect_right(self._begins, start) - 1, bisect_right(self._begins, end - 1) - 1
        begins, _, as_written = self._places[first]
        _, ends, ends_as_written = self._places[last]
        if as_written:
            begins += start - self._begins[first]
        if ends_as_written:
            ends = self._places[last][0] + end - self._begins[last]
        return begins, ends

    def length_before(self, position: int) -> int:
        """How much of the plain form stands in front of a place in the text."""
        piece = bisect_right(self._places, position, key=lambda place: place[0]) - 1
        if piece < 0:
            return 0
        start, end, as_written = self._places[piece]
        begins = self._begins[piece]
        return begins + min(position, end) - start if as_written else begins + (position > start)

    @cached_property
    def without_blanks(self) -> tuple[str, list[int]]:
        """The plain form without its blanks, and where each character of it stands there."""
        kept = [at for at, character in enumerate(self.form) if character != " "]
        return self.form.replace(" ", ""), kept


class _Needle(NamedTuple):
    """What to look for in the plain form of a text."""

    form: str
    line_ends: int
    """How many line ends may stand in it: a list of numbers, one on each line, is no password."""
    before: bool = False
    """In base64 the characters beside the middle of a value hold bits of it too."""
    behind: bool = False


_BASE64_RE = re.compile("[A-Za-z0-9/_ -]")
# The plain form of a value that is little more than quotes and blanks says too little.
_MIN_FORM_LENGTH = 6
# A part of a value this long is hidden where a text was cut inside the value.
_MIN_PART_LENGTH = 4
# Every limit at which the application or a worker cuts a text is at least this high.
_CUT_FROM_LENGTH = 200
_CUT_MARK_RE = re.compile(r" \[\.\.\. [0-9]+ more characters\]|(?:\.\.\.|…)(?=\s*\Z)")
# Longer than any password. Of a longer value (a file somebody pasted) a part is hidden where it was cut this early.
_MAX_PART_LENGTH = 1000
# Up to this many values one search each is the fastest. For more, a table of their beginnings is looked up at every
# character, so that the time does not grow with their number.
_FEW_NEEDLES = 200
_WORD_RE = re.compile(r"\w+")


class _Needles:
    """Some needles, looked for together."""

    def __init__(self, needles: Iterable[_Needle]) -> None:
        self._all = list(needles)
        self.longest = max((len(needle.form) for needle in self._all), default=0)

    def __bool__(self) -> bool:
        return bool(self._all)

    def places(self, text: str) -> Iterator[tuple[_Needle, int, int]]:
        """Where each of them stands in *text*."""
        if len(self._all) <= _FEW_NEEDLES:
            for needle in self._all:
                at = text.find(needle.form)
                while at >= 0:
                    yield needle, at, at + len(needle.form)
                    at = text.find(needle.form, at + 1)
            return
        by_beginning = self._by_beginning
        for at in range(len(text) - _MIN_FORM_LENGTH + 1):
            for needle in by_beginning.get(text[at : at + _MIN_FORM_LENGTH], ()):
                if text.startswith(needle.form, at):
                    yield needle, at, at + len(needle.form)

    def part_at_the_end(self, text: str, end: int) -> int:
        """How many characters up to *end* are the beginning of one of them; 0 where that is too short to say anything."""
        for at in range(max(0, end - min(self.longest, _MAX_PART_LENGTH)), end - _MIN_PART_LENGTH + 1):
            if any(form.startswith(text[at:end]) for form in self._by_first_part.get(text[at : at + _MIN_PART_LENGTH], ())):
                return end - at
        return 0

    def part_at_the_beginning(self, text: str, start: int) -> int:
        """How many characters from *start* on are the end of one of them; 0 where that is too short to say anything."""
        for end in range(min(len(text), start + min(self.longest, _MAX_PART_LENGTH)), start + _MIN_PART_LENGTH - 1, -1):
            if any(form.endswith(text[start:end]) for form in self._by_last_part.get(text[end - _MIN_PART_LENGTH : end], ())):
                return end - start
        return 0

    @cached_property
    def _by_beginning(self) -> dict[str, list[_Needle]]:
        return _grouped((needle.form[:_MIN_FORM_LENGTH], needle) for needle in self._all)

    @cached_property
    def _by_first_part(self) -> dict[str, list[str]]:
        return _grouped((needle.form[:_MIN_PART_LENGTH], needle.form) for needle in self._all)

    @cached_property
    def _by_last_part(self) -> dict[str, list[str]]:
        return _grouped((needle.form[-_MIN_PART_LENGTH:], needle.form) for needle in self._all)


def _grouped(pairs: Iterable[tuple[str, _T]]) -> dict[str, list[_T]]:
    groups: dict[str, list[_T]] = {}
    for key, item in pairs:
        groups.setdefault(key, []).append(item)
    return groups


class KnownValues:
    """The credentials that are known where a text is read, and the reading of the text without them.

    Ordinary values are left out (:func:`is_ordinary_value`). The time to read a
    text follows its length.
    """

    def __init__(self, values: Iterable[str]) -> None:
        self._values = {
            value for given in values if (value := given.strip()) and not is_ordinary_value(value)
        }

    def __bool__(self) -> bool:
        return bool(self._values)

    @property
    def reach(self) -> int:
        """How many characters one of the values may take in a text, however it is written."""
        return 12 * self._in_plain_form.longest

    def __repr__(self) -> str:
        # The values must not get into a log or a traceback.
        return f"KnownValues({len(self._values)} hidden)"

    def hide(self, text: str, *, is_part: bool = False) -> str:
        """*text* with ``***`` for each known value; it keeps the number of its lines.

        ``is_part`` says that it was taken out of a longer text (the end of a
        log, a page of it) and may begin or end in the middle of a value.
        """
        return mask_places(text, [(start, end, "") for start, end in self._places(text, is_part)])

    def read_text(self, text: str, rule: Callable[[str], str] = redact_value_text) -> str:
        """What the masking *rule* leaves of *text*, without the known values."""
        shown, hidden = rule(text), self.hide(text)
        return shown if hidden == text else self._stricter(rule(hidden), shown)

    def read_log_lines(self, lines: Sequence[str]) -> list[str]:
        """:func:`redact_log_lines` without the known values, for the lines of a part of a log."""
        shown = redact_log_lines(lines)
        text = "\n".join(lines)
        hidden = self.hide(text, is_part=True)
        if hidden == text:
            return shown
        rest = iter(hidden.split("\n"))
        without = ["\n".join(next(rest) for _ in range(line.count("\n") + 1)) for line in lines]
        return [self._stricter(line, before) for line, before in zip(redact_log_lines(without), shown)]

    def read(self, given: Any, masked: Any) -> Any:
        """*masked*, what the masking rules leave of the tree *given*, without the known values in it."""
        if not self._values or (isinstance(masked, str) and masked == REDACTED):
            return masked
        if isinstance(given, str) and isinstance(masked, str):
            hidden = self.hide(given)
            return masked if hidden == given else self._stricter(redact_value_text(hidden), masked)
        if isinstance(given, dict) and isinstance(masked, dict):
            return {
                self.hide(key) if isinstance(key, str) else key: self.read(item, masked[key]) if key in masked else REDACTED
                for key, item in given.items()
            }
        if isinstance(given, (list, tuple)) and isinstance(masked, list) and len(given) == len(masked):
            return [self.read(item, masked_item) for item, masked_item in zip(given, masked)]
        if isinstance(given, (int, float)) and not isinstance(given, bool) and str(given) in self._values:
            return REDACTED
        return masked

    def _stricter(self, shown: str, before: str) -> str:
        """*before*, or where it shows more than *shown*, *shown* with a mask for each word that *before* hides.

        The rules go by what stands around a credential. Where a known value was
        just that (the name in ``DATABASE_PASSWORD=x``), they find less once it is
        hidden. What they hide in the text as it was stays hidden.
        """
        words, words_before = Counter(_WORD_RE.findall(shown)), Counter(_WORD_RE.findall(before))
        if words_before <= words and self.hide(before) == before:
            return before
        gone = words - words_before
        return _WORD_RE.sub(lambda word: REDACTED if word.group() in gone else word.group(), shown) if gone else shown

    @cached_property
    def _in_text(self) -> _Needles:
        """The values as they are; one whose plain form says too little also in the usual ways to write it."""
        found = set(self._values)
        for value in self._values:
            if min(map(len, _plain_forms(value))) < _MIN_FORM_LENGTH:
                # A browser leaves some marks in an address as they are.
                in_addresses = {quote(value, safe=safe) for safe in ("", "!'()*")}
                found |= {*_as_json(value), value.replace("'", "'\"'\"'"), *in_addresses}
        return _Needles(_Needle(form, len(form)) for form in found)

    @cached_property
    def _in_plain_form(self) -> _Needles:
        found: set[_Needle] = set()
        for value in self._values:
            line_ends = _allowed_line_ends(value)
            found |= {_Needle(form, line_ends) for form in _plain_forms(value) if len(form) >= _MIN_FORM_LENGTH}
            found |= _in_base64(value)
        return _Needles(found)

    @cached_property
    def _without_blanks(self) -> _Needles:
        """The values of several words: a program that wraps a line puts the line end in the place of a blank."""
        return _Needles({
            _Needle(form.replace(" ", ""), _allowed_line_ends(value))
            for value in self._values
            for form in _plain_forms(value)
            if (" " in form or _line_ends(value)) and len(form.replace(" ", "")) >= _MIN_FORM_LENGTH
        })

    def _places(self, text: str, is_part: bool) -> list[tuple[int, int]]:
        if not self._values or len(text) < _MIN_PART_LENGTH:
            return []
        found = [(start, end) for _needle, start, end in self._in_text.places(text)]
        plain = _Plain(text)
        for needle, start, end in self._in_plain_form.places(plain.form):
            start -= needle.before and start > 0 and _BASE64_RE.match(plain.form, start - 1) is not None
            end += needle.behind and _BASE64_RE.match(plain.form, end) is not None
            _add_place(plain, needle, start, end, found)
        if self._without_blanks:
            form, stands_at = plain.without_blanks
            for needle, start, end in self._without_blanks.places(form):
                _add_place(plain, needle, stands_at[start], stands_at[end - 1] + 1, found)
        found += self._cut_places(plain, is_part)
        return found

    def _cut_places(self, plain: _Plain, is_part: bool) -> Iterator[tuple[int, int]]:
        """Where a part of a known value stands, because the text was cut in the middle of it."""
        text = plain.text
        ends = {mark.start() for mark in _CUT_MARK_RE.finditer(text)}
        if is_part or len(text) >= _CUT_FROM_LENGTH:
            ends.add(len(text))
        for end in map(plain.length_before, ends):
            if part := self._in_plain_form.part_at_the_end(plain.form, end):
                yield plain.place(end - part, end)
        # In front of a line whose beginning was not read stands a mark.
        start = int(plain.form.startswith("…"))
        if is_part and (part := self._in_plain_form.part_at_the_beginning(plain.form, start)):
            yield plain.place(start, start + part)


def _plain_forms(value: str) -> set[str]:
    r"""What the plain form of a text shows where the value is written.

    A value that itself holds what reads as an escape (``pass\new``, ``50%41``)
    is read in another way once its backslash or its percent sign is escaped.
    """
    if not _BEGINS_WRITTEN_RE.search(value):
        return {value}
    without_backslashes = value.replace("\\", "")
    return {_Plain(value).form, _Plain(without_backslashes).form, value.translate(_PLAIN_CHARACTERS)}


def _in_base64(value: str) -> set[_Needle]:
    """The middle of a value in base64, in the three ways it can stand among the bytes in front of it."""
    found = set()
    for written in {value, *_as_json(value)}:
        data = written.encode("utf-8", errors="replace")
        for shift in range(3):
            bits = 8 * (shift + len(data))
            whole = base64.b64encode(bytes(shift) + data).decode()[-(-8 * shift // 6) : bits // 6]
            for form in (whole, whole.replace("+", "-").replace("/", "_")):
                found.add(_Needle(form.translate(_PLAIN_CHARACTERS), _allowed_line_ends(form), shift > 0, bits % 6 > 0))
    return found


def _as_json(value: str) -> tuple[str, str]:
    """The two ways to write a text in JSON: the letters of other languages as escapes, or as they are."""
    return json.dumps(value)[1:-1], json.dumps(value, ensure_ascii=False)[1:-1]


def _line_ends(text: str) -> int:
    return sum(not found.endswith("\\") for found in _LINE_END_OR_BACKSLASHES_RE.findall(text))


def _allowed_line_ends(value: str) -> int:
    return _line_ends(value) + 1 + len(value) // 8


def _add_place(plain: _Plain, needle: _Needle, start: int, end: int, found: list[tuple[int, int]]) -> None:
    begins, ends = plain.place(start, end)
    if _line_ends(plain.text[begins:ends]) <= needle.line_ends:
        found.append((begins, ends))
