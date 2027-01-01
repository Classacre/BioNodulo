// What a run leaves stands on its step: a picture, then a table, then lines,
// after a run on this computer and after one in the cloud. The files are made up
// here; the engine and the website are stubs.
import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page, Route } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { openedNodeIds } from '../templateNodeIds';
import { expectNoOverlap, settled } from './look';

const PICTURES = process.env.RESULT_PICTURES ?? fileURLToPath(new URL('../../test-results/ux/results-on-steps/', import.meta.url));

const dots = Array.from({ length: 90 }, (_, at) => {
  const x = 20 + ((at * 37) % 260);
  const y = 185 - Math.abs(x - 150) * (0.35 + ((at * 13) % 10) / 12);
  const colour = y > 120 ? '#94a3b8' : x < 150 ? '#2563eb' : '#dc2626';
  return `<circle cx="${x}" cy="${y.toFixed(1)}" r="3" fill="${colour}"/>`;
}).join('');
const PLOT = `<svg xmlns="http://www.w3.org/2000/svg" width="300" height="200" viewBox="0 0 300 200"><rect width="300" height="200" fill="#fff"/><path d="M15 190H290M15 190V10" stroke="#334155"/>${dots}</svg>`;
const GENES = ['gene\tlog2FoldChange\tpadj\tbaseMean', ...['TP53', 'MYC', 'EGFR', 'BRCA1', 'KRAS', 'PTEN', 'AKT1', 'CDK4', 'VEGFA', 'STAT3'].map(
  (gene, at) => `${gene}\t${(2.41 - at * 0.53).toFixed(3)}\t${(0.00012 * (at + 1)).toExponential(2)}\t${1520 - at * 97}`)].join('\n') + '\n';
const WIDE = [
  ['gene', ...Array.from({ length: 48 }, (_, at) => `sample_${at + 1}`)].join('\t'),
  ...Array.from({ length: 9 }, (_, row) => [`ENSG0000014151${row}`, ...Array.from({ length: 48 }, (_, at) => (at * 71 + row * 13) % 997)].join('\t')),
].join('\n') + '\n';
const LOG = ['Reading counts.tsv', 'Found 12 samples in 2 groups', 'Estimating size factors', 'Estimating dispersions', 'Fitting the model',
  'Testing 18,204 genes', 'Writing genes.tsv', 'Writing volcano.svg', 'Writing report.html', 'Done in 41 s'].join('\n') + '\n';
const FILES: Record<string, string> = { 'volcano.svg': PLOT, 'genes.tsv': GENES, 'counts_by_sample.tsv': WIDE, 'run.log': LOG, 'report.html': '<h1>Report</h1>', 'few.csv': 'group,n\nA,6\nB,6\n' };
const contentOf = (path: string) => FILES[path.split(/[\\/]/).pop()!];

const OUTPUTS: Record<string, string> = { html: 'report', log: 'log', tsv: 'table', csv: 'table', svg: 'plot', bam: 'bam' };
/** What each step leaves, in the order in which it was written. */
const LEFT: Record<string, string[]> = {
  all: ['report.html', 'run.log', 'genes.tsv', 'volcano.svg', 'sorted.bam'],
  table: ['genes.tsv'],
  wide: ['counts_by_sample.tsv'],
  few: ['few.csv'],
  log: ['run.log'],
  page: ['report.html'],
};
const nodes = [
  { id: 'all', type: 'deseq2', position: [0, 0], params: {}, ui: { title: 'Differential expression', showAllParams: false } },
  { id: 'below', type: 'note', position: [0, 760], params: { text: 'The step below' } },
  { id: 'table', type: 'filter_rows', position: [300, 0], params: {}, ui: { title: 'Significant genes' } },
  { id: 'wide', type: 'sort_file', position: [600, 0], params: {}, ui: { title: 'Counts by sample' } },
  { id: 'few', type: 'sort_file', position: [600, 420], params: {}, ui: { title: 'Groups' } },
  { id: 'log', type: 'sort_file', position: [900, 0], params: {}, ui: { title: 'Log' } },
  { id: 'page', type: 'sort_file', position: [900, 420], params: {}, ui: { title: 'Report' } },
];
const workflow = { version: '2.0', app: 'bionodulo', name: 'Results', description: '', nodes, edges: [], groups: [], outputs: {}, parameters: [] };

