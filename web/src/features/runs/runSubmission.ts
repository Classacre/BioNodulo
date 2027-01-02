// Starting runs. Every way of starting one from the editor (Run, Run selected,
// a sample sheet, and the desktop's Run on Cloud) is one call of
// submitWorkflowRun: pass the run gate (an input nothing fills stops it), let
// the engine check the workflow, ask for its parameters, settle what this
// computer lacks, stage the inputs of a cloud run, submit, and register what
// was queued as this person's run. A run started on this person's behalf
// outside that path is made theirs with claimRun: a cloud submission whose
// answer was lost, and through claimEngineRun, which also lists it under its
// workflow, a run this computer's engine queued for the assistant or a due
// trigger.

import type { CloudMissingFile, RunCompute, RunInputs } from '@bionodulo/contract';
import { getDefaultStore } from 'jotai';
import type { AIChatStep } from '../../api/aiChat';
import { ApiError, apiGet } from '../../api/client';
import type { RunOptions } from '../../api/runs';
import { CloudRunSubmissionError, FormerAccountRunError } from '../../api/website';
import type { SampleSheetRun } from '../../components/modals/BatchSampleSheetModal';
import type { WorkflowValidation } from '../../hooks/workflow/useWorkflowValidation';
import i18n from '../../i18n';
import { getSetting } from '../../settings/store';
import { computeRatesAtom, computeSpecAtom } from '../../state/appAtoms';
import { promptDialog } from '../../state/dialogs';
import { appendLog } from '../../state/logs';
import { toast } from '../../state/notifications';
import { resumeCheckpointAtom, resumeCheckpointsAtom, runQuestionOpenAtom, runSubmittingAtom } from '../../state/runAtoms';
import { logError } from '../../state/logging';
import { addRun, getRuns, updateRun } from '../../state/runs';
import { logTelemetry } from '../../state/telemetry';
import type { ObjectInfo, ResolveReport, RunRecord, Workflow } from '../../types';
import { parseCloudPreviewGraph } from '../../utils/cloudPreview';
import { maybeSuggestCloud } from '../../utils/cloudSuggestion';
import { notifyCodeLoadFailure } from '../../utils/codeLoadNotice';
import { specToRunBody } from '../../utils/computeSpec';
import { isDrawingOnly } from '../../utils/drawingOnly';
import { promptWorkflowRunParameters } from '../../utils/workflowParameters';
import type { CloudRunMonitor } from '../cloudRuns/useCloudRunMonitor';
import { confirmMissingTools, passesIssueGate, passesLicenseGate, RUN_GATE_TOAST_ID } from '../issues/useRunGate';
import { showConsole } from '../layout/layoutActions';
import { dryRunSummary, runFeedback, type DryRunSummary, type RunNote } from '../runFeedback/runFeedback';
import { workflowLinksHashes, workflowParamsHashes } from '../runFeedback/runResults';
import { workflowDocuments } from '../workflow/documents';
import { foreignContent, queuePauseOf } from './foreignContent';
import type { CloudRunPress } from './desktopInputs';
import { oneSubmissionAtATime } from './oneSubmissionAtATime';
import { rememberOwnRun } from './runOwnership';
import { revealRunsOnStart } from './runProgress';

const store = getDefaultStore();

/** One press of a run control, and the workflow it was pressed on. */
export interface RunRequest {
  workflow: Workflow;
  /**
   * Where the runs go: this computer's engine, or the cloud runner (Run in the
   * hosted editor, Run on Cloud on the desktop).
   */
  mode: 'local' | 'cloud';
  /** Run selected: only these nodes and what they need. */
  targetNodes?: string[];
  /** Copies of the run to queue, each named "<name> (i/n)". */
  batch?: number;
  /** Ask the engine for its plan instead of running. */
  dryRun?: boolean;
  /** The checkpoint chosen for the workflow. The first run queued from it takes the choice away; a dry run and a refused press keep it. */
  resumeCheckpoint?: Record<string, unknown>;
  /** A sample sheet: one run per row, each with its own workflow, name and parameters. */
  samples?: SampleSheetRun[];
  /**
   * 'auto' when no one pressed anything: a queue mode started the run after an
   * edit or a finished run. Such a run is refused quietly by the issue and tools
   * gates instead of opening Issues or asking a question, and never sent for a
   * tab the queue modes are paused for (features/runs/foreignContent).
   */
  trigger?: 'auto';
  /** The person chose to run although the engine could not check the workflow. */
  unchecked?: boolean;
}

