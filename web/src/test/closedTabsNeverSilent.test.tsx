// A closed local workflow is never dropped without the person being told.
// "Recently closed" keeps every closed workflow that holds work until the
// person removes it, stores each one under a key of its own, and a tab whose
// entry this browser cannot keep is asked about before it closes. Turned
// round from the wave 5 review's probes U1 to U3, which showed the 21st close,
// the character cap and a refused write of the open tabs losing work silently.
import { act, fireEvent, render, renderHook, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow, WorkflowNode } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { closeWorkflowTabs, type TabCloseHost } from '../features/workflow/closeTabs';
import {
  CLOSED_ROW_MAX_AGE_MS, CLOSED_TAB_CONTENT_KEY, CLOSED_TABS_KEY, LEGACY_CLOSED_TABS_KEY, getClosedTabs, type ClosedTab,
} from '../features/workflow/closedTabs';
import { rememberClosedTabs, takeClosedTabs } from '../features/workflow/closedTabWrites';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import RecentlyClosedDialog from '../features/workflow/RecentlyClosedDialog';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import ConfirmDialogHost from '../components/ui/ConfirmDialogHost';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { BrowserStorageScope } from '../utils/browserStorageScope';
import i18n from '../i18n';

let scopeCount = 0;
/** The local editor's storage, under a suffix of its own per test so nothing carries over. */
function freshScope(): BrowserStorageScope {
  scopeCount += 1;
  return { mode: 'local', storageSuffix: `.never-silent-${scopeCount}`, identity: `never-silent-${scopeCount}` };
}

function node(id: string, params: Record<string, unknown> = {}): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params };
}

function wf(id: string, name: string, nodes: WorkflowNode[]): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], outputs: {}, parameters: [] };
}

async function tick(milliseconds = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(milliseconds); });
}

/** What the shell's tab actions lend the close flow in a local editor; "Save a copy" downloads, which is recorded here. */
function closeHost(result: { current: ReturnType<typeof useWorkflow> }, scope: BrowserStorageScope, copies: string[] = []): TabCloseHost {
  return {
    workflows: result.current.workflows,
    scope,
    t: i18n.t.bind(i18n),
    cloud: false,
    saveStateOf: result.current.saveStateOf,
    isCloudRow: result.current.isCloudRow,
    save: async (workflow, state) => {
      if (state === 'pending') (await import('../features/workflow/documents')).workflowDocuments.flush();
      else copies.push(workflow.name);
    },
    keptAsDownload: state => state !== 'pending',
    saveCopies: async workflows => { copies.push(workflows.map(workflow => workflow.name).join(' + ')); },
    close: result.current.closeTabs,
    reopen: result.current.reopenTabs,
  };
}

const storedOpen = () => (JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY) || '{"workflows":[]}').workflows as Workflow[])
  .map(item => item.name);
