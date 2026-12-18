import type { Workflow } from '../../types';
import { workflowDefinition } from '../../api/website';
import i18n from '../../i18n';
import { usableEdges, withEdgeIds } from '../../utils/workflowEdges';
import { createWorkflowId } from '../../utils/workflowId';
import { framesFromLegacyGroups } from './legacyGroups';
import { normalizeWorkflowPortAliases } from '../../utils/workflowPortCompatibility';

/** A workflow held open in a tab. Every entry path assigns it an id. */
export type OpenWorkflow = Workflow & { id: string };

/**
 * The hosted editor is built with the address of its API; a desktop or
 * self-hosted build is not. Known before the first request, unlike the
 * editor mode the backend reports.
 */
export function isHostedEditorBuild(): boolean {
  return Boolean(import.meta.env.VITE_EDITOR_API_BASE);
}

function isUsableNode(node: Workflow['nodes'][number] | null | undefined): boolean {
  return Boolean(node && typeof node.id === 'string');
}

/**
 * Bring a workflow into the shape every tab holds, the frames an older build
 * listed as groups included (legacyGroups.ts). A workflow that already has
 * that shape comes back as the same object, and unchanged nodes and edges keep
 * their arrays, so an edit elsewhere does not invalidate every memo keyed on
 * them.
 */
export function normalizeWorkflow(wf: Workflow): OpenWorkflow {
  const id = wf.id || createWorkflowId();
  const nodes = !Array.isArray(wf.nodes) ? []
    : wf.nodes.every(isUsableNode) ? wf.nodes : wf.nodes.filter(isUsableNode);
  const edges = withEdgeIds(usableEdges(wf));
  const parameters = Array.isArray(wf.parameters) ? wf.parameters : [];
  const unchanged = id === wf.id && nodes === wf.nodes && edges === wf.edges && parameters === wf.parameters;
  const shaped = framesFromLegacyGroups(unchanged ? wf as OpenWorkflow : { ...wf, id, nodes, edges, parameters });
  return normalizeWorkflowPortAliases<OpenWorkflow>(shaped);
}

export function emptyWorkflow(): OpenWorkflow {
  return {
    id: createWorkflowId(), version: '2.0', app: 'bionodulo', name: i18n.t('common.untitled'), description: '',
    nodes: [], edges: [], outputs: {}, parameters: [],
  };
}

// Tabs the user is not editing keep their object identity across updates, so
// their keys are computed once rather than on every edit of another tab.
const saveKeyCache = new WeakMap<Workflow, string>();

/**
 * Stable key of exactly what saveCloudWorkflow PUTs. Two workflows with the
 * same key hold the same saved content, so a tab whose key equals the key of
 * its last save has nothing unsaved.
 */
export function workflowSaveKey(wf: Workflow): string {
  let key = saveKeyCache.get(wf);
  if (key === undefined) {
    key = JSON.stringify({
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
    || holds(wf.outputs) || wf.description?.trim() || wf.name !== i18n.t('common.untitled'));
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
