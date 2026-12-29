// Several links into one input: which inputs take them, and in what order.
//
// An input made to gather values keeps every link; any other input keeps one.
// The engine hands a gathering input its values in the order of the workflow's
// link list. The list alone cannot keep that order everywhere: a shared
// session stores links by id, and a pasted or restored link comes in at the
// end. So each link carries its place among the links into its input (`order`)
// and the list is put in that order wherever a workflow enters a tab
// (normalizeWorkflow), an edit is folded back (subgraphView.writeLevelBack)
// and a room is read (collab/yjsDoc).
//
// This file imports types only: utils/subgraphView.ts is built on it.
import type { InputSpec, NodeMetadata, WorkflowEdge, WorkflowNode } from '../types';

/** What a step says of one of its inputs that a person can see. */
export function inputSpec(meta: NodeMetadata | null | undefined, input: string): InputSpec | undefined {
  const types = meta?.input_types;
  return types?.required?.[input] ?? types?.optional?.[input];
}

/** The engine's rule (list_input_ports in bionodulo/execution/engine/inputs.py; both read tests/fixtures/gathering_inputs.json). */
export function gathersLinks(spec: InputSpec | undefined): boolean {
  return spec !== undefined && (spec.multiple === true || String(spec.type ?? '').toUpperCase().includes('LIST'));
}

/** Whether an input of a node keeps several links. A subgraph's port hands on one value; a panel and an unknown type have no `meta`. */
export function inputGathers(node: WorkflowNode | undefined, meta: NodeMetadata | null | undefined, input: string): boolean {
  if (!node || !meta || node.type === 'subgraph' || node.type === 'reroute') return false;
  return gathersLinks(inputSpec(meta, input));
}

export const sameInput = (a: WorkflowEdge, b: WorkflowEdge) => a.to.node === b.to.node && a.to.input === b.to.input;

/** Whether two links run between the same ports. */
export const sameLink = (a: WorkflowEdge, b: WorkflowEdge) => sameInput(a, b)
  && a.from.node === b.from.node && a.from.output === b.from.output;

/** Whether a link has a place of its own. */
export const hasPlace = (edge: WorkflowEdge): edge is WorkflowEdge & { order: number } => Number.isFinite(edge.order);

/** Where in the list the links of each input with two or more of them stand. */
export function linksPerInput(edges: readonly WorkflowEdge[]): number[][] {
  const places = new Map<string, number[]>();
  let several = false;
  edges.forEach((edge, index) => {
    const to = edge?.to;
    if (!to) return;
    const input = `${to.node}\u0000${to.input}`;
    const known = places.get(input);
    if (known) {
      known.push(index);
      several = true;
    } else places.set(input, [index]);
  });
  return several ? [...places.values()].filter(indexes => indexes.length > 1) : [];
}

/**
 * The list with the links into each input in their order. A link without a
 * place comes behind the links before it in the list: nearly every stored
 * file has one link into a gathering input, without a place, and a second one
 * drawn has to come after it. Links with the same place (drawn by two people
 * at once) stand by id. The links of an input keep the positions they have in
 * the list, and the same array comes back when nothing changes.
 */
export function inLinkOrder(edges: WorkflowEdge[]): WorkflowEdge[] {
  let ordered = edges;
  for (const indexes of linksPerInput(edges)) {
    let highest = -1;
    const links = indexes.map(index => {
      const edge = edges[index];
      const placed = hasPlace(edge) ? edge : { ...edge, order: highest + 1 };
      highest = Math.max(highest, placed.order);
      return placed;
    });
    links.sort((a, b) => a.order - b.order || (a.id < b.id ? -1 : 1));
    links.forEach((link, position) => {
      const index = indexes[position];
      if (ordered[index] === link) return;
      if (ordered === edges) ordered = edges.slice();
      ordered[index] = link;
    });
  }
  return ordered;
}

/**
 * The list with `made` behind the links its input has already. The first link
 * gets a place too: two people who draw the first one at once then agree.
 */
export function joinInput(edges: readonly WorkflowEdge[], made: WorkflowEdge): WorkflowEdge[] {
  const { order: _elsewhere, ...link } = made;
  const joined = inLinkOrder([...edges, link]);
  if (joined[edges.length] === link) joined[edges.length] = { ...link, order: 0 };
  return joined;
}
