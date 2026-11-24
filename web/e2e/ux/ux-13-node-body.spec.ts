import { readFileSync } from 'node:fs';
import type { Locator, Page } from '@playwright/test';
import { catalog, expect, test, type ApiRoutes, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, look } from './look';

const PKG = 'UX-13';

const smallCatalog = Object.fromEntries([
  'input_fastq', 'fastp', 'string_primitive', 'string_operations', 'debug', 'integer_primitive', 'input_file', 'note',
].map(id => [id, catalog[id]]));

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown>; ui?: Record<string, unknown> }
interface TemplateEdge { id: string; from: { node: string; output: string }; to: { node: string; input: string } }
interface Workflow { name: string; nodes: TemplateNode[]; edges: TemplateEdge[]; groups?: unknown[] }

const workflowOf = (name: string, nodes: TemplateNode[], edges: TemplateEdge[] = []): Workflow => ({ name, nodes, edges, groups: [] });

// A fastp fed by its reads, String Operations over a Debug, a String beside a
// Debug, an Integer, an Input File and a note.
const body = workflowOf('Node body', [
  { id: 'reads', type: 'input_fastq', position: [0, 0], params: {} },
  { id: 'trim', type: 'fastp', position: [300, 0], params: {} },
  { id: 'ops', type: 'string_operations', position: [0, 340], params: { operation: 'concat' } },
  { id: 'show', type: 'debug', position: [0, 600], params: {} },
  { id: 'text', type: 'string_primitive', position: [600, 340], params: { value: 'hello' } },
  { id: 'flag', type: 'debug', position: [900, 340], params: {} },
  { id: 'num', type: 'integer_primitive', position: [600, 600], params: { value: 3 } },
  { id: 'file', type: 'input_file', position: [600, 0], params: {} },
  { id: 'note', type: 'note', position: [900, 0], params: { text: 'Trim the reads, then check them.' } },
], [
  { id: 'e1', from: { node: 'reads', output: 'reads' }, to: { node: 'trim', input: 'reads' } },
  { id: 'e2', from: { node: 'ops', output: 'result' }, to: { node: 'show', input: 'value' } },
]);

// Nodes of categories with a light colour (amber, green, cyan) and a dark one
// (slate, deep teal), and a reroute.
const headers = workflowOf('Header colours', [
  { id: 'amber', type: 'fastp', position: [0, 0], params: {} },
  { id: 'green', type: 'assembly_stats', position: [260, 0], params: {} },
  { id: 'cyan', type: 'macs2_callpeak', position: [520, 0], params: {} },
  { id: 'slate', type: 'file_info', position: [780, 0], params: {} },
  { id: 'dark', type: 'html_report', position: [1040, 0], params: {} },
  { id: 'dot', type: 'reroute', position: [1300, 40], params: {} },
]);

// Three shipped templates, the largest among them.
const SHIPPED = ['robust_designer', 'rna_seq_pipeline', 'metagenomics_pipeline'];
const shipped = Object.fromEntries(SHIPPED.map(id => [id,
  JSON.parse(readFileSync(new URL(`../../../templates/${id}.json`, import.meta.url), 'utf8')) as Workflow]));

const TEMPLATES: Record<string, Workflow> = { body, headers, ...shipped };

const routes = (objectInfo: object): ApiRoutes => ({
  '/object_info': objectInfo,
  '/workflow_templates': {
    templates: Object.entries(TEMPLATES).map(([id, workflow]) => ({
      id, name: workflow.name, filename: `${id}.json`, description: '', category: 'Testing', tags: [], tools: [],
      node_count: workflow.nodes.length,
    })),
  },
  ...Object.fromEntries(Object.entries(TEMPLATES).map(([id, workflow]) => [`/workflow_templates/${id}.json`, workflow])),
  '/workspace/root': { root: 'D:\\workspace' },
  '/workspace/files': request => (new URL(request.url()).searchParams.get('path') === 'data'
    ? { path: 'data', entries: [
      { name: 'counts.tsv', path: 'data\\counts.tsv', type: 'file', size: 40 },
      { name: 'reference_genome_with_a_rather_long_file_name.fasta', path: 'data\\reference_genome_with_a_rather_long_file_name.fasta', type: 'file', size: 9 },
    ] }
    : { path: '.', entries: [{ name: 'data', path: 'data', type: 'directory' }] }),
});

