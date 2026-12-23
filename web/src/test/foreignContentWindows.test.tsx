// Several windows of a local editor share their workflows, the closed ones and
// the marks of content that was not made in this editor. Content another
// window marked stays paused when it comes into this one ("Load the other
// window's version", "Recently closed"), and loading another window's version
// starts no run by itself. The editor's real tabs (useWorkflow), the queue
// mode and the pause the shell gives it; the other window is what it leaves in
// storage and the storage events this window gets.
import { act, renderHook } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { FOREIGN_CONTENT_KEY, foreignContent, noteForeignContent, runContentKey, useQueuePause } from '../features/runs/foreignContent';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import type { ClosedTab } from '../features/workflow/closedTabs';
import { workflowDocuments } from '../features/workflow/documents';
import { LOCAL_SAVE_DELAY_MS, LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { queueModeAtom, useQueueMode } from '../hooks/workflow/useQueueMode';
import { cloudConfigAtom } from '../state/appAtoms';
import { collabRoomIdAtom } from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { runSubmittingAtom } from '../state/runAtoms';
import { runsAtom } from '../state/runs';
import type { ResolveReport, RunRecord, Workflow, WorkflowNode } from '../types';
import { withWorkflowId } from '../utils/workflowId';
import '../i18n';

vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { useWorkflow } from '../hooks/workflow/useWorkflow';

const store = getDefaultStore();

function wf(id: string, name: string, nodes: WorkflowNode[]): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], outputs: {}, parameters: [] };
}
const fastqc = (threads = 1): WorkflowNode => ({ id: 'qc', type: 'fastqc', position: [0, 0], params: { threads } });
const shell = (command: string): WorkflowNode => ({ id: 'cmd', type: 'generic_command', position: [0, 200], params: { command } });
/** What a guest made of 'wf' in the other window: a step that runs a command. */
const guestVersion = (threads = 1) => wf('wf', 'Mine', [fastqc(threads), shell('echo guest-was-here')]);

const READY: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], missing_executables: [], required_packages: [], errors: [],
  env_id: 'env', env_ready: true, execution_ready: true, installable: true, has_issues: false, summary: '',
};

let runNumber = 0;
function runHost(validate = async () => ({ valid: true, errors: [] })): RunSubmissionHost {
  return {
    editorMode: false, objectInfo: {}, validate, resolve: async () => READY,
    submit: async () => ({ run_id: `run-${++runNumber}`, status: 'pending' }) as RunRecord,
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  } as unknown as RunSubmissionHost;
}

async function tick(ms = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

/** This window of the local editor: its tabs and its queue mode ("On change"), wired as the shell wires them. */
async function mountEditor(...start: Workflow[]) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: start }));
  const triggerRun = vi.fn();
  const { result } = renderHook(() => {
    const tabs = useWorkflow();
    const active = tabs.activeWorkflow;
    const pause = useQueuePause(active.id);
    const submitting = useAtomValue(runSubmittingAtom);
    useQueueMode({
      contentKey: runContentKey(active), submitting, paused: pause !== null,
      activeNodes: active.nodes, latestRun: undefined, activeWorkflowId: active.id, triggerRun,
    });
    return { ...tabs, pause };
  });
  await tick(1000);
  return {
    triggerRun,
    now: () => result.current,
    load: (id = 'wf') => act(async () => { await result.current.loadLatest(id); }),
    keepMine: (id = 'wf') => act(async () => { await result.current.saveAsCopy(id); }),
    reopen: (...entries: ClosedTab[]) => act(async () => { await result.current.reopenTabs(entries); }),
    show: (id: string) => act(() => result.current.setActiveIndex(result.current.workflows.findIndex(open => open.id === id))),
    edit: (nodes: WorkflowNode[]) => act(() => result.current.updateWorkflow(result.current.activeIndex, { nodes })),
    /** What the shell does with a draft the assistant made and the person applied. */
    apply: (draft: Workflow) => act(() => {
      const { activeWorkflow, activeIndex } = result.current;
      const shared = withWorkflowId(draft, activeWorkflow.id);
      noteForeignContent(activeWorkflow, shared);
      workflowDocuments.contentReplaced(activeWorkflow.id);
      result.current.setWorkflow(activeIndex, () => shared);
    }),
    pressRun: async (host = runHost()) => {
      let started: string[] = [];
      await act(async () => { started = await submitWorkflowRun({ workflow: result.current.activeWorkflow, mode: 'local' }, host); });
      return started;
    },
  };
}

