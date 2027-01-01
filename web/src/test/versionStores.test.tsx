// Versions of a workflow of the desktop app: kept by the app's own backend, or
// by the host of a session. The API client is the real one; the tests answer
// for the backend and read where each request goes.
import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setCollabHost } from '../api/remoteBase';
import { setCommandContext, type CommandContext } from '../commands/context';
import { forgetWhatIsDue, keepReplaced } from '../features/versions/keepReplaced';
import { versionsOf, type VersionStore } from '../features/versions/versionStores';
import { foreignContent } from '../features/runs/foreignContent';
import { LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY, type Replaced } from '../features/workflow/localWorkflowStore';
import { normalizeWorkflow } from '../features/workflow/openWorkflow';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { authUserAtom, cloudConfigAtom } from '../state/appAtoms';
import { collabRoom, collabRoomIdAtom, collabSessionAtom, IDLE_COLLAB_SESSION, type CollabRoomSync } from '../state/collabSession';
import type { Workflow, WorkflowNode } from '../types';
import '../i18n';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

const store = getDefaultStore();
const node = (id: string, v = '1'): WorkflowNode => ({ id, type: 'fastqc', position: [0, 0], params: { v } });
const document = (...nodes: WorkflowNode[]) => ({ nodes, edges: [], parameters: [] });

interface Sent { method: string; url: string; body: Record<string, unknown> | null }
let sent: Sent[] = [];
let answers: Array<(request: Sent) => { status?: number; body?: unknown } | undefined> = [];
/** What the backend answers to a request that starts like this. */
const on = (method: string, start: string, body: unknown, status = 200) => {
  answers.unshift(request => (request.method === method && request.url.includes(start) ? { status, body } : undefined));
};
const requests = () => sent.filter(request => request.url.includes('version')).map(({ method, url }) => `${method} ${url}`);
/** What the audit log of this computer is told besides the edits. */
const logged = () => sent.filter(request => request.url.endsWith('/workflow_audit') && request.body?.action !== 'update')
  .map(({ body }) => [body!.workflow_id, body!.action, body!.person]);
const bodies = () => sent.filter(request => request.url.includes('version') && request.body).map(request => request.body!);

