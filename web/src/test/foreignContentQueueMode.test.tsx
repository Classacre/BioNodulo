// "On change" and "Instant" run what this person made, never what a room or
// the assistant put into the tab, until the person has pressed Run for it.
// The editor's real tabs (useWorkflow), the queue mode, the content key and
// the pause the shell gives it, a room bound by the real RoomSync, and the
// run path a press of Run takes.
import { act, renderHook } from '@testing-library/react';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { RoomSync } from '../collab/roomSync';
import { workflowToDoc } from '../collab/yjsDoc';
import {
  FOREIGN_CONTENT_KEY, foreignContent, noteForeignContent, runContentKey, useQueuePause,
} from '../features/runs/foreignContent';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { workflowDocuments } from '../features/workflow/documents';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { queueContentOpened, useQueueMode } from '../hooks/workflow/useQueueMode';
import { cloudConfigAtom } from '../state/appAtoms';
import { collabRoomIdAtom } from '../state/collabSession';
import { runSubmittingAtom } from '../state/runAtoms';
import { runsAtom } from '../state/runs';
import type { ResolveReport, RunRecord, Workflow, WorkflowNode } from '../types';
import { withWorkflowId } from '../utils/workflowId';
import '../i18n';

const website = vi.hoisted(() => ({
  listCloudWorkflows: vi.fn(), getCloudWorkflow: vi.fn(), createCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(), submitCloudRun: vi.fn(),
}));
vi.mock('../api/website', async importOriginal => ({ ...(await importOriginal<typeof import('../api/website')>()), ...website }));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));

import { useWorkflow } from '../hooks/workflow/useWorkflow';

const store = getDefaultStore();

function wf(id: string, name: string, nodes: WorkflowNode[]): Workflow {
  return { id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], groups: [], outputs: {}, parameters: [] };
}
const fastqc = (threads = 1): WorkflowNode => ({ id: 'qc', type: 'fastqc', position: [0, 0], params: { threads } });
const shell = (command: string): WorkflowNode => ({ id: 'cmd', type: 'generic_command', position: [0, 200], params: { command } });
const note = (text: string): WorkflowNode => ({ id: 'note', type: 'note', position: [0, -200], params: { text } });
const frame = (title: string): WorkflowNode => ({ id: 'frame', type: 'group', position: [-40, -40], params: { title } });

const READY: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], missing_executables: [], required_packages: [], errors: [],
  env_id: 'env', env_ready: true, execution_ready: true, installable: true, has_issues: false, summary: '',
};

let runNumber = 0;
function runHost(): RunSubmissionHost & { submit: ReturnType<typeof vi.fn>; validate: ReturnType<typeof vi.fn> } {
  return {
    editorMode: false, objectInfo: {},
    validate: vi.fn(async () => ({ valid: true, errors: [] })),
    resolve: vi.fn(async () => READY),
    submit: vi.fn(async () => ({ run_id: `run-${++runNumber}`, status: 'pending' }) as RunRecord),
    cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
  } as unknown as RunSubmissionHost & { submit: ReturnType<typeof vi.fn>; validate: ReturnType<typeof vi.fn> };
}

async function tick(ms = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

/** The local editor's tabs and its queue mode, wired as the shell wires them. */
function mountEditor(start: Workflow, triggerRun: () => void, latestRun?: () => RunRecord | undefined) {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [start] }));
  const rendered: { current: Workflow[] } = { current: [] };
  const hook = renderHook(() => {
    const tabs = useWorkflow();
    rendered.current = tabs.workflows;
    const active = tabs.activeWorkflow;
    const pause = useQueuePause(active.id);
    const submitting = useAtomValue(runSubmittingAtom);
    const queue = useQueueMode({
      enabled: true, contentKey: runContentKey(active), submitting, paused: pause !== null,
      activeNodes: active.nodes, latestRun: latestRun?.(), activeWorkflowId: active.id, triggerRun,
    });
    return { ...tabs, pause, queueMode: queue.queueMode };
  });
  // The room's side, as the collaboration unit binds it.
  const bindRoom = (doc: Y.Doc, id: string) => new RoomSync(doc, id, {
    getWorkflow: () => rendered.current.find(item => item.id === id) ?? null,
    applyRemote: partial => hook.result.current.updateWorkflowFromRoom(rendered.current.findIndex(item => item.id === id), partial),
    adoptName: true,
  });
  // What the shell does with a draft the assistant made and the person applied.
  const apply = (draft: Workflow) => {
    const { activeWorkflow, activeIndex } = hook.result.current;
    const shared = withWorkflowId(draft, activeWorkflow.id);
    noteForeignContent(activeWorkflow, shared);
    workflowDocuments.contentReplaced(activeWorkflow.id);
    hook.result.current.setWorkflow(activeIndex, () => shared);
  };
  const edit = (nodes: WorkflowNode[]) => act(() => {
    hook.result.current.updateWorkflow(hook.result.current.activeIndex, { nodes });
  });
  const pressRun = async (host = runHost(), targetNodes?: string[]) => {
    let started: string[] = [];
    await act(async () => {
      started = await submitWorkflowRun({ workflow: hook.result.current.activeWorkflow, mode: 'local', targetNodes }, host);
    });
    return started;
  };
  return { hook, bindRoom, apply, edit, pressRun };
}

