import type * as Y from 'yjs';
import type { Workflow, WorkflowNode, WorkflowEdge, WorkflowParameter } from '../types';
import type { Comment } from './types';
import { digest } from '../features/workflow/cloudSaveQueue';
import { stableJson } from '../features/workflow/openWorkflow';
import { framesFromLegacyGroups, listsLegacyGroups } from '../features/workflow/legacyGroups';
import { placeNodes } from '../features/workflow/placeNodes';
import { hasPlace, inLinkOrder, linksPerInput } from '../utils/inputLinks';
import i18n from '../i18n';

/**
 * The map in which an older editor kept the room's frames, one entry per
 * group. This editor keeps frames among the nodes: it reads the groups of
 * that map as frames (legacyGroups.ts), and moves them into the nodes map as
 * soon as it may write the room (moveLegacyGroupsIntoNodes).
 */
export const LEGACY_GROUPS_MAP = 'groups';

/** The origin of the write that moves a room's groups into its nodes: not 'local', so every tab bound to the room takes the frames. */
export const LEGACY_GROUPS_ORIGIN = 'legacy-groups';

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
    params: (typeof d.params === 'object' && d.params !== null ? d.params : {}) as Record<string, unknown>,
  } as WorkflowNode;
  if (typeof d.ui !== 'object' || d.ui === null) delete node.ui;
  if (typeof d.parentId !== 'string' || !d.parentId) delete node.parentId;
  // By the rule the tab's own nodes get their places by, inside a subgraph
  // too, or the tab and the room would differ. The node is read alone: without
  // a place it goes to 0, 0.
  return placeNodes({ nodes: [node] }).workflow.nodes[0];
}

function serializeEdge(edge: WorkflowEdge): Record<string, unknown> {
  return cleanForYjs({ ...edge });
}

/**
 * The Yjs map key for an edge. Templates and imports can carry id-less edges;
 * skipping them silently deleted the edge from every collab peer's canvas
 * (the official Biopython template lost its four preview links this way).
 * Fall back to a deterministic endpoint key — a source is linked to an input
 * once, so `from->to` is unique and stable across repeated syncs.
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

/** What the room's map of an older editor's groups holds. */
function legacyGroupsOf(doc: Y.Doc): unknown[] {
  return Array.from(doc.getMap(LEGACY_GROUPS_MAP).values());
}

/**
 * The links of a room, those into one input in the order every tab shows them.
 * A room hands its entries out in an order that differs from one participant
 * to the next, so their places decide. Links written before links had a place
 * were there first: they stand before the ones with a place, in the order the
 * room hands them out.
 */
function linksOf(doc: Y.Doc): WorkflowEdge[] {
  const links: WorkflowEdge[] = [];
  doc.getMap('edges').forEach((value) => {
    try {
      links.push(deserializeEdge(value));
    } catch { /* skip invalid */ }
  });
  for (const indexes of linksPerInput(links)) {
    const into = indexes.map(index => links[index]);
    [...into.filter(link => !hasPlace(link)), ...into.filter(hasPlace)].forEach((link, position) => { links[indexes[position]] = link; });
  }
  return inLinkOrder(links);
}

/** What the room holds, its groups of an older editor as frames. */
export function docToWorkflow(doc: Y.Doc): Workflow {
  const meta = doc.getMap('meta');
  const yNodes = doc.getMap('nodes');

  const nodes: WorkflowNode[] = [];
  yNodes.forEach((value) => {
    try {
      nodes.push(deserializeNode(value));
    } catch { /* skip invalid */ }
  });

  const comments: Comment[] = [];
  doc.getMap('comments').forEach((value) => {
    try {
      comments.push(deserializeComment(value));
    } catch { /* skip invalid */ }
  });

  const groups = legacyGroupsOf(doc);
  return framesFromLegacyGroups<Workflow>({
    id: String(meta.get('id') || ''),
    version: String(meta.get('version') || '2.0'),
    app: 'bionodulo',
    name: String(meta.get('name') || fallbackWorkflowName()),
    description: '',
    nodes,
    edges: linksOf(doc),
    ...(groups.length ? { groups } : {}),
    outputs: {},
    parameters: deserializeParameters(meta.get('parameters')),
    comments,
  });
}

/** The name the room holds for its workflow, if any participant has written one. */
export function roomWorkflowName(doc: Y.Doc): string | null {
  const name = doc.getMap('meta').get('name');
  return typeof name === 'string' && name ? name : null;
}

/** The maps of a room that hold a workflow's entries. */
const ENTRY_MAPS = ['nodes', 'edges', 'comments'] as const;
type EntryMap = typeof ENTRY_MAPS[number];

/** Whether the room holds no workflow yet: nobody has put a node, a link, a frame or a comment into it. */
export function isRoomEmpty(doc: Y.Doc): boolean {
  return [...ENTRY_MAPS, LEGACY_GROUPS_MAP].every(name => doc.getMap(name).size === 0);
}

/** What a room holds of a workflow: its name, its entries and its parameters. */
export type RoomContent = Pick<Workflow, 'name' | 'nodes' | 'edges' | 'parameters' | 'comments'>;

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

/**
 * Links as they are compared: by the order they stand in, not by the numbers
 * that keep it. The numbers of a tab and its room can differ where a link was
 * stored without one, and a link alone in its input has no order to compare.
 */
function comparedLinks(stored: StoredEntries): StoredEntries {
  const ranks = new Map<number, number>();
  for (const indexes of linksPerInput(stored.map(([, value]) => value as WorkflowEdge))) {
    indexes.forEach((index, rank) => ranks.set(index, rank));
  }
  return stored.map(([key, value], index) => (
    [key, value && typeof value === 'object' ? { ...value, order: ranks.get(index) } : value]
  ));
}

