import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import * as Y from 'yjs';
import { createWorkflowDoc, workflowToDoc, type WorkflowYjsBridge } from '../collab';
import { useCollabDocSync } from '../hooks/collab/useCollabDocSync';
import type { Workflow, WorkflowNode } from '../types';
import { createRemoteFillFit } from '../utils/cameraPolicy';

const ROOM = 'wf-shared';

function node(id: string, x = 0): WorkflowNode {
  return { id, type: 'string_primitive', position: [x, 0], params: {} };
}

function workflow(nodes: WorkflowNode[] = []): Workflow {
  return {
    id: ROOM, version: '2.0', app: 'BioNodulo', name: 'Shared', description: '',
    nodes, edges: [], groups: [], outputs: {},
  };
}

// What the server sends a joining peer: another peer's whole document.
function remoteUpdate(target: Y.Doc, content: Workflow): void {
  const peer = workflowToDoc(content, createWorkflowDoc(ROOM));
  Y.applyUpdate(target, Y.encodeStateAsUpdate(peer), 'remote');
}

// A peer adds one node to the shared document.
function remoteAdd(target: Y.Doc, added: WorkflowNode): void {
  const peer = new Y.Doc();
  Y.applyUpdate(peer, Y.encodeStateAsUpdate(target));
  const before = Y.encodeStateVector(target);
  peer.getMap('nodes').set(added.id, { ...added });
  Y.applyUpdate(target, Y.encodeStateAsUpdate(peer, before), 'remote');
}

/** Binds a tab to a room the way App does, with the tab held in a ref that follows every update. */
function bindTab(doc: Y.Doc, tab: Workflow) {
  const workflowRef = { current: tab };
  const updateWorkflowRef = {
    current: (_index: number, partial: Partial<Workflow>) => {
      workflowRef.current = { ...workflowRef.current, ...partial };
    },
  };
  const bridgeRef = { current: null as WorkflowYjsBridge | null };
  const onRemoteFill = vi.fn();
  renderHook(() => useCollabDocSync({
    doc,
    connecting: false,
    workflowId: ROOM,
    tabIndex: 0,
    workflowRef,
    updateWorkflowRef,
    suppressLocalSeedForWorkflowRef: { current: null },
    bridgeRef,
    onRemoteFill,
  }));
  return { workflowRef, bridgeRef, onRemoteFill };
}

describe('framing a shared workflow when it arrives', () => {
  it('frames once when the room fills an empty tab after the socket opens', () => {
    const doc = createWorkflowDoc(ROOM);
    const { workflowRef, onRemoteFill } = bindTab(doc, workflow());
    expect(onRemoteFill).not.toHaveBeenCalled();

    act(() => remoteUpdate(doc, workflow([node('a', -900), node('b', 2400)])));
    expect(workflowRef.current.nodes.map(n => n.id).sort()).toEqual(['a', 'b']);
    expect(onRemoteFill).toHaveBeenCalledTimes(1);

    act(() => remoteAdd(doc, node('c')));
    expect(workflowRef.current.nodes).toHaveLength(3);
    expect(onRemoteFill).toHaveBeenCalledTimes(1);
  });

  it('frames once when the room already holds the workflow at bind time', () => {
    const doc = createWorkflowDoc(ROOM);
    remoteUpdate(doc, workflow([node('a')]));
    const { workflowRef, onRemoteFill } = bindTab(doc, workflow());

    expect(workflowRef.current.nodes).toHaveLength(1);
    expect(onRemoteFill).toHaveBeenCalledTimes(1);
  });

  it('leaves the camera alone for an empty room', () => {
    const doc = createWorkflowDoc(ROOM);
    const { onRemoteFill } = bindTab(doc, workflow());

    // The room answers with its document, which holds no nodes.
    act(() => remoteUpdate(doc, workflow()));
    // A room holding only a comment counts as content, but nothing to frame.
    const commented = createWorkflowDoc(ROOM);
    commented.getMap('comments').set('c1', { id: 'c1', content: 'hi', author_id: 'u', created_at: '', updated_at: '' });
    const second = bindTab(commented, workflow());

    expect(onRemoteFill).not.toHaveBeenCalled();
    expect(second.onRemoteFill).not.toHaveBeenCalled();
  });

  it('leaves the camera alone when the user adds the first node, even if peers add more later', () => {
    const doc = createWorkflowDoc(ROOM);
    const { workflowRef, bridgeRef, onRemoteFill } = bindTab(doc, workflow());

    const first = node('mine');
    workflowRef.current = { ...workflowRef.current, nodes: [first] };
    act(() => bridgeRef.current?.onNodesChanged([first]));
    expect(doc.getMap('nodes').has('mine')).toBe(true);
    act(() => remoteAdd(doc, node('theirs')));

    expect(workflowRef.current.nodes).toHaveLength(2);
    expect(onRemoteFill).not.toHaveBeenCalled();
  });

  it('leaves the camera alone for a tab that opened with nodes', () => {
    const doc = createWorkflowDoc(ROOM);
    const { onRemoteFill } = bindTab(doc, workflow([node('local')]));
    act(() => remoteAdd(doc, node('theirs')));

    expect(onRemoteFill).not.toHaveBeenCalled();
  });
});

describe('createRemoteFillFit', () => {
  it('fits on the first remote nodes into an empty tab, then never again', () => {
    const fit = vi.fn();
    const report = createRemoteFillFit(true, fit);
    report(0, 0);
    expect(fit).not.toHaveBeenCalled();
    report(0, 3);
    report(0, 5);
    expect(fit).toHaveBeenCalledTimes(1);
  });

  it('stays still once the tab has nodes of its own, or when it opened with some', () => {
    const fit = vi.fn();
    const filled = createRemoteFillFit(true, fit);
    filled(1, 2);
    filled(0, 2);
    createRemoteFillFit(false, fit)(0, 2);
    expect(fit).not.toHaveBeenCalled();
  });
});
