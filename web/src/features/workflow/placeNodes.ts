// Every node a tab holds has a place, at every level of subgraphs. A file
// written by hand or by a script may leave places out, and the canvas cannot
// draw a node without one. What a tab holds passes through here on every way
// in (normalizeWorkflow), a tab this browser stored included, and so does what
// a room holds (collab/yjsDoc), so that the two agree. Part of the start-up
// code, where the stored tabs are read: keep it small.
import { GROUP_HEADER, GROUP_PAD, groupAround } from '../../components/canvas/model/layout';
import type { ObjectInfo, WorkflowEdge, WorkflowNode } from '../../types';
import { GROUP_DEFAULT_SIZE } from '../../utils/nodeColor';
import { newNodeSize } from '../canvasInput/placement';

type Place = [number, number];

/** A level of a workflow. Its content was not checked: an entry may be no node at all. */
interface Level {
  nodes: WorkflowNode[];
  edges?: WorkflowEdge[];
}

/** From one node to the next in a row; a wider node takes more. */
const COLUMN = 340;
const GAP = 60;
/** A place or a size beyond this is no measure for where to put the others. */
const FAR = 1e9;

const isNode = (node: unknown): node is WorkflowNode => Boolean(node) && typeof node === 'object';
const isPlace = (value: unknown): value is Place => Array.isArray(value) && Number.isFinite(value[0]) && Number.isFinite(value[1]);
const isNear = (place: Place) => Math.abs(place[0]) <= FAR && Math.abs(place[1]) <= FAR;

/** The place a stored position names, number texts and { x, y } read as numbers; null when it names none. */
function placeOf(position: unknown): Place | null {
  if (isPlace(position)) return position;
  const { x, y } = (position ?? {}) as { x?: unknown; y?: unknown };
  const place = (Array.isArray(position) ? position.slice(0, 2) : [x, y])
    .map(value => (typeof value === 'string' && value.trim() ? Number(value) : value));
  return isPlace(place) ? place : null;
}

/** Gives the nodes without a place one, in rows below those that have theirs. */
function placeMissing(nodes: WorkflowNode[], edges: unknown, catalog?: ObjectInfo): { nodes: WorkflowNode[]; placed: number } {
  const links = catalog && Array.isArray(edges) ? edges as WorkflowEdge[] : [];
  const sizeOf = (node: WorkflowNode) => {
    const [width, height] = [node.ui?.width, node.ui?.height]
      .map(value => (Number.isFinite(value) && value! > 0 && value! <= FAR ? value : undefined));
    if (node.type === 'group') return { width: width ?? GROUP_DEFAULT_SIZE.width, height: height ?? GROUP_DEFAULT_SIZE.height };
    return newNodeSize(
      { ...node, ui: { ...node.ui, width, height } }, catalog?.[node.type],
      links.filter(edge => edge?.to && edge.to.node === node.id).map(edge => edge.to.input),
    );
  };
  // By place in the list, not by id: two nodes may share one.
  const places = nodes.map(node => (isNode(node) ? placeOf(node.position) : null));
  const missing = nodes.flatMap((node, at) => (isNode(node) && !places[at] ? [at] : []));
  let left = Infinity;
  let y = -Infinity;
  places.forEach((place, at) => {
    if (!place || !isNear(place)) return;
    left = Math.min(left, place[0]);
    y = Math.max(y, place[1] + sizeOf(nodes[at]).height + GAP);
  });
  if (left === Infinity) left = y = 0;

  // A frame without a place goes around the nodes in it: by its id, where it
  // stands in the list, then where they do.
  const frames = new Map<string, number[]>();
  for (const at of missing) {
    const { id, type } = nodes[at];
    if (type === 'group' && !frames.has(id)) frames.set(id, [at]);
  }
  nodes.forEach((node, at) => {
    const place = places[at];
    if (isNode(node) && node.type !== 'group' && node.parentId && (!place || isNear(place))) frames.get(node.parentId)?.push(at);
  });
  const around = [...frames.values()].filter(frame => frame.length > 1);
  const framed = new Set(around.flat());

  const inRows = (list: number[]) => {
    const perRow = Math.max(4, Math.ceil(Math.sqrt(list.length)));
    for (let start = 0; start < list.length; start += perRow) {
      let x = left;
      let tallest = 0;
      for (const at of list.slice(start, start + perRow)) {
        const { width, height } = sizeOf(nodes[at]);
        places[at] = [Math.round(x), Math.round(y)];
        x += Math.max(COLUMN, width + GAP);
        tallest = Math.max(tallest, height);
      }
      y += tallest + GAP;
    }
  };
  inRows(missing.filter(at => !framed.has(at)));
  const sized = [...nodes];
  for (const [at, ...members] of around) {
    // Rows of their own, so that the frame lies over no other node.
    const without = members.filter(member => !places[member]);
    if (without.length) {
      y += GROUP_PAD + GROUP_HEADER;
      inRows(without);
      y += GROUP_PAD;
    }
    // As if the nodes were wrapped in a new frame now; of that one only its place and size are used.
    const inside = members.map(member => ({ ...nodes[member], position: places[member]!, parentId: undefined }));
    const [frame] = groupAround(inside, new Set(inside.map(node => node.id)), sizeOf, { id: '', title: '', color: '' })!;
    places[at] = frame.position;
    sized[at] = { ...nodes[at], ui: { ...nodes[at].ui, width: frame.ui!.width, height: frame.ui!.height } };
  }

  return {
    placed: missing.length,
    nodes: sized.map((node, at) => {
      const position = places[at];
      return !position || position === node.position ? node : { ...node, position };
    }),
  };
}

// Lists found complete, so that an edit elsewhere does not walk every subgraph again.
const complete = new WeakSet<readonly WorkflowNode[]>();

function placeLevel({ nodes: given, edges }: Level, catalog?: ObjectInfo): { nodes: WorkflowNode[]; placed: number } {
  if (complete.has(given)) return { nodes: given, placed: 0 };
  let placed = 0;
  let nodes = given.map(node => {
    const inner = node?.type === 'subgraph' ? node.params?.workflow as Level | null | undefined : null;
    if (!Array.isArray(inner?.nodes)) return node;
    const level = placeLevel(inner, catalog);
    placed += level.placed;
    return level.nodes === inner.nodes ? node : { ...node, params: { ...node.params, workflow: { ...inner, nodes: level.nodes } } };
  });
  if (nodes.some(node => isNode(node) && !isPlace(node.position))) {
    const level = placeMissing(nodes, edges, catalog);
    nodes = level.nodes;
    placed += level.placed;
  }
  if (nodes.every((node, at) => node === given[at])) nodes = given;
  complete.add(nodes);
  return { nodes, placed };
}

/**
 * `workflow` with a place for every node at every level, and how many had
 * none. A node that has a place stays where it is, and a workflow in which
 * every node has one comes back as the same object. The nodes without one are
 * sized from what is stored in them, so the result depends on the content
 * alone, unless the caller hands over the catalogue, which knows them better.
 */
export function placeNodes<T extends Level>(workflow: T, catalog?: ObjectInfo): { workflow: T; placed: number } {
  if (!Array.isArray(workflow?.nodes)) return { workflow, placed: 0 };
  const { nodes, placed } = placeLevel(workflow, catalog);
  return { workflow: nodes === workflow.nodes ? workflow : { ...workflow, nodes }, placed };
}
