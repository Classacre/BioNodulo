import { expect, test } from './fixtures';
import type { Page, Request } from '@playwright/test';

// The versions of a workflow, as a person uses them: found in the File menu, in
// the menu of a tab and in the session menu; saved under a name, compared,
// restored, taken back with Undo. On this computer against a stand-in of the
// app's backend, and in the hosted editor against one of the website.

const node = (id: string, position: [number, number]) => ({ id, type: 'note', position, params: { text: id } });
const workflow = {
  id: 'wf-1', version: '2.0', app: 'bionodulo', name: 'Reads', description: '',
  nodes: [node('one', [0, 0]), node('two', [400, 0]), node('three', [800, 0])], edges: [], outputs: {}, parameters: [],
};
type Definition = Record<string, unknown> & { nodes: unknown[] };
interface Version { id: string; name: string | null; automatic: boolean; savedAt: string; savedBy: string | null; nodeCount: number; edgeCount: number; definition: Definition }

/** What either server keeps, newest first. */
class Kept {
  versions: Version[] = [];
  keep(definition: Definition, name: string | null, savedBy: string | null) {
    const version = {
      id: `00000000-0000-4000-8000-00000000000${this.versions.length + 1}`, name, automatic: name === null, savedAt: new Date().toISOString(),
      savedBy, nodeCount: definition.nodes.length, edgeCount: 0, definition,
    };
    this.versions.unshift(version);
    return version;
  }
  list() { return this.versions.map(({ definition: _definition, ...version }) => version); }
}

const sheet = (page: Page) => page.getByRole('dialog', { name: 'Versions' });
const nodes = (page: Page) => page.locator('.react-flow__node');
async function openVersions(page: Page) {
  await page.getByRole('button', { name: 'Menu', exact: true }).click();
  await page.getByRole('menu', { name: 'Menu', exact: true }).getByRole('menuitem', { name: 'File', exact: true }).hover();
  await page.getByRole('menu', { name: 'File', exact: true }).getByRole('menuitem', { name: 'Versions' }).click();
  await expect(sheet(page)).toBeVisible();
}
async function remove(page: Page, id: string) {
  await page.locator(`.react-flow__node[data-id="${id}"]`).click({ position: { x: 10, y: 6 } });
  await page.keyboard.press('Delete');
  await expect(page.locator(`.react-flow__node[data-id="${id}"]`)).toHaveCount(0);
}

/** From a workflow of three notes: name it, take one out, compare, restore, undo. */
async function goThrough(page: Page) {
  await expect(nodes(page)).toHaveCount(3);
  await openVersions(page);
  await expect(sheet(page).getByText(/No versions yet/)).toBeVisible();
  await sheet(page).getByRole('button', { name: 'Save with a name' }).click();
  await page.getByLabel('Name of the version').fill('All three');
  await page.keyboard.press('Enter');
  await expect(sheet(page).locator('.version-row')).toHaveCount(1);
  await expect(sheet(page).locator('.version-row')).toContainText('All three');
  await page.keyboard.press('Escape');
  await expect(sheet(page)).toHaveCount(0);

  await remove(page, 'two');
  // From the menu of the tab, too.
  await page.getByRole('tab', { name: /^Reads/ }).click({ button: 'right' });
  await page.getByRole('menu').getByRole('menuitem', { name: 'Versions' }).click();
  await sheet(page).locator('.version-row').filter({ hasText: 'All three' }).getByRole('button', { name: 'Compare with now' }).click();
  const comparison = page.getByRole('dialog', { name: 'Changes since this version' });
  await expect(comparison.locator('.version-diff-summary')).toContainText('1 removed');
  await comparison.getByRole('button', { name: 'Restore this version' }).click();
  await expect(sheet(page)).toHaveCount(0);
  await expect(nodes(page)).toHaveCount(3);
  await page.keyboard.press('Control+z');
  await expect(nodes(page)).toHaveCount(2);
  // The state before the restore is there as well.
  await openVersions(page);
  await expect(sheet(page).locator('.version-row').first()).toContainText('2 nodes');
}