beforeEach(() => {
  sent = [];
  answers = [];
  localStorage.clear();
  forgetWhatIsDue();
  store.set(cloudConfigAtom, { editorMode: false } as never);
  store.set(authUserAtom, null);
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    const request: Sent = { method: init.method ?? 'GET', url: String(input), body: init.body ? JSON.parse(String(init.body)) : null };
    sent.push(request);
    const answer = answers.map(give => give(request)).find(Boolean) ?? { body: {} };
    return new Response(answer.status === 204 ? null : JSON.stringify(answer.body), { status: answer.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(async () => {
  // A write of one test is not logged in the next.
  await vi.dynamicImportSettled();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setCommandContext(null);
  setCollabHost(null);
  collabRoom.current = null;
  store.set(collabRoomIdAtom, null);
  foreignContent.clear('wf');
});

/** The editor's tabs and undo steps, wired as App wires them for the dialog. */
function openEditor(...nodes: WorkflowNode[]) {
  const stored = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Mine', description: '', nodes, edges: [], outputs: {}, parameters: [] };
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 2, savedAt: '2026-12-26T09:00:00.000Z', activeIndex: 0, workflows: [stored], revisions: { wf: 'r1' } }));
  const { result } = renderHook(() => {
    const tabs = useWorkflow();
    const history = useOwnedWorkflowHistory({
      owner: 'owner', documentId: tabs.activeWorkflow.id!, workflow: tabs.activeWorkflow, getViewport: () => undefined,
      apply: state => tabs.editWorkflow(tabs.activeIndex, { nodes: state.nodes, edges: state.edges, parameters: state.parameters }),
    });
    const services = {
      getActiveWorkflow: () => tabs.activeWorkflow, cloudRows: () => tabs.cloudRows,
      replaceOpenWorkflow: (next: Workflow) => tabs.updateWorkflow(tabs.activeIndex, next),
    };
    setCommandContext({ activeWorkflowId: 'wf', canvas: null, services } as unknown as CommandContext);
    return { ...tabs, history };
  });
  const edit = (v: string) => act(() => {
    const patch = { nodes: result.current.activeWorkflow.nodes.map(item => ({ ...item, params: { v } })) };
    result.current.history.queuePatch(patch);
    result.current.editWorkflow(0, patch);
    result.current.history.pushHistory();
  });
  return { editor: result, edit, values: () => result.current.activeWorkflow.nodes.map(item => `${item.id}=${String(item.params.v)}`) };
}
const own = (): VersionStore => {
  const kept = versionsOf('wf');
  if (!kept.store) throw new Error(kept.why);
  return kept.store;
};

describe('a workflow on this computer', () => {
  it('is kept as it is on screen before a restore, and the restore is one Undo', async () => {
    const { editor, edit, values } = openEditor(node('a'));
    edit('edited');
    on('GET', '/v1', { id: 'v1', definition: document(node('a', 'old'), node('b', 'old')) });
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });

    let changed: boolean | undefined;
    await act(async () => { changed = await own().restore('v1'); });
    expect(changed).toBe(true);
    expect(requests().slice(0, 2)).toEqual(['GET /api/workflow_versions/v1', 'POST /api/workflow_versions']);
    expect(bodies()[0]).toMatchObject({
      workflow_id: 'wf', kind: 'before_restore', saved_at: '2026-12-26T09:00:00.000Z', saved_by: '',
      definition: { id: 'wf', name: 'Mine', nodes: [{ id: 'a', params: { v: 'edited' } }] },
    });
    expect(values()).toEqual(['a=old', 'b=old']);
    expect(logged()).toEqual([['wf', 'version_restore', '']]);
    // Whoever made it: a queue mode waits for a press of Run.
    expect(foreignContent.has('wf')).toBe(true);

    act(() => { editor.current.history.undo(); });
    expect(values()).toEqual(['a=edited']);
    act(() => { editor.current.history.undo(); });
    expect(values()).toEqual(['a=1']);
    act(() => { editor.current.history.redo(); editor.current.history.redo(); });
    expect(values()).toEqual(['a=old', 'b=old']);
  });

  it('logs a restore once, with what it changed, apart from the edits before and after it', async () => {
    vi.useFakeTimers();
    const { edit } = openEditor(node('a'));
    edit('edited');
    on('GET', '/v1', { id: 'v1', definition: document(node('b', 'old')) });
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });
    const settle = async () => {
      await act(async () => { await vi.advanceTimersByTimeAsync(LOCAL_SAVE_DELAY_MS); });
      await vi.dynamicImportSettled();
      await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    };
    await act(async () => { await own().restore('v1'); });
    await settle();
    edit('later');
    await settle();
    const names = (list: Array<{ id: string }>) => list.map(({ id }) => id).join();
    const entries = sent.filter(request => request.url.endsWith('/workflow_audit')).map(({ body }) => {
      const { added, removed, changed } = body!.changes as Record<'added' | 'removed' | 'changed', Array<{ id: string }>>;
      return `${String(body!.action)} +${names(added)} -${names(removed)} ~${names(changed)}`;
    });
    expect(entries).toEqual(['update + - ~a', 'version_restore +b -a ~', 'update + - ~b']);
  });

  it('does not hold a restore up for an entry that does not get written', async () => {
    vi.useFakeTimers();
    const { edit, values } = openEditor(node('a'));
    edit('edited');
    on('GET', '/v1', { id: 'v1', definition: document(node('b', 'old')) });
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });
    const answer = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation((input, init) => (
      String(init?.body).includes('"action":"update"') ? new Promise(() => undefined) : answer(input, init)));
    let restored = false;
    act(() => { void own().restore('v1').then(() => { restored = true; }); });
    await vi.dynamicImportSettled();
    await act(async () => { await vi.advanceTimersByTimeAsync(0); });
    // The workflow is there at once; only the log waits.
    expect([values(), restored, logged()]).toEqual([['b=old'], false, []]);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect([restored, logged()]).toEqual([true, [['wf', 'version_restore', '']]]);
  });

  it('stays as it is when its present state could not be kept', async () => {
    const { values } = openEditor(node('a'));
    on('GET', '/v1', { id: 'v1', definition: document(node('b')) });
    on('POST', 'workflow_versions', { detail: 'disk full' }, 500);
    await act(async () => { await expect(own().restore('v1')).rejects.toMatchObject({ status: 500 }); });
    expect(values()).toEqual(['a=1']);
    expect(logged()).toEqual([]);
  });

  it('is not touched, and nothing is kept, for a version that holds just that', async () => {
    const { editor } = openEditor(node('a'));
    on('GET', '/v1', { id: 'v1', definition: { ...document(node('a')), name: 'Another name', comments: [{ id: 'c' }] } });
    await act(async () => { expect(await own().restore('v1')).toBe(false); });
    expect(requests()).toEqual(['GET /api/workflow_versions/v1']);
    expect(editor.current.history.canUndo()).toBe(false);
  });

  it('goes to the open room when it is restored in a session of one\'s own', async () => {
    openEditor(node('a'));
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => true } as unknown as CollabRoomSync;
    store.set(collabRoomIdAtom, 'wf');
    on('GET', '/v1', { id: 'v1', definition: document(node('b')) });
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });
    await act(async () => { await own().restore('v1'); });
    expect(replaceWorkflow).toHaveBeenCalledOnce();
    expect(replaceWorkflow.mock.calls[0][0]).toMatchObject({ id: 'wf', name: 'Mine', nodes: [{ id: 'b' }] });
    // The room of another workflow is none of its business.
    store.set(collabRoomIdAtom, 'other');
    on('GET', '/v2', { id: 'v2', definition: document(node('c')) });
    await act(async () => { await own().restore('v2'); });
    expect(replaceWorkflow).toHaveBeenCalledOnce();
  });

  it('is listed, named, renamed and deleted under its id, with the name of who is signed in', async () => {
    openEditor(node('a'));
    store.set(authUserAtom, { id: 'u', name: 'Ada', color: '#111' });
    on('GET', 'workflow_versions?', { versions: [{ id: 'v1' }] });
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });
    on('DELETE', '/v1', null, 204);
    expect(await own().list()).toEqual([{ id: 'v1' }]);
    await own().save('Before the review');
    await own().rename('v1', 'Another word');
    await own().remove('v1');
    expect(requests()).toEqual([
      'GET /api/workflow_versions?workflow_id=wf', 'POST /api/workflow_versions', 'PUT /api/workflow_versions/v1', 'DELETE /api/workflow_versions/v1',
    ]);
    expect(bodies()).toEqual([
      expect.objectContaining({ kind: 'named', name: 'Before the review', saved_by: 'Ada' }), { name: 'Another word' },
    ]);
    expect(logged()).toEqual([['wf', 'version_save', 'Ada'], ['wf', 'version_delete', 'Ada']]);
  });

  it('says what a refusal means', async () => {
    openEditor(node('a'));
    on('GET', '/v1', { detail: 'Version not found' }, 404);
    await expect(own().restore('v1')).rejects.toMatchObject({ reason: 'gone' });
    on('POST', 'workflow_versions', { detail: 'at most 100' }, 422);
    await expect(own().save('One more')).rejects.toMatchObject({ reason: 'names' });
  });
});

