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

/**
 * A change of one of the room's maps, as a function of the tab's list: it is
 * applied to the list as the tab holds it when the change lands, which may be
 * newer than the list last drawn. Entries the change does not name stay as
 * they are there.
 */
export type ListUpdate<T> = (list: T[]) => T[];

interface BridgeCallbacks {
  onNodesChange: (update: ListUpdate<WorkflowNode>) => void;
  onEdgesChange: (update: ListUpdate<WorkflowEdge>) => void;
  onGroupsChange: (update: ListUpdate<WorkflowGroup>) => void;
  onCommentsChange: (update: ListUpdate<Comment>) => void;
  /** Another participant renamed the workflow. */
  onNameChange?: (name: string) => void;
  /** Another participant changed the workflow's parameters. */
  onParametersChange?: (parameters: WorkflowParameter[]) => void;
  // The tab as last drawn: what a local edit handed to the bridge was made from.
  getNodes: () => WorkflowNode[];
  getEdges: () => WorkflowEdge[];
  getGroups: () => WorkflowGroup[];
  getComments: () => Comment[];
  getParameters?: () => WorkflowParameter[] | undefined;
}

type Kind = 'nodes' | 'edges' | 'groups' | 'comments';

/**
 * Applies the entries a room changed to a list: `set` replaces or adds an
 * entry (`merge` carries over what only this editor knows about it), `deleted`
 * removes one. New entries come after the ones the list had.
 */
function patchList<T>(
  list: T[], keyOf: (item: T) => string, set: ReadonlyMap<string, T>, deleted: ReadonlySet<string>,
  merge: (next: T, existing: T | undefined) => T,
): T[] {
  const items = new Map(list.map(item => [keyOf(item), item]));
  for (const key of deleted) items.delete(key);
  set.forEach((next, key) => items.set(key, merge(next, items.get(key))));
  return Array.from(items.values());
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
   * Writes what a local edit changed into its map. `items` is the list after
   * the edit and `base` the list it was made from (the tab as last drawn):
   * an entry the edit added or changed is set, an entry of the base the edit
   * removed is deleted, and nothing else is touched. An entry the room
   * changed that is not drawn here yet is therefore never written back over
   * the room, and one another participant added is never deleted by a list
   * that was built without it.
   */
  private _writeList<T>(kind: Kind, items: T[], base: T[], keyOf: (item: T) => string, serialize: (item: T, key: string) => unknown) {
    if (this._isApplyingRemote) return;
    const map = this.ydoc.getMap(kind);
    const keyed = (list: T[]) => {
      const byKey = new Map<string, T>();
      for (const item of list) {
        const key = keyOf(item);
        // An undefined or empty key throws deep inside the Yjs encoder.
        if (validId(key)) byKey.set(key, item);
      }
      return byKey;
    };
    const current = keyed(items);
    const before = keyed(base);
    this.ydoc.transact(() => {
      current.forEach((item, key) => {
        const was = before.get(key);
        if (was === item) return;
        const serialized = serialize(item, key);
        if (was !== undefined && serializedValuesEqual(serialize(was, key), serialized)) return;
        if (!serializedValuesEqual(map.get(key), serialized)) map.set(key, serialized);
      });
      before.forEach((_, key) => {
        if (!current.has(key) && map.has(key)) map.delete(key);
      });
    }, 'local');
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
   * The workflow's parameters after a local edit. The whole list is one value
   * of the room: of two people changing it at the same moment the later write
   * stands, and an edit that left it as the tab last drew it writes nothing.
   * A room that never held parameters gets them, also an empty list: no
   * parameters there means nobody has said, not none.
   */
  onParametersChanged(parameters: WorkflowParameter[] | undefined) {
    if (this._isApplyingRemote) return;
    const meta = this.ydoc.getMap('meta');
    const next = serializeParameters(parameters);
    if (meta.has('parameters')) {
      const base = this.callbacks.getParameters?.();
      if (base === parameters || serializedValuesEqual(serializeParameters(base), next)) return;
      if (serializedValuesEqual(meta.get('parameters'), next)) return;
    }
    this.ydoc.transact(() => { meta.set('parameters', next); }, 'local');
  }

  // Yjs → React state (remote changes)
  private _applyRemote<T>(
    event: Y.YMapEvent<unknown>,
    map: Y.Map<unknown>,
    keyOf: (item: T) => string,
    read: (raw: unknown, key: string) => T,
    merge: (next: T, existing: T | undefined) => T,
    apply: (update: ListUpdate<T>) => void,
  ) {
    // Canvas handlers already applied our own Yjs writes to React state.
    if (this._isApplyingRemote || event.transaction.origin === 'local') return;
    // The entries this change names, read now: a later change is a patch of its own.
    const set = new Map<string, T>();
    const deleted = new Set<string>();
    event.changes.keys.forEach((change, key) => {
      if (change.action === 'delete') {
        deleted.add(key);
        return;
      }
      const raw = map.get(key);
      if (raw === undefined) return;
      try {
        set.set(key, read(raw, key));
      } catch { /* skip invalid */ }
    });
    if (set.size === 0 && deleted.size === 0) return;
    this._isApplyingRemote = true;
    try {
      apply(list => patchList(list, keyOf, set, deleted, merge));
    } finally {
      this._isApplyingRemote = false;
    }
  }

  private _onYjsNodesChange(event: Y.YMapEvent<unknown>, yNodes: Y.Map<unknown>) {
    this._applyRemote<WorkflowNode>(event, yNodes, node => node.id,
      // The stored node replaces the local one, so a field another participant
      // removed (the parent frame, on ungroup) goes here too.
      (raw, key) => ({ ...deserializeNode(raw), id: key }),
      // Only the node's catalogue entry, which is never stored, is kept.
      (node, existing) => (existing?.node_info ? { ...node, node_info: existing.node_info } : node),
      this.callbacks.onNodesChange);
  }

  private _onYjsEdgesChange(event: Y.YMapEvent<unknown>, yEdges: Y.Map<unknown>) {
    this._applyRemote<WorkflowEdge>(event, yEdges, edgeKey, raw => deserializeEdge(raw), edge => edge, this.callbacks.onEdgesChange);
  }

  private _onYjsGroupsChange(event: Y.YMapEvent<unknown>, yGroups: Y.Map<unknown>) {
    this._applyRemote<WorkflowGroup>(event, yGroups, group => group.id, raw => deserializeGroup(raw),
      (group, existing) => (existing?.selected ? { ...group, selected: true } : group),
      this.callbacks.onGroupsChange);
  }

  private _onYjsCommentsChange(event: Y.YMapEvent<unknown>, yComments: Y.Map<unknown>) {
    this._applyRemote<Comment>(event, yComments, comment => comment.id, raw => deserializeComment(raw), comment => comment,
      this.callbacks.onCommentsChange);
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