/** A participant's edit arriving through the room's document. */
function remoteEdit(doc: Y.Doc, change: (nodes: Y.Map<unknown>) => void) {
  const guest = new Y.Doc();
  Y.applyUpdate(guest, Y.encodeStateAsUpdate(doc));
  const before = Y.encodeStateVector(guest);
  change(guest.getMap('nodes'));
  act(() => { Y.applyUpdate(doc, Y.encodeStateAsUpdate(guest, before), 'remote'); });
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  foreignContent.reload();
  localStorage.setItem('bionodulo.queueMode', 'change');
  store.set(cloudConfigAtom, null);
  store.set(collabRoomIdAtom, null);
  store.set(runsAtom, []);
  store.set(ownRunIdsAtom, new Set<string>());
});
afterEach(() => {
  vi.useRealTimers();
  store.set(collabRoomIdAtom, null);
});

describe('content a room handed the tab', () => {
  it('a guest\'s edit on the host runs nothing, also after the room ended, until the host presses Run', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    expect(editor.hook.result.current.queueMode).toBe('change');
    const doc = new Y.Doc();
    const room = editor.bindRoom(doc, 'wf');
    act(() => { store.set(collabRoomIdAtom, 'wf'); room.start(true); });
    await tick(2000);
    expect(editor.hook.result.current.pause).toBe('room');

    remoteEdit(doc, nodes => nodes.set('cmd', shell('echo guest-was-here')));
    await tick(2000);
    expect(editor.hook.result.current.activeWorkflow.nodes.map(node => node.type)).toEqual(['fastqc', 'generic_command']);
    expect(triggerRun).not.toHaveBeenCalled();

    // The room ends: what the guest added is still in the tab, and still not run.
    act(() => { room.stop(); store.set(collabRoomIdAtom, null); });
    expect(editor.hook.result.current.pause).toBe('foreign');
    editor.edit([fastqc(4), shell('echo guest-was-here')]);
    await tick(2000);
    expect(triggerRun).not.toHaveBeenCalled();

    // The host looks at it and presses Run: from then on their own edits run again.
    expect(await editor.pressRun()).toHaveLength(1);
    expect(editor.hook.result.current.pause).toBeNull();
    await tick(2000);
    expect(triggerRun).not.toHaveBeenCalled();
    editor.edit([fastqc(8), shell('echo guest-was-here')]);
    await tick(2000);
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('a tab that joins a room is not run when the room fills it', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('mine', 'Mine', [fastqc()]), triggerRun);
    await tick(2000);
    // The join names the tab after the room, then the room's content arrives.
    act(() => editor.hook.result.current.updateWorkflow(0, { id: 'room-1' }));
    const server = new Y.Doc();
    workflowToDoc(wf('room-1', 'Host', [shell('echo from-the-room')]), server);
    const doc = new Y.Doc();
    const room = editor.bindRoom(doc, 'room-1');
    act(() => { store.set(collabRoomIdAtom, 'room-1'); room.start(false); });
    act(() => { Y.applyUpdate(doc, Y.encodeStateAsUpdate(server), 'remote'); room.markSynced(); });
    await tick(2000);
    expect(editor.hook.result.current.activeWorkflow.nodes.map(node => node.type)).toEqual(['generic_command']);
    expect(triggerRun).not.toHaveBeenCalled();
    act(() => { room.stop(); store.set(collabRoomIdAtom, null); });
    expect(foreignContent.has('room-1')).toBe(true);
    await tick(2000);
    expect(triggerRun).not.toHaveBeenCalled();
  });

  it('a room that hands the tab only what it already holds marks nothing', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    const doc = new Y.Doc();
    const room = editor.bindRoom(doc, 'wf');
    act(() => { store.set(collabRoomIdAtom, 'wf'); room.start(true); });
    // A participant moves a node: nothing a run does changes.
    remoteEdit(doc, nodes => nodes.set('qc', { ...fastqc(), position: [300, 300] }));
    await tick(2000);
    expect(editor.hook.result.current.activeWorkflow.nodes[0].position).toEqual([300, 300]);
    act(() => { room.stop(); store.set(collabRoomIdAtom, null); });
    expect(editor.hook.result.current.pause).toBeNull();
    editor.edit([fastqc(2)]);
    await tick(2000);
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });
});

