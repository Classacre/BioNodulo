import { createInstance } from 'i18next';
import { describe, expect, it } from 'vitest';
import en from '../i18n/locales/en';
import es from '../i18n/locales/es';

type LocaleTree = { readonly [key: string]: string | LocaleTree };

function flatten(tree: LocaleTree, prefix = '', into = new Map<string, string>()): Map<string, string> {
  for (const [key, value] of Object.entries(tree)) {
    const path = prefix ? `${prefix}.${key}` : key;
    if (typeof value === 'string') into.set(path, value);
    else flatten(value, path, into);
  }
  return into;
}

async function translator(language: 'en' | 'es') {
  const instance = createInstance();
  await instance.init({
    lng: language,
    fallbackLng: 'en',
    resources: { en: { translation: en }, es: { translation: es } },
    interpolation: { escapeValue: false },
  });
  return instance.t.bind(instance) as (key: string, options?: Record<string, unknown>) => string;
}

const locales = { en: flatten(en as LocaleTree), es: flatten(es as LocaleTree) };

describe('plural keys', () => {
  it('uses the _one / _other suffixes that i18next resolves, never _plural', () => {
    const legacy = Object.values(locales).flatMap(keys => [...keys.keys()].filter(key => key.endsWith('_plural')));
    expect(legacy).toEqual([]);
  });

  it('pairs every _one key with an _other key', () => {
    for (const keys of Object.values(locales)) {
      const unpaired = [...keys.keys()]
        .filter(key => key.endsWith('_one'))
        .filter(key => !keys.has(key.replace(/_one$/, '_other')));
      expect(unpaired).toEqual([]);
    }
  });

  for (const language of ['en', 'es'] as const) {
    it(`returns the plural form for a count of 2 in ${language}`, async () => {
      const t = await translator(language);
      const keys = locales[language];
      const wrong = [...keys.keys()]
        .filter(key => key.endsWith('_one'))
        .map(key => key.replace(/_one$/, ''))
        .filter(base => keys.get(`${base}_one`) !== keys.get(`${base}_other`))
        .flatMap(base => {
          const options = { count: 2, name: 'x', total: 3, mode: 'x' };
          const plural = t(base, options);
          const singular = t(base, { ...options, count: 1 });
          return plural !== singular && plural === t(`${base}_other`, options) ? [] : [{ base, singular, plural }];
        });
      expect(wrong).toEqual([]);
    });
  }

  it('counts the issues that stop a run with the right form', async () => {
    const english = await translator('en');
    expect(english('issues.gate.fixToRun', { count: 1 })).toBe('Fix 1 issue before running');
    expect(english('issues.gate.fixToRun', { count: 2 })).toBe('Fix 2 issues before running');
    const spanish = await translator('es');
    expect(spanish('issues.gate.fixToRun', { count: 2 })).toBe('Corrige 2 incidencias antes de ejecutar');
  });
});
