# Copied from bionodulo/contract/secret_keys.py by mcp/scripts/vendor_masking.py. Do not edit: change the source and copy again.
"""Which names hold a secret, and what a credential inside a text looks like, for masking on both sides.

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
8. A secret word that is no key (not ``key``, ``apikey``, ``passkey``) names
   the kind of a secret or the name a secret is stored under, not the
   secret, when the word after it is in
   ``SECRET_KIND_FOLLOWERS`` (``auth_mode``, ``token_type``, ``secret_name``),
   unless another word of the name ends like a secret in rule 6. The name is
   then judged by its other words (``auth_token_type`` stays a secret).

Three more rules read values, not names alone:

9. A name whose words end with the words of an entry of
   ``MEMBER_LIST_NAMES`` (``headers``, ``query_params``) holds name-value
   members (HTTP headers, URL query parameters) and is no secret itself, but
   a member whose name is one is masked: in a mapping and in JSON text member
   by member (``{"X-API-Key": "***", "Accept": "text/csv"}``); in other text
   that names a secret member (``Authorization: Bearer ...``,
   ``api_key=...``) the whole value, since its members cannot be told apart
   safely.
10. Where a whole workflow node is masked, a parameter that
   ``STORED_SECRET_NAME_PARAMETERS`` lists for the node's type holds the name
   a secret is stored under (the Notification node's ``secret_key``) and is
   shown when its value is such a name (``STORED_SECRET_NAME_PATTERN``); any
   other value there (a pasted address or token) is masked.
11. A text value that a model or an MCP host reads is also masked by its
   content (the text rule: ``redact_value_text`` in the backend and in the
   ``mcp/`` package, ``redactSecretText`` in the editor and on the website):
   a token by its shape (``SECRET_SHAPE_PATTERN``), an authorization header,
   the value after a name that ends in ``SECRET_TEXT_KEYWORD``, a password on
   a command's own flag, a URL's user info, and the query of a URL that a
   secret-named or signature parameter (``URL_SIGNATURE_PARTS``) signs; JSON
   text member by member, with the name rule as well. An authorization header
   counts with any scheme or none, the values of cookies count, a password
   flag counts for the program that takes it (``mysql -px``, ``docker login
   -p x``), a value may stand in escaped quotes (a request body inside a
   quoted command), and the user info of a URL may hold an ``@``. A YAML
   block and a value on the line below its name count, in the name's own
   column as well as more deeply indented; the next setting there is no such
   value, written with a blank behind its colon (``host: x``) or as a variable
   in capitals (``HOST=x``), and one word with a colon in it (``hunter2:extra``)
   counts, since nothing tells it from a setting without its blank. A log read
   line by line (``redact_log_lines``, ``redactLogLines``) is masked as the one
   text its lines make, and a JSON object or list inside one of its lines is
   read member by member on its own, up to where it is cut off. So is an object
   that a program prints as a Python dictionary, in escaped quotes, over several
   lines or with a raw tab in a string, or as Node (``{ name: 'x' }``), Java
   (``{name=x}``), a Python class or a list of pairs does. Inside any other
   text only the ``value`` beside a secret's ``name`` is read out of such an
   object:
   ``{"key": "gene_id"}`` in a script is data. ``pass`` and ``pwd``
   count beside a user name, as a quoted member (``{'pass': 'x'}``) or in a
   form body (``user=a&pass=x``). In these forms a variable in the credential's
   place stays (``-p"$DB_PASS"``). A JSON text that names a member
   twice is masked as a whole when it holds a credential, since a parser keeps
   only the last of the two. JSON texts inside each other are read 100 brackets
   deep in all; a deeper one inside another is masked as a whole. Only the copy
   that is read is masked, and a masked text written back unchanged keeps the
   stored value.

A true or false under a secret name is shown by both sides: it says whether
there is a secret (``inherit_secrets``, a tool's ``pass`` switch) and is none
itself. A value written back over a masked read is read the other way round:
``***`` under a secret name (or as a secret member of rule 9) means
"unchanged", and the value it stands for is kept.

``SECRET_KEY_EXAMPLES`` is the shared test list of the name rule: both sides
must classify it the same way. ``INLINE_SECRET_EXAMPLES`` is that of the text
rule: every copy of the rule must hide and keep what it says.
"""

