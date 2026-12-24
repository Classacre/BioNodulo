import type { Page, Request } from '@playwright/test';
import { expect, test } from './fixtures';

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
  page: Page, user: typeof ACCOUNT | null,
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
      const answer = ANSWERS[new URL(request.url()).pathname];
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

/** Requests a run in the cloud would make: the run itself, the saved workflow and the upload of its file. */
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

test('Run on cloud is still off for a signed-in person, and sends nothing', async ({ editorHost, page }) => {
  const editor = await start(editorHost, page, ACCOUNT);
  await expect.poll(() => editor.asked).toContain('GET /api/billing/credits');
  await runOnCloud(page);
  await expect(page.getByText('BioNodulo Cloud is not configured.').first()).toBeVisible();
  expect(ofACloudRun(editor)).toEqual([]);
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
