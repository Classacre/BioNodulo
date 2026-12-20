import { mkdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectInside, expectNoOverlap, resizeTo, settled, VIEWPORTS } from './look';

const PKG = 'UX-09b';
const OUT = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));
const WIDE = VIEWPORTS[0];
const NARROW = VIEWPORTS[1];
/** The smallest window the desktop app allows. */
const SMALLEST = { width: 800, height: 600 } as const;

async function shoot(page: Page, state: string) {
  mkdirSync(OUT, { recursive: true });
  const size = page.viewportSize()!;
  await page.screenshot({ path: `${OUT}${state}-${size.width}x${size.height}.png` });
}

/** Two frames: one for the resize observers, one for what they re-render. */
async function settle(page: Page) {
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
}

const smallCatalog = Object.fromEntries(['string_primitive', 'string_operations', 'debug'].map(id => [id, catalog[id]]));

// Two rows of String -> String Operations -> Debug: wide and tall enough that
// a fit has to choose where the corners of the canvas go.
const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Shell', description: '', groups: [],
  nodes: [0, 1, 2].flatMap(row => [
    { id: `s${row}`, type: 'string_primitive', position: [0, row * 420], params: { value: `row ${row}` } },
    { id: `u${row}`, type: 'string_operations', position: [420, row * 420], params: { operation: 'upper' } },
    { id: `d${row}`, type: 'debug', position: [840, row * 420], params: {} },
  ]),
  edges: [0, 1, 2].flatMap(row => [
    { id: `a${row}`, from: { node: `s${row}`, output: 'value' }, to: { node: `u${row}`, input: 'string' } },
    { id: `b${row}`, from: { node: `u${row}`, output: 'result' }, to: { node: `d${row}`, input: 'value' } },
  ]),
};

const ready = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
  required_packages: [], env_id: 'env', env_ready: true, execution_ready: true, installable: true,
  errors: [], has_issues: false, summary: 'Ready.',
};

// The gallery's FASTQ QC Pipeline: fitted, it is wider than what Runs leaves of the canvas.
const fastqTemplate = JSON.parse(readFileSync(new URL('../../../templates/fastq_qc_pipeline.json', import.meta.url), 'utf8'));
const fastqCatalog = Object.fromEntries((fastqTemplate.nodes as Array<{ type: string }>).map(({ type }) => [type, catalog[type]]));

async function openWorkflow(editorHost: EditorHost, page: Page, path = '/?template=shell') {
  const fastq = path === '/?template=fastq_qc_pipeline';
  editorHost.api({
    '/object_info': fastq ? fastqCatalog : smallCatalog,
    '/manager/resolve': ready,
    '/workflow_templates': {
      templates: [{
        id: 'shell', name: 'Shell', filename: 'shell.json', description: '', category: 'Testing', tags: [], tools: [],
        node_count: workflow.nodes.length,
      }, {
        id: 'fastq_qc_pipeline', name: 'FASTQ QC Pipeline', filename: 'fastq_qc_pipeline.json', description: '',
        category: 'Quality Control', tags: [], tools: [], node_count: fastqTemplate.nodes.length,
      }],
    },
    '/workflow_templates/shell.json': workflow,
    '/workflow_templates/fastq_qc_pipeline.json': fastqTemplate,
  });
  await editorHost.open(path);
  await expect(nodes(page)).toHaveCount(fastq ? fastqTemplate.nodes.length : workflow.nodes.length);
}

const nodes = (page: Page) => page.locator('.react-flow__node');
const shell = (page: Page) => page.locator('.app-shell');
const canvas = (page: Page) => page.locator('.main-canvas');
const leftPanel = (page: Page) => page.locator('.rail-panel-wrap.docked-left');
const rightDock = (page: Page) => page.locator('.right-dock');
const consolePanel = (page: Page) => page.locator('.bottom-console');
const island = (page: Page) => page.locator('.island');
const minimap = (page: Page) => page.locator('.react-flow__minimap');
const controls = (page: Page) => page.locator('.react-flow__controls');
const rail = (page: Page) => page.locator('nav.left-rail');
const railButton = (page: Page, name: RegExp) => rail(page).getByRole('button', { name });
const menuButton = (page: Page) => page.getByRole('button', { name: 'Menu', exact: true });
const appMenu = (page: Page) => page.getByRole('menu', { name: 'Menu', exact: true });
const runsButton = (page: Page) => page.locator('.topbar .runs-button');
const aiButton = (page: Page) => page.locator('.topbar .btn-ai');

async function boxOf(locator: Locator) {
  const box = await locator.boundingBox();
  expect(box, `${locator} has no box`).not.toBeNull();
  return box!;
}

type Box = { x: number; y: number; width: number; height: number };
const roundBox = ({ x, y, width, height }: Box) => [x, y, width, height].map(Math.round);

/** React Flow's margin around the minimap (MINIMAP_MARGIN in src/features/layout/canvasOverlayRule.ts). */
const MINIMAP_MARGIN = 15;

/**
 * The boxes the minimap may take beside the right dock, in page pixels, from
 * measured boxes as the overlay rule computes them: its bottom and its top
 * corner left of the dock, and where it is drawn. Folded away it is only
 * invisible, so it still has its size.
 */
async function minimapCorners(page: Page) {
  // The element the overlay rule measures the canvas by.
  const area = await boxOf(page.locator('.workflow-canvas-host'));
  const dock = await boxOf(rightDock(page));
  const drawn: Box = await minimap(page).evaluate(el => {
    const { left, top, width, height } = el.getBoundingClientRect();
    return { x: left, y: top, width, height };
  });
  const x = dock.x - MINIMAP_MARGIN - drawn.width;
  return {
    drawn,
    bottom: { x, y: area.y + area.height - MINIMAP_MARGIN - drawn.height, width: drawn.width, height: drawn.height },
    top: { x, y: area.y + MINIMAP_MARGIN, width: drawn.width, height: drawn.height },
  };
}

