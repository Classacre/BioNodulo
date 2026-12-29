// Side-by-side comparison of two completed runs.
//
// Useful for: did the rerun change anything? Why does run B have an extra
// artifact run A didn't? — answered by lining up the node statuses, outputs,
// and artifacts of two run records and flagging the differences.

import { useEffect, useMemo, useState } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import { Dialog } from '../ui/Dialog';
import { apiGet } from '../../api/client';
import { safeValidateRunRecord } from '../../api/validators';
import { parseRunDetail, runNodeStateLabel } from '../../features/runs/runDetail';
import { logError } from '../../state/logging';
import { normalizeNodeStatus } from '../../state/runs';
import type { ObjectInfo, RunRecord } from '../../types';
import {
  nodeTitle, runDisplayStatus, runDurationMs, runStartTime, runStatusLabel, type RunDisplayStatus,
} from '../../utils/runDisplay';
import { formatDuration } from '../../utils/runTime';
import '../../i18n/locales/en-surfaces/outputDiff';

interface OutputDiffModalProps {
  runs: RunRecord[]; // recent runs the user can pick from
  /** The comparison starts with the last two runs of this workflow. */
  openWorkflowId?: string;
  objectInfo?: ObjectInfo;
  initialLeftRunId?: string;
  initialRightRunId?: string;
  onClose: () => void;
}

interface RunSummary {
  id: string;
  status: RunDisplayStatus;
  statusLabel: string;
  workflowName: string;
  startTime?: string;
  nodeCount: number;
  artifactCount: number;
}

function summarise(record: RunRecord | null, t: TFunction): RunSummary | null {
  if (!record) return null;
  const status = runDisplayStatus(record);
  return {
    id: record.run_id,
    status,
    statusLabel: runStatusLabel(t, status),
    workflowName: record.workflow_name || t('common.untitled'),
    startTime: record.start_time,
    nodeCount: record.node_statuses?.length ?? 0,
    artifactCount: Object.keys(record.artifacts || {}).length,
  };
}

function statusChip(status: RunDisplayStatus): string {
  switch (status) {
    case 'finished': return 'diff-status diff-status-ok';
    case 'failed': return 'diff-status diff-status-err';
    case 'cancelled':
    case 'interrupted': return 'diff-status diff-status-warn';
    case 'running': return 'diff-status diff-status-run';
    default: return 'diff-status';
  }
}

const ofOneWorkflow = (a: RunRecord, b: RunRecord) => (
  a.workflow_id || b.workflow_id ? a.workflow_id === b.workflow_id : a.workflow_name === b.workflow_name);

/** The runs a comparison starts with: the last two of the open workflow, or the asked one and the last other one of its workflow. */
function startingRuns(comparable: readonly RunRecord[], openWorkflowId?: string, leftId?: string, rightId?: string): [string, string] {
  const left = comparable.find(run => run.run_id === leftId)
    ?? comparable.find(run => Boolean(openWorkflowId) && run.workflow_id === openWorkflowId)
    ?? comparable[0];
  const right = comparable.find(run => left && run.run_id !== left.run_id && ofOneWorkflow(run, left));
  return [leftId ?? left?.run_id ?? '', rightId ?? right?.run_id ?? ''];
}

/**
 * What each step of the two runs is called, by its title in the workflow the
 * run was submitted with. Steps of one name keep the end of their id behind it.
 */
function stepNames(records: ReadonlyArray<RunRecord | null>, nodeIds: readonly string[], objectInfo?: ObjectInfo): Map<string, string> {
  const details = records.map(record => parseRunDetail(record));
  const names = new Map(nodeIds.map(id => {
    const naming = details.map(detail => detail.naming.get(id)).find(Boolean);
    const type = details.map(detail => detail.nodes.get(id)?.type).find(Boolean);
    return [id, nodeTitle(id, { naming, type, objectInfo })] as const;
  }));
  const counts = new Map<string, number>();
  for (const name of names.values()) counts.set(name, (counts.get(name) ?? 0) + 1);
  return new Map([...names].map(([id, name]) => [id, (counts.get(name) ?? 0) > 1 ? `${name} (${id.split('_').pop()})` : name]));
}

interface DiffRowProps {
  label: string;
  /** Shown under the pointer: the step's id. */
  hint?: string;
  left: string;
  right: string;
}

function DiffRow({ label, hint, left, right }: DiffRowProps) {
  const differ = left !== right;
  return (
    <div className={`diff-row ${differ ? 'differs' : ''}`}>
      <div className="diff-row-label" title={hint}>{label}</div>
      <div className="diff-cell">{left || <span className="diff-empty">—</span>}</div>
      <div className="diff-cell">{right || <span className="diff-empty">—</span>}</div>
    </div>
  );
}

