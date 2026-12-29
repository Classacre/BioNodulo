// A workflow somebody else may have made (a file, the Files panel, a share
// address) runs nothing by itself: with "On change" the tab it opened in waits
// for one press of Run. The editor's real tabs, the queue mode, the pause the
// shell gives it, the run path a press takes, and the real import on top.
import { act, renderHook } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { RoomSync } from '../collab/roomSync';
import { workflowToDoc } from '../collab/yjsDoc';
import { foreignContent, runContentKey, useQueuePause } from '../features/runs/foreignContent';
import { ownRunIdsAtom } from '../features/runs/runOwnership';
import { submitWorkflowRun, type RunSubmissionHost } from '../features/runs/runSubmission';
import { useTemplateActions } from '../features/templates/useTemplateActions';
import { offerLocalDraftImport } from '../features/workflow/importLocalDrafts';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { useOwnedWorkflowHistory } from '../hooks/workflow/useOwnedWorkflowHistory';
import { queueModeAtom, useQueueMode } from '../hooks/workflow/useQueueMode';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { cloudConfigAtom } from '../state/appAtoms';
import { collabRoom, collabRoomIdAtom, type CollabRoomSync } from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { runSubmittingAtom } from '../state/runAtoms';
import { runsAtom } from '../state/runs';
import type { ResolveReport, RunRecord, TemplateInfo, Workflow, WorkflowNode } from '../types';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { buildShareUrl } from '../utils/workflowShare';
import { roomHost } from './helpers/roomHost';
import '../i18n';

const api = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../api/client', async importOriginal => ({ ...(await importOriginal<typeof import('../api/client')>()), apiGet: api.apiGet }));
const build = vi.hoisted(() => ({ hosted: false }));
vi.mock('../hostedBuild', async importOriginal => ({
  ...(await importOriginal<typeof import('../hostedBuild')>()), isHostedEditorBuild: () => build.hosted,
}));
const logged = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../state/logging', () => logged);

const store = getDefaultStore();
const t = ((key: string) => key) as unknown as TFunction;
const owner = {};
const canvas: { current: { frameWorkflow: () => void } | null } = { current: null };

const node = (id: string, type: string, params: Record<string, unknown> = {}): WorkflowNode => ({ id, type, position: [0, 0], params });
const shell = (command = 'echo theirs') => node('cmd', 'generic_command', { command });
const wf = (id: string, name: string, nodes: WorkflowNode[]): Workflow => ({
  id, version: '2.0', app: 'bionodulo', name, description: '', nodes, edges: [], outputs: {}, parameters: [],
});
/** What somebody sent: a value to edit and a command nobody has read. */
const theirs = (id = 'theirs') => wf(id, 'Theirs', [node('a', 'string_format', { template: 'x' }), shell()]);

const READY: ResolveReport = {
  missing_nodes: [], missing_packages: [], missing_r_packages: [], missing_executables: [], required_packages: [], errors: [],
  env_id: 'env', env_ready: true, execution_ready: true, installable: true, has_issues: false, summary: '',
};
let runNumber = 0;
const runHost = () => ({
  editorMode: false, objectInfo: {},
  validate: vi.fn(async () => ({ valid: true, errors: [] })),
  resolve: vi.fn(async () => READY),
  submit: vi.fn(async () => ({ run_id: `run-${++runNumber}`, status: 'pending' }) as RunRecord),
  cloudRuns: { poll: vi.fn(), rememberSource: vi.fn(), reconcileSubmission: vi.fn() },
}) as unknown as RunSubmissionHost;

async function tick(ms = 0) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
}