/** The ids of the nodes that share a pixel with `area` (page pixels). */
async function nodesUnder(page: Page, area: Box): Promise<string[]> {
  return nodes(page).evaluateAll((els, a) => els.filter(el => {
    const r = el.getBoundingClientRect();
    return r.left < a.x + a.width && a.x < r.right && r.top < a.y + a.height && a.y < r.bottom;
  }).map(el => el.getAttribute('data-id') ?? ''), area);
}

/** Opens one of the five menus of the application menu and returns it. */
async function openMenu(page: Page, name: string): Promise<Locator> {
  if (!(await appMenu(page).isVisible())) await menuButton(page).click();
  await appMenu(page).getByRole('menuitem', { name, exact: true }).hover();
  const menu = page.getByRole('menu', { name, exact: true });
  await expect(menu).toBeVisible();
  return menu;
}

async function closeMenus(page: Page) {
  for (let presses = 0; presses < 4 && await page.getByRole('menu').count() > 0; presses += 1) await page.keyboard.press('Escape');
  await expect(page.getByRole('menu')).toHaveCount(0);
}

/** Every row and every shortcut of the menu is inside the window, and the shortcuts share a right edge. */
async function expectMenuInWindow(page: Page, menu: Locator) {
  const size = page.viewportSize()!;
  const box = await boxOf(menu);
  expect(box.x).toBeGreaterThanOrEqual(0);
  expect(box.y).toBeGreaterThanOrEqual(0);
  expect(box.x + box.width).toBeLessThanOrEqual(size.width);
  expect(box.y + box.height).toBeLessThanOrEqual(size.height);
  const hints = await menu.locator(':scope > .bio-context-row > button > .bio-context-item-hint').evaluateAll(
    els => els.map(el => Math.round(el.getBoundingClientRect().right)),
  );
  expect(new Set(hints).size, `shortcut right edges ${hints.join(', ')}`).toBeLessThanOrEqual(1);
}

async function selectedIds(page: Page): Promise<string[]> {
  return page.locator('.react-flow__node.selected').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
}

async function clickNodeHeader(page: Page, index: number, modifiers: Array<'Shift' | 'Control'> = []) {
  const box = await boxOf(nodes(page).nth(index).locator('.bio-node-header'));
  for (const key of modifiers) await page.keyboard.down(key);
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  for (const key of modifiers) await page.keyboard.up(key);
}

