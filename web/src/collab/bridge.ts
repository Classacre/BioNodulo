import type * as Y from 'yjs';
import { stableJson } from '../features/workflow/openWorkflow';
import type { WorkflowNode, WorkflowEdge, WorkflowParameter } from '../types';
import { inLinkOrder } from '../utils/inputLinks';
import type { Comment } from './types';
import {
  serializeNode, deserializeNode, serializeEdge, deserializeEdge, LEGACY_GROUPS_MAP,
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
  onCommentsChange: (update: ListUpdate<Comment>) => void;
  /** Another participant renamed the workflow. */
  onNameChange?: (name: string) => void;
  /** Another participant changed the workflow's parameters. */
  onParametersChange?: (parameters: WorkflowParameter[]) => void;
  /** An older editor in the room wrote groups into the map it keeps frames in. */
  onLegacyGroups?: () => void;
  /**
   * The room replaced the inside of this subgraph node with content that is
   * missing work handed in from here: a colleague wrote the same entry.
   */
  onSubgraphReplaced?: (nodeId: string) => void;
  // The tab as last drawn: what a local edit handed to the bridge was made from.
  getNodes: () => WorkflowNode[];
  getEdges: () => WorkflowEdge[];
  getComments: () => Comment[];
  getParameters?: () => WorkflowParameter[] | undefined;
}

type Kind = 'nodes' | 'edges' | 'comments';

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

/** One level of a workflow, as a subgraph node carries it under params.workflow. */
interface InnerLevel {
  nodes?: WorkflowNode[];
  edges?: WorkflowEdge[];
}

/** The inner workflow a subgraph node holds, or null for any other node. */
function innerLevel(node: WorkflowNode | undefined): InnerLevel | null {
  if (!node || node.type !== 'subgraph') return null;
  const inner = node.params?.workflow;
  return inner !== null && typeof inner === 'object' ? inner as InnerLevel : null;
}

/**
 * Whether `applied` is missing something `recorded` held: a step, a value of a
 * step, or a link. Containment, not a plain difference: a colleague who had
 * already seen this tab's change and edits on top of it writes something that
 * differs from it and loses nothing.
 */
function lostWork(recorded: InnerLevel, applied: InnerLevel): boolean {
  const steps = new Map((applied.nodes ?? []).map(node => [String(node?.id), node]));
  for (const was of recorded.nodes ?? []) {
    const now = steps.get(String(was?.id));
    if (!now || stableJson(now.params) !== stableJson(was.params)) return true;
  }
  const links = new Set((applied.edges ?? []).map(edge => edgeKey(edge)));
  return (recorded.edges ?? []).some(edge => !links.has(edgeKey(edge)));
}

export class WorkflowYjsBridge {
  private _isApplyingRemote = false;
  private _unsubscribers: (() => void)[] = [];
  // The inner workflow of each subgraph node as this tab last handed it in, as
  // stable JSON. A subgraph node is ONE entry of the room, its whole inside
  // with it, so two people editing the same one overwrite each other entry
  // against entry; this is what tells whose work the room dropped.
  private _innerHandedIn = new Map<string, string>();

  constructor(
    private ydoc: Y.Doc,
    private callbacks: BridgeCallbacks,
  ) {}

