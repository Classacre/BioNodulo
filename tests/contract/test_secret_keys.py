"""The backend masks exactly the names the contract's shared example list marks as secret."""

from __future__ import annotations

import ast
import importlib.util
import itertools
import json
import re
import shutil
import subprocess
from collections import Counter
from functools import lru_cache
from pathlib import Path

import pytest

from bionodulo.contract.secret_keys import (
    COUNT_NAME_ENDINGS,
    KEY_DATA_FOLLOWERS,
    KEY_DATA_WORDS,
    KEY_OWNER_WORDS,
    ORDINARY_PLURALS,
    PASS_COUNT_WORDS,
    SECRET_KEY_ENDINGS,
    SECRET_KEY_EXAMPLES,
    SECRET_KEY_PLURAL_WORDS,
    SECRET_KEY_WORDS,
    SECRET_KIND_FOLLOWERS,
    TOKEN_COUNT_WORDS,
    TOKEN_CREDENTIAL_WORDS,
    TOKENS_COUNT_WORDS,
)
from bionodulo.core.credentials import REDACTED, _name_words, is_secret_key, redact_tree

_APP = Path(__file__).resolve().parents[2]
_NODE_METADATA = _APP / "bionodulo" / "nodes" / "node_metadata.json"


@pytest.mark.parametrize("key", SECRET_KEY_EXAMPLES["secret"])
def test_shared_secret_examples_are_masked(key: str) -> None:
    assert is_secret_key(key)
    assert redact_tree({key: "hidden"}) == {key: REDACTED}


@pytest.mark.parametrize("key", SECRET_KEY_EXAMPLES["not_secret"])
def test_shared_ordinary_examples_stay_visible(key: str) -> None:
    assert not is_secret_key(key)
    assert redact_tree({key: 512}) == {key: 512}


def test_every_word_is_a_secret_and_every_ending_also_in_the_plural() -> None:
    for word in (*SECRET_KEY_WORDS, *SECRET_KEY_PLURAL_WORDS):
        assert is_secret_key(word), word
    for ending in SECRET_KEY_ENDINGS:
        assert is_secret_key("my" + ending) and is_secret_key("my" + ending + "s"), ending


def test_the_plural_words_are_the_plurals_of_the_one_word_secret_words_but_key_and_token() -> None:
    assert sorted(SECRET_KEY_PLURAL_WORDS) == sorted(
        word + "s" for word in SECRET_KEY_WORDS if "_" not in word and word not in {"key", "token"}
    )


@pytest.mark.parametrize("plural", SECRET_KEY_PLURAL_WORDS)
def test_a_plural_secret_word_marks_a_secret_wherever_it_stands(plural: str) -> None:
    for key in (f"{plural}_json", f"{plural.upper()}_FILE", f"aws_{plural}_file", f"{plural}Manager", f"{plural}.map"):
        assert is_secret_key(key), key
    assert redact_tree({f"{plural}_dict": {"GITHUB": "hidden"}}) == {f"{plural}_dict": REDACTED}
    # A name that ends in a count is still a number, and a true or false still shows.
    assert not is_secret_key(f"{plural}_count")
    assert redact_tree({f"include_{plural}": True}) == {f"include_{plural}": True}


def test_a_mapping_under_a_secret_name_is_masked_whole() -> None:
    assert redact_tree({"api_secrets": {"provider": "hidden"}, "keys": ["sample"]}) == {
        "api_secrets": REDACTED,
        "keys": ["sample"],
    }


@pytest.mark.parametrize("count", TOKEN_COUNT_WORDS)
def test_a_count_word_makes_token_and_tokens_a_count(count: str) -> None:
    for key in (f"{count}_tokens", f"token_{count}", f"{count}Tokens", f"{count}tokens", f"{count}token"):
        assert not is_secret_key(key), key
    assert is_secret_key(f"{count}_access_secret")


@pytest.mark.parametrize("count", TOKENS_COUNT_WORDS)
def test_a_plural_count_word_makes_only_tokens_a_count(count: str) -> None:
    for key in (f"{count}_tokens", f"tokens_{count}", f"{count}Tokens", f"{count}tokens"):
        assert not is_secret_key(key), key
    for key in (f"{count}_token", f"token_{count}", f"{count}Token", f"{count}token"):
        assert is_secret_key(key), key


