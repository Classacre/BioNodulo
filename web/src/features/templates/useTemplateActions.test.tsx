import { act, renderHook, waitFor } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { collabRoom, collabRoomIdAtom, type CollabRoomSync } from '../../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../../state/notifications';
import { getRecentWorkflows } from '../../state/recentWorkflows';
import type { TemplateInfo, Workflow } from '../../types';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../../utils/browserStorageScope';
import { buildShareUrl } from '../../utils/workflowShare';
import { saveMarks } from '../auditLog/saveMarks';
import { foreignContent } from '../runs/foreignContent';
import { workflowDocuments } from '../workflow/documents';
import { getDialogSnapshot, resolveDialog } from '../../state/dialogs';
import { setLanguage } from '../../i18n';
import type { OpenWorkflow } from '../workflow/openWorkflow';
import { useTemplateActions, type TemplateActionsHost } from './useTemplateActions';

const api = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('../../api/client', async importOriginal => ({
  ...await importOriginal<typeof import('../../api/client')>(),
  apiGet: api.apiGet,
}));

const t = ((key: string) => key) as unknown as TFunction;
const owner = {};
const open = (id: string, nodes = 0): OpenWorkflow => ({
  id, name: id, app: 'bionodulo', version: '2.0', description: '', outputs: {}, parameters: [{ name: 'p', type: 'string' }],
  nodes: Array.from({ length: nodes }, (_, index) => ({ id: `n${index}`, type: 'debug', position: [0, index * 100] as [number, number], params: {} })),
  edges: [],
});
const template: TemplateInfo = { id: 'qc', name: 'QC', filename: 'qc.json', description: '', node_count: 1 } as TemplateInfo;
const templateWorkflow = (): Workflow => ({
  name: 'QC', app: 'bionodulo', version: '2.0', description: '', outputs: {},
  nodes: [{ id: 'reads', type: 'input_fastq', position: [0, 0], params: {} }], edges: [],
});

function host(patch: Partial<TemplateActionsHost> = {}): TemplateActionsHost {
  const tabs = [open('tab', 1)];
  return {
    editorMode: false, linkReady: false, objectInfo: {},
    workflowsRef: { current: tabs }, activeWorkflowRef: { current: tabs[0] }, dirtyIdsRef: { current: new Set() },
    activeIndex: 0, activeWorkflowId: 'tab', collabSessionActive: false,
    storageScope: LOCAL_BROWSER_STORAGE_SCOPE, storageOwner: owner, storageOwnerRef: { current: owner },
    setWorkflow: vi.fn(), addWorkflow: vi.fn(() => 'new-tab'), setActiveIndex: vi.fn(),
    canvasRef: { current: { frameWorkflow: vi.fn() } }, t,
    ...patch,
  };
}

beforeEach(() => {
  api.apiGet.mockReset().mockImplementation(async () => templateWorkflow());
  localStorage.clear();
  dismissAllNotifications();
});
afterEach(() => {
  collabRoom.current = null;
  window.history.replaceState(null, '', '/');
  vi.restoreAllMocks();
});

describe('opening a template', () => {
  it('opens a new tab on the desktop, fitted, and lists it among the recent workflows', async () => {
    const props = host();
    const { result } = renderHook(() => useTemplateActions(props));

    await act(async () => { expect(await result.current.loadTemplate(template)).toBe(true); });

    expect(props.addWorkflow).toHaveBeenCalledOnce();
    const added = vi.mocked(props.addWorkflow).mock.calls[0][0];
    expect(added.nodes[0].id).toMatch(/^input_fastq_[0-9a-z]{8}$/);
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('new-tab');
    expect(getRecentWorkflows()).toEqual([expect.objectContaining({ id: 'new-tab', source: 'template', filename: 'qc.json' })]);
    expect(props.setWorkflow).not.toHaveBeenCalled();
  });

  it('replaces the content of a blank hosted tab as a whole, one undo step, under the tab\'s id', async () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const blank = open('row');
    const props = host({ editorMode: true, workflowsRef: { current: [blank] }, activeWorkflowRef: { current: blank }, activeWorkflowId: 'row' });
    const { result } = renderHook(() => useTemplateActions(props));

    await act(async () => { await result.current.loadTemplate(template); });

    expect(contentReplaced).toHaveBeenCalledExactlyOnceWith('row');
    const replace = vi.mocked(props.setWorkflow).mock.calls[0];
    expect(replace[0]).toBe(0);
    const replaced = replace[1](blank);
    expect(replaced).toMatchObject({ id: 'row', name: 'QC' });
    // No parameters are kept from what the tab held.
    expect(replaced.parameters).toBeUndefined();
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('row');
  });

  it('opens nothing for a page whose storage owner changed while the template loaded', async () => {
    const props = host({ storageOwnerRef: { current: {} } });
    const { result } = renderHook(() => useTemplateActions(props));
    await act(async () => { await result.current.loadTemplate(template); });
    expect(props.addWorkflow).not.toHaveBeenCalled();
    // The gallery closes: the choice was the other person's. A link is told, and asks again for the account that is there.
    await act(async () => { await expect(result.current.loadTemplate(template)).resolves.toBe(true); });
    await act(async () => { await expect(result.current.loadTemplate(template, 'link')).resolves.toBe(false); });
    expect(props.addWorkflow).not.toHaveBeenCalled();
  });
});

