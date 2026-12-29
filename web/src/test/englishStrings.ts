// Every English string: the start-up part (i18n/locales/en.ts) and the parts of
// the surfaces that load on first use (i18n/locales/en-surfaces/), merged into
// one tree, for tests that compare or look up keys wherever they live. Importing
// it registers every surface part, as opening every surface would.
import en from '../i18n/locales/en';
import type es from '../i18n/locales/es';

type LocaleTree = { readonly [key: string]: string | LocaleTree };

const parts = import.meta.glob<LocaleTree>('../i18n/locales/en-surfaces/*.ts', { eager: true, import: 'default' });

function merge(into: Record<string, string | LocaleTree>, from: LocaleTree): Record<string, string | LocaleTree> {
  for (const [key, value] of Object.entries(from)) {
    const there = into[key];
    into[key] = typeof value === 'string' || typeof there !== 'object' ? value : merge({ ...there }, value);
  }
  return into;
}

const english: LocaleTree = Object.values(parts).reduce(merge, merge({}, en as LocaleTree));

// Spanish has every key in one file, so its type describes the whole tree.
export default english as unknown as typeof es;
