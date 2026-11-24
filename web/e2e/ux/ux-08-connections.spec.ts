import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test, type ApiRoutes, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, look } from './look';

const PKG = 'UX-08';

const smallCatalog = Object.fromEntries(
  ['input_fastq', 'fastp', 'string_primitive', 'string_operations', 'debug', 'math', 'integer_primitive'].map(id => [id, catalog[id]]),
);

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown>; ui?: Record<string, unknown> }
interface TemplateEdge { id: string; from: { node: string; output: string }; to: { node: string; input: string } }

// Reads into fastp; a String into String Operations' text, then into Debug; an
// Integer and a Math on their own. The second row is spaced for drags.
const nodes: TemplateNode[] = [
  { id: 'reads', type: 'input_fastq', position: [0, 0], params: {} },
  { id: 'trim', type: 'fastp', position: [320, 0], params: {} },
  { id: 'text', type: 'string_primitive', position: [0, 360], params: { value: 'hello' } },
  { id: 'ops', type: 'string_operations', position: [320, 360], params: { operation: 'concat', delimiter: '-' } },
  { id: 'show', type: 'debug', position: [640, 360], params: {} },
  { id: 'number', type: 'integer_primitive', position: [640, 0], params: { value: 7 } },
];
const edges: TemplateEdge[] = [
  { id: 'e1', from: { node: 'reads', output: 'reads' }, to: { node: 'trim', input: 'reads' } },
  { id: 'e2', from: { node: 'text', output: 'value' }, to: { node: 'ops', input: 'string' } },
  { id: 'e3', from: { node: 'ops', output: 'result' }, to: { node: 'show', input: 'value' } },
];
const workflow = { version: '2.0', app: 'bionodulo', name: 'Connections', description: '', groups: [], nodes, edges };

const routes: ApiRoutes = {
  '/object_info': smallCatalog,
  '/workflow_templates': { templates: [{
    id: 'connections', name: 'Connections', filename: 'connections.json', description: '', category: 'Testing', tags: [], tools: [],
    node_count: nodes.length,
  }] },
  '/workflow_templates/connections.json': workflow,
};

type Ids = Record<string, string>;

