import { describe, expect, it } from 'vitest';

describe('Collaboration connection copy i18n', () => {
  it('returns connection fallback errors from the active locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');

    await setLanguage('es');

    expect(i18n.t('collab.connectionForbidden')).toBe('Acceso denegado');
    expect(i18n.t('collab.connectionUnauthorized')).toBe('No autorizado');
    expect(i18n.t('collab.connectionError')).toBe('Error de conexion WebSocket');
  });
});
