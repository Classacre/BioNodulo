// The menu of a workflow tab (right click, the context menu key or Shift+F10
// on the tab). Loaded the first time a tab's menu opens.
import type { RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { executeCommand } from '../../commands/registry';
import { Menu, type MenuItem } from '../ui/Menu';
import type { WorkflowTab } from './WorkflowTabs';
import '../../i18n/locales/en-surfaces/topbar';
import '../../i18n/locales/en-surfaces/workflowTabs';

/** The actions a tab's save state offers, by command, for that tab. */
function saveActions(tab: WorkflowTab): MenuItem[] {
  const args = { id: tab.id };
  switch (tab.save.state) {
    case 'conflict':
    case 'stale':
      return [
        { key: 'load-latest', commandId: 'workflow.loadLatest', args },
        { key: 'save-mine', commandId: 'workflow.saveMineAsCopy', args },
      ];
    case 'gone':
      return [{ key: 'save-mine', commandId: 'workflow.saveMineAsCopy', args }];
    case 'error':
      return tab.save.where === 'local' ? [{ key: 'save-copy', commandId: 'workflow.saveCopy', args }] : [];
    default:
      return [];
  }
}

export interface WorkflowTabMenuProps {
  tabs: readonly WorkflowTab[];
  /** The place in the strip of the tab the menu is for. */
  index: number;
  /** The tab's name as the strip shows it. */
  name: string;
  anchorRef: RefObject<HTMLElement | null>;
  onClose: () => void;
  /** Brings the tab on screen. */
  onShow: () => void;
  onRename?: () => void;
  onDuplicate?: () => void;
  onCloseTab: () => void;
  onCloseMany: (ids: string[]) => void;
}

export default function WorkflowTabMenu({
  tabs, index, name, anchorRef, onClose, onShow, onRename, onDuplicate, onCloseTab, onCloseMany,
}: WorkflowTabMenuProps) {
  const { t } = useTranslation();
  const tab = tabs[index];
  const actions = saveActions(tab);
  const closeMany = (ids: string[]) => {
    if (ids.length) onCloseMany(ids);
  };
  return (
    <Menu
      anchorRef={anchorRef}
      label={t('workflowTabs.menuLabel', { name })}
      onClose={onClose}
      items={[
        ...(actions.length ? [...actions, { key: 'sep-save', kind: 'separator' as const }] : []),
        ...(onRename ? [{ key: 'rename', label: t('workflowTabs.rename'), hint: 'F2', onClick: onRename }] : []),
        ...(onDuplicate ? [{ key: 'duplicate', label: t('common.duplicate'), onClick: onDuplicate }] : []),
        {
          key: 'versions',
          commandId: 'workflow.versions',
          onClick: () => {
            // The dialog is about the open workflow.
            onShow();
            void executeCommand('workflow.versions');
          },
        },
        { key: 'sep', kind: 'separator' },
        { key: 'close', label: t('topbar.closeTab'), disabled: tabs.length < 2, onClick: onCloseTab },
        { key: 'close-left', label: t('workflowTabs.closeTabsLeft'), disabled: index === 0, onClick: () => closeMany(tabs.slice(0, index).map(item => item.id)) },
        { key: 'close-right', label: t('workflowTabs.closeTabsRight'), disabled: index === tabs.length - 1, onClick: () => closeMany(tabs.slice(index + 1).map(item => item.id)) },
        { key: 'close-others', label: t('topbar.closeOtherTabs'), disabled: tabs.length < 2, onClick: () => closeMany(tabs.filter(item => item.id !== tab.id).map(item => item.id)) },
        { key: 'sep-reopen', kind: 'separator' },
        { key: 'reopen', commandId: 'tabs.reopenClosed' },
        { key: 'recently-closed', commandId: 'tabs.recentlyClosed' },
      ]}
    />
  );
}