from __future__ import annotations

SECRET_KEY_WORDS: tuple[str, ...] = (
    "apikey",
    "api_key",
    "authorization",
    "auth",
    "bearer",
    "client_secret",
    "cookie",
    "credential",
    "dsn",
    "key",
    "passkey",
    "passphrase",
    "passwd",
    "password",
    "pwd",
    "secret",
    "token",
)
"""Whole words (or whole names) that mark a secret. ``cookie`` (a session cookie), ``dsn`` (a data source name with
its login), ``passkey`` and ``pwd`` (a password: ``db_pwd``, ``irods_pwd``) are words of their own: ``pwdnamatrix``
and ``cookiecutter`` stay shown."""

SECRET_KEY_PLURAL_WORDS: tuple[str, ...] = (
    "apikeys",
    "authorizations",
    "auths",
    "bearers",
    "cookies",
    "credentials",
    "dsns",
    "passkeys",
    "passphrases",
    "passwds",
    "passwords",
    "pwds",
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
    "connectionstring",
    "connstr",
    "cookie",
    "credential",
    "databaseurl",
    "dburl",
    "encryptionkey",
    "idkey",
    "masterkey",
    "passkey",
    "passphrase",
    "password",
    "privatekey",
    "refreshkey",
    "refreshtoken",
    "sasurl",
    "secret",
    "secretkey",
    "sessionkey",
    "signedurl",
    "signingkey",
    "sshkey",
    "token",
    "webhook",
    "webhookurl",
)
"""Endings of names whose words run together (``accesstoken``), also in the plural (``encryption_keys``). Bare "key"
and "auth" are left out: "monkey", "oauth", "sort_keys". ``accesstoken``, ``authtoken`` and ``refreshtoken`` add
nothing to ``token`` in rule 6; in rule 5 they keep a name that ends in one from reading as a count
(``limit_primaryaccess_tokens``). Addresses that carry their own login are secrets by their ending: a webhook
address is itself the credential (``webhook_url``, ``slack_webhook``), a database URL or connection string holds the
password (``database_url``, ``db_url``, ``connection_string``, ``conn_str``), a shared-access or signed URL holds the
signature (``sas_url``, ``presigned_url``); ``webhook_timeout`` and ``url`` stay shown."""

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
    "cluster",
    "condition",
    "groupby",
    "header",
    "index",
    "join",
    "label",
    "labels",
    "layer",
    "obs",
    "sample",
    "sort",
    "spatial",
    "target",
    "type",
)
"""Words that make the ``key`` after them a column, a field or a name (``sort_key``, ``batch_key``,
``cell_type_key``): the words of the shipped parameters that hold one, and the column selectors of the single-cell
tools (scanpy, scvi-tools, squidpy: ``labels_key``, ``layer_key``, ``cluster_key``, ``obs_key``, ``groupby_key``,
``spatial_key``, ``index_key``). ``database`` and ``new`` are left out although a shipped parameter has them
(``database_key`` names a MetaPhlAn database, ``new_key`` is a yes or no): a database's encryption key and the new key
of a rotation are written the same way. So is ``primary`` (Azure's ``primaryKey`` is an access key)."""

KEY_DATA_FOLLOWERS: tuple[str, ...] = (
    "capt",
    "col",
    "column",
    "columns",
    "field",
    "fields",
    "miss",
    "name",
)
"""Words that make the ``key`` before them a column, a field or a name (``key_col``, ``key_column_a``, ``key_name``,
csvtk's ``key_capt_idx`` and ``key_miss_repl``, ``key_field``, ``key_columns``): the words of the shipped parameters
that hold one and of the table tools' join options."""

