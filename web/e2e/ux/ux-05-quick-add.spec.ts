import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test } from '../fixtures';
import { libraryResult } from '../libraryResult';
import { expectContrast, expectInside, expectNoOverlap, expectTextNotClipped, resizeTo, settled, VIEWPORTS } from './look';

const PKG = 'UX-05';
const OUT = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));

const pane = (page: Page) => page.locator('.react-flow__pane');
const host = (page: Page) => page.locator('.workflow-canvas-host');
const quickAdd = (page: Page) => page.getByRole('dialog', { name: 'Add node' });
const quickSearch = (page: Page) => page.getByRole('combobox', { name: 'Search for a node to add' });
const options = (page: Page) => quickAdd(page).getByRole('option');
const optionTitles = (page: Page) => options(page).locator('.quick-add-option-title').allTextContents();
const nodesOf = (page: Page, type: string) => page.locator(`.react-flow__node[data-id^="${type}_"]`);
const viewportTransform = (page: Page) => page.locator('.react-flow__viewport').evaluate(el => (el as HTMLElement).style.transform);

/** A screenshot of a state at the current window size, for a person to look at. */
async function shoot(page: Page, state: string) {
  mkdirSync(OUT, { recursive: true });
  const size = page.viewportSize()!;
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.screenshot({ path: `${OUT}${state}-${size.width}x${size.height}.png` });
}

async function paneBox(page: Page) {
  const box = await pane(page).boundingBox();
  expect(box).not.toBeNull();
  return box!;
}

/** Double-clicks empty canvas at `point`, picks the top hit for `query` and returns the node it added. */
async function quickAddAt(page: Page, point: { x: number; y: number }, query: string, type: string): Promise<Locator> {
  const before = await nodesOf(page, type).count();
  await page.mouse.dblclick(point.x, point.y);
  await expect(quickSearch(page)).toBeFocused();
  await page.keyboard.type(query);
  await expect(options(page).first()).toBeVisible();
  await page.keyboard.press('Enter');
  await expect(quickAdd(page)).toHaveCount(0);
  await expect(nodesOf(page, type)).toHaveCount(before + 1);
  return nodesOf(page, type).nth(before);
}

/** Presses on a port and lets go at `to`, moving in steps as a hand does. */
async function dragLink(page: Page, handle: Locator, to: { x: number; y: number }) {
  const box = (await handle.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 12, box.y + box.height / 2 + 4, { steps: 3 });
  await page.mouse.move(to.x, to.y, { steps: 12 });
  await page.mouse.up();
}

async function expectAtPoint(node: Locator, point: { x: number; y: number }) {
  const box = (await node.boundingBox())!;
  expect(Math.abs(box.x - point.x), `node left ${box.x} vs ${point.x}`).toBeLessThanOrEqual(2);
  expect(Math.abs(box.y - point.y), `node top ${box.y} vs ${point.y}`).toBeLessThanOrEqual(2);
}

type Rect = { x: number; y: number; width: number; height: number };
const intersects = (a: Rect, b: Rect) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;

/** The raw catalogue's rule for "this node has an input a link of `type` fits". */
function accepts(entry: (typeof catalog)[string], type: string): boolean {
  const family = (value: string) => value.toUpperCase().split('_')[0];
  return Object.values({ ...entry.input?.required, ...entry.input?.optional }).some(spec => {
    const declared = Array.isArray(spec) && typeof spec[0] === 'string' ? spec[0] : '';
    if (!declared) return true;
    return declared.toUpperCase().split(/[|,]/).some(part => part === '*' || part === 'ANY' || family(part) === family(type));
  });
}

test.beforeEach(async ({ editorHost }) => {
  await editorHost.open();
});

