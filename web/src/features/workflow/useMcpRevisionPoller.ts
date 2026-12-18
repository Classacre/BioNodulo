import { useEffect, type RefObject } from 'react';
import { rowToWorkflow } from '../../api/website';
import { getMcpRuntime } from '../../mcp/runtime';
import { logError } from '../../state/logging';
import type { CloudSaveQueue } from './cloudSaveQueue';
import { normalizeWorkflow, type OpenWorkflow } from './openWorkflow';

const POLL_INTERVAL_MS = 8_000;

/**
 * Inside an MCP host the conversation edits the same saved workflow as this
 * editor. The open tab's row is polled for a newer revision: a tab without
 * unsaved changes takes it over, and a tab with them keeps them and is marked
 * as in conflict, so neither side overwrites the other unseen. A newer
 * revision that holds the tab's own save (its answer was lost, or is still on
 * its way) is not a conflict.
 */
export function useMcpRevisionPoller({ activeId, enabled, queue, current, adopt }: {
  activeId: string | undefined;
  /** The tabs that were open last time are restored and belong to the current account and team. */
  enabled: boolean;
  queue: CloudSaveQueue;
  current: RefObject<OpenWorkflow[]>;
  adopt: (remote: OpenWorkflow, revision: string) => void;
}): void {
  // A paid run's review checks the revision of its tab in the same store.
  useEffect(() => getMcpRuntime()?.readTabRevisions(id => queue.revision(id)), [queue]);

  useEffect(() => {
    const runtime = getMcpRuntime();
    const id = activeId;
    if (!runtime || !enabled || !id || !queue.isServerBacked(id)) return;
    const teamId = runtime.teamId;
    let stopped = false, pending = false;
    const poll = async () => {
      if (stopped || pending || document.visibilityState === 'hidden') return;
      const baseline = queue.revision(id);
      if (!baseline) return;
      pending = true;
      try {
        // Not the host's get_workflow: it masks the secrets, and the tab would save the masks over them.
        const row = await runtime.readWorkflow(id);
        if (stopped || !queue.alive() || runtime.teamId !== teamId || queue.revision(id) !== baseline
          || row.updatedAt === baseline || Date.parse(row.updatedAt || '') < Date.parse(baseline)) return;
        const open = current.current.find(wf => wf.id === id);
        if (!open) return;
        if (!row.updatedAt || row.id !== id) throw new Error('Invalid cloud workflow revision');
        if (queue.isDirty(open)) {
          queue.meetNewerRow(open, rowToWorkflow(row), row.updatedAt);
          return;
        }
        adopt(normalizeWorkflow(rowToWorkflow(row)), row.updatedAt);
      } catch (error) {
        logError('mcp.workflow.poll', error);
      } finally {
        pending = false;
      }
    };
    const timer = window.setInterval(() => { void poll(); }, POLL_INTERVAL_MS);
    document.addEventListener('visibilitychange', poll);
    return () => {
      stopped = true;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', poll);
    };
  }, [activeId, enabled, queue, current, adopt]);
}
