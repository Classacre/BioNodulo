const REDACTED = '***';

// One rule with the backend (bionodulo/core/credentials.py is_secret_key),
// published through the contract: bionodulo/contract/secret_keys.py spells it
// out and contract/index.ts carries these lists, which src/test/redaction.test.ts
// compares with the copy here, together with the contract's shared examples.
// Names are split into words, so "keyword", "monkey" or "sort_keys" stay
// visible while "api_keys", "aws_keys", "credentials" or "refreshTokens" are
// masked; a count such as "maxTokens" or "key_count" is not a secret, nor is
// a key that selects a column ("sort_key", "key_col").
export const SECRET_KEY_WORDS = [
  'apikey',
  'api_key',
  'authorization',
  'auth',
  'bearer',
  'client_secret',
  'credential',
  'key',
  'passphrase',
  'passwd',
  'password',
  'secret',
  'token',
] as const;

// The plural of every one-word secret word but "key" and "token": a secret
// wherever it stands in the name (credentials_json, secrets_dict, a Docker
// config's "auths"). "keys" and "tokens" are everyday words.
export const SECRET_KEY_PLURAL_WORDS = [
  'apikeys', 'authorizations', 'auths', 'bearers', 'credentials', 'passphrases', 'passwds', 'passwords', 'secrets',
] as const;

// Run-together spellings such as "accesstoken" or "openaiapikey" are matched
// by their ending, also in the plural. Bare "key" and "auth" are left out:
// "monkey", "oauth" and "sort_keys" are not secrets.
export const SECRET_KEY_ENDINGS = [
  'accesskey', 'accesstoken', 'accountkey', 'apikey', 'authkey', 'authtoken', 'bearerkey', 'clientkey', 'credential',
  'encryptionkey', 'idkey', 'masterkey', 'passphrase', 'password', 'privatekey', 'refreshkey', 'refreshtoken',
  'secret', 'secretkey', 'sessionkey', 'signingkey', 'sshkey', 'token',
] as const;

// A name of two or more words that ends in one of these is a number
// (key_count, token_counts); a name that is only one of the second list is
// everyday data (the column names of a table, the words of a text).
export const COUNT_NAME_ENDINGS = ['count', 'counts'] as const;

// Providers and kinds of credential whose "key" or "keys" is a secret
// (aws_keys, openai_keys, githubkeys); one of them anywhere in the name keeps
// a key a secret next to a data word (aws_sort_key).
export const KEY_OWNER_WORDS = [
  'access', 'account', 'anthropic', 'api', 'auth', 'aws', 'azure', 'bearer', 'client', 'deploy', 'encryption', 'gcp',
  'github', 'gitlab', 'google', 'gpg', 'hf', 'hmac', 'huggingface', 'jwt', 'license', 'llm', 'master', 'ncbi', 'nim',
  'nvidia', 'oauth', 'openai', 'openrouter', 'pgp', 'private', 'refresh', 'secret', 'service', 'session', 'signing',
  'slack', 'ssh', 'ssl', 'stripe', 'tls',
] as const;

// A "key" after a word of the first list or before a word of the second
// names a column, a field or a name (sort_key, cell_type_key, key_col,
// key_column_a), not a secret.
export const KEY_DATA_WORDS = [
  'accumulator', 'annotate', 'batch', 'cache', 'header', 'join', 'sort', 'target', 'type',
] as const;

export const KEY_DATA_FOLLOWERS = ['capt', 'col', 'column', 'miss', 'name'] as const;

export const ORDINARY_PLURALS = ['keys', 'tokens'] as const;

// A token count is not a secret: "token" or "tokens" with a word of the first
// list (max_token, tokens_used), or "tokens" with a word of the second
// (prompt_tokens, tokens_per_second), unless a credential word is there too
// (refresh_token_used, input_access_token, keys_token_max, max_client_tokens),
// a word that ends like a secret (max_tokens_privatekey) or a password "pass"
// (used_pass_token).
export const TOKEN_COUNT_WORDS = [
  'budget', 'count', 'limit', 'max', 'min', 'num', 'number', 'rate', 'remaining', 'total', 'usage', 'used',
] as const;

export const TOKENS_COUNT_WORDS = [
  'cached', 'completion', 'context', 'continuation', 'input', 'output', 'per', 'prompt', 'reasoning',
] as const;

export const TOKEN_CREDENTIAL_WORDS = [
  'access', 'account', 'api', 'client', 'encryption', 'id', 'master', 'oauth', 'private', 'refresh', 'session',
  'signing',
] as const;

// A last word "pass" is a password (db_pass, smtpPass) unless one of these
// counts, orders or names the passes in front of it (two_pass, qc_pass).
export const PASS_COUNT_WORDS = [
  'all', 'any', 'band', 'by', 'count', 'double', 'dual', 'each', 'filter', 'first', 'hard', 'high', 'last', 'low',
  'max', 'min', 'multi', 'n', 'next', 'notch', 'num', 'number', 'one', 'per', 'prev', 'qc', 'second', 'single',
  'soft', 'tag', 'third', 'three', 'total', 'two',
] as const;

