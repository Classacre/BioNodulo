import { describe, expect, it } from 'vitest';
import en from './englishStrings';
import es from '../i18n/locales/es';
import {
  DEFAULT_SETTINGS,
  STORED_SETTINGS,
  getSettingDefinition,
  type StoredSettingDefinition,
} from '../settings/schema';
import {
  SETTING_ROWS,
  SETTINGS_SECTIONS,
  settingMatches,
  settingRows,
  type SettingRowDefinition,
  type SettingsContext,
} from '../settings/settingRows';
import { getSetting } from '../settings/store';

function lookup(tree: unknown, key: string): unknown {
  return key.split('.').reduce<unknown>((node, part) => (node && typeof node === 'object' ? (node as Record<string, unknown>)[part] : undefined), tree);
}

const stored: readonly StoredSettingDefinition[] = STORED_SETTINGS;
const entries: readonly SettingRowDefinition[] = SETTING_ROWS;
const desktop: SettingsContext = { editorMode: false, collabActive: false, hasShareLink: false, desktop: false };
const cloudEditor: SettingsContext = { ...desktop, editorMode: true };

describe('settings schema', () => {
  it('has unique keys', () => {
    for (const table of [stored, entries]) {
      const keys = table.map(entry => entry.key);
      expect(new Set(keys).size).toBe(keys.length);
    }
  });

  it('gives every stored setting a row of its own type and choices, except those that have none', () => {
    const rowOf = new Map(entries.map(entry => [entry.key, entry]));
    const withoutRow: string[] = [];
    for (const setting of stored) {
      const row = rowOf.get(setting.key);
      if (!row) {
        withoutRow.push(setting.key);
        continue;
      }
      expect(row.type, setting.key).toBe(setting.type);
      if (setting.type === 'select' && row.type === 'select') {
        expect(row.options.map(option => option.value), setting.key).toEqual(setting.values);
      }
    }
    // Toggled from commands, menus or dialogs.
    expect(withoutRow).toEqual(['bionodulo.ai.assistantModel', 'bionodulo.showMinimap', 'bionodulo.linksHidden', 'bionodulo.collab.enabled']);
    for (const entry of entries) {
      if (!getSettingDefinition(entry.key)) expect(entry.type, entry.key).toBe('custom');
    }
  });

  it('names only strings the English locale defines', () => {
    const missing: string[] = [];
    const need = (key: string | undefined) => {
      if (key && typeof lookup(en, key) !== 'string') missing.push(key);
    };
    for (const entry of entries) {
      need(entry.labelKey);
      need(entry.descriptionKey);
      if (entry.type === 'select') entry.options.forEach(option => need(option.labelKey));
      if (entry.type === 'string' || entry.type === 'secret') need(entry.placeholderKey);
    }
    for (const section of SETTINGS_SECTIONS) need(section.titleKey);
    expect(missing).toEqual([]);
  });

  it('gives every row a section and a label, and every section a row', () => {
    for (const entry of entries) {
      expect(entry.section, entry.key).toBeTruthy();
      expect(entry.labelKey, entry.key).toBeTruthy();
    }
    const used = new Set(entries.map(entry => entry.section));
    expect(SETTINGS_SECTIONS.map(section => section.id).filter(id => !used.has(id))).toEqual([]);
  });

  it('opens Appearance with the theme, before the palette maker', () => {
    const appearance = settingRows(desktop).filter(row => row.section === 'appearance').map(row => row.key);
    expect(appearance[0]).toBe('appearance.palette');
    expect(appearance.indexOf('appearance.palette')).toBeLessThan(appearance.indexOf('appearance.paletteMaker'));
  });

  it('has defaults that its own rules accept', () => {
    for (const setting of stored) {
      if (setting.type === 'number') expect(Number.isFinite(setting.default), setting.key).toBe(true);
      if (setting.type === 'select') expect(setting.values, setting.key).toContain(setting.default);
      if (setting.type === 'boolean') expect(typeof setting.default, setting.key).toBe('boolean');
      if (setting.type === 'secret') expect(setting.default, setting.key).toBe('');
    }
    for (const row of entries) {
      if (row.type !== 'number') continue;
      const shown = Number(getSettingDefinition(row.key)?.default) / (row.displayScale ?? 1);
      if (row.min !== undefined) expect(shown, row.key).toBeGreaterThanOrEqual(row.min);
      if (row.max !== undefined) expect(shown, row.key).toBeLessThanOrEqual(row.max);
    }
  });

  it('derives the defaults from the table and nothing else', () => {
    expect(Object.keys(DEFAULT_SETTINGS).sort()).toEqual(stored.map(entry => entry.key).sort());
    expect(DEFAULT_SETTINGS['bionodulo.canvas.showComments']).toBe(true);
    expect(DEFAULT_SETTINGS['bionodulo.llm.maxTokens']).toBe(4096);
    // The language lives in its own key (bionodulo.language), and the HPC settings are gone.
    expect(Object.keys(DEFAULT_SETTINGS)).not.toContain('bionodulo.locale');
    expect(Object.keys(DEFAULT_SETTINGS).filter(key => key.startsWith('bionodulo.hpc.'))).toEqual([]);
  });

  it('types reads by the schema', () => {
    const snap: boolean = getSetting('bionodulo.snapToGrid');
    const grid: number = getSetting('bionodulo.canvas.gridSize');
    const shape: string = getSetting('bionodulo.canvas.nodeShape');
    expect([snap, grid, shape]).toEqual([false, 20, 'round']);
    // @ts-expect-error a boolean setting is not a number
    const wrong: number = getSetting('bionodulo.snapToGrid');
    expect(wrong).toBe(false);
    // @ts-expect-error a custom row stores nothing
    getSetting('appearance.palette');
  });

  it('offers no local-host rows in the cloud editor', () => {
    const local = settingRows(desktop).map(row => row.key);
    const cloud = settingRows(cloudEditor).map(row => row.key);
    for (const key of [
      'bionodulo.llm.apiKey', 'bionodulo.llm.provider', 'bionodulo.execution.maxWorkers', 'bionodulo.queueHistorySize',
      'bionodulo.cacheEnabled', 'cache.clear', 'bionodulo.dependencies.installOnRun',
    ]) {
      expect(local, key).toContain(key);
      expect(cloud, key).not.toContain(key);
    }
  });

  it('offers the room rows only while a room is active', () => {
    const keys = (ctx: SettingsContext) => settingRows(ctx).map(row => row.key);
    expect(keys(desktop)).not.toContain('collaboration.stop');
    expect(keys({ ...desktop, collabActive: true })).toContain('collaboration.stop');
    expect(keys({ ...desktop, collabActive: true })).not.toContain('collaboration.currentLink');
    expect(keys({ ...desktop, collabActive: true, hasShareLink: true })).toContain('collaboration.currentLink');
  });

  it('offers local execution only inside the desktop app', () => {
    const keys = (ctx: SettingsContext) => settingRows(ctx).map(row => row.key);
    expect(keys(desktop)).not.toContain('desktop.localExecution');
    expect(keys(cloudEditor)).not.toContain('desktop.localExecution');
    const inShell = settingRows({ ...desktop, desktop: true });
    expect(inShell.find(row => row.key === 'desktop.localExecution')).toMatchObject({ section: 'execution', type: 'custom' });
  });

  it('matches the translated label and description, or the English aliases', () => {
    const rows = settingRows(desktop);
    const inSpanish = (key: string) => String(lookup(es, key) ?? key);
    const find = (query: string) => rows.filter(row => settingMatches(row, query, inSpanish)).map(row => row.key);

    expect(find('cuadrícula')).toContain('bionodulo.snapToGrid');
    expect(find('alignment')).toContain('bionodulo.snapToGrid');
    expect(find('ollama')).toEqual(['bionodulo.llm.model']);
    expect(find('grid alignment')).toEqual(['bionodulo.snapToGrid']);
    // A section title alone matches no row.
    const inEnglish = (key: string) => String(lookup(en, key) ?? key);
    expect(rows.filter(row => settingMatches(row, 'appearance', inEnglish))).toEqual([]);
  });
});
