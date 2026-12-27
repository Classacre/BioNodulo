import { describe, expect, it } from 'vitest';
import en from './englishStrings';
import es from '../i18n/locales/es';

type LocaleTree = { readonly [key: string]: string | LocaleTree };

// Placeholders are compared per base key with its plural variants grouped, since
// a singular form may spell the number out instead of using {{count}}.
const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/;

function leafKeys(tree: LocaleTree, prefix = ''): string[] {
  return Object.entries(tree).flatMap(([key, value]) => {
    const path = prefix ? `${prefix}.${key}` : key;
    return typeof value === 'string' ? [path] : leafKeys(value, path);
  });
}

function flatten(tree: LocaleTree, prefix = '', into = new Map<string, string[]>()): Map<string, string[]> {
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string') {
      const base = path.replace(PLURAL_SUFFIX, '');
      into.set(base, [...(into.get(base) ?? []), value]);
    } else {
      flatten(value, path, into);
    }
  }
  return into;
}

function placeholders(texts: string[]): string[] {
  const names = texts.flatMap(text => [...text.matchAll(/{{\s*([^}\s,]+)[^}]*}}/g)].map(match => match[1]));
  return [...new Set(names)].sort();
}

const english = flatten(en as LocaleTree);
const spanish = flatten(es as LocaleTree);

describe('locale parity', () => {
  it('defines every English key, plural forms included, in Spanish', () => {
    const spanishKeys = new Set(leafKeys(es as LocaleTree));
    expect(leafKeys(en as LocaleTree).filter(key => !spanishKeys.has(key))).toEqual([]);
  });

  it('defines no Spanish key that English lacks', () => {
    const englishKeys = new Set(leafKeys(en as LocaleTree));
    expect(leafKeys(es as LocaleTree).filter(key => !englishKeys.has(key))).toEqual([]);
  });

  // Workflows of the desktop app are never sent to the account, and files only for a run.
  it('promises a signed-out person no syncing', () => {
    for (const strings of [english, spanish]) {
      const [hint] = strings.get('account.signedOutHint') ?? [];
      expect(hint).toBeTruthy();
      expect(hint).not.toMatch(/sync|sincroni/i);
    }
  });

  it('uses the same interpolation placeholders in both locales', () => {
    const mismatched = [...english].flatMap(([key, texts]) => {
      const translated = spanish.get(key);
      if (!translated) return [];
      const expected = placeholders(texts);
      const actual = placeholders(translated);
      return expected.join(',') === actual.join(',') ? [] : [{ key, en: expected, es: actual }];
    });
    expect(mismatched).toEqual([]);
  });

  it('leaves no translation empty', () => {
    const empty = [...english, ...spanish]
      .filter(([, texts]) => texts.some(text => text.trim() === ''))
      .map(([key]) => key);
    expect(empty).toEqual([]);
  });
});
