import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterAll, describe, expect, it } from 'vitest';
import { checkPlacement, lint, loadEnglish, scanSource } from '../../scripts/i18n-lint.mjs';

const dir = mkdtempSync(join(tmpdir(), 'i18n-lint-'));
afterAll(() => rmSync(dir, { recursive: true, force: true }));

function scan(source: string) {
  const file = join(dir, `case-${Math.random().toString(36).slice(2)}.tsx`);
  writeFileSync(file, source);
  return scanSource([file]);
}

describe('i18n lint', () => {
  it('collects static keys from t() calls, branches and *Key properties', () => {
    const result = scan(`
      t('panels.compute');
      i18n.t(ok ? 'common.ok' : 'common.cancel', { count: 2 });
      const item = { labelKey: 'shortcuts.actions.save', storageKey: 'bionodulo.recent' };
      const node = <Trans i18nKey="help.title" />;
    `);
    expect(result.staticKeys.map(entry => entry.key)).toEqual([
      'panels.compute', 'common.ok', 'common.cancel', 'shortcuts.actions.save', 'bionodulo.recent', 'help.title',
    ]);
  });

  it('flags inline English but not a fallback computed from data', () => {
    const result = scan(`
      t('a.one', { defaultValue: 'Hello' });
      t('a.two', 'Hello');
      t('a.three', { defaultValue: \`Run \${id}\` });
      t(palette.descriptionKey, { defaultValue: palette.description });
      t(item.groupLabelKey, { defaultValue: item.groupLabel ?? '' });
    `);
    expect(result.inlineDefaults.map(entry => entry.why)).toEqual([
      'defaultValue option', 'string second argument', 'defaultValue option',
    ]);
  });

  it('checks tRef.current() and translate() like t()', () => {
    const result = scan(`
      tRef.current('a.b', 'Hello');
      translate('a.b', 'Hello');
      tRef.current('c.d');
      translate('e.f', { count: 2 });
      other.current('g.h', 'Hello');
    `);
    expect(result.inlineDefaults.map(entry => entry.why)).toEqual([
      'string second argument', 'string second argument',
    ]);
    expect(result.staticKeys.map(entry => entry.key)).toEqual(['a.b', 'a.b', 'c.d', 'e.f']);
  });

  it('treats the heads of template-literal keys as dynamic prefixes', () => {
    const result = scan("t(`console.status.${status}`); const head = 'collab.role.';");
    expect([...result.prefixes].sort()).toEqual(['collab.role.', 'console.status.']);
  });

  // This case reads every source file and both locales of the editor: about
  // eight seconds here, where the other cases are a hundredth of that. Its own
  // limit, well above the file's, guards against a scan that never ends rather
  // than measuring how busy the machine is, which is what made it time out once
  // while another suite had the computer.
  it('finds no problem in the shipped locales and source', () => {
    const { problems, unused } = lint();
    expect(problems).toEqual({
      onlyInEn: [], onlyInEs: [], legacyPlural: [], missing: [], inlineDefaults: [],
      startUpUsesPart: [], partOnStartUp: [], partImports: [], startUpKeyOnlyLate: [], partLayout: [],
    });
    expect(unused).toEqual([]);
  }, 120_000);
});

