// The hosted editor right after sign-in, while it restores the account's tabs,
// and around a change of account or team: nothing typed in that window is lost
// on a reload, a tab whose row was deleted keeps even a comment alone, and a
// change of team that React throws away before it is committed leaves the
// cloud saves working.
import { act, render, renderHook, waitFor } from '@testing-library/react';
import { Provider, createStore, useAtomValue } from 'jotai';
import { Suspense, createElement, startTransition, useLayoutEffect, type ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Comment } from '../collab/types';
import type { Workflow } from '../types';

const website = vi.hoisted(() => ({
  listCloudWorkflows: vi.fn(),
  getCloudWorkflow: vi.fn(),
  createCloudWorkflow: vi.fn(),
  saveCloudWorkflow: vi.fn(),
  submitCloudRun: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({
  ...(await importOriginal<typeof import('../api/website')>()), ...website,
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import type { WorkflowRow } from '@bionodulo/contract';
import { CloudRunSubmissionError, rowToWorkflow, WebsiteApiError, workflowDefinition } from '../api/website';
import { cloudDraftsKey, CloudSaveQueue, type CloudSaveHost } from '../features/workflow/cloudSaveQueue';
import { WorkflowDocuments, workflowDocuments } from '../features/workflow/documents';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';
import { cloudInviteSessionAtom, type CloudInviteSession } from '../auth/inviteSession';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { cloudConfigAtom } from '../state/appAtoms';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { writeOpenWorkflows } from '../state/openWorkflows';

const SCOPE = 'user-a.team-a';
const ACCOUNT_DRAFTS = cloudDraftsKey(SCOPE)!;

function workflow(id: string, name: string, nodeIds: string[] = []): OpenWorkflow {
  return normalizeWorkflow({
    id, version: '2.0', app: 'bionodulo', name, description: '',
    nodes: nodeIds.map(nodeId => ({ id: nodeId, type: 'bwa_mem', position: [0, 0], params: {} })),
    edges: [], outputs: {}, parameters: [],
  });
}

function comment(text: string): Comment {
  return {
    id: 'c1', workflow_id: 'wf', node_id: null, user_id: 'user-a', user_name: 'A', user_color: '#336699',
    content: text, parent_id: null, resolved: false, created_at: '2026-11-26T10:00:00Z', updated_at: '2026-11-26T10:00:00Z', replies: [],
  };
}

/**
 * The website's workflow rows as the editor uses them: listing (which can be
 * held, as a slow answer right after sign-in), reading, creating under a
 * creation key, and saving, which a deleted row answers with 404.
 */
function fakeWebsite(initial: OpenWorkflow | null) {
  let clock = Date.parse('2026-11-26T10:00:00.000Z');
  const tick = () => new Date(clock += 1000).toISOString();
  const stored = (wf: Workflow, id: string): WorkflowRow => ({
    id, name: (wf.name || 'Untitled').trim(), description: wf.description?.trim() || null,
    definition: JSON.parse(JSON.stringify(workflowDefinition(wf))) as WorkflowRow['definition'], updatedAt: tick(),
  });
  const rows = new Map<string, WorkflowRow>();
  if (initial) rows.set(initial.id, stored(initial, initial.id));
  const createdBy = new Map<string, string>();
  let listHeld: Promise<void> | null = null;
  website.listCloudWorkflows.mockImplementation(async () => {
    if (listHeld) await listHeld;
    return [...rows.values()].map(row => ({ id: row.id, name: row.name, description: row.description }));
  });
  website.getCloudWorkflow.mockImplementation(async (id: string) => {
    const row = rows.get(id);
    if (!row) throw new WebsiteApiError('Workflow not found', 404);
    return rowToWorkflow(structuredClone(row));
  });
  website.createCloudWorkflow.mockImplementation(async (name: string, options: { clientRequestId: string; workflow: Workflow }) => {
    let id = createdBy.get(options.clientRequestId);
    if (!id) {
      id = `row-${createdBy.size + 1}`;
      createdBy.set(options.clientRequestId, id);
      rows.set(id, stored({ ...options.workflow, name }, id));
    }
    return rowToWorkflow(structuredClone(rows.get(id)!));
  });
  website.saveCloudWorkflow.mockImplementation(async (wf: Workflow) => {
    const row = rows.get(wf.id!);
    if (!row) throw new WebsiteApiError('Workflow not found', 404);
    rows.set(row.id, stored(wf, row.id));
    return structuredClone(rows.get(row.id)!);
  });
  website.submitCloudRun.mockImplementation(async (id: string) => {
    if (!rows.has(id)) throw new CloudRunSubmissionError('Workflow not found', false, id, 404);
    return { runId: 'run-1' };
  });
  return {
    rows: () => [...rows.values()],
    deleteRow(id: string) { rows.delete(id); },
    /** The team's list is answered only when the returned function is called. */
    holdList() {
      let release!: () => void;
      listHeld = new Promise(resolve => { release = resolve; });
      return () => { listHeld = null; release(); };
    },
  };
}

const signedOut = {
  editorMode: true, user: null, team: null,
  accountUrl: null, clerkPublishableKey: null, oauth: null,
};
const accountA = { user: { id: 'user-a', name: 'A', email: 'a@example.test' }, team: { id: 'team-a', name: 'A' } };

function editorStore(signedIn: boolean) {
  const store = createStore();
  store.set(cloudConfigAtom, signedIn ? { ...signedOut, ...accountA } : signedOut);
  const wrapper = ({ children }: { children: ReactNode }) => createElement(Provider, { store }, children);
  return { store, wrapper };
}

const storedDrafts = () => (JSON.parse(localStorage.getItem(ACCOUNT_DRAFTS) || '[]') as Workflow[])
  .map(wf => [wf.name, wf.description, wf.nodes.length]);

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  dismissAllNotifications();
});
afterEach(() => {
  vi.useRealTimers();
  dismissAllNotifications();
});

describe('edits made while the account\'s tabs are restored after sign-in', () => {
  const typed = {
    description: 'typed while the tabs were restored',
    nodes: [{ id: 'n1', type: 'bwa_mem', position: [0, 0] as [number, number], params: {} }],
  };

  it('are stored at once, so a reload before the restore answers loses none of them', async () => {
    const site = fakeWebsite(workflow('shared', 'Shared workflow', ['a']));
    writeOpenWorkflows(['shared'], SCOPE, 'shared');
    const { store, wrapper } = editorStore(false);
    const first = renderHook(() => useWorkflow(), { wrapper });
    act(() => first.result.current.updateWorkflow(0, { name: 'Made while signed out' }));
    const answerList = site.holdList();
    act(() => store.set(cloudConfigAtom, { ...signedOut, ...accountA }));
    expect(first.result.current.cloudRestored).toBe(false);
    act(() => first.result.current.updateWorkflow(0, typed));
    expect(storedDrafts()).toEqual([['Made while signed out', 'typed while the tabs were restored', 1]]);
    // The page is reloaded before the account's list came back; the next page's list answers.
    first.unmount();
    answerList();

    const second = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(second.result.current.cloudRestored).toBe(true));
    const draft = second.result.current.workflows.find(wf => wf.name === 'Made while signed out')!;
    expect([draft.description, draft.nodes.length]).toEqual(['typed while the tabs were restored', 1]);
    await waitFor(() => expect(site.rows().map(row => row.name).sort()).toEqual(['Made while signed out', 'Shared workflow']));
    expect(website.createCloudWorkflow).toHaveBeenCalledOnce();
  });

  it('in the blank tab the editor starts with are stored next to the drafts already stored, with their creation keys', async () => {
    const earlier = { ...workflow('earlier', 'Unsaved from last visit', ['e']), cloudRequestId: '123e4567-e89b-42d3-a456-426614174000' };
    localStorage.setItem(ACCOUNT_DRAFTS, JSON.stringify([earlier]));
    const site = fakeWebsite(workflow('shared', 'Shared workflow', ['a']));
    writeOpenWorkflows(['shared'], SCOPE, 'shared');
    const answerList = site.holdList();
    const first = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    act(() => first.result.current.updateWorkflow(0, { name: 'Started before the tabs came', ...typed }));
    const drafts = JSON.parse(localStorage.getItem(ACCOUNT_DRAFTS)!) as Workflow[];
    expect(drafts.map(wf => wf.name)).toEqual(['Unsaved from last visit', 'Started before the tabs came']);
    expect(drafts[0].cloudRequestId).toBe(earlier.cloudRequestId);
    first.unmount();
    answerList();

    const second = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(second.result.current.cloudRestored).toBe(true));
    expect(second.result.current.workflows.map(wf => wf.name).sort())
      .toEqual(['Shared workflow', 'Started before the tabs came', 'Unsaved from last visit']);
    await waitFor(() => expect(website.createCloudWorkflow).toHaveBeenCalledTimes(2));
    expect(website.createCloudWorkflow.mock.calls.find(call => call[1].workflow.name === 'Unsaved from last visit')![1].clientRequestId)
      .toBe(earlier.cloudRequestId);
  });

  it('do not store a tab that was closed meanwhile', async () => {
    const site = fakeWebsite(null);
    const { store, wrapper } = editorStore(false);
    const { result } = renderHook(() => useWorkflow(), { wrapper });
    act(() => result.current.updateWorkflow(0, { name: 'Made while signed out' }));
    const answerList = site.holdList();
    act(() => store.set(cloudConfigAtom, { ...signedOut, ...accountA }));
    act(() => result.current.addWorkflow(workflow('typed', 'Typed during the restore', ['t'])));
    act(() => result.current.closeTabs([result.current.workflows[0].id]));
    act(() => result.current.updateWorkflow(0, { description: 'still typing' }));
    expect(storedDrafts().map(([name]) => name)).toEqual(['Typed during the restore']);
    await act(async () => { answerList(); });
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Typed during the restore']);
  });
});

describe('a row that is open already when the restore answers', () => {
  it('keeps what its tab holds instead of the row as the restore read it', async () => {
    const site = fakeWebsite(workflow('wf', 'Team workflow', ['a']));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const answerList = site.holdList();
    const { result } = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await act(async () => { await result.current.openCloudWorkflow('wf'); });
    act(() => result.current.updateWorkflow(result.current.activeIndex, { name: 'Edited while the tabs were restored' }));
    await act(async () => { answerList(); });
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Edited while the tabs were restored']);
    await waitFor(() => expect(site.rows()[0].name).toBe('Edited while the tabs were restored'), { timeout: 4000 });
  });

  it('keeps the unsaved edit of a session that left before its restore finished and came back', async () => {
    const site = fakeWebsite(workflow('wf', 'Team workflow', ['a']));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const { store, wrapper } = editorStore(true);
    const answerList = site.holdList();
    const { result } = renderHook(() => useWorkflow(), { wrapper });
    await act(async () => { await result.current.openCloudWorkflow('wf'); });
    act(() => result.current.updateWorkflow(result.current.activeIndex, { name: 'Unsaved when the team changed' }));
    const teamA = store.get(cloudConfigAtom)!;
    act(() => store.set(cloudConfigAtom, { ...teamA, team: { id: 'team-b', name: 'B' } }));
    act(() => store.set(cloudConfigAtom, teamA));
    expect(result.current.cloudRestored).toBe(false);
    await act(async () => { answerList(); });
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Unsaved when the team changed']);
    // It waits for a retry, as what a session leaves unsaved does.
    expect(result.current.saveStateOf('wf')).toBe('error');
    expect(site.rows()[0].name).toBe('Team workflow');
  });
});

describe('a tab whose row a teammate deleted', () => {
  it('is kept over a reload when it holds nothing but a comment', async () => {
    const site = fakeWebsite(workflow('wf', 'Untitled'));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const first = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(first.result.current.activeWorkflow.id).toBe('wf'));
    site.deleteRow('wf');
    act(() => first.result.current.updateWorkflow(0, { comments: [comment('check the adapters first')] }));
    await waitFor(() => expect(first.result.current.saveStateOf('wf')).toBe('gone'), { timeout: 4000 });
    expect((JSON.parse(localStorage.getItem(ACCOUNT_DRAFTS) || '[]') as Workflow[]).map(wf => wf.comments?.[0]?.content))
      .toEqual(['check the adapters first']);
    first.unmount();

    const second = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(second.result.current.cloudRestored).toBe(true));
    expect(second.result.current.workflows.map(wf => wf.comments?.map(item => item.content))).toEqual([['check the adapters first']]);
  });

  it('is kept over a reload when it holds nothing but an environment', async () => {
    const site = fakeWebsite(workflow('wf', 'Untitled'));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const first = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(first.result.current.activeWorkflow.id).toBe('wf'));
    site.deleteRow('wf');
    act(() => first.result.current.updateWorkflow(0, { environment: { channels: ['bioconda'] } }));
    await waitFor(() => expect(first.result.current.saveStateOf('wf')).toBe('gone'), { timeout: 4000 });
    first.unmount();

    const second = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(second.result.current.cloudRestored).toBe(true));
    expect(second.result.current.workflows.map(wf => wf.environment)).toEqual([{ channels: ['bioconda'] }]);
  });
});

