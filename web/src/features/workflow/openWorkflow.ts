import type { Workflow } from '../../types';
import { workflowDefinition } from '../../api/website';
import i18n from '../../i18n';
import { inLinkOrder } from '../../utils/inputLinks';
import { logError } from '../../state/logging';
import { usableEdges, withEdgeIds, withReadableLinks } from '../../utils/workflowEdges';
import { createWorkflowId } from '../../utils/workflowId';
import { hasNewTabName } from '../../utils/workflowNaming';
import { framesFromLegacyGroups } from './legacyGroups';
import { placeNodes } from './placeNodes';

/** A workflow held open in a tab. Every entry path assigns it an id. */
export type OpenWorkflow = Workflow & { id: string };

/** Puts what a workflow holds under older names of inputs where it belongs (olderInputs.ts). The catalogue says which they are; before it is there nothing is known of them. */
let settleOlderInputs = (workflow: OpenWorkflow): OpenWorkflow => workflow;

export function setOlderInputs(settle: typeof settleOlderInputs): void {
  settleOlderInputs = settle;
}

function isUsableNode(node: Workflow['nodes'][number] | null | undefined): boolean {
  return Boolean(node && typeof node.id === 'string');
}

/**
 * Bring a workflow into the shape every tab holds: every node with a place
 * (placeNodes.ts), the frames an older build listed as groups among them
 * (legacyGroups.ts), each value under the name its input has today
 * (olderInputs.ts), and the links into one input in their order
 * (inputLinks.ts). A workflow that already has that shape comes back as the
 * same object, and unchanged nodes and edges keep their arrays, so an edit
 * elsewhere does not invalidate every memo keyed on them.
 */
export function normalizeWorkflow(wf: Workflow): OpenWorkflow {
  const id = wf.id || createWorkflowId();
  const usable = !Array.isArray(wf.nodes) ? []
    : wf.nodes.every(isUsableNode) ? wf.nodes : wf.nodes.filter(isUsableNode);
  // Before the groups become frames: which nodes lie in one is read from their places.
  const { nodes } = placeNodes({ nodes: usable }).workflow;
  const edges = withEdgeIds(usableEdges(wf));
  const parameters = Array.isArray(wf.parameters) ? wf.parameters : [];
  const unchanged = id === wf.id && nodes === wf.nodes && edges === wf.edges && parameters === wf.parameters;
  const shaped = framesFromLegacyGroups(unchanged ? wf as OpenWorkflow : { ...wf, id, nodes, edges, parameters });
  const named = settleOlderInputs(shaped);
  // Last: a link into an older name of an input goes into the input above.
  const ordered = inLinkOrder(named.edges);
  return ordered === named.edges ? named : { ...named, edges: ordered };
}

/** A workflow that comes from outside as its tab holds it, and how many links were left out of it. */
export function openedFromOutside(received: Workflow): { workflow: OpenWorkflow; dropped: number } {
  const { workflow, dropped } = withReadableLinks(received);
  return { workflow: normalizeWorkflow(workflow), dropped };
}

/** Says how many links were left out of a workflow that just opened, if any were. */
export function noteDroppedLinks(id: string, name: string, dropped: number): void {
  if (dropped === 0) return;
  import('./droppedLinks').then(unit => unit.tellOfDroppedLinks(id, name, dropped))
    .catch((error: unknown) => logError('workflow.droppedLinks', error));
}

export function emptyWorkflow(): OpenWorkflow {
  return {
    id: createWorkflowId(), version: '2.0', app: 'bionodulo', name: i18n.t('common.untitled'), description: '',
    nodes: [], edges: [], outputs: {}, parameters: [],
  };
}

/** JSON with the fields of every object in one order, undefined ones left out. */
export function stableJson(value: unknown): string {
  if (Array.isArray(value)) return `[${value.map(item => stableJson(item)).join(',')}]`;
  if (value && typeof value === 'object') {
    const fields = value as Record<string, unknown>;
    return `{${Object.keys(fields).filter(name => fields[name] !== undefined).sort()
      .map(name => `${JSON.stringify(name)}:${stableJson(fields[name])}`).join(',')}}`;
  }
  return JSON.stringify(value) ?? 'null';
}

// Tabs the user is not editing keep their object identity across updates, so
// their keys are computed once rather than on every edit of another tab.
const saveKeyCache = new WeakMap<Workflow, string>();

/**
 * Stable key of exactly what saveCloudWorkflow PUTs. Two workflows with the
 * same key hold the same saved content, so a tab whose key equals the key of
 * its last save has nothing unsaved. The fields are in one order: the
 * website's store returns a definition with its keys in another, and the
 * content is the same.
 */
export function workflowSaveKey(wf: Workflow): string {
  let key = saveKeyCache.get(wf);
  if (key === undefined) {
    key = stableJson({
      name: wf.name || 'Untitled',
      description: wf.description || null,
      definition: workflowDefinition(wf),
    });
    saveKeyCache.set(wf, key);
  }
  return key;
}

/**
 * A draft worth keeping: anything but an untouched blank workflow. Comments,
 * an environment, dependencies and outputs are work too, even in a workflow
 * without a node.
 */
export function isSubstantiveDraft(wf: Workflow): boolean {
  const holds = (value: object | undefined) => Boolean(value) && Object.keys(value!).length > 0;
  return Boolean(wf.cloudPending || wf.nodes?.length || wf.edges?.length
    || wf.parameters?.length || wf.comments?.length || holds(wf.environment) || holds(wf.dependencies)
    || holds(wf.outputs) || wf.description?.trim() || !hasNewTabName(wf.name));
}

export function createRequestId(): string {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) return crypto.randomUUID();
  // The API accepts an RFC 4122 UUID even on insecure local development hosts.
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, digit => {
    const random = Math.floor(Math.random() * 16);
    return (digit === 'x' ? random : (random & 3) | 8).toString(16);
  });
}

/**
 * Tabs are told apart by id (closing, keys, run targets), so an id may be open
 * once. Earlier versions could store two tabs with one id; the later ones get
 * a fresh id.
 */
export function withDistinctIds(workflows: OpenWorkflow[]): OpenWorkflow[] {
  const seen = new Set<string>();
  return workflows.map(wf => {
    const distinct = seen.has(wf.id) ? { ...wf, id: createWorkflowId() } : wf;
    seen.add(distinct.id);
    return distinct;
  });
}
