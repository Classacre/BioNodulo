// The runs a conversation starts. In an MCP host the assistant can run a saved
// workflow without this editor (the server's submit_run), and no message tells
// the editor so: it reads the team's recent runs and takes the person's new
// ones. The steps of the open workflow then show the run; for another workflow
// a notice leads there, and a canvas with nothing on it goes there by itself.
// A run is followed only where its workflow is open: a conversation can hold
// several of these editors, and they share the person's allowance of requests.
// Runs that had ended before the editor opened are left alone.
import { useEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import type { RunSummary } from '@bionodulo/contract';
import { getMcpRuntime } from '../../mcp/runtime';
import { logError } from '../../state/logging';
import { toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { isTerminalCloudStatus } from '../../utils/cloudRunStatus';
import { isBrowserDocumentHidden, startVisibilityAwarePolling } from '../../utils/pollingPolicy';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';

/** As often as the open workflow is read for the conversation's edits (useMcpRevisionPoller). */
export const CONVERSATION_RUNS_POLL_MS = 8_000;

export interface ConversationRunsInput {
  activeWorkflow: Workflow;
  /** The cloud tabs are restored: until then the open tab says nothing about what the person looks at. */
  cloudRestored: boolean;
  teamId: string | undefined;
  openCloudWorkflow: (id: string) => Promise<boolean>;
  cloudRuns: Pick<CloudRunMonitor, 'startedElsewhere' | 'follow'>;
  t: TFunction;
}

export function useConversationRuns(input: ConversationRunsInput): void {
  const latest = useRef(input);
  latest.current = input;
  const { cloudRestored, teamId, cloudRuns } = input;
  // Found, and not followed yet: their workflow has not been open since.
  const waiting = useRef<RunSummary[]>([]);
  const followHere = useRef(() => {});
  followHere.current = () => {
    const isHere = (run: RunSummary) => run.workflowId === latest.current.activeWorkflow.id;
    const here = waiting.current.filter(isHere);
    if (here.length === 0) return;
    waiting.current = waiting.current.filter(run => !isHere(run));
    latest.current.cloudRuns.follow(here);
  };
  const openId = input.activeWorkflow.id;
  useEffect(() => { followHere.current(); }, [openId]);

  useEffect(() => {
    if (!getMcpRuntime() || !cloudRestored || !teamId) return;
    let stopped = false;
    // The ids of the readings so far; null before the first.
    let seen: Set<string> | null = null;

    const open = (workflowId: string) => {
      const { openCloudWorkflow, t } = latest.current;
      void openCloudWorkflow(workflowId).catch(() => false).then(opened => {
        if (!opened) toast.error(t('mcpHost.runWorkflowOpenFailed'));
      });
    };
    const show = (runs: RunSummary[], first: boolean) => {
      const { activeWorkflow, t } = latest.current;
      const run = runs.find(candidate => candidate.workflowId);
      if (!run?.workflowId || runs.some(candidate => candidate.workflowId === activeWorkflow.id)) return;
      const workflowId = run.workflowId;
      if (!first && activeWorkflow.nodes.length === 0) {
        open(workflowId);
        return;
      }
      toast.info(t('mcpHost.runStarted', { name: run.workflowName || t('common.untitled') }), {
        id: 'conversation-run', message: t('mcpHost.runStartedElsewhere'), duration: 15_000,
        actions: [{ label: t('mcpHost.showRunWorkflow'), onClick: () => open(workflowId), dismiss: true }],
      });
    };
    const read = async () => {
      if (isBrowserDocumentHidden()) return;
      try {
        const runs = await cloudRuns.startedElsewhere();
        if (stopped || !runs) return;
        const before = seen;
        seen = new Set([...before ?? [], ...runs.map(run => run.id)]);
        const fresh = runs.filter(run => run.mine === true
          && (before ? !before.has(run.id) : !isTerminalCloudStatus(run.status)));
        if (fresh.length === 0) return;
        waiting.current = [...fresh, ...waiting.current];
        followHere.current();
        show(fresh, before === null);
      } catch (error) {
        logError('mcp.runs.poll', error);
      }
    };
    const stop = startVisibilityAwarePolling(read, CONVERSATION_RUNS_POLL_MS, CONVERSATION_RUNS_POLL_MS);
    return () => { stopped = true; stop(); waiting.current = []; };
  }, [cloudRestored, teamId, cloudRuns]);
}