def _credential_words() -> list[str]:
    singular = [word for word in SECRET_KEY_WORDS if word != "token" and "_" not in word]
    return [*singular, *(word + "s" for word in singular), *TOKEN_CREDENTIAL_WORDS]


def test_a_credential_word_keeps_a_token_a_credential() -> None:
    for credential in _credential_words():
        for count in (*TOKEN_COUNT_WORDS, *TOKENS_COUNT_WORDS):
            keys = [f"{credential}_{count}_tokens", f"{count}_{credential}_token"]
            if count not in COUNT_NAME_ENDINGS:
                keys.append(f"{credential}_token_{count}")
            for key in keys:
                assert is_secret_key(key), key


@pytest.mark.parametrize("ending", COUNT_NAME_ENDINGS)
def test_a_name_that_ends_in_count_is_a_number_whatever_it_counts(ending: str) -> None:
    for credential in (*_credential_words(), "token", "tokens"):
        assert not is_secret_key(f"{credential}_{ending}"), credential
        assert not is_secret_key(f"{credential}_token_{ending}"), credential
    # Only as the last word: a count word in front does not hide a secret.
    assert is_secret_key(f"{ending}_api_key")
    assert is_secret_key(ending + "_password")
    assert not is_secret_key(ending)


@pytest.mark.parametrize("word", ORDINARY_PLURALS)
def test_an_everyday_plural_alone_is_data_but_with_an_owner_in_front_a_secret(word: str) -> None:
    assert not is_secret_key(word) and not is_secret_key(word.upper())
    assert redact_tree({word: ["sample", "lane"]}) == {word: ["sample", "lane"]}
    assert is_secret_key(f"api_{word}") and is_secret_key(f"access_{word}") and is_secret_key(f"session{word}")


@pytest.mark.parametrize("word", PASS_COUNT_WORDS)
def test_a_pass_after_a_word_that_counts_or_orders_passes_stays_visible(word: str) -> None:
    assert not is_secret_key(f"{word}_pass")
    assert is_secret_key(f"{word}_password")


def test_a_pass_after_any_other_word_or_alone_is_a_password() -> None:
    for key in ("pass", "PASS", "db_pass", "dbPass", "smtp-pass", "user.pass", "ftp_pass"):
        assert is_secret_key(key), key
    for key in ("dbpass", "passage", "bypass", "pass_filter", "variants_pass_vcf", "passes"):
        assert not is_secret_key(key), key


def test_a_switch_about_secrets_shows_its_true_or_false_but_not_a_list() -> None:
    """A switch has a secret's name: its yes or no stays visible, anything else under that name is masked."""
    assert redact_tree({"inherit_secrets": True, "include_credentials": False, "pass": True}) == {
        "inherit_secrets": True,
        "include_credentials": False,
        "pass": True,
    }
    assert redact_tree({"include_secrets": ["hidden"], "allow_tokens": "hidden", "pass": 1234}) == {
        "include_secrets": REDACTED,
        "allow_tokens": REDACTED,
        "pass": REDACTED,
    }


_BASE_SECRET_KEY_PARTS = frozenset(
    {"apikey", "api_key", "authorization", "auth", "bearer", "client_secret", "credential", "key", "password",
     "secret", "token"}
)
_BASE_SECRET_KEY_SUFFIXES = ("apikey", "credential", "password", "privatekey", "secret", "token")


def _base_rule(key: str) -> bool:
    """The backend rule before the contract (commit fd934616): whole parts and singular endings only."""
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", key.strip()))
    normalized = text.lower().replace("-", "_").replace(".", "_")
    compact = normalized.replace("_", "")
    if normalized in _BASE_SECRET_KEY_PARTS or compact in _BASE_SECRET_KEY_PARTS:
        return True
    if compact.endswith(_BASE_SECRET_KEY_SUFFIXES):
        return True
    return any(part in normalized.split("_") for part in _BASE_SECRET_KEY_PARTS)


