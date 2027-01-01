// The runs a conversation starts. In an MCP host the assistant can run a saved
// workflow without this editor (the server's submit_run), and no message tells
// the editor so: when a new run was created (features/workflow/followSaved.ts),
// it reads the team's recent runs and takes the person's new ones. The steps of
// the open workflow then show the run; for another workflow a notice leads
// there, and a canvas with nothing on it goes there by itself. A run is
// followed only where its workflow is open: a conversation can hold several of
// these editors, and they share the person's allowance of requests. Runs that
// had ended before the editor opened are left alone.
import { useCallback, useEffect, useRef } from 'react';
import type { TFunction } from 'i18next';
import type { RunSummary } from '@bionodulo/contract';
import { toast } from '../../state/notifications';
import type { Workflow } from '../../types';
import { isTerminalCloudStatus } from '../../utils/cloudRunStatus';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';

export interface ConversationRunsInput {
  activeWorkflow: Workflow;
  teamId: string | undefined;
  openCloudWorkflow: (id: string) => Promise<boolean>;
  cloudRuns: Pick<CloudRunMonitor, 'startedElsewhere' | 'follow'>;
  t: TFunction;
}

/** Resolves to false when the runs cannot be told now. */
export function useConversationRuns(input: ConversationRunsInput): () => Promise<boolean> {
  const latest = useRef(input);
  latest.current = input;
  const { teamId } = input;
  // `seen`: the ids of the readings so far, null before the first. `waiting`:
  // found, and not followed yet, as their workflow has not been open since.
  const found = useRef({ seen: null as Set<string> | null, waiting: [] as RunSummary[] });
  useEffect(() => { found.current = { seen: null, waiting: [] }; }, [teamId]);
  const followHere = useCallback(() => {
    const isHere = (run: RunSummary) => run.workflowId === latest.current.activeWorkflow.id;
    const { waiting } = found.current;
    const here = waiting.filter(isHere);
    if (here.length === 0) return;
    found.current.waiting = waiting.filter(run => !isHere(run));
    latest.current.cloudRuns.follow(here);
  }, []);
  const openId = input.activeWorkflow.id;
  useEffect(followHere, [openId, followHere]);

  return useCallback(async () => {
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
    const now = found.current;
    const runs = await latest.current.cloudRuns.startedElsewhere();
    if (!runs || now !== found.current) return false;
    const before = now.seen;
    now.seen = new Set([...before ?? [], ...runs.map(run => run.id)]);
    const fresh = runs.filter(run => run.mine === true
      && (before ? !before.has(run.id) : !isTerminalCloudStatus(run.status)));
    if (fresh.length === 0) return true;
    now.waiting = [...fresh, ...now.waiting];
    followHere();
    show(fresh, before === null);
    return true;
  }, [followHere]);
}
