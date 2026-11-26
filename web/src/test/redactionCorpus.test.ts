import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import * as contract from '../../../contract/index';
import { redactSecrets } from '../utils/redaction';
import { redactSecrets as redactBeforeSm08 } from './helpers/redactionBeforeSm08';

// The editor's rule changed with SM-08 (one rule with the backend, published through the contract). This compares
// it with the frozen rule the editor had before (web/src/utils/redaction.ts at eb3c6f3b) over a corpus generated
// from the rule's own words, as tests/contract/test_secret_keys.py does for the backend: every name the old rule
// masked, the current rule masks, except under one of the written exemptions below.

const APP = resolve(process.cwd(), '..');

const maskedNow = (name: string) => (redactSecrets({ [name]: 'v' }) as Record<string, unknown>)[name] === '***';
const maskedBefore = (name: string) => (redactBeforeSm08({ [name]: 'v' }) as Record<string, unknown>)[name] === '***';

// The same splitter as the contract's rule 1 (and the old rule's, which split the same way).
const words = (name: string) => name.trim()
  .replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
  .replace(/([a-z0-9])([A-Z])/g, '$1_$2')
  .toLowerCase()
  .split(/[^a-z0-9]+/)
  .filter(Boolean);

// The owner words and the three-word vocabulary of tests/contract/test_secret_keys.py.
const OWNER_WORDS = [
  'allow', 'application', 'aws', 'column', 'config', 'data', 'db', 'dict', 'enable', 'file', 'ftp', 'github',
  'google', 'has', 'include', 'inherit', 'is', 'join', 'json', 'k8s', 'list', 'manager', 'map', 'model', 'my',
  'name', 'obs', 'path', 'primary', 's3', 'smtp', 'sort', 'special', 'ssh', 'stop', 'user', 'use', 'v2', 'value',
  'values', 'var', 'x',
];
const TRIPLE_WORDS = [
  'credentials', 'secrets', 'passwords', 'passphrases', 'auths', 'keys', 'tokens', 'key', 'token', 'secret',
  'password', 'auth', 'apikey', 'accesstoken', 'privatekey', 'max', 'count', 'prompt', 'used', 'per', 'pass',
  'two', 'qc', 'client', 'access', 'private', 'refresh', 'api', 'db', 'json', 'sort', 'user',
  'maxtoken', 'usedtoken', 'tokenused', 'maxtokens', 'aws', 'batch', 'col',
];
// A token count written as one word: maxtoken, tokenused; with the plural usedtokens, inputtokens.
const RUN_TOGETHER_WORDS = [
  ...contract.TOKEN_COUNT_WORDS.flatMap(count => [`${count}token`, `token${count}`]),
  ...[...contract.TOKEN_COUNT_WORDS, ...contract.TOKENS_COUNT_WORDS].map(count => `${count}tokens`),
];
const TRIPLE_SAMPLE = 15_000;
const TRIPLE_STEP = 1_000_003;
const OTHER_SEPARATORS = [' ', '/', 'é'];

function spellings(parts: readonly string[], separators: readonly string[] = []): string[] {
  const atoms = parts.flatMap(part => part.split('_'));
  const snake = atoms.join('_');
  return [
    snake,
    atoms[0] + atoms.slice(1).map(atom => atom.charAt(0).toUpperCase() + atom.slice(1)).join(''),
    snake.toUpperCase(),
    atoms.join(''),
    atoms.join('.'),
    atoms.join('-'),
    ...separators.map(separator => atoms.join(separator)),
  ];
}

function corpusWords(): string[] {
  const secret = [...contract.SECRET_KEY_WORDS, ...contract.SECRET_KEY_ENDINGS, ...contract.SECRET_KEY_PLURAL_WORDS];
  return [...new Set([
    ...secret, ...secret.map(word => `${word}s`), ...contract.ORDINARY_PLURALS, ...contract.COUNT_NAME_ENDINGS,
    ...contract.TOKEN_COUNT_WORDS, ...contract.TOKENS_COUNT_WORDS, 'pass', ...contract.PASS_COUNT_WORDS,
    ...contract.TOKEN_CREDENTIAL_WORDS, ...OWNER_WORDS, ...contract.KEY_OWNER_WORDS, ...contract.KEY_DATA_WORDS,
    ...contract.KEY_DATA_FOLLOWERS, ...RUN_TOGETHER_WORDS,
  ])].sort();
}