describe('a workflow joined at somebody else\'s', () => {
  const host = { base: 'https://anyone.trycloudflare.com', guest: { token: 'GUEST', user: { id: 'g', name: 'Grace', color: '#123456' } } };

  it('has the versions of its room, from the host, which keeps the room as it is before a restore', async () => {
    const { values } = openEditor(node('a'));
    setCollabHost(host, 'wf');
    const room = `${host.base}/api/collab`;
    on('GET', '/versions', { versions: [{
      id: 'v1', name: null, auto_save: true, user_name: '', node_count: 2, edge_count: 1, created_at: '2026-12-26T09:00:00+00:00', workflow_id: 'wf', user_id: '',
    }] });
    on('POST', '/restore', { snapshot: { nodes: { b: node('b') }, edges: {}, meta: {} } });
    expect(await own().list()).toEqual([
      { id: 'v1', name: null, automatic: true, savedAt: '2026-12-26T09:00:00+00:00', savedBy: null, nodeCount: 2, edgeCount: 1 }]);
    await act(async () => { await own().restore('v1'); });
    expect(requests().slice(1)).toEqual([`POST ${room}/workflows/wf/versions`, `POST ${room}/versions/v1/restore`]);
    expect(bodies()[0]).toEqual({ before_restore: true });
    expect(values()).toEqual(['b=1']);
  });

  it('is only looked at by who may only view the session', () => {
    openEditor(node('a'));
    setCollabHost(host, 'wf');
    store.set(collabRoomIdAtom, 'wf');
    collabRoom.current = { canWrite: () => false } as unknown as CollabRoomSync;
    expect(versionsOf('wf')).toMatchObject({ readOnly: true });
    collabRoom.current = { canWrite: () => true } as unknown as CollabRoomSync;
    expect(versionsOf('wf')).toMatchObject({ readOnly: false });
  });
});

describe('a page that came through the host\'s tunnel', () => {
  it('has the versions of the host while the session lasts, and says where they are afterwards', () => {
    openEditor(node('a'));
    store.set(cloudConfigAtom, { editorMode: false, tunnelGuest: true } as never);
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active', joined: { workflowId: 'wf', role: 'editor' } });
    expect(versionsOf('wf').store).not.toBeNull();
    store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, endedByHost: true });
    expect(versionsOf('wf')).toEqual({ store: null, why: 'ended' });
    store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  });
});

