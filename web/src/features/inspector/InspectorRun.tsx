// The inspector's Run tab: what the last run of the open workflow did to one
// node. Its state with the local time it started and how long it took, the
// whole reason of a failure with Copy, every output (the node lists three),
// and the node's last log lines with the way to them in the console. The
// lines come from the console's buffer; a run whose lines the buffer no
// longer holds is asked of the engine, for this node only.
import { useEffect, useMemo, useState } from 'react';
import { useAtomValue } from 'jotai';
import { selectAtom } from 'jotai/utils';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import { apiGet } from '../../api/client';
import { CommandButton } from '../../commands/CommandButton';
import Icon from '../../components/ui/Icon';
import { Elapsed } from '../runFeedback/NodeRunBadge';
import { NodeRunOutputs } from '../runFeedback/NodeRunResult';
import { nodeResultAtomFamily, type NodeResult } from '../runFeedback/runResults';
import { copyText, runNodeStateLabel, runSkipReasonLabel, type RunNodeState } from '../runs/runDetail';
import { logIndexAtom } from '../../state/logs';
import { foreignRunIdsAtom } from '../../state/runs';
import type { LogEntry } from '../../types';
import { formatClock, formatDuration } from '../../utils/runTime';
import '../../i18n/locales/en-surfaces/inspector';
import '../../i18n/locales/en-surfaces/runDetail';

/** The log lines the tab shows: the newest ones. */
export const RUN_TAB_LINES = 20;

const NO_LINES: LogEntry[] = [];

function sameLines(a: LogEntry[], b: LogEntry[]): boolean {
  return a.length === b.length && a[0] === b[0] && a[a.length - 1] === b[b.length - 1];
}

function stateOf(result: NodeResult): RunNodeState {
  return result.stopping ? 'stopping' : result.status;
}

/** The state of the node in words, with why it was skipped. */
function stateWords(result: NodeResult, t: TFunction): string {
  const label = runNodeStateLabel(t, stateOf(result));
  return result.status === 'skipped' && result.skipReason ? `${label}: ${runSkipReasonLabel(t, result.skipReason)}` : label;
}

/** The node's state in its last run as a chip, for the inspector's header; nothing before it ran. */
export function RunStatus({ nodeId }: { nodeId: string }) {
  const { t } = useTranslation();
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  if (!result) return null;
  const state = stateOf(result);
  return (
    <span className={`inspector-run-status is-${state}`} title={stateWords(result, t)}>
      {(state === 'running' || state === 'stopping') && <Icon name="spinner" size={11} />}
      {state === 'error' && <Icon name="warning" size={11} />}
      {(state === 'completed' || state === 'cached') && <Icon name="check" size={11} />}
      <span>{runNodeStateLabel(t, state)}</span>
      {state === 'running' && result.startedAt && <Elapsed since={result.startedAt} />}
    </span>
  );
}

// Lines read from the engine, by run and node, for this page's lifetime: a
// finished run's log does not change. An answer for a run that was still
// going is shown but not kept, as more lines may come.
const fetchedLines = new Map<string, LogEntry[]>();

function useEngineLines(runId: string, nodeId: string, wanted: boolean): LogEntry[] | null {
  const key = `${runId}\n${nodeId}`;
  const [lines, setLines] = useState<LogEntry[] | null>(() => fetchedLines.get(key) ?? null);
  useEffect(() => {
    if (!wanted) return;
    const known = fetchedLines.get(key);
    if (known) {
      setLines(known);
      return;
    }
    let live = true;
    const query = `node_id=${encodeURIComponent(nodeId)}&tail=${RUN_TAB_LINES}`;
    apiGet<{ logs?: Array<Record<string, unknown>>; finished_at?: string | null }>(`/api/runs/${encodeURIComponent(runId)}/logs?${query}`)
      .then(data => {
        const read = (Array.isArray(data?.logs) ? data.logs : []).map((line): LogEntry => ({
          run_id: runId,
          node_id: String(line.node_id || nodeId),
          level: (line.level as LogEntry['level']) || 'info',
          message: String(line.message ?? ''),
          timestamp: String(line.timestamp ?? ''),
        }));
        if (data?.finished_at) fetchedLines.set(key, read);
        if (live) setLines(read);
      })
      .catch(() => { if (live) setLines([]); });
    return () => { live = false; };
  }, [key, runId, nodeId, wanted]);
  return wanted ? lines : null;
}

export interface InspectorRunProps {
  nodeId: string;
  /** The editor runs workflows on this computer, so the engine can be asked for a run's log. */
  localEngine: boolean;
}

