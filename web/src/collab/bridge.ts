import * as Y from 'yjs';
import type { WorkflowNode, WorkflowEdge, WorkflowGroup } from '../types';
import type { Comment } from './types';
import { serializeNode, deserializeNode, serializeEdge, deserializeEdge, serializeGroup, deserializeGroup, serializeComment, deserializeComment } from './yjsDoc';

function serializedValuesEqual(a: unknown, b: unknown): boolean {
  try {
    return JSON.stringify(a) === JSON.stringify(b);
  } catch {
    return false;
  }
}

interface BridgeCallbacks {
  onNodesChange: (nodes: WorkflowNode[]) => void;
  onEdgesChange: (edges: WorkflowEdge[]) => void;
  onGroupsChange: (groups: WorkflowGroup[]) => void;
  onCommentsChange: (comments: Comment[]) => void;
  getNodes: () => WorkflowNode[];
  getEdges: () => WorkflowEdge[];
  getGroups: () => WorkflowGroup[];
  getComments: () => Comment[];
}

export class WorkflowYjsBridge {
  private _isApplyingRemote = false;
  private _unsubscribers: (() => void)[] = [];

  constructor(
    private ydoc: Y.Doc,
    private callbacks: BridgeCallbacks,
  ) {}

  bind() {
    const yNodes = this.ydoc.getMap('nodes');
    const yEdges = this.ydoc.getMap('edges');
    const yGroups = this.ydoc.getMap('groups');

    const yComments = this.ydoc.getMap('comments');

    const nodesHandler = (event: Y.YMapEvent<unknown>) => this._onYjsNodesChange(event, yNodes);
    const edgesHandler = (event: Y.YMapEvent<unknown>) => this._onYjsEdgesChange(event, yEdges);
    const groupsHandler = (event: Y.YMapEvent<unknown>) => this._onYjsGroupsChange(event, yGroups);
    const commentsHandler = (event: Y.YMapEvent<unknown>) => this._onYjsCommentsChange(event, yComments);

    yNodes.observe(nodesHandler);
    yEdges.observe(edgesHandler);
    yGroups.observe(groupsHandler);
    yComments.observe(commentsHandler);

    this._unsubscribers.push(
      () => yNodes.unobserve(nodesHandler),
      () => yEdges.unobserve(edgesHandler),
      () => yGroups.unobserve(groupsHandler),
      () => yComments.unobserve(commentsHandler),
    );

  }

  unbind() {
    this._unsubscribers.forEach(fn => fn());
    this._unsubscribers = [];
  }

  // Local changes from canvas → Yjs
  onNodesChanged(nodes: WorkflowNode[]) {
    if (this._isApplyingRemote) return;
    const yNodes = this.ydoc.getMap('nodes');
    const currentIds = new Set(nodes.map(n => n.id));
    this.ydoc.transact(() => {
      nodes.forEach(node => {
        const serialized = serializeNode(node);
        if (!serializedValuesEqual(yNodes.get(node.id), serialized)) {
          yNodes.set(node.id, serialized);
        }
      });
      yNodes.forEach((_, key) => {
        if (!currentIds.has(key)) yNodes.delete(key);
      });
    }, 'local');
  }

  onEdgesChanged(edges: WorkflowEdge[]) {
    if (this._isApplyingRemote) return;
    const yEdges = this.ydoc.getMap('edges');
    const currentIds = new Set(edges.map(e => e.id));
    this.ydoc.transact(() => {
      edges.forEach(edge => {
        const serialized = serializeEdge(edge);
        if (!serializedValuesEqual(yEdges.get(edge.id), serialized)) {
          yEdges.set(edge.id, serialized);
        }
      });
      yEdges.forEach((_, key) => {
        if (!currentIds.has(key)) yEdges.delete(key);
      });
    }, 'local');
  }

  onGroupsChanged(groups: WorkflowGroup[]) {
    if (this._isApplyingRemote) return;
    const yGroups = this.ydoc.getMap('groups');
    const currentIds = new Set(groups.map(g => g.id));
    this.ydoc.transact(() => {
      groups.forEach(group => {
        const serialized = serializeGroup(group);
        if (!serializedValuesEqual(yGroups.get(group.id), serialized)) {
          yGroups.set(group.id, serialized);
        }
      });
      yGroups.forEach((_, key) => {
        if (!currentIds.has(key)) yGroups.delete(key);
      });
    }, 'local');
  }

