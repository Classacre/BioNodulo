// A local tab that another window of the editor overtook says so in words:
// a lasting warning, with its two ways out, while this tab's own changes are
// no longer stored; a short line while the tab on screen only shows an older
// version. Built on the two-windows harness of localStoreTwoPages.test.tsx.
import { act, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { WorkflowRow } from '@bionodulo/contract';
import type { Workflow, WorkflowNode } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import {
  LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY, LocalWorkflowWriter, readStoredLocalWorkflows, type LocalTabs,
} from '../features/workflow/localWorkflowStore';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import i18n from '../i18n';
import { cloudConfigAtom } from '../state/appAtoms';
import {
  dismissAllNotifications, dismissNotification, getNotificationsSnapshot, type NotificationRecord,
} from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';

// The island's peek shows three lines of a message; step 10 of the live
// measurement found messages of this length unclamped at 1024 px in English
// and Spanish.
const NOTICE_MESSAGE_MAX = 120;

function node(id: string, params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params };
}

function wf(id: string, name: string, nodes: WorkflowNode[] = [node('a')]): OpenWorkflow {
  return normalizeWorkflow({ id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], outputs: {}, parameters: [] });
}

/** A record as the editor before revisions wrote it. */
function seed(workflows: Workflow[], activeIndex = 0) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex, workflows }));
}

function stored(): { workflows: Workflow[] } {
  return JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY) || '{"workflows":[]}');
}

/** A window of the editor: it opens what the record holds, like a page that loads. */
function openWindow() {
  const loaded: LocalTabs = readStoredLocalWorkflows();
  return { writer: new LocalWorkflowWriter(() => undefined, loaded, () => undefined), tabs: loaded.workflows };
}

/** What another window writing the record looks like to this one. */
function storageEvent() {
  window.dispatchEvent(new StorageEvent('storage', { key: LOCAL_WORKFLOWS_KEY }));
}

async function tick(milliseconds = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });
}

/** The notices load on first use: let that load finish, and the editor take its result. */
async function noticesLoaded() {
  await act(async () => { await import('../features/workflow/localSaveNotices'); });
  await tick();
}

async function editorWith(workflows: Workflow[], activeIndex = 0) {
  seed(workflows, activeIndex);
  const hook = renderHook(() => useWorkflow());
  await tick();
  return hook;
}

/** Another window, loaded from the same record, stores its own edit of each of `ids` in one write. */
function otherWindowStores(ids: string | readonly string[], params: Record<string, unknown>) {
  const changed = new Set(typeof ids === 'string' ? [ids] : ids);
  const other = openWindow();
  other.writer.schedule(other.tabs.map(item => (changed.has(item.id) ? { ...item, nodes: [node('a', params)] } : item)), 0);
  other.writer.flush();
  storageEvent();
}

const local = (id: string) => getNotificationsSnapshot().find(item => item.id === `local-save-${id}`);
const staleNotice = (id: string) => getNotificationsSnapshot().find(item => item.id === `local-stale-${id}`);
const localNotices = () => getNotificationsSnapshot().filter(item => item.id.startsWith('local-'));
const forTab = (id: string) => getNotificationsSnapshot().filter(item => item.id === `local-save-${id}` || item.id === `local-stale-${id}`);
const press = async (notice: NotificationRecord | undefined, index: number) => {
  await act(async () => { notice!.actions[index].onClick(notice!.id); });
};

let visibility: DocumentVisibilityState = 'visible';

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  dismissAllNotifications();
  visibility = 'visible';
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility });
});

afterEach(() => {
  vi.useRealTimers();
  delete (document as { visibilityState?: unknown }).visibilityState;
  vi.restoreAllMocks();
  dismissAllNotifications();
});

