import { useMemo, useState } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Dialog from '../ui/Dialog';
import { SETTINGS_SECTIONS, settingMatches, settingRows, type SettingRow, type SettingsSectionId } from '../../settings/settingRows';
import SettingControl from '../../settings/SettingControl';
import { CUSTOM_ROWS, type CollabRowProps } from '../../settings/customRows';
import { isDesktop } from '../../desktop/host';
import { useSettingsEditorMode } from '../../settings/store';
import { collabConnectionAtom, requestCollab, useCollabShare } from '../../state/collabSession';
import '../../i18n/locales/en-surfaces/settings';

interface SettingsPanelProps {
  onClose: () => void;
  /** The workflow on screen: the collaboration rows are about its room. */
  workflowId?: string;
}

export default function SettingsPanel({ onClose, workflowId = '' }: SettingsPanelProps) {
  const { t } = useTranslation();
  const editorMode = useSettingsEditorMode();
  const [query, setQuery] = useState('');
  const [activeSection, setActiveSection] = useState<SettingsSectionId>('appearance');
  const share = useCollabShare(workflowId);
  const connection = useAtomValue(collabConnectionAtom);
  const collab = useMemo<CollabRowProps>(() => ({
    collabEnabled: share.enabled,
    collabConnected: connection.connected,
    collabConnecting: connection.connecting,
    collabShareLink: share.shareLink,
    hasJoinLink: share.hasJoinLink,
    onCreateCollabSession: () => requestCollab({ type: 'create' }),
    onJoinCollabSession: () => requestCollab({ type: 'join', target: share.joinTarget }),
    onLeaveCollabSession: () => requestCollab({ type: 'leave' }),
  }), [share, connection.connected, connection.connecting]);
  const collabActive = share.enabled;
  const hasShareLink = Boolean(share.shareLink);

  const rows = useMemo(
    () => settingRows({ editorMode, collabActive, hasShareLink, desktop: isDesktop() }),
    [editorMode, collabActive, hasShareLink],
  );
  const sections = SETTINGS_SECTIONS.filter(section => rows.some(row => row.section === section.id));
  const currentSection = sections.some(section => section.id === activeSection) ? activeSection : sections[0]?.id;

  const trimmedQuery = query.trim();
  const matches = useMemo(
    // t is a new function after a language change, so the match follows the language.
    () => (trimmedQuery ? rows.filter(row => settingMatches(row, trimmedQuery, t)) : null),
    [rows, trimmedQuery, t],
  );
  const shown = matches ?? rows.filter(row => row.section === currentSection);
  // While a search shows results from several sections, the navigation marks
  // the section of the first one, or none when nothing matches.
  const highlighted = matches ? matches[0]?.section : currentSection;
  const groups = sections
    .map(section => ({ section, rows: shown.filter(row => row.section === section.id) }))
    .filter(group => group.rows.length > 0);

  return (
    <Dialog
      title={t('settings.title')}
      onClose={onClose}
      width={920}
      maxHeight="84vh"
      className="settings-menu-dialog"
    >
      <div className="settings-menu-layout">
        <nav className="settings-section-tabs" aria-label={t('settings.sectionsNav')}>
          {sections.map(section => (
            <button
              key={section.id}
              type="button"
              className={`settings-section-tab ${highlighted === section.id ? 'active' : ''}`}
              onClick={() => { setQuery(''); setActiveSection(section.id); }}
              aria-current={highlighted === section.id ? 'page' : undefined}
            >
              {t(section.titleKey)}
            </button>
          ))}
        </nav>
        <div className="settings-section-content">
          <div className="settings-search-bar">
            <input
              type="search"
              className="settings-search-input"
              placeholder={t('settings.searchPlaceholder')}
              value={query}
              onChange={event => setQuery(event.target.value)}
              aria-label={t('settings.searchAria')}
            />
            {matches && (
              <div className="settings-search-summary">
                {matches.length === 0
                  ? <span className="settings-search-empty">{t('settings.searchNoMatch', { query: trimmedQuery })}</span>
                  : <span>{t('settings.searchMatchCount', { count: matches.length })}</span>}
                <button type="button" className="settings-search-clear" onClick={() => setQuery('')}>{t('common.clear')}</button>
              </div>
            )}
          </div>
          {groups.map(group => (
            <div className="settings-group" key={group.section.id}>
              <div className="settings-group-title">{t(group.section.titleKey)}</div>
              {group.rows.map(row => <SettingsRow key={row.key} row={row} collab={collab} />)}
            </div>
          ))}
        </div>
      </div>
    </Dialog>
  );
}

function SettingsRow({ row, collab }: { row: SettingRow; collab: CollabRowProps }) {
  if (row.type !== 'custom') return <SettingControl row={row} />;
  const Row = CUSTOM_ROWS[row.row];
  return <Row row={row} collab={collab} />;
}
