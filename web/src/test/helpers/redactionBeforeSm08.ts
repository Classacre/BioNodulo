// Frozen copy of the editor's secret-name rule before SM-08: web/src/utils/redaction.ts at eb3c6f3b, verbatim
// below the marker line (src/test/redactionCorpus.test.ts measures the current rule against it). Never edit it.
// --- verbatim from eb3c6f3b:web/src/utils/redaction.ts ---
const REDACTED = '***';

// The backend's is_secret_key rule (bionodulo/core/credentials.py) plus plurals:
// whole name parts, not substrings, so "keyword" or "monkey" stay visible,
// while "api_keys", "credentials" or "refreshTokens" are still masked.
const SECRET_KEY_PARTS = new Set([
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
]);

// Run-together spellings such as "accesstoken" or "openaiapikey" are matched
// by their ending. Bare "key" and "auth" are left out: "monkey" and "oauth"
// are not secrets.
const SECRET_KEY_SUFFIXES = ['apikey', 'credential', 'password', 'privatekey', 'secret', 'token'];

function isSecretKey(key: unknown): boolean {
  const text = String(key ?? '').trim()
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2');
  const normalized = text.toLowerCase().replace(/[^a-z0-9]+/g, '_');
  const compact = normalized.replace(/_/g, '');
  if (SECRET_KEY_PARTS.has(normalized) || SECRET_KEY_PARTS.has(compact)) return true;
  if (SECRET_KEY_SUFFIXES.some(suffix => compact.endsWith(suffix) || compact.endsWith(`${suffix}s`))) return true;
  return normalized.split('_').some(part => isSecretPart(part));
}

function isSecretPart(part: string): boolean {
  return SECRET_KEY_PARTS.has(part) || (part.endsWith('s') && SECRET_KEY_PARTS.has(part.slice(0, -1)));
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
