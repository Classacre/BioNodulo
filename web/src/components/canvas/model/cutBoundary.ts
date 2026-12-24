// A cut inside a subgraph takes away the ports of the subgraph node that led
// to or from the nodes it removes, and with them the links to those ports on
// the level that holds the subgraph node, which cannot be seen from inside.
// The cut keeps them with the copy, and Paste with links on the same level
// puts them back on the pasted nodes, as they were.
import type { WorkflowEdge, WorkflowNode } from '../../../types';
import { sameInput, sameLink } from '../../../utils/inputLinks';
import { getInnerWorkflow, normalizePort, resolveLevel, viewPrefix, writeLevelBack } from '../../../utils/subgraphView';

interface Graph { nodes: WorkflowNode[]; edges: WorkflowEdge[] }

/** A link to a port on the level that holds the subgraph node, with the type of the node at its other end. */
interface PortLink extends WorkflowEdge {
  otherType: string;
}

interface BoundaryPort {
  direction: 'input' | 'output';
  /** The port's entry in the subgraph node's list, and where in the list it was. */
  entry: Record<string, unknown>;
  index: number;
  /** The node inside (its id in the copy) and its slot. */
  node: string;
  slot: string;
  links: PortLink[];
}

/** What a cut inside a subgraph took away of the subgraph node: the level (its path) and the ports. */
export interface CutBoundary {
  path: string[];
  ports: BoundaryPort[];
}

const PORT_LISTS = { input: 'input_ports', output: 'output_ports' } as const;

const portEntries = (host: WorkflowNode, direction: 'input' | 'output'): unknown[] => {
  const raw = host.params?.[PORT_LISTS[direction]];
  return Array.isArray(raw) ? raw : [];
};

const linksToPort = (edges: readonly WorkflowEdge[], hostId: string, direction: 'input' | 'output', name: string) => edges.filter(edge => (
  direction === 'input' ? edge.to.node === hostId && edge.to.input === name : edge.from.node === hostId && edge.from.output === name
));

/** The ports a cut of `gone` (ids of the level on screen at `path`) takes away, or undefined when it takes none. */
export function boundaryOfCut(root: Graph, path: readonly string[], gone: ReadonlySet<string>): CutBoundary | undefined {
  if (!path.length) return undefined;
  const containing = resolveLevel(root.nodes, root.edges, path.slice(0, -1));
  const hostId = path[path.length - 1];
  const host = containing?.nodes.find(node => node.id === hostId);
  if (!containing || !host) return undefined;
  const prefix = viewPrefix([...path]);
  const typeOf = new Map(containing.nodes.map(node => [node.id, node.type]));
  const ports: BoundaryPort[] = [];
  for (const direction of ['input', 'output'] as const) {
    portEntries(host, direction).forEach((entry, index) => {
      const port = normalizePort(entry);
      if (!port || !gone.has(`${prefix}${port.innerNodeId}`)) return;
      const links = linksToPort(containing.edges, hostId, direction, port.name).map(link => ({
        ...link, otherType: typeOf.get(direction === 'input' ? link.from.node : link.to.node) ?? '',
      }));
      ports.push({ direction, entry: { ...(entry as Record<string, unknown>) }, index, node: port.innerNodeId, slot: port.innerSlot, links });
    });
  }
  return ports.length ? { path: [...path], ports } : undefined;
}

/**
 * The ports a cut took away put back on the pasted nodes (`idMap`: id in the
 * copy to the new id on screen) and the links to them on the level above,
 * when the paste is on the level the cut was made on. A port whose name is
 * taken, or whose slot something else feeds now, stays away, and so does a
 * link whose other end is gone or is no longer of its type, or whose input
 * another link feeds. An input that `gathers` values takes a port or a link
 * beside the ones it has. `missing` counts the recorded links on the level above,
 * into the copy and out of it, that were not made again: every link of a port
 * that stays away, and each link of a restored port that does.
 */
