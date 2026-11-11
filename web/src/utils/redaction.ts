const REDACTED = '***';

// The same rule as the backend's is_secret_key (bionodulo/core/credentials.py):
// whole name parts, not substrings, so "keyword" or "monkey" stay visible.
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
  if (SECRET_KEY_SUFFIXES.some(suffix => compact.endsWith(suffix))) return true;
  return normalized.split('_').some(part => SECRET_KEY_PARTS.has(part));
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