describe('importing a workflow', () => {
  it('in a room, replaces the shared tab as a whole, as one undo step, and hands it to the room', async () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => true, viewerOfSession: () => false } as unknown as CollabRoomSync;
    const props = host({ collabSessionActive: true });
    const { result } = renderHook(() => useTemplateActions(props));

    act(() => result.current.importWorkflow(templateWorkflow()));

    expect(contentReplaced).toHaveBeenCalledExactlyOnceWith('tab');
    const replaced = vi.mocked(props.setWorkflow).mock.calls[0][1](open('tab', 1));
    expect(replaced).toMatchObject({ id: 'tab', name: 'QC' });
    expect(replaced.parameters).toBeUndefined();
    expect(replaceWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ id: 'tab', name: 'QC' }));
    expect(props.addWorkflow).not.toHaveBeenCalled();
  });

  it('takes a #share link out of the address at start and opens its workflow once', async () => {
    window.history.replaceState(null, '', (await buildShareUrl(templateWorkflow(), {}, '/'))!.url);
    const props = host();
    const { rerender } = renderHook(() => useTemplateActions(props));
    rerender();

    expect(window.location.hash).toBe('');
    expect(props.addWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'QC' }), { distinctName: true });
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('new-tab');
  });
});

describe('the assistant\'s workflow', () => {
  it('replaces the open tab as one undo step', async () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const props = host();
    const { result } = renderHook(() => useTemplateActions(props));
    // What the person did before is saved without the mark, and without the proposal.
    const apart = vi.fn(() => { expect([saveMarks.of('tab').assistant, vi.mocked(props.setWorkflow).mock.calls]).toEqual([undefined, []]); });
    const stop = workflowDocuments.onSetApart(apart);

    expect(saveMarks.of('tab').assistant).toBeUndefined();
    await act(async () => { await result.current.applyWorkflow(templateWorkflow()); });
    // The next save of this workflow tells the audit log whose work it takes along.
    expect(saveMarks.of('tab').assistant).toBeDefined();
    expect(apart).toHaveBeenCalledExactlyOnceWith('tab');
    stop();

    expect(contentReplaced).toHaveBeenCalledExactlyOnceWith('tab');
    expect(vi.mocked(props.setWorkflow).mock.calls[0][1](open('tab'))).toMatchObject({ id: 'tab', name: 'QC' });
  });
});