  bind() {
    const yNodes = this.ydoc.getMap('nodes');
    const yEdges = this.ydoc.getMap('edges');
    const yLegacyGroups = this.ydoc.getMap(LEGACY_GROUPS_MAP);
    const yComments = this.ydoc.getMap('comments');
    const yMeta = this.ydoc.getMap('meta');

    const nodesHandler = (event: Y.YMapEvent<unknown>) => this._onYjsNodesChange(event, yNodes);
    const edgesHandler = (event: Y.YMapEvent<unknown>) => this._onYjsEdgesChange(event, yEdges);
    const legacyGroupsHandler = () => {
      if (yLegacyGroups.size > 0) this.callbacks.onLegacyGroups?.();
    };
    const commentsHandler = (event: Y.YMapEvent<unknown>) => this._onYjsCommentsChange(event, yComments);
    const metaHandler = (event: Y.YMapEvent<unknown>) => this._onYjsMetaChange(event, yMeta);

    yNodes.observe(nodesHandler);
    yEdges.observe(edgesHandler);
    yLegacyGroups.observe(legacyGroupsHandler);
    yComments.observe(commentsHandler);
    yMeta.observe(metaHandler);

    this._unsubscribers.push(
      () => yNodes.unobserve(nodesHandler),
      () => yEdges.unobserve(edgesHandler),
      () => yLegacyGroups.unobserve(legacyGroupsHandler),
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

  /**
   * The inner workflow the room holds for an entry right now: `null` where the
   * entry is not there or is not a subgraph node, `undefined` where it cannot
   * be read.
   */
  private _innerInRoom(yNodes: Y.Map<unknown>, key: string): InnerLevel | null | undefined {
    const raw = yNodes.get(key);
    if (raw === undefined) return null;
    try {
      return innerLevel({ ...deserializeNode(raw), id: key });
    } catch {
      return undefined;
    }
  }

  // Local changes from canvas → Yjs
  onNodesChanged(nodes: WorkflowNode[]) {
    if (!this._isApplyingRemote) {
      // Read before the write below: the room still holds what it had when
      // this hand-in was made.
      const yNodes = this.ydoc.getMap('nodes');
      const held = new Set<string>();
      for (const node of nodes) {
        const inner = innerLevel(node);
        if (!inner || !validId(node.id)) continue;
        held.add(node.id);
        const handed = stableJson(inner);
        // Only a hand-in that really changes the inside can have work inside to
        // lose. One that leaves the inside as the room already holds it (a
        // move or a rename of the subgraph node, or any edit elsewhere on the
        // sheet, hands every subgraph node up again) is not recorded, or a
        // colleague's LATER edit inside would be read as a loss of work this
        // tab never did.
        // The mirror image of that is the price: the notice is best-effort,
        // because the record is dropped again by this tab's next node edit (any
        // edit hands every subgraph node up again, and its inside then equals
        // what the room holds). A conflicting write that arrives after one is
        // replaced silently, as it was before this package - a queued write
        // from a tab that was disconnected is exactly that case.
        const inRoom = this._innerInRoom(yNodes, node.id);
        if (inRoom && stableJson(inRoom) === handed) this._innerHandedIn.delete(node.id);
        else this._innerHandedIn.set(node.id, handed);
      }
      for (const id of this._innerHandedIn.keys()) if (!held.has(id)) this._innerHandedIn.delete(id);
    }
    this._writeList('nodes', nodes, this.callbacks.getNodes(), node => node?.id, node => serializeNode(node));
  }

  onEdgesChanged(edges: WorkflowEdge[]) {
    // An edge without an id is stored under its endpoints, with that key as its
    // id. Each link goes with the place the tab gives it: one an undo puts back
    // may have none of its own.
    this._writeList('edges', inLinkOrder(edges), this.callbacks.getEdges(), edgeKey,
      (edge, key) => serializeEdge(validId(edge.id) ? edge : { ...edge, id: key }));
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

  /**
   * The subgraph nodes whose inside the room has just replaced with content
   * that is missing work handed in from here.
   *
   * Read from the value that IS applied (`yNodes.get`), never from the raw
   * remote update: of two concurrent writes Yjs keeps one, and on the winner's
   * own document the map still holds the winner's content, so the winner is
   * silent by construction. What was applied then takes the recorded entry's
   * place, so the same overwrite is not reported twice.
   *
   * Only a subgraph this tab really changed the inside of is recorded (see
   * `onNodesChanged`), so an edit that touches nothing inside one says nothing
   * however the colleague then changes it.
   *
   * Known limit: a colleague who deliberately deletes or overwrites something
   * this tab put inside a subgraph later also fails the containment test and
   * produces the notice. Telling that apart from a concurrent loss needs Yjs's
   * own item order and is not done here.
   *
   * Known limit the other way: the notice is best-effort. The record is dropped
   * again by this tab's next node edit (see `onNodesChanged`), so a conflicting
   * write that arrives after one is replaced silently. Making it reliable needs
   * the inside of a subgraph to be its own part of the room, entry by entry.
   */
  private _subgraphsReplaced(event: Y.YMapEvent<unknown>, yNodes: Y.Map<unknown>): string[] {
    if (this._isApplyingRemote || event.transaction.origin === 'local') return [];
    if (!this.callbacks.onSubgraphReplaced || this._innerHandedIn.size === 0) return [];
    const replaced: string[] = [];
    event.changes.keys.forEach((change, key) => {
      const recorded = this._innerHandedIn.get(key);
      if (recorded === undefined) return;
      if (change.action === 'delete') {
        this._innerHandedIn.delete(key);
        return;
      }
      const applied = this._innerInRoom(yNodes, key);
      // Unreadable: nothing can be said about it, and the record stays for a
      // later change that can be read.
      if (applied === undefined) return;
      if (!applied) {
        this._innerHandedIn.delete(key);
        return;
      }
      const now = stableJson(applied);
      if (now === recorded) return;
      this._innerHandedIn.set(key, now);
      if (lostWork(JSON.parse(recorded) as InnerLevel, applied)) replaced.push(key);
    });
    return replaced;
  }

  private _onYjsNodesChange(event: Y.YMapEvent<unknown>, yNodes: Y.Map<unknown>) {
    const replaced = this._subgraphsReplaced(event, yNodes);
    this._applyRemote<WorkflowNode>(event, yNodes, node => node.id,
      // The stored node replaces the local one, so a field another participant
      // removed (the parent frame, on ungroup) goes here too.
      (raw, key) => ({ ...deserializeNode(raw), id: key }),
      // Only the node's catalogue entry, which is never stored, is kept.
      (node, existing) => (existing?.node_info ? { ...node, node_info: existing.node_info } : node),
      this.callbacks.onNodesChange);
    for (const nodeId of replaced) this.callbacks.onSubgraphReplaced?.(nodeId);
  }

  private _onYjsEdgesChange(event: Y.YMapEvent<unknown>, yEdges: Y.Map<unknown>) {
    this._applyRemote<WorkflowEdge>(event, yEdges, edgeKey, raw => deserializeEdge(raw), edge => edge, this.callbacks.onEdgesChange);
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