/** What starting a run needs from the editor it was started in. */
export interface RunSubmissionHost {
  editorMode: boolean;
  objectInfo: ObjectInfo;
  /**
   * Has the engine check the workflow and lists what it finds in Issues, or
   * with target nodes checks only what a run of them executes. `unavailable`
   * when the check could not be made.
   */
  validate: (workflow: Workflow, targetNodes?: readonly string[]) => Promise<WorkflowValidation>;
  /** The open tab's workflow now, for a run that is started later than it was asked for. */
  openWorkflow?: () => Workflow;
  /** What the workflow needs installed on this computer; null when that could not be found out. */
  resolve: (workflow: Workflow) => Promise<ResolveReport | null>;
  /** Sends one run to this computer's engine, or through the tab's cloud save queue to the cloud runner. */
  submit: (workflow: Workflow, options: RunOptions) => Promise<RunRecord>;
  cloudRuns: Pick<CloudRunMonitor, 'poll' | 'rememberSource' | 'reconcileSubmission'>;
  /** The desktop's Run on Cloud, offered once to a Windows user whose run goes to this computer. */
  runOnCloud?: () => void;
}

type RunKind = 'run' | 'selection' | 'sampleSheet' | 'runOnCloud';

function kindOf(request: RunRequest, editorMode: boolean): RunKind {
  if (request.samples) return 'sampleSheet';
  if (request.targetNodes) return 'selection';
  return request.mode === 'cloud' && !editorMode ? 'runOnCloud' : 'run';
}

/** How a request that failed is reported: each way of starting runs keeps its own words. */
const FAILURE: Record<RunKind, { titleKey?: string; logKey?: string; logRunId: string; openConsole: boolean }> = {
  run: { titleKey: 'console.actions.runFailedTitle', logKey: 'console.actions.runFailedLog', logRunId: 'workflow', openConsole: true },
  selection: { logKey: 'console.actions.selectedRunFailedLog', logRunId: 'workflow', openConsole: true },
  sampleSheet: {
    titleKey: 'console.actions.sampleSheetBatchFailed', logKey: 'console.actions.sampleSheetBatchFailedLog',
    logRunId: 'workflow', openConsole: false,
  },
  runOnCloud: { titleKey: 'console.actions.cloudRunFailed', logRunId: 'cloud', openConsole: true },
};

/** The nodes a run of `workflow` executes: notes, frames and reroutes only draw. */
export function workflowExecutionPlan(workflow: Workflow, targetNodes?: string[]): string[] {
  const executable = workflow.nodes
    .filter(node => !isDrawingOnly(node))
    .map(node => node.id);
  if (!targetNodes || targetNodes.length === 0) return executable;
  const targets = new Set(targetNodes);
  return executable.filter(nodeId => targets.has(nodeId));
}

/** The record of a run that was just queued: pending, nothing run yet. */
export function pendingRunRecord(
  run: Pick<RunRecord, 'run_id' | 'workflow_id' | 'workflow_name' | 'execution_plan'> & Partial<RunRecord>,
): RunRecord {
  return {
    status: 'pending', node_statuses: [], node_outputs: {}, previews: {}, artifacts: {},
    start_time: new Date().toISOString(), ...run,
  };
}

/**
 * A run started on this person's behalf where the editor did not submit it
 * itself (the assistant, a due trigger, a lost cloud submission found again):
 * from now on it is theirs, so Stop reaches it and its end raises a message.
 */
export function claimRun(runId: string, name = '', note?: RunNote): void {
  rememberOwnRun(runId);
  runFeedback.onSubmitted(runId, name, note);
}

const ENGINE_STATUS: Record<string, RunRecord['status']> = {
  pending: 'pending', queued: 'pending', running: 'running', completed: 'completed',
  error: 'error', failed: 'error', cancelled: 'cancelled',
};

/**
 * A run this computer's engine queued on this person's behalf (the assistant,
 * a due trigger): claimed, and listed as a run of the workflow it runs. Only
 * the engine knows that workflow, and its events do not name it, so the run's
 * record is read once.
 */
