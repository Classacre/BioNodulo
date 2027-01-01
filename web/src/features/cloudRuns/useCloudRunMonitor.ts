// Cloud runs execute on the website's workers, which report to the website's
// database. The editor follows a cloud run by polling its state and its event
// log (features/runs/pollCloudRun.ts, loaded with the first run that is
// followed). This slice decides which runs are followed for the open account
// and team: the runs this session submitted, the team's recent runs restored
// after a reload, the runs started elsewhere since, the newest finished run of
// the open workflow (for its outputs), and the run of a submission whose answer
// was lost, which is cancelled instead when the person has pressed Stop since.
// Everything it follows is dropped when the account or team changes.

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import { getDefaultStore, useAtomValue, useSetAtom } from 'jotai';
import type { TFunction } from 'i18next';
import type { RunSummary } from '@bionodulo/contract';
import { cloudWorkflowRevision, getCloudWorkflow, listCloudRunSummaries } from '../../api/website';
import type { CloudInviteSession } from '../../auth/inviteSession';
import { useCloudScopeReset } from '../../hooks/cloud/useCloudLogStorage';
import { getMcpRuntime } from '../../mcp/runtime';
import { authUserAtom, type CloudConfig } from '../../state/appAtoms';
import { cloudNodeOutputsAtom } from '../../state/cloudPreview';
import { logError } from '../../state/logging';
import { appendLog, setLogs } from '../../state/logs';
import { addRun, addRunByStart, getRuns, setRuns, subscribeRuns, updateRun } from '../../state/runs';
import type { RunRecord, Workflow } from '../../types';
import { deriveCloudNodeOutputs, latestCloudRunForWorkflow } from '../../utils/cloudPreview';
import { cloudRunWorkflowKey, isTerminalCloudStatus, mapCloudRunStatus } from '../../utils/cloudRunStatus';
import { CLOUD_RUN_POLL_VISIBLE_MS } from '../../utils/pollingPolicy';
import { runFeedback } from '../runFeedback/runFeedback';
import type { CloudRunPollContext } from '../runs/pollCloudRun';
import { requestCancel } from '../runs/runActions';
import { revealRunsOnStart } from '../runs/runProgress';
import {
  lostSubmissionRun, mayBeLostRun, ownRunIdsAtom, rememberOwnRun, type LostSubmission,
} from '../runs/runOwnership';
import { claimRun, cloudRunOnItsWay } from '../runs/runSubmission';
import { openedFromOutside } from '../workflow/openWorkflow';

/** When the team's runs are read again after a submission whose answer was lost. */
export const RECONCILE_DELAYS_MS = [0, 15_000, 60_000, 120_000] as const;

/** The press whose submission lost its answer. */
export interface LostPress {
  /** When the request was sent, by this computer's clock. */
  sentAt: number;
  /** Whether a Stop of its workflow went ahead since the press, before or after the answer was lost. */
  stopped: () => boolean;
}