const storedClosed = (scope: BrowserStorageScope) => (JSON.parse(localStorage.getItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`) || '[]') as ClosedTab[])
  .map(item => item.name);

/** The browser refuses to store a closed workflow longer than `limit` characters, as a nearly full storage does. */
function refuseClosedWorkflowsOver(limit: number) {
  const realSet = Storage.prototype.setItem;
  return vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
    if (key.startsWith(CLOSED_TAB_CONTENT_KEY) && value.length > limit) throw new DOMException('quota', 'QuotaExceededError');
    return realSet.call(this, key, value);
  });
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  dismissAllNotifications();
});

afterEach(() => {
  vi.restoreAllMocks();
  vi.useRealTimers();
  for (const request of getDialogSnapshot()) resolveDialog(request.id, null);
});

describe('U1 turned round: a closed local workflow', () => {
  it('stays in Recently closed however many tabs are closed after it, without a question', async () => {
    const scope = freshScope();
    const { result } = renderHook(() => useWorkflow());
    let thesisId = '';
    act(() => { thesisId = result.current.addWorkflow(wf('thesis', 'My thesis pipeline', [node('a'), node('b'), node('c')])); });
    await tick(600);
    act(() => result.current.updateWorkflow(result.current.activeIndex, { nodes: [node('a', { threads: 8 }), node('b'), node('c')] }));
    await tick(600);
    expect(result.current.saveStateOf(thesisId)).toBe('saved');

    await act(async () => { await closeWorkflowTabs([thesisId], closeHost(result, scope)); });
    await tick(600);
    for (let index = 0; index < 40; index += 1) {
      let id = '';
      act(() => { id = result.current.addWorkflow(wf(`scratch-${index}`, `Scratch ${index}`, [node(`s${index}`)])); });
      await tick(600);
      await act(async () => { await closeWorkflowTabs([id], closeHost(result, scope)); });
      await tick(600);
    }
    expect(getDialogSnapshot()).toEqual([]);
    expect(getClosedTabs(scope)).toHaveLength(41);
    expect(getClosedTabs(scope).map(entry => entry.name)).toContain('My thesis pipeline');
    expect(storedClosed(scope)).toContain('My thesis pipeline');
    expect(storedOpen()).not.toContain('My thesis pipeline');

    // And it comes back with what was edited in it.
    const thesis = getClosedTabs(scope).find(entry => entry.name === 'My thesis pipeline')!;
    await act(async () => { await result.current.reopenTabs(takeClosedTabs([thesis.key], scope)); });
    expect(result.current.activeWorkflow.name).toBe('My thesis pipeline');
    expect(result.current.activeWorkflow.nodes[0].params).toEqual({ threads: 8 });
  });

  it('does not end after 30 days', () => {
    const scope = freshScope();
    const longAgo = Date.now() - 3 * CLOSED_ROW_MAX_AGE_MS;
    rememberClosedTabs([{
      key: 'old', id: 'old', name: 'Closed in spring', index: 0, viewport: null, closedAt: longAgo, content: true,
      workflow: wf('old', 'Closed in spring', [node('a')]),
    }], scope);
    const reread = { ...scope };
    expect(getClosedTabs(reread).map(entry => entry.name)).toEqual(['Closed in spring']);
  });
});

describe('U2 turned round: a workflow longer than a million characters', () => {
  it('is kept under a key of its own, next to the others, also after a reload', async () => {
    const scope = freshScope();
    const { result } = renderHook(() => useWorkflow());
    let small = '';
    act(() => { small = result.current.addWorkflow(wf('small', 'Small workflow', [node('s')])); });
    await tick(600);
    await act(async () => { await closeWorkflowTabs([small], closeHost(result, scope)); });
    const big = wf('big', 'Big workflow', Array.from({ length: 40 }, (_, index) => node(`n${index}`, { sequence: 'ACGT'.repeat(7000) })));
    let id = '';
    act(() => { id = result.current.addWorkflow(big); });
    await tick(600);
    await act(async () => { await closeWorkflowTabs([id], closeHost(result, scope)); });
    await tick(600);
    expect(getDialogSnapshot()).toEqual([]);
    expect(getNotificationsSnapshot().map(notice => notice.title)).toEqual(['“Big workflow” is closed', '“Small workflow” is closed']);
    expect(storedClosed(scope)).toEqual(['Big workflow', 'Small workflow']);
    const entry = getClosedTabs(scope)[0];
    expect(localStorage.getItem(`${CLOSED_TAB_CONTENT_KEY}${scope.storageSuffix}:${entry.key}`)!.length).toBeGreaterThan(1_000_000);
    expect(takeClosedTabs([entry.key], scope)[0].workflow?.nodes).toHaveLength(40);
  });

  it('that this browser cannot store is asked about before it closes, and the others stay', async () => {
    const scope = freshScope();
    const { result } = renderHook(() => useWorkflow());
    let small = '';
    act(() => { small = result.current.addWorkflow(wf('small', 'Small workflow', [node('s')])); });
    await tick(600);
    await act(async () => { await closeWorkflowTabs([small], closeHost(result, scope)); });
    let id = '';
    act(() => { id = result.current.addWorkflow(wf('big', 'Big workflow', [node('n', { sequence: 'ACGT'.repeat(300_000) })])); });
    await tick(600);
    refuseClosedWorkflowsOver(100_000);
    const copies: string[] = [];
    let closing!: Promise<void>;
    act(() => { closing = closeWorkflowTabs([id], closeHost(result, scope, copies)); });
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    const [question] = getDialogSnapshot();
    expect(question.title).toBe('Close “Big workflow”?');
    expect(question.message).toBe('This browser cannot keep it once it is closed (its storage is full or not available), so it could not be reopened.');
    expect(question.choices?.map(choice => choice.label)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
    await act(async () => { resolveDialog(question.id, 'cancel'); await closing; });
    expect(result.current.workflows.map(item => item.name)).toContain('Big workflow');
    expect(getClosedTabs(scope).map(entry => entry.name)).toEqual(['Small workflow']);

    act(() => { closing = closeWorkflowTabs([id], closeHost(result, scope, copies)); });
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, 'save'); await closing; });
    expect(copies).toEqual(['Big workflow']);
    expect(result.current.workflows.map(item => item.name)).not.toContain('Big workflow');
    expect(storedClosed(scope)).toEqual(['Small workflow']);
  });
});

describe('U3 turned round: a write of the open tabs that the browser refuses', () => {
  it('removes no closed workflow, of this account or any other', async () => {
    const scope = freshScope();
    const other = freshScope();
    rememberClosedTabs([{ key: 'elsewhere', id: 'x', name: 'Other account', index: 0, viewport: null, closedAt: Date.now(), content: true, workflow: wf('x', 'Other account', [node('x')]) }], other);
    const { result } = renderHook(() => useWorkflow());
    let id = '';
    act(() => { id = result.current.addWorkflow(wf('kept', 'Closed last week', [node('a')])); });
    await tick(600);
    await act(async () => { await closeWorkflowTabs([id], closeHost(result, scope)); });
    await tick(600);
    const realSet = Storage.prototype.setItem;
    let refused = 0;
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
      if (key === LOCAL_WORKFLOWS_KEY) { refused += 1; throw new DOMException('quota', 'QuotaExceededError'); }
      return realSet.call(this, key, value);
    });
    act(() => { result.current.addWorkflow(wf('new', 'New work', [node('n')])); });
    await tick(600);
    expect(refused).toBe(1);
    expect(storedClosed(scope)).toEqual(['Closed last week']);
    expect(storedClosed(other)).toEqual(['Other account']);
    // The refused write is said, on the tab and once in a message.
    expect(result.current.saveStateOf(result.current.activeWorkflow.id!)).toBe('error');
    expect(getNotificationsSnapshot().map(notice => notice.title))
      .toEqual(['Your workflows could not be saved in this browser', '“Closed last week” is closed']);
  });
});

describe('a scope without storage', () => {
  it('asks before closing a tab with work: nothing could reopen it after a reload', async () => {
    const blocked: BrowserStorageScope = { mode: 'blocked', storageSuffix: null, identity: 'blocked.never-silent' };
    const { result } = renderHook(() => useWorkflow());
    let id = '';
    act(() => { id = result.current.addWorkflow(wf('w', 'Before the config came', [node('a')])); });
    await tick(600);
    let closing!: Promise<void>;
    act(() => { closing = closeWorkflowTabs([id], closeHost(result, blocked)); });
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    expect(getDialogSnapshot()[0].choices?.map(choice => choice.label)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, 'discard'); await closing; });
    // Closed anyway: it can still be reopened from this page.
    expect(getClosedTabs(blocked).map(entry => entry.name)).toEqual(['Before the config came']);
  });

  it('closes an untouched blank tab without a question and does not remember it', async () => {
    const blocked: BrowserStorageScope = { mode: 'blocked', storageSuffix: null, identity: 'blocked.never-silent.blank' };
    const { result } = renderHook(() => useWorkflow());
    act(() => { result.current.addTab(); });
    await tick(600);
    await act(async () => { await closeWorkflowTabs([result.current.activeWorkflow.id!], closeHost(result, blocked)); });
    expect(getDialogSnapshot()).toEqual([]);
    expect(getClosedTabs(blocked)).toEqual([]);
  });
});

describe('two windows of the editor', () => {
  it('keep each other\'s closed workflows: the list is read again before every change and on the storage event', async () => {
    const scope = freshScope();
    const at = Date.now();
    const closed = (key: string, name: string): ClosedTab => ({
      key, id: key, name, index: 0, viewport: null, closedAt: at, content: true, workflow: wf(key, name, [node('a')]),
    });
    rememberClosedTabs([closed('a1', 'Closed in A')], scope);
    expect(getClosedTabs(scope).map(entry => entry.name)).toEqual(['Closed in A']);
    // The second window is another copy of the module over the same storage.
    vi.resetModules();
    const windowB = { ...await import('../features/workflow/closedTabs'), ...await import('../features/workflow/closedTabWrites') };
    expect(windowB.getClosedTabs(scope).map(entry => entry.name)).toEqual(['Closed in A']);
    windowB.rememberClosedTabs([{ ...closed('b1', 'Closed in B'), closedAt: at + 1 }], scope);
    window.dispatchEvent(new StorageEvent('storage', { key: `${CLOSED_TABS_KEY}${scope.storageSuffix}` }));
    expect(getClosedTabs(scope).map(entry => entry.name)).toEqual(['Closed in B', 'Closed in A']);
    rememberClosedTabs([{ ...closed('a2', 'Closed in A later'), closedAt: at + 2 }], scope);
    expect(storedClosed(scope)).toEqual(['Closed in A later', 'Closed in B', 'Closed in A']);
  });
});

describe('the list of earlier versions', () => {
  const recent = (at: number): ClosedTab => ({
    key: 'recent', id: 'recent', name: 'Closed after the update', index: 0, viewport: null, closedAt: at + 10, content: true,
    workflow: wf('recent', 'Closed after the update', [node('r')]),
  });

  it('is listed as it is, and the first change moves it into the new layout, entry by entry', () => {
    const scope = freshScope();
    const at = Date.now();
    localStorage.setItem(`${LEGACY_CLOSED_TABS_KEY}${scope.storageSuffix}`, JSON.stringify([
      { key: 'w1:1', id: 'w1', name: 'Closed before the update', index: 2, viewport: { x: 1, y: 2, scale: 1 }, closedAt: at, workflow: wf('w1', 'Closed before the update', [node('a')]) },
      { key: 'row:1', id: 'row-1', name: 'A cloud row', index: 0, viewport: null, closedAt: at - 1 },
    ]));
    expect(getClosedTabs(scope).map(entry => [entry.name, entry.content, entry.index])).toEqual([
      ['Closed before the update', true, 2], ['A cloud row', false, 0],
    ]);
    rememberClosedTabs([recent(at)], scope);
    expect(localStorage.getItem(`${LEGACY_CLOSED_TABS_KEY}${scope.storageSuffix}`)).toBeNull();
    expect(storedClosed(scope)).toEqual(['Closed after the update', 'Closed before the update', 'A cloud row']);
    expect(takeClosedTabs(['w1:1'], scope)[0].workflow?.nodes.map(item => item.id)).toEqual(['a']);
  });

  it('keeps what does not fit where it was, and lists it for this page', () => {
    const scope = freshScope();
    const at = Date.now();
    localStorage.setItem(`${LEGACY_CLOSED_TABS_KEY}${scope.storageSuffix}`, JSON.stringify([
      { key: 'big:1', id: 'big', name: 'Too big to move', index: 0, viewport: null, closedAt: at, workflow: wf('big', 'Too big to move', [node('a', { s: 'x'.repeat(5000) })]) },
      { key: 'small:1', id: 'small', name: 'Small', index: 1, viewport: null, closedAt: at - 1, workflow: wf('small', 'Small', [node('b')]) },
    ]));
    refuseClosedWorkflowsOver(2000);
    rememberClosedTabs([recent(at)], scope);
    vi.restoreAllMocks();
    expect(getClosedTabs(scope).map(entry => entry.name)).toEqual(['Closed after the update', 'Too big to move', 'Small']);
    expect(storedClosed(scope)).toEqual(['Closed after the update', 'Small']);
    const legacy = JSON.parse(localStorage.getItem(`${LEGACY_CLOSED_TABS_KEY}${scope.storageSuffix}`)!) as ClosedTab[];
    expect(legacy.map(entry => entry.name)).toEqual(['Too big to move']);
    // Taken from this page, it leaves that list too.
    expect(takeClosedTabs(['big:1'], scope)[0].workflow?.name).toBe('Too big to move');
    expect(localStorage.getItem(`${LEGACY_CLOSED_TABS_KEY}${scope.storageSuffix}`)).toBeNull();
  });
});

describe('Recently closed', () => {
  function closedEntries(scope: BrowserStorageScope, count: number) {
    const at = Date.now();
    rememberClosedTabs(Array.from({ length: count }, (_, index) => ({
      key: `w${index}`, id: `w${index}`, name: `Workflow ${index + 1}`, index, viewport: null, closedAt: at + index, content: true,
      workflow: wf(`w${index}`, `Workflow ${index + 1}`, [node('a')]),
    })), scope);
  }

  it('says how many there are, reopens one, and removes one with Undo in the dialog', async () => {
    vi.useRealTimers();
    const scope = freshScope();
    closedEntries(scope, 25);
    const reopened: string[] = [];
    const onClose = vi.fn();
    render(<RecentlyClosedDialog scope={scope} onReopen={key => reopened.push(key)} onClose={onClose} />);
    const dialog = screen.getByRole('dialog', { name: 'Recently closed' });
    expect(within(dialog).getByText(/^25 closed workflows\./)).toBeInTheDocument();
    expect(within(dialog).getAllByRole('listitem')).toHaveLength(25);

    fireEvent.click(within(dialog).getByRole('button', { name: 'Reopen Workflow 25' }));
    expect(reopened).toEqual(['w24']);
    expect(onClose).toHaveBeenCalled();

    fireEvent.click(within(dialog).getByRole('button', { name: 'Remove Workflow 3' }));
    expect(within(dialog).getByText(/^24 closed workflows\./)).toBeInTheDocument();
    expect(storedClosed(scope)).not.toContain('Workflow 3');
    // The removal is said in the dialog, which covers the page, with Undo.
    const said = within(dialog).getByRole('status');
    expect(said).toHaveTextContent('Removed “Workflow 3” from Recently closed');
    fireEvent.click(within(said).getByRole('button', { name: 'Undo' }));
    expect(within(dialog).queryByRole('status')).not.toBeInTheDocument();
    expect(within(dialog).getByText(/^25 closed workflows\./)).toBeInTheDocument();
    expect(takeClosedTabs(['w2'], scope)[0].workflow?.name).toBe('Workflow 3');
  });

  it('asks before Remove all, and Cancel removes nothing', async () => {
    vi.useRealTimers();
    const scope = freshScope();
    closedEntries(scope, 3);
    render(<><RecentlyClosedDialog scope={scope} onReopen={vi.fn()} onClose={vi.fn()} /><ConfirmDialogHost /></>);
    fireEvent.click(screen.getByRole('button', { name: 'Remove all' }));
    const question = await screen.findByRole('dialog', { name: 'Remove all 3 closed workflows?' });
    expect(question).toHaveTextContent('They can no longer be reopened afterwards.');
    fireEvent.click(within(question).getByRole('button', { name: 'Cancel' }));
    expect(getClosedTabs(scope)).toHaveLength(3);

    fireEvent.click(screen.getByRole('button', { name: 'Remove all' }));
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Remove all 3 closed workflows?' })).getByRole('button', { name: 'Remove all' }));
    await vi.waitFor(() => expect(getClosedTabs(scope)).toEqual([]));
    expect(screen.getByText('No closed workflows.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Remove all' })).toBeDisabled();
    expect(Object.keys(localStorage).filter(key => key.startsWith(CLOSED_TAB_CONTENT_KEY))).toEqual([]);
  });
});
