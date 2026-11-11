import { describe, expect, it } from 'vitest';

describe('notification and relative time locale copy', () => {
  it('returns notification labels and relative time from the Spanish locale', async () => {
    const { default: i18n, setLanguage } = await import('../i18n');

    await setLanguage('es');

    expect(i18n.t('notifications.dismissed')).toBe('Descartada');
    expect(i18n.t('notifications.new')).toBe('Notificacion nueva');
    expect(i18n.t('notifications.clearAll')).toBe('Borrar todas las notificaciones');
    expect(i18n.t('notifications.empty')).toBe('No hay notificaciones');
    expect(i18n.t('common.minutesAgo', { count: 1 })).toBe('hace 1 minuto');
    expect(i18n.t('common.minutesAgo', { count: 3 })).toBe('hace 3 minutos');
    expect(i18n.t('common.hoursAgo', { count: 2 })).toBe('hace 2 horas');
    expect(i18n.t('common.daysAgo', { count: 4 })).toBe('hace 4 dias');
  });
});
