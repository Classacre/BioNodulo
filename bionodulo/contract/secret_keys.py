"""Which names of settings, parameters and fields hold a secret, for masking on both sides.

The backend (``bionodulo.core.credentials.is_secret_key``) and the editor
(``web/src/utils/redaction.ts``) apply one rule to these lists:

1. Split the name into lower-case words: at an acronym or camelCase boundary
   and at every character that is not a letter or a digit
   (``bionodulo.llm.maxTokens`` -> ``bionodulo llm max tokens``).
2. A name of two or more words whose last word is in ``COUNT_NAME_ENDINGS``
   holds a number, never a secret (``key_count``, ``token_counts``).
3. A name that is only a word of ``ORDINARY_PLURALS`` holds data, not a secret
   (``keys``, ``tokens``).
4. It is a secret when its last word is ``pass`` and that is the only word
   or the word before is not in ``PASS_COUNT_WORDS`` (``pass``, ``db_pass``,
   ``smtpPass``, ``max_tokens_pass``; not ``two_pass``, ``qc_pass``).
5. A token count is never a secret: a name with the word ``token`` or
   ``tokens`` and a word of ``TOKEN_COUNT_WORDS`` (``max_tokens``,
   ``token_used``), or with the word ``tokens``, not ``token``, and a word of
   ``TOKENS_COUNT_WORDS`` (``prompt_tokens``, ``tokens_per_second``; not
   ``prompt_token_tokens``), or a one-word name run together from such a
   pair (``maxtokens``, ``prompttokens``). This does not
   apply when another word of the name is a credential word: a word of
   ``SECRET_KEY_WORDS`` other than ``token``, the plural of one
   (``keys_token_max``), a word of ``TOKEN_CREDENTIAL_WORDS``
   (``refresh_token_used``, ``input_access_token``, ``max_client_tokens``),
   a word that ends in an entry of ``SECRET_KEY_ENDINGS``, also with an ``s``,
   and is not itself a run-together token count (``max_tokens_privatekey``),
   or a word ``pass`` that is a password where it stands by rule 4
   (``used_pass_token``; not ``two_pass_max_tokens``). Nor does it apply when
   the words run together end in an entry of ``SECRET_KEY_ENDINGS`` other
   than ``token``, also with an ``s`` (``max_tokens_db_password``,
   ``limit_primaryaccess_tokens``).
6. Otherwise the name is a secret when the words joined with ``_`` or with
   nothing, or one of the words, are in ``SECRET_KEY_WORDS`` (but see rule 7
   for the word ``key``), when one of the words is in
   ``SECRET_KEY_PLURAL_WORDS`` (``credentials_json``, ``secrets_dict``), or
   when the words run together end with an entry of ``SECRET_KEY_ENDINGS`` or
   with a word of ``KEY_OWNER_WORDS`` followed by ``key``, either also with an
   ``s`` (``accesstoken``, ``refreshTokens``, ``inherit_secrets``,
   ``aws_keys``, ``openaiKeys``), or do so up to a word ``keys`` or
   ``tokens`` (``access_keys_file``, ``refresh_tokens_used``,
   ``github_keys_file``). The words ``keys`` and ``tokens`` are not secret
   words themselves: ``sort_keys``, ``response_keys`` and ``keys_file`` name
   keys, not secrets.
7. The word ``key`` names a column, a field or a name, not a secret, when the
   word before it is in ``KEY_DATA_WORDS`` (``sort_key``, ``batch_key``,
   ``cell_type_key``) or the word after it is in ``KEY_DATA_FOLLOWERS``
   (``key_col``, ``key_column_a``, ``key_name``), unless a word of the name
   is in ``KEY_OWNER_WORDS`` (``aws_sort_key``, ``api_key_column``) or ends
   like a secret in rule 6 (``x_accesskey_sort_key``). The name is then judged
   by its other words. A bare ``key``, and a ``key`` next to a word on
   neither list (``license_key``, ``new_key``), stays a secret.

A true or false under a secret name is shown by both sides: it says whether
there is a secret (``inherit_secrets``, a tool's ``pass`` switch) and is none
itself.

``SECRET_KEY_EXAMPLES`` is the shared test list: both sides must classify it
the same way.
"""

from __future__ import annotations

SECRET_KEY_WORDS: tuple[str, ...] = (
    "apikey",
    "api_key",
    "authorization",
    "auth",
    "bearer",
    "client_secret",
    "credential",
    "key",
    "passphrase",
    "passwd",
    "password",
    "secret",
    "token",
)
"""Whole words (or whole names) that mark a secret."""

