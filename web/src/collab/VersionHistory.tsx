import { useState, useEffect, useCallback } from 'react';
import { useTranslation } from 'react-i18next';
import type { WorkflowVersion, VersionDiffResult } from './types';
import VersionDiff from './VersionDiff';
import Dialog from '../components/ui/Dialog';
import Icon from '../components/ui/Icon';
import { confirmDialog, promptDialog } from '../components/ui';
import { apiDelete, apiGet, apiPost } from '../api/client';
import { collabHostOf } from '../api/remoteBase';
import { logError } from '../state/logging';
import '../i18n/locales/en-surfaces/collab';

const API_BASE = 'api/collab';

interface VersionHistoryProps {
  workflowId: string;
  isOpen: boolean;
  onClose: () => void;
  onRestore: (versionJson: unknown) => void;
}

function timeAgo(ts: string, translate: (key: string, options?: Record<string, unknown>) => string): string {
  const s = Math.floor((Date.now() - new Date(ts).getTime()) / 1000);
  if (s < 60) return translate('collab.timeJustNow');
  if (s < 3600) return translate('collab.timeMinutesAgo', { count: Math.floor(s / 60) });
  if (s < 86400) return translate('collab.timeHoursAgo', { count: Math.floor(s / 3600) });
  return translate('collab.timeDaysAgo', { count: Math.floor(s / 86400) });
}

