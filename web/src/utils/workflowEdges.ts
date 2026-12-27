// Edge sanitising applied at the workflow state boundary. The helpers hand
// back what they were given when there is nothing to fix, so an edit that leaves
// the edges alone keeps their identity and every memo keyed on them holds.
import type { Workflow, WorkflowEdge, WorkflowNode } from '../types';
import { logError } from '../state/logging';

/**
 * Drop edges the canvas cannot draw.
 *
 * An edge is `{ from: {node, output}, to: {node, input} }`. Anything else --
 * a `{source, target}` pair from an importer, an edge left behind by a deleted
 * node -- used to reach the renderer and throw on `edge.from.node`, which
 * unmounts the whole editor and leaves a blank page. One malformed edge should
 * cost that edge, not the workflow.
 */
export function usableEdges(wf: Partial<Pick<Workflow, 'edges' | 'nodes' | 'name' | 'id'>>): Workflow['edges'] {
  if (!Array.isArray(wf.edges)) return [];
  const nodeIds = new Set((Array.isArray(wf.nodes) ? wf.nodes : []).map(n => n?.id));
  const kept = wf.edges.filter(edge => {
    const from = edge?.from;
    const to = edge?.to;
    if (!from || !to || typeof from.node !== 'string' || typeof to.node !== 'string') return false;
    return nodeIds.has(from.node) && nodeIds.has(to.node);
  });
  if (kept.length === wf.edges.length) return wf.edges;
  logError(
    'workflow.edges.dropped',
    new Error(`Dropped ${wf.edges.length - kept.length} unusable edge(s) from "${wf.name || wf.id}"`),
  );
  return kept;
}

const given = (value: unknown) => value !== undefined && value !== null && value !== '';

/**
 * The flat names of the two ends, in the engine's own order and lists
 * (`_SOURCE_KEYS` and the rest in workflow/graph.py).
 */
const FLAT_KEYS = [
  'source', 'from_node', 'source_node', 'fromNode',
  'target', 'to_node', 'target_node', 'toNode',
  'source_output', 'from_output', 'output', 'fromOutput', 'source_port',
  'target_input', 'to_input', 'input', 'toInput', 'target_port',
] as const;

/**
 * A link in one of the flat forms the engine reads too, in the form of the
 * editor. The names and their order are the engine's (edge_ref in
 * workflow/graph.py): `source`, `from_node`, `source_node` and `fromNode` for
 * the node a link starts at, and so on; `from` and `to` may be plain ids. A
 * link of which a part is missing comes back as it is.
 *
 * A link that already has the editor's form keeps it, and loses the flat names
 * beside it: a file made by a script can carry both, naming other steps in the
 * second, and then the engine would read the saved file the other way round.
 * Only the names of the ends go; `id`, `order` and anything else stay.
 */
function nestedLink(edge: WorkflowEdge): WorkflowEdge {
  if ([edge?.from?.node, edge?.from?.output, edge?.to?.node, edge?.to?.input].every(given)) {
    const named = (edge ?? {}) as unknown as Record<string, unknown>;
    if (!FLAT_KEYS.some(key => key in named)) return edge;
    const once = { ...named };
    for (const key of FLAT_KEYS) delete once[key];
    return once as unknown as WorkflowEdge;
  }
  const held = (edge ?? {}) as unknown as Record<string, unknown>;
  const end = (side: 'from' | 'to', flat: 'source' | 'target', Port: 'Output' | 'Input') => {
    const port = Port.toLowerCase();
    const nested = held[side] as Record<string, unknown> | null | undefined;
    const node = [held[flat], held[`${side}_node`], held[`${flat}_node`], held[`${side}Node`], nested?.node ?? nested].find(given);
    const name = [
      held[`${flat}_${port}`], held[`${side}_${port}`], held[port], held[side + Port], held[`${flat}_port`], nested?.[port],
    ].find(given);
    return given(node) && given(name) ? { node: String(node), [port]: String(name) } : undefined;
  };
  const from = end('from', 'source', 'Output');
  const to = end('to', 'target', 'Input');
  return from && to
    ? { ...(typeof held.id === 'string' && { id: held.id }), from, to } as unknown as WorkflowEdge : edge;
}

type Level = Pick<Workflow, 'nodes' | 'edges'>;

/**
 * The links of a subgraph whose two nodes are there. Ids are compared as text:
 * the engine reads them so, and a subgraph whose nodes have numbers for ids
 * works.
 */
function joinedInside({ nodes, edges }: Level): WorkflowEdge[] {
  const ids = new Set(nodes.map(node => String(node?.id)));
  const joins = (end: { node?: unknown } | undefined) => end?.node !== undefined && ids.has(String(end.node));
  return edges.filter(edge => joins(edge?.from) && joins(edge?.to));
}

/** One level with its links read and only those `usable` keeps, the subgraphs in it too; the same object when nothing changed. */
function readLevel<T extends Level>(held: T, usable: (level: T) => WorkflowEdge[]): { workflow: T; dropped: number } {
  const nodes = Array.isArray(held.nodes) ? held.nodes : [];
  const links = Array.isArray(held.edges) ? held.edges.map(nestedLink) : [];
  const edges = usable({ ...held, nodes, edges: links });
  let dropped = links.length - edges.length;
  let changed = dropped > 0 || links.some((link, index) => link !== held.edges[index]);
  const read = nodes.map((node): WorkflowNode => {
    const inner = node?.type === 'subgraph' ? node.params?.workflow as Level | undefined : undefined;
    if (!Array.isArray(inner?.nodes)) return node;
    const inside = readLevel(inner, joinedInside);
    dropped += inside.dropped;
    if (inside.workflow === inner) return node;
    changed = true;
    return { ...node, params: { ...node.params, workflow: inside.workflow } };
  });
  return { workflow: changed ? { ...held, nodes: read, edges } : held, dropped };
}

/**
 * A workflow that comes from outside as the editor can use it: links in a flat
 * form in the editor's own, at every level, those it cannot use left out, and
 * how many those were; the same object when there was nothing to do. Only for
 * what is being opened, where the person is told: an edit, a stored tab or a
 * live room would lose such a link without a word.
 */
export function withReadableLinks(workflow: Workflow): { workflow: Workflow; dropped: number } {
  return readLevel(workflow, usableEdges);
}

/** The workflow inside a subgraph as the engine reads it: its links as above, at every level below too, for a look at it that says nothing. */
export function withReadableLinksInside<T extends Level>(inner: T): T {
  return readLevel(inner, joinedInside).workflow;
}

let edgeIdSeq = 0;

/**
 * Assign an id to every edge that lacks one.
 *
 * Edge ids key the React list, the Yjs collab doc, and delete/reconnect
 * operations. Templates and imports can carry id-less edges; those rendered
 * fine locally, but `workflowToDoc` silently skipped them, so loading the
 * official Biopython template inside a collab session lost its four preview
 * links and the run then failed validation with "missing required input
 * 'file'". Normalize at the state boundary so no entry path can reintroduce
 * an id-less edge.
 */
export function withEdgeIds(edges: Workflow['edges']): Workflow['edges'] {
  if (edges.every(edge => edge.id)) return edges;
  const taken = new Set(edges.map(e => e.id).filter(Boolean));
  return edges.map(edge => {
    if (edge.id) return edge;
    let id = '';
    do {
      edgeIdSeq += 1;
      id = `e_auto_${edgeIdSeq}`;
    } while (taken.has(id));
    taken.add(id);
    return { ...edge, id };
  });
}
