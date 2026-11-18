import { Fragment, useRef, useState, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { Tooltip } from '../ui';
import { Menu } from '../ui/Menu';
import { useCommandContext } from '../../commands/context';
import { isCommandVisible, useCommands } from '../../commands/registry';
import { useCommand } from '../../commands/useCommand';
import { useConsole } from '../../features/layout/layoutActions';
import { PANELS, railOrder, type PanelDescriptor, type PanelGroup } from '../../features/panels/panelRegistry';
import { railTabAtom } from '../../state/layoutAtoms';

interface RailButtonProps {
  /** The command the button runs; a command hidden in this editor renders no button. */
  commandId: string;
  active: boolean;
  icon: string;
  label: string;
  badge?: ReactNode;
}

function RailButton({ commandId, active, icon, label, badge }: RailButtonProps) {
  const command = useCommand(commandId);
  if (!command.visible) return null;
  const { shortcut } = command;
  const titleText = shortcut ? `${label} (${shortcut})` : label;
  return (
    <Tooltip
      placement="right"
      content={
        <span style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          <span>{label}</span>
          {shortcut && (
            <kbd
              style={{
                fontFamily: 'JetBrains Mono, ui-monospace, monospace',
                fontSize: 10,
                padding: '1px 5px',
                borderRadius: 3,
                background: 'rgba(148,163,184,0.18)',
                border: '1px solid rgba(148,163,184,0.35)',
              }}
            >
              {shortcut}
            </kbd>
          )}
        </span>
      }
    >
      <button
        className={`rail-btn ${active ? 'active' : ''}`}
        onClick={() => { void command.run(); }}
        title={titleText}
        aria-label={titleText}
        type="button"
      >
        <Icon name={icon} size={18} />
        {badge}
      </button>
    </Tooltip>
  );
}

/** Calls the descriptor's badge hook; mounted only for panels that have one. */
function RailBadge({ useBadge }: { useBadge: () => number | string | null }) {
  const value = useBadge();
  if (value === null || value === '') return null;
  return <span className="rail-badge" aria-hidden="true">{value}</span>;
}

function PanelButton({ panel, active }: { panel: PanelDescriptor; active: boolean }) {
  const { t } = useTranslation();
  return (
    <RailButton
      commandId={panel.commandId}
      active={active}
      icon={panel.icon}
      label={t(panel.titleKey)}
      badge={panel.useBadge && <RailBadge useBadge={panel.useBadge} />}
    />
  );
}

function MoreButton({ panels, active }: { panels: PanelDescriptor[]; active: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const anchor = useRef<HTMLButtonElement | null>(null);
  const label = t('panels.morePanels');
  return (
    <>
      <button
        ref={anchor}
        className={`rail-btn ${active ? 'active' : ''}`}
        onClick={() => setOpen(current => !current)}
        title={label}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        type="button"
      >
        <Icon name="menu" size={18} />
      </button>
      {open && (
        <Menu
          items={panels.map(panel => ({ key: panel.id, commandId: panel.commandId, icon: panel.icon }))}
          anchorRef={anchor}
          label={label}
          onClose={() => setOpen(false)}
        />
      )}
    </>
  );
}

const Separator = () => <div className="rail-sep" />;

/**
 * The rail: a button per panel the editor offers, grouped as the panel table
 * says, with Help and the console between the workspace panels and the
 * account panels. Panels marked 'more' share one menu at the end.
 */
export default function LeftRail({ panels = PANELS }: { panels?: readonly PanelDescriptor[] }) {
  const { t } = useTranslation();
  const railTab = useAtomValue(railTabAtom);
  const { open: consoleOpen } = useConsole();
  const ctx = useCommandContext();
  const commands = useCommands();

  // A panel whose command is hidden here (host-only in the cloud editor,
  // compute while signed out) has no button, and its group may be empty.
  const offered = railOrder(panels).filter(panel => {
    const command = commands.find(candidate => candidate.id === panel.commandId);
    return command !== undefined && isCommandVisible(command, ctx);
  });
  const onRail = offered.filter(panel => panel.rail !== 'more');
  const inMenu = offered.filter(panel => panel.rail === 'more');
  const group = (name: PanelGroup) => onRail
    .filter(panel => panel.group === name)
    .map(panel => <PanelButton key={panel.id} panel={panel} active={railTab === panel.id} />);

  const sections: [string, ReactNode[]][] = ([
    ['workspace', group('workspace')],
    ['host', group('host')],
    ['tools', [
      <RailButton key="help" commandId="rail.help" active={false} icon="help" label={t('panels.helpWiki')} />,
      <RailButton key="console" commandId="rail.console" active={consoleOpen} icon="console" label={t('panels.console')} />,
    ]],
    ['account', group('account')],
    ['more', inMenu.length > 0
      ? [<MoreButton key="more" panels={inMenu} active={inMenu.some(panel => panel.id === railTab)} />]
      : []],
  ] satisfies [string, ReactNode[]][]).filter(([, buttons]) => buttons.length > 0);

  return (
    <nav className="left-rail">
      {sections.map(([name, buttons], index) => (
        <Fragment key={name}>
          {index > 0 && <Separator />}
          {buttons}
        </Fragment>
      ))}
    </nav>
  );
}
