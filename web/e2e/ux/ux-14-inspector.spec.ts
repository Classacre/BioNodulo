import { readFileSync } from 'node:fs';
import type { Locator, Page, WebSocketRoute } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectContrast, look, resizeTo, VIEWPORTS } from './look';

const PKG = 'UX-14';
const [WIDE, NARROW] = VIEWPORTS;

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown>; parentId?: string; ui?: Record<string, unknown> }
interface Workflow { name: string; nodes: TemplateNode[]; edges: Array<{ id: string; from: { node: string; output: string }; to: { node: string; input: string } }>; groups?: unknown[] }

// MMseqs2 Taxonomy has 94 parameters and AdapterRemoval nine outputs; below
// them, String -> String Operations -> Debug in a group, which the runs play
// through.
const inspected: Workflow = {
  name: 'Inspector', groups: [],
  nodes: [
    { id: 'tax', type: 'mmseqs2_taxonomy_assignment', position: [0, 0], params: {} },
    { id: 'ar', type: 'adapter_removal', position: [460, -40], params: {} },
    { id: 'steps', type: 'group', position: [-40, 360], params: {}, ui: { title: 'Text steps', width: 980, height: 320 } },
    { id: 'str', type: 'string_primitive', position: [0, 420], params: { value: 'hello inspector' }, parentId: 'steps' },
    { id: 'up', type: 'string_operations', position: [320, 420], params: { operation: 'upper' }, parentId: 'steps' },
    { id: 'dbg', type: 'debug', position: [640, 420], params: {}, parentId: 'steps' },
  ],
  edges: [
    { id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'up', input: 'string' } },
    { id: 'e2', from: { node: 'up', output: 'result' }, to: { node: 'dbg', input: 'value' } },
  ],
};
// The same without MMseqs2 Taxonomy, whose empty inputs would stop a run.
const runnable: Workflow = { ...inspected, name: 'Inspector runs', nodes: inspected.nodes.filter(entry => entry.id !== 'tax') };
// A shipped template with 43 nodes in 7 groups, for the outline.
const robust = JSON.parse(readFileSync(new URL('../../../templates/robust_designer.json', import.meta.url), 'utf8')) as Workflow;
const TEMPLATES: Record<string, Workflow> = { inspected, runnable, robust };

const BIG = 'mmseqs2_taxonomy_assignment';
const REASON = 'unknown operation: "uper" is not one of upper, lower, title, strip, length. '
  + 'Pick one of the listed operations in the node parameters and run the workflow again.';

type Ids = Record<string, string>;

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

