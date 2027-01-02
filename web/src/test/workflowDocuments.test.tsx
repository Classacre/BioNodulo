import { act, renderHook, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DocumentHistory, WorkflowDocuments, useSaveStatus } from '../features/workflow/documents';
import '../features/workflow/roomSteps';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import type { Workflow, WorkflowNode } from '../types';
import { LOCAL_BROWSER_STORAGE_SCOPE, resolveBrowserStorageScope } from '../utils/browserStorageScope';

function node(id: string, x = 0): WorkflowNode {
  return { id, type: 'string', position: [x, 0], params: {} };
}

function workflow(id: string, nodes: WorkflowNode[] = [node(`${id}-first`)]): Workflow {
  return { id, name: id, version: '2.0', app: 'bionodulo', description: '', nodes, edges: [], parameters: [], outputs: {} };
}

const VIEW = { x: 1, y: 2, scale: 1 };

/** Tabs with an undo history each, edited the way the canvas and the shell edit them. */
function editor(documents: WorkflowDocuments, ids: string[]) {
  return renderHook(({ owner }) => {
    const [tabs, setTabs] = useState(() => ids.map(id => workflow(id)));
    const [active, setActive] = useState(0);
    const open = tabs[active];
    const history = useOwnedWorkflowHistory({
      documents, owner, documentId: open.id!, workflow: open, getViewport: () => VIEW,
      apply: value => setTabs(all => all.map((tab, index) => (index === active ? { ...tab, ...value } : tab))),
    });
    const edit = (nodes: WorkflowNode[]) => {
      if (!history.queuePatch({ nodes })) return;
      setTabs(all => all.map((tab, index) => (index === active ? { ...tab, nodes } : tab)));
    };
    const add = (id: string) => edit([...open.nodes, node(id)]);
    return { tabs, open, history, edit, add, show: setActive, setTabs };
  }, { initialProps: { owner: 'owner-a' as unknown } });
}

const nodeIds = (wf: Workflow) => wf.nodes.map(item => item.id);