/** An editor on [Shared] (and more), with Shared on screen and in conflict: edited here after the other window stored it. */
async function inConflict(workflows: Workflow[] = [wf('w', 'Shared')]) {
  const hook = await editorWith(workflows);
  act(() => otherWindowStores('w', { by: 'the other window' }));
  act(() => hook.result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
  await tick(LOCAL_SAVE_DELAY_MS);
  await noticesLoaded();
  expect(hook.result.current.saveStateOf('w')).toBe('conflict');
  return hook;
}

describe('a local tab whose changes another window overtook', () => {
  it('N1 says so in a lasting warning with the two ways out', async () => {
    await inConflict();
    expect(forTab('w')).toHaveLength(1);
    const notice = local('w')!;
    expect(notice).toMatchObject({ tone: 'warning', duration: 0, dismissible: true, title: '“Shared” is no longer being saved' });
    expect(notice.message).toBe('Another window of the editor saved a newer version. Your changes stay in this tab but are not stored.');
    expect(String(notice.message).length).toBeLessThanOrEqual(NOTICE_MESSAGE_MAX);
    expect(notice.actions.map(action => action.label)).toEqual(['Load the other window’s version', 'Keep mine as a copy']);
    expect(notice.actions.every(action => action.dismiss)).toBe(true);
  });

  it('N2 "Load the other window’s version" in the warning takes that version, and the warning goes', async () => {
    const { result } = await inConflict();
    await press(local('w'), 0);
    await tick();
    expect(result.current.activeWorkflow.nodes[0].params).toEqual({ by: 'the other window' });
    expect(result.current.saveStateOf('w')).toBe('saved');
    expect(local('w')).toBeUndefined();
  });

  it('N3 "Keep mine as a copy" in the warning keeps both versions, both stored, and leaves no warning', async () => {
    const { result } = await inConflict();
    await press(local('w'), 1);
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(result.current.workflows.map(item => item.name)).toEqual(['Shared', 'Shared (my copy)']);
    expect(result.current.workflows[0].nodes[0].params).toEqual({ by: 'the other window' });
    expect(result.current.workflows[1].nodes[0].params).toEqual({ by: 'this window' });
    expect(stored().workflows.map(item => [item.name, item.nodes[0].params])).toEqual([
      ['Shared', { by: 'the other window' }], ['Shared (my copy)', { by: 'this window' }],
    ]);
    expect(result.current.workflows.map(item => result.current.saveStateOf(item.id))).toEqual(['saved', 'saved']);
    expect(localNotices()).toEqual([]);
  });

  it('N4 a closed warning comes back with the next edit of that tab, not with an edit of another', async () => {
    const { result } = await inConflict([wf('w', 'Shared'), wf('v', 'Other')]);
    act(() => dismissNotification('local-save-w'));
    act(() => result.current.updateWorkflow(1, { nodes: [node('v1', { edited: 'Other' })] }));
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(local('w')).toBeUndefined();
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window, again' })] }));
    await tick();
    expect(local('w')).toBeDefined();
    act(() => dismissAllNotifications());
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window, a third time' })] }));
    await tick();
    expect(local('w')).toBeDefined();
    expect(forTab('w')).toHaveLength(1);
  });

  it('N5 a closed warning comes back when its tab comes on screen again', async () => {
    const { result } = await inConflict([wf('w', 'Shared'), wf('v', 'Other')]);
    act(() => dismissNotification('local-save-w'));
    act(() => result.current.setActiveIndex(1));
    await tick();
    expect(local('w')).toBeUndefined();
    act(() => result.current.setActiveIndex(0));
    await tick();
    expect(local('w')).toBeDefined();
  });

  it('N6 the warning goes with its tab', async () => {
    const { result } = await inConflict([wf('w', 'Shared'), wf('v', 'Other')]);
    expect(local('w')).toBeDefined();
    act(() => result.current.closeTabs(['w']));
    await tick();
    expect(local('w')).toBeUndefined();
  });

  it('N9 one warning per tab in conflict, never pushed again while it is shown', async () => {
    const { result } = await editorWith([wf('a', 'Alpha'), wf('b', 'Beta'), wf('c', 'Gamma')]);
    act(() => otherWindowStores(['a', 'b', 'c'], { by: 'the other window' }));
    act(() => {
      for (const index of [0, 1, 2]) result.current.updateWorkflow(index, { nodes: [node('a', { by: 'this window' })] });
    });
    await tick(LOCAL_SAVE_DELAY_MS);
    await noticesLoaded();
    expect(localNotices().map(item => item.id).sort()).toEqual(['local-save-a', 'local-save-b', 'local-save-c']);
    const first = local('a')!.createdAt;
    for (let edit = 0; edit < 10; edit += 1) {
      act(() => result.current.updateWorkflow(0, { nodes: [node('a', { edit })] }));
      await tick(100);
    }
    expect(localNotices()).toHaveLength(3);
    expect(local('a')!.createdAt).toBe(first);
  });

  it('a renamed tab in conflict gets its warning renamed in place', async () => {
    const { result } = await inConflict();
    const first = local('w')!.createdAt;
    act(() => result.current.updateWorkflow(0, { name: 'Shared, renamed here' }));
    await tick();
    expect(local('w')!.title).toBe('“Shared, renamed here” is no longer being saved');
    expect(local('w')!.createdAt).toBe(first);
  });
});

describe('a local tab that only shows an older version', () => {
  it('N7 gets a short line while it is on screen, which loads the newer version; an edit turns it into the warning', async () => {
    const { result } = await editorWith([wf('w', 'Shared')]);
    act(() => otherWindowStores('w', { by: 'the other window' }));
    await noticesLoaded();
    expect(result.current.saveStateOf('w')).toBe('stale');
    expect(forTab('w')).toHaveLength(1);
    const line = staleNotice('w')!;
    expect(line).toMatchObject({ tone: 'info', title: '“Shared” shows an older version' });
    expect(line.duration).toBeGreaterThan(0);
    expect(line.message).toBe('Another window of the editor saved a newer one. Nothing of yours is lost.');
    expect(String(line.message).length).toBeLessThanOrEqual(NOTICE_MESSAGE_MAX);
    expect(line.actions.map(action => action.label)).toEqual(['Load the other window’s version']);
    await press(line, 0);
    await tick();
    expect(result.current.activeWorkflow.nodes[0].params).toEqual({ by: 'the other window' });
    expect(staleNotice('w')).toBeUndefined();

    act(() => otherWindowStores('w', { by: 'the other window, again' }));
    await tick();
    expect(staleNotice('w')).toBeDefined();
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    await tick();
    expect(forTab('w').map(item => item.id)).toEqual(['local-save-w']);
  });

  it('N8 ten tabs going stale at once give one line, for the tab on screen; opening another moves the line to it', async () => {
    const ids = Array.from({ length: 10 }, (_, index) => `t${index}`);
    const { result } = await editorWith(ids.map((id, index) => wf(id, `Doc ${index + 1}`)));
    act(() => otherWindowStores(ids, { by: 'the other window' }));
    await noticesLoaded();
    expect(ids.map(id => result.current.saveStateOf(id))).toEqual(ids.map(() => 'stale'));
    expect(localNotices().map(item => item.id)).toEqual(['local-stale-t0']);
    // More writes of the other window while the line is shown do not push it again.
    const first = staleNotice('t0')!.createdAt;
    await tick(1000);
    act(() => otherWindowStores(ids, { by: 'the other window, again' }));
    await tick();
    expect(staleNotice('t0')!.createdAt).toBe(first);
    act(() => result.current.setActiveIndex(3));
    await tick();
    expect(localNotices().map(item => item.id)).toEqual(['local-stale-t3']);
  });

  it('N11 a line that falls due while the page is hidden shows when the page is visible again; a conflict does not wait', async () => {
    const { result } = await editorWith([wf('w', 'Shared'), wf('v', 'Other')]);
    visibility = 'hidden';
    act(() => otherWindowStores('w', { by: 'the other window' }));
    await noticesLoaded();
    expect(result.current.saveStateOf('w')).toBe('stale');
    expect(staleNotice('w')).toBeUndefined();
    visibility = 'visible';
    act(() => { document.dispatchEvent(new Event('visibilitychange')); });
    await tick();
    expect(forTab('w').map(item => item.id)).toEqual(['local-stale-w']);

    visibility = 'hidden';
    act(() => otherWindowStores('v', { by: 'the other window' }));
    act(() => result.current.updateWorkflow(1, { nodes: [node('v1', { by: 'this window' })] }));
    await tick();
    expect(result.current.saveStateOf('v')).toBe('conflict');
    expect(local('v')).toBeDefined();
  });
});

describe('when the notices are not the editor’s to give', () => {
  it('N12 a conflict ended from the tab menu while the notices are still loading leaves no notice', async () => {
    const { result } = await editorWith([wf('w', 'Shared')]);
    act(() => {
      otherWindowStores('w', { by: 'the other window' });
      result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] });
    });
    act(() => { void result.current.loadLatest('w'); });
    await noticesLoaded();
    expect(result.current.saveStateOf('w')).toBe('saved');
    expect(forTab('w')).toEqual([]);
  });

  it('N10 a refused write shows only its own message', async () => {
    const { result } = await editorWith([wf('w', 'Shared')]);
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new DOMException('quota', 'QuotaExceededError');
    });
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    await tick(LOCAL_SAVE_DELAY_MS);
    await noticesLoaded();
    expect(result.current.saveStateOf('w')).toBe('error');
    expect(getNotificationsSnapshot().map(item => item.title)).toEqual([i18n.t('localSave.failedTitle')]);
  });
});