// [name, type] of every input of the shipped catalogue, and of every output name with type "output".
function catalogueParameters(): Array<readonly [string, string]> {
  type Node = { input?: Record<string, unknown>; output_name?: string[] };
  const catalogue = JSON.parse(
    readFileSync(resolve(APP, 'bionodulo', 'nodes', 'node_metadata.json'), 'utf8'),
  ) as Record<string, Node>;
  return Object.values(catalogue).flatMap(node => [
    ...Object.values(node.input ?? {}).flatMap(section =>
      section && typeof section === 'object' && !Array.isArray(section)
        ? Object.entries(section as Record<string, unknown>).map(([name, spec]) =>
          [name, Array.isArray(spec) && typeof spec[0] === 'string' ? spec[0] : 'choice'] as const)
        : []),
    ...(node.output_name ?? []).map(name => [name, 'output'] as const),
  ]);
}

function leftoversTables(): string[] {
  const text = readFileSync(resolve(APP, 'tests', 'test_secret_leftovers.py'), 'utf8');
  return ['SECRET_NAMES', 'ORDINARY_NAMES'].flatMap(table => {
    const block = new RegExp(`^${table} = \\[([\\s\\S]*?)\\n\\]`, 'm').exec(text)?.[1];
    if (!block) throw new Error(`${table} not found in tests/test_secret_leftovers.py`);
    return [...block.matchAll(/"([^"]*)"/g)].map(match => match[1] ?? '');
  });
}

function buildCorpus(): Map<string, string> {
  const corpus = new Map<string, string>();
  const add = (names: Iterable<string>, source: string) => {
    for (const name of names) if (!corpus.has(name)) corpus.set(name, source);
  };
  add(catalogueParameters().map(([name]) => name), 'catalogue');
  add(leftoversTables(), 'leftovers tables');
  add([...contract.SECRET_KEY_EXAMPLES.secret, ...contract.SECRET_KEY_EXAMPLES.not_secret], 'shared examples');
  const vocabulary = corpusWords();
  for (const word of vocabulary) add(spellings([word]), 'one word');
  for (const first of vocabulary) {
    for (const second of vocabulary) add(spellings([first, second], OTHER_SEPARATORS), 'two words');
  }
  for (const first of TRIPLE_WORDS) {
    for (const second of TRIPLE_WORDS) {
      for (const third of TRIPLE_WORDS) add(spellings([first, second, third]), 'three words');
    }
  }
  const size = vocabulary.length;
  for (let step = 0; step < TRIPLE_SAMPLE; step += 1) {
    const index = (step * TRIPLE_STEP) % size ** 3;
    const triple = [Math.floor(index / size ** 2), Math.floor(index / size) % size, index % size]
      .map(position => vocabulary[position] ?? '');
    add(spellings(triple), 'three words');
  }
  return corpus;
}

// --- the written exemptions: a name the old rule masked and the current rule shows fails unless one covers it ---

const TOKEN_WORDS = new Set(['token', 'tokens']);
const RUN_TOGETHER_TOKEN_COUNTS = new Map<string, string>([
  ...contract.TOKEN_COUNT_WORDS.flatMap(count => [[`${count}token`, count], [`token${count}`, count]] as const),
  ...[...contract.TOKEN_COUNT_WORDS, ...contract.TOKENS_COUNT_WORDS]
    .flatMap(count => [[`${count}tokens`, count], [`tokens${count}`, count]] as const),
]);
// The credential words of contract rule 5, read from the contract's lists.
const CREDENTIAL_KEY_WORDS = contract.SECRET_KEY_WORDS.filter(word => word !== 'token');
const TOKEN_CREDENTIALS: ReadonlySet<string> = new Set([
  ...CREDENTIAL_KEY_WORDS, ...CREDENTIAL_KEY_WORDS.map(word => `${word}s`), ...contract.SECRET_KEY_PLURAL_WORDS,
  ...contract.TOKEN_CREDENTIAL_WORDS,
]);
const SINGULAR_COUNTS: ReadonlySet<string> = new Set(contract.TOKEN_COUNT_WORDS);
const PLURAL_COUNTS: ReadonlySet<string> = new Set([...contract.TOKEN_COUNT_WORDS, ...contract.TOKENS_COUNT_WORDS]);
const ORDINARY: ReadonlySet<string> = new Set(contract.ORDINARY_PLURALS);
// The endings of contract rule 6, with a provider's or credential's key (awskey, openaikeys), and their plurals.
const OWNER_KEY_ENDINGS = contract.KEY_OWNER_WORDS.map(owner => `${owner}key`);
const SECRET_PLURAL_ENDINGS = [...contract.SECRET_KEY_ENDINGS, ...OWNER_KEY_ENDINGS].map(ending => `${ending}s`);
const ALL_ENDINGS = [...contract.SECRET_KEY_ENDINGS, ...OWNER_KEY_ENDINGS, ...SECRET_PLURAL_ENDINGS];
const KEY_OWNERS: ReadonlySet<string> = new Set(contract.KEY_OWNER_WORDS);
const KEY_DATA_BEFORE: ReadonlySet<string> = new Set(contract.KEY_DATA_WORDS);
const KEY_DATA_AFTER: ReadonlySet<string> = new Set(contract.KEY_DATA_FOLLOWERS);
const KIND_AFTER: ReadonlySet<string> = new Set(contract.SECRET_KIND_FOLLOWERS);
// The secret words that are no key (contract rule 8 leaves key, apikey and passkey to rule 7).
const KIND_WORDS: ReadonlySet<string> = new Set([...contract.SECRET_KEY_WORDS, ...contract.SECRET_KEY_PLURAL_WORDS]
  .filter(word => !word.endsWith('key') && !word.endsWith('keys')));