describe('undo history per open document', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('keeps a tab\'s undo steps while another tab is on screen', () => {
    const { result } = editor(new WorkflowDocuments(), ['a', 'b']);
    act(() => { result.current.add('a-second'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => { result.current.add('a-third'); });
    act(() => { result.current.history.pushHistory(); });

    act(() => result.current.show(1));
    act(() => { result.current.add('b-second'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => result.current.show(0));

    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-second']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first']);
    act(() => result.current.history.redo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-second']);
    // Tab B was not touched by any of it, and still has its own step.
    expect(nodeIds(result.current.tabs[1])).toEqual(['b-first', 'b-second']);
    act(() => result.current.show(1));
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[1])).toEqual(['b-first']);
  });

  it('makes an edit still waiting for its step the last step of the tab that is left', () => {
    const { result } = editor(new WorkflowDocuments(), ['a', 'b']);
    act(() => { result.current.add('a-second'); });
    // No push: the 350 ms debounce has not run when the tab changes.
    act(() => result.current.show(1));
    act(() => { vi.advanceTimersByTime(500); });
    act(() => result.current.show(0));
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first']);
    act(() => result.current.history.redo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-second']);
  });

  it('rejects a callback of the tab that was left until that tab is on screen again', () => {
    const { result } = editor(new WorkflowDocuments(), ['a', 'b']);
    const onA = result.current.history;
    act(() => result.current.show(1));
    expect(onA.isCurrent()).toBe(false);
    expect(onA.queuePatch({ nodes: [] })).toBe(false);
    act(() => result.current.show(0));
    expect(onA.isCurrent()).toBe(true);
  });

  it('records what changed while a tab was away as a step of its own', () => {
    const { result } = editor(new WorkflowDocuments(), ['a', 'b']);
    act(() => { result.current.add('a-second'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => result.current.show(1));
    // Something fills tab A while B is on screen (a build that is still running).
    act(() => result.current.setTabs(all => all.map(tab => (tab.id === 'a' ? { ...tab, nodes: [...tab.nodes, node('a-built')] } : tab))));
    act(() => result.current.show(0));
    act(() => { result.current.add('a-mine'); });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-second', 'a-built']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-second']);
  });

  it('makes a change that reached the tab on screen from outside, but not from its room, a step of its own: undo takes back only the person\'s edit', () => {
    const { result } = editor(new WorkflowDocuments(), ['a']);
    const fromOutside = (id: string) => act(() => result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: [...tab.nodes, node(id)] }))));
    act(() => { result.current.add('mine-1'); });
    act(() => { result.current.history.pushHistory(); });
    fromOutside('theirs');
    act(() => { result.current.add('mine-2'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'mine-1', 'theirs']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'mine-1']);
  });

  it('gives an edit still waiting for its step that step before an outside change that is not the room\'s, and takes a first outside change as the first step', () => {
    const { result } = editor(new WorkflowDocuments(), ['a']);
    const fromOutside = (id: string) => act(() => result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: [...tab.nodes, node(id)] }))));
    fromOutside('theirs-first');
    expect(result.current.history.canUndo()).toBe(false);
    act(() => { result.current.add('mine'); });
    fromOutside('theirs');
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'theirs-first', 'mine']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'theirs-first']);
    expect(result.current.history.canUndo()).toBe(false);
  });

  /** Tabs of a store whose room changes them, as useWorkflow.updateWorkflowFromRoom does. */
  function editorInRoom() {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    const room = (change: (nodes: WorkflowNode[]) => WorkflowNode[]) => act(() => result.current.setTabs(all => all.map(tab => {
      const next = { ...tab, nodes: change(tab.nodes) };
      documents.noteRoomChange('a', tab, next);
      return next;
    })));
    return { documents, result, room, fromRoom: (id: string) => room(nodes => [...nodes, node(id)]) };
  }

  it('makes a change of the tab\'s room no step: undo takes back the person\'s edits, one after the other, and leaves it', () => {
    const { result, fromRoom } = editorInRoom();
    act(() => { result.current.add('mine-1'); });
    act(() => { result.current.history.pushHistory(); });
    fromRoom('theirs');
    act(() => { result.current.add('mine-2'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'mine-1', 'theirs']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'theirs']);
    expect(result.current.history.canUndo()).toBe(false);
    act(() => { result.current.history.redo(); });
    act(() => { result.current.history.redo(); });
    expect(nodeIds(result.current.tabs[0]).sort()).toEqual(['a-first', 'mine-1', 'mine-2', 'theirs']);
    expect(result.current.history.canRedo()).toBe(false);
  });

  it('gives an edit still waiting for its step that step before a change of the room, which gets none, first or later', () => {
    const { result, fromRoom } = editorInRoom();
    fromRoom('theirs-first');
    expect(result.current.history.canUndo()).toBe(false);
    act(() => { result.current.add('mine'); });
    fromRoom('theirs');
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'theirs-first', 'theirs']);
    expect(result.current.history.canUndo()).toBe(false);
  });

  it('keeps 49 steps of the person\'s, whatever the room does in between', () => {
    const { result, fromRoom } = editorInRoom();
    for (let step = 1; step <= 55; step += 1) {
      act(() => { result.current.add(`mine-${step}`); });
      act(() => { result.current.history.pushHistory(); });
      fromRoom(`theirs-${step}`);
    }
    let undos = 0;
    for (; undos < 80 && result.current.history.canUndo(); undos += 1) act(() => result.current.history.undo());
    expect(undos).toBe(49);
    const ids = nodeIds(result.current.tabs[0]);
    expect(ids.filter(id => id.startsWith('mine'))).toEqual(['mine-1', 'mine-2', 'mine-3', 'mine-4', 'mine-5', 'mine-6']);
    expect(ids.filter(id => id.startsWith('theirs'))).toHaveLength(55);
  });

  it('keeps content that replaces the tab one step, also when the room brought it, and nothing the room does after that', () => {
    const { documents, result, room, fromRoom } = editorInRoom();
    act(() => { result.current.add('mine'); });
    act(() => { result.current.history.pushHistory(); });
    // The tab takes the room it joins.
    act(() => documents.contentReplaced('a'));
    room(() => [node('theirs')]);
    fromRoom('later');
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'mine', 'later']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'later']);
  });

  it('makes no step of what the room did to a tab while another one was on screen, and one of what else filled it', () => {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a', 'b']);
    act(() => { result.current.add('a-mine'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => result.current.show(1));
    act(() => result.current.setTabs(all => all.map(tab => {
      if (tab.id !== 'a') return tab;
      const next = { ...tab, nodes: [...tab.nodes, node('a-theirs')] };
      documents.noteRoomChange('a', tab, next);
      return { ...next, nodes: [...next.nodes, node('a-built')] };
    })));
    act(() => result.current.show(0));
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-mine', 'a-theirs']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-theirs']);
    expect(result.current.history.canUndo()).toBe(false);
  });

  it('makes a newer revision that replaces the content a step: undo goes back to what was there, and no further', () => {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    act(() => { result.current.add('mine-saved'); });
    act(() => { result.current.history.pushHistory(); });
    // An edit still waiting for its step when the newer revision is loaded.
    act(() => { result.current.add('mine-draft'); });
    act(() => {
      documents.contentReplaced('a');
      result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: [node('theirs')] })));
    });
    expect(nodeIds(result.current.open)).toEqual(['theirs']);

    act(() => { result.current.add('after'); });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['theirs']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'mine-saved', 'mine-draft']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'mine-saved']);
    act(() => { result.current.history.redo(); result.current.history.redo(); });
    expect(nodeIds(result.current.open)).toEqual(['theirs']);
  });

  /** The tab takes over what was saved elsewhere, as followSaved does. */
  function takingOver(documents: WorkflowDocuments, result: ReturnType<typeof editor>['result']) {
    return (...nodes: string[]) => act(() => {
      documents.contentReplaced('a', undefined, true);
      result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: nodes.map(id => node(id)) })));
    });
  }

  it('makes one step of what is taken over from elsewhere with nothing of the person\'s in between, so it pushes none of theirs out', () => {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    const takeOver = takingOver(documents, result);
    act(() => { result.current.add('mine'); });
    act(() => { result.current.history.pushHistory(); });
    for (let change = 1; change <= 60; change += 1) takeOver('a-first', 'mine', `theirs-${change}`);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'mine']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first']);
    act(() => { result.current.history.redo(); result.current.history.redo(); });
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'mine', 'theirs-60']);

    // An edit of the person's stays a step between two of them.
    act(() => { result.current.add('later'); });
    takeOver('a-first', 'mine', 'theirs-60', 'later', 'theirs-61');
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'mine', 'theirs-60', 'later']);
  });

  it('keeps within reach of Undo what the person had undone when something was taken over', () => {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    for (const id of ['one', 'two']) {
      act(() => { result.current.add(id); });
      act(() => { result.current.history.pushHistory(); });
    }
    act(() => { result.current.history.undo(); result.current.history.undo(); });
    expect(nodeIds(result.current.open)).toEqual(['a-first']);
    takingOver(documents, result)('a-first', 'theirs');
    const back: string[][] = [];
    while (result.current.history.canUndo()) {
      act(() => result.current.history.undo());
      back.push(nodeIds(result.current.open));
    }
    expect(back).toEqual([['a-first'], ['a-first', 'one', 'two'], ['a-first', 'one'], ['a-first']]);
  });

  it('says so when an undo takes back what came from elsewhere, and Redo brings it again', async () => {
    vi.useRealTimers();
    dismissAllNotifications();
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    act(() => { result.current.add('mine'); });
    act(() => { result.current.history.pushHistory(); });
    takingOver(documents, result)('a-first', 'mine', 'theirs');
    act(() => result.current.history.undo());
    await waitFor(() => expect(getNotificationsSnapshot().map(item => item.title)).toEqual(['That took back what was changed elsewhere']));
    const [redo] = getNotificationsSnapshot()[0].actions;
    expect(redo.label).toBe('Redo');
    act(() => redo.onClick('workflow-changed'));
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'mine', 'theirs']);

    // One's own step is taken back without a word.
    dismissAllNotifications();
    act(() => { result.current.add('later'); });
    act(() => result.current.history.undo());
    await new Promise(resolve => { setTimeout(resolve, 20); });
    expect(getNotificationsSnapshot()).toEqual([]);
  });

  it('takes the same graph in other arrays without a step, and compares arrays again on the next render', () => {
    const start = workflow('a', [{ ...node('n'), ui: { paramsExpanded: false } }]);
    const history = new DocumentHistory(start);
    const opened = { ...start, nodes: [{ ...start.nodes[0], ui: { paramsExpanded: true } }] };
    history.takeOutside(opened, () => VIEW);
    expect(history.canUndo).toBe(false);
    expect(history.latest().nodes).toBe(opened.nodes);
  });

  it('never goes back past the content a tab opened with to the blank it showed before, also after a newer revision', () => {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    // The tab showed a blank placeholder under its id until its content arrived.
    act(() => result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: [] }))));
    act(() => result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: [node('loaded')] }))));
    expect(result.current.history.canUndo()).toBe(false);
    act(() => {
      documents.contentReplaced('a');
      result.current.setTabs(all => all.map(tab => ({ ...tab, nodes: [node('newer')] })));
    });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['loaded']);
    expect(result.current.history.canUndo()).toBe(false);
  });

  it('drops every history when the owner changes', () => {
    const { result, rerender } = editor(new WorkflowDocuments(), ['a', 'b']);
    act(() => { result.current.add('a-second'); });
    act(() => { result.current.history.pushHistory(); });
    const before = result.current.history;
    rerender({ owner: 'owner-b' });
    expect(before.isCurrent()).toBe(false);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['a-first', 'a-second']);
  });

  it('keeps the steps of 20 documents and drops those of the one opened longest ago', () => {
    const documents = new WorkflowDocuments();
    const ids = Array.from({ length: 21 }, (_, index) => `doc-${index}`);
    const { result } = editor(documents, ids);
    for (let index = 0; index < ids.length; index += 1) {
      act(() => result.current.show(index));
      act(() => { result.current.add(`${ids[index]}-second`); });
      act(() => { result.current.history.pushHistory(); });
    }
    act(() => result.current.show(1));
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[1])).toEqual(['doc-1-first']);
    // doc-0 was opened first and never again: its steps are gone, its content is not.
    act(() => result.current.show(0));
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.tabs[0])).toEqual(['doc-0-first', 'doc-0-second']);
  });

  it('makes several changes one step between begin and end, after any edit that was still waiting', () => {
    const { result } = editor(new WorkflowDocuments(), ['a']);
    act(() => { result.current.add('typed'); });
    act(() => {
      result.current.history.begin();
      result.current.edit([...result.current.open.nodes, node('pasted-1')]);
    });
    act(() => {
      // A capture in the middle (the debounce, a key going up) is held back.
      result.current.history.pushHistory();
      vi.advanceTimersByTime(500);
      result.current.edit([...result.current.open.nodes, node('pasted-2')]);
    });
    act(() => { result.current.history.end(); });
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'typed', 'pasted-1', 'pasted-2']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first', 'typed']);
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first']);
  });

  it('nests groups, and an undo closes a group that was left open', () => {
    const { result } = editor(new WorkflowDocuments(), ['a']);
    act(() => {
      result.current.history.begin();
      result.current.history.begin();
      result.current.edit([...result.current.open.nodes, node('inner')]);
    });
    act(() => {
      result.current.history.end();
      result.current.edit([...result.current.open.nodes, node('outer')]);
    });
    // The outer group is never ended.
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first']);
    act(() => { result.current.add('later'); });
    act(() => { result.current.history.pushHistory(); });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first']);
  });

  it('lets callers outside React group the open tab\'s changes through the store', () => {
    const documents = new WorkflowDocuments();
    const { result } = editor(documents, ['a']);
    act(() => {
      documents.history.begin();
      result.current.edit([...result.current.open.nodes, node('one')]);
    });
    act(() => {
      result.current.history.pushHistory();
      result.current.edit([...result.current.open.nodes, node('two')]);
    });
    act(() => { documents.history.end(); });
    act(() => result.current.history.undo());
    expect(nodeIds(result.current.open)).toEqual(['a-first']);
  });

  it('moves a draft\'s undo steps and saved state to the id of its row', () => {
    const documents = new WorkflowDocuments();
    const history = documents.historyFor('owner', 'draft', workflow('draft'));
    documents.markSaved('draft', 'key', '2026-11-19T10:00:00.000Z');
    documents.rename('draft', 'row');
    expect(documents.historyFor('owner', 'row', workflow('row'))).toBe(history);
    expect(history.valid).toBe(true);
    expect(documents.baseline('row')).toEqual({ savedKey: 'key', updatedAt: '2026-11-19T10:00:00.000Z', conflict: false });
    expect(documents.baseline('draft')).toBeUndefined();
  });

  it('keeps the ids drafts had before they got rows for each account apart, and for no one outside any account', () => {
    localStorage.clear();
    const ada = resolveBrowserStorageScope({ editorMode: true, user: { id: 'ada' }, team: { id: 'lab' } });
    const bob = resolveBrowserStorageScope({ editorMode: true, user: { id: 'bob' }, team: { id: 'lab' } });
    const documents = new WorkflowDocuments();
    documents.setStorageScope(ada);
    documents.rename('draft-a', 'row-a');
    expect(documents.currentId('draft-a')).toBe('row-a');
    expect(localStorage.getItem('bionodulo.workflow.renamedDrafts.cloud.ada.lab')).toBe(JSON.stringify([['draft-a', 'row-a']]));

    // Another account of this browser does not follow Ada's drafts, also after a reload.
    documents.setStorageScope(bob);
    expect(documents.currentId('draft-a')).toBe('draft-a');
    const reloaded = new WorkflowDocuments();
    reloaded.setStorageScope(ada);
    expect(reloaded.currentId('draft-a')).toBe('row-a');

    // Signed out, nothing is stored.
    const signedOut = new WorkflowDocuments();
    signedOut.setStorageScope(resolveBrowserStorageScope(null));
    signedOut.rename('draft-x', 'row-x');
    expect(signedOut.currentId('draft-x')).toBe('row-x');
    expect(Object.keys(localStorage).filter(key => key.startsWith('bionodulo.workflow.renamedDrafts')).sort())
      .toEqual(['bionodulo.workflow.renamedDrafts.cloud.ada.lab']);
    localStorage.clear();
  });

  it('hands the record kept before accounts were told apart to the first account that reads it', () => {
    localStorage.clear();
    localStorage.setItem('bionodulo.workflow.renamedDrafts', JSON.stringify([['draft-old', 'row-old']]));
    const local = new WorkflowDocuments();
    local.setStorageScope(LOCAL_BROWSER_STORAGE_SCOPE);
    expect(local.currentId('draft-old')).toBe('row-old');

    const documents = new WorkflowDocuments();
    documents.setStorageScope(resolveBrowserStorageScope({ editorMode: true, user: { id: 'ada' }, team: { id: 'lab' } }));
    expect(documents.currentId('draft-old')).toBe('row-old');
    expect(localStorage.getItem('bionodulo.workflow.renamedDrafts')).toBeNull();
    const other = new WorkflowDocuments();
    other.setStorageScope(resolveBrowserStorageScope({ editorMode: true, user: { id: 'bob' }, team: { id: 'lab' } }));
    expect(other.currentId('draft-old')).toBe('draft-old');
    localStorage.clear();
  });

  it('forgets a document when its tab closes', () => {
    const documents = new WorkflowDocuments();
    const closed = documents.historyFor('owner', 'closed', workflow('closed'));
    const kept = documents.historyFor('owner', 'kept', workflow('kept'));
    documents.markSaved('closed', 'key');
    documents.markSaved('kept', 'key');
    documents.retain(new Set(['kept']));
    expect(closed.valid).toBe(false);
    expect(kept.valid).toBe(true);
    expect(documents.savedKey('closed')).toBeUndefined();
    expect(documents.savedKey('kept')).toBe('key');
  });
});

