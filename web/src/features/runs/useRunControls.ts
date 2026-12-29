// What the editor's run controls do. Run, Run selected, a sample sheet, Run on
// Cloud and the queue modes' own runs are one submission path
// (runSubmission.ts); the Runs panel's buttons act on the run list; run
// messages name and show nodes the way the canvas does; the canvas paints the
// node states of the open workflow's run. Every handler keeps its identity and
// acts on the open workflow as it is when it is called.
import { useEffect, useLayoutEffect, useMemo, useRef, type RefObject } from 'react';
import { getDefaultStore } from 'jotai';
import type { TFunction } from 'i18next';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import type { WorkflowCanvasRef } from '../../components/canvas/canvasModel';
import type { RunsDrawerHandlers } from '../../components/layout/RunsDrawer';
import { toast } from '../../state/notifications';
import { batchCountAtom, dryRunPreviewAtom, resumeCheckpointsAtom } from '../../state/runAtoms';
import { canvasRunScopeAtom, getRuns, isRunOf, olderRunsAtom, setRuns, updateRun } from '../../state/runs';
import type { ObjectInfo, RunRecord, Workflow } from '../../types';
import type { NodeNaming } from '../../utils/runDisplay';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';
import { locateNode } from '../issues/locateNode';
import { openPanel, showConsole } from '../layout/layoutActions';
import { runFeedback } from '../runFeedback/runFeedback';
import {
  createCancelRunHandler, createClearHistoryHandler, createClearQueueHandler, createDeleteHistoryEntryHandler,
  createLoadRunWorkflowHandler, createMoveRunHandler, createRetryRunHandler,
} from './runActions';
import { showRunInPanel, showRunLog } from './runDetail';
import { submitWorkflowRun, type RunRequest, type RunSubmissionHost } from './runSubmission';

export interface RunControlsInput {
  editorMode: boolean;
  objectInfo: ObjectInfo;
  /** The open tab's workflow, as drawn. */
  workflow: Workflow;
  submission: Pick<RunSubmissionHost, 'validate' | 'resolve' | 'submit'>;
  cloudRuns: CloudRunMonitor;
  /** What Run on Cloud from the desktop needs first: a cloud account, and how to sign in to one. */
  cloudAccount: { signedIn: boolean; configured: boolean; signInDialog: (() => void) | null };
  openCloudWorkflow: (id: string) => Promise<boolean>;
  addWorkflow: (workflow: Workflow) => string;
  canvasRef: RefObject<WorkflowCanvasRef | null>;
  /** Node titles and types of the open tabs, for the Runs panel. */
  nodeNames: ReadonlyMap<string, NodeNaming>;
  t: TFunction;
}

export interface RunControls {
  /**
   * Run: the whole open workflow, with the batch count, dry run and resume
   * checkpoint of the run menu. The checkpoint is for one press: it is gone
   * once a run of it is queued. A dry run and a press that starts nothing keep it.
   */
  run(): Promise<string[]>;
  /** The same run started by a queue mode: refused quietly, never with a panel or a question, and never from a checkpoint. */
  runAuto(): Promise<string[]>;
  runSelected(nodeIds: string[]): Promise<string[]>;
  runSampleSheet(samples: SampleSheetRun[]): Promise<string[]>;
  /** The desktop's Run on Cloud; in the hosted editor every run goes to the cloud. */
  runOnCloud(): Promise<void>;
  /** Cancels the waiting runs of this computer's queue, after one question. */
  clearQueue(): Promise<void>;
  /** What the Runs panel does to runs. */
  panel: RunsDrawerHandlers;
}

const store = getDefaultStore();

/** Changes every list of finished runs: a deleted or cleared run may be one read from the engine's store. */
function updateFinishedRuns(update: (previous: RunRecord[]) => RunRecord[]): void {
  setRuns(update);
  store.set(olderRunsAtom, update);
}

