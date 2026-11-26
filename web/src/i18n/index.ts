import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';
import en from './locales/en';

const STORAGE_KEY = 'bionodulo.language';

export const supportedLanguages = [
  { code: 'en', label: 'English' },
  { code: 'es', label: 'Español' },
] as const;

export type SupportedLanguage = typeof supportedLanguages[number]['code'];

// English is the fallback for every missing key. Its start-up strings ship with
// the entry; those of surfaces that load on first use come with those surfaces
// (surfaceStrings.ts). The other locales are chunks of their own, loaded whole
// when someone uses them.
const lazyLocales: Record<Exclude<SupportedLanguage, 'en'>, () => Promise<{ default: object }>> = {
  es: () => import('./locales/es'),
};

function getInitialLanguage(): SupportedLanguage {
  if (typeof localStorage !== 'undefined' && typeof localStorage.getItem === 'function') {
    const stored = localStorage.getItem(STORAGE_KEY);
    if (stored === 'en' || stored === 'es') return stored;
  }

  if (typeof navigator !== 'undefined') {
    const language = navigator.language.toLowerCase();
    if (language.startsWith('es')) return 'es';
  }

  return 'en';
}

/** Registers the strings of `language` unless they are there already. */
export async function loadLanguage(language: SupportedLanguage): Promise<void> {
  if (language === 'en' || i18n.hasResourceBundle(language, 'translation')) return;
  const { default: strings } = await lazyLocales[language]();
  i18n.addResourceBundle(language, 'translation', strings);
}

const initialLanguage = getInitialLanguage();

if (!i18n.isInitialized) {
  void i18n
    .use(initReactI18next)
    .init({
      resources: {
        en: { translation: en },
      },
      lng: initialLanguage,
      fallbackLng: 'en',
      interpolation: {
        escapeValue: false,
      },
      returnEmptyString: false,
    });
}

/**
 * Settles once the strings of the language the editor starts in are there;
 * the first render waits for it. When they cannot be loaded the editor
 * switches to English, the fallback, and the promise rejects with the reason.
 */
export const initialLanguageReady: Promise<void> = loadLanguage(initialLanguage).catch(async error => {
  await i18n.changeLanguage('en');
  throw error;
});
// Only the start-up awaits it; nobody else has to handle its failure.
initialLanguageReady.catch(() => undefined);

export async function setLanguage(language: SupportedLanguage) {
  await loadLanguage(language);
  try {
    if (typeof localStorage !== 'undefined' && typeof localStorage.setItem === 'function') {
      localStorage.setItem(STORAGE_KEY, language);
    }
  } catch {
    /* ignore */
  }
  return i18n.changeLanguage(language);
}

export default i18n;