describe('the assistant\'s workflow, when the open tab changed since it was asked', () => {
  const step = (id: string, params = {}) => ({ id, type: 'debug', position: [0, 0] as [number, number], params });
  /** The tab as it was sent, and as it is by now. */
  function changed(...now: Workflow['nodes']) {
    const sent = { ...open('tab'), nodes: [step('n0', { threads: 4 })] };
    const tab = { ...sent, nodes: now };
    const tabs = [tab];
    const props = host({
      workflowsRef: { current: tabs }, activeWorkflowRef: { current: tab },
      setWorkflow: vi.fn((index, updater) => { tabs[index] = updater(tabs[index]) as OpenWorkflow; }),
    });
    const { result } = renderHook(() => useTemplateActions(props));
    const proposal = { ...templateWorkflow(), name: 'tab', nodes: [step('n0', { threads: 8 })] };
    const { name, nodes, edges, parameters, comments } = sent;
    return { tabs, apply: () => result.current.applyWorkflow(proposal, { name, nodes, edges, parameters, comments }) };
  }
  const steps = (tab: Workflow) => tab.nodes.map(({ id, params }) => [id, params]);

  it('keeps the step somebody else saved meanwhile, and is one change of the assistant\'s', async () => {
    const commitChange = vi.spyOn(workflowDocuments, 'commitChange');
    // The session this person is in is about another tab: nothing of this one goes there.
    const onNodesChanged = vi.fn();
    collabRoom.current = { canWrite: () => true, viewerOfSession: () => true, onNodesChanged } as unknown as CollabRoomSync;
    const { tabs, apply } = changed(step('n0', { threads: 4 }), step('theirs'));
    await act(async () => { expect(await apply()).toBe(true); });
    expect(steps(tabs[0])).toEqual([['n0', { threads: 8 }], ['theirs', {}]]);
    expect(tabs[0].parameters).toEqual([{ name: 'p', type: 'string' }]);
    expect(commitChange).toHaveBeenCalledOnce();
    expect(saveMarks.of('tab').assistant).toBeDefined();
    expect(onNodesChanged).not.toHaveBeenCalled();
    expect(getDialogSnapshot()).toEqual([]);
  });

  it.each([['theirs', 2, true], ['mine', 8, true], [null, 2, false]] as const)('asks where both changed the same step: %s', async (answer, threads, applied) => {
    const { tabs, apply } = changed(step('n0', { threads: 2 }), step('theirs'));
    let applying!: Promise<boolean>;
    act(() => { applying = apply(); });
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, answer); expect(await applying).toBe(applied); });
    expect(steps(tabs[0])).toEqual([['n0', { threads }], ['theirs', {}]]);
  });

  it('replaces the tab as before when it holds what the proposal was made from', async () => {
    const contentReplaced = vi.spyOn(workflowDocuments, 'contentReplaced');
    const { tabs, apply } = changed(step('n0', { threads: 4 }));
    await act(async () => { expect(await apply()).toBe(true); });
    expect(steps(tabs[0])).toEqual([['n0', { threads: 8 }]]);
    expect(contentReplaced).toHaveBeenCalledOnce();
  });
});

