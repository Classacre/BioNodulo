import { act, fireEvent, render, screen } from '@testing-library/react';
import { getDefaultStore } from 'jotai';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import LeftRail from '../components/layout/LeftRail';
import { setLanguage } from '../i18n';
import { consoleOpenAtom, openPanelsAtom, railTabAtom } from '../state/layoutAtoms';
import { setKeybinding } from '../state/keybindings';
import { installTestCommands, type TestCommands } from './helpers/commands';

const store = getDefaultStore();

describe('LeftRail', () => {
  let commands: TestCommands;

  beforeEach(async () => {
    await setLanguage('en');
    commands = installTestCommands();
  });

  afterEach(() => {
    commands.dispose();
    store.set(railTabAtom, null);
    store.set(openPanelsAtom, []);
    store.set(consoleOpenAtom, false);
  });

  it('renders built-in rail labels from the active locale', async () => {
    await setLanguage('es');

    render(<LeftRail />);

    expect(screen.getByRole('button', { name: 'Espacio de trabajo (Ctrl+1)' })).toHaveAttribute(
      'title',
      'Espacio de trabajo (Ctrl+1)',
    );
    expect(screen.getByRole('button', { name: 'Nodos (Ctrl+2)' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Inspector' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Plantillas (Ctrl+3)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Entorno (Ctrl+4)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Artefactos runtime' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^HPC/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ayuda y wiki (Ctrl+6)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Consola (Ctrl+7)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Ajustes (Ctrl+,)' })).toBeInTheDocument();
  });

  it('lists the panels in their groups, Help and the console between them, account panels last', () => {
    act(() => commands.setContext({ signedIn: true }));
    const { container } = render(<LeftRail />);

    const labels = [...container.querySelectorAll('nav.left-rail .rail-btn, nav.left-rail .rail-sep')].map(element =>
      element.classList.contains('rail-sep') ? '|' : (element.getAttribute('aria-label') ?? '').replace(/ \(.*\)$/, ''));
    expect(labels).toEqual([
      'Workspace', 'Nodes', 'Templates', '|',
      'Environment', 'Runtime artifacts', '|',
      'Help & wiki', 'Console', '|',
      'Cloud compute', 'Account', 'Settings',
    ]);
  });

  it('runs the command behind each button', () => {
    render(<LeftRail />);

    fireEvent.click(screen.getByRole('button', { name: 'Templates (Ctrl+3)' }));
    expect(commands.services.togglePanel).toHaveBeenCalledExactlyOnceWith('templates');

    fireEvent.click(screen.getByRole('button', { name: 'Console (Ctrl+7)' }));
    expect(commands.services.toggleConsole).toHaveBeenCalledOnce();
    expect(commands.services.toggleRunsDrawer).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Account' }));
    expect(commands.services.togglePanel).toHaveBeenLastCalledWith('user');
  });

  it('lights the active panel and the open console independently', () => {
    render(<LeftRail />);
    const nodes = screen.getByRole('button', { name: 'Nodes (Ctrl+2)' });
    const consoleButton = screen.getByRole('button', { name: 'Console (Ctrl+7)' });
    expect(nodes).not.toHaveClass('active');
    expect(consoleButton).not.toHaveClass('active');

    act(() => store.set(railTabAtom, 'nodes'));
    expect(nodes).toHaveClass('active');

    // The console is not a rail tab: opening it leaves the panel's button lit.
    act(() => store.set(consoleOpenAtom, true));
    expect(consoleButton).toHaveClass('active');
    expect(nodes).toHaveClass('active');

    act(() => store.set(railTabAtom, null));
    expect(nodes).not.toHaveClass('active');
    expect(consoleButton).toHaveClass('active');
  });

  it('shows the binding in effect, and none once it is cleared', () => {
    render(<LeftRail />);

    act(() => setKeybinding('rail.nodes', 'Alt+N'));
    expect(screen.getByRole('button', { name: 'Nodes (Alt+N)' })).toBeInTheDocument();

    act(() => setKeybinding('rail.nodes', ''));
    expect(screen.getByRole('button', { name: 'Nodes' })).toBeInTheDocument();
  });

  it('leaves out the host-only panels and their separator in the cloud editor', () => {
    const { container } = render(<LeftRail />);
    expect(container.querySelectorAll('.rail-sep')).toHaveLength(3);

    act(() => commands.setContext({ editorMode: true }));

    expect(screen.queryByRole('button', { name: /^Environment/ })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Runtime artifacts/ })).not.toBeInTheDocument();
    expect(container.querySelectorAll('.rail-sep')).toHaveLength(2);
    expect(screen.getByRole('button', { name: 'Workspace (Ctrl+1)' })).toBeInTheDocument();
  });

  it('offers cloud compute only to a signed-in user', () => {
    render(<LeftRail />);
    expect(screen.queryByRole('button', { name: /^Cloud compute/ })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Account' })).toBeInTheDocument();

    act(() => commands.setContext({ signedIn: true }));

    fireEvent.click(screen.getByRole('button', { name: /^Cloud compute/ }));
    expect(commands.services.togglePanel).toHaveBeenLastCalledWith('compute');
  });
});
