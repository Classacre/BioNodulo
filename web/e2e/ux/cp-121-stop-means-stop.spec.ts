import { mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import type { Page, Request, Route } from '@playwright/test';
import { expect, test, type EditorHost } from '../fixtures';
import { expectInside, settled } from './look';

// Stop during a batch of cloud runs: what was admitted is cancelled at once and
// said at once, and a run whose answer was lost is cancelled when it turns up.
// Every request is answered here; nothing reaches a cloud.

const OUT = fileURLToPath(new URL('../../test-results/ux/CP-121/', import.meta.url));
const config = {
  editorMode: true, cloudMode: false,
  user: { id: 'u-stop', name: 'Ada', email: 'ada@example.test' }, team: { id: 'team-stop', name: 'Lab' },
  accountUrl: null, clerkPublishableKey: null,
};
const saved = {
  id: 'wf-stop', name: 'RNA-seq QC', description: '', updatedAt: '2026-10-14T00:00:00Z',
  definition: {
    version: '2.0', app: 'bionodulo', edges: [], groups: [], outputs: {}, parameters: [],
    nodes: [{ id: 'reads', type: 'input_file', position: [0, 0], params: { file: 'https://example.test/data.tsv' } }],
  },
};

test.use({ viewport: { width: 1280, height: 800 } });

const button = (page: Page) => page.locator('button.run-split-main');
const peek = (page: Page) => page.locator('.island > .island-peek');
const title = (page: Page) => peek(page).locator('.island-peek-title');

/** The website: it answers a submission only when the test says so. */
async function hostedEditor(editorHost: EditorHost, page: Page) {
  const out: Route[] = [];
  const cancels: string[] = [];
  let listed: unknown[] = [];
  const known = new Map<string, string>();
  const at = new Date().toISOString();
  const summary = (id: string, status = 'running') => ({
    id, workflowId: saved.id, workflowName: saved.name, status, createdAt: at, startedAt: at, completedAt: null,
    durationMs: null, creditsUsed: null, mine: true,
  });
  editorHost.beforeLoad(target => target.clock.install());
  editorHost.beforeLoad(target => target.route(url => url.pathname === '/api/runs', async route => {
    if (route.request().method() === 'POST') out.push(route);
    else await route.fallback();
  }));
  const run = (id: string) => ({
    [`/runs/${id}`]: () => ({
      id, workflowId: saved.id, status: known.get(id) ?? 'running', logs: '', workflowContext: null,
      errorMessage: null, creditsUsed: null, durationMs: null, completedAt: null,
    }),
    [`/runs/${id}/cancel`]: (request: Request) => {
      if (request.method() === 'POST') cancels.push(id);
      known.set(id, 'cancelled');
      return { success: true, data: { runId: id, status: 'cancelled' } };
    },
  });
  editorHost.api({
    '/config': config,
    '/me': { success: true, data: { ...config.user, team: config.team } },
    '/workflows': { success: true, data: [saved] },
    '/workflows/wf-stop': { success: true, data: saved },
    '/object_info': {
      input_file: {
        id: 'input_file', display_name: 'Input File', category: 'Input',
        input_types: { required: { file: { type: 'STRING' } } }, return_types: ['FILE'], return_names: ['file'],
      },
    },
    '/runs': () => ({ success: true, data: listed }),
    ...run('m1'), ...run('m2'), ...run('late'),
  });
  await editorHost.open();
  await expect(button(page)).toBeVisible({ timeout: 20_000 });
  await expect(page.locator('.react-flow__node')).toHaveCount(1);

  const answer = (n: number, status: number, body: unknown) => out[n - 1].fulfill({
    status, contentType: 'application/json', body: JSON.stringify(body),
  });
  return {
    cancels,
    sent: () => out.length,
    /** Submission `n` (1-based) is admitted. */
    admit: (n: number, runId: string) => answer(n, 202, { success: true, data: { runId } }),
    refuse: (n: number, error: string) => answer(n, 402, { success: false, error }),
    /** The connection breaks: the request may have arrived. */
    lose: (n: number) => out[n - 1].abort(),
    list: (...ids: string[]) => { listed = ids.map(id => summary(id, known.get(id))); },
  };
}

/** Three runs asked for, the first admitted, the second on its way, and Stop pressed. */
async function stopABatch(editorHost: EditorHost, page: Page, [run, stop, options, more] = ['Run', 'Stop', 'Run options', 'Increase batch count']) {
  const website = await hostedEditor(editorHost, page);
  await page.getByRole('button', { name: options, exact: true }).click();
  await page.getByRole('button', { name: more, exact: true }).click();
  await page.getByRole('button', { name: more, exact: true }).click();
  await page.keyboard.press('Escape');
  await expect(button(page)).toContainText(run);
  await button(page).click();
  await expect.poll(website.sent).toBe(1);
  await website.admit(1, 'm1');
  await expect.poll(website.sent).toBe(2);
  await expect(button(page)).toContainText(stop);
  await button(page).click();
  await expect.poll(() => website.cancels).toEqual(['m1']);
  return website;
}

/** The whole message is on the card, and the card on the page. */
async function expectWholeMessage(page: Page) {
  for (const part of ['.island-peek-title', '.island-peek-line']) {
    const box = await peek(page).locator(part).evaluate(el => [el.scrollHeight, el.clientHeight, el.scrollWidth, el.clientWidth]);
    expect(box[0], `${part} is cut off below`).toBeLessThanOrEqual(box[1] + 1);
    expect(box[2], `${part} is cut off sideways`).toBeLessThanOrEqual(box[3] + 1);
  }
  await expectInside(peek(page), page.locator('body'));
}

async function picture(page: Page, name: string) {
  mkdirSync(OUT, { recursive: true });
  await settled(page);
  await page.screenshot({ path: `${OUT}${name}.png` });
}

test('the message about the stopped runs does not wait for the run that is still on its way', async ({ editorHost, page }) => {
  const website = await stopABatch(editorHost, page);
  await expect(title(page)).toContainText('1 run cancelled');
  expect(website.sent()).toBe(2);
  await website.admit(2, 'm2');
  await expect(title(page)).toContainText('2 runs cancelled');
  await expect(peek(page)).toHaveCount(1);
  await expect(button(page)).toContainText('Run');
  expect(website.cancels).toEqual(['m1', 'm2']);
  expect(website.sent()).toBe(2);
});

for (const [name, palette, language] of [
  ['light', 'light', 'en'], ['dark', 'dark', 'en'], ['light-es', 'light', 'es'], ['dark-es', 'dark', 'es'],
] as const) {
  test(`a stopped run whose answer was lost is announced, and cancelled when it turns up (${name})`, async ({ editorHost, page, context }) => {
    await context.addInitScript(([id, lang]) => {
      localStorage.setItem('bionodulo.palette', id);
      localStorage.setItem('bionodulo.language', lang);
    }, [palette, language]);
    const spanish = language === 'es';
    const website = await stopABatch(editorHost, page, spanish
      ? ['Ejecutar', 'Detener', 'Opciones de ejecución', 'Aumentar cantidad de lotes'] : undefined);
    await website.lose(2);
    await expect(title(page)).toContainText(spanish ? 'Una ejecución detenida de "RNA-seq QC" aún podría iniciarse' : 'One stopped run of "RNA-seq QC" may still start');
    await expectWholeMessage(page);
    await picture(page, `may-start-${name}`);
    expect(website.cancels).toEqual(['m1']);
    expect(website.sent()).toBe(2);

    website.list('late', 'm1');
    await page.clock.fastForward(15_001);
    await expect(title(page)).toContainText(spanish ? 'Apareció una ejecución que habías detenido' : 'A run you stopped turned up and was cancelled');
    await expectWholeMessage(page);
    await picture(page, `cancelled-${name}`);
    await expect(button(page)).toContainText(spanish ? 'Ejecutar' : 'Run');
    await page.clock.fastForward(120_001);
    expect(website.cancels).toEqual(['m1', 'late']);
    expect(website.sent()).toBe(2);
  });
}

test('the lost run is still cancelled when a newer press was refused before it turned up', async ({ editorHost, page }) => {
  const website = await stopABatch(editorHost, page);
  await website.lose(2);
  await expect(title(page)).toContainText('One stopped run of "RNA-seq QC" may still start');
  await expect(button(page)).toContainText('Run');
  await button(page).click();
  await expect.poll(website.sent).toBe(3);
  await website.refuse(3, 'Concurrent job limit reached');
  await expect(page.locator('.island')).toContainText('Concurrent job limit reached');

  website.list('late', 'm1');
  await page.clock.fastForward(15_001);
  await expect.poll(() => website.cancels).toEqual(['m1', 'late']);
  await page.clock.fastForward(120_001);
  expect(website.cancels).toEqual(['m1', 'late']);
  expect(website.sent()).toBe(3);
  await expect(button(page)).toContainText('Run');
});

test('the account panel has one link to the Integrations page', async ({ editorHost, page }) => {
  await hostedEditor(editorHost, page);
  await page.locator('nav.left-rail').getByRole('button', { name: /^Account/ }).click();
  const link = page.locator('.account-body').getByRole('link', { name: 'Integrations', exact: true });
  await expect(link).toHaveCount(1);
  await expect(link).toHaveAttribute('href', /\/dashboard\/settings$/);
  await expect(page.locator('.account-body')).not.toContainText(/API keys/i);
  await picture(page, 'account');
});