export default function InspectorRun({ nodeId, localEngine }: InspectorRunProps) {
  const { t, i18n } = useTranslation();
  const result = useAtomValue(nodeResultAtomFamily(nodeId));
  const nodeLinesAtom = useMemo(
    () => selectAtom(logIndexAtom, index => index.byNode.get(nodeId) ?? NO_LINES, sameLines),
    [nodeId],
  );
  const nodeLines = useAtomValue(nodeLinesAtom);
  // Another open workflow can use this node id; its runs' lines are not this node's.
  const foreignRuns = useAtomValue(foreignRunIdsAtom);
  const runId = result?.runId;
  const buffered = useMemo(
    () => (runId && !foreignRuns.has(runId) ? nodeLines.filter(line => line.run_id === runId) : NO_LINES),
    [nodeLines, runId, foreignRuns],
  );
  const finished = Boolean(result && result.status !== 'running');
  const engineLines = useEngineLines(runId ?? '', nodeId, Boolean(runId) && localEngine && finished && buffered.length === 0);
  const [copied, setCopied] = useState(false);

  // In the tab's scrolling body, so the text keeps the panel's padding.
  if (!result) return <div className="inspector-scroll"><p className="inspector-empty">{t('inspector.run.notRun')}</p></div>;

  const lines = (buffered.length > 0 ? buffered : engineLines ?? NO_LINES).slice(-RUN_TAB_LINES);
  const started = result.startedAt ? Date.parse(result.startedAt) : NaN;
  const ended = result.endedAt ? Date.parse(result.endedAt) : NaN;
  const duration = Number.isFinite(started) && Number.isFinite(ended) && ended >= started ? ended - started : null;
  const outputs = (result.status === 'completed' || result.status === 'cached') && result.outputs
    && Object.keys(result.outputs).length > 0;

  return (
    <div className="inspector-scroll inspector-run" data-stale={result.stale || undefined}>
      <dl className="inspector-facts">
        <dt>{t('inspector.run.state')}</dt>
        <dd><RunStatus nodeId={nodeId} /> {result.status === 'skipped' && <span className="inspector-run-why">{stateWords(result, t)}</span>}</dd>
        {result.startedAt && (
          <>
            <dt>{t('inspector.run.started')}</dt>
            <dd>{formatClock(result.startedAt, i18n.language)}</dd>
          </>
        )}
        {duration !== null && (
          <>
            <dt>{t('inspector.run.duration')}</dt>
            <dd>{formatDuration(duration, i18n.language)}</dd>
          </>
        )}
      </dl>
      {result.cached && <p className="inspector-note">{t('runFeedback.cachedTitle')}</p>}
      {result.stale && <p className="inspector-note">{t('inspector.run.stale')}</p>}

      {result.status === 'error' && (
        <section className="inspector-block" aria-labelledby={`inspector-run-error-${nodeId}`}>
          <h3 id={`inspector-run-error-${nodeId}`} className="inspector-block-title">{t('inspector.run.reason')}</h3>
          <pre className="inspector-run-reason">{result.error || t('inspector.run.noReason')}</pre>
          {result.error && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => {
                void copyText(result.error ?? '');
                setCopied(true);
              }}
            >
              <Icon name="copy" size={12} /> {copied ? t('runFeedback.copied') : t('runDetail.copyReason')}
            </button>
          )}
        </section>
      )}

      {outputs && (
        <section className="inspector-block" aria-labelledby={`inspector-run-outputs-${nodeId}`}>
          <h3 id={`inspector-run-outputs-${nodeId}`} className="inspector-block-title">{t('inspector.run.outputs')}</h3>
          <div className="node-run-result inspector-run-outputs">
            <NodeRunOutputs nodeId={nodeId} result={result} />
          </div>
        </section>
      )}

      <section className="inspector-block" aria-labelledby={`inspector-run-log-${nodeId}`}>
        <div className="inspector-block-head">
          <h3 id={`inspector-run-log-${nodeId}`} className="inspector-block-title">{t('inspector.run.log')}</h3>
          <CommandButton
            commandId="runs.viewLog"
            args={{ runId: result.runId, nodeId }}
            className="btn btn-sm"
            label={t('inspector.run.openInConsole')}
          >
            <Icon name="console" size={12} /> {t('inspector.run.openInConsole')}
          </CommandButton>
        </div>
        {lines.length === 0
          ? <p className="inspector-empty">{engineLines === null && finished && localEngine ? t('inspector.run.loadingLog') : t('inspector.run.noLog')}</p>
          : (
            <ol className="inspector-log" aria-label={t('inspector.run.logLabel', { count: lines.length })}>
              {lines.map((line, index) => (
                <li key={`${line.timestamp}-${index}`} className={`inspector-log-line is-${line.level}`}>
                  <span className="inspector-log-time">{formatClock(line.timestamp, i18n.language)}</span>
                  <span className="inspector-log-message">{line.message}</span>
                </li>
              ))}
            </ol>
          )}
      </section>
    </div>
  );
}
