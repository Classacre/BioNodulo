import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page, Request, WebSocketRoute } from '@playwright/test';
import { catalog, defaultApi, expect, test, type ApiRoutes, type EditorHost } from '../fixtures';
import { expectInside, expectNoOverlap, expectTextNotClipped, look, resizeTo, settled, VIEWPORTS } from './look';
import { openedNodeIds } from '../templateNodeIds';

const PKG = 'UX-07';
const OUT = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));

/** A screenshot of a state at the current window size, for a person to look at. */
async function shoot(page: Page, state: string) {
  mkdirSync(OUT, { recursive: true });
  const size = page.viewportSize()!;
  await page.screenshot({ path: `${OUT}${state}-${size.width}x${size.height}.png` });
}

const smallCatalog = Object.fromEntries(['string_primitive', 'string_operations', 'debug', 'math'].map(id => [id, catalog[id]]));

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown>; ui?: Record<string, unknown> }
interface TemplateEdge { id: string; from: { node: string; output: string }; to: { node: string; input: string } }

const workflowOf = (name: string, nodes: TemplateNode[], edges: TemplateEdge[]) => ({
  version: '2.0', app: 'bionodulo', name, description: '', groups: [], nodes, edges,
});
const str = (id: string, x: number, y: number, value = 'hello'): TemplateNode => ({ id, type: 'string_primitive', position: [x, y], params: { value } });
const upper = (id: string, x: number, y: number): TemplateNode => ({
  id, type: 'string_operations', position: [x, y], params: { operation: 'upper' }, ui: { promotedInputs: ['string'] },
});
const dbg = (id: string, x: number, y: number): TemplateNode => ({ id, type: 'debug', position: [x, y], params: {} });
const intoUpper = (from: string, to: string): TemplateEdge => ({ id: `${from}-${to}`, from: { node: from, output: 'value' }, to: { node: to, input: 'string' } });
const intoDebug = (from: string, to: string, output = 'result'): TemplateEdge => ({ id: `${from}-${to}`, from: { node: from, output }, to: { node: to, input: 'value' } });

// String -> String Operations -> Debug, and a second String below.
const chain = workflowOf('Chain', [str('src', 0, 0), upper('up', 360, 0), dbg('out', 720, 0), str('other', 0, 380, 'second')], [
  intoUpper('src', 'up'), intoDebug('up', 'out'),
]);

// Three loose nodes in a ragged diagonal, for align and distribute.
const loose = workflowOf('Loose', [str('a', 0, 0), str('b', 300, 260), str('c', 1100, 120), str('d', 360, 620)], []);

// The 160-node graph of the hands-on session that Arrange stretched into one
// strip: 40 chains String -> Debug -> Debug and 40 single Math nodes.
const big = (() => {
  const nodes: TemplateNode[] = [];
  const edges: TemplateEdge[] = [];
  for (let i = 0; i < 40; i += 1) {
    nodes.push(str(`s${i}`, 0, i * 200, `chain ${i}`), dbg(`d${i}`, 290, i * 200), dbg(`e${i}`, 580, i * 200));
    edges.push(intoDebug(`s${i}`, `d${i}`, 'value'), intoDebug(`d${i}`, `e${i}`, 'value'));
  }
  for (let i = 0; i < 40; i += 1) {
    nodes.push({ id: `m${i}`, type: 'math', position: [870, i * 200], params: { operation: 'add', a: 0, b: 1 } });
  }
  return workflowOf('Big', nodes, edges);
})();

// Unlinked nodes: Debug's input takes anything, so its free port is the
// neutral grey; String Operations has free outputs in several type colours.
const lone = workflowOf('Lone', [dbg('lone', 0, 0), upper('ops', 320, 0)], []);

// One node near each corner of the canvas once the workflow is framed.
const corners = workflowOf('Corners', [str('tl', 0, 0), str('tr', 1500, 0), str('bl', 0, 900), str('br', 1500, 900)], []);

const TEMPLATES = { chain, loose, big, lone, corners } as const;
type TemplateId = keyof typeof TEMPLATES;

const ready = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
  required_packages: [], env_id: 'env', env_ready: true, execution_ready: true, installable: true,
  errors: [], has_issues: false, summary: 'Ready.',
};

const routes: ApiRoutes = {
  '/object_info': smallCatalog,
  '/manager/resolve': ready,
  '/workflow_templates': {
    templates: Object.entries(TEMPLATES).map(([id, workflow]) => ({
      id, name: workflow.name, filename: `${id}.json`, description: '', category: 'Testing', tags: [], tools: [],
      node_count: workflow.nodes.length,
    })),
  },
  ...Object.fromEntries(Object.entries(TEMPLATES).map(([id, workflow]) => [`/workflow_templates/${id}.json`, workflow])),
};

type Ids = Record<string, string>;

/**
 * Opens a template through its link; a template's nodes get fresh ids ending
 * in their index, mapped back here. A large one opens on part of it, and only
 * the nodes in view are drawn.
 */
async function openTemplate(editorHost: EditorHost, page: Page, id: TemplateId): Promise<Ids> {
  editorHost.api(routes);
  await editorHost.open(`/?template=${id}`);
  const workflow = TEMPLATES[id];
  if (workflow.nodes.length > 80) await expect(page.locator('.react-flow__node').first()).toBeVisible();
  else await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  return openedNodeIds(page, workflow.nodes);
}

const pane = (page: Page) => page.locator('.react-flow__pane');
const nodes = (page: Page) => page.locator('.react-flow__node');
const edges = (page: Page) => page.locator('.react-flow__edge');
const selected = (page: Page) => page.locator('.react-flow__node.selected');
const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const header = (page: Page, id: string) => node(page, id).locator('.bio-node-header');
const toolbar = (page: Page) => page.getByRole('toolbar', { name: 'Selection' });
const contextMenu = (page: Page) => page.getByRole('menu').first();
const zoomOf = async (page: Page) => Number((await page.locator('.react-flow__viewport')
  .evaluate(el => (el as HTMLElement).style.transform)).match(/scale\(([\d.]+)\)/)?.[1]);

async function boxOf(locator: Locator) {
  const box = await locator.boundingBox();
  expect(box, `${locator} has no box`).not.toBeNull();
  return box!;
}

/** The middle of a node's header, where a click selects it and a drag moves it. */
async function grip(page: Page, id: string) {
  const box = await boxOf(header(page, id));
  return { x: Math.round(box.x + box.width / 2), y: Math.round(box.y + box.height / 2) };
}

