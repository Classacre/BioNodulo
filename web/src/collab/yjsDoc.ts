import type * as Y from 'yjs';
import type { Workflow, WorkflowNode, WorkflowEdge, WorkflowGroup, WorkflowParameter } from '../types';
import type { Comment } from './types';
import { digest } from '../features/workflow/cloudSaveQueue';
import { stableJson } from '../features/workflow/openWorkflow';
import i18n from '../i18n';

function fallbackWorkflowName(): string {
  return i18n.t('common.untitled');
}

/**
 * An empty room document. The Doc class is handed in so that Yjs is loaded
 * only when a session starts. Nothing is written here: a value set before the
 * first sync is a concurrent write that can replace what the room already
 * holds (its name, for one) on every other participant's screen.
 */
export function createWorkflowDoc(Doc: typeof Y.Doc): Y.Doc {
  const ydoc = new Doc();
  ydoc.getMap('meta');
  ydoc.getMap('nodes');
  ydoc.getMap('edges');
  ydoc.getMap('groups');
  ydoc.getMap('comments');
  return ydoc;
}

/**
 * Make a value safe to store in Yjs: strip `undefined` (and any non-JSON
 * values) via a JSON round-trip. Yjs's writeAny encodes only JSON-compatible
 * values; an `undefined` map KEY or a non-encodable value throws deep in the
 * encoder ("writeString" on undefined), which previously crashed the whole
 * editor when seeding a DB-loaded workflow into the collab doc.
 */
function cleanForYjs<T>(value: T): T {
  return JSON.parse(JSON.stringify(value ?? null));
}

/** A usable Yjs map key: a non-empty string. */
function validId(id: unknown): id is string {
  return typeof id === 'string' && id.length > 0;
}

function serializeNode(node: WorkflowNode): Record<string, unknown> {
  // Strip node_info from Yjs storage (reconstructible from type)
  const { node_info: _nodeInfo, ...rest } = node;
  return cleanForYjs(rest);
}

function deserializeNode(data: unknown): WorkflowNode {
  if (typeof data !== 'object' || data === null) {
    throw new Error('Invalid node data');
  }
  // Everything a node was stored with comes back (its parent frame, for one),
  // in the stored order of its fields; the known fields are checked.
  const { node_info: _nodeInfo, ...d } = data as Record<string, unknown>;
  const node = {
    ...d,
    id: String(d.id || ''),
    type: String(d.type || ''),
    position: Array.isArray(d.position) ? [Number(d.position[0]), Number(d.position[1])] as [number, number] : [0, 0],
    params: (typeof d.params === 'object' && d.params !== null ? d.params : {}) as Record<string, unknown>,
  } as WorkflowNode;
  if (typeof d.ui !== 'object' || d.ui === null) delete node.ui;
  if (typeof d.parentId !== 'string' || !d.parentId) delete node.parentId;
  return node;
}

function serializeEdge(edge: WorkflowEdge): Record<string, unknown> {
  return cleanForYjs({ ...edge });
}

/**
 * The Yjs map key for an edge. Templates and imports can carry id-less edges;
 * skipping them silently deleted the edge from every collab peer's canvas
 * (the official Biopython template lost its four preview links this way).
 * Fall back to a deterministic endpoint key — an input accepts a single
 * incoming edge, so `from->to` is unique and stable across repeated syncs.
 */
function edgeKey(edge: WorkflowEdge): string {
  if (validId(edge?.id)) return edge.id;
  const from = edge?.from;
  const to = edge?.to;
  if (!from || !to || !validId(from.node) || !validId(to.node)) return '';
  return `${from.node}:${from.output}->${to.node}:${to.input}`;
}

function deserializeEdge(data: unknown): WorkflowEdge {
  if (typeof data !== 'object' || data === null) {
    throw new Error('Invalid edge data');
  }
  // In the stored order of its fields, like a node: a tab that takes its own
  // content back from the room then holds it to the letter and saves nothing.
  const d = data as Record<string, unknown>;
  return {
    ...d,
    id: String(d.id || ''),
    from: (typeof d.from === 'object' && d.from !== null ? d.from : { node: '', output: '' }) as WorkflowEdge['from'],
    to: (typeof d.to === 'object' && d.to !== null ? d.to : { node: '', input: '' }) as WorkflowEdge['to'],
  };
}

