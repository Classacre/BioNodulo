import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { useSyncExternalStore } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate, removeAwarenessStates } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { attachAwareness } from '../collab/awarenessStore';
import CollabLayer, { type CollabLayerProps } from '../collab/CollabLayer';
import type { CollabRoomState } from '../collab/useCollab';
import { LazySurface } from '../components/layout/ErrorBoundary';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../state/appAtoms';
import {
  collabConnectionAtom, collabRequestsAtom, collabRoom, collabRoomIdAtom, collabSessionAtom, dismissCollab,
  IDLE_COLLAB_SESSION, requestCollab, useCollabWanted,
} from '../state/collabSession';
import type { Workflow, WorkflowNode } from '../types';
import '../i18n';

// The room's connection, driven by the test: what useCollab reports.
const connection = vi.hoisted(() => {
  const closed = {
    room: null, localSessionId: 'session-me', connected: false, connecting: false, synced: false,
    offline: false, error: null, reconnectAttempt: 0,
  };
  const listeners = new Set<() => void>();
  return {
    closed,
    state: closed as unknown,
    listeners,
    asked: [] as Array<string | null>,
  };
});
function report(next: Partial<CollabRoomState>) {
  connection.state = { ...(connection.state as CollabRoomState), ...next };
  connection.listeners.forEach(listener => listener());
}

vi.mock('../collab/useCollab', () => ({
  useCollab: (workflowId: string | null) => {
    connection.asked.push(workflowId);
    return useSyncExternalStore(
      listener => { connection.listeners.add(listener); return () => { connection.listeners.delete(listener); }; },
      () => connection.state,
    );
  },
}));
vi.mock('../hooks/collab/useCollabPolling', () => ({ useCollabPolling: () => undefined }));
// The hosted editor's rooms: who is in one is known from the room itself.
vi.mock('../collab/config', () => ({ COLLAB_TRANSPORT: 'cloud', CLOUD_COLLAB_HOST: 'rooms.example' }));
vi.mock('../api/client', () => ({
  ApiError: class extends Error {},
  apiPost: vi.fn(async () => ({})), apiGet: vi.fn(async () => ({})), apiDelete: vi.fn(async () => ({})),
}));
vi.mock('../state/logging', () => ({ logError: vi.fn() }));
vi.mock('../settings/store', () => ({
  useSettingsReady: () => true,
  getSetting: () => false,
  setSetting: () => undefined,
}));

const store = getDefaultStore();
const signedIn = { id: 'user-1', name: 'Ada', color: '#123456' };
const cloudEditor = { editorMode: true, cloudMode: false, user: { id: 'user-1' } } as unknown as CloudConfig;

function node(id: string): WorkflowNode {
  return { id, type: 'fastqc', position: [0, 0], params: {} };
}

/** The shell around the unit: one open tab, the save queue's switch, the canvas. */
function shell(nodes: WorkflowNode[] = [node('a')]) {
  const tab: { current: Workflow } = {
    current: { id: 'wf', version: '2.0', app: 'bionodulo', name: 'Shared', description: '', nodes, edges: [], groups: [], outputs: {} },
  };
  const props: CollabLayerProps = {
    workflowId: 'wf',
    workflowName: 'Shared',
    openWorkflowIds: 'wf',
    getTabs: () => ({ workflows: [tab.current], activeIndex: 0, unsaved: new Set<string>() }),
    updateTab: vi.fn(),
    applyRemoteTab: vi.fn((_id: string, change: (tab: Workflow) => Partial<Workflow>) => { tab.current = { ...tab.current, ...change(tab.current) }; }),
    addTab: vi.fn(),
    showTab: vi.fn(),
    openCloudWorkflow: vi.fn(async () => true),
    setSharedWorkflow: vi.fn(),
    frameWorkflow: vi.fn(),
  };
  return { tab, props };
}

/** Another participant's presence, delivered as the server relays it. */
function peer(local: Awareness) {
  const remote = new Awareness(new Y.Doc());
  remote.setLocalState({ user: { id: 'user-2', name: 'Grace', color: '#abcdef', sessionId: 'session-2' }, cursor: null, selection: { nodeIds: [] } });
  applyAwarenessUpdate(local, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote');
  return { leave: () => removeAwarenessStates(local, [remote.clientID], 'remote') };
}

let detachAwareness: (() => void) | null = null;

beforeEach(() => {
  connection.state = connection.closed;
  connection.asked = [];
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, signedIn);
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
  store.set(cloudConfigAtom, cloudEditor);
});

afterEach(() => {
  detachAwareness?.();
  detachAwareness = null;
  act(() => dismissCollab());
});

