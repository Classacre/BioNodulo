// The canvas clipboard. A copy is a self-contained payload: the nodes, the
// links between them and the links that came into them from outside, with the
// ids of the level they were copied on stripped, so it pastes into any level,
// tab or window; a cut inside a subgraph also keeps the subgraph's ports it
// took away (model/cutBoundary.ts). It goes on the system clipboard as text,
// so it survives across browser tabs, and is mirrored in this tab for when the
// browser refuses to hand the system clipboard over.
import { newNodeSize } from '../../features/canvasInput/placement';
import type { WorkflowEdge, WorkflowNode } from '../../types';
import { hasPlace, inLinkOrder } from '../../utils/inputLinks';
import { GROUP_DEFAULT_SIZE } from '../../utils/nodeColor';
import { placementBounds, type PlacementRect, type PlacementSize } from '../../utils/snippetPlacement';
import { linkId, withOwnIds } from '../../utils/stepIds';
import { isBoundaryEdgeId, isIOPanelNode, viewPrefix } from '../../utils/subgraphView';
import type { FlowPoint } from './canvasModel';
import { parseCutBoundary, type CutBoundary } from './model/cutBoundary';

export const CLIPBOARD_KIND = 'bionodulo/nodes';
export const CLIPBOARD_STORAGE_KEY = 'bionodulo.clipboard';

/** A link from a node outside the copy into it, with the type of the node it came from. */
export interface IncomingLink extends WorkflowEdge {
  fromType?: string;
}

export interface ClipboardPayload {
  v: 1;
  kind: typeof CLIPBOARD_KIND;
  nodes: WorkflowNode[];
  /** Links with both ends among `nodes`. */
  edges: WorkflowEdge[];
  /** Links from nodes outside the copy into it; restored by Paste with links where their source still fits. */
  incoming: IncomingLink[];
  /** Where the copied nodes were, in flow coordinates. */
  bbox: PlacementRect;
  /** A cut inside a subgraph: the subgraph node's ports it took away; Paste with links on that level puts them back. */
  boundary?: CutBoundary;
  /** A cut: the id of the workflow the nodes were taken out of. Pasted into it again, they are the same nodes. */
  cutFrom?: string;
}

export type SizeOf = (node: WorkflowNode) => PlacementSize;

/** A group frame is as large as stored; any other node as the placement estimate says. */
export function defaultNodeSize(node: WorkflowNode): PlacementSize {
  if (node.type === 'group') return { width: node.ui?.width ?? GROUP_DEFAULT_SIZE.width, height: node.ui?.height ?? GROUP_DEFAULT_SIZE.height };
  return newNodeSize(node, node.node_info);
}

/** A link's place among the links into its input, as fields of a copy. */
const placeOf = (edge: WorkflowEdge) => (hasPlace(edge) ? { order: edge.order } : {});

const strip = (id: string, prefix: string) => (prefix && id.startsWith(prefix) ? id.slice(prefix.length) : id);

/**
 * The payload of the selected nodes of a level. A selected group frame brings
 * the nodes in it, unless `exact` (a cut copies just what it removes);
 * subgraph boundary panels and their links stay behind. `prefix` is the id
 * prefix of the level on screen ('' at the root).
 */
export function serializeSelection(
  nodes: readonly WorkflowNode[],
  edges: readonly WorkflowEdge[],
  selectedIds: Iterable<string>,
  { prefix = '', sizeOf = defaultNodeSize, exact = false }: { prefix?: string; sizeOf?: SizeOf; exact?: boolean } = {},
): ClipboardPayload | null {
  const ids = new Set<string>();
  const byId = new Map(nodes.map(node => [node.id, node]));
  for (const id of selectedIds) {
    const node = byId.get(id);
    if (node && !isIOPanelNode(node)) ids.add(id);
  }
  let grew = !exact;
  while (grew) {
    grew = false;
    for (const node of nodes) {
      if (node.parentId && ids.has(node.parentId) && !ids.has(node.id)) {
        ids.add(node.id);
        grew = true;
      }
    }
  }
  const picked = nodes.filter(node => ids.has(node.id));
  if (!picked.length) return null;

  const copyNode = (node: WorkflowNode): WorkflowNode => {
    const { parentId, ...rest } = structuredClone(node);
    const copy: WorkflowNode = { ...rest, id: strip(node.id, prefix) };
    if (parentId && ids.has(parentId)) copy.parentId = strip(parentId, prefix);
    return copy;
  };
  const copyEdge = (edge: WorkflowEdge): WorkflowEdge => ({
    id: strip(edge.id, prefix),
    from: { node: strip(edge.from.node, prefix), output: edge.from.output },
    to: { node: strip(edge.to.node, prefix), input: edge.to.input },
    ...placeOf(edge),
  });
  // Links from inside and from outside are kept apart, so each of several into
  // one input takes its place among them along.
  const levelEdges = inLinkOrder(edges.filter(edge => !isBoundaryEdgeId(edge.id, prefix)));
  const incoming = (edge: WorkflowEdge): IncomingLink => {
    const fromType = byId.get(edge.from.node)?.type;
    return fromType ? { ...copyEdge(edge), fromType } : copyEdge(edge);
  };
  return {
    v: 1,
    kind: CLIPBOARD_KIND,
    nodes: picked.map(copyNode),
    edges: levelEdges.filter(edge => ids.has(edge.from.node) && ids.has(edge.to.node)).map(copyEdge),
    incoming: levelEdges.filter(edge => !ids.has(edge.from.node) && ids.has(edge.to.node)).map(incoming),
    bbox: placementBounds(picked.map(node => ({ x: node.position[0], y: node.position[1], ...sizeOf(node) }))),
  };
}

