// What a version of a workflow holds, read into the shape a tab holds, and
// what differs between it and the workflow as it is now.

import type { NodeMetadata, ObjectInfo, Workflow, WorkflowEdge, WorkflowNode } from '../../types';
import { valuesFromUnknownRecord } from '../../utils';
import { paramLabel } from '../../utils/paramLabels';
import { withReadableLinks } from '../../utils/workflowEdges';
import { nodeTitleOf } from '../issues/graphChecks';
import { editedUi } from '../workflow/documents';
import { framesFromLegacyGroups } from '../workflow/legacyGroups';
import { normalizeWorkflow, type OpenWorkflow } from '../workflow/openWorkflow';
import { stableJson } from '../../utils/stableJson';

/**
 * `workflow` with the steps, the links, the frames and the workflow parameters
 * of a version: what a restore makes of it. Its name, its description and its
 * comments stay. `held` is a workflow document, or the maps of a shared
 * session's room, where an older editor may have kept frames as groups.
 * `dropped` counts the links the editor cannot use, which are left out.
 */
export function withVersion(workflow: OpenWorkflow, held: Record<string, unknown>): { workflow: OpenWorkflow; dropped: number } {
  const meta = held.meta as { parameters?: unknown } | undefined;
  const parameters = held.parameters ?? meta?.parameters;
  const { nodes, edges } = framesFromLegacyGroups({
    ...held,
    nodes: valuesFromUnknownRecord<WorkflowNode>(held.nodes),
    edges: valuesFromUnknownRecord<WorkflowEdge>(held.edges),
  });
  const { workflow: next, dropped } = withReadableLinks({
    ...workflow, nodes, edges, ...(Array.isArray(parameters) ? { parameters } : {}),
  });
  return { workflow: normalizeWorkflow(next), dropped };
}

export interface DifferentNode { id: string; title: string }
/**
 * A node in both. `title` is its title in the version, `titleNow` its title
 * now when that is another one, and `settings` names what is set differently,
 * in the words the node's fields have.
 */
export interface ChangedNode extends DifferentNode { titleNow?: string; settings: string[] }

export interface VersionDifference {
  /** Only in the workflow as it is now, only in the version, and in both but not the same. */
  added: DifferentNode[];
  removed: DifferentNode[];
  changed: ChangedNode[];
  /** Links by the nodes they join. */
  addedLinks: string[];
  removedLinks: string[];
  /** Workflow parameters that differ, by name. */
  parameters: string[];
  /** How many nodes are the same but for their place. */
  moved: number;
}

/** The words for what is no input of a node: its title, its type, whether it runs, what a subgraph holds, how it looks. */
export interface DifferenceWords { title: string; type: string; muted: string; inside: string; look: string }

const PLACE = new Set(['position', 'parentId']);

function differing(a: Record<string, unknown>, b: Record<string, unknown>): string[] {
  return [...new Set([...Object.keys(a), ...Object.keys(b)])].filter(key => stableJson(a[key]) !== stableJson(b[key]));
}

/** What is set differently in a node, null when nothing is; its place is no setting. */
function settingsChanged(before: WorkflowNode, after: WorkflowNode, meta: NodeMetadata | null, words: DifferenceWords): string[] | null {
  const { params: paramsBefore, ui: uiBefore, node_info: _infoBefore, ...restBefore } = before;
  const { params: paramsAfter, ui: uiAfter, node_info: _infoAfter, ...restAfter } = after;
  const inputs = { ...meta?.input_types?.required, ...meta?.input_types?.optional };
  const names = differing(paramsBefore ?? {}, paramsAfter ?? {})
    .map(key => (key === 'workflow' && before.type === 'subgraph' ? words.inside : paramLabel(key, inputs[key])));
  for (const key of differing(editedUi(uiBefore) ?? {}, editedUi(uiAfter) ?? {})) {
    names.push(key === 'title' ? words.title : key === 'muted' || key === 'bypassed' ? words.muted : words.look);
  }
  for (const key of differing(restBefore, restAfter)) {
    if (!PLACE.has(key)) names.push(key === 'type' ? words.type : words.look);
  }
  return names.length > 0 ? [...new Set(names)] : null;
}

const linkKey = ({ from, to }: WorkflowEdge) => stableJson([from.node, from.output, to.node, to.input]);

/** What has changed from `version` to `now`, both in the shape a tab holds. Values are not named: one can be a password. */
export function whatDiffers(
  version: Pick<Workflow, 'nodes' | 'edges' | 'parameters'>, now: Pick<Workflow, 'nodes' | 'edges' | 'parameters'>,
  objectInfo: ObjectInfo, words: DifferenceWords,
): VersionDifference {
  const metaOf = (node: WorkflowNode) => objectInfo[node.type] ?? node.node_info ?? null;
  const titleOf = (node: WorkflowNode) => nodeTitleOf(node, metaOf(node));
  const named = (node: WorkflowNode): DifferentNode => ({ id: node.id, title: titleOf(node) });
  const before = new Map(version.nodes.map(node => [node.id, node]));
  const after = new Map(now.nodes.map(node => [node.id, node]));
  const changed: ChangedNode[] = [];
  let moved = 0;
  for (const node of now.nodes) {
    const held = before.get(node.id);
    if (!held) continue;
    const settings = settingsChanged(held, node, metaOf(node), words);
    const titleNow = titleOf(node);
    if (settings) changed.push({ ...named(held), ...(titleNow === titleOf(held) ? {} : { titleNow }), settings });
    else if (stableJson([held.position, held.parentId]) !== stableJson([node.position, node.parentId])) moved += 1;
  }

  const linksBefore = new Map(version.edges.map(edge => [linkKey(edge), edge]));
  const linksAfter = new Map(now.edges.map(edge => [linkKey(edge), edge]));
  const ends = (edge: WorkflowEdge, nodes: ReadonlyMap<string, WorkflowNode>) => [edge.from.node, edge.to.node]
    .map(id => nodes.get(id)).map(node => (node ? titleOf(node) : '?')).join(' → ');
  const only = (links: Map<string, WorkflowEdge>, others: Map<string, WorkflowEdge>, nodes: ReadonlyMap<string, WorkflowNode>) => (
    [...links].filter(([key]) => !others.has(key)).map(([, edge]) => ends(edge, nodes)));

  const values = (workflow: Pick<Workflow, 'parameters'>) => Object.fromEntries(
    (workflow.parameters ?? []).map(parameter => [parameter.name, parameter]));
  return {
    added: now.nodes.filter(node => !before.has(node.id)).map(named),
    removed: version.nodes.filter(node => !after.has(node.id)).map(named),
    changed,
    addedLinks: only(linksAfter, linksBefore, after),
    removedLinks: only(linksBefore, linksAfter, before),
    parameters: differing(values(version), values(now)),
    moved,
  };
}

export function isSame(difference: VersionDifference): boolean {
  return difference.moved === 0 && Object.values(difference).every(part => typeof part === 'number' || part.length === 0);
}
