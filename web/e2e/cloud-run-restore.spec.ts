import type { Page, Request } from '@playwright/test';
import { expect, test } from './fixtures';
import { expectHistoryLine, toggleHistory } from './history';

async function waitForEditor(page: Page) {
  // Cold Vite imports can outlast a business assertion's normal five seconds.
  await expect(page.getByRole('button', { name: /^Run workflow/ })).toBeVisible({ timeout: 20_000 });
}

// UI/API contracts only: every request is intercepted, so no compute is started.
const config = {
  editorMode: true,
  user: { id: 'u-audit', name: 'Audit', email: 'audit@example.test' },
  team: { id: 'team-audit', name: 'Audit team' },
  accountUrl: null, clerkPublishableKey: null,
};
const workflow = (id: string, name: string, nodeIds: string[]) => ({
  id, name, description: '', updatedAt: '2026-10-14T00:00:00Z',
  definition: { version: '2.0', app: 'bionodulo', nodes: nodeIds.map((nodeId, index) => ({
    id: nodeId, type: 'input_file', position: [index * 280, 0],
    params: { file: 'https://example.test/data.tsv' },
  })), edges: [], groups: [], outputs: {}, parameters: [] },
});
// Reused node IDs are common across templates; identity cannot be inferred from them.
const focused = workflow('wf-focused', 'Focused workflow', ['run-second']);
// The saved graph was edited after submission. It cannot describe the old run.
const running = workflow('wf-running', 'Current saved graph', ['run-second']);
running.definition.nodes[0].params.file = 'https://example.test/edited-data.tsv';

const objectInfo = {
  input_file: { id: 'input_file', display_name: 'Input File', category: 'Input', input_types: { required: { file: { type: 'STRING' } } }, return_types: ['FILE'], return_names: ['file'] },
};

/** The signed-in cloud editor, with the focused workflow saved for the team. */
const signedIn = {
  '/config': config,
  '/me': { success: true, data: { ...config.user, team: config.team } },
  '/workflows': { success: true, data: [focused] },
  '/workflows/wf-focused': { success: true, data: focused },
  '/object_info': objectInfo,
};

