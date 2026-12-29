// A workflow that comes from outside loses the links the editor cannot use,
// inside its subgraphs too, and the person is told how many those were. What a
// tab of this browser or a live room holds is not touched without a word.

import { act, renderHook, waitFor } from '@testing-library/react';
import type { TFunction } from 'i18next';
import { createStore, Provider } from 'jotai';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ObjectInfo, Workflow } from '../types';

const website = vi.hoisted(() => ({
  listCloudWorkflows: vi.fn(), getCloudWorkflow: vi.fn(), createCloudWorkflow: vi.fn(), saveCloudWorkflow: vi.fn(),
}));
const loaded = vi.hoisted(() => ({ times: 0, fails: false }));
const logging = vi.hoisted(() => ({ logError: vi.fn() }));
vi.mock('../api/website', async importOriginal => ({ ...(await importOriginal<typeof import('../api/website')>()), ...website }));
vi.mock('../state/logging', () => logging);
vi.mock('../features/workflow/droppedLinks', async importOriginal => {
  const unit = await importOriginal<typeof import('../features/workflow/droppedLinks')>();
  return {
    get tellOfDroppedLinks() {
      loaded.times += 1;
      if (loaded.fails) throw new Error('not fetched');
      return unit.tellOfDroppedLinks;
    },
  };
});

import { checkGraph } from '../features/issues/graphChecks';
import { useTemplateActions } from '../features/templates/useTemplateActions';
import { LOCAL_WORKFLOWS_KEY } from '../features/workflow/localWorkflowStore';
import { useWorkflow } from '../hooks/workflow/useWorkflow';
import { setLanguage } from '../i18n';
import { cloudConfigAtom } from '../state/appAtoms';
import { collabRoom, type CollabRoomSync } from '../state/collabSession';
import { dismissAllNotifications, getNotificationsSnapshot } from '../state/notifications';
import { LOCAL_BROWSER_STORAGE_SCOPE } from '../utils/browserStorageScope';
import { withReadableLinks } from '../utils/workflowEdges';

const node = (id: unknown, params: Record<string, unknown> = {}, type = 'debug') => ({ id, type, position: [0, 0], params });
const link = (from: unknown, to: unknown) => ({ id: `${from}-${to}`, from: { node: from, output: 'value' }, to: { node: to, input: 'value' } });
const make = (nodes: unknown[], edges: unknown[], name = 'Mapping'): Workflow => (
  { id: 'wf', version: '2.0', app: 'bionodulo', name, description: '', outputs: {}, parameters: [], nodes, edges } as unknown as Workflow
);
const subgraph = (id: string, nodes: unknown[], edges: unknown[]) => node(id, { workflow: { nodes, edges }, input_ports: [], output_ports: [] }, 'subgraph');
const ONE_ENDED = { id: 'one', from: { node: 'a', output: 'value' } };
const BROKEN = ['junk', ONE_ENDED, link('a', 'gone')];
const damaged = () => make([node('a'), node('b')], [link('a', 'b'), ...BROKEN]);
const whole = () => make([node('a'), node('b'), subgraph('s', [node('x'), node('y')], [link('x', 'y')])], [link('a', 'b')]);
/** A broken link in a subgraph and three in the one inside it. */
const nested = () => make([subgraph('s', [
  node('x'), node('y'), subgraph('t', [node('a'), node('b')], [link('a', 'b'), ...BROKEN]),
], [link('x', 'y'), { source: 'x', target: 'y' }])], []);

const flat = (from: string, to: string) => ({ id: `${from}-${to}`, source: from, source_output: 'value', target: to, target_input: 'value' });
/** Two flat links at the top, one in a subgraph and one in the subgraph inside that. */
const flatAtEveryLevel = () => make([node('a'), node('b'), subgraph('s', [
  node('x'), node('y'), subgraph('t', [node('p'), node('q')], [flat('p', 'q')]),
], [flat('x', 'y')])], [flat('a', 'b'), flat('b', 's')]);

const told = () => getNotificationsSnapshot().map(({ id, tone, title, message, expiresAt }) => ({ id, tone, title, message, expiresAt }));
const nothingTold = async () => {
  await act(async () => { await new Promise(resolve => { setTimeout(resolve, 20); }); });
  expect(getNotificationsSnapshot()).toEqual([]);
  expect(loaded.times).toBe(0);
};
const ids = (workflow: Pick<Workflow, 'edges'>) => workflow.edges.map(edge => edge.id);

/** The tabs with App's actions for templates and files. */
function editor(collabSessionActive = false) {
  const owner = {};
  const t = ((key: string) => key) as unknown as TFunction;
  return renderHook(() => {
    const tabs = useWorkflow();
    const actions = useTemplateActions({
      editorMode: false, linkReady: false, objectInfo: {},
      workflowsRef: { current: tabs.workflows }, activeWorkflowRef: { current: tabs.activeWorkflow },
      dirtyIdsRef: { current: tabs.dirtyIds }, activeIndex: tabs.activeIndex, activeWorkflowId: tabs.activeWorkflow.id!,
      collabSessionActive, storageScope: LOCAL_BROWSER_STORAGE_SCOPE, storageOwner: owner, storageOwnerRef: { current: owner },
      setWorkflow: tabs.setWorkflow, addWorkflow: tabs.addWorkflow, setActiveIndex: tabs.setActiveIndex, canvasRef: { current: null }, t,
    });
    return { tabs, actions };
  });
}