def test_the_old_rule_helper_is_that_rule() -> None:
    assert _base_rule("apiKey") and _base_rule("accessToken") and _base_rule("max_tokens") is False
    assert not _base_rule("api_keys") and not _base_rule("inherit_secrets") and not _base_rule("pass")


# --- the frozen rule of the branch tip and the property over a generated corpus ---------------------------------
#
# The rule changed in three rounds, and each time a hand-picked list of names missed a class of names that an
# earlier rule masked. The property below compares the current rule with the frozen rule of the branch tip before
# SM-08 merged it (CP-49, eb3c6f3b) over a corpus generated from the rule's own words, so that a later change of the
# rule cannot lose a class of names unseen.

_TIP_RULE_FILE = Path(__file__).with_name("frozen_secret_rule_eb3c6f3b.py")
_TIP_COMMIT = "eb3c6f3b"
_TIP_LINES = (15, 126)


def _load_tip_rule():
    spec = importlib.util.spec_from_file_location("frozen_secret_rule_eb3c6f3b", _TIP_RULE_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_TIP = _load_tip_rule()


def _tip_rule(key: str) -> bool:
    return bool(_TIP.is_secret_key(key))


def test_the_frozen_tip_rule_is_the_rule_at_eb3c6f3b() -> None:
    # Pinned by names, so that it cannot drift even where git is not at hand.
    for key in ("credentials_json", "secrets_dict", "max_token", "token_used", "max_client_tokens", "db_pass",
                "access_keys", "inherit_secrets", "x/two_pass"):
        assert _tip_rule(key), key
    for key in ("max_tokens", "prompt_tokens", "API Key", "ssh_keys", "stop_tokens", "two_pass", "key_count",
                "tokens", "keys", "sort_keys", "monkey"):
        assert not _tip_rule(key), key
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not at hand; the names above pin the copy")
    shown = subprocess.run(
        [git, "show", f"{_TIP_COMMIT}:bionodulo/core/credentials.py"],
        cwd=_APP, capture_output=True, text=True, encoding="utf-8", check=False,
    )
    if shown.returncode != 0:
        pytest.skip(f"git cannot show {_TIP_COMMIT} here; the names above pin the copy")
    first, last = _TIP_LINES
    original = shown.stdout.splitlines()[first - 1:last]
    copy = _TIP_RULE_FILE.read_text(encoding="utf-8").splitlines()[first - 1:last]
    assert copy == original


# A token count written as one word: ``maxtoken``, ``tokenused``; with the plural ``usedtokens``, ``inputtokens``.
_RUN_TOGETHER_TOKEN_COUNTS = frozenset(
    spelling for count in TOKEN_COUNT_WORDS for spelling in (f"{count}token", f"token{count}")
)
_RUN_TOGETHER_TOKENS_COUNTS = frozenset(
    f"{count}tokens" for count in (*TOKEN_COUNT_WORDS, *TOKENS_COUNT_WORDS)
)
# Ordinary words that own or describe a secret, or neither: they make the corpus' names look like real ones
# (GOOGLE_APPLICATION_CREDENTIALS_JSON, db_passwords_list, stop_tokens), some with a digit inside (s3, v2).
_OWNER_WORDS = (
    "allow", "application", "aws", "column", "config", "data", "db", "dict", "enable", "file", "ftp", "github",
    "google", "has", "include", "inherit", "is", "join", "json", "k8s", "list", "manager", "map", "model", "my",
    "name", "obs", "path", "primary", "s3", "smtp", "sort", "special", "ssh", "stop", "user", "use", "v2", "value",
    "values", "var", "x",
)
# The words of the full three-word combinations: one or more of every kind the rule knows.
_TRIPLE_WORDS = (
    "credentials", "secrets", "passwords", "passphrases", "auths", "keys", "tokens", "key", "token", "secret",
    "password", "auth", "apikey", "accesstoken", "privatekey", "max", "count", "prompt", "used", "per", "pass",
    "two", "qc", "client", "access", "private", "refresh", "api", "db", "json", "sort", "user",
    "maxtoken", "usedtoken", "tokenused", "maxtokens", "aws", "batch", "col",
)
# A further sample of three-word combinations of all corpus words: every _TRIPLE_STEP-th one, modulo their number.
_TRIPLE_SAMPLE = 15_000
_TRIPLE_STEP = 1_000_003
# Separators the tip rule does not split at, for the two-word names: a space, a slash and a non-ASCII letter.
_OTHER_SEPARATORS = (" ", "/", "é")


def _spellings(words: tuple[str, ...], *, separators: tuple[str, ...] = ()) -> set[str]:
    """The name in snake_case, camelCase, UPPER_SNAKE, run together, dotted, hyphenated and with ``separators``."""
    atoms = [atom for word in words for atom in word.split("_")]
    snake = "_".join(atoms)
    names = {
        snake,
        atoms[0] + "".join(atom.capitalize() for atom in atoms[1:]),
        snake.upper(),
        "".join(atoms),
        ".".join(atoms),
        "-".join(atoms),
    }
    names.update(separator.join(atoms) for separator in separators)
    return names


def _corpus_words() -> list[str]:
    """The contract's words, the frozen rules' words, the plural of each secret word, the owner words, the words
    next to ``key`` that make it a secret or data, and the token counts written as one word (``maxtoken``,
    ``usedtokens``)."""
    secret = {
        *SECRET_KEY_WORDS, *SECRET_KEY_ENDINGS, *SECRET_KEY_PLURAL_WORDS, *_TIP._SECRET_KEY_PARTS,
        *_TIP._SECRET_KEY_SUFFIXES, *_BASE_SECRET_KEY_PARTS,
    }
    return sorted(
        secret | {word + "s" for word in secret} | set(ORDINARY_PLURALS) | set(COUNT_NAME_ENDINGS)
        | set(TOKEN_COUNT_WORDS) | set(TOKENS_COUNT_WORDS) | {"pass"} | set(PASS_COUNT_WORDS)
        | set(TOKEN_CREDENTIAL_WORDS) | set(_TIP._SECRET_QUALIFIERS) | set(_OWNER_WORDS)
        | set(KEY_OWNER_WORDS) | set(KEY_DATA_WORDS) | set(KEY_DATA_FOLLOWERS) | set(SECRET_KIND_FOLLOWERS)
        | _RUN_TOGETHER_TOKEN_COUNTS | _RUN_TOGETHER_TOKENS_COUNTS
    )


def _catalogue_parameters() -> list[tuple[str, str, str]]:
    """(node, name, type) of every input of the shipped catalogue, and of every output name with type "output"."""
    catalogue = json.loads(_NODE_METADATA.read_text(encoding="utf-8"))
    parameters = []
    for node_id, meta in catalogue.items():
        for section in (meta.get("input") or {}).values():
            if isinstance(section, dict):
                for name, spec in section.items():
                    kind = spec[0] if isinstance(spec, list) and spec and isinstance(spec[0], str) else "choice"
                    parameters.append((node_id, name, kind))
        parameters.extend((node_id, name, "output") for name in meta.get("output_name") or [])
    return parameters


def _leftovers_tables() -> list[str]:
    """SECRET_NAMES and ORDINARY_NAMES of tests/test_secret_leftovers.py, read as they are written there."""
    tree = ast.parse((_APP / "tests" / "test_secret_leftovers.py").read_text(encoding="utf-8"))
    tables = {
        target.id: ast.literal_eval(node.value)
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name) and target.id in {"SECRET_NAMES", "ORDINARY_NAMES"}
    }
    assert set(tables) == {"SECRET_NAMES", "ORDINARY_NAMES"}
    return [*tables["SECRET_NAMES"], *tables["ORDINARY_NAMES"]]


