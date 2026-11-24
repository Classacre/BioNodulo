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

export const TOKEN_COUNT_WORDS = [
  'budget', 'cached', 'completion', 'context', 'count', 'input', 'limit', 'max', 'min', 'num',
  'number', 'output', 'per', 'prompt', 'rate', 'reasoning', 'remaining', 'total', 'usage', 'used',
] as const;

const SECRET_WORDS: ReadonlySet<string> = new Set(SECRET_KEY_WORDS);
const TOKEN_WORDS: readonly string[] = ['token', 'tokens'];
const COUNT_WORDS: ReadonlySet<string> = new Set(TOKEN_COUNT_WORDS);
const RUN_TOGETHER_TOKEN_COUNTS: ReadonlySet<string> = new Set(
  TOKEN_COUNT_WORDS.flatMap(count => TOKEN_WORDS.flatMap(token => [count + token, token + count])),
);

function isSecretKey(key: unknown): boolean {
  const words = String(key ?? '').trim()
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
  const compact = words.join('');
  if ((words.some(word => TOKEN_WORDS.includes(word)) && words.some(word => COUNT_WORDS.has(word)))
    || RUN_TOGETHER_TOKEN_COUNTS.has(compact)) return false;
  if (SECRET_WORDS.has(words.join('_')) || SECRET_WORDS.has(compact)) return true;
  if (SECRET_KEY_ENDINGS.some(ending => compact.endsWith(ending) || compact.endsWith(`${ending}s`))) return true;
  return words.some(word => SECRET_WORDS.has(word));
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