/** Clicks a node on its header (a double-click there would rename it). */
async function clickNode(page: Page, id: string, modifiers: Array<'Control' | 'Shift'> = []) {
  const at = await grip(page, id);
  await page.mouse.move(at.x, at.y);
  for (const key of modifiers) await page.keyboard.down(key);
  await page.mouse.down();
  await page.mouse.up();
  for (const key of modifiers) await page.keyboard.up(key);
}

// A click on a node that is part of a larger selection keeps that selection
// (so it can be dragged as a whole); a click on empty canvas clears it first.
async function selectNodes(page: Page, ids: string[]) {
  await clickEmpty(page);
  await clickNode(page, ids[0]);
  for (const id of ids.slice(1)) await clickNode(page, id, ['Shift']);
  await expect(selected(page)).toHaveCount(ids.length);
}

/** An empty spot of the canvas, as a share of the pane. */
async function spot(page: Page, fx: number, fy: number) {
  const box = await boxOf(pane(page));
  return { x: Math.round(box.x + box.width * fx), y: Math.round(box.y + box.height * fy) };
}

async function clickEmpty(page: Page) {
  const at = await spot(page, 0.97, 0.03);
  await page.mouse.click(at.x, at.y);
}

/**
 * A copy pasted with the pointer at `pointer` (page pixels), where no node is
 * in the way, has its top-left there when it fits there whole: in the free
 * canvas (above the status island), 8 flow units in from its edges and clear
 * of the minimap and the zoom buttons (by the 6 px a reveal counts as under
 * them). Else it lies whole there all the same, moved in from the pointer, and
 * no further from it than its own size.
 */
async function expectPastedAt(page: Page, pointer: { x: number; y: number }, copy: Locator) {
  const zoom = await zoomOf(page);
  const area = await boxOf(pane(page));
  const islandBox = await page.locator('.island').boundingBox();
  const bottom = islandBox ? islandBox.y - 12 : area.y + area.height;
  const boxes = await copy.evaluateAll(els => els.map(el => {
    const { left, top, right, bottom: end } = el.getBoundingClientRect();
    return { left, top, right, end };
  }));
  const left = Math.min(...boxes.map(b => b.left));
  const top = Math.min(...boxes.map(b => b.top));
  const width = Math.max(...boxes.map(b => b.right)) - left;
  const height = Math.max(...boxes.map(b => b.end)) - top;
  const margin = 8 * zoom;
  const overlays: Array<{ x: number; y: number; width: number; height: number }> = [];
  for (const overlay of ['.react-flow__minimap', '.react-flow__controls']) {
    const box = await page.locator(overlay).boundingBox();
    if (box) overlays.push(box);
  }
  const clear = (x: number, y: number) => overlays.every(o => x + width + margin + 6 <= o.x || x >= o.x + o.width + margin + 6
    || y + height + margin + 6 <= o.y || y >= o.y + o.height + margin + 6);
  const fits = pointer.x >= area.x + margin && pointer.x + width <= area.x + area.width - margin
    && pointer.y >= area.y + margin && pointer.y + height <= bottom - margin && clear(pointer.x, pointer.y);
  if (fits) {
    expect(Math.abs(left - pointer.x), `left ${left} vs ${pointer.x}`).toBeLessThanOrEqual(2);
    expect(Math.abs(top - pointer.y), `top ${top} vs ${pointer.y}`).toBeLessThanOrEqual(2);
  } else {
    expect(left, 'moved in, not out').toBeLessThanOrEqual(pointer.x + 2);
    expect(top, 'moved in, not out').toBeLessThanOrEqual(pointer.y + 2);
    expect(Math.hypot(pointer.x - left, pointer.y - top), 'no further than it must').toBeLessThanOrEqual(width + height);
    expect(left + width).toBeLessThanOrEqual(area.x + area.width - margin + 2);
    expect(top + height).toBeLessThanOrEqual(bottom - margin + 2);
  }
  for (const one of await copy.all()) {
    await expectInside(one, pane(page));
    for (const overlay of ['.react-flow__minimap', '.react-flow__controls']) {
      if (await page.locator(overlay).count()) await expectNoOverlap(one, page.locator(overlay));
    }
  }
}

/** Drags with the mouse in steps, as a hand does. */
async function drag(page: Page, from: { x: number; y: number }, to: { x: number; y: number }, during?: () => Promise<void>) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 8, from.y + 4, { steps: 2 });
  await page.mouse.move(to.x, to.y, { steps: 10 });
  if (during) await during();
  await page.mouse.up();
}

