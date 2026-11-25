import i18n from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CLOSE_UNDO_MS, closeWorkflowTabs, type TabCloseHost } from '../features/workflow/closeTabs';
import {
  CLOSED_TAB_MAX_AGE_MS, CLOSED_TABS_KEY, MAX_CLOSED_TABS,
  forgetClosedTabs, getClosedTabs, rememberClosedTabs, releaseClosedTabStorage, type ClosedTab,
} from '../features/workflow/closedTabs';
import { workflowDocuments } from '../features/workflow/documents';
import type { OpenWorkflow } from '../features/workflow/openWorkflow';
import type { TabSaveState } from '../features/workflow/saveState';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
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
    id, version: '2.0', app: 'bionodulo', name: `Flow ${id}`, description: '', edges: [], groups: [], outputs: {}, parameters: [],
    nodes: Array.from({ length: nodes }, (_, index) => ({ id: `${id}-${index}`, type: 'string', position: [0, 0], params: {} })),
  };
}

function entry(id: string, closedAt: number, index = 0): ClosedTab {
  return { key: `${id}:${closedAt}`, id, name: `Flow ${id}`, index, viewport: null, closedAt, workflow: workflow(id) };
}

/** An editor with these tabs, whose stored state each test chooses. */
function host(tabs: OpenWorkflow[], scope: BrowserStorageScope, states: Record<string, TabSaveState> = {}) {
  const open = [...tabs];
  const reopened: ClosedTab[][] = [];
  const value: TabCloseHost & { open: OpenWorkflow[]; reopened: ClosedTab[][]; saved: string[] } = {
    open,
    reopened,
    saved: [],
    get workflows() { return open; },
    scope,
    t: i18n.t.bind(i18n),
    saveStateOf: id => states[id] ?? 'saved',
    isCloudRow: id => id.startsWith('row-'),
    save: async wf => {
      value.saved.push(wf.id);
      states[wf.id] = 'saved';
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
  for (const request of getDialogSnapshot()) resolveDialog(request.id, null);
});

describe('the list of closed tabs', () => {
  it('keeps the newest first, at most 20, per account, also after a reload', () => {
    const scope = freshScope();
    const other = freshScope();
    const now = Date.now();
    for (let index = 0; index < MAX_CLOSED_TABS + 5; index += 1) rememberClosedTabs([entry(`w${index}`, now + index)], scope);
    const list = getClosedTabs(scope);
    expect(list).toHaveLength(MAX_CLOSED_TABS);
    expect(list[0].id).toBe(`w${MAX_CLOSED_TABS + 4}`);
    expect(list[MAX_CLOSED_TABS - 1].id).toBe('w5');
    expect(getClosedTabs(other)).toEqual([]);
    // What a reload reads.
    const stored = JSON.parse(localStorage.getItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`) || '[]') as ClosedTab[];
    expect(stored.map(item => item.id)).toEqual(list.map(item => item.id));
  });

  it('drops entries older than 30 days when it is read', () => {
    const scope = freshScope();
    const now = Date.now();
    localStorage.setItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`, JSON.stringify([
      entry('recent', now - 1000),
      entry('old', now - CLOSED_TAB_MAX_AGE_MS - 1000),
      { broken: true },
    ]));
    expect(getClosedTabs(scope).map(item => item.id)).toEqual(['recent']);
  });

  it('forgets the entries that are opened again', () => {
    const scope = freshScope();
    const now = Date.now();
    rememberClosedTabs([entry('a', now), entry('b', now + 1)], scope);
    forgetClosedTabs([`a:${now}`], scope);
    expect(getClosedTabs(scope).map(item => item.id)).toEqual(['b']);
  });

  it('keeps them for this page when nothing can be stored, and gives its storage up to the open tabs', () => {
    const blocked: BrowserStorageScope = { mode: 'blocked', storageSuffix: null, identity: 'blocked.test' };
    rememberClosedTabs([entry('a', Date.now())], blocked);
    expect(getClosedTabs(blocked).map(item => item.id)).toEqual(['a']);

    const scope = freshScope();
    rememberClosedTabs([entry('b', Date.now())], scope);
    expect(releaseClosedTabStorage()).toBe(true);
    expect(localStorage.getItem(`${CLOSED_TABS_KEY}${scope.storageSuffix}`)).toBeNull();
    expect(getClosedTabs(scope).map(item => item.id)).toEqual(['b']);
  });
});

describe('closing tabs', () => {
  it('closes stored tabs without a question, remembers those with a node at their places, and a cloud row by its id', async () => {
    const scope = freshScope();
    workflowDocuments.setViewport('b', { x: 10, y: 20, scale: 0.5 });
    const editor = host([workflow('a'), workflow('b'), workflow('empty', 0), workflow('row-1')], scope);
    await closeWorkflowTabs(['b', 'empty', 'row-1'], editor);
    expect(getDialogSnapshot()).toEqual([]);
    expect(editor.open.map(wf => wf.id)).toEqual(['a']);
    const list = getClosedTabs(scope);
    expect(list.map(item => [item.id, item.index])).toEqual([['b', 1], ['row-1', 3]]);
    expect(list[0].viewport).toEqual({ x: 10, y: 20, scale: 0.5 });
    expect(list[0].workflow?.id).toBe('b');
    expect(list[1].workflow).toBeUndefined();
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

  it('closes a single tab without a toast', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope());
    await closeWorkflowTabs(['a'], editor);
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('waits for a save on its way, then closes without a question', async () => {
    const scope = freshScope();
    const editor = host([workflow('a'), workflow('b')], scope, { a: 'saving' });
    await closeWorkflowTabs(['a'], editor);
    expect(editor.saved).toEqual(['a']);
    expect(getDialogSnapshot()).toEqual([]);
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
  });

  it('asks once, naming the tab, about a tab this computer could not store, and Cancel keeps it', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'error' });
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    const [dialog] = getDialogSnapshot();
    expect(dialog.title).toBe('Close “Flow a”?');
    expect(dialog.message).toBe('This workflow could not be saved on this computer.');
    expect(dialog.choices?.map(choice => choice.label)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
    resolveDialog(dialog.id, 'cancel');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['a', 'b']);
  });

  it('saves a copy and then closes when that is the answer', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'error' });
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    expect(editor.saved).toEqual(['a']);
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
  });

  it('keeps open a tab whose save did not go through', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'conflict' });
    editor.save = async () => { /* the copy could not be made */ };
    const closing = closeWorkflowTabs(['a', 'b'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    expect(getDialogSnapshot()[0].choices?.map(choice => choice.label)).toEqual(['Discard', 'Cancel', 'Save']);
    resolveDialog(getDialogSnapshot()[0].id, 'save');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['a']);
  });

  it('discards when asked to', async () => {
    const editor = host([workflow('a'), workflow('b')], freshScope(), { a: 'gone' });
    const closing = closeWorkflowTabs(['a'], editor);
    await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    resolveDialog(getDialogSnapshot()[0].id, 'discard');
    await closing;
    expect(editor.open.map(wf => wf.id)).toEqual(['b']);
  });
});
