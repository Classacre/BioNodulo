import { useCallback, useRef, useState } from 'react';
import { apiPost } from '../../api/client';
import { getMcpRuntime } from '../../mcp/runtime';
import { logError } from '../../state/logging';
import type { ResolveReport, Workflow } from '../../types';

export interface WorkflowValidation {
  valid: boolean;
  errors: string[];
}

const UNCHECKED: WorkflowValidation = { valid: true, errors: [] };

/**
 * Whether the workflow can run (validate) and what it needs installed
 * (resolve), as last answered by the backend. `isCurrentOwner` is false once
 * the account or team a request was made for is no longer the open one: its
 * answer then describes somebody else's tabs and is dropped.
 */
export function useWorkflowValidation(isCurrentOwner: () => boolean) {
  const [validation, setValidation] = useState<WorkflowValidation>(UNCHECKED);
  const [resolveReport, setResolveReport] = useState<ResolveReport | null>(null);
  const validateRequestId = useRef(0);
  const resolveRequestId = useRef(0);

  const clearResolveReport = useCallback(() => {
    setResolveReport(null);
  }, []);

  /** Forgets both answers and any still on their way. */
  const reset = useCallback(() => {
    setValidation(UNCHECKED);
    validateRequestId.current += 1;
    setResolveReport(null);
    resolveRequestId.current += 1;
  }, []);

  // A failed validation request says nothing about the workflow: keep the last
  // known result instead of reporting it valid, and let only the newest of
  // overlapping requests (auto-validate plus Run) update the indicator. With
  // `targetNodes` (Run selected) only what a run of them executes is checked,
  // and the answer is not the whole workflow's.
  const validate = useCallback(async (wf: Workflow, targetNodes?: readonly string[]): Promise<WorkflowValidation | null> => {
    const part = Boolean(targetNodes?.length);
    const requestId = part ? validateRequestId.current : ++validateRequestId.current;
    const ownerChanged = { valid: false, errors: ['The account or team changed. Validate this workflow again.'] };
    try {
      const data = await apiPost<WorkflowValidation>('/workflow/validate', part ? { workflow: wf, target_nodes: targetNodes } : { workflow: wf });
      if (!isCurrentOwner()) return ownerChanged;
      if (!part && requestId === validateRequestId.current) setValidation(data);
      return data;
    } catch (error) {
      if (!isCurrentOwner()) return ownerChanged;
      if (getMcpRuntime()) {
        const failed = { valid: false, errors: [error instanceof Error ? error.message : 'Cloud validation failed.'] };
        if (!part && requestId === validateRequestId.current) setValidation(failed);
        return failed;
      }
      logError('workflow.validate', error);
      return null;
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

  return { validation, resolveReport, validate, resolve, clearResolveReport, reset };
}