/** Opens a workflow through its template link; its nodes get fresh ids ending in their index, mapped back here. */
async function openWorkflow(editorHost: EditorHost, page: Page, id: string): Promise<Ids> {
  editorHost.api({
    '/workflow_templates': {
      templates: Object.entries(TEMPLATES).map(([key, workflow]) => ({
        id: key, name: workflow.name, filename: `${key}.json`, description: '', category: 'Testing', tags: [], tools: [],
        node_count: workflow.nodes.length,
      })),
    },
    ...Object.fromEntries(Object.entries(TEMPLATES).map(([key, workflow]) => [`/workflow_templates/${key}.json`, workflow])),
    // This computer lacks the program MMseqs2 Taxonomy runs; nothing else is missing.
    '/manager/resolve': request => {
      const lacking = (request.postData() ?? '').includes(BIG);
      return {
        missing_nodes: [], missing_packages: [], missing_r_packages: [], required_packages: [],
        missing_executables: lacking ? [{ name: 'mmseqs', node_types: [BIG] }] : [],
        env_id: 'env', env_ready: true, execution_ready: !lacking, installable: true, errors: [], has_issues: lacking, summary: '',
      };
    },
  });
  await editorHost.open(`/?template=${id}`);
  const workflow = TEMPLATES[id];
  await expect(page.locator('.react-flow__node').first()).toBeVisible();
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  return Object.fromEntries(workflow.nodes.map((node, index) => [
    node.id, loaded.find(candidate => candidate.startsWith(`${node.type}_`) && candidate.endsWith(`_${index}`)) ?? node.id,
  ]));
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const inspector = (page: Page) => page.getByRole('complementary', { name: 'Inspector' });
const search = (page: Page) => inspector(page).getByRole('searchbox', { name: 'Search parameters by name or description' });
const row = (page: Page, key: string) => inspector(page).locator(`.inspector-param[data-param="${key}"]`);
const tab = (page: Page, name: string) => inspector(page).getByRole('tab', { name });
const runsPanel = (page: Page) => page.getByRole('complementary', { name: 'Runs' });

/** Selects a node with a press on its header. */
async function select(page: Page, id: string) {
  const header = (await node(page, id).locator('.bio-node-header').boundingBox())!;
  await page.mouse.click(header.x + header.width - 12, header.y + header.height / 2);
  await expect(node(page, id)).toHaveClass(/selected/);
}

/** A press on the canvas where nothing is, which clears the selection. */
async function pressEmptyCanvas(page: Page) {
  const spot = await page.locator('.react-flow__pane').evaluate(pane => {
    const box = pane.getBoundingClientRect();
    for (const [fx, fy] of [[0.97, 0.05], [0.5, 0.05], [0.97, 0.5], [0.05, 0.05]]) {
      const x = box.left + box.width * fx;
      const y = box.top + box.height * fy;
      if (document.elementFromPoint(x, y) === pane) return { x, y };
    }
    return null;
  });
  expect(spot, 'an empty spot on the canvas').not.toBeNull();
  await page.mouse.click(spot!.x, spot!.y);
}

async function sectionCount(page: Page, section: string): Promise<number> {
  return Number(await inspector(page).locator(`[data-section="${section}"] .inspector-section-count`).textContent());
}

/** `inner` lies within the left and right edges of `outer` (it may be scrolled out of sight vertically). */
async function expectWithinWidth(inner: Locator, outer: Locator) {
  const [a, b] = [(await inner.boundingBox())!, (await outer.boundingBox())!];
  expect(a.x, `${inner} starts left of ${outer}`).toBeGreaterThanOrEqual(b.x - 0.5);
  expect(a.x + a.width, `${inner} ends right of ${outer}`).toBeLessThanOrEqual(b.x + b.width + 0.5);
}

/** Every label of the Parameters tab is whole, and every row within the panel's width. */
async function expectRowsWhole(page: Page) {
  const panel = inspector(page);
  const cut = await panel.locator('.inspector-param-label, .inspector-param-key, .inspector-param-desc').evaluateAll(
    els => els.filter(el => el.scrollWidth > el.clientWidth + 1).map(el => el.textContent),
  );
  expect(cut, 'texts cut in the Parameters tab').toEqual([]);
  const outside = await panel.evaluate(aside => {
    const edges = aside.getBoundingClientRect();
    return [...aside.querySelectorAll('.inspector-param')].filter(element => {
      const box = element.getBoundingClientRect();
      return box.left < edges.left - 0.5 || box.right > edges.right + 0.5;
    }).length;
  });
  expect(outside, 'rows wider than the panel').toBe(0);
}

test.describe.configure({ timeout: 90_000 });

test.describe('opening and closing', () => {
  test('F4, the toolbar\'s Inspector button and the menu\'s Properties open it for the selected node; Runs and the assistant take turns with it', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.tax);

    await page.keyboard.press('F4');
    await expect(inspector(page)).toBeVisible();
    await expect(inspector(page).locator('.inspector-title')).toHaveText('MMseqs2 Taxonomy');
    await expect(search(page)).toBeFocused();
    // Docked beside the canvas, not over it.
    const canvasBox = (await page.locator('.react-flow').boundingBox())!;
    const panelBox = (await inspector(page).boundingBox())!;
    expect(canvasBox.x + canvasBox.width).toBeLessThanOrEqual(panelBox.x + 0.5);
    expect(Math.round(panelBox.width)).toBe(360);

    // Escape in the empty search closes it and gives the keyboard back to the node.
    await page.keyboard.press('Escape');
    await expect(inspector(page)).toHaveCount(0);
    await expect(node(page, ids.tax)).toBeFocused();

    await page.getByRole('toolbar', { name: 'Selection' }).getByRole('button', { name: 'Inspector' }).click();
    await expect(inspector(page)).toBeVisible();
    await expect(page.getByRole('toolbar', { name: 'Selection' }).getByRole('button', { name: 'Inspector' })).toHaveAttribute('aria-pressed', 'true');
    await inspector(page).getByRole('button', { name: 'Close the inspector' }).click();
    await expect(inspector(page)).toHaveCount(0);

    await node(page, ids.up).locator('.bio-node-header').click({ button: 'right' });
    await page.getByRole('menuitem', { name: 'Properties', exact: true }).click();
    await expect(tab(page, 'Parameters')).toHaveAttribute('aria-selected', 'true');
    await expect(inspector(page).locator('.inspector-title')).toHaveText('String Operations');

    // One thing on the right at a time.
    await page.locator('.topbar .runs-button').click();
    await expect(runsPanel(page)).toBeVisible();
    await expect(inspector(page)).toHaveCount(0);
    await page.keyboard.press('F4');
    await expect(inspector(page)).toBeVisible();
    await expect(runsPanel(page)).toHaveCount(0);
    await page.locator('.topbar .btn-ai').click();
    await expect(page.locator('.ai-drawer')).toBeVisible();
    await expect(inspector(page)).toHaveCount(0);
    await page.keyboard.press('F4');
    await expect(inspector(page)).toBeVisible();
    await expect(page.locator('.ai-drawer')).toBeHidden();
  });

  test('below 1100 px it lies over the canvas and Escape closes it', async ({ editorHost, page }) => {
    await resizeTo(page, NARROW);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.tax);
    await page.keyboard.press('F4');
    await expect(inspector(page)).toBeVisible();
    await expect(page.locator('.app-shell')).toHaveClass(/docks-overlay/);
    await look(page, PKG, '2-parameters-overlay');
    await resizeTo(page, NARROW);
    await search(page).focus();
    await page.keyboard.press('Escape');
    await expect(inspector(page)).toHaveCount(0);
  });
});

