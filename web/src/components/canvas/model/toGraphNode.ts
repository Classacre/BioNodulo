// A workflow node resolved for drawing: what BioNode paints (GraphNode) and the
// data type of every handle a link can attach to. Both come out of one pass over
// the node's metadata, so the ports a node shows and the types the link checks
// and edge colours use cannot disagree.
import type { NodeMetadata, ObjectInfo, WorkflowNode } from '../../../types';
import type { GraphNode } from '../canvasModel';
import { connectedImplicitPorts } from '../../../utils/canvasImplicitPorts';
import { nodeColor } from '../../../utils/nodeColor';
import { getVisibleInputSpecs } from '../../../utils/nodeInputVisibility';
import {
  NODE_HEADER_H, NODE_NOTE_WIDTH, NODE_WIDTH, isInlineFileValueSpec, isInteractiveWidgetSpec,
} from '../../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../../utils/nodeOutputs';
import { IO_INPUTS_TYPE, getSubgraphPorts } from '../../../utils/subgraphView';
import { isFlagOn } from './nodeFlags';

/** The `${nodeId}:${port}` keys of every input and output that has an edge. */
export interface ConnectedPorts {
  inputs: ReadonlySet<string>;
  outputs: ReadonlySet<string>;
}

/** Name to data type of every handle a link can end on (inputs) or start from (outputs). */
export interface PortTypes {
  inputs: ReadonlyMap<string, string>;
  outputs: ReadonlyMap<string, string>;
}

export interface NodeModel {
  graph: GraphNode;
  ports: PortTypes;
}

export interface GraphNodeOptions {
  objectInfo: ObjectInfo;
  defaultShape: string;
  /** Every widget parameter shows an input dot (the "all parameter inputs" setting). */
  allParamInputs: boolean;
  /** Title of a node that has neither a title nor a known type. */
  fallbackTitle: string;
}

export const NO_PORTS: PortTypes = { inputs: new Map(), outputs: new Map() };

// Stable empty array so nodes with no promoted params keep a value-stable
// `promotedInputs` (a fresh `[]` each build would defeat the BioNode memo).
const EMPTY_PROMOTED: string[] = [];

/** The catalogue entry of a node, else the metadata saved with it. */
export function nodeMeta(wn: WorkflowNode, objectInfo: ObjectInfo): NodeMetadata | null {
  return wn.type ? (objectInfo[wn.type] || wn.node_info || null) : (wn.node_info || null);
}

/**
 * The ports of a subgraph boundary panel: the inputs panel only has outputs
 * (wires leave it towards the inner nodes), the outputs panel only inputs.
 */
export function ioPanelPorts(wn: WorkflowNode): PortTypes {
  const ports = Array.isArray(wn.params?.ports) ? wn.params.ports as { name: string; type: string }[] : [];
  const types = new Map(ports.map(port => [port.name, port.type]));
  return wn.type === IO_INPUTS_TYPE ? { inputs: new Map(), outputs: types } : { inputs: types, outputs: new Map() };
}

