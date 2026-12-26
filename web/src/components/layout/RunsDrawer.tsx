import { memo, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useAtom, useAtomValue, useSetAtom } from 'jotai';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { RunOutput, RunOutputs } from '@bionodulo/contract';
import type { RunRecord, ObjectInfo } from '../../types';
import { openModal } from '../../features/modals/modalRegistry';
import { useOlderRuns } from '../../features/runs/useOlderRuns';
import { loadRunDetail, openRunIdAtom, revealRunAtom } from '../../features/runs/runDetail';
import Icon from '../ui/Icon';
import { call } from '../../api/website';
import { openVerifiedCloudDownload } from '../../utils/cloudOutputDownload';
import { useOwnershipEpoch } from '../../state/ownership';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { cloudPreviewSelectionAtom } from '../../state/cloudPreview';
import { cloudLogStorageKey } from '../../hooks/cloud/useCloudLogStorage';
import { cloudPreviewKind, withoutCloudDownloadUrl } from '../../utils/cloudPreview';
import type { NodeNaming } from '../../utils/runDisplay';
import { isActiveRun, useRuns } from '../../state/runs';
import { formatDateClock } from '../../utils/runTime';
import OlderRuns from './runs/OlderRuns';
import RunFilters, { matchesRunFilter, type RunFilter } from './runs/RunFilters';
import RunRow, { type QueueMoveDirection, type RunRowActions } from './runs/RunRow';
import '../../i18n/locales/en-surfaces/console';
import '../../i18n/locales/en-surfaces/runsDrawer';

export type { QueueMoveDirection } from './runs/RunRow';

type HistoryBucketId = 'today' | 'yesterday' | 'pastWeek' | 'earlier' | `month:${number}` | `year:${number}`;

interface HistoryBucket {
  id: HistoryBucketId;
  runs: RunRecord[];
}

interface RunsDrawerProps {
  open: boolean;
  onClose: () => void;
  onCancelRun?: (run: RunRecord) => void;
  /** Resolves to the id of the run it started, when it started one. */
  onRetryRun?: (run: RunRecord) => void | Promise<string | undefined>;
  onLoadRunWorkflow?: (run: RunRecord) => void;
  onDeleteHistoryEntry?: (run: RunRecord) => void;
  onMoveRun?: (run: RunRecord, direction: QueueMoveDirection) => void;
  onClearQueue?: () => void;
  onClearHistory?: () => void;
  allowCompare?: boolean;
  /** Node titles and types of the open tabs, for runs whose own workflow does not name a node. */
  nodeNames?: ReadonlyMap<string, NodeNaming>;
  objectInfo?: ObjectInfo;
  /** Runs have an output folder on this computer (not in the hosted editor). */
  outputFolders?: boolean;
  /** The engine on this computer has a run store to read older runs from (not in the hosted editor). */
  olderRuns?: boolean;
}

/** What the Runs panel does to runs and shows about them; the shell opens and closes it. */
export type RunsDrawerHandlers = Omit<RunsDrawerProps, 'open' | 'onClose'>;

function historyBucketLabel(t: TFunction, id: HistoryBucketId, locale?: string): string {
  switch (id) {
    case 'today':
      return t('common.today');
    case 'yesterday':
      return t('common.yesterday');
    case 'pastWeek':
      return t('console.bucketPastWeek');
    case 'earlier':
      return t('console.bucketEarlier');
  }
  if (id.startsWith('month:')) {
    const monthNumber = Number.parseInt(id.slice('month:'.length), 10);
    if (Number.isInteger(monthNumber) && monthNumber >= 1 && monthNumber <= 12) {
      return new Date(2000, monthNumber - 1, 1).toLocaleString(locale, { month: 'long' });
    }
  }
  if (id.startsWith('year:')) return id.slice('year:'.length);
  return id;
}

/** A run of this computer's engine: Clear queue and Clear history are about these alone. */
const isLocalRun = (run: RunRecord) => run.options?.cloud !== true;