describe('a cloud editor', () => {
  type StoredRow = WorkflowRow & { updatedAt: string };

  /** The website's workflow routes, as far as a refused save needs them. */
  function fakeWebsite(initial: StoredRow) {
    const row = { ...initial };
    let clock = Date.parse('2026-11-19T10:00:00.000Z');
    const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const path = String(input).replace(/^\/api/, '');
      const method = (init.method || 'GET').toUpperCase();
      const body = typeof init.body === 'string' ? JSON.parse(init.body) as Record<string, unknown> : {};
      if (path === '/workflows' && method === 'GET') return reply(200, { success: true, data: [{ id: row.id, name: row.name, description: null }] });
      if (path !== `/workflows/${row.id}`) return reply(404, { success: false, error: 'Workflow not found' });
      if (method === 'GET') return reply(200, { success: true, data: row });
      if (body.expectedUpdatedAt !== undefined && body.expectedUpdatedAt !== row.updatedAt) {
        return reply(409, { success: false, error: 'Workflow changed since it was opened.' });
      }
      Object.assign(row, { name: body.name, definition: body.definition, updatedAt: new Date(clock += 1000).toISOString() });
      return reply(200, { success: true, data: row });
    });
    return { fetchMock, saveElsewhere: (name: string) => Object.assign(row, { name, updatedAt: new Date(clock += 1000).toISOString() }) };
  }

  beforeEach(() => { vi.useRealTimers(); });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('N10 shows only the cloud notice for a cloud conflict, no local one', async () => {
    const website = fakeWebsite({
      id: 'wf', name: 'Shared workflow', description: null, definition: { nodes: [], edges: [] }, updatedAt: '2026-11-19T09:00:00.000Z',
    });
    vi.stubGlobal('fetch', website.fetchMock);
    writeOpenWorkflows(['wf'], 'user-a.team-a', 'wf');
    const store = createStore();
    store.set(cloudConfigAtom, {
      editorMode: true,
      user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' },
      accountUrl: null, clerkPublishableKey: null, oauth: null,
    });
    const wrapper = ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider>;
    const { result } = renderHook(() => useWorkflow(), { wrapper });
    await waitFor(() => expect(result.current.activeWorkflow.name).toBe('Shared workflow'));
    website.saveElsewhere('Theirs');
    act(() => result.current.updateWorkflow(0, { name: 'Mine' }));
    await waitFor(() => expect(result.current.tabSaves.get('wf')?.state).toBe('conflict'), { timeout: 4000 });
    await waitFor(() => expect(getNotificationsSnapshot().map(item => item.id)).toContain('cloud-save-wf'));
    await act(async () => { await import('../features/workflow/localSaveNotices'); });
    expect(localNotices()).toEqual([]);
  });
});

