import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ReactNode } from 'react';
import type { CloudConfig } from '../state/appAtoms';
import type { Workflow } from '../types';

// Two pages of one visitor who is not signed in share what this browser
// stores: a page that only opened a draft must not put its old copy over what
// another page made of it since.

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const SIGNED_OUT = { editorMode: true, user: null, team: null, accountUrl: null, clerkPublishableKey: 'pk', oauth: null } as CloudConfig;
const KEY = 'bionodulo.cloud.drafts.signed-out';
const ANALYSING = 'Analysing paper…';
const node = (id: string) => ({ id, type: 'fastqc', position: [0, 0], params: {} });
const held = (workflows: readonly Workflow[]) => workflows.map(wf => [wf.name, wf.nodes.length]);
const stored = () => held(JSON.parse(localStorage.getItem(KEY) ?? '[]') as Workflow[]);

/** A page of its own: a copy of every module, and the same storage. */
async function page(signIn?: Partial<CloudConfig>) {
  vi.resetModules();
  const [{ act, renderHook }, { Provider, createStore }, { useWorkflow }, { cloudConfigAtom }] = await Promise.all([
    import('@testing-library/react'), import('jotai'), import('../hooks/workflow/useWorkflow'), import('../state/appAtoms'),
  ]);
  const store = createStore();
  store.set(cloudConfigAtom, SIGNED_OUT);
  const hook = renderHook(() => useWorkflow(), { wrapper: ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider> });
  return {
    tabs: () => held(hook.result.current.workflows),
    /** Opens the tab of a paper link. */
    follow: (name: string) => act(() => { hook.result.current.addWorkflow({ id: '', version: '2.0', app: 'bionodulo', name, description: '', nodes: [], edges: [], outputs: {}, parameters: [] }); }),
    /** What the paper's analysis builds in it. */
    build: (from: string, name: string, steps: number) => act(() => {
      const index = hook.result.current.workflows.findIndex(wf => wf.name === from);
      hook.result.current.setWorkflow(index, wf => ({ ...wf, name, nodes: Array.from({ length: steps }, (_, n) => node(`n${n}`)) as Workflow['nodes'] }));
    }),
    signIn: () => act(() => store.set(cloudConfigAtom, { ...SIGNED_OUT, ...signIn } as CloudConfig)),
    leave: () => hook.unmount(),
  };
}

beforeEach(() => {
  localStorage.clear();
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => undefined)));
});
afterEach(() => { vi.unstubAllGlobals(); });

it('the workflows of two paper links that were followed at once are both kept', async () => {
  const one = await page();
  one.follow(ANALYSING);
  // The second link opens while the first paper is read, and finds its draft still empty.
  const two = await page();
  expect(two.tabs()).toContainEqual([ANALYSING, 0]);
  two.follow('Analysing another…');
  one.build(ANALYSING, 'Paper one', 3);
  two.build('Analysing another…', 'Paper two', 1);
  expect(stored()).toEqual(expect.arrayContaining([['Paper one', 3], ['Paper two', 1]]));
  expect(stored()).toHaveLength(2);

  one.leave();
  two.leave();
  const back = await page();
  expect(back.tabs()).toEqual(expect.arrayContaining([['Paper one', 3], ['Paper two', 1]]));
  back.leave();
});

it('what the person changes in a draft that was read is theirs', async () => {
  const one = await page();
  one.follow(ANALYSING);
  const two = await page();
  two.build(ANALYSING, 'Mine now', 2);
  expect(stored()).toEqual([['Mine now', 2]]);
  one.leave();
  two.leave();
});

it('the account that signs in gets the newest copy', async () => {
  const one = await page();
  one.follow(ANALYSING);
  const two = await page({ user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' } });
  one.build(ANALYSING, 'Paper one', 3);
  one.leave();
  two.signIn();
  expect(two.tabs()).toContainEqual(['Paper one', 3]);
  expect(two.tabs()).not.toContainEqual([ANALYSING, 0]);
  two.leave();
});
