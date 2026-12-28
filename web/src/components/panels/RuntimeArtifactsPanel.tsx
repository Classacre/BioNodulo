import { useMemo, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { useWorkflowRuntimeArtifacts } from '../../hooks/workflow/useWorkflowRuntimeArtifacts';
import i18n from '../../i18n';
import { logError } from '../../state/logging';
import { openWorkflowIdAtom, openWorkflowNamesAtom } from '../../state/openTab';
import { resumeCheckpointAtom, type ResumeCheckpoint } from '../../state/runAtoms';
import type {
  CheckpointManifestResponse,
  CheckpointRecord,
  PauseRequestRecord,
  ResolveCheckpointInput,
  SubmittedWorkflowTriggerRun,
  WorkflowTriggerRecord,
} from '../../hooks/workflow/useWorkflowRuntimeArtifacts';
import { confirmDialog } from '../ui';
import Icon from '../ui/Icon';
import '../../i18n/locales/en-surfaces/runtimeArtifacts';

interface RuntimeArtifactsPanelProps {
  onClose: () => void;
  /** The checkpoint the next run of the open workflow resumes from. */
  onResumeCheckpointSelect?: (selection: ResumeCheckpoint) => void;
}

interface CheckpointSummary {
  id: string;
  name: string;
  checkpointName?: string;
  runId?: string;
  nodeId?: string;
  resumeManifestSupported?: boolean;
  resumeSupported?: boolean;
}

function valueAsString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value : undefined;
}

