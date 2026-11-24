const REDACTED = '***';

// One rule with the backend (bionodulo/core/credentials.py is_secret_key),
// published through the contract: bionodulo/contract/secret_keys.py spells it
// out and contract/index.ts carries these lists, which src/test/redaction.test.ts
// compares with the copy here, together with the contract's shared examples.
// Names are split into words, so "keyword", "monkey" or "sort_keys" stay
// visible while "api_keys", "credentials" or "refreshTokens" are masked; a
// count such as "maxTokens" or "key_count" is not a secret.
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

// Run-together spellings such as "accesstoken" or "openaiapikey" are matched
// by their ending, also in the plural. Bare "key" and "auth" are left out:
// "monkey", "oauth" and "sort_keys" are not secrets.
export const SECRET_KEY_ENDINGS = [
  'accesskey', 'accountkey', 'apikey', 'authkey', 'bearerkey', 'clientkey', 'credential', 'encryptionkey', 'idkey',
  'masterkey', 'passphrase', 'password', 'privatekey', 'refreshkey', 'secret', 'secretkey', 'sessionkey',
  'signingkey', 'sshkey', 'token',
] as const;

// A name of two or more words that ends in one of these is a number
// (key_count, token_counts); a name that is only one of the second list is
// everyday data (the column names of a table, the words of a text).
export const COUNT_NAME_ENDINGS = ['count', 'counts'] as const;

export const ORDINARY_PLURALS = ['keys', 'tokens'] as const;

// A token count is not a secret: "token" or "tokens" with a word of the first
// list (max_token, tokens_used), or "tokens" with a word of the second
// (prompt_tokens, tokens_per_second), unless a credential word is there too
// (refresh_token_used, input_access_token, keys_token_max).
export const TOKEN_COUNT_WORDS = [
  'budget', 'count', 'limit', 'max', 'min', 'num', 'number', 'rate', 'remaining', 'total', 'usage', 'used',
] as const;

export const TOKENS_COUNT_WORDS = [
  'cached', 'completion', 'context', 'continuation', 'input', 'output', 'per', 'prompt', 'reasoning',
] as const;

export const TOKEN_CREDENTIAL_WORDS = ['access', 'api', 'id', 'oauth', 'refresh', 'session'] as const;

// A last word "pass" is a password (db_pass, smtpPass) unless one of these
// counts, orders or names the passes in front of it (two_pass, qc_pass).
export const PASS_COUNT_WORDS = [
  'all', 'any', 'band', 'by', 'count', 'double', 'dual', 'each', 'filter', 'first', 'hard', 'high', 'last', 'low',
  'max', 'min', 'multi', 'n', 'next', 'notch', 'num', 'number', 'one', 'per', 'prev', 'qc', 'second', 'single',
  'soft', 'tag', 'third', 'three', 'total', 'two',
] as const;

const SECRET_WORDS: ReadonlySet<string> = new Set(SECRET_KEY_WORDS);
const SECRET_ENDINGS: readonly string[] = [...SECRET_KEY_ENDINGS, ...SECRET_KEY_ENDINGS.map(ending => `${ending}s`)];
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

function isTokenCount(words: readonly string[], compact: string): boolean {
  if (RUN_TOGETHER_TOKEN_COUNTS.has(compact)) return true;
  if (words.some(word => CREDENTIAL_WORDS.has(word))) return false;
  return (words.includes('token') && words.some(word => SINGULAR_COUNT_WORDS.has(word)))
    || (words.includes('tokens') && words.some(word => PLURAL_COUNT_WORDS.has(word)));
}

function endsInPass(words: readonly string[]): boolean {
  if (words[words.length - 1] !== 'pass') return false;
  return words.length === 1 || !PASS_COUNTS.has(words[words.length - 2] ?? '');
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
  const compact = words.join('');
  if (isTokenCount(words, compact)) return false;
  if (SECRET_WORDS.has(words.join('_')) || SECRET_WORDS.has(compact)) return true;
  if (SECRET_ENDINGS.some(ending => compact.endsWith(ending)) || words.some(word => SECRET_WORDS.has(word))) {
    return true;
  }
  return endsInPass(words);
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