test.describe('copy, paste and duplicate', () => {
  test.beforeEach(async ({ context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  });

  test('Ctrl+A selects nodes and no text; Ctrl+C, Ctrl+V pastes at the pointer with links, selected, one undo step; Ctrl+Shift+V links it from outside', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await clickEmpty(page);

    await page.keyboard.press('Control+a');
    await expect(selected(page)).toHaveCount(4);
    expect(await page.evaluate(() => window.getSelection()?.toString() ?? '')).toBe('');

    await selectNodes(page, [ids.up, ids.out]);
    await page.keyboard.press('Control+c');
    // Right of everything and below Debug: free for the copy, which does not fit there whole.
    const target = await spot(page, 0.86, 0.6);
    await page.mouse.move(target.x, target.y);
    await page.keyboard.press('Control+v');

    await expect(nodes(page)).toHaveCount(6);
    await expect(edges(page)).toHaveCount(3);
    const pasted = selected(page);
    await expect(pasted).toHaveCount(2);
    for (const id of await pasted.evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''))) {
      expect(Object.values(ids)).not.toContain(id);
      expect(id).toMatch(/^(string_operations|debug)_[0-9a-f]{8}$/);
    }
    // At the pointer, moved in as far as it must to lie whole in sight.
    await expectPastedAt(page, target, pasted);

    await page.keyboard.press('Control+z');
    await expect(nodes(page)).toHaveCount(4);
    await expect(edges(page)).toHaveCount(2);

    // The copy was fed by String; Paste with links feeds the new copy from it too.
    await page.mouse.move(target.x, target.y);
    await page.keyboard.press('Control+Shift+v');
    await expect(nodes(page)).toHaveCount(6);
    await expect(edges(page)).toHaveCount(4);
    const fromSource = page.locator(`.react-flow__edge[aria-label^="${ids.src} → "]`);
    await expect(fromSource).toHaveCount(2);
  });

  test('a second paste at the same point lands beside the first; Ctrl+D duplicates the selection with its links', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await selectNodes(page, [ids.src, ids.up]);
    await page.keyboard.press('Control+d');
    await expect(nodes(page)).toHaveCount(6);
    await expect(edges(page)).toHaveCount(3);
    await expect(selected(page)).toHaveCount(2);
    const copies = await selected(page).evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
    expect(copies.some(id => id === ids.src || id === ids.up)).toBe(false);
    for (const copy of copies) await expectNoOverlap(node(page, copy), node(page, ids.src));
    await page.keyboard.press('Control+z');
    await expect(nodes(page)).toHaveCount(4);

    await selectNodes(page, [ids.other]);
    await page.keyboard.press('Control+c');
    const target = await spot(page, 0.5, 0.75);
    await page.mouse.move(target.x, target.y);
    await page.keyboard.press('Control+v');
    await expect(nodes(page)).toHaveCount(5);
    const first = (await selected(page).getAttribute('data-id'))!;
    await page.keyboard.press('Control+v');
    await expect(nodes(page)).toHaveCount(6);
    const second = (await selected(page).getAttribute('data-id'))!;
    // The second paste at the same point goes next to the first, not on it.
    expect(second).not.toBe(first);
    await expectNoOverlap(node(page, second), node(page, first));
  });

  test('a paste keeps the view: one at the pointer near the bottom-right corner is moved in to lie whole in sight, clear of the overlays', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await page.locator('.react-flow__controls-zoomout').click();
    await settled(page);
    const zoom = await zoomOf(page);
    expect(zoom).toBeLessThan(1);
    const camera = () => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
    await selectNodes(page, [ids.other]);
    await page.keyboard.press('Control+c');

    // At the pointer, with room for the copy: nothing moves.
    const before = await camera();
    const inView = await spot(page, 0.45, 0.3);
    await page.mouse.move(inView.x, inView.y);
    await page.keyboard.press('Control+v');
    await expect(nodes(page)).toHaveCount(5);
    await settled(page);
    expect(await camera()).toBe(before);
    await expectInside(selected(page), pane(page));

    // At the pointer near the bottom-right corner, where the copy would hang out of the canvas:
    // it is moved in, whole in sight and clear of the minimap and the zoom buttons, and the view stays.
    const corner = await spot(page, 0.97, 0.97);
    await page.mouse.move(corner.x, corner.y);
    await page.keyboard.press('Control+v');
    await expect(nodes(page)).toHaveCount(6);
    await settled(page, { quietFrames: 6 });
    expect(await camera()).toBe(before);
    expect(await zoomOf(page)).toBeCloseTo(zoom, 5);
    await expectInside(selected(page), pane(page));
    for (const overlay of ['.react-flow__minimap', '.react-flow__controls']) {
      if (await page.locator(overlay).count()) await expectNoOverlap(selected(page), page.locator(overlay));
    }
  });

  test('a copy made in one tab pastes in another', async ({ editorHost, page, context }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await selectNodes(page, [ids.src, ids.up]);
    await page.keyboard.press('Control+c');

    const other = await context.newPage();
    const table: ApiRoutes = { ...defaultApi, ...routes };
    await other.route(url => url.pathname.startsWith('/api/'), async route => {
      const reply = table[new URL(route.request().url()).pathname.slice('/api'.length)] ?? {};
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(reply) });
    });
    await other.routeWebSocket(url => url.pathname.startsWith('/ws'), () => {});
    await other.goto('/', { waitUntil: 'domcontentloaded' });
    await other.locator('#bn-boot').waitFor({ state: 'detached' });
    await expect(other.locator('.react-flow__pane')).toBeVisible();
    // The new tab opens the workflows this browser keeps; the paste adds to what it shows.
    await other.waitForTimeout(500);
    const before = { nodes: await other.locator('.react-flow__node').count(), edges: await other.locator('.react-flow__edge').count() };
    const target = await spot(other, 0.4, 0.4);
    await other.mouse.move(target.x, target.y);
    await other.keyboard.press('Control+v');
    await expect(other.locator('.react-flow__node')).toHaveCount(before.nodes + 2);
    await expect(other.locator('.react-flow__edge')).toHaveCount(before.edges + 1);
    await expect(other.locator('.react-flow__node.selected')).toHaveCount(2);
    await other.close();
  });

  test('Alt+drag leaves a copy where the node was and moves the node', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await selectNodes(page, [ids.other]);
    const before = await boxOf(node(page, ids.other));
    const from = await grip(page, ids.other);
    await page.keyboard.down('Alt');
    await drag(page, from, { x: from.x + 240, y: from.y });
    await page.keyboard.up('Alt');

    await expect(nodes(page)).toHaveCount(5);
    const after = await boxOf(node(page, ids.other));
    expect(after.x - before.x).toBeGreaterThan(150);
    const copy = page.locator(`.react-flow__node[data-id^="string_primitive_"]:not([data-id="${ids.other}"]):not([data-id="${ids.src}"])`);
    await expect(copy).toHaveCount(1);
    const left = await boxOf(copy);
    expect(Math.abs(left.x - before.x)).toBeLessThanOrEqual(2);
    expect(Math.abs(left.y - before.y)).toBeLessThanOrEqual(2);
    await page.keyboard.press('Control+z');
    await expect(nodes(page)).toHaveCount(4);
  });
});