test.describe('the Parameters tab of a node with 94 parameters', () => {
  test('lists all of them in three sections with descriptions; a raw name finds one; an edit is one undo step; Reset restores the default', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.tax);
    await page.keyboard.press('F4');

    const [required, optional, advanced] = [await sectionCount(page, 'required'), await sectionCount(page, 'optional'), await sectionCount(page, 'advanced')];
    expect(required + optional + advanced).toBeGreaterThan(40);
    await expect(inspector(page).locator('.inspector-param')).toHaveCount(required + optional);
    await inspector(page).getByRole('button', { name: /^Advanced/ }).click();
    await expect(inspector(page).locator('.inspector-param')).toHaveCount(required + optional + advanced);
    await expect(row(page, 'database_type')).toContainText('Taxonomy database type: amino acid or nucleotide');
    await expect(row(page, 'database_type').locator('.inspector-param-key')).toHaveText('database_type');

    // Section headings stay in view while the list scrolls under them.
    const list = inspector(page).locator('.inspector-params .inspector-scroll');
    await list.evaluate(el => { el.scrollTop = el.scrollHeight * 0.6; });
    const head = inspector(page).locator('[data-section="advanced"] .inspector-section-head');
    await expect.poll(async () => Math.round((await head.boundingBox())!.y - (await list.boundingBox())!.y)).toBeLessThanOrEqual(1);
    await expectRowsWhole(page);
    await look(page, PKG, '1-parameters-scrolled');

    await search(page).fill('comp_bias');
    await expect(inspector(page).locator('.inspector-param')).toHaveCount(1);
    await expect(row(page, 'comp_bias_corr_scale')).toContainText('Used only when Dbtype is 1');
    await search(page).fill('');

    // An edit changes the node; one Undo reverts it.
    const field = row(page, 'sensitivity').locator('input').first();
    await field.fill('5.7');
    await field.press('Enter');
    await expect(field).toBeFocused();
    await expect(row(page, 'sensitivity')).toHaveAttribute('data-changed', 'true');
    await expect(node(page, ids.tax).locator('[data-widget="sensitivity"] input')).toHaveValue('5.7');
    await select(page, ids.tax);
    await page.keyboard.press('Control+z');
    await expect(node(page, ids.tax).locator('[data-widget="sensitivity"]')).toHaveCount(0);
    await expect(row(page, 'sensitivity')).not.toHaveAttribute('data-changed', 'true');

    // Reset takes the stored value away: the default holds again.
    await field.fill('6');
    await field.press('Enter');
    await expect(row(page, 'sensitivity')).toHaveAttribute('data-changed', 'true');
    await row(page, 'sensitivity').getByRole('button', { name: 'Reset Sensitivity to its default' }).click();
    await expect(row(page, 'sensitivity')).not.toHaveAttribute('data-changed', 'true');
    await expect(node(page, ids.tax).locator('[data-widget="sensitivity"]')).toHaveCount(0);
    await expect(field).toHaveValue('2');
  });

  test('"Show on node" keeps an optional parameter on the node in compact density', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.tax);
    await page.keyboard.press('F4');
    await expect(node(page, ids.tax).locator('[data-widget="evalue"]')).toHaveCount(0);
    const keep = row(page, 'evalue').getByRole('button', { name: 'Show Evalue on the node' });
    await keep.click();
    await expect(keep).toHaveAttribute('aria-pressed', 'true');
    await expect(node(page, ids.tax).locator('[data-widget="evalue"]')).toBeVisible();
    await keep.click();
    await expect(node(page, ids.tax).locator('[data-widget="evalue"]')).toHaveCount(0);
  });

  test('a linked parameter says where its value comes from and has no field', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.up);
    await page.keyboard.press('F4');
    await expect(row(page, 'string')).toContainText('String (Value)');
    await expect(row(page, 'string').locator('input, textarea, select')).toHaveCount(0);
  });

  test('descriptions read well in the dark palette', async ({ editorHost, page }) => {
    editorHost.beforeLoad(p => p.addInitScript(() => localStorage.setItem('bionodulo.palette', 'dark')));
    await resizeTo(page, WIDE);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.tax);
    await page.keyboard.press('F4');
    for (const part of await inspector(page).locator('.inspector-param-desc, .inspector-param-label').all()) {
      await expectContrast(part, 4.5);
    }
    await expectContrast(inspector(page).locator('.inspector-param-key').first(), 4.5);
    await expectContrast(inspector(page).locator('.inspector-param-facts').first(), 4.5);
    await look(page, PKG, '6-parameters-dark');
  });
});