test('reload restores an active cloud run without resubmitting or borrowing the focused graph', async ({ editorHost, page }) => {
  test.setTimeout(60_000); // Three full editor reloads, including cold Vite imports.
  let submissions = 0;
  let snapshotRequests = 0;
  let savedGraphFetches = 0;
  let runStatus: 'running' | 'failed' = 'running';
  editorHost.api({
    ...signedIn,
    '/workflows/wf-running': () => { savedGraphFetches += 1; return { success: true, data: running }; },
    '/runs': (request: Request) => {
      if (request.method() === 'POST') { submissions += 1; return { success: false, error: 'Unexpected submission' }; }
      if (new URL(request.url()).searchParams.get('view') !== 'summary') return {};
      return { success: true, data: [{
        id: 'restored-run', workflowId: running.id, workflowName: 'Submitted workflow', status: runStatus,
        createdAt: '2026-10-14T00:00:00Z', startedAt: '2026-10-14T00:00:01Z',
        completedAt: runStatus === 'failed' ? '2026-10-14T00:00:05Z' : null, durationMs: null, creditsUsed: null,
      }, {
        id: 'older-run', workflowId: focused.id, workflowName: 'Older completed workflow', status: 'completed',
        createdAt: '2026-07-30T00:00:00Z', startedAt: '2026-07-30T00:00:01Z',
        completedAt: '2026-07-30T00:00:05Z', durationMs: 4000, creditsUsed: 1,
      }] };
    },
    '/runs/restored-run': () => {
      snapshotRequests += 1;
      return { id: 'restored-run', workflowId: running.id, status: runStatus,
        workflowContext: { schemaVersion: 1, workflowName: 'Submitted workflow', executionNodeIds: ['run-first', 'run-second'] },
        logs: '[2026-10-14T00:00:02Z] INFO: node input_file completed [node:run-first]\n[2026-10-14T00:00:03Z] INFO: node input_file started [node:run-second]'
          + (runStatus === 'failed' ? '\n[2026-10-14T00:00:04Z] ERROR: Prior input failed [node:run-second]' : ''),
        errorMessage: runStatus === 'failed' ? 'Prior input failed' : null,
        creditsUsed: null, durationMs: null, completedAt: null };
    },
  });

  await editorHost.open();
  await waitForEditor(page);
  // The restored run belongs to another workflow: it is counted on the Runs
  // button, and the open tab's Run button stays Run.
  await expectHistoryLine(page, 'History (1 active)');
  await toggleHistory(page);
  await expect(page.locator('.runs-drawer .queue-run-name').first()).toHaveText('Submitted workflow');
  await expect(page.locator('.runs-drawer .queue-run-meta').first()).toContainText(/1\s*\/\s*2/);
  await expect(page.locator('.bio-node[data-node-id="run-second"]')).toBeVisible();
  await expect(page.locator('.bio-node[data-node-id="run-second"]')).not.toHaveAttribute('data-status', 'running');
  await page.reload();
  await waitForEditor(page);
  await expectHistoryLine(page, 'History (1 active)');
  await toggleHistory(page);
  await expect(page.locator('.runs-drawer .queue-run-card')).toHaveCount(2);
  await expect(page.locator('.runs-drawer .queue-run-meta').first()).toContainText(/1\s*\/\s*2/);
  expect(snapshotRequests).toBeGreaterThanOrEqual(2);
  expect(submissions).toBe(0);
  expect(savedGraphFetches).toBe(0);
  await expect(page.getByRole('button', { name: 'Compare runs', exact: true })).toHaveCount(0);

  runStatus = 'failed';
  await page.reload();
  await waitForEditor(page);
  await expectHistoryLine(page, 'History');
  await toggleHistory(page);
  await expect(page.locator('.runs-drawer .history-run-card .queue-run-name')).toHaveText([
    'Submitted workflow', 'Older completed workflow',
  ]);
  await page.locator('.history-run-card').filter({ hasText: 'Submitted workflow' })
    .getByRole('button', { name: 'Open workflow', exact: true }).click();
  await expect(page.locator('.workflow-tabs').getByRole('tab', { name: 'Current saved graph', exact: true })).toBeVisible();
  await expect(page.locator('.bio-node[data-node-id="run-second"]')).toBeVisible();
  await expect(page.locator('.bio-node[data-node-id="run-second"]')).not.toHaveAttribute('data-status', 'error');
  await expect(page.locator('.bio-node[data-node-id="run-second"]')).not.toContainText('Prior input failed');
  await expect(page.locator('.island-peek-title')).toContainText('Current saved workflow opened');
  await expect(page.locator('.island-peek-line')).toContainText('The graph may have changed since this run.');
  await expect(page.locator('.history-run-card .queue-run-name').first()).toHaveText('Submitted workflow');
  expect(savedGraphFetches).toBe(1); // Only the explicit Open action fetches it.
  expect(submissions).toBe(0);
  await expect(page.getByRole('button', { name: 'Delete run from history', exact: true })).toHaveCount(0);
});

test('the assistant says that ChatGPT worked on the workflow, and shows what it did', async ({ editorHost, page }, testInfo) => {
  const done = { id: 'a1', at: '2026-10-14T09:20:00Z', action: 'update', person: 'Audit', mine: true, app: 'ChatGPT', assistant: true, notes: [], runId: null,
    changes: { added: [{ id: 'run-second', type: 'input_file' }], removed: [], changed: [], linksAdded: 0, linksRemoved: 0, moved: 0 } };
  editorHost.api({ ...signedIn, '/runs': { success: true, data: [] }, '/workflows/wf-focused/audit': { success: true, data: { entries: [done], next: null } } });
  await editorHost.open();
  await waitForEditor(page);
  await page.getByRole('button', { name: /^AI Assistant/ }).click();
  await expect(page.locator('.ai-chat-work')).toContainText('ChatGPT worked on this workflow');
  await page.screenshot({ path: testInfo.outputPath('assistant-note.png') });
  await page.getByRole('button', { name: 'See what it did' }).click();
  await expect(page.getByRole('dialog', { name: 'Audit log' }).getByRole('button', { name: 'AI only' })).toHaveAttribute('aria-pressed', 'true');
});