// Exemption 1, token counts: max_tokens, prompt_tokens, max_token, maxTokens. The old rule took the word "tokens"
// for the plural of a secret word, so it masked every count of tokens of the AI settings. Round 1 accepted these as
// counts (contract rule 5), as does CP-49's readable table. Narrow: the name must have a count word for its token
// word (GITHUB_TOKENS has none), no word of the name may be a credential word of
// contract rule 5 (max_client_tokens, refresh_tokens_used), and the old rule must show the name once the token
// word is left out, so a name with a second reason (max_tokens_password) is not exempt.
function exemptTokenCount(name: string): boolean {
  const parts = words(name);
  const counted = parts.some(part => RUN_TOGETHER_TOKEN_COUNTS.has(part))
    || (parts.includes('token') && parts.some(part => SINGULAR_COUNTS.has(part)))
    || (parts.includes('tokens') && parts.some(part => PLURAL_COUNTS.has(part)));
  if (!counted || parts.some(part => TOKEN_CREDENTIALS.has(part))) return false;
  const rest = parts.filter(part => !TOKEN_WORDS.has(part)).map(part => RUN_TOGETHER_TOKEN_COUNTS.get(part) ?? part);
  return !maskedBefore(rest.join('_'));
}

// Exemption 2, counts: a name of two or more words that ends in "count" or "counts" (key_count, secret_count,
// token_counts) holds a number. CP-49's readable table has these names, and the backend rule of the branch tip
// reads them so; the old editor rule masked them for the secret word in front.
function exemptCountName(name: string): boolean {
  const parts = words(name);
  return parts.length > 1 && (contract.COUNT_NAME_ENDINGS as readonly string[]).includes(parts[parts.length - 1] ?? '');
}

// Exemption 3, plain lists of keys or tokens: keys, tokens, sort_keys, join_keys, keys_file, tokens_list. The old
// rule took "keys" and "tokens" for plurals of the secret words "key" and "token". They are everyday words: the
// column names of a table, the words of a text (CP-49's readable table: keys, tokens, obs_keys, var_keys,
// join_keys, sort_keys, primary_keys, column_keys; and the shipped nodes' *_keys parameters). Narrow: the old rule
// must show the name once each "keys" or "tokens" is replaced by a neutral word, and a "keys" or "tokens" whose
// words up to it run together end like a secret in the plural, also as a provider's or credential's keys, is never
// a plain list (api_keys, ssh_keys, GITHUB_TOKENS, stop_tokens, access_keys_file, refresh_tokens_used, aws_keys,
// openai_keys).
function ownedPlural(parts: readonly string[]): boolean {
  return parts.some((part, index) => index > 0 && ORDINARY.has(part)
    && SECRET_PLURAL_ENDINGS.some(ending => parts.slice(0, index + 1).join('').endsWith(ending)));
}

function exemptPlainList(name: string): boolean {
  const parts = words(name);
  if (!parts.some(part => ORDINARY.has(part))) return false;
  return !ownedPlural(parts) && !maskedBefore(parts.map(part => (ORDINARY.has(part) ? 'x' : part)).join('_'));
}