type Ids = Record<string, string>;

/** Opens a workflow through its template link; its nodes get fresh ids ending in their index, mapped back here. */
async function openWorkflow(editorHost: EditorHost, page: Page, id: string, objectInfo: object = smallCatalog): Promise<Ids> {
  editorHost.api(routes(objectInfo));
  await editorHost.open(`/?template=${id}`);
  const workflow = TEMPLATES[id];
  await expect(page.locator('.react-flow__node').first()).toBeVisible();
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  return Object.fromEntries(workflow.nodes.map((node, index) => [
    node.id, loaded.find(candidate => candidate.startsWith(`${node.type}_`) && candidate.endsWith(`_${index}`)) ?? node.id,
  ]));
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const rows = (page: Page, id: string) => node(page, id).locator('[data-widget]');
const field = (page: Page, id: string, key: string) => node(page, id).locator(`[data-widget="${key}"] :is(input, select, textarea)`).first();
const zoomOf = async (page: Page) => Number((await page.locator('.react-flow__viewport')
  .evaluate(el => (el as HTMLElement).style.transform)).match(/scale\(([\d.]+)\)/)?.[1]);

/** Selects a node by its header and frames it, at 100 % when it fits. */
async function frame(page: Page, id: string) {
  const header = (await node(page, id).locator('.bio-node-header').boundingBox())!;
  await page.mouse.click(header.x + header.width - 10, header.y + header.height / 2);
  await page.keyboard.press('Shift+2');
  await page.waitForTimeout(300);
}

/** Zooms with Ctrl+wheel about the middle of the graph until the zoom is near `target`. */
async function zoomTo(page: Page, target: number) {
  const middle = await page.locator('.react-flow__node').evaluateAll(els => {
    const rects = els.map(el => el.getBoundingClientRect());
    return {
      x: (Math.min(...rects.map(r => r.left)) + Math.max(...rects.map(r => r.right))) / 2,
      y: (Math.min(...rects.map(r => r.top)) + Math.max(...rects.map(r => r.bottom))) / 2,
    };
  });
  const pane = (await page.locator('.react-flow__pane').boundingBox())!;
  await page.mouse.move(Math.min(Math.max(middle.x, pane.x + 20), pane.x + pane.width - 20), Math.min(Math.max(middle.y, pane.y + 20), pane.y + pane.height - 20));
  for (let i = 0; i < 80 && Math.abs(await zoomOf(page) - target) > 0.02; i += 1) {
    await page.keyboard.down('Control');
    await page.mouse.wheel(0, (await zoomOf(page)) > target ? 20 : -20);
    await page.keyboard.up('Control');
  }
}

function watchConsole(page: Page): string[] {
  const errors: string[] = [];
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()); });
  return errors;
}

async function leftOf(locator: Locator) {
  return Math.round((await locator.boundingBox())!.x);
}