test('legacy cloud progress uses observed IDs without loading the current saved graph', async ({ editorHost, page }) => {
  let savedGraphFetches = 0;
  editorHost.api({
    ...signedIn,
    '/workflows/wf-running': () => { savedGraphFetches += 1; return { success: true, data: running }; },
    '/runs': { success: true, data: [{
      id: 'legacy-run', workflowId: running.id, workflowName: null, status: 'running',
      createdAt: '2026-10-14T00:00:00Z', startedAt: null, completedAt: null, durationMs: null, creditsUsed: null,
    }] },
    '/runs/legacy-run': {
      id: 'legacy-run', workflowId: running.id, status: 'running', workflowContext: null,
      logs: '[2026-10-14T00:00:02Z] INFO: node input_file started [node:observed-only]',
      errorMessage: null, creditsUsed: null, durationMs: null, completedAt: null,
    },
  });
  await editorHost.open();
  await waitForEditor(page);
  await expectHistoryLine(page, 'History (1 active)');
  await toggleHistory(page);
  await expect(page.locator('.runs-drawer .queue-run-meta')).toContainText('0/1 observed nodes');
  await expect(page.locator('.runs-drawer .queue-run-name')).toHaveText('Cloud run legacy-run');
  expect(savedGraphFetches).toBe(0);
});

test('a run whose worker reports its steps is followed by its event log, never by its log text', async ({ editorHost, page }) => {
  editorHost.beforeLoad(target => target.clock.install());
  const asked: string[] = [];
  const events: Array<{ seq: number; type: string; payload: unknown; createdAt: string }> = [];
  const post = (type: string, payload: unknown) => events.push({ seq: events.length + 1, type, payload, createdAt: new Date().toISOString() });
  let ended = false;
  post('node_start', { node_id: 'run-second', node_type: 'input_file', progress: '1/1', scope: 'outer' });
  editorHost.api({
    ...signedIn,
    '/runs': { success: true, data: [{
      id: 'step-run', workflowId: focused.id, workflowName: 'Focused workflow', status: 'running', mine: true,
      createdAt: '2026-10-14T00:00:00Z', startedAt: null, completedAt: null, durationMs: null, creditsUsed: null,
    }] },
    '/runs/step-run/events': (request: Request) => {
      const { search, searchParams } = new URL(request.url());
      asked.push(search);
      const following = events.filter(event => event.seq > Number(searchParams.get('after_seq')));
      return { success: true, data: { events: following, nextAfterSeq: events.length, truncated: false } };
    },
    '/runs/step-run': (request: Request) => {
      asked.push(new URL(request.url()).search);
      return { id: 'step-run', workflowId: focused.id, status: ended ? 'failed' : 'running', logsLength: 5_000_000,
        workflowContext: { schemaVersion: 1, workflowName: 'Focused workflow', executionNodeIds: ['run-second'] },
        errorMessage: ended ? 'no such file' : null, creditsUsed: null, durationMs: null, completedAt: null };
    },
  });
  await editorHost.open();
  // The open tab's run is this person's, so its Run button starts as Stop.
  await expect(page.locator('button.run-split-main')).toHaveText('Stop', { timeout: 20_000 });
  await expect.poll(() => asked).toEqual(['?after_seq=0&limit=500', '?logs=none', '?after_seq=1&limit=500']);

  post('node_error', { node_id: 'run-second', error: 'no such file', scope: 'outer' });
  ended = true;
  asked.length = 0;
  await page.clock.fastForward(10_001);
  await expect(page.locator('.island-peek-title')).toContainText('failed: no such file');
  await expect(page.locator('button.run-split-main')).toHaveText('Run');
  expect(asked).toEqual(['?logs=none', '?after_seq=1&limit=500']);
});