/** The local editor's tabs, its queue mode and its ways to open a workflow, wired as the shell wires them. */
function mountEditor(start: Workflow | null = wf('mine', 'Mine', [node('qc', 'fastqc', { threads: 1 })])) {
  if (start) localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [start] }));
  const triggerRun = vi.fn();
  const hook = renderHook(() => {
    const tabs = useWorkflow();
    const active = tabs.activeWorkflow;
    const pause = useQueuePause(active.id);
    useQueueMode({
      enabled: true, contentKey: runContentKey(active), submitting: useAtomValue(runSubmittingAtom), paused: pause !== null,
      activeNodes: active.nodes, latestRun: undefined, activeWorkflowId: active.id, triggerRun,
    });
    const history = useOwnedWorkflowHistory({
      owner: 'me', documentId: active.id, workflow: active, getViewport: () => undefined,
      apply: ({ nodes, edges, parameters }) => tabs.editWorkflow(tabs.activeIndex, { nodes, edges, parameters }),
    });
    const actions = useTemplateActions({
      editorMode: false, linkReady: false, objectInfo: {}, workflowsRef: { current: tabs.workflows }, activeWorkflowRef: { current: active },
      dirtyIdsRef: { current: tabs.dirtyIds }, activeIndex: tabs.activeIndex, activeWorkflowId: active.id,
      collabSessionActive: useAtomValue(collabRoomIdAtom) === active.id,
      storageScope: LOCAL_BROWSER_STORAGE_SCOPE, storageOwner: owner, storageOwnerRef: { current: owner },
      setWorkflow: tabs.setWorkflow, addWorkflow: tabs.addWorkflow, setActiveIndex: tabs.setActiveIndex, canvasRef: canvas, t,
    });
    return { tabs, active, pause, history, actions };
  });
  const now = () => hook.result.current;
  return {
    hook, now, triggerRun,
    importIt: (workflow: Workflow) => act(() => { now().actions.importWorkflow(workflow); }),
    /** This person changes the first step. */
    edit: (value: string) => act(() => {
      const [first, ...rest] = now().active.nodes;
      now().tabs.updateWorkflow(now().tabs.activeIndex, { nodes: [{ ...first, params: { ...first.params, template: value } }, ...rest] });
    }),
    pressRun: (targetNodes?: string[]) => act(async () => {
      await submitWorkflowRun({ workflow: now().active, mode: 'local', targetNodes }, runHost());
    }),
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  foreignContent.reload();
  build.hosted = false;
  canvas.current = null;
  api.apiGet.mockReset();
  store.set(queueModeAtom, 'change');
  store.set(cloudConfigAtom, null);
  store.set(collabRoomIdAtom, null);
  store.set(runsAtom, []);
  store.set(ownRunIdsAtom, new Set<string>());
  dismissAllNotifications();
});
afterEach(() => {
  vi.useRealTimers();
  collabRoom.current = null;
  store.set(collabRoomIdAtom, null);
  window.history.replaceState(null, '', '/');
});

describe('with "On change", a workflow opened from a file', () => {
  it('is not run by an edit until Run was pressed once; then the person\'s own edits run it again', async () => {
    const editor = mountEditor();
    editor.importIt(theirs());
    await tick(2000);
    expect(editor.now().active.name).toBe('Theirs');
    editor.edit('y');
    await tick(2000);
    expect(editor.triggerRun).not.toHaveBeenCalled();
    expect(editor.now().pause).toBe('foreign');

    // Run selected runs a part of it: what the rest does is still unread.
    await editor.pressRun(['a']);
    expect(editor.now().pause).toBe('foreign');
    await editor.pressRun();
    expect(editor.now().pause).toBeNull();
    editor.edit('z');
    await tick(2000);
    expect(editor.triggerRun).toHaveBeenCalledTimes(1);
  });

  it('is not run either when it came with a share address', async () => {
    window.history.replaceState(null, '', (await buildShareUrl(theirs(), {}, '/'))!.url);
    const editor = mountEditor();
    await tick(2000);
    expect(editor.now().active.name).toBe('Theirs');
    editor.edit('y');
    await tick(2000);
    expect(editor.triggerRun).not.toHaveBeenCalled();
    expect(editor.now().pause).toBe('foreign');
  });

  it('is still not run after a reload', async () => {
    const first = mountEditor();
    first.importIt(theirs());
    await tick(1000);
    first.hook.unmount();
    foreignContent.reload();

    const again = mountEditor(null);
    expect(again.now().active.name).toBe('Theirs');
    expect(again.now().pause).toBe('foreign');
    again.edit('after the reload');
    await tick(2000);
    expect(again.triggerRun).not.toHaveBeenCalled();
  });

  it('is marked even when what follows the opening goes wrong', () => {
    const editor = mountEditor();
    canvas.current = { frameWorkflow: () => { throw new Error('no canvas'); } };
    act(() => { expect(() => editor.now().actions.importWorkflow(theirs())).toThrow('no canvas'); });
    expect(editor.now().active.name).toBe('Theirs');
    expect(editor.now().pause).toBe('foreign');
  });

  it('opened twice gives two tabs, and both wait', () => {
    const editor = mountEditor();
    editor.importIt(theirs());
    editor.importIt(theirs());
    const opened = editor.now().tabs.workflows.slice(1);
    expect(opened.map(tab => tab.name)).toEqual(['Theirs', 'Theirs (2)']);
    expect(new Set(opened.map(tab => tab.id)).size).toBe(2);
    expect(opened.every(tab => foreignContent.has(tab.id))).toBe(true);
  });

  it('keeps waiting as a duplicate and as a closed tab opened again', async () => {
    const editor = mountEditor();
    editor.importIt(theirs());
    const { active } = editor.now();
    // What the tab menu's Duplicate does.
    let copy = '';
    act(() => { copy = editor.now().tabs.addWorkflow({ ...active, id: undefined }, { distinctName: true }); foreignContent.copy(active.id, copy); });
    expect(editor.now().pause).toBe('foreign');

    act(() => editor.now().tabs.closeTab(editor.now().tabs.workflows.findIndex(tab => tab.id === active.id)));
    await act(async () => {
      await editor.now().tabs.reopenTabs([{ key: 'k', id: active.id, name: 'Theirs', index: 1, viewport: null, closedAt: 0, workflow: active }]);
    });
    expect(editor.now().active.id).toBe(active.id);
    expect(editor.now().pause).toBe('foreign');
  });

  it('without a single node waits for nothing', () => {
    const editor = mountEditor();
    editor.importIt(wf('blank', 'Blank', []));
    expect(editor.now().active.name).toBe('Blank');
    expect(editor.now().pause).toBeNull();
  });

  it('put into a shared workflow by an editor waits for Run after the session has ended', async () => {
    const editor = mountEditor();
    const doc = new Y.Doc();
    const room = new RoomSync(doc, 'mine', roomHost({ current: null }, {
      getWorkflow: () => editor.now().tabs.workflows.find(tab => tab.id === 'mine') ?? null,
      applyRemote: change => editor.now().tabs.updateWorkflowFromRoom('mine', change),
    }));
    collabRoom.current = {
      replaceWorkflow: next => { workflowToDoc(next, doc); }, canWrite: () => true, viewerOfSession: () => false, othersPresent: () => false,
    } as unknown as CollabRoomSync;
    act(() => { store.set(collabRoomIdAtom, 'mine'); room.start(true); });
    editor.importIt(theirs());
    expect([...doc.getMap('nodes').keys()].sort()).toEqual(['a', 'cmd']);
    expect(editor.now().pause).toBe('room');

    act(() => { room.stop(); store.set(collabRoomIdAtom, null); });
    collabRoom.current = null;
    expect(editor.now().active.id).toBe('mine');
    editor.edit('y');
    await tick(2000);
    expect(editor.triggerRun).not.toHaveBeenCalled();
    expect(editor.now().pause).toBe('foreign');
  });
});