test('a double-click on empty canvas opens Quick Add there; Enter adds the node at the point, selected, and the camera stays', async ({ page }) => {
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    const box = await paneBox(page);
    const point = { x: Math.round(box.x + box.width * 0.4), y: Math.round(box.y + box.height * 0.35) };
    const camera = await viewportTransform(page);
    await page.mouse.dblclick(point.x, point.y);

    await expect(quickAdd(page)).toBeVisible();
    await expect(quickSearch(page)).toBeFocused();
    await expectInside(quickAdd(page), host(page));
    const footer = quickAdd(page).locator('.quick-add-footer');
    await expect(footer).toHaveText('Enter to add · Esc to close');
    await expectTextNotClipped(footer);
    await expectContrast(footer, 4.5);
    const dialogBox = (await quickAdd(page).boundingBox())!;
    expect(await quickAdd(page).evaluate(el => (el as HTMLElement).offsetWidth)).toBe(360);
    expect(await quickAdd(page).evaluate(el => (el as HTMLElement).offsetHeight)).toBeLessThanOrEqual(420);
    expect(Math.abs(dialogBox.x - point.x)).toBeLessThanOrEqual(8);
    await page.keyboard.type('string');
    await expect(options(page).first().locator('.quick-add-option-title')).toHaveText('String');
    for (const part of ['.quick-add-option-title', '.quick-add-option-desc', '.quick-add-option-category']) {
      await expectInside(options(page).first().locator(part), options(page).first());
    }
    await expectContrast(options(page).first().locator('.quick-add-option-desc'), 4.5);
    await shoot(page, '1-open-middle');

    await page.keyboard.press('Enter');
    await expect(quickAdd(page)).toHaveCount(0);
    const node = nodesOf(page, 'string_primitive').last();
    await expectAtPoint(node, point);
    await expect(node).toHaveClass(/selected/);
    await expect(page.locator('.react-flow__node.selected')).toHaveCount(1);
    expect(await viewportTransform(page)).toBe(camera);
    await page.keyboard.press('Control+z');
    await expect(nodesOf(page, 'string_primitive')).toHaveCount(0);
  }
});

test('Quick Add opened near the right and bottom edges stays inside the canvas and off the minimap', async ({ page }) => {
  // The minimap is drawn once the canvas has a node.
  const start = await paneBox(page);
  await quickAddAt(page, { x: start.x + 160, y: start.y + 140 }, 'string', 'string_primitive');
  for (const size of VIEWPORTS) {
    // The view keeps its centre when the canvas changes size, and a moving view closes Quick Add.
    await resizeTo(page, size);
    const box = await paneBox(page);
    const minimap = (await page.locator('.react-flow__minimap').boundingBox())!;
    const spots = {
      '2-near-right-edge': { x: box.x + box.width - 20, y: minimap.y - 20 },
      '2-near-bottom-edge': { x: minimap.x - 20, y: box.y + box.height - 20 },
    };
    for (const [state, point] of Object.entries(spots)) {
      await page.mouse.dblclick(point.x, point.y);
      await expect(quickAdd(page)).toBeVisible();
      await expectInside(quickAdd(page), host(page));
      await expectNoOverlap(quickAdd(page), page.locator('.react-flow__minimap'));
      await expectNoOverlap(quickAdd(page), page.locator('.react-flow__controls'));
      await shoot(page, state);
      await page.keyboard.press('Escape');
      await expect(quickAdd(page)).toHaveCount(0);
    }
  }
});

test('a link let go of in empty canvas opens Quick Add for nodes that fit; Enter adds and wires one, one Undo removes both', async ({ page }) => {
  const box = await paneBox(page);
  const source = await quickAddAt(page, { x: box.x + 120, y: box.y + 140 }, 'input fastq', 'input_fastq');
  const read1 = source.locator('.react-flow__handle.source[data-handleid="read1"]');
  const edges = page.locator('.react-flow__edge');
  const release = { x: box.x + 560, y: box.y + 260 };

  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await dragLink(page, read1, release);
    await expect(quickAdd(page)).toBeVisible();
    await expect(quickSearch(page)).toBeFocused();
    const chip = quickAdd(page).locator('.quick-add-chip');
    await expect(chip).toContainText('accepts FASTQ');
    await expect(page.locator('.quick-add-pending-link path')).toBeVisible();
    await expectInside(quickAdd(page), host(page));
    await shoot(page, '3-after-link-release');
    // Only nodes a FASTQ link fits are offered.
    for (const title of (await optionTitles(page)).slice(0, 12)) {
      const entries = Object.values(catalog).filter(entry => entry.display_name === title);
      expect(entries.some(entry => accepts(entry, 'FASTQ')), title).toBe(true);
    }
    await page.keyboard.press('Escape');
    await expect(quickAdd(page)).toHaveCount(0);
    await expect(page.locator('.quick-add-pending-link')).toHaveCount(0);
  }
  await resizeTo(page, VIEWPORTS[0]);

  // Escape leaves no node and no link.
  await expect(edges).toHaveCount(0);
  await expect(page.locator('.react-flow__node')).toHaveCount(1);

  // The type filter, and lifting it.
  await dragLink(page, read1, release);
  await page.keyboard.type('bcftools stats');
  await expect(quickAdd(page).getByRole('listbox')).toHaveAttribute('aria-label', 'Nodes');
  expect(await optionTitles(page)).not.toContain('BCFtools Stats');
  await page.keyboard.press('Tab');
  await expect(quickAdd(page).getByRole('button', { name: 'Remove filter: accepts FASTQ' })).toBeFocused();
  await page.keyboard.press('Enter');
  await expect(quickSearch(page)).toBeFocused();
  await expect(options(page).first().locator('.quick-add-option-title')).toHaveText('BCFtools Stats');
  await page.keyboard.press('Escape');

  // Enter adds FastQC with its reads input level with the pointer, wired.
  await dragLink(page, read1, release);
  await page.keyboard.type('fastqc');
  await expect(options(page).first().locator('.quick-add-option-title')).toHaveText('FastQC');
  await page.keyboard.press('Enter');
  const fastqc = nodesOf(page, 'fastqc');
  await expect(fastqc).toHaveCount(1);
  await expect(edges).toHaveCount(1);
  await expect(fastqc).toHaveClass(/selected/);
  const reads = (await fastqc.locator('.react-flow__handle.target[data-handleid="reads"]').boundingBox())!;
  expect(Math.abs(reads.y + reads.height / 2 - release.y)).toBeLessThanOrEqual(4);
  await expect(fastqc.locator('.react-flow__handle.target[data-handleid="reads"]')).toHaveClass(/connected/);

  await page.keyboard.press('Control+z');
  await expect(fastqc).toHaveCount(0);
  await expect(edges).toHaveCount(0);
  await expect(page.locator('.react-flow__node')).toHaveCount(1);
});