export interface CloudRunMonitor {
  /** Follow a cloud run: its status and steps into the run list, its log into the console, until it ends. */
  poll: (runId: string, context?: CloudRunPollContext) => void;
  /**
   * The graph a run of this session was submitted from. The canvas paints a
   * cloud run only while the open graph is still that graph. Call it before
   * the run is added to the list.
   */
  rememberSource: (runId: string, workflow: Workflow) => void;
  /** The graphs remembered by rememberSource and learnSource, keyed by run id. */
  canvasSources: ReadonlyMap<string, string>;
  /**
   * Finds the graph of a run this session did not submit: the saved workflow,
   * unless it was saved again after the run began. Without it the canvas shows
   * nothing of the run until its results are there. It is read when that
   * workflow is open. For the hosted editor, whose tabs are the saved workflows.
   */
  learnSource: (run: SubmittedRun) => void;
  /**
   * The team's recent runs this window does not know yet and did not submit
   * itself; null when that cannot be told now (a submission's answer was lost,
   * and its own readings decide which run is its).
   */
  startedElsewhere: () => Promise<RunSummary[] | null>;
  /**
   * Lists those runs and follows the unfinished ones, as after a reload: a
   * person finds the runs that an AI app connected to their account, another
   * device or a teammate started. False when they cannot be told now.
   */
  takeStartedElsewhere: () => Promise<boolean>;
  /** Lists these runs and follows them until they end; one that has ended is read once more. */
  follow: (runs: RunSummary[]) => void;
  /**
   * A cloud submission failed. When its answer was lost (`lostWorkflowId`, the
   * cloud workflow it submitted), the run it may have started is looked for in
   * the team's runs and, when it is the only candidate the website says this
   * person submitted, taken as theirs: nothing is submitted again. Found, it
   * is listed as a run of `documentId`, the tab it was started from (on the
   * desktop not the cloud row), so the Run button of that tab shows it. A run
   * that is still going and that only stopped presses (`press`) may have
   * started is cancelled instead, by the same request as Stop. A lost run is
   * looked for until it is found or the readings are over, also when a later
   * submission failed meanwhile.
   */
  reconcileSubmission: (lostWorkflowId?: string, documentId?: string, press?: LostPress) => void;
}

type SubmittedRun = Pick<RunSummary, 'id' | 'workflowId' | 'createdAt'>;

