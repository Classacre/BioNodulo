import { useEffect, useMemo, useState } from 'react';
import type { TFunction } from 'i18next';
import Icon from '../../ui/Icon';
import { apiGetText } from '../../../api/client';
import { logError } from '../../../state/logging';
import { appPath } from '../../../utils/appBase';
import { runDisplayStatus, runStatusLabel } from '../../../utils/runDisplay';
import type { RunRecord } from '../../../types';
import { openInWindow } from './openInWindow';
import '../../../i18n/locales/en-surfaces/console';

/**
 * The provenance report of a finished local run, rendered by the host: the
 * console's selected run when it has finished, else the newest finished run.
 */
export default function ConsoleReportPanel({ history, selectedRunId: consoleRunId, onSelectRun, t }: {
  history: RunRecord[];
  selectedRunId: string | null;
  onSelectRun: (runId: string) => void;
  t: TFunction;
}) {
  const completed = useMemo(
    () => history.filter(r => r.status === 'completed' || r.status === 'error' || r.status === 'cancelled'),
    [history],
  );
  // A run deleted from history, or one still running, falls back to the newest finished run.
  const selectedRunId = completed.some(run => run.run_id === consoleRunId) ? consoleRunId : completed[0]?.run_id ?? null;
  const [reportHtml, setReportHtml] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (!selectedRunId) {
      setReportHtml(null);
      return;
    }
    const runId = selectedRunId;
    let cancelled = false;
    setLoading(true);
    setError(null);
    fetchReport();
    async function fetchReport() {
      try {
        const text = await apiGetText(`/api/runs/${encodeURIComponent(runId)}/report`);
        if (!cancelled) setReportHtml(text);
      } catch (err) {
        if (!cancelled) {
          logError('console.report.fetch', err);
          setError(t('console.reportLoadError'));
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    return () => { cancelled = true; };
  }, [selectedRunId, attempt, t]);

  const downloadManifest = () => {
    if (!selectedRunId) return;
    const url = appPath(`/api/runs/${encodeURIComponent(selectedRunId)}/manifest`);
    const link = document.createElement('a');
    link.href = url;
    link.download = `bionodulo-manifest-${selectedRunId}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  if (completed.length === 0) {
    return <div className="console-report-empty">{t('console.reportEmpty')}</div>;
  }

  return (
    <div className="console-report">
      <div className="console-report-toolbar">
        <label className="console-report-label" htmlFor="console-report-run">{t('console.reportRunLabel')}</label>
        <select
          id="console-report-run"
          className="console-report-select"
          value={selectedRunId ?? ''}
          onChange={event => { if (event.target.value) onSelectRun(event.target.value); }}
        >
          {completed.map(run => (
            <option key={run.run_id} value={run.run_id}>
              {run.workflow_name || run.run_id} - {runStatusLabel(t, runDisplayStatus(run))}
            </option>
          ))}
        </select>
        <button
          className="btn btn-sm"
          onClick={downloadManifest}
          disabled={!selectedRunId}
          title={t('console.downloadManifestTitle')}
        >
          <Icon name="export" size={12} /> {t('console.manifestJson')}
        </button>
        {selectedRunId && (
          <button
            className="btn btn-sm"
            onClick={() => openInWindow(
              appPath(`/api/runs/${encodeURIComponent(selectedRunId)}/report`),
              t('console.openReportTitle'),
            )}
            title={t('console.openReportTitle')}
          >
            <Icon name="link" size={12} /> {t('console.openReport')}
          </button>
        )}
      </div>
      <div className="console-report-frame">
        {loading && <div className="console-report-status">{t('console.loadingReport')}</div>}
        {error && !loading && (
          <div className="console-report-error" role="alert">
            <span>{error}</span>
            <button type="button" className="btn btn-sm" onClick={() => setAttempt(value => value + 1)}>{t('common.retry')}</button>
          </div>
        )}
        {!loading && !error && reportHtml && (
          <iframe title={t('console.runReportTitle')} srcDoc={reportHtml} sandbox="" />
        )}
      </div>
    </div>
  );
}