test('a fastp node at 100 %: 12 px labels and fields in two columns, cut labels end in an ellipsis, the dot gutter is clear', async ({ editorHost, page }) => {
  const errors = watchConsole(page);
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.trim);
  expect(await zoomOf(page)).toBe(1);
  const trim = node(page, ids.trim);
  await expect(rows(page, ids.trim)).toHaveCount(6);

  const labels = trim.locator('.bio-widget-label');
  const controls = trim.locator('.bio-widget > :not(.bio-widget-label)');
  for (const label of await labels.all()) {
    await expect(label).toHaveCSS('font-size', '12px');
    await expect(label).toHaveCSS('text-overflow', 'ellipsis');
  }
  for (const input of await trim.locator('.bio-widget input[type="text"]').all()) await expect(input).toHaveCSS('font-size', '12px');
  // Every control of the node starts at one x, and every label at another.
  expect(new Set(await Promise.all((await controls.all()).map(leftOf))).size).toBe(1);
  expect(new Set(await Promise.all((await labels.all()).map(leftOf))).size).toBe(1);
  // Words, not keys; the one that does not fit is cut with an ellipsis and its tooltip has it whole.
  await expect(labels).toHaveText(['Threads', 'Compression', 'Qualified quality Phred', 'Cut front', 'Cut tail', 'Length required']);
  const phred = trim.locator('[data-widget="qualified_quality_phred"] .bio-widget-label');
  await phred.hover();
  await expect(page.getByRole('tooltip')).toContainText('Qualified quality Phred');
  await expect(page.getByRole('tooltip')).toContainText('qualified_quality_phred');
  await page.mouse.move(5, 5);
  for (const row of await trim.locator('.bio-widget-wrap').all()) {
    await expectNoOverlap(row.locator('.react-flow__handle'), row.locator('.bio-widget-label'));
  }
  await expect(trim.locator('.bio-node-port-label')).toHaveText(['Reads', 'Trimmed reads', 'Report', 'JSON report']);
  await look(page, PKG, '1-fastp-100');
  expect(errors.filter(line => line.includes('008'))).toEqual([]);
});

test('every control of a node starts at one x and the label column is as wide as its longest label, hidden rows included, within half the body; opening "N more" moves no column; no node changes size', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.ops);
  const columnsOf = (key: string) => node(page, ids[key]).locator('.bio-node-widgets').evaluate(body => {
    const label = body.querySelector<HTMLElement>('.bio-widget:not(.bio-widget-block):not(.bio-widget-file) .bio-widget-label')!;
    const control = label.parentElement!.querySelector<HTMLElement>(':scope > :not(.bio-widget-label)')!;
    return { labelX: Math.round(label.getBoundingClientRect().left), controlX: Math.round(control.getBoundingClientRect().left) };
  });
  const closed = await columnsOf('ops');
  await node(page, ids.ops).getByRole('button', { name: '14 more' }).click();
  await expect(rows(page, ids.ops)).toHaveCount(16);
  expect(await columnsOf('ops'), 'opening "14 more" moved a column').toEqual(closed);
  for (const key of ['trim', 'ops', 'num', 'flag']) {
    const columns = await node(page, ids[key]).locator('.bio-node-widgets').evaluate(body => {
      const rowsOf = [...body.querySelectorAll<HTMLElement>('.bio-widget:not(.bio-widget-block):not(.bio-widget-file)')];
      const labels = rowsOf.map(row => row.querySelector<HTMLElement>('.bio-widget-label')!);
      // The labels of rows under "N more" or Advanced that are not drawn hold their place in the column.
      const hidden = [...body.querySelectorAll<HTMLElement>('.bio-widget-sizer-label')];
      const controls = rowsOf.map(row => row.querySelector<HTMLElement>(':scope > :not(.bio-widget-label)')!);
      const style = getComputedStyle(body);
      const inner = body.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      return {
        controlX: [...new Set(controls.map(control => Math.round(control.getBoundingClientRect().left)))],
        widths: [...new Set(labels.map(label => label.clientWidth))],
        longest: Math.max(...[...labels, ...hidden].map(label => label.scrollWidth)),
        // Half the body, less the 14 px gutter of the rows.
        cap: inner / 2 - 14,
      };
    });
    expect(columns.controlX, key).toHaveLength(1);
    expect(columns.widths, key).toHaveLength(1);
    const expected = Math.min(Math.max(columns.longest, 64), columns.cap);
    expect(Math.abs(columns.widths[0] - expected), `${key}: ${JSON.stringify(columns)}`).toBeLessThanOrEqual(1);
  }
  await frame(page, ids.ops);
  await look(page, PKG, '9-long-labels');
  // Width and height as measured in the editor before the label column
  // followed its labels (the thumbnail estimates use the same numbers).
  await node(page, ids.ops).getByRole('button', { name: '14 more' }).click();
  await expect(rows(page, ids.ops)).toHaveCount(2);
  const sizes = Object.fromEntries(await Promise.all(['trim', 'ops', 'num', 'text'].map(async key =>
    [key, await node(page, ids[key]).evaluate(el => [(el as HTMLElement).offsetWidth, (el as HTMLElement).offsetHeight])] as const)));
  expect(sizes).toEqual({ trim: [220, 256], ops: [220, 210], num: [220, 92], text: [220, 118] });
});