function runTimestamp(run: RunRecord): number {
  const value = run.end_time || run.start_time;
  if (!value) return 0;
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

/**
 * The finished runs with the older ones at their place by time. Those listed
 * keep their order: an older run goes before the first of them that is older
 * than it, and one without a time counts as having the time of the one before it.
 */
function withOlderRuns(listed: RunRecord[], older: RunRecord[]): RunRecord[] {
  if (older.length === 0) return listed;
  const waiting = [...older].sort((a, b) => runTimestamp(b) - runTimestamp(a));
  const merged: RunRecord[] = [];
  let next = 0;
  let time = Number.POSITIVE_INFINITY;
  for (const run of listed) {
    time = runTimestamp(run) || time;
    while (next < waiting.length && runTimestamp(waiting[next]) > time) merged.push(waiting[next++]);
    merged.push(run);
  }
  return [...merged, ...waiting.slice(next)];
}

function bucketIdForRun(run: RunRecord, now: Date): HistoryBucketId {
  const ts = runTimestamp(run);
  if (!ts) return 'earlier';
  const runDate = new Date(ts);
  const todayStart = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const yesterdayStart = todayStart - 24 * 60 * 60 * 1000;
  const weekStart = todayStart - 6 * 24 * 60 * 60 * 1000;
  if (ts >= todayStart) return 'today';
  if (ts >= yesterdayStart) return 'yesterday';
  if (ts >= weekStart) return 'pastWeek';
  if (runDate.getFullYear() === now.getFullYear()) return `month:${runDate.getMonth() + 1}`;
  return `year:${runDate.getFullYear()}`;
}

function bucketHistory(history: RunRecord[]): HistoryBucket[] {
  const now = new Date();
  const order: HistoryBucketId[] = [];
  const groups = new Map<HistoryBucketId, RunRecord[]>();
  for (const run of history) {
    const id = bucketIdForRun(run, now);
    if (!groups.has(id)) {
      groups.set(id, []);
      order.push(id);
    }
    groups.get(id)!.push(run);
  }
  return order.map(id => ({ id, runs: groups.get(id)! }));
}

/**
 * The folders behind `<team>/<run>/` in an output's key: the steps that made
 * it. Each pass of a loop and each Sub-Workflow makes files of the same names.
 */
function placeInRun(key: string): string {
  return key.split('/').slice(2, -1).join('/');
}

/** A cloud run's committed outputs, each downloaded through a fresh verified link. */
function CloudOutputs({ run, t, locale }: { run: RunRecord & { cloud_outputs: RunOutput[] }; t: TFunction; locale?: string }) {
  const cloudConfig = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const openCloudPreview = useSetAtom(cloudPreviewSelectionAtom);
  const previewScope = !invite || invite.member ? cloudLogStorageKey(cloudConfig?.user?.id, cloudConfig?.team?.id) : null;
  const [downloadError, setDownloadError] = useState('');
  const [downloadingKey, setDownloadingKey] = useState<string | null>(null);
  const downloadOwnerKey = JSON.stringify([run.run_id, previewScope, cloudConfig?.user?.id, cloudConfig?.team?.id]);
  const downloadEpoch = useOwnershipEpoch(downloadOwnerKey, cloudConfig?.user?.id ?? null, invite);
  const downloadOwner = useRef<object | null>(downloadEpoch);
  downloadOwner.current = downloadEpoch;
  useLayoutEffect(() => {
    downloadOwner.current = downloadEpoch;
    setDownloadError('');
    setDownloadingKey(null);
    return () => { downloadOwner.current = null; };
  }, [downloadEpoch]);
  const downloadOutput = async (output: RunOutput) => {
    setDownloadError('');
    setDownloadingKey(output.key);
    try {
      // Signed links expire. Recheck the committed manifest and get a fresh link
      // at the moment of download rather than trusting a saved run record URL.
      const { outputs } = await call<RunOutputs>(`/runs/${encodeURIComponent(run.run_id)}/outputs`);
      if (downloadOwner.current !== downloadEpoch) return;
      const current = outputs.find(item => item.key === output.key);
      if (!current?.url) throw new Error(t('runsDrawer.outputUnavailable'));
      if (current.size !== output.size || current.sha256 !== output.sha256) throw new Error(t('runsDrawer.outputChanged'));
      await openVerifiedCloudDownload(current, run);
    } catch (error) {
      if (downloadOwner.current === downloadEpoch) setDownloadError(error instanceof Error ? error.message : t('runsDrawer.downloadFailed'));
    } finally {
      if (downloadOwner.current === downloadEpoch) setDownloadingKey(null);
    }
  };
  return (
    <div className="cloud-run-outputs" aria-label={t('runsDrawer.verifiedOutputsLabel')}>
      <strong>{t('runsDrawer.verifiedOutputs', { count: run.cloud_outputs.length })}</strong>
      {run.cloud_outputs.length === 0 && <span>{t('runsDrawer.noCommittedOutputs')}</span>}
      {run.cloud_outputs.map(output => (
        <div className="cloud-run-output" key={output.key}>
          <span title={output.key}>
            {output.name}
            {placeInRun(output.key) && <small>{placeInRun(output.key)}</small>}
          </span>
          <span>{new Intl.NumberFormat(locale).format(output.size)} B</span>
          {previewScope && cloudPreviewKind(output) && <button type="button" className="btn btn-sm"
            aria-label={t('runsDrawer.previewOutput', { name: output.name })} onClick={() => openCloudPreview({ runId: run.run_id, output: withoutCloudDownloadUrl(output), scope: previewScope })}>{t('runsDrawer.preview')}</button>}
          <button type="button" className="btn btn-sm" disabled={downloadingKey !== null}
            aria-label={t('runsDrawer.downloadOutput', { name: output.name })} onClick={() => { void downloadOutput(output); }}>
            {downloadingKey === output.key ? t('runsDrawer.opening') : t('runsDrawer.download')}
          </button>
        </div>
      ))}
      {downloadError && <div className="queue-run-error" role="alert">{downloadError}</div>}
    </div>
  );
}

// A run update replaces only that run's record, so memoised cards of the
// other runs skip rendering (a cloud card also holds three atom subscriptions).
const RunCard = memo(function RunCard({ run, expanded, reveal, older, onToggle, actions, queuePosition, names, objectInfo, outputFolder, t, locale }: {
  run: RunRecord;
  expanded: boolean;
  reveal: number;
  older: boolean;
  onToggle: (runId: string) => void;
  actions: RunRowActions;
  queuePosition?: { index: number; count: number };
  names?: ReadonlyMap<string, NodeNaming>;
  objectInfo?: ObjectInfo;
  outputFolder: boolean;
  t: TFunction;
  locale?: string;
}) {
  const warning = run.options?.cloud === true ? run.cloud_monitoring_warning : undefined;
  return (
    <RunRow
      run={run}
      expanded={expanded}
      reveal={reveal}
      older={older}
      onToggle={onToggle}
      actions={actions}
      queuePosition={queuePosition}
      names={names}
      objectInfo={objectInfo}
      outputFolder={outputFolder}
      t={t}
      locale={locale}
    >
      {warning && (
        <div className="run-row-note">
          <div role="status">{warning.message}</div>
          {warning.last_successful_check_at && (
            <div>
              {t('console.lastCloudStatusCheck')}{' '}
              <time dateTime={warning.last_successful_check_at}>
                {formatDateClock(warning.last_successful_check_at, locale)}
              </time>
            </div>
          )}
        </div>
      )}
      {run.cloud_outputs && <CloudOutputs run={run as RunRecord & { cloud_outputs: RunOutput[] }} t={t} locale={locale} />}
    </RunRow>
  );
});

// A request to show a run is acted on once, when the run is listed, and not
// again by a panel opened later.
let handledRevealSeq = 0;

/** Renders nothing while closed, so the filtering and bucketing below do not run. */
export default function RunsDrawer({ open, ...props }: RunsDrawerProps) {
  if (!open) return null;
  return <RunsDrawerBody {...props} />;
}

function RunsDrawerBody({
  onClose,
  onCancelRun,
  onRetryRun,
  onLoadRunWorkflow,
  onDeleteHistoryEntry,
  onMoveRun,
  onClearQueue,
  onClearHistory,
  allowCompare = true,
  nodeNames,
  objectInfo,
  outputFolders = true,
  olderRuns = false,
}: Omit<RunsDrawerProps, 'open'>) {
  const { t, i18n } = useTranslation();
  // Every run is listed, whoever started it: any of them can be followed and cancelled from here.
  const runs = useRuns();
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<RunFilter>('all');
  const [collapsedHistoryBuckets, setCollapsedHistoryBuckets] = useState<Set<HistoryBucketId>>(new Set());
  const [expandedRunId, setExpandedRunId] = useAtom(openRunIdAtom);

  // In the order they start: what runs now, then what waits, next one first.
  const queue = useMemo(() => runs.filter(isActiveRun).reverse(), [runs]);
  const older = useOlderRuns();
  const olderIds = useMemo(() => new Set(older.map(run => run.run_id)), [older]);
  const historicalRuns = useMemo(() => withOlderRuns(runs.filter(run => !isActiveRun(run)), older), [runs, older]);
  const allRuns = useMemo(() => [...queue, ...historicalRuns], [queue, historicalRuns]);
  const filteredRuns = useMemo(() => {
    const trimmed = query.trim().toLowerCase();
    return allRuns.filter(run => {
      if (!matchesRunFilter(run, statusFilter)) return false;
      if (!trimmed) return true;
      const name = (run.workflow_name || '').toLowerCase();
      return name.includes(trimmed) || run.run_id.toLowerCase().includes(trimmed);
    });
  }, [allRuns, query, statusFilter]);
  const filteredQueue = filteredRuns.filter(isActiveRun);
  const filteredHistory = useMemo(() => filteredRuns.filter(run => !isActiveRun(run)), [filteredRuns]);
  const historyBuckets = useMemo(() => bucketHistory(filteredHistory), [filteredHistory]);
  const waitingLocal = useMemo(() => filteredQueue.filter(run => run.status === 'pending' && run.options?.cloud !== true), [filteredQueue]);

  // The comparison picks two local runs that finished or failed; this one and the newest other one.
  const comparable = useMemo(
    () => historicalRuns.filter(run => run.options?.cloud !== true && (run.status === 'completed' || run.status === 'error')),
    [historicalRuns],
  );
  const comparableRef = useRef(comparable);
  comparableRef.current = comparable;
  const onCompareRun = useCallback((run: RunRecord) => {
    const other = comparableRef.current.find(candidate => candidate.run_id !== run.run_id);
    openModal('outputDiff', { leftRunId: run.run_id, rightRunId: other?.run_id });
  }, []);

  // The new run takes the steps of the one it repeats, which an older run's summary leaves out.
  const olderIdsRef = useRef(olderIds);
  olderIdsRef.current = olderIds;
  const retryRun = useCallback((run: RunRecord) => {
    if (!olderIdsRef.current.has(run.run_id)) {
      void onRetryRun?.(run);
      return;
    }
    void loadRunDetail(run)
      .then(detail => ({ ...run, execution_plan: detail.plan }), () => run)
      .then(known => { void onRetryRun?.(known); });
  }, [onRetryRun]);

  const actions = useMemo<RunRowActions>(() => ({
    onCancelRun, onRetryRun: onRetryRun && retryRun, onLoadRunWorkflow, onDeleteHistoryEntry, onMoveRun,
    onCompareRun: allowCompare ? onCompareRun : undefined,
  }), [onCancelRun, onRetryRun, onLoadRunWorkflow, onDeleteHistoryEntry, onMoveRun, allowCompare, onCompareRun, retryRun]);

  const toggleRun = useCallback((runId: string) => {
    setExpandedRunId(previous => previous === runId ? null : runId);
  }, [setExpandedRunId]);

  // A run asked for elsewhere (a message, the assistant) shows past a filter
  // and in a folded section; its row then scrolls itself into view. One that
  // is not listed yet is shown when it is.
  const revealRequest = useAtomValue(revealRunAtom);
  const revealListed = useMemo(
    () => revealRequest !== null && allRuns.some(run => run.run_id === revealRequest.runId), [allRuns, revealRequest],
  );
  const listed = useRef({ allRuns, filteredRuns });
  listed.current = { allRuns, filteredRuns };
  useEffect(() => {
    if (!revealRequest || !revealListed || revealRequest.seq <= handledRevealSeq) return;
    const isWanted = (run: RunRecord) => run.run_id === revealRequest.runId;
    const wanted = listed.current.allRuns.find(isWanted);
    if (!wanted) return;
    handledRevealSeq = revealRequest.seq;
    if (!listed.current.filteredRuns.some(isWanted)) {
      setQuery('');
      setStatusFilter('all');
    }
    const bucket = bucketIdForRun(wanted, new Date());
    setCollapsedHistoryBuckets(previous => (previous.has(bucket) ? new Set([...previous].filter(id => id !== bucket)) : previous));
  }, [revealRequest, revealListed]);

  const wantedRun = olderRuns && !revealListed && revealRequest && revealRequest.seq > handledRevealSeq ? revealRequest : null;
  // The request is this panel's, so this panel closes it: a run that cannot be
  // read must not clear the filter and the search when a later page brings it.
  const settleWantedRun = useCallback((seq: number) => {
    handledRevealSeq = Math.max(handledRevealSeq, seq);
  }, []);

  const toggleHistoryBucket = (id: HistoryBucketId) => {
    setCollapsedHistoryBuckets(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const card = (run: RunRecord, queuePosition?: { index: number; count: number }) => (
    <RunCard
      key={run.run_id}
      run={run}
      expanded={expandedRunId === run.run_id}
      reveal={revealRequest?.runId === run.run_id ? revealRequest.seq : 0}
      older={olderIds.has(run.run_id)}
      onToggle={toggleRun}
      actions={actions}
      queuePosition={queuePosition}
      names={nodeNames}
      objectInfo={objectInfo}
      outputFolder={outputFolders}
      t={t}
      locale={i18n.language}
    />
  );

  return (
    <aside className="runs-drawer" role="complementary" aria-label={t('runsDrawer.title')}>
      {/* The counts are on the filters below. */}
      <div className="runs-drawer-header">
        <div className="runs-drawer-title">{t('runsDrawer.title')}</div>
        <button className="btn btn-icon btn-sm" onClick={onClose} title={t('runsDrawer.closeTitle')} aria-label={t('runsDrawer.closeTitle')}>
          <Icon name="close" size={14} />
        </button>
      </div>

      <div className="runs-drawer-toolbar">
        <input
          type="search"
          className="text-input runs-drawer-search"
          placeholder={t('runsDrawer.filterPlaceholder')}
          value={query}
          onChange={event => setQuery(event.target.value)}
          aria-label={t('runsDrawer.filterLabel')}
        />
        <RunFilters runs={allRuns} value={statusFilter} onChange={setStatusFilter} t={t} />
      </div>

      <div className="runs-drawer-actions">
        {onClearQueue && queue.some(isLocalRun) && (
          <button className="btn btn-sm btn-ghost" onClick={onClearQueue} type="button" title={t('console.clearQueuedRuns')}>
            <Icon name="trash" size={12} /> {t('console.clearQueue')}
          </button>
        )}
        {allowCompare && <button
          type="button"
          className="btn btn-sm btn-ghost"
          onClick={() => openModal('outputDiff', {})}
          disabled={comparable.length === 0}
          title={t('console.compareRunsTitle')}
        >
          <Icon name="layers" size={12} /> {t('console.compareRuns')}
        </button>}
        {onClearHistory && historicalRuns.some(isLocalRun) && (
          <button className="btn btn-sm btn-ghost" onClick={onClearHistory} type="button" title={t('console.clearHistoryTitle')}>
            <Icon name="trash" size={12} /> {t('console.clearHistory')}
          </button>
        )}
      </div>

      <div className="runs-drawer-body">
        {filteredRuns.length === 0 ? (
          <div className="runs-drawer-empty">
            {allRuns.length > 0 ? t('console.historyNoMatches') : t('runsDrawer.empty')}
          </div>
        ) : (
          <>
            {filteredQueue.length > 0 && (
              <section className="runs-drawer-section">
                <div className="runs-drawer-section-title">{t('runsDrawer.activeSection')}</div>
                <div className="queue-run-list">
                  {filteredQueue.map(run => {
                    const index = waitingLocal.indexOf(run);
                    return card(run, index >= 0 ? { index, count: waitingLocal.length } : undefined);
                  })}
                </div>
              </section>
            )}
            {filteredHistory.length > 0 && (
              <section className="runs-drawer-section">
                <div className="runs-drawer-section-title">{t('runsDrawer.historySection')}</div>
                <div className="history-bucket-list">
                  {historyBuckets.map(bucket => {
                    const collapsed = collapsedHistoryBuckets.has(bucket.id);
                    return (
                      <section key={bucket.id} className="history-bucket">
                        <button
                          type="button"
                          className="history-bucket-header"
                          onClick={() => toggleHistoryBucket(bucket.id)}
                          aria-expanded={!collapsed}
                        >
                          <Icon name={collapsed ? 'chevronRight' : 'chevronDown'} size={12} />
                          <span className="history-bucket-label">{historyBucketLabel(t, bucket.id, i18n.language)}</span>
                          <span className="history-bucket-count">{bucket.runs.length}</span>
                        </button>
                        {!collapsed && (
                          <div className="queue-run-list history-run-list">
                            {bucket.runs.map(run => card(run))}
                          </div>
                        )}
                      </section>
                    );
                  })}
                </div>
              </section>
            )}
          </>
        )}
        {olderRuns && (
          <OlderRuns
            filtered={statusFilter !== 'all' || query.trim() !== ''}
            wantedRun={wantedRun}
            onWantedRunSettled={settleWantedRun}
            t={t}
          />
        )}
      </div>
    </aside>
  );
}