// Exemption 4, a key that names a column, a field or a name: sort_key, batch_key, cell_type_key, key_col. The old
// rule masked every word "key", so the shipped parameters that select a column by key were masked. Contract rule 7
// reads the word next to "key": a data word before it or after it, both lists taken from the shipped parameters.
// Narrow: no word of the name may be a provider or credential word (aws_sort_key, api_key_column) or end like a
// secret, also as a provider's key (x_accesskey_sort_key), and the old rule must show the name once each such "key"
// is replaced by a neutral word, so a name with a second reason (sort_key_password, key_col_tokens) is not exempt.
// A plain list of keys in the same name (batch_key_keys) is exemption 3's kind and is replaced the same way.
function exemptDataKey(name: string): boolean {
  const parts = words(name);
  const data = new Set(parts.flatMap((part, index) => (part === 'key'
    && (KEY_DATA_BEFORE.has(parts[index - 1] ?? '') || KEY_DATA_AFTER.has(parts[index + 1] ?? '')) ? [index] : [])));
  if (data.size === 0) return false;
  if (parts.some(part => KEY_OWNERS.has(part) || ALL_ENDINGS.some(ending => part.endsWith(ending)))) return false;
  const plain = !ownedPlural(parts);
  return !maskedBefore(parts.map((part, index) => (data.has(index) || (plain && ORDINARY.has(part)) ? 'x' : part))
    .join('_'));
}

// Exemption 5, the kind or the name of a secret: auth_mode (none, bearer or basic), token_type ("Bearer"),
// secret_name and credential_name (the name a secret is stored under). The old rule masked every name with a secret
// word, so HTTP Request's auth_mode was masked. Contract rule 8 reads the word after a secret word that is no key: a
// kind word (SECRET_KIND_FOLLOWERS). Narrow: no other word of the name may end like a secret (x_accesstoken_auth_mode),
// and the old rule must show the name once each such secret word is replaced by a neutral word, so a name with a
// second reason (auth_mode_password, auth_token_type, token_type_secret) is not exempt.
function exemptSecretKind(name: string): boolean {
  const parts = words(name);
  const kinds = new Set(parts.flatMap((part, index) => (KIND_WORDS.has(part) && KIND_AFTER.has(parts[index + 1] ?? '')
    ? [index] : [])));
  if (kinds.size === 0) return false;
  if (parts.some((part, index) => !kinds.has(index) && ALL_ENDINGS.some(ending => part.endsWith(ending)))) return false;
  return !maskedBefore(parts.map((part, index) => (kinds.has(index) ? 'x' : part)).join('_'));
}

const EXEMPTIONS: ReadonlyArray<readonly [string, (name: string) => boolean]> = [
  ['token count', exemptTokenCount],
  ['count name', exemptCountName],
  ['plain list of keys or tokens', exemptPlainList],
  ['data key', exemptDataKey],
  ['kind of a secret', exemptSecretKind],
];
const exemption = (name: string) => EXEMPTIONS.find(([, rule]) => rule(name))?.[0];

