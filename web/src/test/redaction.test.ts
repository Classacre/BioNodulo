import { describe, expect, it } from 'vitest';
import * as contract from '../../../contract/index';
import { contextDraft } from '../mcp/context';
import {
  COUNT_NAME_ENDINGS,
  KEY_DATA_FOLLOWERS,
  KEY_DATA_WORDS,
  KEY_OWNER_WORDS,
  MEMBER_LIST_NAMES,
  ORDINARY_PLURALS,
  PASS_COUNT_WORDS,
  redactSecrets,
  SECRET_KEY_ENDINGS,
  SECRET_KEY_PLURAL_WORDS,
  SECRET_KEY_WORDS,
  SECRET_KIND_FOLLOWERS,
  STORED_SECRET_NAME_PARAMETERS,
  STORED_SECRET_NAME_PATTERN,
  TOKEN_COUNT_WORDS,
  TOKEN_CREDENTIAL_WORDS,
  TOKENS_COUNT_WORDS,
} from '../utils/redaction';

describe('frontend redaction helpers', () => {
  it('masks nested secret-like values before browser rendering', () => {
    const redacted = redactSecrets({
      api_key: 'secret-key',
      safe: 'visible',
      nested: {
        Authorization: 'Bearer secret-token',
        items: [
          { password: 'secret-password' },
          'plain',
        ],
      },
    });

    expect(redacted).toEqual({
      api_key: '***',
      safe: 'visible',
      nested: {
        Authorization: '***',
        items: [
          { password: '***' },
          'plain',
        ],
      },
    });
    expect(JSON.stringify(redacted)).not.toContain('secret-key');
    expect(JSON.stringify(redacted)).not.toContain('secret-token');
    expect(JSON.stringify(redacted)).not.toContain('secret-password');
  });

  it('masks secret-like scalar arrays without mutating the original payload', () => {
    const payload = {
      headers: [{ token: 'secret-token' }],
      values: ['visible'],
    };

    const redacted = redactSecrets(payload);

    expect(redacted).toEqual({
      headers: [{ token: '***' }],
      values: ['visible'],
    });
    expect(payload.headers[0]?.token).toBe('secret-token');
  });

  it('masks secret names as whole words and keeps ordinary parameters that merely contain one', () => {
    const redacted = redactSecrets({
      keyword: 'BRCA1',
      keywords: ['tumour'],
      monkey: 'macaque',
      oauth_flow: 'device',
      sort_key: 'pvalue',
      apiKey: 'a',
      openaiApiKey: 'b',
      accessToken: 'c',
      'X-Api-Key': 'd',
      'API Key': 'e',
      ssh_private_key: 'f',
      auth: 'g',
    }) as Record<string, unknown>;

    expect(redacted).toMatchObject({
      keyword: 'BRCA1',
      keywords: ['tumour'],
      monkey: 'macaque',
      oauth_flow: 'device',
      sort_key: 'pvalue',
    });
    for (const name of ['apiKey', 'openaiApiKey', 'accessToken', 'X-Api-Key', 'API Key', 'ssh_private_key', 'auth']) {
      expect(redacted[name], name).toBe('***');
    }
  });

  it('masks plural secret names too, still keeping words that merely end like one', () => {
    const plurals = [
      'credentials', 'aws_credentials', 'api_keys', 'apiKeys', 'access_tokens', 'refreshTokens',
      'GITHUB_TOKENS', 'passwords', 'secrets', 'ssh_keys', 'openaiApiKeys', 'clientSecrets', 'aws_keys', 'openai_keys',
      'github_keys',
    ];
    // "tokens" alone is the words of a text (CP-49's readable table), as "keys" alone is column names.
    const visible = {
      keyword: 'BRCA1', keywords: ['tumour'], monkey: 'macaque', monkeys: 3, oauth_flow: 'device', tokens: ['the', 'cat'],
    };
    const redacted = redactSecrets({
      ...Object.fromEntries(plurals.map(name => [name, `hidden-${name}`])),
      ...visible,
    }) as Record<string, unknown>;

    for (const name of plurals) {
      expect(redacted[name], name).toBe('***');
    }
    expect(redacted).toMatchObject(visible);
    expect(JSON.stringify(redacted)).not.toContain('hidden-');
  });
});

