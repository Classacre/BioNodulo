"""Model formulas and names that tool nodes hand to R.

R builds a model frame from a formula by evaluating every term, so a term
such as ``system("...")`` runs code. A formula a workflow supplies is
therefore read here first and accepted only when it holds column names,
whole numbers, the formula operators and parentheses used for grouping:
nothing in it can be a function call, a string or a quoted name.
"""

from __future__ import annotations

import re

# A syntactic R name, as a column of a sample sheet is written in a formula.
_NAME_RE = re.compile(r"[A-Za-z.][A-Za-z0-9._]*")
_TOKEN_RE = re.compile(r"[ \t]+|(?P<name>[A-Za-z.][A-Za-z0-9._]*)|(?P<number>[0-9]+)|[-+*:/^|~()]")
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


def r_name_problem(value: object, *, input_name: str) -> str | None:
    """Why ``value`` is not one R name (a column of the sample sheet), or None when it is one."""
    text = str(value if value is not None else "").strip()
    if not _NAME_RE.fullmatch(text) or _reserved(text):
        return (
            f"Input '{input_name}' must be one column name: letters, digits, '.' and '_', "
            "starting with a letter or '.', and not a reserved word of R"
        )
    return None