test.describe('application menu', () => {
  test('the logo opens File, Edit, View, Run and Help inside the window, with shortcuts in a column', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await menuButton(page).click();
      await expect(appMenu(page).getByRole('menuitem')).toHaveText(['File', 'Edit', 'View', 'Run', 'Help']);
      for (const name of ['File', 'Edit', 'View', 'Run', 'Help']) {
        const menu = await openMenu(page, name);
        await expectMenuInWindow(page, menu);
        await shoot(page, `1-menu-${name.toLowerCase()}`);
      }
      // Nothing to align with nothing selected: the submenu is greyed out and does not open.
      await expect(page.locator('.react-flow__node.selected')).toHaveCount(0);
      await expect((await openMenu(page, 'Edit')).getByRole('menuitem', { name: 'Align and distribute' })).toBeDisabled();
      await closeMenus(page);
      // Submenus stay in the window as well.
      await page.locator('.react-flow__pane').click({ position: { x: 4, y: 4 } });
      await page.keyboard.press('Control+a');
      await expect(page.locator('.react-flow__node.selected')).not.toHaveCount(0);
      const edit = await openMenu(page, 'Edit');
      await edit.getByRole('menuitem', { name: 'Align and distribute' }).hover();
      await expectMenuInWindow(page, page.getByRole('menu', { name: 'Align and distribute' }));
      await closeMenus(page);
      await page.locator('.react-flow__pane').click({ position: { x: 4, y: 4 } });
    }
  });

  test('every item runs its command and shows its shortcut; the palette-only features have a row', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);

    const run = await openMenu(page, 'Run');
    await expect(run.getByRole('menuitem', { name: 'Run workflow', exact: true }).locator('.bio-context-item-hint')).toHaveText('Ctrl+Enter');
    await expect(run.getByRole('menuitem', { name: 'Stop run' })).toBeDisabled();
    await run.getByRole('menuitem', { name: 'Run workflow doctor' }).click();
    await expect(page.getByRole('dialog', { name: /Workflow doctor/i })).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.getByRole('dialog')).toHaveCount(0);

    const edit = await openMenu(page, 'Edit');
    await expect(edit.getByRole('menuitem', { name: 'Bulk edit parameters (selection)...' })).toBeVisible();
    await expect(edit.getByRole('menuitem', { name: 'Insert snippet...' })).toBeVisible();
    await expect(edit.getByRole('menuitem', { name: 'Save selection as snippet' })).toBeVisible();
    await expect(edit.getByRole('menuitem', { name: 'Undo' }).locator('.bio-context-item-hint')).toHaveText('Ctrl+Z');

    const view = await openMenu(page, 'View');
    const minimapRow = view.getByRole('menuitemcheckbox', { name: 'Minimap' });
    await expect(minimapRow).toHaveAttribute('aria-checked', 'true');
    await expect(minimap(page)).toBeVisible();
    await minimapRow.click();
    await expect(minimap(page)).toHaveCount(0);
    await expect((await openMenu(page, 'View')).getByRole('menuitemcheckbox', { name: 'Minimap' })).toHaveAttribute('aria-checked', 'false');
    await closeMenus(page);

    const help = await openMenu(page, 'Help');
    await help.getByRole('menuitem', { name: 'Keyboard shortcuts' }).click();
    await expect(page.getByRole('dialog', { name: 'Keyboard shortcuts' })).toBeVisible();
  });

  test('copy, paste and align from the menu act on the canvas selection after the menu took the focus', async ({ editorHost, page, context }) => {
    await context.grantPermissions(['clipboard-read', 'clipboard-write']);
    await openWorkflow(editorHost, page);
    await clickNodeHeader(page, 0);
    const [copied] = await selectedIds(page);

    await (await openMenu(page, 'Edit')).getByRole('menuitem', { name: 'Copy', exact: true }).click();
    await (await openMenu(page, 'Edit')).getByRole('menuitem', { name: 'Paste', exact: true }).click();
    await expect(nodes(page)).toHaveCount(workflow.nodes.length + 1);
    const pasted = await selectedIds(page);
    expect(pasted).toHaveLength(1);
    expect(pasted[0]).not.toBe(copied);
    expect(pasted[0].startsWith('string_primitive_')).toBe(true);

    // Two nodes of different columns, aligned by their left edges.
    await page.keyboard.press('Control+z');
    await expect(nodes(page)).toHaveCount(workflow.nodes.length);
    await page.keyboard.press('Shift+1');
    await page.waitForTimeout(400);
    await clickNodeHeader(page, 0);
    await clickNodeHeader(page, 4, ['Shift']);
    expect(await selectedIds(page)).toHaveLength(2);
    const edit = await openMenu(page, 'Edit');
    await edit.getByRole('menuitem', { name: 'Align and distribute' }).hover();
    await page.getByRole('menu', { name: 'Align and distribute' }).getByRole('menuitem', { name: 'Align left' }).click();
    const lefts = await page.locator('.react-flow__node.selected').evaluateAll(els => els.map(el => Math.round(el.getBoundingClientRect().left)));
    expect(lefts).toHaveLength(2);
    expect(lefts[0]).toBe(lefts[1]);
  });

  test('the Theme submenu stays open while palettes are tried, and F10 reaches the menu from the keyboard', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    const view = await openMenu(page, 'View');
    await view.getByRole('menuitem', { name: 'Theme' }).hover();
    const theme = page.getByRole('menu', { name: 'Theme' });
    const before = await page.evaluate(() => getComputedStyle(document.body).backgroundColor);
    await theme.getByRole('menuitemradio', { name: 'Dark', exact: true }).click();
    await expect(theme).toBeVisible();
    await expect(theme.getByRole('menuitemradio', { name: 'Dark', exact: true })).toHaveAttribute('aria-checked', 'true');
    expect(await page.evaluate(() => getComputedStyle(document.body).backgroundColor)).not.toBe(before);
    await shoot(page, '1-menu-view-theme-dark');
    await theme.getByRole('menuitemradio', { name: 'Light', exact: true }).click();
    await expect(theme.getByRole('menuitemradio', { name: 'Light', exact: true })).toHaveAttribute('aria-checked', 'true');
    await closeMenus(page);

    await page.locator('.react-flow__pane').click({ position: { x: 30, y: 30 } });
    await page.keyboard.press('F10');
    await expect(menuButton(page)).toBeFocused();
    await page.keyboard.press('ArrowDown');
    await expect(appMenu(page).getByRole('menuitem', { name: 'File', exact: true })).toBeFocused();
    await page.keyboard.press('ArrowRight');
    await expect(page.getByRole('menu', { name: 'File', exact: true }).getByRole('menuitem').first()).toBeFocused();
    // Escape leaves the submenu first, then the menu.
    await page.keyboard.press('Escape');
    await expect(page.getByRole('menu', { name: 'File', exact: true })).toHaveCount(0);
    await expect(appMenu(page)).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(appMenu(page)).toHaveCount(0);
    await expect(menuButton(page)).toBeFocused();
  });
});

