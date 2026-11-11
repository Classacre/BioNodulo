import { describe, expect, it } from 'vitest';
import { redactSecrets } from '../utils/redaction';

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
});
