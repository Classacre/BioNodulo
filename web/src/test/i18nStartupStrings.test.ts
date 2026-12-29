// The English strings are split: locales/en.ts ships with the entry, and the
// strings of surfaces that load on first use come with those surfaces. A string
// the shell or a start-up surface needs that lives in a late part would show as
// its key. This renders the whole editor with only the start-up strings, opens
// the surfaces that belong to the start-up path (application menu and its
// submenus, Help, the rail's More menu, the command palette with every command,
// Quick Add, the canvas menus) and fails on any key i18next cannot find or any
// text that looks like a key. The palette and Quick Add draw their waiting
// search boxes from those strings; the searches bring their own and are checked
// once they are there. Then a part is loaded the way a surface loads it.
//
// One editor serves every case here, so the surfaces are visited in the order
// a person meets them and each group of them is a case of its own with its own
// limit. Hence '@testing-library/react/pure': the plain entry unmounts what was
// rendered after every case, and the editor is rendered once, in a hook.
import { createElement } from 'react';
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react/pure';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { buildMenuItems } from '../components/canvas/canvasMenus';
import type { MenuItem } from '../components/ui/Menu';
import { getCommandContext } from '../commands/context';
import { commandDescription, commandTitle, executeCommand, listCommands } from '../commands/registry';
import { openQuickAdd } from '../features/canvasInput/quickAdd';
import { loadNodeSearches } from '../features/nodeSearch/searchesOnFirstUse';
import i18n from '../i18n';
import en from '../i18n/locales/en';
import rawMetadata from '../../../bionodulo/nodes/node_metadata.json';

vi.mock('../api/events', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/events')>()),
  connectEvents: vi.fn(),
  closeEvents: vi.fn(),
}));

// The searches of the palette and Quick Add stay on their way until they are let in.
const searches = vi.hoisted(() => {
  let arrive = () => {};
  const file = new Promise<void>(resolve => { arrive = resolve; });
  return { file, arrive };
});
vi.mock('../features/nodeSearch/nodeSearches', async importOriginal => {
  await searches.file;
  return importOriginal();
});

// Compiling and loading the editor takes most of this file's time and belongs
// to no assertion, so it waits in a hook with a limit of its own. A waitFor or
// findBy inside a case waits for an event, never for time to pass.
const LOAD_MS = 240_000;
configure({ asyncUtilTimeout: 30_000 });

// A few real catalogue entries, so node rows, categories and ports are drawn.
const catalog = Object.fromEntries(Object.entries(rawMetadata as Record<string, unknown>).slice(0, 40));

const replies: Record<string, unknown> = {
  '/api/config': { editorMode: false },
  '/api/settings': {},
  '/api/host_status': { ready: true, checks: {}, missing_required: [], missing_optional: [], message: 'ready' },
  '/api/object_info': catalog,
  '/api/workflow/validate': { valid: true, errors: [], warnings: [] },
  '/api/registry/nodes': { schema_version: 1, total: 34248 },
  '/api/queue': { pending: [], running: null },
  '/api/history': { history: [] },
  '/api/workflow_templates': { templates: [], count: 0 },
};

const startUpKeys = new Set<string>();
(function collect(tree: object, prefix: string) {
  for (const [key, value] of Object.entries(tree)) {
    if (typeof value === 'string') startUpKeys.add(`${prefix}${key}`);
    else collect(value as object, `${prefix}${key}.`);
  }
})(en, '');

// Text such as "toolAtlas.title": a known group, a dot and a camel-case name.
const groups = Object.keys(en).join('|');
const KEY_TEXT = new RegExp(`\\b(?:${groups}|[a-z]+[A-Z]\\w*)\\.[a-z]\\w*(?:\\.\\w+)*\\b`);

const missing: string[] = [];
const onMissing = (_languages: readonly string[], _namespace: string, key: string) => missing.push(key);

function keyLikeTexts(): string[] {
  const texts = new Set<string>();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const text = node.textContent ?? '';
    if (KEY_TEXT.test(text)) texts.add(text.trim());
  }
  for (const element of document.body.querySelectorAll('[aria-label], [title], [placeholder]')) {
    for (const name of ['aria-label', 'title', 'placeholder']) {
      const value = element.getAttribute(name);
      if (value && KEY_TEXT.test(value)) texts.add(`${name}=${value}`);
    }
  }
  return [...texts];
}

