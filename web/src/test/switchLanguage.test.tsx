import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// The strings of a language other than English are a chunk of their own: here
// its request fails the way a browser reports a file that a deploy removed.
vi.mock('../i18n', async importOriginal => ({
  ...(await importOriginal<typeof import('../i18n')>()),
  setLanguage: vi.fn(() => Promise.reject(new TypeError('Failed to fetch dynamically imported module: /assets/es-12345678.js'))),
}));

import i18n from '../i18n';
import { switchLanguage } from '../i18n/switchLanguage';
import { dismissAllNotifications, getNotificationsSnapshot as getNotifications } from '../state/notifications';
import { CUSTOM_ROWS } from '../settings/customRows';
import { settingRows } from '../settings/settingRows';

function languageRow() {
  const row = settingRows({ editorMode: false, collabActive: false, hasShareLink: false, desktop: false })
    .find(candidate => candidate.key === 'appearance.language');
  if (!row || row.type !== 'custom') throw new Error('the language row is missing');
  const Row = CUSTOM_ROWS[row.row];
  return <Row row={row} collab={{} as never} />;
}

describe('switching to a language whose strings cannot be loaded', () => {
  beforeEach(async () => {
    await i18n.changeLanguage('en');
    dismissAllNotifications();
  });

  it('keeps the language, says why, and does not reject', async () => {
    await expect(switchLanguage('es')).resolves.toBe(false);
    expect(i18n.language).toBe('en');
    const shown = getNotifications().filter(note => note.id === 'language-switch-failed');
    expect(shown).toHaveLength(1);
    expect(shown[0].tone).toBe('error');
    expect(shown[0].title).toBe('Could not switch the language');
    expect(shown[0].message).toMatch(/Reload the page/);
  });

  it('leaves the Settings control on the language that is really in use', async () => {
    render(languageRow());
    const select = screen.getByRole('combobox') as HTMLSelectElement;
    expect(select.value).toBe('en');
    fireEvent.change(select, { target: { value: 'es' } });
    await waitFor(() => expect(getNotifications().some(note => note.id === 'language-switch-failed')).toBe(true));
    expect(select.value).toBe('en');
    expect(i18n.language).toBe('en');
  });
});
