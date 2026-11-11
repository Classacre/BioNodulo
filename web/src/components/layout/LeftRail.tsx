import Icon from '../ui/Icon';
import { Tooltip } from '../ui';
import { useAtomValue } from 'jotai';
import { useTranslation } from 'react-i18next';
import { useCommand } from '../../commands/useCommand';
import { consoleVisibleAtom } from '../../state/uiAtoms';

export type RailTab = 'data' | 'nodes' | 'templates' | 'environments' | 'runtimeArtifacts' | 'console' | 'settings' | 'user' | 'compute' | null;

interface LeftRailProps {
  active: RailTab;
}

interface RailButtonProps {
  /** The command the button runs; a command hidden in this editor renders no button. */
  commandId: string;
  active: boolean;
  icon: string;
  label: string;
}

function RailButton({ commandId, active, icon, label }: RailButtonProps) {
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
      </button>
    </Tooltip>
  );
}

export default function LeftRail({ active }: LeftRailProps) {
  const { t } = useTranslation();
  const consoleVisible = useAtomValue(consoleVisibleAtom);
  // The environment manager and runtime artifacts are host-only; their
  // separator goes with them.
  const hostPanels = useCommand('rail.environment').visible;

  return (
    <nav className="left-rail">
      <RailButton commandId="rail.workspace" active={active === 'data'} icon="folder" label={t('panels.workspace')} />
      <RailButton commandId="rail.nodes" active={active === 'nodes'} icon="nodes" label={t('panels.nodes')} />
      <RailButton commandId="rail.templates" active={active === 'templates'} icon="template" label={t('panels.templates')} />
      {hostPanels && <div className="rail-sep" />}
      <RailButton commandId="rail.environment" active={active === 'environments'} icon="dna" label={t('panels.environment')} />
      <RailButton commandId="rail.runtimeArtifacts" active={active === 'runtimeArtifacts'} icon="activity" label={t('panels.runtimeArtifacts')} />
      <div className="rail-sep" />
      <RailButton commandId="rail.help" active={false} icon="help" label={t('panels.helpWiki')} />
      <RailButton commandId="rail.console" active={active === 'console' || consoleVisible} icon="console" label={t('panels.console')} />
      <div className="rail-sep" />
      <RailButton commandId="rail.compute" active={active === 'compute'} icon="cpu" label={t('panels.compute')} />
      <RailButton commandId="rail.account" active={active === 'user'} icon="user" label={t('panels.account')} />
      <RailButton commandId="settings.toggle" active={active === 'settings'} icon="settings" label={t('panels.settings')} />
    </nav>
  );
}
