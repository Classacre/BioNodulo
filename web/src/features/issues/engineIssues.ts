// What the engine's check of a workflow found, as rows of the issue list: the
// answer of POST /workflow/validate, and the refusal of POST /runs, name the
// errors by node. Loaded when the engine first finds an error.

import { getDefaultStore } from 'jotai';
import type { GraphError, NodeError, ValidationErrorCode } from '@bionodulo/contract';
import type { ObjectInfo, Workflow } from '../../types';
import { paramLabel } from '../../utils/paramLabels';
import { issueId, nodeTitleOf } from './graphChecks';
import '../../i18n/locales/en-surfaces/issues';
import { contentOf, engineIssuesAtom, issueSourcesAtom, type EngineIssue, type Issue } from './issuesStore';

/** The errors of an answer, by node and for the workflow as a whole. */
export interface EngineErrors {
  node_errors?: Record<string, NodeError[]>;
  graph_errors?: GraphError[];
}

/** Errors about a value of a node; the others are about how the workflow is put together. */
const VALUE_CODES: ReadonlySet<ValidationErrorCode> = new Set([
  'missing_required_value', 'invalid_node_values', 'unknown_parameter', 'invalid_parameter',
]);

/** The engine names the node at the start of its text; the row names it already, by its title. */
const NODE_PREFIX = /^Node '[^']*'(?: \([^)]*\))?:? /;

function engineIssue(error: NodeError | GraphError, workflow: Workflow, objectInfo: ObjectInfo, nodeId?: string): EngineIssue {
  const node = workflow.nodes.find(candidate => candidate.id === nodeId);
  const meta = node ? objectInfo[node.type] ?? node.node_info ?? null : null;
  const kind = VALUE_CODES.has(error.code) ? 'value' : 'connection';
  const input = 'input' in error && error.input ? error.input : undefined;
  const spec = input === undefined ? undefined : meta?.input_types?.required?.[input];
  // The engine also refuses a value that is only the *** of a masked copy: "Set {input}" would not say what is wrong.
  const written = input === undefined ? undefined : node?.params?.[input];
  const isWrong = error.code === 'missing_required_value' && written !== undefined && written !== null && written !== '';
  const issue: Issue = {
    id: input === undefined ? `engine:${nodeId ?? ''}:${error.message}` : issueId(kind, [], nodeId ?? '', input),
    kind,
    severity: 'blocker',
    ...(node ? { nodeId: node.id } : {}),
    title: node ? nodeTitleOf(node, meta) : nodeId ?? '',
    // A known input without a value reads as the editor's own check words it.
    ...(input !== undefined && spec && !isWrong
      ? { input, message: { key: kind === 'value' ? 'issues.set' : 'issues.connect', values: { input: paramLabel(input, spec) } } }
      : { ...(input === undefined ? {} : { input }), message: { key: 'issues.engine', values: { text: error.message.replace(NODE_PREFIX, '') } } }),
  };
  return { issue, foundIn: contentOf(workflow, issue.nodeId) };
}

/**
 * Lists what the engine found in `workflow`, and returns it. The check of a
 * selection says nothing about the other nodes (`part`): what was known of
 * them stays.
 */
export function publishEngineErrors(workflow: Workflow, errors: EngineErrors, { part = false } = {}): Issue[] {
  const store = getDefaultStore();
  const { objectInfo } = store.get(issueSourcesAtom);
  const found = [
    ...Object.entries(errors.node_errors ?? {}).flatMap(([nodeId, list]) => list.map(error => engineIssue(error, workflow, objectInfo, nodeId))),
    ...(errors.graph_errors ?? []).map(error => engineIssue(error, workflow, objectInfo)),
  ];
  const workflowId = workflow.id ?? null;
  store.set(engineIssuesAtom, previous => {
    const ids = new Set(found.map(({ issue }) => issue.id));
    const kept = part && previous.workflowId === workflowId ? previous.found.filter(({ issue }) => !ids.has(issue.id)) : [];
    return { workflowId, found: [...found, ...kept] };
  });
  return found.map(({ issue }) => issue);
}
