import { describe, expect, it } from 'vitest';

describe('Modals shell copy i18n', () => {
  it('returns lazy-loading labels and bulk-apply toast copy from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');

    await setLanguage('es');

    expect(i18n.t('outputDiff.loading')).toBe('Cargando comparación de ejecuciones');
    expect(i18n.t('doctor.loading')).toBe('Cargando doctor');
    expect(i18n.t('paramBulk.loading')).toBe('Cargando editor masivo');
    expect(i18n.t('paramBulk.appliedTitle')).toBe('Edición masiva aplicada');
    expect(i18n.t('paramBulk.appliedParamCount', { count: 1 })).toBe('1 parámetro');
    expect(i18n.t('paramBulk.appliedParamCount', { count: 2 })).toBe('2 parámetros');
    expect(i18n.t('paramBulk.appliedNodeCount', { count: 1 })).toBe('1 nodo');
    expect(i18n.t('paramBulk.appliedNodeCount', { count: 3 })).toBe('3 nodos');
    expect(i18n.t('paramBulk.appliedMessage', { params: '2 parámetros', nodes: '3 nodos' })).toBe('2 parámetros -> 3 nodos');
  });
});