test.describe('the selection toolbar', () => {
  test('one toolbar for one node, several nodes and a group, hidden while dragging, the same commands as the menu', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await expect(toolbar(page)).toHaveCount(0);

    await clickNode(page, ids.up);
    await expect(toolbar(page)).toHaveCount(1);
    const names = await toolbar(page).getByRole('button').evaluateAll(els => els.map(el => el.getAttribute('aria-label')));
    expect(names).toEqual(['Run node', 'Rename', 'Duplicate', 'Collapse', 'Bypass', 'Delete', 'Inspector', 'More']);
    for (const button of await toolbar(page).getByRole('button').all()) {
      await expect(button.locator('svg')).toHaveCount(1);
      await expect(button).toHaveAttribute('title', /.+/);
    }
    await expect(toolbar(page).getByRole('button', { name: 'Duplicate' })).toHaveAttribute('title', 'Duplicate (Ctrl+D)');
    await expect(toolbar(page).getByRole('button', { name: 'Bypass' })).toHaveAttribute('title', 'Bypass (Ctrl+B)');
    await expect(toolbar(page).getByRole('button', { name: 'Rename' })).toHaveAttribute('title', 'Rename (F2)');
    // Centred above the node, clear of its header.
    const bar = await boxOf(toolbar(page));
    const box = await boxOf(node(page, ids.up));
    expect(bar.y + bar.height).toBeLessThanOrEqual(box.y);
    expect(Math.abs((bar.x + bar.width / 2) - (box.x + box.width / 2))).toBeLessThanOrEqual(2);
    await expectNoOverlap(toolbar(page), header(page, ids.up));
    await look(page, PKG, '1-one-node-toolbar');

    // The right-click menu has the same commands with the same shortcuts.
    await header(page, ids.up).click({ button: 'right', position: { x: 12, y: 10 } });
    for (const [name, shortcut] of [['Rename', 'F2'], ['Duplicate', 'Ctrl+D'], ['Bypass', 'Ctrl+B'], ['Mute', 'Ctrl+M'], ['Delete', 'Delete']]) {
      const row = contextMenu(page).locator('[role="menuitem"], [role="menuitemcheckbox"]')
        .filter({ has: page.locator('.bio-context-item-label', { hasText: new RegExp(`^${name}$`) }) });
      await expect(row).toHaveCount(1);
      await expect(row.locator('.bio-context-item-hint')).toHaveText(shortcut);
    }
    await page.keyboard.press('Escape');

    // Hidden while the node is dragged.
    const from = await grip(page, ids.up);
    await drag(page, from, { x: from.x + 40, y: from.y + 60 }, async () => {
      await expect(toolbar(page)).toHaveCount(0);
    });
    await expect(toolbar(page)).toHaveCount(1);

    await selectNodes(page, [ids.src, ids.up, ids.out]);
    await expect(toolbar(page)).toHaveCount(1);
    expect(await toolbar(page).getByRole('button').evaluateAll(els => els.map(el => el.getAttribute('aria-label'))))
      .toEqual(['Run selected nodes', 'Duplicate', 'Group selection', 'Align', 'Bypass', 'Delete', 'More']);

    await page.keyboard.press('Control+g');
    const title = page.getByRole('textbox', { name: 'Title' });
    await expect(title).toBeFocused();
    await page.keyboard.type('Reads');
    await page.keyboard.press('Enter');
    await expect(page.locator('.bio-group-node-label')).toHaveText('Reads');
    const label = await boxOf(page.locator('.bio-group-node-label'));
    await page.mouse.click(label.x + label.width + 30, label.y + 6);
    await expect(page.locator('.react-flow__node-group')).toHaveClass(/selected/);
    await expect(toolbar(page)).toHaveCount(1);
    // The frame turns selected a render before the toolbar learns of it, so the buttons are read until they settle.
    await expect.poll(() => toolbar(page).getByRole('button').evaluateAll(els => els.map(el => el.getAttribute('aria-label'))))
      .toEqual(['Rename', 'Ungroup', 'Delete frame', 'More']);
    await expect(toolbar(page).getByLabel('Change colour')).toHaveAttribute('type', 'color');
    await expect(page.locator('[role="toolbar"]')).toHaveCount(1);
  });

  test('Align left gives three nodes one x and Distribute evens the gaps; the Align menu stays inside the canvas', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'loose');
    await selectNodes(page, [ids.a, ids.b, ids.c, ids.d]);
    await toolbar(page).getByRole('button', { name: 'Align' }).click();
    const menu = page.getByRole('menu', { name: 'Align' });
    await expect(menu).toBeVisible();
    await expectInside(menu, page.locator('.workflow-canvas-host'));
    await look(page, PKG, '2-four-nodes-align-menu');
    await page.keyboard.press('Escape');

    await selectNodes(page, [ids.a, ids.b, ids.c]);
    await toolbar(page).getByRole('button', { name: 'Align' }).click();
    await menu.getByRole('menuitem', { name: /^Align left/ }).click();
    const xs = async (list: string[]) => Promise.all(list.map(async id => Math.round((await boxOf(node(page, id))).x)));
    await expect.poll(async () => new Set(await xs([ids.a, ids.b, ids.c])).size).toBe(1);
    await page.keyboard.press('Control+z');

    await toolbar(page).getByRole('button', { name: 'Align' }).click();
    await menu.getByRole('menuitem', { name: /^Distribute horizontally/ }).click();
    await expect.poll(async () => {
      const boxes = await Promise.all([ids.a, ids.b, ids.c].map(id => boxOf(node(page, id))));
      boxes.sort((p, q) => p.x - q.x);
      return Math.round(Math.abs((boxes[1].x - boxes[0].x - boxes[0].width) - (boxes[2].x - boxes[1].x - boxes[1].width)));
    }).toBeLessThanOrEqual(1);
  });
});

/** The editor's socket, so a test decides when each run event arrives. */
function socketControl(editorHost: EditorHost) {
  let socket: WebSocketRoute | null = null;
  editorHost.beforeLoad(page => page.routeWebSocket(url => url.pathname.startsWith('/ws'), ws => { socket = ws; }));
  return {
    send(frames: Array<{ type: string; data: Record<string, unknown> }>) {
      if (!socket) throw new Error('the editor has not opened its socket');
      for (const frame of frames) socket.send(JSON.stringify(frame));
    },
  };
}

