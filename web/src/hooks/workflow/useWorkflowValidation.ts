import { useCallback, useRef, useState } from 'react';
import type { PreflightReport } from '@bionodulo/contract';
import { getDefaultStore } from 'jotai';
import { apiPost } from '../../api/client';
import { engineIssuesAtom } from '../../features/issues/issuesStore';
import { getMcpRuntime } from '../../mcp/runtime';
import { logError } from '../../state/logging';
import type { ResolveReport, Workflow } from '../../types';

export interface WorkflowValidation extends Partial<Pick<PreflightReport, 'node_errors' | 'graph_errors' | 'warnings'>> {
  valid: boolean;
  errors: string[];
  /** The check could not be made: it says nothing about the workflow, and nothing found it valid. */
  unavailable?: boolean;
}

const store = getDefaultStore();

function forgetEngineIssues(): void {
  store.set(engineIssuesAtom, previous => (previous.found.length === 0 ? previous : { workflowId: null, found: [] }));
}

/**
 * Whether the workflow can run (validate; what stops it is listed in Issues
 * and marked on the nodes) and what it needs installed (resolve), as last
 * answered by the backend. `isCurrentOwner` is false once the account or team
 * a request was made for is no longer the open one: its answer then describes
 * somebody else's tabs and is dropped.
 */
export function useWorkflowValidation(isCurrentOwner: () => boolean) {
  const [resolveReport, setResolveReport] = useState<ResolveReport | null>(null);
  const validateRequestId = useRef(0);
  const resolveRequestId = useRef(0);

  const clearResolveReport = useCallback(() => {
    setResolveReport(null);
  }, []);

  /** Forgets both answers and any still on their way. */
  const reset = useCallback(() => {
    forgetEngineIssues();
    validateRequestId.current += 1;
    setResolveReport(null);
    resolveRequestId.current += 1;
  }, []);

  // Only the newest of overlapping requests (auto-validate plus Run) updates
  // the issue list. With `targetNodes` (Run selected) only what a run of them
  // executes is checked, and the answer is not the whole workflow's.
  const validate = useCallback(async (wf: Workflow, targetNodes?: readonly string[]): Promise<WorkflowValidation> => {
    const part = Boolean(targetNodes?.length);
    const requestId = part ? validateRequestId.current : ++validateRequestId.current;
    const ownerChanged = { valid: false, errors: ['The account or team changed. Validate this workflow again.'] };
    try {
      const data = await apiPost<WorkflowValidation>('/workflow/validate', part ? { workflow: wf, target_nodes: targetNodes } : { workflow: wf });
      if (!isCurrentOwner()) return ownerChanged;
      if (requestId === validateRequestId.current) {
        // Of the warnings only those about an address, a text for a number, a name no step has, a link whose types do not match or a withdrawn step are listed.
        if (Object.keys(data.node_errors ?? {}).length > 0 || data.graph_errors?.length
          || data.warnings?.some(text => /holds an address|holds a text where| names no |, but the link from | was withdrawn/.test(text))) {
          const { publishEngineErrors } = await import('../../features/issues/engineIssues');
          if (!isCurrentOwner()) return ownerChanged;
          if (requestId === validateRequestId.current) publishEngineErrors(wf, data, { part });
        } else if (!part) {
          forgetEngineIssues();
        }
      }
      return data;
    } catch (error) {
      if (!isCurrentOwner()) return ownerChanged;
      if (getMcpRuntime()) return { valid: false, errors: [error instanceof Error ? error.message : 'Cloud validation failed.'] };
      logError('workflow.validate', error);
      return { valid: false, errors: [], unavailable: true };
    }
  }, [isCurrentOwner]);

  const resolve = useCallback(async (wf: Workflow): Promise<ResolveReport | null> => {
    const requestId = ++resolveRequestId.current;
    try {
      const data = await apiPost<ResolveReport>('/manager/resolve', { workflow: wf });
      if (!isCurrentOwner()) return null;
      if (requestId === resolveRequestId.current) setResolveReport(data);
      return data;
    } catch (err) {
      if (!isCurrentOwner()) return null;
      logError('workflow.resolve', err);
    }
    if (requestId === resolveRequestId.current) setResolveReport(null);
    return null;
  }, [isCurrentOwner]);

  return { resolveReport, validate, resolve, clearResolveReport, reset };
}
