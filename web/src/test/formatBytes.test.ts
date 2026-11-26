import i18n from 'i18next';
import { describe, expect, it } from 'vitest';
import { setLanguage } from '../i18n';
import { formatBytes } from '../utils/formatBytes';

describe('one way to show a size', () => {
  it('in B, KB, MB or GB, with one decimal below 100 and none from there on', async () => {
    await setLanguage('en');
    const t = i18n.t.bind(i18n);
    expect(formatBytes(0, t, 'en')).toBe('0 B');
    expect(formatBytes(512, t, 'en')).toBe('512 B');
    expect(formatBytes(2048, t, 'en')).toBe('2.0 KB');
    expect(formatBytes(1023 * 1024, t, 'en')).toBe('1,023 KB');
    expect(formatBytes(45.3 * 1024 * 1024, t, 'en')).toBe('45.3 MB');
    expect(formatBytes(512 * 1024 * 1024, t, 'en')).toBe('512 MB');
    expect(formatBytes(15.3 * 1024 ** 3, t, 'en')).toBe('15.3 GB');
    expect(formatBytes(2048 * 1024 ** 3, t, 'en')).toBe('2,048 GB');
  });

  it('in the number format of the language', async () => {
    await setLanguage('es');
    expect(formatBytes(2048, i18n.t.bind(i18n), 'es')).toBe('2,0 KB');
    await setLanguage('en');
  });
});
