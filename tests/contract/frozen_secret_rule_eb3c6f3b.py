"""Frozen copy of the backend secret-name rule at eb3c6f3b (CP-49), before SM-08 merged it with the contract.

Lines 15-126 of ``bionodulo/core/credentials.py`` at that commit, verbatim (checked by
``test_the_frozen_tip_rule_is_the_rule_at_eb3c6f3b``). Never edit the copied block: the property test in
``test_secret_keys.py`` measures the current rule against it.
"""

# ruff: noqa
from __future__ import annotations

import re
from typing import Any

# --- verbatim from eb3c6f3b:bionodulo/core/credentials.py, lines 15-126 ---
_SECRET_KEY_PARTS = frozenset({
    "apikey",
    "api_key",
    "authorization",
    "auth",
    "bearer",
    "client_secret",
    "credential",
    "credentials",
    "key",
    "passphrase",
    "passphrases",
    "passwd",
    "password",
    "passwords",
    "secret",
    "secrets",
    "token",
})

# "keys" and "tokens" are everyday words in data files (a list of column
# names, the words of a text, a model's token budget), so a plural counts only
# behind a word that says what the key or token opens: api_keys, refreshTokens.
_SECRET_QUALIFIERS = frozenset({
    "access", "account", "api", "auth", "bearer", "client", "encryption", "id", "master", "private", "refresh",
    "secret", "session", "signing",
})
_SECRET_QUALIFIED_PLURALS = frozenset({"keys", "tokens"})

# "pass" is a password as the whole name or after a word that says whose
# ("db_pass", "smtpPass"). After a word that counts or orders passes it is
# not: two_pass (a mode that reads a file twice), n_pass, first_pass, tag_pass
# (the name of a tag), qc_pass, filter_pass, high_pass, band_pass.
_PASS_COUNT_WORDS = frozenset({
    "n", "num", "number", "count", "total", "min", "max", "per", "each", "all", "any",
    "first", "second", "third", "last", "next", "prev", "one", "two", "three", "single", "double", "dual", "multi",
    "tag", "qc", "filter", "high", "low", "band", "notch", "by", "hard", "soft",
})


# Run-together spellings such as "accesstoken" or "openaiapikey" are matched by
# their ending. Bare "key" and "auth" are left out on purpose: "monkey",
# "turnkey" and "oauth" are not secrets.
_SECRET_KEY_SUFFIXES = (
    "apikey",
    "credential",
    "credentials",
    "passphrase",
    "passphrases",
    "password",
    "passwords",
    "privatekey",
    "secret",
    "secrets",
    "token",
    # Plurals of the run-together spellings, long enough that no ordinary
    # word ends in the same letters.
    "apikeys",
    "accesskeys",
    "privatekeys",
    "secretkeys",
    "accesstokens",
    "refreshtokens",
    "authtokens",
)

_ACRONYM_BOUNDARY = re.compile(r"([A-Z]+)([A-Z][a-z])")
_CAMEL_BOUNDARY = re.compile(r"([a-z0-9])([A-Z])")

# Entries of a {"name": "OPENAI_API_KEY", "value": "..."} list (container env,
# CI variables) carry the secret under a neutral key.
_PAIR_NAME_KEYS = frozenset({"name", "key"})
_PAIR_VALUE_KEY = "value"


def _name_words(name: Any) -> list[str]:
    """The lower-case words of a name written in snake, kebab, dotted or camel case."""
    text = _CAMEL_BOUNDARY.sub(r"\1_\2", _ACRONYM_BOUNDARY.sub(r"\1_\2", str(name).strip()))
    return text.lower().replace("-", "_").replace(".", "_").split("_")


def is_pass_name(name: Any, *, bare: bool = True) -> bool:
    """Whether a name ends in the word "pass" the way a password's name does.

    ``bare`` says whether the name "pass" alone counts: it does as a key of a
    JSON or YAML file, not in free text, where "tests pass: 12" and a VCF's
    "PASS" are not passwords.
    """
    return _ends_in_pass(_name_words(name), bare)


def _ends_in_pass(words: list[str], bare: bool) -> bool:
    if words[-1] != "pass":
        return False
    return bare if len(words) == 1 else words[-2] not in _PASS_COUNT_WORDS


def is_secret_key(key: Any) -> bool:
    """Return whether a mapping key is likely to contain a secret value."""
    words = _name_words(key)
    if len(words) > 1 and words[-1] in ("count", "counts"):
        # How many tokens or keys there are, not one of them.
        return False
    normalized = "_".join(words)
    compact = "".join(words)
    if normalized in _SECRET_KEY_PARTS or compact in _SECRET_KEY_PARTS:
        return True
    if compact.endswith(_SECRET_KEY_SUFFIXES) or _ends_in_pass(words, True):
        return True
    if len(words) > 1 and words[-1] in _SECRET_QUALIFIED_PLURALS and words[-2] in _SECRET_QUALIFIERS:
        return True
    return any(part in words for part in _SECRET_KEY_PARTS)
# --- end of the verbatim block ---