const SECRET_KEY_WORD_SET: ReadonlySet<string> = new Set(SECRET_KEY_WORDS);
const SECRET_WORDS: ReadonlySet<string> = new Set([...SECRET_KEY_WORDS, ...SECRET_KEY_PLURAL_WORDS]);
const TOKEN_WORDS: ReadonlySet<string> = new Set(['token', 'tokens']);
const SECRET_ENDINGS: readonly string[] = [...SECRET_KEY_ENDINGS, ...KEY_OWNER_WORDS.map(owner => `${owner}key`)]
  .flatMap(ending => [ending, `${ending}s`]);
const KEY_OWNERS: ReadonlySet<string> = new Set(KEY_OWNER_WORDS);
const KEY_DATA_BEFORE: ReadonlySet<string> = new Set(KEY_DATA_WORDS);
const KEY_DATA_AFTER: ReadonlySet<string> = new Set(KEY_DATA_FOLLOWERS);
const NON_TOKEN_ENDINGS = SECRET_ENDINGS.filter(ending => !TOKEN_WORDS.has(ending));
const COUNT_ENDINGS: ReadonlySet<string> = new Set(COUNT_NAME_ENDINGS);
const PLURAL_DATA: ReadonlySet<string> = new Set(ORDINARY_PLURALS);
const PASS_COUNTS: ReadonlySet<string> = new Set(PASS_COUNT_WORDS);
const SINGULAR_COUNT_WORDS: ReadonlySet<string> = new Set(TOKEN_COUNT_WORDS);
const PLURAL_COUNT_WORDS: ReadonlySet<string> = new Set([...TOKEN_COUNT_WORDS, ...TOKENS_COUNT_WORDS]);
const CREDENTIAL_KEY_WORDS = SECRET_KEY_WORDS.filter(word => word !== 'token');
const CREDENTIAL_WORDS: ReadonlySet<string> = new Set([
  ...CREDENTIAL_KEY_WORDS,
  ...CREDENTIAL_KEY_WORDS.map(word => `${word}s`),
  ...TOKEN_CREDENTIAL_WORDS,
]);
const RUN_TOGETHER_TOKEN_COUNTS: ReadonlySet<string> = new Set([
  ...[...SINGULAR_COUNT_WORDS].flatMap(count => [`${count}token`, `token${count}`]),
  ...[...PLURAL_COUNT_WORDS].flatMap(count => [`${count}tokens`, `tokens${count}`]),
]);

function endsInPass(words: readonly string[]): boolean {
  if (words[words.length - 1] !== 'pass') return false;
  return words.length === 1 || !PASS_COUNTS.has(words[words.length - 2] ?? '');
}

function endsLikeSecret(text: string): boolean {
  return SECRET_ENDINGS.some(ending => text.endsWith(ending));
}

function endsLikeASecret(word: string): boolean {
  return !TOKEN_WORDS.has(word) && !RUN_TOGETHER_TOKEN_COUNTS.has(word) && endsLikeSecret(word);
}

// Whether the word "key" at index names a column, a field or a name (sort_key, key_col).
function isDataKey(words: readonly string[], index: number): boolean {
  if (!KEY_DATA_BEFORE.has(words[index - 1] ?? '') && !KEY_DATA_AFTER.has(words[index + 1] ?? '')) return false;
  return !words.some(word => KEY_OWNERS.has(word) || endsLikeSecret(word));
}

function isTokenCount(words: readonly string[], compact: string): boolean {
  if (words.length === 1) return RUN_TOGETHER_TOKEN_COUNTS.has(compact);
  if (words.some(word => CREDENTIAL_WORDS.has(word) || endsLikeASecret(word))) return false;
  if (NON_TOKEN_ENDINGS.some(ending => compact.endsWith(ending))) return false;
  if (words.some((word, index) => word === 'pass' && endsInPass(words.slice(0, index + 1)))) return false;
  if (words.includes('token')) return words.some(word => SINGULAR_COUNT_WORDS.has(word));
  return words.includes('tokens') && words.some(word => PLURAL_COUNT_WORDS.has(word));
}

function isSecretKey(key: unknown): boolean {
  const words = String(key ?? '').trim()
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  if (words.length === 0) return false;
  if (words.length > 1 && COUNT_ENDINGS.has(words[words.length - 1] ?? '')) return false;
  if (words.length === 1 && PLURAL_DATA.has(words[0] ?? '')) return false;
  if (endsInPass(words)) return true;
  const compact = words.join('');
  if (isTokenCount(words, compact)) return false;
  if (SECRET_KEY_WORD_SET.has(words.join('_')) || SECRET_KEY_WORD_SET.has(compact)) return true;
  if (endsLikeSecret(compact)) return true;
  if (words.some((word, index) => SECRET_WORDS.has(word) && !(word === 'key' && isDataKey(words, index)))) return true;
  // An owner word before "keys" or "tokens" inside the name: access_keys_file, refresh_tokens_used.
  return words.some((word, index) => index > 0 && index < words.length - 1 && PLURAL_DATA.has(word)
    && endsLikeSecret(words.slice(0, index + 1).join('')));
}

// A true or false under a secret name stays, as on the backend: it says
// whether there is a secret (inherit_secrets, a tool's "pass" switch) and is
// none itself.
export function redactSecrets(value: unknown, parentKey: unknown = ''): unknown {
  if (isSecretKey(parentKey) && typeof value !== 'boolean') return REDACTED;
  if (Array.isArray(value)) return value.map(item => redactSecrets(item, parentKey));
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, redactSecrets(item, key)]),
    );
  }
  return value;
}
