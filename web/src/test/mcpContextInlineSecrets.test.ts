import { describe, expect, it } from 'vitest';
import * as contract from '../../../contract/index';
import { contextDraft } from '../mcp/context';
import { redactSecrets } from '../utils/redaction';
import { redactInlineSecrets, redactSecretText } from '../utils/secretText';

// A credential inside an ordinary value of the draft (a URL, a request body, a command) never reaches the MCP host
// the editor runs in. The draft itself is not changed.

const PLANTED = [
  'URLPASS-0123456789', 'URLQUERY-0123456789', 'BODYJSON-0123456789', 'INLINE-CMD-SECRET-0123456789', 'ENVTEXT-0123456789',
] as const;
const [URL_PASSWORD, URL_KEY, BODY_PASSWORD, COMMAND_TOKEN, EXPORTED_KEY] = PLANTED;

function draft(params: Record<string, unknown> = {}) {
  return { nodes: [
    { id: 'fetch', type: 'http_request', params: {
      url: `https://user:${URL_PASSWORD}@api.example.org/v1/x?api_key=${URL_KEY}&q=1`,
      body: JSON.stringify({ password: BODY_PASSWORD, user: 'ada' }),
      ...params,
    } },
    { id: 'shell', type: 'generic_command', params: {
      command: `curl -H 'Authorization: Bearer ${COMMAND_TOKEN}' https://x && export API_KEY=${EXPORTED_KEY}`,
    } },
  ], edges: [] };
}

function handedParams(params: Record<string, unknown>): Record<string, unknown> {
  return (contextDraft(draft(params)) as ReturnType<typeof draft>).nodes[0].params;
}

describe('what the MCP context hands to a host', () => {
  it('shows none of the credentials inside a url, a body or a command', () => {
    const workflow = draft();
    const context = contextDraft({ workflow }) as { workflow: ReturnType<typeof draft> };
    for (const value of PLANTED) expect(JSON.stringify(context), value).not.toContain(value);
    const [fetch, shell] = context.workflow.nodes;
    expect(fetch.params).toEqual({
      url: `https://api.example.org/v1/x ${contract.OMITTED_URL_MARKS[0]}`,
      body: JSON.stringify({ password: '***', user: 'ada' }),
    });
    expect(shell.params).toEqual({ command: "curl -H 'Authorization: ***' https://x && export API_KEY=***" });
    expect(workflow).toEqual(draft());
  });

  it('masks the credential of an address that is not http, which the URL rule of the context does not read', () => {
    expect(handedParams({ database: 'postgresql://ada:PW-0123@db.example.org/reads', file: 'sftp://ada:PW-0123@h.org/a.bam' }))
      .toMatchObject({ database: 'postgresql://***@db.example.org/reads', file: 'sftp://***@h.org/a.bam' });
  });

  it('masks a command written as a list of arguments, also as JSON text', () => {
    const args = ['curl', '-u', 'alice:PW-0123', '--token', 'PW-4567', 'https://x'];
    const masked = ['curl', '-u', 'alice:***', '--token', '***', 'https://x'];
    const params = handedParams({ args, text: JSON.stringify(args) });
    expect(params.args).toEqual(masked);
    expect(JSON.parse(String(params.text))).toEqual(masked);
  });

  it('tells a secret that is set from one that is not', () => {
    expect(handedParams({ api_key: '', bearer_token: null, password: 'set', headers: '{"X-API-Key":""}' }))
      .toMatchObject({ api_key: '', bearer_token: null, password: '***', headers: '{"X-API-Key":""}' });
  });

  it('keeps what a failing step is debugged with', () => {
    const readable = { note: 'expected md5 9e107d9d372bb6826bd81d3542a419d6', body: '{"user":  "ada", "n": 1.50}', columns: ['a', 'b'] };
    expect(handedParams(readable)).toMatchObject(readable);
  });
});

describe("the editor's copy of the text rule", () => {
  it.each(contract.INLINE_SECRET_EXAMPLES)('reads $text', ({ text, hidden, kept }) => {
    const shown = redactSecretText(text);
    for (const secret of hidden) expect(shown).not.toContain(secret);
    for (const part of kept) expect(shown).toContain(part);
    expect(redactSecretText(shown)).toBe(shown);
  });

  it.each([100, 101, 1_000, 20_000])('masks JSON nested %i levels deep, as text where it is too deep to walk', depth => {
    const text = `${'['.repeat(depth)}"password=PW-0123"${']'.repeat(depth)}`;
    for (const name of ['x', 'headers']) {
      expect(JSON.stringify(redactInlineSecrets(redactSecrets({ [name]: text })))).not.toContain('PW-0123');
    }
  });

  it('masks JSON texts inside JSON texts', () => {
    let text = 'password=PW-0123';
    for (let index = 0; index < 8; index += 1) text = `${'['.repeat(99)}${JSON.stringify(text)}${']'.repeat(99)}`;
    expect(redactSecretText(text)).not.toContain('PW-0123');
  });

  it('reads a long list and a long text in a time that follows their length', () => {
    const started = performance.now();
    redactInlineSecrets(Array.from({ length: 20_000 }, (_, index) => `gene${index}`));
    for (const piece of ['curl ', 'password=a,b,', "'curl ", "['a',", 'sshpass -f ', '\\"']) redactSecretText(piece.repeat(20_000));
    expect(performance.now() - started).toBeLessThan(5_000);
  });
});
