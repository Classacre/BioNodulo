import type { Page, Request } from '@playwright/test';
import { expect, test } from './fixtures';
import { toggleHistory } from './history';

// The desktop app with a cloud account: what the real App asks the website and
// what it shows. Nothing real is contacted. The website is an address that
// does not exist, answered here; every request to it is written down.

const WEBSITE = 'https://website.invalid';
const TOKEN = 'an-opaque-account-token';
const ACCOUNT = { id: 'user_ada', name: 'Ada', color: '#3b82f6', kind: 'account' };
const GUEST = { ...ACCOUNT, id: 'u_1', name: 'Grace', kind: 'guest' };

const workflow = {
  id: 'e2e-desktop-account', version: '2.0', app: 'bionodulo', name: 'Trim and QC', description: '', edges: [], groups: [],
  outputs: {}, parameters: [],
  nodes: [{ id: 'reads', type: 'input_file', position: [80, 120], params: { file: 'data/reads.fastq.gz' } }],
};

const uploaded = (name: string) => ({
  key: `uploads/t1/${name}`, name, size: 2048, updatedAt: '2026-12-01T00:00:00Z', source: 'upload', url: `https://files.invalid/${name}`,
});
const ANSWERS: Record<string, unknown> = {
  '/api/me': { success: true, data: { id: 'db-ada', clerkUserId: 'user_ada', name: 'Ada', email: 'ada@example.test', team: { id: 't1', name: 'Curie Lab', clerkOrgId: null } } },
  '/api/billing/credits': { remaining: 1234, monthlyCredits: 5000, usedCredits: 3766, percentUsed: 75.32, plan: 'team' },
  '/api/files': { success: true, data: [uploaded('reads.fastq.gz'), uploaded('counts.tsv')], truncated: false, nextCursor: null },
};

interface Editor {
  /** Requests to the website, as "METHOD path". Preflights are not listed. */
  asked: string[];
  requests: Request[];
}

test.beforeEach(({ editorHost }) => {
  editorHost.api({
    '/config': {
      editorMode: false, user: null, team: null, accountUrl: WEBSITE, clerkPublishableKey: null, tunnelGuest: false,
      oauth: { clientId: 'e2e', authorizeUrl: 'https://auth.invalid/oauth/authorize', tokenUrl: 'https://auth.invalid/oauth/token' },
    },
    '/workspace/root': { root: 'D:\\workspace' },
    '/workspace/files': { path: '.', entries: [] },
  });
});

/** Opens the editor for `user`. The website's route comes after the fixture's, which would answer its /api paths with {}. */
async function start(
  editorHost: { beforeLoad(setup: (page: Page) => unknown): void; open(path?: string): Promise<void> },
  page: Page, user: typeof ACCOUNT | null, answers: Record<string, unknown> = {},
): Promise<Editor> {
  const editor: Editor = { asked: [], requests: [] };
  page.on('request', request => {
    editor.requests.push(request);
    const url = new URL(request.url());
    if (url.origin === WEBSITE) editor.asked.push(`${request.method()} ${url.pathname}`);
  });
  editorHost.beforeLoad(async () => {
    await page.addInitScript(({ stored, person, token }) => {
      localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [stored], activeIndex: 0 }));
      if (!person) return;
      localStorage.setItem('bionodulo_auth_token', token);
      localStorage.setItem('bionodulo_auth_user', JSON.stringify(person));
      localStorage.setItem('bionodulo_oauth_refresh', 'an-opaque-refresh-token');
      localStorage.setItem('bionodulo_oauth_exp', String(Date.now() + 3_600_000));
    }, { stored: workflow, person: user, token: TOKEN });
    await page.route(`${WEBSITE}/**`, async route => {
      const headers = {
        'Access-Control-Allow-Origin': new URL(page.url()).origin,
        'Access-Control-Allow-Methods': 'GET, POST, PUT, DELETE, OPTIONS',
        'Access-Control-Allow-Headers': 'Authorization, Content-Type, X-Team-Id',
      };
      const request = route.request();
      if (request.method() === 'OPTIONS') return route.fulfill({ status: 204, headers });
      const { pathname } = new URL(request.url());
      const answer = answers[`${request.method()} ${pathname}`] ?? ANSWERS[pathname];
      return route.fulfill({
        status: answer ? 200 : 404, headers, contentType: 'application/json', body: JSON.stringify(answer ?? { success: false, error: 'Not found' }),
      });
    });
  });
  await editorHost.open();
  return editor;
}

const rail = (page: Page, name: RegExp) => page.locator('nav.left-rail').getByRole('button', { name });

async function runOnCloud(page: Page) {
  await page.getByRole('button', { name: 'Menu', exact: true }).click();
  await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'Run', exact: true }).hover();
  await page.getByRole('menu', { name: 'Run', exact: true }).getByText('Run on cloud', { exact: true }).click();
}