function errorDetail(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

function basename(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() || path;
}

function summarizeCheckpoints(manifestResponse: CheckpointManifestResponse | null): CheckpointSummary[] {
  const checkpoints = manifestResponse?.manifest?.checkpoints;
  if (!checkpoints || typeof checkpoints !== 'object' || Array.isArray(checkpoints)) return [];

  return Object.entries(checkpoints as Record<string, unknown>).map(([key, raw]) => {
    const record = raw && typeof raw === 'object' && !Array.isArray(raw)
      ? raw as Record<string, unknown>
      : {};
    const name = valueAsString(record.checkpoint_name)
      || valueAsString(record.name)
      || valueAsString(record.checkpoint_path)
      || basename(key);
    return {
      id: key,
      name: basename(name),
      checkpointName: valueAsString(record.checkpoint_name),
      runId: valueAsString(record.run_id),
      nodeId: valueAsString(record.node_id),
      resumeManifestSupported: typeof record.resume_manifest_supported === 'boolean'
        ? record.resume_manifest_supported
        : manifestResponse.resume_manifest_supported,
      resumeSupported: typeof record.resume_supported === 'boolean'
        ? record.resume_supported
        : manifestResponse.resume_supported,
    };
  });
}

function checkpointResumeBadges(
  t: (key: string) => string,
  resumeManifestSupported?: boolean,
  resumeSupported?: boolean,
): string[] {
  if (resumeSupported === true) return [t('runtimeArtifacts.executorResumeAvailable')];
  if (resumeManifestSupported === true && resumeSupported === false) {
    return [t('runtimeArtifacts.manifestOnly'), t('runtimeArtifacts.executorResumeUnavailable')];
  }
  if (resumeManifestSupported === true) return [t('runtimeArtifacts.manifestOnly')];
  return [];
}

function pauseRuntimeBadges(
  t: (key: string) => string,
  reviewDecisionSupported?: boolean,
  enginePauseSupported?: boolean,
): string[] {
  if (enginePauseSupported === true) return [t('runtimeArtifacts.blockingPauseAvailable')];
  if (reviewDecisionSupported === true && enginePauseSupported === false) {
    return [t('runtimeArtifacts.reviewOnly'), t('runtimeArtifacts.blockingPauseUnavailable')];
  }
  if (reviewDecisionSupported === true) return [t('runtimeArtifacts.reviewOnly')];
  return [];
}

function triggerRuntimeBadges(
  t: (key: string) => string,
  runSubmissionSupported?: boolean,
  durableSchedulerSupported?: boolean,
  pollingFileWatcherSupported?: boolean,
): string[] {
  const durableEvaluationSupported = durableSchedulerSupported === true || pollingFileWatcherSupported === true;
  if (runSubmissionSupported === true) return [t('runtimeArtifacts.durableTriggerEvaluationAvailable')];
  if (runSubmissionSupported === false && !durableEvaluationSupported) {
    return [
      t('runtimeArtifacts.pollableMetadataOnly'),
      t('runtimeArtifacts.runSubmissionUnavailable'),
      t('runtimeArtifacts.doesNotSubmitRuns'),
    ];
  }
  if (durableEvaluationSupported) return [t('runtimeArtifacts.durableTriggerEvaluationAvailable')];
  return [];
}

function pauseStatus(record: PauseRequestRecord): string {
  if (typeof record.status === 'string' && record.status.trim()) return record.status;
  if (record.approved === true) return 'approved';
  if (record.approved === false) return 'rejected';
  return 'waiting';
}

function pauseStatusLabel(status: string, t: (key: string) => string): string {
  if (status === 'approved') return t('runtimeArtifacts.status.approved');
  if (status === 'rejected') return t('runtimeArtifacts.status.rejected');
  if (status === 'waiting') return t('runtimeArtifacts.status.waiting');
  return status;
}

function triggerTypeLabel(value: unknown, t: (key: string) => string): string | undefined {
  const triggerType = valueAsString(value);
  if (!triggerType) return undefined;
  if (triggerType === 'schedule') return t('runtimeArtifacts.triggerTypes.schedule');
  if (triggerType === 'file_watch') return t('runtimeArtifacts.triggerTypes.fileWatch');
  return triggerType;
}

function triggerStatusLabel(value: unknown, t: (key: string) => string): string | undefined {
  const status = valueAsString(value);
  if (!status) return undefined;
  if (status === 'active') return t('runtimeArtifacts.triggerStatuses.active');
  if (status === 'registered') return t('runtimeArtifacts.triggerStatuses.registered');
  return status;
}

function submittedRunStatusLabel(value: unknown, t: (key: string) => string): string | undefined {
  const status = valueAsString(value);
  if (!status) return undefined;
  if (status === 'submitted') return t('runtimeArtifacts.submittedRunStatuses.submitted');
  if (status === 'skipped') return t('runtimeArtifacts.submittedRunStatuses.skipped');
  return status;
}

function pauseTitle(record: PauseRequestRecord, t: (key: string) => string): string {
  return valueAsString(record.message)
    || valueAsString(record.node_id)
    || valueAsString(record.pause_file)
    || t('runtimeArtifacts.pauseRequestFallback');
}

function triggerTitle(record: WorkflowTriggerRecord, t: (key: string) => string): string {
  return valueAsString(record.target_workflow)
    || triggerTypeLabel(record.trigger_type, t)
    || valueAsString(record.trigger_file)
    || t('runtimeArtifacts.triggerFallback');
}

function submittedRunTitle(record: SubmittedWorkflowTriggerRun, t: (key: string) => string): string {
  return valueAsString(record.run_id)
    || valueAsString(record.target_workflow)
    || valueAsString(record.trigger_file)
    || submittedRunStatusLabel(record.status, t)
    || t('runtimeArtifacts.workflowTriggerRunFallback');
}

function submittedRunMeta(record: SubmittedWorkflowTriggerRun, t: (key: string) => string): string {
  const due = valueAsString(record.due_at);
  return [
    valueAsString(record.target_workflow),
    submittedRunStatusLabel(record.status, t),
    // Of a watched folder it is the list of what happened there, as JSON.
    due?.startsWith('[') ? undefined : due,
  ].filter(Boolean).join(' · ');
}

function triggerMeta(record: WorkflowTriggerRecord, t: (key: string) => string): string {
  return [
    triggerTypeLabel(record.trigger_type, t),
    triggerStatusLabel(record.status, t),
  ].filter(Boolean).join(' · ');
}

type Translate = (key: string, values?: Record<string, unknown>) => string;

/** The workflow a trigger holds, null when it starts none: the backend reads it from the same two places. */
function startedWorkflow(record: WorkflowTriggerRecord): { name?: unknown; nodes?: unknown } | null {
  const held = [record.workflow, record.payload?.workflow].find(value => value && typeof value === 'object' && !Array.isArray(value));
  return (held as { name?: unknown; nodes?: unknown } | undefined) ?? null;
}

/** What a trigger starts and when, in one line. Its label is not named: whoever wrote the workflow chose that. */
function triggerEffect(record: WorkflowTriggerRecord, t: Translate): string {
  const workflow = startedWorkflow(record);
  if (!workflow) return t('runtimeArtifacts.startsNothing');
  const starts = t('runtimeArtifacts.starts', {
    workflow: valueAsString(workflow.name) || t('common.untitled'),
    count: Array.isArray(workflow.nodes) ? workflow.nodes.length : Object.keys(workflow.nodes ?? {}).length,
  });
  const event = valueAsString(record.watch_event);
  const due = new Date(valueAsString(record.next_run_at_utc) ?? '');
  const when = record.trigger_type === 'schedule'
    ? t('runtimeArtifacts.whenScheduled', {
      schedule: valueAsString(record.cron_expression) ?? '',
      zone: valueAsString(record.timezone) ?? '',
      due: Number.isNaN(due.getTime()) ? '?' : due.toLocaleString(i18n.language),
    })
    : t(`runtimeArtifacts.whenWatched.${event && ['modify', 'delete', 'move'].includes(event) ? event : 'create'}`, { folder: valueAsString(record.watch_path) ?? '' });
  return `${starts} ${when}`;
}

/** Why a due trigger was left alone, in words where there are some. */
function skipReasonLabel(reason: string, t: Translate): string {
  return reason === 'not_confirmed' ? t('runtimeArtifacts.skippedNotConfirmed') : reason;
}

function checkpointResolveInput(checkpoint: CheckpointSummary): ResolveCheckpointInput {
  if (checkpoint.checkpointName) return { checkpoint_name: checkpoint.checkpointName };
  if (checkpoint.runId && checkpoint.nodeId) return { run_id: checkpoint.runId, node_id: checkpoint.nodeId };
  return { checkpoint_name: checkpoint.name };
}

function resumeCheckpointLabel(checkpoint: CheckpointRecord, t: (key: string) => string): string {
  const name = valueAsString(checkpoint.checkpoint_name)
    || valueAsString(checkpoint.checkpoint_path)?.split(/[\\/]/).filter(Boolean).pop()
    || t('runtimeArtifacts.checkpointFallback');
  const nodeId = valueAsString(checkpoint.node_id);
  return nodeId ? `${name} / ${nodeId}` : name;
}

export default function RuntimeArtifactsPanel({ onClose, onResumeCheckpointSelect }: RuntimeArtifactsPanelProps) {
  const { t } = useTranslation();
  const {
    checkpointManifest,
    pauseRequests,
    workflowTriggers,
    triggerEvaluation,
    lastResolvedCheckpoint,
    loading,
    error,
    refresh,
    evaluateWorkflowTriggers,
    confirmWorkflowTrigger,
    removeWorkflowTrigger,
    resolveCheckpoint,
    resolvePauseRequest,
  } = useWorkflowRuntimeArtifacts();
  const [actionError, setActionError] = useState<string | null>(null);
  const [evaluating, setEvaluating] = useState(false);
  const [submittingTriggers, setSubmittingTriggers] = useState(false);
  const [resolvingCheckpointKey, setResolvingCheckpointKey] = useState<string | null>(null);
  const [resolvingPauseKey, setResolvingPauseKey] = useState<string | null>(null);
  const [changingTrigger, setChangingTrigger] = useState<string | null>(null);

  const checkpoints = useMemo(() => summarizeCheckpoints(checkpointManifest), [checkpointManifest]);
  const pauseRequestList = pauseRequests?.pause_requests ?? [];
  const triggerList = workflowTriggers?.triggers ?? [];
  const unreadableTriggers = workflowTriggers?.errors ?? [];
  const submittedRuns = triggerEvaluation?.submitted_runs ?? [];
  const waitingPauseRequests = pauseRequestList.filter(request => pauseStatus(request) === 'waiting');
  const triggerBadges = useMemo(
    () => triggerRuntimeBadges(
      t,
      typeof workflowTriggers?.run_submission_supported === 'boolean'
        ? workflowTriggers.run_submission_supported
        : triggerEvaluation?.run_submission_supported,
      typeof workflowTriggers?.durable_scheduler_supported === 'boolean'
        ? workflowTriggers.durable_scheduler_supported
        : triggerEvaluation?.durable_scheduler_supported,
      typeof workflowTriggers?.polling_file_watcher_supported === 'boolean'
        ? workflowTriggers.polling_file_watcher_supported
        : triggerEvaluation?.polling_file_watcher_supported,
    ),
    [
      t,
      triggerEvaluation?.durable_scheduler_supported,
      triggerEvaluation?.polling_file_watcher_supported,
      triggerEvaluation?.run_submission_supported,
      workflowTriggers?.durable_scheduler_supported,
      workflowTriggers?.polling_file_watcher_supported,
      workflowTriggers?.run_submission_supported,
    ],
  );

  const handleEvaluate = async () => {
    setActionError(null);
    setEvaluating(true);
    try {
      await evaluateWorkflowTriggers();
    } catch (err) {
      logError('runtimeArtifacts.workflowTriggers.evaluate', err);
      setActionError(t('runtimeArtifacts.errors.evaluateFailed', { message: errorDetail(err) }));
    } finally {
      setEvaluating(false);
    }
  };

  const handleSubmitDueTriggers = async () => {
    setActionError(null);
    setSubmittingTriggers(true);
    try {
      await evaluateWorkflowTriggers(undefined, { submitRuns: true });
    } catch (err) {
      logError('runtimeArtifacts.workflowTriggers.submitDue', err);
      setActionError(t('runtimeArtifacts.errors.submitDueFailed', { message: errorDetail(err) }));
    } finally {
      setSubmittingTriggers(false);
    }
  };

  const changeTrigger = async (name: string, change: () => Promise<void>, failed: 'confirm' | 'remove') => {
    setActionError(null);
    setChangingTrigger(name);
    try {
      await change();
    } catch (err) {
      logError(`runtimeArtifacts.workflowTriggers.${failed}`, err);
      setActionError(t(`runtimeArtifacts.errors.${failed}TriggerFailed`, { message: errorDetail(err) }));
    } finally {
      setChangingTrigger(null);
    }
  };

  const handleConfirmTrigger = async (trigger: WorkflowTriggerRecord, name: string, fingerprint: string) => {
    const agreed = await confirmDialog({
      title: t('runtimeArtifacts.confirmTriggerTitle'),
      message: (
        <>
          <p>{triggerEffect(trigger, t)}</p>
          <p style={{ marginTop: 10 }}>{t('runtimeArtifacts.confirmTriggerMessage')}</p>
        </>
      ),
      confirmLabel: t('runtimeArtifacts.confirmTrigger'),
      tone: 'warning',
    });
    if (agreed) await changeTrigger(name, () => confirmWorkflowTrigger(name, fingerprint), 'confirm');
  };

  const handleRemoveTrigger = async (name: string) => {
    const agreed = await confirmDialog({
      title: t('runtimeArtifacts.removeTriggerTitle'),
      message: t('runtimeArtifacts.removeTriggerMessage', { name }),
      confirmLabel: t('runtimeArtifacts.removeTrigger'),
      tone: 'danger',
    });
    if (agreed) await changeTrigger(name, () => removeWorkflowTrigger(name), 'remove');
  };

  const removeButton = (name: string | undefined) => name && (
    <button
      className="btn btn-sm"
      onClick={() => void handleRemoveTrigger(name)}
      disabled={changingTrigger === name}
      aria-label={t('runtimeArtifacts.removeTriggerNamed', { name })}
      type="button"
    >
      {t('runtimeArtifacts.removeTrigger')}
    </button>
  );

  const handleResolve = async (request: PauseRequestRecord, action: 'approve' | 'reject') => {
    const key = valueAsString(request.pause_file) || valueAsString(request.node_id) || action;
    setActionError(null);
    setResolvingPauseKey(`${key}:${action}`);
    try {
      await resolvePauseRequest({
        action,
        node_id: valueAsString(request.node_id),
        pause_file: valueAsString(request.pause_file),
      });
    } catch (err) {
      logError('runtimeArtifacts.pauseRequests.resolve', err);
      setActionError(t('runtimeArtifacts.errors.resolvePauseFailed', { message: errorDetail(err) }));
    } finally {
      setResolvingPauseKey(null);
    }
  };

  const handleResolveCheckpoint = async (checkpoint: CheckpointSummary) => {
    setActionError(null);
    setResolvingCheckpointKey(checkpoint.id);
    try {
      const resolved = await resolveCheckpoint(checkpointResolveInput(checkpoint));
      if (resolved.checkpoint && onResumeCheckpointSelect) {
        onResumeCheckpointSelect({
          label: resumeCheckpointLabel(resolved.checkpoint, t),
          checkpoint: resolved.checkpoint,
        });
      }
    } catch (err) {
      logError('runtimeArtifacts.checkpoints.resolve', err);
      setActionError(t('runtimeArtifacts.errors.resolveCheckpointFailed', { message: errorDetail(err) }));
    } finally {
      setResolvingCheckpointKey(null);
    }
  };

  const resolvedCheckpoint = lastResolvedCheckpoint?.checkpoint;
  const chosen = useAtomValue(resumeCheckpointAtom);
  const workflowId = useAtomValue(openWorkflowIdAtom);
  const workflow = useAtomValue(openWorkflowNamesAtom)[workflowId ?? ''] || t('common.untitled');
  const nextRunNote = chosen && (
    <div className="runtime-artifact-meta" role="status">{t('runtimeArtifacts.nextRunResumes', { workflow })}</div>
  );
  const resolvedResumeBadges = checkpointResumeBadges(
    t,
    typeof resolvedCheckpoint?.resume_manifest_supported === 'boolean'
      ? resolvedCheckpoint.resume_manifest_supported
      : lastResolvedCheckpoint?.resume_manifest_supported,
    typeof resolvedCheckpoint?.resume_supported === 'boolean'
      ? resolvedCheckpoint.resume_supported
      : lastResolvedCheckpoint?.resume_supported,
  ).filter(label => label !== t('runtimeArtifacts.manifestOnly'));

  return (
    <div className="rail-panel runtime-artifacts-panel">
      <div className="rail-panel-header">
        <span>{t('runtimeArtifacts.title')}</span>
        <button className="btn btn-icon btn-sm" onClick={onClose} title={t('common.close')} aria-label={t('common.close')} type="button">
          <Icon name="close" size={14} />
        </button>
      </div>

      <div className="rail-panel-body runtime-artifacts-body">
        <div className="runtime-artifacts-toolbar">
          <button className="btn btn-sm" onClick={() => void refresh()} type="button">
            {t('common.refresh')}
          </button>
        </div>

        {loading && <div className="runtime-artifacts-state">{t('common.loading')}</div>}
        {error && <div className="runtime-artifacts-error">{error.message}</div>}
        {actionError && <div className="runtime-artifacts-error">{actionError}</div>}
        {/* Chosen before the panel was opened. */}
        {chosen && chosen.checkpoint !== resolvedCheckpoint && (
          <div className="runtime-artifacts-resolution">
            <div className="runtime-artifact-title">{chosen.label}</div>
            {nextRunNote}
          </div>
        )}
        {lastResolvedCheckpoint && (
          <div className="runtime-artifacts-resolution">
            <div className="runtime-artifact-meta">{t('runtimeArtifacts.resolvedCheckpoint')}</div>
            {resolvedCheckpoint ? (
              <>
                <div className="runtime-artifact-title">
                  {valueAsString(resolvedCheckpoint.checkpoint_name) || t('runtimeArtifacts.unnamedCheckpoint')}
                </div>
                {valueAsString(resolvedCheckpoint.checkpoint_path) && (
                  <div className="runtime-artifact-meta">{resolvedCheckpoint.checkpoint_path}</div>
                )}
                {resolvedResumeBadges.map(label => (
                  <div className="runtime-artifact-meta" key={label}>{label}</div>
                ))}
                {chosen?.checkpoint === resolvedCheckpoint && nextRunNote}
              </>
            ) : (
              <div className="runtime-artifact-title">{t('runtimeArtifacts.checkpointNotFound')}</div>
            )}
          </div>
        )}

        <section className="runtime-artifacts-section" aria-labelledby="runtime-artifacts-checkpoints">
          <div className="runtime-artifacts-section-header">
            <h3 id="runtime-artifacts-checkpoints">{t('runtimeArtifacts.checkpoints')}</h3>
            <span>{t('runtimeArtifacts.checkpointCount', { count: checkpoints.length })}</span>
          </div>
          {checkpoints.length > 0 ? (
            <div className="runtime-artifacts-list">
              {checkpoints.slice(0, 5).map(checkpoint => (
                <div className="runtime-artifact-row runtime-artifact-row-stacked" key={checkpoint.id}>
                  <div className="runtime-artifact-main">
                    <Icon name="layers" size={14} />
                    <div>
                      <div className="runtime-artifact-title">{checkpoint.name}</div>
                      {checkpoint.nodeId && <div className="runtime-artifact-meta">{checkpoint.nodeId}</div>}
                      {checkpointResumeBadges(t, checkpoint.resumeManifestSupported, checkpoint.resumeSupported).map(label => (
                        <div className="runtime-artifact-meta" key={label}>{label}</div>
                      ))}
                    </div>
                  </div>
                  <div className="runtime-artifact-actions">
                    <button
                      className="btn btn-sm"
                      onClick={() => void handleResolveCheckpoint(checkpoint)}
                      disabled={resolvingCheckpointKey === checkpoint.id}
                      aria-label={t('runtimeArtifacts.resolveCheckpoint', { name: checkpoint.name })}
                      type="button"
                    >
                      {resolvingCheckpointKey === checkpoint.id ? t('runtimeArtifacts.resolving') : t('runtimeArtifacts.resolve')}
                    </button>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <div className="runtime-artifacts-empty">
              <p>{t('runtimeArtifacts.noCheckpoints')}</p>
              <p>{t('runtimeArtifacts.howToGetOne')}</p>
              <p>{t('runtimeArtifacts.withoutOne')}</p>
            </div>
          )}
        </section>

        <section className="runtime-artifacts-section" aria-labelledby="runtime-artifacts-pauses">
          <div className="runtime-artifacts-section-header">
            <h3 id="runtime-artifacts-pauses">{t('runtimeArtifacts.pauseRequests')}</h3>
            <span>{t('runtimeArtifacts.waitingPauseCount', { count: waitingPauseRequests.length })}</span>
          </div>
          {pauseRequestList.length > 0 ? (
            <div className="runtime-artifacts-list">
              {pauseRequestList.map((request, index) => {
                const status = pauseStatus(request);
                const nodeId = valueAsString(request.node_id) || valueAsString(request.pause_file) || String(index + 1);
                const key = valueAsString(request.pause_file) || `${nodeId}-${index}`;
                return (
                  <div className="runtime-artifact-row runtime-artifact-row-stacked" key={key}>
                    <div className="runtime-artifact-main">
                      <Icon name={status === 'waiting' ? 'clock' : 'check'} size={14} />
                      <div>
                        <div className="runtime-artifact-title">{pauseTitle(request, t)}</div>
                        <div className="runtime-artifact-meta">{nodeId} · {pauseStatusLabel(status, t)}</div>
                        {pauseRuntimeBadges(
                          t,
                          typeof request.review_decision_supported === 'boolean'
                            ? request.review_decision_supported
                            : pauseRequests?.review_decision_supported,
                          typeof request.engine_pause_supported === 'boolean'
                            ? request.engine_pause_supported
                            : pauseRequests?.engine_pause_supported,
                        ).map(label => (
                          <div className="runtime-artifact-meta" key={label}>{label}</div>
                        ))}
                      </div>
                    </div>
                    {status === 'waiting' && (
                      <div className="runtime-artifact-actions">
                        <button
                          className="btn btn-sm"
                          onClick={() => void handleResolve(request, 'approve')}
                          disabled={resolvingPauseKey === `${key}:approve`}
                          aria-label={t('runtimeArtifacts.approvePause', { nodeId })}
                          type="button"
                        >
                          {t('runtimeArtifacts.approve')}
                        </button>
                        <button
                          className="btn btn-sm"
                          onClick={() => void handleResolve(request, 'reject')}
                          disabled={resolvingPauseKey === `${key}:reject`}
                          aria-label={t('runtimeArtifacts.rejectPause', { nodeId })}
                          type="button"
                        >
                          {t('runtimeArtifacts.reject')}
                        </button>
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="runtime-artifacts-empty">{t('runtimeArtifacts.noPauseRequests')}</div>
          )}
        </section>

        <section className="runtime-artifacts-section" aria-labelledby="runtime-artifacts-triggers">
          <div className="runtime-artifacts-section-header">
            <h3 id="runtime-artifacts-triggers">{t('runtimeArtifacts.workflowTriggers')}</h3>
            <span>{t('runtimeArtifacts.triggerCount', { count: triggerList.length })}</span>
          </div>
          {triggerEvaluation && (
            <div className="runtime-artifacts-evaluation">
              <span>{t('runtimeArtifacts.scheduleDueCount', { count: triggerEvaluation.due_schedule_count })}</span>
              <span>{t('runtimeArtifacts.fileWatchDueCount', { count: triggerEvaluation.due_file_watch_count })}</span>
              <span>{t('runtimeArtifacts.submittedRunCount', { count: triggerEvaluation.submitted_run_count })}</span>
            </div>
          )}
          {submittedRuns.length > 0 && (
            <div className="runtime-artifacts-list">
              {submittedRuns.map((run, index) => {
                const key = valueAsString(run.run_id)
                  || valueAsString(run.trigger_file)
                  || `${submittedRunTitle(run, t)}-${index}`;
                const meta = submittedRunMeta(run, t);
                const reason = valueAsString(run.reason);
                return (
                  <div className="runtime-artifact-row" key={key}>
                    <Icon name={run.status === 'submitted' ? 'check' : 'clock'} size={14} />
                    <div>
                      <div className="runtime-artifact-title">{submittedRunTitle(run, t)}</div>
                      {meta && <div className="runtime-artifact-meta">{meta}</div>}
                      {reason && <div className="runtime-artifact-meta">{skipReasonLabel(reason, t)}</div>}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {(triggerEvaluation?.errors ?? []).map(({ error: message }, index) => message && (
            <div className="runtime-artifacts-error" key={`${message}-${index}`}>{message}</div>
          ))}
          {triggerList.length > 0 && triggerBadges.length > 0 && (
            <div className="runtime-artifacts-evaluation">
              {triggerBadges.map(label => (
                <span key={label}>{label}</span>
              ))}
            </div>
          )}
          {triggerList.length + unreadableTriggers.length > 0 ? (
            <div className="runtime-artifacts-list">
              {triggerList.map((trigger, index) => {
                const key = valueAsString(trigger.trigger_file) || `${triggerTitle(trigger, t)}-${index}`;
                const meta = triggerMeta(trigger, t);
                const name = valueAsString(trigger.name);
                const fingerprint = valueAsString(trigger.fingerprint);
                const starts = startedWorkflow(trigger) !== null;
                return (
                  <div className="runtime-artifact-row runtime-artifact-row-stacked" key={key}>
                    <div className="runtime-artifact-main">
                      <Icon name={trigger.trigger_type === 'schedule' ? 'clock' : 'target'} size={14} />
                      <div>
                        <div className="runtime-artifact-title">{triggerTitle(trigger, t)}</div>
                        {meta && <div className="runtime-artifact-meta">{meta}</div>}
                        <div className="runtime-artifact-meta">{triggerEffect(trigger, t)}</div>
                        {starts && (
                          <div className={`runtime-artifact-meta${trigger.confirmed ? '' : ' runtime-artifact-waits'}`}>
                            {t(trigger.confirmed ? 'runtimeArtifacts.confirmed' : 'runtimeArtifacts.notConfirmed')}
                          </div>
                        )}
                      </div>
                    </div>
                    <div className="runtime-artifact-actions">
                      {starts && !trigger.confirmed && name && fingerprint && (
                        <button
                          className="btn btn-sm"
                          onClick={() => void handleConfirmTrigger(trigger, name, fingerprint)}
                          disabled={changingTrigger === name}
                          aria-label={t('runtimeArtifacts.confirmTriggerNamed', { name })}
                          type="button"
                        >
                          {t('runtimeArtifacts.confirmTrigger')}
                        </button>
                      )}
                      {removeButton(name)}
                    </div>
                  </div>
                );
              })}
              {unreadableTriggers.map((unreadable, index) => (
                <div className="runtime-artifact-row runtime-artifact-row-stacked" key={unreadable.trigger_file || index}>
                  <div className="runtime-artifact-main">
                    <Icon name="warning" size={14} />
                    <div>
                      <div className="runtime-artifact-title">{unreadable.name || unreadable.trigger_file}</div>
                      <div className="runtime-artifact-meta">{t('runtimeArtifacts.unreadableTrigger')}</div>
                      <div className="runtime-artifact-meta">{unreadable.error}</div>
                    </div>
                  </div>
                  <div className="runtime-artifact-actions">{removeButton(unreadable.name)}</div>
                </div>
              ))}
            </div>
          ) : (
            <div className="runtime-artifacts-empty">{t('runtimeArtifacts.noWorkflowTriggers')}</div>
          )}
          <div className="runtime-artifacts-toolbar">
            <button className="btn btn-sm btn-primary" onClick={() => void handleEvaluate()} disabled={evaluating} type="button">
              <Icon name={evaluating ? 'spinner' : 'activity'} size={14} />
              {evaluating ? t('runtimeArtifacts.evaluating') : t('runtimeArtifacts.evaluateTriggers')}
            </button>
            <button className="btn btn-sm" onClick={() => void handleSubmitDueTriggers()} disabled={submittingTriggers} type="button">
              <Icon name={submittingTriggers ? 'spinner' : 'play'} size={14} />
              {submittingTriggers ? t('runtimeArtifacts.submittingTriggers') : t('runtimeArtifacts.submitDueTriggers')}
            </button>
          </div>
        </section>
      </div>
    </div>
  );
}