export async function claimEngineRun(runId: string, name = ''): Promise<void> {
  claimRun(runId, name);
  let data: unknown;
  try {
    data = await apiGet<unknown>(`/api/runs/${encodeURIComponent(runId)}`);
  } catch (err) {
    logError('runs.claim.read', err);
    return;
  }
  if (!data || typeof data !== 'object') return;
  const stored = data as Record<string, unknown>;
  const text = (value: unknown) => (typeof value === 'string' && value ? value : undefined);
  const workflowId = text(stored.workflow_id);
  const workflowName = name || text(stored.workflow_name);
  const plan = Array.isArray(stored.execution_plan) ? stored.execution_plan.filter((id): id is string => typeof id === 'string') : [];
  const status = ENGINE_STATUS[String(stored.status)];
  const known = getRuns().some(run => run.run_id === runId);
  // A record only moves forward (state/runs mergeRunRecord): an end its
  // events already told is not undone by this older read.
  updateRun(runId, {
    ...(workflowId ? { workflow_id: workflowId } : {}),
    ...(workflowName ? { workflow_name: workflowName } : {}),
    execution_plan: plan,
    ...(status ? { status } : {}),
    ...(known ? {} : { start_time: new Date().toISOString() }),
  });
}

/** The assistant's tools that queue a run; the run they queue is this person's. */
const ASSISTANT_RUN_TOOLS = new Set(['run_workflow', 'retry_run']);

/**
 * The run a successful run tool of the assistant queued, made this person's
 * as if they had pressed Run (the tool result carries its id). A run_workflow
 * run is named after the workflow the assistant ran; a retry keeps the name
 * its record brings.
 */
export function claimAssistantRun(step: Pick<AIChatStep, 'type' | 'status' | 'name' | 'result'>, workflowName: string): void {
  if (step.type !== 'tool_result' || step.status === 'error' || !step.name || !ASSISTANT_RUN_TOOLS.has(step.name)) return;
  const payload = step.result?.result;
  const runId = payload && typeof payload === 'object' ? (payload as Record<string, unknown>).run_id : undefined;
  if (typeof runId === 'string' && runId) void claimEngineRun(runId, step.name === 'run_workflow' ? workflowName : '');
}

/** The one place a run this person just started enters the run list. `note`: what its progress message says besides. */
export function registerRun(run: RunRecord, note?: RunNote): void {
  claimRun(run.run_id, run.workflow_name, note);
  addRun(run);
}

/**
 * Whether the engine finds that the workflow can run. Otherwise its errors are
 * listed on the nodes they concern; what the editor can find itself (an input
 * nothing fills) the run gate has already stopped. A check that could not be
 * made stops the run too, and the person may start it all the same.
 */
async function passesEngineCheck(request: RunRequest, host: RunSubmissionHost): Promise<boolean> {
  if (request.unchecked) return true;
  const { workflow, targetNodes } = request;
  const validation = await (targetNodes ? host.validate(workflow, targetNodes) : host.validate(workflow));
  if (validation.valid !== false) return true;
  if (validation.unavailable) {
    const runAnyway = () => {
      // As the tab is by then, if it is still open.
      const open = host.openWorkflow?.();
      void submitWorkflowRun({
        ...request, workflow: open && open.id === workflow.id ? open : workflow, trigger: undefined, unchecked: true,
        // The choice as it is by then too: it may have been cleared, replaced or used.
        resumeCheckpoint: request.resumeCheckpoint && store.get(resumeCheckpointsAtom)[workflow.id ?? '']?.checkpoint,
      }, host);
    };
    toast.warning(i18n.t('console.actions.uncheckedTitle'), {
      id: RUN_GATE_TOAST_ID, message: i18n.t('console.actions.uncheckedMessage'), duration: 0,
      actions: [{ label: i18n.t('console.actions.runAnyway'), onClick: runAnyway, dismiss: true }],
    });
    return false;
  }
  const { refuseWithErrors } = await import('./runRefusal');
  const quiet = request.trigger === 'auto';
  if (refuseWithErrors(validation, workflow, host.objectInfo, { part: Boolean(targetNodes), quiet })) return false;
  toast.error(i18n.t('console.actions.validationFailed', { count: validation.errors.length }), {
    message: String(validation.errors[0]),
  });
  return false;
}

/** The values of the workflow's run parameters; null when the person cancelled. */
async function promptParameters(workflow: Workflow): Promise<Record<string, unknown> | null> {
  if (!workflow.parameters?.length) return {};
  store.set(runQuestionOpenAtom, true);
  try {
    return await promptWorkflowRunParameters(workflow.parameters, promptDialog, {
      title: i18n.t('parameters.runPromptTitle'),
      message: parameter => (parameter.description
        ? `${parameter.name} (${parameter.type}) — ${parameter.description}`
        : `${parameter.name} (${parameter.type})`),
      confirmLabel: i18n.t('parameters.runPromptConfirm'),
      cancelLabel: i18n.t('parameters.runPromptCancel'),
    });
  } finally {
    store.set(runQuestionOpenAtom, false);
  }
}