export function toGraphNode(wn: WorkflowNode, connected: ConnectedPorts, options: GraphNodeOptions): NodeModel {
  const { inputs: connectedIn, outputs: connectedOut } = connected;
  const meta = nodeMeta(wn, options.objectInfo);
  const params = wn.params || {};
  const collapsed = wn.ui?.collapsed ?? false;
  const isNote = meta?.id === 'note';
  const isReroute = meta?.id === 'reroute';
  const visualOnly = meta?.visual_only ?? isNote;
  const nodeWidth = isNote
    ? (wn.ui?.width ?? NODE_NOTE_WIDTH)
    : (isReroute ? 20 : (wn.ui?.width ?? NODE_WIDTH));
  // Height: 0 means "auto" — React Flow measures the rendered DOM and sizes the
  // node to its content (header + ports + widgets). Only reroute (fixed dot),
  // collapsed (header only), and user-resized nodes carry an explicit height.
  let nodeHeight: number;
  if (isReroute) nodeHeight = 20;
  else if (collapsed) nodeHeight = NODE_HEADER_H;
  else nodeHeight = wn.ui?.height ?? 0;

  const visibleInputs = getVisibleInputSpecs(meta, params);
  const visibleEntries = [...Object.entries(visibleInputs.required), ...Object.entries(visibleInputs.optional)];
  const outputs = meta ? resolveNodeOutputs(meta, params) : [];
  const implicitPorts = connectedImplicitPorts(wn, connectedIn, connectedOut, meta);
  // Subgraph nodes: the visible handles are derived from params.input_ports /
  // params.output_ports (the engine contract), NOT from the stored node_info —
  // params stay authoritative as boundary edits add/remove ports.
  const isSubgraph = wn.type === 'subgraph';
  const subgraphInputs = isSubgraph ? getSubgraphPorts(wn, 'input_ports') : null;
  const subgraphOutputs = isSubgraph ? getSubgraphPorts(wn, 'output_ports') : null;

  // A saved/imported edge is authoritative even when its scalar input has no
  // editor-only promotion flag (for example an AI-created String -> Write File).
  // Derive its handle without mutating the workflow's persisted UI preferences.
  const promotableInputs = Object.entries({ ...visibleInputs.required, ...visibleInputs.optional })
    .filter(([, spec]) => isInteractiveWidgetSpec(spec))
    .map(([key]) => key);
  const connectedWidgetInputs = promotableInputs.filter(key => connectedIn.has(`${wn.id}:${key}`));
  const storedPromotedInputs = wn.ui?.promotedInputs ?? EMPTY_PROMOTED;
  const promotedInputs = options.allParamInputs
    ? promotableInputs
    : connectedWidgetInputs.length
      ? [...new Set([...storedPromotedInputs, ...connectedWidgetInputs])]
      : storedPromotedInputs;

  // Every handle a link may attach to. Parameters are included: a promoted
  // widget's input dot is a handle named after the parameter.
  const inputTypes = new Map<string, string>();
  const outputTypes = new Map<string, string>();
  if (meta) {
    for (const [name, spec] of visibleEntries) inputTypes.set(name, spec.type || '');
    for (const port of implicitPorts.inputs) inputTypes.set(port.name, port.type);
    for (const output of outputs) outputTypes.set(output.name, output.type);
  }
  for (const port of subgraphInputs ?? []) inputTypes.set(port.name, port.type);
  for (const port of subgraphOutputs ?? []) outputTypes.set(port.name, port.type);
  if (isSubgraph) for (const port of implicitPorts.outputs) outputTypes.set(port.name, port.type);

  const graph: GraphNode = {
    id: wn.id,
    type: wn.type,
    category: meta?.category || 'Utility',
    width: nodeWidth,
    height: nodeHeight,
    // Ports are data-flow inputs only — interactive scalar params render as
    // on-node widgets instead (see NodeWidgets), so exclude them here to avoid
    // showing the same param as both a port and a widget.
    inputs: subgraphInputs ? subgraphInputs.map(p => ({
      name: p.name, type: p.type, connected: connectedIn.has(`${wn.id}:${p.name}`),
    })) : (meta && !visualOnly) ? visibleEntries.filter(([name, spec]) =>
      !isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, name, spec)
    ).map(([name, spec]) => ({
      name, type: spec.type || 'STRING', connected: connectedIn.has(`${wn.id}:${name}`),
    })) : [],
    outputs: subgraphOutputs ? subgraphOutputs.map(p => ({
      name: p.name, type: p.type, connected: connectedOut.has(`${wn.id}:${p.name}`),
    })) : (meta && !visualOnly) ? outputs.map(output => ({
      name: output.name, type: output.type,
      connected: connectedOut.has(`${wn.id}:${output.name}`),
    })) : [],
    params,
    headerInputs: implicitPorts.inputs.filter(port => !(collapsed && promotedInputs.includes(port.name))
      && !visibleInputs.required[port.name] && !visibleInputs.optional[port.name]),
    headerOutputs: implicitPorts.outputs.filter(port => !subgraphOutputs?.some(output => output.name === port.name)),
    promotedInputs,
    meta,
    color: wn.ui?.color || nodeColor(meta),
    muted: isFlagOn(wn, 'muted'),
    bypassed: isFlagOn(wn, 'bypassed'),
    collapsed,
    pinned: wn.ui?.pinned || false,
    shape: wn.ui?.shape || (isNote ? 'card' : (options.defaultShape as GraphNode['shape'])),
    title: wn.ui?.title || meta?.display_name || wn.type || options.fallbackTitle,
    visualOnly,
    isSubgraph,
  };
  return { graph, ports: { inputs: inputTypes, outputs: outputTypes } };
}