test('inside a subgraph, a link from the Subgraph inputs panel let go of in empty canvas opens Quick Add; the node is wired to that port, one Undo takes both back', async ({ editorHost, page }) => {
  const inner = { id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { title: 'Quality' } };
  const workflow = {
    version: '2.0', app: 'bionodulo', name: 'Boundary', description: '', groups: [], edges: [],
    nodes: [{
      id: 'sub', type: 'subgraph', position: [0, 0], ui: { title: 'Inside' },
      params: {
        workflow: { nodes: [inner], edges: [] },
        input_ports: [{ name: 'raw reads', type: 'FASTQ', innerNodeId: 'qc', innerSlot: 'reads' }], output_ports: [],
      },
    }],
  };
  editorHost.api({
    '/workflow_templates': { templates: [{ id: 'boundary', name: 'Boundary', filename: 'boundary.json', description: '', category: 'Testing', tags: [], tools: [], node_count: 1 }] },
    '/workflow_templates/boundary.json': workflow,
  });
  await editorHost.open('/?template=boundary');
  await page.locator('.bio-node-subgraph-chip').dblclick();
  await expect(page.locator('.subgraph-breadcrumb')).toContainText('Inside');
  await settled(page);

  const panel = page.locator('.bio-subgraph-io[data-io-kind="inputs"]');
  const port = panel.locator('.react-flow__handle[data-handleid="raw reads"]');
  const edges = page.locator('.react-flow__edge');
  const existing = page.locator('.react-flow__node').filter({ has: page.locator('.bio-node-title', { hasText: /^Quality$/ }) });
  await expect(edges).toHaveCount(1);
  const nodesBefore = await page.locator('.react-flow__node').count();
  const box = await paneBox(page);
  const release = { x: Math.round(box.x + box.width * 0.45), y: Math.round(box.y + box.height * 0.78) };

  await dragLink(page, port, release);
  await expect(quickSearch(page)).toBeFocused();
  await expect(quickAdd(page).locator('.quick-add-chip')).toContainText('accepts FASTQ');
  await expect(page.locator('.quick-add-pending-link path')).toBeVisible();
  await shoot(page, '6-from-subgraph-inputs');

  await page.keyboard.type('fastqc');
  await expect(options(page).first().locator('.quick-add-option-title')).toHaveText('FastQC');
  await page.keyboard.press('Enter');
  await expect(page.locator('.react-flow__node')).toHaveCount(nodesBefore + 1);
  // The port leads to the new node now, and to that one alone.
  await expect(edges).toHaveCount(1);
  const added = page.locator('.react-flow__node.selected');
  await expect(added).toHaveCount(1);
  await expect(added.locator('.react-flow__handle.target[data-handleid="reads"]')).toHaveClass(/connected/);
  await expect(existing.locator('.react-flow__handle.target[data-handleid="reads"]')).not.toHaveClass(/connected/);
  await shoot(page, '6-wired-to-subgraph-input');

  await page.keyboard.press('Control+z');
  await expect(page.locator('.react-flow__node')).toHaveCount(nodesBefore);
  await expect(edges).toHaveCount(1);
  await expect(existing.locator('.react-flow__handle.target[data-handleid="reads"]')).toHaveClass(/connected/);
});