describe('a deleted workflow whose copy cannot be stored in this browser', () => {
  it('never shows the plain "could not be saved" state in between', async () => {
    vi.useFakeTimers();
    const site = fakeWebsite(workflow('wf', 'Loaded', ['a']));
    const host: CloudSaveHost = {
      documents: new WorkflowDocuments(), isMounted: () => true, currentScope: () => SCOPE, setRequestId: vi.fn(), onCreated: vi.fn(),
    };
    const queue = new CloudSaveQueue(SCOPE, { expectedUserId: 'user-a', expectedTeamId: 'team-a' }, host);
    const loaded = workflow('wf', 'Loaded', ['a']);
    queue.trackServerRow(loaded);
    site.deleteRow('wf');
    const mine = { ...loaded, name: 'Mine' };
    queue.sync([mine], true);
    await vi.advanceTimersByTimeAsync(5000);
    expect(queue.getStates().wf).toMatchObject({ phase: 'error', gone: true });
    const seen: unknown[] = [];
    queue.subscribe(() => seen.push(queue.getStates().wf));
    const realSet = Storage.prototype.setItem;
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === ACCOUNT_DRAFTS) throw new DOMException('quota', 'QuotaExceededError');
      return realSet.call(this, key, value);
    });
    // Save mine as a copy.
    queue.retry(mine);
    queue.sync([mine], true);
    vi.restoreAllMocks();
    expect(seen.every(state => (state as { gone?: boolean } | undefined)?.gone === true)).toBe(true);
    expect(queue.getStates().wf).toMatchObject({ phase: 'error', gone: true });
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
  });
});