// The rule is one rule with the backend, published through the contract
// (bionodulo/contract/secret_keys.py, generated into contract/index.ts).
describe('the contract secret-key rule', () => {
  const masked = (key: string) => (redactSecrets({ [key]: 'hidden' }) as Record<string, unknown>)[key] === '***';

  it('uses the word lists the contract publishes', () => {
    expect(SECRET_KEY_WORDS).toEqual(contract.SECRET_KEY_WORDS);
    expect(SECRET_KEY_PLURAL_WORDS).toEqual(contract.SECRET_KEY_PLURAL_WORDS);
    expect(SECRET_KEY_ENDINGS).toEqual(contract.SECRET_KEY_ENDINGS);
    expect(TOKEN_COUNT_WORDS).toEqual(contract.TOKEN_COUNT_WORDS);
    expect(TOKENS_COUNT_WORDS).toEqual(contract.TOKENS_COUNT_WORDS);
    expect(TOKEN_CREDENTIAL_WORDS).toEqual(contract.TOKEN_CREDENTIAL_WORDS);
    expect(COUNT_NAME_ENDINGS).toEqual(contract.COUNT_NAME_ENDINGS);
    expect(ORDINARY_PLURALS).toEqual(contract.ORDINARY_PLURALS);
    expect(PASS_COUNT_WORDS).toEqual(contract.PASS_COUNT_WORDS);
    expect(KEY_OWNER_WORDS).toEqual(contract.KEY_OWNER_WORDS);
    expect(KEY_DATA_WORDS).toEqual(contract.KEY_DATA_WORDS);
    expect(KEY_DATA_FOLLOWERS).toEqual(contract.KEY_DATA_FOLLOWERS);
    expect(SECRET_KIND_FOLLOWERS).toEqual(contract.SECRET_KIND_FOLLOWERS);
    expect(MEMBER_LIST_NAMES).toEqual(contract.MEMBER_LIST_NAMES);
    expect(STORED_SECRET_NAME_PARAMETERS).toEqual(contract.STORED_SECRET_NAME_PARAMETERS);
    expect(STORED_SECRET_NAME_PATTERN).toEqual(contract.STORED_SECRET_NAME_PATTERN);
  });

  it('masks addresses that carry their own login and the credential words of common tools', () => {
    for (const key of [
      'webhook_url', 'webhookUrl', 'slack_webhook', 'pwd', 'db_pwd', 'dsn', 'database_url', 'connection_string',
      'conn_str', 'sas_url', 'presigned_url', 'cookie', 'session_cookie', 'passkey',
    ]) {
      expect(masked(key), key).toBe(true);
    }
    for (const key of ['webhook_timeout', 'url', 'base_url', 'pwdnamatrix', 'cookiecutter']) {
      expect(masked(key), key).toBe(false);
    }
  });

  it('reads a secret word before a kind word as the kind or the name of a secret', () => {
    for (const follower of SECRET_KIND_FOLLOWERS) {
      for (const word of ['auth', 'token', 'secret', 'password', 'credential']) {
        expect(masked(`${word}_${follower}`), `${word}_${follower}`).toBe(false);
        expect(masked(`${word}_${follower}_password`), `${word}_${follower}_password`).toBe(true);
        expect(masked(`x_accesstoken_${word}_${follower}`), `x_accesstoken_${word}_${follower}`).toBe(true);
      }
      for (const key of [`apikey_${follower}`, `passkey_${follower}`, `key_${follower}_secret`]) {
        expect(masked(key), key).toBe(true);
      }
    }
    expect(masked('auth_token_type')).toBe(true);
    expect(redactSecrets({ auth_mode: 'bearer', token_type: 'Bearer', secret_name: 'SLACK' })).toEqual({
      auth_mode: 'bearer', token_type: 'Bearer', secret_name: 'SLACK',
    });
  });

  it('masks the secret members of headers and query parameters and keeps the others', () => {
    const headers = JSON.stringify({ 'X-API-Key': 'hidden-1', Accept: 'text/csv', Cookie: 'hidden-2' });
    expect(JSON.parse(String((redactSecrets({ headers }) as Record<string, unknown>).headers))).toEqual({
      'X-API-Key': '***', Accept: 'text/csv', Cookie: '***',
    });
    expect(redactSecrets({ query_params: '{"q": "BRCA1"}' })).toEqual({ query_params: '{"q": "BRCA1"}' });
    expect(redactSecrets({ requestHeaders: { Authorization: 'hidden-3', Accept: 'x' } })).toEqual({
      requestHeaders: { Authorization: '***', Accept: 'x' },
    });
    // Text that is not JSON is masked whole when it names a secret member, and shown when it names none.
    expect(redactSecrets({
      headers: 'Authorization: Bearer hidden-4', query_string: 'q=1&api_key=hidden-5', query_params: 'sample=1',
    })).toEqual({ headers: '***', query_string: '***', query_params: 'sample=1' });
    expect(redactSecrets({ headers: 'sample_a,sample_b' })).toEqual({ headers: 'sample_a,sample_b' });
    // A list of name-value pairs (a HAR header list, a container's env) masks the value of a secret name, as the
    // backend does.
    expect(redactSecrets({ headers: [{ name: 'Cookie', value: 'hidden-10' }, { name: 'Accept', value: 'x' }] })).toEqual({
      headers: [{ name: 'Cookie', value: '***' }, { name: 'Accept', value: 'x' }],
    });
    expect(redactSecrets({ env: [{ name: 'OPENAI_API_KEY', value: 'hidden-11' }] })).toEqual({
      env: [{ name: 'OPENAI_API_KEY', value: '***' }],
    });
  });

  it('shows the stored secret a Notification node names, never a value that is no name', () => {
    const node = (secretKey: string) => ({ id: 'n', type: 'notification',
      params: { secret_key: secretKey, webhook_url: 'https://hooks.slack.com/services/T/B/hidden-6' } });
    expect(redactSecrets(node('SLACK_TEAM_HOOK'))).toEqual({ id: 'n', type: 'notification',
      params: { secret_key: 'SLACK_TEAM_HOOK', webhook_url: '***' } });
    expect(redactSecrets(node('https://hooks.slack.com/services/T/B/hidden-7'))).toMatchObject({
      params: { secret_key: '***' } });
    // Anywhere else the name is a secret's as the rule reads it.
    expect(redactSecrets({ secret_key: 'SLACK_TEAM_HOOK' })).toEqual({ secret_key: '***' });
    expect(redactSecrets({ id: 'x', type: 'other', params: { secret_key: 'SLACK_TEAM_HOOK' } })).toMatchObject({
      params: { secret_key: '***' } });
  });

  it.each(['constructor', 'hasOwnProperty', 'isPrototypeOf', '__proto__', 'toString'])(
    'masks a node whose type is %s by the rule alone', type => {
      const node = { id: 'n', type, params: { api_key: 'hidden-10', secret_key: 'SOME_NAME', model: 'small' } };
      expect(redactSecrets(node)).toEqual({ id: 'n', type, params: { api_key: '***', secret_key: '***', model: 'small' } });
      expect(JSON.stringify(contextDraft({ workflow: { nodes: [node] } }))).not.toContain('hidden-');
    });

  it('hands an MCP host a workflow with its secrets masked and its addresses readable', () => {
    const draft = contextDraft({ workflow: { nodes: [
      { id: 'n', type: 'notification', params: { webhook_url: 'https://hooks.slack.com/services/T/B/hidden-8',
        secret_key: 'SLACK_TEAM_HOOK' } },
      { id: 'h', type: 'http_request', params: { url: 'https://api.example.org/v1/items?page=2', auth_mode: 'bearer',
        headers: JSON.stringify({ 'X-API-Key': 'hidden-9' }) } },
    ] } });
    expect(JSON.stringify(draft)).not.toContain('hidden-');
    expect(draft).toMatchObject({ workflow: { nodes: [
      { params: { webhook_url: '***', secret_key: 'SLACK_TEAM_HOOK' } },
      { params: { url: 'https://api.example.org/v1/items [URL credentials/query omitted]', auth_mode: 'bearer' } },
    ] } });
  });

  it.each(contract.KEY_OWNER_WORDS)('masks the key or keys of %s in every spelling', owner => {
    const title = owner.charAt(0).toUpperCase() + owner.slice(1);
    for (const word of ['key', 'keys']) {
      for (const key of [
        `${owner}_${word}`, `${owner}${word.charAt(0).toUpperCase()}${word.slice(1)}`, `${owner}_${word}`.toUpperCase(),
        `${owner}${word}`, `${owner}.${word}`, `${owner}-${word}`, `my${title}_${word}`, `${owner}_${word}_file`,
        `${owner}_${word}_column`,
      ]) {
        expect(masked(key), key).toBe(true);
      }
      expect(masked(`${owner}_${word}_count`)).toBe(false);
    }
    // Anywhere in the name, the owner keeps a key next to a data word a secret.
    expect(masked(`${owner}_sort_key`)).toBe(true);
  });

  it('reads a key next to a data word as a column, a field or a name', () => {
    for (const data of KEY_DATA_WORDS) {
      for (const key of [`${data}_key`, `${data}Key`, `${data}_key`.toUpperCase(), `${data}-key`]) {
        expect(masked(key), key).toBe(false);
      }
      for (const key of [`${data}_key_password`, `aws_${data}_key`, `${data}_key_api`, `x_accesskey_${data}_key`]) {
        expect(masked(key), key).toBe(true);
      }
    }
    for (const follower of KEY_DATA_FOLLOWERS) {
      expect(masked(`key_${follower}`), `key_${follower}`).toBe(false);
      expect(masked(`api_key_${follower}`), `api_key_${follower}`).toBe(true);
      expect(masked(`key_${follower}_secret`), `key_${follower}_secret`).toBe(true);
    }
    // A bare key, or a key next to a word on neither list, stays a secret.
    for (const key of ['key', 'KEY', 'license_key', 'new_key', 'key_sort', 'database_key', 'key_value']) {
      expect(masked(key), key).toBe(true);
    }
    expect(redactSecrets({ key_col: 1, sort_key: 'pvalue', license_key: 'abc' })).toEqual({
      key_col: 1,
      sort_key: 'pvalue',
      license_key: '***',
    });
  });

  it.each(contract.SECRET_KEY_EXAMPLES.secret)('masks %s', key => {
    expect(masked(key)).toBe(true);
  });

  it.each(contract.SECRET_KEY_EXAMPLES.not_secret)('keeps %s visible', key => {
    expect(masked(key)).toBe(false);
  });

  it.each(contract.TOKEN_COUNT_WORDS)('reads %s with token or tokens as a count', count => {
    for (const key of [`${count}_tokens`, `token_${count}`, `${count}Tokens`, `${count}tokens`, `${count}token`]) {
      expect(masked(key), key).toBe(false);
    }
  });

  it.each(contract.TOKENS_COUNT_WORDS)('reads %s as a count with tokens only', count => {
    for (const key of [`${count}_tokens`, `tokens_${count}`, `${count}Tokens`, `${count}tokens`]) {
      expect(masked(key), key).toBe(false);
    }
    for (const key of [`${count}_token`, `token_${count}`, `${count}Token`, `${count}token`]) {
      expect(masked(key), key).toBe(true);
    }
  });

  it('keeps a token a credential when a credential word is in the name', () => {
    const singular = SECRET_KEY_WORDS.filter(word => word !== 'token' && !word.includes('_'));
    const credentials = [...singular, ...singular.map(word => `${word}s`), ...TOKEN_CREDENTIAL_WORDS];
    for (const credential of credentials) {
      for (const count of [...TOKEN_COUNT_WORDS, ...TOKENS_COUNT_WORDS]) {
        expect(masked(`${credential}_${count}_tokens`), `${credential}_${count}_tokens`).toBe(true);
        expect(masked(`${count}_${credential}_token`), `${count}_${credential}_token`).toBe(true);
      }
    }
  });

  it('reads a name that ends in count as a number and an everyday plural alone as data', () => {
    for (const ending of COUNT_NAME_ENDINGS) {
      for (const key of [`key_${ending}`, `secret_${ending}`, `session_token_${ending}`, `api_key_${ending}`]) {
        expect(masked(key), key).toBe(false);
      }
      expect(masked(`${ending}_api_key`)).toBe(true);
    }
    for (const word of ORDINARY_PLURALS) {
      expect(masked(word)).toBe(false);
      expect(masked(`api_${word}`)).toBe(true);
    }
  });

  it.each(contract.PASS_COUNT_WORDS)('keeps %s_pass visible and masks other pass names', word => {
    expect(masked(`${word}_pass`)).toBe(false);
    for (const key of ['pass', 'db_pass', 'smtpPass', 'user.pass']) expect(masked(key), key).toBe(true);
  });

  it.each(contract.SECRET_KEY_PLURAL_WORDS)('masks a name with %s wherever the word stands', plural => {
    for (const key of [`${plural}_json`, `${plural.toUpperCase()}_FILE`, `aws_${plural}_file`, `${plural}Manager`]) {
      expect(masked(key), key).toBe(true);
    }
    expect(masked(`${plural}_count`)).toBe(false);
  });

  it('shows a true or false under a secret name and masks anything else there', () => {
    expect(redactSecrets({ inherit_secrets: true, pass: false, include_secrets: ['x'], allow_tokens: 'x' })).toEqual({
      inherit_secrets: true,
      pass: false,
      include_secrets: '***',
      allow_tokens: '***',
    });
  });

  it('treats a token count as a count, not a credential', () => {
    expect(redactSecrets({ llm: { maxTokens: 4096, apiKey: 'sk-test' }, max_tokens: 512 })).toEqual({
      llm: { maxTokens: 4096, apiKey: '***' },
      max_tokens: 512,
    });
  });
});