/** Requests a run in the cloud makes: the run itself, the saved workflow and the upload of its file. */
const ofACloudRun = (editor: Editor) => editor.requests
  .map(request => `${request.method()} ${new URL(request.url()).pathname}`)
  .filter(line => /^POST .*\/api\/(runs|workflows|files\/presign|workspace\/cloud-upload)$/.test(line));

test('a signed-in person sees team, plan, credits and the team\'s cloud files', async ({ editorHost, page }) => {
  const editor = await start(editorHost, page, ACCOUNT);
  await rail(page, /^Account/).click();
  const panel = page.locator('.account-body');
  await expect(panel).toContainText('Ada');
  await expect(panel).toContainText('ada@example.test');
  await expect(panel).toContainText('Curie Lab');
  await expect(panel.locator('.account-row').filter({ hasText: 'Plan' })).toContainText('Team');
  await expect(panel.locator('.account-row').filter({ hasText: 'Credits' })).toContainText('1,234 / 5,000');

  await rail(page, /^Files/).click();
  await page.getByRole('tab', { name: 'Cloud' }).click();
  await expect(page.locator('.workspace-cloud .workspace-file-row')).toHaveCount(2);
  await expect(page.locator('.workspace-cloud')).toContainText('reads.fastq.gz');

  expect([...new Set(editor.asked)].sort()).toEqual(['GET /api/billing/credits', 'GET /api/files', 'GET /api/me']);
  // The account's token goes to that address and to the app's own backend, nowhere else.
  const own = new URL(page.url()).origin;
  for (const request of editor.requests) {
    const { origin } = new URL(request.url());
    if ((await request.allHeaders()).authorization?.includes(TOKEN)) expect([WEBSITE, own]).toContain(origin);
  }
});

const RUN = 'f3c1d6a0-2b1e-4c8e-9a51-0d6c2f1e8b7a';
const REPORT = { key: `t1/${RUN}/report.html`, name: 'report.html', size: 5, sha256: 'a'.repeat(64), contentType: 'text/html', url: 'https://files.invalid/report.html' };

test('Run on cloud asks before a file leaves this computer, and Cancel sends nothing', async ({ editorHost, page }) => {
  const editor = await start(editorHost, page, ACCOUNT);
  await expect.poll(() => editor.asked).toContain('GET /api/billing/credits');
  await runOnCloud(page);
  const question = page.getByRole('dialog', { name: "Run 'Trim and QC' on BioNodulo Cloud?" });
  await expect(question).toContainText("This file is uploaded to your team's cloud files: data/reads.fastq.gz (");
  await expect(question).toContainText('Machine: 2 vCPU / 16 GB, 11 credits per hour. You pay by the second from the moment your machine has started');
  expect(ofACloudRun(editor)).toEqual([]);
  await question.getByRole('button', { name: 'Cancel' }).click();
  await expect(question).toHaveCount(0);
  await expect(page.getByRole('button', { name: /^Run workflow/ })).toBeEnabled();
  await expect(page.getByText('Cloud run failed')).toHaveCount(0);
  expect(ofACloudRun(editor)).toEqual([]);
});

