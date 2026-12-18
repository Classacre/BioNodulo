import '../../styles/ux/shell.css';
import { Fragment, memo, type ReactNode } from 'react';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import Icon from '../ui/Icon';
import { Tooltip } from '../ui';
import HelpMenu from './HelpMenu';
import RailMore from './RailMore';
import { useCommandContext } from '../../commands/context';
import { isCommandVisible, useCommands } from '../../commands/registry';
import { useCommand } from '../../commands/useCommand';
import { useConsole } from '../../features/layout/layoutActions';
import { panelWaiting, shellLayoutAtom } from '../../features/layout/shellLayout';
import { PANELS, railOrder, type PanelBadge, type PanelDescriptor } from '../../features/panels/panelRegistry';
import { openPanelsAtom, railPinnedAtom } from '../../state/layoutAtoms';

interface RailButtonProps {
  /** The command the button runs; a command hidden in this editor renders no button. */
  commandId: string;
  active: boolean;
  /** The panel is open but out of sight for want of room: not pressed, and pressing it brings it back. */
  waiting?: boolean;
  icon: string;
  label: string;
  /** Writes the name under the icon. */
  showLabel?: boolean;
  /** The panel the button opens: where focus returns when that panel closes. */
  panelId?: string;
  badge?: ReactNode;
  /** What the badge counts, in words: added to the button's name and tooltip. */
  badgeLabel?: string;
}

function RailButton({ commandId, active, waiting = false, icon, label, showLabel = false, panelId, badge, badgeLabel }: RailButtonProps) {
  const { t } = useTranslation();
  const command = useCommand(commandId);
  if (!command.visible) return null;
  const { shortcut } = command;
  const name = shortcut ? `${label} (${shortcut})` : label;
  const said = [waiting ? t('panels.waitingHint') : '', badgeLabel ?? ''].filter(Boolean);
  return (
    <Tooltip
      placement="right"
      content={
        <span className="rail-tooltip">
          <span>{[label, ...said].join('. ')}</span>
          {shortcut && <kbd>{shortcut}</kbd>}
        </span>
      }
    >
      <button
        className={`rail-btn ${showLabel ? 'has-label' : ''} ${active ? 'active' : ''}${waiting ? ' is-waiting' : ''}`}
        onClick={() => { void command.run(); }}
        aria-label={[name, ...said].join('. ')}
        aria-pressed={active}
        data-rail-panel={panelId}
        type="button"
      >
        <Icon name={icon} size={18} />
        {showLabel && <span className="rail-btn-label" aria-hidden="true">{label}</span>}
        {badge}
      </button>
    </Tooltip>
  );
}

function badgeElement(value: PanelBadge): ReactNode {
  if (value === null || value === '') return null;
  if (typeof value === 'object') return <span className="rail-badge" data-tone={value.tone} aria-hidden="true">{value.text}</span>;
  return <span className="rail-badge" aria-hidden="true">{value}</span>;
}

/** A panel's button with the badge its descriptor's hook gives; mounted only for panels that have one. */
function BadgedRailButton({ useBadge, ...button }: RailButtonProps & { useBadge: () => PanelBadge }) {
  const value = useBadge();
  const badgeLabel = value !== null && typeof value === 'object' ? value.label : undefined;
  return <RailButton {...button} badge={badgeElement(value)} badgeLabel={badgeLabel} />;
}

function PanelButton({ panel, open, showLabel }: { panel: PanelDescriptor; open: boolean; showLabel?: boolean }) {
  const { t } = useTranslation();
  const layout = useAtomValue(shellLayoutAtom);
  const waiting = open && panelWaiting(layout, panel.id);
  const button: RailButtonProps = {
    commandId: panel.commandId,
    active: open && !waiting,
    waiting,
    icon: panel.icon,
    label: t(panel.titleKey),
    showLabel,
    panelId: panel.id,
  };
  return panel.useBadge ? <BadgedRailButton {...button} useBadge={panel.useBadge} /> : <RailButton {...button} />;
}

const Separator = () => <div className="rail-sep" />;

/** The groups drawn below the spacer, at the foot of the rail. */
const BOTTOM_GROUPS: ReadonlySet<PanelDescriptor['group']> = new Set(['status', 'account']);

/**
 * The rail. At the top the panels a workflow is built with, then the panels
 * of the More menu that are open or kept in the rail (a lone panel of More is
 * a button instead), each named under its icon, and More itself. At the
 * bottom Issues (while there are any), Help, the console and the account
 * panels.
 */
function LeftRail({ panels = PANELS }: { panels?: readonly PanelDescriptor[] }) {
  const { t } = useTranslation();
  const openPanels = useAtomValue(openPanelsAtom);
  const pinned = useAtomValue(railPinnedAtom);
  const { open: consoleOpen } = useConsole();
  const ctx = useCommandContext();
  const commands = useCommands();

  // A panel whose command is hidden here (host-only in the cloud editor,
  // compute while signed out) has no button and no row in More.
  const offered = railOrder(panels).filter(panel => {
    const command = commands.find(candidate => candidate.id === panel.commandId);
    return command !== undefined && isCommandVisible(command, ctx);
  });
  const primary = offered.filter(panel => panel.rail !== 'more');
  const more = offered.filter(panel => panel.rail === 'more');
  const button = (panel: PanelDescriptor, showLabel = false) => (
    <PanelButton key={panel.id} panel={panel} open={openPanels.includes(panel.id)} showLabel={showLabel} />
  );

  // A More menu with one row would be a step for nothing: that panel gets its
  // button instead. What is kept in the rail stays stored for when More has
  // several rows again.
  const moreButtons = more.length === 1
    ? [button(more[0], true)]
    : [
        ...more.filter(panel => pinned.includes(panel.id) || openPanels.includes(panel.id)).map(panel => button(panel, true)),
        ...(more.length > 0 ? [<RailMore key="more" panels={more} />] : []),
      ];
  const top = ([
    ['work', primary.filter(panel => !BOTTOM_GROUPS.has(panel.group)).map(panel => button(panel, true))],
    ['more', moreButtons],
  ] satisfies [string, ReactNode[]][]).filter(([, buttons]) => buttons.length > 0);

  return (
    <nav className="left-rail">
      {top.map(([name, buttons], index) => (
        <Fragment key={name}>
          {index > 0 && <Separator />}
          {buttons}
        </Fragment>
      ))}
      <div className="rail-spacer" />
      {primary.filter(panel => panel.group === 'status').map(panel => button(panel))}
      <HelpMenu />
      <RailButton commandId="rail.console" active={consoleOpen} icon="console" label={t('panels.console')} />
      {primary.filter(panel => panel.group === 'account').map(panel => button(panel))}
    </nav>
  );
}

// It reads all it shows from the layout, the commands and their context: a render of the shell does not draw it.
export default memo(LeftRail);