describe('what an undo step keeps', () => {
  const big = (count: number, moved = 0) => Array.from({ length: count }, (_, index) => node(`n${index}`, index === 0 ? moved : index));

  it('compares steps without keeping the text of any step but the one it stands on', () => {
    const history = new DocumentHistory(workflow('a', big(50)));
    const view = () => VIEW;
    for (let step = 1; step <= 60; step += 1) {
      history.queue({ nodes: big(50, step) }, view);
      history.push(view);
    }
    const signatures = vi.spyOn(JSON, 'stringify');
    try {
      // The step it stands on is compared from what it kept: only the new graph is serialised.
      history.queue({ nodes: big(50, 60) }, view);
      history.push(view);
      expect(signatures).toHaveBeenCalledTimes(1);

      // A step gone back to kept nothing: comparing with it serialises both graphs.
      expect(history.move(-1, view)).not.toBeNull();
      signatures.mockClear();
      history.queue({ nodes: big(50, 59) }, view);
      history.push(view);
      expect(signatures).toHaveBeenCalledTimes(2);
    } finally {
      signatures.mockRestore();
    }
    // The comparison still tells an unchanged graph from a changed one.
    expect(history.move(1, view)).not.toBeNull();
    expect(history.move(1, view)).toBeNull();
  });

  it('does not serialise a graph whose arrays did not change', () => {
    const start = workflow('a', big(50));
    const history = new DocumentHistory(start);
    const view = () => VIEW;
    history.queue({ nodes: big(50, 1) }, view);
    history.push(view);
    const signatures = vi.spyOn(JSON, 'stringify');
    try {
      // A change that hands back the same arrays, such as a camera move, is no step.
      history.queue({ nodes: history.latest().nodes }, view);
      history.push(view);
      expect(signatures).not.toHaveBeenCalled();
    } finally {
      signatures.mockRestore();
    }
    expect(history.move(-1, view)).not.toBeNull();
    expect(history.move(-1, view)).toBeNull();
  });
});

