import { test, expect, type Browser, type BrowserContext, type Page } from '@playwright/test';

// A person signed in to their cloud account shares a workflow from the app's
// own backend, which cannot check that account: real rooms, real refusals, the
// real collaboration socket. Nothing is stubbed, so this needs the backend the
// suite is started with. That backend names the real website for a cloud
// account: every context refuses it, so the made-up account never gets there.

const ACCOUNT = { id: 'user_ada', name: 'Ada', color: '#3b82f6', kind: 'account' };
const ACCOUNT_TOKEN = 'an-opaque-account-token';
const WEBSITE = 'https://bionodulo.com';

function workflow(id: string, name: string) {
  return {
    id, version: '2.0', app: 'bionodulo', name, description: '', edges: [], groups: [], outputs: {}, parameters: [],
    nodes: [{ id: `string_primitive_${id}_1`, type: 'string_primitive', position: [80, 120], params: { value: 'reads_R1.fastq.gz' } }],
  };
}

async function person(
  browser: Browser, baseURL: string | undefined, tab: object, signedIn = false,
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext({ baseURL, viewport: { width: 1280, height: 800 } });
  await context.route(`${WEBSITE}/**`, route => route.abort());
  await context.addInitScript(({ stored, account, token }) => {
    // Once: a link opened later must find what the editor stored since.
    if (localStorage.getItem('e2e.seeded')) return;
    localStorage.setItem('e2e.seeded', '1');
    localStorage.setItem('bionodulo.language', 'en');
    localStorage.setItem('bionodulo.local.workflows', JSON.stringify({ workflows: [stored], activeIndex: 0 }));
    if (!account) return;
    localStorage.setItem('bionodulo_auth_token', token);
    localStorage.setItem('bionodulo_auth_user', JSON.stringify(account));
  }, { stored: tab, account: signedIn ? ACCOUNT : null, token: ACCOUNT_TOKEN });
  return { context, page: await context.newPage() };
}

async function open(page: Page, path: string) {
  await page.goto(path, { waitUntil: 'domcontentloaded' });
  await page.locator('#bn-boot').waitFor({ state: 'detached' });
  await page.locator('.react-flow__pane').first().waitFor();
}

/** The answers to "make a room", in order. */
function roomAnswers(page: Page): number[] {
  const answers: number[] = [];
  page.on('response', response => {
    if (/\/api\/collab\/rooms$/.test(new URL(response.url()).pathname) && response.request().method() === 'POST') answers.push(response.status());
  });
  return answers;
}

/** What the page tried to ask of the website. */
function askedWebsite(context: BrowserContext): Set<string> {
  const paths = new Set<string>();
  context.on('request', request => {
    const url = new URL(request.url());
    if (url.hostname.endsWith('bionodulo.com')) paths.add(url.origin === WEBSITE ? url.pathname : request.url());
  });
  return paths;
}

async function askForLink(page: Page) {
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Create collaboration link' }).click();
}

const stored = (page: Page) => page.evaluate(() => ({
  token: localStorage.getItem('bionodulo_auth_token'),
  user: JSON.parse(localStorage.getItem('bionodulo_auth_user') ?? 'null') as unknown,
}));
const stillSignedIn = { token: ACCOUNT_TOKEN, user: ACCOUNT };

async function closeShareDialog(page: Page) {
  await expect(page.getByRole('dialog', { name: 'Share workflow' })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('.collab-badge')).toContainText('Live');
}

test('sharing from this computer keeps the cloud account signed in and asks for a name once', async ({ browser, baseURL }) => {
  test.setTimeout(90_000);
  const host = await person(browser, baseURL, workflow('e2e-account-host', 'Trim and QC'), true);
  const { page } = host;
  const asked = askedWebsite(host.context);
  await open(page, '/');
  const answers = roomAnswers(page);

  await askForLink(page);
  const dialog = page.getByRole('dialog', { name: 'Create collaboration link' });
  await expect(dialog.getByLabel('Your name')).toHaveValue('Ada');
  expect(answers).toEqual([401]);
  expect(await stored(page)).toEqual(stillSignedIn);

  await dialog.getByLabel('Your name').fill('Grace');
  const made = page.waitForResponse(response => /\/api\/collab\/rooms$/.test(new URL(response.url()).pathname) && response.status() === 200);
  await dialog.getByRole('button', { name: 'Create link' }).click();
  const room = await (await made).json() as { workflow_id: string; invite_token: string };
  await closeShareDialog(page);
  expect(await stored(page)).toEqual(stillSignedIn);

  // The backend knows this person by the name they gave, and as the owner.
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: /Active users/ }).click();
  await expect(page.locator('.collab-user-row').first()).toContainText('Grace (You)');
  await expect(page.locator('.collab-user-row').first()).toContainText('Admin');
  await page.keyboard.press('Escape');

  const guest = await person(browser, baseURL, workflow('e2e-account-guest', 'My analysis'));
  const guestAsked = askedWebsite(guest.context);
  await open(guest.page, `/?workflow=${encodeURIComponent(room.workflow_id)}&invite=${encodeURIComponent(room.invite_token)}`);
  await guest.page.getByLabel('Your name').fill('Lin');
  await guest.page.getByRole('button', { name: 'Join', exact: true }).click();
  await expect(guest.page.locator('.collab-badge')).toContainText('Live');
  await expect(guest.page.getByRole('tab')).toHaveText([/My analysis/, /Trim and QC/]);
  await expect(page.locator('.collab-badge')).toContainText('2');
  await guest.context.close();
  expect([...guestAsked]).toEqual([]);

  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Stop collaboration' }).click();
  await expect(page.locator('.collab-badge')).not.toContainText('Live');
  await askForLink(page);
  await closeShareDialog(page);
  await expect(page.getByLabel('Your name')).toHaveCount(0);
  expect(answers).toEqual([401, 200, 200]);
  expect(await stored(page)).toEqual(stillSignedIn);

  // Ends the session, so the backend stops asking the next spec's editor for a sign-in.
  await page.locator('.collab-badge').click();
  await page.getByRole('menuitem', { name: 'Stop collaboration' }).click();
  await expect(page.locator('.collab-badge')).not.toContainText('Live');
  // The room, its people and the workflow are this computer's: the website hears of none.
  expect([...asked].filter(path => !['/api/billing/credits', '/api/me'].includes(path))).toEqual([]);
  await host.context.close();
});
