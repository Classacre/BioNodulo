// Two windows of the local editor share one record of open workflows in this
// browser. A window writes a workflow only over the revision it read or wrote
// itself, keeps what the other window added or changed, and is told when the
// other window stored a newer version of a workflow it has open. Turned round
// from the wave 5 review's probe U4, where the second window's older copy
// silently replaced an hour of work that the first window called "saved".
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow, WorkflowNode } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import {
  LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY, LocalWorkflowWriter, readStoredLocalWorkflows, type LocalTabs,
} from '../features/workflow/localWorkflowStore';
import { normalizeWorkflow, type OpenWorkflow } from '../features/workflow/openWorkflow';
import { saveStateText } from '../features/workflow/saveState';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import i18n from '../i18n';

function node(id: string, params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params };
}

function wf(id: string, name: string, nodes: WorkflowNode[]): OpenWorkflow {
  return normalizeWorkflow({ id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], groups: [], outputs: {}, parameters: [] });
}

/** A record as the editor before revisions wrote it. */
function seed(workflows: Workflow[], activeIndex = 0) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex, workflows }));
}

function stored(): { workflows: Workflow[]; revisions?: Record<string, string> } {
  return JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY) || '{"workflows":[]}');
}

const storedNodes = (id: string) => stored().workflows.find(item => item.id === id)?.nodes.map(item => [item.id, item.params]);

/** A window of the editor: it opens what the record holds, like a page that loads. */
function openWindow(onWritten: (ok: boolean) => void = () => undefined, onElsewhere: (ids: ReadonlySet<string>) => void = () => undefined) {
  const loaded: LocalTabs = readStoredLocalWorkflows();
  const writer = new LocalWorkflowWriter(onWritten, loaded, onElsewhere);
  return { writer, tabs: loaded.workflows };
}

/** What another window writing the record looks like to this one. */
function storageEvent() {
  window.dispatchEvent(new StorageEvent('storage', { key: LOCAL_WORKFLOWS_KEY }));
}

async function tick(milliseconds = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  dismissAllNotifications();
});

afterEach(() => { vi.useRealTimers(); });

describe('U4 turned round: two windows that loaded the same record', () => {
  it('the second window never writes its older copy over the first window\'s work, and is told', () => {
    seed([wf('w', 'Shared name', [node('a', { v: 'old' })])]);
    const outcomeA: boolean[] = [];
    const pageA = openWindow(ok => outcomeA.push(ok));
    const behindB: Array<string[]> = [];
    const pageB = openWindow(undefined, ids => behindB.push([...ids]));
    // Page A: an hour of work.
    const edited = [wf('w', 'Shared name', [node('a', { v: 'new' }), node('b'), node('c')])];
    pageA.writer.schedule(edited, 0);
    pageA.writer.flush();
    // Page B: the person switches a tab there, which writes its list.
    pageB.writer.schedule([...pageB.tabs, wf('x', 'Another', [])], 1);
    pageB.writer.flush();
    pageA.writer.flush();
    expect(outcomeA).toEqual([true]);
    expect(storedNodes('w')).toEqual([['a', { v: 'new' }], ['b', {}], ['c', {}]]);
    expect(stored().workflows.map(item => item.id)).toEqual(['w', 'x']);
    // Page B holds an older version of w now, and knows it.
    expect(behindB).toEqual([['w']]);
    expect(pageB.writer.written?.workflows.map(item => item.id)).toEqual(['x']);
  });
});

