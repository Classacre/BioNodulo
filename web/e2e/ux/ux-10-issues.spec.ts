import type { Locator, Page, Request, WebSocketRoute } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectInside, expectNoOverlap, expectTextNotClipped, look, resizeTo, VIEWPORTS } from './look';
import { openedNodeIds } from '../templateNodeIds';

const PKG = 'UX-10';

const smallCatalog = Object.fromEntries(
  ['input_file', 'text_preview', 'string_primitive', 'string_operations', 'debug'].map(id => [id, catalog[id]]),
);

interface TemplateNode { id: string; type: string; position: [number, number]; params: Record<string, unknown>; ui?: Record<string, unknown> }
interface TemplateEdge { id: string; from: { node: string; output: string }; to: { node: string; input: string } }

const READY = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [], required_packages: [],
  env_id: 'env', env_ready: true, execution_ready: true, installable: true, errors: [], has_issues: false, summary: 'Ready.',
};
// Three tools the Text Preview step needs and this computer lacks, one with a long name.
const MISSING_TOOLS = {
  ...READY,
  env_ready: false, execution_ready: false, has_issues: true, summary: '3 tool(s), env not ready (3 packages)',
  required_packages: ['seqkit', 'bioconductor-genomicfeatures', 'pigz'],
  missing_executables: ['seqkit', 'bioconductor-genomicfeatures', 'pigz'].map(name => ({
    name, conda_package: name, node_types: ['text_preview'], message: `${name} not found`,
  })),
};
const HOST_MISSING_PIXI = {
  ready: false,
  checks: {
    pixi: { available: false, path: null, required: true, auto_installable: true, description: 'Pixi package manager' },
    node: { available: false, path: null, required: false, auto_installable: false, description: 'Node.js' },
  },
  missing_required: ['pixi'],
  missing_optional: ['node'],
  message: '1 required tool(s) missing',
};

/** A file read into a Text Preview; `linked` connects them. */
function previewFlow(linked: boolean): { nodes: TemplateNode[]; edges: TemplateEdge[] } {
  return {
    nodes: [
      { id: 'file', type: 'input_file', position: [0, 0], params: { file: 'reads/sample.txt' } },
      { id: 'show', type: 'text_preview', position: [360, 0], params: {} },
    ],
    edges: linked ? [{ id: 'e1', from: { node: 'file', output: 'file' }, to: { node: 'show', input: 'file' } }] : [],
  };
}

/** String -> String Operations -> Debug, the run of which fails in the middle. */
const chain = {
  nodes: [
    { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello' } },
    { id: 'ops', type: 'string_operations', position: [340, 0], params: { operation: 'upper' } },
    { id: 'dbg', type: 'debug', position: [680, 0], params: {} },
  ] as TemplateNode[],
  edges: [
    { id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'ops', input: 'string' } },
    { id: 'e2', from: { node: 'ops', output: 'result' }, to: { node: 'dbg', input: 'value' } },
  ] as TemplateEdge[],
};
const REASON = 'unknown operation "uper": pick one of the listed operations and run the workflow again';

type Ids = Record<string, string>;

/** Routes the template, opens it through its link and maps its node ids to the ones the editor gave them. */
async function openTemplate(editorHost: EditorHost, page: Page, graph: { nodes: TemplateNode[]; edges: TemplateEdge[] }, name: string): Promise<Ids> {
  editorHost.api({
    '/object_info': smallCatalog,
    '/workflow_templates': { templates: [{
      id: 'issues', name, filename: 'issues.json', description: '', category: 'Testing', tags: [], tools: [], node_count: graph.nodes.length,
    }] },
    '/workflow_templates/issues.json': { version: '2.0', app: 'bionodulo', name, description: '', groups: [], ...graph },
  });
  await editorHost.open('/?template=issues');
  await expect(page.locator('.react-flow__node')).toHaveCount(graph.nodes.length);
  return openedNodeIds(page, graph.nodes);
}

function countRuns(editorHost: EditorHost, answer: (count: number) => object = count => ({ run_id: `r-${count}`, status: 'queued' })) {
  const posted = { count: 0 };
  editorHost.api({
    '/runs': (request: Request) => {
      if (request.method() !== 'POST') return {};
      posted.count += 1;
      return answer(posted.count);
    },
  });
  return posted;
}