test('on this computer, without a session', async ({ editorHost, page }) => {
  const kept = new Kept();
  const one = (request: Request) => kept.versions.find(version => request.url().endsWith(version.id));
  editorHost.api({
    '/workflow_versions': (request: Request) => {
      if (request.method() === 'GET') return { versions: kept.list() };
      const body = request.postDataJSON() as { kind: string; name?: string; definition: Definition };
      // One version was just made, so a state that a save replaces is not due.
      if (body.kind === 'replaced') return { version: null, next_in: 600 };
      return { version: kept.keep(body.definition, body.name ?? null, null), next_in: 600 };
    },
    ...Object.fromEntries([1, 2, 3].map(index => [`/workflow_versions/00000000-0000-4000-8000-00000000000${index}`, one])),
  });
  editorHost.beforeLoad(p => p.addInitScript(record => {
    if (!localStorage.getItem('bionodulo.local.workflows')) localStorage.setItem('bionodulo.local.workflows', record);
  }, JSON.stringify({ version: 2, activeIndex: 0, workflows: [workflow], revisions: { 'wf-1': 'r1' } })));
  await editorHost.open();
  await goThrough(page);
  await page.keyboard.press('Escape');
  // The session menu has the entry without a session.
  await page.locator('.collab-badge').click();
  await expect(page.getByRole('menuitem', { name: 'Versions' })).toBeEnabled();
});

test('in the hosted editor', async ({ editorHost, page }) => {
  const id = '11111111-1111-4111-8111-111111111111';
  const { id: _id, name, description, ...definition } = workflow;
  const row = { id, name, description, definition: definition as Definition, updatedAt: '2026-12-26T09:00:00.000Z', version: 1 };
  const kept = new Kept();
  const refused: string[] = [];
  const envelope = (data: unknown) => ({ success: true, data });
  const saves = (request: Request) => request.postDataJSON() as { definition?: Definition; name?: string; expectedUpdatedAt?: string };
  const move = () => { row.updatedAt = new Date(Math.max(Date.now(), Date.parse(row.updatedAt) + 1)).toISOString(); };
  const atRevision = (request: Request) => {
    if (saves(request).expectedUpdatedAt !== row.updatedAt) refused.push(`${request.method()} ${request.url()}`);
  };
  editorHost.api({
    '/config': { editorMode: true, user: { id: 'u1', name: 'Ada', email: 'ada@example.com' }, team: { id: 't1', name: 'Team' }, accountUrl: null, clerkPublishableKey: null },
    '/me': { id: 'u1', name: 'Ada', email: 'ada@example.com', team: { id: 't1', name: 'Team' } },
    '/workflows': () => envelope([{ id, name: row.name, description: '', updatedAt: row.updatedAt }]),
    [`/workflows/${id}`]: (request: Request) => {
      if (request.method() === 'PUT') {
        atRevision(request);
        row.definition = saves(request).definition!;
        move();
      }
      return envelope({ ...row });
    },
    [`/workflows/${id}/versions`]: (request: Request) => {
      if (request.method() === 'GET') return envelope(kept.list());
      atRevision(request);
      return envelope(kept.keep(row.definition, saves(request).name!, 'Ada'));
    },
    ...Object.fromEntries([1, 2, 3].flatMap(index => {
      const path = `/workflows/${id}/versions/00000000-0000-4000-8000-00000000000${index}`;
      const version = () => kept.versions.find(item => path.endsWith(item.id))!;
      return [[path, () => envelope(version())], [`${path}/restore`, (request: Request) => {
        atRevision(request);
        const restored = version().definition;
        kept.keep(row.definition, null, 'Ada');
        row.definition = restored;
        move();
        return envelope({ ...row });
      }]];
    })),
  });
  await editorHost.open();
  await goThrough(page);
  await expect(sheet(page).locator('.version-row').first()).toContainText('Ada');
  // Undo is saved like any edit, on top of the revision the restore made.
  await expect.poll(() => row.definition.nodes.length).toBe(2);
  expect(refused).toEqual([]);
});