describe('two windows editing', () => {
  it('different workflows: both are kept, and each window learns that its copy of the other one is older', () => {
    seed([wf('a', 'Alpha', [node('a1')]), wf('b', 'Beta', [node('b1')])]);
    const pageA = openWindow();
    const pageB = openWindow();
    pageA.writer.schedule([wf('a', 'Alpha', [node('a1', { edited: 'in A' })]), pageA.tabs[1]], 0);
    pageA.writer.flush();
    pageB.writer.schedule([pageB.tabs[0], wf('b', 'Beta', [node('b1', { edited: 'in B' })])], 1);
    pageB.writer.flush();
    expect(storedNodes('a')).toEqual([['a1', { edited: 'in A' }]]);
    expect(storedNodes('b')).toEqual([['b1', { edited: 'in B' }]]);
    // B still shows the version of Alpha it loaded: that is not what is stored any more.
    expect([...pageB.writer.elsewhere]).toEqual(['a']);
    pageA.writer.reconcile();
    expect([...pageA.writer.elsewhere]).toEqual(['b']);
  });

  it('the same workflow: the later edit is not written, and that window is told', () => {
    seed([wf('w', 'Shared', [node('a')])]);
    const pageA = openWindow();
    const behindB: Array<string[]> = [];
    const pageB = openWindow(undefined, ids => behindB.push([...ids]));
    pageA.writer.schedule([wf('w', 'Shared', [node('a', { by: 'A' })])], 0);
    pageA.writer.flush();
    pageB.writer.schedule([wf('w', 'Shared', [node('a', { by: 'B' })])], 0);
    pageB.writer.flush();
    expect(storedNodes('w')).toEqual([['a', { by: 'A' }]]);
    expect(behindB).toEqual([['w']]);
    // Taking A's version clears it; B's next edit is then written over A's.
    const theirs = pageB.writer.takeElsewhere('w');
    expect(theirs?.nodes[0].params).toEqual({ by: 'A' });
    expect(behindB.at(-1)).toEqual([]);
    pageB.writer.schedule([wf('w', 'Shared', [node('a', { by: 'B after reading A' })])], 0);
    pageB.writer.flush();
    expect(storedNodes('w')).toEqual([['a', { by: 'B after reading A' }]]);
  });

  it('a window removes only a workflow it closed whose stored version is its own', () => {
    seed([wf('keep', 'Kept', [node('k')]), wf('w', 'Shared', [node('a')])]);
    const pageA = openWindow();
    const pageB = openWindow();
    // B changes w, then A (which never saw that change) closes w.
    pageB.writer.schedule([pageB.tabs[0], wf('w', 'Shared', [node('a', { by: 'B' })])], 1);
    pageB.writer.flush();
    pageA.writer.schedule([pageA.tabs[0]], 0);
    pageA.writer.flush();
    expect(storedNodes('w')).toEqual([['a', { by: 'B' }]]);
    // B closes w: its own version, so it goes.
    pageB.writer.schedule([pageB.tabs[0]], 0);
    pageB.writer.flush();
    expect(stored().workflows.map(item => item.id)).toEqual(['keep']);
  });

  it('a workflow the other window closed is written again while this window has it open', () => {
    seed([wf('keep', 'Kept', [node('k')]), wf('w', 'Shared', [node('a')])]);
    const pageA = openWindow();
    const pageB = openWindow();
    const stopListening = pageB.writer.listen();
    pageA.writer.schedule([pageA.tabs[0]], 0);
    pageA.writer.flush();
    expect(stored().workflows.map(item => item.id)).toEqual(['keep']);
    storageEvent();
    vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS);
    stopListening();
    expect(stored().workflows.map(item => item.id).sort()).toEqual(['keep', 'w']);
  });

  it('a record written before revisions is read as it is and given revisions by the first write', () => {
    seed([wf('a', 'Alpha', [node('a1')]), wf('b', 'Beta', [node('b1')])], 1);
    const loaded = readStoredLocalWorkflows();
    expect(loaded.workflows.map(item => item.name)).toEqual(['Alpha', 'Beta']);
    expect(loaded.activeIndex).toBe(1);
    expect(loaded.revisions).toEqual({});
    const pageA = openWindow();
    pageA.writer.schedule([wf('a', 'Alpha', [node('a1', { v: 1 })]), pageA.tabs[1]], 0);
    pageA.writer.flush();
    const record = stored();
    expect(Object.keys(record.revisions!).sort()).toEqual(['a', 'b']);
    // The unchanged workflow keeps the revision it was read with.
    expect(record.revisions!.b).toBe('');
    expect(record.revisions!.a).not.toBe('');
  });
});

