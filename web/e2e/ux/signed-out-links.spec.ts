import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page, Request } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';

// The hosted editor for somebody who is not signed in: a paper link and a
// template link work without an account, and the work follows into the account
// of a sign-in that comes later.

const OUT = fileURLToPath(new URL('../../test-results/ux/signed-out-links/', import.meta.url));
const DOI = '10.1186/s13059-014-0550-8';
const PAPER = {
  result: {
    summary: 'A paper about RNA-seq.', bioinformaticsRelevant: true, paper: { title: 'The Paper', doi: DOI },
    workflowSuggestion: {
      recommendedNodes: [
        { name: 'FastQC', nodeType: 'fastqc', category: 'qc', reason: 'check reads' },
        { name: 'MultiQC', nodeType: 'multiqc', category: 'qc', reason: 'one report' },
      ],
      suggestedConnections: [],
    },
  },
};
const TEMPLATE = { id: 'counts', name: 'Counts', description: '', category: 'qc', filename: 'counts.json', tags: [], tools: [], node_count: 1 };
const node = (id: string, type = 'fastqc') => ({ id, type, position: [100, 100], params: {} });
const document = (nodes: unknown[]) => ({ version: '2.0', app: 'bionodulo', nodes, edges: [] });
const ROW = {
  id: 'row-old', name: 'From last week', description: null, version: 1, definition: document([node('old')]), teamId: 't1', tags: [],
  isPublic: false, createdBy: null, createdAt: '2026-12-01T00:00:00.000Z', updatedAt: '2026-12-01T00:00:00.000Z',
};

interface Website { analyses: Request[]; created: Array<{ name: string }>; answerPaper: () => void }

/**
 * The website of a visitor, with a stand-in for Clerk: it loads at once and
 * has no session until the page calls signIn(). `holdPaper` keeps the analysis
 * open until answerPaper().
 */
async function visit(editorHost: EditorHost, path: string, { clerk = true, holdPaper = false } = {}): Promise<Website> {
  let signedIn = false;
  let answerPaper = () => undefined as void;
  const held = holdPaper ? new Promise<void>(resolve => { answerPaper = resolve; }) : Promise.resolve();
  const website: Website = { analyses: [], created: [], answerPaper: () => answerPaper() };
  const json = (status: number, body: unknown) => ({ status, contentType: 'application/json', body: JSON.stringify(body) });
  const account = (body: () => unknown) => (route: { fulfill: (answer: object) => Promise<void> }) =>
    route.fulfill(signedIn ? json(200, body()) : json(401, { success: false, error: 'Unauthorized' }));
  editorHost.api({
    '/config': { editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey: clerk ? 'pk_test_x' : null, oauth: null },
    '/workflow_templates': { templates: [TEMPLATE] },
    '/workflow_templates/counts.json': { id: 'counts', name: 'Counts', ...document([node('template-step')]) },
  });
  editorHost.beforeLoad(async p => {
    await p.exposeFunction('websiteSignsIn', () => { signedIn = true; });
    await p.route(/clerk_clerk-js\.js/, route => route.fulfill({ contentType: 'text/javascript', body: `
      export class Clerk {
        session = null; user = null; organization = null; listeners = [];
        async load() {}
        addListener(listener) { this.listeners.push(listener); return () => {}; }
        openSignIn() {} async signOut() {}
        constructor() {
          window.signIn = async () => {
            await window.websiteSignsIn();
            this.session = { id: 's1', getToken: async () => 'made-up' };
            this.user = { id: 'clerk-u1', fullName: 'Ada' };
            this.organization = { id: 'org-1' };
            this.listeners.forEach(listener => listener());
          };
        }
      }` }));
    await p.route('**/api/me', account(() => ({ success: true, data: { id: 'u1', clerkUserId: 'clerk-u1', name: 'Ada', email: 'ada@example.com', team: { id: 't1', name: 'Team', clerkOrgId: 'org-1' } } })));
    await p.route('**/api/billing/credits', account(() => ({ remaining: 5, monthlyCredits: 200, usedCredits: 195, plan: 'free', assistant: { private: false, models: [] } })));
    await p.route('**/api/workflows/row-old', account(() => ({ success: true, data: ROW })));
    await p.route('**/api/workflows', async route => {
      if (!signedIn) return route.fulfill(json(401, { success: false, error: 'Unauthorized' }));
      if (route.request().method() !== 'POST') return route.fulfill(json(200, { success: true, data: [{ id: ROW.id, name: ROW.name, description: null, version: 1, createdAt: ROW.createdAt, updatedAt: ROW.updatedAt }] }));
      const sent = route.request().postDataJSON() as { name: string; definition?: unknown };
      website.created.push(sent);
      return route.fulfill(json(201, { success: true, data: { ...ROW, id: `row-new-${website.created.length}`, name: sent.name, definition: sent.definition ?? document([]) } }));
    });
    await p.route('**/api/ai/analyze', async route => {
      website.analyses.push(route.request());
      await held;
      return route.fulfill(json(200, PAPER));
    });
  });
  await editorHost.open(path);
  return website;
}

