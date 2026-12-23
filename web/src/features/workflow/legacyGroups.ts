// Older builds kept a workflow's frames in a list beside its nodes
// (workflow.groups: id, name, position, width, height, colour, collapsed; the
// assistant also wrote node_ids), which the canvas no longer draws: a frame is
// a node of type "group". Every way a workflow reaches the editor (a tab, a
// cloud row, a room, a restored version, a template, the assistant's result)
// passes its content through framesFromLegacyGroups, which turns the groups
// still listed into frame nodes and takes the list away, at every level of
// subgraphs.
//
// The conversion is a function of the content alone, so two editors that read
// the same content make the same frames, with the same ids, and content read
// twice gains nothing the second time: a group whose frame is already there is
// not made again. Nodes are sized from what is stored in them (their size,
// their parameters), never from the node catalogue or a person's settings: a
// cloud row keeps each node's catalogue entry and a room does not, and the two
// must make the same frames. Ids do not depend on the order the groups are
// listed in either, which a room, keeping them by id, does not hold. A frame
// cannot be collapsed, so a collapsed group opens as an open frame, its nodes
// on show as they were while the list went undrawn.

import { settleFrames } from '../../components/canvas/model/groups';
import { GROUP_HEADER, GROUP_PAD } from '../../components/canvas/model/layout';
import type { WorkflowEdge, WorkflowNode } from '../../types';
import { GROUP_DEFAULT_SIZE } from '../../utils/nodeColor';
import { linkedInputs, newNodeSize } from '../canvasInput/placement';

/** A level of a workflow: its own nodes and links. */
interface Level {
  nodes: WorkflowNode[];
  edges?: WorkflowEdge[];
}

type Entry = Record<string, unknown>;

const isEntry = (value: unknown): value is Entry => Boolean(value) && typeof value === 'object' && !Array.isArray(value);

/** The workflow a subgraph node holds, if it holds one. */
function innerLevel(node: WorkflowNode): Level | null {
  if (node?.type !== 'subgraph') return null;
  const inner = node.params?.workflow;
  return isEntry(inner) && Array.isArray(inner.nodes) ? inner as unknown as Level : null;
}

/** Whether a level, or a subgraph at any depth in it, still has the list (an empty one too). */
export function listsLegacyGroups(level: Level): boolean {
  if ('groups' in level) return true;
  return level.nodes.some(node => {
    const inner = innerLevel(node);
    return inner !== null && listsLegacyGroups(inner);
  });
}

const finite = (value: unknown): number | null => {
  const number = typeof value === 'number' ? value : typeof value === 'string' && value.trim() ? Number(value) : NaN;
  return Number.isFinite(number) ? number : null;
};

// Windows device names, which no node id may be (the engine names a step's folder after its node).
const DEVICE_NAME = /^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])$/i;

/**
 * A group's id as a node id: a plain name (letters, digits, spaces, "_", "-",
 * "."; no space or dot at either end) of at most 100 bytes, so that a suffix
 * still fits the engine's 128. Other characters become "_", so the same id
 * always gives the same node id. Null when nothing usable is left.
 */
function plainId(raw: unknown): string | null {
  if (typeof raw !== 'string' && typeof raw !== 'number') return null;
  const id = String(raw).replace(/[^\p{L}\p{N} _.-]/gu, '_').replace(/^[ .]+|[ .]+$/g, '');
  if (!id || new TextEncoder().encode(id).length > 100) return null;
  return DEVICE_NAME.test(id.split('.')[0].trimEnd()) ? null : id;
}

/**
 * The id the frame of a group gets: the group's own, unless another node
 * holds it, then "<id>_frame", "<id>_frame_2" and so on. Ids are told apart as
 * the engine tells them apart, regardless of case. Null when that row comes to
 * a frame that was among the nodes before it comes to a free id: the group was
 * converted before. A frame `created` in this pass is passed by, as any other
 * node: it belongs to another group whose id comes out the same.
 */
function frameId(group: Entry, index: number, taken: ReadonlyMap<string, WorkflowNode>, created: ReadonlySet<string>): string | null {
  const base = plainId(group.id) ?? `group_${index + 1}`;
  for (let attempt = 0; ; attempt += 1) {
    const id = attempt === 0 ? base : attempt === 1 ? `${base}_frame` : `${base}_frame_${attempt}`;
    const holder = taken.get(id.toLowerCase());
    if (!holder) return id;
    if (holder.type === 'group' && !created.has(id.toLowerCase())) return null;
  }
}

/** Groups in the order of their ids (code units), groups with equal ids in the order they are listed. */
function byId(a: { group: Entry }, b: { group: Entry }): number {
  const left = String(a.group.id);
  const right = String(b.group.id);
  return left < right ? -1 : left > right ? 1 : 0;
}

interface Box { left: number; top: number; right: number; bottom: number }