describe('the state a save on this computer replaces', () => {
  const replaced = () => bodies().filter(body => body.kind === 'replaced');
  const change = (now: Partial<Workflow> = { nodes: [node('a', '2')] }): Replaced => {
    const before = { id: 'wf', name: 'Mine', ...document(node('a')) } as unknown as Workflow;
    return [before, normalizeWorkflow({ ...before, ...now })];
  };

  it('is none when only the name or the description changed', async () => {
    keepReplaced([change({ name: 'Another name', description: 'Words' })]);
    await new Promise(resolve => setTimeout(resolve, 5));
    expect(requests()).toEqual([]);
  });

  it('is handed to the backend with the time it was saved, and again only when the backend says one is due', async () => {
    vi.useFakeTimers({ now: new Date('2026-12-26T10:00:00Z') });
    const { edit } = openEditor(node('a'));
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });
    const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    const saved = async (v: string) => {
      edit(v);
      await pass(LOCAL_SAVE_DELAY_MS);
      // The keeper loads with the first save that replaces something: its own time, not the clock's.
      await vi.dynamicImportSettled();
      await pass(1);
    };
    await saved('2');
    expect(replaced()).toHaveLength(1);
    expect(replaced()[0]).toMatchObject({ workflow_id: 'wf', saved_at: '2026-12-26T09:00:00.000Z', definition: { nodes: [{ params: { v: '1' } }] } });
    await saved('3');
    await pass(9 * 60_000);
    await saved('4');
    expect(replaced()).toHaveLength(1);
    await pass(61_000);
    await saved('5');
    expect(replaced()).toHaveLength(2);
    expect(replaced()[1]).toMatchObject({ definition: { nodes: [{ params: { v: '4' } }] } });
  });

  it('is tried again a minute after the backend did not answer', async () => {
    vi.useFakeTimers({ now: new Date('2026-12-26T10:00:00Z') });
    on('POST', 'workflow_versions', { detail: 'starting' }, 503);
    const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
    keepReplaced([change()]); await pass(30_000);
    keepReplaced([change()]); await pass(31_000);
    expect(replaced()).toHaveLength(1);
    keepReplaced([change()]); await pass(1);
    expect(replaced()).toHaveLength(2);
  });

  it('is handed over also within the ten minutes when somebody else in the session took steps away', async () => {
    vi.useFakeTimers({ now: new Date('2026-12-26T10:00:00Z') });
    const { editor, edit } = openEditor(node('a'), node('b'), node('c'));
    on('POST', 'workflow_versions', { version: {}, next_in: 600 });
    const pass = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    const stored = async () => { await pass(LOCAL_SAVE_DELAY_MS); await vi.dynamicImportSettled(); await pass(1); };
    const fromRoom = (change: (nodes: WorkflowNode[]) => WorkflowNode[]) => act(() => {
      editor.current.updateWorkflowFromRoom('wf', tab => ({ nodes: change(tab.nodes) }));
    });
    const steps = () => replaced().map(body => [(body.definition as Workflow).nodes.map(item => item.id).join(''), body.taken_by_others]);
    edit('2');
    await stored();
    expect(steps()).toEqual([['abc', undefined]]);
    await pass(120_000);

    // Somebody else changes a value, and this person takes a step away: both wait for the ten minutes.
    fromRoom(nodes => nodes.map(item => ({ ...item, params: { v: 'theirs' } })));
    await stored();
    act(() => { editor.current.editWorkflow(0, { nodes: editor.current.activeWorkflow.nodes.filter(item => item.id !== 'c') }); });
    await stored();
    expect(steps()).toHaveLength(1);

    fromRoom(nodes => nodes.filter(item => item.id !== 'b'));
    await stored();
    expect(steps()).toEqual([['abc', undefined], ['ab', true]]);
    // Step after step, once a minute is enough.
    fromRoom(() => []);
    await stored();
    expect(steps()).toHaveLength(2);
    await pass(61_000);
    fromRoom(() => [node('d')]);
    await stored();
    fromRoom(() => []);
    await stored();
    expect(steps()).toEqual([['abc', undefined], ['ab', true], ['d', true]]);
  });

  it('is nobody\'s business at another host, and not the host\'s from a guest of its tunnel', async () => {
    setCollabHost({ base: 'https://anyone.trycloudflare.com', guest: null }, 'wf');
    keepReplaced([change()]);
    setCollabHost(null);
    store.set(cloudConfigAtom, { editorMode: false, tunnelGuest: true } as never);
    keepReplaced([change()]);
    await new Promise(resolve => setTimeout(resolve, 5));
    expect(requests()).toEqual([]);
  });
});
