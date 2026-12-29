import {
  COUNT_NAME_ENDINGS,
  KEY_DATA_FOLLOWERS,
  KEY_DATA_WORDS,
  KEY_OWNER_WORDS,
  MEMBER_LIST_NAMES,
  ORDINARY_PLURALS,
  PASS_COUNT_WORDS,
  SECRET_KEY_ENDINGS,
  SECRET_KEY_PLURAL_WORDS,
  SECRET_KEY_WORDS,
  SECRET_KIND_FOLLOWERS,
  STORED_SECRET_NAME_PARAMETERS,
  STORED_SECRET_NAME_PATTERN,
  TOKEN_COUNT_WORDS,
  TOKEN_CREDENTIAL_WORDS,
  TOKENS_COUNT_WORDS,
} from '@bionodulo/contract';

export const REDACTED = '***';

// One rule with the backend (bionodulo/core/credentials.py is_secret_key). The
// rule is bionodulo/contract/secret_keys.py; its word lists come from the
// contract (contract/index.ts says what each one is for), and the shared
// examples there are checked against this code in src/test/redaction.test.ts.
// Names are split into words, so "keyword", "monkey" or "sort_keys" stay
// visible while "api_keys", "aws_keys", "credentials" or "refreshTokens" are
// masked; a count such as "maxTokens" or "key_count" is not a secret, nor is
// a key that selects a column ("sort_key", "key_col") or a word that names a
// kind of secret ("auth_mode", "token_type", "secret_name").

// Node parameters, by node type, that hold the name a secret is stored under.
const STORED_SECRET_NAMES: Readonly<Record<string, readonly string[]>> = STORED_SECRET_NAME_PARAMETERS;
const SECRET_KEY_WORD_SET: ReadonlySet<string> = new Set(SECRET_KEY_WORDS);
const SECRET_WORDS: ReadonlySet<string> = new Set([...SECRET_KEY_WORDS, ...SECRET_KEY_PLURAL_WORDS]);
const TOKEN_WORDS: ReadonlySet<string> = new Set(['token', 'tokens']);
const SECRET_ENDINGS: readonly string[] = [...SECRET_KEY_ENDINGS, ...KEY_OWNER_WORDS.map(owner => `${owner}key`)]
  .flatMap(ending => [ending, `${ending}s`]);
