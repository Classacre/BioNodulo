import type { ReactNode } from 'react';
import type { TFunction } from 'i18next';
import Icon from '../../ui/Icon';
import { copyText } from '../../../features/runs/runDetail';
import MiddlePath from '../runs/MiddlePath';
import ShowInFolderButton from '../runs/ShowInFolderButton';
import '../../../styles/ux/runs.css';
import '../../../i18n/locales/en-surfaces/console';

export type ConsoleTab = 'logs' | 'outputs' | 'report';

/**
 * The console's tabs, the tools of the open tab, and where the selected run
 * put its outputs on this computer.
 */
export default function ConsoleHeader({
  tab, onTab, editorMode, logCount, outputCount, tools, outputFolder, onClose, t,
}: {
  tab: ConsoleTab;
  onTab: (tab: ConsoleTab) => void;
  editorMode: boolean;
  logCount: number;
  outputCount: number;
  /** Buttons that act on the open tab (expand and collapse, clear, verbose). */
  tools?: ReactNode;
  outputFolder?: string;
  onClose: () => void;
  t: TFunction;
}) {
  const tabButton = (id: ConsoleTab, label: string) => (
    <button type="button" className={`console-tab ${tab === id ? 'active' : ''}`} aria-pressed={tab === id} onClick={() => onTab(id)}>
      {label}
    </button>
  );
  return (
    <div className="console-tabs">
      {tabButton('logs', logCount > 0 ? `${t('console.tabsLogs')} (${logCount})` : t('console.tabsLogs'))}
      {!editorMode && tabButton('outputs', outputCount > 0 ? `${t('console.tabsOutputs')} (${outputCount})` : t('console.tabsOutputs'))}
      {!editorMode && tabButton('report', t('console.tabsReport'))}
      {tools}
      <div className="console-tabs-spacer" />
      {outputFolder && (
        <div className="console-outputs" role="group" aria-label={t('console.outputFolderLabel')}>
          <span className="console-outputs-label">{t('console.outputFolder')}</span>
          <MiddlePath path={outputFolder} />
          <button
            type="button"
            className="btn btn-icon btn-sm"
            title={t('console.copyOutputFolder')}
            aria-label={t('console.copyOutputFolder')}
            onClick={() => { void copyText(outputFolder); }}
          >
            <Icon name="copy" size={12} />
          </button>
          <ShowInFolderButton path={outputFolder} compact />
        </div>
      )}
      <button type="button" className="btn btn-icon btn-sm" onClick={onClose} title={t('console.closeTitle')} aria-label={t('console.closeTitle')}>
        <Icon name="close" size={14} />
      </button>
    </div>
  );
}