  onCommentsChanged(comments: Comment[]) {
    if (this._isApplyingRemote) return;
    const yComments = this.ydoc.getMap('comments');
    const currentIds = new Set(comments.map(c => c.id));
    this.ydoc.transact(() => {
      comments.forEach(comment => {
        if (!comment.id) return;
        const serialized = serializeComment(comment);
        if (!serializedValuesEqual(yComments.get(comment.id), serialized)) {
          yComments.set(comment.id, serialized);
        }
      });
      yComments.forEach((_, key) => {
        if (!currentIds.has(key)) yComments.delete(key);
      });
    }, 'local');
  }

  // Yjs → React state (remote changes)
  private _onYjsNodesChange(event: Y.YMapEvent<unknown>, yNodes: Y.Map<unknown>) {
    // Canvas handlers already applied our own Yjs writes to React state.
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    this._isApplyingRemote = true;
    try {
      const currentNodes = this.callbacks.getNodes();
      const nodeMap = new Map(currentNodes.map(n => [n.id, n]));

      event.changes.keys.forEach((change, key) => {
        if (change.action === 'add' || change.action === 'update') {
          const raw = yNodes.get(key);
          if (raw === undefined) return;
          try {
            const nodeData = deserializeNode(raw);
            const existing = nodeMap.get(key);
            if (existing) {
              nodeMap.set(key, { ...existing, ...nodeData, id: key });
            } else {
              nodeMap.set(key, nodeData);
            }
          } catch { /* skip invalid */ }
        } else if (change.action === 'delete') {
          nodeMap.delete(key);
        }
      });

      this.callbacks.onNodesChange(Array.from(nodeMap.values()));
    } finally {
      this._isApplyingRemote = false;
    }
  }

  private _onYjsEdgesChange(event: Y.YMapEvent<unknown>, yEdges: Y.Map<unknown>) {
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    this._isApplyingRemote = true;
    try {
      const currentEdges = this.callbacks.getEdges();
      const edgeMap = new Map(currentEdges.map(e => [e.id, e]));

      event.changes.keys.forEach((change, key) => {
        if (change.action === 'add' || change.action === 'update') {
          const raw = yEdges.get(key);
          if (raw === undefined) return;
          try {
            edgeMap.set(key, deserializeEdge(raw));
          } catch { /* skip invalid */ }
        } else if (change.action === 'delete') {
          edgeMap.delete(key);
        }
      });

      this.callbacks.onEdgesChange(Array.from(edgeMap.values()));
    } finally {
      this._isApplyingRemote = false;
    }
  }

  private _onYjsGroupsChange(event: Y.YMapEvent<unknown>, yGroups: Y.Map<unknown>) {
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    this._isApplyingRemote = true;
    try {
      const currentGroups = this.callbacks.getGroups();
      const groupMap = new Map(currentGroups.map(g => [g.id, g]));

      event.changes.keys.forEach((change, key) => {
        if (change.action === 'add' || change.action === 'update') {
          const raw = yGroups.get(key);
          if (raw === undefined) return;
          try {
            groupMap.set(key, deserializeGroup(raw));
          } catch { /* skip invalid */ }
        } else if (change.action === 'delete') {
          groupMap.delete(key);
        }
      });

      this.callbacks.onGroupsChange(Array.from(groupMap.values()));
    } finally {
      this._isApplyingRemote = false;
    }
  }

  private _onYjsCommentsChange(event: Y.YMapEvent<unknown>, yComments: Y.Map<unknown>) {
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    this._isApplyingRemote = true;
    try {
      const commentMap = new Map(this.callbacks.getComments().map(c => [c.id, c]));

      event.changes.keys.forEach((change, key) => {
        if (change.action === 'add' || change.action === 'update') {
          const raw = yComments.get(key);
          if (raw === undefined) return;
          try {
            commentMap.set(key, deserializeComment(raw));
          } catch { /* skip invalid */ }
        } else if (change.action === 'delete') {
          commentMap.delete(key);
        }
      });

      this.callbacks.onCommentsChange(Array.from(commentMap.values()));
    } finally {
      this._isApplyingRemote = false;
    }
  }
}