test('a node title is dark on a light header and white on a dark one, at 100 % and below half zoom; a reroute keeps its ring', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'headers', catalog);
  const title = (key: string) => node(page, ids[key]).locator('.bio-node-title');
  const check = async () => {
    for (const key of ['amber', 'green', 'cyan']) await expect(title(key)).toHaveCSS('color', 'rgb(2, 6, 23)');
    for (const key of ['slate', 'dark']) await expect(title(key)).toHaveCSS('color', 'rgb(255, 255, 255)');
    for (const key of ['amber', 'green', 'cyan', 'slate', 'dark']) await expectContrast(title(key), 4.5);
  };
  const host = page.locator('.workflow-canvas-host');
  await page.keyboard.press('Shift+1');
  await page.waitForTimeout(300);
  await expect(host).toHaveAttribute('data-lod', 'high');
  await check();
  await page.mouse.move(5, 5);
  await look(page, PKG, '8a-header-colours');
  await zoomTo(page, 0.4);
  await expect(host).toHaveAttribute('data-lod', 'low');
  await check();
  const ring = () => node(page, ids.dot).locator('.bio-node-reroute').evaluate(el => getComputedStyle(el).boxShadow);
  expect(await ring()).not.toBe('none');
  const dot = (await node(page, ids.dot).boundingBox())!;
  await page.mouse.click(dot.x + dot.width / 2, dot.y + dot.height / 2);
  await expect(node(page, ids.dot).locator('.bio-node-reroute')).toHaveClass(/selected/);
  expect(await ring()).not.toBe('none');
  await page.mouse.move(5, 5);
  await look(page, PKG, '8b-header-colours-40');
});

test('String Operations shows its operation and string and "14 more", opens the rest in place and keeps a changed one; "All" shows everything', async ({ editorHost, page }) => {
  const errors = watchConsole(page);
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.ops);
  await expect(rows(page, ids.ops)).toHaveCount(2);
  const more = node(page, ids.ops).getByRole('button', { name: '14 more' });
  await expect(more).toHaveAttribute('aria-expanded', 'false');
  await look(page, PKG, '2a-string-ops-collapsed');

  await more.click();
  await expect(more).toHaveAttribute('aria-expanded', 'true');
  await expect(rows(page, ids.ops)).toHaveCount(16);
  // Opened in place: the first of the rest is right under the row.
  const toggleBox = (await more.boundingBox())!;
  const firstMore = (await node(page, ids.ops).locator('[data-widget="string_b"]').boundingBox())!;
  expect(firstMore.y).toBeGreaterThanOrEqual(toggleBox.y + toggleBox.height - 1);
  // Grown over the Debug under it until Arrange moves them apart.
  await page.getByRole('button', { name: 'Auto-arrange nodes' }).click();
  await expect.poll(async () => {
    const a = (await node(page, ids.ops).boundingBox())!;
    const b = (await node(page, ids.show).boundingBox())!;
    return a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height;
  }).toBe(false);
  await frame(page, ids.ops);
  await look(page, PKG, '2b-string-ops-expanded');

  const delimiter = field(page, ids.ops, 'delimiter');
  await delimiter.click();
  await page.keyboard.type('-');
  await page.keyboard.press('Tab');
  await more.click();
  await expect(rows(page, ids.ops)).toHaveCount(3);
  await expect(field(page, ids.ops, 'delimiter')).toHaveValue('-');
  await expect(node(page, ids.ops).getByRole('button', { name: '13 more' })).toBeVisible();

  // Settings: Parameters on nodes, All.
  await page.mouse.move(5, 5);
  await page.keyboard.press('Control+,');
  await page.getByRole('searchbox', { name: 'Search settings' }).fill('parameters on nodes');
  await page.getByRole('combobox', { name: /Parameters on nodes/ }).selectOption('all');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('searchbox', { name: 'Search settings' })).toHaveCount(0);
  await expect(rows(page, ids.ops)).toHaveCount(16);
  await expect(node(page, ids.ops).locator('.bio-params-toggle')).toHaveCount(0);
  expect(errors.filter(line => line.includes('008'))).toEqual([]);
});