SECRET_KIND_FOLLOWERS: tuple[str, ...] = (
    "kind",
    "method",
    "mode",
    "name",
    "scheme",
    "type",
)
"""Words that make the secret word before them name the kind of a secret or the name it is stored under, not the
secret (``auth_mode`` is none, bearer or basic; ``token_type`` is "Bearer"; ``secret_name`` names a stored secret).
``id`` is left out: a Vault ``secret_id`` is a credential."""

MEMBER_LIST_NAMES: tuple[str, ...] = (
    "headers",
    "query_parameters",
    "query_params",
    "query_string",
)
"""Names (by their last words) of values that hold name-value members, as JSON text, a mapping or ``name: value``
text: request headers and URL query parameters, where an API key, a token or a cookie is one member among others
(``{"X-API-Key": ...}``, ``?api_key=...``). The members are judged by the rule (rule 9)."""

STORED_SECRET_NAME_PARAMETERS: dict[str, tuple[str, ...]] = {
    "notification": ("secret_key",),
}
"""Parameters, by node type, that hold the name under which a secret is stored (the app resolves it when the node
runs), not the secret: the Notification node's ``secret_key`` names the stored webhook address (rule 10)."""

STORED_SECRET_NAME_PATTERN: str = r"[A-Za-z][A-Za-z0-9_.-]{0,127}"
"""What a stored secret's name looks like (the whole value): a letter, then letters, digits, ``_``, ``.`` or ``-``,
at most 128 characters. An address, a value with a blank, ``:``, ``/`` or ``@``, is no name and stays masked."""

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
        "refresh_tokens_used", "webhook_url", "webhookUrl", "slack_webhook", "DISCORD_WEBHOOK_URL", "webhooks",
        "pwd", "db_pwd", "irods_pwd", "dsn", "db_dsn", "database_url", "DATABASE_URL", "db_url",
        "connection_string", "postgresConnectionString", "conn_str", "sas_url", "sas_token", "signed_url",
        "presigned_url", "cookie", "session_cookie", "cookies", "passkey", "auth_token_type", "token_type_secret",
        "x_accesstoken_auth_mode", "secret_names", "apikey_name", "passkey_type",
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
        "key_name", "key_capt_idx", "labels_key", "layer_key", "cluster_key", "obs_key", "groupby_key",
        "spatial_key", "index_key", "key_field", "key_columns", "auth_mode", "authMode", "token_type", "secret_name",
        "credential_name", "webhook_timeout", "url", "base_url", "headers", "query_params", "pwdnamatrix",
        "cookiecutter",
    ),
}
"""Names both implementations must classify as listed."""

SECRET_TEXT_KEYWORD: str = (
    r"(?:[A-Za-z0-9]*(?:password|passwd)|passphrase|secret|token|api[ _-]?key|access[_-]?key|secret[_-]?key"
    r"|private[_-]?key|account[_-]?key)"
)
"""How a name ends whose value inside a text is a secret (``DB_PASSWORD=x``, ``"api_key": "x"``, ``--token x``), read
in any case. A regular expression in the syntax Python and JavaScript share, as the next one."""

SECRET_SHAPE_PATTERN: str = (
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|(?![\s\S]))"
    r"|\b(?:Bearer\s+[A-Za-z0-9._~+/=-]{8,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"
    r"|[sr]k[-_][A-Za-z0-9_-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|glpat-[A-Za-z0-9_-]{16,}"
    r"|xox[abeprs]-[A-Za-z0-9-]{10,}"
    r"|A[KS]IA[0-9A-Z]{16}\b"
    r"|AIza[0-9A-Za-z_-]{30,}"
    r"|hf_[A-Za-z0-9]{20,})"
)
"""Secrets that give themselves away by their shape, whatever stands around them: private keys, bearer tokens, JSON
web tokens and the prefixed keys of common providers. Read case by case (no flags)."""

