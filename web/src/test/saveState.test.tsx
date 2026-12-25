import { act, renderHook } from '@testing-library/react';
import i18n from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Workflow, WorkflowNode } from '../types';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { closeWorkflowTabs, type TabCloseHost } from '../features/workflow/closeTabs';
import { LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import {
  cloudSaveState, localSaveState, needsAttention, saveStateText, type TabSave,
} from '../features/workflow/saveState';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { getDialogSnapshot, resolveDialog } from '../state/dialogs';
import { dismissAllNotifications } from '../state/notifications';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import '../i18n';

function node(id: string): WorkflowNode {
  return { id, type: 'string', position: [0, 0], params: {} };
}

function workflow(id: string, nodes: WorkflowNode[]): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name: id, description: '', nodes, edges: [], outputs: {}, parameters: [] };
}

function seed(ids: string[]) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
    version: 1, activeIndex: 0, savedAt: '2026-11-25T09:30:00.000Z', workflows: ids.map(id => workflow(id, [node(`${id}-1`)])),
  }));
}

describe('what a tab says about its work', () => {
  it('is derived from whether the tab is stored and from the save under way', () => {
    expect(localSaveState(false, 'error')).toBe('saved');
    expect(localSaveState(true, 'saving')).toBe('pending');
    expect(localSaveState(true, 'saved')).toBe('pending');
    expect(localSaveState(true, 'error')).toBe('error');

    expect(cloudSaveState(undefined, false)).toBe('saved');
    expect(cloudSaveState(undefined, true)).toBe('signedOut');
    expect(cloudSaveState({ key: 'k', phase: 'pending' }, false)).toBe('pending');
    expect(cloudSaveState({ key: 'k', phase: 'saving' }, false)).toBe('saving');
    expect(cloudSaveState({ key: 'k', phase: 'creating' }, false)).toBe('saving');
    expect(cloudSaveState({ key: 'k', phase: 'error' }, false)).toBe('error');
    expect(cloudSaveState({ key: 'k', phase: 'error', conflict: true }, false)).toBe('conflict');
    expect(cloudSaveState({ key: 'k', phase: 'error', gone: true }, false)).toBe('gone');

    expect(['saved', 'pending', 'saving'].map(state => needsAttention(state as TabSave['state']))).toEqual([false, false, false]);
    expect(['error', 'conflict', 'gone', 'signedOut', 'unsent'].map(state => needsAttention(state as TabSave['state'])))
      .toEqual([true, true, true, true, true]);
  });

  it('names where it is stored and since when, or what went wrong', async () => {
    await i18n.changeLanguage('en');
    const t = i18n.t.bind(i18n);
    const at = new Date(2026, 10, 25, 9, 5).getTime();
    expect(saveStateText({ state: 'saved', where: 'local', savedAt: at }, t, 'en', at + 1000)).toMatch(/^Saved on this computer · 9:05\sAM$/);
    expect(saveStateText({ state: 'saved', where: 'cloud', savedAt: at }, t, 'en', at + 3 * 86_400_000)).toMatch(/^Saved to cloud · Nov 25, 2026, 9:05\sAM$/);
    expect(saveStateText({ state: 'saved', where: 'cloud' }, t, 'en')).toBe('Saved to cloud');
    // A guest's tab of a workflow a share link let them into is the team's, not theirs.
    expect(saveStateText({ state: 'saved', where: 'shared', savedAt: at }, t, 'en')).toBe('Shared with you, saved by its team');
    expect(saveStateText({ state: 'pending', where: 'local' }, t, 'en')).toBe('Saving…');
    expect(saveStateText({ state: 'error', where: 'local' }, t, 'en')).toMatch(/^Not saved: this computer refused to store it/);
    expect(saveStateText({ state: 'error', where: 'cloud' }, t, 'en')).toBe('Not saved: the save to the cloud failed');
    expect(saveStateText({ state: 'signedOut', where: 'cloud' }, t, 'en')).toBe('Not saved to the cloud: kept in this browser until you sign in');
    // Work of a share-link guest that the shared session does not hold.
    expect(saveStateText({ state: 'unsent', where: 'shared' }, t, 'en'))
      .toBe('Not in the shared session yet: this work is only in this page. It is sent while you are in the session and connected.');
  });
});