describe('saved state of a document', () => {
  it('tells its subscribers when a saved state changes, and only then', () => {
    const documents = new WorkflowDocuments();
    const changed = vi.fn();
    documents.subscribe(changed);
    documents.markSaved('a', 'key-1', 'rev-1');
    documents.markSaved('a', 'key-1', 'rev-1');
    expect(changed).toHaveBeenCalledTimes(1);
    documents.setSaveStatus('a', 'saving');
    documents.setLocalSaveStatus('error');
    expect(changed).toHaveBeenCalledTimes(1);
    documents.setConflicted('a');
    expect(changed).toHaveBeenCalledTimes(2);
    expect(documents.isConflicted('a')).toBe(true);
    // A save that went through ends the conflict and moves the revision on.
    documents.markSaved('a', 'key-2', 'rev-2');
    expect(documents.baseline('a')).toEqual({ savedKey: 'key-2', updatedAt: 'rev-2', conflict: false });
  });

  it('keeps the revision and the conflict of the document that is shared live', () => {
    const documents = new WorkflowDocuments();
    documents.markSaved('a', 'key', 'rev-1');
    documents.setConflicted('a');
    documents.setShared('a');
    expect(documents.isShared('a')).toBe(true);
    expect(documents.shared()).toBe('a');
    expect(documents.baseline('a')).toEqual({ savedKey: 'key', updatedAt: 'rev-1', conflict: true });
    documents.setShared(null);
    expect(documents.isShared('a')).toBe(false);
    expect(documents.baseline('a')).toEqual({ savedKey: 'key', updatedAt: 'rev-1', conflict: true });
  });

  it('remembers that a document was fed by its room until that is settled', () => {
    const documents = new WorkflowDocuments();
    documents.markSaved('a', 'key', 'rev-1');
    documents.markSaved('b', 'key', 'rev-1');
    expect(documents.isRoomFed('a')).toBe(false);
    documents.setShared('a');
    documents.setShared(null);
    documents.noteRoomContent('b');
    expect(documents.isRoomFed('a')).toBe(true);
    expect(documents.isRoomFed('b')).toBe(true);
    documents.settleRoom('a');
    expect(documents.isRoomFed('a')).toBe(false);
    // A draft that got its row keeps the mark; a closed tab loses it.
    documents.rename('b', 'row-b');
    expect(documents.isRoomFed('row-b')).toBe(true);
    documents.retain(new Set(['a']));
    expect(documents.isRoomFed('row-b')).toBe(false);
  });

  it('moves a document to another revision of the same content, unless it is in conflict', () => {
    const documents = new WorkflowDocuments();
    const changed = vi.fn();
    documents.markSaved('a', 'key', 'rev-1');
    documents.subscribe(changed);
    documents.rebase('a', 'rev-2');
    documents.rebase('a', 'rev-2');
    // The revision was read from the row, not confirmed by a save of this tab.
    expect(documents.baseline('a')).toEqual({ savedKey: 'key', updatedAt: 'rev-2', conflict: false, rebased: true });
    expect(changed).toHaveBeenCalledTimes(1);
    documents.setConflicted('a');
    documents.rebase('a', 'rev-3');
    expect(documents.baseline('a')).toEqual({ savedKey: 'key', updatedAt: 'rev-2', conflict: true, rebased: true });
    // A document that is not open has no revision to move.
    documents.rebase('gone', 'rev-1');
    expect(documents.baseline('gone')).toBeUndefined();
  });

  it('says that a saved state was read from the row, until a save or a load of the tab is confirmed', () => {
    const documents = new WorkflowDocuments();
    documents.markSaved('a', 'key', 'rev-1');
    expect(documents.baseline('a')).toEqual({ savedKey: 'key', updatedAt: 'rev-1', conflict: false });
    // The row holds something else at a newer revision: the saved state the tab's next save may replace.
    documents.rebase('a', 'rev-2', 'row-key');
    expect(documents.baseline('a')).toEqual({ savedKey: 'row-key', updatedAt: 'rev-2', conflict: false, rebased: true });
    // A queue that is parked and taken up again goes on from the same state.
    documents.restoreBaseline('b', documents.baseline('a')!);
    expect(documents.baseline('b')?.rebased).toBe(true);
    // The tab's own save is confirmed: this state is its own.
    documents.markSaved('a', 'mine', 'rev-3');
    expect(documents.baseline('a')).toEqual({ savedKey: 'mine', updatedAt: 'rev-3', conflict: false });
    // Also when it saved exactly what was read, at the same revision.
    documents.rebase('a', 'rev-4');
    const changed = vi.fn();
    documents.subscribe(changed);
    documents.markSaved('a', 'mine', 'rev-4');
    expect(documents.baseline('a')).toEqual({ savedKey: 'mine', updatedAt: 'rev-4', conflict: false });
    expect(changed).toHaveBeenCalledTimes(1);
  });

  it('reports a save status per tab that readers can subscribe to', () => {
    const documents = new WorkflowDocuments();
    const { result } = renderHook(() => useSaveStatus('a', documents));
    expect(result.current).toBe('saved');
    act(() => documents.setLocalSaveStatus('saving'));
    expect(result.current).toBe('saving');
    act(() => documents.setSaveStatus('a', 'conflict'));
    expect(result.current).toBe('conflict');
    // Another tab's status is its own; without one a tab follows the local save.
    expect(documents.saveStatus('b')).toBe('saving');
    act(() => documents.setSaveStatus('a', undefined));
    act(() => documents.setLocalSaveStatus('saved'));
    expect(result.current).toBe('saved');
  });

  it('runs what is registered for a flush and for leaving a tab, until it is unregistered', () => {
    const documents = new WorkflowDocuments();
    const flusher = vi.fn();
    const leaving = vi.fn();
    const stopFlush = documents.onFlush(flusher);
    const stopLeave = documents.onBeforeLeave(leaving);
    documents.flush();
    documents.announceLeave();
    stopFlush();
    stopLeave();
    documents.flush();
    documents.announceLeave();
    expect(flusher).toHaveBeenCalledTimes(1);
    expect(leaving).toHaveBeenCalledTimes(1);
  });
});

