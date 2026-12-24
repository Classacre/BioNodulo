// An editor whose tab is in a live room of the app's own backend: the real
// tabs, undo history and collaboration unit (helpers/editorWithRoom.tsx), a
// connection the test drives (helpers/roomConnection.ts), and the room's
// server as another participant's document. The test file mocks collab/config
// (the local transport), collab/useCollab, hooks/collab/useAuth and the API.

import { act, render, waitFor } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { expect } from 'vitest';
import { Awareness, applyAwarenessUpdate, encodeAwarenessUpdate } from 'y-protocols/awareness';
import * as Y from 'yjs';
import { attachAwareness } from '../../collab/awarenessStore';
import { roomContentId, workflowToDoc } from '../../collab/yjsDoc';
import { workflowDocuments } from '../../features/workflow/documents';
import { LOCAL_WORKFLOWS_KEY } from '../../features/workflow/localWorkflowStore';
import { authUserAtom, cloudConfigAtom, requestedWorkflowIdAtom, showAuthDialogAtom, type CloudConfig } from '../../state/appAtoms';
import { collabRequestsAtom, collabRoom, collabSessionAtom, dismissCollab, IDLE_COLLAB_SESSION } from '../../state/collabSession';
import { getDialogSnapshot, resolveDialog } from '../../state/dialogs';
import { dismissAllNotifications } from '../../state/notifications';
import type { Workflow, WorkflowNode } from '../../types';
import { EditorWithRoom, type Editor } from './editorWithRoom';
import { reportConnection, resetConnection, sessionDocs } from './roomConnection';
import { roomNodes, syncFrom, syncTo, tabNodes } from './roomHost';

/** A session of the app's backend is under way, with nothing kept from an earlier test. */
export function startSession(): void {
  localStorage.clear();
  workflowDocuments.reset();
  dismissAllNotifications();
  resetConnection();
  const store = getDefaultStore();
  store.set(cloudConfigAtom, { editorMode: false, user: null } as unknown as CloudConfig);
  store.set(collabSessionAtom, { ...IDLE_COLLAB_SESSION, status: 'active' });
  store.set(collabRequestsAtom, []);
  store.set(authUserAtom, { id: 'user-1', name: 'Ada', color: '#123456' });
  store.set(showAuthDialogAtom, false);
  store.set(requestedWorkflowIdAtom, null);
}

export function endSession(): void {
  act(() => dismissCollab());
  getDefaultStore().set(cloudConfigAtom, null);
  for (const dialog of getDialogSnapshot()) resolveDialog(dialog.id, null);
}

/** A node as the room stores it. */
export const stored = (id: string, params: Record<string, unknown> = {}): WorkflowNode => (
  { id, type: 'fastqc', position: [0, 0], params }
);

export interface LiveRoom {
  api: { current: Editor };
  /** This participant's document of the room. */
  doc: Y.Doc;
  /** The room as everyone else has it. */
  server: Y.Doc;
  tab: () => Workflow;
  /** The nodes with their values, in the tab and, once what this editor wrote has reached it, in the room. */
  nodes: () => { tab: Array<[string, unknown]>; room: Array<[string, unknown]> };
  /** An edit on the canvas, as App makes one; `step: false` leaves it waiting for its undo step. */
  edit: (change: (tab: Workflow) => Partial<Workflow>, options?: { step?: boolean }) => void;
  /** An edit that does not go through the undo history, as a node dialog makes one (App's editNodes). */
  dialogEdit: (change: (nodes: WorkflowNode[]) => WorkflowNode[]) => void;
  /** A collaborator's change, made on the server and delivered; `drawn: false` hands it over inside the caller's act(). */
  collaborator: (change: (room: Y.Doc) => void, options?: { drawn?: boolean }) => void;
  undo: () => Promise<void>;
  redo: () => Promise<void>;
  /** Someone else is in the room from here on. */
  someoneElse: () => void;
  unmount: () => void;
}

/**
 * Opens `start` in a tab and brings the tab into its room, which holds nothing
 * yet: the room gets the tab. With `session.holds` the room holds that
 * instead, and the tab is as it was when it last held what the room held: the
 * tab takes the room.
 */
export async function openLiveRoom(start: Workflow, session?: { holds: Workflow }): Promise<LiveRoom> {
  localStorage.setItem(LOCAL_WORKFLOWS_KEY, JSON.stringify({ workflows: [start], activeIndex: 0 }));
  const held: { current: Editor | null } = { current: null };
  const view = render(<EditorWithRoom api={held} />);
  const api = held as { current: Editor };
  const id = start.id!;
  const server = new Y.Doc();
  const { doc } = sessionDocs().entry(id, () => new Y.Doc());
  if (session) {
    workflowToDoc(session.holds, server);
    sessionDocs().noteMatched(id, roomContentId(start));
    syncFrom(server, doc);
  }
  act(() => reportConnection({ room: { doc, workflowId: id }, connected: true }));
  act(() => reportConnection({ synced: true }));
  await waitFor(() => expect(sessionDocs().get(id)?.sync?.bound).toBe(true));
  syncTo(doc, server);

  const tab = () => api.current.workflows.find(open => open.id === id)!;
  const hand = (patch: Partial<Workflow>) => {
    if (patch.nodes) collabRoom.current?.onNodesChanged(patch.nodes);
    if (patch.edges) collabRoom.current?.onEdgesChanged(patch.edges);
    if (patch.parameters) collabRoom.current?.onParametersChanged(patch.parameters);
    api.current.editWorkflow(api.current.activeIndex, patch);
  };
  const leaves: Array<() => void> = [];
  const move = async (step: () => void) => { await act(async () => { step(); }); };
  return {
    api, doc, server, tab,
    nodes: () => {
      syncTo(doc, server);
      return { tab: tabNodes(tab()), room: roomNodes(server) };
    },
    edit: (change, { step = true } = {}) => {
      act(() => {
        const patch = change(tab());
        if (api.current.history.queuePatch(patch)) hand(patch);
      });
      if (step) act(() => api.current.history.pushHistory());
    },
    dialogEdit: change => act(() => hand({ nodes: change(tab().nodes) })),
    collaborator: (change, { drawn = true } = {}) => {
      syncTo(doc, server);
      server.transact(() => change(server), 'collaborator');
      if (drawn) act(() => syncFrom(server, doc));
      else syncFrom(server, doc);
    },
    undo: () => move(() => api.current.history.undo()),
    redo: () => move(() => api.current.history.redo()),
    someoneElse: () => {
      const awareness = new Awareness(doc);
      const detach = attachAwareness(awareness, { id: 'user-1', name: 'Ada', color: '#123456', sessionId: 'session-me' });
      const remote = new Awareness(new Y.Doc());
      remote.setLocalState({
        user: { id: 'guest-1', name: 'Guest', color: '#abcdef', sessionId: 'session-guest' }, cursor: null, selection: { nodeIds: [] },
      });
      act(() => applyAwarenessUpdate(awareness, encodeAwarenessUpdate(remote, [remote.clientID]), 'remote'));
      leaves.push(() => {
        detach();
        awareness.destroy();
        remote.destroy();
      });
    },
    unmount: () => {
      act(() => leaves.forEach(leave => leave()));
      view.unmount();
    },
  };
}
