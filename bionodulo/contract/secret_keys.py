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
   nothing are in ``SECRET_KEY_WORDS``; when a word, or a word without its
   final ``s``, is in ``SECRET_KEY_WORDS``; or when the words run together end
   with an entry of ``SECRET_KEY_ENDINGS``, with or without a final ``s``.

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
    "apikey",
    "credential",
    "password",
    "privatekey",
    "secret",
    "token",
)
"""Endings of names whose words run together (``accesstoken``). Bare "key" and "auth" are left out: "monkey", "oauth"."""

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
        "accessToken", "access_token", "refreshTokens", "refresh_token", "id_token", "IDToken", "OAuthToken",
        "GITHUB_TOKENS", "githubToken", "api_token", "apiKey", "APIKey", "API_KEY", "api_keys", "openaiApiKeys",
        "openaiapikey", "X-Api-Key", "API Key", "x-api-key", "clientSecret", "clientSecrets", "privateKey",
        "ssh_private_key", "ssh_keys", "sort_key", "sort_keys", "password", "passwords", "nested.password",
        "dbpassword", "credentials", "aws_credentials", "awscredential", "secrets", "auth", "Authorization",
        "bearer", "token", "tokens", "accesstoken",
    ),
    "not_secret": (
        "max_tokens", "maxTokens", "bionodulo.llm.maxTokens", "max_token", "maxtokens", "token_count",
        "tokenCount", "num_tokens", "max_output_tokens", "max_tokens_per_batch", "tokens_used", "total_tokens",
        "prompt_tokens", "completion_tokens", "tokens_per_second", "tokensPerSecond", "monkey", "monkeys",
        "keyboard", "keyword", "keywords", "turnkey", "author", "authorName", "oauth", "oauth_flow", "secretary",
        "tokenizer", "bionodulo.execution.maxWorkers", "name", "value", "threads",
    ),
}
"""Names both implementations must classify as listed."""
