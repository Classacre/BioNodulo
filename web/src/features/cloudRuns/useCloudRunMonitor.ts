// Cloud runs execute on the website's workers, which report to the website's
// database. The editor follows a cloud run by polling its state and its event
// log (features/runs/pollCloudRun.ts, loaded with the first run that is
// followed). This slice decides which runs are followed for the open account
// and team: the runs this session submitted, the team's recent runs restored
// after a reload, the newest finished run of the open workflow (for its
// outputs), and the run of a submission whose answer was lost. Everything it
// follows is dropped when the account or team changes.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import { useSetAtom } from 'jotai';
import type { TFunction } from 'i18next';
import type { RunSummary } from '@bionodulo/contract';
import { listCloudRunSummaries } from '../../api/website';
import type { CloudInviteSession } from '../../auth/inviteSession';
import { useCloudScopeReset } from '../../hooks/cloud/useCloudLogStorage';
import { getMcpRuntime } from '../../mcp/runtime';
import type { CloudConfig } from '../../state/appAtoms';
import { cloudNodeOutputsAtom } from '../../state/cloudPreview';
import { logError } from '../../state/logging';
import { appendLog, setLogs } from '../../state/logs';
import { addRun, getRuns, setRuns, subscribeRuns, updateRun } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import { deriveCloudNodeOutputs, latestCloudRunForWorkflow } from '../../utils/cloudPreview';
import { cloudRunWorkflowKey, isTerminalCloudStatus, mapCloudRunStatus } from '../../utils/cloudRunStatus';
import { CLOUD_RUN_POLL_VISIBLE_MS } from '../../utils/pollingPolicy';
import { runFeedback } from '../runFeedback/runFeedback';
import type { CloudRunPollContext } from '../runs/pollCloudRun';
import { revealRunsOnStart } from '../runs/runProgress';
import { lostSubmissionRun, rememberOwnRun } from '../runs/runOwnership';
import { claimRun } from '../runs/runSubmission';

/** When the team's runs are read again after a submission whose answer was lost. */
export const RECONCILE_DELAYS_MS = [0, 15_000, 60_000, 120_000] as const;

export interface CloudRunMonitor {
  /** Follow a cloud run: its status and steps into the run list, its log into the console, until it ends. */
  poll: (runId: string, context?: CloudRunPollContext) => void;
  /**
   * The graph a run of this session was submitted from. The canvas paints a
   * cloud run only while the open graph is still that graph. Call it before
   * the run is added to the list.
   */
  rememberSource: (runId: string, workflow: Workflow) => void;
  /** The graphs remembered by rememberSource, keyed by run id. */
  canvasSources: ReadonlyMap<string, string>;
  /**
   * A cloud submission failed. When its answer was lost (`lostWorkflowId`, the
   * cloud workflow it submitted), the run it may have started is looked for in
   * the team's runs and, when it is the only candidate the website says this
   * person submitted, taken as theirs: nothing is submitted again. Found, it
   * is listed as a run of `documentId`, the tab it was started from (on the
   * desktop not the cloud row), so the Run button of that tab shows it.
   */
  reconcileSubmission: (lostWorkflowId?: string, documentId?: string) => void;
}

export interface CloudRunMonitorOptions {
  editorMode: boolean;
  cloudConfig: CloudConfig | null;
  cloudInviteSession: CloudInviteSession | null;
  /** The account and team the console's cloud lines are kept for; null when nobody is known. */
  cloudLogsKey: string | null;
  activeWorkflow: Workflow;
  t: TFunction;
}

function restoredRecord(summary: RunSummary): RunRecord {
  return {
    run_id: summary.id, workflow_id: summary.workflowId || undefined,
    // An empty name keeps a name already captured, or gives a legacy run a
    // stable "Cloud run <id>" label.
    workflow_name: summary.workflowName || '',
    status: mapCloudRunStatus(summary.status), execution_plan: [], node_statuses: [],
    node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true },
    start_time: summary.startedAt || summary.createdAt || undefined,
    end_time: summary.completedAt || undefined,
    credits_used: summary.creditsUsed ?? undefined, duration_ms: summary.durationMs ?? undefined,
  };
}

