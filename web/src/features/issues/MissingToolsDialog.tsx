// The one question a local run asks when its workflow needs tools this
// computer lacks: install them and run, run anyway (the steps that need them
// will fail), or not run. Escape is Cancel; so is a dialog that closes or is
// replaced without an answer (the run gate watches for that).

import '../../styles/ux/issues.css';
import { useId, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import { Dialog } from '../../components/ui/Dialog';
import type { Issue } from './issuesStore';
import { refusedToolsText } from './refusedTools';
import '../../i18n/locales/en-surfaces/issues';

export type MissingToolsChoice = 'install' | 'runAnyway' | 'cancel';

/** A step this Mac cannot run whatever is installed: its title and the sentence of its row in Issues. */
export type LinuxOnlyNote = Pick<Issue, 'id' | 'title' | 'message'>;

export interface MissingToolsDialogProps {
  /** The names of the tools, as the Issues panel lists them. */
  tools: readonly string[];
  /** The tools can be installed from here: Install and run is offered. */
  installable: boolean;
  /** The workflow's environment is installed; it is not ready to run in for another reason. */
  environmentPresent?: boolean;
  /** This is a Mac, and whether every tool exists for it is found out by the installation. */
  unproven?: boolean;
  /** What an installation already found out: groups of tools this Mac cannot get (refusedTools.ts). */
  refused?: readonly (readonly string[])[];
  linuxOnly?: readonly LinuxOnlyNote[];
  onChoice: (choice: MissingToolsChoice) => void;
  onClose: () => void;
}

export default function MissingToolsDialog({
  tools, installable, environmentPresent = false, unproven = false, refused = [], linuxOnly = [], onChoice, onClose,
}: MissingToolsDialogProps) {
  const { t } = useTranslation();
  const describedBy = useId();
  // Answered once: a second press while the dialog closes does nothing.
  const answered = useRef(false);
  const choose = (choice: MissingToolsChoice) => {
    if (answered.current) return;
    answered.current = true;
    onChoice(choice);
    onClose();
  };

  // Two steps with one title and one reason would read as the same line twice.
  const notes = linuxOnly.filter(({ title, message }, index) => index === linuxOnly.findIndex(other =>
    other.title === title && t(other.message.key, other.message.values) === t(message.key, message.values)));
  // Nothing is left to install: the question is about these steps alone.
  const onlyLinuxOnly = linuxOnly.length > 0 && tools.length === 0 && !installable;

  return (
    <Dialog
      title={onlyLinuxOnly ? t('issues.missingTools.titleLinuxOnly', { count: linuxOnly.length }) : tools.length > 0
        ? t('issues.missingTools.title', { count: tools.length })
        : t(environmentPresent ? 'issues.missingTools.titleNotReady' : 'issues.missingTools.titleEnvironment')}
      size="sm"
      role="alertdialog"
      describedBy={describedBy}
      hideCloseButton
      onClose={() => choose('cancel')}
      initialFocus={installable ? '[data-choice="install"]' : '[data-choice="runAnyway"]'}
      className="missing-tools-dialog"
      footer={(
        <>
          <button type="button" className="bn-ui-button" data-choice="cancel" onClick={() => choose('cancel')}>
            {t('common.cancel')}
          </button>
          <button type="button" className="bn-ui-button" data-choice="runAnyway" onClick={() => choose('runAnyway')}>
            {t('issues.missingTools.runAnyway')}
          </button>
          {installable && (
            <button type="button" className="bn-ui-button bn-ui-button-primary" data-choice="install" onClick={() => choose('install')}>
              {t('issues.missingTools.installAndRun')}
            </button>
          )}
        </>
      )}
    >
      <div id={describedBy}>
        {tools.length > 0 && (
          <ul className="missing-tools-list">
            {tools.map(tool => <li key={tool}><code>{tool}</code></li>)}
          </ul>
        )}
        {!onlyLinuxOnly && <p className="missing-tools-note">
          {/* With no tool named, the tools of the environment are meant: the plural. */}
          {refused.length > 0
            ? `${refusedToolsText(refused)} ${t('issues.missingTools.bodyRefused')}`
            : t(installable ? 'issues.missingTools.body' : 'issues.missingTools.bodyNotInstallable', { count: tools.length || 2 })}
        </p>}
        {unproven && installable && <p className="missing-tools-note">{t('issues.missingTools.unproven')}</p>}
        {notes.map(({ id, title, message }) => (
          <p key={id} className="missing-tools-note"><strong>{title}</strong>: {t(message.key, message.values)}</p>
        ))}
        {linuxOnly.length > 0 && <p className="missing-tools-note">{t('issues.missingTools.linuxOnly', { count: linuxOnly.length })}</p>}
      </div>
    </Dialog>
  );
}