SECRET_KEY_PLURAL_WORDS: tuple[str, ...] = (
    "apikeys",
    "authorizations",
    "auths",
    "bearers",
    "credentials",
    "passphrases",
    "passwds",
    "passwords",
    "secrets",
)
"""The plural of every one-word entry of ``SECRET_KEY_WORDS`` but ``key`` and ``token``: a word that marks a secret
wherever it stands in the name (``credentials_json``, ``GOOGLE_APPLICATION_CREDENTIALS_JSON``, ``secrets_dict``,
``auths`` of a Docker config). ``keys`` and ``tokens`` are everyday words (column names, the words of a text) and
mark a secret only as the ending of an owner word (``api_keys``, ``refreshTokens``)."""

SECRET_KEY_ENDINGS: tuple[str, ...] = (
    "accesskey",
    "accesstoken",
    "accountkey",
    "apikey",
    "authkey",
    "authtoken",
    "bearerkey",
    "clientkey",
    "credential",
    "encryptionkey",
    "idkey",
    "masterkey",
    "passphrase",
    "password",
    "privatekey",
    "refreshkey",
    "refreshtoken",
    "secret",
    "secretkey",
    "sessionkey",
    "signingkey",
    "sshkey",
    "token",
)
"""Endings of names whose words run together (``accesstoken``), also in the plural (``encryption_keys``). Bare "key"
and "auth" are left out: "monkey", "oauth", "sort_keys". ``accesstoken``, ``authtoken`` and ``refreshtoken`` add
nothing to ``token`` in rule 6; in rule 5 they keep a name that ends in one from reading as a count
(``limit_primaryaccess_tokens``)."""

KEY_OWNER_WORDS: tuple[str, ...] = (
    "access",
    "account",
    "anthropic",
    "api",
    "auth",
    "aws",
    "azure",
    "bearer",
    "client",
    "deploy",
    "encryption",
    "gcp",
    "github",
    "gitlab",
    "google",
    "gpg",
    "hf",
    "hmac",
    "huggingface",
    "jwt",
    "license",
    "llm",
    "master",
    "ncbi",
    "nim",
    "nvidia",
    "oauth",
    "openai",
    "openrouter",
    "pgp",
    "private",
    "refresh",
    "secret",
    "service",
    "session",
    "signing",
    "slack",
    "ssh",
    "ssl",
    "stripe",
    "tls",
)
"""Providers and kinds of credential whose ``key`` or ``keys`` is a secret (``aws_keys``, ``openai_keys``,
``deploy_key``), also run together (``githubkeys``). A word of this list anywhere in the name keeps a ``key`` a
secret next to a data word (``aws_sort_key``). ``id`` is left out: ``id_keys`` already ends like a secret, and next to
``key`` it names an identifier. So is ``public``: a public key is no secret."""

KEY_DATA_WORDS: tuple[str, ...] = (
    "accumulator",
    "annotate",
    "batch",
    "cache",
    "header",
    "join",
    "sort",
    "target",
    "type",
)
"""Words that make the ``key`` after them a column, a field or a name (``sort_key``, ``batch_key``,
``cell_type_key``): the words of the shipped parameters that hold one. ``database`` and ``new`` are left out although
a shipped parameter has them (``database_key`` names a MetaPhlAn database, ``new_key`` is a yes or no): a database's
encryption key and the new key of a rotation are written the same way."""

KEY_DATA_FOLLOWERS: tuple[str, ...] = (
    "capt",
    "col",
    "column",
    "miss",
    "name",
)
"""Words that make the ``key`` before them a column, a field or a name (``key_col``, ``key_column_a``, ``key_name``,
csvtk's ``key_capt_idx`` and ``key_miss_repl``): the words of the shipped parameters that hold one."""

COUNT_NAME_ENDINGS: tuple[str, ...] = (
    "count",
    "counts",
)
"""Last words that make a name of two or more words a number: how many keys or tokens there are
(``key_count``, ``secret_count``, ``token_counts``), not one of them."""

ORDINARY_PLURALS: tuple[str, ...] = (
    "keys",
    "tokens",
)
"""Names that alone hold everyday data: the column names of a table, the words of a text. With a word in front
that says whose they are, a plural ending still marks a secret (``api_keys``, ``GITHUB_TOKENS``)."""

TOKEN_COUNT_WORDS: tuple[str, ...] = (
    "budget",
    "count",
    "limit",
    "max",
    "min",
    "num",
    "number",
    "rate",
    "remaining",
    "total",
    "usage",
    "used",
)
"""Words that make ``token`` or ``tokens`` a count of tokens rather than a credential (``max_token``,
``tokens_used``)."""