export interface Instantiated {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  /** Payload id to the id of its new node. */
  idMap: Map<string, string>;
  /** Links from outside asked for (`withIncoming`) that were not made again. */
  unlinked: number;
}

/**
 * Whether a link from outside may be made again: `link` runs from a node of
 * the level pasted into to `target`, a new node; `fromType` is the type of the
 * node it came from when it was copied.
 */
export type CanLink = (link: WorkflowEdge, target: WorkflowNode, fromType: string | undefined) => boolean;

export interface InstantiateOptions {
  withIncoming?: boolean;
  /** The level the nodes are put on (raw ids of the subgraphs around it). */
  path?: readonly string[];
  /** The ids the workflow has, at every level (idsInUse); gets the new ones. */
  taken?: Set<string>;
  /** The nodes are moved, not copied: each keeps its id where it is free. */
  keepIds?: boolean;
  canLink?: CanLink;
}

/**
 * New nodes and links from a payload, with the top-left corner of what was
 * copied at `at`. Every node gets a fresh `<type>_<8 hex>` id (with the prefix
 * of the level), and what names it follows (utils/stepIds.ts). With
 * `withIncoming`, the links that came in from outside are made again where
 * `canLink` finds their source fits.
 */
export function instantiate(
  payload: ClipboardPayload,
  at: FlowPoint,
  { withIncoming = false, path = [], taken = new Set(), keepIds = false, canLink }: InstantiateOptions = {},
): Instantiated {
  const dx = at.x - payload.bbox.x;
  const dy = at.y - payload.bbox.y;
  const prefix = viewPrefix([...path]);
  const own = withOwnIds(structuredClone({ nodes: payload.nodes, edges: [] }), taken, { keep: keepIds, path });
  const idMap = new Map([...own.ids].map(([was, id]) => [was, `${prefix}${id}`]));
  const nodes = own.nodes.map(({ parentId, ...node }) => ({
    ...node,
    id: `${prefix}${node.id}`,
    position: [Math.round(node.position[0] + dx), Math.round(node.position[1] + dy)] as [number, number],
    ...(parentId ? { parentId: `${prefix}${parentId}` } : {}),
  }));
  const edges: WorkflowEdge[] = [];
  for (const edge of payload.edges) {
    const from = idMap.get(edge.from.node);
    const to = idMap.get(edge.to.node);
    if (!from || !to) continue;
    const ends = { from: { node: from, output: edge.from.output }, to: { node: to, input: edge.to.input } };
    edges.push({ id: linkId(ends.from, ends.to), ...ends, ...placeOf(edge) });
  }
  let unlinked = 0;
  if (withIncoming) {
    const byId = new Map(nodes.map(node => [node.id, node]));
    for (const edge of payload.incoming) {
      const target = byId.get(idMap.get(edge.to.node) ?? '');
      const ends = { from: { node: `${prefix}${edge.from.node}`, output: edge.from.output }, to: { node: target?.id ?? '', input: edge.to.input } };
      const link = { id: linkId(ends.from, ends.to), ...ends, ...placeOf(edge) };
      if (target && canLink?.(link, target, edge.fromType)) edges.push(link);
      else unlinked += 1;
    }
  }
  return { nodes, edges, idMap, unlinked };
}

/** The clipboard text of a payload. */
export function clipboardText(payload: ClipboardPayload): string {
  return JSON.stringify({ bionodulo: payload });
}

const isRect = (value: unknown): value is PlacementRect => {
  const rect = value as PlacementRect | null;
  return Boolean(rect) && [rect!.x, rect!.y, rect!.width, rect!.height].every(Number.isFinite);
};

// A copied node and link as serializeSelection writes them: what a paste reads of them.
const isNode = (value: unknown): value is WorkflowNode => {
  const node = value as WorkflowNode | null;
  return typeof node === 'object' && node !== null && typeof node.id === 'string' && typeof node.type === 'string'
    && Array.isArray(node.position) && node.position.length === 2 && node.position.every(Number.isFinite)
    && typeof node.params === 'object' && node.params !== null;
};

const isLink = (value: unknown): value is WorkflowEdge => {
  const link = value as WorkflowEdge | null;
  return Boolean(link) && typeof link!.from?.node === 'string' && typeof link!.from.output === 'string'
    && typeof link!.to?.node === 'string' && typeof link!.to.input === 'string';
};

