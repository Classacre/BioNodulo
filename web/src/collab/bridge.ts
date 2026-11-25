import type * as Y from 'yjs';
import type { WorkflowNode, WorkflowEdge, WorkflowGroup, WorkflowParameter } from '../types';
import type { Comment } from './types';
import {
  serializeNode, deserializeNode, serializeEdge, deserializeEdge, serializeGroup, deserializeGroup,
  serializeComment, deserializeComment, serializeParameters, deserializeParameters, edgeKey, validId,
} from './yjsDoc';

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
  /** Another participant renamed the workflow. */
  onNameChange?: (name: string) => void;
  /** Another participant changed the workflow's parameters. */
  onParametersChange?: (parameters: WorkflowParameter[]) => void;
  getNodes: () => WorkflowNode[];
  getEdges: () => WorkflowEdge[];
  getGroups: () => WorkflowGroup[];
  getComments: () => Comment[];
}

type Kind = 'nodes' | 'edges' | 'groups' | 'comments';

export class WorkflowYjsBridge {
  private _isApplyingRemote = false;
  private _unsubscribers: (() => void)[] = [];
  // The keys of the list this participant last handed over, per map.
  private _lastLocalKeys: Record<Kind, Set<string>> = {
    nodes: new Set(), edges: new Set(), groups: new Set(), comments: new Set(),
  };

  constructor(
    private ydoc: Y.Doc,
    private callbacks: BridgeCallbacks,
  ) {}

  bind() {
    const yNodes = this.ydoc.getMap('nodes');
    const yEdges = this.ydoc.getMap('edges');
    const yGroups = this.ydoc.getMap('groups');
    const yComments = this.ydoc.getMap('comments');
    const yMeta = this.ydoc.getMap('meta');

    const nodesHandler = (event: Y.YMapEvent<unknown>) => this._onYjsNodesChange(event, yNodes);
    const edgesHandler = (event: Y.YMapEvent<unknown>) => this._onYjsEdgesChange(event, yEdges);
    const groupsHandler = (event: Y.YMapEvent<unknown>) => this._onYjsGroupsChange(event, yGroups);
    const commentsHandler = (event: Y.YMapEvent<unknown>) => this._onYjsCommentsChange(event, yComments);
    const metaHandler = (event: Y.YMapEvent<unknown>) => this._onYjsMetaChange(event, yMeta);

    yNodes.observe(nodesHandler);
    yEdges.observe(edgesHandler);
    yGroups.observe(groupsHandler);
    yComments.observe(commentsHandler);
    yMeta.observe(metaHandler);

    this._unsubscribers.push(
      () => yNodes.unobserve(nodesHandler),
      () => yEdges.unobserve(edgesHandler),
      () => yGroups.unobserve(groupsHandler),
      () => yComments.unobserve(commentsHandler),
      () => yMeta.unobserve(metaHandler),
    );
  }

  unbind() {
    this._unsubscribers.forEach(fn => fn());
    this._unsubscribers = [];
  }

  /**
   * Writes a whole local list into its map: changed entries are set, and an
   * entry the list no longer has is deleted only when this participant held
   * it (on screen, or in the list handed over before). An entry another
   * participant added that has not been drawn here yet is therefore never
   * deleted by a list that was built without it.
   */
  private _writeList<T>(kind: Kind, items: T[], held: T[], keyOf: (item: T) => string, serialize: (item: T, key: string) => unknown) {
    if (this._isApplyingRemote) return;
    const map = this.ydoc.getMap(kind);
    const current = new Map<string, T>();
    for (const item of items) {
      const key = keyOf(item);
      // An undefined or empty key throws deep inside the Yjs encoder.
      if (validId(key)) current.set(key, item);
    }
    const heldKeys = new Set(this._lastLocalKeys[kind]);
    for (const item of held) heldKeys.add(keyOf(item));
    this.ydoc.transact(() => {
      current.forEach((item, key) => {
        const serialized = serialize(item, key);
        if (!serializedValuesEqual(map.get(key), serialized)) map.set(key, serialized);
      });
      map.forEach((_, key) => {
        if (!current.has(key) && heldKeys.has(key)) map.delete(key);
      });
    }, 'local');
    this._lastLocalKeys[kind] = new Set(current.keys());
  }

  // Local changes from canvas → Yjs
  onNodesChanged(nodes: WorkflowNode[]) {
    this._writeList('nodes', nodes, this.callbacks.getNodes(), node => node?.id, node => serializeNode(node));
  }

  onEdgesChanged(edges: WorkflowEdge[]) {
    // An edge without an id is stored under its endpoints, with that key as its id.
    this._writeList('edges', edges, this.callbacks.getEdges(), edgeKey,
      (edge, key) => serializeEdge(validId(edge.id) ? edge : { ...edge, id: key }));
  }

