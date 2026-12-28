// One field for one thing. A step offers each input under one name; the name an
// input had before is no field any more and stands in the catalogue as an older
// one (older_inputs). A saved workflow may still hold a value or a link under
// it: when the workflow opens, and whenever content with such a name comes in,
// it goes to the input the step has today, so that the person sees what the run
// uses and what they choose there is what counts, the default too.
//
// The rule is the engine's (bionodulo/core/older_inputs.py), and
// tests/fixtures/older_inputs.json holds both to it: the older value counts
// where today's input is empty or at its default, else today's stays. Where a
// workflow said two things the person is told once, because after that it holds
// one. Loaded with the first catalogue; until then no step shows its fields.

import { logError } from '../../state/logging';
import type { InputSpec, NodeMetadata, ObjectInfo, OlderInput, WorkflowEdge, WorkflowNode } from '../../types';
import { setOlderInputs } from './openWorkflow';

interface Graph {
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
}

/** An input that a workflow gave two values: the one that counts and the other. Undefined stands for what a link brings. */
export interface TwoValues {
  node: WorkflowNode;
  input: string;
  counts: unknown;
  other: unknown;
}

const isEmpty = (value: unknown) => value === undefined || value === null || value === ''
  || (Array.isArray(value) && value.length === 0);
const isBlank = (value: unknown) => isEmpty(value) || (typeof value === 'string' && !value.trim());
/** A choice may be stored as a number or as its text; no value is no setting. */
const isSame = (value: unknown, other: unknown) => other !== undefined && other !== null && String(value) === String(other);

const port = (node: string, input: string) => `${node}\u0000${input}`;

export function specOf(meta: NodeMetadata, input: string): InputSpec | undefined {
  return meta.input_types?.required?.[input] ?? meta.input_types?.optional?.[input];
}

/** A value as today's input takes it: in its words, and in a list or out of one. */
function asTodays(older: OlderInput, spec: InputSpec | undefined, value: unknown): unknown {
  const word = older.words?.find(([was]) => was === value);
  if (word) return word[1];
  if (spec?.multiple === true) return Array.isArray(value) ? value : [value];
  return Array.isArray(value) && value.length === 1 ? value[0] : value;
}

/** Nodes by id; an id two nodes have is left out, because a link to it could mean either. */
function byId(nodes: readonly WorkflowNode[]): Map<string, WorkflowNode> {
  const found = new Map<string, WorkflowNode>();
  const twice = new Set<string>();
  for (const node of nodes) {
    if (!node || typeof node.id !== 'string') continue;
    if (found.has(node.id)) twice.add(node.id);
    found.set(node.id, node);
  }
  for (const id of twice) found.delete(id);
  return found;
}

/** The ports of a subgraph that lead to an older name lead to today's, where nothing else fills it. */
function portsOf(node: WorkflowNode, inner: Graph, olderOf: (node: WorkflowNode) => NodeMetadata | null, fed: Set<string>): unknown {
  const given = node.params?.input_ports;
  if (!Array.isArray(given)) return given;
  const nodes = byId(inner.nodes);
  const linked = new Set(inner.edges.map(edge => port(edge?.to?.node, edge?.to?.input)));
  const read = given.map(entry => {
    const { innerNodeId, inner_node_id, innerSlot, inner_slot } = (entry ?? {}) as Record<string, unknown>;
    return { id: String(innerNodeId ?? inner_node_id), slot: String(innerSlot ?? inner_slot), key: innerSlot == null ? 'inner_slot' : 'innerSlot' };
  });
  for (const { id, slot } of read) fed.add(port(id, slot));
  let changed = false;
  const ports = given.map((entry, index) => {
    const { id, slot, key } = read[index];
    const target = nodes.get(id);
    const meta = target ? olderOf(target) : null;
    const now = meta?.older_inputs?.[slot]?.now;
    if (!target || !meta || now === undefined || linked.has(port(id, now)) || fed.has(port(id, now))) return entry;
    const held = target.params?.[now];
    if (!isBlank(held) && !isSame(held, specOf(meta, now)?.default)) return entry;
    fed.delete(port(id, slot));
    fed.add(port(id, now));
    changed = true;
    return { ...(entry as object), [key]: now };
  });
  return changed ? ports : given;
}

/**
 * `graph` with what it holds under older names of inputs under the names the
 * inputs have, at every level of subgraphs; the same object when it holds
 * nothing there. `tell` hears of each input that had two values. `fed` are the
 * inputs that a port of the subgraph around the graph fills.
 */