/**
 * The local files a cloud run reads, as uploads the cloud runner can fetch.
 * The hosted editor's inputs are already uploads, which must be verified; a
 * desktop asks, names its workspace files and uploads them now. A file the
 * editor cannot send refuses the run here. Undefined with `press` halted when
 * the person answered no or pressed Stop: the press is then over.
 */
export async function stageCloudRunInputs(
  workflow: Workflow,
  parameters: Record<string, unknown>,
  { editorMode, objectInfo }: Pick<RunSubmissionHost, 'editorMode' | 'objectInfo'>,
  press: CloudRunPress = { halted: false, stopped: new Promise(() => {}) },
): Promise<RunInputs | undefined> {
  return editorMode
    ? (await import('./hostedInputs')).stageHostedRun(workflow, parameters, objectInfo)
    : (await import('./desktopInputs')).stageDesktopRun(workflow, parameters, objectInfo, press);
}

/**
 * Whether a run on this computer has all its files here. A step may hold the
 * key of a cloud file: the run is then refused with where to save the file,
 * without a word when nobody pressed anything.
 */
async function hasItsFilesHere(request: RunRequest, runs: readonly PlannedRun[], host: RunSubmissionHost): Promise<boolean> {
  if (!JSON.stringify(request.samples ?? [request.workflow, runs[0].parameters]).includes('uploads/')) return true;
  return (await import('./cloudFileRefusal')).hasNoCloudOnlyFile(runs, host.objectInfo, request);
}

interface PlannedRun {
  workflow: Workflow;
  name: string;
  parameters?: Record<string, unknown>;
}

function plannedRuns(request: RunRequest, parameters: Record<string, unknown>): PlannedRun[] {
  if (request.samples) {
    return request.samples.map(sample => ({ workflow: sample.workflow, name: sample.name, parameters: sample.parameters }));
  }
  const name = request.workflow.name || i18n.t('common.untitled');
  if (request.targetNodes) {
    return [{ workflow: request.workflow, name: `${name} (${i18n.t('workflowNaming.selectionSuffix')})`, parameters }];
  }
  const count = request.dryRun ? 1 : Math.max(1, Math.min(99, request.batch ?? 1));
  return Array.from({ length: count }, (_, index) => ({
    workflow: request.workflow, name: count > 1 ? `${name} (${index + 1}/${count})` : name, parameters,
  }));
}

function runOptions(request: RunRequest, kind: RunKind, planned: PlannedRun, inputs: RunInputs | undefined, machine?: RunCompute): RunOptions {
  const cloudRow = kind === 'sampleSheet' && request.mode === 'cloud';
  const wholeWorkflow = kind === 'run' || kind === 'runOnCloud' || cloudRow;
  return {
    name: planned.name,
    parameters: planned.parameters,
    // The cloud runner has no cache switch and refuses the option.
    ...(request.mode === 'cloud' ? { forceCloud: true } : { no_cache: !getSetting('bionodulo.cacheEnabled') }),
    ...(request.targetNodes ? { target_nodes: request.targetNodes } : {}),
    ...(kind === 'run' ? { dry_run: request.dryRun, resume_checkpoint: request.resumeCheckpoint } : {}),
    ...(wholeWorkflow ? { compute: machine ?? specToRunBody(store.get(computeSpecAtom), store.get(computeRatesAtom)), inputs } : {}),
    ...(kind === 'sampleSheet' ? { sheetRow: true } : {}),
  };
}