export default function VersionHistory({ workflowId, isOpen, onClose, onRestore }: VersionHistoryProps) {
  const { t } = useTranslation();
  const [versions, setVersions] = useState<WorkflowVersion[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [diffData, setDiffData] = useState<{ a: WorkflowVersion; b: WorkflowVersion; diff: VersionDiffResult } | null>(null);

  const fetchVersions = useCallback(async () => {
    if (!workflowId) return;
    setLoading(true);
    try {
      const data = await apiGet<{ versions: WorkflowVersion[]; count: number }>(
        `${API_BASE}/workflows/${workflowId}/versions`, { collabHost: collabHostOf(workflowId) },
      );
      setVersions(data.versions ?? []);
      setError(null);
    } catch (err) {
      logError('collab.versionHistory.load', err);
      setError(t('collab.versionHistoryLoadError'));
    } finally {
      setLoading(false);
    }
  }, [workflowId, t]);

  useEffect(() => {
    if (!isOpen) return;
    fetchVersions();
  }, [isOpen, fetchVersions]);

  const handleSaveVersion = async () => {
    const name = await promptDialog({
      title: t('collab.versionHistorySavePromptTitle'),
      message: t('collab.versionHistorySavePromptMessage'),
      inputLabel: t('collab.versionHistorySavePromptInputLabel'),
      placeholder: t('collab.versionHistorySavePromptPlaceholder'),
      confirmLabel: t('collab.versionHistorySavePromptConfirm'),
    });
    if (name === null) return;
    setSaving(true);
    try {
      await apiPost(`${API_BASE}/workflows/${workflowId}/versions`, { name: name || null }, { collabHost: collabHostOf(workflowId) });
      fetchVersions();
    } catch (err) {
      logError('collab.versionHistory.save', err);
      setError(t('collab.versionHistorySaveError'));
    } finally {
      setSaving(false);
    }
  };

  const handleRestore = async (versionId: string) => {
    const ok = await confirmDialog({
      title: t('collab.versionHistoryRestoreConfirmTitle'),
      message: t('collab.versionHistoryRestoreConfirmMessage'),
      confirmLabel: t('collab.versionHistoryRestore'),
      tone: 'warning',
    });
    if (!ok) return;
    try {
      const data = await apiPost<{ snapshot: unknown }>(`${API_BASE}/versions/${versionId}/restore`, undefined, { collabHost: collabHostOf(workflowId) });
      onRestore(data.snapshot);
      onClose();
    } catch (err) {
      logError('collab.versionHistory.restore', err);
      setError(t('collab.versionHistoryRestoreError'));
    }
  };

  const handleDelete = async (versionId: string) => {
    const ok = await confirmDialog({
      title: t('collab.versionHistoryDeleteConfirmTitle'),
      message: t('collab.versionHistoryDeleteConfirmMessage'),
      confirmLabel: t('common.delete'),
      tone: 'danger',
    });
    if (!ok) return;
    try {
      await apiDelete(`${API_BASE}/versions/${versionId}`, { collabHost: collabHostOf(workflowId) });
      fetchVersions();
    } catch (err) {
      logError('collab.versionHistory.delete', err);
      setError(t('collab.versionHistoryDeleteError'));
    }
  };

  const handleDiff = async (a: WorkflowVersion, b: WorkflowVersion) => {
    try {
      const diff = await apiGet<VersionDiffResult>(`${API_BASE}/versions/${a.id}/diff/${b.id}`, { collabHost: collabHostOf(workflowId) });
      setDiffData({ a, b, diff });
    } catch (err) {
      logError('collab.versionHistory.diff', err);
      setError(t('collab.versionHistoryDiffLoadError'));
    }
  };

  if (!isOpen) return null;

  return (
    <>
      {/* A sheet on the right edge, on the dialog stack like every other dialog. */}
      <Dialog
        title={t('collab.versionHistoryTitle')}
        onClose={onClose}
        placement="side"
        width={340}
        className="collab-sheet"
        header={(
          <button className="btn btn-sm" onClick={handleSaveVersion} disabled={saving}>
            {saving ? t('collab.versionHistorySaving') : t('collab.versionHistorySaveAction')}
          </button>
        )}
      >
        {error && <div className="collab-sheet-error" role="alert">{error}</div>}

        <div className="version-list">
          {loading && versions.length === 0 && <div className="collab-sheet-empty">{t('collab.versionHistoryLoading')}</div>}
          {versions.length === 0 && !loading && <div className="collab-sheet-empty">{t('collab.versionHistoryEmpty')}</div>}
          {versions.map((v, idx) => (
            <div key={v.id} className="version-row">
              <div className="version-head">
                <span
                  className={`version-kind${v.auto_save ? '' : ' is-manual'}`}
                  title={v.auto_save ? t('collab.versionHistoryAutoSaved') : t('collab.versionHistoryManualSave')}
                >
                  <Icon name={v.auto_save ? 'clock' : 'check'} size={12} />
                </span>
                <div className="version-text">
                  <div className="version-name">
                    {v.name || (v.auto_save
                      ? t('collab.versionHistoryAutoSaveName', { count: versions.length - idx })
                      : t('collab.versionHistoryVersionName', { count: versions.length - idx }))}
                  </div>
                  <div className="version-meta">
                    {v.user_name} · {timeAgo(v.created_at, t)} · {t('collab.versionHistoryMeta', { nodes: v.node_count, edges: v.edge_count })}
                  </div>
                </div>
              </div>
              <div className="version-actions">
                <button type="button" className="btn btn-xs" onClick={() => handleRestore(v.id)}>{t('collab.versionHistoryRestore')}</button>
                {idx < versions.length - 1 && (
                  <button type="button" className="btn btn-xs" onClick={() => handleDiff(versions[idx + 1], v)}>{t('collab.versionHistoryDiff')}</button>
                )}
                <button type="button" className="btn btn-xs is-danger" onClick={() => handleDelete(v.id)}>{t('common.delete')}</button>
              </div>
            </div>
          ))}
        </div>
      </Dialog>

      {/* Diff overlay */}
      {diffData && (
        <VersionDiff
          versionA={{ id: diffData.a.id, name: diffData.a.name || t('collab.versionHistoryAutoSaveFallback') }}
          versionB={{ id: diffData.b.id, name: diffData.b.name || t('collab.versionHistoryAutoSaveFallback') }}
          diff={diffData.diff}
          isOpen={!!diffData}
          onClose={() => setDiffData(null)}
        />
      )}
    </>
  );
}