export function underTodaysNames<T extends Graph>(
  graph: T, objectInfo: ObjectInfo, tell: (told: TwoValues) => void = () => {}, fed: ReadonlySet<string> = new Set(),
): T {
  if (!Array.isArray(graph.nodes) || !Array.isArray(graph.edges)) return graph;
  const olderOf = (node: WorkflowNode) => {
    const meta = objectInfo[node.type];
    return meta?.older_inputs ? meta : null;
  };
  // Asked of every edit: most workflows hold no such step.
  if (!graph.nodes.some(node => node && (node.type === 'subgraph' || olderOf(node)))) return graph;
  const known = byId(graph.nodes);
  const linked = new Set(graph.edges.map(edge => port(edge?.to?.node, edge?.to?.input)));
  // Where the links into an older name go; null when today's input has a value of its own.
  const moved = new Map<string, string | null>();
  let changed = false;

  const settled = (node: WorkflowNode, meta: NodeMetadata): WorkflowNode => {
    const params = { ...node.params };
    const names = new Map<string, string>();
    const filled = (input: string) => linked.has(port(node.id, input)) || fed.has(port(node.id, input));
    for (const [name, older] of Object.entries(meta.older_inputs ?? {})) {
      const { now } = older;
      const spec = specOf(meta, now);
      const link = linked.has(port(node.id, name));
      const held = params[name];
      const value = isEmpty(held) || isSame(held, older.default) ? undefined : asTodays(older, spec, held);
      if (!link && isEmpty(value)) continue;
      delete params[name];
      names.set(name, now);
      const beside = params[now];
      const atDefault = isBlank(beside) || isSame(beside, spec?.default);
      const counts = !filled(now) && (older.always === true || atDefault);
      if (link) {
        moved.set(port(node.id, name), counts ? now : null);
        if (counts) linked.add(port(node.id, now));
        if (!counts || !atDefault) tell({ node, input: now, counts: counts || filled(now) ? undefined : beside, other: counts ? beside : undefined });
      } else {
        if (counts) params[now] = value;
        if (filled(now)) tell({ node, input: now, counts: undefined, other: value });
        else if (!isBlank(beside) && !isSame(value, beside)) {
          tell({ node, input: now, counts: counts ? value : beside, other: counts ? beside : value });
        }
      }
    }
    if (names.size === 0) return node;
    changed = true;
    const shown = node.ui?.shownParams;
    return {
      ...node, params,
      ...(Array.isArray(shown) && shown.some(name => names.has(name))
        ? { ui: { ...node.ui, shownParams: [...new Set(shown.map(name => names.get(name) ?? name))] } } : {}),
    };
  };

  const nodes = graph.nodes.map(node => {
    if (!node) return node;
    if (node.type === 'subgraph') {
      const inner = node.params?.workflow as Graph | undefined;
      if (!inner || !Array.isArray(inner.nodes) || !Array.isArray(inner.edges)) return node;
      const into = new Set<string>();
      const ports = portsOf(node, inner, olderOf, into);
      const workflow = underTodaysNames(inner, objectInfo, tell, into);
      if (workflow === inner && ports === node.params?.input_ports) return node;
      changed = true;
      return { ...node, params: { ...node.params, workflow, ...(ports === undefined ? {} : { input_ports: ports }) } };
    }
    const meta = known.get(node.id) === node ? olderOf(node) : null;
    return meta ? settled(node, meta) : node;
  });
  if (!changed) return graph;
  const edges = moved.size === 0 ? graph.edges : graph.edges.flatMap(edge => {
    const now = edge?.to ? moved.get(port(edge.to.node, edge.to.input)) : undefined;
    if (now === undefined) return [edge];
    return now === null ? [] : [{ ...edge, to: { ...edge.to, input: now } }];
  });
  return { ...graph, nodes, edges };
}

let catalogue: ObjectInfo = {};
let known: () => void = () => {};
/** Settled once the first catalogue has told the older names. */
export const olderInputsKnown = new Promise<void>(resolve => { known = resolve; });

/** What a run was sent, under the names an open tab holds it by, to compare the two: nobody is told of two values. */
export function withTodaysNames<T extends Graph>(graph: T): T {
  return underTodaysNames(graph, catalogue);
}

/** Takes the older names from the catalogue; `again` brings the workflows that are open already up to date. */
export function learnOlderInputs(objectInfo: ObjectInfo, again: () => void): void {
  setOlderInputs(workflow => {
    const told: TwoValues[] = [];
    const settled = underTodaysNames(workflow, objectInfo, two => told.push(two));
    if (told.length) {
      import('./olderInputsNotice').then(unit => unit.tellOfTwoValues(settled.id, settled.name, told, objectInfo))
        .catch((error: unknown) => logError('workflow.olderInputs', error));
    }
    return settled;
  });
  again();
  catalogue = objectInfo;
  known();
}