beforeEach(() => {
  localStorage.clear();
  vi.clearAllMocks();
  loaded.times = 0;
  loaded.fails = false;
  dismissAllNotifications();
});
afterEach(async () => {
  collabRoom.current = null;
  await setLanguage('en');
});

describe('withReadableLinks', () => {
  it('hands back the same workflow when every link can be used', () => {
    const workflow = whole();
    expect(withReadableLinks(workflow)).toEqual({ workflow, dropped: 0 });
    expect(withReadableLinks(workflow).workflow).toBe(workflow);
  });

  it('counts the links of every level and leaves the good ones', () => {
    const { workflow, dropped } = withReadableLinks(nested());
    const outer = workflow.nodes[0].params.workflow as Workflow;
    expect(dropped).toBe(4);
    expect(ids(outer)).toEqual(['x-y']);
    expect(ids(outer.nodes[2].params.workflow as Workflow)).toEqual(['a-b']);
  });

  it('keeps the links of a subgraph whose nodes have numbers for ids', () => {
    const workflow = make([subgraph('s', [node(1), node(2)], [link(1, 2), link('1', '2')])], []);
    expect(withReadableLinks(workflow).workflow).toBe(workflow);
  });

  it('leaves alone what holds no list of nodes or links', () => {
    const workflow = { ...make([node('s', { workflow: { nodes: { x: {} }, edges: ['junk'] } }, 'subgraph'), node('e', {}, 'subgraph'), null], []), edges: undefined };
    expect(withReadableLinks(workflow as unknown as Workflow).workflow).toBe(workflow);
  });
});

describe('opening a file', () => {
  it('with links the editor cannot use tells how many were left out, until the person closes it', async () => {
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(damaged()); });

    const { activeWorkflow } = result.current.tabs;
    expect(ids(activeWorkflow)).toEqual(['a-b']);
    await waitFor(() => expect(told()).toEqual([{
      id: `dropped-links:${activeWorkflow.id}`, tone: 'warning', expiresAt: null, title: '3 links of "Mapping" were left out',
      message: 'They could not be read, or they lead to nodes that are not there. Check the inputs of the nodes before you run.',
    }]));
  });

  it('with such a link inside a subgraph opens one the graph check can read', async () => {
    expect(() => checkGraph(nested(), {} as ObjectInfo)).toThrow();
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(nested()); });
    expect(() => checkGraph(result.current.tabs.activeWorkflow, {} as ObjectInfo)).not.toThrow();
    await waitFor(() => expect(told()).toEqual([expect.objectContaining({ title: '4 links of "Mapping" were left out' })]));
  });

  it('whose links are written flat has them at every level, without a message', async () => {
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(flatAtEveryLevel()); });

    const { nodes, edges } = result.current.tabs.activeWorkflow;
    const outer = nodes[2].params.workflow as Workflow;
    expect(edges).toEqual([link('a', 'b'), link('b', 's')]);
    expect(outer.edges).toEqual([link('x', 'y')]);
    expect((outer.nodes[2].params.workflow as Workflow).edges).toEqual([link('p', 'q')]);
    await nothingTold();
  });

  it('with flat links and broken ones keeps the first and counts the second', async () => {
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(make([node('a'), node('b')], [flat('a', 'b'), ...BROKEN])); });
    expect(result.current.tabs.activeWorkflow.edges).toEqual([link('a', 'b')]);
    await waitFor(() => expect(told()).toEqual([expect.objectContaining({ title: '3 links of "Mapping" were left out' })]));
  });

  it('whose links are whole says nothing and does not load the message', async () => {
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(whole()); });
    expect(result.current.tabs.activeWorkflow.nodes).toHaveLength(3);
    await nothingTold();
  });

  it('works also when the message cannot be loaded', async () => {
    loaded.fails = true;
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(damaged()); });
    await waitFor(() => expect(logging.logError).toHaveBeenCalledWith('workflow.droppedLinks', expect.any(Error)));
    expect(ids(result.current.tabs.activeWorkflow)).toEqual(['a-b']);
  });

  it('is told in Spanish too, one link in the singular', async () => {
    await setLanguage('es');
    const { result } = editor();
    act(() => { result.current.actions.importWorkflow(make([node('a'), node('b')], [ONE_ENDED])); });
    await waitFor(() => expect(told()).toEqual([expect.objectContaining({
      title: 'Se omitió 1 enlace de "Mapping"',
      message: 'No se pudo leer o lleva a un nodo que no existe. Revisa las entradas de los nodos antes de ejecutar.',
    })]));
  });

  it('in a session gives the tab and the room the same links, with one message', async () => {
    const replaceWorkflow = vi.fn();
    collabRoom.current = { replaceWorkflow, canWrite: () => true, viewerOfSession: () => false } as unknown as CollabRoomSync;
    const { result } = editor(true);
    act(() => { result.current.actions.importWorkflow(nested()); });
    const room = replaceWorkflow.mock.calls[0][0] as Workflow;
    expect(withReadableLinks(room).dropped).toBe(0);
    expect(room.nodes).toEqual(result.current.tabs.activeWorkflow.nodes);
    await waitFor(() => expect(told()).toEqual([expect.objectContaining({ title: '4 links of "Mapping" were left out' })]));
  });
});

