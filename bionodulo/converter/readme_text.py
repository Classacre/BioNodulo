"""Texts of a workflow in the README of its export.

A workflow may come from anybody, and its README is a page that a person
follows step by step. So a name, a path or an address in it is one line of
text, whatever it holds: never a heading, a command, a picture or a link of
its own.
"""

from __future__ import annotations

import re


def one_line(text: str) -> str:
    """*text* without line ends and signs that show nothing, of any kind."""
    return " ".join("".join(letter if letter.isprintable() else " " for letter in text).split())


def plain(text: str) -> str:
    """*text* as words of a sentence, a heading or a table, with what Markdown and HTML would read as theirs marked."""
    escaped = re.sub(r"([\\`*<>\[\]~]|(?<![^\W_])_|_(?![^\W_])|&(?=#?\w+;))", r"\\\1", one_line(text))
    # Also where no table is: a backslash in front of it would show there.
    return escaped.replace("|", "&#124;")


def code(text: str) -> str:
    """*text*, such as a path, between as many backticks as it takes to show every sign of it."""
    line = one_line(text)
    if not line:
        return "(nothing)"
    fence = "`" * (max(map(len, re.findall("`+", line)), default=0) + 1)
    # Of a blank at each end Markdown takes one away.
    return f"{fence} {line} {fence}" if "`" in line else f"{fence}{line}{fence}"


def code_in_table(text: str) -> str:
    """:func:`code` for a cell of a table, where a | ends the cell also between backticks."""
    # Behind a backslash no mark keeps it in the cell.
    return plain(text) if "\\|" in text else code(text).replace("|", "\\|")