TOKENS_COUNT_WORDS: tuple[str, ...] = (
    "cached",
    "completion",
    "context",
    "continuation",
    "input",
    "output",
    "per",
    "prompt",
    "reasoning",
)
"""Words that make only the plural ``tokens`` a count (``prompt_tokens``, ``tokens_per_second``): with the singular
they name a credential (``github_token_input``, ``per_user_token``, ``cached_token``)."""

TOKEN_CREDENTIAL_WORDS: tuple[str, ...] = (
    "access",
    "account",
    "api",
    "client",
    "encryption",
    "id",
    "master",
    "oauth",
    "private",
    "refresh",
    "session",
    "signing",
)
"""Words that keep a token a credential whatever count word the name also has (``refresh_token_used``,
``max_client_tokens``), together with every word of ``SECRET_KEY_WORDS`` other than ``token`` and its plural and
every word that ends in a secret ending."""

PASS_COUNT_WORDS: tuple[str, ...] = (
    "all",
    "any",
    "band",
    "by",
    "count",
    "double",
    "dual",
    "each",
    "filter",
    "first",
    "hard",
    "high",
    "last",
    "low",
    "max",
    "min",
    "multi",
    "n",
    "next",
    "notch",
    "num",
    "number",
    "one",
    "per",
    "prev",
    "qc",
    "second",
    "single",
    "soft",
    "tag",
    "third",
    "three",
    "total",
    "two",
)
"""Words that count, order or name the passes before a last word ``pass``: ``two_pass`` (a mode that reads a file
twice), ``n_pass``, ``first_pass``, ``tag_pass`` (the name of a tag), ``qc_pass``, ``high_pass``. After any other word
``pass`` is a password (``db_pass``)."""

SECRET_KEY_EXAMPLES: dict[str, tuple[str, ...]] = {
    "secret": (
        "accessToken", "access_token", "access_tokens", "refreshTokens", "refresh_token", "id_token", "IDToken",
        "OAuthToken", "GITHUB_TOKENS", "githubToken", "api_token", "apiKey", "APIKey", "API_KEY", "api_keys",
        "apiKeys", "openaiApiKeys", "openaiapikey", "X-Api-Key", "API Key", "x-api-key", "clientSecret",
        "clientSecrets", "api_secrets", "privateKey", "ssh_private_key", "ssh_key", "ssh_keys", "aws_access_keys",
        "key", "aws_keys", "AWS_KEYS", "openai_keys", "openaiKeys", "github_keys", "githubkeys", "deploy_keys",
        "aws_keys_file", "license_key", "new_key", "aws_sort_key", "api_key_column", "x_accesskey_sort_key",
        "password", "passwords", "nested.password", "dbpassword", "credentials", "aws_credentials",
        "awscredential", "secrets", "auth", "Authorization", "bearer", "token", "accesstoken",
        "input_access_token", "github_token_input", "refresh_token_used", "per_user_token", "output_token",
        "cached_token", "api_token_limit", "inputtoken", "use_api_key", "is_secret", "inherit_secrets",
        "include_credentials", "passphrase", "passwd", "sshPassphrase", "encryption_keys", "pass", "db_pass",
        "smtpPass", "keys_token_max", "count_secrets_token", "credentials_json",
        "GOOGLE_APPLICATION_CREDENTIALS_JSON", "secrets_dict", "passwords_map", "secretsManager", "auths",
        "max_client_tokens", "max_tokens_pass", "prompt_tokens_privatekey", "access_keys_file",
        "refresh_tokens_used",
    ),
    "not_secret": (
        "max_tokens", "maxTokens", "bionodulo.llm.maxTokens", "max_token", "maxtokens", "token_count",
        "tokenCount", "num_tokens", "max_output_tokens", "max_tokens_per_batch", "tokens_used", "total_tokens",
        "prompt_tokens", "completion_tokens", "tokens_per_second", "tokensPerSecond", "sort_keys", "response_keys",
        "join_keys", "keys", "monkey", "monkeys", "keyboard", "keyword", "keywords", "turnkey", "author",
        "authorName", "oauth", "oauth_flow", "secretary", "tokenizer", "bionodulo.execution.maxWorkers", "name",
        "value", "threads", "continuation_tokens", "input_tokens", "outputTokens", "cached_tokens",
        "prompttokens", "tokens", "session_token_count", "key_count", "secret_count", "token_counts", "two_pass",
        "tag_pass", "nPass", "passage", "bypass", "dbpass", "keys_file", "tokens_list", "sort_keys_list",
        "sort_key", "sortKey", "batch_key", "cell_type_key", "join_key", "key_col", "KEY_COLUMN", "key_column_a",
        "key_name", "key_capt_idx",
    ),
}
"""Names both implementations must classify as listed."""