/** Logs the plan of a dry run and says what it would do; a plan the engine could not make is a failure. */
async function reportDryRun(result: RunRecord): Promise<DryRunSummary> {
  // The secret-name rule loads on first use: it is not needed before the first paint.
  const { redactSecrets } = await import('../../utils/redaction');
  const preview = result as Omit<RunRecord, 'status'> & {
    status: string;
    execution_order?: string[];
    nodes?: unknown;
    resume_checkpoint?: unknown;
    workflow_parameters?: Record<string, unknown>;
  };
  if (preview.status === 'failed') throw new Error(preview.error || i18n.t('console.actions.runFailedTitle'));
  const executionOrder = Array.isArray(preview.execution_order)
    ? preview.execution_order
    : (Array.isArray(preview.execution_plan) ? preview.execution_plan : []);
  appendLog({
    run_id: result.run_id,
    node_id: 'engine',
    level: 'info',
    message: i18n.t('console.actions.dryRunPreviewLog', {
      count: executionOrder.length,
      nodeWord: i18n.t('console.nodesCount', { count: executionOrder.length }),
      plannedWord: i18n.t(executionOrder.length === 1
        ? 'console.actions.dryRunPreviewPlannedOne'
        : 'console.actions.dryRunPreviewPlannedMany'),
    }),
    detail: JSON.stringify(redactSecrets({
      execution_order: executionOrder,
      nodes: preview.nodes ?? {},
      workflow_parameters: preview.workflow_parameters ?? {},
      resume_checkpoint: preview.resume_checkpoint ?? null,
    }), null, 2),
    timestamp: new Date().toISOString(),
  });
  const summary = dryRunSummary(preview.nodes, executionOrder.length);
  if (Array.isArray(preview.nodes) && preview.nodes.some(node => node?.environment_missing)) {
    try {
      summary.message = (await import('./dryRunStops')).reportDryRunStops(result.run_id, preview.nodes);
    } catch (err) {
      // The dry run worked: its counts are told without the names.
      logError('run.dryRunStops', err);
    }
  }
  return summary;
}

/**
 * Lists a queued run as this person's; a cloud run is also followed until it
 * ends. Returns the id it listed the run under, if any.
 */
function registerSubmitted(result: RunRecord, planned: PlannedRun, request: RunRequest, host: RunSubmissionHost, note?: RunNote): string | undefined {
  const { workflow } = planned;
  const name = result.workflow_name || planned.name;
  const cloud = result as RunRecord & { cloud?: boolean; cloud_workflow_id?: string };
  if (!cloud.cloud) {
    registerRun(pendingRunRecord({
      run_id: result.run_id, workflow_id: workflow.id, workflow_name: name,
      execution_plan: workflowExecutionPlan(workflow, request.targetNodes),
      node_params_hash: workflowParamsHashes(workflow),
      node_links_hash: workflowLinksHashes(workflow),
    }));
    return result.run_id;
  }
  appendLog({
    run_id: result.run_id || 'cloud',
    node_id: 'engine',
    level: 'info',
    message: i18n.t('console.actions.cloudRunSubmitted'),
    timestamp: new Date().toISOString(),
  });
  if (!result.run_id) return undefined;
  const executionPlan = workflowExecutionPlan(workflow);
  host.cloudRuns.rememberSource(result.run_id, workflow);
  registerRun(pendingRunRecord({
    run_id: result.run_id, workflow_id: workflow.id, workflow_name: name, execution_plan: executionPlan,
    options: { cloud: true, ...(host.editorMode ? {} : { cloudWorkflowId: cloud.cloud_workflow_id }) },
    cloud_preview_graph: parseCloudPreviewGraph(workflow),
    node_params_hash: workflowParamsHashes(workflow),
    node_links_hash: workflowLinksHashes(workflow),
  }), note);
  // Its end is reported from the polled snapshot, as a local run's events report theirs.
  host.cloudRuns.poll(result.run_id, { workflow_id: workflow.id, workflow_name: workflow.name, execution_plan: executionPlan });
  return result.run_id;
}

/** The website's refusal for files the cloud does not have, in words; null when their code cannot be loaded (its own sentence is then shown). */
async function describeRefusedFiles(missing: readonly CloudMissingFile[], workflow: Workflow, host: RunSubmissionHost, afterStart: boolean) {
  try {
    return (await import('./cloudFileRefusal')).describeMissingFiles(missing, workflow, host, { afterStart });
  } catch (err) {
    // The refusal is told in the website's words; Reload brings the code that names the steps.
    if (!notifyCodeLoadFailure(err)) logError('run.missingFiles', err);
    return null;
  }
}

/** Words for a reason a sample sheet stopped at this row; the reason as it is when their code cannot be loaded, and for any other run. */
async function wordsForRow(row: SampleSheetRun | undefined): Promise<(reason: string) => string> {
  if (!row) return reason => reason;
  try {
    const { sheetStoppedAt } = await import('./hostedInputs');
    return reason => sheetStoppedAt(row, reason);
  } catch (err) {
    if (!notifyCodeLoadFailure(err)) logError('run.sheetRow', err);
    return reason => reason;
  }
}