export function useCloudRunMonitor({
  editorMode, cloudConfig, cloudInviteSession, cloudLogsKey, activeWorkflow, t,
}: CloudRunMonitorOptions): CloudRunMonitor {
  const userId = cloudConfig?.user?.id;
  const teamId = cloudConfig?.team?.id;
  // A guest on a share link sees one workflow, not the team's runs.
  const teamMember = Boolean(userId && teamId && (!cloudInviteSession || cloudInviteSession.member));
  const setCloudNodeOutputs = useSetAtom(cloudNodeOutputsAtom);

  const pollers = useRef(new Map<string, () => void>());
  // Graph evidence is held only for runs this session submitted. Restored run
  // metadata has a name and a plan, but cannot prove the parameters it ran with.
  const canvasSources = useRef(new Map<string, string>());
  const reconcileTimers = useRef(new Set<ReturnType<typeof setTimeout>>());
  const generation = useRef(0);
  const restoredScope = useRef<string | null>(null);

  const clearCloudRunScope = useCallback(() => {
    restoredScope.current = null;
    setRuns(previous => previous.filter(run => run.options?.cloud !== true));
  }, []);
  useCloudScopeReset(editorMode ? cloudLogsKey : undefined, clearCloudRunScope);
  useLayoutEffect(() => {
    const activePollers = pollers.current;
    const sources = canvasSources.current;
    const timers = reconcileTimers.current;
    return () => {
      generation.current += 1;
      // The editor stops following these runs, so their messages go quietly
      // instead of waiting for an end they will never hear of.
      runFeedback.onCleared(runFeedback.unfinishedRunIds().filter(runId => activePollers.has(runId)));
      for (const stop of activePollers.values()) stop();
      activePollers.clear();
      sources.clear();
      for (const timer of timers) clearTimeout(timer);
      timers.clear();
    };
  }, [cloudLogsKey, editorMode]);

  const poll = useCallback((runId: string, context?: CloudRunPollContext) => {
    if (!runId || pollers.current.has(runId)) return;
    const startedIn = generation.current;
    const start = () => {
      // Holds the run's place while the poller loads, so that it is started once
      // and a change of account or team ends its message like any other's.
      pollers.current.set(runId, () => {});
      import('../runs/pollCloudRun').then(({ createCloudRunPoller }) => {
        if (startedIn !== generation.current) return;
        pollers.current.delete(runId);
        createCloudRunPoller({
          cloudRunPollers: pollers, cloudRunPollGeneration: generation, setLogs, updateRun, addLog: appendLog, t, teamId,
        })(runId, context);
      }).catch((error: unknown) => {
        logError('cloud.runs.poll', error);
        if (startedIn !== generation.current) return;
        // Without the network neither the poller nor the run's state can be had: try again, as a poll would.
        updateRun(runId, { cloud_monitoring_warning: {
          kind: 'updates-unavailable', message: t('console.actions.cloudStatusUnavailable'),
        } });
        const retry = setTimeout(start, CLOUD_RUN_POLL_VISIBLE_MS);
        pollers.current.set(runId, () => clearTimeout(retry));
      });
    };
    start();
  }, [t, teamId]);

  const rememberSource = useCallback((runId: string, workflow: Workflow) => {
    canvasSources.current.set(runId, cloudRunWorkflowKey(workflow));
  }, []);

  // The hosted editor shows the outputs of the open workflow's cloud runs on
  // its nodes. They are republished from a store subscription, so a run update
  // renders only their readers, not the shell.
  useLayoutEffect(() => {
    const memberTeamId = editorMode && teamMember ? teamId : null;
    if (!memberTeamId) {
      setCloudNodeOutputs({});
      return;
    }
    const publish = () => setCloudNodeOutputs(deriveCloudNodeOutputs(getRuns(), activeWorkflow, memberTeamId));
    publish();
    return subscribeRuns(publish);
  }, [activeWorkflow, editorMode, teamMember, teamId, setCloudNodeOutputs]);

  // After a reload only the open workflow's newest finished run is fetched
  // again for its outputs; the restored summaries are not all downloaded.
  const previewHydrations = useRef(new Set<string>());
  const activeWorkflowId = activeWorkflow.id;
  useEffect(() => {
    if (!editorMode || !teamMember) return;
    const hydrateLatestRun = () => {
      const run = latestCloudRunForWorkflow(getRuns(), activeWorkflowId);
      if (!run || run.status !== 'completed' || run.cloud_outputs !== undefined) return;
      const key = `${generation.current}:${run.run_id}`;
      if (previewHydrations.current.has(key)) return;
      previewHydrations.current.add(key);
      poll(run.run_id, { workflow_id: run.workflow_id, workflow_name: run.workflow_name, start_time: run.start_time });
    };
    hydrateLatestRun();
    return subscribeRuns(hydrateLatestRun);
  }, [activeWorkflowId, editorMode, teamMember, poll]);

  // `follow`: a run to poll even when it has already ended, so that its end is
  // reported (the run of a lost submission that has been found again), and the
  // workflow it was started from when that is not its cloud row (a desktop tab).
  const registerSummaries = useCallback((summaries: RunSummary[], follow?: { runId: string; workflowId?: string }) => {
    // Registration prepends; newest-first API results are reversed so the most
    // recent runs stay at the top of the Runs panel.
    for (const summary of [...summaries].reverse()) {
      const followed = summary.id === follow?.runId;
      const restored = restoredRecord(summary);
      if (followed && follow?.workflowId) restored.workflow_id = follow.workflowId;
      const going = !isTerminalCloudStatus(summary.status);
      // A run this person submitted is theirs here too (after a reload, from
      // another device): Stop reaches it and the poller tells how it ends. One
      // that has ended already is history, not news. Inside an MCP host the
      // host's runs stay the host's.
      if (going && summary.mine === true && !getMcpRuntime()) rememberOwnRun(summary.id);
      addRun(restored);
      if (going || followed) {
        poll(summary.id, {
          workflow_id: restored.workflow_id, workflow_name: restored.workflow_name, start_time: restored.start_time,
        });
      }
    }
  }, [poll]);

  const reconcileSubmission = useCallback((lostWorkflowId?: string, documentId?: string) => {
    // The hosted editor lists the team's runs as it does after a reload. A
    // desktop lists nobody's runs, so it looks only for its own lost one.
    if (editorMode ? !teamMember : !lostWorkflowId) return;
    const startedIn = generation.current;
    for (const timer of reconcileTimers.current) clearTimeout(timer);
    reconcileTimers.current.clear();
    // The run that submission may have started is this person's own; it is
    // recognised only when nothing else could be it.
    let lost = lostWorkflowId
      ? { workflowId: lostWorkflowId, knownRunIds: new Set(getRuns().map(run => run.run_id)), givenUpAt: Date.now() }
      : null;
    // A timed-out request can still be admitted on the server. The runs are
    // read again a few times; no id is guessed and nothing is submitted again.
    for (const delay of RECONCILE_DELAYS_MS) {
      const timer = setTimeout(() => {
        reconcileTimers.current.delete(timer);
        if (!editorMode && !lost) return;
        void listCloudRunSummaries().then(summaries => {
          if (startedIn !== generation.current) return;
          const found = lost ? lostSubmissionRun(summaries, lost) : null;
          const summary = found ? summaries.find(candidate => candidate.id === found) : undefined;
          if (summary) {
            lost = null;
            claimRun(summary.id, summary.workflowName || '');
          }
          const follow = summary ? { runId: summary.id, workflowId: documentId } : undefined;
          if (editorMode) registerSummaries(summaries, follow);
          else if (summary) registerSummaries([summary], follow);
        }).catch(error => logError('cloud.runs.reconcile', error));
      }, delay);
      reconcileTimers.current.add(timer);
    }
    revealRunsOnStart();
  }, [editorMode, teamMember, registerSummaries]);

  // After a reload the hosted editor lists the team's recent cloud runs and
  // follows the unfinished ones. A run a teammate started is listed, not made
  // this person's; an unfinished one they started is theirs again.
  useEffect(() => {
    if (getMcpRuntime() || !editorMode || !teamMember) return;
    const scope = `${userId}:${teamId}`;
    if (restoredScope.current && restoredScope.current !== scope) {
      setRuns(previous => previous.filter(run => run.options?.cloud !== true));
    }
    restoredScope.current = scope;
    let cancelled = false;
    void listCloudRunSummaries().then(summaries => {
      if (cancelled) return;
      registerSummaries(summaries);
    }).catch(error => { if (!cancelled) logError('cloud.runs.restore', error); });
    return () => { cancelled = true; };
  }, [editorMode, teamMember, userId, teamId, registerSummaries]);

  return useMemo(() => ({
    poll, rememberSource, canvasSources: canvasSources.current, reconcileSubmission,
  }), [poll, rememberSource, reconcileSubmission]);
}