test.describe('mute, bypass and pin', () => {
  test('Ctrl+B and Ctrl+M act on the selection; muted and bypassed look different and show no finished mark after a run', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    let workflowId: string | null = null;
    editorHost.api({
      '/runs': (request: Request) => {
        if (request.method() !== 'POST') return {};
        workflowId = (request.postDataJSON() as { workflow_id?: string | null }).workflow_id ?? null;
        return { run_id: 'r-flags', status: 'queued', name: 'Chain', workflow_name: 'Chain' };
      },
    });
    const ids = await openTemplate(editorHost, page, 'chain');

    await selectNodes(page, [ids.up, ids.out]);
    await page.keyboard.press('Control+b');
    await expect(node(page, ids.up).locator('.bio-node')).toHaveClass(/bypassed/);
    await expect(node(page, ids.out).locator('.bio-node')).toHaveClass(/bypassed/);
    await selectNodes(page, [ids.out]);
    await page.keyboard.press('Control+m');
    await expect(node(page, ids.out).locator('.bio-node')).toHaveClass(/muted/);
    await expect(node(page, ids.out).locator('.bio-node')).not.toHaveClass(/bypassed/);
    await expect(node(page, ids.out).getByText('Muted', { exact: true })).toBeVisible();
    await expect(node(page, ids.up).getByText('Bypassed', { exact: true })).toBeVisible();
    const look1 = await node(page, ids.out).locator('.bio-node').evaluate(el => getComputedStyle(el).filter);
    const look2 = await node(page, ids.up).locator('.bio-node').evaluate(el => [getComputedStyle(el).borderTopStyle, getComputedStyle(el).borderTopColor]);
    expect(look1).toContain('grayscale');
    expect(look2).toEqual(['dashed', 'rgb(124, 58, 237)']);
    await clickEmpty(page);

    editorHost.api({
      '/runs/r-flags': () => ({ run_id: 'r-flags', workflow_id: workflowId, status: 'completed', execution_plan: [ids.src, ids.up, ids.out],
        node_statuses: [
          { node_id: ids.src, status: 'completed' }, { node_id: ids.up, status: 'bypassed' }, { node_id: ids.out, status: 'muted' },
        ] }),
    });
    await page.locator('button.run-split-main').click();
    await expect.poll(() => workflowId).not.toBeNull();
    socket.send([
      { type: 'queue_submit', data: { run_id: 'r-flags', status: 'pending' } },
      { type: 'queue_start', data: { run_id: 'r-flags' } },
      { type: 'node_start', data: { run_id: 'r-flags', node_id: ids.src, node_type: 'string_primitive', progress: '1/1' } },
      { type: 'node_complete', data: { run_id: 'r-flags', node_id: ids.src, outputs: { value: 'hello' } } },
      { type: 'node_bypass', data: { run_id: 'r-flags', node_id: ids.up, outputs: { result: 'hello' }, passed: { result: 'string' }, inactive_outputs: ['length', 'matched'] } },
      { type: 'node_skip', data: { run_id: 'r-flags', node_id: ids.out, reason: 'muted' } },
      { type: 'queue_finish', data: { run_id: 'r-flags', status: 'completed' } },
    ]);
    await expect(node(page, ids.src).getByRole('img', { name: 'Finished' })).toBeVisible();
    for (const id of [ids.up, ids.out]) {
      await expect(node(page, id).locator('.node-run-badge')).toHaveCount(0);
      await expect(node(page, id).locator('.bio-node')).toHaveAttribute('data-status', '');
    }
    await look(page, PKG, '3-muted-bypassed-normal-after-run');
  });

  test('a pinned node cannot be dragged or resized and shows a lock', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await header(page, ids.other).click({ button: 'right', position: { x: 12, y: 10 } });
    await contextMenu(page).getByRole('menuitemcheckbox', { name: /^Pin \(lock position\)/ }).click();
    const lock = node(page, ids.other).getByRole('img', { name: /^Pinned/ });
    await expect(lock).toBeVisible();
    await expect(lock.locator('svg')).toHaveCount(1);

    await clickNode(page, ids.other);
    await expect(node(page, ids.other)).toHaveClass(/selected/);
    await expect(node(page, ids.other).locator('.react-flow__resize-control')).toHaveCount(0);
    const before = await boxOf(node(page, ids.other));
    const from = await grip(page, ids.other);
    await drag(page, from, { x: from.x + 200, y: from.y + 120 });
    const after = await boxOf(node(page, ids.other));
    expect([Math.round(after.x), Math.round(after.y)]).toEqual([Math.round(before.x), Math.round(before.y)]);
    await expect(nodes(page)).toHaveCount(4);
    await look(page, PKG, '4-pinned-node');

    await page.keyboard.press('Delete');
    await expect(page.getByText('Pinned nodes were kept').first()).toBeVisible();
    await expect(node(page, ids.other)).toHaveCount(1);
  });
});

test.describe('rename and groups', () => {
  test('a double-click on a title or F2 edits it in place; Enter keeps the new title and Escape the old one', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await node(page, ids.up).locator('.bio-node-title').dblclick();
    const field = node(page, ids.up).getByRole('textbox', { name: 'Title' });
    await expect(field).toBeFocused();
    expect(await field.evaluate(el => {
      const input = el as HTMLInputElement;
      return input.selectionStart === 0 && input.selectionEnd === input.value.length;
    })).toBe(true);
    await expectInside(field, header(page, ids.up));
    await expectTextNotClipped(field);
    await look(page, PKG, '5-title-being-edited');
    await page.keyboard.type('Shout');
    await page.keyboard.press('Enter');
    await expect(node(page, ids.up).locator('.bio-node-title')).toHaveText('Shout');

    await clickNode(page, ids.up);
    await page.keyboard.press('F2');
    await expect(field).toBeFocused();
    await page.keyboard.type('Never kept');
    await page.keyboard.press('Escape');
    await expect(node(page, ids.up).locator('.bio-node-title')).toHaveText('Shout');
    await expect(page.locator('.react-flow__node')).toHaveCount(4);
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });

  test('Delete on a frame keeps its nodes; Delete frame and contents removes them; the label sits inside the frame', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await selectNodes(page, [ids.src, ids.up]);
    await page.keyboard.press('Control+g');
    await page.keyboard.press('Enter');
    const frame = page.locator('.react-flow__node-group');
    await expect(frame).toHaveCount(1);
    await expectInside(page.locator('.bio-group-node-label'), frame);
    for (const id of [ids.src, ids.up]) await expectInside(node(page, id), frame);
    await clickEmpty(page);
    await look(page, PKG, '6-group-frame');

    const label = await boxOf(page.locator('.bio-group-node-label'));
    await page.mouse.click(label.x + label.width + 30, label.y + 6);
    await expect(toolbar(page).getByRole('button', { name: 'Delete frame' })).toBeVisible();
    await page.keyboard.press('Delete');
    await expect(frame).toHaveCount(0);
    await expect(nodes(page)).toHaveCount(4);
    await page.keyboard.press('Control+z');
    await expect(frame).toHaveCount(1);

    const back = await boxOf(page.locator('.bio-group-node-label'));
    await page.mouse.click(back.x + back.width + 30, back.y + 6, { button: 'right' });
    await contextMenu(page).getByRole('menuitem', { name: /^Delete frame and contents/ }).click();
    await expect(frame).toHaveCount(0);
    await expect(nodes(page)).toHaveCount(2);
  });
});