test.describe('docking', () => {
  test('in a wide window panels and the console take space from the canvas; the island and the minimap stay in it', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    const whole = await boxOf(canvas(page));
    // A panel moves nothing on the screen but a node it would cut, which comes back in when the room the
    // others leave brings it back whole; a pan that would bring none back is not made.
    const spans = () => nodes(page).evaluateAll(els => els.map(el => {
      const rect = el.getBoundingClientRect();
      return { left: rect.left, right: rect.right };
    }));
    const before = await spans();

    await railButton(page, /^Nodes/).click();
    await expect(leftPanel(page).getByRole('combobox', { name: 'Search nodes' })).toBeVisible();
    await page.mouse.move(900, 500);
    const beside = await boxOf(canvas(page));
    const panel = await boxOf(leftPanel(page));
    expect(Math.round(beside.width)).toBe(Math.round(whole.width - panel.width));
    expect(Math.round(beside.x)).toBe(Math.round(panel.x + panel.width));
    await expectNoOverlap(leftPanel(page), canvas(page));
    const after = await spans();
    const moved = Math.round(after[4].left - before[4].left);
    expect(moved).toBeGreaterThanOrEqual(0);
    expect(moved).toBeLessThanOrEqual(Math.round(panel.width));
    if (after.some(span => span.left < beside.x - 1)) {
      const broughtBack = before.some((span, index) => span.left < beside.x - 1
        && after[index].left >= beside.x - 1 && after[index].right <= beside.x + beside.width + 1);
      expect(moved === 0 || broughtBack, `moved ${moved}`).toBe(true);
    }
    await expectInside(minimap(page), canvas(page));
    await expectInside(controls(page), canvas(page));
    await shoot(page, '2-left-panel');

    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    const between = await boxOf(canvas(page));
    expect(Math.round(between.width)).toBe(Math.round(beside.width - (await boxOf(rightDock(page))).width));
    await expectNoOverlap(rightDock(page), canvas(page));
    await expectNoOverlap(island(page), minimap(page));
    await shoot(page, '2-left-and-right-panels');

    await railButton(page, /^Console/).click();
    await expect(consolePanel(page)).toBeVisible();
    await settle(page);
    const above = await boxOf(canvas(page));
    const consoleBox = await boxOf(consolePanel(page));
    expect(Math.round(above.height)).toBe(Math.round(between.height - consoleBox.height));
    expect(Math.round(above.y + above.height)).toBe(Math.round(consoleBox.y));
    await expectNoOverlap(consolePanel(page), canvas(page));
    // The status pill, the zoom buttons and the minimap are still the canvas's.
    for (const part of [island(page), minimap(page), controls(page)]) {
      await expectInside(part, canvas(page));
      await expectNoOverlap(part, consolePanel(page));
    }
    await expect(consolePanel(page).locator('.island')).toHaveCount(0);
    await expectNoOverlap(island(page), minimap(page));
    await expectNoOverlap(island(page), controls(page));
    await shoot(page, '2-left-right-console');

    // A fit keeps every node in the canvas and clear of what lies over it.
    await page.locator('.react-flow__pane').click({ position: { x: 8, y: 120 } });
    await page.keyboard.press('Shift+1');
    await page.waitForTimeout(500);
    for (let index = 0; index < workflow.nodes.length; index += 1) {
      await expectInside(nodes(page).nth(index), canvas(page));
      for (const part of [island(page), minimap(page), controls(page)]) await expectNoOverlap(nodes(page).nth(index), part);
    }
    await shoot(page, '2-fit-with-everything-open');
  });

  test('in a narrow window a panel lies over the canvas, and the zoom buttons and the island move clear of it', async ({ editorHost, page }) => {
    await resizeTo(page, NARROW);
    await openWorkflow(editorHost, page);
    const whole = await boxOf(canvas(page));

    await railButton(page, /^Nodes/).click();
    await expect(leftPanel(page).getByRole('combobox', { name: 'Search nodes' })).toBeVisible();
    await page.mouse.move(800, 400);
    await settle(page);
    const covered = await boxOf(canvas(page));
    expect(Math.round(covered.width)).toBe(Math.round(whole.width));
    const panel = await boxOf(leftPanel(page));
    expect(Math.round(panel.x)).toBe(Math.round(covered.x));
    await expectNoOverlap(controls(page), leftPanel(page));
    await expectNoOverlap(island(page), leftPanel(page));
    await expectNoOverlap(island(page), minimap(page));
    await shoot(page, '2-left-panel');

    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    await settle(page);
    // Beside Nodes, Runs would leave the canvas 240 px: Nodes waits out of sight, and the
    // canvas keeps 480 px or more, with the island clear of Runs.
    await expect(leftPanel(page)).toBeHidden();
    await expect(page.locator('.rail-panel-wrap.is-collapsed')).toHaveCount(1);
    expect((await boxOf(rightDock(page))).x - covered.x).toBeGreaterThanOrEqual(480);
    await expectNoOverlap(island(page), rightDock(page));
    // The template opened fitted to the whole canvas, so with Runs over its right side a node
    // lies under each of the minimap's corners beside Runs. The canvas changed under the
    // minimap, not the person's view: it folds away rather than cover them.
    await expect(shell(page)).toHaveClass(/\bminimap-folded\b/);
    let corners = await minimapCorners(page);
    expect(roundBox(corners.drawn), 'folded, the minimap keeps its bottom corner').toEqual(roundBox(corners.bottom));
    expect(await nodesUnder(page, corners.bottom), 'nodes under the bottom corner').not.toEqual([]);
    expect(await nodesUnder(page, corners.top), 'nodes under the top corner').not.toEqual([]);
    await shoot(page, '2-left-and-right-panels');

    // Fit view from the keyboard makes room, as a person would. The focus is on the Runs
    // button, not in a field, so the shortcut reaches the canvas; and nothing presses the
    // canvas, so it is the fit, not a hand on the view, that brings the minimap back.
    const view = page.locator('.react-flow__viewport');
    const before = await view.getAttribute('style');
    await page.keyboard.press('Shift+1');
    await expect.poll(() => view.getAttribute('style')).not.toBe(before);
    await settled(page, { quietFrames: 3 });
    await settle(page);
    corners = await minimapCorners(page);
    expect(await nodesUnder(page, corners.bottom), 'nodes under the bottom corner after Fit view').toEqual([]);
    await expect(minimap(page)).toBeVisible();
    await expect(shell(page)).not.toHaveClass(/\bminimap-(folded|top)\b/);
    await expectNoOverlap(island(page), rightDock(page));
    await expectNoOverlap(island(page), minimap(page));
    await expectNoOverlap(minimap(page), rightDock(page));
    await shoot(page, '2-left-and-right-panels-fitted');

    // Nodes' rail button brings it back, and Runs waits out of sight in its turn.
    await railButton(page, /^Nodes/).click();
    await expect(leftPanel(page).getByRole('combobox', { name: 'Search nodes' })).toBeVisible();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeHidden();

    await railButton(page, /^Console/).click();
    await expect(consolePanel(page)).toBeVisible();
    await settle(page);
    await expectNoOverlap(consolePanel(page), leftPanel(page));
    await expectInside(island(page), canvas(page));
    await expectNoOverlap(island(page), leftPanel(page));
    await shoot(page, '2-left-right-console');
  });

  test('the right side holds one thing: Runs closes the assistant and the reverse, and the AI button is a toggle', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    await expect(aiButton(page)).toHaveAttribute('aria-pressed', 'false');

    await aiButton(page).click();
    await expect(page.locator('.ai-drawer')).toBeVisible();
    await expect(aiButton(page)).toHaveAttribute('aria-pressed', 'true');
    await expect(rightDock(page)).toHaveAttribute('data-dock', 'ai');

    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    // The assistant is kept out of sight, not shown beside Runs.
    await expect(page.locator('.ai-drawer')).toBeHidden();
    await expect(rightDock(page)).toHaveAttribute('data-dock', 'runs');
    await expect(aiButton(page)).toHaveAttribute('aria-pressed', 'false');
    await expect(runsButton(page)).toHaveAttribute('aria-pressed', 'true');

    await aiButton(page).click();
    await expect(page.locator('.ai-drawer')).toBeVisible();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toHaveCount(0);
    await expect(runsButton(page)).toHaveAttribute('aria-pressed', 'false');
    await shoot(page, '2-assistant-docked');

    await aiButton(page).click();
    await expect(rightDock(page)).toHaveCount(0);
    await expect(page.locator('.ai-drawer')).toHaveCount(0);
    await expect(aiButton(page)).toHaveAttribute('aria-pressed', 'false');
  });

  test('the assistant keeps an unsent message and finishes a slow reply while Runs holds the right side, and the AI button says so', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    let release!: () => void;
    const replyMayArrive = new Promise<void>(resolve => { release = resolve; });
    await page.route(url => url.pathname === '/api/ai/chat/stream', async route => {
      await replyMayArrive;
      await route.fulfill({
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
        body: 'data: {"type":"reply","content":"The slow reply arrived."}\n\ndata: [DONE]\n\n',
      });
    });
    const box = page.locator('.ai-drawer .ai-input-row input[type="text"]');
    const mark = aiButton(page).locator('.btn-ai-mark');

    await aiButton(page).click();
    await box.fill('half a question');
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    await expect(page.locator('.ai-drawer')).toBeHidden();
    await expect(mark).toHaveCount(0);
    await aiButton(page).click();
    await expect(box).toBeVisible();
    await expect(box).toHaveValue('half a question');

    await box.fill('a slow question');
    const asked = page.waitForRequest(request => new URL(request.url()).pathname === '/api/ai/chat/stream');
    await box.press('Enter');
    await asked;
    await expect(page.locator('.ai-drawer .ai-activity-summary')).toBeVisible();
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    await expect(mark).toHaveAttribute('data-mark', 'replying');
    await expect(aiButton(page)).toHaveAttribute('aria-label', 'AI Assistant, reply on its way (Ctrl+Shift+A)');
    // Out of sight it holds no focus and takes no room: the canvas ends where Runs begins.
    expect(await page.evaluate(() => Boolean(document.activeElement?.closest('.right-dock-kept')))).toBe(false);
    const runs = await boxOf(rightDock(page));
    const area = await boxOf(canvas(page));
    expect(Math.round(area.x + area.width)).toBe(Math.round(runs.x));

    release();
    await expect(mark).toHaveAttribute('data-mark', 'replied');
    await expect(aiButton(page)).toHaveAttribute('aria-label', 'AI Assistant, new reply (Ctrl+Shift+A)');
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      const button = await boxOf(aiButton(page));
      const dot = await boxOf(mark);
      // The mark sits on the button's corner, inside the top bar.
      expect(dot.x + dot.width).toBeLessThanOrEqual(button.x + button.width + 4);
      expect(dot.y).toBeGreaterThanOrEqual(0);
      await expectInside(mark, page.locator('.topbar'));
      await shoot(page, '2-ai-button-reply-arrived');
    }

    await aiButton(page).click();
    await expect(page.locator('.ai-drawer')).toContainText('The slow reply arrived.');
    await expect(mark).toHaveCount(0);
    await expect(aiButton(page)).toHaveAttribute('aria-label', 'AI Assistant (Ctrl+Shift+A)');
  });

  test('a proposal is applied only on the workflow it was made for, and one Ctrl+Z takes it back', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    let release!: () => void;
    const replyMayArrive = new Promise<void>(resolve => { release = resolve; });
    const proposal = { ...workflow, nodes: [...workflow.nodes, { id: 'd3', type: 'debug', position: [1260, 0], params: {} }] };
    await page.route(url => url.pathname === '/api/ai/chat/stream', async route => {
      await replyMayArrive;
      const step = { type: 'propose_changes', content: '', description: 'Adds a Debug step after the first row.', workflow: proposal };
      await route.fulfill({
        status: 200,
        headers: { 'content-type': 'text/event-stream' },
        body: `data: ${JSON.stringify(step)}\n\ndata: {"type":"reply","content":"Here is the change."}\n\ndata: [DONE]\n\n`,
      });
    });
    const box = page.locator('.ai-drawer .ai-input-row input[type="text"]');
    const card = page.locator('.ai-drawer .ai-step-propose');

    await aiButton(page).click();
    await box.fill('add a debug step');
    const asked = page.waitForRequest(request => new URL(request.url()).pathname === '/api/ai/chat/stream');
    await box.press('Enter');
    await asked;
    // A new tab is on screen when the answer arrives.
    await page.getByRole('button', { name: 'New workflow tab' }).click();
    await expect(nodes(page)).toHaveCount(0);
    release();
    await expect(card.getByRole('note')).toHaveText('Made for "Shell". Apply it in that workflow’s tab.');
    await expect(card.getByRole('button', { name: 'Apply Changes' })).toHaveCount(0);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await expectInside(card.getByRole('note'), card);
      await expectInside(card.getByRole('button', { name: 'Go to Shell' }), card);
      await shoot(page, '2-proposal-for-another-tab');
    }
    await expect(nodes(page)).toHaveCount(0);

    await card.getByRole('button', { name: 'Go to Shell' }).click();
    await expect(nodes(page)).toHaveCount(workflow.nodes.length);
    await expect(card.getByRole('note')).toHaveCount(0);
    await card.getByRole('button', { name: 'Apply Changes' }).click();
    await expect(nodes(page)).toHaveCount(workflow.nodes.length + 1);

    await page.locator('.react-flow__pane').click({ position: { x: 8, y: 120 } });
    await page.keyboard.press('Control+z');
    await expect(nodes(page)).toHaveCount(workflow.nodes.length);
  });

  test('Escape closes the panel that holds the focus and gives the focus back to its button', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);

    await railButton(page, /^Files/).click();
    await expect(leftPanel(page)).toBeVisible();
    await leftPanel(page).getByRole('button', { name: 'Close' }).focus();
    await page.keyboard.press('Escape');
    await expect(leftPanel(page)).toHaveCount(0);
    await expect(railButton(page, /^Files/)).toBeFocused();

    await runsButton(page).click();
    await page.getByRole('complementary', { name: 'Runs' }).locator('input').first().focus();
    await page.keyboard.press('Escape');
    await expect(rightDock(page)).toHaveCount(0);
    await expect(runsButton(page)).toBeFocused();

    // With the focus on the canvas, Escape leaves the panels alone.
    await railButton(page, /^Files/).click();
    await page.locator('.react-flow__pane').click({ position: { x: 300, y: 300 } });
    await page.keyboard.press('Escape');
    await expect(leftPanel(page)).toBeVisible();
  });

  test('Escape leaves the assistant open while its message box holds an unsent message, and closes it once the box is empty', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    await aiButton(page).click();
    const box = page.locator('.ai-drawer .ai-input-row input[type="text"]');

    await box.fill('half a question');
    await page.keyboard.press('Escape');
    await expect(rightDock(page)).toHaveAttribute('data-dock', 'ai');
    await expect(box).toHaveValue('half a question');
    await expect(box).toBeFocused();

    await box.fill('');
    await page.keyboard.press('Escape');
    await expect(rightDock(page)).toHaveCount(0);
    await expect(aiButton(page)).toBeFocused();
  });

  test('a menu that drops from the top bar is drawn over the right dock', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    await page.locator('.collab-badge').click();
    const dock = await boxOf(rightDock(page));
    // The collaboration menu opens under its button, over the dock's top edge.
    await expect(page.getByRole('menu', { name: /^Collaboration/ })).toBeVisible();
    const onTop = await page.evaluate(({ x, y }) => {
      const hit = document.elementFromPoint(x, y);
      return Boolean(hit && !hit.closest('.right-dock') && hit.closest('.collab-menu'));
    }, { x: dock.x + 40, y: dock.y + 20 });
    expect(onTop).toBe(true);
    await shoot(page, '2-collab-menu-over-runs');
  });
});