describe('the camera a tab was left at', () => {
  const KEY = 'bionodulo.viewport.byWorkflow';

  it('is remembered across a reload, under the key earlier versions wrote', () => {
    localStorage.setItem(KEY, JSON.stringify({ old: { x: 5, y: 6, scale: 0.5 } }));
    const documents = new WorkflowDocuments();
    expect(documents.viewport('old')).toEqual({ x: 5, y: 6, scale: 0.5 });
    expect(documents.viewport('never-opened')).toBeNull();
    documents.setViewport('new', { x: 1, y: 2, scale: 2 });
    expect(new WorkflowDocuments().viewport('new')).toEqual({ x: 1, y: 2, scale: 2 });
    expect(JSON.parse(localStorage.getItem(KEY)!)).toEqual({ old: { x: 5, y: 6, scale: 0.5 }, new: { x: 1, y: 2, scale: 2 } });
  });

  it('ignores a record it cannot read and entries that are not cameras', () => {
    localStorage.setItem(KEY, '{broken');
    expect(new WorkflowDocuments().viewport('a')).toBeNull();
    localStorage.setItem(KEY, JSON.stringify({ a: { x: 'left', y: 0, scale: 1 }, b: null, c: { x: 0, y: 0, scale: 1 } }));
    const documents = new WorkflowDocuments();
    expect(documents.viewport('a')).toBeNull();
    expect(documents.viewport('b')).toBeNull();
    expect(documents.viewport('c')).toEqual({ x: 0, y: 0, scale: 1 });
  });

  it('keeps the 200 workflows left most recently', () => {
    const documents = new WorkflowDocuments();
    for (let index = 0; index < 201; index += 1) documents.setViewport(`wf-${index}`, { x: index, y: 0, scale: 1 });
    documents.setViewport('wf-1', { x: -1, y: 0, scale: 1 });
    documents.setViewport('wf-201', { x: 201, y: 0, scale: 1 });
    expect(documents.viewport('wf-0')).toBeNull();
    expect(documents.viewport('wf-2')).toBeNull();
    expect(documents.viewport('wf-1')).toEqual({ x: -1, y: 0, scale: 1 });
    expect(Object.keys(JSON.parse(localStorage.getItem(KEY)!))).toHaveLength(200);
  });

  it('survives storage that refuses the write, for this page', () => {
    const storage = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Quota', 'QuotaExceededError'); });
    try {
      const documents = new WorkflowDocuments();
      documents.setViewport('a', { x: 1, y: 1, scale: 1 });
      expect(documents.viewport('a')).toEqual({ x: 1, y: 1, scale: 1 });
    } finally { storage.mockRestore(); }
  });
});