test.describe('arrange, palette and snippets', () => {
  test('Arrange packs 40 chains and 40 single nodes into a block and frames it clear of the overlays, filling the free canvas, at both window sizes', async ({ editorHost, page }) => {
    await openTemplate(editorHost, page, 'big');
    // Arranged at each window size, as the block takes the shape of the canvas.
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await page.keyboard.press('Control+K');
      const palette = page.getByRole('dialog', { name: 'Command palette' });
      await palette.getByRole('textbox', { name: 'Search commands' }).fill('arrange nodes');
      await palette.getByRole('option', { name: /^Arrange nodes/ }).first().click();
      // The fit after the arrange animates; every node is in view at its end.
      await page.waitForTimeout(1_000);
      await settled(page);
      await expect(nodes(page)).toHaveCount(160);
      const boxes = await nodes(page).evaluateAll(els => els.map(el => {
        const node = el as HTMLElement;
        const match = /translate\(([-\d.]+)px, ?([-\d.]+)px\)/.exec(node.style.transform);
        return { x: Number(match?.[1]), y: Number(match?.[2]), width: node.offsetWidth, height: node.offsetHeight };
      }));
      const width = Math.max(...boxes.map(b => b.x + b.width)) - Math.min(...boxes.map(b => b.x));
      const height = Math.max(...boxes.map(b => b.y + b.height)) - Math.min(...boxes.map(b => b.y));
      expect(width / height).toBeGreaterThan(0.5);
      expect(width / height).toBeLessThan(3);
      // Every node in view, and none under the zoom buttons, the minimap or the status island.
      const view = await pane(page).evaluate(el => {
        const rect = (target: Element) => {
          const { left, top, right, bottom } = target.getBoundingClientRect();
          return { left, top, right, bottom };
        };
        const overlays = Object.fromEntries(['.react-flow__controls', '.react-flow__minimap', '.island'].map(selector => {
          const found = document.querySelector(selector);
          return [selector, found ? rect(found) : null];
        }));
        const shown = Array.from(document.querySelectorAll('.react-flow__node'), node => ({ id: node.getAttribute('data-id'), ...rect(node) }));
        return { canvas: rect(el), overlays, shown };
      });
      const { canvas } = view;
      const outside = view.shown.filter(b => b.left < canvas.left - 0.5 || b.top < canvas.top - 0.5
        || b.right > canvas.right + 0.5 || b.bottom > canvas.bottom + 0.5).map(b => b.id);
      expect(outside, 'nodes out of view').toEqual([]);
      for (const [selector, overlay] of Object.entries(view.overlays)) {
        expect(overlay, `${selector} is shown`).not.toBeNull();
        const under = view.shown.filter(b => b.left < overlay!.right && overlay!.left < b.right
          && b.top < overlay!.bottom && overlay!.top < b.bottom).map(b => b.id);
        expect(under, `nodes under ${selector}`).toEqual([]);
      }
      // The block fills the canvas left above the status island and between
      // any panels over a side, in the direction that limits it. A fit keeps
      // a twenty-second of the canvas free on each side, so at most about 91 %
      // is possible; the rest of the margin is for clearing the corners.
      const free = await pane(page).evaluate(el => {
        const canvas = el.getBoundingClientRect();
        const style = getComputedStyle(el);
        const inset = (name: string) => Math.max(0, parseFloat(style.getPropertyValue(name)) || 0);
        const island = document.querySelector('.island')?.getBoundingClientRect();
        const top = canvas.top;
        const bottom = island && island.height > 0 ? Math.min(canvas.bottom, island.top) : canvas.bottom;
        return { width: canvas.width - inset('--left-panel-inset') - inset('--right-panel-inset'), height: bottom - top };
      });
      const zoom = await zoomOf(page);
      const shown = { width: width * zoom, height: height * zoom };
      const share = Math.max(shown.width / free.width, shown.height / free.height);
      expect(share, `the block fills ${(share * 100).toFixed(1)} % of the free canvas`).toBeGreaterThanOrEqual(0.85);
      await shoot(page, '7-160-nodes-after-arrange');
    }
  });

  test('a locked view neither zooms nor pans; Fit says it is locked and offers Unlock', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    const camera = () => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
    await page.keyboard.press('Control+K');
    const palette = page.getByRole('dialog', { name: 'Command palette' });
    await palette.getByRole('textbox', { name: 'Search commands' }).fill('viewport lock');
    await palette.getByRole('option', { name: /^Viewport lock/ }).first().click();
    const before = await camera();

    const at = await spot(page, 0.5, 0.85);
    await page.mouse.move(at.x, at.y);
    await page.keyboard.down('Control');
    await page.mouse.wheel(0, -400);
    await page.keyboard.up('Control');
    await page.mouse.wheel(0, 300);
    await drag(page, at, { x: at.x + 150, y: at.y - 80 });
    await page.mouse.down({ button: 'middle' });
    await page.mouse.move(at.x - 120, at.y - 60, { steps: 6 });
    await page.mouse.up({ button: 'middle' });
    // React Flow pans on its own while a node or a selection box is held at
    // the canvas edge; a locked view stays put.
    const hold = () => page.waitForTimeout(500);
    const edge = await spot(page, 0.995, 0.5);
    await drag(page, await grip(page, ids.out), edge, hold);
    await drag(page, at, await spot(page, 0.5, 0.995), hold);
    await page.waitForTimeout(300);
    expect(await camera()).toBe(before);

    await page.keyboard.press('Shift+1');
    const toast = page.locator('.island > .island-peek');
    await expect(toast.locator('.island-peek-title')).toContainText('The view is locked');
    expect(await camera()).toBe(before);
    await toast.getByRole('button', { name: 'Unlock' }).click();
    await page.keyboard.press('Shift+1');
    await expect.poll(camera).not.toBe(before);
  });

  test('the palette lists the editing commands and the saved snippets; Insert snippet is a searchable list', async ({ editorHost, page, context }) => {
    await context.addInitScript(() => {
      localStorage.setItem('bionodulo.workflowSnippets', JSON.stringify([{
        id: 'snippet_qc', name: 'Upper-case QC', createdAt: 1, nodes: [
          { id: 'q1', type: 'string_primitive', position: [0, 0], params: { value: 'qc' } },
          { id: 'q2', type: 'debug', position: [360, 0], params: {} },
        ],
        edges: [{ id: 'q', from: { node: 'q1', output: 'value' }, to: { node: 'q2', input: 'value' } }],
      }]));
    });
    await openTemplate(editorHost, page, 'chain');
    const palette = page.getByRole('dialog', { name: 'Command palette' });
    const search = palette.getByRole('textbox', { name: 'Search commands' });
    await page.keyboard.press('Control+K');
    for (const [query, title] of [
      ['select all', 'Select all'], ['copy', 'Copy'], ['paste', 'Paste'], ['duplicate', 'Duplicate'],
      ['align left', 'Align left'], ['distribute', 'Distribute horizontally'], ['upper-case', 'Upper-case QC'],
    ]) {
      await search.fill(query);
      await expect(palette.locator('.bn-ui-command-label', { hasText: new RegExp(`^${title}$`) }).first()).toBeVisible();
    }
    await search.fill('insert snippet');
    await palette.getByRole('option', { name: /^Insert snippet/ }).first().click();
    const snippets = palette.getByRole('textbox', { name: 'Search commands' });
    await expect(snippets).toHaveAttribute('placeholder', 'Search snippets...');
    await expect(palette.getByRole('option')).toHaveCount(1);
    await snippets.fill('qc');
    await page.keyboard.press('Enter');
    await expect(palette).toHaveCount(0);
    await expect(nodes(page)).toHaveCount(6);
    await expect(edges(page)).toHaveCount(3);
    await expect(selected(page)).toHaveCount(2);
    await expect(page.getByRole('dialog')).toHaveCount(0);
  });
});