test.describe('the camera when a panel opens', () => {
  /** Every node's box on the page, by id. */
  const nodeBoxes = (page: Page) => nodes(page).evaluateAll(els => Object.fromEntries(els.map(el => {
    const { left, top, width, height } = el.getBoundingClientRect();
    return [el.getAttribute('data-id') ?? '', [left, top, width, height]];
  })));
  const zoom = async (page: Page) => Number((await page.locator('.react-flow__viewport').getAttribute('style'))?.match(/scale\(([\d.]+)\)/)?.[1]);
  async function expectSameBoxes(page: Page, before: Record<string, number[]>, what: string) {
    const after = await nodeBoxes(page);
    for (const [id, box] of Object.entries(before)) {
      after[id].forEach((value, index) => expect(Math.abs(value - box[index]), `${what}: ${id}`).toBeLessThanOrEqual(0.5));
    }
  }
  /** A node over the zoom buttons is one the panel left cut at an edge of the canvas. */
  async function expectZoomButtonsClear(page: Page, what: string) {
    const area = await boxOf(canvas(page));
    const buttons = await boxOf(controls(page));
    for (const id of await nodesUnder(page, buttons)) {
      const box = await boxOf(page.locator(`.react-flow__node[data-id="${id}"]`));
      const whole = box.x >= area.x - 0.5 && box.x + box.width <= area.x + area.width + 0.5;
      expect(whole, `${what}: ${id} lies over the zoom buttons`).toBe(false);
    }
  }

  test('the zoom never changes, a second panel that no pan can help moves nothing, and a close moves nothing on the screen', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page);
    await page.locator('.react-flow__pane').click({ position: { x: 8, y: 120 } });
    await page.keyboard.press('Shift+1');
    await settled(page, { quietFrames: 3 });
    const zoomed = await zoom(page);

    await railButton(page, /^Nodes/).click();
    await expect(leftPanel(page).getByRole('combobox', { name: 'Search nodes' })).toBeVisible();
    await page.mouse.move(900, 500);
    await settled(page, { quietFrames: 3 });
    expect(await zoom(page)).toBe(zoomed);
    await expectZoomButtonsClear(page, 'Nodes opened');

    // Runs leaves less canvas than the graph is wide: a node stays cut, and no pan could bring it back.
    const beforeRuns = await nodeBoxes(page);
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    await settled(page, { quietFrames: 3 });
    expect(await zoom(page)).toBe(zoomed);
    const area = await boxOf(canvas(page));
    const cut = Object.values(await nodeBoxes(page)).filter(([x, , width]) => x < area.x - 0.5 || x + width > area.x + area.width + 0.5);
    expect(cut.length, 'nodes Runs leaves cut').toBeGreaterThan(0);
    await expectSameBoxes(page, beforeRuns, 'Runs opened');
    await expectZoomButtonsClear(page, 'Runs opened');

    const beforeClose = await nodeBoxes(page);
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeHidden();
    await settled(page, { quietFrames: 3 });
    expect(await zoom(page)).toBe(zoomed);
    await expectSameBoxes(page, beforeClose, 'Runs closed');

    const beforeNodesClose = await nodeBoxes(page);
    await railButton(page, /^Nodes/).click();
    await expect(leftPanel(page)).toBeHidden();
    await settled(page, { quietFrames: 3 });
    expect(await zoom(page)).toBe(zoomed);
    await expectSameBoxes(page, beforeNodesClose, 'Nodes closed');
  });

  test('at 1024 x 700 Runs opened over the fitted FASTQ QC Pipeline moves nothing', async ({ editorHost, page }) => {
    await resizeTo(page, NARROW);
    await openWorkflow(editorHost, page, '/?template=fastq_qc_pipeline');
    await settled(page, { quietFrames: 3 });
    const view = page.locator('.react-flow__viewport');
    const before = await view.getAttribute('style');
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    await settled(page, { quietFrames: 3 });
    await settle(page);
    expect(await view.getAttribute('style')).toBe(before);
  });
});