export function restoreBoundary(
  root: Graph, path: readonly string[], boundary: CutBoundary | undefined, idMap: ReadonlyMap<string, string>,
  gathers: (node: WorkflowNode | undefined, input: string) => boolean = () => false,
): Graph & { missing: number } {
  const ports = boundary?.ports ?? [];
  let missing = 0;
  const sameLevel = Boolean(boundary) && path.length > 0 && boundary!.path.join('\u0000') === path.join('\u0000');
  const containing = sameLevel ? resolveLevel(root.nodes, root.edges, path.slice(0, -1)) : null;
  const hostId = path[path.length - 1];
  const host = containing?.nodes.find(node => node.id === hostId && node.type === 'subgraph');
  if (!containing || !host) return { ...root, missing: ports.reduce((sum, port) => sum + port.links.length, 0) };
  const prefix = viewPrefix([...path]);
  const inner = getInnerWorkflow(host);
  const typeOf = new Map(containing.nodes.map(node => [node.id, node.type]));
  const lists = { input: [...portEntries(host, 'input')], output: [...portEntries(host, 'output')] };
  let levelEdges = containing.edges;
  let restored = false;
  for (const port of ports) {
    const pasted = idMap.get(port.node)?.slice(prefix.length);
    const name = normalizePort(port.entry)?.name;
    const list = lists[port.direction];
    const taken = list.some(entry => normalizePort(entry)?.name === name);
    const fed = port.direction === 'input' && !gathers(inner?.nodes.find(node => node.id === pasted), port.slot)
      && inner?.edges.some(edge => edge.to.node === pasted && edge.to.input === port.slot);
    if (!pasted || !name || taken || fed) {
      missing += port.links.length;
      continue;
    }
    const { inner_node_id: _node, inner_slot: _slot, ...entry } = port.entry;
    list.splice(Math.min(port.index, list.length), 0, { ...entry, innerNodeId: pasted, innerSlot: port.slot });
    restored = true;
    for (const { otherType, ...link } of port.links) {
      const input = port.direction === 'input';
      const atPort = input ? link.to.node === hostId && link.to.input === name : link.from.node === hostId && link.from.output === name;
      const several = gathers(containing.nodes.find(node => node.id === link.to.node), link.to.input);
      const inputTaken = levelEdges.some(edge => (several ? sameLink : sameInput)(edge, link));
      if (atPort && typeOf.get(input ? link.from.node : link.to.node) === otherType && !inputTaken) levelEdges = [...levelEdges, link];
      else missing += 1;
    }
  }
  if (!restored) return { ...root, missing };
  const nextHost: WorkflowNode = { ...host, params: { ...host.params, input_ports: lists.input, output_ports: lists.output } };
  const levelNodes = containing.nodes.map(node => (node.id === hostId ? nextHost : node));
  return { ...writeLevelBack(root.nodes, root.edges, path.slice(0, -1), levelNodes, levelEdges), missing };
}

const isRecord = (value: unknown): value is Record<string, unknown> => Boolean(value) && typeof value === 'object' && !Array.isArray(value);
const isLink = (value: unknown): value is PortLink => isRecord(value) && isRecord(value.from) && isRecord(value.to)
  && typeof value.id === 'string' && typeof value.otherType === 'string'
  && typeof value.from.node === 'string' && typeof value.from.output === 'string'
  && typeof value.to.node === 'string' && typeof value.to.input === 'string';
const isPort = (value: unknown): value is BoundaryPort => isRecord(value)
  && (value.direction === 'input' || value.direction === 'output') && isRecord(value.entry) && normalizePort(value.entry) !== null
  && typeof value.index === 'number' && typeof value.node === 'string' && typeof value.slot === 'string'
  && Array.isArray(value.links) && value.links.every(isLink);

/** The boundary a clipboard text carries, or undefined when it carries none or one that is not one. */
export function parseCutBoundary(value: unknown): CutBoundary | undefined {
  if (!isRecord(value) || !Array.isArray(value.path) || !value.path.every(id => typeof id === 'string')) return undefined;
  if (!Array.isArray(value.ports) || !value.ports.length || !value.ports.every(isPort)) return undefined;
  return { path: value.path as string[], ports: value.ports as BoundaryPort[] };
}