describe('a run of a clean tab whose row a teammate deleted', () => {
  it('says that the workflow was deleted, and the tab offers to save it as a copy', async () => {
    const site = fakeWebsite(workflow('wf', 'Team workflow', ['a']));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const { result } = renderHook(() => useWorkflow(), { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(result.current.activeWorkflow.id).toBe('wf'));
    expect(result.current.saveStateOf('wf')).toBe('saved');
    site.deleteRow('wf');
    let refusal: unknown;
    await act(async () => { await result.current.submitRun(result.current.activeWorkflow).catch(err => { refusal = err; }); });
    expect((refusal as Error).message).toBe('This workflow was deleted from the cloud, so it cannot run. Save yours as a copy to run it.');
    await waitFor(() => expect(result.current.saveStateOf('wf')).toBe('gone'));
    expect(getNotificationsSnapshot().find(notice => notice.id === 'cloud-save-wf')?.actions.map(action => action.label))
      .toEqual(['Save mine as a copy']);
  });
});

describe('the workflow a signed-in share-link guest follows', () => {
  it('has a tab of its own that is never made a row or a draft of the guest\'s own team', async () => {
    fakeWebsite(null);
    const { store, wrapper } = editorStore(true);
    const invite: CloudInviteSession = {
      workflowId: 'shared-by-another-team', member: false, role: 'editor', identity: { name: 'Guest', kind: 'guest' },
      room: 'room', roomToken: 'token', roomHost: null, roomExpiresAt: null, renewalToken: null, rowRevision: null, name: 'Guest',
    };
    store.set(cloudInviteSessionAtom, invite);
    const { result } = renderHook(() => useWorkflow(), { wrapper });
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    // The join puts the shared workflow into the blank tab on screen, under the room's id.
    act(() => result.current.updateWorkflow(0, { ...workflow('shared-by-another-team', 'Their workflow', ['a']) }));
    act(() => result.current.updateWorkflow(0, { description: 'edited in the room' }));
    await new Promise(resolve => setTimeout(resolve, 1500));
    expect(website.createCloudWorkflow).not.toHaveBeenCalled();
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    expect(result.current.activeWorkflow.id).toBe('shared-by-another-team');
    expect(result.current.saveStateOf('shared-by-another-team')).toBe('saved');
    expect(localStorage.getItem(ACCOUNT_DRAFTS) ?? '[]').toBe('[]');
    // The guest's own work in another tab is saved as usual.
    act(() => { result.current.addWorkflow(workflow('mine', 'My own workflow', ['m'])); });
    await waitFor(() => expect(website.createCloudWorkflow).toHaveBeenCalledOnce());
    expect(website.createCloudWorkflow.mock.calls[0][1].workflow.name).toBe('My own workflow');
  });
});

describe('the workflow a share-link guest follows, when the guest signs in', () => {
  it('stays open as the room\'s tab, next to the guest\'s own work, and is not made the account\'s row or draft', async () => {
    fakeWebsite(null);
    const { store, wrapper } = editorStore(false);
    const invite: CloudInviteSession = {
      workflowId: 'shared-by-another-team', member: false, role: 'editor', identity: { name: 'Guest', kind: 'guest' },
      room: 'room', roomToken: 'token', roomHost: null, roomExpiresAt: null, renewalToken: null, rowRevision: null, name: 'Guest',
    };
    store.set(cloudInviteSessionAtom, invite);
    const { result } = renderHook(() => useWorkflow(), { wrapper });
    // The join filled the blank tab with the room's workflow; the guest made a workflow of their own next to it.
    act(() => result.current.updateWorkflow(0, { ...workflow('shared-by-another-team', 'Their workflow', ['a']) }));
    act(() => { result.current.addWorkflow(workflow('mine', 'Made while signed out', ['m'])); });
    act(() => store.set(cloudConfigAtom, { ...signedOut, ...accountA }));
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.workflows.map(wf => wf.name)).toEqual(['Made while signed out', 'Their workflow']);
    await waitFor(() => expect(website.createCloudWorkflow).toHaveBeenCalledOnce());
    expect(website.createCloudWorkflow.mock.calls[0][1].workflow.name).toBe('Made while signed out');
    expect(result.current.workflows.find(wf => wf.name === 'Their workflow')!.id).toBe('shared-by-another-team');
    expect(storedDrafts().map(([name]) => name)).not.toContain('Their workflow');
  });
});