function serializeGroup(group: WorkflowGroup): Record<string, unknown> {
  // What is selected is each participant's own.
  const { selected: _selected, ...rest } = group;
  return cleanForYjs(rest);
}

function deserializeGroup(data: unknown): WorkflowGroup {
  if (typeof data !== 'object' || data === null) {
    throw new Error('Invalid group data');
  }
  const d = data as Record<string, unknown>;
  return {
    id: String(d.id || ''),
    name: String(d.name || ''),
    position: Array.isArray(d.position) ? [Number(d.position[0]), Number(d.position[1])] as [number, number] : [0, 0],
    width: Number(d.width || 0),
    height: Number(d.height || 0),
    color: String(d.color || '#6366f1'),
    collapsed: Boolean(d.collapsed),
  };
}

function serializeParameters(parameters: WorkflowParameter[] | undefined): Record<string, unknown>[] {
  return (parameters ?? []).map(parameter => cleanForYjs({ ...parameter }));
}

function serializeComment(comment: Comment): Record<string, unknown> {
  // `replies` is derived for the UI; store only the flat fields.
  const { replies: _replies, ...rest } = comment;
  return cleanForYjs(rest);
}

function deserializeComment(data: unknown): Comment {
  if (typeof data !== 'object' || data === null) {
    throw new Error('Invalid comment data');
  }
  const d = data as Record<string, unknown>;
  const created = String(d.created_at || new Date().toISOString());
  return {
    id: String(d.id || ''),
    workflow_id: String(d.workflow_id || ''),
    node_id: typeof d.node_id === 'string' ? d.node_id : null,
    user_id: String(d.user_id || ''),
    user_name: String(d.user_name || ''),
    user_color: String(d.user_color || '#6366f1'),
    content: String(d.content || ''),
    parent_id: typeof d.parent_id === 'string' ? d.parent_id : null,
    resolved: Boolean(d.resolved),
    created_at: created,
    updated_at: String(d.updated_at || created),
    replies: [],
  };
}

function deserializeParameters(data: unknown): WorkflowParameter[] | undefined {
  if (!Array.isArray(data)) return undefined;
  return data
    .filter((parameter): parameter is Record<string, unknown> => (
      Boolean(parameter) && typeof parameter === 'object' && !Array.isArray(parameter)
    ))
    .map(parameter => ({
      name: String(parameter.name || ''),
      type: String(parameter.type || 'STRING'),
      required: typeof parameter.required === 'boolean' ? parameter.required : undefined,
      default: parameter.default,
      value: parameter.value,
      description: typeof parameter.description === 'string' ? parameter.description : undefined,
    }))
    .filter(parameter => parameter.name.trim().length > 0);
}

export function docToWorkflow(doc: Y.Doc): Workflow {
  const meta = doc.getMap('meta');
  const yNodes = doc.getMap('nodes');
  const yEdges = doc.getMap('edges');
  const yGroups = doc.getMap('groups');

  const nodes: WorkflowNode[] = [];
  yNodes.forEach((value) => {
    try {
      nodes.push(deserializeNode(value));
    } catch { /* skip invalid */ }
  });

  const edges: WorkflowEdge[] = [];
  yEdges.forEach((value) => {
    try {
      edges.push(deserializeEdge(value));
    } catch { /* skip invalid */ }
  });

  const groups: WorkflowGroup[] = [];
  yGroups.forEach((value) => {
    try {
      groups.push(deserializeGroup(value));
    } catch { /* skip invalid */ }
  });

  const comments: Comment[] = [];
  doc.getMap('comments').forEach((value) => {
    try {
      comments.push(deserializeComment(value));
    } catch { /* skip invalid */ }
  });

  return {
    id: String(meta.get('id') || ''),
    version: String(meta.get('version') || '2.0'),
    app: 'bionodulo',
    name: String(meta.get('name') || fallbackWorkflowName()),
    description: '',
    nodes,
    edges,
    groups,
    outputs: {},
    parameters: deserializeParameters(meta.get('parameters')),
    comments,
  };
}