// The bar below a wide table takes room, as it does for a person with a mouse.
test.use({ launchOptions: { ignoreDefaultArgs: ['--hide-scrollbars'] } });

const step = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const frameName = (page: Page, id: string) => step(page, id).locator('.bio-node-preview-name');

/** What is not compared with the workflow yet is hidden for a moment, which Playwright still calls visible. */
async function shown(page: Page) {
  await expect.poll(() => page.locator('.bio-node-preview-body').evaluateAll(all => all.map(one => getComputedStyle(one).opacity).filter(opacity => opacity === '0'))).toEqual([]);
}

async function shoot(page: Page, name: string) {
  mkdirSync(PICTURES, { recursive: true });
  await page.mouse.move(5, 400);
  await shown(page);
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${PICTURES}/${name}.png` });
}

async function fit(page: Page) {
  await page.locator('.react-flow__pane').click({ position: { x: 300, y: 12 } });
  await page.keyboard.press('f');
  await settled(page, { quietFrames: 8 });
}

const engineFile = async (route: Route) => {
  const path = new URL(route.request().url()).searchParams.get('path') ?? '';
  const text = contentOf(path);
  if (text === undefined) return route.fulfill({ status: 404, json: { detail: 'Preview file not found' } });
  return route.fulfill({ status: 200, contentType: path.endsWith('.svg') ? 'image/svg+xml' : 'text/plain', body: text });
};

/** A finished run on this computer, as a page loaded after it finds it: in the history of the engine, with its record. */
async function finishHere(editorHost: EditorHost, page: Page, runId: string, ids: Record<string, string>) {
  // The open tab is stored, with the id it got.
  const stored = () => page.evaluate(count => {
    const found: { id: string; nodes: unknown[] }[] = [];
    const walk = (value: unknown) => {
      if (!value || typeof value !== 'object') return;
      const one = value as { id?: unknown; nodes?: unknown };
      if (typeof one.id === 'string' && Array.isArray(one.nodes) && one.nodes.length === count) found.push(one as never);
      Object.values(value).forEach(walk);
    };
    for (const text of Object.values(localStorage) as string[]) {
      try { walk(JSON.parse(text)); } catch { /* another kind of entry */ }
    }
    return found[0];
  }, nodes.length);
  await expect.poll(async () => (await stored())?.id).toBeTruthy();
  const open = await stored();
  const steps = Object.entries(LEFT).map(([name, files]) => ({ node: ids[name], files: files.map(file => `/work/runs/${runId}/${name}/${file}`) }));
  const record = {
    run_id: runId, workflow_id: open.id, workflow_name: 'Results', status: 'completed', execution_plan: steps.map(({ node }) => node),
    started_at: 1_798_800_000, finished_at: 1_798_800_041, node_statuses: steps.map(({ node }) => ({ node_id: node, status: 'completed' })),
  };
  editorHost.api({
    '/history': { history: [{ ...record, previews: Object.fromEntries(steps.map(({ node, files }) => [node, files[0]])) }] },
    [`/runs/${runId}`]: { ...record, workflow: open, result: {
      node_results: Object.fromEntries(steps.map(({ node, files }) => [node, { status: 'completed', outputs: Object.fromEntries(files.map(file => [OUTPUTS[file.split('.').pop()!], file])) }])),
      previews: steps.flatMap(({ node, files }) => files.filter(file => !/log$|bam$/.test(file)).map(path => ({ node_id: node, path }))),
    } },
  });
  await page.reload();
  await expect(page.locator('.react-flow__node')).toHaveCount(nodes.length);
  await expect(frameName(page, ids.all)).toHaveCount(1);
  // The record of the run is there: the step names the outputs in it.
  await expect(step(page, ids.all).locator('.node-run-output-chip')).toHaveCount(3);
}

async function openHere(editorHost: EditorHost, page: Page) {
  editorHost.api({
    '/object_info': catalog,
    '/workflow_templates': { templates: [{ id: 'results', filename: 'results.json', name: 'Results', description: '', category: 'Testing', tags: [], tools: [], node_count: nodes.length }] },
    '/workflow_templates/results.json': workflow,
  });
  editorHost.beforeLoad(one => one.route(url => url.pathname.startsWith('/api/previews/'), engineFile));
  await editorHost.open('/?template=results');
  await expect(page.locator('.react-flow__node')).toHaveCount(nodes.length);
  return openedNodeIds(page, nodes);
}

const TEAM = 'team-results';
const RUN = '0c2f7a52-13a4-4f4e-9a55-3c0de0000001';

/** The hosted editor with the workflow saved and its run finished, as after a reload. */
async function openCloud(editorHost: EditorHost, page: Page, { older = false } = {}) {
  const row = { id: 'wf-results', name: 'Results', description: '', updatedAt: '2026-10-14T00:00:00Z', definition: workflow };
  const user = { id: 'u-results', name: 'Ada', email: 'ada@example.test' };
  // Among the results is the workflow as the run executed it, by which the editor knows that they are current.
  const executed = JSON.stringify(workflow);
  const outputs = [...Object.entries(LEFT).flatMap(([id, files]) => files.map(name => `${id}/${name}`)), 'ro-crate/workflow/bionodulo-workflow.json'].map(path => ({
    key: `${TEAM}/${RUN}/${path}`, name: path.split('/').pop()!, size: (path.startsWith('ro-crate/') ? executed : contentOf(path))?.length ?? 48_200_000,
    sha256: 'a'.repeat(64), contentType: '', url: 'https://files.example.test/x',
  }));
  editorHost.api({
    '/config': { editorMode: true, user, team: { id: TEAM, name: 'Team' }, accountUrl: null, clerkPublishableKey: null },
    '/me': { success: true, data: { ...user, team: { id: TEAM, name: 'Team' } } },
    '/workflows': { success: true, data: [row] },
    '/workflows/wf-results': { success: true, data: row },
    '/object_info': catalog,
    '/runs': { success: true, data: [{ id: RUN, workflowId: row.id, workflowName: 'Results', status: 'completed', createdAt: '2026-10-14T00:00:01Z', startedAt: '2026-10-14T00:00:02Z', completedAt: '2026-10-14T00:00:50Z', durationMs: 48_000, creditsUsed: 1 }] },
    [`/runs/${RUN}`]: { id: RUN, workflowId: row.id, status: 'completed', workflowContext: { schemaVersion: 1, workflowName: 'Results', executionNodeIds: Object.keys(LEFT) },
      logs: '', errorMessage: null, creditsUsed: 1, durationMs: 48_000, completedAt: '2026-10-14T00:00:50Z' },
    [`/runs/${RUN}/outputs`]: { success: true, data: { outputs } },
  });
  const starts: URLSearchParams[] = [];
  editorHost.beforeLoad(async one => {
    await one.route(url => url.pathname === `/api/runs/${RUN}/outputs/start`, route => {
      const query = new URL(route.request().url()).searchParams;
      starts.push(query);
      if (older) return route.fulfill({ status: 404, contentType: 'text/html', body: '<h1>404</h1>' });
      const text = contentOf(query.get('key')!);
      return route.fulfill({ json: { success: true, data: text === undefined ? { kind: 'none', reason: 'binary', size: 48_200_000 } : { kind: 'text', text, cut: false, size: text.length } } });
    });
    await one.route(url => url.pathname === `/api/runs/${RUN}/outputs/preview`, route => {
      const key = new URL(route.request().url()).searchParams.get('key')!;
      if (key.endsWith('.json')) return route.fulfill({ contentType: 'application/json', body: executed });
      return route.fulfill({ contentType: key.endsWith('.svg') ? 'image/svg+xml' : 'text/plain', body: contentOf(key) });
    });
  });
  await editorHost.open();
  await expect(page.locator('.react-flow__node')).toHaveCount(nodes.length, { timeout: 20_000 });
  return starts;
}

for (const palette of ['light', 'dark']) {
  test(`a run on this computer leaves its results on the steps, in the ${palette} theme`, async ({ editorHost, page, context }) => {
    await context.addInitScript(name => localStorage.setItem('bionodulo.palette', name), palette);
    const ids = await openHere(editorHost, page);
    await finishHere(editorHost, page, 'one', ids);
    await expect(frameName(page, ids.all)).toHaveText('volcano.svg');
    await expect(step(page, ids.all).locator('.bio-node-preview-pager')).toContainText('1 of 3');
    await fit(page);
    await expect(step(page, ids.table).locator('.bio-node-preview-table')).toBeVisible();
    await expectNoOverlap(step(page, ids.all), step(page, ids.below));
    await shoot(page, `local-${palette}`);
    // The same names in the same order as after a run in the cloud, and the same list of the rest.
    await expect(step(page, ids.all).locator('.node-run-output-chip')).toHaveText(['volcano.svg', 'genes.tsv', 'run.log']);
    await step(page, ids.all).getByRole('button', { name: '+2 more' }).click();
    await expect(page.getByRole('menu').getByRole('menuitem')).toHaveCount(5);
    await shoot(page, `local-list-${palette}`);
    await page.keyboard.press('Escape');
    await expect(page.getByRole('menu')).toHaveCount(0);
    await expect(step(page, ids.wide).locator('th')).toHaveCount(12);
    await expect(step(page, ids.wide).locator('.bio-node-preview-footer')).toHaveText('+4 more rows, +37 more columns');
  });

  test(`a run in the cloud leaves the same on the steps, in the ${palette} theme`, async ({ editorHost, page, context }) => {
    await context.addInitScript(name => localStorage.setItem('bionodulo.palette', name), palette);
    const starts = await openCloud(editorHost, page);
    await expect(frameName(page, 'all')).toHaveText('volcano.svg', { timeout: 20_000 });
    await fit(page);
    await expect(step(page, 'table').locator('.bio-node-preview-table')).toBeVisible();
    for (const id of ['all', 'table', 'wide']) await expect(step(page, id).locator('.bio-node-preview-body')).toHaveCSS('opacity', '1');
    await expect.poll(() => step(page, 'all').locator('.bio-node-preview-img').evaluate(image => (image as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
    await expect(step(page, 'all').locator('.node-run-output-chip')).toHaveText(['volcano.svg', 'genes.tsv', 'run.log']);
    // The start of a file that stands there, and of no other: not of the folded log, the page or the BAM.
    expect(starts.map(query => query.get('key')!.split('/').slice(2).join('/')).sort()).toEqual(['few/few.csv', 'table/genes.tsv', 'wide/counts_by_sample.tsv']);
    expect(new Set(starts.map(query => query.get('bytes')))).toEqual(new Set(['65536']));
    await shoot(page, `cloud-${palette}`);
    await step(page, 'all').getByRole('button', { name: '+2 more' }).click();
    await expect(page.getByRole('menu').getByRole('menuitem')).toHaveCount(5);
    await shoot(page, `cloud-list-${palette}`);
  });
}

test('a table opened from its step opens once with a double click, and stands first after the next run and a reload', async ({ editorHost, page }) => {
  const ids = await openHere(editorHost, page);
  await finishHere(editorHost, page, 'one', ids);
  await fit(page);
  const own = step(page, ids.all);
  await own.getByRole('button', { name: 'Next result' }).click();
  await own.locator('td').first().dblclick();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('table')).toBeVisible();
  await page.waitForTimeout(600);
  await expect(dialog).toHaveCount(1);
  await shoot(page, 'viewer-of-table');
  await page.keyboard.press('Escape');
  await expect(dialog).toHaveCount(0);
  await finishHere(editorHost, page, 'two', ids);
  await expect(frameName(page, ids.all)).toHaveText('genes.tsv');
  await expect(own.locator('.bio-node-preview-pager')).toContainText('2 of 3');
  await expect(own.locator('.bio-node-preview-table')).toBeVisible();
  await shoot(page, 'local-table-chosen');
  // A picture, too: opened once, not zoomed or closed again by the second click.
  await own.getByRole('button', { name: 'Previous result' }).click();
  await own.locator('img').dblclick();
  await expect(page.locator('.lightbox-image')).toBeVisible();
  await page.waitForTimeout(600);
  await expect(page.locator('.lightbox-image')).toHaveCount(1);
  await expect(page.locator('.lightbox-image.zoomed')).toHaveCount(0);
});

test('the arrows stay under the pointer, whatever stands below them', async ({ editorHost, page }) => {
  const ids = await openHere(editorHost, page);
  await finishHere(editorHost, page, 'one', ids);
  await fit(page);
  const own = step(page, ids.all);
  await expect(own.locator('.bio-node-preview-img')).toBeVisible();
  const arrow = (await own.getByRole('button', { name: 'Next result' }).boundingBox())!;
  for (const place of ['2 of 3', '3 of 3', '1 of 3', '2 of 3', '3 of 3']) {
    await page.mouse.click(arrow.x + arrow.width / 2, arrow.y + arrow.height / 2);
    await expect(own.locator('.bio-node-preview-pager')).toContainText(place);
    await settled(page, { quietFrames: 4 });
    expect(await own.getByRole('button', { name: 'Next result' }).boundingBox()).toEqual(arrow);
    if (place === '2 of 3') await shoot(page, 'local-arrows-table');
  }
});

test('with Tab alone a person gets from the fields of a step to its results and into the viewer', async ({ editorHost, page }) => {
  const ids = await openHere(editorHost, page);
  await finishHere(editorHost, page, 'one', ids);
  await fit(page);
  const own = step(page, ids.all);
  const focused = () => page.evaluate(() => {
    const element = document.activeElement!;
    return element.closest('.bio-node') ? element.getAttribute('aria-label') || element.textContent || element.tagName : '';
  });
  // The results stand below the edge of the window until the keyboard comes to them.
  await page.mouse.move(560, 600);
  await page.mouse.wheel(0, -1000);
  const open = own.getByRole('button', { name: 'Open volcano.svg' });
  await expect(open).not.toBeInViewport();
  await own.locator('.bio-node-widgets input').first().focus();
  await page.keyboard.press('Shift+Tab');
  await expect(own.locator('.bio-node-header button:focus')).toHaveCount(1);
  const been: string[] = [];
  for (let press = 0; press < 20 && been.at(-1) !== 'Open volcano.svg'; press += 1) {
    await page.keyboard.press('Tab');
    been.push(await focused());
  }
  for (const name of ['volcano.svg', 'genes.tsv', 'run.log', '+2 more']) expect(been).toContain(name);
  await expect(open).toBeInViewport({ ratio: 0.99 });
  await shoot(page, 'local-keyboard');
  await page.keyboard.press('Tab');
  expect(await focused()).toBe('Previous result');
  await page.keyboard.press('Tab');
  expect(await focused()).toBe('Next result');
  await page.keyboard.press('Enter');
  await expect(frameName(page, ids.all)).toHaveText('genes.tsv');
  await page.keyboard.press('Shift+Tab');
  await page.keyboard.press('Shift+Tab');
  await page.keyboard.press('Enter');
  await expect(page.getByRole('dialog').getByRole('table')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('dialog')).toHaveCount(0);
  expect(await focused()).toBe('Open genes.tsv');
});

test('a wide table scrolls on its step, the step is moved by its header, and nothing moves twice', async ({ editorHost, page }) => {
  const ids = await openHere(editorHost, page);
  let release: () => void = () => {};
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route(url => url.pathname.startsWith('/api/previews/'), async route => { await held; await route.fallback(); });
  await finishHere(editorHost, page, 'one', ids);
  await fit(page);
  const own = step(page, ids.wide);
  await expect(own.getByText('Loading...')).toBeVisible();
  const heights = async () => Promise.all(['wide', 'table', 'few'].map(id => step(page, ids[id]).evaluate(element => (element as HTMLElement).offsetHeight)));
  await settled(page, { quietFrames: 8 });
  const before = await heights();
  await shoot(page, 'local-loading');
  release();
  await expect(own.locator('.bio-node-preview-table')).toBeVisible();
  await expect(step(page, ids.few).locator('.bio-node-preview-table')).toBeVisible();
  await settled(page, { quietFrames: 8 });
  expect(await heights()).toEqual(before);

  const wrap = own.locator('.bio-node-preview-table-wrap');
  await wrap.hover();
  // The bar is there under the pointer only. All rows stay in sight above it, and nothing grows.
  await expect(wrap).toHaveCSS('overflow-x', 'auto');
  expect(await wrap.evaluate(element => element.scrollHeight - element.clientHeight)).toBe(0);
  expect(await heights()).toEqual(before);
  await page.mouse.wheel(260, 0);
  await expect.poll(() => wrap.evaluate(element => element.scrollLeft)).toBeGreaterThan(50);
  const view = await page.locator('.react-flow__viewport').getAttribute('style');
  await shoot(page, 'local-wide-scrolled');
  expect(await page.locator('.react-flow__viewport').getAttribute('style')).toBe(view);
  const place = (await own.boundingBox())!;
  await page.mouse.move(place.x + 40, place.y + 10);
  await page.mouse.down();
  await page.mouse.move(place.x + 100, place.y + 60, { steps: 5 });
  await page.mouse.up();
  await expect.poll(async () => (await own.boundingBox())!.x - place.x).toBeGreaterThan(40);
});

test('zoomed far out the steps are titled blocks, as large as before', async ({ editorHost, page }) => {
  const ids = await openHere(editorHost, page);
  await finishHere(editorHost, page, 'one', ids);
  await fit(page);
  await expect(step(page, ids.table).locator('.bio-node-preview-table')).toBeVisible();
  const height = () => step(page, ids.table).evaluate(element => (element as HTMLElement).offsetHeight);
  const before = await height();
  await page.mouse.move(640, 700);
  await page.keyboard.down('Control');
  for (let turn = 0; turn < 12; turn += 1) await page.mouse.wheel(0, 120);
  await page.keyboard.up('Control');
  await expect(page.locator('.workflow-canvas-host')).toHaveAttribute('data-lod', 'low');
  await expect(step(page, ids.table).locator('.bio-node-preview')).toBeHidden();
  expect(await height()).toBe(before);
  await shoot(page, 'local-zoomed-out');
});

test('an older website leaves the names of the files and no error', async ({ editorHost, page }) => {
  await openCloud(editorHost, page, { older: true });
  await expect(frameName(page, 'table')).toHaveText('genes.tsv', { timeout: 20_000 });
  await fit(page);
  await expect(step(page, 'table').locator('.bio-node-preview-start')).toHaveCount(0);
  await expect(page.getByText('Could not load preview')).toHaveCount(0);
  await shoot(page, 'cloud-older-website');
});
