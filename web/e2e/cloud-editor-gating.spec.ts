import { expect, test } from './fixtures';

// Cloud-editor gating: editorMode keeps cloud Workspace files available while
// hiding machine-local panels and suppressing host-only boot polls.

const editorConfig = {
  cloudMode: false,
  editorMode: true,
  user: { id: 'u1', name: 'Cloud User', email: 'cloud@example.com' },
  team: { id: 't1', name: 'Team' },
  plan: 'free',
  credits: { remaining: 100, total: 500 },
  accountUrl: null,
  clerkPublishableKey: null,
};

test.beforeEach(({ editorHost }) => {
  editorHost.api({
    '/config': editorConfig,
    '/me': { id: 'u1', name: 'Cloud User', email: 'cloud@example.com', team: { id: 't1', name: 'Team' } },
    '/files': { success: true, data: [{ key: 'uploads/t1/fixture.tsv', name: 'fixture.tsv', size: 24, updatedAt: '2026-10-01T00:00:00Z', url: 'https://example.org/fixture.tsv' }] },
  });
});

test('shows cloud Workspace while hiding machine-local rail panels in editor mode', async ({ editorHost, page }) => {
  const localWorkspaceCalls: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/workspace/')) localWorkspaceCalls.push(path);
  });
  await editorHost.open();
  // Nodes, Templates and cloud Workspace stay; machine-local panels go.
  // Rail buttons carry a shortcut suffix in their accessible name, so match by
  // prefix rather than exact text.
  await expect(page.getByRole('button', { name: /^Nodes/ })).toBeVisible();
  await page.getByRole('button', { name: /^Workspace/ }).click();
  await expect(page.locator('.workspace-cloud')).toContainText('fixture.tsv');
  await expect(page.locator('.workspace-tabs')).toHaveCount(0);
  expect(localWorkspaceCalls).toEqual([]);
  await expect(page.getByRole('button', { name: /^Environment/ })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Runtime artifacts/ })).toHaveCount(0);
});

test('shows User + Cloud-compute rail menus above settings when signed in', async ({ editorHost, page }) => {
  await editorHost.open();
  const rail = page.locator('nav.left-rail');
  await expect(rail.getByRole('button', { name: /^Cloud compute/ })).toBeVisible();
  await expect(rail.getByRole('button', { name: /^Account/ })).toBeVisible();

  // Both must sit above the settings cog (later in DOM order = lower in the rail).
  const labels = await rail.locator('button').evaluateAll(els =>
    els.map(e => e.getAttribute('aria-label') || ''));
  const idxCompute = labels.findIndex(l => l.startsWith('Cloud compute'));
  const idxAccount = labels.findIndex(l => l.startsWith('Account'));
  const idxSettings = labels.findIndex(l => l.startsWith('Settings'));
  expect(idxCompute).toBeGreaterThan(-1);
  expect(idxAccount).toBeGreaterThan(-1);
  expect(idxSettings).toBeGreaterThan(idxCompute);
  expect(idxSettings).toBeGreaterThan(idxAccount);
});

test('Compute panel shows a live credits/hr quote', async ({ editorHost, page }) => {
  await editorHost.open();
  await page.locator('nav.left-rail').getByRole('button', { name: /^Cloud compute/ }).click();
  // The panel legitimately shows the rate twice -- once as the headline quote
  // and once in the slider section footnote -- so any bare text match trips
  // strict mode. Scope to the panel body and take the headline, and assert the
  // number separately so the test fails if the quote renders as an empty label.
  const computeBody = page.locator('.rail-panel-body');
  await expect(computeBody.getByText('credits / hr', { exact: true }).first()).toBeVisible();
  await expect(computeBody.getByText(/^[\d,]+$/).first()).toBeVisible();
  // Sizing is slider-only now (presets removed): GPU count, vCPU, RAM, plus
  // the auto-size row that tracks the workflow's thread/GPU demand.
  await expect(computeBody.locator('input[type="range"]')).toHaveCount(3);
  await expect(computeBody.getByText(/Auto-size for this workflow/)).toBeVisible();
});

test('does not poll host-only endpoints in editor mode', async ({ editorHost, page }) => {
  const hostCalls: string[] = [];
  page.on('request', req => {
    const p = new URL(req.url()).pathname;
    if (/\/api\/(system_stats|host_status|queue|history)$/.test(p)) hostCalls.push(p);
  });

  await editorHost.open();
  // Give the boot effects + a couple of overlay poll intervals time to fire.
  await page.waitForTimeout(5000);
  expect(hostCalls, `unexpected host-only polls: ${hostCalls.join(', ')}`).toHaveLength(0);
});

test('runs a workflow in the cloud editor while the local cache setting is off', async ({ editorHost, page }) => {
  const row = {
    id: 'wf-cache-off', name: 'Cache off workflow', description: '', updatedAt: '2026-10-14T00:00:00Z',
    definition: { version: '2.0', app: 'bionodulo', nodes: [{
      id: 'reads', type: 'input_file', position: [0, 0], params: { file: 'https://example.test/data.tsv' },
    }], edges: [], groups: [], outputs: {}, parameters: [] },
  };
  const submissions: unknown[] = [];
  editorHost.api({
    '/workflows': { success: true, data: [row] },
    '/workflows/wf-cache-off': { success: true, data: row },
    '/runs': request => {
      if (request.method() !== 'POST') return { success: true, data: [] };
      submissions.push(request.postDataJSON());
      return { success: true, data: { runId: 'run-cache-off' } };
    },
  });
  // The cache switch is a local-host setting; the cloud runner has none.
  editorHost.beforeLoad(target => target.addInitScript(() => {
    const settings = JSON.parse(localStorage.getItem('bionodulo.settings') || '{}');
    localStorage.setItem('bionodulo.settings', JSON.stringify({ ...settings, 'bionodulo.cacheEnabled': false }));
  }));

  await editorHost.open();
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('bionodulo.settings') || '{}')['bionodulo.cacheEnabled'])).toBe(false);
  await expect(page.locator('.workflow-tabs .wf-tab.active')).toContainText('Cache off workflow');
  await page.getByRole('button', { name: /^Run workflow/ }).click();

  await expect.poll(() => submissions.length).toBe(1);
  expect(submissions[0]).toMatchObject({ workflowId: 'wf-cache-off' });
  await expect(page.getByText(/do not yet support/)).toHaveCount(0);
});