function socketControl(editorHost: EditorHost) {
  let socket: WebSocketRoute | null = null;
  editorHost.beforeLoad(page => page.routeWebSocket(url => url.pathname.startsWith('/ws'), ws => { socket = ws; }));
  return (frames: Array<{ type: string; data: Record<string, unknown> }>) => {
    if (!socket) throw new Error('the editor has not opened its socket');
    for (const frame of frames) socket.send(JSON.stringify(frame));
  };
}

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const port = (page: Page, id: string, dir: 'in' | 'out', name: string) => node(page, id).locator(`.react-flow__handle[data-port="${dir}:${name}"]`);
const runButton = (page: Page) => page.locator('button.run-split-main');
const issuesRail = (page: Page) => page.locator('nav.left-rail').getByRole('button', { name: /^Issues/ });
const issuesPanel = (page: Page) => page.locator('.issues-panel');
const section = (page: Page, name: string) => issuesPanel(page).getByRole('region', { name: new RegExp(`^${name}`) });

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

/**
 * Every row of the open panel, its text and its buttons, lies inside the
 * panel once scrolled to (the list scrolls), and no button lies on the text.
 */
async function expectRowsFit(page: Page) {
  const panel = issuesPanel(page);
  for (const row of await panel.locator('.issue-row').all()) {
    await row.scrollIntoViewIfNeeded();
    await expectInside(row, panel.locator('.issues-body'));
    const text = row.locator('.issue-text');
    for (const button of await row.locator('.issue-actions button').all()) {
      await expectInside(button, row);
      await expectNoOverlap(button, text);
      await expectTextNotClipped(button);
    }
  }
}