test('a number that is not one keeps its text with a reason inside the node; Enter leaves a valid one, Escape puts it back, Tab and Shift+Tab move between fields', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.num);
  const value = field(page, ids.num, 'value');
  await expect(value).toHaveAttribute('inputmode', 'decimal');
  for (const [text, reason] of [['abc', 'Enter a number, like 1500 or 0.5'], ['1e999', 'Number is too large'], ['7.5', 'Enter a whole number']]) {
    await value.fill(text);
    await value.press('Enter');
    await expect(value).toHaveValue(text);
    await expect(value).toHaveAttribute('aria-invalid', 'true');
    await expect(node(page, ids.num).locator('.bio-field-error')).toHaveText(reason);
    await expect(value).toBeFocused();
  }
  await expectInside(node(page, ids.num).locator('.bio-field-error'), node(page, ids.num));
  await look(page, PKG, '3-number-error');
  await value.fill('12');
  await value.press('Enter');
  await expect(node(page, ids.num).locator('.bio-field-error')).toHaveCount(0);
  // Enter ends the edit: the node, still selected, has the keyboard again.
  await expect(value).not.toBeFocused();
  await expect(node(page, ids.num)).toBeFocused();
  await expect(node(page, ids.num)).toHaveClass(/selected/);
  await value.press('ArrowUp');
  await expect(value).toHaveValue('13');
  await value.press('Escape');
  await expect(value).toHaveValue('12');
  await expect(value).not.toBeFocused();

  // Tab goes round the fields of one node, Shift+Tab back.
  await frame(page, ids.flag);
  const label = field(page, ids.flag, 'label');
  await label.click();
  await page.keyboard.type('sample');
  await page.keyboard.press('Tab');
  await expect(field(page, ids.flag, 'log_level')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(field(page, ids.flag, 'show_type')).toBeFocused();
  await page.keyboard.press('Tab');
  await expect(label).toBeFocused();
  await expect(label).toHaveValue('sample');
  await page.keyboard.press('Shift+Tab');
  await expect(field(page, ids.flag, 'show_type')).toBeFocused();
});

test('after typing in a multi-line field, the first click on a control in another node takes effect', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.text);
  await page.keyboard.press('Shift+1');
  const text = field(page, ids.text, 'value');
  const checkbox = field(page, ids.flag, 'show_type');
  await expect(checkbox).toBeChecked();
  await text.click();
  await page.keyboard.type('X');
  await checkbox.click();
  await expect(checkbox).not.toBeChecked();
  await expect(checkbox).toBeFocused();
  await expect(text).toHaveValue('helloX');
});

