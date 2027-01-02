import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { TFunction } from 'i18next';
import Icon from '../../ui/Icon';
import Menu, { type MenuItem } from '../../ui/Menu';
import {
  copyText, hasLoadedRunDetail, hasStoredDetail, loadRunDetail, runFailure, useRunDetail,
} from '../../../features/runs/runDetail';
import { PresentStep, startupSummary } from '../../../features/runs/runStartup';
import { isActiveRun } from '../../../state/runs';
import { toast } from '../../../state/notifications';
import type { ObjectInfo, RunRecord } from '../../../types';
import {
  nodeTitle, progressForRun, runDisplayStatus, runDurationMs, runStartTime, runStatusIcon, runStatusLabel,
  formatRunTime, type NodeNaming, type RunProgress,
} from '../../../utils/runDisplay';
import { formatDuration } from '../../../utils/runTime';
import RunDetail from './RunDetail';
import '../../../styles/ux/runs.css';
import '../../../i18n/locales/en-surfaces/console';
import '../../../i18n/locales/en-surfaces/runDetail';
import '../../../i18n/locales/en-surfaces/runsDrawer';

export type QueueMoveDirection = 'up' | 'down';

/** What a run row can do. A handler that is left out hides its button or menu item. */
export interface RunRowActions {
  onCancelRun?: (run: RunRecord) => void;
  onRetryRun?: (run: RunRecord) => void;
  onLoadRunWorkflow?: (run: RunRecord) => void;
  onDeleteHistoryEntry?: (run: RunRecord) => void;
  onMoveRun?: (run: RunRecord, direction: QueueMoveDirection) => void;
  /** Opens the comparison with this run on one side. */
  onCompareRun?: (run: RunRecord) => void;
}

function nodeProgressLabel(run: RunRecord, progress: RunProgress, t: TFunction): string {
  const observedOnly = run.cloud_workflow_context !== undefined
    && run.cloud_workflow_context?.executionNodeIds == null;
  if (observedOnly) return progress.total > 0
    ? t('console.observedNodeProgress', { completed: progress.completed, total: progress.total })
    : t('console.noObservedNodes');
  return progress.total > 0
    ? t('console.nodeProgress', { completed: progress.completed, total: progress.total }) : t('console.noNodePlan');
}

/**
 * One run: its status, name, start time and duration, and for a failed run
 * the node and the reason. The row is a button that opens the run's detail
 * below it; beside it, the one action the status calls for (Retry, Stop,
 * Cancel) and a menu with the rest.
 */