/** A submission whose run is still looked for. */
interface LookedFor extends LostSubmission {
  documentId?: string;
  stopped: () => boolean;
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

/**
 * `documentId`: the tab the run was started from, when that is known. On the
 * desktop that tab is not the cloud row, so the row's id is kept beside it, as
 * a submission from here keeps it (registerSubmitted in runSubmission.ts):
 * without it "Open workflow" on a run found again cannot reach the workflow
 * once its tab is closed.
 */
function restoredRecord(summary: RunSummary, documentId?: string, editorMode = false): RunRecord {
  const cloudWorkflowId = !editorMode && summary.workflowId ? { cloudWorkflowId: summary.workflowId } : {};
  return {
    run_id: summary.id, workflow_id: documentId || summary.workflowId || undefined,
    // An empty name keeps a name already captured, or gives a legacy run a
    // stable "Cloud run <id>" label.
    workflow_name: summary.workflowName || '',
    status: mapCloudRunStatus(summary.status), execution_plan: [], node_statuses: [],
    node_outputs: {}, previews: {}, artifacts: {}, options: { cloud: true, ...cloudWorkflowId },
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
  const authUser = useAtomValue(authUserAtom);
  const desktopAccount = !editorMode && authUser?.kind === 'account' ? authUser.id : null;

  const pollers = useRef(new Map<string, () => void>());
  // Restored run metadata has a name and a plan, but not the graph it ran: that
  // is known for the runs this session submitted, and for one whose saved
  // workflow has not changed since (learnSource).
  const canvasSources = useRef(new Map<string, string>());
  // Followed runs whose graph has not been looked for, as their workflow has not been open.
  const sourceless = useRef(new Map<string, SubmittedRun>());
  const reconcileTimers = useRef(new Set<ReturnType<typeof setTimeout>>());
  // Which round of readings is the current one: ending the timers does not end a reading that is already out.
  const reconcileRound = useRef(0);
  const lostPresses = useRef<LookedFor[]>([]);
  // Runs whose late cancel is out: the website still calls them running, and they are not to come back as that.
  const beingCancelled = useRef(new Set<string>());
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
    const unlearned = sourceless.current;
    const timers = reconcileTimers.current;
    return () => {
      generation.current += 1;
      // The editor stops following these runs, so their messages go quietly
      // instead of waiting for an end they will never hear of.
      runFeedback.onCleared(runFeedback.unfinishedRunIds().filter(runId => activePollers.has(runId)));
      for (const stop of activePollers.values()) stop();
      activePollers.clear();
      sources.clear();
      unlearned.clear();
      for (const timer of timers) clearTimeout(timer);
      timers.clear();
      lostPresses.current = [];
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

  const openId = useRef(activeWorkflow.id);
  openId.current = activeWorkflow.id;
  const learnOpen = useCallback((run: SubmittedRun) => {
    const { id, workflowId, createdAt } = run;
    if (!workflowId || !createdAt || workflowId !== openId.current) return;
    sourceless.current.delete(id);
    const startedIn = generation.current;
    void getCloudWorkflow(workflowId).then(workflow => {
      // Saved again since the run was created: that graph is gone. The website
      // goes on with an ended run by the same rule.
      const unchanged = Date.parse(cloudWorkflowRevision(workflow) ?? '') <= Date.parse(createdAt);
      if (!unchanged || startedIn !== generation.current || canvasSources.current.has(id)) return;
      // As a tab holds it: opening moves older input names to today's.
      rememberSource(id, openedFromOutside(workflow).workflow);
      // The canvas looks for its run again when the list changes.
      if (getRuns().some(known => known.run_id === id)) updateRun(id, {});
    }).catch(error => {
      logError('cloud.runs.source', error);
      if (startedIn === generation.current) sourceless.current.set(id, run);
    });
  }, [rememberSource]);
  const learnSource = useCallback((run: SubmittedRun) => {
    if (!editorMode || canvasSources.current.has(run.id)) return;
    sourceless.current.set(run.id, run);
    learnOpen(run);
  }, [editorMode, learnOpen]);
  useEffect(() => { for (const run of [...sourceless.current.values()]) learnOpen(run); }, [activeWorkflow.id, learnOpen]);

  // The outputs of the open workflow's cloud runs are shown on its nodes. They
  // are republished from a store subscription, so a run update renders only
  // their readers, not the shell. The desktop app lists only cloud runs started
  // there, and keeps them when somebody else signs in: each belongs to the account
  // that was signed in when it was listed, and stands on the steps for that one only.
  const accountOfRun = useRef(new Map<string, string | null>());
  useLayoutEffect(() => {
    const memberTeamId = editorMode ? (teamMember ? teamId : null) : undefined;
    if (memberTeamId === null) {
      setCloudNodeOutputs({});
      return;
    }
    const visible = () => {
      const runs = getRuns();
      if (editorMode) return runs;
      const accounts = accountOfRun.current;
      for (const run of runs) if (run.options?.cloud === true && !accounts.has(run.run_id)) accounts.set(run.run_id, desktopAccount);
      return desktopAccount === null ? [] : runs.filter(run => accounts.get(run.run_id) === desktopAccount);
    };
    const publish = () => setCloudNodeOutputs(deriveCloudNodeOutputs(visible(), activeWorkflow, memberTeamId));
    publish();
    return subscribeRuns(publish);
  }, [activeWorkflow, editorMode, teamMember, teamId, desktopAccount, setCloudNodeOutputs]);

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

  // `follow`: runs to poll even when they have already ended, so that their end
  // is reported (the run of a lost submission that has been found again), each
  // with the workflow it was started from when that is known (on the desktop a
  // tab, not the cloud row).
  const registerSummaries = useCallback((summaries: RunSummary[], follow?: ReadonlyMap<string, string | undefined>) => {
    // The website lists the newest first: from the back, so that runs created
    // at the same moment keep its order.
    for (const summary of [...summaries].reverse()) {
      if (beingCancelled.current.has(summary.id)) continue;
      const followed = follow?.has(summary.id) === true;
      const restored = restoredRecord(summary, follow?.get(summary.id), editorMode);
      const going = !isTerminalCloudStatus(summary.status);
      // A run this person submitted is theirs here too (after a reload, from
      // another device): Stop reaches it and the poller tells how it ends. One
      // that has ended already is history, not news. Inside an MCP host the
      // host's runs stay the host's.
      if (going && summary.mine === true && !getMcpRuntime()) rememberOwnRun(summary.id);
      addRunByStart(restored);
      if (going || followed) {
        poll(summary.id, {
          workflow_id: restored.workflow_id, workflow_name: restored.workflow_name, start_time: restored.start_time,
        });
        learnSource(summary);
      }
    }
  }, [poll, editorMode, learnSource]);

  const startedElsewhere = useCallback(async () => {
    const summaries = await listCloudRunSummaries();
    if (lostPresses.current.length > 0) return null;
    // The answer to this window's own submission may come after this list.
    for (const { workflowId } of summaries) await cloudRunOnItsWay(workflowId ?? undefined);
    if (lostPresses.current.length > 0) return null;
    const known = new Set(getRuns().map(run => run.run_id));
    return summaries.filter(summary => !known.has(summary.id));
  }, []);

  const takeStartedElsewhere = useCallback(async () => {
    const startedIn = generation.current;
    const summaries = await startedElsewhere();
    if (!summaries || startedIn !== generation.current) return false;
    registerSummaries(summaries);
    return true;
  }, [registerSummaries, startedElsewhere]);

  const follow = useCallback((runs: RunSummary[]) => {
    registerSummaries(runs, new Map(runs.map(run => [run.id, undefined])));
  }, [registerSummaries]);

  // A stopped run is found, and its end or a refusal tells the rest: the message
  // that it may still start goes, unless another stopped run is looked for.
  // Through the same import that shows it, so that it cannot come up after this.
  const forgetLostNotice = useCallback(() => {
    if (lostPresses.current.some(press => press.stopped())) return;
    void import('./lostRunNotices').then(notices => notices.lostRunFound(), () => undefined);
  }, []);

  // The run of a stopped press has turned up: the request Stop would have sent.
  const cancelLate = useCallback(async (summary: RunSummary, documentId: string | undefined) => {
    const startedIn = generation.current;
    const record = restoredRecord(summary, documentId, editorMode);
    beingCancelled.current.add(record.run_id);
    const cancelled = await requestCancel(record, {
      updateRun: (_runId, patch) => { if (startedIn === generation.current) addRun({ ...record, ...patch }); },
    });
    beingCancelled.current.delete(record.run_id);
    if (startedIn !== generation.current) return;
    if (cancelled) {
      void import('./lostRunNotices').then(notices => {
        runFeedback.onCleared([record.run_id]);
        notices.cancelledLate(record.workflow_name);
      }, () => runFeedback.onCancelled(record.run_id, record.workflow_name || record.run_id));
      return;
    }
    // Refused, with the reason in a message: it goes on, as this person's run, where Stop reaches it.
    forgetLostNotice();
    claimRun(record.run_id, summary.workflowName || '');
    registerSummaries([summary], new Map([[record.run_id, documentId]]));
  }, [editorMode, forgetLostNotice, registerSummaries]);

  /**
   * Looks for the run of every lost press in one reading of the team's runs.
   * A run that only stopped presses may have started is cancelled; any other
   * is claimed. A run the editor knows by now, or one another window of this
   * browser submitted, is not the lost one.
   */
  const settleLostPresses = useCallback((summaries: RunSummary[]) => {
    const lost = lostPresses.current;
    const known = [...getRuns().map(run => run.run_id), ...getDefaultStore().get(ownRunIdsAtom), ...beingCancelled.current];
    const matches = lost.flatMap(press => {
      const id = lostSubmissionRun(summaries, { ...press, knownRunIds: new Set([...press.knownRunIds, ...known]) });
      const summary = summaries.find(candidate => candidate.id === id);
      return summary ? [{ press, summary }] : [];
    });
    const claimed = new Map<string, string | undefined>();
    const cancels = new Map<string, () => Promise<void>>();
    const leave = (gone: readonly LookedFor[]) => {
      lostPresses.current = lostPresses.current.filter(press => !gone.includes(press));
    };
    for (const { press, summary } of matches) {
      if (claimed.has(summary.id) || cancels.has(summary.id)) continue;
      const fits = lost.filter(candidate => mayBeLostRun(summary, candidate));
      const going = fits.find(candidate => !candidate.stopped());
      if (!going && !isTerminalCloudStatus(summary.status)) {
        leave([press]);
        cancels.set(summary.id, () => cancelLate(summary, press.documentId));
        continue;
      }
      // Every press it fits: a second run is never cancelled on a guess.
      leave(fits);
      claimRun(summary.id, summary.workflowName || '');
      claimed.set(summary.id, (going ?? press).documentId);
      if (!going) forgetLostNotice();
    }
    const others = summaries.filter(summary => !cancels.has(summary.id));
    // The hosted editor lists the team's runs, a desktop only the one it found.
    registerSummaries(editorMode ? others : others.filter(summary => claimed.has(summary.id)), claimed);
    for (const cancel of cancels.values()) void cancel();
  }, [cancelLate, editorMode, forgetLostNotice, registerSummaries]);

  const reconcileSubmission = useCallback((lostWorkflowId?: string, documentId?: string, press?: LostPress) => {
    // The hosted editor lists the team's runs as it does after a reload. A
    // desktop lists nobody's runs, so it looks only for its own lost one.
    if (editorMode ? !teamMember : !lostWorkflowId) return;
    const startedIn = generation.current;
    const round = ++reconcileRound.current;
    for (const timer of reconcileTimers.current) clearTimeout(timer);
    reconcileTimers.current.clear();
    // The run that submission may have started is this person's own; it is
    // recognised only when nothing else could be it.
    if (lostWorkflowId) {
      lostPresses.current = [...lostPresses.current, {
        workflowId: lostWorkflowId, documentId, knownRunIds: new Set(getRuns().map(run => run.run_id)),
        givenUpAt: Date.now(), sentAt: press?.sentAt, stopped: press?.stopped ?? (() => false),
      }];
    }
    const over = () => startedIn !== generation.current || round !== reconcileRound.current;
    const read = async () => {
      if (!editorMode && lostPresses.current.length === 0) return;
      try {
        const summaries = await listCloudRunSummaries();
        // The run of a newer press can be in this answer before the editor
        // knows its id: it must not be taken for the lost one.
        for (const { documentId: pressedOn } of lostPresses.current) await cloudRunOnItsWay(pressedOn);
        if (!over()) settleLostPresses(summaries);
      } catch (error) {
        logError('cloud.runs.reconcile', error);
      }
    };
    // A timed-out request can still be admitted on the server. The runs are
    // read again a few times; no id is guessed and nothing is submitted again.
    RECONCILE_DELAYS_MS.forEach((delay, index) => {
      const timer = setTimeout(() => {
        reconcileTimers.current.delete(timer);
        void read().then(() => {
          if (index === RECONCILE_DELAYS_MS.length - 1 && !over()) lostPresses.current = [];
        });
      }, delay);
      reconcileTimers.current.add(timer);
    });
    revealRunsOnStart();
  }, [editorMode, teamMember, settleLostPresses]);

  // After a reload the hosted editor lists the team's recent cloud runs and
  // follows the unfinished ones. A run a teammate started is listed, not made
  // this person's; an unfinished one they started is theirs again. The runs
  // started since are looked for with the open workflow (followSaved.ts).
  useEffect(() => {
    if (getMcpRuntime() || !editorMode || !teamMember) return;
    const scope = `${userId}:${teamId}`;
    if (restoredScope.current && restoredScope.current !== scope) {
      setRuns(previous => previous.filter(run => run.options?.cloud !== true));
    }
    restoredScope.current = scope;
    let cancelled = false;
    listCloudRunSummaries().then(summaries => { if (!cancelled) registerSummaries(summaries); })
      .catch((error: unknown) => { if (!cancelled) logError('cloud.runs.restore', error); });
    return () => { cancelled = true; };
  }, [editorMode, teamMember, userId, teamId, registerSummaries]);

  return useMemo(() => ({
    poll, rememberSource, canvasSources: canvasSources.current, learnSource, startedElsewhere, takeStartedElsewhere, follow, reconcileSubmission,
  }), [poll, rememberSource, learnSource, startedElsewhere, takeStartedElsewhere, follow, reconcileSubmission]);
}