const tab = (page: Page, name: string | RegExp) => page.getByRole('tab', { name });
const steps = (page: Page) => page.locator('.react-flow__node');
async function shoot(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true });
  await page.waitForTimeout(300);
  await page.screenshot({ path: `${OUT}${name}.png` });
}

for (const clerk of [true, false]) {
  test(`a paper link builds its workflow for a visitor without an account (${clerk ? 'Clerk without a session' : 'no Clerk'})`, async ({ editorHost, page }) => {
    const website = await visit(editorHost, `/?doi=${encodeURIComponent(DOI)}`, { clerk });
    // The summary and the two steps.
    await expect(steps(page)).toHaveCount(3, { timeout: 15_000 });
    await expect(tab(page, /The Paper/)).toBeVisible();
    // Free, so nothing is asked, and nothing is said of private AI or of a save that failed.
    expect(website.analyses).toHaveLength(1);
    expect(website.analyses[0].headers()).not.toHaveProperty('x-private-ai');
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByText('Cloud save unavailable')).toHaveCount(0);
    if (clerk) await shoot(page, 'paper');
  });
}

test('a template link opens its template for a visitor without an account', async ({ editorHost, page }) => {
  await visit(editorHost, '/?template=counts');
  await expect(steps(page)).toHaveCount(1);
  await expect(tab(page, /Counts/)).toBeVisible();
});

test('an empty canvas offers a visitor without an account the three ways to start', async ({ editorHost, page }) => {
  await visit(editorHost, '/');
  await expect(page.getByText('Start a workflow')).toBeVisible();
  await expect(page.getByRole('button', { name: /Start from a template/ })).toBeVisible();
  await shoot(page, 'start');
});

test('a sign-in that comes while the paper is read keeps its tab, beside the tabs of the account', async ({ editorHost, page }) => {
  const website = await visit(editorHost, `/?doi=${encodeURIComponent(DOI)}`, { holdPaper: true });
  await expect(tab(page, /Analysing paper/)).toBeVisible({ timeout: 15_000 });
  await expect.poll(() => website.analyses.length).toBe(1);

  await page.evaluate(() => (window as unknown as { signIn: () => Promise<void> }).signIn());
  await expect(tab(page, /From last week/)).toBeVisible();
  // The tab of the paper has its row by now, and another id with it.
  await expect.poll(() => website.created.map(({ name }) => name)).toEqual(['Analysing paper…']);
  await expect(tab(page, /Analysing paper/)).toBeVisible();

  website.answerPaper();
  await expect(tab(page, /The Paper/)).toBeVisible();
  await tab(page, /The Paper/).click();
  await expect(steps(page)).toHaveCount(3);
  await expect(page.getByText('Paper workflow build stopped')).toHaveCount(0);
  await tab(page, /From last week/).click();
  await expect(steps(page)).toHaveCount(1);
  await shoot(page, 'signed-in-later');
  expect(website.analyses).toHaveLength(1);
});
