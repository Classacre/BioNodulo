import type { Page, Request, WebSocketRoute } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { toggleHistory } from '../history';
import { expectInside, expectNoOverlap, look, resizeTo, VIEWPORTS } from './look';
import { openedNodeIds } from '../templateNodeIds';

const PKG = 'UX-11';

const smallCatalog = Object.fromEntries(
  ['string_primitive', 'string_operations', 'debug'].map(id => [id, catalog[id]]),
);

// String -> String Operations -> Debug: the middle step fails.
const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Run controls', description: '', groups: [],
  nodes: [
    { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello bionodulo' } },
    { id: 'up', type: 'string_operations', position: [320, 0], params: { operation: 'upper' } },
    { id: 'dbg', type: 'debug', position: [640, 0], params: {} },
  ],
  edges: [
    { id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'up', input: 'string' } },
    { id: 'e2', from: { node: 'up', output: 'result' }, to: { node: 'dbg', input: 'value' } },
  ],
};

const templates = {
  templates: [{
    id: 'run_controls', name: 'Run controls', filename: 'run_controls.json', description: 'Three steps',
    category: 'Testing', tags: [], tools: [], node_count: workflow.nodes.length,
  }],
};

const ready = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
  required_packages: [], env_id: 'env', env_ready: true, execution_ready: true, installable: true,
  errors: [], has_issues: false, summary: 'Ready.',
};

const REASON = 'unknown operation: "uper" is not one of upper, lower, title, strip, length. '
  + 'Pick one of the listed operations in the node parameters and run the workflow again.';
// A real run folder: the workflow name, a timestamp and a short id, long enough
// that the header has to shorten it at 1024 px.
const RUN_DIR = String.raw`C:\Users\researcher\BioNodulo\workspace\projects\variant-calling-2026\runs\Run_controls_variant_calling_20261123_192624_c9ff95`;

const minutesAgo = (minutes: number) => new Date(Date.now() - minutes * 60_000).toISOString();
const daysAgo = (days: number) => new Date(Date.now() - days * 24 * 3_600_000).toISOString();

/** Four runs from before this session: one still running, one finished, one failed elsewhere, one cancelled. */
const queue = {
  pending: [],
  running: [{
    run_id: 'r-align', status: 'running', workflow_name: 'Align reads', start_time: minutesAgo(3),
    execution_plan: ['trim_1', 'align_1', 'sort_1'],
    node_statuses: [{ node_id: 'trim_1', status: 'completed' }, { node_id: 'align_1', status: 'running' }],
  }],
};
const history = {
  history: [
    {
      run_id: 'r-qc', status: 'completed', workflow_name: 'Quality control', start_time: minutesAgo(40), end_time: minutesAgo(38),
      execution_plan: ['fastqc_1'], node_statuses: [{ node_id: 'fastqc_1', status: 'completed', type: 'fastqc' }],
    },
    {
      run_id: 'r-old-fail', status: 'failed', workflow_name: 'Variant calling with a long name that has to fit the panel',
      start_time: minutesAgo(90), end_time: minutesAgo(89), execution_plan: ['bcftools_call_1794274620191'],
      node_statuses: [{
        node_id: 'bcftools_call_1794274620191', status: 'failed', type: 'bcftools_call',
        error: 'Execution failed for bcftools_call_1794274620191: [E::bcf_hdr_parse] Could not parse the header line: "##contig=<ID=chr1,length=248956422>" in /data/sample-with-a-very-long-file-name.vcf.gz',
      }],
    },
    {
      run_id: 'r-cancelled', status: 'cancelled', workflow_name: 'Assembly', start_time: daysAgo(1), end_time: daysAgo(1),
      execution_plan: ['spades_1'], node_statuses: [],
    },
  ],
};

type Ids = Record<'str' | 'up' | 'dbg', string>;