describe('an assistant draft the person applied', () => {
  it('is not run until the person presses Run; then the mode runs their own edits again', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    await tick(2000);
    act(() => editor.apply(wf('draft', 'Draft', [shell('echo from-the-assistant')])));
    await tick(2000);
    expect(editor.hook.result.current.pause).toBe('foreign');
    expect(triggerRun).not.toHaveBeenCalled();

    // A run nobody pressed of that tab is refused before anything is checked or sent.
    const auto = runHost();
    let autoStarted: string[] = ['?'];
    await act(async () => {
      autoStarted = await submitWorkflowRun({ workflow: editor.hook.result.current.activeWorkflow, mode: 'local', trigger: 'auto' }, auto);
    });
    expect(autoStarted).toEqual([]);
    expect(auto.validate).not.toHaveBeenCalled();
    expect(auto.submit).not.toHaveBeenCalled();

    // Run selected runs a part of it: the rest is still not run by the mode.
    expect(await editor.pressRun(runHost(), ['cmd'])).toHaveLength(1);
    expect(editor.hook.result.current.pause).toBe('foreign');

    expect(await editor.pressRun()).toHaveLength(1);
    expect(editor.hook.result.current.pause).toBeNull();
    editor.edit([shell('echo edited-by-me')]);
    await tick(2000);
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('a draft applied while a press is on its way stays marked after that press', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    act(() => editor.apply(wf('draft', 'Draft', [shell('echo first')])));
    const host = runHost();
    let release: () => void = () => {};
    host.validate.mockImplementationOnce(() => new Promise(resolve => { release = () => resolve({ valid: true, errors: [] }); }));
    let press: Promise<string[]> = Promise.resolve([]);
    act(() => { press = submitWorkflowRun({ workflow: editor.hook.result.current.activeWorkflow, mode: 'local' }, host); });
    // The press is with the engine's check when the second draft is applied.
    await tick(0);
    expect(host.validate).toHaveBeenCalledTimes(1);
    act(() => editor.apply(wf('draft', 'Draft', [shell('echo second')])));
    await act(async () => { release(); await press; });
    expect(host.submit).toHaveBeenCalledTimes(1);
    expect(editor.hook.result.current.pause).toBe('foreign');
  });

  it('a draft that holds what the tab holds marks nothing', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    act(() => editor.apply(wf('draft', 'Renamed by the assistant', [fastqc()])));
    expect(editor.hook.result.current.pause).toBeNull();
  });
});

describe('what is not an edit', () => {
  it('a template a link put into the blank tab is opened, not run; the person\'s own edits then run it', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Untitled', []), triggerRun);
    await tick(2000);
    // What the shell does when a template link fills the blank start tab.
    act(() => {
      queueContentOpened('wf');
      editor.hook.result.current.setWorkflow(0, () => wf('wf', 'Template', [fastqc(), shell('echo shipped')]));
    });
    await tick(2000);
    expect(triggerRun).not.toHaveBeenCalled();
    expect(editor.hook.result.current.pause).toBeNull();
    editor.edit([fastqc(2), shell('echo shipped')]);
    await tick(2000);
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('a tab switch, a rename, a note\'s text and a frame\'s title start nothing', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [frame('Phase 1'), note('first'), fastqc()]), triggerRun);
    await tick(2000);
    act(() => { editor.hook.result.current.addWorkflow(wf('other', 'Other', [shell('echo other')])); });
    await tick(2000);
    act(() => { editor.hook.result.current.setActiveIndex(0); });
    await tick(2000);
    act(() => { editor.hook.result.current.updateWorkflow(0, { name: 'Renamed' }); });
    await tick(2000);
    editor.edit([frame('Phase 1'), note('second thoughts'), fastqc()]);
    await tick(2000);
    editor.edit([frame('Quality control'), note('second thoughts'), fastqc()]);
    await tick(2000);
    expect(triggerRun).not.toHaveBeenCalled();
    editor.edit([frame('Quality control'), note('second thoughts'), fastqc(2)]);
    await tick(2000);
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });

  it('the mark goes with the tab: a draft that got its row, a closed tab reopened beside itself', async () => {
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    act(() => editor.apply(wf('draft', 'Draft', [shell('echo from-the-assistant')])));
    // The draft's row was created: the tab goes on under the row's id.
    workflowDocuments.rename('wf', 'row-1');
    expect(foreignContent.has('wf')).toBe(false);
    expect(foreignContent.has('row-1')).toBe(true);
    // A closed copy of a marked tab reopened while the tab is still open gets an id of its own, and the mark.
    const marked = editor.hook.result.current.activeWorkflow;
    act(() => { editor.hook.result.current.updateWorkflow(0, { id: 'row-1' }); });
    await act(async () => {
      await editor.hook.result.current.reopenTabs([{
        key: 'closed', id: 'row-1', name: 'Mine', index: 1, viewport: null, closedAt: Date.now(), workflow: { ...marked, id: 'row-1' },
      }]);
    });
    const reopened = editor.hook.result.current.workflows.find(tab => tab.id !== 'row-1');
    expect(reopened?.nodes.map(node => node.type)).toEqual(['generic_command']);
    expect(foreignContent.has(reopened?.id)).toBe(true);
  });
});