test.describe('the Info tab', () => {
  test('shows the description, the inputs and outputs with their types, what the node needs and its documentation', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    const ids = await openWorkflow(editorHost, page, 'inspected');
    await select(page, ids.tax);
    await page.keyboard.press('F4');
    await tab(page, 'Info').click();
    const panel = inspector(page);
    await expect(panel.locator('.inspector-description')).toHaveText(catalog[BIG].description);
    const [inputs, outputs] = [panel.locator('.inspector-table').nth(0), panel.locator('.inspector-table').nth(1)];
    await expect(inputs).toContainText('Input FASTA');
    await expect(inputs).toContainText('FASTA');
    await expect(outputs).toContainText('Taxonomy TSV');
    const program = panel.locator('.inspector-tool').filter({ hasText: 'program' });
    await expect(program).toContainText('mmseqs');
    await expect(program).toContainText('Not installed');
    await expect(panel.getByRole('link', { name: 'Open the documentation (opens in your browser)' }))
      .toHaveAttribute('href', String(catalog[BIG].documentation_url));
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      for (const table of [inputs, outputs]) await expectWithinWidth(table, panel);
      const wide = await panel.locator('.inspector-table td').evaluateAll(els => els.filter(el => el.scrollWidth > el.clientWidth + 1).length);
      expect(wide, 'cells wider than their column').toBe(0);
    }
    await look(page, PKG, '3-info');
  });
});

