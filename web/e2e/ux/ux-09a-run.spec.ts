import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Locator, Page, Request, WebSocketRoute } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, expectTextNotClipped, resizeTo, VIEWPORTS } from './look';

const PKG = 'UX-09a';

const smallCatalog = Object.fromEntries(
  ['string_primitive', 'string_operations', 'debug'].map(id => [id, catalog[id]]),
);

// String -> String Operations (upper) -> Debug: three steps, run in that order.
const workflow = {
  version: '2.0', app: 'bionodulo', name: 'Run controls', description: '', groups: [],
  nodes: [
    { id: 'str', type: 'string_primitive', position: [0, 0], params: { value: 'hello bionodulo' } },
    { id: 'up', type: 'string_operations', position: [320, 0], params: { operation: 'upper' }, ui: { promotedInputs: ['string'] } },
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

type Ids = Record<'str' | 'up' | 'dbg', string>;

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

/** POST /api/runs answers with these run ids in turn and remembers what was submitted. */
function submissions(runIds: string[]) {
  const next = [...runIds];
  const bodies: Array<Record<string, unknown>> = [];
  return {
    bodies,
    reply: (request: Request) => {
      if (request.method() !== 'POST') return {};
      bodies.push(request.postDataJSON() as Record<string, unknown>);
      return { run_id: next.shift(), status: 'queued', name: 'Run controls', workflow_name: 'Run controls' };
    },
  };
}

/** Cancel requests the editor sends to the local queue. */
function cancellations(editorHost: EditorHost, runId: string) {
  const seen: string[] = [];
  editorHost.api({ [`/queue/${runId}/cancel`]: (request: Request) => { seen.push(request.method()); return { status: 'cancelled' }; } });
  return seen;
}

async function openWorkflow(editorHost: EditorHost, page: Page): Promise<Ids> {
  editorHost.api({
    '/object_info': smallCatalog,
    '/workflow_templates': templates,
    '/workflow_templates/run_controls.json': workflow,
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

const frames = {
  start: (runId: string, ids: Ids) => [
    { type: 'queue_submit', data: { run_id: runId, status: 'pending' } },
    { type: 'queue_start', data: { run_id: runId } },
    { type: 'node_start', data: { run_id: runId, node_id: ids.str, node_type: 'string_primitive', progress: '1/3' } },
    { type: 'node_complete', data: { run_id: runId, node_id: ids.str, outputs: { value: 'hello bionodulo' } } },
    { type: 'node_start', data: { run_id: runId, node_id: ids.up, node_type: 'string_operations', progress: '2/3' } },
  ],
  finish: (runId: string, ids: Ids) => [
    { type: 'node_complete', data: { run_id: runId, node_id: ids.up, outputs: { result: 'HELLO BIONODULO' } } },
    { type: 'node_start', data: { run_id: runId, node_id: ids.dbg, node_type: 'debug', progress: '3/3' } },
    { type: 'node_complete', data: { run_id: runId, node_id: ids.dbg, outputs: { value: 'HELLO BIONODULO' } } },
    { type: 'queue_finish', data: { run_id: runId, status: 'completed' } },
  ],
  fail: (runId: string, ids: Ids) => [
    { type: 'node_error', data: { run_id: runId, node_id: ids.up, error: `Execution failed for ${ids.up}: unknown operation` } },
    { type: 'node_skip', data: { run_id: runId, node_id: ids.dbg, reason: 'skipped_cancelled' } },
    { type: 'queue_finish', data: { run_id: runId, status: 'failed' } },
  ],
};

const runButton = (page: Page) => page.locator('button.run-split-main');
const runsPanel = (page: Page) => page.getByRole('complementary', { name: 'Runs' });
const consolePanel = (page: Page) => page.locator('.bottom-console');

async function run(page: Page) {
  const posted = page.waitForResponse(response => response.url().endsWith('/api/runs') && response.request().method() === 'POST');
  await runButton(page).click();
  await posted;
}

/** Shoots `state` at both window sizes after checking it at each. */
async function atEachSize(page: Page, state: string, check: () => Promise<void>) {
  const dir = fileURLToPath(new URL(`../../test-results/ux/${PKG}/`, import.meta.url));
  mkdirSync(dir, { recursive: true });
  for (const size of VIEWPORTS) {
    await resizeTo(page, size);
    await check();
    await page.screenshot({ path: `${dir}${state}-${size.width}x${size.height}.png` });
  }
}

/** The top bar is one row: nothing wrapped, Runs, Run and AI side by side and on screen. */
async function expectTopBarInOneRow(page: Page) {
  const bar = await page.locator('.topbar').boundingBox();
  expect(bar?.height, 'the top bar wrapped').toBeLessThanOrEqual(45);
  const parts: Locator[] = [
    page.getByRole('button', { name: /^Runs/ }),
    page.locator('.run-split-button'),
    page.getByRole('button', { name: /^AI Assistant/ }),
  ];
  const boxes = await Promise.all(parts.map(async part => (await part.boundingBox())!));
  const middle = boxes[0].y + boxes[0].height / 2;
  for (const box of boxes) {
    expect(Math.abs(box.y + box.height / 2 - middle)).toBeLessThanOrEqual(1);
    expect(box.x + box.width).toBeLessThanOrEqual(page.viewportSize()!.width);
  }
  for (let i = 1; i < parts.length; i += 1) await expectNoOverlap(parts[i - 1], parts[i]);
  await expect(page.locator('.workflow-tabs .wf-tab.active')).toBeVisible();
}

test.describe('Run and Stop', () => {
  test('idle: one top bar row with Runs, Run and the AI button; no "Queue" and no "Local"', async ({ editorHost, page }) => {
    await openWorkflow(editorHost, page);
    await atEachSize(page, 'idle', async () => {
      await expectTopBarInOneRow(page);
      await expect(runButton(page)).toHaveText('Run');
      await expect(runButton(page)).toHaveAccessibleName('Run workflow (Ctrl+Enter)');
    });
    await expect(page.locator('.topbar')).not.toContainText('Queue');
    await expect(page.locator('.topbar')).not.toContainText(/\bLocal\b/);
    await expect(page.locator('.collab-badge')).toContainText('Offline');
    expect(await page.title()).toMatch(/^(• )?Run controls — BioNodulo$/);
  });

  test('running: Stop with the progress inside it, the window title counts, nothing opens by itself; Stop cancels', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    const submitted = submissions(['r-run']);
    editorHost.api({ '/runs': submitted.reply });
    const cancelled = cancellations(editorHost, 'r-run');
    const ids = await openWorkflow(editorHost, page);

    await run(page);
    socket.send(frames.start('r-run', ids));

    await expect(runButton(page)).toHaveText('Stop');
    await expect(runButton(page)).toBeEnabled();
    await expect(runButton(page)).toHaveAccessibleName('Running 2 of 3 · String Operations. Click to stop. (Ctrl+Alt+Enter)');
    await expect(page.getByRole('button', { name: 'Runs, 1 active' })).toBeVisible();
    await expect.poll(() => page.title()).toMatch(/^\[33%\] (• )?Run controls — BioNodulo$/);
    await expect(runsPanel(page)).toHaveCount(0);
    await expect(consolePanel(page)).toHaveCount(0);

    await atEachSize(page, 'running', async () => {
      await expectTopBarInOneRow(page);
      await expectInside(page.locator('.run-progress'), runButton(page));
      expect((await page.locator('.run-progress').boundingBox())!.height).toBeCloseTo(3, 0);
      // The fill eases to its width.
      await expect.poll(async () => {
        const [bar, fill] = await Promise.all([
          page.locator('.run-progress').boundingBox(), page.locator('.run-progress > span').boundingBox(),
        ]);
        return fill!.width / bar!.width;
      }).toBeCloseTo(1 / 3, 1);
      await expectTextNotClipped(runButton(page).locator('.run-split-label'));
    });

    await runButton(page).click();
    await expect.poll(() => cancelled).toEqual(['POST']);
    await expect(runButton(page)).toHaveText('Run');
    await expect.poll(() => page.title()).toMatch(/^(• )?Run controls — BioNodulo$/);
  });

  test('starting a run moves nothing in the top bar, and neither does Run becoming Stop', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    editorHost.api({ '/runs': submissions(['r-still']).reply });
    const ids = await openWorkflow(editorHost, page);
    const parts: Array<[string, Locator]> = [
      ['connection badge', page.locator('.collab-badge')],
      ['Runs', page.locator('.topbar .runs-button')],
      ['Run or Stop', runButton(page)],
      ['run options', page.locator('.run-split-toggle')],
      ['export', page.getByRole('button', { name: /^Export workflow/ })],
      ['AI assistant', page.getByRole('button', { name: /^AI Assistant/ })],
    ];
    const measure = async () => Object.fromEntries(await Promise.all(parts.map(async ([name, part]) => {
      const box = (await part.boundingBox())!;
      return [name, { left: Math.round(box.x * 2) / 2, width: Math.round(box.width * 2) / 2 }];
    })));

    const idle: Record<string, Awaited<ReturnType<typeof measure>>> = {};
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      idle[size.width] = await measure();
    }
    await run(page);
    socket.send(frames.start('r-still', ids));
    await expect(runButton(page)).toHaveText('Stop');
    await expect(page.getByRole('button', { name: 'Runs, 1 active' })).toBeVisible();
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      expect(await measure(), `the top bar moved when the run started at ${size.width}`).toEqual(idle[size.width]);
    }
    socket.send(frames.finish('r-still', ids));
    await expect(runButton(page)).toHaveText('Run');
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      expect(await measure(), `the top bar moved when the run ended at ${size.width}`).toEqual(idle[size.width]);
    }
  });

  test('finished: back to Run, and the title loses the progress', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    editorHost.api({ '/runs': submissions(['r-ok']).reply });
    const ids = await openWorkflow(editorHost, page);
    await run(page);
    socket.send(frames.start('r-ok', ids));
    await expect(runButton(page)).toHaveText('Stop');
    socket.send(frames.finish('r-ok', ids));

    await expect(runButton(page)).toHaveText('Run');
    await expect.poll(() => page.title()).toMatch(/^(• )?Run controls — BioNodulo$/);
    await expect(page.getByRole('button', { name: 'Runs', exact: true })).toBeVisible();
    await expect(runsPanel(page)).toHaveCount(0);
    await atEachSize(page, 'finished', async () => {
      await expectTopBarInOneRow(page);
    });
  });

  test('failed: back to Run with the failure on the node, and no panel opened', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    editorHost.api({ '/runs': submissions(['r-fail']).reply, '/runs/r-fail': { run_id: 'r-fail', status: 'failed', node_statuses: [], execution_plan: [] } });
    const ids = await openWorkflow(editorHost, page);
    await run(page);
    socket.send([...frames.start('r-fail', ids), ...frames.fail('r-fail', ids)]);

    await expect(runButton(page)).toHaveText('Run');
    await expect(page.locator('.island-peek-title')).toContainText('String Operations failed');
    await expect(runsPanel(page)).toHaveCount(0);
    await expect(consolePanel(page)).toHaveCount(0);
    await atEachSize(page, 'failed', async () => {
      await expectTopBarInOneRow(page);
    });
  });

  test('Ctrl+Enter runs from inside a node field with the value just typed, and Ctrl+Alt+Enter stops', async ({ editorHost, page }) => {
    const socket = socketControl(editorHost);
    const submitted = submissions(['r-key']);
    editorHost.api({ '/runs': submitted.reply });
    const cancelled = cancellations(editorHost, 'r-key');
    const ids = await openWorkflow(editorHost, page);

    const field = page.locator(`.react-flow__node[data-id="${ids.str}"]`).getByRole('textbox', { name: 'value' });
    await field.click();
    await field.fill('typed just now');
    await page.keyboard.press('Control+Enter');
    await expect.poll(() => submitted.bodies.length).toBe(1);
    const sent = submitted.bodies[0].workflow as { nodes: Array<{ id: string; params: Record<string, unknown> }> };
    expect(sent.nodes.find(node => node.id === ids.str)?.params.value).toBe('typed just now');

    socket.send(frames.start('r-key', ids));
    await expect(runButton(page)).toHaveText('Stop');
    await field.click();
    await page.keyboard.press('Control+Alt+Enter');
    await expect.poll(() => cancelled).toEqual(['POST']);
    await expect(runButton(page)).toHaveText('Run');
  });

  test('a mode that changes Run shows as a chip that does not clip the label, also during a run', async ({ editorHost, page }) => {
    editorHost.beforeLoad(p => p.addInitScript(() => localStorage.setItem('bionodulo.queueMode', 'instant')));
    const socket = socketControl(editorHost);
    editorHost.api({ '/runs': submissions(['r-instant']).reply });
    const ids = await openWorkflow(editorHost, page);

    const chip = page.locator('.run-mode-chip');
    await expect(chip).toHaveText('Instant');
    await run(page);
    socket.send(frames.start('r-instant', ids));
    await expect(runButton(page)).toHaveText('Stop');

    await atEachSize(page, 'running-with-mode-chip', async () => {
      await expectTopBarInOneRow(page);
      await expectInside(page.locator('.run-progress'), runButton(page));
      await expectNoOverlap(runButton(page).locator('.run-split-label'), chip);
      await expectTextNotClipped(chip.locator('.run-mode-chip-label'));
      await expectTextNotClipped(runButton(page).locator('.run-split-label'));
      await expectContrast(chip.locator('.run-mode-chip-label'), 4.5);
    });

    // The chip opens the run menu, where the mode is chosen.
    await chip.click();
    await expect(page.getByRole('menu', { name: 'Run options' })).toBeVisible();
  });

  test('a dry run is a chip, one toast with the counts, and the plan one click away in the console', async ({ editorHost, page }) => {
    const plans: unknown[] = [];
    editorHost.api({
      '/runs': (request: Request) => {
        if (request.method() !== 'POST') return {};
        const body = request.postDataJSON() as { workflow: { nodes: Array<{ id: string }> } };
        plans.push(body);
        const [first, second, third] = body.workflow.nodes.map(node => node.id);
        return {
          status: 'dry_run', run_id: 'dry', workflow_name: 'Run controls', execution_order: [first, second, third],
          nodes: [
            { node_id: first, cache: { hit: true } },
            { node_id: second, cache: { hit: false } },
            { node_id: third, status: 'muted', cache: { hit: false } },
          ],
        };
      },
    });
    await openWorkflow(editorHost, page);

    await page.getByRole('button', { name: 'Run options' }).click();
    await page.getByRole('menuitem', { name: /More/ }).click();
    await page.getByRole('menuitemcheckbox', { name: /Dry run preview/ }).click();
    await page.keyboard.press('Escape');
    const chip = page.locator('.run-mode-chip');
    await expect(chip).toHaveText('Dry run');
    await atEachSize(page, 'dry-run-chip', async () => {
      await expectTopBarInOneRow(page);
      await expectNoOverlap(runButton(page).locator('.run-split-label'), chip);
      await expectTextNotClipped(chip.locator('.run-mode-chip-label'));
    });

    await runButton(page).click();
    await expect.poll(() => plans.length).toBe(1);
    const toast = page.locator('.island > .island-peek');
    await expect(toast.locator('.island-peek-title')).toContainText('Dry run: 1 node would run, 1 from cache');
    await expect(runButton(page)).toHaveText('Run');
    await expect(runsPanel(page)).toHaveCount(0);
    await expect(consolePanel(page)).toHaveCount(0);
    await atEachSize(page, 'dry-run-toast', async () => {
      await expect(toast.getByRole('button', { name: 'Show plan' })).toBeVisible();
    });
    await toast.getByRole('button', { name: 'Show plan' }).click();
    await expect(consolePanel(page)).toBeVisible();
    await consolePanel(page).getByRole('button', { name: 'Expand All', exact: true }).click();
    await expect(consolePanel(page)).toContainText('Dry run preview');
  });

  test('the canvas Run selected button waits, like Run, while a run is being sent', async ({ editorHost, page }) => {
    let release!: () => void;
    const released = new Promise<void>(resolve => { release = resolve; });
    editorHost.api({
      '/runs': async (request: Request) => {
        if (request.method() !== 'POST') return {};
        await released;
        return { run_id: 'r-held', status: 'queued', name: 'Run controls', workflow_name: 'Run controls' };
      },
    });
    const ids = await openWorkflow(editorHost, page);
    await page.locator(`.react-flow__node[data-id="${ids.str}"] .bio-node-header`).click();
    await page.locator(`.react-flow__node[data-id="${ids.up}"] .bio-node-header`).click({ modifiers: ['Shift'] });
    const runSelected = page.locator('.bio-node-toolbar').getByRole('button', { name: 'Run selected nodes', exact: true });
    await expect(runSelected).toBeEnabled();

    const posted = page.waitForRequest(request => request.url().endsWith('/api/runs') && request.method() === 'POST');
    await runButton(page).click();
    await posted;
    await expect(runButton(page)).toBeDisabled();
    await expect(runSelected).toBeDisabled();

    release();
    await expect(runButton(page)).toHaveText('Stop');
    await expect(runSelected).toBeEnabled();
  });

  test('the Runs panel opens at run start only with its setting on', async ({ editorHost, page }) => {
    editorHost.beforeLoad(p => p.addInitScript(() => {
      const settings = JSON.parse(localStorage.getItem('bionodulo.settings') || '{}');
      localStorage.setItem('bionodulo.settings', JSON.stringify({ ...settings, 'bionodulo.runs.openOnRun': true }));
    }));
    editorHost.api({ '/runs': submissions(['r-open']).reply });
    await openWorkflow(editorHost, page);
    await run(page);
    await expect(runsPanel(page)).toBeVisible();
  });
});