describe('a reload', () => {
  it('keeps a marked tab paused: the tabs come back with their marks', async () => {
    const triggerRun = vi.fn();
    const first = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun);
    act(() => first.apply(wf('draft', 'Draft', [shell('echo from-the-assistant')])));
    // The tab is written to this browser after a short pause, like every edit.
    await tick(1000);
    expect(JSON.parse(localStorage.getItem(FOREIGN_CONTENT_KEY) ?? '[]')).toEqual(['wf']);
    const stored = localStorage.getItem(LOCAL_WORKFLOWS_KEY);
    first.hook.unmount();

    const restored = JSON.parse(stored ?? '{}') as { workflows: Workflow[] };
    const again = mountEditor(restored.workflows[0], triggerRun);
    expect(again.hook.result.current.activeWorkflow.nodes.map(node => node.type)).toEqual(['generic_command']);
    expect(again.hook.result.current.queueMode).toBe('change');
    expect(again.hook.result.current.pause).toBe('foreign');
    again.edit([shell('echo edited-after-reload')]);
    await tick(2000);
    expect(triggerRun).not.toHaveBeenCalled();
  });
});

describe('instant mode', () => {
  it('repeats a run of the person\'s own content, not one the room changed while it ran', async () => {
    localStorage.setItem('bionodulo.queueMode', 'instant');
    let latest: RunRecord | undefined;
    const triggerRun = vi.fn();
    const editor = mountEditor(wf('wf', 'Mine', [fastqc()]), triggerRun, () => latest);
    const finish = (runId: string) => {
      latest = { run_id: runId, status: 'completed', workflow_id: 'wf' } as RunRecord;
      act(() => { editor.hook.rerender(); });
    };
    const [own] = await editor.pressRun();
    finish(own);
    await tick(300);
    expect(triggerRun).toHaveBeenCalledTimes(1);

    // The next own run: a guest changes the tab while it goes.
    const [next] = await editor.pressRun();
    const doc = new Y.Doc();
    const room = editor.bindRoom(doc, 'wf');
    act(() => { store.set(collabRoomIdAtom, 'wf'); room.start(true); });
    remoteEdit(doc, nodes => nodes.set('cmd', shell('echo guest-was-here')));
    act(() => { room.stop(); store.set(collabRoomIdAtom, null); });
    finish(next);
    await tick(300);
    expect(triggerRun).toHaveBeenCalledTimes(1);
  });
});

describe('the content key a queue mode follows', () => {
  const sub = (innerNodes: WorkflowNode[]): WorkflowNode => ({
    id: 'sub', type: 'subgraph', position: [0, 400],
    params: { workflow: { nodes: innerNodes, edges: [], groups: [] }, input_ports: [], output_ports: [] },
  });

  it('changes with what a run does, not with values written in another order, notes, frames or places', () => {
    const base = wf('wf', 'Mine', [{ id: 'qc', type: 'fastqc', position: [0, 0], params: { threads: 2, adapters: 'a.txt' } }, note('why')]);
    const key = runContentKey(base);
    expect(runContentKey({ ...base, nodes: [{ ...base.nodes[0], position: [90, 90], params: { adapters: 'a.txt', threads: 2 } }, note('why not')] })).toBe(key);
    expect(runContentKey({ ...base, nodes: [...base.nodes, frame('Phase 1')] })).toBe(key);
    expect(runContentKey({ ...base, nodes: [{ ...base.nodes[0], params: { threads: 4, adapters: 'a.txt' } }, note('why')] })).not.toBe(key);
    expect(runContentKey({ ...base, nodes: [{ ...base.nodes[0], ui: { muted: true } }, note('why')] })).not.toBe(key);
  });

  it('reads a subgraph by what it runs: a note or a place inside it is no change, a value is', () => {
    const inner = [fastqc(), note('inside')];
    const key = runContentKey(wf('wf', 'Mine', [sub(inner)]));
    expect(runContentKey(wf('wf', 'Mine', [sub([{ ...fastqc(), position: [50, 50] }, note('changed')])]))).toBe(key);
    expect(runContentKey(wf('wf', 'Mine', [sub([fastqc(3), note('inside')])]))).not.toBe(key);
  });
});