/** The name the room holds for its workflow, if any participant has written one. */
export function roomWorkflowName(doc: Y.Doc): string | null {
  const name = doc.getMap('meta').get('name');
  return typeof name === 'string' && name ? name : null;
}

/** The maps of a room that hold a workflow's entries. */
const ENTRY_MAPS = ['nodes', 'edges', 'groups', 'comments'] as const;
type EntryMap = typeof ENTRY_MAPS[number];

/** Whether the room holds no workflow yet: nobody has put a node, a link, a frame or a comment into it. */
export function isRoomEmpty(doc: Y.Doc): boolean {
  return ENTRY_MAPS.every(name => doc.getMap(name).size === 0);
}

/** What a room holds of a workflow: its name, its entries and its parameters. */
export type RoomContent = Pick<Workflow, 'name' | 'nodes' | 'edges' | 'groups' | 'parameters' | 'comments'>;

/**
 * A stored comment as it is compared. A comment without a date is read with
 * the time of reading (deserializeComment), which would make the same room
 * differ from one reading to the next.
 */
function comparedComment(data: unknown): unknown {
  const { replies: _replies, ...comment } = deserializeComment(data);
  const stored = data as Record<string, unknown>;
  const created = String(stored.created_at || '');
  return { ...comment, created_at: created, updated_at: String(stored.updated_at || created) };
}

/** How a stored entry of each kind is read for a comparison: as the tab would get it back. */
const COMPARED: Record<EntryMap, (stored: unknown) => unknown> = {
  nodes: deserializeNode,
  edges: deserializeEdge,
  groups: deserializeGroup,
  comments: comparedComment,
};

/** An entry of a room as two sides are compared by: equal texts hold the same entry. */
export function comparedEntry(kind: EntryMap, stored: unknown): string | null {
  try {
    return stableJson(COMPARED[kind](stored));
  } catch {
    // An entry that cannot be read is in nobody's workflow.
    return null;
  }
}

export type StoredEntries = Array<[key: string, stored: unknown]>;

function contentId(name: string, stored: Record<EntryMap, StoredEntries>, parameters: unknown): string {
  const compared = (kind: EntryMap) => stored[kind]
    .map(([key, value]) => [key, comparedEntry(kind, value)] as const)
    .filter(([, text]) => text !== null)
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  return digest(stableJson([
    name, compared('nodes'), compared('edges'), compared('groups'), compared('comments'),
    deserializeParameters(parameters) ?? [],
  ]));
}

/** A workflow's entries in the form a room stores them, by the key it stores them under. */
export function storedEntries(workflow: Pick<Workflow, 'nodes' | 'edges' | 'groups' | 'comments'>): Record<EntryMap, StoredEntries> {
  const stored: Record<EntryMap, StoredEntries> = { nodes: [], edges: [], groups: [], comments: [] };
  for (const node of workflow.nodes ?? []) {
    // An undefined or empty key throws deep inside the Yjs encoder.
    if (validId(node?.id)) stored.nodes.push([node.id, serializeNode(node)]);
  }
  for (const edge of workflow.edges ?? []) {
    const key = edgeKey(edge);
    // An edge without an id is stored under its endpoints, with that key as
    // its id: the canvas deletes, reconnects and keys edges by id.
    if (key) stored.edges.push([key, serializeEdge(validId(edge.id) ? edge : { ...edge, id: key })]);
  }
  for (const group of workflow.groups ?? []) {
    if (validId(group?.id)) stored.groups.push([group.id, serializeGroup(group)]);
  }
  for (const comment of workflow.comments ?? []) {
    if (validId(comment?.id)) stored.comments.push([comment.id, serializeComment(comment)]);
  }
  return stored;
}