URL_SIGNATURE_PARTS: tuple[str, ...] = ("sig", "signature")
"""Parts of a query parameter's name (split at ``-``, ``_`` and ``.``) that sign a URL, besides the names of secrets
(``X-Amz-Signature``, Azure's ``sig``)."""

OMITTED_URL_MARKS: tuple[str, ...] = ("[URL credentials/query omitted]", "[invalid URL omitted]")
"""What the editor's MCP context writes behind a URL whose user info, query or fragment it left out, and in place of a
URL it cannot read. A host may copy such a value into a workflow it saves: it is no value, and the write is refused."""

INLINE_SECRET_EXAMPLES: tuple[dict[str, object], ...] = (
    {
        "text": "https://user:aaaa1111@api.example.org/v1/x?api_key=bbbb2222&q=1",
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("api.example.org/v1/x",),
    },
    {
        "text": '{"password": "aaaa1111", "user": "ada"}',
        "hidden": ("aaaa1111",),
        "kept": ("ada",),
    },
    {
        "text": "curl -H 'Authorization: Bearer aaaa1111' https://x && export API_KEY=bbbb2222",
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("curl -H", "export API_KEY="),
    },
    {
        "text": "Authorization: Basic dXNlcjpwYXNzd29yZA==",
        "hidden": ("dXNlcjpwYXNzd29yZA",),
        "kept": ("Authorization: Basic",),
    },
    {"text": "authorization=bearer aa11", "hidden": ("aa11",), "kept": ("authorization",)},
    {"text": "X-Custom: Bearer aaaa1111", "hidden": ("aaaa1111",), "kept": ("X-Custom:",)},
    {"text": "--db-password=aaaa1111 --threads 4", "hidden": ("aaaa1111",), "kept": ("--threads 4",)},
    {"text": "tool --accessToken aaaa1111 --sortKey name", "hidden": ("aaaa1111",), "kept": ("--sortKey name",)},
    {"text": "token: aaaa1111", "hidden": ("aaaa1111",), "kept": ("token:",)},
    {"text": "user=alice,password=aaaa1111,host=db", "hidden": ("aaaa1111",), "kept": ("user=alice", "host=db")},
    {"text": "DB_PASSWORD='two words'; ls", "hidden": ("two", "words"), "kept": ("DB_PASSWORD=", "ls")},
    {
        "text": "clone with ghp_abababababababababababababababababab please",
        "hidden": ("ghp_abababababababababababababababababab",),
        "kept": ("clone with", "please"),
    },
    {
        "text": "postgresql://ada:aaaa1111@db.example.org:5432/reads",
        "hidden": ("aaaa1111",),
        "kept": ("db.example.org:5432/reads",),
    },
    {
        "text": "https://store.example.org/a.bam?sv=2024&sig=aaaa1111",
        "hidden": ("aaaa1111",),
        "kept": ("store.example.org/a.bam",),
    },
    {
        "text": 'curl -sS -H "Accept: a; q=1" -u aa:aaaa1111 https://x | wc -l',
        "hidden": ("aaaa1111",),
        "kept": ("-u aa:", "Accept: a; q=1", "wc -l"),
    },
    {"text": "curl https://x | docker run -u 1000:1000 img", "hidden": (), "kept": ("-u 1000:1000",)},
    {"text": "sshpass -p aaaa1111 ssh -p 22 host", "hidden": ("aaaa1111",), "kept": ("ssh -p 22 host",)},
    {
        "text": '["curl", "-u", "aa:aaaa1111", "--token", "bbbb2222", "https://x"]',
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("curl", "aa:", "https://x"),
    },
    {
        "text": "Command '['curl', '-u', 'aa:aaaa1111', 'https://x']' returned 22",
        "hidden": ("aaaa1111",),
        "kept": ("aa:", "returned 22"),
    },
    {
        "text": '{"request": "{\\"api_key\\": \\"aaaa1111\\", \\"page\\": 2}", "env": [{"name": "DB_PASSWORD", "value": "bbbb2222"}]}',
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("page", "DB_PASSWORD"),
    },
    {"text": "max_tokens=512", "hidden": (), "kept": ("max_tokens=512",)},
    {"text": "passage 12", "hidden": (), "kept": ("passage 12",)},
    {
        "text": "md5 d41d8cd98f00b204e9800998ecf8427e",
        "hidden": (),
        "kept": ("md5 d41d8cd98f00b204e9800998ecf8427e",),
    },
    {"text": "sort_key=gene_id", "hidden": (), "kept": ("sort_key=gene_id",)},
    {"text": "invalid bearer credentials", "hidden": (), "kept": ("invalid bearer credentials",)},
    {"text": "unexpected token: EOF", "hidden": (), "kept": ("unexpected token: EOF",)},
    {"text": "(using password: YES)", "hidden": (), "kept": ("(using password: YES)",)},
    {"text": "/etc/passwd: Permission denied", "hidden": (), "kept": ("/etc/passwd: Permission denied",)},
    # Each form with what must stay beside it: a variable in the credential's place, or a text that only looks like it.
    {
        "text": 'curl -d "{\\"password\\": \\"aaaa1111\\", \\"user\\": \\"ada\\"}" https://x',
        "hidden": ("aaaa1111",),
        "kept": ('\\"user\\": \\"ada\\"',),
    },
    {
        "text": 'curl -d "{\\"password\\": \\"$DB_PASS\\", \\"user\\": \\"ada\\"}" https://x',
        "hidden": (),
        "kept": ("$DB_PASS",),
    },
    {
        "text": 'bash -c "curl -H \\"A: b; c\\" -u \\"ada:aaaa1111\\" https://x"',
        "hidden": ("aaaa1111",),
        "kept": ('-u \\"ada:', "https://x"),
    },
    {
        "text": 'bash -c "curl -H \\"A: b; c\\" -u ada:aaaa1111"',
        "hidden": ("aaaa1111",),
        "kept": ("-u ada:",),
    },
    {
        "text": 'curl -H "Authorization: Token aaaa1111" https://x',
        "hidden": ("aaaa1111",),
        "kept": ("Authorization: Token", "https://x"),
    },
    {
        "text": 'curl -H "Authorization: Token $TOKEN" https://x',
        "hidden": (),
        "kept": ("Authorization: Token $TOKEN",),
    },
    {
        "text": 'Authorization: Digest username="ada", response="aaaa1111"',
        "hidden": ("aaaa1111",),
        "kept": ("Authorization: Digest",),
    },
    {
        "text": "HTTP 401 Authorization: access denied for user ada",
        "hidden": (),
        "kept": ("HTTP 401 Authorization: access denied for user ada",),
    },
    {
        "text": 'curl -H "Cookie: sid=aaaa1111; lang=bbbb2222" https://x',
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("Cookie: sid=", "https://x"),
    },
    {
        "text": "Set-Cookie: sid=aaaa1111; Path=/; HttpOnly",
        "hidden": ("aaaa1111",),
        "kept": ("; Path=/; HttpOnly",),
    },
    {
        "text": "Cookie: a small text the browser keeps",
        "hidden": (),
        "kept": ("Cookie: a small text the browser keeps",),
    },
    {
        "text": "mysql -h db -u root -paaaa1111 reads",
        "hidden": ("aaaa1111",),
        "kept": ("mysql -h db -u root -p", "reads"),
    },
    {"text": 'mysql -u root -p"$DB_PASS" reads', "hidden": (), "kept": ('-p"$DB_PASS" reads',)},
    {
        "text": "bash -c 'mysqldump -paaaa1111 reads | gzip > r.gz'",
        "hidden": ("aaaa1111",),
        "kept": ("reads | gzip > r.gz",),
    },
    {
        "text": "docker login -u ada -p aaaa1111 quay.io && docker run -p 8080:80 img",
        "hidden": ("aaaa1111",),
        "kept": ("quay.io && docker run -p 8080:80 img",),
    },
    {
        "text": "find /data/mysql -print; cp -p a b; mkdir -p out; samtools view -p x.bam",
        "hidden": (),
        "kept": ("find /data/mysql -print; cp -p a b; mkdir -p out; samtools view -p x.bam",),
    },
    {
        "text": "nextflow run main.nf -profile docker,test -params-file p.yaml",
        "hidden": (),
        "kept": ("nextflow run main.nf -profile docker,test -params-file p.yaml",),
    },
    {
        "text": "postgresql://ada:aaaa1111@bbbb2222@db.example.org/reads",
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("@db.example.org/reads",),
    },
    {
        "text": "docker://ubuntu@sha256:d41d8cd98f00b204e9800998ecf8427e",
        "hidden": (),
        "kept": ("docker://ubuntu@sha256:d41d8cd98f00b204e9800998ecf8427e",),
    },
    {
        "text": "see https://h.org/path@v1 and write to ada@example.org",
        "hidden": (),
        "kept": ("see https://h.org/path@v1 and write to ada@example.org",),
    },
    {"text": "gene\ttoken\tcount\nTP53\tATG\t12", "hidden": (), "kept": ("gene\ttoken\tcount\nTP53\tATG\t12",)},
    {"text": '{"password": "aaaa1111", "password": ""}', "hidden": ("aaaa1111",), "kept": ()},
    {"text": '{"filter": "a", "filter": "b"}', "hidden": (), "kept": ('{"filter": "a", "filter": "b"}',)},
    {
        "text": "password: |\n  aaaa1111\n  bbbb2222\nuser: ada",
        "hidden": ("aaaa1111", "bbbb2222"),
        "kept": ("password: |", "user: ada"),
    },
    {"text": "api_key:\n  aaaa1111\nuser: ada", "hidden": ("aaaa1111",), "kept": ("api_key:", "user: ada")},
    {"text": "secret:\n  secretName: team", "hidden": (), "kept": ("secret:\n  secretName: team",)},
    {"text": "Unexpected token:\n    process x {", "hidden": (), "kept": ("Unexpected token:\n    process x {",)},
    {"text": "db:\n  user: ada\n  pass: aaaa1111", "hidden": ("aaaa1111",), "kept": ("user: ada", "pass:")},
    {"text": "{'user': 'ada', 'pass': 'aaaa1111'}", "hidden": ("aaaa1111",), "kept": ("'user': 'ada'",)},
    {"text": "reads: 1200\npass: 1188\nfail: 12", "hidden": (), "kept": ("reads: 1200\npass: 1188\nfail: 12",)},
    {"text": "{'pass': 1200, 'fail': 3}", "hidden": (), "kept": ("{'pass': 1200, 'fail': 3}",)},
    {"text": "ada@host:~$ mysql -paaaa1111 reads", "hidden": ("aaaa1111",), "kept": ("ada@host:~$ mysql -p", "reads")},
    {"text": "INFO unzip -p a.zip x", "hidden": (), "kept": ("INFO unzip -p a.zip x",)},
    {
        "text": "C:\\mysql\\bin\\mysql.exe -paaaa1111 reads",
        "hidden": ("aaaa1111",),
        "kept": ("C:\\mysql\\bin\\mysql.exe -p", "reads"),
    },
    {"text": 'Authorization: Token "aaaa1111"', "hidden": ("aaaa1111",), "kept": ("Authorization: Token",)},
    {"text": "Cookie: flag; sid=aaaa1111", "hidden": ("aaaa1111",), "kept": ("Cookie: flag; sid=",)},
)
"""Texts with what every copy of the text rule must hide in them and what it must keep readable. A plain query string
is in no ``kept`` list: the editor's MCP context removes every query. The secrets repeat a few characters, so that no
scanner of this repository takes one for real."""