// A small editor: main.tsx draws Shell at start-up and loads Panel (with Rows) and Other on first use.
describe('where English strings live', () => {
  const START_UP = `const en = { shell: { title: 'Editor' }, panel: { open: 'Open the panel' }, common: { close: 'Close' } };
export default en;
`;
  const PANEL_PART = `import { addSurfaceStrings } from '../../surfaceStrings';
export default addSurfaceStrings({ panel: { heading: 'Panel', rows_one: '{{count}} row', rows_other: '{{count}} rows', kinds: { a: 'Kind A' } } });
`;
  const CLEAN = {
    'main.tsx': "import Shell from './Shell';\nconst Panel = lazy(() => import('./Panel'));\nconst Other = lazy(() => import('./Other'));\n",
    'Shell.tsx': "export default function Shell() { return t('shell.title') + t('panel.open'); }\n",
    'Panel.tsx': "import './locales/en-surfaces/panel';\nimport Rows from './Rows';\nexport default () => t('panel.heading') + t('common.close');\n",
    'Rows.tsx': "import './locales/en-surfaces/panel';\nexport default ({ count }) => t('panel.rows', { count });\n",
    'Other.tsx': "import './locales/en-surfaces/panel';\nexport default ({ kind }) => t(`panel.kinds.${kind}`);\n",
  };

  function project(files: Record<string, string>, parts: Record<string, string> = { 'panel.ts': PANEL_PART }) {
    const root = mkdtempSync(join(dir, 'project-'));
    mkdirSync(join(root, 'locales', 'en-surfaces'), { recursive: true });
    writeFileSync(join(root, 'locales', 'en.ts'), START_UP);
    for (const [name, text] of Object.entries(parts)) writeFileSync(join(root, 'locales', 'en-surfaces', name), text);
    for (const [name, text] of Object.entries(files)) writeFileSync(join(root, name), text);
    const english = loadEnglish(join(root, 'locales'));
    const { modules } = scanSource(Object.keys(files).map(name => join(root, name)));
    const result = checkPlacement(english, modules, { roots: [join(root, 'main.tsx')], relativeTo: root });
    return { english, result };
  }

  it('accepts start-up keys in en.ts and surface keys in the part each module that shows them imports', () => {
    const { english, result } = project(CLEAN);
    expect(english.problems).toEqual([]);
    expect([...english.all.keys()].sort()).toEqual([
      'common.close', 'panel.heading', 'panel.kinds.a', 'panel.open', 'panel.rows_one', 'panel.rows_other', 'shell.title',
    ]);
    expect(result.startUpUsesPart).toEqual([]);
    expect(result.partOnStartUp).toEqual([]);
    expect(result.partImports).toEqual([]);
    expect(result.startUpKeyOnlyLate).toEqual([]);
  });

  it('flags start-up code that uses a surface key, as a call or as data', () => {
    const { result } = project({
      ...CLEAN,
      'Shell.tsx': "import { rows } from './labels';\nexport default () => t('shell.title') + t('panel.open') + t(rows);\n",
      'labels.ts': "export const rows = 'panel.rows';\nexport const headingKey = 'panel.heading';\n",
    });
    expect(result.startUpUsesPart).toEqual([
      'labels.ts  panel.rows_one (en-surfaces/panel.ts)',
      'labels.ts  panel.rows_other (en-surfaces/panel.ts)',
      'labels.ts  panel.heading (en-surfaces/panel.ts)',
    ]);
  });

  it('flags a part imported on the start-up path, but not through a type-only import', () => {
    const typeOnly = project({ ...CLEAN, 'Shell.tsx': `import type { Row } from './Panel';\n${CLEAN['Shell.tsx']}` });
    expect(typeOnly.result.partOnStartUp).toEqual([]);
    const { result } = project({ ...CLEAN, 'Shell.tsx': `import Panel from './Panel';\n${CLEAN['Shell.tsx']}` });
    expect(result.partOnStartUp).toEqual(['Panel.tsx imports en-surfaces/panel.ts', 'Rows.tsx imports en-surfaces/panel.ts']);
  });

  it('flags a module that uses a part it does not import, even when the module loading it does, and an unused import', () => {
    const { result } = project({
      ...CLEAN,
      'Rows.tsx': "export default ({ count }) => t('panel.rows', { count });\n",
      'Other.tsx': "import './locales/en-surfaces/panel';\nexport default () => t('common.close');\n",
    });
    expect(result.partImports).toEqual([
      'Other.tsx imports en-surfaces/panel.ts but uses none of its keys',
      'Rows.tsx uses panel.rows_one but does not import en-surfaces/panel.ts',
    ]);
  });

  it('flags an en.ts key that only surfaces loaded on first use show, except shared groups', () => {
    const { result } = project({ ...CLEAN, 'Shell.tsx': "export default () => t('shell.title');\n" });
    // Nobody shows panel.open now, and common is shared: nothing has to move.
    expect(result.startUpKeyOnlyLate).toEqual([]);
    const moved = project({
      ...CLEAN,
      'Shell.tsx': "export default () => t('shell.title');\n",
      'Panel.tsx': `${CLEAN['Panel.tsx']}export const open = () => t('panel.open');\n`,
    });
    expect(moved.result.startUpKeyOnlyLate).toEqual(['panel.open (shown by Panel.tsx): move it to en-surfaces/panel.ts']);
  });

  it('flags a part that holds another group and a key defined twice', () => {
    const { english } = project(CLEAN, {
      'panel.ts': PANEL_PART,
      'shell.ts': "import { addSurfaceStrings } from '../../surfaceStrings';\nexport default addSurfaceStrings({ shell: { title: 'Again' }, panel: { heading: 'Again' } });\n",
    });
    expect(english.problems).toEqual([
      'en-surfaces/shell.ts must hold the group shell only; it holds shell, panel',
      'shell.title is defined in en.ts and en-surfaces/shell.ts',
      'panel.heading is defined in en-surfaces/panel.ts and en-surfaces/shell.ts',
    ]);
  });
});