test('an Input File fills its path from Browse and from a Workspace row dropped on it', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.file);
  const path = field(page, ids.file, 'file');
  await node(page, ids.file).getByRole('button', { name: 'Browse for File' }).click();
  const picker = page.getByRole('dialog', { name: 'Choose a file' });
  await picker.getByRole('button', { name: 'data' }).click();
  await expect(picker.getByRole('button', { name: 'counts.tsv' })).toBeVisible();
  for (const name of await picker.locator('.file-picker-row').all()) await expectInside(name, picker.locator('.modal-body'));
  await look(page, PKG, '4-file-picker');
  await picker.getByRole('button', { name: 'counts.tsv' }).click();
  await expect(picker).toHaveCount(0);
  await expect(path).toHaveValue('data/counts.tsv');

  // A row dragged from the Workspace panel onto the field: the path, and no new node.
  const before = await page.locator('.react-flow__node').count();
  await page.locator('nav.left-rail').getByRole('button', { name: /^Files/ }).click();
  await page.getByText('data', { exact: true }).dblclick();
  await page.getByText('reference_genome_with_a_rather_long_file_name.fasta', { exact: true }).dragTo(path);
  await expect(path).toHaveValue('data/reference_genome_with_a_rather_long_file_name.fasta');
  await expect(page.locator('.react-flow__node')).toHaveCount(before);
});

test('the Notes header text is readable on its colour', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.note);
  await expectContrast(node(page, ids.note).locator('.bio-node-title'), 4.5);
  await look(page, PKG, '5-note');
});

test('below half zoom a large template is titled blocks, and its links do not move as the level changes', async ({ editorHost, page }) => {
  const errors = watchConsole(page);
  await openWorkflow(editorHost, page, 'metagenomics_pipeline', catalog);
  const host = page.locator('.workflow-canvas-host');
  await page.keyboard.press('Shift+1');
  // The level is on the canvas from the start, before any zoom crosses it.
  await page.waitForTimeout(400);
  await expect(host).toHaveAttribute('data-lod', (await zoomOf(page)) < 0.5 ? 'low' : 'high');
  await zoomTo(page, 0.55);
  await expect(host).toHaveAttribute('data-lod', 'high');
  // Link paths in flow coordinates, to the pixel: React Flow measures the
  // handles again at each zoom, which moves an end by a ten-thousandth.
  const paths = () => page.locator('.react-flow__edge-path').evaluateAll(els => els.map(el =>
    (el.getAttribute('d') ?? '').replace(/-?\d+(\.\d+)?/g, number => String(Math.round(Number(number))))));
  const before = await paths();
  const rowsBefore = await page.locator('.bio-node-widgets').count();
  await zoomTo(page, 0.4);
  await expect(host).toHaveAttribute('data-lod', 'low');
  expect(await paths()).toEqual(before);
  // Titles only: the fields are hidden, and no text left drawn is smaller than 4 px on screen.
  await expect(page.locator('.bio-node-widgets').first()).toHaveCSS('visibility', 'hidden');
  expect(await page.locator('.bio-node-widgets').count()).toBe(rowsBefore);
  const smallest = await page.locator('.react-flow__node').evaluateAll(els => {
    const zoom = Number((document.querySelector('.react-flow__viewport') as HTMLElement).style.transform.match(/scale\(([\d.]+)\)/)?.[1]);
    let min = Infinity;
    for (const el of els.flatMap(n => [...n.querySelectorAll<HTMLElement>('*')])) {
      if (![...el.childNodes].some(child => child.nodeType === Node.TEXT_NODE && child.textContent?.trim())) continue;
      const style = getComputedStyle(el);
      if (style.visibility === 'hidden' || !el.getClientRects().length) continue;
      min = Math.min(min, parseFloat(style.fontSize) * zoom);
    }
    return min;
  });
  expect(smallest).toBeGreaterThanOrEqual(4);
  await page.mouse.move(5, 5);
  await look(page, PKG, '6-template-40');
  await zoomTo(page, 0.6);
  await expect(host).toHaveAttribute('data-lod', 'high');
  expect(await paths()).toEqual(before);
  expect(errors.filter(line => line.includes('008'))).toEqual([]);
});

