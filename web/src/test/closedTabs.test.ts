import i18n from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CLOSE_UNDO_MS, closeWorkflowTabs, type TabCloseHost } from '../features/workflow/closeTabs';
import {
  CLOSED_ROW_MAX_AGE_MS, CLOSED_TAB_CONTENT_KEY, CLOSED_TABS_KEY, MAX_CLOSED_ROWS, getClosedTabs, type ClosedTab,
} from '../features/workflow/closedTabs';
import { ORPHAN_CONTENT_AGE_MS, rememberClosedTabs, takeClosedTabs } from '../features/workflow/closedTabWrites';
import { workflowDocuments } from '../features/workflow/documents';
import { isSubstantiveDraft, type OpenWorkflow } from '../features/workflow/openWorkflow';
import type { TabSaveState } from '../features/workflow/saveState';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { setRuns } from '../state/runs';
import type { BrowserStorageScope } from '../utils/browserStorageScope';
import '../i18n';

let scopeCount = 0;
/** A fresh account for every test: the list is kept per account, in this page and in storage. */
function freshScope(): BrowserStorageScope {
  scopeCount += 1;
  return { mode: 'cloud', storageSuffix: `.test${scopeCount}`, identity: `.test${scopeCount}` };
}

function workflow(id: string, nodes = 1): OpenWorkflow {
  return {
    id, version: '2.0', app: 'bionodulo', name: `Flow ${id}`, description: '', edges: [], outputs: {}, parameters: [],
    nodes: Array.from({ length: nodes }, (_, index) => ({ id: `${id}-${index}`, type: 'string', position: [0, 0], params: {} })),
  };
}

function entry(id: string, closedAt: number, index = 0): ClosedTab {
  return { key: `${id}:${closedAt}`, id, name: `Flow ${id}`, index, viewport: null, closedAt, content: true, workflow: workflow(id) };
}

/** A cloud workflow, remembered by its row's id. */
function rowEntry(id: string, closedAt: number): ClosedTab {
  return { key: `${id}:${closedAt}`, id, name: `Flow ${id}`, index: 0, viewport: null, closedAt, content: false };
}

/** The browser refuses to store a closed workflow, as a full storage does. */
function refuseClosedWorkflows() {
  const realSet = Storage.prototype.setItem;
  return vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function (this: Storage, key: string, value: string) {
    if (key.startsWith(CLOSED_TAB_CONTENT_KEY)) throw new DOMException('quota', 'QuotaExceededError');
    return realSet.call(this, key, value);
  });
}

/** An editor with these tabs, whose stored state each test chooses. */
function host(tabs: OpenWorkflow[], scope: BrowserStorageScope, states: Record<string, TabSaveState> = {}, cloud = false) {
  const open = [...tabs];
  const reopened: ClosedTab[][] = [];
  const value: TabCloseHost & { open: OpenWorkflow[]; reopened: ClosedTab[][]; saved: string[]; archives: string[][] } = {
    open,
    reopened,
    saved: [],
    archives: [],
    get workflows() { return open; },
    scope,
    t: i18n.t.bind(i18n),
    cloud,
    saveStateOf: id => states[id] ?? 'saved',
    isCloudRow: id => id.startsWith('row-'),
    save: async wf => {
      value.saved.push(wf.id);
      states[wf.id] = 'saved';
    },
    // A local tab is kept as a downloaded copy, as the shell's tab actions do (app/useTabActions.ts).
    keptAsDownload: state => !cloud && state !== 'pending',
    saveCopies: async workflows => {
      value.archives.push(workflows.map(wf => wf.id));
    },
    close: ids => {
      for (const id of ids) open.splice(open.findIndex(wf => wf.id === id), 1);
    },
    reopen: entries => {
      reopened.push([...entries]);
      for (const closed of [...entries].sort((a, b) => a.index - b.index)) open.splice(closed.index, 0, closed.workflow ?? workflow(closed.id));
    },
  };
  return value;
}

beforeEach(() => {
  dismissAllNotifications();
  workflowDocuments.reset();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
  for (const request of getDialogSnapshot()) resolveDialog(request.id, null);
});