it('a proposal of the assistant is told of once', async () => {
  const { result } = editor();
  await act(async () => { expect(await result.current.actions.applyWorkflow(damaged())).toBe(true); });
  expect(ids(result.current.tabs.activeWorkflow)).toEqual(['a-b']);
  await waitFor(() => expect(told()).toEqual([expect.objectContaining({ title: '3 links of "Mapping" were left out' })]));
  expect(loaded.times).toBe(1);
});

describe('what is not opened from outside', () => {
  it('a tab this browser stored keeps what its subgraphs hold', async () => {
    localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [nested()], activeIndex: 0 }));
    const { result } = renderHook(() => useWorkflow());
    expect(result.current.activeWorkflow.nodes[0].params).toEqual(nested().nodes[0].params);
    await nothingTold();
  });

  it('content from a room is taken as the room holds it', async () => {
    const { result } = renderHook(() => useWorkflow());
    const { nodes } = make([subgraph('s', [node('x')], [link('x', 'gone')])], []);
    act(() => { result.current.updateWorkflowFromRoom(result.current.activeWorkflow.id!, () => ({ nodes })); });
    expect(result.current.activeWorkflow.nodes[0].params).toEqual(nodes[0].params);
    await nothingTold();
  });
});

describe('a cloud workflow whose row holds such links', () => {
  function cloudEditor() {
    const store = createStore();
    store.set(cloudConfigAtom, {
      editorMode: true, user: { id: 'u', name: 'u', email: 'u@example.test' }, team: { id: 't', name: 't' },
      accountUrl: null, clerkPublishableKey: null, oauth: null,
    });
    return renderHook(() => useWorkflow(), { wrapper: ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider> });
  }
  beforeEach(() => {
    website.listCloudWorkflows.mockResolvedValue([{ id: 'wf' }]);
    website.getCloudWorkflow.mockImplementation(async (id: string) => ({ ...damaged(), id }));
    website.saveCloudWorkflow.mockResolvedValue({});
  });

  it('is told of when its tab is restored, is not written by opening alone, and is written by the first run', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    await waitFor(() => expect(told()).toEqual([expect.objectContaining({ id: 'dropped-links:wf', title: '3 links of "Mapping" were left out' })]));
    expect(ids(result.current.activeWorkflow)).toEqual(['a-b']);
    vi.useFakeTimers();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    } finally {
      vi.useRealTimers();
    }
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();

    await act(async () => { await result.current.saveCloudWorkflowNow(result.current.activeWorkflow as never); });
    expect(website.saveCloudWorkflow).toHaveBeenCalledOnce();
    expect(ids(website.saveCloudWorkflow.mock.calls[0][0] as Workflow)).toEqual(['a-b']);
  });

  it('with flat links opens with them, says nothing, and is no unsaved change', async () => {
    website.getCloudWorkflow.mockImplementation(async (id: string) => ({ ...flatAtEveryLevel(), id }));
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    expect(result.current.activeWorkflow.edges).toEqual([link('a', 'b'), link('b', 's')]);

    await act(async () => { await result.current.openCloudWorkflow('second'); });
    expect(result.current.activeWorkflow).toMatchObject({ id: 'second', edges: [link('a', 'b'), link('b', 's')] });
    await act(async () => { expect(await result.current.loadLatest('second')).toBe(true); });
    expect(result.current.activeWorkflow.edges).toEqual([link('a', 'b'), link('b', 's')]);

    // The engine reads the stored row the same way: a run has nothing to write first.
    await act(async () => { await result.current.saveCloudWorkflowNow(result.current.activeWorkflow as never); });
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
    await nothingTold();
  });

  it('is told of when it is opened, handed over or loaded again', async () => {
    const { result } = cloudEditor();
    await waitFor(() => expect(result.current.cloudRestored).toBe(true));
    await waitFor(() => expect(told()).toHaveLength(1));

    await act(async () => { await result.current.openCloudWorkflow('second'); });
    await waitFor(() => expect(told().map(item => item.id)).toContain('dropped-links:second'));
    act(() => { result.current.addCloudWorkflow({ ...damaged(), id: 'third' }); });
    await waitFor(() => expect(told().map(item => item.id)).toContain('dropped-links:third'));

    act(() => dismissAllNotifications());
    await act(async () => { expect(await result.current.loadLatest('second')).toBe(true); });
    await waitFor(() => expect(told().map(item => item.id)).toEqual(['dropped-links:second']));
    expect(website.saveCloudWorkflow).not.toHaveBeenCalled();
  });
});
