// Which port a link should go to when it is dropped on a node rather than on
// one of its ports, and where to put a node made for a dangling link so the
// link arrives level with the port it goes to.
import type { FlowPoint } from '../../components/canvas/canvasModel';
import type { NodeMetadata, WorkflowEdge, WorkflowNode } from '../../types';
import { defaultsFor } from '../../utils';
import { getVisibleInputSpecs } from '../../utils/nodeInputVisibility';
import { NODE_HEADER_H, NODE_PIN_H, isInlineFileValueSpec, isInteractiveWidgetSpec } from '../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../utils/nodeOutputs';
import { joinInput, sameInput } from '../../utils/inputLinks';
import { getSubgraphPorts } from '../../utils/subgraphView';
import { typesCompatible } from '../../utils/typeCompat';
import { createNodeFromMeta } from './createNode';
import { newNodeSize } from './placement';

/** Inputs take a link from an output; outputs give one to an input. */
export type PortDirection = 'input' | 'output';

export interface NodePort {
  name: string;
  type: string;
  /** Its row among the node's port rows, from 0; null for a parameter drawn as a field. */
  row: number | null;
}

/**
 * The ports of a node in the order the canvas draws them. Inputs: the link
 * inputs (the required ones first, each group in declaration order), then the
 * parameters drawn as fields, which take a link through their connection point
 * (the field then shows "linked"); a choice from a list is left out, as a link
 * rarely means to set one. Outputs: as the node resolves them for its parameters.
 */
export function nodePorts(meta: NodeMetadata | null | undefined, params: Record<string, unknown>, direction: PortDirection): NodePort[] {
  if (!meta || meta.visual_only || meta.id === 'note') return [];
  if (direction === 'output') {
    return resolveNodeOutputs(meta, params).map((output, row) => ({ name: output.name, type: output.type, row }));
  }
  const visible = getVisibleInputSpecs(meta, params);
  const entries = [...Object.entries(visible.required), ...Object.entries(visible.optional)];
  const isLink = ([name, spec]: (typeof entries)[number]) => !isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, name, spec);
  const links = entries.filter(isLink).map(([name, spec], row) => ({ name, type: spec.type || 'STRING', row }));
  const fields = entries
    .filter(entry => !isLink(entry) && !(Array.isArray(entry[1].options) && entry[1].options.length > 0))
    .map(([name, spec]) => ({ name, type: spec.type || '', row: null }));
  return [...links, ...fields];
}

/** The ports of a node already on the canvas; a subgraph node's come from its port list. */
export function portsOfNode(node: WorkflowNode, meta: NodeMetadata | null, direction: PortDirection): NodePort[] {
  if (node.type === 'subgraph') {
    return getSubgraphPorts(node, direction === 'input' ? 'input_ports' : 'output_ports')
      .map((port, row) => ({ name: port.name, type: port.type, row }));
  }
  return nodePorts(meta, node.params ?? {}, direction);
}

/**
 * The first port a link of `dataType` fits, skipping the `taken` ones. A link
 * from an output looks for an input that accepts its type; a link from an
 * input looks for an output its type accepts.
 */
export function choosePort(ports: readonly NodePort[], direction: PortDirection, dataType: string, taken?: ReadonlySet<string>): NodePort | null {
  return ports.find(port => !taken?.has(port.name) && (
    direction === 'input' ? typesCompatible(dataType, port.type) : typesCompatible(port.type, dataType)
  )) ?? null;
}

export function pickPort(
  meta: NodeMetadata,
  params: Record<string, unknown>,
  direction: PortDirection,
  dataType: string,
  taken?: ReadonlySet<string>,
): NodePort | null {
  return choosePort(nodePorts(meta, params, direction), direction, dataType, taken);
}

/** How far below the node's top edge a port's dot sits (rows start under the header, after 2 px of padding). */
export function portOffsetY(port: NodePort): number {
  return port.row === null ? NODE_HEADER_H / 2 : NODE_HEADER_H + 2 + port.row * NODE_PIN_H + NODE_PIN_H / 2;
}

/** A link being drawn from a port that was let go of in empty canvas. */
export interface DanglingLink {
  nodeId: string;
  handleId: string;
  /** The kind of port the link starts at: 'source' is an output. */
  handleType: 'source' | 'target';
  dataType: string;
}

export interface NodeForLink {
  node: WorkflowNode;
  /** The level's edges with the link added; the same array when there is no link. */
  edges: WorkflowEdge[];
  /** The port the link went to, or null. */
  port: NodePort | null;
  /** The link, or null. */
  link: WorkflowEdge | null;
}

/**
 * A node made at `pointer` for Quick Add. With a dangling link, the node is
 * placed so the port the link goes to sits at the pointer, and the link is
 * added; an input already holding a link gives it up, as when a link is
 * dropped on the port itself, unless it `gathers` values: then the new link
 * comes behind the ones it has. `prefix` names the level on screen (empty at
 * the workflow's root): ids at a subgraph level carry it.
 */
export function nodeForLink(
  meta: NodeMetadata,
  pointer: FlowPoint,
  link: DanglingLink | undefined,
  level: { prefix: string; edges: WorkflowEdge[]; gathers?: boolean },
): NodeForLink {
  const direction: PortDirection = link?.handleType === 'target' ? 'output' : 'input';
  const params = defaultsFor(meta);
  const port = link ? pickPort(meta, params, direction, link.dataType) : null;
  let position = pointer;
  if (port) {
    const { width } = newNodeSize({ id: '', type: meta.id, position: [0, 0], params }, meta);
    position = { x: direction === 'input' ? pointer.x : pointer.x - width, y: pointer.y - portOffsetY(port) };
  }
  const made = createNodeFromMeta(meta, { position });
  const node = level.prefix ? { ...made, id: `${level.prefix}${made.id}` } : made;
  if (!link || !port) return { node, edges: level.edges, port: null, link: null };
  const edge: WorkflowEdge = direction === 'input'
    ? { id: `${level.prefix}e_${node.id.slice(level.prefix.length)}_${port.name}`, from: { node: link.nodeId, output: link.handleId }, to: { node: node.id, input: port.name } }
    : { id: `${level.prefix}e_${node.id.slice(level.prefix.length)}_${port.name}`, from: { node: node.id, output: port.name }, to: { node: link.nodeId, input: link.handleId } };
  const edges = level.gathers ? joinInput(level.edges, edge) : [...level.edges.filter(existing => !sameInput(existing, edge)), edge];
  return { node, edges, port, link: edge };
}