test.describe('status area', () => {
  test('the pill counts nodes in words and asks the host for no load while the setting is off', async ({ editorHost, page }) => {
    const statsCalls: string[] = [];
    page.on('request', request => {
      if (new URL(request.url()).pathname.endsWith('/system_stats')) statsCalls.push(request.url());
    });
    await openWorkflow(editorHost, page);
    await expect(page.locator('.island-pill')).toHaveText('3 nodes');
    await page.waitForTimeout(3_000);
    expect(statsCalls).toEqual([]);
  });

  test('with the setting on, the pill shows CPU and memory', async ({ editorHost, page }) => {
    editorHost.beforeLoad(p => p.addInitScript(() => {
      const settings = JSON.parse(localStorage.getItem('bionodulo.settings') || '{}');
      localStorage.setItem('bionodulo.settings', JSON.stringify({ ...settings, 'bionodulo.ui.showSystemStats': true }));
    }));
    editorHost.api({
      '/system_stats': {
        system: { os: 'linux', cpu_count: 8, cpu_percent: 12, cpu_temp_c: null, ram_total: 16e9, ram_used: 8e9, ram_free: 8e9, ram_percent: 50 },
        devices: [],
      },
    });
    await openWorkflow(editorHost, page);
    await expect(page.locator('.island-pill')).toHaveText('3 nodes · 12% CPU · 50% RAM');
  });
});

test.describe('collaboration label', () => {
  for (const palette of ['light', 'dark', 'bionodulo', 'clinical', 'field', 'contrast'] as const) {
    test(`reads Offline with enough contrast in the ${palette} palette`, async ({ editorHost, page }) => {
      editorHost.beforeLoad(p => p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette));
      await editorHost.open();
      const label = page.locator('.collab-badge .collab-badge-label');
      await expect(label).toHaveText('Offline');
      await expectContrast(label, 4.5);
      await expectContrast(page.locator('.runs-button'), 4.5);
      if (palette === 'dark') {
        await atEachSize(page, 'collab-label-dark', async () => {
          await expectTextNotClipped(label);
        });
      }
    });
  }
});