  onGroupsChanged(groups: WorkflowGroup[]) {
    this._writeList('groups', groups, this.callbacks.getGroups(), group => group?.id, group => serializeGroup(group));
  }

  onCommentsChanged(comments: Comment[]) {
    this._writeList('comments', comments, this.callbacks.getComments(), comment => comment?.id, comment => serializeComment(comment));
  }

  /** The workflow was renamed here. */
  onNameChanged(name: string) {
    if (this._isApplyingRemote || !name) return;
    const meta = this.ydoc.getMap('meta');
    if (meta.get('name') === name) return;
    this.ydoc.transact(() => { meta.set('name', name); }, 'local');
  }

  /**
   * The workflow's parameters as they are here now. The whole list is one
   * value of the room: of two people changing it at the same moment the later
   * write stands. A room that never held parameters gets them, also an empty
   * list: no parameters there means nobody has said, not none.
   */
  onParametersChanged(parameters: WorkflowParameter[] | undefined) {
    if (this._isApplyingRemote) return;
    const meta = this.ydoc.getMap('meta');
    const next = serializeParameters(parameters);
    if (meta.has('parameters') && serializedValuesEqual(meta.get('parameters'), next)) return;
    this.ydoc.transact(() => { meta.set('parameters', next); }, 'local');
  }

  // Yjs → React state (remote changes)
  private _applyRemote<T>(
    event: Y.YMapEvent<unknown>,
    map: Y.Map<unknown>,
    current: T[],
    keyOf: (item: T) => string,
    read: (raw: unknown, key: string, existing: T | undefined) => T,
    apply: (items: T[]) => void,
  ) {
    // Canvas handlers already applied our own Yjs writes to React state.
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    this._isApplyingRemote = true;
    try {
      const items = new Map(current.map(item => [keyOf(item), item]));
      event.changes.keys.forEach((change, key) => {
        if (change.action === 'delete') {
          items.delete(key);
          return;
        }
        const raw = map.get(key);
        if (raw === undefined) return;
        try {
          items.set(key, read(raw, key, items.get(key)));
        } catch { /* skip invalid */ }
      });
      apply(Array.from(items.values()));
    } finally {
      this._isApplyingRemote = false;
    }
  }

  private _onYjsNodesChange(event: Y.YMapEvent<unknown>, yNodes: Y.Map<unknown>) {
    this._applyRemote(event, yNodes, this.callbacks.getNodes(), node => node.id, (raw, key, existing) => {
      // The stored node replaces the local one, so a field another participant
      // removed (the parent frame, on ungroup) goes here too. Only the node's
      // catalogue entry, which is never stored, is kept.
      const node = { ...deserializeNode(raw), id: key };
      if (existing?.node_info) node.node_info = existing.node_info;
      return node;
    }, this.callbacks.onNodesChange);
  }

  private _onYjsEdgesChange(event: Y.YMapEvent<unknown>, yEdges: Y.Map<unknown>) {
    this._applyRemote(event, yEdges, this.callbacks.getEdges(), edgeKey, raw => deserializeEdge(raw), this.callbacks.onEdgesChange);
  }

  private _onYjsGroupsChange(event: Y.YMapEvent<unknown>, yGroups: Y.Map<unknown>) {
    this._applyRemote(event, yGroups, this.callbacks.getGroups(), group => group.id, (raw, _key, existing) => {
      const group = deserializeGroup(raw);
      return existing?.selected ? { ...group, selected: true } : group;
    }, this.callbacks.onGroupsChange);
  }

  private _onYjsCommentsChange(event: Y.YMapEvent<unknown>, yComments: Y.Map<unknown>) {
    this._applyRemote(event, yComments, this.callbacks.getComments(), comment => comment.id, raw => deserializeComment(raw), this.callbacks.onCommentsChange);
  }

  private _onYjsMetaChange(event: Y.YMapEvent<unknown>, yMeta: Y.Map<unknown>) {
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    const name = event.changes.keys.has('name') ? yMeta.get('name') : undefined;
    // A parameters key that was removed (a snapshot from an editor that never
    // sent parameters replaced the room) says nothing about them: they stay.
    const parameters = event.changes.keys.has('parameters') ? deserializeParameters(yMeta.get('parameters')) : undefined;
    this._isApplyingRemote = true;
    try {
      if (typeof name === 'string' && name) this.callbacks.onNameChange?.(name);
      if (parameters) this.callbacks.onParametersChange?.(parameters);
    } finally {
      this._isApplyingRemote = false;
    }
  }
}
