// "Recently closed": every closed workflow this browser keeps, with how many
// there are. Each one can be opened again or removed; the last removal can be
// undone in the dialog while it is open, and Remove all asks first. A closed
// workflow that holds work stays here until the person removes it. Loaded the
// first time it opens.

import '../../styles/ux/recently-closed.css';
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useTranslation } from 'react-i18next';
import Dialog from '../../components/ui/Dialog';
import { confirmDialog } from '../../state/dialogs';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import { forgetVersionsOf } from '../versions/forgetVersions';
import { getClosedTabs, subscribeClosedTabs, type ClosedTab } from './closedTabs';
import { rememberClosedTabs, removeClosedTabs, takeClosedTabs } from './closedTabWrites';
import '../../i18n/locales/en-surfaces/workflowTabs';

interface RecentlyClosedDialogProps {
  /** The account whose closed workflows are listed. */
  scope: BrowserStorageScope;
  /** Opens an entry again at its place. */
  onReopen: (key: string) => void;
  onClose: () => void;
}

export default function RecentlyClosedDialog({ scope, onReopen, onClose }: RecentlyClosedDialogProps) {
  const { t, i18n } = useTranslation();
  const entries = useSyncExternalStore(subscribeClosedTabs, () => getClosedTabs(scope));
  // The entry removed last, with its workflow, while it can still be put back.
  const [removed, setRemoved] = useState<ClosedTab | null>(null);
  // Every entry removed here. Their versions go when the dialog closes, since a removal can be undone until then.
  const gone = useRef(new Map<string, ClosedTab>());
  useEffect(() => {
    const entriesGone = gone.current;
    return () => forgetVersionsOf([...entriesGone.values()], scope);
  }, [scope]);
  const when = new Intl.DateTimeFormat(i18n.language, { dateStyle: 'medium', timeStyle: 'short' });
  const name = (entry: ClosedTab) => entry.name || t('common.untitled');

  const remove = (entry: ClosedTab) => {
    const [taken] = takeClosedTabs([entry.key], scope);
    gone.current.set(entry.key, entry);
    setRemoved(taken ?? null);
  };
  const undoRemove = () => {
    if (removed) {
      rememberClosedTabs([removed], scope);
      gone.current.delete(removed.key);
    }
    setRemoved(null);
  };

  const removeAll = async () => {
    const all = getClosedTabs(scope);
    if (all.length === 0) return;
    const ok = await confirmDialog({
      title: t('workflowTabs.recentlyClosed.removeAllTitle', { count: all.length }),
      message: t('workflowTabs.recentlyClosed.removeAllMessage'),
      confirmLabel: t('workflowTabs.recentlyClosed.removeAll'),
      tone: 'danger',
    });
    if (!ok) return;
    removeClosedTabs(all.map(entry => entry.key), scope);
    for (const entry of all) gone.current.set(entry.key, entry);
    setRemoved(null);
  };

  return (
    <Dialog
      title={t('workflowTabs.recentlyClosed.title')}
      size="sm"
      onClose={onClose}
      header={(
        <p className="recently-closed-summary">
          {entries.length === 0 ? t('workflowTabs.recentlyClosed.empty')
            : t('workflowTabs.recentlyClosed.count', { count: entries.length })}
          {entries.length > 0 && <span> {t(entries.some(entry => !entry.content)
            ? 'workflowTabs.recentlyClosed.keptWithCloud' : 'workflowTabs.recentlyClosed.kept')}</span>}
        </p>
      )}
      footer={(
        <>
          <button type="button" className="btn recently-closed-remove-all" disabled={entries.length === 0} onClick={() => { void removeAll(); }}>
            {t('workflowTabs.recentlyClosed.removeAll')}
          </button>
          <button type="button" className="btn btn-primary" onClick={onClose}>{t('common.close')}</button>
        </>
      )}
    >
      {removed && (
        <p className="recently-closed-removed" role="status">
          <span>{t('workflowTabs.recentlyClosed.removed', { name: name(removed) })}</span>
          <button type="button" className="btn btn-sm" onClick={undoRemove}>{t('common.undo')}</button>
        </p>
      )}
      {entries.length > 0 && (
        <ul className="recently-closed-list" aria-label={t('workflowTabs.recentlyClosed.title')}>
          {entries.map(entry => (
            <li key={entry.key} className="recently-closed-row">
              <div className="recently-closed-name">
                <span title={name(entry)}>{name(entry)}</span>
                <time dateTime={new Date(entry.closedAt).toISOString()}>
                  {entry.content ? when.format(entry.closedAt)
                    : t('workflowTabs.recentlyClosed.cloudClosedAt', { time: when.format(entry.closedAt) })}
                </time>
              </div>
              <button
                type="button"
                className="btn btn-sm"
                aria-label={t('workflowTabs.recentlyClosed.reopenNamed', { name: name(entry) })}
                onClick={() => { onReopen(entry.key); onClose(); }}
              >
                {t('workflowTabs.recentlyClosed.reopen')}
              </button>
              <button
                type="button"
                className="btn btn-sm"
                aria-label={t('workflowTabs.recentlyClosed.removeNamed', { name: name(entry) })}
                onClick={() => remove(entry)}
              >
                {t('workflowTabs.recentlyClosed.remove')}
              </button>
            </li>
          ))}
        </ul>
      )}
    </Dialog>
  );
}