test('a run in the cloud goes from the question to its results in the workspace', async ({ editorHost, page }, testInfo) => {
  const saved: unknown[] = [];
  editorHost.api({
    '/workspace/cloud-upload': { transfer_id: 'up', total: 2 },
    '/workspace/cloud-transfer/up': { status: 'done', loaded: 2, total: 2 },
    '/workspace/cloud-download': (request: Request) => { saved.push(request.postDataJSON()); return { transfer_id: 'down', save_path: 'x' }; },
    '/workspace/cloud-transfer/down': { status: 'done', loaded: 5, total: 5, save_path: 'cloud-downloads/Trim and QC f3c1d6a0/report.html' },
  });
  const editor = await start(editorHost, page, ACCOUNT, {
    'POST /api/files/presign': { success: true, data: { key: 'uploads/t1/9f__reads.fastq.gz', url: 'https://files.invalid/put', method: 'PUT' } },
    'POST /api/files/complete': { success: true, data: { key: 'uploads/t1/9f__reads.fastq.gz' } },
    'POST /api/workflows': { success: true, data: { id: 'row-1', createdAt: '2026-12-20T10:00:00.000Z', updatedAt: '2026-12-20T10:00:00.000Z' } },
    'POST /api/runs': { success: true, data: { runId: RUN, status: 'queued' } },
    [`GET /api/runs/${RUN}`]: {
      id: RUN, workflowId: 'row-1', status: 'completed', logs: '', logsLength: 0, mine: true,
      workflowContext: { schemaVersion: 1, workflowName: 'Trim and QC', executionNodeIds: ['reads'] }, createdAt: null,
      errorMessage: null, completedAt: '2026-12-20T10:02:00.000Z', durationMs: 1000, creditsUsed: 1, outputLocation: null,
    },
    [`GET /api/runs/${RUN}/events`]: { success: true, data: { events: [] } },
    [`GET /api/runs/${RUN}/outputs`]: { success: true, data: { outputs: [REPORT, { ...REPORT, key: `t1/${RUN}/reads/counts.tsv`, name: 'counts.tsv', size: 23 }] } },
    [`GET /api/runs/${RUN}/outputs/start`]: { success: true, data: { kind: 'text', text: 'gene\tcount\nTP53\t12\nMYC\t9\n', cut: false, size: 23 } },
  });
  await runOnCloud(page);
  await page.getByRole('button', { name: 'Upload and run' }).click();
  await expect.poll(() => ofACloudRun(editor)).toEqual([
    'POST /api/files/presign', 'POST /api/workspace/cloud-upload', 'POST /api/workflows', 'POST /api/runs',
  ]);
  const submitted = editor.requests.find(request => request.method() === 'POST' && request.url() === `${WEBSITE}/api/runs`);
  expect(submitted?.postDataJSON()).toMatchObject({
    workflowId: 'row-1', inputs: { artifacts: { 'data/reads.fastq.gz': { uploadKey: 'uploads/t1/9f__reads.fastq.gz', kind: 'file' } } },
  });

  // Its table stands on the step that made it, as after a run on this computer.
  const step = page.locator('.bio-node[data-node-id="reads"]');
  await expect(step.getByRole('cell', { name: 'TP53' })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath('desktop-cloud-results.png') });

  await toggleHistory(page);
  await page.getByRole('button', { name: /Download report\.html/ }).click();
  await expect(page.getByText('Saved in cloud-downloads/Trim and QC f3c1d6a0/report.html')).toBeVisible();
  expect(saved).toEqual([{ url: REPORT.url, name: 'report.html', folder: 'Trim and QC f3c1d6a0' }]);
  // The page itself never went to the storage.
  expect(editor.requests.filter(request => new URL(request.url()).hostname === 'files.invalid')).toEqual([]);
});

test('the message of a run in the cloud says how far its machine is and where the run is found later', async ({ editorHost, page }, testInfo) => {
  editorHost.api({
    '/workspace/cloud-upload': { transfer_id: 'up', total: 2 },
    '/workspace/cloud-transfer/up': { status: 'done', loaded: 2, total: 2 },
  });
  await start(editorHost, page, ACCOUNT, {
    'POST /api/files/presign': { success: true, data: { key: 'uploads/t1/9f__reads.fastq.gz', url: 'https://files.invalid/put', method: 'PUT' } },
    'POST /api/files/complete': { success: true, data: { key: 'uploads/t1/9f__reads.fastq.gz' } },
    'POST /api/workflows': { success: true, data: { id: 'row-1', createdAt: '2026-12-20T10:00:00.000Z', updatedAt: '2026-12-20T10:00:00.000Z' } },
    'POST /api/runs': { success: true, data: { runId: RUN, status: 'queued' } },
    [`GET /api/runs/${RUN}`]: {
      id: RUN, workflowId: 'row-1', status: 'queued', logs: '', logsLength: 0, mine: true, workflowContext: null, createdAt: new Date().toISOString(),
      errorMessage: null, completedAt: null, durationMs: null, creditsUsed: null, outputLocation: null,
      startup: { steps: [{ code: 'sent', at: new Date().toISOString() }, { code: 'trying', at: new Date().toISOString(), provider: 'oci', region: 'us-ashburn-1' }] },
    },
    [`GET /api/runs/${RUN}/events`]: { success: true, data: { events: [] } },
  });
  await runOnCloud(page);
  await page.getByRole('button', { name: 'Upload and run' }).click();
  const message = page.locator('.island-peek-line');
  await expect(message).toContainText('Trying Oracle Cloud, us-ashburn-1.');
  await expect(message).toContainText('If you restart the app, you find this run in the cloud editor');
  for (const width of [1280, 700]) {
    await page.setViewportSize({ width, height: 800 });
    await page.screenshot({ path: testInfo.outputPath(`desktop-message-${width}.png`) });
  }
  await toggleHistory(page);
  await expect(page.locator('.runs-drawer .run-startup-step')).toContainText('Trying Oracle Cloud, us-ashburn-1.');
});

test('a person who only gave a name asks the website nothing, and is asked to sign in for Run on cloud', async ({ editorHost, page }) => {
  const editor = await start(editorHost, page, GUEST);
  await rail(page, /^Account/).click();
  await rail(page, /^Files/).click();
  await expect(page.locator('.workspace-root-path')).toHaveText('D:\\workspace');
  await expect(page.getByRole('tab', { name: 'Cloud' })).toHaveCount(0);
  await runOnCloud(page);
  await expect(page.getByText('Sign in to BioNodulo Cloud first.').first()).toBeVisible();
  expect(ofACloudRun(editor)).toEqual([]);
  expect(editor.asked).toEqual([]);
});