/** Clicks a link halfway along its path. */
async function clickLink(page: Page, link: Locator) {
  const at = await link.locator('path.react-flow__edge-path').evaluate(element => {
    const path = element as SVGPathElement;
    const mid = path.getPointAtLength(path.getTotalLength() / 2);
    const m = path.getScreenCTM()!;
    return { x: mid.x * m.a + mid.y * m.c + m.e, y: mid.x * m.b + mid.y * m.d + m.f };
  });
  await page.mouse.click(at.x, at.y);
}

/** Selects the frame alone, by a click on its header beside the title. */
async function clickFrame(page: Page) {
  const label = await boxOf(page.locator('.bio-group-node-label'));
  await page.mouse.click(label.x + label.width + 30, label.y + 6);
  await expect(page.locator('.react-flow__node-group')).toHaveClass(/selected/);
}

/** Groups the nodes into a frame with the default name. */
async function frameAround(page: Page, ids: string[]) {
  await selectNodes(page, ids);
  await page.keyboard.press('Control+g');
  await page.keyboard.press('Enter');
  await expect(page.locator('.react-flow__node-group')).toHaveCount(1);
}

/**
 * Drags the frame by its header and says how far it went (the helper lines may
 * snap it a few pixels to another node's edge).
 */
async function dragFrame(page: Page, dx: number): Promise<number> {
  const frame = page.locator('.react-flow__node-group');
  const before = await boxOf(frame);
  const label = await boxOf(page.locator('.bio-group-node-label'));
  const from = { x: Math.round(label.x + label.width + 30), y: Math.round(label.y + 6) };
  await drag(page, from, { x: from.x + dx, y: from.y });
  await expect.poll(async () => Math.abs((await boxOf(frame)).x - before.x)).toBeGreaterThan(Math.abs(dx) / 2);
  return (await boxOf(frame)).x - before.x;
}

/** Waits until an animated fit has ended. */
async function cameraAtRest(page: Page) {
  // A fit starts a few frames after its key (React Flow queues it behind a
  // render and a frame); on a busy machine 120 ms can pass before it moves.
  await settled(page, { quietFrames: 8 });
  const camera = () => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);
  await expect.poll(async () => {
    const before = await camera();
    await page.waitForTimeout(120);
    return before === await camera();
  }).toBe(true);
}

const typeCount = (page: Page, type: string) => page.locator(`.react-flow__node[data-id^="${type}_"]`).count();

