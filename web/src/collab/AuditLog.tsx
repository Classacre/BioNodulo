import { useState, useEffect, useCallback, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { AuditEntry } from './types';
import Dialog from '../components/ui/Dialog';
import { apiGet, apiGetBlob } from '../api/client';
import { collabHostOf } from '../api/remoteBase';
import { logError } from '../state/logging';
import '../i18n/locales/en-surfaces/collab';

const API_BASE = 'api/collab';
const PAGE_SIZE = 50;

interface AuditLogProps {
  workflowId: string;
  isOpen: boolean;
  onClose: () => void;
}

/** How an action is marked in the list: what it did to the workflow. */
function actionTone(action: string): 'added' | 'removed' | 'changed' | 'comment' | 'people' {
  if (action.endsWith('_create')) return 'added';
  if (action.endsWith('_delete')) return 'removed';
  if (action.startsWith('comment_')) return 'comment';
  if (action === 'share' || action === 'join' || action === 'leave') return 'people';
  return 'changed';
}

function formatDate(ts: string): string {
  const d = new Date(ts);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')} ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
}

export default function AuditLog({ workflowId, isOpen, onClose }: AuditLogProps) {
  const { t } = useTranslation();
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [filterUser, setFilterUser] = useState('');
  const [filterAction, setFilterAction] = useState('');
  const [filterFrom, setFilterFrom] = useState('');
  const [filterTo, setFilterTo] = useState('');

  const fetchAudit = useCallback(async () => {
    if (!workflowId) return;
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (filterUser) params.set('user_id', filterUser);
      if (filterAction) params.set('action', filterAction);
      if (filterFrom) params.set('from_date', filterFrom);
      if (filterTo) params.set('to_date', filterTo);
      const query = params.toString();
      const data = await apiGet<{ entries: AuditEntry[]; count: number }>(
        `${API_BASE}/workflows/${workflowId}/audit${query ? `?${query}` : ''}`, { collabHost: collabHostOf(workflowId) },
      );
      setEntries(data.entries ?? []);
      setError(null);
      setPage(1);
    } catch (err) {
      logError('collab.audit.load', err);
      setError(t('collab.auditLoadError'));
    } finally {
      setLoading(false);
    }
  }, [workflowId, filterUser, filterAction, filterFrom, filterTo, t]);

  useEffect(() => {
    if (!isOpen) return;
    fetchAudit();
  }, [isOpen, fetchAudit]);

  const uniqueUsers = useMemo(() => {
    const map = new Map<string, string>();
    entries.forEach(e => map.set(e.user_id, e.user_name));
    return Array.from(map.entries());
  }, [entries]);

  const uniqueActions = useMemo(() => {
    const set = new Set<string>();
    entries.forEach(e => set.add(e.action));
    return Array.from(set);
  }, [entries]);
  const actionLabel = useCallback((action: string): string => {
    const key = `collab.auditAction.${action}`;
    const translated = t(key);
    return translated === key ? action : translated;
  }, [t]);
  const targetTypeLabel = useCallback((targetType: string): string => {
    const key = `collab.auditTarget.${targetType}`;
    const translated = t(key);
    return translated === key ? targetType : translated;
  }, [t]);

  // Summary stats
  const stats = useMemo(() => {
    if (entries.length === 0) return null;
    const actionCounts: Record<string, number> = {};
    entries.forEach(e => { actionCounts[e.action] = (actionCounts[e.action] || 0) + 1; });
    const mostCommon = Object.entries(actionCounts).sort((a, b) => b[1] - a[1])[0];
    return { total: entries.length, uniqueUsers: uniqueUsers.length, mostCommon };
  }, [entries, uniqueUsers.length]);

  // Pagination
  const totalPages = Math.max(1, Math.ceil(entries.length / PAGE_SIZE));
  const paginated = entries.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE);

  const handleExportCsv = async () => {
    try {
      const params = new URLSearchParams();
      if (filterUser) params.set('user_id', filterUser);
      if (filterAction) params.set('action', filterAction);
      if (filterFrom) params.set('from_date', filterFrom);
      if (filterTo) params.set('to_date', filterTo);
      const query = params.toString();
      const blob = await apiGetBlob(
        `${API_BASE}/workflows/${workflowId}/audit/export${query ? `?${query}` : ''}`, { collabHost: collabHostOf(workflowId) },
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `audit-${workflowId}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      logError('collab.audit.export', err);
      setError(t('collab.auditExportError'));
    }
  };

  if (!isOpen) return null;

  return (
    <Dialog
      title={t('collab.auditLogTitle')}
      onClose={onClose}
      placement="side"
      width={340}
      className="collab-sheet"
      header={<button className="btn btn-sm" onClick={handleExportCsv}>{t('collab.auditExportCsv')}</button>}
    >

      {stats && (
        <div className="audit-summary">
          <span>{t('collab.auditActionsCount', { count: stats.total })}</span>
          <span aria-hidden="true">·</span>
          <span>{t('collab.auditUsersCount', { count: stats.uniqueUsers })}</span>
          <span aria-hidden="true">·</span>
          <span>{t('collab.auditTopAction', { action: actionLabel(stats.mostCommon?.[0] ?? ''), count: stats.mostCommon?.[1] ?? 0 })}</span>
        </div>
      )}

      <div className="audit-filters">
        <select className="select-input" aria-label={t('collab.auditAllUsers')} value={filterUser} onChange={e => setFilterUser(e.target.value)}>
          <option value="">{t('collab.auditAllUsers')}</option>
          {uniqueUsers.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
        </select>
        <select className="select-input" aria-label={t('collab.auditAllActions')} value={filterAction} onChange={e => setFilterAction(e.target.value)}>
          <option value="">{t('collab.auditAllActions')}</option>
          {uniqueActions.map(a => <option key={a} value={a}>{actionLabel(a)}</option>)}
        </select>
        <label className="audit-date">
          {t('collab.auditFrom')}
          <input type="date" className="text-input" value={filterFrom} onChange={e => setFilterFrom(e.target.value)} />
        </label>
        <label className="audit-date">
          {t('collab.auditTo')}
          <input type="date" className="text-input" value={filterTo} onChange={e => setFilterTo(e.target.value)} />
        </label>
        <button type="button" className="btn btn-sm audit-apply" onClick={fetchAudit}>{t('collab.auditApplyFilters')}</button>
      </div>

      {error && <div className="collab-sheet-error" role="alert">{error}</div>}

      <div className="audit-table">
        {loading && entries.length === 0 && <div className="collab-sheet-empty">{t('collab.auditLoading')}</div>}
        {entries.length === 0 && !loading && <div className="collab-sheet-empty">{t('collab.auditEmpty')}</div>}
        {entries.length > 0 && (
          <div className="audit-row audit-row-head">
            <span className="audit-time">{t('collab.auditColumnTime')}</span>
            <span className="audit-user">{t('collab.auditColumnUser')}</span>
            <span className="audit-action-cell">{t('collab.auditColumnAction')}</span>
            <span className="audit-target">{t('collab.auditColumnTarget')}</span>
          </div>
        )}
        {paginated.map(entry => (
          <div key={entry.id} className="audit-row">
            <span className="audit-time">{formatDate(entry.performed_at)}</span>
            <span className="audit-user">{entry.user_name}</span>
            <span className="audit-action-cell">
              <span className="audit-action" data-tone={actionTone(entry.action)}>{actionLabel(entry.action)}</span>
            </span>
            <span className="audit-target">{targetTypeLabel(entry.target_type)}:{entry.target_id.slice(0, 12)}</span>
          </div>
        ))}
      </div>

      {entries.length > PAGE_SIZE && (
        <div className="audit-pages">
          <button type="button" className="btn btn-xs" onClick={() => setPage(p => Math.max(1, p - 1))} disabled={page <= 1}>{t('collab.auditPrevious')}</button>
          <span>{page} / {totalPages}</span>
          <button type="button" className="btn btn-xs" onClick={() => setPage(p => Math.min(totalPages, p + 1))} disabled={page >= totalPages}>{t('collab.auditNext')}</button>
        </div>
      )}
    </Dialog>
  );
}