describe('the editor rule against the rule it had before SM-08, over a generated corpus', () => {
  const corpus = buildCorpus();
  const lost: string[] = [];
  const gained: string[] = [];
  for (const name of corpus.keys()) {
    const before = maskedBefore(name);
    const now = maskedNow(name);
    if (before && !now) lost.push(name);
    else if (now && !before) gained.push(name);
  }

  it('pins the frozen old rule', () => {
    for (const name of ['max_tokens', 'sort_keys', 'keys', 'key_count', 'credentials_json', 'auths', 'apiKey']) {
      expect(maskedBefore(name), name).toBe(true);
    }
    for (const name of ['pass', 'db_pass', 'passphrase', 'monkey', 'keyword', 'two_pass']) {
      expect(maskedBefore(name), name).toBe(false);
    }
  });

  it('generates the corpus from every kind of word', () => {
    expect(corpus.size).toBeGreaterThan(400_000);
    for (const name of [
      'credentials_json', 'GOOGLE_APPLICATION_CREDENTIALS_JSON', 'secrets-dict', 'passwords.map', 'credentialsJson',
      'max_client_tokens', 'used_pass_token', 'maxTokens', 'two_pass', 's3_credentials', 'db passwords', 'x/secret',
      'max_tokens_maxtoken', 'prompt_tokens_usedtoken', 'maxTokensMaxtoken', 'aws_keys', 'openaiKeys', 'githubkeys',
      'AWS_KEYS', 'batch_key', 'key_col', 'aws_sort_key', 'api_key_col', 'sort_key_password',
    ]) {
      expect(corpus.has(name), name).toBe(true);
    }
    // The token counts written as one word are generated, in the singular and the plural spelling.
    for (const word of RUN_TOGETHER_WORDS) expect(corpus.has(word), word).toBe(true);
    expect([...corpus.values()].filter(source => source === 'catalogue').length).toBeGreaterThan(6_000);
  });

  it('keeps the exemptions to their kind', () => {
    for (const name of [
      'max_tokens', 'prompt_tokens', 'maxTokens', 'max_token', 'max_tokens_maxtoken', 'prompt_tokens_usedtoken',
      'TOKENS_INPUT_NUMBERTOKEN', 'maxtoken',
    ]) {
      expect(maskedBefore(name) && !maskedNow(name) && exemptTokenCount(name), name).toBe(true);
    }
    for (const name of ['key_count', 'secret_count', 'token_counts']) {
      expect(maskedBefore(name) && !maskedNow(name) && exemptCountName(name), name).toBe(true);
    }
    for (const name of ['keys', 'tokens', 'sort_keys', 'join_keys', 'tokens_list']) {
      expect(maskedBefore(name) && !maskedNow(name) && exemptPlainList(name), name).toBe(true);
    }
    for (const name of [
      'sort_key', 'batchKey', 'CELL_TYPE_KEY', 'key_col', 'key-column-a', 'key_name', 'key_capt_idx', 'json_sort_key',
      'key_col_list', 'join_key_sort_key', 'batch_key_keys', 'key_name_keys', 'labels_key', 'key_field',
    ]) {
      expect(maskedBefore(name) && !maskedNow(name) && exemptDataKey(name), name).toBe(true);
    }
    for (const name of ['auth_mode', 'authMode', 'token_type', 'secret_name', 'credential_name', 'passwords_kind']) {
      expect(maskedBefore(name) && !maskedNow(name) && exemptSecretKind(name), name).toBe(true);
    }
    // Not exempt: a credential word, an owner word in front, or a second reason of the old rule.
    for (const name of [
      'max_client_tokens', 'refresh_tokens_used', 'max_tokens_password', 'credentials_json', 'api_keys', 'ssh_keys',
      'GITHUB_TOKENS', 'stop_tokens', 'sort_keys_secret', 'auths', 'bearers_list', 'access_keys_file',
      'api_tokens_json', 'max_client_tokens_maxtoken', 'refresh_tokens_usedtoken', 'max_tokens_maxtoken_password',
      'aws_keys', 'openai_keys', 'github_keys_file', 'key', 'license_key', 'new_key', 'database_key', 'key_sort',
      'aws_sort_key', 'api_key_column', 'sort_key_password', 'key_col_tokens', 'x_accesskey_sort_key',
      'sort_key_githubkey', 'key_sort_key', 'openai_sort_key', 'auth_mode_password', 'auth_token_type',
      'token_type_secret', 'x_accesstoken_auth_mode', 'apikey_name', 'passkey_type', 'secret_names',
    ]) {
      expect(exemption(name), name).toBeUndefined();
      expect(maskedNow(name), name).toBe(true);
    }
  });

  it('masks every name the old rule masked, except under a written exemption', () => {
    const unexplained = lost.filter(name => exemption(name) === undefined);
    const byExemption: Record<string, number> = {};
    for (const name of lost) {
      const label = exemption(name) ?? 'none';
      byExemption[label] = (byExemption[label] ?? 0) + 1;
    }
    console.info(`corpus ${corpus.size} names; old rule masks and current shows ${lost.length}: ${JSON.stringify(byExemption)}`);
    expect(unexplained.slice(0, 60), `${unexplained.length} names the old rule masked are shown now`).toEqual([]);
  });

  // The shipped parameters the old rule showed and the current rule masks, reviewed one by one: a webhook address
  // is itself the credential (Notification, Workflow Trigger).
  const BECOME_MASKED = ['webhook_url (STRING)', 'webhook_url (STRING)'];

  it('reports the names masked now that the old rule showed, and masks only the reviewed shipped parameters', () => {
    const bySource: Record<string, number> = {};
    for (const name of gained) bySource[corpus.get(name) ?? '?'] = (bySource[corpus.get(name) ?? '?'] ?? 0) + 1;
    console.info(`current masks and old rule shows ${gained.length}: ${JSON.stringify(bySource)}`);
    // A parameter of any type, with a value of that type: a true or false under a secret name stays shown now.
    const sample = (kind: string): unknown => (kind === 'INT' ? 3 : kind === 'FLOAT' ? 0.5 : kind === 'BOOLEAN' ? true : 'v');
    const shown = (redact: (value: unknown) => unknown, name: string, value: unknown) =>
      (redact({ [name]: value }) as Record<string, unknown>)[name] === value;
    const newlyMasked = catalogueParameters()
      .filter(([name, kind]) => shown(redactBeforeSm08, name, sample(kind)) && !shown(redactSecrets, name, sample(kind)))
      .map(([name, kind]) => `${name} (${kind})`);
    expect(newlyMasked).toEqual(BECOME_MASKED);
  });
});
