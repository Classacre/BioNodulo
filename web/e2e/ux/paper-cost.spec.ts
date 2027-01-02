import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';
import { expectContrast, expectInside, expectNoOverlap, expectTextNotClipped, resizeTo } from './look';

// A paper link (/build?doi=) of a team whose papers private AI reads: a link
// alone spends no credits, and an error says what the website wrote.

const OUT = fileURLToPath(new URL('../../test-results/ux/paper-cost/', import.meta.url));
const DOI = '10.1186/s13059-014-0550-8';
const COST = 'Private AI reads this paper. That costs about 15 credits of your team. A paper that was read before costs nothing.';
const TEAM = { id: 't1', name: 'Team' };
const CLOUD = {
  '/config': { editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey: null },
  '/me': { success: true, data: { id: 'u1', name: 'Cloud User', email: 'cloud@example.com', team: TEAM } },
  '/workflows': { success: true, data: [] },
};
const credits = (isPrivate: boolean) => ({
  remaining: 900, monthlyCredits: 1000, usedCredits: 100, plan: isPrivate ? 'team' : 'free',
  assistant: isPrivate
    ? { private: true, models: [{ id: 'bionodulo-private-claude-sonnet', name: 'Claude Sonnet 5.5', maker: 'Anthropic', creditsPerAnswer: 15 }] }
    : { private: false, models: [] },
});
const NO_CREDITS = 'Private AI: the credits of your team do not cover this question. Buy credits under Billing, choose the other model, or start a new chat: a long one costs more with every question.';
const CLOSED = { needsUpload: true, paper: { title: 'Moderated estimation of fold change and dispersion for RNA-seq data with DESeq2' } };

interface Answers { analyze?: { status: number; body: unknown }; upload?: { status: number; body: unknown } }

/** Opens the link and gives the analyses the website was asked for. */
async function openLink(editorHost: EditorHost, palette: string, api: Record<string, unknown>, answers: Answers, doi = DOI) {
  const asked: string[] = [];
  editorHost.api({ ...CLOUD, ...api } as never);
  editorHost.beforeLoad(async p => {
    await p.addInitScript(id => localStorage.setItem('bionodulo.palette', id), palette);
    for (const path of ['analyze', 'upload'] as const) {
      await p.route(`**/api/ai/${path}`, route => {
        asked.push(path);
        const { status, body } = answers[path] ?? { status: 404, body: {} };
        return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
      });
    }
  });
  await editorHost.open(`/?doi=${encodeURIComponent(doi)}`);
  return asked;
}

async function shoot(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true });
  await page.waitForTimeout(250);
  await page.screenshot({ path: `${OUT}${name}.png` });
}

for (const palette of ['light', 'dark']) {
  test(`a paper link asks a team with private AI before it costs credits (${palette})`, async ({ editorHost, page }) => {
    const asked = await openLink(editorHost, palette, { '/billing/credits': credits(true), '/ai/status': { status: 'failed', result: null } }, {
      analyze: { status: 409, body: CLOSED }, upload: { status: 402, body: { error: NO_CREDITS } },
    });
    const question = page.getByRole('dialog', { name: `Analyse ${DOI}?` });
    await expect(question).toContainText(COST);
    const [start, later] = [question.getByRole('button', { name: 'Start' }), question.getByRole('button', { name: 'Not now' })];
    // The key that opened the link starts nothing.
    await expect(later).toBeFocused();
    for (const size of [{ width: 1280, height: 800 }, { width: 375, height: 667 }]) {
      await resizeTo(page, size);
      await expectNoOverlap(start, later);
      for (const part of [start, later, question.getByText(COST)]) {
        await expectInside(part, question);
        await expectTextNotClipped(part);
      }
      await shoot(page, `question-${palette}-${size.width}`);
    }
    await resizeTo(page, { width: 1280, height: 800 });
    await expectContrast(question.getByText(COST), 4.5);
    expect(asked).toEqual([]);

    // The full text is not open: the cost of the PDF stands under the button that takes it.
    await start.click();
    const dropzone = page.getByRole('button', { name: 'Drop the PDF here, or click to browse' });
    const cost = page.getByText('Private AI reads the PDF. That costs about 15 credits of your team.');
    await expect(cost).toBeVisible();
    await expectNoOverlap(cost, dropzone);
    await expectNoOverlap(cost, page.getByRole('button', { name: 'Cancel' }));
    await expectContrast(cost, 4.5);
    await shoot(page, `upload-${palette}`);

    // What the website says of private AI is shown whole, with a status whose other texts are not.
    await page.locator('input[type="file"][accept*="pdf"]').setInputFiles({ name: 'paper.pdf', mimeType: 'application/pdf', buffer: Buffer.from('%PDF') });
    const note = page.locator('.react-flow__node').getByText(NO_CREDITS);
    await expect(note).toBeVisible();
    expect(asked).toEqual(['analyze', 'upload']);
    await shoot(page, `error-note-${palette}`);
    await page.getByRole('button', { name: /^Show \d+ notifications?$/ }).click();
    const message = page.getByText(NO_CREDITS).last();
    await expect(message).toBeVisible();
    await expectTextNotClipped(message);
    await shoot(page, `error-${palette}`);
  });
}

test('"Not now" spends nothing and leaves no tab behind', async ({ editorHost, page }) => {
  const asked = await openLink(editorHost, 'light', { '/billing/credits': credits(true) }, {});
  const tabs = await page.getByRole('tab').allTextContents();
  await page.getByRole('button', { name: 'Not now' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
  await expect(page.getByText('Paper import cancelled')).toBeVisible();
  await shoot(page, 'not-now');
  expect(await page.getByRole('tab').allTextContents()).toEqual(tabs);
  expect(asked).toEqual([]);
});

test('a stored result and a team without private AI are not asked', async ({ editorHost, page }) => {
  const result = { paper: { title: 'Read before', evidenceVersion: 'paper-evidence-v3' }, bioinformaticsRelevant: false };
  const asked = await openLink(editorHost, 'light',
    { '/billing/credits': credits(true), '/ai/status': { status: 'completed', result } }, { analyze: { status: 200, body: { result } } });
  await expect.poll(() => asked).toEqual(['analyze']);
  await expect(page.locator('.react-flow__node')).toContainText('not about computational biology');
  await expect(page.getByRole('dialog')).toHaveCount(0);

  editorHost.api({ '/billing/credits': credits(false), '/ai/status': { status: 'failed', result: null } } as never);
  await page.goto(`/?doi=${encodeURIComponent(DOI)}`, { waitUntil: 'domcontentloaded' });
  await expect.poll(() => asked).toEqual(['analyze', 'analyze']);
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('a question with the longest DOI stays in its window', async ({ editorHost, page }) => {
  const long = `10.1002/(SICI)1097-0258(19980815/30)17:15/16<1661::AID-SIM968>3.0.CO;2-2${'x'.repeat(120)}`;
  await openLink(editorHost, 'light', { '/billing/credits': { error: 'x' } }, {}, long);
  const question = page.getByRole('dialog');
  await expect(question).toContainText('that may cost credits of your team');
  await expectInside(question.locator('.modal-header'), question);
  await expectTextNotClipped(question.locator('.modal-header'));
  await shoot(page, 'question-long');
});