export default function OutputDiffModal({ runs, openWorkflowId, objectInfo, initialLeftRunId, initialRightRunId, onClose }: OutputDiffModalProps) {
  const { t, i18n } = useTranslation();
  const comparable = useMemo(
    () => runs.filter(r => r.options?.cloud !== true && (r.status === 'completed' || r.status === 'error')),
    [runs],
  );
  const [startIds] = useState(() => startingRuns(comparable, openWorkflowId, initialLeftRunId, initialRightRunId));
  // The newest runs, and the ones the comparison started with, however old they are.
  const eligible = useMemo(
    () => comparable.filter((r, index) => index < 30 || startIds.includes(r.run_id)),
    [comparable, startIds],
  );

  const [leftId, setLeftId] = useState(startIds[0]);
  const [rightId, setRightId] = useState(startIds[1]);
  const [leftRecord, setLeftRecord] = useState<RunRecord | null>(null);
  const [rightRecord, setRightRecord] = useState<RunRecord | null>(null);
  const [loadingLeft, setLoadingLeft] = useState(false);
  const [loadingRight, setLoadingRight] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!leftId) { setLeftRecord(null); return; }
    let cancelled = false;
    setLoadingLeft(true);
    setError(null);
    apiGet<unknown>(`/runs/${leftId}`)
      .then(raw => {
        if (cancelled) return;
        const result = safeValidateRunRecord(raw);
        if (!result.ok) {
          setLeftRecord(null);
          setError(t('outputDiff.errors.leftRun', { message: result.error.message }));
          return;
        }
        setLeftRecord(raw as RunRecord);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        logError('outputDiff.leftRun.fetch', err);
        setLeftRecord(null);
        setError(t('outputDiff.errors.leftRunLoad'));
      })
      .finally(() => { if (!cancelled) setLoadingLeft(false); });
    return () => { cancelled = true; };
  }, [leftId, t]);

  useEffect(() => {
    if (!rightId) { setRightRecord(null); return; }
    let cancelled = false;
    setLoadingRight(true);
    setError(null);
    apiGet<unknown>(`/runs/${rightId}`)
      .then(raw => {
        if (cancelled) return;
        const result = safeValidateRunRecord(raw);
        if (!result.ok) {
          setRightRecord(null);
          setError(t('outputDiff.errors.rightRun', { message: result.error.message }));
          return;
        }
        setRightRecord(raw as RunRecord);
      })
      .catch((err: unknown) => {
        if (cancelled) return;
        logError('outputDiff.rightRun.fetch', err);
        setRightRecord(null);
        setError(t('outputDiff.errors.rightRunLoad'));
      })
      .finally(() => { if (!cancelled) setLoadingRight(false); });
    return () => { cancelled = true; };
  }, [rightId, t]);

  const leftSummary = summarise(leftRecord, t);
  const rightSummary = summarise(rightRecord, t);

  // Collect the union of node ids so we can line up "node X ran here, didn't
  // there" rows even when one side has nodes the other doesn't.
  const nodeIds = useMemo(() => {
    const set = new Set<string>();
    leftRecord?.node_statuses?.forEach(s => set.add(s.node_id));
    rightRecord?.node_statuses?.forEach(s => set.add(s.node_id));
    return Array.from(set);
  }, [leftRecord, rightRecord]);

  const names = useMemo(() => stepNames([leftRecord, rightRecord], nodeIds, objectInfo), [leftRecord, rightRecord, nodeIds, objectInfo]);

  const artifactPaths = useMemo(() => {
    const set = new Set<string>();
    Object.keys(leftRecord?.artifacts || {}).forEach(k => set.add(k));
    Object.keys(rightRecord?.artifacts || {}).forEach(k => set.add(k));
    return Array.from(set);
  }, [leftRecord, rightRecord]);

  const nodeStatusFor = (record: RunRecord | null, nodeId: string): string => {
    const status = record?.node_statuses?.find(s => s.node_id === nodeId);
    if (!status) return '';
    // GET /api/runs/{id} carries the engine's own words (failed, muted,
    // skipped_cancelled, ...); read them as the Runs panel does, and keep an
    // unknown word as it is rather than showing an empty cell.
    const normalized = normalizeNodeStatus(status.status);
    return normalized ? runNodeStateLabel(t, normalized.status) : String(status.status);
  };

  const summaryMeta = (summary: RunSummary) => {
    const counts = t('outputDiff.summaryCounts', {
      nodes: t('outputDiff.nodeCount', { count: summary.nodeCount }),
      artifacts: t('outputDiff.artifactCount', { count: summary.artifactCount }),
    });
    if (!summary.startTime) return counts;
    return `${counts} ${t('outputDiff.startedAt', { time: new Date(summary.startTime).toLocaleString(i18n.language) })}`;
  };

  // To the second: two runs of one workflow can start in the same minute.
  const optionTime = useMemo(() => new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'medium' }), [i18n.language]);
  const runOptionLabel = (run: RunRecord) => {
    const started = runStartTime(run);
    const duration = runDurationMs(run);
    return t('outputDiff.picker.optionLabel', {
      name: (run.workflow_name || t('common.untitled')).slice(0, 30),
      details: [
        started ? optionTime.format(new Date(started)) : run.run_id,
        runStatusLabel(t, runDisplayStatus(run)),
        ...(duration === null ? [] : [formatDuration(duration, i18n.language)]),
      ].join(' · '),
    });
  };

  const renderPicker = (label: string, value: string, onChange: (id: string) => void, loading: boolean) => (
    <label className="diff-picker">
      <span className="diff-picker-label">{label}{loading ? t('outputDiff.loadingSuffix') : ''}</span>
      <select className="select-input" value={value} onChange={e => onChange(e.target.value)}>
        <option value="">{t('outputDiff.picker.emptyOption')}</option>
        {eligible.map(r => (
          <option key={r.run_id} value={r.run_id}>
            {runOptionLabel(r)}
          </option>
        ))}
      </select>
    </label>
  );

  const footer = (
    <>
      <button className="btn" type="button" onClick={onClose}>{t('common.close')}</button>
    </>
  );

  return (
    <Dialog
      title={t('outputDiff.title')}
      width={920}
      maxHeight="85vh"
      onClose={onClose}
      footer={footer}
    >
      <div className="output-diff-controls">
        {renderPicker(t('outputDiff.runA'), leftId, setLeftId, loadingLeft)}
        {renderPicker(t('outputDiff.runB'), rightId, setRightId, loadingRight)}
      </div>

      {error && <div className="diff-error">{error}</div>}

      <div className="diff-summary">
        <div className="diff-summary-col">
          {leftSummary ? (
            <>
              <div className="diff-summary-title">{leftSummary.workflowName}</div>
              <div className={statusChip(leftSummary.status)}>{leftSummary.statusLabel}</div>
              <div className="diff-summary-meta">
                {summaryMeta(leftSummary)}
              </div>
            </>
          ) : <span className="diff-empty">{t('outputDiff.noRunSelected')}</span>}
        </div>
        <div className="diff-summary-col">
          {rightSummary ? (
            <>
              <div className="diff-summary-title">{rightSummary.workflowName}</div>
              <div className={statusChip(rightSummary.status)}>{rightSummary.statusLabel}</div>
              <div className="diff-summary-meta">
                {summaryMeta(rightSummary)}
              </div>
            </>
          ) : <span className="diff-empty">{t('outputDiff.noRunSelected')}</span>}
        </div>
      </div>

      <div className="diff-section">
        <div className="diff-section-title">{t('outputDiff.perNodeStatus', { count: nodeIds.length })}</div>
        {nodeIds.length === 0 ? <div className="diff-empty">{t('outputDiff.noNodes')}</div> : (
          <div className="diff-table">
            {nodeIds.map(id => (
              <DiffRow
                key={`status-${id}`}
                label={names.get(id) ?? id}
                hint={id}
                left={nodeStatusFor(leftRecord, id)}
                right={nodeStatusFor(rightRecord, id)}
              />
            ))}
          </div>
        )}
      </div>

      <div className="diff-section">
        <div className="diff-section-title">{t('outputDiff.artifacts', { count: artifactPaths.length })}</div>
        {artifactPaths.length === 0 ? <div className="diff-empty">{t('outputDiff.noArtifacts')}</div> : (
          <div className="diff-table">
            {artifactPaths.map(path => (
              <DiffRow
                key={`artifact-${path}`}
                label={names.get(path) ?? path}
                hint={path}
                left={leftRecord?.artifacts?.[path] || ''}
                right={rightRecord?.artifacts?.[path] || ''}
              />
            ))}
          </div>
        )}
      </div>

      {leftRecord?.error || rightRecord?.error ? (
        <div className="diff-section">
          <div className="diff-section-title">{t('outputDiff.errors.title')}</div>
          <div className="diff-table">
            <DiffRow label={t('outputDiff.errors.messageLabel')} left={leftRecord?.error || ''} right={rightRecord?.error || ''} />
          </div>
        </div>
      ) : null}
    </Dialog>
  );
}
