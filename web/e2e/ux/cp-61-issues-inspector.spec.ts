import type { Page, Request } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';
import { look, resizeTo, settled, VIEWPORTS } from './look';

const PKG = 'CP-61';
const [WIDE, NARROW] = VIEWPORTS;

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown>; ui?: Record<string, unknown> }
interface Workflow { name: string; nodes: TemplateNode[]; edges: Array<{ id: string; from: { node: string; output: string }; to: { node: string; input: string } }> }

const READY = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [], required_packages: [],
  env_id: 'env', env_ready: true, execution_ready: true, installable: true, errors: [], has_issues: false, summary: 'Ready.',
};
const lacking = (types: string[]) => ({
  ...READY, env_ready: false, execution_ready: false, has_issues: true, summary: '1 tool(s)',
  missing_executables: [{ name: 'fastqc', conda_package: 'fastqc', node_types: types, message: 'fastqc not found' }],
});

const TEMPLATES: Record<string, Workflow> = {
  // String -> Debug: nothing blocks a run; the dependency check says a tool is missing.
  tools: {
    name: 'Auto run',
    nodes: [
      { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } },
      { id: 'dbg', type: 'debug', position: [320, 0], params: {} },
    ],
    edges: [{ id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'dbg', input: 'value' } }],
  },
  // A Text Preview nothing feeds: a blocker.
  blocked: {
    name: 'Auto run blocked',
    nodes: [
      { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } },
      { id: 'show', type: 'text_preview', position: [320, 0], params: {} },
    ],
    edges: [],
  },
  // FastQC is used only inside a subgraph.
  nested: {
    name: 'Nested tool',
    nodes: [
      { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } },
      {
        id: 'sub', type: 'subgraph', position: [340, 0], ui: { title: 'Quality step' },
        params: {
          workflow: { nodes: [{ id: 'qc', type: 'fastqc', position: [0, 0], params: {}, ui: { title: 'Read quality' } }], edges: [] },
          input_ports: [], output_ports: [],
        },
      },
    ],
    edges: [],
  },
  // The blocker on the left of a wide graph: in a narrow window Issues lies over it.
  wide: {
    name: 'Wide graph',
    nodes: [
      { id: 'show', type: 'text_preview', position: [0, 0], params: {} },
      ...[1, 2, 3, 4].map(index => ({ id: `s${index}`, type: 'string_primitive', position: [index * 320, 0] as [number, number], params: { value: `v${index}` } })),
    ],
    edges: [],
  },
};

type Ids = Record<string, string>;

/** Opens a workflow through its template link and maps its node ids to the ones the editor gave them. */
async function openWorkflow(editorHost: EditorHost, page: Page, key: string): Promise<Ids> {
  editorHost.api({
    '/workflow_templates': {
      templates: Object.entries(TEMPLATES).map(([id, workflow]) => ({
        id, name: workflow.name, filename: `${id}.json`, description: '', category: 'Testing', tags: [], tools: [],
        node_count: workflow.nodes.length,
      })),
    },
    ...Object.fromEntries(Object.entries(TEMPLATES).map(([id, workflow]) => [
      `/workflow_templates/${id}.json`, { version: '2.0', app: 'bionodulo', description: '', groups: [], ...workflow },
    ])),
  });
  await editorHost.open(`/?template=${key}`);
  const workflow = TEMPLATES[key];
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  return Object.fromEntries(workflow.nodes.map((node, index) => [
    node.id, loaded.find(candidate => candidate.startsWith(`${node.type}_`) && candidate.endsWith(`_${index}`)) ?? node.id,
  ]));
}