test('below half zoom a link let go of on a node added there is drawn, without error 008', async ({ editorHost, page }) => {
  const errors = watchConsole(page);
  const ids = await openWorkflow(editorHost, page, 'body');
  const host = page.locator('.workflow-canvas-host');
  // The level is on the canvas from the start: this workflow opens above half
  // zoom, so no zoom has crossed it yet.
  await page.waitForTimeout(400);
  expect(await zoomOf(page)).toBeGreaterThanOrEqual(0.5);
  await expect(host).toHaveAttribute('data-lod', 'high');
  await page.keyboard.press('Shift+1');
  await zoomTo(page, 0.3);
  await expect(host).toHaveAttribute('data-lod', 'low');
  // A node added while zoomed out is measured without the connection points
  // of its parameters that have no link.
  const graph = await page.locator('.react-flow__node').evaluateAll(els => {
    const rects = els.map(el => el.getBoundingClientRect());
    return { right: Math.max(...rects.map(r => r.right)), top: Math.min(...rects.map(r => r.top)) };
  });
  await page.mouse.dblclick(graph.right + 120, graph.top + 40);
  await page.locator('.quick-add-input').fill('String Operations');
  await page.keyboard.press('Enter');
  const added = page.locator(`.react-flow__node[data-id^="string_operations"]:not([data-id="${ids.ops}"])`);
  await expect(added).toHaveCount(1);
  await expect(added.locator('[data-port="in:string"]')).toHaveCount(0);
  const edges = await page.locator('.react-flow__edge').count();

  // A String let go of on its body goes to its first free text input.
  const from = (await node(page, ids.text).locator('.react-flow__handle.source[data-handleid="value"]').boundingBox())!;
  const to = (await added.boundingBox())!;
  await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2);
  await page.mouse.down();
  await page.mouse.move(to.x + to.width / 2, to.y + to.height / 2, { steps: 12 });
  await page.mouse.up();
  await expect(page.locator('.react-flow__edge')).toHaveCount(edges + 1);
  await expect(added.locator('[data-port="in:string"]')).toHaveCount(1);
  await zoomTo(page, 1);
  await expect(page.locator('.react-flow__edge')).toHaveCount(edges + 1);
  expect(errors.filter(line => line.includes('008'))).toEqual([]);
});

test('three shipped templates keep their nodes apart at their saved positions', async ({ editorHost, page }) => {
  for (const id of SHIPPED) {
    await openWorkflow(editorHost, page, id, catalog);
    await page.keyboard.press('Shift+1');
    await expect(page.locator('.react-flow__node-bio').first()).toBeVisible();
    await page.waitForTimeout(500);
    const overlaps = await page.locator('.react-flow__viewport').evaluate(viewport => {
      const zoom = Number((viewport as HTMLElement).style.transform.match(/scale\(([\d.]+)\)/)?.[1]);
      const rects = [...viewport.querySelectorAll<HTMLElement>('.react-flow__node-bio')].map(el => {
        const [, x, y] = /translate\(([-\d.]+)px, ?([-\d.]+)px\)/.exec(el.style.transform)!.map(Number);
        const box = el.getBoundingClientRect();
        return { id: el.dataset.id ?? '', x, y, w: box.width / zoom, h: box.height / zoom };
      });
      const found: string[] = [];
      rects.forEach((a, i) => rects.slice(i + 1).forEach(b => {
        const ox = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
        const oy = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
        if (ox > 8 && oy > 8) found.push(`${a.id} / ${b.id}`);
      }));
      return found;
    });
    expect(overlaps, `${id}: ${overlaps.join(', ')}`).toEqual([]);
  }
});

