// Where the audit log is read, and what the log of a workflow on this computer
// is made of. The API client is the real one; the tests answer for the backend
// and the website and read where each request goes.
import { act, renderHook } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { setCollabHost } from '../../api/remoteBase';
import { setCommandContext, type CommandContext } from '../../commands/context';
import { useWorkflow } from '../../hooks/workflow/useWorkflow';
import { authUserAtom, cloudConfigAtom } from '../../state/appAtoms';
import { collabSessionAtom, IDLE_COLLAB_SESSION } from '../../state/collabSession';
import type { Workflow, WorkflowNode } from '../../types';
import { workflowDocuments } from '../workflow/documents';
import { LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY } from '../workflow/localWorkflowStore';
import { auditOf } from './auditStores';
import { noteOthersTurn, takeOthersTurns } from './othersTurns';
import { saveMarks } from './saveMarks';
import '../../i18n';

vi.mock('../../state/logging', () => ({ logError: vi.fn() }));

const store = getDefaultStore();
const node = (id: string, v = '1'): WorkflowNode => ({ id, type: 'fastqc', position: [0, 0], params: { v } });
interface Sent { method: string; url: string; body: Record<string, unknown> | null }
let sent: Sent[] = [];
let answer: { status?: number; body: unknown } = { body: {} };

beforeEach(() => {
  sent = [];
  answer = { body: { entries: [], next: null } };
  localStorage.clear();
  store.set(cloudConfigAtom, { editorMode: false } as never);
  store.set(authUserAtom, null);
  store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
  vi.stubGlobal('fetch', vi.fn(async (input: string, init: RequestInit = {}) => {
    sent.push({ method: init.method ?? 'GET', url: String(input), body: init.body ? JSON.parse(String(init.body)) : null });
    return new Response(JSON.stringify(answer.body), { status: answer.status ?? 200, headers: { 'Content-Type': 'application/json' } });
  }));
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setCommandContext(null);
  setCollabHost(null);
});

const entry = (id: string, more: object = {}) => (
  { id, at: '2026-12-31T10:00:00Z', action: 'update', person: null, mine: true, app: null, assistant: false, changes: null, runId: null, notes: [], ...more });
const reader = (id: string) => {
  const kept = auditOf(id);
  if (!kept.read) throw new Error(kept.why);
  return kept.read;
};