test.describe('rail', () => {
  test('Nodes, Templates and Files at the top with their names; Help, Console, Account and Settings at the bottom; the rest under More', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    const labels = await rail(page).locator('.rail-btn').evaluateAll(els => els.map(el => (el.getAttribute('aria-label') ?? '').replace(/ \(.*\)$/, '')));
    expect(labels).toEqual(['Nodes', 'Templates', 'Files', 'More panels', 'Help', 'Console', 'Account', 'Settings']);
    await expect(rail(page).locator('.rail-btn-label')).toHaveText(['Nodes', 'Templates', 'Files']);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      // The names fit their buttons, and the bottom group ends at the bottom of the window.
      for (const label of await rail(page).locator('.rail-btn-label').all()) {
        expect(await label.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
      }
      const settings = await boxOf(railButton(page, /^Settings/));
      expect(settings.y + settings.height).toBeLessThanOrEqual(size.height);
      expect(settings.y + settings.height).toBeGreaterThan(size.height - 24);

      await railButton(page, /^More panels/).click();
      const more = page.getByRole('menu', { name: 'More panels' });
      await expect(more.getByRole('menuitem')).toHaveText([/^Environment/, /^Runtime artifacts/]);
      await expectMenuInWindow(page, more);
      await shoot(page, '3-rail-more');
      await closeMenus(page);
    }
  });

  test('in the hosted editor, signed in, Cloud compute is a rail button and there is no More', async ({ editorHost, page }) => {
    editorHost.api({
      '/config': {
        cloudMode: false, editorMode: true, plan: 'free', accountUrl: null, clerkPublishableKey: null,
        user: { id: 'u1', name: 'Cloud User', email: 'cloud@example.com' }, team: { id: 't1', name: 'Team' },
        credits: { remaining: 100, total: 500 },
      },
      '/me': { id: 'u1', name: 'Cloud User', email: 'cloud@example.com', team: { id: 't1', name: 'Team' } },
    });
    await editorHost.open();
    await expect(railButton(page, /^Account/)).toBeVisible();
    const labels = await rail(page).locator('.rail-btn').evaluateAll(els => els.map(el => (el.getAttribute('aria-label') ?? '').replace(/ \(.*\)$/, '')));
    expect(labels).toEqual(['Nodes', 'Templates', 'Files', 'Cloud compute', 'Help', 'Console', 'Account', 'Settings']);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await expectInside(railButton(page, /^Cloud compute/), rail(page));
      await shoot(page, '3-rail-single-more-entry');
    }
    await railButton(page, /^Cloud compute/).click();
    await expect(leftPanel(page)).toBeVisible();
    await expect(railButton(page, /^Cloud compute/)).toHaveAttribute('aria-pressed', 'true');
  });

  test('a panel opened from More has a rail button while it is open, and stays in the rail when asked to', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    await expect(railButton(page, /^Runtime artifacts/)).toHaveCount(0);

    await railButton(page, /^More panels/).click();
    await page.getByRole('menu', { name: 'More panels' }).getByRole('menuitem', { name: 'Runtime artifacts' }).click();
    await expect(leftPanel(page)).toBeVisible();
    await expect(railButton(page, /^Runtime artifacts/)).toHaveAttribute('aria-pressed', 'true');
    await railButton(page, /^Runtime artifacts/).click();
    await expect(leftPanel(page)).toHaveCount(0);
    await expect(railButton(page, /^Runtime artifacts/)).toHaveCount(0);

    await railButton(page, /^More panels/).click();
    await page.getByRole('menuitemcheckbox', { name: 'Keep Runtime artifacts in the rail' }).click();
    await closeMenus(page);
    await expect(railButton(page, /^Runtime artifacts/)).toBeVisible();
    await page.reload();
    await expect(railButton(page, /^Runtime artifacts/)).toBeVisible();
  });

  test('the tooltip goes when its button is pressed and does not come back over the panel it opened', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    await railButton(page, /^Files/).hover();
    await expect(page.getByRole('tooltip')).toBeVisible();
    await railButton(page, /^Files/).click();
    await expect(leftPanel(page)).toBeVisible();
    await page.waitForTimeout(600);
    await expect(page.getByRole('tooltip')).toHaveCount(0);
  });
});

