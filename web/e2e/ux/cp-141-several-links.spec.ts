import { readFileSync } from 'node:fs';
import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectInside, look, settled } from './look';
import { openExport } from './pictures';

// Several results drawn into one report: an input made to gather values keeps
// every link, its port says so, and the Inspector lists the links in the order
// of the run. An input for one value still gives its link up. Nothing is run.

const PKG = 'CP-141';

const smallCatalog = Object.fromEntries(['input_file', 'html_report', 'data_validator'].map(id => [id, catalog[id]]));

interface Link { id: string; from: { node: string; output: string }; to: { node: string; input: string }; order?: number }

const file = (id: string, title: string, y: number) => ({
  id, type: 'input_file', position: [0, y] as [number, number], params: { file: `data/${id}.tsv` }, ui: { title },
});
const workflow = {
  id: 'several', version: '2.0', app: 'bionodulo', name: 'Several links', description: '', outputs: {}, parameters: [],
  nodes: [
    file('reads', 'Reads table', 0),
    file('variants', 'Variants table', 260),
    file('samples', 'Samples table', 520),
    { id: 'report', type: 'html_report', position: [420, 0], params: { title: 'Study' }, ui: { title: 'Study report' } },
    { id: 'check', type: 'data_validator', position: [420, 460], params: {}, ui: { title: 'Check the file' } },
  ],
  edges: [] as Link[],
};

/** Opens the editor with this workflow stored in this browser, once: a reload shows what the editor stored. */
async function openStored(editorHost: EditorHost, page: Page, edges: Link[] = [], nodes: unknown[] = workflow.nodes) {
  editorHost.api({ '/object_info': smallCatalog });
  editorHost.beforeLoad(target => target.addInitScript(record => {
    if (sessionStorage.getItem('cp141.seeded')) return;
    sessionStorage.setItem('cp141.seeded', '1');
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify(record));
  }, { version: 1, activeIndex: 0, workflows: [{ ...workflow, nodes, edges }] }));
  await editorHost.open('/');
  await expect(page.locator('.react-flow__node')).toHaveCount(nodes.length);
  await expect(page.locator('.react-flow__edge')).toHaveCount(edges.length);
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const port = (page: Page, id: string, dir: 'in' | 'out', name: string) => node(page, id).locator(`.react-flow__handle[data-port="${dir}:${name}"]`);
const links = (page: Page) => page.locator('.react-flow__edge');
const peek = (page: Page) => page.locator('.island-peek[data-tone]');
const list = (page: Page) => page.getByRole('region', { name: 'Links into Tables' });
const listed = (page: Page) => list(page).locator('.inspector-link-source');

