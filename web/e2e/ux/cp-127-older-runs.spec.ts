import type { Page, Request } from '@playwright/test';
import { catalog, expect, test, type EditorHost } from '../fixtures';
import { toggleHistory } from '../history';
import { expectContrast, expectInside, expectTextNotClipped, look, resizeTo, VIEWPORTS } from './look';

const PKG = 'CP-127';
const STORED = 230;
const IN_MEMORY = 100;
// The 120th newest: on the first page of older runs.
const FAILED = `run-${String(STORED - 120).padStart(4, '0')}`;
const REASON = '[E::bwa_idx_load_from_disk] fail to locate the index files of the reference genome';

const start = Date.now() / 1000 - STORED * 3600;
const summaries = Array.from({ length: STORED }, (_, index) => {
  const run_id = `run-${String(index).padStart(4, '0')}`;
  return {
    run_id, status: run_id === FAILED ? 'failed' : 'completed', workflow_id: 'wf-calc',
    workflow_name: run_id === FAILED ? 'Align the reads of every sample to the reference genome' : `Calculation ${index}`,
    created_at: start + index * 3600, started_at: start + index * 3600, finished_at: start + index * 3600 + 90, client_session_id: null,
  };
}).reverse();

const failedRecord = {
  ...summaries.find(run => run.run_id === FAILED)!,
  execution_plan: ['trim_1', 'align_1', 'sort_1'], node_statuses: [], previews: {}, artifacts: { trim_1: String.raw`C:\work\runs\old\trim_1\reads.fastq` },
  run_dir: String.raw`C:\Users\researcher\BioNodulo\workspace\projects\variant-calling-2026\runs\Align_the_reads_20261001_192624_c9ff95`,
  workflow: { nodes: [] },
  result: { metadata: { nodes: {
    trim_1: { type: 'fastp', status: 'completed', started_at: 1, finished_at: 4 },
    align_1: { type: 'bwa_mem', status: 'failed', error: `Execution failed for align_1: ${REASON}` },
    sort_1: { type: 'samtools_sort', status: 'skipped_cancelled' },
  } } },
};

/** The run store of the engine: reads status, limit and offset as GET /api/runs does. */
function runStore(request: Request) {
  const query = new URL(request.url()).searchParams;
  const wanted = query.get('status')!.split(',');
  const [limit, offset] = [Number(query.get('limit')), Number(query.get('offset'))];
  const rows = summaries.filter(run => wanted.includes(run.status));
  return { runs: rows.slice(offset, offset + limit), offset, limit, has_more: rows.length > offset + limit };
}

const words = {
  en: { runs: 'History', show: 'Show older runs', first: '100 older runs added.', all: 'Every stored run is listed.', note: 'Filter and search cover only the runs listed so far.', viewLog: /View log|Show the log/ },
  es: { runs: 'Historial', show: 'Mostrar ejecuciones anteriores', first: 'Se añadieron 100 ejecuciones anteriores.', all: 'Se muestran todas las ejecuciones guardadas.', note: 'El filtro y la búsqueda solo abarcan las ejecuciones mostradas hasta ahora.', viewLog: /Ver registro|Mostrar el registro/ },
};

async function openRuns(editorHost: EditorHost, page: Page, language: 'en' | 'es') {
  editorHost.api({
    '/object_info': Object.fromEntries(['fastp', 'bwa_mem', 'samtools_sort'].filter(id => catalog[id]).map(id => [id, catalog[id]])),
    '/history': { history: summaries.slice(0, IN_MEMORY).map(run => ({ ...run, execution_plan: ['trim_1'], node_statuses: [{ node_id: 'trim_1', status: 'completed' }] })) },
    '/runs': runStore,
    [`/runs/${FAILED}`]: failedRecord,
    [`/runs/${FAILED}/logs`]: {
      finished_at: 'x', logs: [{ node_id: 'align_1', stream: 'event', level: 'error', message: `Node failed: ${REASON}`, timestamp: new Date(start * 1000).toISOString() }],
    },
  });
  if (language === 'es') await page.context().addInitScript(() => localStorage.setItem('bionodulo.language', 'es'));
  await editorHost.open();
  await toggleHistory(page);
  const panel = page.getByRole('complementary', { name: words[language].runs });
  await expect(panel.locator('.run-row')).toHaveCount(IN_MEMORY);
  return panel;
}