describe('an assistant change applied to a hosted tab', () => {
  it('is one undo step, and what the undo brings back is saved to the row', async () => {
    const site = fakeWebsite(workflow('wf', 'Team workflow', ['qc']));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const { result } = renderHook(() => {
      const tabs = useWorkflow();
      // App's history: undo and redo hand their state to the tab.
      const history = useOwnedWorkflowHistory({
        owner: 'team-a', documentId: tabs.activeWorkflow.id, workflow: tabs.activeWorkflow, getViewport: () => undefined,
        apply: value => tabs.updateWorkflow(tabs.activeIndex, {
          nodes: value.nodes, edges: value.edges, parameters: value.parameters,
        }),
      });
      return { ...tabs, history };
    }, { wrapper: editorStore(true).wrapper });
    await waitFor(() => expect(result.current.activeWorkflow.id).toBe('wf'));
    const rowNodes = () => (site.rows()[0].definition.nodes as Array<{ id: string }>).map(item => item.id);
    // App.handleApplyWorkflow.
    act(() => {
      workflowDocuments.contentReplaced('wf');
      result.current.setWorkflow(result.current.activeIndex, wf => ({ ...wf, nodes: [...wf.nodes, workflow('x', 'x', ['trim']).nodes[0]] }));
    });
    await waitFor(() => expect(rowNodes()).toEqual(['qc', 'trim']), { timeout: 4000 });
    act(() => result.current.history.undo());
    expect(result.current.activeWorkflow.nodes.map(item => item.id)).toEqual(['qc']);
    await waitFor(() => expect(rowNodes()).toEqual(['qc']), { timeout: 4000 });
    await waitFor(() => expect(result.current.saveStateOf('wf')).toBe('saved'));
    act(() => result.current.history.undo());
    expect(result.current.activeWorkflow.nodes.map(item => item.id)).toEqual(['qc']);
    act(() => result.current.history.redo());
    expect(result.current.activeWorkflow.nodes.map(item => item.id)).toEqual(['qc', 'trim']);
  });
});

