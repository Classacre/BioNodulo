const REDACTED = '***';

// One rule with the backend (bionodulo/core/credentials.py is_secret_key),
// published through the contract: bionodulo/contract/secret_keys.py spells it
// out and contract/index.ts carries these lists, which src/test/redaction.test.ts
// compares with the copy here, together with the contract's shared examples.
// Names are split into words, so "keyword", "monkey" or "sort_keys" stay
// visible while "api_keys", "credentials" or "refreshTokens" are masked; a
// token count such as "maxTokens" is not a secret.
export const SECRET_KEY_WORDS = [
  'apikey',
  'api_key',
  'authorization',
  'auth',
  'bearer',
  'client_secret',
  'credential',
  'key',
  'password',
  'secret',
  'token',
] as const;

// Run-together spellings such as "accesstoken" or "openaiapikey" are matched
// by their ending, also in the plural. Bare "key" and "auth" are left out:
// "monkey", "oauth" and "sort_keys" are not secrets.
export const SECRET_KEY_ENDINGS = [
  'accesskey', 'apikey', 'credential', 'password', 'privatekey', 'secret', 'sshkey', 'token',
] as const;

// A token count is not a secret: "token" or "tokens" with a word of the first
// list (max_token, tokens_used), or "tokens" with a word of the second
// (prompt_tokens, tokens_per_second), unless a credential word is there too
// (refresh_token_used, input_access_token).
export const TOKEN_COUNT_WORDS = [
  'budget', 'count', 'limit', 'max', 'min', 'num', 'number', 'rate', 'remaining', 'total', 'usage', 'used',
] as const;

export const TOKENS_COUNT_WORDS = [
  'cached', 'completion', 'context', 'continuation', 'input', 'output', 'per', 'prompt', 'reasoning',
] as const;

export const TOKEN_CREDENTIAL_WORDS = ['access', 'api', 'id', 'oauth', 'refresh', 'session'] as const;

// A name that is a secret only through a plural ending and starts with one of
// these is a switch about secrets (inherit_secrets), not a secret.
export const SECRET_SWITCH_WORDS = ['allow', 'enable', 'has', 'include', 'inherit', 'is', 'use'] as const;

const SECRET_WORDS: ReadonlySet<string> = new Set(SECRET_KEY_WORDS);
const SINGULAR_COUNT_WORDS: ReadonlySet<string> = new Set(TOKEN_COUNT_WORDS);
const PLURAL_COUNT_WORDS: ReadonlySet<string> = new Set([...TOKEN_COUNT_WORDS, ...TOKENS_COUNT_WORDS]);
const CREDENTIAL_WORDS: ReadonlySet<string> = new Set([
  ...SECRET_KEY_WORDS.filter(word => word !== 'token'),
  ...TOKEN_CREDENTIAL_WORDS,
]);
const SWITCH_WORDS: ReadonlySet<string> = new Set(SECRET_SWITCH_WORDS);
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

function isSecretKey(key: unknown): boolean {
  const words = String(key ?? '').trim()
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  const compact = words.join('');
  if (isTokenCount(words, compact)) return false;
  if (SECRET_WORDS.has(words.join('_')) || SECRET_WORDS.has(compact)) return true;
  if (SECRET_KEY_ENDINGS.some(ending => compact.endsWith(ending)) || words.some(word => SECRET_WORDS.has(word))) {
    return true;
  }
  return SECRET_KEY_ENDINGS.some(ending => compact.endsWith(`${ending}s`))
    && !(words.length > 1 && SWITCH_WORDS.has(words[0] ?? ''));
}

export function redactSecrets(value: unknown, parentKey: unknown = ''): unknown {
  if (isSecretKey(parentKey)) return REDACTED;
  if (Array.isArray(value)) return value.map(item => redactSecrets(item, parentKey));
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>).map(([key, item]) => [key, redactSecrets(item, key)]),
    );
  }
  return value;
}