test.describe('the Run tab', () => {
  test('after a failed run: the reason with Copy and the node\'s last log lines; after a finished one: every output', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    await resizeTo(page, WIDE);
    let runId = 'r-fail';
    editorHost.api({
      '/runs': request => (request.method() === 'POST' ? { run_id: runId, status: 'queued', name: 'Inspector', workflow_name: 'Inspector' } : {}),
    });
    const ids = await openWorkflow(editorHost, page, 'runnable');
    editorHost.api({
      '/runs/r-fail': {
        run_id: 'r-fail', status: 'failed', workflow_name: 'Inspector', execution_plan: [ids.str, ids.up, ids.dbg],
        node_statuses: [
          { node_id: ids.str, status: 'completed', type: 'string_primitive' },
          { node_id: ids.up, status: 'failed', type: 'string_operations', error: `Execution failed for ${ids.up}: ${REASON}` },
          { node_id: ids.dbg, status: 'skipped_cancelled', type: 'debug' },
        ],
        result: { metadata: { nodes: {} } },
      },
    });
    const posted = page.waitForResponse(response => response.url().endsWith('/api/runs') && response.request().method() === 'POST');
    await page.locator('button.run-split-main').click();
    await posted;
    socket.send([
      { type: 'queue_start', data: { run_id: 'r-fail' } },
      { type: 'node_start', data: { run_id: 'r-fail', node_id: ids.str, node_type: 'string_primitive', progress: '1/3' } },
      { type: 'node_complete', data: { run_id: 'r-fail', node_id: ids.str, outputs: { value: 'hello inspector' } } },
      { type: 'node_start', data: { run_id: 'r-fail', node_id: ids.up, node_type: 'string_operations', progress: '2/3' } },
      { type: 'log', data: { run_id: 'r-fail', node_id: ids.up, level: 'info', message: 'operation: uper' } },
      { type: 'log', data: { run_id: 'r-fail', node_id: ids.up, level: 'error', message: `Node failed: ${REASON}` } },
      { type: 'node_error', data: { run_id: 'r-fail', node_id: ids.up, error: `Execution failed for ${ids.up}: ${REASON}` } },
      { type: 'node_skip', data: { run_id: 'r-fail', node_id: ids.dbg, reason: 'skipped_cancelled' } },
      { type: 'queue_finish', data: { run_id: 'r-fail', status: 'failed' } },
    ]);
    await expect(page.locator('button.run-split-main')).toHaveText('Run');

    await page.keyboard.press('Escape');
    await select(page, ids.up);
    await page.keyboard.press('F4');
    await tab(page, 'Run').click();
    const panel = inspector(page);
    await expect(panel.locator('.inspector-run-reason')).toContainText(REASON);
    await expect(panel.getByRole('button', { name: 'Copy reason' })).toBeVisible();
    // The node's own lines of that run, the engine's start and error lines among them.
    await expect(panel.locator('.inspector-log-message')).toHaveText([
      'Node start [2/3] string_operations', 'operation: uper', `Node failed: ${REASON}`, `Node error: ${REASON}`,
    ]);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      for (const part of ['.inspector-run-reason', '.inspector-log']) {
        const box = panel.locator(part);
        expect(await box.evaluate(el => el.scrollWidth <= el.clientWidth + 1), `${part} overflows sideways`).toBe(true);
        await expectWithinWidth(box, panel);
      }
      await expect(panel.locator('.inspector-log-message').first()).toHaveCSS('font-family', /mono/i);
    }
    await look(page, PKG, '4-run-failed');

    // A finished run: every output of a node, not the three the node itself shows.
    runId = 'r-ok';
    await resizeTo(page, WIDE);
    await page.locator('button.run-split-main').click();
    socket.send([
      { type: 'queue_start', data: { run_id: 'r-ok' } },
      { type: 'node_start', data: { run_id: 'r-ok', node_id: ids.str, node_type: 'string_primitive', progress: '1/3' } },
      { type: 'node_complete', data: { run_id: 'r-ok', node_id: ids.str, outputs: { value: 'hello inspector' } } },
      { type: 'node_start', data: { run_id: 'r-ok', node_id: ids.up, node_type: 'string_operations', progress: '2/3' } },
      { type: 'node_complete', data: { run_id: 'r-ok', node_id: ids.up, outputs: { result: 'HELLO INSPECTOR', length: 15, matched: false } } },
      { type: 'node_start', data: { run_id: 'r-ok', node_id: ids.dbg, node_type: 'debug', progress: '3/4' } },
      { type: 'node_complete', data: { run_id: 'r-ok', node_id: ids.dbg, outputs: { value: 'HELLO INSPECTOR' } } },
      { type: 'node_start', data: { run_id: 'r-ok', node_id: ids.ar, node_type: 'adapter_removal', progress: '4/4' } },
      { type: 'node_complete', data: { run_id: 'r-ok', node_id: ids.ar, outputs: Object.fromEntries(
        ['settings', 'truncated', 'singleton_truncated', 'collapsed', 'discarded'].map(name => [`output_${name}`, `run/ar/${name}.fq`]),
      ) } },
      { type: 'queue_finish', data: { run_id: 'r-ok', status: 'completed' } },
    ]);
    await expect(page.locator('button.run-split-main')).toHaveText('Run');
    await expect(panel.locator('.inspector-run-outputs')).toContainText('HELLO INSPECTOR');
    await expect(panel.locator('.inspector-run-reason')).toHaveCount(0);
    await select(page, ids.ar);
    await expect(panel.locator('.inspector-title')).toHaveText('AdapterRemoval');
    await expect(panel.locator('.inspector-run-outputs .node-run-output')).toHaveCount(5);
    await expect(node(page, ids.ar).locator('.node-run-result .node-run-output')).toHaveCount(3);
  });
});