test('the start of a run is told step by step, also after a reload, in Spanish and in a narrow window', async ({ editorHost, page }, testInfo) => {
  test.setTimeout(120_000); // Two full loads and five pictures.
  editorHost.beforeLoad(target => target.clock.install());
  const began = Date.now();
  const at = (seconds: number) => new Date(began + seconds * 1000).toISOString();
  const ashburn = { provider: 'oci', region: 'us-ashburn-1' };
  const search = (from: number) => [{ code: 'sent', at: at(from) }, { code: 'looking', at: at(from + 3) }, { code: 'trying', at: at(from + 15), ...ashburn }];
  const machine = (from: number) => [...search(from), { code: 'machine', at: at(from + 110), charged: true, ...ashburn }, { code: 'image', at: at(from + 112) },
    { code: 'image_ready', at: at(from + 153), seconds: 41 }, { code: 'guard', at: at(from + 154) }];
  const started = (from: number) => [...machine(from), { code: 'worker', at: at(from + 160) }, { code: 'started', at: at(from + 235), seconds: 125, charged: true }];
  // A batch of three, and a run of another workflow.
  const starts: Record<string, Array<Record<string, unknown>>> = {
    'batch-1': machine(-160), 'batch-2': [...search(-150), { code: 'waiting', at: at(-100) }], 'batch-3': search(-140),
    other: machine(-150),
  };
  let batch = 'queued';
  const summary = (id: string) => {
    const status = id === 'other' ? 'queued' : batch;
    const ended = status === 'completed';
    return {
      id, workflowId: id === 'other' ? running.id : focused.id, workflowName: id === 'other' ? 'Variant calling of the whole cohort' : `Focused workflow (${id.slice(-1)}/3)`,
      status, mine: true, createdAt: starts[id][0].at, startedAt: null,
      completedAt: ended ? at(425) : null, durationMs: ended ? 420_000 : null, creditsUsed: ended ? 3 : null,
    };
  };
  const run = (id: string) => () => ({
    ...summary(id), errorMessage: null, startup: { steps: starts[id], chargedSeconds: 0, ...(batch === 'completed' && id === 'batch-3' ? { waited: 95 } : {}) },
    workflowContext: { schemaVersion: 1, workflowName: summary(id).workflowName, executionNodeIds: ['run-second'] },
    // What editors without the steps read.
    logs: '[start-up] Your machine is ready at Oracle Cloud, us-ashburn-1.', logsLength: 63,
  });
  editorHost.api({
    ...signedIn,
    '/runs': () => ({ success: true, data: ['batch-3', 'batch-2', 'batch-1', ...(batch === 'completed' ? ['other'] : [])].map(summary) }),
    ...Object.fromEntries(Object.keys(starts).map(id => [`/runs/${id}`, run(id)])),
    ...Object.fromEntries(['batch-1', 'batch-2', 'batch-3'].map(id => [`/runs/${id}/outputs`, { success: true, data: { outputs: [] } }])),
  });
  const drawer = page.locator('.runs-drawer');
  const logs = page.locator('.bottom-console');
  const picture = async (name: string) => {
    for (const width of [1280, 700]) {
      await page.setViewportSize({ width, height: 800 });
      await page.clock.runFor(1_000);
      // Nothing of a step is cut on its card, whatever the width.
      for (const step of await drawer.locator('.run-startup-step').all())
        expect(await step.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);
      await page.screenshot({ path: testInfo.outputPath(`${name}-${width}.png`) });
    }
    await page.setViewportSize({ width: 1280, height: 800 });
  };

  await editorHost.open();
  await expect(page.locator('button.run-split-main')).toHaveText('Stop', { timeout: 20_000 });
  await page.clock.fastForward(1_600);
  await expect(page.locator('.island-peek-line .run-startup-step')).toBeVisible();
  await toggleHistory(page);
  const card = (name: string) => drawer.locator('.queue-run-card').filter({ hasText: name });
  await expect(card('(1/3)').locator('.run-startup-step')).toContainText(/Checking that your run is sealed off from the machine and its network\.\d:\d\d/);
  await expect(card('(2/3)').locator('.run-startup-step')).toContainText('No machine is available right now. Trying again. Looking for a machine is free.');
  await page.locator('nav.left-rail').getByRole('button', { name: /^Console/ }).click();
  await logs.getByRole('button', { name: 'Expand All', exact: true }).click();
  await expect(logs).toContainText('The worker is loaded (41 s).');
  await expect(logs).toContainText('Its start-up is charged from that moment on.');
  await expect(logs).not.toContainText('[start-up]');
  await expect(logs).not.toContainText('Cloud runner is up');
  await picture('start');

  // The batch starts, and ends; one run of it went on with a second machine.
  for (const id of ['batch-1', 'batch-2', 'batch-3']) starts[id] = started(-230);
  batch = 'running';
  await page.clock.fastForward(20_001);
  await expect(drawer.locator('.run-startup-step')).toHaveCount(0);
  await expect(logs).toContainText('The run has started. The machine took 2 min 05 s to start, which is charged.');
  await expect(page.locator('.island-peek-line')).toHaveCount(0);
  starts['batch-3'].push({ code: 'machine', at: at(200), provider: 'aws', region: 'us-east-1', again: true, charged: false }, { code: 'started', at: at(290), again: true, charged: false });
  batch = 'completed';
  await page.clock.fastForward(20_001);
  await expect(card('(1/3)').locator('.run-row-duration')).toHaveText('Start-up 2 min 05 s, work 7 min 00 s');
  await expect(card('(3/3)').locator('.run-row-duration')).toHaveText('Start-up 2 min 05 s, work 5 min 25 s, waiting 1 min 35 s');
  await picture('ended');

  // The page is loaded again, in Spanish.
  await page.addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
  await page.reload();
  await expect(page.locator('button.run-split-main')).toBeVisible({ timeout: 20_000 });
  await toggleHistory(page);
  await expect(card('Variant calling').locator('.run-startup-step')).toContainText('Comprobando que tu ejecución está aislada de la máquina y de su red.');
  await expect(card('(3/3)').locator('.run-row-duration')).toHaveText('Arranque 2 min 05 s, trabajo 5 min 25 s, espera 1 min 35 s');
  await page.locator('nav.left-rail').getByRole('button', { name: /^Consola/ }).click();
  await logs.getByRole('button', { name: 'Expandir todo', exact: true }).click();
  await expect(logs).toContainText('Una máquina nueva está lista en AWS, us-east-1. Su arranque es gratis.');
  await expect(logs).toContainText('Probando Oracle Cloud, us-ashburn-1. Buscar una máquina es gratis.');
  await page.clock.fastForward(1_600);
  await expect(page.locator('.island-peek-line .run-startup-step')).toBeVisible();
  await picture('inicio');
});