test.describe('Issues', () => {
  test('an input nothing feeds stops Run, and linking it clears the ring, the row and the mark', async ({ editorHost, page }) => {
    editorHost.api({ '/manager/resolve': READY });
    const posted = countRuns(editorHost);
    const ids = await openTemplate(editorHost, page, previewFlow(false), 'Preview a file');

    await expect(issuesRail(page)).toBeVisible();
    await expect(issuesRail(page).locator('.rail-badge')).toHaveText('1');
    await expect(issuesRail(page).locator('.rail-badge')).toHaveAttribute('data-tone', 'danger');
    await expect(runButton(page).locator('.run-blocked-mark')).toHaveText('1');
    // The count alone: the warning colour is its ring, not an icon beside it.
    await expect(runButton(page).locator('.run-blocked-mark svg')).toHaveCount(0);
    await expect(runButton(page)).toHaveAccessibleName(/1 issue blocks this run/);

    await runButton(page).click();
    await expect(page.locator('.island').getByText('Fix 1 issue before running')).toBeVisible();
    await expect(issuesPanel(page)).toBeVisible();
    await expect(section(page, 'Connections').locator('.issue-row')).toHaveCount(1);
    await expect(section(page, 'Connections')).toContainText('Text Preview');
    await expect(section(page, 'Connections')).toContainText('Connect Text file');
    const ring = port(page, ids.show, 'in', 'file');
    await expect(ring).toHaveAttribute('data-issue', '');
    expect(await ring.evaluate(el => getComputedStyle(el).borderTopColor)).toBe('rgb(220, 38, 38)');
    await expect(node(page, ids.show).locator('.bio-node-issue-mark')).toBeVisible();
    await page.waitForTimeout(400);
    expect(posted.count).toBe(0);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await expectRowsFit(page);
    }
    await look(page, PKG, '3-unconnected-after-run');

    await dragLink(page, port(page, ids.file, 'out', 'file'), ring);
    await expect(page.locator('.react-flow__edge')).toHaveCount(1);
    await expect(ring).not.toHaveAttribute('data-issue');
    await expect(node(page, ids.show).locator('.bio-node-issue-mark')).toHaveCount(0);
    await expect(runButton(page).locator('.run-blocked-mark')).toHaveCount(0);
    await expect(issuesPanel(page).getByRole('status')).toHaveText('No issues. Ready to run.');
    // Nothing is left to show: the open panel says so and keeps its rail button, which goes with the panel.
    await expect(issuesRail(page)).toHaveAttribute('aria-pressed', 'true');
    await expect(issuesRail(page).locator('.rail-badge')).toHaveCount(0);
    await issuesRail(page).click();
    await expect(issuesPanel(page)).toHaveCount(0);
    await expect(issuesRail(page)).toHaveCount(0);

    await runButton(page).click();
    await expect.poll(() => posted.count).toBe(1);
  });

  test('missing tools show no banner; Run asks once, and Run anyway is not asked again', async ({ editorHost, page }) => {
    editorHost.api({ '/manager/resolve': MISSING_TOOLS });
    const send = socketControl(editorHost);
    const posted = countRuns(editorHost);
    await openTemplate(editorHost, page, previewFlow(true), 'Preview a file');

    // The dependency check runs a moment after load.
    await expect(issuesRail(page).locator('.rail-badge')).toHaveText('3', { timeout: 10_000 });
    await expect(issuesRail(page).locator('.rail-badge')).not.toHaveAttribute('data-tone', 'danger');
    await expect(page.locator('.banner-stack, .dep-banner')).toHaveCount(0);
    await expect(runButton(page).locator('.run-blocked-mark')).toHaveCount(0);
    await look(page, PKG, '1-missing-tools-after-load');

    await runButton(page).click();
    const question = page.getByRole('alertdialog', { name: 'This workflow needs 3 tools that are not installed' });
    await expect(question).toBeVisible();
    await expect(question.locator('code')).toHaveText(['seqkit', 'bioconductor-genomicfeatures', 'pigz']);
    const buttons = question.getByRole('button');
    await expect(buttons).toHaveText(['Cancel', 'Run anyway', 'Install and run']);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      const tops = await buttons.evaluateAll(els => els.map(el => Math.round(el.getBoundingClientRect().top)));
      expect(new Set(tops).size, `the three buttons on one row at ${size.width}`).toBe(1);
      for (const tool of await question.locator('code').all()) await expectInside(tool, question);
      for (const button of await buttons.all()) await expectTextNotClipped(button);
    }
    await look(page, PKG, '4-missing-tools-dialog');

    await question.getByRole('button', { name: 'Run anyway' }).click();
    await expect.poll(() => posted.count).toBe(1);
    send([
      { type: 'queue_start', data: { run_id: 'r-1' } },
      { type: 'queue_finish', data: { run_id: 'r-1', status: 'completed' } },
    ]);
    await expect(runButton(page)).toHaveText('Run');

    await runButton(page).click();
    await expect.poll(() => posted.count).toBe(2);
    await expect(question).toHaveCount(0);
  });

  test('a host that lacks a program says nothing on load and lists it under This computer', async ({ editorHost, page }) => {
    editorHost.api({ '/host_status': HOST_MISSING_PIXI, '/manager/resolve': READY });
    await openTemplate(editorHost, page, previewFlow(true), 'Preview a file');

    await expect(issuesRail(page).locator('.rail-badge')).toHaveText('1');
    await expect(page.locator('.banner-stack, .dep-banner')).toHaveCount(0);
    await expect(page.locator('.island')).not.toContainText(/pixi|prerequisite/i);
    await issuesRail(page).click();
    const host = section(page, 'This computer');
    await expect(host.locator('.issue-row')).toHaveText(/^pixi Not found on this computer/);
    await expect(host.getByRole('button', { name: 'Install pixi' })).toBeVisible();
    await expect(host).toContainText('Optional, not found: node');
  });

  test('a failed run is listed under Last run; Locate shows its node; an edit dims it and the next run clears it', async ({ editorHost, page }) => {
    editorHost.api({ '/manager/resolve': READY });
    const send = socketControl(editorHost);
    const posted = countRuns(editorHost, count => ({ run_id: `r-${count}`, status: 'queued', workflow_name: 'Chain' }));
    const ids = await openTemplate(editorHost, page, chain, 'Chain');
    await expect(issuesRail(page)).toHaveCount(0);

    await runButton(page).click();
    await expect.poll(() => posted.count).toBe(1);
    send([
      { type: 'queue_start', data: { run_id: 'r-1' } },
      { type: 'node_start', data: { run_id: 'r-1', node_id: ids.str, node_type: 'string_primitive', progress: '1/3' } },
      { type: 'node_complete', data: { run_id: 'r-1', node_id: ids.str, outputs: { value: 'hello' } } },
      { type: 'node_start', data: { run_id: 'r-1', node_id: ids.ops, node_type: 'string_operations', progress: '2/3' } },
      { type: 'node_error', data: { run_id: 'r-1', node_id: ids.ops, error: `Execution failed for ${ids.ops}: ${REASON}` } },
      { type: 'queue_finish', data: { run_id: 'r-1', status: 'failed' } },
    ]);
    await expect(runButton(page)).toHaveText('Run');

    await issuesRail(page).click();
    const last = section(page, 'Last run');
    await expect(last.locator('.issue-row')).toHaveCount(1);
    await expect(last).toContainText('String Operations');
    await expect(last).toContainText(REASON);
    await expect(last.getByRole('button', { name: /View log/ })).toBeVisible();
    await expect(last.getByRole('button', { name: /Copy/ })).toBeVisible();

    // Move the node off screen first, so Locate has something to do.
    await page.locator('.react-flow__pane').click({ position: { x: 5, y: 5 } });
    await page.keyboard.press('Control+0');
    await last.getByRole('button', { name: /Locate/ }).click();
    await expect(node(page, ids.ops)).toHaveClass(/selected/);
    await expectInside(node(page, ids.ops), page.locator('.react-flow__pane'));

    await node(page, ids.ops).locator('select').first().selectOption('lower');
    await expect(last.locator('.issue-row')).toHaveClass(/is-stale/);
    await expect(last).toContainText('Edited since this run');

    await runButton(page).click();
    await expect.poll(() => posted.count).toBe(2);
    send([{ type: 'queue_start', data: { run_id: 'r-2' } }]);
    await expect(section(page, 'Last run')).toHaveCount(0);
  });

  test('all five sections fit the narrowest panel and leave the canvas top free', async ({ editorHost, page, context }) => {
    await context.addInitScript(() => localStorage.setItem('bionodulo.panel.widths', JSON.stringify({ issues: 280 })));
    editorHost.api({ '/host_status': HOST_MISSING_PIXI, '/manager/resolve': MISSING_TOOLS });
    const send = socketControl(editorHost);
    const posted = countRuns(editorHost, count => ({ run_id: `r-${count}`, status: 'queued', workflow_name: 'Everything' }));
    const graph = {
      nodes: [
        ...previewFlow(false).nodes,
        { id: 'empty', type: 'input_file', position: [0, 260] as [number, number], params: {} },
        ...chain.nodes.map(item => ({ ...item, position: [item.position[0], item.position[1] + 520] as [number, number] })),
      ],
      edges: chain.edges,
    };
    const ids = await openTemplate(editorHost, page, graph, 'Everything');
    // Six rows: the badge counts the two that stop a run, the number on the Run button, and says so.
    await expect(issuesRail(page)).toHaveAccessibleName('Issues. 2 issues stop a run, 4 more to look at', { timeout: 10_000 });
    await expect(issuesRail(page).locator('.rail-badge')).toHaveText('2');
    await expect(runButton(page).locator('.run-blocked-mark')).toHaveText('2');

    // A run of the selection gets past the gate (its nodes have what they need) and fails.
    await page.locator('.react-flow__pane').click({ position: { x: 5, y: 5 } });
    await node(page, ids.ops).click();
    await page.getByRole('button', { name: 'Run options' }).click();
    await page.getByRole('menuitem', { name: /Run selected/ }).click();
    await expect.poll(() => posted.count).toBe(1);
    send([
      { type: 'queue_start', data: { run_id: 'r-1' } },
      { type: 'node_error', data: { run_id: 'r-1', node_id: ids.ops, error: `Execution failed for ${ids.ops}: ${REASON}` } },
      { type: 'queue_finish', data: { run_id: 'r-1', status: 'failed' } },
    ]);
    // Run again, with its number: the button is without one only while a press is under way.
    await expect(runButton(page)).toHaveText('Run2');

    await issuesRail(page).click();
    await expect(issuesPanel(page).locator('.issues-section-title > span:first-child'))
      .toHaveText(['Connections', 'Values', 'Missing tools', 'This computer', 'Last run']);
    const width = await issuesPanel(page).evaluate(el => Math.round(el.getBoundingClientRect().width));
    expect(width).toBeLessThanOrEqual(281);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await expectRowsFit(page);
      // The panel is a dock like any other: it takes the side the shell gives
      // it and leaves the canvas top, where the subgraph breadcrumb sits, free.
      const free = await page.locator('.workflow-canvas-host').evaluate(el => {
        const box = el.getBoundingClientRect();
        const inset = parseFloat(getComputedStyle(el).getPropertyValue('--left-panel-inset')) || 0;
        const x = box.left + inset + (box.width - inset) / 2;
        return { left: box.left + inset, top: document.elementFromPoint(x, box.top + 20)?.closest('.issues-panel') === null };
      });
      const panelBox = (await issuesPanel(page).boundingBox())!;
      expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(free.left + 1);
      expect(free.top).toBe(true);
    }
    await look(page, PKG, '2-issues-panel-five-sections');
  });

  test('Run selected runs the selection while another node is not ready: the engine checks only what runs', async ({ editorHost, page }) => {
    editorHost.api({ '/manager/resolve': READY });
    const posted = countRuns(editorHost);
    const checked: Array<string[] | undefined> = [];
    // The engine's answer as it gives it: for the whole workflow the unready
    // Text Preview refuses it, for a selection only what the selection reads from counts.
    editorHost.api({
      '/workflow/validate': (request: Request) => {
        const body = request.postDataJSON() as { target_nodes?: string[] };
        checked.push(body.target_nodes);
        return body.target_nodes
          ? { valid: true, errors: [], warnings: [] }
          : { valid: false, errors: ["Node 'show' (text_preview) missing required input 'file'"], warnings: [] };
      },
    });
    const graph = {
      nodes: [
        ...chain.nodes,
        { id: 'show', type: 'text_preview', position: [0, 300] as [number, number], params: {} },
      ],
      edges: chain.edges,
    };
    const ids = await openTemplate(editorHost, page, graph, 'Part ready');

    // The whole workflow is stopped, at the node that is not ready.
    await runButton(page).click();
    await expect(issuesPanel(page)).toBeVisible();
    await expect(issuesPanel(page).locator('.issue-row')).toHaveCount(1);
    await page.waitForTimeout(400);
    expect(posted.count).toBe(0);

    await page.locator('.react-flow__pane').click({ position: { x: 5, y: 5 } });
    await node(page, ids.dbg).click();
    await page.getByRole('button', { name: 'Run options' }).click();
    await page.getByRole('menuitem', { name: /Run selected/ }).click();
    await expect.poll(() => posted.count).toBe(1);
    // The check of the whole workflow two seconds after it was opened can come later than this one.
    expect(checked).toContainEqual([ids.dbg]);
    await expect(page.locator('.island')).not.toContainText('Validation failed');
  });

  test('a Runs count of 12 or of 100 moves nothing in the top bar and leaves the label in the middle', async ({ editorHost, page }) => {
    const queued = (count: number) => ({
      pending: Array.from({ length: count }, (_, index) => ({
        run_id: `q-${index}`, status: 'pending', workflow_name: 'Queued', execution_plan: [], node_statuses: [],
      })),
      running: [],
    });
    const runs = page.locator('.topbar .runs-button');
    const measure = async () => ({
      boxes: await Promise.all(['.topbar .runs-button', 'button.run-split-main', '.topbar .btn-ai'].map(async selector => {
        const box = (await page.locator(selector).boundingBox())!;
        return [Math.round(box.x), Math.round(box.width)];
      })),
      // The middle of the word "Runs" against the middle of its button.
      offset: await runs.evaluate(button => {
        const text = [...button.childNodes].find(child => child.nodeType === Node.TEXT_NODE && child.textContent?.trim());
        const range = document.createRange();
        range.selectNodeContents(text as Node);
        const word = range.getBoundingClientRect();
        const box = button.getBoundingClientRect();
        return Math.abs((word.left + word.width / 2) - (box.left + box.width / 2));
      }),
    });
    const counts = [0, 12, 100];
    const seen: Awaited<ReturnType<typeof measure>>[] = [];
    for (const count of counts) {
      editorHost.api({ '/queue': queued(count) });
      if (count === 0) await editorHost.open();
      else await page.reload({ waitUntil: 'domcontentloaded' });
      await page.locator('#bn-boot').waitFor({ state: 'detached' });
      await expect(runs.locator('.runs-button-badge')).toHaveAttribute('data-count', count > 99 ? '99+' : String(count));
      // Widths are compared once the interface font is in, the same on every load.
      await page.evaluate(() => document.fonts.ready);
      seen.push(await measure());
      if (count > 0) {
        const badge = runs.locator('.runs-button-badge');
        expect((await badge.boundingBox())!.y, 'the count is drawn whole below the window edge').toBeGreaterThanOrEqual(0);
        // The count lies on the corner, clear of the label.
        const clear = await runs.evaluate(button => {
          const text = [...button.childNodes].find(child => child.nodeType === Node.TEXT_NODE && child.textContent?.trim());
          const range = document.createRange();
          range.selectNodeContents(text as Node);
          const word = range.getBoundingClientRect();
          const count = button.querySelector('.runs-button-badge')!.getBoundingClientRect();
          return { ok: word.right <= count.left || word.top >= count.bottom, word: word.toJSON(), count: count.toJSON() };
        });
        expect(clear.ok, `the count ${count} clears the label: ${JSON.stringify(clear)}`).toBe(true);
      }
    }
    for (const [index, value] of seen.entries()) {
      expect(value.boxes, `${counts[index]} runs`).toEqual(seen[0].boxes);
      expect(value.offset, `the label is in the middle with ${counts[index]} runs`).toBeLessThanOrEqual(1.5);
    }
    await look(page, PKG, '5-runs-count-100');
  });
});
