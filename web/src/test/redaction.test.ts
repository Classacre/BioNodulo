import { describe, expect, it } from 'vitest';
import * as contract from '../../../contract/index';
import {
  COUNT_NAME_ENDINGS,
  ORDINARY_PLURALS,
  PASS_COUNT_WORDS,
  redactSecrets,
  SECRET_KEY_ENDINGS,
  SECRET_KEY_PLURAL_WORDS,
  SECRET_KEY_WORDS,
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
    });
    for (const name of ['sort_key', 'apiKey', 'openaiApiKey', 'accessToken', 'X-Api-Key', 'API Key', 'ssh_private_key', 'auth']) {
      expect(redacted[name], name).toBe('***');
    }
  });

  it('masks plural secret names too, still keeping words that merely end like one', () => {
    const plurals = [
      'credentials', 'aws_credentials', 'api_keys', 'apiKeys', 'access_tokens', 'refreshTokens',
      'GITHUB_TOKENS', 'passwords', 'secrets', 'ssh_keys', 'openaiApiKeys', 'clientSecrets',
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