describe('a tab whose workflow another window changed', () => {
  async function editorWith(workflows: Workflow[]) {
    seed(workflows);
    const hook = renderHook(() => useWorkflow());
    await tick();
    return hook;
  }

  /** Another window, loaded from the same record, stores its own edit of `id`. */
  function otherWindowStores(id: string, params: Record<string, unknown>) {
    const other = openWindow();
    other.writer.schedule(other.tabs.map(item => (item.id === id ? { ...item, nodes: [node('a', params)] } : item)), 0);
    other.writer.flush();
    storageEvent();
  }

  it('says so on the tab instead of "Saved on this computer", and loads the other version on request', async () => {
    const { result } = await editorWith([wf('w', 'Shared', [node('a')])]);
    expect(result.current.saveStateOf('w')).toBe('saved');
    act(() => otherWindowStores('w', { by: 'the other window' }));
    expect(result.current.saveStateOf('w')).toBe('stale');
    const save = result.current.tabSaves.get('w')!;
    expect(save.state).toBe('stale');
    expect(saveStateText(save, i18n.t.bind(i18n), 'en')).toBe(
      'Another window of the editor saved a newer version: this tab shows an older one. Load the other window’s version from the tab’s menu',
    );
    await act(async () => { await result.current.loadLatest('w'); });
    expect(result.current.activeWorkflow.nodes[0].params).toEqual({ by: 'the other window' });
    expect(result.current.saveStateOf('w')).toBe('saved');
  });

  it('keeps an edit made here unwritten and says so; "Keep mine as a copy" keeps both versions', async () => {
    const { result } = await editorWith([wf('w', 'Shared', [node('a')])]);
    act(() => otherWindowStores('w', { by: 'the other window' }));
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(storedNodes('w')).toEqual([['a', { by: 'the other window' }]]);
    expect(result.current.saveStateOf('w')).toBe('conflict');
    expect(saveStateText(result.current.tabSaves.get('w')!, i18n.t.bind(i18n), 'en')).toMatch(/^Not saved: another window of the editor saved a newer version/);

    await act(async () => { await result.current.saveAsCopy('w'); });
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(result.current.workflows.map(item => item.name)).toEqual(['Shared', 'Shared (my copy)']);
    expect(result.current.workflows[0].nodes[0].params).toEqual({ by: 'the other window' });
    expect(result.current.workflows[1].nodes[0].params).toEqual({ by: 'this window' });
    expect(stored().workflows.map(item => [item.name, item.nodes[0].params])).toEqual([
      ['Shared', { by: 'the other window' }], ['Shared (my copy)', { by: 'this window' }],
    ]);
    expect(result.current.workflows.map(item => result.current.saveStateOf(item.id))).toEqual(['saved', 'saved']);
  });

  it('makes no copy for "Keep mine as a copy" when the other window closed the workflow meanwhile, and says so', async () => {
    const { result } = await editorWith([wf('w', 'Shared', [node('a')]), wf('v', 'Other', [node('v1')])]);
    act(() => otherWindowStores('w', { by: 'the other window' }));
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(result.current.saveStateOf('w')).toBe('conflict');
    // The other window closes w: its record no longer holds it.
    const other = openWindow();
    other.writer.schedule(other.tabs.filter(item => item.id !== 'w'), 0);
    other.writer.flush();

    await act(async () => { await result.current.saveAsCopy('w'); });
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(result.current.workflows.map(item => item.name)).toEqual(['Shared', 'Other']);
    expect(result.current.workflows[0].nodes[0].params).toEqual({ by: 'this window' });
    expect(getNotificationsSnapshot().map(item => item.title)).toContain(i18n.t('workflowTabs.otherWindowClosed'));
    // This tab's content is stored again.
    expect(storedNodes('w')).toEqual([['a', { by: 'this window' }]]);
  });

  it('asks nothing when the page is left with only an older version on screen, but does with an unwritten edit', async () => {
    const { result } = await editorWith([wf('w', 'Shared', [node('a')])]);
    act(() => otherWindowStores('w', { by: 'the other window' }));
    const leaving = () => {
      const event = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    expect(leaving()).toBe(false);
    act(() => result.current.updateWorkflow(0, { nodes: [node('a', { by: 'this window' })] }));
    expect(leaving()).toBe(true);
  });
});

describe('an editor whose tabs are cloud workflows', () => {
  it('never writes the local record when another window changes it', () => {
    seed([wf('a', 'Alpha', [node('a1')])]);
    const page = openWindow();
    const stopListening = page.writer.listen();
    // The configuration said this is a cloud editor: its tabs stopped being local ones.
    page.writer.cancel();
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 2, activeIndex: 0, workflows: [], revisions: {} }));
    storageEvent();
    vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS * 2);
    stopListening();
    expect(stored().workflows).toEqual([]);
  });
});