// Last: it gives the editor modules of their own.
describe('when the notices cannot be loaded', () => {
  afterEach(() => {
    vi.doUnmock('../features/workflow/localSaveNotices');
    vi.resetModules();
  });

  let asked = 0;
  const savedLine = 'local-save-w';

  /** An editor of its own modules, whose notices fail to load, with w brought into conflict. */
  async function editorInConflict(tabs: Workflow[]) {
    asked = 0;
    vi.resetModules();
    vi.doMock('../features/workflow/localSaveNotices', () => {
      asked += 1;
      throw new TypeError('Failed to fetch dynamically imported module');
    });
    const { useWorkflow: freshEditor } = await import('../hooks/workflow/useWorkflow');
    const notifications = await import('../state/notifications');
    seed(tabs);
    const { result } = renderHook(() => freshEditor());
    await tick();
    const conflict = async (by: string) => {
      act(() => otherWindowStores('w', { by: `the other window, ${by}` }));
      act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by })] }));
      await tick(LOCAL_SAVE_DELAY_MS);
      expect(result.current.saveStateOf('w')).toBe('conflict');
    };
    const warned = () => notifications.getNotificationsSnapshot().some(item => item.id === savedLine);
    await conflict('first');
    expect(warned()).toBe(true);
    return { result, warned, conflict, dismissAll: notifications.dismissAllNotifications };
  }

  it('N14 its warning goes when the conflict ends', async () => {
    const { result, warned } = await editorInConflict([wf('w', 'Shared')]);
    act(() => { void result.current.loadLatest('w'); });
    await tick();
    expect(result.current.saveStateOf('w')).toBe('saved');
    expect(warned()).toBe(false);
  });

  it('N15 its warning goes when the tab is closed', async () => {
    const { result, warned } = await editorInConflict([wf('w', 'Shared'), wf('x', 'Other')]);
    act(() => { result.current.closeTabs(['w']); });
    await tick();
    expect(result.current.workflows.map(open => open.id)).toEqual(['x']);
    expect(warned()).toBe(false);
  });

  it('N16 nothing is asked for while no tab is owed a notice, and a new conflict asks again', async () => {
    const { result, warned, conflict, dismissAll } = await editorInConflict([wf('w', 'Shared')]);
    act(() => { void result.current.loadLatest('w'); });
    await tick();
    const before = asked;
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(result.current.saveStateOf('w')).toBe('saved');
    expect(asked).toBe(before);

    await conflict('second');
    expect(asked).toBeGreaterThan(before);
    expect(warned()).toBe(true);
    dismissAll();
  });

  it('N13 a tab in conflict still gets one lasting warning with its own conflict text', async () => {
    vi.resetModules();
    vi.doMock('../features/workflow/localSaveNotices', () => {
      throw new TypeError('Failed to fetch dynamically imported module');
    });
    const { useWorkflow: freshEditor } = await import('../hooks/workflow/useWorkflow');
    const notifications = await import('../state/notifications');
    const { default: freshI18n } = await import('../i18n');
    seed([wf('w', 'Shared')]);
    const { result } = renderHook(() => freshEditor());
    await tick();
    act(() => otherWindowStores('w', { by: 'the other window' }));
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(result.current.saveStateOf('w')).toBe('conflict');
    const shown = () => notifications.getNotificationsSnapshot().filter(item => item.id.startsWith('local-'));
    expect(shown()).toHaveLength(1);
    expect(shown()[0]).toMatchObject({
      id: 'local-save-w', tone: 'warning', duration: 0, title: freshI18n.t('workflowTabs.save.localConflict'), actions: [],
    });
    const first = shown()[0].createdAt;
    for (let edit = 0; edit < 3; edit += 1) {
      act(() => result.current.updateWorkflow(0, { nodes: [node('a', { edit })] }));
      await tick();
    }
    expect(shown()).toHaveLength(1);
    expect(shown()[0].createdAt).toBe(first);
    notifications.dismissAllNotifications();
  });
});