function socketControl(editorHost: EditorHost) {
  let socket: WebSocketRoute | null = null;
  editorHost.beforeLoad(page => page.routeWebSocket(url => url.pathname.startsWith('/ws'), ws => {
    socket = ws;
    ws.send(editorHost.snapshot());
  }));
  return {
    send(frames: Array<{ type: string; data: Record<string, unknown> }>) {
      if (!socket) throw new Error('the editor has not opened its socket');
      for (const frame of frames) socket.send(JSON.stringify(frame));
    },
  };
}

async function openWorkflow(editorHost: EditorHost, page: Page): Promise<Ids> {
  editorHost.api({
    '/object_info': smallCatalog,
    '/workflow_templates': templates,
    '/workflow_templates/run_controls.json': workflow,
    '/manager/resolve': ready,
    '/queue': queue,
    '/history': history,
    '/runs': (request: Request) => request.method() === 'POST'
      ? { run_id: 'r-live', status: 'queued', name: 'Run controls', workflow_name: 'Run controls' } : {},
    '/runs/r-old-fail/logs': { logs: [{ node_id: 'bcftools_call_1794274620191', level: 'error', message: 'Node failed: [E::bcf_hdr_parse] Could not parse the header line', timestamp: minutesAgo(89) }] },
  });
  await editorHost.open();
  await page.keyboard.press('Control+3');
  await page.getByRole('dialog', { name: 'Templates' }).locator('.template-card').first().click();
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  return openedNodeIds(page, workflow.nodes) as Ids;
}

/** Runs the open workflow and lets its middle step fail, with the stored run the engine would answer. */
async function failedRun(editorHost: EditorHost, page: Page): Promise<Ids> {
  const socket = socketControl(editorHost);
  const ids = await openWorkflow(editorHost, page);
  editorHost.api({
    '/runs/r-live': {
      run_id: 'r-live', status: 'failed', workflow_name: 'Run controls', run_dir: RUN_DIR,
      execution_plan: [ids.str, ids.up, ids.dbg],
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
    { type: 'queue_start', data: { run_id: 'r-live' } },
    { type: 'node_start', data: { run_id: 'r-live', node_id: ids.str, node_type: 'string_primitive', progress: '1/3' } },
    { type: 'node_complete', data: { run_id: 'r-live', node_id: ids.str, outputs: { value: 'hello bionodulo' } } },
    { type: 'node_start', data: { run_id: 'r-live', node_id: ids.up, node_type: 'string_operations', progress: '2/3' } },
    { type: 'node_error', data: { run_id: 'r-live', node_id: ids.up, error: `Execution failed for ${ids.up}: ${REASON}` } },
    { type: 'node_skip', data: { run_id: 'r-live', node_id: ids.dbg, reason: 'skipped_cancelled' } },
    { type: 'queue_finish', data: { run_id: 'r-live', status: 'failed' } },
  ]);
  await expect(page.locator('button.run-split-main')).toHaveText('Run');
  return ids;
}

const runsPanel = (page: Page) => page.getByRole('complementary', { name: 'History' });
const consolePanel = (page: Page) => page.locator('.bottom-console');
const liveRow = (page: Page) => runsPanel(page).locator('.run-row').filter({ hasText: 'Run controls' });

/** Checks `check` at both window sizes, then shoots them. */
async function atEachSize(page: Page, state: string, check: () => Promise<void>) {
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await check();
  }
  await look(page, PKG, state);
}