describe('for somebody who may only view the session', () => {
  /** What the open room says of this person; `viewer` of the session, `writes` the tab on screen. */
  function room({ viewer = true, writes = false } = {}) {
    const replaceWorkflow = vi.fn();
    collabRoom.current = {
      replaceWorkflow, canWrite: () => writes, viewerOfSession: () => viewer, othersPresent: () => true,
    } as unknown as CollabRoomSync;
    return replaceWorkflow;
  }
  /** Props of a session whose shared tab holds `nodes` nodes. */
  const inSession = (nodes = 1, patch: Partial<TemplateActionsHost> = {}) => {
    const tab = open('tab', nodes);
    return host({ collabSessionActive: true, workflowsRef: { current: [tab] }, activeWorkflowRef: { current: tab }, ...patch });
  };
  const titles = () => getNotificationsSnapshot().map(item => item.title);
  /** A template that arrives when told. */
  function slowTemplate() {
    let arrive!: () => void;
    api.apiGet.mockImplementation(() => new Promise(resolve => { arrive = () => resolve(templateWorkflow()); }));
    return () => arrive();
  }

  it('an import opens in a tab of its own, and a message names the shared workflow as text', async () => {
    const markup = '<img src=x onerror=alert(1)>';
    const replaceWorkflow = room();
    const props = inSession(1, { activeWorkflowRef: { current: { ...open('tab', 1), name: markup } } });
    const { result } = renderHook(() => useTemplateActions(props));
    act(() => { expect(result.current.importWorkflow(templateWorkflow())).toBe(true); });
    expect(props.addWorkflow).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ name: 'QC' }), { distinctName: true });
    expect(props.setWorkflow).not.toHaveBeenCalled();
    expect(replaceWorkflow).not.toHaveBeenCalled();
    await waitFor(() => expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({
      tone: 'info', title: 'Opened in a tab of its own',
      message: `You can view "${markup}" but not change it, so this opened beside it. The shared workflow is as it was.`,
    })]));
  });

  it('a second import, with the tab of the first on screen, opens another tab without a message', async () => {
    room();
    const props = inSession();
    const { result, rerender } = renderHook(() => useTemplateActions(props));
    act(() => { result.current.importWorkflow(templateWorkflow()); });
    await waitFor(() => expect(titles()).toHaveLength(1));
    // The first one's tab is on screen now, and it has a room of its own, which this person may write.
    room({ writes: true });
    props.activeWorkflowId = 'new-tab';
    props.activeWorkflowRef.current = open('new-tab', 1);
    rerender();
    act(() => { result.current.importWorkflow(templateWorkflow()); });
    expect(props.addWorkflow).toHaveBeenCalledTimes(2);
    expect(props.setWorkflow).not.toHaveBeenCalled();
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 20); }); });
    expect(titles()).toHaveLength(1);
  });

  it.each(['gallery', 'link'] as const)('a template from the %s opens in a tab of its own, without a question', async source => {
    const replaceWorkflow = room();
    // A blank shared tab is one a link would fill.
    const blank = { ...open('tab'), name: 'Untitled', parameters: [] };
    const props = inSession(1, source === 'link' ? { workflowsRef: { current: [blank] }, activeWorkflowRef: { current: blank } } : {});
    const { result } = renderHook(() => useTemplateActions(props));
    await act(async () => { expect(await result.current.loadTemplate(template, source)).toBe(true); });
    expect(getDialogSnapshot()).toEqual([]);
    expect(props.addWorkflow).toHaveBeenCalledOnce();
    expect(props.setWorkflow).not.toHaveBeenCalled();
    expect(replaceWorkflow).not.toHaveBeenCalled();
    await waitFor(() => expect(titles()).toEqual(['Opened in a tab of its own']));
  });

  it.each([
    ['is made an editor', () => { room({ viewer: false, writes: true }); }],
    ['has left the session', () => { collabRoom.current = null; }],
  ])('a template opens in a tab of its own also when the person %s while it loads: nobody was asked', async (_what, meanwhile) => {
    const arrive = slowTemplate();
    room();
    const props = inSession();
    const { result } = renderHook(() => useTemplateActions(props));
    await act(async () => {
      const loading = result.current.loadTemplate(template);
      await Promise.resolve();
      meanwhile();
      arrive();
      await loading;
    });
    expect(props.addWorkflow).toHaveBeenCalledOnce();
    expect(props.setWorkflow).not.toHaveBeenCalled();
    expect(getDialogSnapshot()).toEqual([]);
    // Nothing on screen is view-only any more.
    expect(titles()).toEqual([]);
  });

  it('an editor who agreed to replace the workflow and is made a viewer while the template loads replaces nothing', async () => {
    const arrive = slowTemplate();
    const replaceWorkflow = room({ viewer: false, writes: true });
    const props = inSession();
    const { result } = renderHook(() => useTemplateActions(props));
    let loading!: Promise<boolean>;
    act(() => { loading = result.current.loadTemplate(template); });
    await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
    await act(async () => { resolveDialog(getDialogSnapshot()[0].id, true); await new Promise(resolve => { setTimeout(resolve, 0); }); });
    room();
    await act(async () => { arrive(); await loading; });
    expect(props.addWorkflow).toHaveBeenCalledOnce();
    expect(props.setWorkflow).not.toHaveBeenCalled();
    expect(replaceWorkflow).not.toHaveBeenCalled();
    await waitFor(() => expect(titles()).toEqual(['Opened in a tab of its own']));
  });

  it.each([
    ['of a known start', { name: 'tab', nodes: [], edges: [] }],
    ['of no known start', undefined],
  ])('the assistant\'s proposal %s opens in a tab of its own, marked as made by somebody else', async (_what, madeFrom) => {
    const mark = vi.spyOn(foreignContent, 'mark');
    const replaceWorkflow = room();
    const props = inSession();
    const { result } = renderHook(() => useTemplateActions(props));
    await act(async () => { expect(await result.current.applyWorkflow(templateWorkflow(), madeFrom)).toBe(true); });
    expect(getDialogSnapshot()).toEqual([]);
    // With the parameters the shared workflow has: the proposal does not repeat them.
    expect(props.addWorkflow).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ name: 'QC', parameters: [{ name: 'p', type: 'string' }] }), { distinctName: true },
    );
    expect(mark).toHaveBeenCalledExactlyOnceWith('new-tab');
    // Its first save says whose work it is.
    expect(saveMarks.of('new-tab').assistant).toBeDefined();
    saveMarks.saved('new-tab', saveMarks.of('new-tab'));
    expect(props.canvasRef.current!.frameWorkflow).toHaveBeenCalledExactlyOnceWith('new-tab');
    expect(props.setWorkflow).not.toHaveBeenCalled();
    expect(replaceWorkflow).not.toHaveBeenCalled();
    await waitFor(() => expect(titles()).toEqual(['Opened in a tab of its own']));
  });

  it('the assistant\'s proposal opens in a tab of its own also when the person is made a viewer while the question is open', async () => {
    getDefaultStore().set(collabRoomIdAtom, 'tab');
    try {
      const replaceWorkflow = room({ viewer: false, writes: true });
      const props = inSession();
      const { result } = renderHook(() => useTemplateActions(props));
      let applying!: Promise<boolean>;
      act(() => { applying = result.current.applyWorkflow(templateWorkflow()); });
      await waitFor(() => expect(getDialogSnapshot()).toHaveLength(1));
      room();
      await act(async () => { resolveDialog(getDialogSnapshot()[0].id, 'replace'); expect(await applying).toBe(true); });
      expect(props.addWorkflow).toHaveBeenCalledOnce();
      expect(props.setWorkflow).not.toHaveBeenCalled();
      expect(replaceWorkflow).not.toHaveBeenCalled();
    } finally {
      getDefaultStore().set(collabRoomIdAtom, null);
    }
  });

  it('an editor\'s import and template go into the shared tab as before', async () => {
    const replaceWorkflow = room({ viewer: false, writes: true });
    const props = inSession(0);
    const { result } = renderHook(() => useTemplateActions(props));
    act(() => { result.current.importWorkflow(templateWorkflow()); });
    await act(async () => { await result.current.loadTemplate(template); });
    expect(replaceWorkflow).toHaveBeenCalledTimes(2);
    expect(props.addWorkflow).not.toHaveBeenCalled();
    expect(titles()).toEqual([]);
  });
});