const KEY_OWNERS: ReadonlySet<string> = new Set(KEY_OWNER_WORDS);
const KEY_DATA_BEFORE: ReadonlySet<string> = new Set(KEY_DATA_WORDS);
const KEY_DATA_AFTER: ReadonlySet<string> = new Set(KEY_DATA_FOLLOWERS);
const KIND_AFTER: ReadonlySet<string> = new Set(SECRET_KIND_FOLLOWERS);
const MEMBER_LISTS = MEMBER_LIST_NAMES.map(name => name.split('_'));
const STORED_SECRET_NAME = new RegExp(`^(?:${STORED_SECRET_NAME_PATTERN})$`);
// The name of a member in text that is not JSON: "Authorization: Bearer x", "api_key=x&q=1".
const MEMBER_NAME = /(?:^|[\s,;&?{[(])["']?([A-Za-z0-9_.-]+)["']?[ \t]*[:=]/g;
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

// Whether the secret word at index names a kind of secret or a stored one's name (auth_mode, secret_name).
function isSecretKind(words: readonly string[], index: number): boolean {
  const word = words[index] ?? '';
  if (word.endsWith('key') || word.endsWith('keys') || !KIND_AFTER.has(words[index + 1] ?? '')) return false;
  return !words.some((other, position) => position !== index && endsLikeASecret(other));
}

function isTokenCount(words: readonly string[], compact: string): boolean {
  if (words.length === 1) return RUN_TOGETHER_TOKEN_COUNTS.has(compact);
  if (words.some(word => CREDENTIAL_WORDS.has(word) || endsLikeASecret(word))) return false;
  if (NON_TOKEN_ENDINGS.some(ending => compact.endsWith(ending))) return false;
  if (words.some((word, index) => word === 'pass' && endsInPass(words.slice(0, index + 1)))) return false;
  if (words.includes('token')) return words.some(word => SINGULAR_COUNT_WORDS.has(word));
  return words.includes('tokens') && words.some(word => PLURAL_COUNT_WORDS.has(word));
}

function nameWords(key: unknown): string[] {
  return String(key ?? '').trim()
    .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean);
}

export function isSecretKey(key: unknown): boolean {
  const words = nameWords(key);
  if (words.length === 0) return false;
  if (words.length > 1 && COUNT_ENDINGS.has(words[words.length - 1] ?? '')) return false;
  if (words.length === 1 && PLURAL_DATA.has(words[0] ?? '')) return false;
  if (endsInPass(words)) return true;
  const compact = words.join('');
  if (isTokenCount(words, compact)) return false;
  if (SECRET_KEY_WORD_SET.has(words.join('_')) || SECRET_KEY_WORD_SET.has(compact)) return true;
  if (endsLikeSecret(compact)) return true;
  if (words.some((word, index) => SECRET_WORDS.has(word)
    && !(word === 'key' ? isDataKey(words, index) : isSecretKind(words, index)))) return true;
  // An owner word before "keys" or "tokens" inside the name: access_keys_file, refresh_tokens_used.
  return words.some((word, index) => index > 0 && index < words.length - 1 && PLURAL_DATA.has(word)
    && endsLikeSecret(words.slice(0, index + 1).join('')));
}

export function holdsMembers(key: unknown): boolean {
  const words = nameWords(key);
  return MEMBER_LISTS.some(ending => ending.every((word, index) => words[words.length - ending.length + index] === word));
}

// JSON nested deeper than this is read as plain text, as on the backend: the walks over a parsed value are recursive.
const JSON_MAX_DEPTH = 100;

/** The object or array a text is the JSON of, or undefined for any other text and for JSON nested too deep to walk. */
export function parseContainer(text: string): object | undefined {
  if (!/^\s*[[{]/.test(text)) return undefined;
  let parsed: object;
  try {
    parsed = JSON.parse(text) as object;
  } catch {
    return undefined;
  }
  let level: object[] = [parsed];
  for (let depth = 0; depth < JSON_MAX_DEPTH && level.length; depth += 1) {
    level = level.flatMap(container => Object.values(container)
      .filter((item): item is object => Boolean(item) && typeof item === 'object'));
  }
  return level.length ? undefined : parsed;
}

function redactMemberText(text: string): string {
  const parsed = parseContainer(text);
  if (parsed) {
    const masked = redactSecrets(parsed);
    return JSON.stringify(masked) === JSON.stringify(parsed) ? text : JSON.stringify(masked);
  }
  return [...text.matchAll(MEMBER_NAME)].some(match => isSecretKey(match[1])) ? REDACTED : text;
}

function isStoredSecretName(value: unknown): boolean {
  return typeof value === 'string' && (value === '' || STORED_SECRET_NAME.test(value));
}

// The value of a {"name": "OPENAI_API_KEY", "value": "..."} pair (container
// env, a header list) is the secret its name names.
function namesASecret(record: Record<string, unknown>): boolean {
  return Object.entries(record).some(([key, item]) => (key.toLowerCase() === 'name' || key.toLowerCase() === 'key')
    && typeof item === 'string' && isSecretKey(item));
}

// A true or false under a secret name stays, as on the backend: it says
// whether there is a secret (inherit_secrets, a tool's "pass" switch) and is
// none itself. So does an empty value: a reader can tell a secret that is set
// from one that is not. The secret members of headers and query parameters are
// masked one by one, and a node's parameter that names a stored secret shows
// the name.
export function redactSecrets(value: unknown, parentKey: unknown = ''): unknown {
  if (isSecretKey(parentKey) && typeof value !== 'boolean') return value === '' || value == null ? value : REDACTED;
  if (typeof value === 'string') return value && holdsMembers(parentKey) ? redactMemberText(value) : value;
  if (Array.isArray(value)) return value.map(item => redactSecrets(item, parentKey));
  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>;
    const params = record.params;
    // An own entry only: a type such as "constructor" must not read a member of Object.prototype.
    const stored = typeof record.type === 'string' && params && typeof params === 'object' && !Array.isArray(params)
      && Object.prototype.hasOwnProperty.call(STORED_SECRET_NAMES, record.type)
      ? STORED_SECRET_NAMES[record.type] : [];
    const redactParams = (entries: Record<string, unknown>) => Object.fromEntries(Object.entries(entries).map(
      ([name, param]) => [name, stored.includes(name) && isStoredSecretName(param) ? param : redactSecrets(param, name)],
    ));
    const pairValue = namesASecret(record);
    return Object.fromEntries(Object.entries(record).map(([key, item]) => [key,
      pairValue && key.toLowerCase() === 'value' ? REDACTED
        : key === 'params' && stored.length ? redactParams(item as Record<string, unknown>) : redactSecrets(item, key),
    ]));
  }
  return value;
}
