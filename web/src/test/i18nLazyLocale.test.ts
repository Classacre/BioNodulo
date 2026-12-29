// English ships with the editor; Spanish is loaded the first time it is used:
// before the first render when the editor starts in Spanish, and inside
// setLanguage before the switch. Each case imports a fresh i18n module over a
// fresh i18next instance, so the start-up path runs again.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

async function freshI18n() {
  vi.doMock('i18next', async () => {
    const actual = await vi.importActual<typeof import('i18next')>('i18next');
    return { ...actual, default: actual.createInstance() };
  });
  return import('../i18n');
}

describe('lazy locales', () => {
  beforeEach(() => {
    vi.resetModules();
    localStorage.clear();
  });
  afterEach(() => {
    vi.doUnmock('../i18n/locales/es');
    vi.doUnmock('i18next');
    vi.restoreAllMocks();
  });

  it('starts in English without loading the Spanish strings', async () => {
    const { default: i18n, initialLanguageReady } = await freshI18n();
    await initialLanguageReady;
    expect(i18n.language).toBe('en');
    expect(i18n.hasResourceBundle('en', 'translation')).toBe(true);
    expect(i18n.hasResourceBundle('es', 'translation')).toBe(false);
    expect(i18n.t('common.close')).toBe('Close');
  });

  it('has the Spanish strings before the first render when Spanish was chosen', async () => {
    localStorage.setItem('bionodulo.language', 'es');
    const { default: i18n, initialLanguageReady } = await freshI18n();
    await initialLanguageReady;
    expect(i18n.language).toBe('es');
    expect(i18n.t('common.close')).toBe('Cerrar');
  });

  it('starts in Spanish for a browser that asks for it', async () => {
    vi.spyOn(navigator, 'language', 'get').mockReturnValue('es-AR');
    const { default: i18n, initialLanguageReady } = await freshI18n();
    await initialLanguageReady;
    expect(i18n.language).toBe('es');
    expect(i18n.t('common.close')).toBe('Cerrar');
  });

  it('loads Spanish inside setLanguage before switching, and keeps the choice', async () => {
    const { default: i18n, initialLanguageReady, setLanguage } = await freshI18n();
    await initialLanguageReady;
    const switches: string[] = [];
    i18n.on('languageChanged', language => {
      switches.push(`${language}:${i18n.hasResourceBundle(language, 'translation')}`);
    });
    await setLanguage('es');
    expect(switches).toEqual(['es:true']);
    expect(i18n.t('common.close')).toBe('Cerrar');
    expect(localStorage.getItem('bionodulo.language')).toBe('es');
    await setLanguage('en');
    expect(i18n.t('common.close')).toBe('Close');
    await setLanguage('es');
    expect(i18n.t('common.close')).toBe('Cerrar');
  });

  it('starts in English when the Spanish strings cannot be loaded', async () => {
    localStorage.setItem('bionodulo.language', 'es');
    vi.doMock('../i18n/locales/es', () => {
      throw new Error('chunk did not arrive');
    });
    const { default: i18n, initialLanguageReady } = await freshI18n();
    await expect(initialLanguageReady).rejects.toThrow();
    expect(i18n.language).toBe('en');
    expect(i18n.t('common.close')).toBe('Close');
  });

  it('leaves the language and the stored choice alone when setLanguage cannot load the strings', async () => {
    vi.doMock('../i18n/locales/es', () => {
      throw new Error('chunk did not arrive');
    });
    const { default: i18n, initialLanguageReady, setLanguage } = await freshI18n();
    await initialLanguageReady;
    await expect(setLanguage('es')).rejects.toThrow();
    expect(i18n.language).toBe('en');
    expect(localStorage.getItem('bionodulo.language')).toBeNull();
  });
});
