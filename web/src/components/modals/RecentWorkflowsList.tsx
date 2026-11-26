import '../../styles/ux/first-run.css';
import { useEffect, useState } from 'react';
import type { TFunction } from 'i18next';
import { useTranslation } from 'react-i18next';
import {
  forgetRecentWorkflow, getRecentWorkflows, setRecentTags, subscribeRecentWorkflows, type RecentWorkflow,
} from '../../state/recentWorkflows';
import type { BrowserStorageScope } from '../../utils/browserStorageScope';
import '../../i18n/locales/en-surfaces/gettingStarted';

/** How many recent workflows the list shows. */
const SHOWN = 8;

interface RecentWorkflowsListProps {
  /** Whose recent workflows: the browser storage of this account and team. */
  storageScope: BrowserStorageScope;
  onOpen: (entry: RecentWorkflow) => void;
}

function sourceLabel(source: RecentWorkflow['source'], t: TFunction): string {
  switch (source) {
    case 'template': return t('gettingStarted.recentSource.template');
    case 'import': return t('gettingStarted.recentSource.import');
    case 'collab': return t('gettingStarted.recentSource.collab');
    case 'workspace': return t('gettingStarted.recentSource.workspace');
    case 'manual': return t('gettingStarted.recentSource.manual');
    default: return source;
  }
}

function timeAgo(ts: number, t: TFunction, locale?: string): string {
  const sec = Math.floor((Date.now() - ts) / 1000);
  if (sec < 60) return t('gettingStarted.recentJustNow');
  const min = Math.floor(sec / 60);
  if (min < 60) return t('gettingStarted.recentMinutesAgo', { count: min });
  const hr = Math.floor(min / 60);
  if (hr < 24) return t('gettingStarted.recentHoursAgo', { count: hr });
  const day = Math.floor(hr / 24);
  if (day < 7) return t('gettingStarted.recentDaysAgo', { count: day });
  return new Date(ts).toLocaleDateString(locale);
}

/**
 * The workflows opened lately in this browser, newest first, with a tag
 * filter. Each row opens the workflow, edits its tags or removes it from the
 * list (the workflow itself is not touched). Renders nothing when the list is
 * empty.
 */
export default function RecentWorkflowsList({ storageScope, onOpen }: RecentWorkflowsListProps) {
  const { t, i18n } = useTranslation();
  const [recents, setRecents] = useState<RecentWorkflow[]>(() => getRecentWorkflows(storageScope));
  const [tagFilter, setTagFilter] = useState('');
  const [editing, setEditing] = useState<{ id: string; draft: string } | null>(null);
  useEffect(() => subscribeRecentWorkflows(() => setRecents(getRecentWorkflows(storageScope))), [storageScope]);

  if (recents.length === 0) return null;
  const allTags = Array.from(new Set(recents.flatMap(entry => entry.tags || []))).sort();
  const shown = (tagFilter ? recents.filter(entry => (entry.tags || []).includes(tagFilter)) : recents).slice(0, SHOWN);

  const saveTags = (id: string, draft: string) => {
    setRecentTags(id, draft.split(',').map(tag => tag.trim()).filter(Boolean), storageScope);
    setRecents(getRecentWorkflows(storageScope));
    setEditing(null);
  };

  return (
    <section className="welcome-section">
      <div className="welcome-recents-head">
        <h3 className="welcome-section-title">{t('gettingStarted.recentsTitle')}</h3>
        {allTags.length > 0 && (
          <div className="welcome-recents-filter">
            <button
              type="button"
              className={`env-type-tab ${!tagFilter ? 'active' : ''}`}
              aria-pressed={!tagFilter}
              onClick={() => setTagFilter('')}
            >{t('gettingStarted.recentsAll')}</button>
            {allTags.map(tag => (
              <button
                key={tag}
                type="button"
                className={`env-type-tab ${tagFilter === tag ? 'active' : ''}`}
                aria-pressed={tagFilter === tag}
                onClick={() => setTagFilter(tag === tagFilter ? '' : tag)}
              >#{tag}</button>
            ))}
          </div>
        )}
      </div>
      <ul className="welcome-recents">
        {shown.map(entry => (
          <li key={entry.id} className="welcome-recent">
            {entry.thumbnailUrl
              ? <img className="welcome-recent-thumb" src={entry.thumbnailUrl} alt="" />
              : <span className="welcome-recent-thumb" aria-hidden="true" />}
            <span className="welcome-recent-text">
              <span className="welcome-recent-name">{entry.name}</span>
              <span className="welcome-recent-meta">
                {t('gettingStarted.recentMeta', {
                  source: sourceLabel(entry.source, t),
                  nodes: t('gettingStarted.recentNodeCount', { count: entry.nodeCount ?? 0 }),
                  age: timeAgo(entry.openedAt, t, i18n.language),
                })}
              </span>
              {entry.tags && entry.tags.length > 0 && (
                <span className="welcome-recent-tags">
                  {entry.tags.map(tag => <span key={tag} className="welcome-recent-tag">#{tag}</span>)}
                </span>
              )}
            </span>
            {editing?.id === entry.id ? (
              <input
                autoFocus
                className="welcome-recent-tag-input"
                value={editing.draft}
                onChange={event => setEditing({ id: entry.id, draft: event.target.value })}
                placeholder={t('gettingStarted.recentTagsPlaceholder')}
                aria-label={t('gettingStarted.recentTagsLabel')}
                onBlur={() => saveTags(entry.id, editing.draft)}
                onKeyDown={event => {
                  if (event.key === 'Enter') event.currentTarget.blur();
                  else if (event.key === 'Escape') {
                    // Cancels the tag edit only; the next Escape closes the dialog.
                    event.preventDefault();
                    setEditing(null);
                  }
                }}
              />
            ) : (
              <button
                type="button"
                className="btn btn-ghost welcome-recent-action"
                aria-label={t('gettingStarted.recentEditTagsLabel', { name: entry.name })}
                onClick={() => setEditing({ id: entry.id, draft: (entry.tags || []).join(', ') })}
              >{t('gettingStarted.recentEditTags')}</button>
            )}
            <button
              type="button"
              className="btn btn-ghost welcome-recent-action"
              aria-label={t('gettingStarted.recentRemoveLabel', { name: entry.name })}
              onClick={() => forgetRecentWorkflow(entry.id, storageScope)}
            >{t('gettingStarted.recentRemove')}</button>
            <button
              type="button"
              className="btn welcome-recent-action"
              aria-label={t('gettingStarted.recentOpenLabel', { name: entry.name })}
              onClick={() => onOpen(entry)}
            >{t('gettingStarted.recentOpen')}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
