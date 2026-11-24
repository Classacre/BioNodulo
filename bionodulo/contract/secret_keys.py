"""Which names of settings, parameters and fields hold a secret, for masking on both sides.

The backend (``bionodulo.core.credentials.is_secret_key``) and the editor
(``web/src/utils/redaction.ts``) apply one rule to these lists:

1. Split the name into lower-case words: at an acronym or camelCase boundary
   and at every character that is not a letter or a digit
   (``bionodulo.llm.maxTokens`` -> ``bionodulo llm max tokens``).
2. A token count is never a secret: a name with the word ``token`` or
   ``tokens`` and a word of ``TOKEN_COUNT_WORDS`` (``max_tokens``,
   ``token_count``), or run together from one of each (``maxtokens``).
3. Otherwise the name is a secret when the words joined with ``_`` or with
   nothing, or one of the words, are in ``SECRET_KEY_WORDS``; or when the
   words run together end with an entry of ``SECRET_KEY_ENDINGS``, with or
   without a final ``s`` (``refreshTokens``, ``aws_credentials``). Plurals of
   the bare words do not count: ``sort_keys`` and ``response_keys`` name keys,
   not secrets.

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
    "password",
    "secret",
    "token",
)
"""Whole words (or whole names) that mark a secret."""

SECRET_KEY_ENDINGS: tuple[str, ...] = (
    "accesskey",
    "apikey",
    "credential",
    "password",
    "privatekey",
    "secret",
    "sshkey",
    "token",
)
"""Endings of names whose words run together (``accesstoken``), also in the plural. Bare "key" and "auth" are left
out: "monkey", "oauth", "sort_keys"."""

TOKEN_COUNT_WORDS: tuple[str, ...] = (
    "budget",
    "cached",
    "completion",
    "context",
    "count",
    "input",
    "limit",
    "max",
    "min",
    "num",
    "number",
    "output",
    "per",
    "prompt",
    "rate",
    "reasoning",
    "remaining",
    "total",
    "usage",
    "used",
)
"""Words that make ``token`` a count of tokens rather than a credential."""

SECRET_KEY_EXAMPLES: dict[str, tuple[str, ...]] = {
    "secret": (
        "accessToken", "access_token", "access_tokens", "refreshTokens", "refresh_token", "id_token", "IDToken",
        "OAuthToken", "GITHUB_TOKENS", "githubToken", "api_token", "apiKey", "APIKey", "API_KEY", "api_keys",
        "apiKeys", "openaiApiKeys", "openaiapikey", "X-Api-Key", "API Key", "x-api-key", "clientSecret",
        "clientSecrets", "api_secrets", "privateKey", "ssh_private_key", "ssh_key", "ssh_keys", "aws_access_keys",
        "sort_key", "password", "passwords", "nested.password", "dbpassword", "credentials", "aws_credentials",
        "awscredential", "secrets", "auth", "Authorization", "bearer", "token", "tokens", "accesstoken",
    ),
    "not_secret": (
        "max_tokens", "maxTokens", "bionodulo.llm.maxTokens", "max_token", "maxtokens", "token_count",
        "tokenCount", "num_tokens", "max_output_tokens", "max_tokens_per_batch", "tokens_used", "total_tokens",
        "prompt_tokens", "completion_tokens", "tokens_per_second", "tokensPerSecond", "sort_keys", "response_keys",
        "join_keys", "keys", "monkey", "monkeys", "keyboard", "keyword", "keywords", "turnkey", "author",
        "authorName", "oauth", "oauth_flow", "secretary", "tokenizer", "bionodulo.execution.maxWorkers", "name",
        "value", "threads",
    ),
}
"""Names both implementations must classify as listed."""
