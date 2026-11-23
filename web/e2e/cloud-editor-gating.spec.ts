import { expect, test } from './fixtures';

// Cloud-editor gating: editorMode keeps the cloud files available while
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

test('shows the cloud files while hiding machine-local rail panels in editor mode', async ({ editorHost, page }) => {
  const localWorkspaceCalls: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith('/api/workspace/')) localWorkspaceCalls.push(path);
  });
  await editorHost.open();
  // Nodes, Templates and the cloud files stay; machine-local panels go.
  // Rail buttons carry a shortcut suffix in their accessible name, so match by
  // prefix rather than exact text.
  const rail = page.locator('nav.left-rail');
  await expect(rail.getByRole('button', { name: /^Nodes/ })).toBeVisible();
  await rail.getByRole('button', { name: /^Files/ }).click();
  await expect(page.locator('.workspace-cloud')).toContainText('fixture.tsv');
  await expect(page.locator('.workspace-tabs')).toHaveCount(0);
  expect(localWorkspaceCalls).toEqual([]);
  await expect(rail.getByRole('button', { name: /^Environment/ })).toHaveCount(0);
  await expect(rail.getByRole('button', { name: /^Runtime artifacts/ })).toHaveCount(0);
  // The rail's More menu lists them on a local host; here only Cloud compute is left in it.
  await rail.getByRole('button', { name: 'More panels' }).click();
  await expect(page.getByRole('menu', { name: 'More panels' }).getByRole('menuitem')).toHaveText([/^Cloud compute/]);
});

test('lists no host-only entry in the application menu in editor mode', async ({ editorHost, page }) => {
  await editorHost.open();
  const open = async (name: string) => {
    if (!(await page.getByRole('menu', { name: 'Menu', exact: true }).isVisible())) await page.getByRole('button', { name: 'Menu', exact: true }).click();
    await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name, exact: true }).hover();
    const menu = page.getByRole('menu', { name, exact: true });
    await expect(menu).toBeVisible();
    return menu.locator(':scope > .bio-context-row > button .bio-context-item-label');
  };

  const run = await open('Run');
  await expect(run).toHaveText(['Run workflow', 'Stop run', 'Batch from sample sheet...', 'Run workflow doctor', 'Clear console logs']);
  for (const hostOnly of ['Run selected nodes', 'Run on Cloud', 'Toggle execution cache', 'Clear execution cache', 'Clear pending queue']) {
    await expect(run.filter({ hasText: hostOnly })).toHaveCount(0);
  }
  const view = await open('View');
  await expect(view.filter({ hasText: 'Open nodes' })).toHaveCount(1);
  await expect(view.filter({ hasText: 'Open cloud compute' })).toHaveCount(1);
  for (const hostOnly of ['Open environments', 'Open runtime artifacts']) {
    await expect(view.filter({ hasText: hostOnly })).toHaveCount(0);
  }
  // The picker of the account's workflows belongs to this editor.
  const file = await open('File');
  await expect(file.filter({ hasText: 'Open workflow...' })).toHaveCount(1);
});

test('offers no host-only command in the palette, and their shortcuts do nothing, in editor mode', async ({ editorHost, page }) => {
  await editorHost.open();
  await expect(page.getByRole('button', { name: /^Run workflow/ })).toBeVisible();

  // Ctrl+4 swaps the rail to the Environment panel on a local host. Here it is
  // not a shortcut, so the Files panel stays where it is.
  await page.keyboard.press('Control+1');
  await expect(page.locator('.workspace-cloud')).toBeVisible();
  await page.keyboard.press('Control+4');

  await page.keyboard.press('Control+K');
  const palette = page.getByRole('dialog', { name: 'Command palette' });
  await expect(palette).toBeVisible();
  await expect(page.locator('.workspace-cloud')).toBeVisible();
  const titles = palette.locator('.bn-ui-command-label');
  await expect(titles.filter({ hasText: /^Run workflow$/ })).toHaveCount(1);
  for (const hostOnly of [
    'Run selected nodes',
    'Open environments',
    'Open runtime artifacts',
    'Toggle execution cache',
    'Clear execution cache',
    'Clear pending queue',
  ]) {
    await expect(titles.filter({ hasText: hostOnly })).toHaveCount(0);
  }

  // Searching does not bring them back.
  await page.getByRole('textbox', { name: 'Search commands' }).fill('environments');
  await expect(titles.filter({ hasText: 'Open environments' })).toHaveCount(0);
  await page.getByRole('textbox', { name: 'Search commands' }).fill('execution cache');
  await expect(titles.filter({ hasText: /execution cache/i })).toHaveCount(0);
});

test('offers Cloud compute under More and Account above Settings when signed in', async ({ editorHost, page }) => {
  await editorHost.open();
  const rail = page.locator('nav.left-rail');
  await expect(rail.getByRole('button', { name: /^Account/ })).toBeVisible();
  // Cloud compute is one step away, with a rail button while it is open.
  await expect(rail.getByRole('button', { name: /^Cloud compute/ })).toHaveCount(0);
  await rail.getByRole('button', { name: 'More panels' }).click();
  await page.getByRole('menu', { name: 'More panels' }).getByRole('menuitem', { name: 'Cloud compute' }).click();
  await expect(rail.getByRole('button', { name: /^Cloud compute/ })).toHaveAttribute('aria-pressed', 'true');

  // Account sits above the settings cog (later in DOM order = lower in the rail).
  const labels = await rail.locator('button').evaluateAll(els =>
    els.map(e => e.getAttribute('aria-label') || ''));
  const idxCompute = labels.findIndex(l => l.startsWith('Cloud compute'));
  const idxAccount = labels.findIndex(l => l.startsWith('Account'));
  const idxSettings = labels.findIndex(l => l.startsWith('Settings'));
  expect(idxCompute).toBeGreaterThan(-1);
  expect(idxAccount).toBeGreaterThan(idxCompute);
  expect(idxSettings).toBeGreaterThan(idxAccount);
});

test('Compute panel shows a live credits/hr quote', async ({ editorHost, page }) => {
  await editorHost.open();
  await page.locator('nav.left-rail').getByRole('button', { name: 'More panels' }).click();
  await page.getByRole('menu', { name: 'More panels' }).getByRole('menuitem', { name: 'Cloud compute' }).click();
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
  // Settings a desktop user may carry over: neither may reach a host here.
  editorHost.beforeLoad(target => target.addInitScript(() => {
    const settings = JSON.parse(localStorage.getItem('bionodulo.settings') || '{}');
    localStorage.setItem('bionodulo.settings', JSON.stringify({ ...settings, 'bionodulo.ui.showSystemStats': true }));
    localStorage.setItem('bionodulo.queueMode', 'instant');
  }));

  await editorHost.open();
  // Give the boot effects + a couple of overlay poll intervals time to fire.
  await page.waitForTimeout(5000);
  expect(hostCalls, `unexpected host-only polls: ${hostCalls.join(', ')}`).toHaveLength(0);
  // There is no event socket to lose and no local queue mode to name.
  await expect(page.locator('.connection-chip')).toHaveCount(0);
  await expect(page.locator('.run-mode-chip')).toHaveCount(0);
  await expect(page.locator('.island-pill')).not.toContainText('CPU');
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
  // The run is followed on the Runs button; neither the Runs panel nor the
  // console opens by itself.
  await expect(page.getByRole('button', { name: /^Runs/ })).toBeVisible();
  await expect(page.getByRole('complementary', { name: 'Runs' })).toHaveCount(0);
  await expect(page.locator('.bottom-console')).toHaveCount(0);
});