describe('a change of team that is never committed', () => {
  it('leaves the cloud saves of the account working once it is undone', async () => {
    fakeWebsite(workflow('wf', 'Team A workflow', ['a']));
    writeOpenWorkflows(['wf'], SCOPE, 'wf');
    const { store } = editorStore(true);
    const editor: { current: ReturnType<typeof useWorkflow> | null } = { current: null };
    const never = new Promise<never>(() => undefined);
    // What was committed: a render that is thrown away never reaches the screen.
    function Editor() {
      const workflow = useWorkflow();
      useLayoutEffect(() => { editor.current = workflow; });
      return null;
    }
    // Something else on the page waits for data of team B: React keeps the
    // committed screen and the render for team B is never committed.
    function WaitsForTeamB() {
      const config = useAtomValue(cloudConfigAtom);
      if (config?.team?.id === 'team-b') throw never;
      return null;
    }
    render(createElement(Provider, { store }, createElement(Editor), createElement(Suspense, { fallback: null }, createElement(WaitsForTeamB))));
    await waitFor(() => expect(editor.current?.cloudRestored).toBe(true));

    await act(async () => {
      startTransition(() => store.set(cloudConfigAtom, { ...signedOut, ...accountA, team: { id: 'team-b', name: 'B' } }));
    });
    expect(editor.current!.activeWorkflow.name).toBe('Team A workflow');
    act(() => store.set(cloudConfigAtom, { ...signedOut, ...accountA }));
    await act(async () => { await Promise.resolve(); });

    act(() => editor.current!.updateWorkflow(0, { name: 'Edited after the switch was undone' }));
    await waitFor(() => expect(website.saveCloudWorkflow).toHaveBeenCalled(), { timeout: 4000 });
    expect(website.saveCloudWorkflow.mock.calls.at(-1)![0].name).toBe('Edited after the switch was undone');
    await waitFor(() => expect(editor.current!.saveStateOf('wf')).toBe('saved'));
  });

  it('keeps a queue from acting while the editor is at another scope, and lets it act again when the editor comes back', async () => {
    vi.useFakeTimers();
    fakeWebsite(workflow('wf', 'Loaded', ['a']));
    let current: string | null = SCOPE;
    const host: CloudSaveHost = {
      documents: new WorkflowDocuments(), isMounted: () => true, currentScope: () => current,
      setRequestId: vi.fn(), onCreated: vi.fn(),
    };
    const queue = new CloudSaveQueue(SCOPE, { expectedUserId: 'user-a', expectedTeamId: 'team-a' }, host);
    const loaded = workflow('wf', 'Loaded', ['a']);
    queue.trackServerRow(loaded);
    current = 'user-a.team-b';
    queue.sync([{ ...loaded, name: 'while away' }], true);
    await vi.advanceTimersByTimeAsync(5000);
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    current = SCOPE;
    queue.sync([{ ...loaded, name: 'back' }], true);
    await vi.advanceTimersByTimeAsync(5000);
    expect(website.saveCloudWorkflow.mock.calls.map(call => call[0].name)).toEqual(['back']);
  });
});
