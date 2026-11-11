import { describe, expect, it } from 'vitest';
import en from '../i18n/locales/en';
import es from '../i18n/locales/es';

// Keys that exist in en but not yet in es. i18next falls back to en for them at
// runtime; the list only shrinks.
const KNOWN_GAPS: readonly string[] = [
  'collab.badgeCloud',
  'collab.badgeCloudConnected',
  'collab.cloudCollabOn',
  'collab.badgeCredits',
  'collab.badgeCreditsTitle',
];

type LocaleTree = { readonly [key: string]: string | LocaleTree };

// Plural forms are a per-language choice (Spanish may need forms English does
// not), so keys are compared by their base name with all plural variants grouped.
const PLURAL_SUFFIX = /_(zero|one|two|few|many|other|plural)$/;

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
  it('defines every English key in Spanish, apart from the known gaps', () => {
    const missing = [...english.keys()].filter(key => !spanish.has(key));
    expect(missing).toEqual([...KNOWN_GAPS]);
  });

  it('defines no Spanish key that English lacks', () => {
    expect([...spanish.keys()].filter(key => !english.has(key))).toEqual([]);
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
