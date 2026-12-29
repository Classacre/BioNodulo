// A workflow node resolved for drawing: what BioNode paints (GraphNode) and the
// data type of every handle a link can attach to. Both come out of one pass over
// the node's metadata, so the ports a node shows and the types the link checks
// and edge colours use cannot disagree.
import type { NodeMetadata, ObjectInfo, WorkflowEdge, WorkflowNode } from '../../../types';
import type { GraphNode } from '../canvasModel';
import { connectedImplicitPorts } from '../../../utils/canvasImplicitPorts';
import { gathersLinks } from '../../../utils/inputLinks';
import { nodeColor } from '../../../utils/nodeColor';
import { getVisibleInputSpecs } from '../../../utils/nodeInputVisibility';
import {
  NODE_HEADER_H, NODE_NOTE_WIDTH, NODE_WIDTH, isInlineFileValueSpec, isInteractiveWidgetSpec,
} from '../../../utils/nodeLayout';
import { resolveNodeOutputs } from '../../../utils/nodeOutputs';
import { partitionParams, type ParamDensity, type ParamsExpanded } from '../../../utils/paramVisibility';
import { IO_INPUTS_TYPE, getSubgraphPorts, subgraphPortLabels } from '../../../utils/subgraphView';
import { parseColor } from '../../../utils/typeColors';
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
  /** Title of a node that has neither a title nor a known type. */
  fallbackTitle: string;
  /** Which parameters a node shows ("Parameters on nodes"). */
  paramDensity: ParamDensity;
}

export const NO_PORTS: PortTypes = { inputs: new Map(), outputs: new Map() };

// Stable empty array so nodes with no linked parameter keep a value-stable
// `linkedParams` (a fresh `[]` each build would defeat the BioNode memo).
const NONE_LINKED: string[] = [];

/** A stored ui.paramsExpanded, if it is one the editor writes. */
function expansionOf(wn: WorkflowNode): ParamsExpanded | undefined {
  const value = wn.ui?.paramsExpanded;
  return value === 'more' || value === 'all' ? value : undefined;
}

/** The parameters the user keeps on the node whatever their value (ui.shownParams). */
export function keptParams(wn: WorkflowNode): string[] {
  const kept = wn.ui?.shownParams;
  return Array.isArray(kept) ? kept.filter((key): key is string => typeof key === 'string') : [];
}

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
  const subgraphInputLabels = isSubgraph ? subgraphPortLabels(wn, 'input_ports', options.objectInfo) : null;
  const subgraphOutputLabels = isSubgraph ? subgraphPortLabels(wn, 'output_ports', options.objectInfo) : null;

  // Every parameter drawn as a field has a connection point, so a link into
  // one needs nothing stored on the node; `ui.promotedInputs`, which older
  // editors wrote to show those points, is ignored. A linked parameter shows
  // "linked" instead of its field.
  const linked = isReroute ? [] : visibleEntries
    .filter(([key, spec]) => (isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, key, spec))
      && connectedIn.has(`${wn.id}:${key}`))
    .map(([key]) => key);
  const linkedParams = linked.length ? linked : NONE_LINKED;
  const paramLayers = meta && !visualOnly && !isReroute
    ? partitionParams(meta, params, linkedParams, options.paramDensity, keptParams(wn))
    : undefined;

  // Every handle a link may attach to. Parameters are included: a
  // parameter's connection point is a handle named after the parameter.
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
  // A reroute takes any link; its output type follows what it is fed (followReroutes).
  if (isReroute) inputTypes.set('input', 'ANY');

  const graph: GraphNode = {
    id: wn.id,
    type: wn.type,
    category: meta?.category || 'Utility',
    width: nodeWidth,
    height: nodeHeight,
    // Ports are data-flow inputs only — interactive scalar params render as
    // on-node widgets instead (see NodeWidgets), so exclude them here to avoid
    // showing the same param as both a port and a widget.
    // A reroute's one input takes any link (its catalogue entry calls it a STRING).
    inputs: isReroute ? [{ name: 'input', type: 'ANY', connected: connectedIn.has(`${wn.id}:input`) }]
      : subgraphInputs ? subgraphInputs.map(p => ({
      name: p.name, type: p.type, connected: connectedIn.has(`${wn.id}:${p.name}`), label: subgraphInputLabels?.get(p.name),
    })) : (meta && !visualOnly) ? visibleEntries.filter(([name, spec]) =>
      !isInteractiveWidgetSpec(spec) || isInlineFileValueSpec(meta, name, spec)
    ).map(([name, spec]) => ({
      name, type: spec.type || 'STRING', connected: connectedIn.has(`${wn.id}:${name}`), gathers: gathersLinks(spec),
    })) : [],
    outputs: subgraphOutputs ? subgraphOutputs.map(p => ({
      name: p.name, type: p.type, connected: connectedOut.has(`${wn.id}:${p.name}`), label: subgraphOutputLabels?.get(p.name),
    })) : (meta && !visualOnly) ? outputs.map(output => ({
      name: output.name, type: output.type,
      connected: connectedOut.has(`${wn.id}:${output.name}`),
    })) : [],
    params,
    headerInputs: implicitPorts.inputs.filter(port => !visibleInputs.required[port.name] && !visibleInputs.optional[port.name]),
    headerOutputs: implicitPorts.outputs.filter(port => !subgraphOutputs?.some(output => output.name === port.name)),
    linkedParams,
    paramLayers,
    paramsExpanded: expansionOf(wn),
    paramDensity: options.paramDensity,
    meta,
    // A colour that cannot be read is drawn as the category's, so the header has a background its title is chosen for.
    color: wn.ui?.color && parseColor(wn.ui.color) ? wn.ui.color : nodeColor(meta),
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

/**
 * A reroute passes on what it is fed, so its output has the type of the link
 * into it, followed through chains of reroutes: a link keeps its colour across
 * them. `outTypes` (`${nodeId}:${output}` to type) is updated in place.
 */
export function followReroutes(
  outTypes: Map<string, string>,
  edges: readonly WorkflowEdge[],
  reroutes: ReadonlySet<string>,
): void {
  const feeds = edges.filter(edge => reroutes.has(edge.to.node) && outTypes.has(`${edge.to.node}:output`));
  // Each pass carries a type one reroute further down a chain.
  for (let pass = 0; pass <= reroutes.size; pass += 1) {
    let changed = false;
    for (const edge of feeds) {
      const type = outTypes.get(`${edge.from.node}:${edge.from.output}`);
      const key = `${edge.to.node}:output`;
      if (type && outTypes.get(key) !== type) {
        outTypes.set(key, type);
        changed = true;
      }
    }
    if (!changed) return;
  }
}
