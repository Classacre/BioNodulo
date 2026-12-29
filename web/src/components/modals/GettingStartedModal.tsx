import '../../styles/ux/first-run.css';
import { useMemo, useRef } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { cloudConfigAtom } from '../../state/appAtoms';
import { cloudInviteSessionAtom } from '../../auth/inviteSession';
import { resolveBrowserStorageScope } from '../../utils/browserStorageScope';
import type { RecentWorkflow } from '../../state/recentWorkflows';
import { DOCS_GETTING_STARTED_PATH, openDocs, openExternal, RELEASE_NOTES_URL, REPORT_ISSUE_URL } from '../../utils/links';
import { supportedLanguages, type SupportedLanguage } from '../../i18n';
import { switchLanguage } from '../../i18n/switchLanguage';
import Dialog from '../ui/Dialog';
import Icon from '../ui/Icon';
import { useCommand } from '../../commands/useCommand';
import RecentWorkflowsList from './RecentWorkflowsList';
import '../../i18n/locales/en-surfaces/gettingStarted';

interface GettingStartedModalProps {
  onClose: () => void;
  onOpenRecent?: (entry: RecentWorkflow) => void;
}

/** A sentence whose key the locale files mark with <kbd>...</kbd>; one without the mark is shown as it is. */
function KeySentence({ text }: { text: string }) {
  const [before, key, after] = text.split(/<\/?kbd>/);
  return <>{before}{key !== undefined && <kbd>{key}</kbd>}{after}</>;
}

/**
 * Help > Welcome: what BioNodulo is, four steps that work as written, the
 * workflows opened lately, the language, the version, and the pages that
 * open in the browser. It makes no network request of its own.
 */
export default function GettingStartedModal({ onClose, onOpenRecent }: GettingStartedModalProps) {
  const { t, i18n } = useTranslation();
  const config = useAtomValue(cloudConfigAtom);
  const invite = useAtomValue(cloudInviteSessionAtom);
  const storageScope = useMemo(() => resolveBrowserStorageScope(config, Boolean(invite && !invite.member)), [config, invite]);
  const runShortcut = useCommand('workflow.run').shortcut;
  // Start on the primary button: a reflexive Enter closes the dialog instead
  // of opening the language list.
  const closeRef = useRef<HTMLButtonElement | null>(null);

  const links = [
    { key: 'docs', label: t('gettingStarted.links.docs'), open: () => openDocs(DOCS_GETTING_STARTED_PATH) },
    { key: 'releaseNotes', label: t('gettingStarted.links.releaseNotes'), open: () => openExternal(RELEASE_NOTES_URL) },
    { key: 'reportIssue', label: t('gettingStarted.links.reportIssue'), open: () => openExternal(REPORT_ISSUE_URL) },
  ];

  return (
    <Dialog
      title={t('gettingStarted.title')}
      onClose={onClose}
      size="md"
      maxHeight="min(85vh, calc(100vh - 32px))"
      className="getting-started-modal"
      // One way out, the footer's Close, which also takes the first focus.
      hideCloseButton
      initialFocus={closeRef}
      footer={(
        <div className="welcome-footer">
          <label className="welcome-language">
            <span>{t('gettingStarted.languageLabel')}</span>
            <select
              className="select-input"
              value={i18n.language.startsWith('es') ? 'es' : 'en'}
              onChange={event => void switchLanguage(event.target.value as SupportedLanguage)}
              aria-label={t('gettingStarted.languageLabel')}
            >
              {supportedLanguages.map(language => (
                <option key={language.code} value={language.code}>{language.label}</option>
              ))}
            </select>
          </label>
          <span className="welcome-version">BioNodulo {__APP_VERSION__}</span>
          <button ref={closeRef} type="button" className="btn btn-primary" onClick={onClose}>{t('common.close')}</button>
        </div>
      )}
    >
      <p className="welcome-intro">{t('gettingStarted.intro')}</p>

      <section className="welcome-section">
        <h3 className="welcome-section-title">{t('gettingStarted.quickStartTitle')}</h3>
        <ol className="welcome-steps">
          <li>{t('gettingStarted.quickStart.template')}</li>
          <li>{t('gettingStarted.quickStart.addNode')}</li>
          <li>{t('gettingStarted.quickStart.connect')}</li>
          <li>
            {runShortcut
              ? <KeySentence text={t('gettingStarted.quickStart.run', { key: runShortcut })} />
              : t('gettingStarted.quickStart.runButton')}
          </li>
        </ol>
      </section>

      {onOpenRecent && (
        <RecentWorkflowsList
          key={storageScope.identity}
          storageScope={storageScope}
          onOpen={entry => { onOpenRecent(entry); onClose(); }}
        />
      )}

      <section className="welcome-section">
        <h3 className="welcome-section-title">{t('gettingStarted.linksTitle')}</h3>
        <div className="welcome-links">
          {links.map(link => (
            <button
              key={link.key}
              type="button"
              className="btn welcome-link"
              aria-label={t('gettingStarted.links.opensInBrowser', { name: link.label })}
              title={t('gettingStarted.links.opensInBrowser', { name: link.label })}
              onClick={link.open}
            >
              <span>{link.label}</span>
              <Icon name="external" size={13} className="welcome-link-icon" />
            </button>
          ))}
        </div>
      </section>
    </Dialog>
  );
}