describe('what the person made or chose from the app', () => {
  it('a template and a new tab are not marked', async () => {
    api.apiGet.mockImplementation(async () => wf('qc', 'QC', [node('a', 'string_format'), shell('echo shipped')]));
    const editor = mountEditor();
    await act(async () => { await editor.now().actions.loadTemplate({ id: 'qc', name: 'QC', filename: 'qc.json' } as TemplateInfo); });
    expect(editor.now().active.name).toBe('QC');
    expect(editor.now().pause).toBeNull();
    editor.edit('mine');
    await tick(2000);
    expect(editor.triggerRun).toHaveBeenCalledTimes(1);
    act(() => { editor.now().tabs.addTab(); });
    expect(editor.now().pause).toBeNull();
  });

  it('the workflows this browser kept are not marked when they become drafts of an account', () => {
    build.hosted = true;
    const editor = mountEditor();
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ version: 1, activeIndex: 0, workflows: [wf('draft', 'Draft', [shell('echo mine')])] }));
    act(() => { expect(offerLocalDraftImport(draft => { editor.now().tabs.addWorkflow(draft); })).toBe(true); });
    act(() => { getNotificationsSnapshot()[0].actions![0].onClick(); });
    expect(editor.now().active.name).toBe('Draft');
    expect(editor.now().pause).toBeNull();
  });
});

describe('the assistant\'s Apply outside a shared session', () => {
  const parameters = [{ name: 'threads', type: 'INT', value: 4 }];
  const comments = [{ id: 'c1', content: 'note' }] as unknown as Workflow['comments'];
  const proposal = (more: Partial<Workflow> = {}) => {
    const { parameters: _parameters, ...draft } = wf('draft', 'Mine', [node('qc', 'fastqc', { threads: 9 })]);
    return { ...draft, ...more } as Workflow;
  };
  const held = (editor: ReturnType<typeof mountEditor>) => {
    const { active } = editor.now();
    return { threads: active.nodes[0].params.threads, parameters: active.parameters, comments: active.comments };
  };

  it('keeps the parameters and comments the proposal does not bring, and so does Undo', async () => {
    const editor = mountEditor({ ...wf('mine', 'Mine', [node('qc', 'fastqc', { threads: 1 })]), parameters, comments });
    await act(async () => { expect(await editor.now().actions.applyWorkflow(proposal())).toBe(true); });
    expect(held(editor)).toEqual({ threads: 9, parameters, comments });
    act(() => { editor.now().history.undo(); });
    expect(held(editor)).toEqual({ threads: 1, parameters, comments });
  });

  it('takes those it brings', async () => {
    const editor = mountEditor({ ...wf('mine', 'Mine', [node('qc', 'fastqc', { threads: 1 })]), parameters, comments });
    const brought = [{ name: 'genome', type: 'STRING', value: 'hg38' }];
    await act(async () => { await editor.now().actions.applyWorkflow(proposal({ parameters: brought, comments: [] })); });
    expect(held(editor)).toEqual({ threads: 9, parameters: brought, comments: [] });
    act(() => { editor.now().history.undo(); });
    expect(editor.now().active.parameters).toEqual(parameters);
  });
});