const isIncomingLink = (value: unknown): value is IncomingLink => isLink(value)
  && ((value as IncomingLink).fromType === undefined || typeof (value as IncomingLink).fromType === 'string');

/** The payload in a clipboard text, or null for any other text. */
export function parseClipboardText(text: string | null | undefined): ClipboardPayload | null {
  if (!text || !text.startsWith('{')) return null;
  try {
    const payload = (JSON.parse(text) as { bionodulo?: Partial<ClipboardPayload> } | null)?.bionodulo;
    if (!payload || payload.v !== 1 || payload.kind !== CLIPBOARD_KIND) return null;
    if (!Array.isArray(payload.nodes) || !payload.nodes.length || !Array.isArray(payload.edges)) return null;
    // Nodes the paste cannot place are not a copy this editor made.
    if (!payload.nodes.every(isNode) || !isRect(payload.bbox)) return null;
    // A link, a link from outside or a cut's ports that is not one is left out rather than failing the paste.
    const { boundary: _boundary, cutFrom, ...rest } = payload;
    const boundary = parseCutBoundary(payload.boundary);
    return {
      ...rest,
      edges: payload.edges.filter(isLink),
      incoming: Array.isArray(payload.incoming) ? payload.incoming.filter(isIncomingLink) : [],
      ...(boundary ? { boundary } : {}),
      ...(typeof cutFrom === 'string' ? { cutFrom } : {}),
    } as ClipboardPayload;
  } catch {
    return null;
  }
}

// The last copy of this tab; whether the system clipboard may not hold it
// (the write was refused, or has not finished yet); and the last copy of this
// tab that did reach the system clipboard.
let lastCopy: string | null = null;
let systemMayLag = false;
let lastOnSystem: string | null = null;

function remember(text: string): void {
  lastCopy = text;
  try {
    sessionStorage.setItem(CLIPBOARD_STORAGE_KEY, text);
  } catch {
    // Storage may be full or off; the copy in memory still serves this page.
  }
}

function remembered(): ClipboardPayload | null {
  let text = lastCopy;
  if (text === null) {
    try {
      text = sessionStorage.getItem(CLIPBOARD_STORAGE_KEY);
    } catch {
      text = null;
    }
  }
  return parseClipboardText(text);
}

/**
 * Put a payload on the clipboard: on the one of the copy or cut event a key
 * press fired (no permission needed), otherwise through the asynchronous
 * clipboard API. This tab always keeps it as well.
 */
export function writeClipboard(payload: ClipboardPayload, event?: ClipboardEvent | null): void {
  const text = clipboardText(payload);
  remember(text);
  if (event?.clipboardData) {
    event.clipboardData.setData('text/plain', text);
    event.preventDefault();
    systemMayLag = false;
    lastOnSystem = text;
    return;
  }
  systemMayLag = true;
  if (typeof navigator === 'undefined' || !navigator.clipboard?.writeText) return;
  navigator.clipboard.writeText(text).then(() => {
    lastOnSystem = text;
    // A later copy may have been made while this one was being written.
    if (lastCopy === text) systemMayLag = false;
  }, () => { systemMayLag = true; });
}

/**
 * The payload a paste of `text`, read from the system clipboard, inserts. The
 * system clipboard holds the newest copy unless this tab's last copy did not
 * reach it: then a copy this tab put there before is older than this tab's
 * last copy, which is pasted instead; anything else on it was copied since
 * (in another tab, say) and wins.
 */
function newestPayload(text: string | null | undefined): ClipboardPayload | null {
  const system = parseClipboardText(text);
  if (!systemMayLag) return system;
  if (system && text !== lastOnSystem) return system;
  return remembered() ?? system;
}

export interface ClipboardRead {
  payload: ClipboardPayload | null;
  /** The clipboard holds files: they are the media paste's to upload. */
  hasFiles: boolean;
}

/**
 * What a paste would insert. The paste event a key press fired is read at
 * once (it can only be read while it is dispatched); otherwise the system
 * clipboard is asked, and this tab's last copy answers when the browser
 * refuses or the system clipboard may not have it yet.
 */
export async function readClipboard(event?: ClipboardEvent | null): Promise<ClipboardRead> {
  if (event?.clipboardData) {
    const data = event.clipboardData;
    const hasFiles = (data.files?.length ?? 0) > 0 || Array.from(data.items ?? []).some(item => item.kind === 'file');
    if (hasFiles) return { payload: null, hasFiles: true };
    return { payload: newestPayload(data.getData('text/plain')), hasFiles: false };
  }
  try {
    const text = await navigator.clipboard.readText();
    return { payload: newestPayload(text), hasFiles: false };
  } catch {
    return { payload: remembered(), hasFiles: false };
  }
}

/** Forget this tab's copy (tests). */
export function resetClipboardMirror(): void {
  lastCopy = null;
  systemMayLag = false;
  lastOnSystem = null;
  try {
    sessionStorage.removeItem(CLIPBOARD_STORAGE_KEY);
  } catch {
    // Nothing stored.
  }
}
