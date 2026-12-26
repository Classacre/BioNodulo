// Convert-to-subgraph and unpack helpers.
//
// A "subgraph" in BioNodulo is just a regular node whose type is `subgraph`
// and whose `params.workflow` carries the embedded Workflow JSON. Its visible
// input/output ports are computed from the edges that crossed the selection
// boundary at conversion time, so the parent graph can keep connecting to
// the subgraph the same way it connected to the loose nodes before.
//
// Both actions can be made inside a subgraph. Its own ports lead to steps of
// the level that is edited, so they are led on: to a port of the new node, or
// back to the step the port of the unpacked node led to.
//
// The canvas loads this file with the first of the two actions.

import { isFlagOn, withFlag } from '../components/canvas/model/nodeFlags';
import type { WorkflowEdge, WorkflowNode } from '../types';
import { isDrawingOnly } from './drawingOnly';
import { idFromPlace, idKey, linkId, renameFolders, renameListed, stepListKey, type Level } from './stepIds';
import {
  getInnerWorkflow, getSubgraphPorts, resolveLevel, withHostPorts, writeLevelBack, type SubgraphPortView as SubgraphPort,
} from './subgraphView';

const PORT_DELIM = '__';

/** The ports of the subgraph whose level is edited; none at the root. */
export interface HostPorts {
  inputPorts: SubgraphPort[];
  outputPorts: SubgraphPort[];
  /** The names of the input ports that get a value. */
  fed?: ReadonlySet<string>;
}

const NO_PORTS: HostPorts = { inputPorts: [], outputPorts: [] };

type Gathers = (nodeId: string, input: string) => boolean;

interface InferredSlot {
  type: string;
}

function findOutputType(node: WorkflowNode | undefined, slotName: string): string {
  if (!node) return '*';
  const outputs = (node.node_info?.return_types ?? []) as unknown as string[];
  const names = (node.node_info?.return_names ?? []) as unknown as string[];
  const idx = names.indexOf(slotName);
  return outputs[idx] ?? '*';
}

function findInputType(node: WorkflowNode | undefined, slotName: string): string {
  if (!node) return '*';
  const required = (node.node_info?.input_types?.required ?? {}) as Record<string, InferredSlot>;
  const optional = (node.node_info?.input_types?.optional ?? {}) as Record<string, InferredSlot>;
  const spec = required[slotName] ?? optional[slotName];
  return (spec && typeof spec === 'object' && 'type' in spec ? String((spec as InferredSlot).type) : '*');
}

function uniquePortName(base: string, used: Set<string>): string {
  if (!used.has(base)) {
    used.add(base);
    return base;
  }
  let n = 2;
  while (used.has(`${base}_${n}`)) n += 1;
  const final = `${base}_${n}`;
  used.add(final);
  return final;
}

const SUBGRAPH_INPUT_PREFIX = `in${PORT_DELIM}`;
const SUBGRAPH_OUTPUT_PREFIX = `out${PORT_DELIM}`;

// ---------------------------------------------------------------------------
// Convert-to-subgraph / unpack (canvas context-menu actions).
//
// These follow the ENGINE contract (bionodulo/execution/executor.py): the
// subgraph node carries params.workflow (inner nodes + INTERNAL edges only),
// params.input_ports / params.output_ports entries of
// { name, innerNodeId, innerSlot } named in__<innerNodeId>__<innerSlot> /
// out__<innerNodeId>__<innerSlot>, and a synthesized node_info so the parent
// canvas renders handles for the ports. Boundary wiring lives ONLY in the
// port entries — the inner workflow never contains boundary edges.

export interface ConvertResult extends Level, HostPorts {
  subgraphId: string;
}