async function center(locator: Locator) {
  const box = (await locator.boundingBox())!;
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

async function dragLink(page: Page, from: Locator, to: Locator) {
  const start = await center(from);
  const end = await center(to);
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(start.x + 12, start.y + 4, { steps: 3 });
  await page.mouse.move(end.x, end.y, { steps: 12 });
  await page.mouse.up();
}

/** The links into an input as this browser stores them, by their sources in the order of the list. */
async function stored(page: Page, input = 'tables'): Promise<string[]> {
  return page.evaluate(name => {
    const record = JSON.parse(localStorage.getItem('bionodulo.local.workflows') ?? '{}') as { workflows: Array<{ edges: Link[] }> };
    return record.workflows[0].edges.filter(edge => edge.to.input === name).map(edge => edge.from.node);
  }, input);
}

/** How far the end of each link into a port lies from the middle of that port, in screen pixels. */
async function endsOff(page: Page, handle: Locator, targetId: string): Promise<number[]> {
  const middle = await center(handle);
  const ends = await page.locator(`.react-flow__edge[aria-label$="→ ${targetId}"] .react-flow__edge-path`).evaluateAll(paths => paths.map(element => {
    const path = element as SVGPathElement;
    const end = path.getPointAtLength(path.getTotalLength()).matrixTransform(path.getScreenCTM()!);
    return { x: end.x, y: end.y };
  }));
  // React Flow ends a link on the outer edge of the port, half a port left of its middle.
  return ends.map(end => Math.abs(end.y - middle.y));
}

test('two files drawn into a report\'s tables both stay, in an order the Inspector changes and a reload keeps', async ({ editorHost, page }) => {
  // Two page loads and two looks; the first page of a cold dev server took 15 s of the usual 30.
  test.slow();
  await openStored(editorHost, page);
  await dragLink(page, port(page, 'reads', 'out', 'file'), port(page, 'report', 'in', 'tables'));
  await expect(links(page)).toHaveCount(1);
  await expect(peek(page)).toHaveCount(0);
  await dragLink(page, port(page, 'variants', 'out', 'file'), port(page, 'report', 'in', 'tables'));
  await expect(links(page)).toHaveCount(2);
  await expect(peek(page)).toContainText('Tables now has 2 links, used in the order they were drawn');
  await expect(peek(page).getByRole('button', { name: 'Keep only the new one' })).toBeVisible();
  await expect.poll(() => stored(page)).toEqual(['reads', 'variants']);
  await look(page, PKG, '1-second-link');

  await node(page, 'report').locator('.bio-node-title').click();
  await page.keyboard.press('F4');
  await expect(listed(page)).toHaveText(['Reads table', 'Variants table']);
  // The whole list is in sight, its title too, above the parameters.
  const block = page.locator('.inspector-gathered');
  expect(await block.evaluate(element => element.scrollHeight - element.clientHeight)).toBe(0);
  await expectInside(list(page), page.getByRole('complementary', { name: 'Inspector' }));
  await list(page).getByRole('button', { name: 'Move Variants table up in the list' }).focus();
  await page.keyboard.press('Enter');
  await expect(listed(page)).toHaveText(['Variants table', 'Reads table']);
  await expect(list(page).getByRole('button', { name: 'Move Variants table down in the list' })).toBeFocused();
  await expect.poll(() => stored(page)).toEqual(['variants', 'reads']);
  await look(page, PKG, '2-inspector-list');

  await page.reload({ waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  await expect(links(page)).toHaveCount(2);
  await node(page, 'report').locator('.bio-node-title').click();
  if (await list(page).count() === 0) await page.keyboard.press('F4');
  await expect(listed(page)).toHaveText(['Variants table', 'Reads table']);

  const download = page.waitForEvent('download');
  await page.locator('.react-flow__pane').click({ position: { x: 8, y: 8 } });
  await page.keyboard.press('Control+s');
  const saved = JSON.parse(readFileSync((await (await download).path())!, 'utf8')) as { edges: Link[] };
  expect(saved.edges.map(edge => edge.from.node)).toEqual(['variants', 'reads']);
});

test('a list of thirty links scrolls inside itself and leaves the parameters their room', async ({ editorHost, page }) => {
  const files = Array.from({ length: 30 }, (_, index) => file(`f${index}`, `Table ${index + 1}`, index * 200));
  const report = workflow.nodes.find(item => item.id === 'report')!;
  await openStored(editorHost, page, files.map(({ id }) => (
    { id: `${id}-tables`, from: { node: id, output: 'file' }, to: { node: 'report', input: 'tables' } })), [...files, report]);
  await node(page, 'report').click();
  await page.keyboard.press('F4');
  await expect(listed(page)).toHaveCount(30);
  const rows = list(page).locator('ol');
  expect(await rows.evaluate(element => element.scrollHeight > element.clientHeight)).toBe(true);
  const inspector = page.getByRole('complementary', { name: 'Inspector' });
  await expectInside(rows, inspector);
  await expectInside(inspector.getByRole('searchbox'), inspector);
  expect((await inspector.locator('.inspector-scroll').boundingBox())!.height).toBeGreaterThan(200);
  // A row far down comes into sight with the keyboard.
  const last = list(page).getByRole('button', { name: 'Move Table 30 up in the list' });
  await last.focus();
  await expectInside(last, rows);
  await page.keyboard.press('Enter');
  await expect(listed(page).nth(28)).toHaveText('Table 30');
  await expect(last).toBeFocused();
  await look(page, PKG, '6-thirty-links');
});

test('a second link into an input for one value replaces the first, with Undo', async ({ editorHost, page }) => {
  await openStored(editorHost, page);
  await dragLink(page, port(page, 'variants', 'out', 'file'), port(page, 'check', 'in', 'input'));
  await expect(links(page)).toHaveCount(1);
  await dragLink(page, port(page, 'samples', 'out', 'file'), port(page, 'check', 'in', 'input'));
  await expect(peek(page)).toContainText('Replaced the link from Variants table (file)');
  await expect(links(page)).toHaveCount(1);
  await expect.poll(() => stored(page, 'input')).toEqual(['samples']);
  await peek(page).getByRole('button', { name: 'Undo' }).click();
  await expect.poll(() => stored(page, 'input')).toEqual(['variants']);
});

for (const palette of ['light', 'dark']) {
  test(`the port of such an input is an upright pill the links end on, in the ${palette} theme and the picture`, async ({ editorHost, page, context }) => {
    await context.addInitScript(name => localStorage.setItem('bionodulo.palette', name), palette);
    const into = (from: string, input: string, id = `${from}-${input}`): Link => ({ id, from: { node: from, output: 'file' }, to: { node: 'report', input } });
    await openStored(editorHost, page, [into('reads', 'tables'), into('variants', 'tables'), into('samples', 'tables')]);
    const tables = port(page, 'report', 'in', 'tables');
    const shape = (handle: Locator) => handle.evaluate(element => {
      const { width, height } = (element as HTMLElement).getBoundingClientRect();
      return Math.round((height / width) * 10) / 10;
    });
    expect(await shape(tables)).toBe(1.6);
    expect(await shape(port(page, 'report', 'in', 'images'))).toBe(1.6);
    expect(await shape(port(page, 'check', 'in', 'input'))).toBe(1);
    expect(await shape(port(page, 'report', 'out', 'html_report'))).toBe(1);

    // Its middle is the middle of its row, and the label stays clear of it.
    const row = node(page, 'report').locator('.bio-node-port-in').nth(1);
    const label = (await row.locator('.bio-node-port-label').boundingBox())!;
    const pill = (await tables.boundingBox())!;
    expect(Math.abs((await center(tables)).y - (await center(row)).y)).toBeLessThanOrEqual(1);
    expect(pill.x + pill.width).toBeLessThanOrEqual(label.x + 1);

    // React Flow measures the port: the links end in its middle at every zoom.
    await page.locator('.react-flow__pane').click({ position: { x: 8, y: 8 } });
    await page.keyboard.press('Control+0');
    await settled(page, { quietFrames: 10 });
    await look(page, PKG, `3-pill-100-${palette}`);
    for (const off of await endsOff(page, tables, 'report')) expect(off).toBeLessThanOrEqual(1);
    const area = (await page.locator('.react-flow__pane').boundingBox())!;
    await page.mouse.move(area.x + area.width / 2, area.y + area.height / 2);
    const zoom = async () => page.locator('.react-flow__viewport').evaluate(element => new DOMMatrix(getComputedStyle(element).transform).a);
    while (await zoom() > 0.6) {
      await page.keyboard.down('Control');
      await page.mouse.wheel(0, 60);
      await page.keyboard.up('Control');
      await settled(page, { quietFrames: 10 });
    }
    await look(page, PKG, `4-pill-60-${palette}`);
    for (const off of await endsOff(page, tables, 'report')) expect(off).toBeLessThanOrEqual(1);

    // Collapsed, all ports share one spot: a dot like the others, with every link on it.
    await node(page, 'report').locator('.bio-node-title').click();
    await page.keyboard.press('Alt+c');
    await expect(node(page, 'report').locator('.bio-node-collapsed')).toHaveCount(1);
    expect(await shape(tables)).toBe(1);
    await expect(links(page)).toHaveCount(3);
    await page.keyboard.press('Control+z');
    await expect(node(page, 'report').locator('.bio-node-collapsed')).toHaveCount(0);
    for (const off of await endsOff(page, tables, 'report')) expect(off).toBeLessThanOrEqual(1);

    await openExport(page);
    const svg = await page.evaluate(async source => {
      const load = (path: string) => import(/* @vite-ignore */ path);
      const { exportPicture } = await load('/src/utils/workflowPicture.ts');
      const { normalizeObjectInfo } = await load('/src/hooks/data/useObjectInfo.ts');
      const objectInfo = normalizeObjectInfo(await (await fetch('/api/object_info')).json());
      return decodeURIComponent(exportPicture(source, { objectInfo }).svg);
    }, workflow);
    expect(svg.match(/<g class="node-pills"/g)).toHaveLength(1);
    await look(page, PKG, `5-export-${palette}`);
  });
}