/** The frame node of one group. */
function frameOf(group: Entry, id: string, nodes: readonly WorkflowNode[], sizeOf: (node: WorkflowNode) => { width: number; height: number }): WorkflowNode {
  const at = Array.isArray(group.position) ? group.position : [];
  const width = finite(group.width);
  const height = finite(group.height);
  const box: Box = {
    left: finite(at[0]) ?? 0,
    top: finite(at[1]) ?? 0,
    right: 0,
    bottom: 0,
  };
  box.right = box.left + (width !== null && width > 0 ? width : GROUP_DEFAULT_SIZE.width);
  box.bottom = box.top + (height !== null && height > 0 ? height : GROUP_DEFAULT_SIZE.height);
  // The assistant named the nodes a group was for, and sized it from where
  // they start, not from how large they are: the frame takes in all of each,
  // with the room a frame made around a selection leaves.
  if (Array.isArray(group.node_ids)) {
    const named = new Set(group.node_ids.map(String));
    for (const node of nodes) {
      if (!named.has(node.id) || node.type === 'group' || node.parentId) continue;
      const size = sizeOf(node);
      box.left = Math.min(box.left, node.position[0] - GROUP_PAD);
      box.top = Math.min(box.top, node.position[1] - GROUP_PAD - GROUP_HEADER);
      box.right = Math.max(box.right, node.position[0] + size.width + GROUP_PAD);
      box.bottom = Math.max(box.bottom, node.position[1] + size.height + GROUP_PAD);
    }
  }
  const title = typeof group.name === 'string' && group.name.trim() ? group.name : undefined;
  const color = typeof group.color === 'string' && group.color.trim() ? group.color : undefined;
  return {
    id,
    type: 'group',
    position: [Math.round(box.left), Math.round(box.top)],
    params: {},
    ui: {
      ...(title !== undefined ? { title } : {}),
      ...(color !== undefined ? { color } : {}),
      width: Math.round(box.right - box.left),
      height: Math.round(box.bottom - box.top),
    },
  };
}

/**
 * The nodes of a level with a frame for each group. A node that is in no
 * frame yet belongs to the frame the canvas would put it in when dropped
 * there: the innermost new frame that covers at least half of it, which grows
 * to hold it (settleFrames). A frame that holds no node is kept all the same:
 * its author drew it.
 */
function withFrames(nodes: WorkflowNode[], edges: readonly WorkflowEdge[], groups: readonly Entry[]): WorkflowNode[] {
  // No catalogue entry: a room holds none, so the estimate uses only what is
  // stored in the node, whoever reads it and whatever their density setting.
  const sizeOf = (node: WorkflowNode) => newNodeSize(node, null, linkedInputs(edges, node.id));
  // Content that was never checked can hold entries that are no node, or a
  // node without a place; they pass through as they are, in no frame.
  const named = nodes.filter(node => isEntry(node) && typeof node.id === 'string');
  const usable = named.filter(node => Array.isArray(node.position));
  const taken = new Map(named.map(node => [node.id.toLowerCase(), node]));
  const created = new Set<string>();
  const made: Array<WorkflowNode | undefined> = [];
  // Ids are given out in the order of the groups' ids, so that two groups
  // whose ids come out the same get the same frame ids from a list and from a
  // room; the frames themselves keep the order of the list.
  for (const { group, index } of groups.map((group, index) => ({ group, index })).sort(byId)) {
    const id = frameId(group, index, taken, created);
    if (id === null) continue;
    const frame = frameOf(group, id, usable, sizeOf);
    taken.set(id.toLowerCase(), frame);
    created.add(id.toLowerCase());
    made[index] = frame;
  }
  const frames = made.filter((frame): frame is WorkflowNode => frame !== undefined);
  if (!frames.length) return nodes;
  const loose = usable.filter(node => node.type !== 'group' && !node.parentId);
  const settled = new Map(settleFrames([...frames, ...loose], new Set(loose.map(node => node.id)), sizeOf)
    .map(node => [node.id, node]));
  // Frames first: a parent comes before its children.
  return [...frames.map(frame => settled.get(frame.id) ?? frame), ...nodes.map(node => settled.get(node?.id) ?? node)];
}

function convertLevel<T extends Level>(level: T): T {
  let changed = false;
  const nodes = level.nodes.map(node => {
    const inner = innerLevel(node);
    if (!inner || !listsLegacyGroups(inner)) return node;
    changed = true;
    return { ...node, params: { ...node.params, workflow: convertLevel(inner) } };
  });
  const { groups, ...rest } = level as T & { groups?: unknown };
  // A list, or the map by id a room's snapshot keeps them in.
  const listed = (Array.isArray(groups) ? groups : isEntry(groups) ? Object.values(groups) : []).filter(isEntry);
  const own = changed ? nodes : level.nodes;
  return { ...rest, nodes: listed.length ? withFrames(own, Array.isArray(level.edges) ? level.edges : [], listed) : own } as T;
}

/**
 * `workflow` with the groups it lists, and those its subgraphs list, turned
 * into frame nodes, and without the list. A workflow without the list, at any
 * level, comes back as the same object.
 */
export function framesFromLegacyGroups<T extends Level>(workflow: T): T {
  return Array.isArray(workflow?.nodes) && listsLegacyGroups(workflow) ? convertLevel(workflow) : workflow;
}
