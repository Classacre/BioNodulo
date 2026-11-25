import { act, fireEvent, render, screen } from '@testing-library/react';
import { atom, getDefaultStore, useAtomValue } from 'jotai';
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import LeftRail from '../components/layout/LeftRail';
import { getCommandContext, hostOnly } from '../commands/context';
import { panelToggleCommands } from '../commands/definitions/panels';
import { executeCommand, getCommand, isCommandVisible, registerCommands } from '../commands/registry';
import { PANELS, type PanelDescriptor, type PanelId } from '../features/panels/panelRegistry';
import i18n, { setLanguage } from '../i18n';
import { getKeybindingsSnapshot } from '../state/keybindings';
import { installTestCommands, type TestCommands } from './helpers/commands';

// A panel the table does not have, as a later change would add it.
const PROBE_ID = 'probe' as PanelId;
function probe(overrides: Partial<PanelDescriptor> = {}): PanelDescriptor {
  return {
    id: PROBE_ID,
    titleKey: 'common.save',
    commandTitleKey: 'common.save',
    icon: 'star',
    group: 'host',
    order: 5,
    commandId: 'rail.probe',
    defaultBinding: 'Mod+9',
    render: () => null,
    ...overrides,
  };
}

function addProbe(descriptor: PanelDescriptor) {
  onTestFinished(registerCommands(panelToggleCommands([descriptor])));
  return render(<LeftRail panels={[...PANELS, descriptor]} />);
}

describe('the panel table', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
  });

  it('gives every panel one id, one command, and a name and a command name in both locales', async () => {
    expect(new Set(PANELS.map(panel => panel.id)).size).toBe(PANELS.length);
    expect(new Set(PANELS.map(panel => panel.commandId)).size).toBe(PANELS.length);
    for (const language of ['en', 'es'] as const) {
      await setLanguage(language);
      const missing = PANELS.flatMap(panel => [panel.titleKey, panel.commandTitleKey]).filter(key => !i18n.exists(key));
      expect(missing, language).toEqual([]);
    }
  });

  it('registers each panel toggle command from its descriptor', async () => {
    commands.setContext({ signedIn: true, hasIssues: true });
    for (const panel of PANELS) {
      const command = getCommand(panel.commandId);
      expect(command, panel.commandId).toBeDefined();
      expect(command).toMatchObject({ titleKey: panel.commandTitleKey, defaultBinding: panel.defaultBinding, when: panel.when });
      await executeCommand(panel.commandId);
      expect(commands.services.togglePanel).toHaveBeenLastCalledWith(panel.id);
    }
  });

  it('keeps the command id and default binding of every panel a user may have rebound', () => {
    const bindings = new Map(getKeybindingsSnapshot().map(record => [record.id, record.defaultBinding]));
    expect(Object.fromEntries(PANELS.map(panel => [panel.commandId, bindings.get(panel.commandId)]))).toEqual({
      'rail.workspace': 'Ctrl+1',
      'rail.nodes': 'Ctrl+2',
      'rail.templates': 'Ctrl+3',
      'rail.environment': 'Ctrl+4',
      'rail.runtimeArtifacts': '',
      'rail.compute': '',
      'rail.account': '',
      'settings.toggle': 'Ctrl+,',
      'issues.toggle': '',
    });
  });

  it('applies a key binding the user stored for a rail command before the table existed', async () => {
    commands.dispose();
    localStorage.setItem('bionodulo.keybindings.v1', JSON.stringify({ 'rail.templates': 'Alt+T', 'settings.toggle': '' }));
    try {
      vi.resetModules();
      const { getKeybindingsSnapshot: snapshot } = await import('../state/keybindings');
      const { installAppCommands } = await import('../commands/definitions');
      const uninstall = installAppCommands();
      try {
        const records = new Map(snapshot().map(record => [record.id, record.binding]));
        expect(records.get('rail.templates')).toBe('Alt+T');
        expect(records.get('settings.toggle')).toBe('');
        expect(records.get('rail.nodes')).toBe('Ctrl+2');
      } finally {
        uninstall();
      }
    } finally {
      localStorage.removeItem('bionodulo.keybindings.v1');
      vi.resetModules();
      commands = installTestCommands();
    }
  });

  it('leaves out the host-only panels in the cloud editor: no button, no command, no binding', async () => {
    const hostPanels = PANELS.filter(panel => panel.when === hostOnly).map(panel => panel.id);
    expect(hostPanels).toEqual(['environments', 'runtimeArtifacts']);
    render(<LeftRail />);

    act(() => commands.setContext({ editorMode: true }));

    // Cloud compute needs an account, and Issues something to show.
    for (const panel of PANELS) {
      const visible = isCommandVisible(getCommand(panel.commandId)!, getCommandContext());
      expect(visible, panel.id).toBe(!hostPanels.includes(panel.id) && panel.id !== 'compute' && panel.id !== 'issues');
    }
    expect(screen.queryByRole('button', { name: /^Environment/ })).toBeNull();
    expect(screen.queryByRole('button', { name: /^Runtime artifacts/ })).toBeNull();
    await expect(executeCommand('rail.environment')).resolves.toBe(false);
    expect(commands.services.togglePanel).not.toHaveBeenCalled();
  });

  it('turns one more descriptor into a rail button in its group, with its binding and command', () => {
    const { container } = addProbe(probe());

    const button = screen.getByRole('button', { name: 'Save (Ctrl+9)' });
    const order = [...container.querySelectorAll('nav.left-rail .rail-btn')].map(element => element.getAttribute('aria-label'));
    // The host group follows the workspace group, above More.
    expect(order.slice(2, 5)).toEqual(['Files (Ctrl+1)', 'Save (Ctrl+9)', 'More panels']);

    fireEvent.click(button);
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith(PROBE_ID);
  });

  it("lists a 'more' panel in the rail's More menu instead of giving it a button", () => {
    addProbe(probe({ rail: 'more' }));
    expect(screen.queryByRole('button', { name: 'Save (Ctrl+9)' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'More panels' }));
    fireEvent.click(screen.getByRole('menuitem', { name: /Save/ }));

    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith(PROBE_ID);
    expect(screen.queryByRole('menu')).toBeNull();
  });

  it('offers no More menu while every panel has a button', () => {
    render(<LeftRail panels={PANELS.filter(panel => panel.rail !== 'more')} />);
    expect(screen.queryByRole('button', { name: 'More panels' })).toBeNull();
  });

  it('shows what the badge hook returns on the button, and nothing for null', () => {
    const countAtom = atom<number | null>(3);
    const store = getDefaultStore();
    const { container } = addProbe(probe({ useBadge: () => useAtomValue(countAtom) }));
    const badge = () => container.querySelector('[aria-label="Save (Ctrl+9)"] .rail-badge');
    expect(badge()).toHaveTextContent('3');

    act(() => store.set(countAtom, 12));
    expect(badge()).toHaveTextContent('12');

    act(() => store.set(countAtom, null));
    expect(badge()).toBeNull();
  });
});