describe('a local tab and its close question', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'Date'] });
    dismissAllNotifications();
  });
  afterEach(() => {
    vi.useRealTimers();
    for (const request of getDialogSnapshot()) resolveDialog(request.id, null);
  });

  function editor() {
    return renderHook(() => useWorkflow());
  }

  function closeHost(result: { current: ReturnType<typeof useWorkflow> }): TabCloseHost {
    return {
      cloud: false,
      workflows: result.current.workflows,
      scope: LOCAL_BROWSER_STORAGE_SCOPE,
      t: i18n.t.bind(i18n),
      saveStateOf: result.current.saveStateOf,
      isCloudRow: () => false,
      save: async () => undefined,
      keptAsDownload: () => false,
      saveCopies: async () => undefined,
      close: ids => act(() => result.current.closeTabs(ids)),
      reopen: () => undefined,
    };
  }

  it('is saved as soon as this browser stores the edit, with the time it did, and then closes without a question', async () => {
    seed(['a', 'b']);
    const { result } = editor();
    expect(result.current.tabSaves.get('a')).toEqual({ state: 'saved', where: 'local', savedAt: Date.parse('2026-11-25T09:30:00.000Z') });
    act(() => result.current.updateWorkflow(0, { nodes: [node('a-1'), node('a-2')] }));
    expect(result.current.tabSaves.get('a')?.state).toBe('pending');
    const writtenAt = Date.now() + LOCAL_SAVE_DELAY_MS;
    act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
    expect(result.current.tabSaves.get('a')).toEqual({ state: 'saved', where: 'local', savedAt: writtenAt });

    // An edit closed before its write: the close writes it first, and asks nothing.
    act(() => result.current.updateWorkflow(0, { nodes: [node('a-1')] }));
    await act(() => closeWorkflowTabs(['a'], closeHost(result)));
    expect(getDialogSnapshot()).toEqual([]);
    expect(result.current.workflows.map(wf => wf.id)).toEqual(['b']);
  });

  it('says it could not be stored when the browser refused, and its close offers Save a copy, Close anyway and Cancel', async () => {
    seed(['a', 'b']);
    const { result } = editor();
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Quota', 'QuotaExceededError'); });
    try {
      act(() => result.current.updateWorkflow(0, { nodes: [node('a-1'), node('refused')] }));
      act(() => { vi.advanceTimersByTime(LOCAL_SAVE_DELAY_MS); });
      expect(result.current.tabSaves.get('a')?.state).toBe('error');
      // The other tab is stored as it is: it says nothing.
      expect(result.current.tabSaves.get('b')?.state).toBe('saved');

      let closing!: Promise<void>;
      act(() => { closing = closeWorkflowTabs(['a'], closeHost(result)); });
      await act(async () => { await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1)); });
      const [question] = getDialogSnapshot();
      expect(question.kind).toBe('choice');
      expect(question.message).toBe('This workflow could not be saved on this computer.');
      expect(question.choices?.map(choice => choice.label)).toEqual(['Close anyway', 'Cancel', 'Save a copy']);
      act(() => resolveDialog(question.id, 'cancel'));
      await act(() => closing);
      expect(result.current.workflows.map(wf => wf.id)).toEqual(['a', 'b']);
    } finally {
      setItem.mockRestore();
    }
  });

  // A guest's tab of a shared workflow: the row belongs to another team, so no
  // save can keep it and the question offers a copy for this computer.
  it('asks about a shared tab whose work the session does not hold, and keeps it as a copy', async () => {
    seed(['a']);
    const { result } = editor();
    const saved: string[] = [];
    const copies: string[] = [];
    const host: TabCloseHost = {
      ...closeHost(result),
      cloud: true,
      saveStateOf: () => 'unsent',
      keptAsDownload: state => state === 'unsent',
      save: async (wf, state) => { (state === 'unsent' ? copies : saved).push(wf.id); },
    };

    let closing!: Promise<void>;
    act(() => { closing = closeWorkflowTabs(['a'], host); });
    await act(async () => { await vi.waitFor(() => expect(getDialogSnapshot()).toHaveLength(1)); });
    const [question] = getDialogSnapshot();
    expect(question.message)
      .toBe('Not in the shared session yet: this work is only in this page. It is sent while you are in the session and connected.');
    act(() => resolveDialog(question.id, 'save'));
    await act(() => closing);

    expect(copies).toEqual(['a']);
    expect(saved).toEqual([]);
  });

  it('makes leaving the page ask only while a tab holds work that is not stored', () => {
    seed(['a']);
    const { result } = editor();
    const leave = () => {
      const event = new Event('beforeunload', { cancelable: true });
      window.dispatchEvent(event);
      return event.defaultPrevented;
    };
    act(() => result.current.updateWorkflow(0, { nodes: [node('waiting')] }));
    // The waiting write is done on the way out, so nothing is asked.
    expect(leave()).toBe(false);
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('Quota', 'QuotaExceededError'); });
    try {
      act(() => result.current.updateWorkflow(0, { nodes: [node('refused')] }));
      expect(leave()).toBe(true);
    } finally {
      setItem.mockRestore();
    }
  });
});