/**
 * Tells the person why runs did not start. A failure after a run was queued
 * is the editor's own follow-up going wrong, not a failed run, and a cloud
 * request whose answer was lost may have started one: neither is called a
 * failure, so nobody hunts a problem that does not exist or submits twice.
 * Code of the editor that could not be fetched (a tab from before an update)
 * is said to be that, with Reload.
 */
async function reportSubmissionError(
  err: unknown, kind: RunKind, submitted: boolean, host: RunSubmissionHost, request: RunRequest, press: Sending,
): Promise<void> {
  if (notifyCodeLoadFailure(err)) return;
  const { workflow } = request;
  if (err instanceof FormerAccountRunError) {
    // Not a failure: a run is going, in an account this editor no longer shows.
    const message = await import('./cloudRunTrouble').then(words => words.tellFormerAccountRun(workflow.name, press.row), (failed: unknown) => {
      if (!notifyCodeLoadFailure(failed)) throw failed;
      return err.message;
    });
    appendLog({ run_id: 'cloud', node_id: 'engine', level: 'warn', message, timestamp: new Date().toISOString() });
    return;
  }
  let message = err instanceof Error ? err.message : String(err);
  if (err instanceof ApiError) {
    try {
      const { readRefusal, refusalText, refuseWithErrors } = await import('./runRefusal');
      message = refusalText(err);
      const refusal = readRefusal(err);
      // The rows of a sample sheet hold values of their own, not the ones on the canvas.
      if (refusal && !submitted && kind !== 'sampleSheet' && refuseWithErrors(
        refusal, workflow, host.objectInfo, { part: kind === 'selection', quiet: request.trigger === 'auto' },
      )) return;
    } catch (failed) {
      if (notifyCodeLoadFailure(failed)) return;
      throw failed;
    }
  }
  const outcomeUnknown = err instanceof CloudRunSubmissionError && err.outcomeUnknown;
  if (outcomeUnknown) {
    host.cloudRuns.reconcileSubmission(err.workflowId, workflow.id, { sentAt: press.sentAt, stopped: press.stoppedSince });
  } else if (err instanceof CloudRunSubmissionError) host.cloudRuns.reconcileSubmission(undefined, undefined);
  const failure = FAILURE[kind];
  // A row of a sheet is refused by itself: rows before it may have started, and the files are those of its own workflow.
  const { row } = press;
  const missingFiles = (row || !submitted) && err instanceof CloudRunSubmissionError ? err.missingFiles : undefined;
  const refused = missingFiles?.length ? await describeRefusedFiles(missingFiles, row?.workflow ?? workflow, host, submitted) : null;
  const atRow = await wordsForRow(outcomeUnknown ? undefined : row);
  let level: 'warn' | 'error' = 'warn';
  let line: string;
  const stopped = outcomeUnknown && press.stoppedSince();
  // A sample sheet that stops part-way reports the sheet as failed: some of its rows did not run.
  if (submitted && kind !== 'sampleSheet' && !stopped) {
    line = i18n.t('console.actions.runSubmittedButFollowUpFailed', { message });
    toast.warning(i18n.t('console.actions.runQueued'), { message: line });
  } else if (outcomeUnknown) {
    const title = i18n.t('console.actions.submissionUnknownTitle');
    const detail = i18n.t('console.actions.submissionUnknownMessage', { message });
    const warn = () => { toast.warning(title, { message: detail }); };
    // Not awaited: Stop waits until this press is over.
    if (stopped) void import('../cloudRuns/lostRunNotices').then(notices => notices.lostAfterStop(workflow.name), warn);
    else warn();
    line = `${title}. ${detail}`;
  } else if (refused) {
    level = 'error';
    toast.error(refused.title, { message: atRow(refused.message) });
    line = atRow(refused.line);
  } else {
    level = 'error';
    if (kind === 'runOnCloud') message = await import('./cloudRunTrouble').then(words => words.accountTrouble(err), () => null) ?? message;
    message = atRow(message);
    if (failure.titleKey) toast.error(i18n.t(failure.titleKey), { message });
    // The message names the first files of a refusal, the console all of them.
    if (err instanceof Error && 'line' in err && typeof err.line === 'string') message = err.line;
    line = failure.logKey ? i18n.t(failure.logKey, { message }) : message;
  }
  appendLog({ run_id: failure.logRunId, node_id: 'engine', level, message: line, timestamp: new Date().toISOString() });
  if (failure.openConsole) showConsole();
}

