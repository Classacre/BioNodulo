// Edge sanitising applied at the workflow state boundary. Both helpers hand
// back the input array when there is nothing to fix, so an edit that leaves
// the edges alone keeps their identity and every memo keyed on them holds.
import type { Workflow } from '../types';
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