function synthesizeSubgraphNodeInfo(
  name: string,
  inputPorts: SubgraphPort[],
  outputPorts: SubgraphPort[],
): WorkflowNode['node_info'] {
  const inputTypesRequired: Record<string, [string, Record<string, unknown>]> = {};
  for (const port of inputPorts) {
    inputTypesRequired[port.name] = [port.type, { description: `${port.innerNodeId}.${port.innerSlot}` }];
  }
  return {
    id: 'subgraph',
    display_name: name,
    category: 'Subgraph',
    input_types: { required: inputTypesRequired as never },
    return_types: outputPorts.map(p => p.type) as never,
    return_names: outputPorts.map(p => p.name) as never,
  } as WorkflowNode['node_info'];
}

/** The middle of the places of some nodes: where the subgraph node made of them goes. */
function middleOf(nodes: readonly WorkflowNode[]): [number, number] {
  const mean = (axis: 0 | 1) => Math.round(nodes.reduce((sum, node) => sum + node.position[axis], 0) / Math.max(1, nodes.length));
  return [mean(0), mean(1)];
}

/** `node` with `id` added to the steps its setting lists when it lists one of `moved`, which are in the group `id` now. */
function alsoListing(node: WorkflowNode, moved: ReadonlySet<string>, id: string): WorkflowNode {
  const key = stepListKey(node);
  const value = key && node.params[key];
  const listed = Array.isArray(value) ? value.map(String) : String(value ?? '').split(',').map(item => item.trim());
  if (!key || !listed.some(item => moved.has(item))) return node;
  return { ...node, params: { ...node.params, [key]: Array.isArray(value) ? [...value, id] : `${value}, ${id}` } };
}

/**
 * Replace `selectedIds` (>= 2 nodes) in ONE level of a workflow with a single
 * 'subgraph' node. Boundary edges become port entries: one input port per
 * unique outside-source -> inside-target-slot pair, one output port per
 * unique inside-source-slot -> outside-target pair; the boundary edges are
 * retargeted onto the new node's handles.
 *
 * `held` are the ports of the subgraph this level is in. One that leads to a
 * selected node gets a port of the new node to lead to. The engine lets a port
 * of the level go before its links, and of several ports into one input that
 * takes ONE value the last; so there the port that was a port stands last, and
 * at an input that `gathers` values it stands first, as its value did.
 *
 * A Retry step that stays outside and lists a selected node lists the new node
 * as well: that is the step it can try again. The name of the node inside stays
 * in the list, so unpacking gives the list back as it was.
 */