const storageEvent = (key: string) => act(() => { window.dispatchEvent(new StorageEvent('storage', { key })); });
const storedMarks = () => JSON.parse(localStorage.getItem(FOREIGN_CONTENT_KEY) ?? '[]') as string[];

let revision = 0;
/** Another window of the editor stores a newer version of one of the tabs. */
function otherWindowStores(next: Workflow) {
  const record = JSON.parse(localStorage.getItem(LOCAL_WORKFLOWS_KEY) ?? '{}') as { workflows?: Workflow[]; revisions?: object };
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({
    ...record, version: 2, savedAt: new Date().toISOString(),
    workflows: (record.workflows ?? []).map(open => (open.id === next.id ? next : open)),
    revisions: { ...record.revisions, [next.id as string]: `window-a.${++revision}` },
  }));
  storageEvent(LOCAL_WORKFLOWS_KEY);
}

/** The marks as another window left them; `heard`: their storage event reached this window. */
function otherWindowMarks(ids: string[], heard = true) {
  localStorage.setItem(FOREIGN_CONTENT_KEY, JSON.stringify(ids));
  if (heard) storageEvent(FOREIGN_CONTENT_KEY);
}

/** An entry of Recently closed, with its workflow, as reopening hands it to the tabs. */
const closed = (workflow: Workflow): ClosedTab => ({
  key: `${workflow.id}:1:1`, id: workflow.id as string, name: workflow.name ?? '', index: 1, viewport: null, closedAt: Date.now(), content: true, workflow,
});

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  foreignContent.reload();
  dismissAllNotifications();
  store.set(queueModeAtom, 'change');
  store.set(cloudConfigAtom, null);
  store.set(collabRoomIdAtom, null);
  store.set(runsAtom, []);
  store.set(ownRunIdsAtom, new Set<string>());
});
afterEach(() => {
  vi.useRealTimers();
  dismissAllNotifications();
});

describe('loading the other window\'s version', () => {
  it.each([['', true], [', also before the mark\'s storage event arrived', false]])(
    'a guest\'s step in it is paused and not run%s', async (_when, heard) => {
      const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
      otherWindowStores(guestVersion());
      otherWindowMarks(['wf'], heard);
      expect(workflowDocuments.isConflicted('wf')).toBe(true);
      await editor.load();
      await tick(2000);
      expect(editor.now().activeWorkflow.nodes.map(node => node.type)).toEqual(['fastqc', 'generic_command']);
      expect(editor.now().pause).toBe('foreign');
      expect(editor.triggerRun).not.toHaveBeenCalled();
      // The person's own edit of it does not run the guest's step either.
      editor.edit([fastqc(4), shell('echo guest-was-here')]);
      await tick(2000);
      expect(editor.triggerRun).not.toHaveBeenCalled();
    });

  it('the same through the button of the notice', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    otherWindowStores(guestVersion());
    otherWindowMarks(['wf'], false);
    await act(async () => { await import('../features/workflow/localSaveNotices'); });
    await tick();
    const notice = getNotificationsSnapshot().find(item => item.id === 'local-stale-wf')!;
    await act(async () => { notice.actions[0].onClick(notice.id); });
    await tick(2000);
    expect(editor.now().activeWorkflow.nodes).toHaveLength(2);
    expect(editor.now().pause).toBe('foreign');
    expect(editor.triggerRun).not.toHaveBeenCalled();
  });

  it('starts no run when nothing in it is foreign; the person\'s next own edit does', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    otherWindowStores(wf('wf', 'Mine', [fastqc(8)]));
    await editor.load();
    await tick(2000);
    expect(editor.now().activeWorkflow.nodes[0].params).toEqual({ threads: 8 });
    expect(editor.now().pause).toBeNull();
    expect(editor.triggerRun).not.toHaveBeenCalled();
    editor.edit([fastqc(2)]);
    await tick(1400);
    expect(editor.triggerRun).not.toHaveBeenCalled();
    await tick(200);
    expect(editor.triggerRun).toHaveBeenCalledTimes(1);
  });

  it('a press that was on its way when it was loaded does not clear its mark', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    editor.apply(wf('draft', 'Draft', [shell('echo from-the-assistant')]));
    let release: () => void = () => {};
    let press: Promise<string[]> = Promise.resolve([]);
    act(() => {
      press = editor.pressRun(runHost(() => new Promise(resolve => { release = () => resolve({ valid: true, errors: [] }); })));
    });
    await tick();
    otherWindowStores(guestVersion());
    await editor.load();
    await act(async () => { release(); expect(await press).toHaveLength(1); });
    expect(editor.now().activeWorkflow.nodes).toHaveLength(2);
    expect(editor.now().pause).toBe('foreign');
  });

  it('"Keep mine as a copy" pauses the tab that took the guest\'s version, not the copy of this person\'s own', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    otherWindowMarks(['wf']);
    otherWindowStores(guestVersion());
    editor.edit([fastqc(2)]);
    await tick(LOCAL_SAVE_DELAY_MS);
    await editor.keepMine();
    await tick(2000);
    expect(editor.now().activeWorkflow).toMatchObject({ name: 'Mine (my copy)', nodes: [{ params: { threads: 2 } }] });
    expect(editor.now().pause).toBeNull();
    editor.show('wf');
    await tick(2000);
    expect(editor.now().activeWorkflow.nodes).toHaveLength(2);
    expect(editor.now().pause).toBe('foreign');
    expect(editor.triggerRun).not.toHaveBeenCalled();
  });

  it('control: the same content applied in this window is paused', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    editor.apply(guestVersion());
    await tick(2000);
    expect(editor.now().pause).toBe('foreign');
    expect(editor.triggerRun).not.toHaveBeenCalled();
  });
});