test('does not request team run summaries before a signed-in team identity exists', async ({ editorHost, page }) => {
  editorHost.beforeLoad(target => target.addInitScript(() => {
    const log = [{ run_id: 'previous-team-run', node_id: 'old-node', level: 'info',
      message: 'PREVIOUS_TEAM_PRIVATE_LOG', timestamp: '2026-10-16T00:00:00Z' }];
    localStorage.setItem('bionodulo.cloud.logs', JSON.stringify(log));
    localStorage.setItem('bionodulo.cloud.logs.u-audit.team-audit', JSON.stringify(log));
  }));
  // Signed out: the identity endpoint refuses.
  editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/me', route => route.fulfill({
    status: 401, contentType: 'application/json', body: '{}',
  })));
  let summaryRequests = 0;
  editorHost.api({
    '/config': { ...config, user: null, team: null },
    '/runs': (request: Request) => {
      if (new URL(request.url()).searchParams.get('view') === 'summary') summaryRequests += 1;
      return {};
    },
  });
  await editorHost.open();
  await waitForEditor(page);
  await expect(page.getByRole('button', { name: /^Run workflow/ })).toBeVisible();
  await expectHistoryLine(page, 'History');
  expect(summaryRequests).toBe(0);
  await page.locator('nav.left-rail').getByRole('button', { name: /^Console/ }).click();
  await expect(page.locator('.bottom-console')).not.toContainText('PREVIOUS_TEAM_PRIVATE_LOG');
  await expect(page.locator('.bottom-console')).not.toContainText('previous-team-run');
});

