import { mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { lint, scanSource } from '../../scripts/i18n-lint.mjs';

const dir = mkdtempSync(join(tmpdir(), 'i18n-lint-'));
afterAll(() => rmSync(dir, { recursive: true, force: true }));

function scan(source: string) {
  const file = join(dir, `case-${Math.random().toString(36).slice(2)}.tsx`);
  writeFileSync(file, source);
  return scanSource([file]);
}

describe('i18n lint', () => {
  it('collects static keys from t() calls, branches and *Key properties', () => {
    const result = scan(`
      t('panels.compute');
      i18n.t(ok ? 'common.ok' : 'common.cancel', { count: 2 });
      const item = { labelKey: 'shortcuts.actions.save', storageKey: 'bionodulo.recent' };
      const node = <Trans i18nKey="help.title" />;
    `);
    expect(result.staticKeys.map(entry => entry.key)).toEqual([
      'panels.compute', 'common.ok', 'common.cancel', 'shortcuts.actions.save', 'bionodulo.recent', 'help.title',
    ]);
  });

  it('flags inline English but not a fallback computed from data', () => {
    const result = scan(`
      t('a.one', { defaultValue: 'Hello' });
      t('a.two', 'Hello');
      t('a.three', { defaultValue: \`Run \${id}\` });
      t(palette.descriptionKey, { defaultValue: palette.description });
      t(item.groupLabelKey, { defaultValue: item.groupLabel ?? '' });
    `);
    expect(result.inlineDefaults.map(entry => entry.why)).toEqual([
      'defaultValue option', 'string second argument', 'defaultValue option',
    ]);
  });

  it('checks tRef.current() and translate() like t()', () => {
    const result = scan(`
      tRef.current('a.b', 'Hello');
      translate('a.b', 'Hello');
      tRef.current('c.d');
      translate('e.f', { count: 2 });
      other.current('g.h', 'Hello');
    `);
    expect(result.inlineDefaults.map(entry => entry.why)).toEqual([
      'string second argument', 'string second argument',
    ]);
    expect(result.staticKeys.map(entry => entry.key)).toEqual(['a.b', 'a.b', 'c.d', 'e.f']);
  });

  it('treats the heads of template-literal keys as dynamic prefixes', () => {
    const result = scan("t(`console.status.${status}`); const head = 'collab.role.';");
    expect([...result.prefixes].sort()).toEqual(['collab.role.', 'console.status.']);
  });

  it('finds no problem in the shipped locales and source', () => {
    const { problems, unused } = lint();
    expect(problems).toEqual({ onlyInEn: [], onlyInEs: [], legacyPlural: [], missing: [], inlineDefaults: [] });
    expect(unused).toEqual([]);
  });
});
