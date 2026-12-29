"""Model formulas, names, texts and numbers that tool nodes hand to R.

R builds a model frame from a formula by evaluating every term, so a term
such as ``system("...")`` runs code. A formula a workflow supplies is
therefore read here first and accepted only when it holds column names,
whole numbers, the formula operators and parentheses used for grouping:
nothing in it can be a function call, a string or a quoted name.

A node that writes an R script itself puts a text value into it only as a
string literal (:func:`r_string_literal`) and a number only as a number
(:func:`r_number_literal`), so no value becomes R code.
"""

from __future__ import annotations

import json
import math
import re

# A syntactic R name, as a column of a sample sheet is written in a formula:
# letters, digits, "." and "_", starting with a letter or with a "." that no
# digit follows (".2x" is a number and a name to R). A letter is one of any
# alphabet ("Größe", "température"): R reads those as names in a UTF-8
# locale, and in another one a formula holding them is a parse error in R,
# never code. Digits are 0 to 9 only.
_NAME = r"(?:[^\W\d_]|\.(?![0-9]))(?:[^\W\d]|[0-9.])*"
_NAME_RE = re.compile(_NAME)
_TOKEN_RE = re.compile(rf"[ \t]+|(?P<name>{_NAME})|(?P<number>[0-9]+)|[-+*:/^|~()]")


def _not_in_a_name(token: str) -> str | None:
    """The first character of *token* R does not read as part of a name, or None (the regex word class also takes "²")."""
    return next((character for character in token if not (character.isalpha() or character in "0123456789._")), None)
# R's reserved words (?Reserved) are syntax, never a column: `repeat x`
# alone is a loop that never ends.
_RESERVED = frozenset({
    "if", "else", "repeat", "while", "function", "for", "in", "next", "break",
    "TRUE", "FALSE", "NULL", "Inf", "NaN", "NA", "NA_integer_", "NA_real_", "NA_character_", "NA_complex_",
})
_RESERVED_RE = re.compile(r"\.\.\.|\.\.[0-9]+")


def _refusal(input_name: str, detail: str) -> str:
    return (
        f"Input '{input_name}' may hold only column names, whole numbers, the operators + - * : / ^ | "
        "and parentheses for grouping. Function calls are not allowed: a transformed term such as "
        f"log(x) needs its own column in the sample sheet. Refused: {detail}"
    )


def _reserved(name: str) -> bool:
    return name in _RESERVED or bool(_RESERVED_RE.fullmatch(name))


def model_formula_problem(value: object, *, input_name: str, tilde: bool) -> str | None:
    """Why ``value`` is not a model formula a tool may hand to R, or None when it is one.

    With ``tilde`` the formula starts with ``~`` (DESeq2's design); without
    it, it is the right-hand side only (ANCOM-BC). An opening parenthesis is
    accepted only where a term begins, so a name followed by ``(`` (a call,
    with or without space between) is refused, and so is everything outside
    the grammar: quotes, backticks, ``$``, ``@``, ``[``, ``{``, ``;``,
    ``%``, ``,``, ``::``, a backslash and a line break.
    """
    text = str(value if value is not None else "")
    body = text.strip()
    if tilde:
        if not body.startswith("~"):
            return f"Input '{input_name}' must be an R formula beginning with '~', such as '~ condition'"
        body = body[1:]
    position = 0
    expects_term = True
    depth = 0
    terms = 0
    previous = ""
    while position < len(body):
        match = _TOKEN_RE.match(body, position)
        if match is None:
            return _refusal(input_name, f"the character {body[position]!r}")
        position = match.end()
        token = match.group(0)
        if token.isspace():
            continue
        if match.group("name") is not None or match.group("number") is not None:
            if (character := _not_in_a_name(token)) is not None:
                return _refusal(input_name, f"the character {character!r}")
            if _reserved(token):
                return _refusal(input_name, f"{token!r}, a reserved word of R")
            expects_term = False
            terms += 1
        elif token == "(":
            if not expects_term:
                return _refusal(input_name, f"'{previous}(', which would call a function")
            depth += 1
        elif token == ")":
            depth -= 1
            if depth < 0:
                return _refusal(input_name, "a ')' that closes no '('")
            expects_term = False
        elif token == "~":
            return _refusal(input_name, "a '~' after the start" if tilde else "'~' (give the right-hand side only)")
        elif token == ":" and previous == ":":
            return _refusal(input_name, "'::', which names a function of a package")
        else:
            expects_term = True
        previous = token
    if depth:
        return _refusal(input_name, "a '(' that is not closed")
    if not terms:
        return f"Input '{input_name}' must name at least one column of the sample sheet"
    return None


_INTEGER_RE = re.compile(r"[+-]?[0-9]+")
_DECIMAL_RE = re.compile(r"[+-]?(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def r_string_literal(value: object) -> str:
    """``value`` as an R string literal that R reads back as exactly that text.

    JSON's string syntax with every character outside printable ASCII escaped
    is valid R: the literal holds printable ASCII only, so a quote, a
    backslash or a line break of the value cannot end it, and nothing of the
    value can end the line or the script it is written into.
    """
    return json.dumps(str(value), ensure_ascii=True)


def r_number(value: object) -> float | None:
    """The finite number ``value`` holds, or None when it is not one.

    Accepted: an int or a float (not a bool), or a text that is a plain
    decimal number with optional surrounding spaces. Not accepted: ``nan``,
    ``inf``, digit separators (``1_000``) and anything else Python's
    ``float()`` would also read.
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            number = float(value)
        except OverflowError:
            # A whole number past the float range (some 300 digits and more).
            return None
    else:
        text = str(value).strip(" ")
        if not _DECIMAL_RE.fullmatch(text):
            return None
        number = float(text)
    return number if math.isfinite(number) else None


def _shown(value: object) -> str:
    """``value`` quoted for a message, cut short; a whole number too long for str() is described instead."""
    try:
        text = str(value)
    except ValueError:
        return "a whole number with too many digits"
    return repr(text if len(text) <= 60 else f"{text[:57]}...")


def r_number_literal(value: object, *, input_name: str) -> str:
    """``value`` written as an R number, or a ValueError naming ``input_name`` when it is not a finite number."""
    if r_number(value) is None:
        raise ValueError(f"Input '{input_name}' must be a number, not {_shown(value)}")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    text = str(value).strip(" ")
    return str(int(text)) if _INTEGER_RE.fullmatch(text) else repr(float(text))


def r_name_problem(value: object, *, input_name: str) -> str | None:
    """Why ``value`` is not one R name (a column of the sample sheet), or None when it is one."""
    text = str(value if value is not None else "").strip()
    if not _NAME_RE.fullmatch(text) or _not_in_a_name(text) is not None or _reserved(text):
        return (
            f"Input '{input_name}' must be one column name: letters (of any alphabet), the digits 0 to 9, "
            "'.' and '_', starting with a letter or a '.' that no digit follows, and not a reserved word of R"
        )
    return None