test.describe('the outline', () => {
  test('lists the nodes of a 43-node template by group with nothing selected; a press selects a node and centres it', async ({ editorHost, page }) => {
    await resizeTo(page, WIDE);
    await openWorkflow(editorHost, page, 'robust');
    await pressEmptyCanvas(page);
    await page.keyboard.press('F4');
    const panel = inspector(page);
    await expect(panel.locator('.inspector-title')).toHaveText('Outline');
    const runnable = robust.nodes.filter(entry => !['group', 'note', 'reroute'].includes(entry.type)).length;
    await expect(panel.locator('.inspector-outline-count')).toHaveText(`${runnable} nodes · 7 groups`);
    await expect(panel.locator('.inspector-outline-row')).toHaveCount(runnable);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      // Every status dot on one vertical line, every row inside the panel.
      const dots = await panel.locator('.inspector-outline-row .inspector-status-dot').evaluateAll(
        els => els.map(el => Math.round(el.getBoundingClientRect().left)),
      );
      expect(new Set(dots).size).toBe(1);
      const cut = await panel.locator('.inspector-outline-kind').evaluateAll(
        els => els.filter(el => el.scrollWidth > el.clientWidth + 1 && el.clientWidth < 40).map(el => el.textContent),
      );
      expect(cut, 'node kinds cut to a stub').toEqual([]);
    }
    await resizeTo(page, WIDE);
    await look(page, PKG, '5-outline');

    const target = panel.locator('.inspector-outline-row').nth(20);
    const id = await target.getAttribute('data-node');
    await target.click();
    await expect(node(page, id!)).toHaveClass(/selected/);
    // Brought into view: its middle is inside the canvas.
    const pane = (await page.locator('.react-flow__pane').boundingBox())!;
    await expect.poll(async () => {
      const box = (await node(page, id!).boundingBox())!;
      const [x, y] = [box.x + box.width / 2, box.y + box.height / 2];
      return x > pane.x && x < pane.x + pane.width && y > pane.y && y < pane.y + pane.height;
    }).toBe(true);
  });
});