test.describe('cut, frames and menus act on what they name', () => {
  test.beforeEach(async ({ context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  });

  test('Ctrl+X takes the selected nodes and their link away and Ctrl+V brings them back once, at the pointer', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await selectNodes(page, [ids.up, ids.out]);
    await page.keyboard.press('Control+x');
    await expect(nodes(page)).toHaveCount(2);
    await expect(edges(page)).toHaveCount(0);

    const target = await spot(page, 0.6, 0.55);
    await page.mouse.move(target.x, target.y);
    await page.keyboard.press('Control+v');
    await expect(nodes(page)).toHaveCount(4);
    await expect(edges(page)).toHaveCount(1);
    expect([await typeCount(page, 'string_operations'), await typeCount(page, 'debug')]).toEqual([1, 1]);
    await expectPastedAt(page, target, selected(page));
  });

  test('a frame cut by its header goes with its nodes, and the paste brings frame and nodes back once', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await frameAround(page, [ids.src, ids.up]);
    await clickFrame(page);

    await page.keyboard.press('Control+x');
    await expect(page.locator('.react-flow__node-group')).toHaveCount(0);
    await expect(nodes(page)).toHaveCount(2);

    const target = await spot(page, 0.3, 0.55);
    await page.mouse.move(target.x, target.y);
    await page.keyboard.press('Control+v');
    const frame = page.locator('.react-flow__node-group');
    await expect(frame).toHaveCount(1);
    await expect(nodes(page)).toHaveCount(5);
    expect([await typeCount(page, 'string_primitive'), await typeCount(page, 'string_operations')]).toEqual([2, 1]);
    for (const id of await selected(page).evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''))) {
      if (!id.startsWith('group_')) await expectInside(node(page, id), frame);
    }
    await clickEmpty(page);
    await look(page, PKG, '8-frame-cut-and-pasted');
  });

  test('a node dropped mostly on a frame joins it and the frame grows to hold it; dropped off it leaves; Undo puts it back', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await frameAround(page, [ids.src, ids.up]);
    await clickEmpty(page);
    const frame = page.locator('.react-flow__node-group');
    const before = await boxOf(frame);
    const other = await boxOf(node(page, ids.other));
    const src = await boxOf(node(page, ids.src));
    // Below String, its top edge at least 60 % of its height above the frame's
    // bottom edge: more than half of it on the frame, the rest below it.
    const top = Math.min(src.y + src.height + 12, before.y + before.height - other.height * 0.6);
    const from = await grip(page, ids.other);
    await drag(page, from, { x: from.x, y: Math.round(from.y + top - other.y) });

    await expect.poll(async () => (await boxOf(frame)).height).toBeGreaterThan(before.height);
    await expectInside(node(page, ids.other), frame);
    await clickEmpty(page);
    await look(page, PKG, '9-node-dropped-into-frame');
    // In the frame: it moves with it.
    const inFrame = await boxOf(node(page, ids.other));
    const moved = await dragFrame(page, 160);
    expect(Math.abs((await boxOf(node(page, ids.other))).x - inFrame.x - moved)).toBeLessThanOrEqual(1);

    const out = await grip(page, ids.other);
    const below = await boxOf(frame);
    await drag(page, out, { x: out.x, y: Math.round(below.y + below.height + 140) });
    const outside = await boxOf(node(page, ids.other));
    await dragFrame(page, -160);
    expect(Math.abs((await boxOf(node(page, ids.other))).x - outside.x)).toBeLessThanOrEqual(1);

    // Undo the frame's move and the drop: the node is back in the frame.
    await page.keyboard.press('Control+z');
    await page.keyboard.press('Control+z');
    await expectInside(node(page, ids.other), frame);
  });

  test('the copy an Alt+drag leaves of a node in a frame is in the frame', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await frameAround(page, [ids.src, ids.up]);
    await selectNodes(page, [ids.src]);
    const from = await grip(page, ids.src);
    const frameBox = await boxOf(page.locator('.react-flow__node-group'));
    await page.keyboard.down('Alt');
    await drag(page, from, { x: from.x, y: Math.round(frameBox.y + frameBox.height + 200) });
    await page.keyboard.up('Alt');
    await expect(nodes(page)).toHaveCount(6);

    const copy = page.locator(`.react-flow__node[data-id^="string_primitive_"]:not([data-id="${ids.src}"]):not([data-id="${ids.other}"])`);
    await expect(copy).toHaveCount(1);
    const left = await boxOf(copy);
    const moved = await dragFrame(page, 120);
    expect(Math.abs((await boxOf(copy)).x - left.x - moved)).toBeLessThanOrEqual(1);
  });

  test('a right-click on a node outside the selection selects it alone, and its Delete leaves the link selected before', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    const link = page.locator(`.react-flow__edge[aria-label="${ids.src} → ${ids.up}"]`);
    await clickLink(page, link);
    await expect(link).toHaveClass(/selected/);

    await header(page, ids.other).click({ button: 'right', position: { x: 12, y: 10 } });
    await expect(link).not.toHaveClass(/selected/);
    await expect(selected(page)).toHaveCount(1);
    await expect(node(page, ids.other)).toHaveClass(/selected/);
    await contextMenu(page).getByRole('menuitem', { name: /^Delete/ }).click();

    await expect(nodes(page)).toHaveCount(3);
    await expect(edges(page)).toHaveCount(2);
    await expect(link).toHaveCount(1);
  });

  test('Ctrl+C copies the selected nodes after a line in the console was selected, and Ctrl+X cuts them', async ({ editorHost, page }) => {
    const ids = await openTemplate(editorHost, page, 'chain');
    await page.keyboard.press('Control+Backquote');
    const line = page.locator('.bottom-console .console-empty');
    await expect(line).toBeVisible();
    await page.keyboard.press('Shift+1');
    await cameraAtRest(page);
    // Selected with the mouse, as a person copies an error from the log.
    await line.click({ clickCount: 3 });
    expect((await page.evaluate(() => window.getSelection()?.toString() ?? '')).trim()).not.toBe('');

    await clickNode(page, ids.up);
    await clickNode(page, ids.out, ['Shift']);
    await page.keyboard.press('Control+c');
    const target = await spot(page, 0.5, 0.15);
    await page.mouse.move(target.x, target.y);
    await page.keyboard.press('Control+v');
    await expect(nodes(page)).toHaveCount(6);

    await line.click({ clickCount: 3 });
    await selectNodes(page, [ids.up, ids.out]);
    await page.keyboard.press('Control+x');
    await expect(nodes(page)).toHaveCount(4);
    await expect(node(page, ids.up)).toHaveCount(0);
  });

  for (const palette of ['light', 'dark'] as const) {
    test(`a free port's ring stands out 3:1 from the node it sits on (${palette} palette)`, async ({ editorHost, page }) => {
      editorHost.beforeLoad(p => p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette));
      const ids = await openTemplate(editorHost, page, 'lone');
      const port = node(page, ids.lone).locator('.react-flow__handle[data-port="in:value"]');
      await expect(port).not.toHaveClass(/connected/);
      const ratio = await port.evaluate(element => {
        const rgb = (color: string) => (color.match(/[\d.]+/g) ?? []).slice(0, 3).map(Number);
        const luminance = (color: string) => {
          const [r, g, b] = rgb(color).map(value => {
            const c = value / 255;
            return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
          });
          return 0.2126 * r + 0.7152 * g + 0.0722 * b;
        };
        const ring = luminance(getComputedStyle(element).borderTopColor);
        const body = luminance(getComputedStyle(element.closest('.bio-node')!).backgroundColor);
        return (Math.max(ring, body) + 0.05) / (Math.min(ring, body) + 0.05);
      });
      expect(ratio).toBeGreaterThanOrEqual(3);
      await page.keyboard.press('Control+0');
      await look(page, PKG, `10-free-port-ring-${palette}`);
    });
  }
});

test.describe('popovers on the canvas', () => {
  test('the comment and the log popover of a node in each corner lie wholly inside the canvas, beside their node, at 1024 x 700', async ({ editorHost, page }) => {
    await resizeTo(page, { width: 1024, height: 700 });
    const ids = await openTemplate(editorHost, page, 'corners');
    await settled(page);
    const canvas = page.locator('.workflow-canvas-host');
    for (const name of ['tl', 'tr', 'bl', 'br']) {
      for (const [item, popover] of [['Add comment', '.collab-comment-popover'], ['View logs', '.node-logs-popover']] as const) {
        await header(page, ids[name]).click({ button: 'right', position: { x: 12, y: 10 } });
        await contextMenu(page).getByRole('menuitem', { name: item }).click();
        const shown = page.locator(popover);
        await expect(shown).toBeVisible();
        await settled(page);
        await expectInside(shown, canvas);
        await expectNoOverlap(shown, node(page, ids[name]));
        await shown.getByRole('button', { name: 'Close', exact: true }).click();
        await expect(shown).toHaveCount(0);
      }
    }
  });
});