describe('the log is read', () => {
  it('at the website, for a workflow that has a row there', async () => {
    store.set(cloudConfigAtom, { editorMode: true } as never);
    const rows = (backed: boolean) => setCommandContext({
      services: { cloudRows: () => ({ queue: { isServerBacked: () => backed } }) } } as unknown as CommandContext);
    rows(false);
    expect(auditOf('wf')).toEqual({ read: null, why: 'unsaved' });
    rows(true);
    answer = { body: { success: true, data: { entries: [entry('e', { person: 'Mika' })], next: null } } };
    expect(await reader('wf')({ before: '2026-12-31T09:00:00.000Z', assistant: true })).toEqual({ entries: [entry('e', { person: 'Mika' })], next: null });
    expect(sent[0].url).toMatch(/\/workflows\/wf\/audit\?limit=50&before=2026-12-31T09%3A00%3A00\.000Z&assistant=1$/);
  });

  it('here, for a workflow of this computer, whose person the app may know by a name', async () => {
    answer = { body: { entries: [entry('run'), entry('others', { mine: false })], next: 'n' } };
    expect(await reader('my reads/2026')({ assistant: false })).toEqual({ entries: [entry('run'), entry('others', { mine: false })], next: 'n' });
    store.set(authUserAtom, { id: 'u', name: 'Mika', color: '#111' });
    expect((await reader('my reads/2026')({ assistant: false })).entries.map(({ person }) => person)).toEqual(['Mika', null]);
    expect(sent[0].url).toMatch(/\/api\/workflow_audit\?workflow_id=my\+reads%2F2026&limit=50$/);
  });

  it('at the host of a session, whose rows are read as the same entries', async () => {
    setCollabHost({ base: 'https://anyone.trycloudflare.com', guest: { token: 'G', user: { id: 'me', name: 'Grace', color: '#111' } } } as never, 'wf');
    const row = (id: string, second: number, more: object = {}) => ({
      id, workflow_id: 'wf', user_id: 'me', user_name: 'Grace', action: 'version_save', target_type: 'workflow', target_id: 'wf',
      payload: { version_id: 'v', session: 's' }, performed_at: `2026-12-31T10:00:${String(second).padStart(2, '0')}+00:00`, ...more,
    });
    const changes = { added: [], removed: [], changed: [], linksAdded: 0, linksRemoved: 0, moved: 1 };
    const rows = [
      row('a', 9), row('b', 8, { user_id: 'others', user_name: '', action: 'update', payload: { changes } }),
      row('c', 7, { user_id: 'host', user_name: 'Ada', action: 'update', payload: { changes, assistant: true } }),
      row('d', 6, { user_id: 'host', user_name: 'Ada', action: 'run_submit', target_type: 'run', target_id: 'run-1', payload: { notes: ['sheet'] } }),
      row('e', 5, { user_id: 'trigger', user_name: '', action: 'run_submit', target_type: 'run', target_id: 'run-0', payload: {} }),
    ];
    answer = { body: { entries: rows, count: 4 } };
    const page = await reader('wf')({ assistant: false });
    expect(page.next).toBeNull();
    expect(page.entries.map(({ id, action, person, mine, assistant, runId }) => [id, action, person, mine, assistant, runId])).toEqual([
      ['a', 'version_save', 'Grace', true, false, null], ['b', 'update', null, false, false, null],
      ['c', 'update', 'Ada', false, true, null], ['d', 'run_submit', 'Ada', false, false, 'run-1'],
      ['e', 'run_submit', null, false, false, 'run-0']]);
    expect(page.entries.map(({ notes, trigger }) => [notes.join(), trigger])).toEqual([
      ['', undefined], ['', undefined], ['', undefined], ['sheet', undefined], ['', true]]);
    expect(page.entries[1].changes).toEqual(changes);
    expect((await reader('wf')({ assistant: true })).entries.map(({ id }) => id)).toEqual(['c']);

    // More than a page: the next one begins with the entry of that moment, which is known already.
    answer = { body: { entries: Array.from({ length: 51 }, (_, index) => row(`r${index}`, 59 - index)) } };
    const first = await reader('wf')({ assistant: false });
    expect(first.next).toBe('2026-12-31T10:00:09+00:00');
    sent = [];
    answer = { body: { entries: [row('r50', 9), row('older', 8)] } };
    expect((await reader('wf')({ before: first.next!, assistant: false })).entries.map(({ id }) => id)).toEqual(['older']);
    expect(sent[0].url).toBe('https://anyone.trycloudflare.com/api/collab/workflows/wf/audit?limit=51&to_date=2026-12-31T10%3A00%3A09%2B00%3A00');
  });
});