/** The entries a room holds, in the same form. */
export function docEntries(doc: Y.Doc): Record<EntryMap, StoredEntries> {
  const entries = (name: EntryMap) => Array.from(doc.getMap(name).entries()) as StoredEntries;
  return { nodes: entries('nodes'), edges: entries('edges'), groups: entries('groups'), comments: entries('comments') };
}

/**
 * Identifies exactly what a room holds of this workflow. Two workflows with
 * the same id hold the same name, nodes, links, frames, comments and
 * parameters, in whatever order and with whatever else around them (a
 * description, the catalogue entry of a node).
 */
export function roomContentId(workflow: RoomContent): string {
  return contentId(workflow.name || fallbackWorkflowName(), storedEntries(workflow), serializeParameters(workflow.parameters));
}

/**
 * roomContentId of what the room holds. A room without a name or without
 * parameters was written by something that never sent them (an older editor,
 * a snapshot of the app's backend): that says nothing about them, so `unknown`
 * stands in, and the room counts as holding what the tab holds there.
 */
export function docContentId(doc: Y.Doc, unknown: Pick<Workflow, 'name' | 'parameters'>): string {
  const meta = doc.getMap('meta');
  return contentId(
    roomWorkflowName(doc) ?? (unknown.name || fallbackWorkflowName()),
    docEntries(doc),
    meta.has('parameters') ? meta.get('parameters') : serializeParameters(unknown.parameters),
  );
}

/**
 * What a participant wrote into the room after a save of theirs: the revision
 * of the saved workflow and the id of its content. A room whose content has
 * that id holds exactly that revision; a room that holds anything else was
 * edited since without a save.
 */
export interface RoomStamp {
  revision: string;
  content: string;
}

export function readRoomStamp(doc: Y.Doc): RoomStamp | null {
  const saved = doc.getMap('meta').get('saved');
  if (!saved || typeof saved !== 'object') return null;
  const { revision, content } = saved as Record<string, unknown>;
  if (typeof revision !== 'string' || !Number.isFinite(Date.parse(revision))) return null;
  return typeof content === 'string' && content ? { revision, content } : null;
}

export function writeRoomStamp(doc: Y.Doc, stamp: RoomStamp): void {
  doc.transact(() => {
    doc.getMap('meta').set('saved', { revision: stamp.revision, content: stamp.content });
  }, 'local');
}

/**
 * Makes the room hold exactly this workflow. Only what differs is written: an
 * entry that is already there as given is not set again, an entry the workflow
 * does not have is deleted. So a workflow written into a room that holds an
 * older state of it changes just the entries that changed, and nothing is
 * written over an entry that is the same on both sides.
 */
export function workflowToDoc(workflow: Workflow, ydoc: Y.Doc): Y.Doc {
  ydoc.transact(() => {
    let changed = false;
    const meta = ydoc.getMap('meta');
    const setMeta = (key: string, value: unknown) => {
      if (meta.has(key) && stableJson(meta.get(key)) === stableJson(value)) return;
      meta.set(key, value);
      changed = true;
    };
    setMeta('id', workflow.id || String(meta.get('id') || workflow.name || 'Untitled'));
    setMeta('version', workflow.version || '2.0');
    setMeta('name', workflow.name || fallbackWorkflowName());
    setMeta('parameters', serializeParameters(workflow.parameters));

    const stored = storedEntries(workflow);
    for (const name of ENTRY_MAPS) {
      const map = ydoc.getMap(name);
      const keys = new Set<string>();
      for (const [key, value] of stored[name]) {
        keys.add(key);
        if (map.has(key) && stableJson(map.get(key)) === stableJson(value)) continue;
        map.set(key, value);
        changed = true;
      }
      for (const key of Array.from(map.keys())) {
        if (keys.has(key)) continue;
        map.delete(key);
        changed = true;
      }
    }
    if (changed) meta.set('lastModified', new Date().toISOString());
  }, 'local');

  return ydoc;
}

export {
  serializeNode, deserializeNode, serializeEdge, deserializeEdge, serializeGroup, deserializeGroup,
  serializeComment, deserializeComment, serializeParameters, deserializeParameters, edgeKey, validId,
};
