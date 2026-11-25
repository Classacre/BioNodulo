import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page, Request, WebSocketRoute } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, look, resizeTo, VIEWPORTS } from './look';

const PKG = 'UX-03';

const smallCatalog = Object.fromEntries(
  ['string_primitive', 'string_operations', 'debug', 'math'].map(id => [id, catalog[id]]),
);

// Two branches: String -> String Operations (upper) -> Debug, which succeeds,
// and Math (a / 0) -> Debug, which fails and skips its downstream node. Idle
// is never part of a run.
const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Run feedback', description: '', groups: [],
  nodes: [
    { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello bionodulo' } },
    { id: 'up', type: 'string_operations', position: [300, 0], params: { operation: 'upper' }, ui: { promotedInputs: ['string'] } },
    { id: 'dbg', type: 'debug', position: [600, 0], params: {} },
    { id: 'math', type: 'math', position: [0, 440], params: { operation: 'divide', a: 1, b: 0 } },
    { id: 'after', type: 'debug', position: [300, 440], params: {}, ui: { title: 'After math' } },
    { id: 'idle', type: 'string_primitive', position: [600, 440], params: { value: 'never run' } },
  ],
  edges: [
    { id: 'e1', from: { node: 'str', output: 'value' }, to: { node: 'up', input: 'string' } },
    { id: 'e2', from: { node: 'up', output: 'result' }, to: { node: 'dbg', input: 'value' } },
    { id: 'e3', from: { node: 'math', output: 'float_result' }, to: { node: 'after', input: 'value' } },
  ],
};

const templates = {
  templates: [{
    id: 'run_feedback', name: 'Run feedback', filename: 'run_feedback.json', description: 'Two branches',
    category: 'Testing', tags: [], tools: [], node_count: workflow.nodes.length,
  }],
};

const ready = {
  missing_nodes: [], missing_executables: [], missing_packages: [], missing_r_packages: [],
  required_packages: [], env_id: 'env', env_ready: true, execution_ready: true, installable: true,
  errors: [], has_issues: false, summary: 'Ready.',
};

/** The editor's socket, so a test decides when each run event arrives. */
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

/**
 * POST /api/runs answers only when `release` is called, to play events before
 * the response. It remembers the id of the workflow the editor submitted, which
 * the engine's stored run names.
 */
function heldSubmission(runId: string) {
  let release!: () => void;
  let requested!: () => void;
  let workflowId: string | null = null;
  const released = new Promise<void>(resolve => { release = resolve; });
  const seen = new Promise<void>(resolve => { requested = resolve; });
  return {
    reply: async (request: Request) => {
      if (request.method() !== 'POST') return {};
      workflowId = (request.postDataJSON() as { workflow_id?: string | null }).workflow_id ?? null;
      requested();
      await released;
      return { run_id: runId, status: 'queued', name: 'Run feedback', workflow_name: 'Run feedback' };
    },
    seen,
    release: () => release(),
    workflowId: () => workflowId,
  };
}

/** POST /api/runs answers at once, with these run ids in turn. */
function submissionsInTurn(runIds: string[]) {
  const next = [...runIds];
  return (request: Request) => request.method() === 'POST'
    ? { run_id: next.shift(), status: 'queued', name: 'Run feedback', workflow_name: 'Run feedback' }
    : {};
}

// Loading a template gives its nodes fresh ids (`<type>_<time>_<index>`);
// tests name them by their template id and look the real one up.
type NodeKey = 'str' | 'up' | 'dbg' | 'math' | 'after' | 'idle';
type Ids = Record<NodeKey, string>;