describe('a workflow reopened from Recently closed', () => {
  it('keeps the mark the window that closed it had stored', async () => {
    const editor = await mountEditor(wf('other', 'Other', [fastqc()]));
    otherWindowMarks(['wf'], false);
    await editor.reopen(closed(guestVersion()));
    await tick(100);
    expect(editor.now().activeWorkflow.id).toBe('wf');
    expect(editor.now().pause).toBe('foreign');
    editor.edit([fastqc(4), shell('echo guest-was-here')]);
    await tick(2000);
    expect(editor.triggerRun).not.toHaveBeenCalled();
  });

  it('keeps it under a new id too, when this window has a tab of that id and ran its own version', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    otherWindowMarks(['wf']);
    expect(await editor.pressRun()).toHaveLength(1);
    await editor.reopen(closed(guestVersion()));
    await tick(100);
    expect(editor.now().activeWorkflow.id).not.toBe('wf');
    expect(editor.now().activeWorkflow.nodes).toHaveLength(2);
    expect(editor.now().pause).toBe('foreign');
    editor.show('wf');
    expect(editor.now().pause).toBeNull();
  });
});

describe('marks of another window', () => {
  it('pause the tab here as they arrive, and a Run pressed in the other window does not end that', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    expect(editor.now().pause).toBeNull();
    otherWindowMarks(['wf']);
    expect(editor.now().pause).toBe('foreign');
    otherWindowMarks([]);
    expect(editor.now().pause).toBe('foreign');
  });

  it('are not cleared by a press that began before they arrived', () => {
    const seenAt = foreignContent.stamp();
    otherWindowMarks(['wf']);
    foreignContent.clear('wf', seenAt);
    expect(foreignContent.has('wf')).toBe(true);
  });

  it('are stored again when the room changes the tab here after a Run in another window emptied the list', () => {
    foreignContent.mark('wf');
    otherWindowMarks([]);
    foreignContent.mark('wf');
    expect(storedMarks()).toEqual(['wf']);
  });

  it('cost no storage access per change of the room while the list holds them', () => {
    foreignContent.mark('wf');
    const read = vi.spyOn(Storage.prototype, 'getItem');
    const write = vi.spyOn(Storage.prototype, 'setItem');
    for (let keystroke = 0; keystroke < 5; keystroke += 1) foreignContent.mark('wf');
    expect(read).not.toHaveBeenCalled();
    expect(write).not.toHaveBeenCalled();
    read.mockRestore();
    write.mockRestore();
  });

  it('are put back on the list with a guest\'s edit that was not stored yet when Run was pressed in the other window', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    editor.apply(guestVersion());
    await tick(LOCAL_SAVE_DELAY_MS);
    // The other window loads that version. The guest edits again here, and
    // before this window has stored that, Run is pressed in the other one.
    editor.apply(guestVersion(4));
    otherWindowMarks([]);
    expect(storedMarks()).toEqual([]);
    const write = vi.spyOn(Storage.prototype, 'setItem');
    await tick(LOCAL_SAVE_DELAY_MS);
    // The mark first, so whoever loads the new version finds it.
    expect(write.mock.calls.map(([key]) => key)).toEqual([FOREIGN_CONTENT_KEY, LOCAL_WORKFLOWS_KEY]);
    write.mockRestore();
    expect(storedMarks()).toEqual(['wf']);
    expect(localStorage.getItem(LOCAL_WORKFLOWS_KEY)).toContain('"threads":4');
  });

  it('are not put back with a later save of the version the other window ran, or of one run here', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    editor.apply(guestVersion());
    await tick(LOCAL_SAVE_DELAY_MS);
    otherWindowMarks([]);
    editor.edit([fastqc(2), shell('echo guest-was-here')]);
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(storedMarks()).toEqual([]);
    // Marked anew and run here before it was stored: nothing is left to mark.
    editor.apply(guestVersion(3));
    expect(await editor.pressRun()).toHaveLength(1);
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(storedMarks()).toEqual([]);
  });

  it('are put back once the tab can be stored, when this browser refused it the first time', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    const setItem = Storage.prototype.setItem;
    const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(function refuse(this: Storage, key: string, value: string) {
      if (key === LOCAL_WORKFLOWS_KEY) throw new DOMException('full', 'QuotaExceededError');
      setItem.call(this, key, value);
    });
    editor.apply(guestVersion());
    await tick(LOCAL_SAVE_DELAY_MS);
    write.mockRestore();
    otherWindowMarks([]);
    editor.edit([fastqc(5), shell('echo guest-was-here')]);
    await tick(LOCAL_SAVE_DELAY_MS);
    expect(storedMarks()).toEqual(['wf']);
  });

  it('stay on the list for the other window\'s version when the tab here goes on under another id', () => {
    otherWindowMarks(['wf']);
    expect(foreignContent.has('wf')).toBe(true);
    foreignContent.rename('wf', 'room');
    expect(storedMarks()).toEqual(['wf']);
    // What the tab holds is this window's own.
    expect(foreignContent.has('room')).toBe(false);
    expect(foreignContent.has('wf')).toBe(false);
    foreignContent.sync();
    expect(foreignContent.has('wf')).toBe(false);
    // A mark of the tab's own content goes along, as before.
    foreignContent.mark('draft');
    foreignContent.rename('draft', 'row');
    expect(storedMarks()).toEqual(['wf', 'row']);
    expect(foreignContent.has('row')).toBe(true);
  });

  it('a Run of this window\'s own version ends its pause, and the guest\'s version is still paused when loaded later', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    // The other window marks at once and stores the workflow a moment later.
    otherWindowMarks(['wf']);
    expect(await editor.pressRun()).toHaveLength(1);
    expect(editor.now().pause).toBeNull();
    otherWindowStores(guestVersion());
    // A mark of some other workflow does not pause this one again.
    otherWindowMarks([...storedMarks(), 'another']);
    expect(editor.now().pause).toBeNull();

    await editor.load();
    await tick(2000);
    expect(editor.now().pause).toBe('foreign');
    expect(editor.triggerRun).not.toHaveBeenCalled();
    // Run pressed for that version clears it for every window opened later.
    expect(await editor.pressRun()).toHaveLength(1);
    expect(editor.now().pause).toBeNull();
    expect(storedMarks()).toEqual(['another']);
  });

  it('the same when this window held a mark of its own on the version it ran', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    editor.apply(wf('draft', 'Draft', [shell('echo from-the-assistant')]));
    await tick(LOCAL_SAVE_DELAY_MS);
    otherWindowStores(guestVersion());
    expect(await editor.pressRun()).toHaveLength(1);
    expect(editor.now().pause).toBeNull();
    await editor.load();
    expect(editor.now().pause).toBe('foreign');
  });

  it('a mark made anew after the other window\'s Run pauses the tab here again', async () => {
    const editor = await mountEditor(wf('wf', 'Mine', [fastqc()]));
    otherWindowMarks(['wf']);
    expect(await editor.pressRun()).toHaveLength(1);
    otherWindowMarks([]);
    expect(editor.now().pause).toBeNull();
    otherWindowMarks(['wf']);
    expect(editor.now().pause).toBe('foreign');
  });
});