export default function RunRow({
  run, expanded, reveal = 0, older = false, onToggle, actions, queuePosition, names, objectInfo, outputFolder, t, locale, children,
}: {
  run: RunRecord;
  expanded: boolean;
  /** The number of the newest request to show this run, 0 without one: each scrolls the open row into view. */
  reveal?: number;
  /** Read from the engine's store: only the summary is known until the row is opened. */
  older?: boolean;
  onToggle: (runId: string) => void;
  actions: RunRowActions;
  /** For a waiting local run: its place among the waiting runs, for Move earlier and later. */
  queuePosition?: { index: number; count: number };
  names?: ReadonlyMap<string, NodeNaming>;
  objectInfo?: ObjectInfo;
  outputFolder: boolean;
  t: TFunction;
  locale?: string;
  /** Shown under the row's head whether or not the detail is open (cloud outputs, monitoring notes). */
  children?: ReactNode;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const moreRef = useRef<HTMLButtonElement>(null);
  const rowRef = useRef<HTMLDivElement>(null);
  const status = runDisplayStatus(run);
  const statusLabel = runStatusLabel(t, status);
  const active = isActiveRun(run);
  const cloud = run.options?.cloud === true;
  const progress = progressForRun(run);
  const started = runStartTime(run);
  const duration = active ? null : runDurationMs(run);
  // A failed run names its node as its detail does, from the workflow the run
  // was submitted with, once that is known (opened now or before): the open
  // tabs may hold another node under the same id.
  const { detail } = useRunDetail(run, (expanded && older) || (status === 'failed' && (expanded || hasLoadedRunDetail(run))));
  // An opened run is scrolled into view, its detail included, as far as the
  // panel allows; the detail of an older run is there when its record is.
  const grown = older && detail !== null;
  useEffect(() => {
    if (expanded) rowRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [expanded, reveal, grown]);
  const failure = status === 'failed' ? runFailure(run, detail) : null;
  const name = run.workflow_name || t('console.untitledWorkflow');
  const detailId = `run-detail-${run.run_id}`;
  const local = !cloud && hasStoredDetail(run);

  const failedNode = failure?.nodeId
    ? nodeTitle(failure.nodeId, {
      naming: detail?.naming.get(failure.nodeId) ?? names?.get(failure.nodeId),
      type: failure.type,
      objectInfo,
    })
    : null;
  const failureText = failedNode && failure?.reason ? `${failedNode}: ${failure.reason}` : failedNode ?? failure?.reason;

  const retryLabel = cloud ? t('console.openSavedWorkflow') : t('runsDrawer.retry');
  let primary: { label: string; icon: string; title?: string; run: () => void } | null = null;
  if (active && actions.onCancelRun) {
    primary = { label: run.status === 'running' ? t('runsDrawer.stop') : t('runsDrawer.cancel'), icon: 'stop', run: () => actions.onCancelRun?.(run) };
  } else if ((status === 'failed' || status === 'cancelled' || status === 'interrupted') && actions.onRetryRun) {
    primary = { label: retryLabel, icon: cloud ? 'folder' : 'play', title: cloud ? undefined : t('runsDrawer.retryTitle'), run: () => actions.onRetryRun?.(run) };
  }

  const copyOutputFolder = async () => {
    try {
      const detail = await loadRunDetail(run);
      if (detail.runDir) await copyText(detail.runDir);
      else toast.info(t('runDetail.noOutputFolder'));
    } catch {
      toast.error(t('runDetail.loadFailed'));
    }
  };

  const menuItems: MenuItem[] = [
    ...(actions.onLoadRunWorkflow && !cloud ? [{
      key: 'open', label: t('runsDrawer.menu.openWorkflow'), icon: 'import', onClick: () => actions.onLoadRunWorkflow?.(run),
    }] : []),
    ...(status === 'finished' && actions.onRetryRun ? [{
      key: 'again', label: cloud ? t('console.openSavedWorkflow') : t('runsDrawer.menu.runAgain'), icon: cloud ? 'folder' : 'play',
      onClick: () => actions.onRetryRun?.(run),
    }] : []),
    ...(actions.onCompareRun && local && (run.status === 'completed' || run.status === 'error') ? [{
      key: 'compare', label: t('runsDrawer.menu.compare'), icon: 'layers', onClick: () => actions.onCompareRun?.(run),
    }] : []),
    ...(outputFolder && local ? [{
      key: 'folder', label: t('runsDrawer.menu.copyOutputFolder'), icon: 'folder', onClick: () => { void copyOutputFolder(); },
    }] : []),
    { key: 'id', label: t('runsDrawer.menu.copyRunId'), icon: 'copy', onClick: () => { void copyText(run.run_id); } },
    ...(actions.onDeleteHistoryEntry && !cloud && !active ? [
      { key: 'sep', kind: 'separator' as const },
      { key: 'delete', label: t('runsDrawer.menu.delete'), icon: 'trash', danger: true, onClick: () => actions.onDeleteHistoryEntry?.(run) },
    ] : []),
  ];

  return (
    <div ref={rowRef} className={`queue-run-card run-row is-${run.status} is-${status}${active ? '' : ' history-run-card'}${expanded ? ' is-expanded' : ''}`}>
      <div className="run-row-head">
        <button
          type="button"
          className="run-row-toggle"
          aria-expanded={expanded}
          aria-controls={expanded ? detailId : undefined}
          onClick={() => onToggle(run.run_id)}
          title={run.run_id}
        >
          <span className={`run-row-status is-${status}`} role="img" aria-label={statusLabel} title={statusLabel}>
            <Icon name={runStatusIcon(status)} size={14} />
          </span>
          <span className="run-row-text">
            <strong className="queue-run-name">{name}</strong>
            {failureText && (
              <span className="run-row-failure" title={failure?.reason || undefined}>
                {failureText}
              </span>
            )}
            <PresentStep run={run} />
            <span className="queue-run-meta">
              {started && <time className="run-row-time" dateTime={started}>{formatRunTime(started, locale)}</time>}
              {duration !== null && <span className="run-row-duration">{startupSummary(run, t, locale) ?? formatDuration(duration, locale)}</span>}
              {!older && <span>{nodeProgressLabel(run, progress, t)}</span>}
              {progress.running > 0 && <span>{t('console.runningCount', { count: progress.running })}</span>}
              {progress.pending > 0 && active && <span>{t('console.pendingCount', { count: progress.pending })}</span>}
              {typeof run.credits_used === 'number' && Number.isFinite(run.credits_used) && (
                <span>{t('runsDrawer.creditsUsed', { credits: run.credits_used.toLocaleString(locale) })}</span>
              )}
            </span>
          </span>
        </button>
        <div className="queue-run-actions">
          {queuePosition && actions.onMoveRun && (
            <>
              <button type="button" className="btn btn-icon btn-sm queue-action-btn" title={t('console.moveEarlier')} aria-label={t('console.moveEarlier')}
                disabled={queuePosition.index === 0} onClick={() => actions.onMoveRun?.(run, 'up')}>
                <Icon name="chevronUp" size={12} />
              </button>
              <button type="button" className="btn btn-icon btn-sm queue-action-btn" title={t('console.moveLater')} aria-label={t('console.moveLater')}
                disabled={queuePosition.index === queuePosition.count - 1} onClick={() => actions.onMoveRun?.(run, 'down')}>
                <Icon name="chevronDown" size={12} />
              </button>
            </>
          )}
          {primary && (
            <button type="button" className="btn btn-sm run-row-primary" title={primary.title} onClick={primary.run}>
              <Icon name={primary.icon} size={12} /> {primary.label}
            </button>
          )}
          <button
            ref={moreRef}
            type="button"
            className="btn btn-icon btn-sm queue-action-btn run-row-more"
            aria-label={t('runsDrawer.moreActions', { name })}
            title={t('runsDrawer.moreActions', { name })}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen(open => !open)}
          >
            <Icon name="more" size={14} />
          </button>
          {menuOpen && (
            <Menu items={menuItems} anchorRef={moreRef} align="end" label={t('runsDrawer.moreActions', { name })} onClose={() => setMenuOpen(false)} />
          )}
        </div>
      </div>
      {active && (
        <div className={`queue-progress is-${run.status}`} title={t('console.progressComplete', { percent: progress.percent })}>
          <div className="queue-progress-fill" style={{ width: `${progress.percent}%` }} />
        </div>
      )}
      {children}
      {expanded && (
        <RunDetail run={run} id={detailId} names={names} objectInfo={objectInfo} outputFolder={outputFolder} t={t} locale={locale} />
      )}
    </div>
  );
}