describe('stored workflows the list does not name', () => {
  it('are removed once they are old enough that no other window is still writing them', () => {
    const scope = freshScope();
    const prefix = `${CLOSED_TAB_CONTENT_KEY}${scope.storageSuffix}:`;
    const now = Date.now();
    // A page died between writing an entry's workflow and writing the index.
    localStorage.setItem(`${prefix}wf-old:${now - ORPHAN_CONTENT_AGE_MS - 1000}:1`, JSON.stringify(workflow('wf-old')));
    // Another window is between those two writes now.
    localStorage.setItem(`${prefix}wf-new:${now - 1000}:1`, JSON.stringify(workflow('wf-new')));
    // Another account's leftovers are not this one's to remove.
    const other = freshScope();
    localStorage.setItem(`${CLOSED_TAB_CONTENT_KEY}${other.storageSuffix}:wf-x:${now - ORPHAN_CONTENT_AGE_MS - 1000}:1`, '{}');

    const entry: ClosedTab = { key: `a:${now}:9`, id: 'a', name: 'Flow a', index: 0, viewport: null, closedAt: now, content: true, workflow: workflow('a') };
    rememberClosedTabs([entry], scope);

    const stored = Object.keys(localStorage).filter(key => key.startsWith(CLOSED_TAB_CONTENT_KEY));
    expect(stored.sort()).toEqual([
      `${CLOSED_TAB_CONTENT_KEY}${other.storageSuffix}:wf-x:${now - ORPHAN_CONTENT_AGE_MS - 1000}:1`,
      `${prefix}a:${now}:9`,
      `${prefix}wf-new:${now - 1000}:1`,
    ].sort());
  });
});