export function useRunControls(input: RunControlsInput): RunControls {
  const latest = useRef(input);
  latest.current = input;
  const { editorMode, objectInfo, workflow, cloudRuns, openCloudWorkflow, addWorkflow, canvasRef, nodeNames } = input;

  const submit = useMemo(() => {
    const host = (): RunSubmissionHost => {
      const now = latest.current;
      return {
        editorMode: now.editorMode, objectInfo: now.objectInfo, ...now.submission, cloudRuns: now.cloudRuns,
        openWorkflow: () => latest.current.workflow,
        runOnCloud: now.editorMode ? undefined : () => { void runOnCloud(); },
      };
    };
    const mode = () => (latest.current.editorMode ? 'cloud' as const : 'local' as const);
    const runOnCloud = async () => {
      const { cloudAccount, editorMode: hosted, t } = latest.current;
      if (!cloudAccount.signedIn) {
        if (cloudAccount.signInDialog) cloudAccount.signInDialog();
        else toast.info(t('console.actions.cloudSignInRequired'));
        openPanel('user');
        return;
      }
      if (!hosted && !cloudAccount.configured) {
        toast.error(t('console.actions.cloudNotConfigured'));
        return;
      }
      await submitWorkflowRun({ workflow: latest.current.workflow, mode: 'cloud' }, host());
    };
    const whole = (more: Pick<RunRequest, 'trigger' | 'resumeCheckpoint'> = {}) => submitWorkflowRun({
      workflow: latest.current.workflow, mode: mode(), batch: store.get(batchCountAtom), dryRun: store.get(dryRunPreviewAtom), ...more,
    }, host());
    /** Retry repeats a run as it was: asks when the open workflow is not that any more, and runs it as it is now if the person wants that. */
    const beforeRepeat = async (run: RunRecord) => {
      const { workflow: open, objectInfo: catalogue } = latest.current;
      const answer = await (await import('./retryQuestion')).askBeforeRetry(run, open, catalogue);
      if (answer === null || answer === 'repeat') return { repeat: answer === 'repeat' };
      const { targetNodes } = answer;
      return { repeat: false, startedInstead: (await submitWorkflowRun({ workflow: open, mode: mode(), targetNodes }, host()))[0] };
    };
    return {
      beforeRepeat,
      run: () => whole({ resumeCheckpoint: store.get(resumeCheckpointsAtom)[latest.current.workflow.id ?? '']?.checkpoint }),
      runAuto: () => whole({ trigger: 'auto' }),
      runSelected: (nodeIds: string[]) => submitWorkflowRun({ workflow: latest.current.workflow, mode: mode(), targetNodes: nodeIds }, host()),
      runSampleSheet: (samples: SampleSheetRun[]) => submitWorkflowRun({ workflow: latest.current.workflow, mode: mode(), samples }, host()),
      runOnCloud,
      clearQueue: createClearQueueHandler({ getRuns, setRuns }),
    };
  }, []);

  const loadRunWorkflow = useMemo(() => createLoadRunWorkflowHandler({
    openCloudWorkflow, pollCloudRun: cloudRuns.poll, addWorkflow, editorMode, canvasRef,
  }), [openCloudWorkflow, cloudRuns.poll, addWorkflow, editorMode, canvasRef]);
  const retryRun = useMemo(() => createRetryRunHandler({
    openCloudWorkflow, pollCloudRun: cloudRuns.poll, beforeRepeat: submit.beforeRepeat,
  }), [openCloudWorkflow, cloudRuns.poll, submit]);
  const panel = useMemo<RunsDrawerHandlers>(() => ({
    onCancelRun: createCancelRunHandler({ updateRun }),
    onRetryRun: retryRun,
    onLoadRunWorkflow: loadRunWorkflow,
    // The hosted editor has no queue of its own to reorder, clear or forget.
    onDeleteHistoryEntry: editorMode ? undefined : createDeleteHistoryEntryHandler({ setRuns: updateFinishedRuns }),
    onMoveRun: editorMode ? undefined : createMoveRunHandler({ getRuns, setRuns }),
    onClearQueue: editorMode ? undefined : submit.clearQueue,
    onClearHistory: editorMode ? undefined : createClearHistoryHandler({ setRuns: updateFinishedRuns }),
    allowCompare: !editorMode,
    nodeNames,
    objectInfo,
    outputFolders: !editorMode,
    olderRuns: !editorMode,
  }), [retryRun, loadRunWorkflow, editorMode, nodeNames, objectInfo, submit]);

  // The canvas paints the node states of one run (canvasRunAtom); which one
  // depends on the open workflow and the graphs this session's cloud runs were
  // submitted from.
  useLayoutEffect(() => {
    store.set(canvasRunScopeAtom, { workflow, editorMode, cloudSources: cloudRuns.canvasSources });
  }, [workflow, editorMode, cloudRuns.canvasSources]);

  // Run messages name nodes the way the canvas does and can point it at them.
  // A run of another tab may have the same node ids: it is shown in the panel.
  useEffect(() => {
    const runOfOpenTab = (runId: string) => {
      const run = getRuns().find(candidate => candidate.run_id === runId);
      return run && isRunOf(run, latest.current.workflow.id) ? run : undefined;
    };
    runFeedback.setHost({
      nodeTitle: (nodeId, nodeType) => {
        const node = latest.current.workflow.nodes.find(candidate => candidate.id === nodeId);
        const type = node?.type ?? nodeType;
        return node?.ui?.title || (type ? latest.current.objectInfo[type]?.display_name : undefined) || type;
      },
      showNode: (nodeId, runId) => {
        if (runOfOpenTab(runId)) void locateNode({ nodeId });
        else showRunInPanel(runId);
      },
      showResults: runId => {
        const run = runOfOpenTab(runId);
        const onCanvas = new Set(latest.current.workflow.nodes.map(node => node.id));
        const done = new Set(run?.node_statuses
          .filter(node => node.status === 'completed' || node.status === 'cached')
          .map(node => node.node_id));
        // The last step of the run is where its result is.
        const last = [...(run?.execution_plan ?? [])].reverse().find(nodeId => done.has(nodeId) && onCanvas.has(nodeId));
        if (last) void locateNode({ nodeId: last });
        else showRunInPanel(runId);
      },
      showConsole: (runId, nodeId) => (runId ? showRunLog(runId, nodeId) : showConsole()),
    });
    return () => runFeedback.setHost(null);
  }, []);

  return useMemo(() => {
    const { beforeRepeat: _ofRetry, ...controls } = submit;
    return { ...controls, panel };
  }, [submit, panel]);
}