test('inside a subgraph the dots of the Inputs panel sit on its right edge and those of the Outputs panel on its left edge', async ({ editorHost, page }) => {
  await openWorkflow(editorHost, page, 'robust_designer', catalog);
  await page.keyboard.press('Shift+1');
  const subgraph = page.locator('.react-flow__node[data-id^="subgraph_"]').first();
  await expect(subgraph).toBeVisible();
  await subgraph.locator('.bio-node-header').click({ button: 'right' });
  await page.getByRole('menu').first().getByRole('menuitem', { name: /Enter subgraph/ }).click();
  for (const [kind, edge] of [['inputs', 'right'], ['outputs', 'left']] as const) {
    const panel = page.locator(`.bio-subgraph-io[data-io-kind="${kind}"]`);
    await expect(panel).toBeVisible();
    // Each dot (the ports and the '+' row) is centred on the panel's border, not inside it.
    const off = await panel.evaluate((el, side) => {
      const box = el.getBoundingClientRect();
      const border = side === 'right' ? box.right : box.left;
      return [...el.querySelectorAll('.react-flow__handle')].map(handle => {
        const dot = handle.getBoundingClientRect();
        return Math.round(Math.abs((dot.left + dot.right) / 2 - border));
      });
    }, edge);
    expect(off.length, `${kind} panel dots`).toBeGreaterThan(1);
    expect(Math.max(...off), `${kind} panel: dot distance from its ${edge} edge`).toBeLessThanOrEqual(3);
  }
});

test('a box selection dragged by its frame hides the toolbar while it moves, and Alt leaves a copy', async ({ editorHost, page }) => {
  const ids = await openWorkflow(editorHost, page, 'body');
  await frame(page, ids.num);
  await page.keyboard.press('Control+0');
  const a = (await node(page, ids.num).boundingBox())!;
  // A box from above-left of the Integer around it.
  await page.mouse.move(a.x - 20, a.y - 20);
  await page.mouse.down();
  await page.mouse.move(a.x + a.width + 10, a.y + a.height + 10, { steps: 8 });
  await page.mouse.up();
  const toolbar = page.getByRole('toolbar', { name: 'Selection' });
  await expect(toolbar).toBeVisible();
  const frameBox = (await page.locator('.react-flow__nodesselection-rect').boundingBox())!;
  const count = await page.locator('.react-flow__node').count();
  await page.keyboard.down('Alt');
  await page.mouse.move(frameBox.x + frameBox.width / 2, frameBox.y + frameBox.height / 2);
  await page.mouse.down();
  await page.mouse.move(frameBox.x + frameBox.width / 2 + 40, frameBox.y + frameBox.height / 2 + 10, { steps: 4 });
  await page.mouse.move(frameBox.x + frameBox.width / 2 + 260, frameBox.y + frameBox.height / 2 + 20, { steps: 8 });
  await expect(toolbar).toHaveCount(0);
  await page.mouse.up();
  await page.keyboard.up('Alt');
  await expect(page.locator('.react-flow__node')).toHaveCount(count + 1);
  await expect(page.locator(`.react-flow__node[data-id^="integer_primitive_"]:not([data-id="${ids.num}"])`)).toHaveCount(1);
  await expect(toolbar).toBeVisible();
  await page.keyboard.press('Control+z');
  await expect(page.locator('.react-flow__node')).toHaveCount(count);
});

test('template cards the editor draws colour their nodes from the catalogue', async ({ editorHost, page }) => {
  editorHost.api(routes(catalog));
  await editorHost.open();
  await page.keyboard.press('Control+3');
  const gallery = page.getByRole('dialog', { name: 'Templates' });
  // These templates come without a picture, so the editor draws each card.
  const drawn = gallery.locator('.template-thumbnail img');
  await expect(drawn.first()).toBeVisible();
  await expect.poll(() => drawn.count()).toBe(Object.keys(TEMPLATES).length);
  for (const image of await drawn.all()) {
    expect(await image.evaluate(el => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  }
  await look(page, PKG, '7-template-cards');
});