test.describe('runs read after the fact', () => {
  test('the Runs panel: one filter row with counts, equal rows, the failed node and reason on its row', async ({ editorHost, page }) => {
    await failedRun(editorHost, page);
    await toggleHistory(page);
    const panel = runsPanel(page);
    await expect(panel.locator('.run-row')).toHaveCount(5);
    const filters = panel.getByRole('radiogroup', { name: 'Filter runs by status' });
    await expect(filters.getByRole('radio')).toHaveText(['All 5', 'Running 1', 'Finished 1', 'Failed 2', 'Cancelled 1']);
    await expect(panel).not.toContainText(/Errors|Completed|\berror\b/);
    await expect(panel.locator('.runs-drawer-summary')).toHaveCount(0);
    await expect(liveRow(page).locator('.run-row-failure')).toHaveText(`String Operations: ${REASON}`);
    await expect(panel.locator('.run-row').filter({ hasText: 'Variant calling' }).locator('.run-row-failure'))
      .toHaveText(/^bcftools call: \[E::bcf_hdr_parse\] Could not parse the header line/);

    await atEachSize(page, '1-runs-panel', async () => {
      // A chip that does not fit goes to a second row; none is ever cut.
      const cut = await filters.getByRole('radio').evaluateAll(
        els => els.filter(el => el.scrollWidth > el.clientWidth).map(el => el.textContent),
      );
      expect(cut, 'chips with their text cut').toEqual([]);
      await expectInside(filters, panel);
      for (const chip of await filters.getByRole('radio').all()) await expectInside(chip, panel);
      // The list scrolls; every row and its failure line keep within the panel's width.
      const panelBox = (await panel.boundingBox())!;
      for (const part of [...await panel.locator('.run-row').all(), ...await panel.locator('.run-row-failure').all()]) {
        const box = (await part.boundingBox())!;
        expect(box.x).toBeGreaterThanOrEqual(panelBox.x);
        expect(box.x + box.width).toBeLessThanOrEqual(panelBox.x + panelBox.width + 0.5);
      }
      for (const row of await panel.locator('.run-row').all()) {
        await expect(row.locator('> .run-row-head > .run-row-toggle')).toHaveCount(1);
        await expect(row.locator('.run-row-more')).toHaveCount(1);
      }
    });

    // As narrow as the window inside a chat: each row still reads its name, beside its buttons.
    await resizeTo(page, { width: 700, height: 760 });
    for (const row of await panel.locator('.run-row').all()) {
      const name = (await row.locator('.queue-run-name').boundingBox())!;
      expect(name.width, await row.innerText()).toBeGreaterThan(120);
      expect(name.x + name.width).toBeLessThanOrEqual((await row.locator('.queue-run-actions').boundingBox())!.x);
    }
  });

  test('a failed run opens in place: nodes in order, the reason, Show node selects the node', async ({ editorHost, page }) => {
    const ids = await failedRun(editorHost, page);
    await toggleHistory(page);
    const toggle = liveRow(page).locator('.run-row-toggle');
    await toggle.click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'true');
    const detail = liveRow(page).locator('.run-detail');
    await expect(detail.locator('.run-detail-node-title')).toHaveText(['String', 'String Operations', 'Debug']);
    await expect(detail.locator('.run-detail-reason')).toHaveText(REASON);
    await expect(detail.getByText(RUN_DIR)).toBeVisible();
    // One row open at a time.
    await runsPanel(page).locator('.run-row').filter({ hasText: 'Quality control' }).locator('.run-row-toggle').click();
    await expect(toggle).toHaveAttribute('aria-expanded', 'false');
    await toggle.click();

    await atEachSize(page, '2-failed-run-detail', async () => {
      await detail.evaluate(el => el.scrollIntoView({ block: 'nearest' }));
      const buttons = await detail.locator('.run-detail-actions > .btn').evaluateAll(els => els.map(el => Math.round(el.getBoundingClientRect().top)));
      expect(new Set(buttons).size, 'the detail buttons are not on one line').toBe(1);
      await expectInside(detail.locator('.run-detail-reason'), runsPanel(page));
      await expectInside(detail, runsPanel(page));
    });

    await detail.getByRole('button', { name: /Show node/ }).click();
    await expect(page.locator(`.react-flow__node[data-id="${ids.up}"]`)).toHaveClass(/selected/);
    await expect(page.locator('.react-flow__node.selected')).toHaveCount(1);
  });

  test('the console opens on the newest run, named and in local time, with its outputs folder', async ({ editorHost, page }) => {
    await failedRun(editorHost, page);
    await toggleHistory(page);
    await liveRow(page).locator('.run-row-toggle').click();
    await liveRow(page).getByRole('button', { name: /View log/ }).click();
    const console_ = consolePanel(page);
    await expect(console_).toBeVisible();
    const first = console_.locator('.console-log-group').first();
    await expect(first).toHaveAttribute('data-run-id', 'r-live');
    await expect(first.locator('.console-log-group-toggle')).toHaveAttribute('aria-expanded', 'true');
    await expect(first.locator('.console-log-group-title')).toHaveText(/^Run controls · \d{1,2}:\d{2}:\d{2}/);
    await expect(first.locator('.console-log-node-title')).toContainText(['String', 'String Operations']);
    await expect(console_).not.toContainText('string_operations_');
    const failure = first.locator('.console-log-line.error').first();
    await expect(failure).toContainText(REASON.slice(0, 40));
    await expect(failure).toHaveCSS('color', 'rgb(220, 38, 38)');
    await expect(console_.getByRole('button', { name: 'Outputs' })).toBeVisible();
    await expect(console_.locator('.console-tabs + .console-body')).toHaveCount(1);
    const folder = console_.getByRole('group', { name: 'Output folder of the selected run' });
    await expect(folder.locator('.middle-path')).toHaveAttribute('title', RUN_DIR);

    await atEachSize(page, '3-console-after-failed-run', async () => {
      await expectNoOverlap(folder, console_.getByRole('button', { name: 'Report' }));
      await expectInside(folder, console_.locator('.console-tabs'));
      const path = folder.locator('.middle-path');
      const shown = folder.locator('.middle-path-shown');
      await expect(shown).toBeVisible();
      // The text itself, not just the group box, stays clear of the Copy button.
      await expectNoOverlap(path, folder.getByRole('button', { name: 'Copy output folder path' }));
      await expectInside(shown, path);
      // Cut in one place, the end of the run's folder kept, and nothing painted past the path's box.
      const text = (await shown.textContent()) ?? '';
      expect(text.split('…').length - 1).toBeLessThanOrEqual(1);
      expect(text.endsWith('c9ff95')).toBe(true);
      expect(await shown.evaluate(el => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
    });

    await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
    await folder.getByRole('button', { name: 'Copy output folder path' }).click();
    await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(RUN_DIR);
  });

  test('the console, the Runs panel and a left panel open together without overlapping', async ({ editorHost, page }) => {
    await failedRun(editorHost, page);
    await toggleHistory(page);
    await liveRow(page).locator('.run-row-toggle').click();
    await liveRow(page).getByRole('button', { name: /View log/ }).click();
    await page.locator('.left-rail').getByRole('button', { name: /^Nodes/ }).click();
    const left = page.locator('.rail-panel-wrap.docked-left');
    await expect(left).toBeVisible();
    await atEachSize(page, '4-console-runs-and-left-panel', async () => {
      await expectNoOverlap(left, consolePanel(page));
      if (page.viewportSize()!.width >= 1440) {
        await expectNoOverlap(left, runsPanel(page));
        await expectNoOverlap(runsPanel(page), consolePanel(page));
      } else {
        // Both beside each other would leave the canvas 240 px: Nodes, opened last, stays and Runs waits out of sight.
        await expect(runsPanel(page)).toBeHidden();
        const panel = (await left.boundingBox())!;
        const canvas = (await page.locator('.main-canvas').boundingBox())!;
        expect(canvas.x + canvas.width - (panel.x + panel.width)).toBeGreaterThanOrEqual(480);
      }
    });
  });

  test('the report says when it cannot be loaded and tries again', async ({ editorHost, page }) => {
    let failing = true;
    await failedRun(editorHost, page);
    await page.route(url => url.pathname === '/api/runs/r-live/report', route => (failing
      ? route.fulfill({ status: 500, body: 'boom' })
      : route.fulfill({ status: 200, contentType: 'text/html', body: '<p>Provenance</p>' })));
    await page.locator('.left-rail').getByRole('button', { name: /^Console/ }).click();
    await consolePanel(page).getByRole('button', { name: 'Report' }).click();
    const alert = consolePanel(page).getByRole('alert');
    await expect(alert).toContainText('Could not load the provenance report');
    failing = false;
    await alert.getByRole('button', { name: 'Retry' }).click();
    await expect(consolePanel(page).locator('iframe[title="Run report"]')).toBeVisible();
    await expect(alert).toHaveCount(0);
  });
});