test('a link let go of on a node\'s body goes to its first input that fits', async ({ page }) => {
  const box = await paneBox(page);
  const text = await quickAddAt(page, { x: box.x + 120, y: box.y + 120 }, 'string', 'string_primitive');
  const debug = await quickAddAt(page, { x: box.x + 520, y: box.y + 140 }, 'debug', 'debug');
  const body = (await debug.boundingBox())!;

  await dragLink(page, text.locator('.react-flow__handle.source').first(), { x: body.x + body.width / 2, y: body.y + body.height / 2 + 10 });

  await expect(quickAdd(page)).toHaveCount(0);
  await expect(page.locator('.react-flow__edge')).toHaveCount(1);
  await expect(debug.locator('.react-flow__handle.target[data-handleid="value"]')).toHaveClass(/connected/);
});

test('Add node in the canvas menu adds at the click point, and a library row dragged onto the canvas lands at the drop point', async ({ page }) => {
  const box = await paneBox(page);
  const menuPoint = { x: Math.round(box.x + box.width * 0.55), y: Math.round(box.y + 160) };
  await page.mouse.click(menuPoint.x, menuPoint.y, { button: 'right' });
  await page.getByRole('menuitem', { name: 'Add node' }).click();
  await expect(quickSearch(page)).toBeFocused();
  await page.keyboard.type('debug');
  await page.keyboard.press('Enter');
  await expect(nodesOf(page, 'debug')).toHaveCount(1);
  await expectAtPoint(nodesOf(page, 'debug'), menuPoint);

  await page.keyboard.press('Control+2');
  await page.locator('input[placeholder="Search nodes..."]').fill('sleep');
  const row = await libraryResult(page, 'sleep');
  // The open panel has its own column: the canvas is what is left beside it.
  const beside = await paneBox(page);
  // Where the node fits whole: one dropped nearer the edge is moved in to lie whole in sight.
  const drop = { x: Math.round(beside.x + beside.width * 0.6), y: Math.round(beside.y + 360) };
  await row.dragTo(pane(page), { targetPosition: { x: drop.x - beside.x, y: drop.y - beside.y } });
  await expect(nodesOf(page, 'sleep')).toHaveCount(1);
  await expectAtPoint(nodesOf(page, 'sleep'), drop);
  await expect(nodesOf(page, 'sleep')).toHaveClass(/selected/);
});

test('a node added from the library or dragged onto the canvas is stored with the workflow', async ({ page }) => {
  // The tab says where its work is; an edit that is stored leaves no unsaved mark.
  const tabState = page.locator('.wf-tab.active');
  const unsaved = page.locator('.wf-tab.active .wf-tab-dirty');
  const storedTypes = () => page.evaluate(() => {
    const record = JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as { workflows?: Array<{ nodes: Array<{ type: string }> }> };
    return (record.workflows ?? []).flatMap(wf => wf.nodes.map(node => node.type));
  });
  await expect(tabState).toHaveCount(1);
  await page.keyboard.press('Control+2');
  const search = page.locator('input[placeholder="Search nodes..."]');
  await search.fill('string');
  await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
  await search.press('Enter');
  await expect(nodesOf(page, 'string_primitive')).toHaveCount(1);
  await expect.poll(storedTypes).toEqual(['string_primitive']);
  await expect(tabState).toHaveAttribute('title', /Saved on this computer/);
  await expect(unsaved).toHaveCount(0);

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  await expect(nodesOf(page, 'string_primitive')).toHaveCount(1);
  if (!(await search.isVisible())) await page.keyboard.press('Control+2');
  await search.fill('sleep');
  const box = await paneBox(page);
  const row = await libraryResult(page, 'sleep');
  await row.dragTo(pane(page), { targetPosition: { x: Math.round(box.width * 0.6), y: 300 } });
  await expect(nodesOf(page, 'sleep')).toHaveCount(1);
  await expect.poll(storedTypes).toEqual(['string_primitive', 'sleep']);
  await expect(unsaved).toHaveCount(0);
});