const successFrames = (runId: string, ids: Ids) => [
  { type: 'queue_submit', data: { run_id: runId, status: 'pending' } },
  { type: 'queue_start', data: { run_id: runId } },
  { type: 'node_start', data: { run_id: runId, node_id: ids.str, node_type: 'string_primitive', progress: '1/3' } },
  { type: 'node_complete', data: { run_id: runId, node_id: ids.str, outputs: { value: 'hello bionodulo' } } },
  { type: 'node_start', data: { run_id: runId, node_id: ids.up, node_type: 'string_operations', progress: '2/3' } },
  { type: 'node_complete', data: { run_id: runId, node_id: ids.up, outputs: { result: 'HELLO BIONODULO', length: 15, matched: false } } },
  { type: 'node_start', data: { run_id: runId, node_id: ids.dbg, node_type: 'debug', progress: '3/3' } },
  { type: 'node_complete', data: { run_id: runId, node_id: ids.dbg, outputs: { value: 'HELLO BIONODULO' } } },
  { type: 'queue_finish', data: { run_id: runId, status: 'completed' } },
];

const mathError = (ids: Ids) => `Execution failed for ${ids.math}: float division by zero`;

const failureFrames = (runId: string, ids: Ids) => [
  { type: 'queue_submit', data: { run_id: runId, status: 'pending' } },
  { type: 'queue_start', data: { run_id: runId } },
  { type: 'node_start', data: { run_id: runId, node_id: ids.math, node_type: 'math', progress: '1/2' } },
  { type: 'node_error', data: { run_id: runId, node_id: ids.math, error: mathError(ids) } },
  { type: 'node_skip', data: { run_id: runId, node_id: ids.after, reason: 'skipped_cancelled' } },
  { type: 'queue_finish', data: { run_id: runId, status: 'failed' } },
];

const failedRunRecord = (runId: string, ids: Ids, workflowId: string | null = null) => ({
  run_id: runId, workflow_id: workflowId, status: 'failed', workflow_name: 'Run feedback', execution_plan: [ids.math, ids.after],
  started_at: 1_794_400_000, finished_at: 1_794_400_002,
  node_statuses: [
    { node_id: ids.math, status: 'failed', type: 'math', error: mathError(ids) },
    { node_id: ids.after, status: 'skipped_cancelled', type: 'debug' },
  ],
});

const node = (page: Page, id: string) => page.locator(`.react-flow__node[data-id="${id}"]`);
const bioNode = (page: Page, id: string) => node(page, id).locator('.bio-node');

async function openWorkflow(editorHost: EditorHost, page: Page): Promise<Ids> {
  editorHost.api({
    '/object_info': smallCatalog,
    '/workflow_templates': templates,
    '/workflow_templates/run_feedback.json': workflow,
    '/manager/resolve': ready,
  });
  await editorHost.open();
  await page.keyboard.press('Control+3');
  await page.getByRole('dialog', { name: 'Templates' }).locator('.template-card').first().click();
  await expect(page.locator('.react-flow__node')).toHaveCount(workflow.nodes.length);
  const loaded = await page.locator('.react-flow__node[data-id]').evaluateAll(els => els.map(el => el.getAttribute('data-id') ?? ''));
  return Object.fromEntries(workflow.nodes.map((templateNode, index) => [
    templateNode.id, loaded.find(id => id.startsWith(`${templateNode.type}_`) && id.endsWith(`_${index}`)) ?? templateNode.id,
  ])) as Ids;
}

async function run(page: Page) {
  await page.locator('button.run-split-main').click();
}

/**
 * For states that depend on the window size (the camera frames a node for the
 * window it has): resize, redo the gesture, check, and shoot, at each size.
 */
async function lookAtEachSize(page: Page, state: string, gesture: () => Promise<void>, check: () => Promise<void>) {
  const dir = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));
  mkdirSync(dir, { recursive: true });
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await gesture();
    await check();
    await page.screenshot({ path: `${dir}${state}-${size.width}x${size.height}.png` });
  }
}

const drawer = (page: Page) => page.getByRole('complementary', { name: 'Runs' });

/** The one toast surface: what the peek card shows. */
const toastTitle = (page: Page) => page.locator('.island-peek-title');

async function expectNoGreenOutline(target: Locator) {
  const { border, shadow } = await target.evaluate(el => ({
    border: getComputedStyle(el).borderTopColor,
    shadow: getComputedStyle(el).boxShadow,
  }));
  expect(border).not.toBe('rgb(34, 197, 94)');
  expect(shadow).not.toContain('34, 197, 94');
}

