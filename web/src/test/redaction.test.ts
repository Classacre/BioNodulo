import { describe, expect, it } from 'vitest';
import * as contract from '../../../contract/index';
import {
  redactSecrets,
  SECRET_KEY_ENDINGS,
  SECRET_KEY_WORDS,
  SECRET_SWITCH_WORDS,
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
      'GITHUB_TOKENS', 'tokens', 'passwords', 'secrets', 'ssh_keys', 'openaiApiKeys', 'clientSecrets',
    ];
    const visible = { keyword: 'BRCA1', keywords: ['tumour'], monkey: 'macaque', monkeys: 3, oauth_flow: 'device' };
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
    expect(SECRET_KEY_ENDINGS).toEqual(contract.SECRET_KEY_ENDINGS);
    expect(TOKEN_COUNT_WORDS).toEqual(contract.TOKEN_COUNT_WORDS);
    expect(TOKENS_COUNT_WORDS).toEqual(contract.TOKENS_COUNT_WORDS);
    expect(TOKEN_CREDENTIAL_WORDS).toEqual(contract.TOKEN_CREDENTIAL_WORDS);
    expect(SECRET_SWITCH_WORDS).toEqual(contract.SECRET_SWITCH_WORDS);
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
    const credentials = [...SECRET_KEY_WORDS.filter(word => word !== 'token' && !word.includes('_')), ...TOKEN_CREDENTIAL_WORDS];
    for (const credential of credentials) {
      for (const count of [...TOKEN_COUNT_WORDS, ...TOKENS_COUNT_WORDS]) {
        expect(masked(`${credential}_${count}_tokens`), `${credential}_${count}_tokens`).toBe(true);
      }
    }
  });

  it('treats a token count as a count, not a credential', () => {
    expect(redactSecrets({ llm: { maxTokens: 4096, apiKey: 'sk-test' }, max_tokens: 512 })).toEqual({
      llm: { maxTokens: 4096, apiKey: '***' },
      max_tokens: 512,
    });
  });
});