test('three adds from the library land side by side, each selected and draggable by its header at once', async ({ page }) => {
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    const search = page.locator('input[placeholder="Search nodes..."]');
    if (!(await search.isVisible())) await page.keyboard.press('Control+2');
    await search.focus();
    await search.fill('string');
    await expect(page.locator('.node-library-results')).toHaveAttribute('aria-busy', 'false');
    const before = await nodesOf(page, 'string_primitive').count();
    for (let add = 1; add <= 3; add += 1) {
      await search.press('Enter');
      await expect(nodesOf(page, 'string_primitive')).toHaveCount(before + add);
      await expect(page.locator('.react-flow__node.selected')).toHaveCount(1);
      await expect(nodesOf(page, 'string_primitive').last()).toHaveClass(/selected/);
    }
    const rects = await nodesOf(page, 'string_primitive').evaluateAll(nodes => nodes.map(node => {
      const { x, y, width, height } = node.getBoundingClientRect();
      return { x, y, width, height };
    }));
    for (const [index, a] of rects.entries()) {
      for (const b of rects.slice(index + 1)) expect(intersects(a, b), JSON.stringify([a, b])).toBe(false);
    }
    // The new nodes are where the user is looking, not under the open panel.
    for (const rect of rects.slice(before)) {
      expect(intersects(rect, (await page.locator('.rail-panel-wrap').boundingBox())!)).toBe(false);
    }
    await shoot(page, '5-three-adds');

    const last = nodesOf(page, 'string_primitive').last();
    const header = (await last.locator('.bio-node-header').boundingBox())!;
    await page.mouse.move(header.x + 40, header.y + header.height / 2);
    await page.mouse.down();
    await page.mouse.move(header.x + 120, header.y + header.height / 2 + 60, { steps: 8 });
    await page.mouse.up();
    // Alignment guides may pull it a little; it moved with the pointer.
    const moved = (await last.locator('.bio-node-header').boundingBox())!;
    expect(moved.x - header.x).toBeGreaterThan(50);
    expect(moved.y - header.y).toBeGreaterThan(30);
  }
});

test('with the Nodes panel open, Quick Add opens clear of it', async ({ page }) => {
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await page.keyboard.press('Control+2');
    const panel = page.locator('.rail-panel-wrap');
    await expect(panel).toBeVisible();
    // The panel body loads lazily and takes the caret when it mounts; act once
    // it has, as a person does who sees the panel, not on its empty frame.
    await expect(page.locator('input[placeholder="Search nodes..."]')).toBeFocused();
    const panelBox = (await panel.boundingBox())!;
    const box = await paneBox(page);
    // Just right of the panel, where a popover opened leftwards would slide under it.
    await page.mouse.dblclick(panelBox.x + panelBox.width + 24, box.y + box.height / 2);
    await expect(quickAdd(page)).toBeVisible();
    await expectNoOverlap(quickAdd(page), panel);
    await expectInside(quickAdd(page), host(page));
    await shoot(page, '4-with-left-panel');
    await page.keyboard.press('Escape');
    await expect(quickAdd(page)).toHaveCount(0);
    await page.keyboard.press('Control+2');
    await expect(panel).toHaveCount(0);
  }
});

test('Quick Add closes when the canvas is panned or the pointer is pressed elsewhere, and is a palette command', async ({ page }) => {
  const box = await paneBox(page);
  await page.mouse.dblclick(box.x + 300, box.y + 200);
  await expect(quickAdd(page)).toBeVisible();
  // The wheel over the search scrolls its list; over the canvas it pans the canvas.
  await page.mouse.move(box.x + 400, box.y + 300);
  await page.mouse.wheel(0, 120);
  await expect(quickAdd(page)).toBeVisible();
  await page.mouse.move(box.x + 800, box.y + 450);
  await page.mouse.wheel(0, 120);
  await expect(quickAdd(page)).toHaveCount(0);

  await page.mouse.dblclick(box.x + 300, box.y + 200);
  await expect(quickAdd(page)).toBeVisible();
  await page.mouse.click(box.x + 700, box.y + 420);
  await expect(quickAdd(page)).toHaveCount(0);

  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await palette.getByRole('textbox', { name: 'Search commands' }).fill('add node');
  await palette.getByRole('option').filter({ hasText: 'Add node…' }).first().click();
  await expect(palette).toHaveCount(0);
  await expect(quickSearch(page)).toBeFocused();
  await expectInside(quickAdd(page), host(page));
  await page.keyboard.press('Escape');
});