test.describe('focus mode, tabs and small windows', () => {
  test('focus mode shows only the canvas and the exit pill', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    await railButton(page, /^Nodes/).click();
    await runsButton(page).click();
    await railButton(page, /^Console/).click();
    await expect(consolePanel(page)).toBeVisible();
    await page.locator('.react-flow__pane').click({ position: { x: 40, y: 40 } });

    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await page.keyboard.press('Control+.');
      await expect(page.locator('.focus-mode-exit')).toBeVisible();
      for (const hidden of [page.locator('.topbar'), page.locator('.workflow-tabs'), rail(page), leftPanel(page), rightDock(page), consolePanel(page)]) {
        await expect(hidden).toBeHidden();
      }
      const area = await boxOf(canvas(page));
      expect([Math.round(area.x), Math.round(area.y), Math.round(area.width), Math.round(area.height)]).toEqual([0, 0, size.width, size.height]);
      await shoot(page, '4-focus-mode');
      await page.keyboard.press('Control+.');
      await expect(consolePanel(page)).toBeVisible();
    }
  });

  test('with many tabs the + button stays on screen and the scroll buttons sit beside the tabs, not on them', async ({ editorHost, page }) => {
    await resizeTo(page, NARROW);
    await openWorkflow(editorHost, page);
    const add = page.locator('.workflow-tabs .wf-tab-add');
    // The template link filled the blank tab the editor started with: ten more make eleven tabs.
    for (let count = 0; count < 10; count += 1) await add.click();
    await settle(page);
    const strip = page.locator('.workflow-tabs-strip');
    const scrollers = page.locator('.workflow-tabs .wf-tab-scroll');
    // The last tab is open and in view: there is more to the left only.
    await expect(page.getByRole('button', { name: 'Scroll tabs left' })).toBeVisible();
    const addBox = await boxOf(add);
    expect(addBox.x + addBox.width).toBeLessThanOrEqual(NARROW.width);
    await expectNoOverlap(add, strip);
    for (const scroller of await scrollers.all()) await expectNoOverlap(scroller, strip);
    // The open tab is whole: its name is not under a scroll button.
    await expect(async () => { await expectInside(page.locator('.workflow-tabs .wf-tab.active'), strip); }).toPass({ timeout: 3_000 });
    await shoot(page, '5-many-tabs');

    // Back at the first tab the way to the rest is offered on the right, still beside the strip.
    await strip.locator('.wf-tab').first().click();
    await expect(page.getByRole('button', { name: 'Scroll tabs right' })).toBeVisible();
    for (const scroller of await scrollers.all()) await expectNoOverlap(scroller, strip);
    await expectNoOverlap(add, strip);
    await expect(async () => { await expectInside(page.locator('.workflow-tabs .wf-tab.active'), strip); }).toPass({ timeout: 3_000 });
  });

  test('at 800 x 600 the top bar, a side panel and the import dialog are all inside the window', async ({ editorHost, page }) => {
    await resizeTo(page, SMALLEST);
    await openWorkflow(editorHost, page);
    for (const part of [menuButton(page), runsButton(page), page.locator('button.run-split-main'), aiButton(page)]) {
      const box = await boxOf(part);
      expect(box.x).toBeGreaterThanOrEqual(0);
      expect(box.x + box.width).toBeLessThanOrEqual(SMALLEST.width);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(SMALLEST.width);

    await railButton(page, /^Nodes/).click();
    await expect(leftPanel(page).getByRole('combobox', { name: 'Search nodes' })).toBeVisible();
    await runsButton(page).click();
    await expect(page.getByRole('complementary', { name: 'Runs' })).toBeVisible();
    // No room for both: the one opened last shows, the other waits out of sight.
    await expect(leftPanel(page)).toBeHidden();
    await expect(page.locator('.rail-panel-wrap.is-collapsed')).toHaveCount(1);
    const dock = await boxOf(rightDock(page));
    expect(dock.x + dock.width).toBeLessThanOrEqual(SMALLEST.width);
    await shoot(page, '6-runs-over-nodes');
    await runsButton(page).click();
    await expect(leftPanel(page).getByRole('combobox', { name: 'Search nodes' })).toBeVisible();

    await page.keyboard.press('Control+i');
    const dialog = page.getByRole('dialog', { name: /Import/ });
    await expect(dialog).toBeVisible();
    const box = await boxOf(dialog);
    expect(box.x).toBeGreaterThanOrEqual(0);
    expect(box.y).toBeGreaterThanOrEqual(0);
    expect(box.x + box.width).toBeLessThanOrEqual(SMALLEST.width);
    expect(box.y + box.height).toBeLessThanOrEqual(SMALLEST.height);
    for (const control of await dialog.getByRole('button').all()) {
      const at = await control.boundingBox();
      if (!at) continue;
      expect(at.x + at.width, await control.textContent() ?? '').toBeLessThanOrEqual(SMALLEST.width);
    }
    await shoot(page, '6-import-dialog');
  });

  test('the Spanish top bar is one row at 1024 x 700', async ({ editorHost, page, context }) => {
    await context.addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
    await resizeTo(page, NARROW);
    await openWorkflow(editorHost, page);
    const bar = await boxOf(page.locator('.topbar'));
    expect(bar.height).toBeLessThanOrEqual(45);
    const parts = [menuButton(page).or(page.getByRole('button', { name: 'Menú', exact: true })), runsButton(page), page.locator('.run-split-button'), aiButton(page)];
    const boxes = await Promise.all(parts.map(part => boxOf(part)));
    for (const box of boxes) {
      expect(box.x + box.width).toBeLessThanOrEqual(NARROW.width);
      expect(Math.abs(box.y + box.height / 2 - (boxes[0].y + boxes[0].height / 2))).toBeLessThanOrEqual(1);
    }
    for (let index = 1; index < parts.length; index += 1) await expectNoOverlap(parts[index - 1], parts[index]);
    await expect(runsButton(page)).toHaveText(/Ejecuciones/);
    await shoot(page, '6-top-bar-es');
  });
});