describe('a file whose nodes have no position', () => {
  const bare = (): Workflow => ({
    ...templateWorkflow(),
    nodes: [
      { id: 'a', type: 'fastqc', params: {} },
      { id: 's', type: 'subgraph', position: [0, 0], params: { workflow: { nodes: [{ id: 'b', type: 'fastqc', params: {} }], edges: [] } } },
    ],
  }) as unknown as Workflow;

  it('goes to the tab with places for them, and a message says how many there were', async () => {
    const props = host();
    const { result } = renderHook(() => useTemplateActions(props));
    act(() => { result.current.importWorkflow(bare()); });
    const [a, s] = vi.mocked(props.addWorkflow).mock.calls[0][0].nodes;
    expect(a.position).toEqual([0, expect.any(Number)]);
    expect((s.params.workflow as Workflow).nodes[0].position).toEqual([0, 0]);
    expect(getRecentWorkflows()[0].thumbnailUrl).toMatch(/^data:image/);
    await waitFor(() => expect(getNotificationsSnapshot()).toEqual([expect.objectContaining({
      tone: 'info', title: '2 nodes had no position in the file',
      message: 'Each was given a place, inside subgraphs too. "Arrange nodes" lays out the level on screen.',
    })]));
  });

  it('goes to the shared tab and to the room with the same places', () => {
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => true, viewerOfSession: () => false } as unknown as CollabRoomSync;
    const props = host({ collabSessionActive: true });
    const { result } = renderHook(() => useTemplateActions(props));
    act(() => { result.current.importWorkflow(bare()); });
    const inTab = vi.mocked(props.setWorkflow).mock.calls[0][1](open('tab', 1));
    expect(inTab.nodes.every(node => Array.isArray(node.position))).toBe(true);
    expect(replaceWorkflow).toHaveBeenCalledExactlyOnceWith(inTab);
  });

  it('is named in Spanish too, one node in the singular', async () => {
    await setLanguage('es');
    try {
      const props = host();
      const { result } = renderHook(() => useTemplateActions(props));
      act(() => { result.current.importWorkflow({ ...bare(), nodes: bare().nodes.slice(0, 1) }); });
      await waitFor(() => expect(getNotificationsSnapshot().map(item => item.title)).toEqual(['1 nodo no tenía posición en el archivo']));
    } finally {
      await setLanguage('en');
    }
  });

  it('is not spoken of when every node has one', async () => {
    const props = host();
    const { result } = renderHook(() => useTemplateActions(props));
    act(() => { result.current.importWorkflow(templateWorkflow()); });
    await act(async () => { await new Promise(resolve => { setTimeout(resolve, 20); }); });
    expect(getNotificationsSnapshot()).toEqual([]);
  });
});

it('an import says that it opened nothing when the page just went to another account', () => {
  const props = host({ storageOwnerRef: { current: {} } });
  const { result } = renderHook(() => useTemplateActions(props));
  act(() => { expect(result.current.importWorkflow(templateWorkflow())).toBe(false); });
  expect(props.addWorkflow).not.toHaveBeenCalled();
});