function contentId(name: string, entries: Record<EntryMap, StoredEntries>, parameters: unknown): string {
  const stored = { ...entries, edges: comparedLinks(entries.edges) };
  const compared = (kind: EntryMap) => stored[kind]
    .map(([key, value]) => [key, comparedEntry(kind, value)] as const)
    .filter(([, text]) => text !== null)
    .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  return digest(stableJson([
    name, compared('nodes'), compared('edges'), compared('comments'),
    deserializeParameters(parameters) ?? [],
  ]));
}

/**
 * A workflow's entries in the form a room stores them, by the key it stores
 * them under. Groups an older editor listed are stored as the frames they are,
 * and a node without a place at the one it has in the tab, and the links into
 * one input with their order: a restored version or an assistant's result comes
 * here without passing through a tab.
 */
export function storedEntries(content: Pick<Workflow, 'nodes' | 'edges' | 'comments'>): Record<EntryMap, StoredEntries> {
  const workflow = Array.isArray(content.nodes) ? framesFromLegacyGroups(placeNodes(content).workflow) : content;
  const stored: Record<EntryMap, StoredEntries> = { nodes: [], edges: [], comments: [] };
  for (const node of workflow.nodes ?? []) {
    // An undefined or empty key throws deep inside the Yjs encoder.
    if (validId(node?.id)) stored.nodes.push([node.id, serializeNode(node)]);
  }
  for (const edge of inLinkOrder(workflow.edges ?? [])) {
    const key = edgeKey(edge);
    // An edge without an id is stored under its endpoints, with that key as
    // its id: the canvas deletes, reconnects and keys edges by id.
    if (key) stored.edges.push([key, serializeEdge(validId(edge.id) ? edge : { ...edge, id: key })]);
  }
  for (const comment of workflow.comments ?? []) {
    if (validId(comment?.id)) stored.comments.push([comment.id, serializeComment(comment)]);
  }
  return stored;
}

/**
 * The entries a room holds, in the same form: the groups of an older editor
 * among the nodes, as frames, at every level. A tab converts the list a
 * subgraph of an older editor still holds (an empty one too), so the room is
 * read through the same conversion wherever any level lists groups. Several
 * links into one input come in the order a tab gives them.
 */
export function docEntries(doc: Y.Doc): Record<EntryMap, StoredEntries> {
  const entries = (name: EntryMap) => Array.from(doc.getMap(name).entries()) as StoredEntries;
  const raw = entries('nodes');
  const legacy = doc.getMap(LEGACY_GROUPS_MAP).size > 0
    || listsLegacyGroups({ nodes: raw.map(([, stored]) => stored as WorkflowNode) });
  const nodes = legacy ? storedEntries(docToWorkflow(doc)).nodes : raw;
  const links = entries('edges');
  const several = linksPerInput(links.map(([, stored]) => stored as WorkflowEdge)).length > 0;
  const edges = several ? storedEntries({ nodes: [], edges: linksOf(doc) }).edges : links;
  return { nodes, edges, comments: entries('comments') };
}

/**
 * Moves the groups an older editor wrote into the room into its nodes map, as
 * frames, and empties their map, in one write. Only the frames and the nodes
 * that came to lie in them are written. Two editors that do this at once
 * write the same entries, so the room ends up with each frame once. Answers
 * whether there was anything to move.
 */
export function moveLegacyGroupsIntoNodes(doc: Y.Doc): boolean {
  const legacy = doc.getMap(LEGACY_GROUPS_MAP);
  if (legacy.size === 0) return false;
  const nodes = doc.getMap('nodes');
  const read = storedEntries(docToWorkflow(doc)).nodes;
  doc.transact(() => {
    for (const [key, value] of read) {
      if (nodes.has(key) && comparedEntry('nodes', nodes.get(key)) === comparedEntry('nodes', value)) continue;
      nodes.set(key, value);
    }
    for (const key of Array.from(legacy.keys())) legacy.delete(key);
  }, LEGACY_GROUPS_ORIGIN);
  return true;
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
 * What was written into the room about the save it holds: the revision of the
 * saved workflow and the id of its content. The room is that revision or that
 * revision plus later edits. Which of the two the content tells: a room whose
 * content has that id holds exactly that revision; a room that holds anything
 * else was edited since without a save.
 *
 * A team member's bound tab writes it after a save of theirs was confirmed. A
 * guest, who has no row to save to, writes what the invitation told them when
 * they put their content into the room, or markRoomUnsaved below.
 */
export interface RoomStamp {
  revision: string;
  content: string;
}

/**
 * Says that nobody can name a saved revision this room holds: a guest filled
 * it from a tab whose age nothing says.
 *
 * Not the absence of a stamp, which means something else: a room without one
 * that nobody is in counts as abandoned, and the saved row replaces it without
 * a question. This stamp is older than every row and names the content of
 * none, so newestOf answers 'unknown' for it and whoever joins is asked
 * instead.
 */
export function markRoomUnsaved(doc: Y.Doc): void {
  writeRoomStamp(doc, { revision: new Date(0).toISOString(), content: 'unsaved' });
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
    // The workflow's frames are among its nodes: a list of groups an older
    // editor left in the room would be a second copy of them.
    const legacy = ydoc.getMap(LEGACY_GROUPS_MAP);
    for (const key of Array.from(legacy.keys())) {
      legacy.delete(key);
      changed = true;
    }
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
  serializeNode, deserializeNode, serializeEdge, deserializeEdge,
  serializeComment, deserializeComment, serializeParameters, deserializeParameters, edgeKey, validId,
};