@lru_cache(maxsize=1)
def _corpus() -> dict[str, str]:
    """Every name of the corpus, with the source it first came from."""
    corpus: dict[str, str] = {}

    def add(names, source: str) -> None:
        for name in names:
            corpus.setdefault(name, source)

    add((name for _node, name, _kind in _catalogue_parameters()), "catalogue")
    add(_leftovers_tables(), "leftovers tables")
    add((*SECRET_KEY_EXAMPLES["secret"], *SECRET_KEY_EXAMPLES["not_secret"]), "shared examples")
    words = _corpus_words()
    for word in words:
        add(_spellings((word,)), "one word")
    for pair in itertools.product(words, repeat=2):
        add(_spellings(pair, separators=_OTHER_SEPARATORS), "two words")
    for triple in itertools.product(_TRIPLE_WORDS, repeat=3):
        add(_spellings(triple), "three words")
    size = len(words)
    for step in range(_TRIPLE_SAMPLE):
        index = step * _TRIPLE_STEP % size**3
        add(_spellings((words[index // size**2], words[index // size % size], words[index % size])), "three words")
    return corpus


# The written exemptions. A name the tip rule masks and the current rule shows fails the property unless one of
# these rules covers it.

_TOKEN_SPELLINGS = _RUN_TOGETHER_TOKEN_COUNTS | {"token", "tokens"} | {
    spelling for count in (*TOKEN_COUNT_WORDS, *TOKENS_COUNT_WORDS) for spelling in (f"{count}tokens", f"tokens{count}")
}
# The credential words of contract rule 5, read from the contract's lists.
_TOKEN_CREDENTIALS = frozenset(
    {word for word in SECRET_KEY_WORDS if word != "token"} | {word + "s" for word in SECRET_KEY_WORDS if word != "token"}
    | set(SECRET_KEY_PLURAL_WORDS) | set(TOKEN_CREDENTIAL_WORDS)
)
_CONTRACT_ENDINGS = (*SECRET_KEY_ENDINGS, *(ending + "s" for ending in SECRET_KEY_ENDINGS))
# The endings of contract rule 6 with a provider's or credential's key: awskey, openaikeys.
_OWNER_KEY_ENDINGS = tuple(f"{owner}key{plural}" for owner in KEY_OWNER_WORDS for plural in ("", "s"))


def _tip_rule_without_token():
    """The frozen tip rule with ``token`` taken out of its words and endings: what the tip masks for another reason."""
    module = _load_tip_rule()
    module._SECRET_KEY_PARTS = module._SECRET_KEY_PARTS - {"token"}
    module._SECRET_KEY_SUFFIXES = tuple(suffix for suffix in module._SECRET_KEY_SUFFIXES if suffix != "token")
    return module.is_secret_key


_TIP_WITHOUT_TOKEN = _tip_rule_without_token()


def _exempt_singular_token_count(name: str) -> bool:
    """Exemption 1: a count of tokens written with the singular ``token`` (``max_token``, ``token_used``).

    Reason: round 1 accepted these as counts (contract rule 5); the tip rule took them for credentials only for the
    word ``token``. The rule is narrow. The name must have the word ``token`` and a count word of
    ``TOKEN_COUNT_WORDS``, or have a word that is a run-together singular count (``maxtoken``), alone or next to
    ``tokens`` (``max_tokens_maxtoken``); ``github_token`` has no count.
    No word may be a credential word of contract rule 5 (``refresh_token_used``, ``max_client_token``) or end like
    a secret (``max_token_accesstoken``). And the tip rule must show the name once ``token`` is taken out of its
    word and ending lists, so a name the tip masks for a second reason (``max_token_db_pass``: a password ``pass``)
    is not exempt.
    """
    words = _name_words(name)
    counted = ("token" in words and bool(set(words) & set(TOKEN_COUNT_WORDS))) or any(
        word in _RUN_TOGETHER_TOKEN_COUNTS for word in words
    )
    credential = bool(_TOKEN_CREDENTIALS & set(words)) or any(
        word not in _TOKEN_SPELLINGS and word.endswith(_CONTRACT_ENDINGS) for word in words
    )
    return counted and not credential and not _TIP_WITHOUT_TOKEN(name)


def _exempt_split_only(name: str) -> bool:
    """Exemption 2: the tip rule splits the name elsewhere, and given the current rule's words it shows the name too.

    Reason: the tip rule splits a name only at ``-``, ``.``, ``_`` and a change of case, so in ``x/two_pass`` it
    reads a word ``x/two`` before ``pass`` and takes a two-pass switch for a password, in ``secret_x/count`` it
    misses the count, and in ``tag._pass`` it reads an empty word between the two separators before ``pass``. The
    current rule splits at every character that is not an ASCII letter or digit and drops empty words. The
    difference is the splitter alone; the corpus' snake_case spellings check the rest of the rule.
    """
    words = _name_words(name)
    return _TIP._name_words(name) != words and not _tip_rule("_".join(words))


def _exempt_data_key(name: str) -> bool:
    """Exemption 3: a ``key`` that names a column, a field or a name (``sort_key``, ``batch_key``, ``key_col``).

    Reason: a bare ``key`` has been a secret word since the first rule, so every shipped parameter that selects a
    column by key was masked (``batch_key``, ``cell_type_key``, ``join_key``, INT ``key_col``) and the dry-run
    preview hid every occurrence of its value. Contract rule 7 reads the word next to ``key``: a data word before it
    (``KEY_DATA_WORDS``) or after it (``KEY_DATA_FOLLOWERS``), both lists taken from the shipped parameters. The rule
    is narrow. No word of the name may be a provider or credential word (``aws_sort_key``, ``api_key_column``) or end
    like a secret, also with a provider's key (``x_accesskey_sort_key``). And the tip rule must show the name once
    every such ``key`` is replaced by a neutral word, so a name the tip masks for a second reason
    (``sort_key_password``, ``key_col_token``) is not exempt.
    """
    words = _name_words(name)
    data = {
        index for index, word in enumerate(words)
        if word == "key" and (
            (index and words[index - 1] in KEY_DATA_WORDS)
            or (index + 1 < len(words) and words[index + 1] in KEY_DATA_FOLLOWERS)
        )
    }
    if not data or set(words) & set(KEY_OWNER_WORDS):
        return False
    if any(word.endswith(_CONTRACT_ENDINGS + _OWNER_KEY_ENDINGS) for word in words):
        return False
    return not _tip_rule("_".join("x" if index in data else word for index, word in enumerate(words)))


# The secret words that are no key: contract rule 8 leaves key, apikey and passkey to rule 7.
_KIND_WORDS = frozenset(
    word for word in (*SECRET_KEY_WORDS, *SECRET_KEY_PLURAL_WORDS) if not word.endswith(("key", "keys"))
)


def _exempt_secret_kind(name: str) -> bool:
    """Exemption 4: a secret word that names the kind of a secret or the name it is stored under.

    Reason: ``auth_mode`` (none, bearer or basic), ``token_type`` ("Bearer"), ``secret_name`` and ``credential_name``
    (the name a secret is stored under) hold no secret, but every rule so far masked a name with a secret word, so
    HTTP Request's ``auth_mode`` was masked in every plan and every assistant read. Contract rule 8 reads the word
    after a secret word that is no key: a kind word (``SECRET_KIND_FOLLOWERS``). The rule is narrow. No other word of
    the name may end like a secret, also with a provider's key (``x_accesstoken_auth_mode``). And the tip rule must
    show the name once each such secret word is replaced by a neutral word, so a name the tip masks for a second
    reason (``auth_mode_password``, ``auth_token_type``, ``token_type_secret``) is not exempt.
    """
    words = _name_words(name)
    kinds = {
        index for index, word in enumerate(words)
        if word in _KIND_WORDS and index + 1 < len(words) and words[index + 1] in SECRET_KIND_FOLLOWERS
    }
    if not kinds:
        return False
    endings = _CONTRACT_ENDINGS + _OWNER_KEY_ENDINGS
    if any(word.endswith(endings) and word not in _TOKEN_SPELLINGS for index, word in enumerate(words)
           if index not in kinds):
        return False
    return not _tip_rule("_".join("x" if index in kinds else word for index, word in enumerate(words)))


_EXEMPTIONS = {
    "singular token count": _exempt_singular_token_count,
    "tip splitter only": _exempt_split_only,
    "data key": _exempt_data_key,
    "kind of a secret": _exempt_secret_kind,
}


def _exemption(name: str) -> str | None:
    return next((label for label, rule in _EXEMPTIONS.items() if rule(name)), None)


@lru_cache(maxsize=1)
def _differences() -> tuple[tuple[str, ...], tuple[str, ...]]:
    """(names the tip rule masks and the current rule shows, names the current rule masks and the tip rule shows)."""
    lost, gained = [], []
    for name in _corpus():
        tip, now = _tip_rule(name), is_secret_key(name)
        if tip and not now:
            lost.append(name)
        elif now and not tip:
            gained.append(name)
    return tuple(sorted(lost)), tuple(sorted(gained))


def test_the_exemptions_are_rules_that_cover_only_their_kind() -> None:
    # The tip rule without its word token still masks for every other reason it has.
    for name in ("credentials_json", "db_pass", "access_keys", "accesstokens", "max_client_tokens"):
        assert _TIP_WITHOUT_TOKEN(name), name
    assert not _TIP_WITHOUT_TOKEN("max_token") and _tip_rule("max_token")
    for name in ("max_token", "token_used", "maxtoken", "MAX_TOKEN", "max token", "budget_token_file",
                 "used_accesske_ys_token", "limit_toke_n_token", "max_tokens_maxtoken", "prompt_tokens_usedtoken",
                 "TOKENS_INPUT_NUMBERTOKEN", "completion_tokens_tokenused_maxtoken"):
        assert _tip_rule(name) and not is_secret_key(name) and _exempt_singular_token_count(name), name
    for name in ("x/two_pass", "secret_x/count", "xétwo_pass", "TAG._PASS", "has-n__pass"):
        assert _tip_rule(name) and not is_secret_key(name) and _exempt_split_only(name), name
    for name in ("sort_key", "batchKey", "CELL_TYPE_KEY", "key_col", "key-column-a", "key_name", "key_capt_idx",
                 "json_sort_key", "key_col_list", "join_key_sort_key", "labels_key", "key_field", "index_key"):
        assert _tip_rule(name) and not is_secret_key(name) and _exempt_data_key(name), name
    for name in ("auth_mode", "authMode", "token_type", "secret_name", "credential_name", "passwords_kind",
                 "AUTH_SCHEME"):
        assert _tip_rule(name) and not is_secret_key(name) and _exempt_secret_kind(name), name
    # Not exempt: a credential word or a second reason of the tip; the current rule masks these.
    for name in ("max_token_db_pass", "credentials_json", "max_client_tokens", "max_client_token", "refresh_token_used",
                 "max_token_privatekey", "max_tokens_privatekey", "github_token", "prompt_token_tokens",
                 "t_otal_token", "toétal token", "max_tokens_two_pass_word", "limit_primaryaccess_tokens",
                 "max_token_accesstoken", "max_client_tokens_maxtoken", "refresh_tokens_usedtoken",
                 "max_tokens_maxtoken_privatekey", "max_tokens_maxtoken_db_pass",
                 "key", "license_key", "new_key", "database_key", "key_sort", "aws_sort_key", "api_key_column",
                 "sort_key_password", "key_col_token", "x_accesskey_sort_key", "sort_key_githubkey", "key_sort_key",
                 "openai_sort_key", "batch_key_db_pass", "auth_mode_password", "auth_token_type", "token_type_secret",
                 "x_accesstoken_auth_mode", "apikey_name", "secret_names", "auth_mode_db_pass"):
        assert _exemption(name) is None and _tip_rule(name) and is_secret_key(name), name


def test_the_corpus_is_generated_from_every_kind_of_word() -> None:
    corpus = _corpus()
    sources = Counter(corpus.values())
    assert len(corpus) > 400_000, len(corpus)
    assert sources["catalogue"] > 6_000 and sources["leftovers tables"] and sources["shared examples"]
    for name in ("credentials_json", "GOOGLE_APPLICATION_CREDENTIALS_JSON", "secrets-dict", "passwords.map",
                 "credentialsJson", "max_client_tokens", "used_pass_token", "maxTokens", "two_pass", "s3_credentials",
                 "db passwords", "x/secret", "max_tokens_maxtoken", "prompt_tokens_usedtoken",
                 "maxTokensMaxtoken", "aws_keys", "openaiKeys", "githubkeys", "AWS_KEYS", "batch_key", "key_col",
                 "aws_sort_key", "api_key_col", "sort_key_password"):
        assert name in corpus, name
    # The token counts written as one word are generated, in both the singular and the plural spelling.
    for word in _RUN_TOGETHER_TOKEN_COUNTS | _RUN_TOGETHER_TOKENS_COUNTS:
        assert word in corpus, word


@pytest.mark.slow
def test_every_name_the_tip_rule_masks_the_current_rule_masks() -> None:
    """The property: no name the branch tip masked is shown now, except under a written exemption."""
    lost, _gained = _differences()
    unexplained = [name for name in lost if _exemption(name) is None]
    by_exemption = Counter(_exemption(name) for name in lost)
    print(f"\ncorpus {len(_corpus())} names; tip masks and current shows {len(lost)}: {dict(by_exemption)}")
    assert not unexplained, f"{len(unexplained)} names the tip rule masks are shown now: {unexplained[:60]}"


def _why_masked_now(name: str) -> str:
    words = _name_words(name)
    compact = "".join(words)
    if _tip_rule("_".join(words)):
        return "the tip splitter kept a separator inside a word"
    if any(word in SECRET_KEY_PLURAL_WORDS for word in words):
        return "a plural secret word"
    if words[-1] == "pass":
        return "a password pass"
    if any(
        "".join(words[: index + 1]).endswith(_OWNER_KEY_ENDINGS)
        and not "".join(words[: index + 1]).endswith(_CONTRACT_ENDINGS)
        for index in range(len(words))
    ):
        return "a provider's or credential's key or keys"
    if compact.endswith(("keys", "tokens")):
        return "keys or tokens after an owner word"
    if any(word in ORDINARY_PLURALS for word in words[1:-1]):
        return "keys or tokens after an owner word, inside"
    if compact.endswith(_CONTRACT_ENDINGS):
        return "a run-together ending"
    if any(word in SECRET_KEY_WORDS for word in words):
        return "a secret word"
    return "other"


def test_the_names_masked_now_and_shown_by_the_tip_are_counted_by_kind() -> None:
    """The reverse direction is a report, not a failure: an ordinary name masked is better than a credential shown.

    Run with ``-s`` to read the counts. Only the catalogue is bounded, here and in the next test.
    """
    _lost, gained = _differences()
    corpus = _corpus()
    by_kind = Counter((corpus[name], _why_masked_now(name)) for name in gained)
    print(f"\ncurrent masks and tip shows: {len(gained)} names")
    for (source, kind), count in sorted(by_kind.items()):
        print(f"  {source:18} {kind:48} {count}")
    assert [name for name in gained if corpus[name] == "catalogue"] == ["webhook_url"]


# The shipped parameters the tip rule showed and the current rule masks, reviewed one by one: a webhook address is
# itself the credential (contract rule 6, ending "webhookurl").
BECOME_MASKED = ["notification.webhook_url (STRING)", "workflow_trigger.webhook_url (STRING)"]


_SAMPLE_VALUES = {"INT": 3, "FLOAT": 0.5, "BOOLEAN": True}


def test_no_parameter_of_the_catalogue_becomes_masked_but_the_reviewed_ones() -> None:
    """A parameter of any type that the tip rule or the older rule showed stays visible in plans and tool output."""
    newly_masked = sorted(
        f"{node_id}.{name} ({kind})"
        for node_id, name, kind in _catalogue_parameters()
        for value in (_SAMPLE_VALUES.get(kind, "value"),)
        if redact_tree({name: value}) != {name: value} and not (_tip_rule(name) and _base_rule(name))
    )
    assert newly_masked == BECOME_MASKED
    catalogue = json.loads(_NODE_METADATA.read_text(encoding="utf-8"))
    assert "continuation_tokens" in json.dumps(catalogue["nim_evo2_score"]["input"])
    assert "inherit_secrets" in json.dumps(catalogue["sub_workflow"]["input"])