test.describe('run feedback on the node', () => {
  test('a finished run shows its results on the nodes and one "Finished in" toast', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    const submission = heldSubmission('r-ok');
    editorHost.api({ '/runs': submission.reply });
    const ids = await openWorkflow(editorHost, page);
    editorHost.api({
      '/runs/r-ok': { run_id: 'r-ok', status: 'completed', execution_plan: [ids.str, ids.up, ids.dbg],
        node_statuses: [ids.str, ids.up, ids.dbg].map(id => ({ node_id: id, status: 'completed' })) },
    });
    await run(page);
    await submission.seen;
    socket.send(successFrames('r-ok', ids));
    submission.release();

    const debugRow = node(page, ids.dbg).locator('.node-run-output');
    await expect(debugRow).toContainText('HELLO BIONODULO');
    await expect(page.getByText('HELLO BIONODULO').first()).toBeVisible();
    await expectInside(debugRow, bioNode(page, ids.dbg));
    for (const id of [ids.str, ids.up, ids.dbg]) {
      await expect(node(page, id).getByRole('img', { name: 'Finished' })).toBeVisible();
      await expectNoGreenOutline(bioNode(page, id));
    }
    // String Operations has three outputs: all three fit, so there is no "+N more".
    await expect(node(page, ids.up).locator('.node-run-output')).toHaveCount(3);
    await expect(node(page, ids.idle).locator('.node-run-badge, .node-run-result')).toHaveCount(0);

    await expect(toastTitle(page)).toContainText(/Finished in (< )?\d/);
    await expect(page.locator('.island-badge')).toHaveText('1 notification');
    await expect(page.getByText('Run queued')).toHaveCount(0);
    await look(page, PKG, 'finished-run');
  });

  test('a failed run shows the reason on the node, skips downstream and keeps one failure toast', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    const submission = heldSubmission('r-fail');
    editorHost.api({ '/runs': submission.reply });
    const ids = await openWorkflow(editorHost, page);
    const stored = () => failedRunRecord('r-fail', ids, submission.workflowId());
    editorHost.api({
      '/runs/r-fail': () => ({ ...stored(), result: { node_results: {
        [ids.math]: { status: 'failed', error: mathError(ids) }, [ids.after]: { status: 'skipped_cancelled' },
      } } }),
    });
    await run(page);
    await submission.seen;
    // The failure reaches the editor before the submit response does. Only
    // that response says the run is this editor's, so the toast follows it.
    socket.send(failureFrames('r-fail', ids));
    const submitted = page.waitForResponse(response => response.url().endsWith('/api/runs') && response.request().method() === 'POST');
    submission.release();
    await submitted;
    await expect(toastTitle(page)).toHaveText(/Math failed: float division by zero/);
    await expect(page.locator('.island > .island-peek .island-peek-line')).toHaveText('Run feedback');

    const math = node(page, ids.math);
    await expect(math.locator('.node-run-error')).toHaveText('float division by zero');
    await expect(math.getByRole('button', { name: 'View log' })).toBeVisible();
    await expect(math.getByRole('button', { name: 'Copy' })).toBeVisible();
    await expectInside(math.locator('.node-run-error'), bioNode(page, ids.math));
    await expect(node(page, ids.after).getByText('skipped', { exact: true })).toHaveAttribute('title', 'Not run because Math failed');
    expect(await bioNode(page, ids.after).evaluate(el => getComputedStyle(el).borderTopStyle)).toBe('dashed');
    await expect(node(page, ids.idle).locator('.node-run-badge')).toHaveCount(0);

    await expect(toastTitle(page)).toHaveText(/Math failed: float division by zero/);
    await expect(page.locator('.island > .island-peek').getByRole('button', { name: 'Show node' })).toBeVisible();
    await expect(page.getByText('Run queued')).toHaveCount(0);
    // A failure stays until dismissed.
    await page.waitForTimeout(6_000);
    await expect(toastTitle(page)).toHaveText(/Math failed/);
    await look(page, PKG, 'failed-branch');

    // "Show node" selects the failed node and frames it clear of the toast,
    // which stays, and of the Runs panel, which no longer opens by itself.
    await page.getByRole('button', { name: /^Runs/ }).click();
    await expect(drawer(page)).toBeVisible();
    await lookAtEachSize(page, 'failed-node-shown', async () => {
      await page.locator('.island > .island-peek').getByRole('button', { name: 'Show node' }).click();
      await page.waitForTimeout(500);
    }, async () => {
      await expect(bioNode(page, ids.math)).toHaveClass(/selected/);
      await expect(toastTitle(page)).toHaveText(/Math failed/);
      await expectNoOverlap(page.locator('.island > .island-peek'), bioNode(page, ids.math));
      await expectNoOverlap(drawer(page), bioNode(page, ids.math));
    });

    // Show log opens the console on this run, with the failed node's lines open,
    // and closes the message, which would lie on the nodes of the shorter canvas.
    await expect(page.locator('.island > .island-peek').getByRole('button', { name: 'Copy error' })).toBeVisible();
    await page.locator('.island > .island-peek').getByRole('button', { name: 'Show log' }).click();
    const failedGroup = page.locator('.bottom-console .console-log-group').first();
    await expect(failedGroup).toBeVisible();
    await expect(failedGroup.locator('.console-log-node-group').filter({ hasText: 'Math' }).locator('.console-log-line.error').first())
      .toContainText('float division by zero');
    await expect(toastTitle(page)).toHaveCount(0);
    await page.locator('.bottom-console').getByRole('button', { name: 'Close console' }).click();

    // After a reload the stored run still names the reason on the node.
    expect(submission.workflowId()).toBeTruthy();
    editorHost.api({
      '/history': { history: [stored()] },
      '/runs/r-fail/logs': { run_id: 'r-fail', logs: [
        { run_id: 'r-fail', node_id: ids.math, level: 'error', message: 'Node failed: float division by zero', timestamp: '2026-11-12T09:00:02.000Z' },
      ] },
    });
    await page.reload();
    await expect(node(page, ids.math).locator('.node-run-error')).toHaveText('float division by zero');
    await expect(node(page, ids.after).getByText('skipped', { exact: true })).toBeVisible();
  });

  for (const palette of ['light', 'dark'] as const) {
    test(`the log popover opens beside the failed node and reads well (${palette})`, async ({ editorHost, page }) => {
      editorHost.beforeLoad(p => p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette));
      const socket = socketControl(editorHost);
      const submission = heldSubmission('r-log');
      editorHost.api({ '/runs': submission.reply });
      const ids = await openWorkflow(editorHost, page);
      editorHost.api({ '/runs/r-log': failedRunRecord('r-log', ids) });
      await run(page);
      await submission.seen;
      submission.release();
      const frames = failureFrames('r-log', ids);
      socket.send([
        ...frames.slice(0, 3),
        { type: 'log', data: { run_id: 'r-log', node_id: ids.math, level: 'info', message: 'dividing 1 by 0' } },
        ...frames.slice(3),
      ]);

      const popover = page.getByRole('dialog', { name: 'Node logs' });
      // The log must also clear the Runs panel when that is open.
      await page.getByRole('button', { name: /^Runs/ }).click();
      await expect(drawer(page)).toBeVisible();
      // From the failure toast to the node, then to its log.
      await lookAtEachSize(page, `log-popover-${palette}`, async () => {
        await page.keyboard.press('Escape');
        await page.locator('.island > .island-peek').getByRole('button', { name: 'Show node' }).click();
        await page.waitForTimeout(500);
        await node(page, ids.math).getByRole('button', { name: 'View log' }).click();
      }, async () => {
        await expect(popover).toBeVisible();
        await expect(popover.locator('.node-logs-popover-title')).toHaveText('Math');
        await expect(popover.locator('.node-logs-popover-count')).toHaveText(/^\d+ lines?$/);
        await expectNoOverlap(popover, bioNode(page, ids.math));
        await expectNoOverlap(popover, drawer(page));
        await expectContrast(popover.locator('.node-logs-popover-title'), 4.5);
        await expectContrast(popover.locator('.node-logs-popover-time').first(), 4.5);
        for (const message of await popover.locator('.node-logs-popover-message').all()) await expectContrast(message, 4.5);
        // Local clock, not the UTC slice of the ISO time.
        await expect(popover.locator('.node-logs-popover-time').first()).toHaveText(/^\d{1,2}:\d{2}:\d{2}( [AP]M)?$/);
      });
    });
  }

  for (const palette of ['light', 'dark'] as const) {
    test(`node error text and output names read well (${palette})`, async ({ editorHost, page }) => {
      editorHost.beforeLoad(p => p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette));
      const socket = socketControl(editorHost);
      const submission = heldSubmission('r-both');
      editorHost.api({ '/runs': submission.reply });
      const ids = await openWorkflow(editorHost, page);
      editorHost.api({ '/runs/r-both': { run_id: 'r-both', status: 'failed', node_statuses: [], execution_plan: [] } });
      await run(page);
      await submission.seen;
      submission.release();
      // One run: the String branch finishes, Math fails.
      const succeeded = successFrames('r-both', ids);
      socket.send([...succeeded.slice(0, -1), ...failureFrames('r-both', ids).slice(2)]);

      const error = node(page, ids.math).locator('.node-run-error');
      await expect(error).toHaveText('float division by zero');
      const name = node(page, ids.up).locator('.node-run-output-name').first();
      // Named as the node names its output port.
      await expect(name).toHaveText('Result');
      await expectContrast(error, 4.5);
      for (const outputName of await page.locator('.node-run-output-name').all()) await expectContrast(outputName, 4.5);
      await expectInside(error, bioNode(page, ids.math));
      await look(page, PKG, `node-results-${palette}`);
    });
  }

  test('a failed run is shown and announced in the island while another run waits behind it', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    editorHost.api({ '/runs': submissionsInTurn(['r-first', 'r-second']) });
    const ids = await openWorkflow(editorHost, page);
    editorHost.api({ '/runs/r-first': failedRunRecord('r-first', ids) });
    const submitted = () => page.waitForResponse(response => response.url().endsWith('/api/runs') && response.request().method() === 'POST');

    let response = submitted();
    await run(page);
    await response;
    const failing = failureFrames('r-first', ids);
    socket.send(failing.slice(0, 3));
    await expect(toastTitle(page)).toHaveText(/Running Run feedback · 1 of 2 · Math/);

    // While the first run goes the Run button is Stop; the Run key queues another.
    response = submitted();
    await page.evaluate(() => (document.activeElement as HTMLElement | null)?.blur());
    await page.keyboard.press('Control+Enter');
    await response;
    socket.send([{ type: 'queue_submit', data: { run_id: 'r-second', status: 'pending' } }]);
    await expect(toastTitle(page)).toHaveText(/Queued \(1 ahead\)/);

    socket.send(failing.slice(3));
    const live = page.locator('.island[role="status"][aria-live="polite"]');
    await expect(live.locator('.island-peek-title')).toHaveText(/Math failed: float division by zero/);
    await expect(live.getByRole('button', { name: 'Show node' })).toBeVisible();
    // Still one message per run.
    await expect(page.locator('.island-badge')).toHaveText('2 notifications');
    await look(page, PKG, 'failure-behind-queued-run');
  });

  test('a running node shows a spinner and elapsed time, and a long run gets a progress toast', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    const submission = heldSubmission('r-long');
    editorHost.api({ '/runs': submission.reply });
    const ids = await openWorkflow(editorHost, page);
    await run(page);
    await submission.seen;
    submission.release();
    socket.send(successFrames('r-long', ids).slice(0, 5));
    const badge = node(page, ids.up).locator('.node-run-badge.is-running');
    await expect(badge).toBeVisible();
    await expect(badge.locator('.node-run-badge-time')).toHaveText(/^0:0[1-9]$/, { timeout: 4_000 });
    await expect(toastTitle(page)).toHaveText(/Running Run feedback · 2 of 3 · String Operations/);
    await expectNoOverlap(badge, node(page, ids.up).locator('.bio-node-title'));
    await expectInside(badge, node(page, ids.up).locator('.bio-node-header'));
    await look(page, PKG, 'running-node');
  });
});