test('the end of the list and an old run read well in the dark palette', async ({ editorHost, page, context }) => {
  await context.addInitScript(() => localStorage.setItem('bionodulo.palette', 'dark'));
  const panel = await openRuns(editorHost, page, 'en');
  const more = panel.getByRole('button', { name: words.en.show });
  await more.click();
  await expect(panel.locator('.run-row')).toHaveCount(IN_MEMORY + 100);
  await panel.getByRole('searchbox').fill('Align the reads');
  await panel.locator('.run-row-toggle').click();
  await expect(panel.locator('.run-detail-node')).toHaveCount(3);
  await page.mouse.move(400, 60);
  await expectContrast(more, 4.5);
  await expectContrast(panel.getByText(words.en.note), 4.5);
  await expectContrast(panel.locator('.runs-older [role="status"]'), 4.5);
  await look(page, PKG, '5-dark');
});

for (const language of ['en', 'es'] as const) {
  test(`the Runs panel reaches every stored run, opens an old one and shows its log (${language})`, async ({ editorHost, page }) => {
    const say = words[language];
    const panel = await openRuns(editorHost, page, language);
    const body = panel.locator('.runs-drawer-body');
    const more = panel.getByRole('button', { name: say.show });

    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await more.scrollIntoViewIfNeeded();
      await expectInside(more, body);
      await expectTextNotClipped(more);
      // By keyboard: the button follows the last row's menu.
      await panel.locator('.run-row-more').last().focus();
      await page.keyboard.press('Tab');
      await expect(more).toBeFocused();
    }
    await look(page, PKG, `1-button-${language}`);

    await page.keyboard.press('Enter');
    await expect(panel.locator('.run-row')).toHaveCount(IN_MEMORY + 100);
    await expect(panel.locator('.runs-older')).toContainText(say.first);
    await expect(more).toBeFocused();

    // A search says what it covers, whether or not it finds anything.
    const search = panel.getByRole('searchbox');
    for (const text of ['Align the reads', 'nothing like it']) {
      await search.fill(text);
      for (const size of VIEWPORTS) {
        await resizeTo(page, size);
        await expectInside(panel.getByText(say.note), body);
      }
    }
    await look(page, PKG, `2-search-${language}`);
    await search.fill('');

    await more.click();
    await expect(panel.locator('.run-row')).toHaveCount(STORED);
    await expect(more).toHaveCount(0);
    await expect(panel.locator('.runs-older')).toContainText(say.all);
    const ids = await panel.locator('.run-row-toggle').evaluateAll(rows => rows.map(row => row.getAttribute('title')));
    expect(ids).toEqual(summaries.map(run => run.run_id));

    const old = panel.locator('.run-row').filter({ has: page.locator(`[title="${FAILED}"]`) });
    await old.locator('.run-row-toggle').click();
    await expect(old.locator('.run-detail-node')).toHaveCount(3);
    await expect(old.locator('.run-detail-reason')).toHaveText(REASON);
    for (const size of VIEWPORTS) {
      await resizeTo(page, size);
      await old.scrollIntoViewIfNeeded();
      for (const part of ['.run-row-head', '.run-detail', '.run-detail-reason', '.run-detail-folder']) {
        const [inner, outer] = [await old.locator(part).boundingBox(), await panel.boundingBox()];
        expect(inner!.x, part).toBeGreaterThanOrEqual(outer!.x);
        expect(inner!.x + inner!.width, part).toBeLessThanOrEqual(outer!.x + outer!.width);
      }
      expect(await body.evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(0);
    }
    await look(page, PKG, `3-opened-${language}`);

    await old.locator('.run-detail-failure').getByRole('button', { name: say.viewLog }).click();
    const group = page.locator(`.bottom-console [data-run-id="${FAILED}"]`);
    await expect(group).toContainText('Align the reads of every sample');
    await expect(group).toContainText('fail to locate the index files');
    await expect(group).toHaveClass(/is-selected/);
    await expect(page.locator('.bottom-console .console-outputs')).toContainText('Align_the_reads_20261001');
    await look(page, PKG, `4-log-${language}`);
  });
}