test('restores only the authenticated user and team log cache across reloads', async ({ editorHost, page }) => {
  editorHost.beforeLoad(target => target.addInitScript(() => {
    const log = (message: string) => JSON.stringify([{ run_id: 'cached-run', node_id: 'cached-node', level: 'info', message, timestamp: '2026-10-16T00:00:00Z' }]);
    localStorage.setItem('bionodulo.cloud.logs', log('UNATTRIBUTED_LEGACY_LOG'));
    localStorage.setItem('bionodulo.cloud.logs.other-user.team-audit', log('OTHER_USER_PRIVATE_LOG'));
    localStorage.setItem('bionodulo.cloud.logs.u-audit.team-audit', log('CURRENT_TEAM_A_LOG'));
    localStorage.setItem('bionodulo.cloud.logs.u-audit.team-other', log('CURRENT_TEAM_B_LOG'));
  }));
  let currentTeam = config.team;
  editorHost.api({
    ...signedIn,
    '/config': () => ({ ...config, team: currentTeam }),
    '/me': () => ({ success: true, data: { ...config.user, team: currentTeam } }),
    '/runs': { success: true, data: [] },
  });
  const openConsole = async () => {
    await waitForEditor(page);
    await page.locator('nav.left-rail').getByRole('button', { name: /^Console/ }).click();
    await page.locator('.bottom-console').getByRole('button', { name: 'Expand All', exact: true }).click();
  };
  await editorHost.open();
  await openConsole();
  await expect(page.locator('.bottom-console')).toContainText('CURRENT_TEAM_A_LOG');
  for (const marker of ['CURRENT_TEAM_B_LOG', 'OTHER_USER_PRIVATE_LOG', 'UNATTRIBUTED_LEGACY_LOG'])
    await expect(page.locator('.bottom-console')).not.toContainText(marker);
  currentTeam = { id: 'team-other', name: 'Other team' };
  await page.reload();
  await openConsole();
  await expect(page.locator('.bottom-console')).toContainText('CURRENT_TEAM_B_LOG');
  await expect(page.locator('.bottom-console')).not.toContainText('CURRENT_TEAM_A_LOG');
  await expect(page.locator('.bottom-console')).not.toContainText('OTHER_USER_PRIVATE_LOG');
});

