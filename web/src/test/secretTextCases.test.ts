import { describe, expect, it } from 'vitest';
import table from '../../../tests/fixtures/text_rule_cases.json';
import { redactSecretText } from '../utils/secretText';

// The shared table of texts with a credential. The backend and the MCP package's copy read it in
// tests/contract/test_text_rule_cases.py, the website in __tests__/mcp-text-rule-cases.test.ts there. The editor reads no
// log, so the cases of the lines of a log are not for it.

interface Case { why: string; text: string; reader?: string; hidden: string[]; kept: string[]; around?: string[] }
const CASES = (table.cases as Case[]).filter(({ reader }) => reader !== 'log');

describe('the shared table of texts with a credential', () => {
  it.each(CASES.map(entry => [entry.why, entry] as const))('%s', (_why, { text, hidden, kept, around }) => {
    const shown = redactSecretText(text);

    expect(hidden.filter(secret => !text.includes(secret) || shown.includes(secret))).toEqual([]);
    expect(kept.filter(part => !shown.includes(part))).toEqual([]);
    if (hidden.length === 0) expect(shown).toBe(text);
    if (around) expect([shown.slice(0, around[0].length), shown.slice(shown.length - around[1].length)]).toEqual(around);
    expect(redactSecretText(shown)).toBe(shown);
  });
});