function expectNoKeys(where: string) {
  expect({ where, missing: [...new Set(missing)] }).toEqual({ where, missing: [] });
  expect({ where, texts: keyLikeTexts() }).toEqual({ where, texts: [] });
}

/** The English keys i18next holds that en.ts does not: any means a surface part was loaded. */
function onlyStartUpStrings(): string[] {
  const extra: string[] = [];
  (function walk(tree: object, prefix: string) {
    for (const [key, value] of Object.entries(tree)) {
      if (typeof value === 'string') {
        if (!startUpKeys.has(`${prefix}${key}`)) extra.push(`${prefix}${key}`);
      } else walk(value as object, `${prefix}${key}.`);
    }
  })(i18n.getResourceBundle('en', 'translation') as object, '');
  return extra;
}

const settle = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 30)); });
const actEnvironment = globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean };

// One editor serves every case, but the global afterEach clears localStorage
// between them, so the language the editor started in is set again for each:
// a component that began to read it late would otherwise fail a later case as
// if the product were at fault.
beforeEach(() => localStorage.setItem('bionodulo.language', 'en'));

beforeAll(async () => {
  Element.prototype.scrollIntoView = vi.fn();
  localStorage.setItem('bionodulo.language', 'en');
  // The plain entry of testing-library sets this per call; the pure one leaves
  // it to the file, and React warns about every update made without it.
  actEnvironment.IS_REACT_ACT_ENVIRONMENT = true;
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input instanceof Request ? input.url : input), 'http://localhost').pathname;
    const body = replies[path] ?? {};
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  await i18n.changeLanguage('en');
  i18n.options.saveMissing = true;
  i18n.on('missingKey', onMissing);
});

beforeAll(async () => {
  const { default: App } = await import('../App');
  render(createElement(App));
  await waitFor(() => expect(document.querySelector('nav.left-rail')).not.toBeNull(), { timeout: LOAD_MS });
  await waitFor(() => expect(document.querySelector('.react-flow__pane')).not.toBeNull(), { timeout: LOAD_MS });
  await settle();
}, LOAD_MS);

afterAll(() => {
  i18n.off('missingKey', onMissing);
  i18n.options.saveMissing = false;
  cleanup();
  actEnvironment.IS_REACT_ACT_ENVIRONMENT = false;
  vi.unstubAllGlobals();
});