export function convertSelectionToSubgraph(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
  selectedIds: string[],
  name: string,
  held: HostPorts = NO_PORTS,
  gathers: Gathers = () => false,
): ConvertResult | null {
  const selected = new Set(selectedIds);
  const selectedNodes = nodes.filter(n => selected.has(n.id));
  if (selectedNodes.length < 2) return null;

  const inputPorts: SubgraphPort[] = [];
  const outputPorts: SubgraphPort[] = [];
  const usedNames = new Set<string>();
  // Dedupe: one port per unique outside source -> inside target slot pair.
  const seenInputs = new Set<string>();
  const seenOutputs = new Set<string>();
  const inEdgePort = new Map<string, string>(); // edge id -> port name
  const outEdgePort = new Map<string, string>();

  for (const edge of edges) {
    const fromSelected = selected.has(edge.from.node);
    const toSelected = selected.has(edge.to.node);
    if (fromSelected === toSelected) continue;
    if (!fromSelected) {
      const dedupeKey = `${edge.from.node}:${edge.from.output}->${edge.to.node}:${edge.to.input}`;
      if (seenInputs.has(dedupeKey)) continue;
      seenInputs.add(dedupeKey);
      const innerNode = nodes.find(n => n.id === edge.to.node);
      const portName = uniquePortName(`${SUBGRAPH_INPUT_PREFIX}${edge.to.node}${PORT_DELIM}${edge.to.input}`, usedNames);
      inputPorts.push({
        name: portName,
        type: findInputType(innerNode, edge.to.input),
        innerNodeId: edge.to.node,
        innerSlot: edge.to.input,
      });
      inEdgePort.set(edge.id, portName);
    } else {
      const dedupeKey = `${edge.from.node}:${edge.from.output}->${edge.to.node}:${edge.to.input}`;
      if (seenOutputs.has(dedupeKey)) continue;
      seenOutputs.add(dedupeKey);
      const innerNode = nodes.find(n => n.id === edge.from.node);
      const portName = uniquePortName(`${SUBGRAPH_OUTPUT_PREFIX}${edge.from.node}${PORT_DELIM}${edge.from.output}`, usedNames);
      outputPorts.push({
        name: portName,
        type: findOutputType(innerNode, edge.from.output),
        innerNodeId: edge.from.node,
        innerSlot: edge.from.output,
      });
      outEdgePort.set(edge.id, portName);
    }
  }

  const subgraphId = `subgraph_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
  const leading: SubgraphPort[] = [];
  const heldInputs = held.inputPorts.map(port => {
    if (!selected.has(port.innerNodeId)) return port;
    const portName = uniquePortName(`${SUBGRAPH_INPUT_PREFIX}${port.innerNodeId}${PORT_DELIM}${port.innerSlot}`, usedNames);
    (gathers(port.innerNodeId, port.innerSlot) ? leading : inputPorts).push({ ...port, name: portName });
    return { ...port, innerNodeId: subgraphId, innerSlot: portName };
  });
  inputPorts.unshift(...leading);
  const heldOutputs = held.outputPorts.map(port => {
    if (!selected.has(port.innerNodeId)) return port;
    const portName = uniquePortName(`${SUBGRAPH_OUTPUT_PREFIX}${port.innerNodeId}${PORT_DELIM}${port.innerSlot}`, usedNames);
    outputPorts.push({ ...port, name: portName });
    return { ...port, innerNodeId: subgraphId, innerSlot: portName };
  });

  // Taken out of one frame together, the nodes leave their subgraph in it.
  const frame = selectedNodes[0].parentId;
  const inFrame = frame && !selected.has(frame) && selectedNodes.every(n => n.parentId === frame);
  const subgraphNode: WorkflowNode = {
    id: subgraphId,
    type: 'subgraph',
    position: middleOf(selectedNodes),
    params: {
      workflow: {
        version: '2.0',
        app: 'bionodulo',
        name,
        description: '',
        nodes: selectedNodes.map(n => ({ ...n })),
        edges: edges
          .filter(e => selected.has(e.from.node) && selected.has(e.to.node))
          .map(e => ({ ...e })),
        outputs: {},
      },
      input_ports: inputPorts,
      output_ports: outputPorts,
    } as unknown as Record<string, unknown>,
    node_info: synthesizeSubgraphNodeInfo(name, inputPorts, outputPorts),
    ui: { title: name, color: '#6366f1', shape: 'card' },
    ...(inFrame ? { parentId: frame } : {}),
  };

  const nextNodes = nodes.filter(n => !selected.has(n.id)).map(n => alsoListing(n, selected, subgraphId)).concat(subgraphNode);
  const nextEdges = edges.flatMap<WorkflowEdge>(edge => {
    const fromSelected = selected.has(edge.from.node);
    const toSelected = selected.has(edge.to.node);
    if (fromSelected && toSelected) return [];
    if (!fromSelected && toSelected) {
      const portName = inEdgePort.get(edge.id);
      if (!portName) return [];
      return [{ ...edge, to: { node: subgraphId, input: portName } }];
    }
    if (fromSelected && !toSelected) {
      const portName = outEdgePort.get(edge.id);
      if (!portName) return [];
      return [{ ...edge, from: { node: subgraphId, output: portName } }];
    }
    return [edge];
  });

  return { nodes: nextNodes, edges: nextEdges, inputPorts: heldInputs, outputPorts: heldOutputs, subgraphId };
}

export interface UnpackResult extends Level, HostPorts {
  /** Links inside that were left out: a port fed the same input, and the run used its value. */
  droppedLinks: number;
  /** Links on this level that led to a port with no step behind it, or came from the subgraph's own folder. */
  lostLinks: number;
  /** The nodes that came out: the id each had inside to the one it has now. */
  ids: Map<string, string>;
}

/** `node` without `id`, the subgraph that is gone, among the steps its setting lists; `steps` came out of it. */
function listingUnpacked(node: WorkflowNode, id: string, steps: readonly string[]): WorkflowNode {
  const key = stepListKey(node);
  const value = key && node.params[key];
  const listed = Array.isArray(value) ? value.map(item => String(item).trim()) : String(value ?? '').split(',').map(item => item.trim());
  if (!key || !listed.includes(id)) return node;
  // Beside the steps inside that it stood for, it goes; chosen by its own name, it meant every one of them.
  const instead = listed.some(item => item !== id && steps.includes(item)) ? [] : steps;
  const next = Array.isArray(value)
    ? value.flatMap((item, index) => (listed[index] === id ? instead : [item]))
    : String(value).split(',')
      .flatMap(item => (item.trim() === id ? instead.map((step, index) => (index ? ` ${step}` : item.replace(id, () => step))) : [item]))
      .join(',');
  return { ...node, params: { ...node.params, [key]: next } };
}

/**
 * Inverse of convertSelectionToSubgraph: dissolve one subgraph node back into
 * its inner nodes/edges. Boundary edges are re-pointed at the inner slots the
 * port entries referenced, and so are the ports of the subgraph this level is
 * in (`held`); edges to ports without a mapping are dropped and counted in
 * `lostLinks`.
 *
 * The nodes come out around the place of the subgraph node: where they were
 * when it has not moved, and beside the steps of its original when it is a copy.
 * They keep their ids. Where a node of this level has the id of one that
 * comes out (a file can hold copies of a subgraph made when its nodes kept
 * their ids in every copy), that one gets another, and its links, the frame it
 * holds and the settings that list it follow. The steps of a muted or bypassed
 * subgraph come out muted or bypassed, and a value set on the subgraph node for
 * a port that nothing feeds goes to the step behind the port.
 *
 * An inner slot keeps the order its values had in the run: those of the ports
 * first, in the order of the ports, then those of the links inside. The places
 * (`order`) of these links were given in two different lists, so they go, and
 * inLinkOrder numbers the links as they stand here.
 *
 * A stored subgraph can hold both a port and a link inside into the same input
 * that takes ONE value. The run used the port's value, so the inner link is
 * left out and counted in `droppedLinks`: unpacking then runs on the same
 * value as the subgraph did. `gathers` says whether an inner input takes
 * several values; without it every inner link is kept, which is what the
 * editor did before, so a caller that cannot tell loses nothing. The same goes
 * for a link here into a port of the subgraph node that a port of `held` feeds
 * as well. Where that port leads on to an input with a link inside, both stay:
 * its value goes before the link here as it did there.
 */
export function unpackSubgraph(
  nodes: WorkflowNode[],
  edges: WorkflowEdge[],
  subgraphId: string,
  gathers: Gathers = () => true,
  held: HostPorts = NO_PORTS,
): UnpackResult | null {
  const host = nodes.find(n => n.id === subgraphId);
  if (!host || host.type !== 'subgraph') return null;
  const inner = getInnerWorkflow(host);
  if (!inner) return null;

  const others = nodes.filter(n => n.id !== subgraphId);
  const taken = new Set(others.map(n => idKey(n.id)));
  // First the ones that keep theirs, so that no new id takes one of them.
  const mustChange = inner.nodes.filter(n => taken.has(idKey(n.id)));
  const ids = new Map(inner.nodes.map(n => [n.id, n.id]));
  for (const n of inner.nodes) taken.add(idKey(n.id));
  for (const n of mustChange) {
    let id = idFromPlace(n.type, `${subgraphId}.${n.id}`);
    while (taken.has(idKey(id))) id += '_2';
    taken.add(idKey(id));
    ids.set(n.id, id);
  }
  const nameOf = (id: string) => ids.get(id) ?? id;

  /** The step and slot behind each port of the subgraph, by the port's name. */
  const behind = (side: 'input_ports' | 'output_ports') => new Map(getSubgraphPorts(host, side)
    .filter(port => port.innerSlot && ids.has(port.innerNodeId))
    .map(port => [port.name, { node: nameOf(port.innerNodeId), slot: port.innerSlot }]));
  const inMap = behind('input_ports');
  const outMap = behind('output_ports');
  const leadOn = (ports: SubgraphPort[], map: typeof inMap) => ports.map(port => {
    if (port.innerNodeId !== subgraphId) return port;
    // A port with no step behind it goes when the level is written back, and its links with it.
    const to = map.get(port.innerSlot);
    return to ? { ...port, innerNodeId: to.node, innerSlot: to.slot } : port;
  });

  const nextEdges: WorkflowEdge[] = [];
  let lostLinks = 0;
  for (const edge of edges) {
    if (edge.to.node === subgraphId) {
      // The others are re-pointed below, port by port.
      if (!inMap.has(edge.to.input)) lostLinks += 1;
      continue;
    }
    if (edge.from.node === subgraphId) {
      const source = outMap.get(edge.from.output);
      if (source) nextEdges.push({ ...edge, from: { node: source.node, output: source.slot } });
      else lostLinks += 1;
      continue;
    }
    nextEdges.push(edge);
  }
  const withoutPlace = ({ order: _place, ...edge }: WorkflowEdge): WorkflowEdge => edge;
  const slotKey = (nodeId: string, slot: string) => `${nodeId}\u0000${slot}`;
  const outranked = new Set(held.inputPorts.filter(port => port.innerNodeId === subgraphId && held.fed?.has(port.name)).map(port => port.innerSlot));
  const fedByPort = new Set<string>();
  let droppedLinks = 0;
  for (const [name, { node, slot }] of inMap) {
    for (const edge of edges) {
      if (edge.to.node !== subgraphId || edge.to.input !== name || edge.from.node === subgraphId) continue;
      if (outranked.has(name)) {
        droppedLinks += 1;
        continue;
      }
      nextEdges.push({ ...withoutPlace(edge), to: { node, input: slot } });
      fedByPort.add(slotKey(node, slot));
    }
  }
  const linkIds = new Set(nextEdges.map(edge => edge.id));
  for (const edge of inner.edges) {
    const from = { ...edge.from, node: nameOf(edge.from.node) };
    const to = { ...edge.to, node: nameOf(edge.to.node) };
    const alsoFed = fedByPort.has(slotKey(to.node, to.input));
    if (alsoFed && !gathers(edge.to.node, edge.to.input)) {
      droppedLinks += 1;
      continue;
    }
    let id = edge.id;
    if (linkIds.has(id)) id = linkId(from, to);
    while (linkIds.has(id)) id += '_2';
    linkIds.add(id);
    nextEdges.push({ ...(alsoFed ? withoutPlace(edge) : edge), id, from, to });
  }

  // Of the ports into one input the last with a value counts, and any link goes before a value.
  const valueSet = new Map<string, Record<string, unknown>>();
  for (const { name, innerNodeId, innerSlot } of getSubgraphPorts(host, 'input_ports')) {
    const value = host.params[name];
    const fed = edges.some(edge => edge.to.node === subgraphId && edge.to.input === name)
      || held.inputPorts.some(port => port.innerNodeId === subgraphId && port.innerSlot === name);
    if (value !== undefined && !fed) valueSet.set(innerNodeId, { ...valueSet.get(innerNodeId), [innerSlot]: value });
  }
  const flagged = (['muted', 'bypassed'] as const).filter(flag => isFlagOn(host, flag));
  const middle = middleOf(inner.nodes);
  const shift = [host.position[0] - middle[0], host.position[1] - middle[1]];
  const steps = inner.nodes.filter(n => !isDrawingOnly(n)).map(n => nameOf(n.id));
  const moved = shift.some(Boolean);
  const framesIn = (level: WorkflowNode[]) => new Set(level.filter(n => n.type === 'group').map(n => n.id));
  const own = framesIn(inner.nodes);
  const outside = framesIn(others);
  const out = inner.nodes.map(({ parentId, ...n }) => {
    // A frame that comes out as well holds what it held inside. Of the frames
    // here, a node goes back into the one it was in, or, when the subgraph node
    // went elsewhere since or it was in none, into the one the subgraph node is in.
    const frame = [
      parentId && own.has(parentId) ? nameOf(parentId) : undefined,
      moved ? undefined : parentId,
      n.type === 'group' ? undefined : host.parentId,
    ].find((id, place) => id && (place === 0 || outside.has(id)));
    const step = isDrawingOnly(n) ? n : flagged.reduce<WorkflowNode>((flagless, flag) => withFlag(flagless, flag, true), renameListed(n, ids));
    const set = valueSet.get(n.id);
    return {
      ...step,
      ...(set ? { params: { ...step.params, ...set } } : {}),
      id: nameOf(n.id),
      position: [n.position[0] + shift[0], n.position[1] + shift[1]] as [number, number],
      ...(frame ? { parentId: frame } : {}),
    };
  });
  return {
    nodes: [...others.map(n => listingUnpacked(n, subgraphId, steps)), ...out],
    edges: nextEdges,
    inputPorts: leadOn(held.inputPorts, inMap),
    outputPorts: leadOn(held.outputPorts, outMap),
    droppedLinks,
    lostLinks,
    ids,
  };
}

const folderOf = (path: readonly string[], ...ids: string[]) => [...path, ...ids].join('/');

/** The document with the edited level in it. `folders` leads from the folder a moved step had in a run to the one it has now, for the settings that name it so. */
function writeBack(root: Level, path: string[], level: Level & HostPorts, folders: ReadonlyMap<string, string>): Level {
  const led = withHostPorts(root.nodes, root.edges, path, level.inputPorts, level.outputPorts);
  const { nodes, edges } = writeLevelBack(led.nodes, led.edges, path, level.nodes, level.edges);
  return { nodes: renameFolders(nodes, folders), edges };
}

/** convertSelectionToSubgraph on the level at `path` of a whole workflow. */
export function groupSteps(root: Level, path: string[], selectedIds: string[], name: string, gathers?: Gathers): (Level & { subgraphId: string }) | null {
  const level = resolveLevel(root.nodes, root.edges, path);
  const made = level && convertSelectionToSubgraph(level.nodes, level.edges, selectedIds, name, level, gathers);
  if (!made) return null;
  const folders = new Map(selectedIds.map(id => [folderOf(path, id), folderOf(path, made.subgraphId, id)]));
  return { ...writeBack(root, path, made, folders), subgraphId: made.subgraphId };
}

/** The input ports of the subgraph at `path` that get a value: from a link on the level it is on, or through the ports of that level. */
function fedPorts(root: Level, path: string[]): Set<string> {
  const around = path.slice(0, -1);
  const level = path.length ? resolveLevel(root.nodes, root.edges, around) : null;
  if (!level) return new Set();
  const id = path[path.length - 1];
  const above = fedPorts(root, around);
  return new Set([
    ...level.edges.filter(edge => edge.to.node === id).map(edge => edge.to.input),
    ...level.inputPorts.filter(port => port.innerNodeId === id && above.has(port.name)).map(port => port.innerSlot),
  ]);
}

/** unpackSubgraph on the level at `path` of a whole workflow. */
export function unpackSteps(
  root: Level, path: string[], subgraphId: string, gathers?: Gathers,
): (Level & Pick<UnpackResult, 'droppedLinks' | 'lostLinks'>) | null {
  const level = resolveLevel(root.nodes, root.edges, path);
  const out = level && unpackSubgraph(level.nodes, level.edges, subgraphId, gathers, { ...level, fed: fedPorts(root, path) });
  if (!out) return null;
  const folders = new Map([...out.ids].map(([was, id]) => [folderOf(path, subgraphId, was), folderOf(path, id)]));
  return { ...writeBack(root, path, out, folders), droppedLinks: out.droppedLinks, lostLinks: out.lostLinks };
}