test('timed-out admission reconciles the server run and never submits twice when its response arrives late', async ({ editorHost, page }) => {
  test.setTimeout(60_000);
  editorHost.beforeLoad(target => target.clock.install());
  let submissions = 0;
  let summaryRequests = 0;
  let finishResponse: (() => void) | undefined;
  // The server admitted the run while the request was out; the page clock starts at the real time.
  const admittedAt = new Date().toISOString();
  // The submission answers only after the editor has given up on it, and the
  // request may be gone by then.
  editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/runs', async route => {
    if (route.request().method() !== 'POST') { await route.fallback(); return; }
    submissions += 1;
    await new Promise<void>(resolve => { finishResponse = resolve; });
    await route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify({ success: true, data: { runId: 'admitted-run' } }) }).catch(() => {});
  }));
  editorHost.api({
    ...signedIn,
    '/workflow/validate': { valid: true, errors: [] },
    '/runs': () => {
      summaryRequests += 1;
      return { success: true, data: submissions ? [{
        id: 'admitted-run', workflowId: focused.id, workflowName: 'Actual submitted name', status: 'queued',
        createdAt: admittedAt, startedAt: null, completedAt: null, durationMs: null, creditsUsed: null,
        // The website says the caller submitted it: only then is a lost submission's run claimed.
        mine: true,
      }] : [] };
    },
    '/runs/admitted-run': {
      id: 'admitted-run', workflowId: focused.id, status: 'queued', logs: '',
      workflowContext: { schemaVersion: 1, workflowName: 'Actual submitted name', executionNodeIds: ['run-second'] },
      errorMessage: 'Worker scheduling failed; cleanup is pending', creditsUsed: null, durationMs: null, completedAt: null,
    },
  });
  await editorHost.open();
  await waitForEditor(page);
  await expect.poll(() => summaryRequests).toBe(1);
  await page.getByRole('button', { name: /^Run workflow/ }).click();
  await expect.poll(() => submissions).toBe(1);
  await page.clock.fastForward(180_001);
  // The run the server did admit is found as this editor's, and the button follows it: Stop,
  // usable, never stuck waiting for the lost answer.
  await expect(page.locator('button.run-split-main')).toHaveText('Stop');
  await expect(page.locator('button.run-split-main')).toBeEnabled();
  await expect(page.locator('.island-peek-title')).toContainText('Run submission outcome unknown');
  await expect(page.locator('.island-peek-line')).toContainText('Check run history before submitting again.');
  await expectHistoryLine(page, 'History (1 active)');
  await toggleHistory(page);
  await expect(page.locator('.runs-drawer .queue-run-name')).toHaveText('Actual submitted name');
  expect(summaryRequests).toBeGreaterThanOrEqual(2);
  finishResponse?.(); // Original request settles after the client has timed out.
  await page.clock.fastForward(120_001);
  await expect(page.locator('.runs-drawer .queue-run-card')).toHaveCount(1);
  expect(submissions).toBe(1);
});

test('a cloud run that fails before its first node ends with one failure toast that leads to the reason', async ({ editorHost, page }) => {
  let submissions = 0;
  editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/runs', async route => {
    if (route.request().method() !== 'POST') { await route.fallback(); return; }
    submissions += 1;
    await route.fulfill({ status: 202, contentType: 'application/json', body: JSON.stringify({ success: true, data: { runId: 'failing-run' } }) });
  }));
  editorHost.api({
    ...signedIn,
    '/workflow/validate': { valid: true, errors: [] },
    '/runs': { success: true, data: [] },
    '/runs/failing-run': {
      id: 'failing-run', workflowId: focused.id, status: 'failed', logs: '',
      workflowContext: { schemaVersion: 1, workflowName: 'Focused workflow', executionNodeIds: ['run-second'] },
      errorMessage: 'Worker refused the release attestation', creditsUsed: null, durationMs: null,
      completedAt: '2026-10-16T00:00:05Z',
    },
  });
  await editorHost.open();
  await waitForEditor(page);
  await page.getByRole('button', { name: /^Run workflow/ }).click();
  await expect.poll(() => submissions).toBe(1);

  await expect(page.locator('.island-peek-title')).toContainText('Focused workflow failed: Worker refused the release attestation');
  // Nothing opened by itself: the toast is the way to the reason.
  await expect(page.locator('.bottom-console')).toHaveCount(0);
  await expect(page.getByRole('complementary', { name: 'History' })).toHaveCount(0);
  await expect(page.locator('button.run-split-main')).toHaveText('Run');
  await page.locator('.island-notification-actions').getByRole('button', { name: 'Show log', exact: true }).click();
  // The console opens under the canvas with the run's log; the message has done its part and closes,
  // rather than lie over the canvas the console just made shorter.
  await expect(page.locator('.bottom-console')).toBeVisible();
  await expect(page.locator('.island-peek-title')).toHaveCount(0);
  await expect(page.locator('.bottom-console .island')).toHaveCount(0);
  // The console opens on that run's lines: nothing has to be expanded first.
  await expect(page.locator('.bottom-console')).toContainText('Worker refused the release attestation');
  expect(submissions).toBe(1);
});