describe('the list of closed tabs', () => {
  it('keeps every closed workflow, newest first, per account, also after a reload; cloud rows only the newest 20', () => {
    const scope = freshScope();
    const other = freshScope();
    const now = Date.now();
    for (let index = 0; index < 30; index += 1) rememberClosedTabs([entry(`w${index}`, now + index)], scope);
    for (let index = 0; index < MAX_CLOSED_ROWS + 5; index += 1) rememberClosedTabs([rowEntry(`row-${index}`, now - 1000 + index)], scope);
    const list = getClosedTabs(scope);
    expect(list.filter(item => item.content).map(item => item.id)).toEqual(Array.from({ length: 30 }, (_, index) => `w${29 - index}`));
    expect(list.filter(item => !item.content)).toHaveLength(MAX_CLOSED_ROWS);
    expect(list.filter(item => !item.content).at(-1)?.id).toBe('row-5');
    expect(getClosedTabs(other)).toEqual([]);
    // What a reload reads: the index, and each workflow under a key of its own.
    const stored = JSON.parse(localStorage.getItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`) || '[]') as ClosedTab[];
    expect(stored.map(item => item.id)).toEqual(list.map(item => item.id));
    expect(stored.some(item => 'workflow' in item)).toBe(false);
    expect(JSON.parse(localStorage.getItem(`${CLOSED_TAB_CONTENT_KEY}${scope.storageSuffix}:${list[0].key}`)!).id).toBe('w29');
  });

  it('ends a cloud row after 30 days when it is read, and never a closed workflow', () => {
    const scope = freshScope();
    const now = Date.now();
    rememberClosedTabs([entry('old-work', now - CLOSED_ROW_MAX_AGE_MS - 60_000)], scope);
    localStorage.setItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`, JSON.stringify([
      ...JSON.parse(localStorage.getItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`)!),
      rowEntry('recent', now - 1000),
      rowEntry('old', now - CLOSED_ROW_MAX_AGE_MS - 1000),
      { broken: true },
    ]));
    const fresh = freshScope();
    localStorage.setItem(`${CLOSED_TABS_KEY}${fresh.storageSuffix}`, localStorage.getItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`)!);
    expect(getClosedTabs(fresh).map(item => item.id)).toEqual(['recent', 'old-work']);
  });

  it('gives an entry back with its workflow when it is taken to be opened again', () => {
    const scope = freshScope();
    const now = Date.now();
    rememberClosedTabs([entry('a', now), entry('b', now + 1)], scope);
    const [taken] = takeClosedTabs([`a:${now}`], scope);
    expect(taken.workflow?.id).toBe('a');
    expect(getClosedTabs(scope).map(item => item.id)).toEqual(['b']);
    expect(localStorage.getItem(`${CLOSED_TAB_CONTENT_KEY}${scope.storageSuffix}:a:${now}`)).toBeNull();
  });

  it('keeps for this page what cannot be stored, and says which', () => {
    const blocked: BrowserStorageScope = { mode: 'blocked', storageSuffix: null, identity: 'blocked.test' };
    const at = Date.now();
    expect([...rememberClosedTabs([entry('a', at), rowEntry('row-a', at)], blocked)]).toEqual([`a:${at}`]);
    expect(getClosedTabs(blocked).map(item => item.id).sort()).toEqual(['a', 'row-a']);

    const scope = freshScope();
    const refusing = refuseClosedWorkflows();
    const now = Date.now();
    expect([...rememberClosedTabs([entry('b', now)], scope)]).toEqual([`b:${now}`]);
    refusing.mockRestore();
    expect(getClosedTabs(scope).map(item => item.id)).toEqual(['b']);
    expect(takeClosedTabs([`b:${now}`], scope)[0].workflow?.id).toBe('b');
  });
});

describe('closing tabs', () => {
  it('closes stored tabs without a question, remembers those with work at their places, and a cloud row by its id', async () => {
    const scope = freshScope();
    workflowDocuments.setViewport('b', { x: 10, y: 20, scale: 0.5 });
    // An untouched blank tab: no node, the default name.
    const blank = { ...workflow('empty', 0), name: 'Untitled' };
    const editor = host([workflow('a'), workflow('b'), blank, workflow('row-1')], scope);
    await closeWorkflowTabs(['b', 'empty', 'row-1'], editor);
    expect(getDialogSnapshot()).toEqual([]);
    expect(editor.open.map(wf => wf.id)).toEqual(['a']);
    const list = getClosedTabs(scope);
    expect(list.map(item => [item.id, item.index])).toEqual([['b', 1], ['row-1', 3]]);
    expect(list[0].viewport).toEqual({ x: 10, y: 20, scale: 0.5 });
    expect(list.map(item => item.content)).toEqual([true, false]);
    expect(takeClosedTabs([list[0].key], scope)[0].workflow?.id).toBe('b');
  });

  it('shows "Closed N tabs" with an Undo that brings every one back at its place, for ten seconds', async () => {
    const scope = freshScope();
    const tabs = Array.from({ length: 14 }, (_, index) => workflow(`t${index}`));
    const editor = host(tabs, scope);
    await closeWorkflowTabs(tabs.filter(wf => wf.id !== 't5').map(wf => wf.id), editor);
    expect(editor.open.map(wf => wf.id)).toEqual(['t5']);
    const notice = getNotificationsSnapshot().find(item => item.title === 'Closed 13 tabs');
    expect(notice?.duration).toBe(CLOSE_UNDO_MS);
    expect(notice?.actions.map(action => action.label)).toEqual(['Undo']);
    notice!.actions[0].onClick(notice!.id);
    expect(editor.reopened).toHaveLength(1);
    expect(editor.open.map(wf => wf.id)).toEqual(tabs.map(wf => wf.id));
    // What was brought back is no longer a closed tab.
    expect(getClosedTabs(scope)).toEqual([]);
  });

  it('takes the Undo of a batch away once one of its tabs is reopened on its own', async () => {
    const scope = freshScope();
    const tabs = ['a', 'b', 'c', 'd'].map(id => workflow(id));
    const editor = host(tabs, scope);
    await closeWorkflowTabs(['a', 'b', 'c'], editor);
    expect(getNotificationsSnapshot().map(item => item.title)).toEqual(['Closed 3 tabs']);
    // Reopened from the File menu, the palette or Recently closed.
    const [entry] = getClosedTabs(scope).filter(item => item.id === 'b');
    takeClosedTabs([entry.key], scope);
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('says that a tab with work in it closed, that its run goes on, and reopens it at its place', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope());
    setRuns([{ run_id: 'r', workflow_id: 'a', status: 'running', workflow_name: 'Flow a', node_statuses: [], node_outputs: {}, execution_plan: [], previews: {}, artifacts: {} }]);
    await closeWorkflowTabs(['a'], editor);
    const [notice, ...others] = getNotificationsSnapshot();
    expect(others).toEqual([]);
    expect(notice).toMatchObject({ title: '“Flow a” is closed', message: 'Its run goes on.' });
    expect(notice.actions.map(action => action.label)).toEqual(['Reopen']);
    notice.actions[0].onClick(notice.id);
    expect(editor.open.map(wf => wf.id)).toEqual(['a', 'b']);
    // Another workflow's run is not this one's.
    dismissAllNotifications();
    await closeWorkflowTabs(['b'], editor);
    expect(getNotificationsSnapshot()[0].message).toBeUndefined();
    setRuns([]);
  });

  it('closes a blank tab that nobody touched without a word, also a numbered one', async () => {
    const editor = host([{ ...workflow('a', 0), name: 'Untitled (2)' }, workflow('b')], freshScope());
    await closeWorkflowTabs(['a'], editor);
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('takes an empty stored workflow without a name for work', () => {
    expect(isSubstantiveDraft({ ...workflow('a', 0), name: undefined as unknown as string })).toBe(true);
    expect(isSubstantiveDraft({ ...workflow('a', 0), name: 'Untitled' })).toBe(false);
  });

  it('waits for a save on its way, then closes without a question', async () => {
    const scope = freshScope();
    const editor = host([workflow('a'), workflow('b')], scope, { a: 'saving' });
    await closeWorkflowTabs(['a'], editor);
    expect(editor.saved).toEqual(['a']);
    expect(getDialogSnapshot()).toEqual([]);
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
  });

  it('closes a local tab whose last write was refused without a question once Recently closed keeps it', async () => {
    const scope = freshScope();
    const editor = host([workflow('a'), workflow('b')], scope, { a: 'error' });
    await closeWorkflowTabs(['a'], editor);
    expect(getDialogSnapshot()).toEqual([]);
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
    expect(getClosedTabs(scope).map(item => item.id)).toEqual(['a']);
  });

  it('asks once, naming the tab, about a tab this computer could not store nor keep, and Cancel keeps it', async () => {
    const scope = freshScope();
    const editor = host([workflow('a'), workflow('b')], scope, { a: 'error' });
    refuseClosedWorkflows();
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    const [dialog] = getDialogSnapshot();
    expect(dialog.title).toBe('Close “Flow a”?');
    expect(dialog.message).toBe('This workflow could not be saved on this computer.');
    expect(dialog.choices?.map(choice => choice.label)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
    resolveDialog(dialog.id, 'cancel');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['a', 'b']);
    // A tab that stays open is no closed tab.
    expect(getClosedTabs(scope)).toEqual([]);
  });

  it('saves a copy and then closes when that is the answer', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'error' });
    refuseClosedWorkflows();
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    expect(editor.saved).toEqual(['a']);
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
  });

  it('saves the copies of several tabs as one download, then closes them', async () => {
    const editor = host([workflow('a'), workflow('b'), workflow('c'), workflow('d')], freshScope(), { a: 'error', b: 'error', c: 'error' });
    refuseClosedWorkflows();
    const closing = closeWorkflowTabs(['a', 'b', 'c'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    expect(getDialogSnapshot()[0].title).toBe('Close 3 workflows?');
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    // One file for the three, not three downloads at once.
    expect(editor.archives).toEqual([['a', 'b', 'c']]);
    expect(editor.saved).toEqual([]);
    expect(editor.open.map(wf => wf.id)).toEqual(['d']);
  });

  it('keeps every tab of a batch open when its one download could not be made', async () => {
    const editor = host([workflow('a'), workflow('b'), workflow('c')], freshScope(), { a: 'error', b: 'error' });
    editor.saveCopies = async () => { throw new Error('download refused'); };
    refuseClosedWorkflows();
    const closing = closeWorkflowTabs(['a', 'b'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['a', 'b', 'c']);
  });

  it('keeps open a cloud tab whose save did not go through', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'conflict' }, true);
    editor.save = async () => { /* the copy could not be made */ };
    const closing = closeWorkflowTabs(['a', 'b'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    expect(getDialogSnapshot()[0].choices?.map(choice => choice.label)).toEqual(['Discard', 'Cancel', 'Save']);
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['a']);
  });

  it('keeps open a cloud draft this browser cannot keep once closed when its save stored nothing', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'pending' }, true);
    // The save queue is not running: the save returns without storing the draft.
    editor.save = async () => undefined;
    refuseClosedWorkflows();
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['a', 'b']);
  });

  it('discards when asked to', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'gone' }, true);
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'discard');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
  });
});