describe('the log of a workflow on this computer', () => {
  /** Every entry by its action, with the steps it adds. */
  const entries = () => sent.filter(request => request.method === 'POST' && request.url.endsWith('/api/workflow_audit')).map(({ body }) => {
    const { action, changes, assistant } = body as { action: string; changes?: { added: Array<{ id: string }> }; assistant?: boolean };
    return [action, changes?.added.map(({ id }) => id).join() ?? null, assistant ?? false];
  });
  const settled = async () => {
    await act(async () => { await vi.advanceTimersByTimeAsync(LOCAL_SAVE_DELAY_MS); });
    await vi.dynamicImportSettled();
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
  };
  const written = () => sent.filter(request => request.method === 'POST' && request.url.endsWith('/api/workflow_audit')).map(({ body }) => {
    const { workflow_id: id, action, changes, ...who } = body as { workflow_id: string; action: string; changes: { added: Array<{ id: string }>; removed: Array<{ id: string }>; changed: Array<{ id: string; params: string[] }> } };
    expect([id, action]).toEqual(['wf', 'update']);
    const names = (list: Array<{ id: string }>) => list.map(item => item.id).join('');
    return [`+${names(changes.added)} -${names(changes.removed)} ${changes.changed.map(item => `${item.id}:${item.params.join()}`).join(' ')}`.trim(), who];
  });

  function openEditor(...nodes: WorkflowNode[]) {
    vi.useFakeTimers();
    const stored = { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Mine', description: '', nodes, edges: [], outputs: {}, parameters: [] };
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 2, savedAt: '2026-12-26T09:00:00.000Z', activeIndex: 0, workflows: [stored], revisions: { wf: 'r1' } }));
    const { result } = renderHook(() => useWorkflow());
    return {
      edit: (change: (nodes: WorkflowNode[]) => WorkflowNode[]) => act(() => {
        result.current.editWorkflow(0, { nodes: change(result.current.activeWorkflow.nodes) });
      }),
      fromRoom: (change: (nodes: WorkflowNode[]) => WorkflowNode[]) => act(() => {
        result.current.updateWorkflowFromRoom('wf', tab => ({ nodes: change(tab.nodes) }));
      }),
      stored: settled,
      editor: result,
    };
  }

  it('gets an entry with every write, with the names of what changed and no value', async () => {
    store.set(authUserAtom, { id: 'u', name: 'Mika', color: '#111' });
    const { edit, stored } = openEditor(node('a'));
    edit(nodes => [...nodes.map(item => ({ ...item, params: { v: 'hunter2' } })), node('b')]);
    await stored();
    expect(written()).toEqual([['+b - a:v', { person: 'Mika' }]]);
    expect(JSON.stringify(sent.filter(request => request.url.includes('audit')))).not.toContain('hunter2');
    // The same content once more is no entry.
    edit(nodes => [...nodes]);
    await stored();
    expect(written()).toHaveLength(1);
  });

  it('says which write takes a proposal of the assistant along', async () => {
    const { edit, stored } = openEditor(node('a'));
    saveMarks.note('wf', 'assistant');
    edit(nodes => [...nodes, node('b')]);
    await stored();
    edit(nodes => [...nodes, node('c')]);
    await stored();
    expect(written()).toEqual([['+b -', { person: '', assistant: true }], ['+c -', { person: '' }]]);
    // One that was taken back before the write leaves no mark on the next edit.
    saveMarks.note('wf', 'assistant');
    edit(nodes => [...nodes, node('d')]);
    edit(nodes => nodes.filter(item => item.id !== 'd'));
    await stored();
    edit(nodes => [...nodes, node('e')]);
    await stored();
    expect(written().slice(2)).toEqual([['+e -', { person: '' }]]);
  });

  it('begins with what a workflow holds when it is first stored, as the assistant\'s when that made it', async () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useWorkflow());
    const id = result.current.activeWorkflow.id;
    // A new installation: the blank tab was never stored.
    act(() => {
      workflowDocuments.setApart(id);
      saveMarks.note(id, 'assistant');
      result.current.setWorkflow(0, tab => ({ ...tab, nodes: [node('made')] }));
    });
    await settled();
    act(() => { result.current.addWorkflow({ ...result.current.activeWorkflow, id: 'template', nodes: [node('a'), node('b')] }); });
    act(() => result.current.addTab());
    await settled();
    act(() => result.current.setWorkflow(0, tab => ({ ...tab, nodes: [...tab.nodes, node('by-hand')] })));
    await settled();
    expect(entries()).toEqual([['create', 'made', true], ['create', 'a,b', false], ['create', null, false], ['update', 'by-hand', false]]);
  });

  it('does not begin again for a tab back from the recently closed ones', async () => {
    const { editor, stored } = openEditor(node('a'));
    const closed = editor.current.activeWorkflow;
    act(() => editor.current.closeTabs(['wf']));
    await stored();
    await act(async () => { await editor.current.reopenTabs([{ id: 'wf', name: 'Mine', index: 0, workflow: closed, closedAt: 0 } as never]); });
    await stored();
    expect(editor.current.workflows.map(({ id }) => id)).toContain('wf');
    expect(entries().filter(([, added]) => added === 'a')).toEqual([]);
  });

  it('has the proposal apart from what the person does right before and after it', async () => {
    const { edit, stored, editor } = openEditor(node('a'));
    edit(nodes => [...nodes, node('before')]);
    act(() => {
      workflowDocuments.setApart('wf');
      saveMarks.note('wf', 'assistant');
      editor.current.setWorkflow(0, tab => ({ ...tab, nodes: [...tab.nodes, node('made')] }));
    });
    await act(async () => { await vi.advanceTimersByTimeAsync(1); });
    edit(nodes => [...nodes, node('after')]);
    await stored();
    expect(entries()).toEqual([['update', 'before', false], ['update', 'made', true], ['update', 'after', false]]);
  });

  it('marks the copy that keeps the assistant\'s change when another window overtook the tab', async () => {
    const { edit, stored, editor } = openEditor(node('a'));
    const record = JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY)!) as { workflows: Workflow[]; revisions: object };
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
      ...record, workflows: [{ ...record.workflows[0], nodes: [node('theirs')] }], revisions: { wf: 'elsewhere' } }));
    saveMarks.note('wf', 'assistant');
    edit(nodes => [...nodes, node('made')]);
    await act(async () => { await editor.current.saveAsCopy('wf'); });
    await stored();
    expect(entries()).toEqual([['create', 'a,made', true]]);
  });

  it('lists the change a run goes with before the run', async () => {
    const { edit, editor } = openEditor(node('a'));
    answer = { body: { run_id: 'r' } };
    edit(nodes => [...nodes, node('b')]);
    let started = false;
    act(() => { void editor.current.submitRun(editor.current.activeWorkflow, { sheetRow: true }).then(() => { started = true; }); });
    await vi.dynamicImportSettled();
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(started).toBe(true);
    const order = sent.filter(({ url }) => /workflow_audit|runs/.test(url));
    expect(order.map(({ url }) => url.replace(/.*\/api/, ''))).toEqual(['/workflow_audit', '/runs']);
    expect(order[1].body!.audit).toEqual({ sheet: true });
  });

  it('does not hold a run up for an entry that does not get written', async () => {
    const { edit, editor } = openEditor(node('a'));
    vi.mocked(fetch).mockImplementation(async input => (String(input).includes('workflow_audit') ? new Promise(() => undefined)
      : new Response('{"run_id":"r"}', { status: 200 })));
    edit(nodes => [...nodes, node('b')]);
    let started = false;
    act(() => { void editor.current.submitRun(editor.current.activeWorkflow).then(() => { started = true; }); });
    await vi.dynamicImportSettled();
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    expect(started).toBe(true);
  });

  it('counts a change of the room once, also when React works it out twice', () => {
    const before = { id: 'wf' } as Workflow;
    const [first, again, second] = [1, 2, 3].map(() => ({ id: 'wf' }) as Workflow);
    noteOthersTurn('wf', before, first);
    noteOthersTurn('wf', before, again);
    noteOthersTurn('wf', again, second);
    const [turn, ...more] = takeOthersTurns().get('wf')!;
    expect([turn.from === before, turn.to === second, more.length]).toEqual([true, true, 0]);
    expect(takeOthersTurns().size).toBe(0);
  });

  it('does not put down to this person what others in a session did, also within one write', async () => {
    const { edit, fromRoom, stored } = openEditor(node('a'));
    fromRoom(nodes => [...nodes, node('theirs')]);
    edit(nodes => [...nodes, node('mine')]);
    fromRoom(nodes => nodes.filter(item => item.id !== 'a'));
    fromRoom(nodes => nodes.map(item => (item.id === 'mine' ? { ...item, params: { v: 'x' } } : item)));
    edit(nodes => nodes.map(item => (item.id === 'theirs' ? { ...item, params: { v: 'y' } } : item)));
    await stored();
    expect(written()).toEqual([
      ['+mine - theirs:v', { person: '' }],
      ['+theirs -a mine:v', { person: '', by_others: true }],
    ]);
    // What the room only says once more is nobody's change, and the next edit is this person's.
    fromRoom(nodes => nodes.map(item => ({ ...item })));
    await stored();
    edit(nodes => [...nodes, node('later')]);
    await stored();
    expect(written().slice(2)).toEqual([['+later -', { person: '' }]]);
  });

  it('is not written for a workflow joined at another host, nor by a guest of the host\'s tunnel', async () => {
    const { edit, stored } = openEditor(node('a'));
    setCollabHost({ base: 'https://anyone.trycloudflare.com', guest: null }, 'wf');
    edit(nodes => [...nodes, node('b')]);
    await stored();
    setCollabHost(null);
    store.set(cloudConfigAtom, { editorMode: false, tunnelGuest: true } as never);
    edit(nodes => [...nodes, node('c')]);
    await stored();
    expect(written()).toEqual([]);
  });

  it('disturbs no save when it cannot be written', async () => {
    const { edit, stored } = openEditor(node('a'));
    answer = { status: 500, body: { detail: 'disk full' } };
    edit(nodes => [...nodes, node('b')]);
    await stored();
    const record = JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY)!) as { workflows: Array<{ nodes: WorkflowNode[] }> };
    expect(record.workflows[0].nodes.map(item => item.id)).toEqual(['a', 'b']);
  });
});