describe('the room of the open tab', () => {
  it('stays bound through a reconnect: an edit made meanwhile is in the room when the connection is back', () => {
    const { tab, props } = shell();
    const doc = new Y.Doc();
    render(<CollabLayer {...props} />);
    expect(connection.asked.at(-1)).toBe('wf');
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    // The empty room took the tab's workflow.
    expect([...doc.getMap('nodes').keys()]).toEqual(['a']);
    expect(store.get(collabRoomIdAtom)).toBe('wf');
    expect(store.get(collabConnectionAtom)).toMatchObject({ connected: true, synced: true, sessionId: 'session-me' });

    // The connection drops and the provider retries.
    act(() => report({ connected: false, connecting: true, reconnectAttempt: 1 }));
    expect(store.get(collabConnectionAtom)).toMatchObject({ connected: false, connecting: true, reconnectAttempt: 1 });
    // The edit is handed over as the shell hands it: made from the tab as drawn, which shows it afterwards.
    const edited = [node('a'), node('b')];
    act(() => collabRoom.current?.onNodesChanged(edited));
    tab.current = { ...tab.current, nodes: edited };
    expect([...doc.getMap('nodes').keys()].sort()).toEqual(['a', 'b']);

    act(() => report({ connected: true, connecting: false, reconnectAttempt: 0 }));
    // Nothing put the room's older content back into the tab.
    expect(props.applyRemoteTab).not.toHaveBeenCalled();
    expect(tab.current.nodes.map(item => item.id)).toEqual(['a', 'b']);
    expect([...doc.getMap('nodes').keys()].sort()).toEqual(['a', 'b']);
  });

  it('takes edits only while a room is open, and none after the session is left', () => {
    const { props } = shell();
    const doc = new Y.Doc();
    render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    expect(collabRoom.current).not.toBeNull();

    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(connection.asked.at(-1)).toBeNull();
    expect(collabRoom.current).toBeNull();
    expect(store.get(collabRoomIdAtom)).toBeNull();
  });

  it('waits for a join that is still bringing its workflow on screen', () => {
    const { props } = shell();
    store.set(requestedWorkflowIdAtom, 'wf-other');
    render(<CollabLayer {...props} />);
    expect(connection.asked.at(-1)).toBeNull();
    act(() => store.set(requestedWorkflowIdAtom, 'wf'));
    expect(connection.asked.at(-1)).toBe('wf');
  });
});

describe('what the save queue is told about a live cloud room', () => {
  function liveRoom() {
    const { props } = shell();
    const doc = new Y.Doc();
    const awareness = new Awareness(doc);
    detachAwareness = attachAwareness(awareness, { ...signedIn, sessionId: 'session-me' });
    const view = render(<CollabLayer {...props} />);
    act(() => report({ room: { doc, workflowId: 'wf' }, connected: true, synced: true }));
    return { props, awareness, view };
  }
  const told = (props: CollabLayerProps) => vi.mocked(props.setSharedWorkflow).mock.calls.at(-1)?.[0];

  it('names the workflow while someone else is in the connected room, and nothing while alone', () => {
    const { props, awareness } = liveRoom();
    expect(told(props)).toBeNull();
    expect(collabRoom.current?.othersPresent()).toBe(false);
    let other!: ReturnType<typeof peer>;
    act(() => { other = peer(awareness); });
    expect(told(props)).toBe('wf');
    expect(collabRoom.current?.othersPresent()).toBe(true);
    act(() => other.leave());
    expect(told(props)).toBeNull();
    expect(collabRoom.current?.othersPresent()).toBe(false);
  });

  it('names nothing while the room is disconnected, and again the workflow when it is back', () => {
    const { props, awareness } = liveRoom();
    act(() => { peer(awareness); });
    expect(told(props)).toBe('wf');
    act(() => report({ connected: false, connecting: true }));
    expect(told(props)).toBeNull();
    act(() => report({ connected: true, connecting: false }));
    expect(told(props)).toBe('wf');
  });

  it('names nothing once the session ends or the unit goes away', () => {
    const { props, awareness, view } = liveRoom();
    act(() => { peer(awareness); });
    expect(told(props)).toBe('wf');
    act(() => store.set(collabSessionAtom, IDLE_COLLAB_SESSION));
    expect(told(props)).toBeNull();

    act(() => store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' }));
    expect(told(props)).toBe('wf');
    view.unmount();
    expect(told(props)).toBeNull();
  });

  it('never names a room of the app\'s own backend, whose tabs are not cloud rows', () => {
    store.set(cloudConfigAtom, { editorMode: false, cloudMode: false, user: null } as unknown as CloudConfig);
    const { props, awareness } = liveRoom();
    act(() => { peer(awareness); });
    expect(vi.mocked(props.setSharedWorkflow).mock.calls.every(([id]) => id === null)).toBe(true);
  });
});

describe('a collaboration unit that fails', () => {
  function Broken(): never {
    throw new Error('the collaboration code could not start');
  }
  /** The unit as the shell mounts it: only while it is wanted, behind a closable error. */
  function Host() {
    return useCollabWanted()
      ? <LazySurface name="Collaboration" onClose={dismissCollab}><Broken /></LazySurface>
      : <span>no collaboration</span>;
  }

  it('shows an error that can be closed, after which nothing is pending and the next request loads it again', async () => {
    store.set(collabSessionAtom, IDLE_COLLAB_SESSION);
    const errors = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    render(<Host />);
    expect(screen.getByText('no collaboration')).toBeInTheDocument();

    act(() => requestCollab({ type: 'create' }));
    const dialog = await screen.findByRole('dialog');
    expect(dialog).toHaveTextContent('Collaboration');
    fireEvent.click(screen.getByText('Close'));

    await waitFor(() => expect(screen.getByText('no collaboration')).toBeInTheDocument());
    expect(store.get(collabRequestsAtom)).toEqual([]);
    expect(store.get(collabSessionAtom)).toEqual(IDLE_COLLAB_SESSION);
    expect(store.get(showAuthDialogAtom)).toBe(false);

    act(() => requestCollab({ type: 'join' }));
    expect(await screen.findByRole('dialog')).toBeInTheDocument();
    errors.mockRestore();
  });
});