describe('the editor with only the start-up strings', () => {
  it('draws the shell without a key', () => {
    expectNoKeys('shell');
  });

  it('draws the application menu and each of its submenus without a key', async () => {
    const appMenuButton = document.querySelector<HTMLElement>('.app-menu-button')!;
    fireEvent.click(appMenuButton);
    const appMenu = await screen.findByRole('menu', { name: en.appMenu.label });
    const parents = within(appMenu).getAllByRole('menuitem').filter(item => item.getAttribute('aria-haspopup') === 'menu');
    expect(parents.length).toBeGreaterThan(0);
    for (const parent of parents) {
      fireEvent.mouseEnter(parent.parentElement!);
      await settle();
      expect(parent).toHaveAttribute('aria-expanded', 'true');
      expectNoKeys(`application menu > ${parent.textContent}`);
      fireEvent.mouseLeave(parent.parentElement!);
    }
    expectNoKeys('application menu');
    fireEvent.click(appMenuButton);
    await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
  });

  it('draws Help and the rail\'s More menu without a key', async () => {
    for (const trigger of [
      screen.getByRole('button', { name: en.helpMenu.label }),
      document.querySelector<HTMLElement>('[data-rail-more]')!,
    ]) {
      fireEvent.click(trigger);
      await screen.findByRole('menu');
      expectNoKeys(`menu of ${trigger.getAttribute('aria-label')}`);
      fireEvent.click(trigger);
      await waitFor(() => expect(screen.queryByRole('menu')).toBeNull());
    }
  });

  it('draws the command palette and Quick Add while the searches are on their way', async () => {
    await act(async () => { await executeCommand('commandPalette.open'); });
    expect(await screen.findByRole('dialog')).toHaveAccessibleName(en.commandPalette.title);
    expect(screen.getByRole('textbox', { name: en.commandPalette.searchLabel })).toHaveFocus();
    expectNoKeys('command palette, waiting');
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

    // The command opens nothing here: the canvas has no size in jsdom.
    act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 40, y: 40 } }));
    expect(document.querySelector('.quick-add')).not.toBeNull();
    expectNoKeys('Quick Add, waiting');
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await settle();
  });

  it('names every canvas menu row and every command without a key, and has loaded no surface part', () => {
    // The canvas menus (drawn from data; React Flow does not raise the pane's
    // context menu in jsdom): every target, one node and several, groups open and collapsed.
    const at = { x: 0, y: 0 };
    const step = { id: 'n1', type: Object.keys(catalog)[0], position: [0, 0] as [number, number], params: {} };
    const group = { id: 'g1', type: 'group', position: [0, 0] as [number, number], params: {} };
    const labels = (items: MenuItem[]): string[] => items.flatMap(item => [item.label ?? '', ...labels(item.children ?? [])]);
    const menus = [
      buildMenuItems({ kind: 'pane', at }, { node: undefined, selectionSize: 0, canComment: true, t: i18n.t }),
      buildMenuItems({ kind: 'edge', edgeId: 'e1', at }, { node: undefined, selectionSize: 0, canComment: true, t: i18n.t }),
      ...[1, 3].map(selectionSize => buildMenuItems({ kind: 'node', nodeId: 'n1', at }, { node: step, selectionSize, canComment: true, t: i18n.t })),
      ...[false, true].map(collapsed => buildMenuItems(
        { kind: 'group', nodeId: 'g1', at },
        { node: { ...group, ui: { collapsed } }, selectionSize: 1, canComment: true, t: i18n.t },
      )),
    ].flatMap(labels).filter(Boolean);
    expect(menus.length).toBeGreaterThan(5);
    expect({ where: 'canvas menus', missing }).toEqual({ where: 'canvas menus', missing: [] });
    expect(menus.filter(label => KEY_TEXT.test(label))).toEqual([]);

    // The palette lists every command by name and description, beyond the rows it draws.
    const context = getCommandContext();
    const names = listCommands().flatMap(command => [
      commandTitle(command, i18n.t), commandDescription(command, i18n.t, context) ?? '',
    ]);
    expect(names.length).toBeGreaterThan(100);
    expect({ where: 'commands', missing }).toEqual({ where: 'commands', missing: [] });
    expect(names.filter(name => KEY_TEXT.test(name))).toEqual([]);

    // Nothing above loaded a surface part: the checks ran on the start-up strings alone.
    expect(onlyStartUpStrings()).toEqual([]);
  });

  it('draws the palette and Quick Add with the searches that have arrived', async () => {
    // The searches bring the strings only they show.
    await act(async () => {
      searches.arrive();
      await loadNodeSearches();
    });
    await act(async () => { await executeCommand('commandPalette.open'); });
    expect(await screen.findAllByRole('option')).not.toHaveLength(0);
    fireEvent.change(screen.getByRole('textbox', { name: en.commandPalette.searchLabel }), { target: { value: Object.keys(catalog)[0] } });
    await settle();
    expectNoKeys('command palette');
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    act(() => openQuickAdd({ flow: { x: 0, y: 0 }, screen: { x: 40, y: 40 } }));
    expect(document.querySelector('.quick-add-footer')).not.toBeNull();
    await settle();
    expectNoKeys('Quick Add');
  });

  it('adds a surface part to its group when the surface loads, keeping the start-up strings of that group', async () => {
    expect(i18n.exists('collab.cloudCollabOn')).toBe(false);
    const { default: part } = await import('../i18n/locales/en-surfaces/collab');
    expect(i18n.t('collab.cloudCollabOn')).toBe(part.collab.cloudCollabOn);
    expect(i18n.t('collab.badgeJoin')).toBe(en.collab.badgeJoin);
  });
});