/** Counts the requests an automatic run (and the editor's own check after an edit) sends. */
function countRequests(editorHost: EditorHost, report: object) {
  const seen = { validate: 0, resolve: 0, runs: 0 };
  editorHost.api({
    '/workflow/validate': () => { seen.validate += 1; return { valid: true, errors: [], warnings: [] }; },
    '/manager/resolve': () => { seen.resolve += 1; return report; },
    '/runs': (request: Request) => {
      if (request.method() === 'POST') seen.runs += 1;
      return { run_id: 'r-auto', status: 'queued' };
    },
  });
  return seen;
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const rail = (page: Page) => page.locator('nav.left-rail');

/** Changes the value of the String node once, the way a person does: type, then leave the field. */
async function editOnce(page: Page, id: string, value: string) {
  const field = node(page, id).locator('textarea, input[type="text"]').first();
  await field.click();
  await field.fill(value);
  await page.locator('.react-flow__pane').click({ position: { x: 8, y: 8 } });
}

test.describe('automatic runs', () => {
  test.beforeEach(async ({ context }) => {
    await context.addInitScript(() => localStorage.setItem('bionodulo.queueMode', 'change'));
  });

  test('a run refused for missing tools is tried once after an edit, not again every couple of seconds', async ({ editorHost, page }) => {
    const seen = countRequests(editorHost, lacking(['debug']));
    const ids = await openWorkflow(editorHost, page, 'tools');
    // The check after the workflow opened has gone out.
    await expect.poll(() => seen.resolve).toBeGreaterThan(0);
    await page.waitForTimeout(2500);
    const before = { ...seen };

    await editOnce(page, ids.str, 'edited once');
    // The automatic run 1.5 s after the edit and the editor's own check 2 s after it: one validate and one resolve each.
    await expect.poll(() => seen.resolve - before.resolve, { timeout: 8000 }).toBe(2);
    await page.waitForTimeout(6000);
    expect(seen.validate - before.validate).toBe(2);
    expect(seen.resolve - before.resolve).toBe(2);
    expect(seen.runs).toBe(0);
    // Refused without a word: no question, no Issues opening.
    await expect(page.getByRole('alertdialog')).toHaveCount(0);
    await expect(page.locator('.issues-panel')).toHaveCount(0);
  });

  test('a run refused at a blocker sends nothing and says nothing', async ({ editorHost, page }) => {
    const seen = countRequests(editorHost, READY);
    const ids = await openWorkflow(editorHost, page, 'blocked');
    await expect.poll(() => seen.resolve).toBeGreaterThan(0);
    await page.waitForTimeout(2500);
    const before = { ...seen };

    await editOnce(page, ids.str, 'edited once');
    await page.waitForTimeout(8000);
    // Only the editor's own check of the edit.
    expect(seen.validate - before.validate).toBe(1);
    expect(seen.resolve - before.resolve).toBe(1);
    expect(seen.runs).toBe(0);
    await expect(page.locator('.issues-panel')).toHaveCount(0);
    await expect(page.locator('.island')).not.toContainText('before running');
  });
});

test.describe('issues inside subgraphs', () => {
  test('a tool used only inside a subgraph is needed by its node, and Locate goes there', async ({ editorHost, page }) => {
    editorHost.api({ '/manager/resolve': lacking(['fastqc']) });
    const ids = await openWorkflow(editorHost, page, 'nested');
    await expect(rail(page).getByRole('button', { name: /^Issues/ })).toBeVisible({ timeout: 10_000 });
    await rail(page).getByRole('button', { name: /^Issues/ }).click();
    const tools = page.locator('.issues-section[data-kind="tools"]');
    await expect(tools.locator('.issue-row')).toHaveCount(1);
    await expect(tools).toContainText('Needed by Read quality');
    await look(page, PKG, '1-tool-inside-subgraph');

    await tools.getByRole('button', { name: /Locate/ }).click();
    // The canvas shows the inside of the subgraph, with its node selected and in view.
    const inner = page.locator(`.react-flow__node[data-id="${ids.sub}.qc"]`);
    await expect(inner).toHaveClass(/selected/);
    await expect(page.locator('.subgraph-breadcrumb')).toContainText('Quality step');
    // Its outline says a tool is missing at its own level too.
    await expect(inner.locator('.bio-node')).toHaveClass(/missing-dep/);
  });

  test('when the gate opens Issues over the blocker in a narrow window, the blocker comes into view', async ({ editorHost, page }) => {
    editorHost.api({ '/manager/resolve': READY });
    await resizeTo(page, NARROW);
    const ids = await openWorkflow(editorHost, page, 'wide');
    await settled(page);
    await page.locator('button.run-split-main').click();
    const panel = page.locator('.issues-panel');
    await expect(panel).toBeVisible();
    await expect(node(page, ids.show)).toHaveClass(/selected/);
    await settled(page, { quietFrames: 3 });
    const blocker = (await node(page, ids.show).boundingBox())!;
    const beside = (await panel.boundingBox())!;
    expect(blocker.x).toBeGreaterThanOrEqual(beside.x + beside.width);
    expect(blocker.x + blocker.width).toBeLessThanOrEqual(NARROW.width);
  });
});

test.describe('the inspector beside an open left panel', () => {
  for (const size of [NARROW, WIDE]) {
    test(`a selection at ${size.width} px leaves the Nodes panel in sight`, async ({ editorHost, page }) => {
      // The setting as the backend keeps it: merged over the browser's copy once the editor has loaded.
      editorHost.api({ '/manager/resolve': READY, '/settings': { 'bionodulo.inspector.openOnSelection': true } });
      await resizeTo(page, size);
      const ids = await openWorkflow(editorHost, page, 'tools');
      await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('bionodulo.settings') ?? '{}')['bionodulo.inspector.openOnSelection']))
        .toBe(true);
      await rail(page).getByRole('button', { name: /^Nodes/ }).click();
      const left = page.locator('.rail-panel-wrap.docked-left');
      await expect(left).toBeVisible();
      await node(page, ids.dbg).locator('.bio-node-header').click({ position: { x: 30, y: 10 } });
      await expect(node(page, ids.dbg)).toHaveClass(/selected/);
      await page.waitForTimeout(300);
      await expect(left).not.toHaveClass(/is-collapsed/);
      await expect(left).toBeVisible();
      // Where both fit, the inspector opens beside it; where they do not, F4 is the way.
      await expect(page.locator('.inspector')).toHaveCount(size === WIDE ? 1 : 0);
    });
  }
});