/**
 * The press whose runs are being sent. Stop halts it: no run of it is sent
 * after that, and the one already on its way is listed when its answer comes,
 * for Stop to cancel. Each awaited step of the press checks it.
 */
interface Sending {
  workflowId: string;
  /** Runs not sent yet, the one on its way included. */
  left: number;
  halted: boolean;
  /** Settles at Stop: a step that waits for something else than the engine (an install) ends then. */
  stopped: Promise<void>;
  stop: () => void;
  /** Settles when the press has sent everything it is going to send. */
  settled: Promise<void>;
  /** When the last run was sent, by this computer's clock. */
  sentAt: number;
  /** The machine the person said yes to, and what the started run's message says besides (the desktop's Run on Cloud). */
  machine?: RunCompute;
  note?: RunNote;
  /** The row of a sample sheet being sent, until its run exists. */
  row?: SampleSheetRun;
  /** The cloud run being sent; settles once it is in the run list, or its answer is known to be lost or a refusal. */
  onItsWay: Promise<void> | null;
  /** Whether a Stop of the workflow went ahead since the press began, also after it was over. */
  stoppedSince: () => boolean;
}

let sending: Sending | null = null;

/**
 * How many Stops of each workflow went ahead. A Stop is for every press that
 * began before it, also one that is over because its answer was lost: the run
 * it may have started is then cancelled when it turns up.
 */
const stopCounts = new Map<string, number>();
const stopsOf = (workflowId: string) => stopCounts.get(workflowId) ?? 0;

/** Settles once the cloud run that a press on `workflowId` is sending is in the run list, or did not start; null when none is out. */
export function cloudRunOnItsWay(workflowId: string | undefined): Promise<void> | null {
  return sending && sending.workflowId === workflowId ? sending.onItsWay : null;
}

/** Runs of a press on `workflowId` that are still to be sent (the one on its way included); 0 when none is being sent. */
export function runsLeftToSend(workflowId: string): number {
  return sending?.workflowId === workflowId && !sending.halted ? sending.left : 0;
}

/**
 * Stops sending the runs of a press on `workflowId`. Resolves once the run on
 * its way, if any, has its answer and is in the run list; null when no press
 * on that workflow is sending. Called only for a Stop that goes ahead.
 */
export function haltSubmission(workflowId: string): Promise<void> | null {
  stopCounts.set(workflowId, stopsOf(workflowId) + 1);
  if (sending?.workflowId !== workflowId) return null;
  sending.halted = true;
  sending.stop();
  return sending.settled;
}

/** The ways of starting runs that run all of the tab: the person has run what it holds. */
const RUNS_WHOLE_TAB: ReadonlySet<RunKind> = new Set(['run', 'runOnCloud', 'sampleSheet']);

/** Takes away the checkpoint a run was just queued from: it counts for one press. One chosen since the press stays. */
function spendCheckpoint({ workflow, resumeCheckpoint }: RunRequest): void {
  const id = workflow.id ?? '';
  if (resumeCheckpoint && store.get(resumeCheckpointsAtom)[id]?.checkpoint === resumeCheckpoint) store.set(resumeCheckpointAtom, null, id);
}

