// The status a cloud run has in the run list, and which workflow it belongs to.

import type { RunSubmissionContext } from '@bionodulo/contract';
import type { RunRecord, Workflow } from '../types';
import { stableJson } from './stableJson';

/**
 * What a run of this graph does, as one text: saved node ids alone cannot prove
 * an unchanged graph. The website's store hands the fields back in another
 * order, which changes nothing.
 */
export function cloudRunWorkflowKey(workflow: Workflow): string {
  return stableJson({
    id: workflow.id, version: workflow.version, app: workflow.app,
    nodes: workflow.nodes.map(node => ({
      id: node.id, type: node.type, params: node.params,
      muted: node.ui?.muted, bypassed: node.ui?.bypassed,
      promotedInputs: node.ui?.promotedInputs, validation: node.ui?.validation,
    })),
    edges: workflow.edges.map(edge => ({ from: edge.from, to: edge.to })),
    outputs: workflow.outputs, environment: workflow.environment,
    dependencies: workflow.dependencies, parameters: workflow.parameters,
  });
}

export function canProjectCloudRunOntoWorkflow(run: RunRecord, workflow: Workflow, submittedKey?: string): boolean {
  return Boolean(workflow.id && run.workflow_id === workflow.id && submittedKey
    && submittedKey === cloudRunWorkflowKey(workflow));
}

/** Reject malformed or unsupported metadata rather than trusting graph-shaped hints. */
export function parseCloudRunContext(value: unknown): RunSubmissionContext | null {
  if (!value || typeof value !== 'object') return null;
  const context = value as Record<string, unknown>;
  if (context.schemaVersion !== 1
    || (context.workflowName !== null && typeof context.workflowName !== 'string')
    || (context.executionNodeIds !== null && (!Array.isArray(context.executionNodeIds)
      || !context.executionNodeIds.every(id => typeof id === 'string' && id.length > 0)))) return null;
  return {
    schemaVersion: 1,
    workflowName: context.workflowName as string | null,
    executionNodeIds: context.executionNodeIds === null ? null : [...new Set(context.executionNodeIds as string[])],
  };
}

/** Map a cloud run's coarse status onto the local RunRecord status union. */
export function mapCloudRunStatus(status: string): RunRecord['status'] {
  switch (status) {
    case 'queued':
      return 'pending';
    case 'running':
      return 'running';
    case 'completed':
      return 'completed';
    case 'cancelled':
      return 'cancelled';
    case 'failed':
    case 'interrupted':
      return 'error';
    default:
      return 'running';
  }
}

/** True once the run can no longer change — stop polling. */
export function isTerminalCloudStatus(status: string): boolean {
  return status === 'completed' || status === 'failed'
    || status === 'cancelled' || status === 'interrupted';
}