/** Opens the template through its link; its nodes get fresh ids ending in their index, mapped back here. */
async function openTemplate(editorHost: EditorHost, page: Page): Promise<Ids> {
  editorHost.api(routes);
  await editorHost.open('/?template=connections');
  await expect(page.locator('.react-flow__node')).toHaveCount(nodes.length);
  await expect(page.locator('.react-flow__edge')).toHaveCount(edges.length);
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  return Object.fromEntries(nodes.map((node, index) => [
    node.id, loaded.find(candidate => candidate.startsWith(`${node.type}_`) && candidate.endsWith(`_${index}`)) ?? node.id,
  ]));
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const port = (page: Page, id: string, dir: 'in' | 'out', name: string) => node(page, id).locator(`.react-flow__handle[data-port="${dir}:${name}"]`);
const peek = (page: Page) => page.locator('.island-peek');

async function center(locator: Locator) {
  const box = (await locator.boundingBox())!;
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

/** Starts a link at a port and holds it at `to`; the caller lets go. */
async function holdLink(page: Page, from: Locator, to: { x: number; y: number }) {
  const start = await center(from);
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(start.x + 12, start.y + 4, { steps: 3 });
  await page.mouse.move(to.x, to.y, { steps: 12 });
}

/** The middle of a link, on screen. */
async function midpointOf(edge: Locator) {
  return edge.locator('.react-flow__edge-path').evaluate(el => {
    const path = el as SVGPathElement;
    const point = path.getPointAtLength(path.getTotalLength() / 2);
    const screen = point.matrixTransform(path.getScreenCTM()!);
    return { x: screen.x, y: screen.y };
  });
}

async function dragLink(page: Page, from: Locator, to: Locator) {
  await holdLink(page, from, await center(to));
  await page.mouse.up();
}

/** The camera at 100 %, then panned (a middle-button drag) so the graph starts near the canvas's top-left corner. */
async function actualSize(page: Page) {
  const pane = page.locator('.react-flow__pane');
  await pane.click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('Control+0');
  await expect.poll(async () => (await page.locator('.react-flow__viewport').getAttribute('style')) ?? '').toContain('scale(1)');
  const area = (await pane.boundingBox())!;
  const graph = await page.locator('.react-flow__node').evaluateAll(els => ({
    x: Math.min(...els.map(el => el.getBoundingClientRect().left)),
    y: Math.min(...els.map(el => el.getBoundingClientRect().top)),
  }));
  const from = { x: area.x + area.width / 2, y: area.y + area.height / 2 };
  await page.mouse.move(from.x, from.y);
  await page.mouse.down({ button: 'middle' });
  await page.mouse.move(from.x + (area.x + 60 - graph.x), from.y + (area.y + 70 - graph.y), { steps: 8 });
  await page.mouse.up({ button: 'middle' });
  await expect.poll(async () => Math.round((await node(page, await page.locator('.react-flow__node').first().getAttribute('data-id') ?? '').boundingBox())?.y ?? 0))
    .toBeGreaterThan(area.y);
}

test('ports wear the colour of their type, the colour of their links, and no dot touches a label', async ({ editorHost, page }) => {
  const ids = await openTemplate(editorHost, page);
  await actualSize(page);

  // A port and the link leaving it are drawn in one colour.
  const reads = port(page, ids.reads, 'out', 'reads');
  const linkColour = await page.locator(`.react-flow__edge[aria-label="${ids.reads} → ${ids.trim}"] .react-flow__edge-path`)
    .evaluate(path => getComputedStyle(path).stroke);
  const dotColour = await reads.evaluate(el => getComputedStyle(el).backgroundColor);
  expect(dotColour).toBe(linkColour);
  // A free port is a ring in its colour, a linked one is filled.
  const free = port(page, ids.trim, 'out', 'report');
  expect(await free.evaluate(el => getComputedStyle(el).borderTopColor)).not.toBe(await free.evaluate(el => getComputedStyle(el).backgroundColor));

  // No port dot covers its label: inputs, outputs and parameter rows.
  for (const row of await page.locator('.bio-node-port').all()) {
    const label = row.locator('.bio-node-port-label');
    if (await label.count()) await expectNoOverlap(row.locator('.react-flow__handle'), label);
  }
  await node(page, ids.ops).hover();
  for (const row of await node(page, ids.ops).locator('.bio-widget-wrap').all()) {
    await expectNoOverlap(row.locator('.react-flow__handle'), row.locator('.bio-widget-label'));
  }
  // Port labels and parameter labels start at one x per node.
  const lefts = await node(page, ids.trim).locator('.bio-node-port-in .bio-node-port-label, .bio-widget-label')
    .evaluateAll(els => els.map(el => Math.round(el.getBoundingClientRect().left)));
  expect(new Set(lefts).size).toBe(1);
  await page.mouse.move(5, 5);
  await look(page, PKG, '1-template-100');
});

test('while a link is drawn, ports it does not fit are dimmed, parameter points show and the line has the type colour', async ({ editorHost, page }) => {
  const ids = await openTemplate(editorHost, page);
  await actualSize(page);
  // Away from the pointer and outside a drag, a parameter's point is hidden.
  await page.mouse.move(5, 5);
  await expect.poll(() => port(page, ids.ops, 'in', 'delimiter').evaluate(el => getComputedStyle(el).opacity)).toBe('0');
  const from = port(page, ids.reads, 'out', 'read1');
  const pane = (await page.locator('.react-flow__pane').boundingBox())!;
  await holdLink(page, from, { x: pane.x + pane.width * 0.62, y: pane.y + pane.height * 0.12 });

  const host = page.locator('.workflow-canvas-host');
  await expect(host).toHaveAttribute('data-drag-dir', 'source');
  await expect(host).toHaveAttribute('data-drag-type', 'FASTQ');
  // fastp's reads take FASTQ; its threads (INT) and every output do not.
  await expect(port(page, ids.trim, 'in', 'reads')).not.toHaveAttribute('data-port-dim', '');
  await expect(port(page, ids.trim, 'in', 'threads')).toHaveAttribute('data-port-dim', '');
  await expect(port(page, ids.trim, 'out', 'report')).toHaveAttribute('data-port-dim', '');
  expect(Number(await port(page, ids.trim, 'in', 'threads').evaluate(el => getComputedStyle(el).opacity))).toBeLessThan(0.5);
  // Parameter connection points show on every node while a link is drawn, dimmed when the link does not fit.
  await expect.poll(() => port(page, ids.ops, 'in', 'delimiter').evaluate(el => Number(getComputedStyle(el).opacity))).toBeGreaterThan(0.3);
  const line = page.locator('.react-flow__connection-path');
  expect(await line.evaluate(el => getComputedStyle(el).stroke))
    .toBe(await from.evaluate(el => getComputedStyle(el).borderTopColor));
  await look(page, PKG, '2-drag-fastq');
  await page.mouse.up();
  await page.keyboard.press('Escape');
  await expect(host).not.toHaveAttribute('data-drag-dir', 'source');
});

test('a link dropped on a parameter\'s connection point links it; the field gives way to "linked" and comes back with its value', async ({ editorHost, page }) => {
  const ids = await openTemplate(editorHost, page);
  await actualSize(page);
  const delimiter = node(page, ids.ops).locator('[data-widget="delimiter"]');
  await expect(delimiter.locator('input')).toHaveValue('-');

  await node(page, ids.ops).hover();
  await dragLink(page, port(page, ids.number, 'out', 'value'), port(page, ids.ops, 'in', 'delimiter'));

  await expect(page.locator('.react-flow__edge')).toHaveCount(4);
  await expect(delimiter.locator('.bio-linked-pill')).toHaveText('linked');
  await expect(delimiter.locator('input')).toHaveCount(0);
  await expect(port(page, ids.ops, 'in', 'delimiter')).toHaveClass(/connected/);
  await expectInside(delimiter.locator('.bio-linked-pill'), node(page, ids.ops));
  await page.mouse.move(5, 5);
  await look(page, PKG, '3-linked-parameter');

  // INT into a text parameter is unusual: said, with the whole text on at most three lines.
  const title = peek(page).locator('.island-peek-title');
  await expect(title).toContainText('Unusual connection');
  const message = peek(page).locator('.is-message');
  await expect(message).toContainText('the run will report the real error if not');
  const lines = await message.evaluate(el => Math.round(el.scrollHeight / parseFloat(getComputedStyle(el).lineHeight)));
  expect(lines).toBeLessThanOrEqual(3);
  expect(await message.evaluate(el => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
  await look(page, PKG, '5b-unusual-connection-toast');

  // Undo takes the link away; the field comes back with the value it had.
  await peek(page).getByRole('button', { name: 'Undo' }).click();
  await expect(page.locator('.react-flow__edge')).toHaveCount(3);
  await expect(delimiter.locator('input')).toHaveValue('-');
});

test('a refused link says why: a loop, an output to an output, the node itself', async ({ editorHost, page }) => {
  const ids = await openTemplate(editorHost, page);
  await actualSize(page);

  // Drawn over a port that would close a loop, that port has a red ring.
  const loopTarget = port(page, ids.text, 'in', 'value');
  await node(page, ids.text).hover();
  await holdLink(page, port(page, ids.show, 'out', 'value'), await center(loopTarget));
  await expect(loopTarget).toHaveClass(/connectingto/);
  await expect(loopTarget).not.toHaveClass(/valid/);
  expect(await loopTarget.evaluate(el => getComputedStyle(el).borderTopColor)).toBe('rgb(220, 38, 38)');
  await page.mouse.up();
  const title = peek(page).locator('.island-peek-title');
  await expect(title).toContainText('That would create a loop: String already feeds Debug.');
  await expect(page.locator('.react-flow__edge')).toHaveCount(3);
  await page.mouse.move(5, 5);
  await look(page, PKG, '5a-refused-loop-toast');
  expect(await title.evaluate(el => el.scrollHeight <= el.clientHeight + 1)).toBe(true);
  await expectContrast(title, 4.5);

  // Let go of on the body of a node it would loop to: the same message.
  await dragLink(page, port(page, ids.show, 'out', 'value'), node(page, ids.text).locator('.bio-node-header'));
  await expect(title).toContainText('That would create a loop: String already feeds Debug.');

  await dragLink(page, port(page, ids.text, 'out', 'value'), port(page, ids.number, 'out', 'value'));
  await expect(title).toContainText('Connect an output to an input.');

  await node(page, ids.ops).hover();
  await dragLink(page, port(page, ids.ops, 'out', 'result'), port(page, ids.ops, 'in', 'delimiter'));
  await expect(title).toContainText('A node cannot feed itself.');
  await expect(page.locator('.react-flow__edge')).toHaveCount(3);
});

test('resting on a port or a parameter explains it in one tooltip inside the window; none with tooltips off', async ({ editorHost, page }) => {
  const ids = await openTemplate(editorHost, page);
  await actualSize(page);
  const tooltip = page.getByRole('tooltip');

  await port(page, ids.reads, 'out', 'reads').hover();
  await expect(tooltip).toHaveCount(1);
  // The port's label and its type in words, not the key and the type constant.
  await expect(tooltip).toContainText('ReadsFASTQ list');
  await expectInside(tooltip, page.locator('body'));
  await expectContrast(tooltip.locator('.canvas-tip-type'), 4.5);
  await look(page, PKG, '4a-tooltip-port');

  await node(page, ids.trim).locator('[data-widget="threads"] .bio-widget-label').hover();
  await expect(tooltip).toContainText('threads');
  await expect(tooltip).toContainText('Range: 1 to 16');
  await expectInside(tooltip, page.locator('body'));
  await look(page, PKG, '4b-tooltip-parameter');

  await node(page, ids.trim).locator('[data-node-title]').hover();
  await expect(tooltip).toContainText('Needs: fastp');
  // No native title doubles it.
  expect(await node(page, ids.trim).locator('[title]').evaluateAll(els => els.map(el => el.getAttribute('title')))).not.toContain('fastp Trim');

  // Settings > Tooltips off: nothing shows.
  await page.mouse.move(5, 5);
  await page.keyboard.press('Control+,');
  await page.getByRole('searchbox', { name: 'Search settings' }).fill('tooltips');
  await page.getByRole('switch', { name: /^Tooltips/ }).click();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('searchbox', { name: 'Search settings' })).toHaveCount(0);
  await port(page, ids.reads, 'out', 'reads').hover();
  await page.waitForTimeout(900);
  await expect(tooltip).toHaveCount(0);
});

test('a selected link is drawn thicker; the node menu has no Add input and Settings no All parameter inputs', async ({ editorHost, page }) => {
  const ids = await openTemplate(editorHost, page);
  await actualSize(page);
  const width = (edge: Locator) => edge.locator('.react-flow__edge-path').evaluate(el => parseFloat(getComputedStyle(el).strokeWidth));
  const [first, second] = [page.locator('.react-flow__edge').nth(0), page.locator('.react-flow__edge').nth(1)];
  const before = await width(first);
  const middle = await midpointOf(first);
  await page.mouse.click(middle.x, middle.y);
  await expect(first).toHaveClass(/selected/);
  expect(await width(first)).toBeGreaterThanOrEqual(3);
  expect(await width(first)).toBeGreaterThan(before);
  expect(await width(second)).toBe(before);

  await node(page, ids.ops).locator('.bio-node-header').click({ button: 'right' });
  await expect(page.getByRole('menu').first()).toBeVisible();
  await expect(page.getByRole('menuitem', { name: /Add input/ })).toHaveCount(0);
  await page.keyboard.press('Escape');

  await page.keyboard.press('Control+,');
  await page.getByRole('searchbox', { name: 'Search settings' }).fill('parameter');
  await expect(page.getByText('Show all parameter inputs')).toHaveCount(0);
});

test('Toggle links hides every link and says so; Show links brings them back', async ({ editorHost, page }) => {
  editorHost.beforeLoad(target => target.addInitScript(() => {
    localStorage.setItem('bionodulo.settings', JSON.stringify({ 'bionodulo.linksHidden': true }));
  }));
  // Hidden, the links are still there: the template opens with all of them.
  await openTemplate(editorHost, page);
  const chip = page.getByRole('status').filter({ hasText: 'Links hidden' });
  await expect(chip).toBeVisible();
  await expect(page.locator('.react-flow__edges')).toBeHidden();
  await expectInside(chip, page.locator('.react-flow__pane'));
  await look(page, PKG, '6-links-hidden');
  await chip.getByRole('button', { name: 'Show links' }).click();
  await expect(page.locator('.react-flow__edge').first()).toBeVisible();
  await expect(chip).toHaveCount(0);
});

test('a stored workflow opened before the node catalogue arrives logs no React Flow error', async ({ editorHost, page }) => {
  const errors: string[] = [];
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  editorHost.api({
    '/object_info': async () => {
      await new Promise(resolve => setTimeout(resolve, 1500));
      return smallCatalog;
    },
  });
  editorHost.beforeLoad(target => target.addInitScript(stored => {
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ version: 1, activeIndex: 0, workflows: [stored] }));
  }, { ...workflow, id: 'stored', name: 'Stored', outputs: {}, nodes: nodes.slice(2, 5), edges: edges.slice(1) }));
  await editorHost.open('/');
  await expect(page.locator('.react-flow__edge')).toHaveCount(2, { timeout: 15_000 });
  await page.waitForTimeout(500);
  expect(errors.filter(text => text.includes('008'))).toEqual([]);
});