/** The ids of the runs this press listed as this person's, in the order they were sent. */
async function submitOnce(request: RunRequest, host: RunSubmissionHost): Promise<string[]> {
  const started: string[] = [];
  if (request.samples?.length === 0 || request.targetNodes?.length === 0) return started;
  const kind = kindOf(request, host.editorMode);
  const { workflow } = request;
  // Content a room or the assistant put into the tab is run by a press, never by a queue mode.
  if (request.trigger === 'auto' && queuePauseOf(workflow.id)) return started;
  const seenAt = foreignContent.stamp();
  let settle = () => {};
  let stop = () => {};
  const workflowId = workflow.id ?? '';
  const stopsBefore = stopsOf(workflowId);
  const press: Sending = {
    workflowId, left: 0, halted: false,
    stopped: new Promise<void>(resolve => { stop = resolve; }),
    stop: () => stop(),
    settled: new Promise<void>(resolve => { settle = resolve; }),
    sentAt: 0, onItsWay: null,
    stoppedSince: () => stopsOf(workflowId) !== stopsBefore,
  };
  sending = press;
  store.set(runSubmittingAtom, true);
  if (kind === 'run') {
    // Points a Windows user at the cloud once, without delaying the run.
    void maybeSuggestCloud(host.runOnCloud);
    logTelemetry('workflow.run.start', {
      workflow: workflow.name,
      nodes: workflow.nodes?.length ?? 0,
      batch: request.batch ?? 1,
      cacheEnabled: getSetting('bionodulo.cacheEnabled'),
    });
  }
  // Set once a run exists on the server: what fails after that did not fail the run.
  let submitted = false;
  let arrived = () => {};
  try {
    if (request.samples
      ? !(await import('../issues/sheetGate')).passesSheetGate({ workflow, samples: request.samples }, host.objectInfo)
      : !await passesIssueGate(request, host.objectInfo)) return started;
    // Run and Run selected stop here at a workflow the engine says cannot
    // run (Run selected at the part that runs: the selection and what it reads
    // from); the runs of a sample sheet and Run on Cloud are checked where
    // they are submitted.
    if ((kind === 'run' || kind === 'selection') && !await passesEngineCheck(request, host)) return started;
    // A step whose program may be used only for research that is not paid for
    // never goes to the paid cloud; the website refuses it as well.
    if (request.mode === 'cloud' && !await passesLicenseGate(request, host.objectInfo)) return started;
    if (press.halted) return started;
    const parameters = request.samples ? {} : await promptParameters(workflow);
    if (parameters === null || press.halted) return started;
    // The hosted editor's backend never runs workflows: the cloud runner
    // checks and prepares the environment when the run is submitted. A dry
    // run installs nothing.
    if (kind === 'run' && request.mode === 'local' && !request.dryRun
      && !await confirmMissingTools(workflow, host, request.trigger, press.stopped)) return started;
    if (press.halted) return started;
    const inputs = (kind === 'run' || kind === 'runOnCloud') && request.mode === 'cloud' && !request.dryRun
      ? await stageCloudRunInputs(workflow, parameters, host, press)
      : undefined;
    const rowInputs = request.samples && request.mode === 'cloud'
      ? await (await import('./hostedInputs')).stageSheetRows(request.samples, host.objectInfo)
      : null;
    if (press.halted) return started;
    let dryRun: DryRunSummary | null = null;
    const planned = plannedRuns(request, parameters);
    if (request.mode === 'local' && !request.dryRun && !await hasItsFilesHere(request, planned, host)) return started;
    press.left = planned.length;
    for (const [index, next] of planned.entries()) {
      if (press.halted) return started;
      press.row = request.samples?.[index];
      if (request.mode === 'cloud') press.onItsWay = new Promise<void>(resolve => { arrived = resolve; });
      press.sentAt = Date.now();
      const result = await host.submit(next.workflow, runOptions(request, kind, next, rowInputs ? rowInputs[index] : inputs, press.machine));
      press.row = undefined;
      press.left -= 1;
      // Nothing is queued for a dry run, so a later failure is a failed request.
      if (request.dryRun || result.status === 'dry_run') {
        dryRun = await reportDryRun(result);
        continue;
      }
      submitted = true;
      if (kind === 'run') spendCheckpoint(request);
      // Listed even when Stop came while it was on its way, so Stop can cancel it.
      const runId = registerSubmitted(result, next, request, host, press.note);
      if (runId) started.push(runId);
      arrived();
    }
    if (press.halted) return started;
    if (dryRun) {
      runFeedback.onDryRun(dryRun);
      return started;
    }
    if (request.samples) toast.success(i18n.t('console.actions.sampleSheetRunsQueued', { count: request.samples.length }));
    revealRunsOnStart();
  } catch (err) {
    await reportSubmissionError(err, kind, submitted, host, request, press);
  } finally {
    if (sending === press) sending = null;
    arrived();
    if (request.trigger !== 'auto' && RUNS_WHOLE_TAB.has(kind) && started.length > 0 && workflow.id) {
      foreignContent.clear(workflow.id, seenAt, workflowDocuments.isConflicted(workflow.id));
    }
    settle();
    store.set(runSubmittingAtom, false);
  }
  return started;
}

// A press that arrives while a submission is still out does nothing: the Run
// button learns of the submission one render late, and a cloud run is billed.
const submissionInFlight = { current: false };
const submitOnceAtATime = oneSubmissionAtATime(submissionInFlight, submitOnce);

/**
 * Start the runs `request` asks for. Resolves once they are submitted or the
 * attempt failed, to the ids of the runs this press listed as this person's
 * (none when it started nothing, or when another submission was still out).
 */
export async function submitWorkflowRun(request: RunRequest, host: RunSubmissionHost): Promise<string[]> {
  return (await submitOnceAtATime(request, host)) ?? [];
}
